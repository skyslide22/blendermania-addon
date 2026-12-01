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


@register_source(lambda n: n.endswith(".item.gbx"), "Item.Gbx", "*.Item.Gbx")
def _resolve_item_gbx(path: Path, options: SourceOptions) -> ImportBundle:
    from ..utils.Dotnet import run_convert_gbx_to_gltf
    from ..utils.Functions import is_blendermania_dotnet_installed
    if not is_blendermania_dotnet_installed():
        raise SourceError("blendermania-dotnet is not installed (Settings)")

    stem = path.name[: -len(".Item.Gbx")]
    out = _output_dir(options)
    glb, cfg = out / f"{stem}.glb", out / f"{stem}.json"
    res = run_convert_gbx_to_gltf(str(path), material_library_path(), str(glb), str(cfg))
    lines = (res.stdout or "").splitlines()
    warnings = [f"{path.name}: {l[len('WARNING: '):]}" for l in lines if l.startswith("WARNING: ")]
    if not res.success or not glb.is_file():
        raise SourceError(f"{path.name}: conversion failed\n{res.message}")
    return ImportBundle(source=path, scene=glb, config=cfg if cfg.is_file() else None, warnings=warnings)
