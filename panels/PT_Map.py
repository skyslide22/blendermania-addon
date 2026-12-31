"""Map panel content (utils/maps): map collection, placing items, export settings, the selected placement.

The Map panel (PT_Map_Manipulate.PT_UIMapManipulation) draws draw_map_main; Export and Selected Placement are its
sub panels (the Mediatracker and Helper sub panels stay).
"""
import os

import bpy

from ..properties.MapProperties import MAP_WRITE_NEW_FILE
from ..properties.PropertyIdentifiers import CollectionProp, ObjectProp
from ..ui.widgets.path_field import draw_path_field
from ..utils.Constants import PANEL_CLASS_COMMON_DEFAULT_PROPS
from ..utils.FunctionsV2 import (
    get_item_root, get_map_collection_of, is_collection_hierarchy_ignored, is_collection_instance, is_map_collection,
)
from ..utils.maps.params import PLACEMENT_PARAMS
from ..utils.Wiki import is_extended_active

PARENT_PANEL = "TM_PT_Map_Manipulate"


def _map_col(context):
    """map collection of the scene; None in the Legacy workflow (it keeps the old map export)"""
    if not is_extended_active():
        return None
    col = context.scene.tm_map_collection
    return col if is_map_collection(col) else None


_placement_cache = [None, 0.0, None]


def selected_placement(context, map_col):
    """(settings owner, label, is one-time item) of the active object's placement in map_col, or None.
    Memoized for a moment: poll, header and draw ask on every redraw (the preview redraws the sidebar each frame)
    and every parent lookup scans all collections, which is slow in big maps."""
    import time
    obj = context.view_layer.objects.active
    if obj is None or map_col is None:
        return None
    key = (obj.as_pointer(), map_col.as_pointer())      # users_collection is a slow scan: only on a miss
    now = time.monotonic()
    if _placement_cache[0] == key and now - _placement_cache[1] <= 0.25:
        result = _placement_cache[2]
        try:
            if result is None or result[0].name is not None:
                return result
        except ReferenceError:
            pass
    result = _selected_placement(obj, map_col, context)
    _placement_cache[:] = [key, now, result]
    return result


def _selected_placement(obj, map_col, context):
    users = obj.users_collection
    if not users:
        return None
    col = users[0]
    if get_map_collection_of(col) != map_col or is_collection_hierarchy_ignored(col):
        return None   # helper collections (reference, blocks, MediaTracker) hold no placements
    if is_collection_instance(obj) and (col == map_col or get_item_root(col, context.scene) == map_col):
        return obj, obj.name, False
    root = get_item_root(col, context.scene)
    if root is not None and root != map_col:
        return root, root.name, True
    return None


def _draw_map_mod_row(layout, map_file: str) -> None:
    """texture mod of the map: Import Mod (asks, downloads to Skins/Stadium/Mod, selects it in Texture Mods)"""
    from ..utils.TextureMods import current_download, map_mod
    job = current_download()
    if job is not None and not job.finished:
        from ..operators.OT_TextureMods import draw_mod_download_status
        draw_mod_download_status(layout)
        return
    mod = map_mod(map_file, read=False)              # None: not read yet (read on click)
    if mod == {}:
        return                                       # map without texture mod
    row = layout.row(align=True)
    text = f"Import Mod: {mod['FileName']}" if mod else "Import Mod"
    row.operator("tm.texture_mod_download", text=text, icon="TEXTURE").source = "MAP"


def draw_map_main(layout, context) -> None:
    scene = context.scene
    row = layout.row(align=True)
    row.prop(scene, "tm_map_collection", text="")
    row.operator("tm.map_new_collection", text="", icon="ADD")
    row.operator("tm.map_import", text="", icon="IMPORT")
    from ..operators.OT_Map import MAP_LOAD_TASK_KEY
    from ..ui.widgets.progress import draw_task_status
    draw_task_status(layout, MAP_LOAD_TASK_KEY)
    map_col = _map_col(context)
    if map_col is None:
        layout.label(text="Select or create a map collection", icon="INFO")
        return
    settings = getattr(map_col, CollectionProp.MAP_SETTINGS)
    row = layout.row(align=True)
    row.alert = not settings.map_file
    draw_path_field(row, settings, "map_file", "MAPS", glob="*.Map.Gbx;*.map.gbx", text="")
    row.operator("tm.map_update", text="", icon="IMPORT")
    _draw_map_mod_row(layout, settings.map_file)

    row = layout.row(align=True)
    row.scale_y = 1.3
    row.operator("tm.map_place_item", icon="ADD")
    row.operator("tm.map_duplicate_placement", text="", icon="DUPLICATE")
    row.operator("tm.map_refresh_items", text="", icon="FILE_REFRESH")
    row = layout.row(align=True)
    row.operator("tm.map_load_context", text="Blocks", icon="MESH_GRID").what = "BLOCKS"
    row.operator("tm.map_load_context", text="MediaTracker", icon="SEQUENCE").what = "CLIPS"
    row.prop(settings, "show_stadium", text="", icon="WORLD", toggle=True)
    row.operator("tm.map_real_meshes", text="", icon="SHADING_SOLID", depress=settings.real_meshes)
    from ..utils.maps.sources import item_info_reader_progress
    progress = item_info_reader_progress()
    if progress:
        row = layout.row(align=True)
        row.label(text=f"Reading item files {progress[0]}/{progress[1]}", icon="SORTTIME")
        row.operator("tm.map_stop_reading_items", text="", icon="CANCEL")


class TM_UL_MapPalette(bpy.types.UIList):
    """map item list: click an item to place it with the mouse"""
    bl_idname = "TM_UL_MapPalette"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0):
        from ..operators.OT_Map import _KIND_ICONS
        row = layout.row(align=True)
        kw = {"icon_value": item.icon} if item.icon else {"icon": _KIND_ICONS.get(item.kind, "OBJECT_DATA")}
        row.operator("tm.map_palette_place", text=item.name, emboss=False, **kw).item = item.ident
        if item.folder:
            sub = row.row()
            sub.alignment = "RIGHT"
            sub.enabled = False
            sub.label(text=item.folder.replace("\\", "/").rsplit("/", 1)[-1])

    def draw_filter(self, context, layout):
        pass                                         # search + source are drawn above the list

    def filter_items(self, context, data, propname):
        from ..operators.OT_Map import palette_flags
        return palette_flags(context, self.bitflag_filter_item), []


class TM_PT_MapItems(bpy.types.Panel):
    bl_label = "Items"
    bl_idname = "TM_PT_MapItems"
    bl_parent_id = PARENT_PANEL
    bl_order = 0
    locals().update(PANEL_CLASS_COMMON_DEFAULT_PROPS)

    @classmethod
    def poll(cls, context):
        return _map_col(context) is not None

    def draw(self, context):
        from ..operators.OT_Map import palette_count
        layout = self.layout
        wm = context.window_manager
        settings = getattr(_map_col(context), CollectionProp.MAP_SETTINGS)
        if not len(wm.tm_map_palette):
            layout.operator("tm.map_palette_refresh", icon="FILE_REFRESH")
            return
        row = layout.row(align=True)
        row.prop(wm, "tm_map_palette_search", text="", icon="VIEWZOOM")
        row.operator("tm.map_palette_refresh", text="", icon="FILE_REFRESH")
        row = layout.row(align=True)
        row.prop(wm, "tm_map_palette_kind", text="")
        row.prop(settings, "place_grid")
        layout.template_list("TM_UL_MapPalette", "", wm, "tm_map_palette", wm, "tm_map_palette_index", rows=12)
        shown = palette_count(context)
        layout.label(text=f"{shown} of {len(wm.tm_map_palette)} items", icon="INFO")


class TM_PT_MapExport(bpy.types.Panel):
    bl_label = "Export"
    bl_idname = "TM_PT_MapExport"
    bl_parent_id = PARENT_PANEL
    bl_order = 3
    locals().update(PANEL_CLASS_COMMON_DEFAULT_PROPS)

    @classmethod
    def poll(cls, context):
        return _map_col(context) is not None

    def draw(self, context):
        layout = self.layout
        map_col = _map_col(context)
        settings = getattr(map_col, CollectionProp.MAP_SETTINGS)

        col = layout.column(align=True)
        col.prop(settings, "items_mode", expand=True)
        row = col.row(align=True)
        row.prop(settings, "write_mode", expand=True)
        if settings.write_mode == MAP_WRITE_NEW_FILE:
            col.prop(settings, "suffix")

        sub = layout.column(align=True)
        sub.prop(settings, "embed_one_time")
        sub.prop(settings, "embed_custom")
        for prop in ("one_time_folder", "item_files_folder", "origin_offset"):   # sidebar too narrow for split labels
            col = layout.column(align=True)
            col.label(text=settings.bl_rna.properties[prop].name)
            col.prop(settings, prop, text="")

        row = layout.row(align=True)
        row.operator("tm.map_check", text="Check", icon="CHECKMARK")
        row.operator("tm.map_export_missing", text="Export Missing", icon="EXPORT")
        row = layout.row()
        row.scale_y = 1.4
        row.operator("tm.map_export", icon="EXPORT").collection_name = map_col.name
        if settings.last_report:
            layout.label(text=settings.last_report, icon="INFO")
        if settings.last_embeditems:
            _draw_needs_embeditems(layout, settings.last_embeditems.split("|"))


def _draw_needs_embeditems(layout, items: list[str]) -> None:
    """items of the last export that won't load from the map as embedded by us (utils/maps/export.py)"""
    from ..utils.maps.export import EMBEDITEMS_URL
    box = layout.box()
    col = box.column(align=True)
    col.alert = True
    col.label(text=f"{len(items)} item(s) need EmbedItems", icon="ERROR")
    col.alert = False
    col.label(text="They use files outside their own folder")
    col.label(text="(shared parts, library textures, ...),")
    col.label(text="which the game doesn't load from a map.")
    for name in items[:6]:
        col.label(text=name, icon="DOT")
    if len(items) > 6:
        col.label(text=f"... and {len(items) - 6} more")
    box.operator("wm.url_open", text="Get EmbedItems", icon="URL").url = EMBEDITEMS_URL


def item_of_owner(owner):
    from ..utils.maps.phase import item_of
    return item_of(getattr(owner, "instance_collection", None))


def draw_placement_params(layout, group, item) -> None:
    """placement options from the registry (utils/maps/params.py), grouped; waypoint tag shown for waypoints"""
    from ..utils.maps.params import param_shown, placement_waypoint_type, waypoint_tag
    col = layout.column()
    groups: dict[str, list] = {}
    for p in PLACEMENT_PARAMS:
        if param_shown(p, item, group):
            groups.setdefault(p.group, []).append(p)
    for p in groups.pop("", []):
        col.prop(group, p.prop)
    waypoint = placement_waypoint_type(item, group)
    if waypoint != "None":
        col.label(text=f"Waypoint: {waypoint}  ·  written as {waypoint_tag(item, group)}", icon="MARKER_HLT")
    for name, params in groups.items():
        box = layout.box()
        box.label(text=name)
        sub = box.column(align=True)
        for p in params:
            sub.prop(group, p.prop)


def _draw_edit_item(layout, context, item) -> None:
    """Open Source Blend / Edit Here / Edit All (utils/maps/editing.py); a disabled row says why"""
    from ..utils.maps.editing import edit_all_reason, edit_source, placements_of, source_blend
    map_col = _map_col(context)
    col = layout.column(align=True)
    blend, why_no_blend = source_blend(item)
    row = col.row(align=True)
    row.enabled = bool(blend)
    row.operator("tm.map_open_source_blend", icon="FILE_BLEND")
    if not blend:
        col.label(text=why_no_blend, icon="INFO")
    reason = edit_source(item)[1]
    row = col.row(align=True)
    row.enabled = not reason
    row.operator("tm.map_edit_item", text="Edit Here", icon="GREASEPENCIL").all_placements = False
    reason_all = reason or edit_all_reason(map_col, item)
    sub = row.row(align=True)
    sub.enabled = not reason_all
    count = len(placements_of(map_col, item)) if not reason_all else 0
    sub.operator("tm.map_edit_item", text=f"Edit All ({count})" if count else "Edit All",
                 icon="MOD_INSTANCE").all_placements = True
    if reason_all:
        col.label(text=reason_all, icon="INFO")


class TM_PT_MapSelectedPlacement(bpy.types.Panel):
    bl_label = "Selected Placement"
    bl_idname = "TM_PT_MapSelectedPlacement"
    bl_parent_id = PARENT_PANEL
    bl_order = 1
    locals().update(PANEL_CLASS_COMMON_DEFAULT_PROPS)

    @classmethod
    def poll(cls, context):
        return selected_placement(context, _map_col(context)) is not None

    def draw_header(self, context):
        placement = selected_placement(context, _map_col(context))
        if placement:
            self.layout.label(text="", icon="OUTLINER_COLLECTION" if placement[2] else "OUTLINER_OB_GROUP_INSTANCE")

    def draw(self, context):
        from ..utils.maps.proxies import is_proxy
        from ..utils.maps.walk import exported_item, item_file_exists
        layout = self.layout
        owner, label, one_time = selected_placement(context, _map_col(context))
        is_object = isinstance(owner, bpy.types.Object)
        group = getattr(owner, ObjectProp.MAP_PLACEMENT if is_object else CollectionProp.MAP_PLACEMENT)

        box = layout.box()
        col = box.column(align=True)
        if one_time:
            col.label(text=f"One-time item: {label}")
            col.prop(group, "place_original")
        else:
            from ..utils.maps.phase import item_of
            item = item_of(owner.instance_collection)
            kind = "Item file" if is_proxy(item) else (
                f"Linked from {os.path.basename(item.library.filepath)}" if item.library else "Item of this file")
            col.label(text=f"{item.name}  ·  {kind}")
            found = exported_item(item)
            if found is None:
                col.label(text="Not exported yet", icon="ERROR")
            elif not item_file_exists(found[0]):
                col.label(text=f"Missing: Items/{found[0]}", icon="ERROR")
            else:
                col.label(text=f"Items/{found[0]}")
            if is_proxy(item):
                row = box.row(align=True)
                row.prop(item, CollectionProp.MAP_PROXY_STYLE, text="")
                if getattr(item, CollectionProp.MAP_PROXY) == "ITEM_FILE":
                    row.prop(item, CollectionProp.MAP_PROXY_REAL, text="Real Mesh", toggle=True)
            row = box.row(align=True)
            op = row.operator("tm.map_place_item", text="Change Item", icon="FILE_REFRESH")
            op.replace = True
            _draw_edit_item(box, context, item)

        draw_placement_params(layout, group, owner if one_time else item_of_owner(owner))
        if is_object:
            layout.operator("tm.map_copy_placement_settings", icon="PASTEDOWN")


class TM_PT_MapTrigger(bpy.types.Panel):
    bl_label = "MediaTracker Trigger"
    bl_idname = "TM_PT_MapTrigger"
    bl_parent_id = PARENT_PANEL
    bl_order = 2
    locals().update(PANEL_CLASS_COMMON_DEFAULT_PROPS)

    @classmethod
    def poll(cls, context):
        from ..utils.maps.mediatracker import clip_of_object
        obj = context.view_layer.objects.active
        return _map_col(context) is not None and obj is not None and clip_of_object(obj) is not None

    def draw(self, context):
        from ..utils.maps.mediatracker import (
            GROUP_LABELS, cell_coord, clip_collection_of_object, clip_group_of, clip_of_object,
        )
        obj = context.view_layer.objects.active
        settings = getattr(_map_col(context), CollectionProp.MAP_SETTINGS)
        col = self.layout.column(align=True)
        group = clip_group_of(clip_collection_of_object(obj))
        col.label(text=f"Clip: {clip_of_object(obj)} ({GROUP_LABELS.get(group, group)})", icon="SEQUENCE")
        col.label(text=f"Cell {tuple(cell_coord(obj.matrix_world.translation, settings.origin_offset))}")   # drawn after depsgraph update
        col.label(text="Duplicate, move or delete cells; the export writes them", icon="INFO")


MAP_PANEL_CLASSES = (TM_UL_MapPalette, TM_PT_MapItems, TM_PT_MapSelectedPlacement, TM_PT_MapTrigger, TM_PT_MapExport)
