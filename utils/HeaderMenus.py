import time
import bpy
from .FunctionsV2 import is_editor_object_mode
from .Functions import get_global_props
from .CustomImporter import is_batch_running

_DONE_SHOW_SECONDS = 3.0
_TICK = 0.25

# done_at: time.monotonic() of the last finished convert (0 = none), failed: failed items of it
_STATE = {"done_at": 0.0, "failed": 0, "was_converting": False, "ticking": False}


def _tag_view3d_headers() -> None:
    wm = bpy.context.window_manager
    if wm is None:
        return
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type != "VIEW_3D":
                continue
            for region in area.regions:
                if region.type in {"HEADER", "TOOL_HEADER"}:
                    region.tag_redraw()


def _header_tick():
    """timer: keeps the viewport header redrawn while converting and while the checkmark is shown"""
    try:
        converting = get_global_props().CB_converting
    except Exception:
        converting = False

    if converting:
        _STATE["was_converting"] = True
    elif _STATE["was_converting"]:
        _STATE["was_converting"] = False
        _STATE["done_at"] = time.monotonic()
        try:
            _STATE["failed"] = get_global_props().NU_convertedError
        except Exception:
            _STATE["failed"] = 0

    _tag_view3d_headers()

    if converting or time.monotonic() - _STATE["done_at"] < _DONE_SHOW_SECONDS:
        return _TICK
    _STATE["ticking"] = False
    return None


def track_export_progress() -> None:
    """call when a batch convert starts: the header shows its progress, then a checkmark"""
    _STATE["done_at"] = 0.0
    if bpy.app.background or _STATE["ticking"]:
        return
    _STATE["ticking"] = True
    bpy.app.timers.register(_header_tick, first_interval=_TICK)


def _draw_header_export(self, context):
    layout = self.layout
    tm_props = get_global_props()

    if tm_props.CB_converting:
        total = tm_props.NU_convertCount
        done = tm_props.NU_convertedRaw
        row = layout.row(align=True)
        bar = row.row(align=True)
        bar.ui_units_x = 6
        bar.progress(factor=done / total if total else 0.0, type="BAR", text=f"Exporting {done}/{total}")
        if is_batch_running():
            row.operator("view3d.tm_cancel_export", text="", icon="X")
        return

    text, icon = "Export", "EXPORT"
    if _STATE["done_at"] and time.monotonic() - _STATE["done_at"] < _DONE_SHOW_SECONDS:
        failed = _STATE["failed"]
        text, icon = (f"{failed} failed", "ERROR") if failed else ("Exported", "CHECKMARK")

    row = layout.row()
    row.enabled = bool(context.selected_objects) and is_editor_object_mode()
    op = row.operator("view3d.tm_export_v2", text=text, icon=icon)
    op.scope = "SELECTED"


def _draw_file_import(self, context):
    """File > Import"""
    from .Wiki import is_extended_active
    self.layout.operator("tm.import_item_files", text="Trackmania Item (.Item.Gbx)")
    if is_extended_active():        # map collections only exist in the Standard workflow
        self.layout.operator("tm.map_import", text="Trackmania Map (.Map.Gbx)")


def register_header_menus():
    bpy.types.TOPBAR_MT_file_import.append(_draw_file_import)
    bpy.types.VIEW3D_HT_header.append(_draw_header_export)


def unregister_header_menus():
    bpy.types.TOPBAR_MT_file_import.remove(_draw_file_import)
    bpy.types.VIEW3D_HT_header.remove(_draw_header_export)
    if bpy.app.timers.is_registered(_header_tick):
        bpy.app.timers.unregister(_header_tick)
    _STATE["ticking"] = False
