"""Blendermania tab > Project (last panel): the project folder of this .blend (utils/Projects.py)"""
from bpy.types import Panel

from ..ui.widgets.panels import ViewPanelMixin
from ..utils import AssetLibraries as AL
from ..utils import Projects
from ..utils.Constants import *
from ..utils.Functions import is_selected_nadeoini_file_name_ok
from ..utils.Wiki import is_extended_active

PROJECT_INFO = (
    "A project is one folder in Items with everything of your items, e.g. to share it with git.",
    "Set the same project in every .blend that belongs to it. Empty: no project.",
    "",
    "Items/<Project>/",
    "-> your collections: exported items ('Export Items into Project' off: Items/<your collections>,",
    "----> as without a project. Share these folders too then)",
    "-> Blends: place for the .blend files (they get the project by themselves there)",
    "-> _Assets: asset libraries of the project",
    "-> _Gbx: files the items use (light animations, item parts, fx emitters), don't delete",
    "",
    "Working together",
    "-> share the whole folder, everybody needs it with the same name in Items",
    "-> .blend files of a project need different names",
    "-> textures of other asset libraries (Internal Game Assets, Material Library, own ones outside",
    "----> the project) are not in the folder: everybody has to install them",
    "",
    "Folder links: items far away from a library use a link to it. git doesn't store them,",
    "-> they are made again when a .blend of the project is opened, or with 'Repair Folder Links'",
)


class TM_PT_Project(ViewPanelMixin, Panel):
    view_id = "project"
    view_label = "Project"

    locals().update(PANEL_CLASS_COMMON_DEFAULT_PROPS)
    bl_label = "Project"
    bl_idname = "TM_PT_Project"
    bl_order = 100      # last panel of the tab

    @classmethod
    def view_poll(cls, context):
        return is_extended_active() and is_selected_nadeoini_file_name_ok()

    def draw_header(self, context):
        self.layout.label(icon="PACKAGE")

    def draw_header_preset(self, context):
        from .LibraryInstallUI import draw_info_button
        draw_info_button(self.layout, "Project", PROJECT_INFO)

    def draw(self, context):
        layout = self.layout
        layout.prop(context.scene, "tm_project", text="", icon="PACKAGE", placeholder="No project")

        if renamed := Projects.renamed_folder():
            col = layout.column(align=True)
            col.alert = True
            col.label(text=f"Rename the folder Items/{renamed[0]}", icon=ICON_ERROR)
            col.label(text=f"-> to {renamed[1]}, else items get other paths")

        name = Projects.file_project()
        if not name:
            return

        row = layout.row(align=True)
        row.label(text=f"Items/{name}/", icon=ICON_FOLDER)
        layout.prop(context.scene, "tm_project_items")
        if not Projects.is_initialized(name):
            row = layout.row()
            row.scale_y = 1.3
            row.operator("tm.init_project", icon=ICON_ADD)
            return
        row.operator("view3d.tm_open_folder", text="", icon=ICON_FOLDER).folder = str(Projects.project_dir(name))

        if missing := Projects.missing_links(name):
            col = layout.column(align=True)
            col.label(text=f"{len(missing)} folder links missing", icon=ICON_ERROR)
            col.operator("tm.repair_project_links", icon="LINKED")

        new = sum(1 for lib in AL.scan_libraries() if lib["project"] and not AL.find_registered(lib["path"]))
        if new:
            layout.operator("tm.import_project_libraries", text=f"Import Project Libraries ({new})", icon="IMPORT")
