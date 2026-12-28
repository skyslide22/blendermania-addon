"""Texture mods (Skins/<Envi>/Mod/<name>.zip or folder) for the Texture Mods panel and maps that reference a mod.

- map_mod(map_path): the map's ModPackDesc (file name + locator url) via dotnet read-map, cached per map file
- background download (thread + bpy timer) into the Mod folder: progress, cancel, .part file until complete
- select_mod(path): texture source "MOD" + the mod path; update_textures_from_mod() swaps the image files of
  Blender images whose names match a texture of the mod (zips are extracted to Items/_Blendermania/Cache/ModCache/)

The operators always ask before a download (operators/OT_TextureMods.py); nothing here starts one on its own.
"""
from __future__ import annotations

import os
import threading
import urllib.parse
import urllib.request
import zipfile

import bpy
import numpy as np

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
    from .Folders import MOD_CACHE, cache_sub
    folder = cache_sub(MOD_CACHE)
    if folder is None:
        raise RuntimeError("Game Items folder unknown: select the game (Nadeo.ini) in the settings")
    return fix_slash(os.path.realpath(str(folder / name))) + "/"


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


# How a mod reaches an image (undone by restore_original_textures):
# - file images: a new filepath. Linked ones (asset library materials, e.g. after a map import) only in memory: the
#   library stays untouched and reopening the .blend shows the original again. Local ones keep the original path in
#   "tm_mod_original" (saved with the file).
# - packed local images (e.g. materials from Blender's online asset library): a new filepath would not show, Blender
#   draws the packed pixels. A separate "<file> [mod]" image takes over all their users; the packed original stays
#   (fake user) and the mod image names it in "tm_mod_of".
# - packed linked images (online library materials with import method Link or Pack): Blender allows neither pack/unpack
#   on them nor local images in linked materials, so the mod's pixels are written into the loaded image. Path and packed
#   file stay as they are: only in memory, image.reload() shows the original again.
_ORIGINAL_PATHS: dict[tuple[str, str], str] = {}
_PIXELS_REPLACED: set[tuple[str, str]] = set()
_ORIGINAL_PROP = "tm_mod_original"
_MOD_OF_PROP = "tm_mod_of"
_FAKE_USER_PROP = "tm_mod_fake_user"


def _image_key(image) -> tuple[str, str]:
    return (image.library.filepath if image.library else "", image.name)


def _remember_original(image) -> None:
    if image.library is not None:
        _ORIGINAL_PATHS.setdefault(_image_key(image), image.filepath)
    elif _ORIGINAL_PROP not in image:
        image[_ORIGINAL_PROP] = image.filepath


def _original_path(image) -> str | None:
    if image.library is not None:
        return _ORIGINAL_PATHS.get(_image_key(image))
    return image.get(_ORIGINAL_PROP)


def _same_file(image, a: str, b: str) -> bool:
    lib = image.library     # linked images: "//" paths are relative to their library
    return os.path.normcase(bpy.path.abspath(a, library=lib)) == os.path.normcase(bpy.path.abspath(b, library=lib))


def _mod_file_for(image, files: dict[str, str], prefer: str) -> str | None:
    """by image name (RoadTech_D.dds) or, for images named otherwise (TM COLOR RoadTech_D.dds,
    GBX_TS_..._Color), by its file name"""
    raws = [image.name.split(".")[0].lower()]
    if image.filepath:
        raws.append(os.path.basename(image.filepath.replace("\\", "/")).split(".")[0].lower())
    for raw in raws:
        new = files.get(f"{raw}.{prefer.lower()}") or files.get(f"{raw}.dds")
        if new:
            return new
    return None


def _swap_packed(image, new: str) -> None:
    mod = bpy.data.images.load(new, check_existing=False)
    mod.name = f"{os.path.basename(new)} [mod]"
    mod.colorspace_settings.name = image.colorspace_settings.name
    mod.alpha_mode = image.alpha_mode
    mod[_MOD_OF_PROP] = image.name
    image[_FAKE_USER_PROP] = image.use_fake_user
    image.user_remap(mod)
    image.use_fake_user = True          # keep the packed original for restore_original_textures


def _replace_linked_pixels(image, new: str) -> bool:
    """packed image of a library: shows the pixels of the file new until image.reload()"""
    mod = bpy.data.images.load(new, check_existing=False)
    try:
        mod.alpha_mode = image.alpha_mode
        if not image.is_float:
            mod.colorspace_settings.name = "Non-Color"      # 16 bit files: raw values, not converted to linear
        width, height = mod.size
        if not width or not height:
            return False                                    # unreadable file
        _PIXELS_REPLACED.add(_image_key(image))
        if tuple(image.size) != (width, height):
            image.scale(width, height)
        if mod.channels != image.channels:
            debug(f"mod texture skipped, {mod.channels} instead of {image.channels} channels: {new}")
            image.reload()
            return False
        pixels = np.empty(width * height * mod.channels, dtype=np.float32)
        mod.pixels.foreach_get(pixels)
        image.pixels.foreach_set(pixels)
        image.update()
        _clear_modified(image)
        return True
    finally:
        bpy.data.images.remove(mod)


def _clear_modified(image) -> None:
    """Blender asks to save on every close while an image has changed pixels, with an error line per linked one.
    Saving a copy to a temp file clears that state (packed file and path of the image don't change)."""
    temp = os.path.join(bpy.app.tempdir, "tm_mod_texture.bmp")
    try:
        image.file_format = "BMP"       # fast to write; belongs to the loaded pixels, reload() resets it
        image.save(filepath=temp)
    except RuntimeError as e:
        debug(f"mod texture {image.name}: still marked as modified: {e}")
    finally:
        if os.path.exists(temp):
            os.remove(temp)


def update_textures_from_mod(path: str, prefer: str = "DDS") -> tuple[int, int, int]:
    """show the textures of a mod (zip or folder, also the Custom and ModWork folder) on Blender images whose name (or file name) matches a mod texture.
    An earlier mod is undone first. Returns (mod textures, images swapped, of those linked from a library =
    only until the file is reopened)."""
    files = mod_texture_files(path)
    restore_original_textures()
    swapped = linked = 0
    for image in list(bpy.data.images):
        if image.source not in {"FILE", "TILED"} or _MOD_OF_PROP in image:
            continue
        new = _mod_file_for(image, files, prefer)
        if not new:
            continue
        if image.packed_file is not None and image.library is None:
            if not image.users:
                continue
            _swap_packed(image, new)
        elif image.packed_file is not None:
            if not image.users or not _replace_linked_pixels(image, new):
                continue
        else:
            if not _same_file(image, image.filepath, new):
                _remember_original(image)
                image.filepath = new
            image.reload()                  # same file too: it may have been edited since (ModWork)
        swapped += 1
        linked += image.library is not None
    return len(files), swapped, linked


def restore_original_textures() -> int:
    """undo update_textures_from_mod (other mod, texture source back to Default/other): returns images restored"""
    restored = 0
    for mod in [i for i in bpy.data.images if _MOD_OF_PROP in i and i.library is None]:
        name = mod[_MOD_OF_PROP]
        original = next((i for i in bpy.data.images if i.name == name and i.library is None), None)
        if original is not None:
            mod.user_remap(original)
            original.use_fake_user = bool(original.get(_FAKE_USER_PROP, False))
            original.pop(_FAKE_USER_PROP, None)
            restored += 1
        bpy.data.images.remove(mod)
    for image in bpy.data.images:
        if image.library is not None and _image_key(image) in _PIXELS_REPLACED:
            image.reload()
            restored += 1
        original = _original_path(image)
        if original is None:
            continue
        if image.library is not None:
            _ORIGINAL_PATHS.pop(_image_key(image), None)
        else:
            del image[_ORIGINAL_PROP]
        if image.filepath != original:
            image.filepath = original
            image.reload()
            restored += 1
    _PIXELS_REPLACED.clear()
    return restored
