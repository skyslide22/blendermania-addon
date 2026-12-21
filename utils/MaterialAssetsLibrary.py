"""
TM2020 Material Assets Library (https://github.com/BigthirstyTM/TM2020-Material-Assets-Library) integration.

- online library (Blender 5.3+ remote asset library extension) + its MaterialLib.txt (superset of the addon one:
  Stadium + other environments) as Material Lib. The offline zip download was removed (its releases stopped at
  1.0.0); offline copies installed earlier (older addon versions in Items/.../MaterialAssetsLibrary/<edition>/<version>
  or the official Install-Library.ps1 in %LOCALAPPDATA%) are still found and used.
- index: library material name <-> game material link, resolved via materials.json (native_link) + MaterialLib.txt.
- material instances: the V2 material panel copies the library shader for the chosen link instead of building the
  addon shader. Library materials themselves already carry the Blendermania props (link, gameType), so materials
  dragged in from the Asset Browser export without this module.
"""
import os
import re
import json
import shutil
import threading
import time
import urllib.request
import urllib.error
import urllib.parse
from pathlib import Path

import bpy

from .Constants import (
    MATERIAL_ASSETS_LIB_BLEND,
    MATERIAL_ASSETS_LIB_NAME,
)
from .Functions import debug, get_global_props
from .ReleaseInstaller import get_json, version_key


_HTTP_HEADERS = {"User-Agent": "blendermania-addon", "Accept": "application/vnd.github+json"}

LIBRARY_ASSET_PROP = "libraryAsset"           # Material prop: library material the shader was copied from
LIBRARY_DEFAULT_COLOR = "tm_library_default_color"  # custom prop: original cus_color of the library shader


# -----------------------------
# paths / installed state
# -----------------------------
def get_default_install_root() -> Path | None:
    """Items/_Blendermania/Assets/MaterialAssetsLibrary, next to the addon's other downloads (None if the game folder is
    unknown); an install of an older version in Items/_BlenderAssets/MaterialAssetsLibrary is used there.
    Inside Items, so its textures can also be referenced by custom assets (bitmaps/texture sets) without copies."""
    from .Folders import MATERIAL_ASSETS_LIBRARY, install_dir
    return install_dir(MATERIAL_ASSETS_LIBRARY)


def _online_dir() -> Path | None:
    """where the online library's MaterialLib.txt is downloaded: always the new layout
    (Items/_Blendermania/Assets/MaterialAssetsLibrary/online), even while an old offline install in _BlenderAssets exists"""
    from .Folders import MATERIAL_ASSETS_LIBRARY, new_install_dir
    base = new_install_dir(MATERIAL_ASSETS_LIBRARY)
    return base / "online" if base is not None else None


def _install_roots() -> list[Path]:
    """folders that may hold installed copies: the new one and the old _BlenderAssets one (still used where they are)"""
    from .Folders import MATERIAL_ASSETS_LIBRARY, new_install_dir, old_assets_dir
    old = old_assets_dir()
    roots = [new_install_dir(MATERIAL_ASSETS_LIBRARY), old / MATERIAL_ASSETS_LIBRARY if old is not None else None]
    return [r for r in roots if r is not None]


def _is_library_folder(path: Path) -> bool:
    return (path / MATERIAL_ASSETS_LIB_BLEND).is_file() and (path / "MaterialLib.txt").is_file()


def _library_folder_in(path: Path) -> Path | None:
    """the library folder an asset library entry points to: the folder itself, or the newest library one or two levels
    below it (an entry added by hand for '.../TM2020 Material Assets Library' or '.../<edition>')"""
    if _is_library_folder(path):
        return path
    found = []
    try:
        for a in path.iterdir():
            if not a.is_dir():
                continue
            if _is_library_folder(a):
                found.append(a)
                continue
            for b in a.iterdir():
                if b.is_dir() and _is_library_folder(b):
                    found.append(b)
    except OSError:
        return None
    return max(found, key=lambda p: version_key(p.name)) if found else None


_installed_cache: dict = {"key": None, "path": None}


def get_installed_library_path() -> Path | None:
    """folder of the registered offline library, None if not installed. The entry is found by name first (addon and
    official installer), else by content: added by hand in Preferences > File Paths, Blender names the entry after
    the folder ('1.0.0'), which made the addon report the library as not installed."""
    try:
        libs = bpy.context.preferences.filepaths.asset_libraries
    except AttributeError:
        return None
    entries = [(lib.name, bpy.path.abspath(lib.path)) for lib in libs
               if lib.path and not getattr(lib, "use_remote_url", False)]
    key = tuple(entries)
    cached = _installed_cache["path"]
    if _installed_cache["key"] == key and (cached is None or _is_library_folder(cached)):
        return cached
    entries.sort(key=lambda e: e[0] != MATERIAL_ASSETS_LIB_NAME)     # the named entry first
    path = None
    for _name, folder in entries:
        path = _library_folder_in(Path(folder))
        if path is not None:
            break
    _installed_cache["key"], _installed_cache["path"] = key, path
    return path


def get_installed_library_info() -> dict | None:
    """library.json of the installed library ({edition, version, materials, ...}) + "path" """
    path = get_installed_library_path()
    if path is None:
        return None
    info = {}
    try:
        info = json.loads((path / "library.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    info["path"] = str(path)
    return info


def register_asset_library(path: Path) -> None:
    """add/update the asset library entry (one entry, updated on reinstall like the official installer)"""
    libs = bpy.context.preferences.filepaths.asset_libraries
    lib = next((l for l in libs if l.name == MATERIAL_ASSETS_LIB_NAME), None)
    if lib is None:
        lib = libs.new(name=MATERIAL_ASSETS_LIB_NAME, directory=str(path))
    else:
        lib.path = str(path)
    # Pack (like the online library): one shared material per library material (no RoadTech.014 copies per drop),
    # stored in the .blend. The Moving Parts preview wires packed / linked materials in memory (MovingTexturePreview);
    # the V2 material panel and the importer still make named local copies (_append_library_material).
    try:
        lib.import_method = "PACK"
    except (AttributeError, TypeError):
        pass


def _find_installed_copy() -> Path | None:
    """installed library folder (<root>/<edition>/<version>) without relying on the preferences entry: the folder of
    the selected Material Lib if it is one (any location), else the newest version (materials-only edition first) in Items or in the official installer's folder (%LOCALAPPDATA%/TM2020 Material Assets Library)"""
    try:
        current = get_global_props().ST_materialLibPath or ""
    except Exception:
        current = ""
    if current:
        folder = Path(bpy.path.abspath(current)).parent
        from .Folders import MATERIAL_ASSETS_LIBRARY
        if folder.name == "online" and folder.parent.name == MATERIAL_ASSETS_LIBRARY:
            return None     # the online library's MaterialLib.txt is used: don't bring back an offline copy
        if _is_library_folder(folder):
            return folder
    roots = [r for r in (*_install_roots(), Path(os.environ["LOCALAPPDATA"]) / MATERIAL_ASSETS_LIB_NAME
                         if os.environ.get("LOCALAPPDATA") else None) if r is not None and r.is_dir()]
    found = []
    for base in roots:
        try:
            for ed in base.iterdir():
                if not ed.is_dir() or ed.name in ("Downloads", "online"):
                    continue
                for ver in ed.iterdir():
                    if ver.is_dir() and _is_library_folder(ver):
                        found.append((ed.name == "materials-only", version_key(ver.name), ver))
        except OSError:
            continue
    return max(found, key=lambda t: (t[0], t[1]))[2] if found else None


def ensure_registered() -> str | None:
    """startup: the library entry lives only in the user preferences (lost when they weren't saved, with another
    BLENDER_USER_CONFIG, a new Blender version or factory settings) while the installed copy stays in Items.
    Re-registers it when no valid entry exists and the online library isn't used instead; only marks the
    preferences dirty, never saves them."""
    if get_installed_library_path() is not None or get_online_library_entry() is not None:
        return None
    folder = _find_installed_copy()
    if folder is None:
        return None
    register_asset_library(folder)
    reset_library_index()
    from .AssetLibraries import _save_userpref
    _save_userpref()
    msg = f"Blendermania: re-registered asset library '{MATERIAL_ASSETS_LIB_NAME}' ({folder})"
    print(msg)
    return msg


def relink_library_versions() -> int:
    """Link import (chosen by the user, the default is Pack): files keep the path of the library version they were linked from. When that path is gone or is
    another version folder of the library, point it at the installed copy and reload (load_post). Returns the count."""
    path = get_installed_library_path()
    target = path / MATERIAL_ASSETS_LIB_BLEND if path is not None else None
    if target is None or not target.is_file():
        return 0
    norm = lambda p: os.path.normcase(os.path.realpath(str(p)))
    count = 0
    for lib in bpy.data.libraries:
        if getattr(lib, "is_archive", False) or getattr(lib, "packed_file", None) is not None or not lib.filepath:
            continue                    # packed (Pack import method): a snapshot stored in the .blend, kept as it is
        current = Path(bpy.path.abspath(lib.filepath))
        if current.name.lower() != MATERIAL_ASSETS_LIB_BLEND.lower() or norm(current) == norm(target):
            continue
        if current.is_file() and not _is_library_folder(current.parent):
            continue                    # a file of the same name that isn't a library version folder: not ours
        try:
            lib.filepath = str(target)
            lib.reload()
            count += 1
            debug(f"material library relinked: {current} -> {target}")
        except (RuntimeError, ReferenceError) as e:
            debug(f"material library relink {current} failed: {e}")
    return count


def missing_library_materials() -> dict:
    """{Library: [linked materials]} of library files named Trackmania2020_assets.blend that no longer exist
    (old installs in Items/_BlenderAssets/... removed, or switched to the online library which can't be linked)"""
    out = {}
    for lib in bpy.data.libraries:
        if getattr(lib, "packed_file", None) is not None or not lib.filepath:
            continue
        path = Path(bpy.path.abspath(lib.filepath))
        if path.name.lower() != MATERIAL_ASSETS_LIB_BLEND.lower() or path.is_file():
            continue
        mats = [m for m in bpy.data.materials if m.library == lib and m.users]   # replaced ones keep 0 users
        if mats:
            out[lib] = mats
    return out


def _missing_images() -> set:
    return {img for img in bpy.data.images if _image_is_missing(img)}


def _direct_images(mat) -> set:
    """images used by the material's own nodes (not inside node groups)"""
    if mat.node_tree is None:
        return set()
    return {n.image for n in mat.node_tree.nodes if getattr(n, "image", None) is not None}


def _library_name_for(mat) -> str | None:
    """library material for a local material: the one its shader came from, a library copy by name
    (TM_ItemLamp_asset.001, also from the old addon asset library), else the material of its link"""
    index = get_library_index()
    if index is None:
        return None
    if mat.libraryAsset and mat.libraryAsset in index["by_name"]:
        return mat.libraryAsset
    base = _base_name(mat.name)
    if base in index["by_name"]:
        return base
    if mat.link:
        return find_library_material(mat.link, mat.libraryEnvironment or mat.environment)
    return None


def replaceable_materials(missing: set | None = None) -> dict:
    """{local material: library material} of used link materials whose textures are missing (e.g. the old addon
    textures in Items/_BlenderAssets/Textures) and that the Material Library has. Assets (Image, Bitmap, Texture
    Set = veget, Custom Material = own textures, FX) and own base textures are never replaced: their images are
    relinked by file name (ExternalData)."""
    if missing is None:
        missing = _missing_images()
    if not missing or not has_material_library():
        return {}
    out = {}
    for mat in bpy.data.materials:
        if mat.library is not None or LIBRARY_TEMPLATE_PROP in mat:
            continue
        if mat.users <= (1 if mat.use_fake_user else 0):
            continue
        props = getattr(mat, "tm_asset_properties", None)
        if (props is not None and props.is_asset) or mat.baseTexture:
            continue
        if not (_direct_images(mat) & missing):
            continue
        name = _library_name_for(mat)
        if name:
            out[mat] = name
    return out


def images_only_used_by_replaceable() -> set:
    """missing images that only replaceable materials use: not relinked on load, the repair replaces the materials"""
    missing = _missing_images()
    mats = replaceable_materials(missing)
    if not mats:
        return set()
    imgs = set()
    for mat in mats:
        imgs |= _direct_images(mat) & missing
    users = bpy.data.user_map(subset=list(imgs))
    return {img for img in imgs if all(u in mats for u in users.get(img, ()))}


_COPIED_PROPS = ("gameType", "physicsId", "usePhysicsId", "gameplayId", "useGameplayId", "useColor", "surfaceColor",
                 "model", "libraryEnvironment")


def _replace_local_material(mat, library_material: str) -> bool:
    """the material's shader + textures from the library; its Blendermania settings (link, physics, colour, ...) stay"""
    new = _append_library_material(library_material)
    if new is None:
        return False
    for prop in _COPIED_PROPS:
        try:
            setattr(new, prop, getattr(mat, prop))
        except (AttributeError, TypeError):
            pass
    if mat.link:
        new.link = mat.link
    try:
        new.environment = mat.environment
    except TypeError:
        pass
    if not new.libraryEnvironment:
        new.libraryEnvironment = mat.environment
    new.isLibraryMaterial = True
    new.baseTexture = ""
    name = mat.name
    mat.user_remap(new)
    bpy.data.materials.remove(mat)
    new.name = name
    apply_library_material_color(new, (*new.surfaceColor, 1.0), new.useColor)
    return True


_missing_state = {"count": 0, "time": 0.0}
_MISSING_STATE_MAX_AGE = 1.0    # seconds; relinks (Check Missing Files, File > External Data, undo) update it


def missing_library_material_count() -> int:
    """for panels: cached, recomputed when older than a second (a few file checks, one per library file)"""
    if time.monotonic() - _missing_state["time"] > _MISSING_STATE_MAX_AGE:
        update_missing_library_state()
    return _missing_state["count"]


def invalidate_missing_library_state() -> None:
    """recount on the next panel draw (undo/redo, relinks)"""
    _missing_state["time"] = 0.0


def update_missing_library_state() -> int:
    try:
        _missing_state["count"] = (sum(len(m) for m in missing_library_materials().values())
                                   + len(replaceable_materials()))
    except (AttributeError, ReferenceError):    # restricted context while registering
        pass
    _missing_state["time"] = time.monotonic()
    return _missing_state["count"]


def repair_missing_library_materials() -> tuple[int, list[str]]:
    """linked materials of a missing library file -> local copies of the same library material from the installed
    library (offline copy, else the online library: downloads the needed bundles). Every user is remapped, the copy
    takes over the name; the library entry is removed once nothing of it is used anymore. Local link materials with
    missing textures (replaceable_materials) get the library shader too. Remaining missing images are relinked by
    file name afterwards (ExternalData, incl. the internal game assets). Returns (replaced, not found)."""
    relink_library_versions()                   # an offline copy is installed: relinking keeps the links
    replaced, failed = 0, []
    with library_batch():
        for lib, mats in missing_library_materials().items():
            for mat in mats:
                name = _base_name(mat.name)
                new = _append_library_material(name)
                if new is None:
                    failed.append(name)
                    continue
                mat.user_remap(new)
                new.name = name
                replaced += 1
                debug(f"missing library material {name} replaced by a library copy")
            # images / node groups of the missing file used directly by the user's own materials: the same data
            # block came in with the replacement materials (images by file name: "TM COLOR X.dds" for "X.dds")
            images = _available_images_by_file()
            for old in [i for i in bpy.data.images if i.library == lib]:
                new = images.get(_image_file_key(old))
                if new is not None:
                    old.user_remap(new)
            for old in [n for n in bpy.data.node_groups if n.library == lib]:
                new = next((n for n in bpy.data.node_groups if n.library is None and _base_name(n.name) == old.name), None)
                if new is not None:
                    old.user_remap(new)
            ids = [i for coll in (bpy.data.materials, bpy.data.images, bpy.data.node_groups, bpy.data.textures)
                   for i in coll if i.library == lib]
            users = bpy.data.user_map(subset=ids)
            still = sorted({i.name for i in ids for u in users.get(i, ()) if u.library != lib})
            if still:
                failed.extend(still)
            else:
                bpy.data.libraries.remove(lib)
        for mat, name in replaceable_materials().items():
            old_name = mat.name
            if _replace_local_material(mat, name):
                replaced += 1
                debug(f"material {old_name} with missing textures replaced by library material {name}")
            else:
                failed.append(old_name)
        repair_missing_image_files()
    try:
        from .ExternalData import check_external_data
        check_external_data()                   # the rest (veget, FX, node groups): relink by file name
    except Exception as e:
        debug(f"relinking the remaining images failed: {e}")
    update_missing_library_state()
    return replaced, failed


def _image_file_key(img) -> str:
    """'X.dds' of an image: its file name, else its name without Blender's .001 / the library's 'TM COLOR ' prefix"""
    name = os.path.basename(bpy.path.abspath(img.filepath).replace("\\", "/")) if img.filepath else ""
    if not name:
        name = re.sub(r"^TM (COLOR|DATA) ", "", _base_name(img.name))
    return name.lower()


def _image_is_missing(img) -> bool:
    if img.packed_file is not None or img.source not in {"FILE", "SEQUENCE", "TILED"}:
        return False
    if img.library is not None and not os.path.isfile(bpy.path.abspath(img.library.filepath)):
        return True
    return bool(img.filepath) and img.library is None and not os.path.isfile(bpy.path.abspath(img.filepath))


def _available_images_by_file() -> dict:
    """file name -> an image whose pixels can be loaded (packed or existing file), local images first"""
    out = {}
    for img in sorted(bpy.data.images, key=lambda i: i.library is not None):
        if _image_is_missing(img) or img.source not in {"FILE", "SEQUENCE", "TILED"}:
            continue
        out.setdefault(_image_file_key(img), img)
    return out


def repair_missing_image_files() -> int:
    """local images whose file is gone (old Items/_BlenderAssets/Textures) -> an available image of the same file
    (usually brought in by library materials). Returns the count remapped."""
    images = _available_images_by_file()
    count = 0
    for img in [i for i in bpy.data.images if i.library is None and i.users and _image_is_missing(i)]:
        new = images.get(_image_file_key(img))
        if new is not None and new != img:
            img.user_remap(new)
            count += 1
            debug(f"missing image {img.name} -> {new.name}")
    return count


def check_missing_library() -> None:
    """load_post: only counts the materials of a missing library file for the Material Library panel button.
    Never asks or repairs on its own: the repair copies the materials with their textures into the file."""
    update_missing_library_state()


# -----------------------------
# index (library material <-> game material link)
# -----------------------------
_REGEX_DLIBRARY  = re.compile(r"DLibrary\s*\(([\w-]+)\)")
_REGEX_DMATERIAL = re.compile(r"DMaterial\s*\(([\w+-]+)\)")
_REGEX_DLINKFULL = re.compile(r"DLinkFull\s*\(([^)]*)\)")

_index_cache: dict = {"key": None, "index": None}


def _parse_linkfulls(materiallib: Path) -> dict:
    """{ "stadium\\media\\material\\roadtech": ["RoadTech", "Stadium_RoadTech"] } (file order)"""
    result = {}
    lib = mat = ""
    with open(materiallib, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            m = _REGEX_DLIBRARY.search(line)
            if m:
                lib, mat = m.group(1), ""
                continue
            m = _REGEX_DMATERIAL.search(line)
            if m:
                mat = m.group(1)
                continue
            m = _REGEX_DLINKFULL.search(line)
            if m and lib and mat:
                result.setdefault(f"{lib}\\{m.group(1).strip()}".lower(), []).append(mat)
    return result


def _base_name(name: str) -> str:
    """TM_RoadTech_asset.001 -> TM_RoadTech_asset"""
    return re.sub(r"\.\d{3,}$", "", name)


def _name_to_link(name: str) -> str:
    """TM_RoadTech_asset -> RoadTech (matches the real link for ~98% of the library)"""
    return re.sub(r"(?i)^TM_|_asset$", "", _base_name(name))


def build_library_index(path: Path) -> dict:
    """
    by_name:     library material name -> {link, linkfull, physics, gameplay, catalog, preview_only}
    by_link:     link -> preferred library material name
    by_linkfull: lowercase DLibrary\\DLinkFull -> preferred library material name (covers aliases like Stadium_RoadTech)
    """
    linkfulls = _parse_linkfulls(path / "MaterialLib.txt")
    rows = json.loads((path / "materials.json").read_text(encoding="utf-8"))

    by_name, by_link, by_linkfull = {}, {}, {}
    for row in rows:
        name = row.get("name", "")
        native = (row.get("native_link") or "").lower()
        candidates = linkfulls.get(native, [])
        derived = _name_to_link(name)
        link = derived if derived in candidates else (candidates[0] if candidates else "")
        by_name[name] = {
            "link":         link,
            "linkfull":     native if candidates else "",
            "physics":      row.get("physics") or "",
            "gameplay":     row.get("gameplay") or "",
            "catalog":      row.get("catalog") or "",
            "preview_only": bool(row.get("preview_only")),
            "conditional":  bool(row.get("conditional")),  # ColorBlindness variants
        }

    def _better(new: str, old: str | None, link: str) -> bool:
        if old is None:
            return True
        rank = lambda n: (n != f"TM_{link}_asset", by_name[n]["conditional"], by_name[n]["preview_only"], n)
        return rank(new) < rank(old)

    for name, info in by_name.items():
        link = info["link"]
        if not link:
            continue
        if _better(name, by_link.get(link), link):
            by_link[link] = name
        if _better(name, by_linkfull.get(info["linkfull"]), link):
            by_linkfull[info["linkfull"]] = name

    return {"path": path, "by_name": by_name, "by_link": by_link, "by_linkfull": by_linkfull}


def get_library_index() -> dict | None:
    """index of the offline library, else of the online (remote) library (Blender 5.3+)"""
    path = get_installed_library_path()
    if path is None:
        return get_online_library_index()
    try:
        key = (str(path), os.path.getmtime(path / "materials.json"), os.path.getmtime(path / "MaterialLib.txt"))
    except OSError:
        return None
    if _index_cache["key"] != key:
        try:
            _index_cache["index"] = build_library_index(path)
        except (OSError, ValueError, KeyError) as e:
            debug(f"material assets library index failed: {e}")
            _index_cache["index"] = None
        _index_cache["key"] = key
    return _index_cache["index"]


def reset_library_index() -> None:
    _index_cache["key"] = None
    _index_cache["index"] = None
    _online_index_cache["key"] = None
    _online_index_cache["index"] = None
    _installed_cache["key"] = None


def has_material_library() -> bool:
    """a library the V2 material panel can copy shaders from: offline install or the online library (5.3+)"""
    return get_installed_library_path() is not None or get_online_library_entry() is not None


def find_library_material(link: str, collection: str = "") -> str | None:
    """library material name for a materiallib link (V2 panel: collection + material name)"""
    if not link:
        return None
    index = get_library_index()
    if index is None:
        return None
    from .materialLib import get_materiallibrary_materials, resolve_collection
    entry = get_materiallibrary_materials().get(resolve_collection(link, collection), {}).get(link)
    if entry and entry.get("LinkFull"):
        name = index["by_linkfull"].get(entry["LinkFull"].lower())
        if name:
            return name
    return index["by_link"].get(link)


def materiallib_entry_for_asset(asset_name: str) -> tuple[str, str] | None:
    """(collection, MaterialLib material name) of a Material Library asset (TM_RoadTech_asset), or of a MaterialLib
    name itself; supported materials before experimental ones, Stadium first. None if not in the MaterialLib.txt"""
    from .materialLib import get_materiallibrary_materials, is_experimental_material
    lib = get_materiallibrary_materials()
    if not lib:
        return None
    base = _base_name(asset_name)
    index = get_library_index()
    info = (index or {}).get("by_name", {}).get(base) if index else None
    linkfull = (info or {}).get("linkfull", "").lower()
    names = {n.lower() for n in (base, _name_to_link(base), (info or {}).get("link", "")) if n}

    found = []
    for collection, materials in lib.items():
        for name, entry in materials.items():
            if (linkfull and (entry.get("LinkFull") or "").lower() == linkfull) or name.lower() in names:
                found.append((is_experimental_material(name), name.lower() not in names, collection != "Stadium",
                              collection, name))
    if not found:
        return None
    best = min(found)
    return best[3], best[4]


# -----------------------------
# material instances
# -----------------------------
LIBRARY_TEMPLATE_PROP = "tm_library_template"   # custom prop: appended library material kept for copies (library_batch)
_batch = {"depth": 0, "templates": {}}             # library material name -> appended template, while a batch is open


class library_batch:
    """with library_batch(): ... - each library material is appended once (opening its .blend once) and copied for
    every further use; the appended templates are removed when the outermost batch ends. Reentrant."""

    def __enter__(self):
        _batch["depth"] += 1
        return self

    def __exit__(self, *exc):
        _batch["depth"] -= 1
        if _batch["depth"] == 0:
            templates, _batch["templates"] = _batch["templates"], {}
            for mat in templates.values():
                try:
                    if mat.name in bpy.data.materials:
                        bpy.data.materials.remove(mat)
                except ReferenceError:
                    pass
        return False


def _batch_template(name: str) -> bpy.types.Material | None:
    mat = _batch["templates"].get(name)
    if mat is None:
        return None
    try:
        if mat.name in bpy.data.materials:
            return mat
    except ReferenceError:
        pass
    del _batch["templates"][name]
    return None


def _append_library_material(name: str) -> bpy.types.Material | None:
    """
    returns a NEW local copy of the library material (images and node groups are reused if already appended).
    The appended original is removed again, so the asset library material can be appended any number of times.
    Inside library_batch() the original is kept until the batch ends and copied for later uses (no new append).
    """
    template = _batch_template(name) if _batch["depth"] else None
    if template is not None:
        return _local_copy(template, name)

    path = get_installed_library_path()
    if path is not None:
        blend = str(path / MATERIAL_ASSETS_LIB_BLEND)
    else:
        try:
            online_blend = ensure_online_material_file(name)
        except RuntimeError as e:
            debug(f"online library material {name}: {e}")
            show_online_download_error(str(e))
            return None
        if online_blend is None:
            return None
        blend = str(online_blend)

    before = set(bpy.data.materials)
    try:
        bpy.ops.wm.append(
            filepath=blend + "/Material/" + name,
            directory=blend + "/Material/",
            filename=name,
            link=False,
            do_reuse_local_id=True,
            set_fake=False,
            autoselect=False,
            active_collection=False,
            instance_collections=False,
            instance_object_data=False,
        )
    except RuntimeError as e:
        debug(f"append of library material {name} failed: {e}")
        return None

    appended = [m for m in bpy.data.materials if m not in before]
    template = appended[0] if appended else None
    if template is None:  # reused an already appended local copy
        template = next((m for m in bpy.data.materials
                         if m.library is None and _base_name(m.name) == name and "tm_asset_id" in m), None)
    if template is None:
        return None

    if _batch["depth"] and appended:
        template[LIBRARY_TEMPLATE_PROP] = True
        template.use_fake_user = False
        _batch["templates"][name] = template
        return _local_copy(template, name)
    mat = _local_copy(template, name)
    if appended:
        bpy.data.materials.remove(template)
    return mat


def _local_copy(template: bpy.types.Material, name: str) -> bpy.types.Material:
    mat = template.copy()
    if LIBRARY_TEMPLATE_PROP in mat:
        del mat[LIBRARY_TEMPLATE_PROP]

    try:
        mat.asset_clear()
    except (AttributeError, RuntimeError):
        pass
    mat.use_fake_user = False
    if "MAT_PROPS_AS_JSON" in mat:  # stale snapshot of the library material (old name/link)
        del mat["MAT_PROPS_AS_JSON"]

    color_node = mat.node_tree.nodes.get("cus_color") if mat.node_tree else None
    if color_node is not None:
        mat[LIBRARY_DEFAULT_COLOR] = list(color_node.outputs[0].default_value)
    setattr(mat, LIBRARY_ASSET_PROP, name)
    from .AssetLibraryFunctions import use_rendered_preview
    use_rendered_preview(mat)   # not the library's fixed thumbnail: the color set on the material shows in it
    from .MovingTexturePreview import wire_material
    wire_material(mat)   # atlas cell from moving groups with a moving texture (Moving Parts preview)
    return mat


def new_material_from_library(library_material: str, name: str) -> bpy.types.Material | None:
    mat = _append_library_material(library_material)
    if mat is not None:
        mat.name = name
    return mat


def replace_material_with_library(mat: bpy.types.Material, library_material: str) -> bpy.types.Material | None:
    """swap the shader of an existing material: all users are remapped to the new copy, which takes over the name"""
    new = _append_library_material(library_material)
    if new is None:
        return None
    name = mat.name
    mat.user_remap(new)
    bpy.data.materials.remove(mat)
    new.name = name
    return new


def is_library_shader_material(mat: bpy.types.Material) -> bool:
    return bool(mat is not None and getattr(mat, LIBRARY_ASSET_PROP, ""))


_ASSET_LIBRARY_MATERIAL_NAME = re.compile(r"(?i)^TM_.+_asset(\.\d{3,})?$")


def is_library_asset_material(mat: bpy.types.Material) -> bool:
    """a material of an asset library itself: linked (any library), or a Material Library material dragged in from the
    Asset Browser with Append/Pack (tm_asset_id / TM_<link>_asset). Materials made with the material panel or the
    importer carry the library material their shader was copied from (libraryAsset) and are the user's own."""
    if mat.library is not None or LIBRARY_TEMPLATE_PROP in mat:
        return True
    if getattr(mat, LIBRARY_ASSET_PROP, ""):
        return False
    return "tm_asset_id" in mat or bool(_ASSET_LIBRARY_MATERIAL_NAME.match(mat.name))


def is_updatable_material(mat: bpy.types.Material) -> bool:
    """materials the material panel's Update lists: the ones of this file, not the asset library ones"""
    return not is_library_asset_material(mat) and not getattr(mat, "is_grease_pencil", False)


def current_material_color(mat: bpy.types.Material) -> tuple:
    """rgba the export reads: cus_color node, else the Principled BSDF base color, else the viewport color"""
    nodes = mat.node_tree.nodes if mat.use_nodes and mat.node_tree is not None else {}
    if "cus_color" in nodes:
        return tuple(nodes["cus_color"].outputs[0].default_value)
    if "Principled BSDF" in nodes:
        return tuple(nodes["Principled BSDF"].inputs["Base Color"].default_value)
    return tuple(mat.diffuse_color)


def exports_color(mat: bpy.types.Material) -> bool:
    """whether the export writes the material's color (same rule as ItemConfigBuilder): library / materiallib materials
    by their Use Color, old (legacy) link materials whenever the link is Custom* and the color has alpha"""
    if getattr(mat, "isLibraryMaterial", False) or "tm_asset_id" in mat or _ASSET_LIBRARY_MATERIAL_NAME.match(mat.name):
        return bool(mat.useColor)
    return current_material_color(mat)[3] > 0 and mat.link.lower().startswith("custom")


def materiallib_link_of(mat: bpy.types.Material) -> tuple[str, str] | None:
    """(collection, MaterialLib.txt link) of a material's link: its own collection when it holds the link, else the
    collection that has it (Stadium first, case-insensitive for old links). None if the MaterialLib doesn't know it."""
    from .materialLib import get_materiallibrary_materials
    link = getattr(mat, "link", "")
    if not link:
        return None
    lib = get_materiallibrary_materials()
    own = getattr(mat, "libraryEnvironment", "") or getattr(mat, "environment", "")
    if link in lib.get(own, {}):
        return own, link
    collections = sorted(lib, key=lambda c: (c != "Stadium", c))
    for collection in collections:
        if link in lib[collection]:
            return collection, link
    low = link.lower()
    for collection in collections:
        for name in lib[collection]:
            if name.lower() == low:
                return collection, name
    return None


def migratable_link_materials() -> list:
    """link materials of this file that don't use a Material Library shader (old addon shader materials, also
    materials made while no library was installed): Migrate gives them the library shader"""
    out = []
    for mat in bpy.data.materials:
        if is_library_asset_material(mat) or is_library_shader_material(mat) or getattr(mat, "is_grease_pencil", False):
            continue
        props = getattr(mat, "tm_asset_properties", None)
        if (props is not None and props.is_asset) or mat.baseTexture or not mat.link:
            continue
        if str(mat.gameType).lower() != "trackmania2020":
            continue
        out.append(mat)
    return out


def migrate_link_material(mat: bpy.types.Material) -> str | None:
    """old link material -> copy of the Material Library material of its link: users are remapped, the name stays,
    physic, gameplay and color are kept (color only where the link supports it). Returns an error or None.
    The passed material is removed on success."""
    from .materialLib import material_supports_color
    mapped = materiallib_link_of(mat)
    if mapped is None:
        return f"{mat.name}: link '{mat.link}' is not in the MaterialLib.txt"
    collection, link = mapped
    library_material = find_library_material(link, collection)
    if not library_material:
        return f"{mat.name}: no Material Library material for '{link}'"
    color = current_material_color(mat)
    mat.useColor = exports_color(mat) and material_supports_color(link, collection)
    mat.surfaceColor = color[:3]
    mat.link = link
    mat.libraryEnvironment = collection
    try:
        mat.environment = collection
    except TypeError:
        pass
    name = mat.name
    if not _replace_local_material(mat, library_material):
        return f"{name}: the Material Library material {library_material} could not be added"
    debug(f"material {name} migrated to library material {library_material}")
    return None


def migrate_link_materials(mats: list) -> tuple[int, list[str]]:
    """migrate_link_material for each, every library material appended once. Returns (migrated, errors)"""
    done, errors = 0, []
    with library_batch():
        for mat in mats:
            error = migrate_link_material(mat)
            if error:
                errors.append(error)
            else:
                done += 1
    invalidate_missing_library_state()
    return done, errors


def apply_library_material_color(mat: bpy.types.Material, color, use_color: bool) -> None:
    """tint the library shader via its cus_color node (Custom* materials), restore the library color otherwise"""
    if mat is None or mat.node_tree is None:
        return
    node = mat.node_tree.nodes.get("cus_color")
    if node is None:
        return
    from .AssetLibraryFunctions import use_rendered_preview
    use_rendered_preview(mat)   # materials made before: still the library's fixed thumbnail
    if use_color:
        rgba = list(color)[:4]
        node.outputs[0].default_value = rgba + [1.0] * (4 - len(rgba))
    elif LIBRARY_DEFAULT_COLOR in mat:
        node.outputs[0].default_value = list(mat[LIBRARY_DEFAULT_COLOR])


# -----------------------------
# online library (Blender 5.3+ remote asset library extension)
# -----------------------------
def supports_online_library() -> bool:
    from .Constants import MATERIAL_ONLINE_LIB_MIN_BLENDER
    return tuple(bpy.app.version) >= MATERIAL_ONLINE_LIB_MIN_BLENDER


def _repo_by_url(url: str):
    """(index, extension repository) with this remote index url, (None, None) if not added"""
    repos = getattr(getattr(bpy.context.preferences, "extensions", None), "repos", None) or []
    for i, repo in enumerate(repos):
        if getattr(repo, "remote_url", "").rstrip("/") == url.rstrip("/"):
            return i, repo
    return None, None


def _online_repo():
    """extension repository entry with the library's index url (None if not added)"""
    from .Constants import MATERIAL_ONLINE_LIB_REPO_URL
    return _repo_by_url(MATERIAL_ONLINE_LIB_REPO_URL)


# --- optional BigthirstyTM add-on extensions (Constants.BIGTHIRSTY_EXTRAS), installed only on request ---
def get_extra(key: str) -> dict | None:
    from .Constants import BIGTHIRSTY_EXTRAS
    return next((e for e in BIGTHIRSTY_EXTRAS if e["key"] == key), None)


def get_extra_state(extra: dict) -> dict:
    """{"repo", "installed", "enabled"} of an optional extension"""
    index, repo = _repo_by_url(extra["repo_url"])
    state = {"repo": repo is not None, "installed": False, "enabled": False}
    if repo is not None:
        try:
            state["installed"] = os.path.isfile(os.path.join(repo.directory, extra["pkg_id"], "blender_manifest.toml"))
        except (TypeError, ValueError):
            pass
        state["enabled"] = f"bl_ext.{repo.module}.{extra['pkg_id']}" in bpy.context.preferences.addons
    return state


def install_extra(extra: dict) -> None:
    """adds the extension repository (if needed) and starts Blender's own install (modal, progress in the status
    bar, enabled on install). Needs a window context (called from a button). Raises RuntimeError."""
    if not supports_online_library():
        raise RuntimeError("needs Blender 5.3 or newer")
    if not getattr(bpy.app, "online_access", False):
        raise RuntimeError("enable Allow Online Access first (Preferences > System)")
    index, repo = _repo_by_url(extra["repo_url"])
    if repo is None:
        result = bpy.ops.preferences.extension_repo_add(name=extra["repo_name"], remote_url=extra["repo_url"],
                                                        type="REMOTE")
        if "FINISHED" not in result:
            raise RuntimeError("Blender did not add the extension repository")
        index, repo = _repo_by_url(extra["repo_url"])
        if repo is None:
            raise RuntimeError("extension repository not found after adding it")
    try:
        bpy.ops.extensions.repo_sync(repo_index=index)
        bpy.ops.extensions.package_install("INVOKE_DEFAULT", repo_index=index, pkg_id=extra["pkg_id"],
                                           enable_on_install=True)
    except (RuntimeError, AttributeError, TypeError) as e:
        raise RuntimeError(f"install failed ({e}): install it in Preferences > Get Extensions") from e


def uninstall_extra(extra: dict) -> None:
    """Blender's uninstall (the repository entry stays, like Get Extensions)"""
    index, repo = _repo_by_url(extra["repo_url"])
    if repo is None:
        return
    try:
        bpy.ops.extensions.package_uninstall(repo_index=index, pkg_id=extra["pkg_id"])
    except (RuntimeError, AttributeError, TypeError) as e:
        raise RuntimeError(f"uninstall failed ({e}): remove it in Preferences > Add-ons") from e


def get_online_library_entry():
    """asset library entry the extension registered (remote url, enabled), None if missing"""
    from .Constants import MATERIAL_ONLINE_LIB_NAME, MATERIAL_ONLINE_LIB_PKG_ID
    if not supports_online_library():
        return None
    try:
        libs = bpy.context.preferences.filepaths.asset_libraries
    except AttributeError:
        return None
    for lib in libs:
        ext_id = getattr(lib, "extension_id", "") or ""
        if ext_id.endswith("." + MATERIAL_ONLINE_LIB_PKG_ID) or lib.name == MATERIAL_ONLINE_LIB_NAME:
            if getattr(lib, "use_remote_url", False) and lib.enabled:
                return lib
    return None


def get_online_library_state() -> dict:
    """{"supported", "repo" (repository added), "library" (asset library registered by the extension),
    "online" (Blender's Allow Online Access)}"""
    state = {"supported": supports_online_library(), "repo": False, "library": False,
             "online": bool(getattr(bpy.app, "online_access", False))}
    if not state["supported"]:
        return state
    state["repo"] = _online_repo()[1] is not None
    state["library"] = get_online_library_entry() is not None
    return state


# --- remote listing (Blender's sync writes it into the library's cache folder: _v1/assets-*.json) ---
_online_listing_cache: dict = {"key": None, "files": None, "assets": None}
_online_index_cache: dict = {"key": None, "index": None}
_online_download_lock = threading.Lock()


def _online_cache_path() -> Path | None:
    lib = get_online_library_entry()
    if lib is None or not lib.path:
        return None
    return Path(bpy.path.abspath(lib.path))


def _read_listing_pages(pages: list) -> tuple[dict, dict]:
    """(asset name -> file path, file path -> {url, hash, size}) of the MATERIAL assets"""
    assets, files = {}, {}
    for page in pages:
        for f in page.get("files", []):
            files[f["path"]] = {"url": f.get("url") or "", "hash": f.get("hash") or "",
                                "size": f.get("size_in_bytes") or 0}
        for a in page.get("assets", []):
            if str(a.get("id_type", "")).upper() == "MATERIAL" and a.get("files"):
                assets[a["name"]] = a["files"][0]
    return assets, files


def _fetch_remote_listing(remote_url: str) -> list:
    """listing pages straight from the server (no Blender sync yet); needs Allow Online Access"""
    base = remote_url.rstrip("/") + "/"
    headers = {"User-Agent": "blendermania-addon"}

    def fetch(rel):
        with urllib.request.urlopen(urllib.request.Request(base + rel, headers=headers), timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))

    meta = fetch("_asset-library-meta.json")
    index = fetch(meta["api_versions"]["v1"]["url"])
    return [fetch(p["url"]) for p in index.get("pages", [])]


def get_online_listing() -> tuple[dict, dict] | None:
    """(assets, files) of the online library, from Blender's cache, else fetched once per session"""
    lib = get_online_library_entry()
    if lib is None:
        return None
    cache = _online_cache_path()
    page_files = sorted((cache / "_v1").glob("assets-*.json")) if cache and (cache / "_v1").is_dir() else []
    try:
        key = ("cache", str(cache), tuple((str(p), p.stat().st_mtime) for p in page_files)) if page_files \
            else ("remote", lib.remote_url)
    except OSError:
        key = ("remote", lib.remote_url)
    if _online_listing_cache["key"] == key:
        return _online_listing_cache["assets"], _online_listing_cache["files"]
    try:
        if page_files:
            pages = [json.loads(p.read_text(encoding="utf-8")) for p in page_files]
        elif getattr(bpy.app, "online_access", False):
            pages = _fetch_remote_listing(lib.remote_url)
        else:
            return None
    except (OSError, ValueError, KeyError, urllib.error.URLError) as e:
        debug(f"online material library listing failed: {e}")
        return None
    assets, files = _read_listing_pages(pages)
    _online_listing_cache.update(key=key, assets=assets, files=files)
    return assets, files


def _online_materiallib_path() -> Path | None:
    """MaterialLib.txt for the online index: the downloaded online one, else the current Material Lib"""
    online = get_online_materiallib_file()
    if online is not None:
        return online
    path = Path(bpy.path.abspath(get_global_props().ST_materialLibPath or ""))
    return path if path.is_file() else None


def build_online_index(assets: dict, materiallib: Path) -> dict:
    """same shape as build_library_index; links derived from the names (TM_<link>_asset) and checked against the
    MaterialLib.txt (the listing has no native link)"""
    linkfulls = _parse_linkfulls(materiallib)
    link_to_linkfulls: dict = {}
    for linkfull, mats in linkfulls.items():
        for m in mats:
            link_to_linkfulls.setdefault(m, []).append(linkfull)

    by_name, by_link, by_linkfull = {}, {}, {}
    for name in assets:
        link = _name_to_link(name)
        if link not in link_to_linkfulls:
            link = ""
        by_name[name] = {"link": link, "linkfull": (link_to_linkfulls.get(link) or [""])[0],
                         "physics": "", "gameplay": "", "catalog": "", "preview_only": False, "conditional": False}
        if not link:
            continue
        if name == f"TM_{link}_asset" or link not in by_link:
            by_link[link] = name
        for lf in link_to_linkfulls[link]:
            if name == f"TM_{link}_asset" or lf not in by_linkfull:
                by_linkfull[lf] = name
    return {"path": None, "online": True, "by_name": by_name, "by_link": by_link, "by_linkfull": by_linkfull}


def get_online_library_index() -> dict | None:
    listing = get_online_listing()
    materiallib = _online_materiallib_path()
    if listing is None or materiallib is None:
        return None
    try:
        key = (_online_listing_cache["key"], str(materiallib), os.path.getmtime(materiallib))
    except OSError:
        return None
    if _online_index_cache["key"] != key:
        try:
            _online_index_cache["index"] = build_online_index(listing[0], materiallib)
        except (OSError, ValueError) as e:
            debug(f"online material library index failed: {e}")
            _online_index_cache["index"] = None
        _online_index_cache["key"] = key
    return _online_index_cache["index"]


_sha256_memo: dict = {}   # str(path) -> ((size, mtime_ns), hash): bundles are 20-100 MB, hashed once per change


def _sha256_of(path: Path) -> str:
    try:
        st = path.stat()
        stamp = (st.st_size, st.st_mtime_ns)
    except OSError:
        stamp = None
    memo = _sha256_memo.get(str(path))
    if stamp is not None and memo is not None and memo[0] == stamp:
        return memo[1]
    digest = _sha256_file(path)
    if stamp is not None:
        _sha256_memo[str(path)] = (stamp, digest)
    return digest


def _sha256_file(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_online_material_file(name: str) -> Path | None:
    """local .blend (bundle) holding the online library material `name`; downloads only this bundle into Blender's
    cache of the library (same path Blender's Asset Browser uses) when it is missing or outdated.
    Raises RuntimeError when the download is not possible."""
    listing = get_online_listing()
    cache = _online_cache_path()
    if listing is None or cache is None:
        return None
    assets, files = listing
    rel = assets.get(name)
    if rel is None:
        return None
    info = files.get(rel, {})
    expected = (info.get("hash") or "").split(":")[-1].lower()
    target = (cache / rel).resolve()
    if not target.is_relative_to(cache.resolve()):
        raise RuntimeError(f"invalid file path in the listing: {rel}")
    with _online_download_lock:
        if target.is_file() and (not expected or _sha256_of(target) == expected):
            return target
        if not getattr(bpy.app, "online_access", False):
            raise RuntimeError("Allow Online Access is off (Preferences > System), the material can't be downloaded")
        url = info.get("url") or ""
        if not url:
            lib = get_online_library_entry()
            url = lib.remote_url.rstrip("/") + "/" + urllib.parse.quote(rel)
        debug(f"downloading online library bundle {rel} ({info.get('size', 0) / 1e6:.1f} MB)")
        part = target.with_name(target.name + ".blendermania-part")
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "blendermania-addon"})
            with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as out:
                shutil.copyfileobj(r, out, 1 << 20)
            if expected and _sha256_of(part) != expected:
                raise RuntimeError(f"checksum mismatch for {rel}")
            os.replace(part, target)
        except (OSError, urllib.error.URLError) as e:
            raise RuntimeError(f"download of {rel} failed: {e}") from e
        finally:
            if part.exists():
                try:
                    part.unlink()
                except OSError:
                    pass
    return target


def show_online_download_error(message: str) -> None:
    print(f"Blendermania: online material library: {message}")
    if bpy.app.background:
        return
    try:
        from .Functions import show_report_popup
        show_report_popup("Online material library", (message, "The addon shader is used instead."), icon="ERROR")
    except Exception:
        pass


def link_online_library() -> str:
    """Add button / first-start question: adds the library (raises RuntimeError) and selects its MaterialLib.txt
    when the Material Lib still points to the addon default. Returns a message."""
    messages = [add_online_library()]
    if get_installed_library_path() is None:
        if get_default_install_root() is None:  # Nadeo.ini / settings not known yet: try again a bit later
            _schedule_materiallib_retry()
        elif _materiallib_is_addon_default():
            try:
                messages.append(f"MaterialLib.txt selected: {download_online_materiallib()}")
            except Exception as e:
                messages.append(f"MaterialLib.txt download failed: {e}")
    return "; ".join(messages)


_ask_state = {"done": False}


def should_ask_online_library() -> bool:
    """Blender 5.3+ GUI, once per session (addon enabled / Blender started): ask to add the online library while no
    material library (online or installed copy) is there, unless the user ticked Don't ask again"""
    if _ask_state["done"] or not supports_online_library() or bpy.app.background:
        return False
    try:
        from ..ui.widgets.panels import get_prefs
        if get_prefs().online_material_library_dont_ask:
            return False
    except (KeyError, AttributeError):
        return False
    return get_online_library_entry() is None and get_installed_library_path() is None


def ask_online_library_once() -> None:
    """startup timer: shows the question dialog (tm.ask_online_material_library), at most once per session"""
    if not should_ask_online_library():
        return
    _ask_state["done"] = True
    wm = bpy.context.window_manager
    window = wm.windows[0] if wm and wm.windows else None
    if window is None:
        return
    with bpy.context.temp_override(window=window, screen=window.screen):
        bpy.ops.tm.ask_online_material_library("INVOKE_DEFAULT")


_reask_state = {"left": 0}


def ask_again_when_online() -> None:
    """the question dialog was confirmed while Allow Online Access was off: Blender's allow-online popup is shown
    instead, this shows the question again once online access is on (polls ~3 minutes, then gives up)"""
    _reask_state["left"] = 180
    if not bpy.app.timers.is_registered(_reask_poll):
        bpy.app.timers.register(_reask_poll, first_interval=1.0)


def _reask_poll():
    _reask_state["left"] -= 1
    try:
        if get_online_library_entry() is not None or get_installed_library_path() is not None:
            return None
        if getattr(bpy.app, "online_access", False):
            wm = bpy.context.window_manager
            window = wm.windows[0] if wm and wm.windows else None
            if window is not None:
                with bpy.context.temp_override(window=window, screen=window.screen):
                    bpy.ops.tm.ask_online_material_library("INVOKE_DEFAULT")
            return None
    except Exception as e:
        print(f"Blendermania: online material library question failed: {e}")
        return None
    return 1.0 if _reask_state["left"] > 0 else None


_materiallib_retry = {"left": 0}


def _schedule_materiallib_retry() -> None:
    _materiallib_retry["left"] = 12  # ~1 minute

    def retry():
        _materiallib_retry["left"] -= 1
        if get_default_install_root() is None:
            return 5.0 if _materiallib_retry["left"] > 0 else None
        if get_online_library_entry() is not None and _materiallib_is_addon_default():
            try:
                print(f"Blendermania: online MaterialLib.txt: {download_online_materiallib()}")
            except Exception as e:
                print(f"Blendermania: online MaterialLib.txt download failed: {e}")
        return None

    if not bpy.app.timers.is_registered(retry):
        bpy.app.timers.register(retry, first_interval=5.0)


def _materiallib_is_addon_default() -> bool:
    from .Constants import DEFAULT_MATERIAL_LIB_FILEPATH_TM2020
    current = get_global_props().ST_materialLibPath or ""
    if not current or not os.path.isfile(bpy.path.abspath(current)):
        return True
    return os.path.normcase(os.path.abspath(bpy.path.abspath(current))) == \
        os.path.normcase(os.path.abspath(DEFAULT_MATERIAL_LIB_FILEPATH_TM2020))


def add_online_library() -> str:
    """adds the extension repository and installs the library extension (Blender's own operators; they change the
    preferences like Get Extensions does). Returns a message; raises RuntimeError when Blender refuses."""
    from .Constants import MATERIAL_ONLINE_LIB_REPO_URL, MATERIAL_ONLINE_LIB_PKG_ID
    if not supports_online_library():
        raise RuntimeError("the online library needs Blender 5.3 or newer")
    if not getattr(bpy.app, "online_access", False):
        raise RuntimeError("enable Allow Online Access first (Preferences > System)")
    index, repo = _online_repo()
    if repo is None:
        result = bpy.ops.preferences.extension_repo_add(name="TM2020 Materials Library",
                                                        remote_url=MATERIAL_ONLINE_LIB_REPO_URL, type="REMOTE")
        if "FINISHED" not in result:
            raise RuntimeError("Blender did not add the extension repository")
        index, repo = _online_repo()
        if repo is None:
            raise RuntimeError("extension repository not found after adding it")
    try:
        bpy.ops.extensions.repo_sync(repo_index=index)
        bpy.ops.extensions.package_install(repo_index=index, pkg_id=MATERIAL_ONLINE_LIB_PKG_ID)
    except (RuntimeError, AttributeError, TypeError) as e:
        raise RuntimeError(f"repository added, installing the library failed ({e}): "
                           "install it in Preferences > Get Extensions") from e
    reset_library_index()
    lib = get_online_library_entry()
    if lib is None:
        exp = getattr(bpy.context.preferences, "experimental", None)
        if exp is not None and not getattr(exp, "use_remote_asset_libraries", True):
            raise RuntimeError("library installed, but Blender's remote asset libraries are turned off "
                               "(Preferences > Experimental > Remote Asset Libraries)")
        raise RuntimeError("library installed, but Blender did not register the asset library")
    # Remote libraries only offer APPEND and PACK (no APPEND_REUSE, no LINK). Pack: one shared material per library
    # material, stored in the .blend (Append made a new copy on every drop). Packed materials don't follow library
    # updates; the Moving Parts preview wires them like linked ones (MovingTexturePreview).
    lib.import_method = "PACK"
    return "Online material library added (materials are downloaded by Blender when used)"


def download_online_materiallib() -> Path:
    """MaterialLib.txt of the online library (checksum verified) into <install root>/online (Items/_Blendermania/Assets/MaterialAssetsLibrary);
    the Material Lib setting is pointed at it"""
    import hashlib
    from .Constants import MATERIAL_ONLINE_LIB_MATERIALLIB_URL, MATERIAL_ONLINE_LIB_MATERIALLIB_SHA
    online_dir = _online_dir()
    if online_dir is None:
        raise RuntimeError("Trackmania Items folder not found (check the Nadeo.ini setting)")
    headers = {"User-Agent": "blendermania-addon"}

    def fetch(url):
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
            return r.read()

    data = fetch(MATERIAL_ONLINE_LIB_MATERIALLIB_URL)
    try:
        expected = re.search(r"[0-9a-fA-F]{64}", fetch(MATERIAL_ONLINE_LIB_MATERIALLIB_SHA).decode("utf-8", "ignore"))
    except (urllib.error.URLError, OSError):
        expected = None
    if expected and hashlib.sha256(data).hexdigest().lower() != expected.group(0).lower():
        raise RuntimeError("MaterialLib.txt checksum mismatch, download again")
    target = online_dir / "MaterialLib.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    get_global_props().ST_materialLibPath = str(target)
    reset_library_index()
    try:  # keep the selection for other .blend files (like the offline install)
        from ..operators.OT_Settings import saveDefaultSettingsJSON
        saveDefaultSettingsJSON()
    except Exception as e:
        debug(f"saving settings after MaterialLib.txt download failed: {e}")
    return target



# --- versions / updates of the online library and its MaterialLib.txt (Asset Library panel) ---
def get_online_library_version() -> str | None:
    """version of the installed library extension (its blender_manifest.toml), None if not installed"""
    import tomllib
    from .Constants import MATERIAL_ONLINE_LIB_PKG_ID
    _index, repo = _online_repo()
    if repo is None:
        return None
    try:
        with open(os.path.join(repo.directory, MATERIAL_ONLINE_LIB_PKG_ID, "blender_manifest.toml"), "rb") as f:
            return tomllib.load(f).get("version")
    except (OSError, ValueError, TypeError):
        return None


def check_online_update() -> dict:
    """{"installed", "latest", "update"} of the library extension; raises when the repository can't be read"""
    from .Constants import MATERIAL_ONLINE_LIB_REPO_URL, MATERIAL_ONLINE_LIB_PKG_ID
    data = get_json(MATERIAL_ONLINE_LIB_REPO_URL)
    latest = next((p.get("version") for p in data.get("data", []) if p.get("id") == MATERIAL_ONLINE_LIB_PKG_ID), None)
    installed = get_online_library_version()
    return {"installed": installed, "latest": latest,
            "update": bool(latest and installed and version_key(latest) > version_key(installed))}


def update_online_library() -> str:
    """newest version of the library extension (Blender's own sync + install). Raises RuntimeError."""
    from .Constants import MATERIAL_ONLINE_LIB_PKG_ID
    if not getattr(bpy.app, "online_access", False):
        raise RuntimeError("enable Allow Online Access first (Preferences > System)")
    index, repo = _online_repo()
    if repo is None:
        raise RuntimeError("the online library is not added")
    try:
        bpy.ops.extensions.repo_sync(repo_index=index)
        bpy.ops.extensions.package_install(repo_index=index, pkg_id=MATERIAL_ONLINE_LIB_PKG_ID)
    except (RuntimeError, AttributeError, TypeError) as e:
        raise RuntimeError(f"update failed ({e}): update it in Preferences > Get Extensions") from e
    reset_library_index()
    return f"Online material library: {get_online_library_version() or '?'}"


def get_online_materiallib_file() -> Path | None:
    """the downloaded MaterialLib.txt of the online library (None if not downloaded): the new folder, else one an
    older version downloaded into _BlenderAssets (still used there until downloaded again)"""
    for root in _install_roots():
        path = root / "online" / "MaterialLib.txt"
        if path.is_file():
            return path
    return None


def check_materiallib_update() -> dict:
    """{"installed", "latest", "update", "file": True}: the downloaded MaterialLib.txt against the published checksum"""
    from .Constants import MATERIAL_ONLINE_LIB_MATERIALLIB_SHA
    req = urllib.request.Request(MATERIAL_ONLINE_LIB_MATERIALLIB_SHA, headers={"User-Agent": "blendermania-addon"})
    with urllib.request.urlopen(req, timeout=30) as r:
        m = re.search(r"[0-9a-fA-F]{64}", r.read().decode("utf-8", "ignore"))
    if m is None:
        raise RuntimeError("no checksum published")
    latest = m.group(0).lower()
    path = get_online_materiallib_file()
    installed = _sha256_of(path) if path is not None else None
    return {"installed": installed and installed[:8], "latest": latest[:8], "update": installed != latest, "file": True}
