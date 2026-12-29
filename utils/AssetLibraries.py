"""Blendermania asset libraries (custom ones the user creates + the original addon asset library).

- A .blend is declared an asset library by `Scene.tm_is_asset_library` (any scene). Only then the TM Asset tab
  is shown. The installed internal game assets blend counts as declared without the flag (releases predate it), and a
  file that already has own TM assets is declared once on load (files from before the flag existed).
- Libraries live in Items/_Blendermania/Assets (utils/Folders.py) or, shared with a project, in Items/<project>/_Assets
  (utils/Projects.py; only the project of the open file is searched); libraries in the old Items/_BlenderAssets are still
  found and used, new ones are created in the new folder.
- A declared, saved .blend inside one of these roots writes a marker file (MARKER_FILE) into its folder, so the
  Asset Library panel can list libraries without opening .blend files. Library = that folder (Blender asset
  libraries are folders), registered in the preferences with its folder name and import method Link.
- The original addon asset library (download "Install Complete Asset Library") lives in its own folder
  ADDON_ASSETS_LIB_FOLDER. Old installs unzipped it straight into _BlenderAssets (and registered the whole folder,
  so Blender also indexed the other libraries below it): `migrate_addon_assets_library` moves it.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import bpy
from bpy.app.handlers import persistent

MARKER_FILE = "blendermania_asset_library.json"
MARKER_FORMAT = 1
ADDON_ASSETS_LIB_FOLDER = "AddonAssetsLibrary"
# folders below _BlenderAssets that are no custom libraries (own install boxes / plain texture stores)
MANAGED_FOLDERS = {"internalgameassets", "defaultassets", "materialassetslibrary", ADDON_ASSETS_LIB_FOLDER.lower(), "textures",
                   "defaulttextures", "mapitemcache", "modcache", "lightanims"}
SCAN_DEPTH = 2          # _BlenderAssets/<Name>/ and _BlenderAssets/<Group>/<Name>/
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _\-.]*$")


# -----------------------------
# paths
# -----------------------------
def _norm(path) -> str:
    return os.path.normcase(os.path.normpath(os.path.realpath(str(path))))


def assets_root() -> Path | None:
    """Items/_Blendermania/Assets: where new common libraries go (None if the game Items folder is unknown)"""
    from .Folders import assets_dir
    return assets_dir()


def project_assets_root() -> Path | None:
    """Items/<project>/_Assets (None: this file has no project)"""
    from .Folders import project_assets_dir
    return project_assets_dir()


def assets_roots() -> list[Path]:
    """all folders with libraries: the project's, Items/_Blendermania/Assets, then the old Items/_BlenderAssets"""
    from .Folders import asset_roots
    return asset_roots()


def old_assets_root() -> Path | None:
    from .Folders import old_assets_dir
    return old_assets_dir()


def addon_assets_library_root() -> Path | None:
    """the addon asset library: an existing install in _BlenderAssets stays there, new installs go to Assets"""
    from .Folders import ADDON_ASSETS_LIBRARY, install_dir
    return install_dir(ADDON_ASSETS_LIBRARY)


def is_inside_assets_root(filepath: str) -> bool:
    if not filepath:
        return False
    from .Folders import PROJECT_ASSETS
    from .Projects import project_folder_of
    if (project := project_folder_of(filepath)) and _norm(filepath).startswith(_norm(project[0] / PROJECT_ASSETS) + os.sep):
        return True         # library of any project, also if another one is set
    return any(_norm(filepath).startswith(_norm(root) + os.sep) for root in assets_roots())


# -----------------------------
# declaration of the current file
# -----------------------------
def is_declared(context=None) -> bool:
    scenes = bpy.data.scenes
    if any(getattr(s, "tm_is_asset_library", False) for s in scenes):
        return True
    try:
        from .InternalGameAssets import is_internal_assets_blend_name
        return bool(bpy.data.filepath) and is_internal_assets_blend_name(bpy.data.filepath)
    except Exception:
        return False


def set_declared(value: bool) -> None:
    for scene in bpy.data.scenes:
        scene.tm_is_asset_library = value
    if bpy.data.filepath:
        write_marker(bpy.data.filepath, value, _local_asset_index() if value else None)


def _has_local_assets() -> bool:
    # local texture sets / custom materials / light animations (not marked as Blender asset) don't make a library
    return any(m.library is None and m.tm_asset_properties.is_asset
               and (m.asset_data is not None or m.tm_asset_properties.asset_type not in ("TEXTURESET", "CUSTOMMATERIAL", "LIGHTANIM"))
               for m in bpy.data.materials)


# -----------------------------
# marker files + scan
# -----------------------------
def _read_marker(folder: Path) -> dict:
    try:
        data = json.loads((folder / MARKER_FILE).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _local_asset_index() -> dict:
    """{material name: asset type} of this file's own addon assets (for the asset field search in other files)"""
    out = {}
    for mat in bpy.data.materials:
        props = getattr(mat, "tm_asset_properties", None)
        if mat.library is None and props is not None and props.is_asset and mat.asset_data is not None:
            out[mat.name] = props.asset_type
    return out


def write_marker(filepath: str, declared: bool, assets: dict | None = None) -> None:
    """add/remove the blend in the marker of its folder (only inside _BlenderAssets, managed folders excluded).
    assets ({material name: asset type}) is stored per blend so other files can list them without opening the blend."""
    if not is_inside_assets_root(filepath):
        return
    folder = Path(filepath).parent
    if folder.name.lower() in MANAGED_FOLDERS:
        return
    data = _read_marker(folder)
    old_blends = [b for b in data.get("blends", []) if isinstance(b, str)]
    old_index = data.get("assets") if isinstance(data.get("assets"), dict) else {}
    blends, index = list(old_blends), dict(old_index)
    name = Path(filepath).name
    if declared:
        if name not in blends:
            blends.append(name)
        if assets is not None:
            index[name] = assets
    else:
        if name in blends:
            blends.remove(name)
        index.pop(name, None)
    index = {b: a for b, a in index.items() if b in blends}
    if blends == old_blends and index == old_index:
        return
    marker = folder / MARKER_FILE
    try:
        if blends:
            marker.write_text(json.dumps({"format": MARKER_FORMAT, "blends": sorted(blends), "assets": index},
                                         indent=2), encoding="utf-8")
        elif marker.is_file():
            marker.unlink()
    except OSError as e:
        print(f"Blendermania: can't write {marker}: {e}")
    _scan_cache["time"] = 0.0


_scan_cache = {"time": 0.0, "root": None, "result": []}


def invalidate_scan() -> None:
    _scan_cache["time"] = 0.0


def scan_libraries(force: bool = False) -> list[dict]:
    """declared libraries below the asset roots: [{name, path, blends, project (True: library of this file's project)}]
    (cached 3 s, panels call this every redraw)"""
    roots = assets_roots()
    now = time.monotonic()
    if not force and _scan_cache["root"] == str(roots) and now - _scan_cache["time"] < 3.0:
        return _scan_cache["result"]
    result = []
    project_root = project_assets_root()
    for root in (r for r in roots if r.is_dir()):
        def walk(folder: Path, depth: int):
            try:
                entries = sorted((e for e in os.scandir(folder) if e.is_dir()), key=lambda e: e.name.lower())
            except OSError:
                return
            for e in entries:
                if depth == 1 and e.name.lower() in MANAGED_FOLDERS:
                    continue
                sub = Path(e.path)
                blends = [b for b in _read_marker(sub).get("blends", []) if (sub / b).is_file()]
                if blends:
                    result.append({"name": sub.name, "path": str(sub), "blends": blends, "project": root == project_root})
                elif depth < SCAN_DEPTH:
                    walk(sub, depth + 1)
        walk(root, 1)
    _scan_cache.update(time=now, root=str(roots), result=result)
    return result


def library_assets() -> list[tuple[str, str, str]]:
    """(blend path, material name, asset type) of all declared custom libraries, from their markers
    (libraries saved before the marker had an asset list are missing until they are saved again)"""
    out = []
    for lib in scan_libraries():
        folder = Path(lib["path"])
        index = _read_marker(folder).get("assets") or {}
        for blend in lib["blends"]:
            for name, asset_type in (index.get(blend) or {}).items():
                out.append((str(folder / blend), name, asset_type))
    return out


# -----------------------------
# preferences
# -----------------------------
def _libs():
    return bpy.context.preferences.filepaths.asset_libraries


def find_registered(folder) -> object | None:
    target = _norm(folder)
    for lib in _libs():
        if lib.path and _norm(bpy.path.abspath(lib.path)) == target:
            return lib
    return None


def register_library(folder, name: str | None = None, import_method: str = "LINK"):
    """add the folder to the preferences (Link: items keep pointing at the library, gbx paths stay valid)"""
    lib = find_registered(folder)
    if lib is None:
        taken = {l.name for l in _libs()}
        base = name or Path(folder).name
        unique, i = base, 2
        while unique in taken:
            unique, i = f"{base} {i}", i + 1
        lib = _libs().new(name=unique, directory=str(folder))
    try:
        lib.import_method = import_method
    except (AttributeError, TypeError):
        pass
    _save_userpref()
    return lib


def unregister_library(folder) -> bool:
    lib = find_registered(folder)
    if lib is None:
        return False
    _libs().remove(lib)
    _save_userpref()
    return True


def _save_userpref() -> None:
    """mark the preferences changed: auto-save on quit only writes dirty preferences (python edits don't set it),
    without auto-save Blender shows them as unsaved like any other preference change"""
    try:
        bpy.context.preferences.is_dirty = True
    except AttributeError:
        pass


# -----------------------------
# create a new custom library
# -----------------------------
def validate_new_name(name: str) -> str | None:
    """error text or None"""
    from .Folders import items_dir
    name = name.strip()
    if assets_root() is None:
        return "Trackmania Items folder not found (check the Nadeo.ini setting)"
    if not name or not _NAME_RE.match(name):
        return "Use letters, digits, space, _ - . (starting with a letter or digit)"
    if name.lower() in MANAGED_FOLDERS:
        return f"'{name}' is reserved"
    for r in assets_roots():
        if (r / name).exists():
            return f"{Path(os.path.relpath(r / name, items_dir())).as_posix()} already exists"
    return None


def new_library_blend_path(name: str, in_project: bool = False) -> Path:
    name = name.strip()
    root = project_assets_root() if in_project else None
    return (root or assets_root()) / name / f"{name}.blend"


def create_library(name: str, in_project: bool = False) -> tuple[Path, object]:
    """new library WITHOUT touching the open file: an empty .blend written by a background Blender, declared by
    its marker (adopted as Scene.tm_is_asset_library when it is opened the first time), registered in the prefs"""
    blend = new_library_blend_path(name, in_project)
    if in_project:
        from .Projects import ensure_project, file_project
        ensure_project(file_project())      # the library finds its project by the project file
    blend.parent.mkdir(parents=True)
    expr = ("import bpy\n"
            "bpy.ops.wm.read_homefile(use_empty=True)\n"
            f"bpy.ops.wm.save_as_mainfile(filepath={str(blend)!r}, compress=True)\n")
    try:
        out = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", "--python-expr", expr],
                             capture_output=True, text=True, timeout=120,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0)
    except (OSError, subprocess.SubprocessError) as e:
        raise RuntimeError(f"Blender could not create {blend}: {e}")
    if not blend.is_file():
        raise RuntimeError(f"Blender could not create {blend}:\n{out.stdout[-1500:]}\n{out.stderr[-1500:]}")
    write_marker(str(blend), True)
    return blend, register_library(blend.parent)


def is_listed_in_marker(filepath: str) -> bool:
    return Path(filepath).name in _read_marker(Path(filepath).parent).get("blends", [])


# -----------------------------
# original addon asset library (own folder + migration of old installs)
# -----------------------------
def _old_library_files(root: Path) -> list[Path]:
    """files of an old install directly in _BlenderAssets (<GameType>_assets.blend + catalog + leftover zip)"""
    files = [p for p in root.glob("*_assets.blend")]
    if files:
        files += [p for p in (root / "blender_assets.cats.txt", root / "blender_assets.cats.txt~") if p.is_file()]
        files += [p for p in root.glob("*_assets.blend1")]
    return files


def fix_moved_library_images(blend: Path, levels_up: int = 1) -> bool:
    """the addon library images are '//Textures/...' relative to the old blend location -> '//../Textures/...'.
    Runs a background Blender (factory settings, the addon props are kept as plain id properties)."""
    prefix = "//" + "../" * levels_up
    expr = ("import bpy\n"
            "n = 0\n"
            "for i in bpy.data.images:\n"
            "    p = i.filepath.replace('\\\\', '/')\n"
            "    if p.lower().startswith('//textures/'):\n"
            f"        i.filepath = {prefix!r} + p[2:]; n += 1\n"
            "if n: bpy.ops.wm.save_mainfile(compress=True)\n"
            "print('TM_FIXED', n)\n")
    try:
        out = subprocess.run([bpy.app.binary_path, "-b", "--factory-startup", str(blend), "--python-expr", expr],
                             capture_output=True, text=True, timeout=300,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"Blendermania: fixing image paths of {blend} failed: {e}")
        return False
    ok = "TM_FIXED" in out.stdout
    if not ok:
        print(f"Blendermania: fixing image paths of {blend} failed:\n{out.stdout[-2000:]}\n{out.stderr[-2000:]}")
    for leftover in blend.parent.glob(blend.name + "1"):     # .blend1 backup of the save
        try:
            leftover.unlink()
        except OSError:
            pass
    return ok


def move_old_install(root: Path, target: Path) -> list[Path]:
    """move the old files into the library folder, returns the moved .blend files"""
    target.mkdir(parents=True, exist_ok=True)
    moved = []
    for src in _old_library_files(root):
        dst = target / src.name
        try:
            if dst.exists():
                dst.unlink()
            shutil.move(str(src), str(dst))
        except OSError as e:
            print(f"Blendermania: can't move {src} -> {dst}: {e}")
            continue
        if dst.suffix.lower() == ".blend":
            moved.append(dst)
    leftover = root / "assets.zip"           # the old download was never deleted
    if leftover.is_file():
        try:
            leftover.unlink()
        except OSError:
            pass
    return moved


def repoint_registered_root(root: Path, target: Path) -> None:
    """preference entry of the whole _BlenderAssets folder (old installs) -> library folder"""
    lib = find_registered(root)
    if lib is not None:
        lib.path = str(target)
        _save_userpref()


def needs_migration() -> bool:
    root = old_assets_root()       # very old installs were unzipped straight into _BlenderAssets
    return bool(root and root.is_dir() and (_old_library_files(root) or find_registered(root) is not None))


_migration = {"running": False}


def migrate_addon_assets_library(blocking: bool = False) -> None:
    """old install -> ADDON_ASSETS_LIB_FOLDER. Files are moved right away, the image path fix runs in a thread."""
    if _migration["running"] or not needs_migration():
        return
    # stays inside _BlenderAssets: the moved blend's images point at '//../Textures/' (_BlenderAssets/Textures)
    root = old_assets_root()
    target = root / ADDON_ASSETS_LIB_FOLDER
    moved = move_old_install(root, target)
    repoint_registered_root(root, target)
    if moved:
        print(f"Blendermania: moved the addon asset library into {target}")
    if not moved:
        return

    def work():
        try:
            for blend in moved:
                fix_moved_library_images(blend)
        finally:
            _migration["running"] = False

    _migration["running"] = True
    if blocking:
        work()
    else:
        import threading
        threading.Thread(target=work, daemon=True).start()


def is_migration_running() -> bool:
    return _migration["running"]


# -----------------------------
# handlers
# -----------------------------
@persistent
def _on_load_post(_dummy):
    # declare once (only if the flag was never set, so Undeclare sticks):
    # - libraries made by create_library (declared by their marker only)
    # - files with own TM assets from before the flag existed
    if bpy.data.filepath and not is_declared() and (is_listed_in_marker(bpy.data.filepath) or _has_local_assets()):
        scene = bpy.data.scenes[0] if bpy.data.scenes else None
        if scene is not None and not scene.is_property_set("tm_is_asset_library"):
            for s in bpy.data.scenes:
                s.tm_is_asset_library = True
    _scan_cache["time"] = 0.0
    # after the startup re-registration of missing library entries (_deferred_migration), the file's UI is ready
    if not bpy.app.background and not bpy.app.timers.is_registered(_steer_timer):
        bpy.app.timers.register(_steer_timer, first_interval=3.0)


@persistent
def _on_save_post(_dummy):
    if bpy.data.filepath:
        declared = any(getattr(s, "tm_is_asset_library", False) for s in bpy.data.scenes)
        write_marker(bpy.data.filepath, declared, _local_asset_index() if declared else None)


def _internal_library_names() -> set:
    """names of the internal game asset library entries (renamed 'X 2' entries included, found by folder)"""
    from .InternalGameAssets import INTERNAL_ASSETS_LIB_NAME, LEGACY_LIB_NAME, get_built_internal_assets
    names = {INTERNAL_ASSETS_LIB_NAME, LEGACY_LIB_NAME}
    root = get_built_internal_assets()
    if root is not None:
        target = _norm(root)
        names |= {l.name for l in _libs() if l.path and _norm(bpy.path.abspath(l.path)) == target}
    return names


def _material_library_ref() -> str:
    """Asset Browser library to show instead of the internal one: the online material library (BigthirstyTM), else
    the offline install, else All"""
    from .Constants import MATERIAL_ASSETS_LIB_NAME
    from .MaterialAssetsLibrary import get_online_library_entry
    online = get_online_library_entry()
    if online is not None:
        return online.name
    if any(l.name == MATERIAL_ASSETS_LIB_NAME for l in _libs()):
        return MATERIAL_ASSETS_LIB_NAME
    return "ALL"


def steer_asset_browsers_off_internal() -> int:
    """Asset Browsers saved showing the internal game asset library (in the .blend or startup.blend) switch to the
    material library: the internal one holds the game textures custom materials link to, not materials to use.
    Only on file load / startup, choosing it by hand afterwards stays. Returns the number of browsers changed."""
    try:
        internal = _internal_library_names()
        target = None
        changed = 0
        for screen in bpy.data.screens:
            for area in screen.areas:
                for space in area.spaces:
                    if space.type != "FILE_BROWSER" or getattr(space, "browse_mode", "") != "ASSETS":
                        continue
                    params = space.params
                    if params is None or getattr(params, "asset_library_reference", None) not in internal:
                        continue
                    target = target or _material_library_ref()
                    try:
                        params.asset_library_reference = target
                    except TypeError:
                        params.asset_library_reference = "ALL"
                    changed += 1
        return changed
    except Exception as e:
        print(f"Blendermania: switching Asset Browsers to the material library failed: {e}")
        return 0


def _steer_timer():
    steer_asset_browsers_off_internal()
    return None


_ensure_retry = {"left": 12}


def _ensure_libraries_registered():
    """re-register installed libraries whose preference entries are missing; retried for ~1 min (timer) while the
    Items folder isn't known yet (Nadeo.ini / settings read later)"""
    from . import InternalGameAssets, MaterialAssetsLibrary
    for module in (InternalGameAssets, MaterialAssetsLibrary):
        try:
            module.ensure_registered()
        except Exception as e:
            print(f"Blendermania: re-registering the {module.__name__} asset library failed: {e}")
    if InternalGameAssets.get_internal_assets_root() is None and _ensure_retry["left"] > 0:
        _ensure_retry["left"] -= 1
        return 5.0      # timer: run again in 5 s
    return None


def _deferred_migration():
    try:
        from .Folders import write_readme, root
        if root() is not None and root().is_dir():      # only once the addon wrote something there
            write_readme()
    except Exception as e:
        print(f"Blendermania: writing Items/_Blendermania/README.txt failed: {e}")
    try:
        migrate_addon_assets_library()
    except Exception as e:
        print(f"Blendermania: migrating the addon asset library failed: {e}")
    try:
        from .InternalGameAssets import migrate_legacy_install
        migrate_legacy_install()
    except Exception as e:
        print(f"Blendermania: migrating the internal game assets failed: {e}")
    # entries missing from the preferences while the files are installed (prefs not saved, other user config, ...);
    # before the online library question, which only asks while no material library is registered
    if _ensure_libraries_registered() and not bpy.app.timers.is_registered(_ensure_libraries_registered):
        bpy.app.timers.register(_ensure_libraries_registered, first_interval=5.0)
    try:
        from .MaterialAssetsLibrary import ask_online_library_once
        ask_online_library_once()
    except Exception as e:
        print(f"Blendermania: online material library question failed: {e}")
    steer_asset_browsers_off_internal()
    return None


def register():
    bpy.types.Scene.tm_is_asset_library = bpy.props.BoolProperty(
        name="Asset Library", default=False,
        description="This .blend is a Blendermania asset library (shows the TM Asset tab)")
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    if _on_save_post not in bpy.app.handlers.save_post:
        bpy.app.handlers.save_post.append(_on_save_post)
    if not bpy.app.background:
        bpy.app.timers.register(_deferred_migration, first_interval=2.0)


def unregister():
    for timer in (_deferred_migration, _ensure_libraries_registered, _steer_timer):
        if bpy.app.timers.is_registered(timer):
            bpy.app.timers.unregister(timer)
    for handlers, fn in ((bpy.app.handlers.load_post, _on_load_post), (bpy.app.handlers.save_post, _on_save_post)):
        if fn in handlers:
            handlers.remove(fn)
    del bpy.types.Scene.tm_is_asset_library
