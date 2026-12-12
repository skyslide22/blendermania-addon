"""Texture mod operators: download (always after a confirm dialog), select, cancel (utils/TextureMods.py)."""
import os

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy.types import Operator

from ..utils import TextureMods as mods


def draw_mod_download_status(layout) -> None:
    """progress + cancel of a running mod download, else the last download message"""
    job = mods.current_download()
    if job is not None and not job.finished:
        row = layout.row(align=True)
        size = f"{job.done / 1e6:.1f}" + (f" / {job.total / 1e6:.1f} MB" if job.total else " MB")
        row.progress(factor=job.fraction, text=f"{os.path.basename(job.target)}  {size}")
        row.operator("tm.texture_mod_cancel", text="", icon="CANCEL")
        return
    icon, text = mods.last_message()
    if text:
        layout.label(text=text, icon=icon)


class TM_OT_TextureModDownload(Operator):
    """Download a texture mod zip into Skins/Stadium/Mod (asks first), then select it in the Texture Mods panel"""
    bl_idname = "tm.texture_mod_download"
    bl_label = "Download Mod"
    bl_options = {"REGISTER", "INTERNAL"}

    source: EnumProperty(items=(
        ("AUTO", "Auto", "Url field of the Texture Mods panel, else the mod of the current map"),
        ("MAP", "Map", "Mod referenced by the current map"),
        ("URL", "Url", "Url field of the Texture Mods panel"),
    ), default="AUTO", options={"SKIP_SAVE"})
    url: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    file_name: StringProperty(options={"SKIP_SAVE", "HIDDEN"})
    overwrite: BoolProperty(name="Overwrite existing file", default=False, options={"SKIP_SAVE"})
    confirmed: BoolProperty(default=False, options={"SKIP_SAVE", "HIDDEN"},
                            description="Set by the confirm dialog: a download never starts without it")

    @classmethod
    def poll(cls, context):
        job = mods.current_download()
        return job is None or job.finished

    def _resolve(self, context) -> str:
        """fills url + file_name; returns an error text or ''"""
        if self.url:
            self.file_name = self.file_name or mods.file_name_from_url(self.url)
            return ""
        field = context.scene.tm_props.ST_TextureModUrl.strip()
        if self.source in {"URL", "AUTO"} and field:
            self.url, self.file_name = field, mods.file_name_from_url(field)
            return ""
        if self.source == "URL":
            return "Enter a mod url first"
        map_file = mods.current_map_file(context)
        if not map_file:
            return "No map file (Map panel) and no url"
        mod = mods.map_mod(map_file)
        if mod is None:
            return "Could not read the map file"
        if not mod:
            return f"{os.path.basename(map_file)} has no texture mod"
        if not mods.is_valid_url(mod["Url"]):
            return f"The map's mod {mod['FileName']} has no download url"
        self.url, self.file_name = mod["Url"], mod["FileName"]
        return ""

    def invoke(self, context, event):
        err = self._resolve(context)
        if not err and not mods.is_valid_url(self.url):
            err = f"Invalid url: {self.url}"
        if not err:
            try:
                mods.get_mod_folder()
            except RuntimeError as e:
                err = str(e)
        if not err:
            self.file_name = mods.safe_file_name(self.file_name)
            if not self.file_name:
                err = "No file name in the url"
        if err:
            self.report({"ERROR"}, err)
            return {"CANCELLED"}
        self.confirmed = True
        return context.window_manager.invoke_props_dialog(
            self, width=520, title="Download texture mod?", confirm_text="Download")

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        col.label(text=f"Url: {self.url}", icon="URL")
        col.label(text=f"File: {self.file_name}", icon="FILE_ARCHIVE")
        col.label(text=f"Folder: {mods.get_mod_folder()}", icon="FILE_FOLDER")
        if os.path.exists(mods.get_mod_folder() + self.file_name):
            box = layout.box()
            box.label(text="The file already exists: it is selected without downloading", icon="INFO")
            box.prop(self, "overwrite")

    def execute(self, context):
        if not self.confirmed:
            self.report({"ERROR"}, "Mod downloads need the confirm dialog (invoke)")
            return {"CANCELLED"}
        target = mods.get_mod_folder() + mods.safe_file_name(self.file_name)
        if os.path.exists(target) and not self.overwrite:
            mods.select_mod(target)
            self.report({"INFO"}, f"Selected existing mod {os.path.basename(target)}")
            return {"FINISHED"}
        err = mods.start_download(self.url, self.file_name)
        if err:
            self.report({"ERROR"}, err)
            return {"CANCELLED"}
        self.report({"INFO"}, f"Downloading {self.file_name}")
        return {"FINISHED"}


_MOD_ITEMS = []    # enum items must stay referenced


def _mod_items(self, context):
    global _MOD_ITEMS
    try:
        folder = mods.get_mod_folder()
    except RuntimeError:
        folder = ""
    _MOD_ITEMS = [(n, n, folder + n, "FILE_ARCHIVE" if n.lower().endswith(".zip") else "FILE_FOLDER", i)
                  for i, n in enumerate(mods.list_mods())] or [("", "No mods in Skins/Stadium/Mod", "", "INFO", 0)]
    return _MOD_ITEMS


class TM_OT_TextureModSelect(Operator):
    """Select a texture mod (zip or folder) of Skins/Stadium/Mod as texture source"""
    bl_idname = "tm.texture_mod_select"
    bl_label = "Select Mod"
    bl_options = {"REGISTER", "INTERNAL"}
    bl_property = "mod"

    mod: EnumProperty(name="Mod", items=_mod_items)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        if not self.mod:
            self.report({"WARNING"}, "No mod selected")
            return {"CANCELLED"}
        mods.select_mod(mods.get_mod_folder() + self.mod)
        self.report({"INFO"}, f"Texture source: mod {self.mod}")
        return {"FINISHED"}


class TM_OT_TextureModCancel(Operator):
    """Cancel the running mod download"""
    bl_idname = "tm.texture_mod_cancel"
    bl_label = "Cancel Download"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        mods.cancel_download()
        return {"FINISHED"}


TEXTURE_MOD_CLASSES = (TM_OT_TextureModDownload, TM_OT_TextureModSelect, TM_OT_TextureModCancel)
