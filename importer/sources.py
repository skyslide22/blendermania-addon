"""Input files -> ImportBundle (scene + config).

A resolver is picked by file name (first match in registration order). To support a new input kind, add a
function decorated with ``@register_source(<matcher>, <label>, <file browser glob>)`` that returns an ImportBundle.
"""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


@dataclass
class ImportBundle:
    source: Path                 # what the user picked (also the cache key of the session)
    scene: Path                  # .glb / .gltf
    config: Path | None          # ItemConfig .json, None = geometry only
    warnings: list[str] = field(default_factory=list)   # from producing the bundle (e.g. the Gbx converter)


class SourceError(Exception):
    pass


@dataclass(frozen=True)
class SourceKind:
    label: str
    glob: str
    matches: Callable[[str], bool]
    resolve: Callable[[Path, "SourceOptions"], ImportBundle]


@dataclass
class SourceOptions:
    config_path: str = ""        # explicit config for a single glTF ("" = <name>.json next to it)
    output_dir: str = ""         # where converted files go ("" = temp folder of this Blender session)


SOURCE_KINDS: list[SourceKind] = []


def register_source(matches: Callable[[str], bool], label: str, glob: str):
    def deco(fn):
        SOURCE_KINDS.append(SourceKind(label, glob, matches, fn))
        return fn
    return deco


def file_browser_filter() -> str:
    return ";".join(k.glob for k in SOURCE_KINDS)


def find_kind(path: str | Path) -> SourceKind | None:
    name = Path(path).name.lower()
    return next((k for k in SOURCE_KINDS if k.matches(name)), None)


def resolve(path: str | Path, options: SourceOptions | None = None) -> ImportBundle:
    path = Path(path)
    if not path.is_file():
        raise SourceError(f"file not found: {path}")
    kind = find_kind(path)
    if kind is None:
        raise SourceError(f"unsupported file: {path.name} (supported: {file_browser_filter()})")
    return kind.resolve(path, options or SourceOptions())


def _output_dir(options: SourceOptions) -> Path:
    if options.output_dir.strip():
        import bpy
        out = Path(bpy.path.abspath(options.output_dir.strip()))
        out.mkdir(parents=True, exist_ok=True)
        return out
    import bpy
    root = Path(bpy.app.tempdir or tempfile.gettempdir()) / "tm_import"
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=root))


# -----------------------------
# glTF + config
# -----------------------------
def config_for_scene(scene: Path) -> Path | None:
    """<name>.json next to <name>.glb (also <name>.Item.json / <name>.config.json)"""
    stem = scene.name[: -len(scene.suffix)]
    for candidate in (f"{stem}.json", f"{stem}.Item.json", f"{stem}.config.json"):
        p = scene.with_name(candidate)
        if p.is_file():
            return p
    return None


@register_source(lambda n: n.endswith((".glb", ".gltf")), "glTF + ItemConfig", "*.glb;*.gltf")
def _resolve_gltf(path: Path, options: SourceOptions) -> ImportBundle:
    config = Path(options.config_path) if options.config_path.strip() else config_for_scene(path)
    bundle = ImportBundle(source=path, scene=path, config=config)
    if config is None:
        bundle.warnings.append(f"{path.name}: no config (.json) found, imported as plain geometry")
    elif not config.is_file():
        raise SourceError(f"config not found: {config}")
    return bundle


# -----------------------------
# Item.Gbx (converted by blendermania-dotnet)
# -----------------------------
def material_library_path() -> str:
    from ..utils.Functions import get_global_props, get_default_material_lib_path
    path = getattr(get_global_props(), "ST_materialLibPath", "") or ""
    return path if path and os.path.isfile(path) else get_default_material_lib_path()


# Converting is the slow part of importing an Item.Gbx (~1 s per file in its own dotnet process). Without an explicit
# output folder the result goes to Items/_Blendermania/Cache/GbxImport/<hash of the path>/ with a stamp (file size +
# time, material library, converter): reused while nothing changed. convert_item_files converts many files at once.
_STAMP = "stamp.json"


def _cache_folder(path: Path) -> Path | None:
    import hashlib
    from ..utils import Folders
    root = Folders.cache_sub(Folders.GBX_IMPORT_CACHE)
    if root is None:
        return None
    key = os.path.normcase(os.path.realpath(str(path)))
    return root / hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def _stamp(path: Path, library: str) -> dict:
    from ..utils.Functions import get_blendermania_dotnet_path
    from ..utils.Projects import active_project

    def file_stamp(p) -> list:
        try:
            st = os.stat(p)
            return [st.st_size, st.st_mtime_ns]
        except OSError:
            return []
    converter = get_blendermania_dotnet_path()
    # the mapping library next to the exe changes on its own in local converter builds
    mapping = Path(converter).with_name("TM_GenericMapping.dll") if converter else None
    stamp = {"Source": os.path.realpath(str(path)), "File": file_stamp(path), "Library": library,
             "LibraryFile": file_stamp(library), "Converter": file_stamp(converter),
             "Mapping": file_stamp(mapping) if mapping else []}
    if active_project():
        stamp["Sounds"] = _sounds_dir()     # sounds of the item go into the project
    return stamp


def _sounds_dir() -> str:
    from ..utils.Folders import gbx_assets_sub
    folder = gbx_assets_sub("ImportedSounds")
    return str(folder) if folder is not None else ""


def _read_cache(folder: Path, stamp: dict) -> ImportBundle | None:
    import json
    try:
        with open(folder / _STAMP, encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return None
    glb, cfg = folder / "item.glb", folder / "item.json"
    if saved.get("Stamp") != json.loads(json.dumps(stamp)) or not glb.is_file():
        return None
    if cfg.is_file() and _missing_extracted_files(cfg):
        return None                         # sounds written out of the item were deleted: convert again
    return ImportBundle(source=Path(stamp["Source"]), scene=glb, config=cfg if cfg.is_file() else None,
                        warnings=list(saved.get("Warnings") or []))


def _missing_extracted_files(cfg: Path) -> bool:
    """True if a Sound asset file of the config is gone (e.g. a sound the converter wrote out of the item into
    Folders.gbx_assets_sub("ImportedSounds") was deleted): converting again writes it again"""
    import json
    try:
        with open(cfg, encoding="utf-8") as f:
            assets = json.load(f).get("Assets") or []
    except (OSError, ValueError, AttributeError):
        return False
    return any(a.get("Type") == "Sound" and a.get("Path") and not os.path.isfile(a["Path"])
               for a in assets if isinstance(a, dict))


def _convert(path: Path, glb: Path, cfg: Path, library: str, sounds: str) -> tuple[list[str], str]:
    """runs the converter (thread safe, no bpy): (warnings, error)"""
    from ..utils.Dotnet import run_convert_gbx_to_gltf
    res = run_convert_gbx_to_gltf(str(path), library, str(glb), str(cfg), sounds)
    lines = (res.stdout or "").splitlines()
    warnings = [f"{path.name}: {l[len('WARNING: '):]}" for l in lines if l.startswith("WARNING: ")]
    if not res.success or not glb.is_file():
        return warnings, f"{path.name}: conversion failed\n{res.message}"
    return warnings, ""


def _convert_cached(path: Path, folder: Path, stamp: dict, sounds: str) -> str:
    """convert into the cache folder, stamp written last (an interrupted conversion is never reused); error or """""
    import json
    folder.mkdir(parents=True, exist_ok=True)
    try:
        (folder / _STAMP).unlink()
    except OSError:
        pass
    warnings, error = _convert(path, folder / "item.glb", folder / "item.json", stamp["Library"], sounds)
    if error:
        return error
    with open(folder / _STAMP, "w", encoding="utf-8") as f:
        json.dump({"Stamp": stamp, "Warnings": warnings}, f, ensure_ascii=False)
    return ""


def convert_item_files(paths, workers: int = 0):
    """generator: converts the Item.Gbx files missing in the cache, several dotnet processes at once.
    Yields (done, total); returns {path: error} of the failed ones (the import reports them again)."""
    import concurrent.futures
    from ..utils.Functions import is_blendermania_dotnet_installed
    if not is_blendermania_dotnet_installed():
        return {}
    library = material_library_path()
    todo = []
    for p in dict.fromkeys(Path(p) for p in paths):
        folder = _cache_folder(p)
        if folder is not None and p.is_file():
            stamp = _stamp(p, library)
            if _read_cache(folder, stamp) is None:
                todo.append((p, folder, stamp))
    errors: dict = {}
    sounds = _sounds_dir()
    if not todo:
        return errors
    workers = workers or max(1, min(8, (os.cpu_count() or 2) - 1))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_convert_cached, *job, sounds): job[0] for job in todo}
        pending, done = set(futures), 0
        yield 0, len(todo)
        while pending:
            finished, pending = concurrent.futures.wait(pending, timeout=0.1)
            for fut in finished:
                done += 1
                error = fut.result()
                if error:
                    errors[futures[fut]] = error
            yield done, len(todo)
    return errors


@register_source(lambda n: n.endswith(".item.gbx"), "Item.Gbx", "*.Item.Gbx")
def _resolve_item_gbx(path: Path, options: SourceOptions) -> ImportBundle:
    from ..utils.Functions import is_blendermania_dotnet_installed
    if not is_blendermania_dotnet_installed():
        raise SourceError("blendermania-dotnet is not installed (Settings)")

    library = material_library_path()
    folder = None if options.output_dir.strip() else _cache_folder(path)
    if folder is not None:
        stamp = _stamp(path, library)
        bundle = _read_cache(folder, stamp)
        if bundle is None:
            error = _convert_cached(path, folder, stamp, _sounds_dir())
            if error:
                raise SourceError(error)
            bundle = _read_cache(folder, stamp)
        if bundle is not None:
            bundle.source = path
            return bundle

    stem = path.name[: -len(".Item.Gbx")]
    out = _output_dir(options)
    glb, cfg = out / f"{stem}.glb", out / f"{stem}.json"
    warnings, error = _convert(path, glb, cfg, library, _sounds_dir())
    if error:
        raise SourceError(error)
    return ImportBundle(source=path, scene=glb, config=cfg if cfg.is_file() else None, warnings=warnings)
