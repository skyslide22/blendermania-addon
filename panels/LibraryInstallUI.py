"""Install/update UI of the two downloadable asset libraries, shared by the Asset Library panel,
Texture Mods > Install & Update (addon textures only) and the TM Asset tab.

- TM2020 Material Assets Library: materials + shaders + MaterialLib.txt. Promoted (required look) only with
  Constants.PROMOTE_MATERIAL_ASSETS_LIBRARY, otherwise the original addon downloads (draw_addon_textures) come first.
- TM2020 Internal Game Assets: game images/bitmaps/tree texture sets + custom materials. Images in custom materials
  are referenced from the game (nothing embedded, no export); Texture.Gbx export only for bitmaps (trees, fx).
"""

import os

import bpy

from ..operators.OT_Settings import TM_OT_Settings_OpenMessageBox
from ..ui.widgets.progress import draw_task_status, is_running
from ..utils.Constants import *


MATERIAL_LIBRARY_INFO = (
    "TM2020 Material Assets Library (community project by BigthirstyTM)",
    "",
    "WHAT: all 847 Nadeo game materials as Blender materials with game-like shaders,",
    "----> textures and the MaterialLib.txt (list of materials the converter knows)",
    "WHY: the export needs the MaterialLib.txt to link your materials to game materials,",
    "----> the material panel copies the library shader so the viewport looks like the game",
    "WHEN: install it once before your first export, update when a new version is out",
    "----> used EVERY time you create/update a material or export an item",
    "",
    "Where: <Trackmania>/Items/_BlenderAssets/MaterialAssetsLibrary",
    "-> registered in the Asset Browser as 'TM2020 Material Assets Library'",
    "-> the Material Lib setting is switched to its MaterialLib.txt",
    "Editions: 'materials-only' (~2.3 GB) or 'complete' (~3.3 GB, extra textures)",
    "Nothing of it is embedded in maps: items link the game materials",
)

INTERNAL_ASSETS_INFO = (
    "TM2020 Internal Game Assets",
    "",
    "WHAT: the game's textures as assets: Images (.dds), Bitmaps (Texture.Gbx),",
    "----> Texture Sets (from the game's trees) and ready-made Custom Materials",
    "WHY: game textures on your meshes (custom materials) without extracting game files",
    "----> normal items with library (linked) materials do NOT need it",
    "",
    "Custom materials: game images are referenced inside the game,",
    "----> nothing is embedded and nothing has to be exported. Ready to use.",
    "Bitmaps (particle fx, tree leaves) and texture sets (trees) use copies under Items:",
    "----> they ARE embedded in maps, and bitmaps need their Texture.Gbx:",
    "----> open the library .blend once and run TM Asset > Export > Export All",
    "",
    "Where: <Trackmania>/Items/_BlenderAssets/InternalGameAssets",
    "-> registered in the Asset Browser as 'TM2020 Internal Game Assets' (import method Link)",
    "",
    "Own (custom) assets: create them in a .blend that is saved INSIDE the",
    "Trackmania Items folder (e.g. Items/_BlenderAssets/MyAssets/MyAssets.blend),",
    "export them there and link them into your item files. Assets in a .blend",
    "outside the Items folder (or unsaved) can't be referenced by items.",
)


def draw_info_button(layout, title: str, lines) -> None:
    op = layout.operator("view3d.tm_open_messagebox", text="", icon=ICON_QUESTION)
    op.link = ""
    op.title = title
    op.infos = TM_OT_Settings_OpenMessageBox.get_text(*lines)


def _items_folder() -> str | None:
    from ..utils.Functions import get_game_doc_path_items
    try:
        path = get_game_doc_path_items()
    except Exception:
        return None
    return os.path.normcase(os.path.realpath(path)) if path and os.path.isdir(path) else None


def is_blend_in_items_folder(filepath: str | None = None) -> bool:
    """assets are referenced by gbx path, so only a saved .blend inside the game Items folder can provide them"""
    filepath = bpy.data.filepath if filepath is None else filepath
    items = _items_folder()
    if not filepath or not items:
        return False
    blend = os.path.normcase(os.path.realpath(filepath))
    return blend.startswith(items.rstrip("\\/") + os.sep)


def draw_custom_assets_location_warning(layout) -> None:
    """own assets are only usable from a saved .blend inside Trackmania/Items"""
    if is_blend_in_items_folder():
        return
    box = layout.box()
    col = box.column(align=True)
    col.alert = True
    if not bpy.data.filepath:
        col.label(text="This file is not saved", icon=ICON_ERROR)
    else:
        col.label(text="This file is not inside the Trackmania Items folder", icon=ICON_ERROR)
    col.label(text="Assets created here can't be used by items:")
    col.label(text="save the .blend inside Trackmania/Items first")
    col.label(text="(e.g. Items/_BlenderAssets/MyAssets/MyAssets.blend)")


ADDON_TEXTURES_INFO = (
    "Legacy: addon textures & asset library (original Blendermania downloads)",
    "Only needed for the Legacy workflow, or for Standard without the Material Library",
    "(a linked material created with the Material Library uses the library's own textures)",
    "",
    "Install <Environment> Textures:",
    "-> downloads the game textures used by the ADDON shaders (viewport only)",
    "-> into Items/_BlenderAssets/Textures, nothing of it is exported",
    "Install Complete Asset Library:",
    "-> the addon material asset library (pre-made materials)",
    "",
    "The export uses the addon's MaterialLib.txt, no download needed for it.",
)


def draw_addon_textures(layout, tm_props, textures_only: bool = False) -> None:
    """install box of the original addon downloads (game textures + material asset library);
    textures_only: only the texture download (Texture Mods tab, no Blender materials there)"""
    from .PT_DownloadProgress import render_donwload_progress_bar

    box = layout.box()
    col = box.column(align=True)
    row = col.row(align=True)
    row.label(text="Legacy: Addon Textures" if textures_only else "Legacy: Addon Textures & Asset Library",
              icon=ICON_TEXTURE)
    draw_info_button(row, "Legacy addon textures", ADDON_TEXTURES_INFO)
    sub = col.column(align=True)
    sub.scale_y = 0.8
    if textures_only:
        sub.label(text="Game textures for the addon shaders (viewport only)")
    else:
        sub.label(text="Old addon shaders' textures + pre-made materials")
    sub.label(text="Only for Legacy, or without the Material Library", icon=ICON_INFO)
    col.separator()

    idle = tm_props.CB_DL_ProgressRunning is False
    row = col.row(align=True)
    row.enabled = idle
    row.operator("view3d.tm_installgametextures", text=f"Install {tm_props.LI_DL_TextureEnvi} Textures", icon=ICON_TEXTURE)
    if not textures_only:
        row = col.row(align=True)
        row.enabled = idle
        row.operator("view3d.tm_installgameassetslibrary", text="Install Complete Asset Library", icon=ICON_ASSETS)
    render_donwload_progress_bar(box)


def draw_material_library(layout, tm_props, compact: bool = False) -> None:
    """install / update box of the TM2020 Material Assets Library
    (required look with PROMOTE_MATERIAL_ASSETS_LIBRARY, otherwise optional/beta)"""
    from ..utils.MaterialAssetsLibrary import get_installed_library_info, get_online_library_entry
    from ..operators.OT_AssetLibrary import draw_update_check

    promoted = PROMOTE_MATERIAL_ASSETS_LIBRARY
    info = get_installed_library_info()
    box = layout.box()
    col = box.column(align=True)
    row = col.row(align=True)
    row.label(text="Material Library", icon=ICON_MATERIAL)
    row.operator("view3d.tm_open_url", text="", icon=ICON_WEBSITE).url = MATERIAL_ASSETS_LIB_URL
    draw_info_button(row, "Material Library", MATERIAL_LIBRARY_INFO)

    sub = col.column(align=True)
    sub.scale_y = 0.8
    sub.label(text="Game materials + shaders (BigthirstyTM)")
    if promoted:
        sub.label(text="Needed for every export", icon=ICON_INFO)
    else:
        sub.label(text="Recommended: game look for linked materials", icon=ICON_INFO)

    col.separator()
    if info:
        col.label(text=f"Installed: {info.get('edition', '?')} {info.get('version', '?')} "
                       f"({info.get('materials', '?')} materials)", icon=ICON_CHECKED)
        if not compact:
            row = col.row(align=True)
            row.operator("view3d.tm_open_folder", text="Open Folder", icon=ICON_FOLDER).folder = info["path"]
            row.operator("tm.check_asset_updates", text="Check for Updates", icon="FILE_REFRESH").library = "material"
            draw_update_check(col, "material")
    elif get_online_library_entry() is not None:
        pass  # linked online library: its own box shows the state, "Not installed" would be wrong
    elif promoted:
        row = col.row()
        row.alert = True
        row.label(text="Not installed (needed!)", icon=ICON_ERROR)
    else:
        col.label(text="Not installed", icon=ICON_INFO)

    _draw_online_material_library(col, tm_props)

    col.separator()
    from ..utils.MaterialAssetsLibrary import supports_online_library
    if supports_online_library():
        col.label(text="Offline (zip download, all Blender versions):")
    row = col.row(align=True)
    row.prop(tm_props, "LI_DL_MaterialAssetsEdition", expand=True)
    row = col.row(align=True)
    row.scale_y = 1.4 if promoted else 1.0
    row.operator("view3d.tm_install_material_assets_library",
                 text="Update / Reinstall Material Library" if info else "Install Material Library", icon=ICON_ASSETS)

    key = "view3d.tm_install_material_assets_library"
    draw_task_status(col, key)
    if is_running(key):
        col.operator("view3d.tm_cancel_material_assets_library", icon="CANCEL")


def _draw_online_material_library(col, tm_props) -> None:
    """Blender 5.3+: BigthirstyTM's remote asset library extension + its MaterialLib.txt"""
    from ..utils.MaterialAssetsLibrary import get_online_library_state
    state = get_online_library_state()
    col.separator()
    if not state["supported"]:
        sub = col.column(align=True)
        sub.scale_y = 0.8
        sub.label(text="Blender 5.3+: online library (downloads on demand)", icon=ICON_INFO)
        return
    box = col.box().column(align=True)
    row = box.row(align=True)
    row.label(text="Online library (Blender 5.3+)", icon="URL")
    row.operator("view3d.tm_open_url", text="", icon=ICON_WEBSITE).url = MATERIAL_ONLINE_LIB_SITE
    if state["library"]:
        box.label(text=f"Added: {MATERIAL_ONLINE_LIB_NAME}", icon=ICON_CHECKED)
        sub = box.column(align=True)
        sub.scale_y = 0.8
        sub.label(text="Materials are downloaded when used")
        from ..utils.MaterialAssetsLibrary import get_online_library_entry
        entry = get_online_library_entry()
        if entry is not None:
            row = box.row(align=True)
            row.alert = entry.import_method != "APPEND"
            row.prop(entry, "import_method", text="Import")
            if entry.import_method != "APPEND":
                sub = box.column(align=True)
                sub.scale_y = 0.8
                sub.alert = True
                sub.label(text="Pack: read-only materials, no moving texture preview", icon=ICON_ERROR)
    elif state["repo"]:
        box.label(text="Repository added, library not installed yet", icon=ICON_INFO)
    else:
        box.label(text="Materials are downloaded by Blender when used")
    if not state["online"]:
        row = box.row()
        row.alert = True
        row.label(text="Allow Online Access is off", icon=ICON_ERROR)
        box.operator("extensions.userpref_allow_online_popup", text="Allow Online Access...", icon="WORLD")
    if not state["library"]:
        row = box.row()
        row.enabled = state["online"]
        row.operator("tm.add_online_material_library", icon="ADD")
    lib = os.path.normcase(bpy.path.abspath(tm_props.ST_materialLibPath or ""))
    online_lib = lib.endswith(os.path.normcase(os.path.join("online", "materiallib.txt")))
    row = box.row(align=True)
    row.operator("tm.download_online_materiallib",
                 text="Update MaterialLib.txt" if online_lib else "Download MaterialLib.txt", icon="IMPORT")
    if state["library"] and not online_lib:
        box.label(text="The export needs the MaterialLib.txt", icon=ICON_INFO)


def draw_bigthirsty_extras(layout) -> None:
    """Blender 5.3+: optional BigthirstyTM add-on extensions (Studio Lights, Materials Toolbox), install on request"""
    from ..utils.MaterialAssetsLibrary import supports_online_library, get_extra_state
    if not supports_online_library():
        return
    box = layout.box()
    col = box.column(align=True)
    row = col.row(align=True)
    row.label(text="Optional Additions", icon="PLUGIN")
    row.operator("view3d.tm_open_url", text="", icon=ICON_WEBSITE).url = MATERIAL_ONLINE_LIB_SITE
    online = bool(getattr(bpy.app, "online_access", False))
    if not online:
        row = col.row()
        row.alert = True
        row.label(text="Allow Online Access is off", icon=ICON_ERROR)
        col.operator("extensions.userpref_allow_online_popup", text="Allow Online Access...", icon="WORLD")
    for extra in BIGTHIRSTY_EXTRAS:
        state = get_extra_state(extra)
        col.separator()
        sub = col.box().column(align=True)
        row = sub.row(align=True)
        row.label(text=extra["name"], icon=extra["icon"])
        row.operator("view3d.tm_open_url", text="", icon=ICON_WEBSITE).url = extra["site"]
        info = sub.column(align=True)
        info.scale_y = 0.8
        for line in extra["lines"]:
            info.label(text=line)
        if state["installed"]:
            row = sub.row(align=True)
            if state["enabled"]:
                row.label(text="Installed", icon=ICON_CHECKED)
            else:
                row.label(text="Installed, disabled", icon=ICON_INFO)
                op = row.operator("tm.bigthirsty_extra", text="Enable")
                op.key, op.action = extra["key"], "ENABLE"
            op = row.operator("tm.bigthirsty_extra", text="", icon="TRASH")
            op.key, op.action = extra["key"], "REMOVE"
        else:
            info.label(text=extra["size"])
            row = sub.row()
            row.enabled = online
            op = row.operator("tm.bigthirsty_extra", text=f"Install {extra['name']}", icon="IMPORT")
            op.key, op.action = extra["key"], "INSTALL"


def draw_internal_assets(layout, scene, show_build: bool = False) -> None:
    """install / update box of the TM2020 Internal Game Assets (+ build from a pak extract for maintainers)"""
    from pathlib import Path
    from ..utils.InternalGameAssets import (get_internal_assets_info, is_release_repository_configured,
                                              INTERNAL_ASSETS_LIB_NAME, INTERNAL_ASSETS_BLEND)
    from ..operators.OT_AssetLibrary import INTERNAL_ASSETS_TASK_KEY, draw_update_check

    info = get_internal_assets_info()
    box = layout.box()
    col = box.column(align=True)
    row = col.row(align=True)
    row.label(text="Internal Game Assets", icon=ICON_TEXTURE)
    draw_info_button(row, "Internal Game Assets", INTERNAL_ASSETS_INFO)

    sub = col.column(align=True)
    sub.scale_y = 0.8
    sub.label(text="Game textures + custom materials")
    sub.label(text="Custom materials: no embedding needed", icon=ICON_INFO)

    col.separator()
    if info:
        game = f", game {info['game_source']}" if info.get("game_source") else ""
        col.label(text=f"Installed: {info.get('version', '?')}{game}", icon=ICON_CHECKED)
        cms = info.get("custom_materials")
        if cms is not None:
            col.label(text=f"{cms} custom materials, {info.get('images', '?')} images")
            col.label(text=f"{info.get('bitmaps', '?')} bitmaps, {info.get('texture_sets', '?')} texture sets")
        else:
            col.label(text=f"{info.get('bitmaps', '?')} bitmaps, {info.get('images', '?')} images, "
                           f"{info.get('texture_sets', '?')} texture sets")
            col.label(text="Rebuild/update for ready-made custom materials", icon=ICON_INFO)
        blend = str(Path(info["path"]) / INTERNAL_ASSETS_BLEND)
        row = col.row(align=True)
        is_open = os.path.normcase(bpy.data.filepath) == os.path.normcase(blend)
        sub = row.row(align=True)
        sub.enabled = not is_open
        sub.operator("tm.edit_asset_library", text="Library .blend is open" if is_open else "Open Library .blend",
                     icon="FILE_BLEND").filepath = blend
        row.operator("wm.path_open", text="", icon="FILE_FOLDER").filepath = info["path"]

        # Texture.Gbx are only needed for Bitmap assets (particle fx, tree leaves/texture sets); custom materials
        # reference the game images directly -> optional, no warning
        gbx = info.get("exported")
        bitmaps = info.get("bitmaps", 0) or 0
        if gbx is not None and bitmaps and gbx < bitmaps and not is_running(INTERNAL_ASSETS_TASK_KEY):
            note = col.box().column(align=True)
            note.scale_y = 0.8
            note.label(text=f"Bitmaps: {gbx}/{bitmaps} Texture.Gbx exported", icon=ICON_INFO)
            note.label(text="Only needed for particle fx / trees")
            note.label(text="(library .blend: TM Asset > Export All)" if not is_open
                       else "(TM Asset > Export > Export All)")
    else:
        col.label(text="Not installed", icon=ICON_INFO)

    col.separator()
    row = col.row(align=True)
    row.scale_y = 1.2
    sub = row.row(align=True)
    sub.enabled = is_release_repository_configured()
    sub.operator("tm.install_internal_assets",
                 text="Update Internal Game Assets" if info else "Install Internal Game Assets", icon="IMPORT")
    row.operator("tm.check_asset_updates", text="", icon="FILE_REFRESH").library = "default"
    if not is_release_repository_configured():
        col.label(text="No release repository set (utils/Constants.py)", icon=ICON_ERROR)
    draw_update_check(col, "default")

    draw_task_status(col, INTERNAL_ASSETS_TASK_KEY)
    if is_running(INTERNAL_ASSETS_TASK_KEY):
        col.operator("tm.cancel_internal_assets", icon="CANCEL")

    if show_build:
        sub = box.box().column(align=True)
        sub.label(text="Build from game files")
        sub.prop(scene.tm_props, "ST_pakExtractPath", text="Pak Extract")
        row = sub.row(align=True)
        row.operator("tm.build_internal_assets", text="Build", icon="ADD")
        row.operator("tm.package_internal_assets", text="Package for Release", icon="PACKAGE")
