"""Blendermania tab > Asset Library, one subpanel per library:
Material Library (online library, MaterialLib.txt, Offline foldout), Internal Game Assets, Helpful Plugins,
Custom Asset Libraries (this file's declaration, libraries in Items/_Blendermania/Assets (+ old Items/_BlenderAssets),
create a new one) and Legacy Textures."""

from pathlib import Path

import bpy
from bpy.types import Panel

from ..ui.widgets.panels import ViewPanelMixin
from ..utils.Constants import *
from ..utils.Functions import is_selected_nadeoini_file_name_ok, is_game_trackmania2020, get_global_props
from ..utils import AssetLibraries as AL


ASSET_LIBRARY_INFO = (
    "Asset libraries are .blend files with assets you link into your item files.",
    "",
    "This file",
    "-> 'Declare as Asset Library' shows the TM Asset tab (create/export Bitmap, Image",
    "----> and Texture Set assets). Save the file inside Items/_Blendermania/Assets/<Name>/",
    "----> so items can reference the exported files and it appears in the list below",
    "",
    "Asset libraries",
    "-> all declared libraries found in Items/_Blendermania/Assets (and the old Items/_BlenderAssets)",
    "-> with a project (Project panel) also the ones in Items/<Project>/_Assets",
    "-> Import: adds it to the Blender preferences (Asset Browser), import method Link",
    "-> Remove: removes it from the preferences, the files stay",
    "-> Edit: opens its .blend",
    "",
    "Create New Custom Asset Library",
    "-> new empty .blend in Items/_Blendermania/Assets/<Name>/ or the project, declared and imported",
    "----> the current file stays open, use Edit to open the new library",
    "",
    "Libraries to download: Material Library, Internal Game Assets, Helpful Plugins, Legacy Textures",
)


class TM_PT_AssetLibraries(ViewPanelMixin, Panel):
    view_id = "asset_libraries"
    view_label = "Asset Library"
    view_group = "Assets"

    locals().update(PANEL_CLASS_COMMON_DEFAULT_PROPS)
    bl_label = "Asset Library"
    bl_idname = "TM_PT_AssetLibraries"
    bl_order = 60

    @classmethod
    def view_poll(cls, context):
        return is_selected_nadeoini_file_name_ok()

    def draw_header(self, context):
        self.layout.label(icon=ICON_ASSETS)

    def draw_header_preset(self, context):
        from .LibraryInstallUI import draw_info_button
        draw_info_button(self.layout, "Asset Library", ASSET_LIBRARY_INFO)

    def draw(self, context):
        # shared .blend files: relink libraries/textures to this PC's install, list what is missing
        self.layout.operator("tm.check_external_data", icon="LIBRARY_DATA_BROKEN")


class _AssetLibrariesSub(Panel):
    """subpanel of the Asset Library panel"""
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Blendermania"
    bl_parent_id = "TM_PT_AssetLibraries"
    bl_options = set()
    icon = "NONE"
    info: tuple = ()

    def draw_header(self, context):
        self.layout.label(icon=self.icon)

    def draw_header_preset(self, context):
        if self.info:
            from .LibraryInstallUI import draw_info_button
            draw_info_button(self.layout, self.bl_label, self.info)


class _TM2020Sub(_AssetLibrariesSub):
    @classmethod
    def poll(cls, context):
        return is_game_trackmania2020()


class TM_PT_AssetLibraries_Material(_TM2020Sub):
    """1. BigthirstyTM material library: online library (append mode, version), MaterialLib.txt, offline foldout"""
    bl_label = "Material Library"
    bl_idname = "TM_PT_AssetLibraries_Material"
    bl_order = 0
    icon = ICON_MATERIAL

    def draw_header_preset(self, context):
        from .LibraryInstallUI import draw_info_button, MATERIAL_LIBRARY_INFO
        row = self.layout.row(align=True)
        row.operator("view3d.tm_open_url", text="", icon=ICON_WEBSITE).url = MATERIAL_ONLINE_LIB_SITE
        draw_info_button(row, "Material Library", MATERIAL_LIBRARY_INFO)

    def draw(self, context):
        from .LibraryInstallUI import draw_material_library_online, draw_materiallib
        tm_props = get_global_props()
        draw_material_library_online(self.layout, tm_props)
        draw_materiallib(self.layout, tm_props)


class TM_PT_AssetLibraries_MaterialOffline(_TM2020Sub):
    """Material Library > Offline: shown only while an offline copy is installed (no download any more)"""
    bl_label = "Offline"
    bl_idname = "TM_PT_AssetLibraries_MaterialOffline"
    bl_parent_id = "TM_PT_AssetLibraries_Material"
    bl_options = {"DEFAULT_CLOSED"}
    icon = "PACKAGE"

    @classmethod
    def poll(cls, context):
        from ..utils.MaterialAssetsLibrary import get_installed_library_path
        return super().poll(context) and get_installed_library_path() is not None

    def draw(self, context):
        from .LibraryInstallUI import draw_material_library_offline
        draw_material_library_offline(self.layout, get_global_props())


class TM_PT_AssetLibraries_Internal(_TM2020Sub):
    """2. Internal Game Assets: installed version + update check, open the library .blend, install"""
    bl_label = "Internal Game Assets"
    bl_idname = "TM_PT_AssetLibraries_Internal"
    bl_order = 1
    icon = ICON_TEXTURE

    def draw_header_preset(self, context):
        from .LibraryInstallUI import draw_info_button, INTERNAL_ASSETS_INFO
        draw_info_button(self.layout, "Internal Game Assets", INTERNAL_ASSETS_INFO)

    def draw(self, context):
        from .LibraryInstallUI import draw_internal_assets
        draw_internal_assets(self.layout, context.scene, show_build=SHOW_INTERNAL_ASSETS_BUILD)


class TM_PT_AssetLibraries_Plugins(_TM2020Sub):
    """3. optional BigthirstyTM extensions (Studio Lights, Materials Toolbox), each with its installed state"""
    bl_label = "Helpful Plugins"
    bl_idname = "TM_PT_AssetLibraries_Plugins"
    bl_order = 2
    bl_options = {"DEFAULT_CLOSED"}
    icon = "PLUGIN"

    def draw_header_preset(self, context):
        self.layout.operator("view3d.tm_open_url", text="", icon=ICON_WEBSITE).url = MATERIAL_ONLINE_LIB_SITE

    def draw(self, context):
        from .LibraryInstallUI import draw_bigthirsty_extras
        draw_bigthirsty_extras(self.layout)


class TM_PT_AssetLibraries_Custom(_AssetLibrariesSub):
    """4. own asset libraries: declare this file, all libraries in Items/_Blendermania/Assets, create one"""
    bl_label = "Custom Asset Libraries"
    bl_idname = "TM_PT_AssetLibraries_Custom"
    bl_order = 3
    icon = "ASSET_MANAGER"
    info = ASSET_LIBRARY_INFO

    def draw(self, context):
        layout = self.layout
        self.draw_this_file(layout)
        layout.separator()
        self.draw_library_list(layout)

    # --- this file ------------------------------------------------------------------------------
    def draw_this_file(self, layout) -> None:
        from .LibraryInstallUI import is_blend_in_items_folder
        box = layout.box()
        col = box.column(align=True)
        col.label(text="This File", icon="FILE_BLEND")
        declared = AL.is_declared()
        # assets are referenced by their exported files: only a saved .blend inside Items can provide them
        if not bpy.data.filepath:
            warn = col.column(align=True)
            warn.alert = declared
            warn.label(text="Not saved yet", icon=ICON_ERROR if declared else ICON_INFO)
            warn.label(text="-> save it inside Trackmania/Items first")
        elif not is_blend_in_items_folder():
            warn = col.column(align=True)
            warn.alert = True
            warn.label(text="Not inside the Trackmania Items folder", icon=ICON_ERROR)
            warn.label(text="-> items can't use its exported assets")
        elif not AL.is_inside_assets_root(bpy.data.filepath):
            sub = col.column(align=True)
            sub.scale_y = 0.8
            sub.label(text="Not in Items/_Blendermania/Assets or a project's _Assets:", icon=ICON_INFO)
            sub.label(text="works, but isn't listed below")
        if declared:
            col.label(text="Asset library (TM Asset tab shown)", icon=ICON_CHECKED)
            col.separator()
            col.operator("tm.declare_asset_library", text="Undeclare", icon="X").declare = False
        else:
            col.separator()
            row = col.row(align=True)
            row.scale_y = 1.3
            row.operator("tm.declare_asset_library", text="Declare as Asset Library", icon=ICON_ASSETS).declare = True

    # --- libraries in Items/_Blendermania/Assets (+ old _BlenderAssets) ------------------------------------------
    def draw_library_list(self, layout) -> None:
        box = layout.box()
        col = box.column(align=True)
        row = col.row(align=True)
        row.label(text="Asset libraries", icon="ASSET_MANAGER")
        row.operator("tm.refresh_asset_libraries", text="", icon="FILE_REFRESH")
        root = AL.assets_root()
        if root is not None:
            row.operator("view3d.tm_open_folder", text="", icon=ICON_FOLDER).folder = str(root)

        if AL.is_migration_running():
            col.label(text="Moving the addon asset library...", icon="SORTTIME")

        libraries = AL.scan_libraries()
        if not libraries:
            sub = col.column(align=True)
            sub.scale_y = 0.8
            sub.label(text="No asset libraries found", icon=ICON_INFO)
        current = AL._norm(bpy.data.filepath) if bpy.data.filepath else None
        groups = AL.project_assets_root() is not None
        shown = None
        for entry in libraries:         # the project's come first
            if groups and entry["project"] != shown:
                shown = entry["project"]
                col.label(text="Project" if shown else "Common")
            lib_box = col.box()
            lib_col = lib_box.column(align=True)
            registered = AL.find_registered(entry["path"])
            row = lib_col.row(align=True)
            row.label(text=entry["name"], icon="ASSET_MANAGER")
            sub = row.row(align=True)
            sub.alignment = "RIGHT"
            sub.label(text="imported" if registered else "not imported", icon=ICON_CHECKED if registered else "BLANK1")
            row = lib_col.row(align=True)
            if registered:
                row.operator("tm.remove_asset_library", text="Remove", icon="REMOVE").folder = entry["path"]
            else:
                row.operator("tm.import_asset_library", text="Import", icon="IMPORT").folder = entry["path"]
            for blend in entry["blends"]:
                path = str(Path(entry["path"]) / blend)
                is_open = current == AL._norm(path)
                if len(entry["blends"]) == 1:
                    sub = row.row(align=True)
                else:
                    sub = lib_col.row(align=True)
                    sub.label(text=blend, icon="FILE_BLEND")
                sub.enabled = not is_open
                sub.operator("tm.edit_asset_library", text="Open" if is_open else "Edit",
                             icon="GREASEPENCIL").filepath = path

        col.separator()
        row = col.row(align=True)
        row.scale_y = 1.3
        row.operator("tm.create_asset_library", text="Create New Custom Asset Library", icon="ADD")


class TM_PT_AssetLibraries_Legacy(_AssetLibrariesSub):
    """5. original addon downloads (textures for the addon shaders + pre-made materials)"""
    bl_label = "Legacy Textures"
    bl_idname = "TM_PT_AssetLibraries_Legacy"
    bl_order = 4
    bl_options = {"DEFAULT_CLOSED"}
    icon = ICON_TEXTURE

    def draw_header_preset(self, context):
        from .LibraryInstallUI import draw_info_button, ADDON_TEXTURES_INFO
        draw_info_button(self.layout, "Legacy addon textures", ADDON_TEXTURES_INFO)

    def draw(self, context):
        from .LibraryInstallUI import draw_addon_textures
        draw_addon_textures(self.layout, get_global_props(), header=False)


# registered after TM_PT_AssetLibraries (a view panel, registered with the views); parents before children
ASSET_LIBRARY_SUBPANELS = (
    TM_PT_AssetLibraries_Material,
    TM_PT_AssetLibraries_MaterialOffline,
    TM_PT_AssetLibraries_Internal,
    TM_PT_AssetLibraries_Plugins,
    TM_PT_AssetLibraries_Custom,
    TM_PT_AssetLibraries_Legacy,
)
