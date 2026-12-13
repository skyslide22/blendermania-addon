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
import urllib.parse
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
    """Items/_Blendermania/Assets/MaterialAssetsLibrary, next to the addon's other downloads (None if the game folder is
    unknown); an install of an older version in Items/_BlenderAssets/MaterialAssetsLibrary is used there.
    Inside Items, so its textures can also be referenced by custom assets (bitmaps/texture sets) without copies."""
    from .Folders import MATERIAL_ASSETS_LIBRARY, install_dir
    return install_dir(MATERIAL_ASSETS_LIBRARY)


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
    # editable copies, shared images/node groups are reused; Blender 5.3 refuses APPEND_REUSE (only LINK/APPEND/PACK):
    # APPEND then, never the default PACK (read-only materials, see add_online_library)
    for method in ("APPEND_REUSE", "APPEND"):
        try:
            lib.import_method = method
            break
        except (AttributeError, TypeError):
            pass


def _find_installed_copy() -> Path | None:
    """installed library folder (<root>/<edition>/<version>) without relying on the preferences entry: the folder of
    the selected Material Lib if it is one, else the newest version of the selected edition (then of any edition)"""
    root = get_default_install_root()
    if root is None or not root.is_dir():
        return None
    try:
        current = get_global_props().ST_materialLibPath or ""
    except Exception:
        current = ""
    if current:
        folder = Path(bpy.path.abspath(current)).parent
        try:
            inside = folder.resolve().is_relative_to(root.resolve())
        except OSError:
            inside = False
        if inside and folder.name == "online":   # the online library is used: don't bring back an offline copy
            return None
        if inside and _is_library_folder(folder):
            return folder
    try:
        edition = get_global_props().LI_DL_MaterialAssetsEdition
    except Exception:
        edition = None
    found = []
    try:
        for ed in root.iterdir():
            if not ed.is_dir() or ed.name in ("Downloads", "online"):
                continue
            for ver in ed.iterdir():
                if ver.is_dir() and _is_library_folder(ver):
                    found.append((ed.name == edition, version_key(ver.name), ver))
    except OSError:
        return None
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
    root = get_default_install_root()
    if root is not None and (root / "online" / "MaterialLib.txt").is_file():
        return root / "online" / "MaterialLib.txt"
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
    # editable copies: Pack (the extension's default) gives read-only materials, which the moving texture preview
    # can't wire (utils/MovingTexturePreview.py), and doesn't follow library updates either.
    # Remote libraries only offer APPEND and PACK (no APPEND_REUSE, no LINK).
    lib.import_method = "APPEND"
    return "Online material library added (materials are downloaded by Blender when used)"


def download_online_materiallib() -> Path:
    """MaterialLib.txt of the online library (checksum verified) into <install root>/online (Items/_Blendermania/Assets/MaterialAssetsLibrary);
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
    """the downloaded MaterialLib.txt of the online library (None if not downloaded)"""
    root = get_default_install_root()
    path = root / "online" / "MaterialLib.txt" if root is not None else None
    return path if path is not None and path.is_file() else None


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
