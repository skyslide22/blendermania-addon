import bpy
from bpy.types import (Operator)

from ..utils.FunctionsV2 import *
from ..utils.ItemsExportV2 import *
from ..utils.Animations import disable_animation_preview
from ..utils.CustomImporter import cancel_batch, get_convert_batch, is_batch_running, show_export_messages

class TM_OT_Items_ExportV2(Operator):
    """export and or convert an item"""
    bl_idname = "view3d.tm_export_v2"
    bl_description = "Export and convert items"
    bl_icon = 'MATERIAL'
    bl_label = "Export or/and Convert items"
    bl_options = {"REGISTER", "UNDO"} #without, ctrl+Z == crash

    scope: bpy.props.EnumProperty(
        name="Scope",
        items=[
            ("PANEL",    "Panel setting", "Use the scope chosen in the export panel"),
            ("SELECTED", "Selected",      "Export only selected objects"),
            ("VISIBLE",  "Visible",       "Export all visible objects"),
            ("COLLECTIONS", "Collections", "Export the selected collections (Outliner selection or active collection)"),
        ],
        default="PANEL",
        options={"SKIP_SAVE"},   # don't remember the last used value
    )

    @classmethod
    def description(cls, context, properties):
        if properties.scope == "COLLECTIONS":
            return "Export and convert the collections selected in the Outliner (or the active collection)"
        if properties.scope == "PANEL":
            return "Export and convert the items of the objects chosen in 'Limit by'"
        return cls.bl_description

    @classmethod
    def poll(cls, context):
        if not is_editor_object_mode():
            cls.poll_message_set("Only available in Object Mode")  # Blender 3.0+
            return False
        if is_batch_running():
            cls.poll_message_set("An export is running")
            return False
        return True
    
    def execute(self, context):
        tm_props = get_global_props()
        disable_animation_preview()

        if not save_blend_file():
            show_report_popup("FILE NOT SAVED!", ["Save your blend file!"], "ERROR")
            return {"CANCELLED"}
        
        collections = None
        if self.scope == "COLLECTIONS":
            collections = get_selected_collections(context)
            if not collections:
                show_report_popup("Nothing to export", ["Select a collection first"], "ERROR")
                return {"CANCELLED"}

        export_and_convert(
            which=None if self.scope in ("PANEL", "COLLECTIONS") else self.scope,
            collections=collections,
            file_saved=True,
        )
        return {"FINISHED"}


class TM_OT_Items_Export_ExportAndOrConverFailedOnesV2(Operator):
    """export and or convert an item"""
    bl_idname = "view3d.tm_export_failed_ones_v2"
    bl_description = "Export and convert items"
    bl_icon = 'MATERIAL'
    bl_label = "Export or/and Convert the collection which failed in the last approach"
    bl_options = {"REGISTER", "UNDO"} #without, ctrl+Z == crash

    @classmethod
    def poll(cls, context):
        return is_editor_object_mode() and not is_batch_running()

    def execute(self, context):
        tm_props = get_global_props()
        disable_animation_preview()

        if not save_blend_file():
            show_report_popup("FILE NOT SAVED!", ["Save your blend file!"], "ERROR")
            return {"CANCELLED"}
        
        export_and_convert(only_failed_ones=True, file_saved=True)

        return {"FINISHED"}


class TM_OT_Items_CancelExport(Operator):
    """Stop the running export. Items that are not finished yet count as failed and can be exported again"""
    bl_idname = "view3d.tm_cancel_export"
    bl_label = "Cancel Export"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        return is_batch_running()

    def execute(self, context):
        cancel_batch()
        return {"FINISHED"}


class TM_OT_Items_ShowExportMessages(Operator):
    """Show the warnings and skipped items of the last export"""
    bl_idname = "view3d.tm_show_export_messages"
    bl_label = "Show Export Messages"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        if (batch := get_convert_batch()) is not None and batch.messages:
            show_export_messages(batch)
        return {"FINISHED"}
