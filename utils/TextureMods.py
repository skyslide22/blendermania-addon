"""Texture mods (Skins/<Envi>/Mod/<name>.zip or folder) for the Texture Mods panel and maps that reference a mod.

- map_mod(map_path): the map's ModPackDesc (file name + locator url) via dotnet read-map, cached per map file
- background download (thread + bpy timer) into the Mod folder: progress, cancel, .part file until complete
- select_mod(path): texture source "MOD" + the mod path; update_textures_from_mod() swaps the image files of
  Blender images whose names match a texture of the mod (zips are extracted to Items/_BlenderAssets/ModCache/)

The operators always ask before a download (operators/OT_TextureMods.py); nothing here starts one on its own.
"""
from __future__ import annotations

import os
import threading
import urllib.parse
import urllib.request
import zipfile

import bpy

from .Functions import fix_slash, get_game_doc_path, get_game_doc_path_items_assets, get_global_props, debug

TEXTURE_EXTS = (".dds", ".psd", ".tga", ".png", ".jpg")

_MAP_MODS: dict[str, dict] = {}     # realpath of the map file -> {"FilePath", "Url"} ({} = map has no mod)


# ---------------------------------------------------------------- paths

def _game_doc_path() -> str:
    root = get_game_doc_path()
    if not root or not os.path.isdir(root):
        raise RuntimeError("Game documents folder unknown: select the game (Nadeo.ini) in the settings")
    return root


def get_mod_folder() -> str:
    """Documents/Trackmania/Skins/Stadium/Mod/ with links resolved (Documents/Trackmania may be a link)"""
    return fix_slash(os.path.realpath(_game_doc_path() + "/Skins/Stadium/Mod")) + "/"


def safe_file_name(name: str) -> str:
    """base name only (no folders, no '..'), .zip appended when missing"""
    name = urllib.parse.unquote(name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    name = "".join("_" if c in '<>:"|?*' else c for c in name if ord(c) >= 32).strip(" .")
    if not name:
        return ""
    return name if name.lower().endswith(".zip") else name + ".zip"


def file_name_from_url(url: str) -> str:
    return safe_file_name(urllib.parse.urlparse(url).path)


def is_valid_url(url: str) -> bool:
    p = urllib.parse.urlparse(url or "")
    return p.scheme in ("http", "https") and bool(p.netloc)


def list_mods() -> list[str]:
    """zips and folders in the Mod folder (names)"""
    try:
        folder = get_mod_folder()
        entries = sorted(os.listdir(folder), key=str.lower)
    except (OSError, RuntimeError):
        return []
    return [e for e in entries if e.lower().endswith(".zip") or os.path.isdir(folder + e)]


# ---------------------------------------------------------------- map mod

def map_mod(map_path: str, read: bool = True) -> dict | None:
    """{"FilePath", "Url", "FileName"} of the map's mod, {} without mod, None if unknown (read=False / read error)"""
    if not map_path:
        return None
    key = os.path.realpath(bpy.path.abspath(map_path))
    if key in _MAP_MODS:
        return _MAP_MODS[key]
    if not read or not os.path.isfile(key):
        return None
    from .maps.importer import read_map
    data, err = read_map(key)          # read_map remembers the mod
    if data is None:
        debug(f"map mod: read-map failed: {err}")
        return None
    return remember_map_mod(key, data)


def remember_map_mod(map_path: str, data: dict) -> dict:
    """caches the mod of read-map output (map import / Import Mod): the Map panel then knows it without reading"""
    mod = data.get("Mod") or {}
    if mod:
        mod = {"FilePath": mod.get("FilePath", ""), "Url": mod.get("Url", "")}
        mod["FileName"] = safe_file_name(mod["FilePath"]) or file_name_from_url(mod["Url"])
    _MAP_MODS[os.path.realpath(bpy.path.abspath(map_path))] = mod
    return mod


def current_map_file(context) -> str:
    """map file of the scene's map collection (Map panel), "" without one"""
    try:
        from .FunctionsV2 import is_map_collection
        from ..properties.PropertyIdentifiers import CollectionProp
        col = context.scene.tm_map_collection
        if is_map_collection(col):
            return getattr(col, CollectionProp.MAP_SETTINGS).map_file
    except Exception:
        pass
    return ""


# ---------------------------------------------------------------- download

class ModDownload:
    def __init__(self, url: str, target: str, select_after: bool):
        self.url = url
        self.target = target
        self.part = target + ".part"
        self.select_after = select_after
        self.done = 0
        self.total = 0
        self.error = ""
        self.finished = False
        self.cancelled = False
        self._cancel = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    @property
    def fraction(self) -> float:
        return self.done / self.total if self.total else 0.0

    def cancel(self):
        self._cancel.set()

    def _run(self):
        try:
            req = urllib.request.Request(self.url, headers={"User-Agent": "Blendermania"})
            with urllib.request.urlopen(req, timeout=30) as r, open(self.part, "wb") as f:
                self.total = int(r.headers.get("Content-Length") or 0)
                while not self._cancel.is_set():
                    chunk = r.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    self.done += len(chunk)
            if self._cancel.is_set():
                self.cancelled = True
            elif not zipfile.is_zipfile(self.part):
                self.error = "Downloaded file is not a zip"
            else:
                os.replace(self.part, self.target)
        except Exception as e:      # network, http status, disk
            self.error = str(e) or type(e).__name__
        finally:
            if os.path.exists(self.part):
                try:
                    os.remove(self.part)
                except OSError:
                    pass
            self.finished = True


_JOB: ModDownload | None = None
_LAST_MESSAGE = ("", "")     # (icon, text) of the last download, shown in the panels


def current_download() -> ModDownload | None:
    return _JOB


def last_message() -> tuple[str, str]:
    return _LAST_MESSAGE


def start_download(url: str, file_name: str, select_after: bool = True) -> str:
    """starts the background download (called after the user confirmed); returns an error text or ''"""
    global _JOB, _LAST_MESSAGE
    if _JOB is not None and not _JOB.finished:
        return "A mod download is already running"
    if not is_valid_url(url):
        return f"Invalid url: {url}"
    file_name = safe_file_name(file_name) or file_name_from_url(url)
    if not file_name:
        return "No file name"
    try:
        folder = get_mod_folder()
        os.makedirs(folder, exist_ok=True)
    except (OSError, RuntimeError) as e:
        return str(e)
    _JOB = ModDownload(url, folder + file_name, select_after)
    _LAST_MESSAGE = ("", "")
    _JOB.thread.start()
    if not bpy.app.timers.is_registered(_poll_download):
        bpy.app.timers.register(_poll_download, first_interval=0.2)
    return ""


def cancel_download():
    if _JOB is not None:
        _JOB.cancel()


def finish_download(job: ModDownload) -> None:
    """main thread: message + select the mod (timer, or tests after thread.join())"""
    global _LAST_MESSAGE
    name = os.path.basename(job.target)
    if job.cancelled:
        _LAST_MESSAGE = ("CANCEL", f"Download cancelled: {name}")
    elif job.error:
        _LAST_MESSAGE = ("ERROR", f"Download failed: {job.error}")
    else:
        _LAST_MESSAGE = ("CHECKMARK", f"Downloaded {name}")
        if job.select_after:
            select_mod(job.target)


def _poll_download():
    _redraw()
    if _JOB is None:
        return None
    if not _JOB.finished:
        return 0.25
    finish_download(_JOB)
    _redraw()
    return None


def _redraw():
    try:
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
    except Exception:
        pass


# ---------------------------------------------------------------- select + apply

def select_mod(path: str) -> None:
    """Texture Mods panel: source = Mod, mod = path (zip or folder)"""
    tm_props = get_global_props()
    tm_props.ST_TextureMod = fix_slash(path)
    tm_props.LI_TextureSources = "MOD"


def _cache_folder(zip_path: str) -> str:
    name = os.path.splitext(os.path.basename(zip_path))[0]
    _game_doc_path()
    return fix_slash(os.path.realpath(get_game_doc_path_items_assets() + "/ModCache/" + name)) + "/"


def mod_texture_files(path: str) -> dict[str, str]:
    """lower raw texture name (no extension) + extension -> file path, from the mod's Image folder.
    Zips are extracted once (again when the zip is newer than the cache)."""
    files: dict[str, str] = {}
    path = bpy.path.abspath(path)
    if os.path.isdir(path):
        image = os.path.join(path, "Image")
        root = image if os.path.isdir(image) else path
        for dirpath, _dirs, names in os.walk(root):
            for n in names:
                if n.lower().endswith(TEXTURE_EXTS):
                    files.setdefault(n.lower(), fix_slash(os.path.join(dirpath, n)))
        return files
    if not zipfile.is_zipfile(path):
        return files
    cache = _cache_folder(path)
    stamp = cache + ".source"
    fresh = os.path.isfile(stamp) and os.path.getmtime(stamp) >= os.path.getmtime(path)
    if not fresh:
        os.makedirs(cache, exist_ok=True)
        with zipfile.ZipFile(path) as z:
            infos = [i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith(TEXTURE_EXTS)]
            in_image = [i for i in infos if i.filename.replace("\\", "/").split("/")[0].lower() == "image"]
            for info in (in_image or infos):
                name = os.path.basename(info.filename.replace("\\", "/"))
                with z.open(info) as src, open(cache + name, "wb") as dst:
                    while chunk := src.read(1024 * 1024):
                        dst.write(chunk)
        with open(stamp, "w", encoding="utf-8") as f:
            f.write(path)
    for n in os.listdir(cache):
        if n.lower().endswith(TEXTURE_EXTS):
            files[n.lower()] = cache + n
    return files


def update_textures_from_mod(path: str, prefer: str = "DDS") -> tuple[int, int, int]:
    """swap the image files of Blender images whose name matches a mod texture.
    Returns (mod textures, images swapped, matching images skipped because they are linked from a library)."""
    files = mod_texture_files(path)
    swapped = linked = 0
    for image in bpy.data.images:
        if image.source not in {"FILE", "TILED"}:
            continue
        raw = image.name.split(".")[0].lower()
        new = files.get(f"{raw}.{prefer.lower()}") or files.get(f"{raw}.dds")
        if not new or os.path.normcase(bpy.path.abspath(image.filepath)) == os.path.normcase(new):
            continue
        if image.library is not None:      # linked library images are read-only
            linked += 1
            continue
        image.filepath = new
        image.reload()
        swapped += 1
    return len(files), swapped, linked
