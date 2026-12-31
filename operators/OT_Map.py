"""Operators of the map export (utils/maps)."""
import hashlib
import os

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty

from ..properties.PropertyIdentifiers import CollectionProp, ObjectProp
from ..utils.Constants import COLLECTION_GROUP_MAP
from ..utils.CustomImporter import is_batch_running
from ..utils.Functions import save_blend_file, show_report_popup
from ..utils.FunctionsV2 import is_map_collection
from ..ui.widgets.progress import ProgressTaskMixin

MAP_LOAD_TASK_KEY = "tm.map_load"     # map import and real meshes share one progress bar in the Map panel


class _MapLoadTask(ProgressTaskMixin):
    """progress bar for long map loads; synchronous without a window (scripts, background)"""
    task_key = MAP_LOAD_TASK_KEY
    task_steps_per_tick = 1
    task_status_hold = 8.0

    def execute(self, context):
        if context.window is not None and not bpy.app.background:
            return ProgressTaskMixin.invoke(self, context, None)
        return ProgressTaskMixin.execute(self, context)


def _map_collection(name: str = "") -> bpy.types.Collection | None:
    col = bpy.data.collections.get(name) if name else bpy.context.scene.tm_map_collection
    return col if is_map_collection(col) else None


def _has_map(context) -> bool:
    return is_map_collection(context.scene.tm_map_collection)


def _no_item_export_running(cls) -> bool:
    if is_batch_running():
        cls.poll_message_set("Items are being exported, wait until they are done")
        return False
    return True


def _start_grab(context) -> None:
    """move the new placements with the mouse (only when a 3D view is around)"""
    area = context.area if context.area and context.area.type == "VIEW_3D" else None
    if area is None:
        area = next((a for a in context.screen.areas if a.type == "VIEW_3D"), None) if context.screen else None
    region = next((r for r in area.regions if r.type == "WINDOW"), None) if area else None
    if region is None:
        return
    try:
        with context.temp_override(area=area, region=region):
            bpy.ops.transform.translate("INVOKE_DEFAULT")
    except RuntimeError:
        pass


def _select_only(context, objs) -> None:
    for o in context.selected_objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    if objs:
        context.view_layer.objects.active = objs[-1]


# ---------------------------------------------------------------- Place Item search

_SOURCES: dict[str, object] = {}     # enum id -> ItemSource, filled when the search opens
_ENUM_ITEMS: list[tuple] = []        # kept alive for Blender (enum strings must not be freed)
_PREVIEWS = None


def _preview_icon(path: str) -> int:
    global _PREVIEWS
    if not path or not os.path.isfile(path):
        return 0
    if _PREVIEWS is None:
        import bpy.utils.previews
        _PREVIEWS = bpy.utils.previews.new()
    if path not in _PREVIEWS:
        try:
            _PREVIEWS.load(path, path, "IMAGE")
        except (KeyError, RuntimeError):
            return 0
    return _PREVIEWS[path].icon_id


def _fill_sources(context) -> None:
    from ..utils.maps.sources import KIND_LABELS, all_sources
    _SOURCES.clear()
    _ENUM_ITEMS.clear()
    for source in all_sources(context.scene, _map_collection()):
        ident = hashlib.sha1(source.key.encode("utf-8")).hexdigest()[:16]
        if ident in _SOURCES:
            continue
        _SOURCES[ident] = source
        group = KIND_LABELS.get(source.kind, source.kind)
        detail = f"Items/{source.gbx_path}" if source.gbx_path else "not exported yet"
        icon = _preview_icon(source.icon_path)
        _ENUM_ITEMS.append((ident, f"{source.label}  [{group}]", f"{group}: {detail}",
                            icon or "OUTLINER_COLLECTION", len(_ENUM_ITEMS)))
    if not _ENUM_ITEMS:
        _ENUM_ITEMS.append(("NONE", "No items found", "", "INFO", 0))


def _enum_items(self, context):
    return _ENUM_ITEMS or [("NONE", "No items found", "", "INFO", 0)]


class TM_OT_MapPlaceItem(bpy.types.Operator):
    """Place an item in the map (at the 3D cursor), or change the item of the selected placements"""
    bl_idname = "tm.map_place_item"
    bl_label = "Place Item"
    bl_options = {"REGISTER", "UNDO"}
    bl_property = "item"

    item: EnumProperty(name="Item", items=_enum_items)
    replace: BoolProperty(name="Change Item", default=False,
                          description="Change the item of the selected placements instead of placing a new one")
    grab: BoolProperty(name="Move", default=True, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return _has_map(context) and context.mode == "OBJECT"

    @classmethod
    def description(cls, context, props):
        return "Change the item of the selected placements" if props.replace else cls.__doc__

    def invoke(self, context, event):
        _fill_sources(context)
        context.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        from ..utils.maps.placing import new_placement, resolve_source, selected_placements, target_collection
        map_col = _map_collection()
        if not _SOURCES:
            _fill_sources(context)
        source = _SOURCES.get(self.item)
        if map_col is None or source is None:
            self.report({"ERROR"}, "No item chosen")
            return {"CANCELLED"}
        col, errors = resolve_source(source, context.scene)
        for err in errors:
            self.report({"WARNING"}, err)
        if col is None:
            return {"CANCELLED"}

        if self.replace:
            placed = selected_placements(context, map_col)
            for obj in placed:
                obj.instance_collection = col
            self.report({"INFO"}, f"{len(placed)} placements changed to {col.name}")
            return {"FINISHED"}

        from mathutils import Matrix
        target = target_collection(context, map_col)
        obj = new_placement(col, target, Matrix.Translation(context.scene.cursor.location))
        _select_only(context, [obj])
        if self.grab:
            _start_grab(context)
        return {"FINISHED"}


# ---------------------------------------------------------------- Item list (palette) + placing with the mouse

_PALETTE_ROWS: list[tuple[str, str]] = []     # (search text, kind) per row of wm.tm_map_palette
_FILTER_CACHE: dict = {}


def fill_palette(context) -> int:
    """(re)fills the item list from the item sources (this file, map, other blends, item files)"""
    _fill_sources(context)
    from ..utils.maps.sources import KIND_ITEM_FILE, KIND_BLEND
    entries = context.window_manager.tm_map_palette
    entries.clear()
    _PALETTE_ROWS.clear()
    _FILTER_CACHE.clear()
    for ident, source in _SOURCES.items():
        if source.kind == KIND_ITEM_FILE:
            folder = os.path.dirname(source.gbx_path)
        elif source.kind == KIND_BLEND:
            folder = os.path.splitext(os.path.basename(source.blend_path))[0]
        else:
            folder = ""
        e = entries.add()
        e.name, e.ident, e.kind, e.folder = source.label, ident, source.kind, folder
        e.icon = _preview_icon(source.icon_path)
        _PALETTE_ROWS.append((f"{source.label} {folder}".lower(), source.kind))
    return len(entries)


def palette_flags(context, bitflag: int) -> list[int]:
    """filter flags of the item list rows (search words in name / folder, source kind), cached"""
    wm = context.window_manager
    entries = wm.tm_map_palette
    text, kind = wm.tm_map_palette_search.lower().strip(), wm.tm_map_palette_kind
    key = (text, kind, len(entries))
    if _FILTER_CACHE.get("key") != key:
        if len(_PALETTE_ROWS) != len(entries):       # list filled before an addon reload
            _PALETTE_ROWS[:] = [(f"{e.name} {e.folder}".lower(), e.kind) for e in entries]
        words = text.split()
        shown = [(kind == "ALL" or k == kind) and all(w in s for w in words) for s, k in _PALETTE_ROWS]
        _FILTER_CACHE.update(key=key, shown=shown, count=sum(shown), flags={})
    flags = _FILTER_CACHE["flags"]
    if bitflag not in flags:
        flags[bitflag] = [bitflag if s else 0 for s in _FILTER_CACHE["shown"]]
    return flags[bitflag]


def palette_count(context) -> int:
    palette_flags(context, 1)
    return _FILTER_CACHE["count"]


class TM_OT_MapPaletteRefresh(bpy.types.Operator):
    """Fill the item list (items of this file, of the map, of other .blend files, Item.Gbx files)"""
    bl_idname = "tm.map_palette_refresh"
    bl_label = "Load Item List"
    bl_options = {"REGISTER"}

    def execute(self, context):
        self.report({"INFO"}, f"{fill_palette(context)} items")
        return {"FINISHED"}


_KIND_ICONS = {"THIS_FILE": "OUTLINER_COLLECTION", "ONE_TIME": "PINNED", "BLEND": "LINK_BLEND", "ITEM_FILE": "FILE"}


def _view3d_region_at(context, x: int, y: int):
    """(region, region_3d) of the 3D view under a window position, or (None, None)"""
    for area in context.screen.areas if context.screen else ():
        if area.type != "VIEW_3D":
            continue
        for region in area.regions:
            if region.type == "WINDOW" and region.x <= x < region.x + region.width \
                    and region.y <= y < region.y + region.height:
                return region, region.data
    return None, None


class TM_OT_MapPalettePlace(bpy.types.Operator):
    """Place this item: it follows the mouse in the 3D view (snaps onto items, blocks, the stadium mock-up or the
    ground). Click: place · Shift+Click: place and keep placing · R / Shift+R: turn 90° · Ctrl: no grid ·
    Right click / Esc: stop"""
    bl_idname = "tm.map_palette_place"
    bl_label = "Place Item"
    bl_options = {"REGISTER", "UNDO"}

    item: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    yaw = 0.0                                     # kept between placements (class attribute)

    @classmethod
    def poll(cls, context):
        return _has_map(context) and context.mode == "OBJECT"

    @classmethod
    def description(cls, context, props):
        from ..utils.maps.sources import KIND_LABELS
        source = _SOURCES.get(props.item) if props else None
        if source is None:
            return cls.__doc__
        where = f"Items/{source.gbx_path}" if source.gbx_path else "not exported yet"
        return f"{source.label} ({KIND_LABELS.get(source.kind, source.kind)}, {where}).\n{cls.__doc__}"

    def invoke(self, context, event):
        from ..utils.maps.placing import drop_matrix, new_placement, resolve_source, target_collection
        map_col = _map_collection()
        if not _SOURCES:
            _fill_sources(context)
        source = _SOURCES.get(self.item)
        if map_col is None or source is None:
            self.report({"ERROR"}, "Item not found, reload the item list")
            return {"CANCELLED"}
        col, errors = resolve_source(source, context.scene)
        for err in errors:
            self.report({"WARNING"}, err)
        if col is None:
            return {"CANCELLED"}
        self._grid = getattr(map_col, CollectionProp.MAP_SETTINGS).place_grid
        self._placed = []
        self._mouse = (event.mouse_x, event.mouse_y)
        self._obj = new_placement(col, target_collection(context, map_col),
                                  drop_matrix(col, context.scene.cursor.location, type(self).yaw, self._grid))
        _select_only(context, [self._obj])
        self._move(context, event.ctrl)
        context.window_manager.modal_handler_add(self)
        if context.workspace:
            context.workspace.status_text_set("Click: place   Shift+Click: place, keep going   R / Shift+R: turn 90°"
                                              "   Ctrl: no grid   Right click / Esc: stop")
        return {"RUNNING_MODAL"}

    def _move(self, context, free: bool) -> bool:
        from ..utils.maps.placing import drop_matrix, ray_hit
        region, rv3d = _view3d_region_at(context, *self._mouse)
        if region is None:
            return False
        hit = ray_hit(context, region, rv3d, (self._mouse[0] - region.x, self._mouse[1] - region.y), self._obj)
        if hit is not None:
            self._obj.matrix_world = drop_matrix(self._obj.instance_collection, hit, type(self).yaw,
                                                 0.0 if free else self._grid)
        return True

    def _finish(self, context, keep: bool):
        if not keep:
            bpy.data.objects.remove(self._obj, do_unlink=True)
        if context.workspace:
            context.workspace.status_text_set(None)
        placed = [o for o in self._placed if o.name in bpy.data.objects]
        if placed:
            _select_only(context, placed)
        return {"FINISHED"} if placed else {"CANCELLED"}

    def modal(self, context, event):
        from ..utils.maps.placing import copy_placement
        if event.type == "MOUSEMOVE":
            self._mouse = (event.mouse_x, event.mouse_y)
            self._move(context, event.ctrl)
            return {"RUNNING_MODAL"}
        if event.type in {"LEFT_CTRL", "RIGHT_CTRL"}:
            self._move(context, event.value == "PRESS")
            return {"RUNNING_MODAL"}
        if event.type == "R" and event.value == "PRESS":
            type(self).yaw = (type(self).yaw + (-1 if event.shift else 1) * 1.5707963267948966) % 6.283185307179586
            self._move(context, event.ctrl)
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            if _view3d_region_at(context, event.mouse_x, event.mouse_y)[0] is None:
                # clicked outside the 3D view (another item of the list, a button): stop, let the click through
                return self._finish(context, False) | {"PASS_THROUGH"}
            self._placed.append(self._obj)
            if not event.shift:
                return self._finish(context, True)
            self._obj = copy_placement(self._obj)
            _select_only(context, [self._obj])
            return {"RUNNING_MODAL"}
        if event.type in {"RIGHTMOUSE", "ESC"} and event.value == "PRESS":
            return self._finish(context, False)
        return {"PASS_THROUGH"}                    # view navigation keeps working


class TM_OT_MapDuplicatePlacement(bpy.types.Operator):
    """Duplicate the selected placements (the copies are new placements, tracked on their own)"""
    bl_idname = "tm.map_duplicate_placement"
    bl_label = "Duplicate Placements"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        from ..utils.maps.placing import selected_placements
        return _has_map(context) and bool(selected_placements(context, _map_collection()))

    def execute(self, context):
        from ..utils.maps.placing import copy_placement, selected_placements
        copies = [copy_placement(o) for o in selected_placements(context, _map_collection())]
        _select_only(context, copies)
        _start_grab(context)
        return {"FINISHED"}


class TM_OT_MapCopySettings(bpy.types.Operator):
    """Copy the placement settings of the active placement to the other selected placements"""
    bl_idname = "tm.map_copy_placement_settings"
    bl_label = "Apply to Selected"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = context.view_layer.objects.active
        return obj is not None and len(context.selected_objects) > 1 and _has_map(context)

    def execute(self, context):
        from ..utils.maps.params import PLACEMENT_PARAMS
        from ..utils.maps.placing import selected_placements
        active = context.view_layer.objects.active
        src = getattr(active, ObjectProp.MAP_PLACEMENT)
        targets = [o for o in selected_placements(context, _map_collection()) if o != active]
        for obj in targets:
            dst = getattr(obj, ObjectProp.MAP_PLACEMENT)
            for p in PLACEMENT_PARAMS:
                setattr(dst, p.prop, getattr(src, p.prop))
        self.report({"INFO"}, f"Settings applied to {len(targets)} placements")
        return {"FINISHED"}


# ---------------------------------------------------------------- editing the item of a placement (utils/maps/editing.py)

def _active_placement(context) -> bpy.types.Object | None:
    """the active object when it is a collection instance placed in the scene's map"""
    from ..utils.FunctionsV2 import get_map_collection_of, is_collection_instance
    obj = context.view_layer.objects.active if context.view_layer else None
    map_col = _map_collection()
    if obj is None or map_col is None or not is_collection_instance(obj) or not obj.users_collection:
        return None
    return obj if get_map_collection_of(obj.users_collection[0]) == map_col else None


class TM_OT_MapOpenSourceBlend(bpy.types.Operator):
    """Open the .blend the item of the active placement comes from in a second Blender, to see its original
    structure (the map file stays open)"""
    bl_idname = "tm.map_open_source_blend"
    bl_label = "Open Source Blend"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        from ..utils.maps.editing import source_blend
        obj = _active_placement(context)
        if obj is None:
            cls.poll_message_set("Select a placement of the map")
            return False
        path, reason = source_blend(obj.instance_collection)
        if not path:
            cls.poll_message_set(reason)
        return bool(path)

    def execute(self, context):
        from ..utils.maps.editing import open_blend, source_blend
        path, reason = source_blend(_active_placement(context).instance_collection)
        if not path:
            self.report({"ERROR"}, reason)
            return {"CANCELLED"}
        open_blend(path)
        self.report({"INFO"}, f"Opening {path}")
        return {"FINISHED"}


class TM_OT_MapEditItem(bpy.types.Operator):
    """Make the item of the active placement editable in this file: a copy of it becomes a one-time item of the map
    (exported into the map folder and embedded by the map export)"""
    bl_idname = "tm.map_edit_item"
    bl_label = "Edit Item"
    bl_options = {"REGISTER", "UNDO"}

    all_placements: BoolProperty(
        name="All Placements", default=False,
        description="One copy shared by every placement of the item in the map (else only this placement)")

    @classmethod
    def description(cls, context, props):
        if props.all_placements:
            return ("Replace the item for every placement of it in this map: one copy as a one-time item of the map, "
                    "all of them place it")
        return ("Edit the item for this placement only: a copy as a one-time item of the map, placed here instead of "
                "the item")

    @classmethod
    def poll(cls, context):
        from ..utils.maps.editing import edit_source
        obj = _active_placement(context)
        if obj is None or context.mode != "OBJECT":
            cls.poll_message_set("Select a placement of the map (Object Mode)")
            return False
        reason = edit_source(obj.instance_collection)[1]
        if reason:
            cls.poll_message_set(reason)
        return not reason

    def execute(self, context):
        from ..utils.maps.editing import edit_all_reason, edit_item, placements_of
        from ..utils.maps.phase import item_of
        map_col = _map_collection()
        obj = _active_placement(context)
        item = item_of(obj.instance_collection)
        if self.all_placements:
            reason = edit_all_reason(map_col, item)
            if reason:
                self.report({"ERROR"}, reason)
                return {"CANCELLED"}
            targets = placements_of(map_col, item)
        else:
            targets = [obj]
        copy, warnings = edit_item(map_col, targets)
        for w in warnings:
            self.report({"WARNING"}, w)
        if copy is None:
            return {"CANCELLED"}
        if getattr(context.scene, "tm_preview_enabled", False):
            from ..utils.maps.phase import sync_phase_copies
            sync_phase_copies(context.scene, force=True)
        self.report({"INFO"}, f"{copy.name}: one-time item of the map, placed by {len(targets)} placement(s). "
                              "Edit its collection (shown where it is modelled), the placements follow")
        return {"FINISHED"}


class TM_OT_MapRefreshItems(bpy.types.Operator):
    """Rescan the Items folder, rebuild the placeholders of the map and read the item files (bounds, icons) in the
    background"""
    bl_idname = "tm.map_refresh_items"
    bl_label = "Refresh Items"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from ..utils.maps.placing import refresh_proxies
        from ..utils.maps.sources import item_file_sources, scan_item_files, start_item_info_reader
        map_col = _map_collection()
        folder = getattr(map_col, CollectionProp.MAP_SETTINGS).item_files_folder if map_col else ""
        scan_item_files(folder, force=True)
        from ..utils.maps.walk import clear_found_items
        clear_found_items()
        errors = refresh_proxies(context.scene, map_col) if map_col is not None else []
        for err in errors[:10]:
            self.report({"WARNING"}, err)
        files = [s.gbx_path for s in item_file_sources(set(), folder)]
        todo = start_item_info_reader(files)
        fill_palette(context)
        self.report({"INFO"}, f"{len(files)} item files, reading {todo} in the background" if todo
                    else f"{len(files)} item files, all up to date")
        return {"FINISHED"}


class TM_OT_MapStopReading(bpy.types.Operator):
    """Stop reading the item files (what was read so far is kept)"""
    bl_idname = "tm.map_stop_reading_items"
    bl_label = "Stop Reading Items"
    bl_options = {"REGISTER"}

    def execute(self, context):
        from ..utils.maps.sources import stop_item_info_reader
        stop_item_info_reader()
        return {"FINISHED"}


class TM_OT_MapCheck(bpy.types.Operator):
    """Check the map without exporting: placements, items that have to be exported first"""
    bl_idname = "tm.map_check"
    bl_label = "Check Map"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return _has_map(context)

    def execute(self, context):
        from ..utils.maps.export import check_map
        check = check_map(_map_collection())
        show_report_popup("Ready to export" if check.ready else "Map check", check.lines()[:25],
                          "INFO" if check.ready else "ERROR")
        return {"FINISHED"}


class TM_OT_MapExportMissing(bpy.types.Operator):
    """Export the items of this file used in the map that were not exported yet"""
    bl_idname = "tm.map_export_missing"
    bl_label = "Export Missing Items"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return _has_map(context) and _no_item_export_running(cls)

    def execute(self, context):
        from ..utils.ItemsExportV2 import export_and_convert
        from ..utils.maps.export import check_map
        check = check_map(_map_collection())
        if check.export_elsewhere:
            self.report({"WARNING"}, f"Export in their own .blend: {', '.join(check.export_elsewhere)}")
        if not check.export_here:
            self.report({"INFO"}, "No items of this file to export")
            return {"CANCELLED"}
        if not save_blend_file():
            show_report_popup("FILE NOT SAVED!", ("Save your blend file first",), "ERROR")
            return {"CANCELLED"}
        export_and_convert(collections=check.export_here, file_saved=True)
        return {"FINISHED"}


# ---------------------------------------------------------------- map collection, export

class TM_OT_MapNewCollection(bpy.types.Operator):
    """Create a map collection: collection instances in it are placed items, collections in it are one-time items"""
    bl_idname = "tm.map_new_collection"
    bl_label = "New Map Collection"
    bl_options = {"REGISTER", "UNDO"}

    map_name: StringProperty(name="Map Name", default="MyMap")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        col = bpy.data.collections.new(self.map_name.strip() or "MyMap")
        context.scene.collection.children.link(col)
        setattr(col, CollectionProp.COLLECTION_TYPE, COLLECTION_GROUP_MAP)   # adds the _map_ infix
        context.scene.tm_map_collection = col
        return {"FINISHED"}


class TM_OT_MapImport(_MapLoadTask, bpy.types.Operator):
    """Import a map into a new map collection: its items become placements (items of this or other .blend files,
    placeholders for item files and game items)"""
    bl_idname = "tm.map_import"
    bl_label = "Import Map"
    bl_options = {"REGISTER", "UNDO"}

    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})     # the folder is remembered by LastFolders
    filter_glob: StringProperty(default="*.Map.Gbx;*.map.gbx", options={"HIDDEN"})
    game_items: EnumProperty(
        name="Items Placed in Game",
        description="Items placed in the game editor (not by a Blendermania export)",
        items=(
            ("OWN", "Own", "Editable placements: the next export takes them over (moved, removed or kept as they are)"),
            ("REFERENCE", "Reference", "Locked, shown for orientation, never exported: they stay as game items"),
            ("SKIP", "Skip", "Not imported, they stay in the map untouched"),
        ),
        default="OWN",
    )
    blocks: BoolProperty(name="Blocks as Context", default=True,
                         description="Show the map blocks as locked boxes (one block unit each, never exported)")
    clips: BoolProperty(name="MediaTracker Triggers", default=True,
                        description="Trigger cells of the In Game and End Race clips, editable, written back by the export")

    def invoke(self, context, event):
        if not self.filepath:
            from ..utils.LastFolders import IMPORT_MAP, start_folder
            self.filepath = start_folder(IMPORT_MAP, "MAPS")
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    task_title = "Importing map"
    _import = None

    def task_prepare(self, context):
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        self._import = None
        from ..utils.LastFolders import IMPORT_MAP, remember_folder
        remember_folder(IMPORT_MAP, os.path.dirname(self.filepath))
        return True

    def task_steps(self, context):
        from ..utils.maps.importer import import_map_steps
        self._import = yield from import_map_steps(self.filepath, self.game_items, context.scene, self.blocks,
                                                   self.clips)
        if self._import.success:
            self.set_result("INFO", f"{self._import.map_collection.name}: {self._import.summary()}")
        else:
            self.set_result("ERROR", "Map import failed")

    def task_finished(self, context):
        result = self._import
        if result.success:
            title, lines = "Map imported", [f"{result.map_collection.name}: {result.summary()}"]
            if result.warnings:
                lines += ["", "Warnings:", *result.warnings[:12]]
        else:
            title, lines = "Map import failed", result.errors[:15]
        if context.window is None or bpy.app.background:      # popups need a window (crash in background)
            print(f"[Blendermania] {title}:", *lines, sep="\n  ")
            return
        show_report_popup(title, lines, "INFO" if result.success else "ERROR")


class TM_OT_MapUpdate(_MapLoadTask, bpy.types.Operator):
    """Bring the changes made in the game editor into this map collection: items added, moved or removed in the game.
    Unchanged placements and placements made in Blender stay as they are"""
    bl_idname = "tm.map_update"
    bl_label = "Update From Map"
    bl_options = {"REGISTER", "UNDO"}

    game_items: EnumProperty(
        name="New Game Items",
        description="Items placed in the game editor since the import or the last export",
        items=(
            ("OWN", "Own", "Editable placements: the next export takes them over"),
            ("REFERENCE", "Reference", "Locked, shown for orientation, never exported"),
            ("SKIP", "Skip", "Not added, they stay in the map untouched"),
        ),
        default="OWN",
    )
    removed: EnumProperty(
        name="Removed in Game",
        description="Placements whose item was removed from the map in the game editor",
        items=(
            ("DELETE", "Delete", "Delete the placement in Blender too"),
            ("KEEP", "Keep", "Keep it in Blender: the next export places it again"),
        ),
        default="DELETE",
    )
    blocks: BoolProperty(name="Update Blocks", default=False,
                         description="Read the map blocks again (locked context boxes)")
    clips: BoolProperty(name="Update MediaTracker", default=False,
                        description="Read the trigger cells of the MediaTracker clips again (replaces the Blender ones)")

    @classmethod
    def poll(cls, context):
        col = _map_collection()
        return col is not None and bool(getattr(col, CollectionProp.MAP_SETTINGS).map_file)

    def invoke(self, context, event):
        from ..utils.maps.blocks import blocks_collection
        map_col = _map_collection()
        settings = getattr(map_col, CollectionProp.MAP_SETTINGS)
        self.game_items = settings.game_items or "OWN"
        self.blocks = blocks_collection(map_col) is not None
        return context.window_manager.invoke_props_dialog(self, width=320)

    def draw(self, context):
        from ..utils.maps.update import update_map_path
        layout = self.layout
        layout.label(text=os.path.basename(update_map_path(_map_collection())), icon="FILE")
        layout.prop(self, "game_items")
        layout.prop(self, "removed")
        row = layout.row()
        row.prop(self, "blocks")
        row.prop(self, "clips")

    task_title = "Updating map"
    _update = None

    def task_prepare(self, context):
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        self._update = None
        self._map_name = _map_collection().name
        return True

    def task_steps(self, context):
        from ..utils.maps.update import update_map_steps
        self._update = yield from update_map_steps(_map_collection(self._map_name), self.game_items, self.removed,
                                                   self.blocks, self.clips, context.scene)
        getattr(_map_collection(self._map_name), CollectionProp.MAP_SETTINGS).game_items = self.game_items
        self.set_result("INFO" if self._update.success else "ERROR",
                        self._update.summary() if self._update.success else "Map update failed")

    def task_finished(self, context):
        result = self._update
        if result.success:
            title, lines = "Map updated", [result.summary()]
            if result.warnings:
                lines += ["", "Warnings:", *result.warnings[:12]]
        else:
            title, lines = "Map update failed", result.errors[:15]
        if context.window is None or bpy.app.background:
            print(f"[Blendermania] {title}:", *lines, sep="\n  ")
            return
        show_report_popup(title, lines, "INFO" if result.success else "ERROR")


class TM_OT_MapLoadContext(bpy.types.Operator):
    """Read blocks or MediaTracker clips from the map file into the map collection (replaces the previous ones)"""
    bl_idname = "tm.map_load_context"
    bl_label = "Load From Map"
    bl_options = {"REGISTER", "UNDO"}

    what: EnumProperty(items=(("BLOCKS", "Blocks", "Map blocks as locked context boxes"),
                              ("CLIPS", "MediaTracker", "Trigger cells of the In Game and End Race clips")))

    @classmethod
    def description(cls, context, props):
        return ("Show the map blocks as locked boxes (one block unit each, never exported)" if props.what == "BLOCKS"
                else "Load the trigger cells of the map's MediaTracker clips, In Game and End Race (the export writes them back)")

    @classmethod
    def poll(cls, context):
        col = _map_collection()
        return col is not None and bool(getattr(col, CollectionProp.MAP_SETTINGS).map_file)

    def execute(self, context):
        from ..utils.maps.importer import read_map
        map_col = _map_collection()
        settings = getattr(map_col, CollectionProp.MAP_SETTINGS)
        data, err = read_map(bpy.path.abspath(settings.map_file), self.what == "BLOCKS")
        if data is None:
            self.report({"ERROR"}, err)
            return {"CANCELLED"}
        if self.what == "BLOCKS":
            from ..utils.maps.blocks import build_block_context
            n = build_block_context(map_col, data.get("Blocks") or [], settings.origin_offset)
            self.report({"INFO"}, f"{n} blocks")
        else:
            from ..utils.maps.mediatracker import load_clips
            n = load_clips(map_col, data.get("Clips") or [], settings.origin_offset)
            self.report({"INFO"}, f"{len(data.get('Clips') or [])} clips, {n} trigger cells")
        return {"FINISHED"}


class TM_OT_MapRealMeshes(_MapLoadTask, bpy.types.Operator):
    """Toggle between the real items (imported once from their Item.Gbx) and placeholders, for every item file in
    the map"""
    bl_idname = "tm.map_real_meshes"
    bl_label = "Real Meshes"
    bl_options = {"REGISTER", "UNDO"}

    task_title = "Real meshes"

    @classmethod
    def poll(cls, context):
        return super().poll(context) and _has_map(context)

    def task_steps(self, context):
        from ..utils.maps.proxies import PROXY_ITEM_FILE, proxy_kind, real_mesh_batch
        from ..utils.maps.walk import collect_map
        settings = getattr(_map_collection(), CollectionProp.MAP_SETTINGS)
        show = not settings.real_meshes
        proxies = sorted({p.collection for p in collect_map(_map_collection()).placements
                          if proxy_kind(p.collection) == PROXY_ITEM_FILE}, key=lambda c: c.name)
        base = 0.0
        if show:                    # convert the missing ones first, several at once (the slow part), then import
            from ..importer.sources import convert_item_files
            from ..utils.Functions import get_game_doc_path_items
            from ..utils.maps.proxies import proxy_source, real_mesh_collection
            files = [get_game_doc_path_items() + proxy_source(c) for c in proxies if real_mesh_collection(c) is None]
            base = 0.7 if files else 0.0
            for done, total in convert_item_files(files):
                yield base * done / max(1, total), f"Converting item files {done}/{total}"
        with real_mesh_batch():                                         # one import session for all of them
            for n, col in enumerate(proxies):
                yield (base + (1 - base) * n / max(1, len(proxies)),
                       f"{'Importing' if show else 'Hiding'} {n + 1}/{len(proxies)}: {col.name}")
                setattr(col, CollectionProp.MAP_PROXY_REAL, show)        # imports on first use (update callback)
        settings.real_meshes = show
        self.set_result("INFO", f"{'Real meshes' if show else 'Placeholders'}: {len(proxies)} item files")


class TM_OT_MapExport(bpy.types.Operator):
    """Mirror the map collection into its map file: items this collection exported before are replaced, items placed in the game editor or exported from other .blends stay"""
    bl_idname = "tm.map_export"
    bl_label = "Export Map"
    bl_options = {"REGISTER"}

    collection_name: StringProperty(default="")

    @classmethod
    def poll(cls, context):
        return _has_map(context) and _no_item_export_running(cls)

    def execute(self, context):
        from ..utils.maps.export import export_map
        map_col = _map_collection(self.collection_name)
        if map_col is None:
            self.report({"ERROR"}, "No map collection")
            return {"CANCELLED"}
        if not save_blend_file():
            show_report_popup("FILE NOT SAVED!", ("Save your blend file first",), "ERROR")
            return {"CANCELLED"}

        result = export_map(map_col)
        if not result.success:
            show_report_popup("Map export failed", (*result.errors[:15], *result.warnings[:5]), "ERROR")
            return {"CANCELLED"}
        lines = [f"{os.path.basename(result.output_path)}: {result.summary()}"]
        if result.warnings:
            lines += ["", "Warnings:", *result.warnings[:12]]
        show_report_popup("Map exported", lines, "INFO")
        return {"FINISHED"}


def unregister_previews() -> None:
    global _PREVIEWS
    from ..utils.maps.sources import stop_item_info_reader
    stop_item_info_reader()
    if _PREVIEWS is not None:
        import bpy.utils.previews
        bpy.utils.previews.remove(_PREVIEWS)
        _PREVIEWS = None


MAP_OPERATOR_CLASSES = (
    TM_OT_MapNewCollection, TM_OT_MapImport, TM_OT_MapUpdate, TM_OT_MapExport, TM_OT_MapLoadContext, TM_OT_MapRealMeshes, TM_OT_MapPlaceItem, TM_OT_MapPaletteRefresh, TM_OT_MapPalettePlace, TM_OT_MapDuplicatePlacement, TM_OT_MapCopySettings,
    TM_OT_MapOpenSourceBlend, TM_OT_MapEditItem,
    TM_OT_MapRefreshItems, TM_OT_MapStopReading, TM_OT_MapCheck, TM_OT_MapExportMissing,
)
