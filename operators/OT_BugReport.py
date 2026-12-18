import os
import subprocess

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy.types import Operator

from ..utils import BugReport
from ..utils.Constants import URL_DISCORD


class TM_OT_CreateBugReport(Operator):
    """Write a zip with the information needed to fix a problem (versions, log, converter errors). Your names and folders are hidden unless you allow them"""
    bl_idname = "view3d.tm_create_bug_report"
    bl_label = "Create Bug Report"
    bl_options = {"REGISTER"}

    description: StringProperty(name="What happened", default="",
        description="Short description: what you did, what you expected, what happened")
    items: EnumProperty(name="Item files", default="NONE", items=[
        ("NONE",   "None",                "No item files"),
        ("FAILED", "Failed items",        "Files of the items that failed in the last convert"),
        ("ALL",    "All converted items", "Files of every item of the last convert (also for items that look wrong in game)"),
    ])
    include_blend: BoolProperty(name="Add a copy of the .blend file", default=False,
        description="The whole scene: meshes, materials, textures packed into it, object names")
    show_private: BoolProperty(name="Don't hide my names and folders", default=False,
        description="Keep your Windows user name, PC name, author name and folder paths in the report")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=520, confirm_text="Create Zip")

    def draw(self, context):
        lay = self.layout
        last = BugReport.load_last_convert()
        failed = sum(1 for i in last.get("items", []) if i.get("failed"))
        total = len(last.get("items", []))

        lay.prop(self, "description", text="")
        lay.label(text="Describe what you did and what went wrong (optional)", icon="INFO")

        box = lay.box()
        box.label(text="Always included", icon="CHECKMARK")
        col = box.column(align=True)
        col.scale_y = .8
        col.label(text="Addon, Blender, converter and system versions, GPU, enabled addons")
        col.label(text="Blendermania log of this and the last session, Blender crash logs")
        col.label(text="Error messages of the last convert" + (f" ({failed} of {total} failed)" if total else " (none yet)"))
        col.label(text="Settings: only which paths are set, never their values")

        box = lay.box()
        box.label(text="Optional: your work", icon="FILE_3D")
        row = box.row()
        row.enabled = total > 0
        row.prop(self, "items", expand=True)
        if self.items != "NONE":
            col = box.column(align=True)
            col.scale_y = .8
            col.label(text="Exported fbx + config, icon, generated Item.Gbx, textures they use", icon="BLANK1")
        box.prop(self, "include_blend")

        box = lay.box()
        box.prop(self, "show_private")
        col = box.column(align=True)
        col.scale_y = .8
        if self.show_private:
            col.alert = True
            col.label(text="Folder paths, Windows user/PC name and author name stay readable", icon="ERROR")
        else:
            col.label(text="Replaced by <HOME>, <GAME>, <USER>, <PC>, <AUTHOR>", icon="HIDE_ON")

    def execute(self, context):
        path = BugReport.default_zip_path()
        try:
            summary = BugReport.build(path, description=self.description, items=self.items,
                                      include_blend=self.include_blend, hide_private=not self.show_private)
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.report({"ERROR"}, f"Creating the bug report failed: {e}")
            return {"CANCELLED"}

        self.report({"INFO"}, f"Bug report: {path}")
        if bpy.app.background:
            return {"FINISHED"}
        try:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        except OSError:
            pass

        size = os.path.getsize(path) / 1024 / 1024
        lines = [f"Saved: {os.path.basename(path)} ({size:.1f} MB)", f"in {os.path.dirname(path)}",
                 "Send it in the Blendermania Discord or attach it to a GitHub issue."]
        if summary["items"]:
            lines.append(f"{summary['items']} item(s), {summary['files']} file(s)")
        if summary["missing"]:
            lines.append(f"{len(summary['missing'])} referenced file(s) not found (listed in the report)")
        if size > 25:
            lines.append("Bigger than 25 MB: Discord may refuse it, use a file host or GitHub.")

        def draw(menu, _context):
            for line in lines:
                menu.layout.label(text=line)
            menu.layout.operator("view3d.tm_open_url", text="Open Discord", icon="URL").url = URL_DISCORD
        context.window_manager.popup_menu(draw, title="Bug report created", icon="CHECKMARK")
        return {"FINISHED"}
