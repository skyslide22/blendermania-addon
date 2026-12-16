"""Install/update UI of the downloadable libraries, drawn by the Asset Library subpanels (panels/PT_AssetLibraries.py),
Texture Mods > Install & Update (addon textures only) and the TM Asset tab.

- TM2020 Material Assets Library: online library (Blender 5.3+ extension), its MaterialLib.txt, an existing
  offline copy (no download any more).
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
    "Online library (Blender 5.3+): materials are downloaded by Blender when used",
    "-> download the MaterialLib.txt too, it becomes the Material Lib setting",
    "An offline copy installed earlier is still used while it is there",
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
    "Where: <Trackmania>/Items/_Blendermania/Assets/InternalGameAssets",
    "-> registered in the Asset Browser as 'TM2020 Internal Game Assets' (import method Link)",
    "",
    "Own (custom) assets: create them in a .blend that is saved INSIDE the",
    "Trackmania Items folder (e.g. Items/_Blendermania/Assets/MyAssets/MyAssets.blend),",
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
    col.label(text="(e.g. Items/_Blendermania/Assets/MyAssets/MyAssets.blend)")


ADDON_TEXTURES_INFO = (
    "Legacy: addon textures & asset library (original Blendermania downloads)",
    "Only needed for the Legacy workflow, or for Standard without the Material Library",
    "(a linked material created with the Material Library uses the library's own textures)",
    "",
    "Install <Environment> Textures:",
    "-> downloads the game textures used by the ADDON shaders (viewport only)",
    "-> into Items/_Blendermania/Assets/DefaultTextures, nothing of it is exported",
    "Install Complete Asset Library:",
    "-> the addon material asset library (pre-made materials)",
    "",
    "The export uses the addon's MaterialLib.txt, no download needed for it.",
)


def draw_addon_textures(layout, tm_props, textures_only: bool = False, header: bool = True) -> None:
    """install box of the original addon downloads (game textures + material asset library);
    textures_only: only the texture download (Texture Mods tab, no Blender materials there);
    header=False: in a panel of its own (Asset Library > Legacy Textures), no box/title"""
    from .PT_DownloadProgress import render_donwload_progress_bar

    box = layout.box() if header else layout
    col = box.column(align=True)
    if header:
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


def _small(layout, *lines, icon: str = "NONE"):
    sub = layout.column(align=True)
    sub.scale_y = 0.8
    for i, line in enumerate(lines):
        sub.label(text=line, icon=icon if i == 0 else "NONE")
    return sub


def _draw_online_access(col) -> bool:
    """Allow Online Access warning + button; True when online access is on"""
    if getattr(bpy.app, "online_access", False):
        return True
    row = col.row()
    row.alert = True
    row.label(text="Allow Online Access is off", icon=ICON_ERROR)
    col.operator("extensions.userpref_allow_online_popup", text="Allow Online Access...", icon="WORLD")
    return False


def draw_material_library_online(layout, tm_props) -> None:
    """Material Library subpanel, Blender 5.3+: BigthirstyTM's remote asset library extension (installed state,
    version + update check, import method)"""
    from ..utils.MaterialAssetsLibrary import (get_online_library_state, get_online_library_entry,
                                               get_online_library_version, get_installed_library_info)
    from ..operators.OT_AssetLibrary import draw_update_check, get_update_check_result

    _small(layout, "Game materials + shaders (BigthirstyTM)")
    state = get_online_library_state()
    box = layout.box().column(align=True)
    if not state["supported"]:
        box.label(text="Online library: Blender 5.3+", icon=ICON_INFO)
        _small(box, "Older Blender: download the MaterialLib.txt below")
        return

    if state["library"]:
        row = box.row(align=True)
        row.label(text=f"Installed {get_online_library_version() or ''}".rstrip(), icon=ICON_CHECKED)
        row.operator("tm.check_asset_updates", text="", icon="FILE_REFRESH").library = "online"
        draw_update_check(box, "online")
        result = get_update_check_result("online") or {}
        if result.get("update"):
            box.operator("tm.update_online_material_library", text=f"Update to {result['latest']}", icon="IMPORT")
        _small(box, "Materials are downloaded when used")

        entry = get_online_library_entry()
        if entry is not None:
            box.separator()
            row = box.row(align=True)
            row.prop(entry, "import_method", text="Import")
            if entry.import_method == "APPEND":
                _small(box, "Append: a new copy on every drop (RoadTech.001, ...),", "Pack shares one material",
                       icon=ICON_INFO)
    else:
        if state["repo"]:
            box.label(text="Repository added, library not installed", icon=ICON_INFO)
        elif get_installed_library_info():
            box.label(text="Not added (Offline library is used)", icon=ICON_INFO)
        else:
            box.label(text="Not installed", icon=ICON_INFO)
        online = _draw_online_access(box)
        row = box.row()
        row.scale_y = 1.3
        row.enabled = online
        row.operator("tm.add_online_material_library", text="Install Online Library", icon="ADD")


def materiallib_missing(tm_props) -> bool:
    """TM2020: the Material Lib setting is empty or its file doesn't exist (any existing MaterialLib.txt is fine)"""
    from ..utils.Functions import is_game_maniaplanet
    if is_game_maniaplanet():
        return False
    path = bpy.path.abspath(tm_props.ST_materialLibPath or "")
    return not path or not os.path.isfile(path)


def draw_materiallib_warning(layout, tm_props) -> bool:
    """TM2020, only while no MaterialLib.txt is set / found: recommends BigthirstyTM's (download button, website,
    the offline library's if one is installed). Returns True when drawn."""
    from ..utils.MaterialAssetsLibrary import get_installed_library_path
    if not materiallib_missing(tm_props):
        return False
    col = layout.column(align=True)
    col.label(text="No MaterialLib.txt found", icon=ICON_INFO)
    _small(col, "Recommended: BigthirstyTM's (all game materials)")
    row = col.row(align=True)
    row.operator("tm.download_online_materiallib", text="Download MaterialLib.txt", icon="IMPORT")
    row.operator("view3d.tm_open_url", text="", icon=ICON_WEBSITE).url = MATERIAL_ONLINE_LIB_SITE
    offline = get_installed_library_path()
    if offline is not None:
        op = col.operator("wm.context_set_string", text="Use the Offline Library's", icon=ICON_CHECKED)
        op.data_path = "scene.tm_props.ST_materialLibPath"
        op.value = str(offline / "MaterialLib.txt")
    return True


def draw_materiallib(layout, tm_props) -> None:
    """MaterialLib.txt (export: game material list): the one in use, download/update of the online one"""
    from ..utils.MaterialAssetsLibrary import get_online_materiallib_file, get_installed_library_path
    from ..operators.OT_AssetLibrary import draw_update_check, get_update_check_result

    box = layout.box().column(align=True)
    row = box.row(align=True)
    row.label(text="MaterialLib.txt", icon="TEXT")
    row.operator("tm.check_asset_updates", text="", icon="FILE_REFRESH").library = "materiallib"
    _small(box, "Game materials the export can link to")

    current = bpy.path.abspath(tm_props.ST_materialLibPath or "")
    norm = lambda p: os.path.normcase(os.path.realpath(str(p))) if p else ""
    online_file = get_online_materiallib_file()
    offline = get_installed_library_path()
    online_selected = online_file is not None and norm(current) == norm(online_file)
    # the check compares the downloaded online file only: name it when another file is selected
    status_prefix = "" if online_selected else "Online version: "
    if online_selected:
        box.label(text="Online version, selected", icon=ICON_CHECKED)
    elif offline is not None and norm(current) == norm(offline / "MaterialLib.txt"):
        box.label(text="Offline library's, selected", icon=ICON_CHECKED)
    elif current and os.path.isfile(current):
        box.label(text=f"Selected: {os.path.basename(os.path.dirname(current))}/{os.path.basename(current)}",
                  icon=ICON_CHECKED)
    else:
        row = box.row()
        row.alert = True
        row.label(text="No MaterialLib.txt (needed for export)", icon=ICON_ERROR)
        if draw_materiallib_warning(box, tm_props):
            draw_update_check(box, "materiallib", status_prefix)
            return
    draw_update_check(box, "materiallib", status_prefix)

    result = get_update_check_result("materiallib") or {}
    text = ("Update MaterialLib.txt" if online_file is not None and result.get("update")
            else "Download MaterialLib.txt" if online_file is None else "Download again")
    box.operator("tm.download_online_materiallib", text=text, icon="IMPORT")


def draw_material_library_offline(layout, tm_props) -> None:
    """Offline foldout, only while an offline copy is installed (official Install-Library.ps1 or an older addon
    version): it is still used, the addon doesn't download it any more (the online library replaces it)"""
    from ..utils.MaterialAssetsLibrary import get_installed_library_info

    info = get_installed_library_info()
    if not info:
        return
    col = layout.column(align=True)
    col.label(text=f"Installed: {info.get('edition', '?')} {info.get('version', '?')} "
                   f"({info.get('materials', '?')} materials)", icon=ICON_CHECKED)
    _small(col, "Used instead of the online library while installed,", "no updates: remove it to use the online one")
    col.operator("view3d.tm_open_folder", text="Open Folder", icon=ICON_FOLDER).folder = info["path"]


def draw_bigthirsty_extras(layout) -> None:
    """Helpful Plugins subpanel, Blender 5.3+: optional BigthirstyTM add-on extensions (Studio Lights,
    Materials Toolbox), installed only on request"""
    from ..utils.MaterialAssetsLibrary import supports_online_library, get_extra_state
    col = layout.column(align=True)
    if not supports_online_library():
        _small(col, "Blender 5.3+ only", icon=ICON_INFO)
        return
    online = _draw_online_access(col)
    for i, extra in enumerate(BIGTHIRSTY_EXTRAS):
        state = get_extra_state(extra)
        if i:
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
    from ..operators.OT_AssetLibrary import (INTERNAL_ASSETS_TASK_KEY, draw_update_check, request_update_check,
                                             internal_assets_install_mode)

    info = get_internal_assets_info()
    col = layout.column(align=True)
    _small(col, "Game textures for custom materials", "and textures embedded with items")

    col.separator()
    status = col.box().column(align=True)
    row = status.row(align=True)
    if info:
        game = f", game {info['game_source']}" if info.get("game_source") else ""
        row.label(text=f"Installed: {info.get('version', '?')}{game}", icon=ICON_CHECKED)
    else:
        row.label(text="Not installed", icon=ICON_INFO)
    sub = row.row(align=True)
    sub.enabled = is_release_repository_configured()
    sub.operator("tm.check_asset_updates", text="", icon="FILE_REFRESH").library = "default"
    draw_update_check(status, "default")
    if info:
        cms = info.get("custom_materials")
        if cms is not None:
            _small(status, f"{cms} custom materials, {info.get('images', '?')} images",
                   f"{info.get('bitmaps', '?')} bitmaps, {info.get('texture_sets', '?')} texture sets")
        else:
            _small(status, f"{info.get('bitmaps', '?')} bitmaps, {info.get('images', '?')} images, "
                           f"{info.get('texture_sets', '?')} texture sets")
            _small(status, "Reinstall for ready-made custom materials", icon=ICON_INFO)
        blend = str(Path(info["path"]) / INTERNAL_ASSETS_BLEND)
        col.separator()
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

    col.separator()
    row = col.row(align=True)
    row.scale_y = 1.2
    row.enabled = is_release_repository_configured()
    if info and not is_running(INTERNAL_ASSETS_TASK_KEY):
        request_update_check("default")
    mode, latest = internal_assets_install_mode()
    text, icon = {"INSTALL": ("Install Internal Game Assets", "IMPORT"),
                  "UPDATE": (f"Update to {latest}", "IMPORT"),
                  "REINSTALL": ("Download Again", "FILE_REFRESH")}[mode]
    row.operator("tm.install_internal_assets", text=text, icon=icon)
    if not is_release_repository_configured():
        col.label(text="No release repository set (utils/Constants.py)", icon=ICON_ERROR)

    draw_task_status(col, INTERNAL_ASSETS_TASK_KEY)
    if is_running(INTERNAL_ASSETS_TASK_KEY):
        col.operator("tm.cancel_internal_assets", icon="CANCEL")

    if show_build:
        sub = col.box().column(align=True)
        sub.label(text="Build from game files")
        sub.prop(scene.tm_props, "ST_pakExtractPath", text="Pak Extract")
        row = sub.row(align=True)
        row.operator("tm.build_internal_assets", text="Build", icon="ADD")
        row.operator("tm.package_internal_assets", text="Package for Release", icon="PACKAGE")
