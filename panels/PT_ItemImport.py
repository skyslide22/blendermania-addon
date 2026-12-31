import bpy
from bpy.types import Panel

from ..ui.widgets.path_field import draw_path_field
from ..ui.widgets.panels import ViewPanelMixin
from ..utils.Constants import PANEL_CLASS_COMMON_DEFAULT_PROPS, ICON_IMPORT
from ..utils.Functions import is_blendermania_dotnet_installed
from ..operators.OT_ItemImport import TM_OT_ImportItemFiles, TM_OT_ImportClearReport

MAX_REPORT_LINES = 40
_LEVEL_ICONS = {"INFO": "CHECKMARK", "NOTE": "LINKED", "WARNING": "ERROR", "ERROR": "CANCEL"}


class TM_PT_ItemImport(ViewPanelMixin, Panel):
    view_id = "item_import"
    view_label = "Import Items"
    view_group = "Map & Tools"

    bl_label = "Import Items"
    bl_idname = "TM_PT_ItemImport"
    locals().update(PANEL_CLASS_COMMON_DEFAULT_PROPS)
    bl_order = 85

    def draw_header(self, context):
        self.layout.label(icon="IMPORT")

    def draw(self, context):
        layout = self.layout
        props = context.scene.tm_import

        col = layout.column(align=True)
        row = col.row(align=True)
        row.scale_y = 1.5
        row.operator(TM_OT_ImportItemFiles.bl_idname, text="Import Item (.glb / .Item.Gbx)", icon=ICON_IMPORT)
        if not is_blendermania_dotnet_installed():
            hint = col.row()
            hint.scale_y = 0.7
            hint.label(text="Item.Gbx needs blendermania-dotnet (Settings)", icon="ERROR")

        box = layout.box()
        box.prop(props, "reuse_materials")
        box.prop(props, "use_library_shaders")
        box.prop(props, "import_into_active")
        draw_path_field(box, props, "output_dir", "ITEMS", folder=True, relative=True)

        if not len(props.report):
            return
        box = layout.box()
        header = box.row(align=True)
        header.prop(props, "show_report", text="Last Import", emboss=False,
                    icon="TRIA_DOWN" if props.show_report else "TRIA_RIGHT")
        header.operator(TM_OT_ImportClearReport.bl_idname, text="", icon="X", emboss=False)
        if not props.show_report:
            return
        col = box.column(align=True)
        for line in list(props.report)[:MAX_REPORT_LINES]:
            row = col.row()
            row.alert = line.level == "ERROR"
            if line.level in ("WARNING", "NOTE"):
                row.label(text="    " + line.text, icon=_LEVEL_ICONS[line.level])
            else:
                row.label(text=line.text, icon=_LEVEL_ICONS.get(line.level, "INFO"))
        if len(props.report) > MAX_REPORT_LINES:
            col.label(text=f"... {len(props.report) - MAX_REPORT_LINES} more (see console)")
