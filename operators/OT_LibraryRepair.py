import bpy
from bpy.types import Operator

from ..utils import MaterialAssetsLibrary as MAL


class TM_OT_RepairLibraryMaterials(Operator):
    """Materials linked from a library file that no longer exists, or link materials whose textures are missing: replace them with the same materials of the installed Material Library (online library: downloads them). Veget, FX and own textures are relinked by file name instead"""
    bl_idname = "view3d.tm_repair_library_materials"
    bl_label = "Replace Missing Library Materials"
    bl_options = {"REGISTER", "UNDO"}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=460, title="Replace Missing Library Materials",
                                                          confirm_text="Replace")

    def draw(self, context):
        col = self.layout.column(align=True)
        col.label(text=f"{MAL.missing_library_material_count()} material(s) come from a missing library file or miss their textures.")
        col.label(text="They are replaced by full copies from the installed Material Library;")
        col.label(text="link, physics, gameplay and colour settings are kept.")
        col.separator()
        warn = col.column(align=True)
        warn.alert = True
        warn.label(text="The copies bring their textures into this .blend:", icon="ERROR")
        warn.label(text="the file can grow by hundreds of MB (about 15 MB per material).", icon="BLANK1")
        col.separator()
        col.label(text="Undo with Ctrl+Z, or close without saving.", icon="INFO")

    def execute(self, context):
        if MAL.get_installed_library_path() is None and MAL.get_online_library_entry() is None:
            self.report({"ERROR"}, "No Material Library installed: install it first (Asset Library panel)")
            return {"CANCELLED"}
        replaced, failed = MAL.repair_missing_library_materials()
        if failed:
            self.report({"WARNING"}, f"{replaced} replaced, not in the library: {', '.join(sorted(set(failed)))}")
        else:
            self.report({"INFO"}, f"{replaced} material(s) replaced, save the file to keep it")
        old_textures = [i for i in bpy.data.images if i.users and MAL._image_is_missing(i)
                        and "_blenderassets/textures/" in i.filepath.replace("\\", "/").lower()]
        if old_textures:
            self.report({"WARNING"}, f"{len(old_textures)} image(s) still point to the removed Items/_BlenderAssets/Textures: "
                                     "install the addon textures again (Settings), they are relinked on the next load")
        return {"FINISHED"}
