"""Items that can be placed in a map (Place Item list).

Sources:
- THIS_FILE   item collections of this .blend (outside map collections)
- BLEND       item collections of other .blend files: every saved .blend writes an index of its items into the map
              item cache (on save); placing one links the collection (library link, not appended)
- ONE_TIME    one-time items of the map collection (one more placement of the same one-time item)
- ITEM_FILE   *.Item.Gbx in the Items folder that no blend item exports: placed as a placeholder proxy (proxies.py)
- (VANILLA    later: game items, also as proxies)

Cache: Items/_Blendermania/Cache/MapItemCache/ (utils/Folders.py; blends/*.json indexes, items.json item file info, icons/*.webp,
maps/<map>/Items/... embedded files of imported maps)
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass

import bpy

from ...properties.PropertyIdentifiers import CollectionProp
from ..Functions import fix_slash, get_game_doc_path_items, get_game_doc_path_work_items
from ..FunctionsV2 import (
    is_collection_exportable, is_collection_ignored, is_container_collection, is_group_collection, is_map_collection,
    parent_cache,
)
from ..ObjectLookups import object_lookups

KIND_THIS_FILE = "THIS_FILE"
KIND_BLEND = "BLEND"
KIND_ONE_TIME = "ONE_TIME"
KIND_ITEM_FILE = "ITEM_FILE"

KIND_LABELS = {
    KIND_THIS_FILE: "This File",
    KIND_ONE_TIME: "This Map",
    KIND_BLEND: "Other Blend Files",
    KIND_ITEM_FILE: "Item Files",
}

CACHE_FOLDER = "_Blendermania/Cache/MapItemCache"     # relative to Items (Folders.ROOT/CACHE/MAP_ITEM_CACHE)
SKIPPED_ITEM_FOLDERS = {"_blenderassets", "_blendermania", "_shared"}   # addon folders (utils/Folders.py), no items
ITEM_SCAN_TTL = 30.0          # seconds the Items folder scan is reused


@dataclass
class ItemSource:
    kind: str
    label: str
    gbx_path: str = ""            # relative to Items, "" = not exported yet
    collection_name: str = ""     # THIS_FILE / BLEND / ONE_TIME
    blend_path: str = ""          # BLEND
    icon_path: str = ""

    @property
    def key(self) -> str:
        """identifier, stable while the source exists (enum item id of the Place Item search)"""
        if self.kind == KIND_ITEM_FILE:
            return f"{self.kind}|{self.gbx_path}"
        if self.kind == KIND_BLEND:
            return f"{self.kind}|{self.blend_path}|{self.collection_name}"
        return f"{self.kind}|{self.collection_name}"


# ---------------------------------------------------------------- paths

def cache_root() -> str | None:
    try:
        items = get_game_doc_path_items()
    except Exception:
        return None
    if not items or not os.path.isdir(items):
        return None
    return fix_slash(items + CACHE_FOLDER + "/")


def map_embed_cache(map_path: str) -> str | None:
    """folder (relative to Items, trailing slash) the map importer extracts the embedded files of a map to, one per
    map file; the files keep their zip paths below it (Items/...)"""
    if cache_root() is None:
        return None
    stem = os.path.basename(map_path)
    stem = stem[:-len(".Map.Gbx")] if stem.lower().endswith(".map.gbx") else os.path.splitext(stem)[0]
    safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in stem).strip()[:40] or "map"
    return f"{CACHE_FOLDER}/maps/{safe}_{_hash(_norm(map_path))}/"


def _norm(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def _hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def blend_icon_path(gbx_path: str) -> str:
    """icon the item export renders: Work/Items/<dir>/Icon/<name>.tga"""
    if not gbx_path:
        return ""
    folder, name = os.path.split(gbx_path)
    stem = name[:-len(".Item.Gbx")] if name.lower().endswith(".item.gbx") else os.path.splitext(name)[0]
    path = fix_slash(get_game_doc_path_work_items() + "/".join(p for p in (folder, "Icon", stem + ".tga") if p))
    return path if os.path.isfile(path) else ""


# ---------------------------------------------------------------- this file

def this_file_item_collections(scene: bpy.types.Scene) -> list[bpy.types.Collection]:
    """item collections of the scene outside map collections: collections with exportable content; parents are path
    folders (and may be items themselves), groups belong to their item. Hidden ones (eye) count: item sources are
    often hidden while working on the map"""
    result = []

    def walk(col: bpy.types.Collection) -> None:
        for child in col.children:
            if child.library is not None or is_collection_ignored(child) or is_map_collection(child) \
                    or is_group_collection(child):
                continue
            if not is_container_collection(child) and is_collection_exportable(child, hidden_ok=True):
                result.append(child)
            walk(child)

    # every check below climbs the parents: uncached each step scans the whole tree (240 items: 46 s per save);
    # same for the collections of each object (3200 items: 21 s)
    with parent_cache(), object_lookups():
        walk(scene.collection)
    return result


def this_file_sources(scene: bpy.types.Scene) -> list[ItemSource]:
    sources = []
    for col in this_file_item_collections(scene):
        gbx = getattr(col, CollectionProp.ITEM_GBX_PATH, "")
        sources.append(ItemSource(KIND_THIS_FILE, col.name, gbx, collection_name=col.name, icon_path=blend_icon_path(gbx)))
    return sources


def one_time_sources(map_col: bpy.types.Collection | None) -> list[ItemSource]:
    if map_col is None:
        return []
    from .walk import collect_map
    content = collect_map(map_col)
    return [ItemSource(KIND_ONE_TIME, col.name, getattr(col, CollectionProp.ITEM_GBX_PATH, ""), collection_name=col.name)
            for col in content.one_time_items]


# ---------------------------------------------------------------- blend index (other blend files)

def _blend_index_path(blend_path: str) -> str | None:
    root = cache_root()
    if root is None:
        return None
    stem = os.path.splitext(os.path.basename(blend_path))[0]
    return f"{root}blends/{stem}_{_hash(_norm(blend_path))}.json"


def write_blend_index() -> None:
    """save_post: list the item collections of this .blend for the Place Item list of other files"""
    blend = bpy.data.filepath
    if not blend:
        return
    index_path = _blend_index_path(blend)
    if index_path is None:
        return
    scene = bpy.context.scene
    items = []
    for col in this_file_item_collections(scene):
        items.append({
            "collection": col.name,
            "gbx_path": getattr(col, CollectionProp.ITEM_GBX_PATH, ""),
        })
    if not items and not os.path.isfile(index_path):
        return
    os.makedirs(os.path.dirname(index_path), exist_ok=True)
    with open(index_path, "w", encoding="utf-8") as f:
        json.dump({"blend": fix_slash(os.path.abspath(blend)), "saved": time.time(), "items": items}, f, indent=1)


def blend_sources() -> list[ItemSource]:
    """items of other .blend files (index files whose .blend still exists)"""
    root = cache_root()
    if root is None or not os.path.isdir(root + "blends"):
        return []
    current = _norm(bpy.data.filepath) if bpy.data.filepath else ""
    sources = []
    for name in sorted(os.listdir(root + "blends")):
        if not name.endswith(".json"):
            continue
        try:
            with open(f"{root}blends/{name}", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        blend = data.get("blend", "")
        if not blend or not os.path.isfile(blend) or _norm(blend) == current:
            continue
        stem = os.path.splitext(os.path.basename(blend))[0]
        for item in data.get("items", []):
            gbx = item.get("gbx_path", "")
            sources.append(ItemSource(KIND_BLEND, f"{item['collection']}  ({stem})", gbx,
                                      collection_name=item["collection"], blend_path=blend,
                                      icon_path=blend_icon_path(gbx)))
    return sources


# ---------------------------------------------------------------- item files

_item_scan: tuple[float, str, list[str]] = (0.0, "", [])


def scan_item_files(folder: str = "", force: bool = False) -> list[str]:
    """*.Item.Gbx below Items/<folder> (relative to Items, forward slashes), _BlenderAssets skipped"""
    global _item_scan
    folder = fix_slash(folder).strip("/")
    stamp, scanned, files = _item_scan
    if not force and files and scanned == folder and time.time() - stamp < ITEM_SCAN_TTL:
        return files
    try:
        items = get_game_doc_path_items()
    except Exception:
        return []
    start = fix_slash(f"{items}/{folder}") if folder else items
    if not items or not os.path.isdir(start):
        return []
    files = []
    for dirpath, dirnames, filenames in os.walk(start):
        dirnames[:] = [d for d in dirnames if d.lower() not in SKIPPED_ITEM_FOLDERS and not d.startswith(".")]
        for name in filenames:
            if name.lower().endswith(".item.gbx"):
                files.append(fix_slash(os.path.relpath(os.path.join(dirpath, name), items)))
    files.sort(key=str.lower)
    _item_scan = (time.time(), folder, files)
    return files


def item_file_sources(known_gbx_paths: set[str], folder: str = "") -> list[ItemSource]:
    info = load_item_info()
    sources = []
    for rel in scan_item_files(folder):
        if rel.lower() in known_gbx_paths:
            continue
        entry = info.get(rel.lower(), {})
        name = os.path.basename(rel)[:-len(".Item.Gbx")]
        sources.append(ItemSource(KIND_ITEM_FILE, name, rel, icon_path=entry.get("IconPath", "")))
    return sources


# ---------------------------------------------------------------- item file info (read-item-info cache)

def _item_info_path() -> str | None:
    root = cache_root()
    return None if root is None else root + "items.json"


_info_memo: tuple[float, dict] = (0.0, {})


def load_item_info() -> dict[str, dict]:
    """cached item file info (items.json), kept in memory while the file is unchanged"""
    global _info_memo
    path = _item_info_path()
    if path is None or not os.path.isfile(path):
        return {}
    stamp = os.path.getmtime(path)
    if _info_memo[0] == stamp:
        return _info_memo[1]
    try:
        with open(path, encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError):
        return {}
    _info_memo = (stamp, info)
    return info


def _save_item_info(info: dict[str, dict]) -> None:
    global _info_memo
    path = _item_info_path()
    if not path:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(info, f)
    os.replace(tmp, path)
    _info_memo = (os.path.getmtime(path), info)


def _item_info_todo(rel_paths: list[str], info: dict[str, dict]) -> tuple[list[tuple], list[str]]:
    """(rel, full path, mtime, icon path) of the files without current info"""
    root = cache_root()
    items = get_game_doc_path_items()
    todo, errors = [], []
    for rel in rel_paths:
        full = fix_slash(items + rel)
        if not os.path.isfile(full):
            errors.append(f"{rel}: file not found")
            continue
        stamp = os.path.getmtime(full)
        cached = info.get(rel.lower())
        if cached and cached.get("mtime") == stamp:
            continue
        icon = f"{root}icons/{_hash(rel.lower())}.webp" if root else ""
        todo.append((rel, full, stamp, icon))
    return todo, errors


def _merge_read(todo: list[tuple], text: str, info: dict[str, dict], errors: list[str]) -> None:
    try:
        read = json.loads(text.strip().splitlines()[-1])["Items"]
    except (ValueError, KeyError, IndexError):
        errors.append("read-item-info: unreadable output")
        return
    for (rel, _, stamp, _), entry in zip(todo, read):
        if entry.get("Error"):
            errors.append(f"{rel}: {entry['Error']}")
            entry = {"Error": entry["Error"]}          # cached too: unreadable files are not read again
        entry["mtime"] = stamp
        entry.pop("Path", None)
        info[rel.lower()] = entry


def ensure_item_info(rel_paths: list[str]) -> tuple[dict[str, dict], list[str]]:
    """item info (Name, Author, WaypointType, Min, Max in TM item space, IconPath) of a few Item.Gbx files, read now
    (blocking) when missing or older than the file. Many files: start_item_info_reader. Returns (info, errors)."""
    from ..Dotnet import run_read_item_info
    info = dict(load_item_info())
    todo, errors = _item_info_todo(rel_paths, info)
    if todo:
        result = run_read_item_info([{"Path": full, "IconPath": icon} for _, full, _, icon in todo])
        if not result.success:
            errors.append(result.message)
        else:
            _merge_read(todo, result.stdout, info, errors)
            _save_item_info(info)
    return info, errors


# ---------------------------------------------------------------- background reader (many item files)

READER_CHUNK = 100
_reader: dict = {"todo": [], "chunk": [], "proc": None, "files": (), "done": 0, "total": 0, "errors": []}


def start_item_info_reader(rel_paths: list[str]) -> int:
    """read the info of many item files in the background (chunks, saved after each one, Blender stays usable);
    returns the number of files to read"""
    stop_item_info_reader()
    todo, errors = _item_info_todo(rel_paths, load_item_info())
    _reader.update(todo=todo, chunk=[], proc=None, done=0, total=len(todo), errors=errors)
    if todo and not bpy.app.timers.is_registered(_reader_tick):
        bpy.app.timers.register(_reader_tick, first_interval=0.1)
    return len(todo)


def stop_item_info_reader() -> None:
    proc = _reader.get("proc")
    if proc is not None and proc.poll() is None:
        proc.kill()
    _cleanup_reader_files()
    _reader.update(todo=[], chunk=[], proc=None, total=0, done=0)
    if bpy.app.timers.is_registered(_reader_tick):
        bpy.app.timers.unregister(_reader_tick)


def item_info_reader_progress() -> tuple[int, int] | None:
    """(read, total) while the background reader runs"""
    return (_reader["done"], _reader["total"]) if _reader["total"] and (_reader["todo"] or _reader["chunk"]) else None


def _cleanup_reader_files() -> None:
    for path in _reader.get("files", ()):
        try:
            os.remove(path)
        except OSError:
            pass
    _reader["files"] = ()


def _reader_tick():
    import subprocess
    import tempfile
    from ..Functions import get_blendermania_dotnet_path
    from ..Constants import READ_ITEM_INFO
    proc = _reader["proc"]
    if proc is not None:
        if proc.poll() is None:
            return 0.2
        payload, output = _reader["files"]
        if proc.returncode == 0 and os.path.isfile(output):
            info = dict(load_item_info())
            with open(output, encoding="utf-8") as f:
                _merge_read(_reader["chunk"], f.read(), info, _reader["errors"])
            _save_item_info(info)
        else:
            _reader["errors"].append(f"read-item-info failed (exit code {proc.returncode})")
        _reader["done"] += len(_reader["chunk"])
        _reader["chunk"], _reader["proc"] = [], None
        _cleanup_reader_files()
        _redraw()
    if not _reader["todo"]:
        _reader["total"] = 0
        return None
    chunk, _reader["todo"] = _reader["todo"][:READER_CHUNK], _reader["todo"][READER_CHUNK:]
    fd, payload = tempfile.mkstemp(prefix="blendermania-items-", suffix=".json")
    output = payload[:-5] + ".out.json"
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"Items": [{"Path": full, "IconPath": icon} for _, full, _, icon in chunk], "OutputPath": output}, f)
    _reader["files"] = (payload, output)
    _reader["chunk"] = chunk
    try:
        _reader["proc"] = subprocess.Popen([get_blendermania_dotnet_path(), READ_ITEM_INFO, payload],
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as err:
        _reader["errors"].append(f"read-item-info could not start: {err}")
        stop_item_info_reader()
        return None
    return 0.2


def _redraw() -> None:
    wm = bpy.context.window_manager
    for window in (wm.windows if wm else ()):
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


# ---------------------------------------------------------------- all

def all_sources(scene: bpy.types.Scene, map_col: bpy.types.Collection | None) -> list[ItemSource]:
    """Place Item list, in group order; an Item.Gbx exported by a blend item is listed once (as the blend item)"""
    own = this_file_sources(scene)
    one_time = one_time_sources(map_col)
    blends = blend_sources()
    known = {s.gbx_path.lower() for s in (*own, *one_time, *blends) if s.gbx_path}
    folder = getattr(map_col, CollectionProp.MAP_SETTINGS).item_files_folder if map_col is not None else ""
    return [*own, *one_time, *blends, *item_file_sources(known, folder)]
