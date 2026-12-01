"""
TM2020 Material Assets Library (https://github.com/BigthirstyTM/TM2020-Material-Assets-Library) integration.

- install: download a release (release.json + N zip parts, sha256 checked), extract, register it as Blender asset library
  into Items/_BlenderAssets/MaterialAssetsLibrary/<edition>/<version> (same asset library name as the official
  Install-Library.ps1, which installs to %LOCALAPPDATA%; found by name, so either install works) and select its
  MaterialLib.txt (superset of the addon one: Stadium + other environments) as Material Lib.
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
import urllib.request
import urllib.error
import uuid
from pathlib import Path

import bpy

from .Constants import (
    MATERIAL_ASSETS_LIB_BLEND,
    MATERIAL_ASSETS_LIB_DOWNLOAD_BASE,
    MATERIAL_ASSETS_LIB_FALLBACK_VERSION,
    MATERIAL_ASSETS_LIB_NAME,
    MATERIAL_ASSETS_LIB_RELEASES_API,
)
from .Functions import debug, get_global_props
from .ReleaseInstaller import (
    Cancelled, download_and_extract, get_json, latest_version, long_path, version_key,
)


_HTTP_HEADERS = {"User-Agent": "blendermania-addon", "Accept": "application/vnd.github+json"}

LIBRARY_ASSET_PROP = "libraryAsset"           # Material prop: library material the shader was copied from
LIBRARY_DEFAULT_COLOR = "tm_library_default_color"  # custom prop: original cus_color of the library shader


# -----------------------------
# paths / installed state
# -----------------------------
def get_default_install_root() -> Path | None:
    """Items/_BlenderAssets/MaterialAssetsLibrary, next to the addon's other downloads (None if the game folder is unknown).
    Inside Items, so its textures can also be referenced by custom assets (bitmaps/texture sets) without copies."""
    from .Functions import get_game_doc_path_items_assets
    path = Path(get_game_doc_path_items_assets())
    if not path.is_absolute() or not path.parent.is_dir():  # Items folder must exist
        return None
    return path / "MaterialAssetsLibrary"


def _is_library_folder(path: Path) -> bool:
    return (path / MATERIAL_ASSETS_LIB_BLEND).is_file() and (path / "MaterialLib.txt").is_file()


def get_installed_library_path() -> Path | None:
    """folder of the registered library (asset library entry by name), None if not installed"""
    try:
        libs = bpy.context.preferences.filepaths.asset_libraries
    except AttributeError:
        return None
    for lib in libs:
        if lib.name == MATERIAL_ASSETS_LIB_NAME and lib.path:
            path = Path(bpy.path.abspath(lib.path))
            if _is_library_folder(path):
                return path
    return None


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
    try:
        lib.import_method = "APPEND_REUSE"  # editable copies, shared images/node groups are reused
    except (AttributeError, TypeError):
        pass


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
    path = get_installed_library_path()
    if path is None:
        return None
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


def find_library_material(link: str, collection: str = "") -> str | None:
    """library material name for a materiallib link (V2 panel: collection + material name)"""
    if not link:
        return None
    index = get_library_index()
    if index is None:
        return None
    from .materialLib import get_materiallibrary_materials
    entry = get_materiallibrary_materials().get(collection, {}).get(link)
    if entry and entry.get("LinkFull"):
        name = index["by_linkfull"].get(entry["LinkFull"].lower())
        if name:
            return name
    return index["by_link"].get(link)


# -----------------------------
# material instances
# -----------------------------
def _append_library_material(name: str) -> bpy.types.Material | None:
    """
    returns a NEW local copy of the library material (images and node groups are reused if already appended).
    The appended original is removed again, so the asset library material can be appended any number of times.
    """
    path = get_installed_library_path()
    if path is None:
        return None
    blend = str(path / MATERIAL_ASSETS_LIB_BLEND)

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

    mat = template.copy()
    if appended:
        bpy.data.materials.remove(template)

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


def apply_library_material_color(mat: bpy.types.Material, color, use_color: bool) -> None:
    """tint the library shader via its cus_color node (Custom* materials), restore the library color otherwise"""
    if mat is None or mat.node_tree is None:
        return
    node = mat.node_tree.nodes.get("cus_color")
    if node is None:
        return
    if use_color:
        rgba = list(color)[:4]
        node.outputs[0].default_value = rgba + [1.0] * (4 - len(rgba))
    elif LIBRARY_DEFAULT_COLOR in mat:
        node.outputs[0].default_value = list(mat[LIBRARY_DEFAULT_COLOR])


# -----------------------------
# install (worker thread + main thread poller)
# -----------------------------
class _InstallState:
    def __init__(self):
        self.lock     = threading.Lock()
        self.progress = 0.0
        self.status   = ""
        self.error    = ""
        self.done     = False
        self.result   = None   # installed folder
        self.cancel   = False


_state: _InstallState | None = None


def is_install_running() -> bool:
    return _state is not None and not _state.done


def cancel_install() -> None:
    if _state is not None:
        _state.cancel = True


_Cancelled = Cancelled
_get_json = get_json
_long = long_path


def _resolve_release(edition: str) -> tuple[str, str]:
    """(version, download base url) of the newest release of the edition, pinned version if the API fails"""
    version = MATERIAL_ASSETS_LIB_FALLBACK_VERSION
    try:
        version = latest_version(MATERIAL_ASSETS_LIB_RELEASES_API, re.compile(r"^v(.+)-" + re.escape(edition) + r"$")) or version
    except (urllib.error.URLError, OSError, ValueError) as e:
        debug(f"material assets library: release lookup failed ({e}), using {version}")
    return version, f"{MATERIAL_ASSETS_LIB_DOWNLOAD_BASE}v{version}-{edition}/"


def check_for_update() -> dict:
    """{"installed", "edition", "latest", "update"} for the installed edition; raises when GitHub can't be asked"""
    info = get_installed_library_info() or {}
    edition = info.get("edition") or get_global_props().LI_DL_MaterialAssetsEdition
    latest = latest_version(MATERIAL_ASSETS_LIB_RELEASES_API, re.compile(r"^v(.+)-" + re.escape(edition) + r"$"))
    installed = info.get("version")
    return {"installed": installed, "edition": edition, "latest": latest,
            "update": bool(latest and installed and version_key(latest) > version_key(installed))}


def _install_worker(state: _InstallState, edition: str, root: Path) -> None:
    def status(text, progress=None):
        with state.lock:
            state.status = text
            if progress is not None:
                state.progress = progress * 100
        debug(f"material assets library: {text}")

    staging = None
    try:
        status("Looking up release...", 0)
        version, base_url = _resolve_release(edition)
        manifest = _get_json(base_url + "release.json")
        if manifest.get("edition") != edition or manifest.get("version") != version:
            raise RuntimeError("release edition/version mismatch")

        dest  = root / edition / version
        cache = root / "Downloads" / f"{version}-{edition}"

        if _is_library_folder(dest):
            status(f"{edition} {version} already installed", 1)
            state.result = dest
            return
        if dest.exists():
            raise RuntimeError(f"folder exists but is no complete library, remove it: {dest}")

        staging = dest.with_name(dest.name + ".installing-" + uuid.uuid4().hex[:8])
        download_and_extract(base_url, manifest, cache, staging, report=status, cancelled=lambda: state.cancel)
        if not _is_library_folder(staging):
            raise RuntimeError("extracted files are no library (blend or MaterialLib.txt missing)")

        staging.replace(dest)
        staging = None
        shutil.rmtree(cache, ignore_errors=True)  # the zips are as large as the library itself
        state.result = dest
        status(f"Installed {edition} {version}", 1)

    except _Cancelled:
        state.error = "Cancelled"
    except Exception as e:  # report every failure in the ui
        state.error = str(e) or type(e).__name__
        debug(f"material assets library install failed: {e!r}")
    finally:
        if staging is not None:
            shutil.rmtree(_long(staging), ignore_errors=True)
        state.done = True


def _finish_install(state: _InstallState) -> None:
    tm_props = get_global_props()
    path = state.result
    register_asset_library(path)
    reset_library_index()
    tm_props.ST_materialLibPath = str(path / "MaterialLib.txt")  # update callback resets the materiallib cache
    try:
        from ..operators.OT_Settings import saveDefaultSettingsJSON
        saveDefaultSettingsJSON()
    except Exception as e:
        debug(f"saving settings after library install failed: {e}")


def start_install(edition: str) -> _InstallState:
    """start the download/installation thread, poll the returned state (progress 0-100, status, done, error)"""
    global _state
    if is_install_running():
        raise RuntimeError("an installation is already running")
    root = get_default_install_root()
    if root is None:
        raise RuntimeError("Trackmania Items folder not found, check the Nadeo.ini setting")
    _state = _InstallState()
    threading.Thread(target=_install_worker, args=(_state, edition, root), daemon=True).start()
    return _state


def finish_install(state: _InstallState) -> str:
    """main thread, after the worker is done without error: register library + Material Lib, returns a message"""
    _finish_install(state)
    return f"{state.status}: {state.result}"


# -----------------------------
# online library (Blender 5.3+ remote asset library extension)
# -----------------------------
def supports_online_library() -> bool:
    from .Constants import MATERIAL_ONLINE_LIB_MIN_BLENDER
    return tuple(bpy.app.version) >= MATERIAL_ONLINE_LIB_MIN_BLENDER


def _online_repo():
    """extension repository entry with the library's index url (None if not added)"""
    from .Constants import MATERIAL_ONLINE_LIB_REPO_URL
    repos = getattr(getattr(bpy.context.preferences, "extensions", None), "repos", None) or []
    for i, repo in enumerate(repos):
        if getattr(repo, "remote_url", "").rstrip("/") == MATERIAL_ONLINE_LIB_REPO_URL.rstrip("/"):
            return i, repo
    return None, None


def get_online_library_state() -> dict:
    """{"supported", "repo" (repository added), "library" (asset library registered by the extension)}"""
    from .Constants import MATERIAL_ONLINE_LIB_NAME
    state = {"supported": supports_online_library(), "repo": False, "library": False}
    if not state["supported"]:
        return state
    state["repo"] = _online_repo()[1] is not None
    try:
        libs = bpy.context.preferences.filepaths.asset_libraries
        state["library"] = any(l.name == MATERIAL_ONLINE_LIB_NAME for l in libs)
    except AttributeError:
        pass
    return state


def add_online_library() -> str:
    """adds the extension repository and installs the library extension (Blender's own operators; they change the
    preferences like Get Extensions does). Returns a message; raises RuntimeError when Blender refuses."""
    from .Constants import MATERIAL_ONLINE_LIB_REPO_URL, MATERIAL_ONLINE_LIB_PKG_ID
    if not supports_online_library():
        raise RuntimeError("the online library needs Blender 5.3 or newer")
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
    return "Online material library added (materials are downloaded by Blender when used)"


def download_online_materiallib() -> Path:
    """MaterialLib.txt of the online library (checksum verified) into Items/_BlenderAssets/MaterialAssetsLibrary/online;
    the Material Lib setting is pointed at it"""
    import hashlib
    from .Constants import MATERIAL_ONLINE_LIB_MATERIALLIB_URL, MATERIAL_ONLINE_LIB_MATERIALLIB_SHA
    root = get_default_install_root()
    if root is None:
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
    target = root / "online" / "MaterialLib.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    get_global_props().ST_materialLibPath = str(target)
    reset_library_index()
    return target

