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


class TM_OT_Items_ShowExportedItem(Operator):
    """Select the collection of this item and show it in the Outliner"""
    bl_idname = "view3d.tm_show_exported_item"
    bl_label = "Show Item in Outliner"
    bl_options = {"INTERNAL", "UNDO"}

    collection_name: bpy.props.StringProperty(options={"SKIP_SAVE"})

    def execute(self, context):
        name, view_layer = self.collection_name, context.view_layer
        col = bpy.data.collections.get((name, None)) or bpy.data.collections.get(name)
        if col is not None:
            found = [*col.objects, *col.all_objects]        # direct ones first: the Outliner opens less
        elif (obj := bpy.data.objects.get(name)) is not None:
            found = [obj]                                   # Legacy: objects exported on their own
        else:
            self.report({"WARNING"}, f"{name} is not in this file anymore")
            return {"CANCELLED"}

        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        objs = [o for o in dict.fromkeys(found) if view_layer.objects.get(o.name) == o]
        deselect_all_objects()
        for obj in objs:
            select_obj(obj)
        if objs:
            view_layer.objects.active = next((o for o in objs if o.select_get()), objs[0])
        if col is not None and (layer_col := _find_layer_collection(view_layer.layer_collection, col)) is not None:
            view_layer.active_layer_collection = layer_col
        if not objs:
            self.report({"INFO"}, f"{name} has no objects in this view layer (excluded collection?)")
            return {"FINISHED"}

        for area in context.screen.areas if context.screen is not None else ():
            region = next((r for r in area.regions if r.type == "WINDOW"), None)
            if area.type != "OUTLINER" or region is None:
                continue
            with context.temp_override(area=area, region=region):
                if bpy.ops.outliner.show_active.poll():
                    bpy.ops.outliner.show_active()
        return {"FINISHED"}


def _find_layer_collection(root, col):
    """layer collection of col in the view layer, one that is not excluded if it is linked several times"""
    excluded, stack = None, [root]
    while stack:
        layer_col = stack.pop()
        if layer_col.collection == col:
            if not layer_col.exclude:
                return layer_col
            excluded = layer_col
        stack.extend(layer_col.children)
    return excluded
