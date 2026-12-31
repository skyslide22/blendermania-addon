from pydoc import text
import bpy
from bpy.types import Panel
from ..ui.widgets.panels import ViewPanelMixin

from ..operators.OT_Settings import TM_OT_Settings_OpenMessageBox

from ..operators.OT_Textures import is_selected_modwork_enabled

from .PT_DownloadProgress import render_donwload_progress_bar
from ..ui.widgets.path_field import draw_path_field
from ..ui.widgets.progress import draw_task_status, is_running
from ..utils.Functions      import *
from ..utils.Dotnet         import *
from ..utils.Constants      import *
from .. import bl_info


class TM_PT_Textures(ViewPanelMixin, Panel):
    view_id = "textures"
    view_label = "Texture Mods"
    view_group = "Assets"

    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = "Texture Mods"
    bl_idname = "TM_PT_Textures"
    bl_order = 65
    
    @classmethod
    def view_poll(self, context):
        return is_selected_nadeoini_file_name_ok()

    def draw_header(self, context):
        layout = self.layout
        layout.label(icon=ICON_TEXTURE)

    def draw_header_preset(self, context):
        layout = self.layout
        tm_props = get_global_props()
        row = layout.row(align=True)

        col = row.column(align=True)
        op = col.operator("view3d.tm_open_messagebox", text="", icon=ICON_QUESTION)
        op.link = ""
        op.title = "Texture Mods Infos"
        op.infos = TM_OT_Settings_OpenMessageBox.get_text(
            "Here you can configure the texture sources (e.g. a texture mod)",
            "-> This is optional and can be kept empty (defaults will be used)",
            "-> Select a source folder to load all textures from",
            "----> You can also re-link all used textures, or reset to default",
            "----> Default textures are located in Items/_Blendermania/Assets/DefaultTextures/",
            "",
            "Install & Update",
            "-> You can install the game textures from a CDN",
            "-> Material libraries are installed in the Asset Library tab",
            "",
            "ModWork Folder",
            "-> Is used for development only, located in /Skins/<ENVIRONMENT>/ModWork",
            "-> Acts like a custom mod, but will be forced over EVERY map in-game",
            "-> Updates textures in real time in-game, .. well, if the game is not crashing..",
            "-> Runs only locally on your machine",
            "-> Is not zipped, should have a child folder named Image with DDS textures inside",
            "-> Can be enabled or disabled here (rename = disable)",
            # "----> ", 
            # "----> ", 
            # "----> ", 

        )


    def draw_custom_source(self, tm_props) -> bool:
        draw_path_field(self.layout, tm_props, "ST_TextureSource", "ROOT", folder=True, text="Path")

        return tm_props.ST_TextureSource != ""


    def draw_default_source(self) -> bool:
        return True

    
    def draw_modwork_source(self, tm_props) -> bool:
        modwork_enabled = is_selected_modwork_enabled()

        row = self.layout.row(align=True)
        row.alert = not modwork_enabled
        
        col = row.column(align=True)
        col.operator("view3d.tm_toggle_modwork", text="Enabled" if modwork_enabled else "Disabled", icon=ICON_TEXTURE, depress=modwork_enabled)
        
        if is_game_maniaplanet():
            col = row.column(align=True)
            col.prop(tm_props, "LI_DL_TextureEnvi", text="",)
        
        col = row.column(align=True)
        col.scale_x = 0.85
        col.enabled = modwork_enabled
        from ..utils.Functions import is_game_doc_path_known
        if is_game_doc_path_known():
            col.operator("view3d.tm_open_folder",    text="Open", icon=ICON_FOLDER).folder = get_game_doc_path_skins_envi()
        else:
            col.label(text="", icon='ERROR')

        return modwork_enabled
    
    
    def draw_mod_source(self, context, tm_props) -> bool:
        from ..operators.OT_TextureMods import draw_mod_download_status
        from ..utils.TextureMods import current_map_file, map_mod
        layout = self.layout
        draw_path_field(layout, tm_props, "ST_TextureMod", "MODS", glob="*.zip", allow_folder=True, text="Mod")
        row = layout.row(align=True)
        row.operator("tm.texture_mod_select", text="Select Mod", icon="FILE_FOLDER")
        row.operator("tm.texture_mod_download", text="Download Mod", icon="IMPORT").source = "AUTO"
        url_row = layout.row(align=True)
        url_row.prop(tm_props, "ST_TextureModUrl", text="", icon="URL")
        if not tm_props.ST_TextureModUrl:
            mod = map_mod(current_map_file(context), read=False)   # known after Import Mod / a download
            if mod:
                layout.label(text=f"Map mod: {mod['FileName']}", icon="FILE_ARCHIVE")
        draw_mod_download_status(layout)
        return tm_props.ST_TextureMod != ""


    def draw(self, context):

        layout = self.layout
        tm_props = get_global_props()

        tex_source = tm_props.ST_TextureSource
        tex_source_type = tm_props.LI_TextureSources

        row=layout.row()
        col_left = row.column()
        col_right = row.column()
        col_left.scale_x = 0.4

        col_left.label(text="Use")
        col_right.row().prop(tm_props, "LI_TextureSources", expand=True, text="Use")

        enable_update_btn = False

        if tex_source_type == "CUSTOM":
            enable_update_btn = self.draw_custom_source(tm_props)
        elif tex_source_type == "DEFAULT":
            enable_update_btn = self.draw_default_source()
        elif tex_source_type == "MODWORK":
            enable_update_btn = self.draw_modwork_source(tm_props)
        elif tex_source_type == "MOD":
            enable_update_btn = self.draw_mod_source(context, tm_props)

        btn_col = layout.column(align=True)
        btn_col.enabled = enable_update_btn
        row = btn_col.row(align=True)
        row.scale_y = 1.5
        row.operator("view3d.tm_update_texture_source", text="Update Textures", icon=ICON_UPDATE)
    
        row = btn_col.row()
        col_left = row.column(align=True)
        col_right = row.column(align=True)

        col_left.label(text="Prefer")
        col_right.row().prop(tm_props, "LI_TextureSourcePreferKind", expand=True)
    





class TM_PT_Textures_Install(Panel):
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = "Install & Update"
    bl_idname = "TM_PT_Textures_Install"
    bl_parent_id = "TM_PT_Textures"
    
    def draw(self, context):

        layout  = self.layout
        tm_props= get_global_props()

        from .LibraryInstallUI import draw_addon_textures
        # textures only: material libraries are installed in the Asset Library tab / Settings
        draw_addon_textures(layout, tm_props, textures_only=True)
        col = layout.column(align=True)
        col.scale_y = 0.8
        col.label(text="Material libraries: Asset Library tab", icon=ICON_INFO)

        layout.separator(factor=UI_SPACER_FACTOR)
