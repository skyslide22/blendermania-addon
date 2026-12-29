import bpy
import bmesh
from bpy.props import StringProperty
from ..utils.Constants import UV_LAYER_NAME_LIGHTMAP
from ..properties.PropertyIdentifiers import CollectionProp

from ..utils.FunctionsV2 import is_editor_object_mode, get_item_collections_from_selected, get_active_item_collection, save_blend_file, show_report_popup
from ..utils.ItemsExportV2 import export_and_convert
from ..utils.CustomImporter import plan_item
from ..utils.InstanceSource import SourceDialogMixin
from ..ui.widgets.progress import ProgressTaskMixin, draw_task_status, sub_progress



class OT_ITEMS_analyze_groups(ProgressTaskMixin, bpy.types.Operator):
    bl_idname = "view3d.analyze_groups"
    bl_label = "Analyze Groups"
    bl_options = {"REGISTER", "UNDO"}

    task_title = "Analyzing groups"

    @classmethod
    def poll(cls, context):
        # super().poll() keeps the "disabled while running" behaviour
        return super().poll(context) and is_editor_object_mode()

    # ---------- validation: runs before anything is shown ----------
    def task_prepare(self, context):
        if not save_blend_file():
            show_report_popup("FILE NOT SAVED!", ["Save your blend file!"], "ERROR")
            return False

        collections = get_item_collections_from_selected(context)
        if not collections:
            show_report_popup("Nothing to analyze", ["Select a collection first"], "ERROR")
            return False

        self._collections = collections
        self._total = 0
        self._analyzed = 0
        self._failed = []
        return True

    # ---------- the work ----------
    def task_steps(self, context):
        # Shown first, so it is on screen while the (slow) export runs on the next tick
        yield 0.0, f"Exporting FBX for {len(self._collections)} collection(s)..."

        # exports fbx only (no icon, no gbx)
        items = export_and_convert(collections=self._collections, plan_only=True)
        self._collections = None
        if not items:
            return  # task_finished reports "nothing exported"

        self._total = len(items)
        for i, item in enumerate(items):
            # export gets the first 40% of the bar, planning the rest
            yield 0.4 + 0.6 * (i / self._total), f"Planning {item.name} ({i + 1}/{self._total})"

            plan = plan_item(item)
            if plan is None:
                self._failed.append(item.name)
                continue
            apply_plan(context.scene, item.name_raw, plan, item.collection)
            # shared parts are own files: their groups are not in the item plan, plan each part on its own
            for source, work_fbx in (item.part_work or {}).values():
                part_plan = plan_shared_part(work_fbx)
                if part_plan is None:
                    self._failed.append(f"{item.name}: shared part {source.name}")
                    continue
                apply_plan(context.scene, item.name_raw, part_plan, item.collection, shared_part=source)
            self._analyzed += 1

        yield 1.0, "Done"

    # ---------- after cleanup: popups and the result message ----------
    def task_finished(self, context):
        if self._failed:
            show_report_popup(
                "Plan failed",
                [f"<{name}> could not be analyzed" for name in self._failed],
                "ERROR",
            )

        if self._total == 0:
            self.set_result('WARNING', "Nothing was exported")
        elif self._failed:
            self.set_result(
                'WARNING',
                f"Analyzed {self._analyzed}/{self._total} items ({len(self._failed)} failed)",
            )
        else:
            self.set_result('INFO', f"Analyzed {self._analyzed} items")

def _get(d: dict, key: str, default=None):
    """json from dotnet may be PascalCase or camelCase"""
    return d.get(key, d.get(key[:1].lower() + key[1:], default))


def plan_shared_part(work_fbx: str) -> dict | None:
    """plan of a shared part from its work fbx + config (written when the part was built)"""
    import os, json
    from ..utils.Dotnet import run_plan_fbx_to_gbx, ItemModel, OptimizationOptions
    from ..utils.FunctionsV2 import get_global_props
    if not work_fbx or not os.path.isfile(work_fbx) or not os.path.isfile(work_fbx[:-4] + ".json"):
        return None
    res = run_plan_fbx_to_gbx(
        fbx_path=work_fbx,
        material_library_path=get_global_props().ST_materialLibPath,
        item_output_path=work_fbx[:-4] + ".Item.Gbx",   # nothing is written, the planner only needs a path
        icon_path="",
        target=ItemModel.Prefab,
        optimization=OptimizationOptions.PreferNadeoImporterStructure,
    )
    if not res.success:
        return None
    return json.loads(res.stdout)


def _part_node_object(original: str, shared_part) -> str:
    """nodes of a shared mesh part come from a temporary copy (<name>_Part): show the object it was copied from"""
    if shared_part is not None and shared_part.kind == "MESH" and bpy.data.objects.get(original) is None:
        return shared_part.example.name
    return original


def _split_dupli_name(name: str) -> tuple[str, str] | None:
    """fbx node of a collection instance: '<instance>|<object>|Dupli|<id>' -> (instance, object), else None.
    Nested instances are flattened by the fbx exporter: <instance> is always the empty in the item."""
    parts = name.split("|")
    if len(parts) >= 3 and parts[2] == "Dupli":
        return parts[0], parts[1]
    return None


def _item_object_lookup(collection: bpy.types.Collection) -> dict[str, bpy.types.Object]:
    """name -> object for the item's objects and the objects inside collections it instances (nested included).
    Preferred over bpy.data.objects.get: names repeat across libraries (linked collections, phase copies)."""
    from ..utils.FunctionsV2 import get_instanced_collections
    objs = list(collection.all_objects)
    lookup = {o.name: o for o in objs}
    for col in get_instanced_collections(objs):
        for o in col.all_objects:
            lookup.setdefault(o.name, o)
    return lookup


def apply_plan(scene, item_name: str, plan: dict, collection: bpy.types.Collection, shared_part=None) -> None:
    # FbxGbxPlanReport { Version, Groups: [ { Key, Type, OriginalGroupId, LodDistances, Nodes: [ { Name, LodIndices } ] } ] }
    # shared_part: plan of a part the item uses, appended to the item's groups
    from ..utils.FunctionsV2 import is_collection_instance
    plan_prop = getattr(collection, CollectionProp.ANALYZED_FBXGBX_PLAN)
    if shared_part is None:
        plan_prop.groups.clear()
    lookup = _item_object_lookup(collection)


    for group in _get(plan, "Groups", []):
        group_prop = plan_prop.groups.add()
        group_prop.key = _get(group, "Key", "")
        group_prop.group_type = _get(group, "Type", "")
        group_prop.shared_part = shared_part.name if shared_part is not None else ""
        #group_prop.original_group_id = _get(group, "OriginalGroupId", "")
        lods = _get(group, "LodDistances", [])
        if isinstance(lods, list):
            group_prop.lod_distances = ", ".join(str(d) for d in lods)

        group_prop.nodes.clear()

        # lightmap size of the group: a float when overridden, None otherwise
        group_lightmap = _get(group, "LightmapSize")
        if isinstance(group_lightmap, (int, float)) and not isinstance(group_lightmap, bool):
            group_prop.override_lightmap_size = True
            group_prop.lightmap_size = float(group_lightmap)
        else:
            group_prop.override_lightmap_size = False

        for node in _get(group, "Nodes", []):
            node_prop = group_prop.nodes.add()
            node_prop.name = _get(node, "Name", "")
            # nodes created from collection instances only exist in the fbx, OriginalNode is the blender object they
            # come from (planners without OriginalNode: the object name is part of the fbx dupli name)
            dupli = _split_dupli_name(node_prop.name)
            original = _get(node, "OriginalNode") or (dupli[1] if dupli else node_prop.name)
            node_prop.original_node = _part_node_object(original, shared_part)
            node_prop.obj = lookup.get(node_prop.original_node) or bpy.data.objects.get(node_prop.original_node)
            instance = (lookup.get(dupli[0]) or bpy.data.objects.get(dupli[0])) if dupli else None
            node_prop.instance_obj = instance if instance is not None and is_collection_instance(instance) else None
            node_prop.uv_shared_count = 0
            lod_distances = _get(node, "LodIndices", [])
            if isinstance(lod_distances, list):
                node_prop.lod_indices = ", ".join(str(d) for d in lod_distances)


    plan_prop.is_valid = True
    plan_prop.is_stale = False


        # nodes = [_get(n, "Name") for n in _get(group, "Nodes", [])]
        # print(f"[plan] {item_name}: group={_get(group, 'Key')} type={_get(group, 'Type')} lods={_get(group, 'LodDistances')} nodes={nodes}")
        # # TODO: map nodes to blender objects/collections and write properties



class OT_ITEMS_info_tip(bpy.types.Operator):
    """a label with a tooltip (plain labels have none): draw it with emboss=False, the click does nothing"""
    bl_idname = "view3d.tm_info_tip"
    bl_label = "Info"
    bl_options = {"INTERNAL"}

    tip: StringProperty()

    @classmethod
    def description(cls, context, properties):
        return properties.tip

    def execute(self, context):
        return {"CANCELLED"}


class OT_ITEMS_analyze_uv_overlaps(ProgressTaskMixin, bpy.types.Operator):
    bl_idname = "view3d.analyze_uv_overlaps"
    bl_label = "Analyze UV Overlaps"
    bl_options = {"REGISTER", "UNDO"}

    task_title = "Analyzing UV overlaps"
    task_time_budget = 0.05      # new: ~50 ms of work per tick, then redraw

    collection_name: bpy.props.StringProperty(name="Collection Name", default="")
    group_index: bpy.props.IntProperty(name="Group Index", default=-1)

    # ---------- validation: runs before anything is shown ----------
    def task_prepare(self, context):
        if not save_blend_file():
            show_report_popup("FILE NOT SAVED!", ["Save your blend file!"], "ERROR")
            return False

        coll = bpy.data.collections.get(self.collection_name)
        if coll is None:
            self.report({'ERROR'}, "Collection not found")
            return False

        count = len(getattr(coll, CollectionProp.ANALYZED_FBXGBX_PLAN).groups)
        if self.group_index < 0:
            self._indices = list(range(count))
        else:
            self._indices = [self.group_index] if self.group_index < count else []

        if not self._indices:
            self.report({'ERROR'}, "No groups found in the plan")
            return False

        # per-run accumulators
        self._skipped = []
        self._shared = []
        self._last_overlaps = None
        self._checked = 0
        self._with_overlap = 0
        self._total_faces = 0
        return True

    # ---------- the work: one group per step ----------
    def task_steps(self, context):
        from ..utils.UV_Overlap import find_uv_overlaps_steps

        total = len(self._indices)
        for n, gi in enumerate(self._indices):
            # shown BEFORE the heavy call, so it's on screen while the group is processed
            yield (n + 0.01) / total, f"Group {gi + 1} ({n + 1}/{total})"

            # re-fetch by name/index every step; don't hold RNA references across yields
            coll = bpy.data.collections.get(self.collection_name)
            if coll is None:
                return
            plan_prop = getattr(coll, CollectionProp.ANALYZED_FBXGBX_PLAN)
            if gi >= len(plan_prop.groups):
                continue
            group_prop = plan_prop.groups[gi]

            # nodes of collection instances point to the object inside the instanced collection: each object is
            # checked once, an object used by several nodes of one group (instanced more than once into the same
            # lightmap group) has the same lightmap uvs in every copy, a full overlap of its own
            uses: dict[str, list] = {}   # object name -> [object, number of nodes]
            for node in group_prop.nodes:
                if node.obj is not None and node.obj.type == 'MESH':
                    uses.setdefault(node.obj.name, [node.obj, 0])[1] += 1
            objs = [o for o, _ in uses.values()]

            overlaps, skipped = yield from sub_progress(
                find_uv_overlaps_steps(objs, layer_name=UV_LAYER_NAME_LIGHTMAP),
                base=n / total, span=1 / total,
                prefix=f"Group {gi + 1}/{total}: ",
            )
            self._skipped.extend(skipped)

            shared = {name: (o, count) for name, (o, count) in uses.items() if count > 1 and name not in skipped}
            shared_faces = sum(len(o.data.polygons) * (count - 1) for o, count in shared.values())
            overlap_count = len(overlaps) + shared_faces

            group_prop.has_uv_overlap = overlap_count > 0
            group_prop.num_uv_overlap_faces = overlap_count
            group_prop.uv_shared_sources = ", ".join(f"{name} x{count}" for name, (_, count) in shared.items())
            for name, (_, count) in shared.items():
                self._shared.append(f"Group {gi + 1}: <{name}> is instanced {count} times in the same lightmap group "
                                    "(the copies share its lightmap uvs)")

            overlapping_objects = {
                obj_name
                for overlap in overlaps
                for obj_name, face_idx in overlap
            } | set(shared)
            for node in group_prop.nodes:
                node.has_uv_overlap = (
                    node.obj is not None and node.obj.name in overlapping_objects
                )
                node.uv_shared_count = shared[node.obj.name][1] if node.obj is not None and node.obj.name in shared else 0

            self._checked += 1
            if overlap_count > 0:
                self._with_overlap += 1
                self._total_faces += overlap_count
                if self.group_index >= 0:
                    # selection happens at the end: faces of overlap pairs + all faces of shared objects
                    face_map = {}
                    for (obj_a, face_a), (obj_b, face_b) in overlaps:
                        face_map.setdefault(obj_a, set()).add(face_a)
                        face_map.setdefault(obj_b, set()).add(face_b)
                    for name, (o, _) in shared.items():
                        face_map.setdefault(name, set()).update(range(len(o.data.polygons)))
                    self._last_overlaps = face_map

        yield 1.0, "Done"

    # ---------- after cleanup: popups, selection, result message ----------
    def task_finished(self, context):
        if self._skipped:
            names = sorted(set(self._skipped))
            show_report_popup("UV check", [f"No UVs on: {', '.join(names)}"], "ERROR")
        if self._shared:
            show_report_popup("Shared lightmap UVs", self._shared, "ERROR")

        if self._last_overlaps:
            self.select_overlapping_faces(context, self._last_overlaps)

        if self._with_overlap == 0:
            self.set_result('INFO', f"No UV overlaps ({self._checked} groups checked)")
        else:
            self.set_result(
                'WARNING',
                f"UV overlaps in {self._with_overlap}/{self._checked} groups "
                f"({self._total_faces} faces)",
            )

    def select_overlapping_faces(self, context, face_map):
        """face_map: object name -> face indices to select"""
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        bpy.ops.object.select_all(action='DESELECT')

        selected_objects = []
        for obj_name, indices in face_map.items():
            obj = bpy.data.objects.get(obj_name)
            if not obj or obj.type != 'MESH':
                continue
            # objects of instanced collections often live in an excluded collection: not selectable
            if obj.name not in context.view_layer.objects or not obj.visible_get():
                continue
            obj.select_set(True)
            selected_objects.append(obj)
            for poly in obj.data.polygons:
                poly.select = poly.index in indices

        if not selected_objects:
            return

        context.view_layer.objects.active = selected_objects[0]
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_mode(type='FACE')


class TM_OT_select_all_uvs(SourceDialogMixin, bpy.types.Operator):
    bl_idname = "tm.select_all_uvs"
    bl_label = "Select All UVs"
    bl_description = ("Select all faces/UVs of the node on the chosen UV layer. "
                      "Other nodes of the group stay visible in the UV editor but unselected. "
                      "Meshes of collection instances: opens their source collection")
    bl_options = {'REGISTER', 'UNDO'}

    node_name: StringProperty(name="Node", default="")
    layer_name: StringProperty(name="UV Layer", default="")
    keep_visible: StringProperty(name="Keep Visible", default="")

    def source_meshes(self, context):
        names = [self.node_name] + [n.strip() for n in self.keep_visible.split(",")]
        return [o for o in map(bpy.data.objects.get, dict.fromkeys(n for n in names if n)) if o is not None]

    def run(self, context):
        target = bpy.data.objects.get(self.node_name) if self.node_name else context.active_object
        if target is None or target.type != 'MESH':
            self.report({'ERROR'}, "Node is not a mesh")
            return {'CANCELLED'}
        if target.name not in context.view_layer.objects or not target.visible_get():
            self.report({'WARNING'}, f"<{target.name}> is hidden or not in the view layer: "
                                     "show it to edit its lightmap uvs")
            return {'CANCELLED'}

        # objects in the edit session: target + the ones that should stay visible
        names = [n.strip() for n in self.keep_visible.split(",") if n.strip()]
        objs = [target]
        for n in names:
            o = bpy.data.objects.get(n)
            if (o is not None and o.type == 'MESH' and o not in objs and o.name in context.view_layer.objects
                    and o.visible_get()):
                objs.append(o)

        # 1) leave whatever mode we are in, so selection can change cleanly
        if context.object is not None and context.object.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        # 2) select exactly these objects, the target is active
        for o in context.view_layer.objects:
            o.select_set(False)
        for o in objs:
            o.select_set(True)
        context.view_layer.objects.active = target

        # 3) UV layer: the target must have it, the others get it if they do
        if self.layer_name:
            if target.data.uv_layers.get(self.layer_name) is None:
                self.report({'WARNING'}, f"<{target.name}> has no UV layer '{self.layer_name}'")
                return {'CANCELLED'}
            for o in objs:
                layer = o.data.uv_layers.get(self.layer_name)
                if layer is not None:
                    o.data.uv_layers.active = layer
        elif target.data.uv_layers.active is None:
            self.report({'WARNING'}, f"<{target.name}> has no UV layer")
            return {'CANCELLED'}

        # 4) multi-object edit mode, face select, UV sync on:
        #    unselected faces of the other nodes stay visible in the UV editor
        bpy.ops.object.mode_set(mode='EDIT')
        ts = context.tool_settings
        ts.mesh_select_mode = (False, False, True)
        if hasattr(ts, "use_uv_select_sync"):
            ts.use_uv_select_sync = True
        else:
            self.report({'INFO'}, "Enable UV Sync Selection in the UV editor to see the other nodes")

        # 5) select all faces of the target only
        for o in objs:
            me = o.data
            bm = bmesh.from_edit_mesh(me)             # live edit data, do NOT free
            select = (o == target)
            for f in bm.faces:
                f.select_set(select and not f.hide)
            bm.select_flush_mode()
            bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)

        for window in context.window_manager.windows:
            for area in window.screen.areas:
                if area.type in {'IMAGE_EDITOR', 'VIEW_3D'}:
                    area.tag_redraw()
        return {'FINISHED'}
    