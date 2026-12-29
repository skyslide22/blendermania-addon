import bpy
import pprint
from copy import copy

from ..properties.CollectionProperties import sync_collection_properties_with_names

from ..properties.ObjectProperties import sync_object_properties_with_names
from ..properties.PropertyIdentifiers import ObjectProp, CollectionProp
from ..utils.ItemsExportV2Models import *
from ..utils import Constants
from .Evaluated import has_active_constraints, parent_matrix, world_matrix
from .ExportNames import export_name_of, find_path_conflicts
from .Projects import active_project, ensure_project
from ..utils.FunctionsV2 import get_exportable_collections, get_offset_from_item_origin, get_item_collection_objects, get_invalid_group_children, is_inside_group_collection, EXPLICIT_EXPORT_COLLECTIONS, R_PATH_OVERRIDES, is_group_collection, get_item_root, get_item_collections_from_collections, parent_cache, name_without_scale, get_instanced_template_objects, get_object_moving_group
from .ObjectLookups import collections_of, object_lookups
from .Materials import is_material_exportable, save_mat_props_json
from .Variants import get_variant_issues
from .TreeModels import get_tree_model_issues
from .ParticleFx import get_item_emitter_warning, get_particle_fx_issues
from .ObjectAnimation import get_animated_objects, muted_transform_animation, show_animated_objects_popup
from .ItemsIconV2 import generate_collection_icon, get_icon_path_from_fbx_path, icon_batch
from .ItemsUVs import generate_base_material_cube_projection, generate_lightmap
from ..utils.CustomImporter import is_collection_exportable, start_batch_convert, get_convert_items_failed_props
from . import SharedParts
import queue
import json
from typing import Callable

from mathutils import Matrix, Vector
from contextlib import contextmanager
import math
import time



# def export_collection_to_dotnet(collection) -> bool:
#     if not collection:
#         return False

#     if is_collection_root(collection):
#         show_report_popup("Error", ("The root collection cannot be exported!",))
#         return False

#     cfg = _generate_item_config(collection)
#     cfg_dict = item_config_to_dict(cfg)

#     pprint.pprint(cfg_dict)

#     # write file to desktop
#     with open(f"{Constants.PATH_DESKTOP}/item.info.json", "w") as f:
#         json.dump(cfg_dict, f, indent=4)



#     return True







def export_and_convert(only_failed_ones: bool=False, which: str | None = None, collections: list[bpy.types.Collection] | None = None, plan_only: bool=False, file_saved: bool=False):
    """plan_only: export fbx (+ json config) only, no icon, no gbx convert; returns the list of ExportedItem
    file_saved: the caller has just saved the .blend, a bigger export may run in background processes that read it"""
    tm_props = get_global_props()
    failed = get_convert_items_failed_props()

    if collections is not None:
        sync_name_and_properties()
        # explicitly selected collections (and the items of selected groups) override "ignore"
        scene = bpy.context.scene
        EXPLICIT_EXPORT_COLLECTIONS.clear()
        for col in collections:
            EXPLICIT_EXPORT_COLLECTIONS.add(col.name)
            if is_group_collection(col) and (root := get_item_root(col, scene)) is not None:
                EXPLICIT_EXPORT_COLLECTIONS.add(root.name)
        try:
            with parent_cache():
                colls = get_item_collections_from_collections(collections)
            if colls:
                return export_collections(colls, plan_only=plan_only, file_saved=file_saved)
        finally:
            EXPLICIT_EXPORT_COLLECTIONS.clear()
        show_report_popup("Error", ("No exportable item collections found in the selected collections!",))
        return
    
    # explicit scope wins, otherwise fall back to the panel setting
    scope = which or tm_props.LI_exportWhichObjs
    selected_only = scope == "SELECTED"

    objs = bpy.context.selected_objects if selected_only else bpy.context.scene.objects
    objs = [obj.object for obj in failed.objects] if only_failed_ones else objs

    sync_name_and_properties()
    
    # atleast one object whose name startswith _item_ is selected
    # if single_objs := get_exportable_objects(objs):
    #     return export_objects(single_objs)
    
    # export normal way
    with parent_cache():
        colls = get_exportable_collections(objs)
    if colls:
        return export_collections(colls, plan_only=plan_only, file_saved=file_saved)
    
    show_report_popup("Error", ("No objects/collections found to export!",))

    
    
def export_collections(colls: list[bpy.types.Collection], plan_only: bool=False, on_exported=None, file_saved: bool=False) -> list[ExportedItem] | None:
    """on_exported(collection, items, seconds): called after each collection (no items: it was skipped) instead of
    converting the items at the end (background export worker)"""
    if file_saved and not plan_only and on_exported is None:
        from . import BackgroundExport
        if BackgroundExport.should_run_in_background(colls):
            return BackgroundExport.start(colls)
    from ..FX.bridge import export_cache
    with parent_cache(), object_lookups(), SharedParts.instancing_batch(colls), export_cache(), icon_batch(), _fbx_scene_batch():
        return _export_collections(colls, plan_only, on_exported)


def _export_collections(colls: list[bpy.types.Collection], plan_only: bool=False, on_exported=None) -> list[ExportedItem] | None:
    current_selection       = bpy.context.selected_objects.copy()
    tm_props                = get_global_props()
    
    use_lightmap_overlapping_check = tm_props.CB_uv_fixLightMap
    overwrite_lightmaps            = tm_props.CB_uv_genLightMap
    
    overwrite_basematerials = tm_props.CB_uv_genBaseMaterialCubeMap
    
    # generate_icons          = tm_props.CB_icon_genIcons
    # overwrite_icon          = tm_props.CB_icon_overwriteIcons
    
    items_to_export:list[ExportedItem]           = []
    processed_materials:list[bpy.types.Material] = []
    
    export_work_path = get_export_path()
    if project := active_project():
        ensure_project(project)

    # the list is stored in the scene (and the .blend): results of earlier exports must not block this one
    get_invalid_materials_props().clear()
    tm_props.CB_showInvalidMatsPanel = False
    invalid_seen: set = set()

    if ".." in export_work_path:
        raise ValueError(
            "\n\nExport path must be absolute! (can not start with '/' or '..')"
            + "\nFix: when selecting the export folder in the window that opens, press <N> and uncheck 'Relative Path' (right tab)"
        )


    deselect_all_objects()

    path_conflicts = find_path_conflicts(colls)
    shared_parts = SharedParts.ExportSession()
    exported_count, started = 0, time.perf_counter()
    previous = None

    def finish_previous() -> None:
        """the loop skips collections in many places: the one before is reported when the next one starts"""
        nonlocal exported_count, started
        if previous is not None:
            seconds = time.perf_counter() - started
            EXPORT_SECONDS[previous.name_full] = seconds
            if on_exported is not None:
                on_exported(previous, items_to_export[exported_count:], seconds)
        exported_count, started = len(items_to_export), time.perf_counter()

    for coll in colls:
        finish_previous()
        previous = coll
        if not is_collection_exportable(coll):
            continue

        debug(f"Preparing collection <{coll.name}> for export")

        if coll.name in path_conflicts:
            show_report_popup("Same export path", (
                f"<{coll.name}> skipped: it would be written to the same file as",
                *(f"  - {n}" for n in path_conflicts[coll.name][:12]),
                f"{get_coll_relative_path(coll)}.Item.Gbx",
                "Change the export name of one of them or move it to another folder.",
            ), icon="ERROR")
            continue

        if is_inside_group_collection(coll):
            show_report_popup("Invalid item collection", (
                f"<{coll.name}> skipped: item collections can not be inside a moving group or container.",
            ))
            continue

        invalid_children = get_invalid_group_children(coll)
        if invalid_children:
            show_report_popup("Invalid group", (
                f"<{coll.name}> skipped: moving groups/containers may not contain item collections, but found:",
                *(f"  - {c.name}" for c in invalid_children),
            ))
            continue

        variant_errors, variant_warnings = get_variant_issues(coll)
        if variant_errors:
            show_report_popup("Invalid variants", (
                f"<{coll.name}> skipped:",
                *(f"  - {msg}" for msg in variant_errors),
            ))
            continue
        if variant_warnings:
            show_report_popup("Variant warnings", (
                f"<{coll.name}>:",
                *(f"  - {msg}" for msg in variant_warnings),
            ))

        objs = get_exportable_collection_objects(get_item_collection_objects(coll))

        tree_errors = get_tree_model_issues(coll, objs)
        if tree_errors:
            show_report_popup("Invalid tree models", (
                f"<{coll.name}> skipped:",
                *(f"  - {msg}" for msg in tree_errors),
            ))
            continue

        fx_errors = get_particle_fx_issues(objs)
        if fx_errors:
            show_report_popup("Invalid FX", (
                f"<{coll.name}> skipped:",
                *(f"  - {msg}" for msg in fx_errors),
            ))
            continue

        if emitter_warning := get_item_emitter_warning(objs):
            show_report_popup("FX warnings", (f"<{coll.name}>: {emitter_warning}",))

        # the converter puts every light into the static part (AssignLightsToGroups); a light in a moving group's mesh
        # isn't rendered at all (tested in game), so the light stays at its start position
        moving_lights = [(o.name, g.name) for o in objs if o.type == EXPORTABLE_OBJECT_LIGHT
                         and (g := get_object_moving_group(o)) is not None]
        if moving_lights:
            show_report_popup("Light warnings", (
                f"<{coll.name}>: lights don't move with moving groups, they stay at their start position:",
                *(f"  - {n} (moving group <{g}>)" for n, g in moving_lights[:12]),
            ))

        invalid_mats = get_invalid_materials_props()

        # meshes inside instanced collections are exported by the fbx exporter too
        template_objs = get_instanced_template_objects(objs)

        # instanced copies are always written into the fbx (can't be deselected), the converter fails on lights without config
        bad_instanced_lights = [o.name for o in template_objs
                                if o.type == EXPORTABLE_OBJECT_LIGHT and o.data.type not in (LIGHT_TYPE_POINT, LIGHT_TYPE_SPOT)]
        if bad_instanced_lights:
            show_report_popup("Unsupported lights", (
                f"<{coll.name}> skipped: instanced collections contain lights other than point/spot:",
                *(f"  - {n}" for n in bad_instanced_lights[:12]),
                "Delete them or change their type to Point or Spot.",
            ), icon="ERROR")
            continue

        for obj in list(objs) + template_objs:
            if _only_in_attachments(obj):     # helpers (emitter planes, curves) are never exported
                continue
            for slot in obj.material_slots:
                mat = slot.material
                if mat not in processed_materials: 
                    if is_material_exportable(mat):
                        save_mat_props_json(mat)
                        processed_materials.append(mat)
                    elif mat not in invalid_seen:
                        invalid_seen.add(mat)
                        imat = invalid_mats.add()
                        imat.material = mat
        
        if invalid_mats.items():
            tm_props.CB_showInvalidMatsPanel = True
            debug("Export stopped, found invalid materials")
            return

        # the converter silently drops meshes without a valid material: optionally stop instead
        if tm_props.CB_errorOnMeshesWithoutMaterial:
            missing = get_meshes_without_material(list(objs) + template_objs)
            if missing:
                show_report_popup("Meshes without material", (
                    f"<{coll.name}> skipped: these meshes have faces without a material (they would be dropped):",
                    *(f"  - {n}" for n in missing[:12]),
                    *((f"  ... and {len(missing) - 12} more",) if len(missing) > 12 else ()),
                    "Assign a material, flag them as trigger/spawn/helper, or disable",
                    "'Error on meshes without material' in the export settings.",
                ), icon="ERROR")
                continue


        # fill metadata
        item_to_export = ExportedItem()
        item_to_export.name = export_name_of(coll)
        item_to_export.name_raw = coll.name
        item_to_export.objects = objs
        item_to_export.collection = coll
        #item_to_export.color_tag = coll.color_tag
        #item_to_export.tm_itemxml_template = coll.tm_itemxml_template
        item_to_export.r_path = R_PATH_OVERRIDES.get(coll.name) or get_coll_relative_path(coll)
        item_to_export.fbx_path = f"{export_work_path}{item_to_export.r_path}.fbx"
        item_to_export.icon_path = get_icon_path_from_fbx_path(item_to_export.fbx_path)
        item_to_export.item_path = f"{get_game_doc_path_items()}{item_to_export.r_path}.Item.Gbx"
        #item_to_export.physic_hack = _is_physic_hack_required(coll.objects)

        # fix UVs and check lods
        _fix_uv_layers_name(list(objs) + template_objs)


        # plan_only (Analyze Lightmap Groups) must not change the model: the analysis is there to inspect
        # the current (often hand-made) uvs, regenerating them would replace exactly those
        if overwrite_lightmaps and not plan_only:
            generate_lightmap(coll, use_lightmap_overlapping_check)
        if overwrite_basematerials and not plan_only:
            generate_base_material_cube_projection(coll)

        # tm2020 socket fix
        # tmp_socket = _add_empty_socket_hide_existing(coll)
        # if tmp_socket:
        #     item_to_export.objects.add(tmp_socket)

        # Blender keyframes/drivers on the transform would override the move to 0,0,0 in the evaluated
        # objects the fbx exporter writes: mute them for the export (Trackmania ignores them anyway)
        anim_objs = list(objs) + template_objs
        animated = get_animated_objects(anim_objs)
        if animated:
            show_animated_objects_popup(coll.name, animated)

        part_plan = SharedParts.plan_item(item_to_export)
        item_to_export.part_plan = part_plan

        with muted_transform_animation(animated):
            # move collection to 0,0,0
            offset, move_back = _move_collection_to(objs)
            item_to_export.origin = tuple(offset)

            scaled_items: list[ExportedItem] = []
            try:
                # export .fbx (shared part instances as plain empties: the parts are their own files)
                with SharedParts.item_fbx_view(item_to_export, part_plan):
                    _export_item_FBX(item_to_export)

                # generate icon (the render needs the instances: switch this item's back on if one is made)
                if not plan_only:
                    if part_plan is not None and tm_props.CB_icon_overwriteIcons:
                        SharedParts.resume_instancing(part_plan.empty_instancers)
                    generate_collection_icon(coll, item_to_export.icon_path)
            except (PermissionError, OSError, RuntimeError) as e:
                if isinstance(e, RuntimeError) and "Permission denied" not in str(e) and "Errno 13" not in str(e):
                    move_back()
                    raise
                move_back()
                deselect_all_objects()
                show_report_popup("Export failed", (
                    f"<{coll.name}> skipped: permission denied (file may be in use).",
                    f"  {e}",
                ))
                continue

            # move collection back to original position
            move_back()

        try:
            scaled_items = _duplicate_scaled(item_to_export)
        except PermissionError as e:
            show_report_popup("Export failed", (
                f"<{coll.name}> skipped: permission denied (file may be in use).",
                f"  {e}",
            ))
            continue

        if part_plan is not None:
            part_error = None
            for scaled in scaled_items:
                try:
                    part_error = SharedParts.build_item_parts(scaled, part_plan, shared_parts)
                except (OSError, RuntimeError, ValueError) as e:
                    part_error = f"shared parts: {e}"
                if part_error:
                    break
            if part_error:
                deselect_all_objects()
                show_report_popup("Shared part failed", (
                    f"<{coll.name}> skipped: {part_error.splitlines()[0]}",
                    *(f"  {line}" for line in part_error.splitlines()[1:8]),
                ), icon="ERROR")
                continue

        items_to_export += scaled_items

    finish_previous()

    if shared_warnings := shared_parts.finish():
        show_report_popup("Shared parts", tuple(f"  - {w}" for w in shared_warnings))

    for obj in current_selection:
        try: select_obj(obj)
        except: pass

    if plan_only or on_exported is not None:
        return items_to_export

    start_batch_convert(items_to_export)


# seconds the last export of a collection took on the main thread (fbx, uvs, icon), by full name
EXPORT_SECONDS: dict[str, float] = {}


def _only_in_attachments(obj: bpy.types.Object) -> bool:
    """object that only lives in _attachments_ collections (attachment helpers, not exported)"""
    from .FunctionsV2 import is_helper_collection
    cols = collections_of(obj)
    return bool(cols) and all(is_helper_collection(c) for c in cols)


# objects whose mesh is not rendered or collided with, so they need no material
_MATERIAL_FREE_PROPS = (
    ObjectProp.TRIGGER_WAYPOINT, ObjectProp.TRIGGER_EFFECT, ObjectProp.SOCKET, ObjectProp.ICON_ONLY,
    ObjectProp.IGNORE, ObjectProp.ORIGIN, ObjectProp.PIVOT, ObjectProp.MAGNET,
)

def get_meshes_without_material(objects: list[bpy.types.Object]) -> list[str]:
    """names of exported meshes that expect a material but have faces without one (no slot or an empty slot)"""
    missing = []
    for obj in objects:
        if obj.type != EXPORTABLE_OBJECT_MESH or obj.data is None or _only_in_attachments(obj):
            continue
        if any(getattr(obj, prop, False) for prop in _MATERIAL_FREE_PROPS):
            continue
        if len(obj.data.polygons) == 0:
            continue
        slots = obj.material_slots
        if len(slots) == 0:
            missing.append(obj.name)
            continue
        used = {p.material_index for p in obj.data.polygons}
        # an index past the last slot falls back to the last slot in Blender
        if any(slots[min(i, len(slots) - 1)].material is None for i in used):
            missing.append(obj.name)
    return sorted(missing)


def _fix_uv_layers_name(objects: list[bpy.types.Object]) -> None:
    for obj in objects:
        if obj.type == EXPORTABLE_OBJECT_MESH and\
        not getattr(obj, ObjectProp.IGNORE, False) and \
        not getattr(obj, ObjectProp.SOCKET, False) and \
        not getattr(obj, ObjectProp.TRIGGER_EFFECT, False) and \
        not getattr(obj, ObjectProp.TRIGGER_WAYPOINT, False) and \
        not getattr(obj, ObjectProp.INVISIBLE, False) and \
        not getattr(obj, ObjectProp.ICON_ONLY, False) and \
        len(obj.material_slots.keys()) > 0:
            # fix short names and check if both BaseMaterial & LightMap exists.
            # Blender 5: renaming a UV map to a name another one has DELETES that other map (no ".001"), and a
            # wrapper held across it reads freed memory (UnicodeDecodeError). So work on a name snapshot, fetch
            # layers by name, and never rename onto a taken name: the first map that claims a name keeps it.
            uv_layers = obj.data.uv_layers
            taken = [uv.name for uv in uv_layers]

            def _claim(old: str, new: str) -> None:
                if new not in taken:
                    uv_layers[old].name = new
                    taken[taken.index(old)] = new

            for name in list(taken):                     # explicit short names first ...
                if name in (UV_LAYER_NAME_BASEMATERIAL, UV_LAYER_NAME_LIGHTMAP):
                    continue
                if name.lower().startswith(("base", "bm")):
                    _claim(name, UV_LAYER_NAME_BASEMATERIAL)
                elif name.lower().startswith(("light", "lm")):
                    _claim(name, UV_LAYER_NAME_LIGHTMAP)
            for name in list(taken):                     # ... then Blender's default "UVMap" as base material
                if name.startswith("UVMap"):
                    _claim(name, UV_LAYER_NAME_BASEMATERIAL)

            has_basematerial = UV_LAYER_NAME_BASEMATERIAL in taken
            has_lightmap = UV_LAYER_NAME_LIGHTMAP in taken

            # create BaseMaterial & LightMap if they don't exist
            if not has_basematerial:
                obj.data.uv_layers.new(name=UV_LAYER_NAME_BASEMATERIAL, do_init=True)
                
            # tree meshes: UV maps are positional (2nd = lightmap for bark, per-card data for leaves, 3rd extra);
            # leaf cards get no lightmap, and an added map must not push the data maps out of place
            from .FunctionsV2 import get_object_tree_model
            from ..properties.AssetProperties import is_leaf_mesh
            if get_object_tree_model(obj) is not None and (is_leaf_mesh(obj) or len(obj.data.uv_layers) > 1):
                continue

            if not has_lightmap:
                obj.data.uv_layers.new(name=UV_LAYER_NAME_LIGHTMAP,     do_init=True)


def sync_name_and_properties():
    sync_object_properties_with_names()
    sync_collection_properties_with_names()

def _is_moved_by_parent(obj: bpy.types.Object, moved: set[int]) -> bool:
    """an object above it is moved with the item (constraints of anything in between hold it in place)"""
    parent = obj.parent
    while parent is not None:
        if parent.as_pointer() in moved:
            return True
        if has_active_constraints(parent):
            return False
        parent = parent.parent
    return False

_PLACEMENT_PROPS = ("location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale")

def _move_collection_to(objects: list[bpy.types.Object]) -> tuple[list[float], Callable[[], None]]:
    """moves the item origin to 0,0,0: (offset, function that puts everything back). Constraints would hold objects in
    place: those get the transform their constraints give them, with the constraints muted meanwhile"""
    offset = get_offset_from_item_origin(objects)
    move = Matrix.Translation(-Vector(offset))
    moved = {o.as_pointer() for o in objects}

    # everything is read before anything changes
    locations: list[tuple[bpy.types.Object, Vector]] = []
    constrained: list[tuple[bpy.types.Object, Matrix]] = []
    for obj in objects:
        carried = _is_moved_by_parent(obj, moved)
        if has_active_constraints(obj):
            parent = parent_matrix(obj)
            if carried:
                parent = move @ parent
            constrained.append((obj, parent.inverted_safe() @ move @ world_matrix(obj)))
        elif obj.parent is None:
            locations.append((obj, obj.location - Vector(offset)))
        elif not carried:      # the parent is not part of the export (a plain empty, a bone)
            locations.append((obj, obj.location - parent_matrix(obj).to_3x3().inverted_safe() @ Vector(offset)))

    before = [(obj, {p: tuple(getattr(obj, p)) for p in _PLACEMENT_PROPS}) for obj, _ in locations + constrained]
    muted = [c for obj, _ in constrained for c in obj.constraints if not c.mute]

    for obj, location in locations:
        obj.location = location
    for constraint in muted:
        constraint.mute = True
    for obj, matrix in constrained:
        obj.matrix_basis = matrix

    def move_back() -> None:
        for obj, values in before:
            for prop, value in values.items():
                setattr(obj, prop, value)
        for constraint in muted:
            constraint.mute = False

    return offset, move_back

class _FbxScene:
    """
    Temporary scene holding only the objects of the item being exported. The fbx exporter evaluates its whole scene and
    walks all instances in it, several times per item: in the user's scene each item costs as much as the file is big.
    """

    def __init__(self):
        self.scene = None

    def _create(self) -> None:
        self.scene = scene = bpy.context.scene.copy()    # a copy keeps unit, frame and render settings
        scene.name = "FBX_SCENE"
        for child in list(scene.collection.children):
            scene.collection.children.unlink(child)
        for obj in list(scene.collection.objects):
            scene.collection.objects.unlink(obj)
        layer = scene.view_layers.new("FBX")             # default settings (no material override, nothing excluded)
        for other in list(scene.view_layers):
            if other != layer:
                scene.view_layers.remove(other)

    def export(self, objects: list[bpy.types.Object], args: dict) -> None:
        if self.scene is None:
            self._create()
        scene, linked = self.scene, self.scene.collection.objects
        objects = [o for o in objects if not o.hide_get() and o.visible_get()]     # as in the user's view layer
        try:
            for obj in objects:
                linked.link(obj)
            with bpy.context.temp_override(scene=scene, view_layer=scene.view_layers[0], selected_objects=objects):
                bpy.ops.export_scene.fbx(**args)
        finally:
            for obj in objects:
                if linked.get(obj.name) == obj:
                    linked.unlink(obj)

    def remove(self) -> None:
        if self.scene is not None:
            bpy.data.scenes.remove(self.scene)


# only in a background export worker (its file is never saved or shown), else the item is exported from the user's scene
_fbx_scene: _FbxScene | None = None


@contextmanager
def _fbx_scene_batch():
    """item fbx files written inside share one temporary scene"""
    from .BackgroundExport import is_worker
    global _fbx_scene
    outer, _fbx_scene = _fbx_scene, _FbxScene() if is_worker() else None
    try:
        yield
    finally:
        if _fbx_scene is not None:
            _fbx_scene.remove()
        _fbx_scene = outer


def _export_item_FBX(item: ExportedItem) -> None:
    """exports fbx, creates filepath if it does not exist"""
    create_folder_if_necessary(item.fbx_path[:item.fbx_path.rfind("/")]) #deletes all after last slash

    tm_props    = get_global_props()
    # objTypes    = tm_props.LI_exportValidTypes.split("_") 
    # objTypes    = {ot for ot in objTypes} #MESH_LIGHT_EMPTY
    exportArgs  = {
        "filepath":             item.fbx_path,
        # "object_types":         objTypes,
        "use_selection":        True,
        "use_custom_props":     True,
        "apply_unit_scale":     False,
        "bake_anim":            False, # required else the active node in multi-export is not exported from 0,0,0. For some reason.
    }

    if is_game_maniaplanet():
        exportArgs["apply_scale_options"] = "FBX_SCALE_UNITS"

    # use_selection: everything selected ends up in the fbx. bpy.ops.object.select_all skips hidden objects,
    # selected hidden objects of other items would be exported into this one -> deselect explicitly
    if _fbx_scene is None:
        for obj in list(bpy.context.view_layer.objects.selected):    # hidden ones included
            obj.select_set(False)

    unsupported_lights, to_export = [], []
    for obj in item.objects:
        if obj.type == EXPORTABLE_OBJECT_LIGHT and obj.data.type not in (LIGHT_TYPE_POINT, LIGHT_TYPE_SPOT):
            unsupported_lights.append(obj.name)   # no config is written for them, the converter would fail
            continue
        if not getattr(obj, ObjectProp.IGNORE, False) and not getattr(obj, ObjectProp.ICON_ONLY, False) and \
        not obj.name.lower().startswith("delete"):
            to_export.append(obj)

    if unsupported_lights:
        show_report_popup("Unsupported lights", (
            f"<{item.name_raw or item.name}>: only point and spot lights are supported, not exported:",
            *(f"  - {n}" for n in unsupported_lights[:12]),
        ))

    if _fbx_scene is not None:
        _fbx_scene.export(to_export, exportArgs)
        return
    for obj in to_export:
        select_obj(obj)
    bpy.ops.export_scene.fbx(**exportArgs) #one argument is optional, so give a modified dict and **unpack

    deselect_all_objects()

_SANITIZED_SCALE_RE = re.compile(
    r"_#SCALE_(?:"
    r"\d+to\d+_x\d+"                    # linear
    r"|_*\d+(?:\.\d+)?(?:_+\d+(?:\.\d+)?)*_*"   # values joined by "_" (tolerates leading/trailing "_")
    r")"
)
def _name_without_scale_sanitized(name):
    """Removes the scale token from an already sanitized collection name."""
    return _SANITIZED_SCALE_RE.sub("", name)

def _replace_file_name(path: str, old: str, new: str) -> str:
    """a folder can have the same name as the item (export names): only the last one is the file"""
    head, found, tail = path.rpartition(old)
    return f"{head}{new}{tail}" if found else path

def _duplicate_scaled(item: ExportedItem) -> list[ExportedItem]:

    if getattr(item.collection, CollectionProp.SCALE_ITEM, False) is False:
        return [item]

    items = []
    scale_mode = getattr(item.collection, CollectionProp.SCALE_MODE, False)
    is_linear = scale_mode == "LINEAR"
    is_values = scale_mode == "VALUES"
    name_with_scale_str = item.name
    name_without_scale_str = _name_without_scale_sanitized(item.name)
    scales = []

    if is_linear:
        scale_from = getattr(item.collection, CollectionProp.SCALE_FROM, 1)
        scale_to = getattr(item.collection, CollectionProp.SCALE_TO, 1)
        scale_factor = getattr(item.collection, CollectionProp.SCALE_FACTOR, 1)
        if scale_from > scale_to:
            scale_from, scale_to = scale_to, scale_from
        scale_factor = max(int(scale_factor), 1)
        # computed per step (no accumulated float error), largest index = scale 1
        for step, index in enumerate(reversed(range(scale_from, scale_to+1))):
            scales.append([index, round(1 - step / scale_factor, 6)])

    if is_values:
        scale_values = getattr(item.collection, CollectionProp.SCALE_VALUES, [])
        for i, scale in enumerate(reversed(scale_values)):
            scales.append([i + 1, round(scale.value / 100, 6)])

    # a scale of 0 or below can't be exported: skip those steps, but never silently
    invalid = [s for s in scales if s[1] <= 0]
    scales = [s for s in scales if s[1] > 0]
    coll_name = item.name_raw or item.name
    if not scales:
        try:
            os.remove(item.fbx_path)
        except OSError:
            pass
        reason = "no scale values set" if is_values and not invalid else "all scales are 0 or below"
        show_report_popup("Invalid scale settings", (
            f"<{coll_name}> skipped: {reason}.",
            "Linear: the factor must be larger than the number of steps (From..To). Values: use values above 0 %.",
        ), icon="ERROR")
        return []
    if invalid:
        show_report_popup("Scale warnings", (
            f"<{coll_name}>: {len(invalid)} scale step(s) are 0 or below and were not exported:",
            *(f"  - #{idx}: {s * 100:g} %" for idx, s in invalid[:8]),
            "Linear: increase the factor or reduce From..To. Values: use values above 0 %.",
        ))

    for scaleT in scales:
        scale = scaleT[1]
        index = scaleT[0]
        new_item = copy(item)
        new_item.scale = scale
        new_item.name = f"{name_without_scale_str}_#{index}"
        new_item.r_path = _replace_file_name(item.r_path, name_with_scale_str, new_item.name)
        new_item.fbx_path = _replace_file_name(item.fbx_path, name_with_scale_str, new_item.name)
        new_item.icon_path = _replace_file_name(item.icon_path, name_with_scale_str, new_item.name)
        new_item.item_path = _replace_file_name(item.item_path, name_with_scale_str, new_item.name)

        debug(f"create new file: {new_item.fbx_path}")
        copyfile(item.fbx_path, new_item.fbx_path)
        try:
            copyfile(item.icon_path, new_item.icon_path)
        except FileNotFoundError:
            pass

        items.append(new_item)
    
    debug(f"remove original: {item.fbx_path}")
    os.remove(item.fbx_path) # rm original

    return items
