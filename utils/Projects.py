"""Projects: one folder in Items that holds everything several people share (e.g. as a git repository).

    Items/<project>/
        blendermania_project.json   marks the folder as a project (Folders.PROJECT_FILE)
        .gitignore                  folder links and backups stay out of git
        Blends/                     .blend files (only a suggestion, they can be anywhere)
        _Assets/<library>/          asset libraries of the project (AssetLibraries.assets_roots)
        _Gbx/                       files the exported items reference (Folders.gbx_assets_sub), instead of
                                    Items/_Blendermania/GbxAssets
        <collections>/x.Item.Gbx    exported items

`Scene.tm_project` = folder name, empty = no project (everything as without projects). It is the same in all scenes of
a file. A file saved inside a project folder gets its project by itself. Only the Standard workflow exports into it."""
import json
import time
from pathlib import Path

import bpy
from bpy.app.handlers import persistent

from ..properties.PropertyIdentifiers import CollectionProp
from . import Folders

FORMAT = 1
CACHE_SECONDS = 3.0     # panels ask on every redraw

GITIGNORE = """# written by Blendermania
# folder links to asset libraries: git would commit a copy of the whole library.
# They are listed in _Gbx/Links and made again by the addon (Project panel > Repair Folder Links)
_Assets_*/
/_Gbx/FxEmitters/*/
*.blend[0-9]*
*.blend@
"""


# -----------------------------
# project of this file
# -----------------------------
def file_project() -> str:
    """project set in this .blend ('' = none)"""
    return next((s.tm_project for s in bpy.data.scenes if s.library is None and s.tm_project), "")


def active_project() -> str:
    """project the export writes into ('' = none, also in the Legacy workflow)"""
    from .Wiki import is_extended_active
    name = file_project()
    return name if name and is_extended_active() else ""


def project_dir(name: str) -> Path | None:
    items = Folders.items_dir()
    return items / name if items is not None and name else None


def active_dir() -> Path | None:
    return project_dir(active_project())


def item_project() -> str:
    """project whose folder the items are exported into ('' = item paths as without a project; the files the items use and
    the asset libraries are in the project anyway)"""
    return active_project() if all(s.tm_project_items for s in bpy.data.scenes if s.library is None) else ""


def in_project(rel_path: str) -> str:
    """item path below Items -> the same inside the project (item_project). A root collection named like the project is the
    project folder (not twice), an item directly at the top still goes into the folder"""
    name = item_project()
    if not name:
        return rel_path
    first, _, rest = rel_path.partition("/")
    return f"{name}/{rest}" if rest and first.lower() == name.lower() else f"{name}/{rel_path}"


def clean_name(name: str) -> str:
    """allowed folder name; the spelling of an existing project wins (item paths have to be equal for everybody)"""
    from .Functions import safe_name
    name = safe_name(name.strip()).lstrip("_")
    return next((p for p in project_names() if p.lower() == name.lower()), name)


# -----------------------------
# project folders
# -----------------------------
_cache: dict[str, tuple[float, object]] = {}


def _cached(key: str, make):
    hit = _cache.get(key)
    if hit is None or time.monotonic() - hit[0] > CACHE_SECONDS:
        hit = _cache[key] = (time.monotonic(), make())
    return hit[1]


def refresh() -> None:
    from . import AssetLibraries
    _cache.clear()
    AssetLibraries.invalidate_scan()


def _read_project_file(folder: Path) -> dict:
    try:
        data = json.loads((folder / Folders.PROJECT_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def project_names() -> list[str]:
    """folders in Items with a project file"""
    def scan() -> list[str]:
        items = Folders.items_dir()
        try:
            return sorted((p.name for p in items.iterdir() if (p / Folders.PROJECT_FILE).is_file()), key=str.lower) if items else []
        except OSError:
            return []
    return _cached("names", scan)


def is_initialized(name: str) -> bool:
    def check() -> bool:
        folder = project_dir(name)
        return folder is not None and (folder / Folders.PROJECT_FILE).is_file() and (folder / Folders.PROJECT_ASSETS).is_dir()
    return _cached(f"init {name}", check)


def ensure_project(name: str, all_folders: bool = False) -> Path | None:
    """project folder with its project file and .gitignore, existing files are kept (the export calls this too);
    all_folders: also the folders the user fills"""
    folder = project_dir(name)
    if folder is None:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    if all_folders:
        for sub in (Folders.PROJECT_BLENDS, Folders.PROJECT_ASSETS):
            (folder / sub).mkdir(exist_ok=True)
    marker = folder / Folders.PROJECT_FILE
    if not marker.is_file():
        marker.write_text(json.dumps({"format": FORMAT, "name": name}, indent=2) + "\n", encoding="utf-8")
        _cache.clear()
    ignore = folder / ".gitignore"
    old = ignore.read_text(encoding="utf-8", errors="replace") if ignore.is_file() else ""
    have = {line.strip() for line in old.splitlines()}
    if any(line not in have for line in GITIGNORE.splitlines() if not line.startswith("#")):
        gap = "" if not old else "\n" if old.endswith("\n") else "\n\n"
        ignore.write_text(old + gap + GITIGNORE, encoding="utf-8")
    if all_folders:
        refresh()
    return folder


def project_folder_of(filepath: str) -> tuple[Path, str] | None:
    """(folder, project name) if the file is inside a project folder of the Items folder. The names differ if somebody
    cloned the repository into a folder with another name"""
    items = Folders.items_dir()
    folder = Folders.project_of(filepath) if filepath else None
    if folder is None or items is None or not Folders.same_path(folder.parent, items):
        return None
    return folder, str(_read_project_file(folder).get("name") or folder.name)


def renamed_folder() -> tuple[str, str] | None:
    """(folder name, name it has to have) if this file is in a project folder with a wrong name"""
    found = _cached(f"of {bpy.data.filepath}", lambda: project_folder_of(bpy.data.filepath))
    return (found[0].name, found[1]) if found and found[0].name.lower() != found[1].lower() else None


# -----------------------------
# folder links (not in git, made again from their records)
# -----------------------------
def missing_links(name: str) -> list[str]:
    from .AssetFolderLinks import missing_project_links
    folder = project_dir(name)
    return _cached(f"links {name}", lambda: missing_project_links(folder)) if folder is not None else []


def repair_links(name: str) -> tuple[int, list[str]]:
    from .AssetFolderLinks import repair_project_links
    folder = project_dir(name)
    result = repair_project_links(folder) if folder is not None else (0, [])
    _cache.clear()
    return result


# -----------------------------
# property + handlers
# -----------------------------
_setting = False    # set by the addon: no message, no recursion


def set_project(name: str) -> None:
    global _setting
    _setting = True
    try:
        for scene in bpy.data.scenes:
            if scene.library is None and scene.tm_project != name:
                scene.tm_project = name
    finally:
        _setting = False
    refresh()


def _on_changed(self, _context) -> None:
    if _setting:
        return
    set_project(clean_name(self.tm_project))
    if not bpy.app.background and item_project():
        _warn_moved_items(file_project())


def _on_items_changed(self, _context) -> None:
    for scene in bpy.data.scenes:       # same in all scenes; equal values are not set again (no endless updates)
        if scene.library is None and scene.tm_project_items != self.tm_project_items:
            scene.tm_project_items = self.tm_project_items


def _warn_moved_items(name: str) -> None:
    from .Functions import show_report_popup
    folder = f"{name}/".lower() if name else ""
    paths = [getattr(c, CollectionProp.ITEM_GBX_PATH, "") for c in bpy.data.collections if c.library is None]
    other = [p for p in paths if p and not (folder and p.lower().startswith(folder))]
    if other and name:
        show_report_popup("Project changed", (
            f"{len(other)} exported item(s) are not in Items/{name} yet.",
            "Export them again to write them there. The old files stay where they are,",
            "maps keep using the old items until you replace them.",
        ))


def _search(_self, _context, text: str) -> list[str]:
    return [n for n in project_names() if text.lower() in n.lower()]


def _adopt(filepath: str) -> None:
    """file without a project inside a project folder: it belongs to that project"""
    if filepath and not file_project() and (found := project_folder_of(filepath)) is not None:
        set_project(found[1])


@persistent
def _on_load_post(_dummy) -> None:
    _cache.clear()
    _adopt(bpy.data.filepath)
    if name := file_project():
        try:
            repair_links(name)      # after a git clone / pull; does nothing while all links are there
        except OSError as e:
            print(f"Blendermania: repairing the folder links of the project failed: {e}")


@persistent
def _on_save_pre(filepath, *_args) -> None:
    _adopt(filepath if isinstance(filepath, str) and filepath else bpy.data.filepath)


def register() -> None:
    bpy.types.Scene.tm_project = bpy.props.StringProperty(
        name="Project", default="", update=_on_changed, search=_search, search_options={"SUGGESTION"},
        description="Folder in Items for everything of this project: exported items, the files they use and its asset "
                    "libraries. Choose an existing project or type a new name. Empty: no project. "
                    "Changing it changes the path of all items")
    bpy.types.Scene.tm_project_items = bpy.props.BoolProperty(
        name="Export Items into Project", default=True, update=_on_items_changed,
        description="On: items go to Items/<Project>/<Collections>. Off: to Items/<Collections>, as without a project. "
                    "The files they use and the asset libraries stay in the project folder. "
                    "Changing it changes the path of all items, export them again")
    for handlers, fn in ((bpy.app.handlers.load_post, _on_load_post), (bpy.app.handlers.save_pre, _on_save_pre)):
        if fn not in handlers:
            handlers.append(fn)


def unregister() -> None:
    for handlers, fn in ((bpy.app.handlers.load_post, _on_load_post), (bpy.app.handlers.save_pre, _on_save_pre)):
        if fn in handlers:
            handlers.remove(fn)
    del bpy.types.Scene.tm_project
    del bpy.types.Scene.tm_project_items
