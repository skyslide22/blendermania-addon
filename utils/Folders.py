"""The folders Blendermania writes into the game's Items folder (one place for all names).

    Items/_Blendermania/
        README.txt          what each folder is, what is safe to delete (write_readme)
        Assets/             asset libraries: installs (InternalGameAssets, MaterialAssetsLibrary, AddonAssetsLibrary,
                            DefaultTextures) and the user's own libraries
        Cache/              safe to delete, rebuilt when needed (MapItemCache, ModCache, GbxImport)
        GbxAssets/          referenced by exported items, NOT safe to delete (LightAnims, ItemParts, FxEmitters)
        BugReports/         zips of the "Create Bug Report" button (utils/BugReport.py), safe to delete

A file with a project (utils/Projects.py) uses Items/<project>/ instead: _Gbx/ for GbxAssets, _Assets/ for its libraries.

Older versions wrote to Items/_BlenderAssets/... and Items/_Shared/...; nothing is moved (decision 2026-12-13):
an existing install / library is used where it is (install_dir), new installs and new files go to the new layout.
Work/, Skins/ and %APPDATA% are not part of this. Maps/_Blendermania/MapManifests holds the map export manifests
(map data, not item data: map_manifests_dir, README written by write_maps_readme).
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = "_Blendermania"
ASSETS = "Assets"
CACHE = "Cache"
GBX_ASSETS = "GbxAssets"
MAP_MANIFESTS = "MapManifests"
BUG_REPORTS = "BugReports"

# sub folders
INTERNAL_GAME_ASSETS = "InternalGameAssets"
MATERIAL_ASSETS_LIBRARY = "MaterialAssetsLibrary"
ADDON_ASSETS_LIBRARY = "AddonAssetsLibrary"
DEFAULT_TEXTURES = "DefaultTextures"
MAP_ITEM_CACHE = "MapItemCache"
MOD_CACHE = "ModCache"
GBX_IMPORT_CACHE = "GbxImport"
LIGHT_ANIMS = "LightAnims"
ITEM_PARTS = "ItemParts"
FX_EMITTERS = "FxEmitters"

# project folders, Items/<project>/ (utils/Projects.py)
PROJECT_FILE = "blendermania_project.json"
PROJECT_ASSETS = "_Assets"
PROJECT_GBX = "_Gbx"
PROJECT_BLENDS = "Blends"
PROJECT_LINKS = "Links"         # in _Gbx: one record per folder link (AssetFolderLinks)

# where older versions wrote (read only: still found and used, never written for new things)
OLD_ASSETS = "_BlenderAssets"
OLD_SHARED = "_Shared"
OLD_NAMES = {DEFAULT_TEXTURES: "Textures"}      # new name -> name of the folder in _BlenderAssets


# old <-> new layout, relative to Items (most specific first); used to relink files of .blends made with the other
# layout (ExternalData.rebase_on_local_items)
LAYOUT_PAIRS = [
    (f"{OLD_ASSETS}/Textures/", f"{ROOT}/{ASSETS}/{DEFAULT_TEXTURES}/"),
    (f"{OLD_ASSETS}/{MOD_CACHE}/", f"{ROOT}/{CACHE}/{MOD_CACHE}/"),
    (f"{OLD_ASSETS}/{MAP_ITEM_CACHE}/", f"{ROOT}/{CACHE}/{MAP_ITEM_CACHE}/"),
    (f"{OLD_ASSETS}/{LIGHT_ANIMS}/", f"{ROOT}/{GBX_ASSETS}/{LIGHT_ANIMS}/"),
    (f"{OLD_SHARED}/", f"{ROOT}/{GBX_ASSETS}/{ITEM_PARTS}/"),
    (f"{OLD_ASSETS}/", f"{ROOT}/{ASSETS}/"),
]


def layout_alternatives(rel: str) -> list[str]:
    """the same file in the other layout: 'Items'-relative path ('/' separators) -> other candidates"""
    low = rel.lower()
    for old, new in LAYOUT_PAIRS:
        if low.startswith(old.lower()):
            return [new + rel[len(old):]]
        if low.startswith(new.lower()):
            return [old + rel[len(new):]]
    return []


def items_dir() -> Path | None:
    """the game's Items folder (None if unknown / missing)"""
    try:
        from .Functions import get_game_doc_path_items
        path = Path(get_game_doc_path_items())
    except Exception:
        return None
    return path if path.is_absolute() and path.is_dir() else None


def _under(*parts: str) -> Path | None:
    items = items_dir()
    return items.joinpath(*parts) if items is not None else None


def root() -> Path | None:
    return _under(ROOT)


def assets_dir() -> Path | None:
    return _under(ROOT, ASSETS)


def cache_dir() -> Path | None:
    return _under(ROOT, CACHE)


def gbx_assets_dir() -> Path | None:
    return _under(ROOT, GBX_ASSETS)


def bug_reports_dir() -> Path | None:
    return _under(ROOT, BUG_REPORTS)


def map_manifests_dir() -> Path | None:
    """Maps/_Blendermania/MapManifests: sidecar manifests of exported maps (blendermania-dotnet MapManifest, the map
    holds the file id). None if the game folder is unknown."""
    try:
        from .Functions import get_game_doc_path_maps
        maps = Path(get_game_doc_path_maps())
    except Exception:
        return None
    return maps / ROOT / MAP_MANIFESTS if maps.is_absolute() and maps.is_dir() else None


def old_assets_dir() -> Path | None:
    """Items/_BlenderAssets (older versions; libraries and installs there are still used)"""
    return _under(OLD_ASSETS)


def old_shared_dir() -> Path | None:
    return _under(OLD_SHARED)


def project_assets_dir() -> Path | None:
    """Items/<project>/_Assets of the project set in this .blend"""
    from .Projects import file_project, project_dir
    folder = project_dir(file_project())
    return folder / PROJECT_ASSETS if folder is not None else None


def asset_roots() -> list[Path]:
    """folders that may hold asset libraries: the project's, the common Assets folder, then the old _BlenderAssets"""
    return [p for p in (project_assets_dir(), assets_dir(), old_assets_dir()) if p is not None]


def project_of(path) -> Path | None:
    """folder with a project file at or above path (no bpy: also called by the convert threads)"""
    path = Path(path)
    return next((p for p in (path, *path.parents) if (p / PROJECT_FILE).is_file()), None)


def same_path(a, b) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def install_dir(name: str) -> Path | None:
    """folder of an install (InternalGameAssets, MaterialAssetsLibrary, AddonAssetsLibrary, DefaultTextures):
    the existing one in the old _BlenderAssets if only that exists, else the new place (also for new installs)"""
    new = _under(ROOT, ASSETS, name)
    old = _under(OLD_ASSETS, OLD_NAMES.get(name, name))
    if new is not None and not new.is_dir() and old is not None and old.is_dir():
        return old
    return new


def new_install_dir(name: str) -> Path | None:
    """where a fresh install goes (always the new layout)"""
    return _under(ROOT, ASSETS, name)


def cache_sub(name: str) -> Path | None:
    return _under(ROOT, CACHE, name)


def gbx_assets_sub(name: str) -> Path | None:
    """folder for files exported items reference: in the project of this .blend, else the common GbxAssets"""
    from .Projects import active_dir
    if (project := active_dir()) is not None:
        return project / PROJECT_GBX / name
    return _under(ROOT, GBX_ASSETS, name)


def is_cache_path(path: str) -> bool:
    c = cache_dir()
    if c is None or not path:
        return False
    try:
        return os.path.normcase(os.path.realpath(path)).startswith(os.path.normcase(os.path.realpath(c)) + os.sep)
    except (OSError, ValueError):
        return False


def folder_size(path: Path | None) -> int:
    total = 0
    if path is None or not path.is_dir():
        return 0
    for dirpath, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(dirpath, f))
            except OSError:
                pass
    return total


_size_cache = {"time": 0.0, "value": 0}


def cache_size(max_age: float = 30.0) -> int:
    """size of the Cache folder in bytes (panels: walked at most every max_age seconds)"""
    import time
    now = time.monotonic()
    if now - _size_cache["time"] > max_age:
        _size_cache.update(time=now, value=folder_size(cache_dir()))
    return _size_cache["value"]


def invalidate_size_cache() -> None:
    _size_cache["time"] = 0.0


README_TEXT = """Blendermania folders
====================

This folder holds everything the Blendermania Blender addon writes into your Items folder.

Assets/      Asset libraries (shown in Blender's Asset Browser).
             InternalGameAssets, MaterialAssetsLibrary, AddonAssetsLibrary, DefaultTextures:
             downloads/installs, can be installed again from the addon (Settings / Asset Library tab).
             Other folders are your own asset libraries: keep them.

Cache/       SAFE TO DELETE at any time, rebuilt when needed.
             MapItemCache: list of items for map placing, item icons, items extracted from imported maps.
             ModCache:     unpacked texture mods for the Blender viewport.
             GbxImport:    Item.Gbx files converted for the importer (map real meshes), reused while unchanged.

GbxAssets/   NOT SAFE TO DELETE: items you exported reference these files.
             LightAnims: light animation images.  ItemParts: shared parts (meshes) of items.
             FxEmitters: particle emitters shared by items, one folder per .blend, with links to the texture
             folders they use. Emitters that changed leave their old file behind: to clean up, delete the folder of
             a .blend and export all its FX items again.
             If deleted, export the items again (maps with embedded items are not affected).

BugReports/  SAFE TO DELETE: zips made with the "Create Bug Report" button.

Projects: a .blend with a project (Project panel) writes the files of GbxAssets to Items/<project>/_Gbx instead, the
asset libraries of the project are in Items/<project>/_Assets.

Older Blendermania versions used Items/_BlenderAssets and Items/_Shared. Libraries and installs there are still
used, and items exported earlier may still reference files there: only delete them if you know they are unused.
The old _BlenderAssets/MapItemCache and _BlenderAssets/ModCache folders are no longer used and can be deleted.
"""


def write_readme() -> Path | None:
    """Items/_Blendermania/README.txt (written when missing or outdated)"""
    r = root()
    if r is None:
        return None
    path = r / "README.txt"
    try:
        if path.is_file() and path.read_text(encoding="utf-8") == README_TEXT:
            return path
        r.mkdir(parents=True, exist_ok=True)
        path.write_text(README_TEXT, encoding="utf-8")
    except OSError:
        return None
    return path


MAPS_README_TEXT = """Blendermania map data
=====================

MapManifests/  NOT SAFE TO DELETE: one small file per map export by the Blendermania Blender addon, telling which
               items of the map Blendermania placed (the map stores only the file id). Without it the next export
               can't replace those items: they are kept as items placed in the game editor.
"""


def write_maps_readme() -> Path | None:
    """Maps/_Blendermania/README.txt (written when missing or outdated)"""
    d = map_manifests_dir()
    if d is None:
        return None
    path = d.parent / "README.txt"
    try:
        if path.is_file() and path.read_text(encoding="utf-8") == MAPS_README_TEXT:
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(MAPS_README_TEXT, encoding="utf-8")
    except OSError:
        return None
    return path
