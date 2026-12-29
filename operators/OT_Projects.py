"""Project panel operators (utils/Projects.py)"""
import bpy
from bpy.types import Operator

from ..utils import AssetLibraries as AL
from ..utils import Projects
from .OT_AssetLibraries import _redraw


class _ProjectOperator(Operator):
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        return bool(Projects.file_project())


class TM_OT_InitProject(_ProjectOperator):
    bl_idname = "tm.init_project"
    bl_label = "Init Project"
    bl_description = ("Create the folder of the project in Items with Blends, _Assets, a project file and a .gitignore. "
                      "Existing files are kept")

    def execute(self, context):
        try:
            folder = Projects.ensure_project(Projects.file_project(), all_folders=True)
        except OSError as e:
            self.report({"ERROR"}, f"Can't create the project folder: {e}")
            return {"CANCELLED"}
        if folder is None:
            self.report({"ERROR"}, "Trackmania Items folder not found (check the Nadeo.ini setting)")
            return {"CANCELLED"}
        _redraw(context)
        self.report({"INFO"}, f"Project folder ready: {folder}")
        return {"FINISHED"}


class TM_OT_ImportProjectLibraries(_ProjectOperator):
    bl_idname = "tm.import_project_libraries"
    bl_label = "Import Project Libraries"
    bl_description = "Add all asset libraries of the project to the Blender preferences (Asset Browser), import method Link"

    def execute(self, context):
        folders = [lib["path"] for lib in AL.scan_libraries(force=True) if lib["project"] and not AL.find_registered(lib["path"])]
        for folder in folders:
            AL.register_library(folder)
        _redraw(context)
        self.report({"INFO"}, f"{len(folders)} asset libraries added")
        return {"FINISHED"}


class TM_OT_RepairProjectLinks(_ProjectOperator):
    bl_idname = "tm.repair_project_links"
    bl_label = "Repair Folder Links"
    bl_description = ("Make the missing folder links to asset libraries again. git doesn't store them, without them the "
                      "game finds no textures and sounds of these items")

    def execute(self, context):
        made, problems = Projects.repair_links(Projects.file_project())
        _redraw(context)
        for problem in problems:
            self.report({"WARNING"}, problem)
        if made or not problems:
            self.report({"INFO"}, f"{made} folder links made")
        return {"FINISHED"}


classes = (TM_OT_InitProject, TM_OT_ImportProjectLibraries, TM_OT_RepairProjectLinks)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
