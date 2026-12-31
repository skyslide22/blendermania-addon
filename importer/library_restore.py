"""Own materials, textures and sounds of imported items -> assets of an asset library instead of the open file.

find_missing(): what the items use and the open file does not have yet (the import only asks for a library then).
restore(): a background Blender opens the library .blend and creates the assets there with the same code the import uses
for the open file, after that they are linked here and given to the import session. The open file needs no save.

In the library: textures and sounds are copied into its folder, content it already has is reused. A Texture.Gbx (fx,
trees) becomes a Bitmap asset with its settings and image again, and its own Texture.Gbx is written for it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import traceback
from dataclasses import dataclass, field
from pathlib import Path

import bpy

from . import assets as A
from .config import ItemConfigData
from .material_identity import asset_file_path, asset_key, identity_from_config

_MATERIAL_TYPES = ("Custom", "TextureSet")
_TIMEOUT = 600


@dataclass
class ItemAssets:
    """what one item needs from the library (plain config data: goes to the background Blender as json)"""
    key: str                                            # ImportSession key of the item file
    collection: str                                     # material library collection ("Stadium")
    materials: list[dict] = field(default_factory=list)
    sounds: list[dict] = field(default_factory=list)
    bitmaps: list[dict] = field(default_factory=list)   # {"File", "Image", "Config", "Source"}, see _read_bitmaps
    assets: list[dict] = field(default_factory=list)    # all assets of the config, with located files

    def textures(self) -> dict[str, bool]:
        """file name -> file exists, of the texture files of the materials"""
        used = {v for m in self.materials for v in m.values() if isinstance(v, str)}
        files = [asset_file_path(a) for a in self.assets if a.get("Id") in used and a.get("Type", "ImgFile") == "ImgFile"]
        return {os.path.basename(f): os.path.isfile(f) for f in files + [b["Image"] for b in self.bitmaps] if f}


def _context(session, data: dict):
    from .context import ItemImportContext
    return ItemImportContext(session, ItemConfigData(data), None, [])


# --------------------------------------------------------------------------------------------------------------------
# in the user's Blender
# --------------------------------------------------------------------------------------------------------------------
def _read_bitmaps(files: list[str]) -> dict[str, dict]:
    """file -> {"File", "Image", "Config", "Source"} of the Texture.Gbx files that can become a Bitmap asset.
    Source: the same for a file with the same settings and image content (AssetProperties.restored_from)"""
    from ..utils.AssetLibraryFunctions import sha256_file
    from ..utils.Dotnet import run_read_bitmaps
    if not files:
        return {}
    with tempfile.TemporaryDirectory(prefix="tm_bitmaps_") as folder:
        out = os.path.join(folder, "bitmaps.json")
        result = run_read_bitmaps(files, out)
        try:
            with open(out, encoding="utf-8") as f:
                entries = json.load(f)
        except (OSError, ValueError):
            print(f"[Blendermania import] bitmaps could not be read: {result.message}")      # older converter
            return {}
    bitmaps = {}
    for file, entry in zip(files, entries):
        image = entry.get("Image") or ""
        if image and not os.path.isfile(image):
            image = os.path.join(os.path.dirname(file), os.path.basename(image))
        if not entry.get("Config") or not image:
            print(f"[Blendermania import] {file}: {entry.get('Error') or 'no image file'}")
            continue
        source = ""
        if os.path.isfile(image):
            source = hashlib.sha256((sha256_file(file) + sha256_file(image)).encode()).hexdigest()
        bitmaps[file] = {"File": file, "Image": image, "Config": entry["Config"], "Source": source}
    return bitmaps


def _find_restored(source: str, local_only: bool = False):
    return next((m for m in A._bitmap_assets() if source and m.tm_asset_properties.restored_from == source
                 and not (local_only and m.library is not None)), None)


def _sound_content(path) -> str:
    """hash of a .Sound.Gbx with its audio files (two sounds can only differ in the audio file of the same name)"""
    from ..utils.AssetLibraryFunctions import sha256_file
    from ..utils.SoundAssets import _references
    files = [Path(path)] + sorted(f for _name, f in _references(Path(path)) if f is not None)
    return hashlib.sha256("".join(sha256_file(f) for f in files).encode()).hexdigest()


def _loaded_sounds() -> dict[str, bpy.types.Material]:
    """content -> Sound asset that uses a .Sound.Gbx as it is, e.g. the copy an earlier import made in a library"""
    from ..utils.SoundAssets import game_sound_file
    out = {}
    for mat in A._sound_assets():
        game_sound = mat.tm_asset_properties.sound.game_sound
        file = game_sound_file(game_sound, mat) if game_sound and (mat.library or bpy.data.filepath
                                                                   or os.path.isabs(game_sound)) else None
        if file is not None and file.is_file():
            out.setdefault(_sound_content(file), mat)
    return out


def _use_bitmap(session, file: str, mat) -> None:
    """from now on the session takes mat for the Texture.Gbx file (assets.locate_missing_files)"""
    session.located_files[Path(file)] = session.located_files[Path(os.path.realpath(file))] = _bitmap_file(mat)


def _bitmap_file(mat) -> str:
    from ..utils.AssetLibraryFunctions import blend_dir, gbx_rel_path
    return str(blend_dir(mat) / gbx_rel_path(mat))


def _missing_bitmaps(session, configs: list[ItemConfigData]) -> dict[str, dict]:
    """the Texture.Gbx files of the items that are neither game files nor files of an asset library"""
    files = {}
    for config in configs:
        for asset in config.assets.values():
            path = asset.get("Path") or ""
            if asset.get("Type") != "Bitmap" or path in files or not os.path.isfile(asset_file_path(asset)):
                continue
            real, key = asset_file_path(asset), asset_key(asset)
            files[path] = "" if (A.pak_game_path(real) or A.find_loaded_bitmap(key) is not None
                                 or A._link_bitmap_from_owning_library(Path(real), key) is not None) else real
    bitmaps = _read_bitmaps(list(dict.fromkeys(f for f in files.values() if f)))
    missing = {}
    for path, real in files.items():
        if real not in bitmaps:
            continue
        found = _find_restored(bitmaps[real]["Source"])
        if found is not None:
            _use_bitmap(session, path, found)
            _use_bitmap(session, real, found)
        else:
            missing[path] = bitmaps[real]
    return missing


def find_missing(session, bundles) -> list[ItemAssets]:
    from .steps.materials import find_existing
    loaded = []
    for bundle in bundles:
        if bundle.config and bundle.config.is_file():
            config = ItemConfigData.load(bundle.config)
            A.locate_missing_files(config.assets, bundle.source.absolute(), session.located_files)
            loaded.append((bundle, config))
    bitmaps = _missing_bitmaps(session, [config for _bundle, config in loaded])
    out, seen, sounds = [], set(), None
    for bundle, config in loaded:
        A.locate_missing_files(config.assets, bundle.source.absolute(), session.located_files)     # bitmaps found above
        collection = config.get("Collection", "") or "Stadium"
        ctx = _context(session, config.data)
        item = ItemAssets(session._key(bundle.source), collection, assets=list(config.assets.values()))
        for name, mat_cfg in config.materials.items():
            if (mat_cfg.get("Type") or "Link") not in _MATERIAL_TYPES:
                continue
            identity = identity_from_config(mat_cfg, config.assets, collection)
            if identity in seen or session.options.reuse_materials and find_existing(ctx, identity, name) is not None:
                continue
            seen.add(identity)
            item.materials.append(mat_cfg)
        for asset in config.assets.values():
            key = asset_key(asset)
            if asset.get("Type") == "Sound" and key not in seen and A.find_loaded_sound(key) is None:
                seen.add(key)
                if sounds is None:
                    sounds = _loaded_sounds()
                file = asset_file_path(asset)
                same = sounds.get(_sound_content(file)) if sounds and os.path.isfile(file) else None
                if same is not None:
                    session.restored_sounds[key] = same
                else:
                    item.sounds.append(asset)
            elif asset.get("Type") == "Bitmap" and asset["Path"] in bitmaps and key not in seen:
                seen.add(key)
                item.bitmaps.append(bitmaps[asset["Path"]])
        if item.materials or item.sounds or item.bitmaps:
            out.append(item)
    return out


def restore(session, items: list[ItemAssets], blend: Path) -> None:
    """creates the assets in the library .blend, links them and adds them to the session. RuntimeError if it failed"""
    result = _run_background(items, blend)
    names = [n for entry in result["items"] for n in _names(entry)]
    A._link_materials(blend, names)
    linked = {m.name: m for m in bpy.data.materials if m.library is not None
              and A._norm(bpy.path.abspath(m.library.filepath)) == A._norm(blend)}
    for item, entry in zip(items, result["items"]):
        for bitmap, name in zip(item.bitmaps, entry["bitmaps"]):
            if name in linked:
                _use_bitmap(session, bitmap["File"], linked[name])
    for item, entry in zip(items, result["items"]):
        for asset in item.assets:           # as the import will see them
            if asset.get("Type") == "Bitmap":
                asset["Path"] = session.located_files.get(Path(asset_file_path(asset))) or asset["Path"]
        by_id = {a.get("Id", ""): a for a in item.assets}
        for mat_cfg, name in zip(item.materials, entry["materials"]):
            if name in linked:
                session.material_cache[(identity_from_config(mat_cfg, by_id, item.collection), False)] = linked[name]
        for asset, name in zip(item.sounds, entry["sounds"]):
            if name in linked:
                session.restored_sounds[asset_key(asset)] = linked[name]
        session.restore_warnings[item.key] = entry["warnings"]
        session.restore_notes[item.key] = f"assets of the library {blend.stem}: " + ", ".join(_names(entry))


def _names(entry: dict) -> list[str]:
    return [n for n in (*entry["materials"], *entry["bitmaps"], *entry["sounds"]) if n]


def restore_bitmaps_here(session, items: list[ItemAssets]) -> None:
    """the import creates materials, images and sounds in the open file itself, only the bitmaps are made before"""
    if not bpy.data.filepath:
        return
    for item in items:
        warnings = session.restore_warnings.setdefault(item.key, [])
        for bitmap in item.bitmaps:
            name = _bitmap(bitmap, warnings.append)
            if name:
                _use_bitmap(session, bitmap["File"], bpy.data.materials[name])


def _run_background(items: list[ItemAssets], blend: Path) -> dict:
    from ..utils import Functions
    from ..utils.BackgroundExport import WORKER_ENV
    from ..utils.Dotnet import BACKGROUND_PROCESS_FLAGS
    with tempfile.TemporaryDirectory(prefix="tm_restore_") as folder:
        job_path, result_path = os.path.join(folder, "job.json"), os.path.join(folder, "result.json")
        with open(job_path, "w", encoding="utf-8") as f:
            json.dump({
                "addon":        __package__.rsplit(".", 1)[0],
                "addon_parent": os.path.dirname(Functions.ADDON_ROOT_PATH.rstrip("/\\")),
                "worker":       "importer.library_restore",
                "nadeo_ini":    dict(Functions.nadeo_ini_settings),
                "pak_extract":  Functions.get_global_props().ST_pakExtractPath,
                "result":       result_path,
                "items":        [item.__dict__ for item in items],
            }, f)
        script = os.path.join(Functions.ADDON_ROOT_PATH, "utils", "BackgroundExportWorker.py")
        try:
            process = subprocess.run([bpy.app.binary_path, "-b", str(blend), "--python-exit-code", "1", "--python", script,
                                      "--", job_path], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, timeout=_TIMEOUT, env={**os.environ, WORKER_ENV: "1"},
                                     creationflags=BACKGROUND_PROCESS_FLAGS)
        except (OSError, subprocess.SubprocessError) as e:
            raise RuntimeError(f"Blender could not open the library {blend.name}: {e}")
        try:
            with open(result_path, encoding="utf-8") as f:
                result = json.load(f)
        except (OSError, ValueError):
            print(process.stdout.decode("utf-8", errors="replace")[-4000:])
            raise RuntimeError(f"The assets could not be added to the library {blend.name} (details in the system console)")
    if result.get("error"):
        raise RuntimeError(f"The assets could not be added to the library {blend.name}: {result['error']}")
    return result


# --------------------------------------------------------------------------------------------------------------------
# in the background Blender, the library is the open file (started by utils/BackgroundExportWorker.py)
# --------------------------------------------------------------------------------------------------------------------
def run_worker(job: dict) -> None:
    from ..utils import Functions
    Functions.nadeo_ini_settings.update(job["nadeo_ini"])
    if job["pak_extract"]:
        Functions.get_global_props()["ST_pakExtractPath"] = job["pak_extract"]
    try:
        result = {"items": _create_all([ItemAssets(**item) for item in job["items"]])}
    except Exception as e:
        traceback.print_exc()
        result = {"error": str(e)}
    with open(job["result"], "w", encoding="utf-8") as f:
        json.dump(result, f)


def _create_all(items: list[ItemAssets]) -> list[dict]:
    from ..utils.AssetLibraryFunctions import blend_dir, sync_all_catalogs
    from .session import ImportSession
    before = set(bpy.data.materials)
    session, stored, out = ImportSession(), {}, []
    bitmap_names, bitmap_files, bitmap_warnings = [], {}, []
    for item in items:          # first: texture sets of any item may use them
        warnings: list[str] = []
        names = [_bitmap(b, warnings.append) for b in item.bitmaps]
        bitmap_files.update({b["File"]: _bitmap_file(bpy.data.materials[n]) for b, n in zip(item.bitmaps, names) if n})
        bitmap_names.append(names)
        bitmap_warnings.append(warnings)
    for item, names, warnings in zip(items, bitmap_names, bitmap_warnings):
        for asset in item.assets:
            if asset.get("Type", "ImgFile") == "ImgFile":
                _store_texture(asset, stored)
            elif asset.get("Type") == "Bitmap":
                asset["Path"] = bitmap_files.get(asset_file_path(asset), asset.get("Path"))
        ctx = _context(session, {"Collection": item.collection, "Assets": item.assets, "Materials": item.materials})
        out.append({"materials": [_material(ctx, cfg, item.collection) for cfg in item.materials],
                    "sounds": [_sound(asset, ctx.warn) for asset in item.sounds], "bitmaps": names,
                    "warnings": warnings + ctx.warnings})

    new = [m for m in bpy.data.materials if m not in before and m.library is None and m.tm_asset_properties.is_asset]
    for mat in new:
        mat.asset_mark()
        _set_preview(mat)
    if new:
        for scene in bpy.data.scenes:
            scene.tm_is_asset_library = True        # a new library is only declared by its marker file so far
        sync_all_catalogs(blend_dir())
        bpy.ops.wm.save_mainfile()
    return out


def _store_texture(asset: dict, stored: dict[str, str]) -> None:
    """copies the texture file next to the library .blend and points the asset at the copy. Game textures and files
    another asset library has an Image asset for stay where they are"""
    from ..utils.AssetLibraryFunctions import import_image_file, resolve_image_file
    path = asset_file_path(asset)
    if not os.path.isfile(path) or A.pak_game_path(path):
        return
    if path not in stored:
        if A._link_from_owning_library(Path(path), asset_key(asset)) is not None:
            stored[path] = path
        else:
            stored[path] = str(resolve_image_file(import_image_file(path, copy=True)[0]))
    asset["Path"] = stored[path]


def _material(ctx, mat_cfg: dict, collection: str) -> str:
    from .steps.materials import _create_material, find_existing
    name = mat_cfg.get("Name", "")
    identity = identity_from_config(mat_cfg, ctx.config.assets, collection)
    key = (identity, False)
    mat = ctx.session.material_cache.get(key) or find_existing(ctx, identity, name)
    if mat is None or mat.library is not None:      # linked: only looked at, the library gets its own
        mat = _create_material(ctx, name, mat_cfg, collection, False)
    ctx.session.material_cache[key] = mat
    return mat.name


def _bitmap(bitmap: dict, warn) -> str:
    """Bitmap + Image asset of a Texture.Gbx in the open file, and the new Texture.Gbx items reference"""
    from ..utils.AssetLibraryFunctions import DEFAULT_REL_BITMAP_DIR, GBX_EXT, blend_dir, import_image_file
    from ..utils.AssetLibraryFunctions import resolve_image_file, sync_preview
    from ..utils.AssetLibraryImporter import AssetConvert
    from ..utils.InternalGameAssets import _apply_bitmap_config
    stem = Path(bitmap["File"]).name.split(".")[0]
    if not os.path.isfile(bitmap["Image"]):
        warn(f"image of {stem}.Texture.Gbx not found: {bitmap['Image']}")
        return ""
    found = _find_restored(bitmap["Source"], local_only=True)
    if found is not None:
        return found.name
    copy = resolve_image_file(import_image_file(bitmap["Image"], copy=True)[0])
    image_asset = A._create_local_image_asset(copy, warn)
    if image_asset is None:
        return ""
    mat = bpy.data.materials.new(f"BMP_{stem}")
    props = mat.tm_asset_properties
    props.is_asset = True
    props.asset_type = "BITMAP"
    props.image_asset = image_asset
    props.restored_from = bitmap["Source"]
    _apply_bitmap_config(props.bitmap, bitmap["Config"])
    safe, number = re.sub(r"[^\w.\-]", "_", mat.name), 1
    props.relative_path = f"{DEFAULT_REL_BITMAP_DIR}/{safe}{GBX_EXT['BITMAP']}"
    while (blend_dir() / props.relative_path).exists():         # a file no asset of this .blend is known for
        number += 1
        props.relative_path = f"{DEFAULT_REL_BITMAP_DIR}/{safe}_{number}{GBX_EXT['BITMAP']}"
    sync_preview(mat)
    job = AssetConvert(mat, blend_dir())
    job.run()
    if not job.exported_path:
        warn(f"{stem}.Texture.Gbx could not be written: {job.message}")
        bpy.data.materials.remove(mat)
        return ""
    props.exported_path = job.exported_path
    return mat.name


def _sound(asset: dict, warn) -> str:
    """the .Sound.Gbx with its audio files is copied into the library and used as it is"""
    from ..utils.AssetLibraryFunctions import blend_dir, sha256_file
    from ..utils.SoundAssets import DEFAULT_REL_GAME_SOUND_DIR, import_game_sound
    path = Path(asset_file_path(asset))
    if not path.is_file():
        warn(f"sound file missing: {path}")
        return ""
    copy = blend_dir() / DEFAULT_REL_GAME_SOUND_DIR / path.relative_to(path.parent.parent.parent)
    if copy.is_file() and sha256_file(copy) != sha256_file(path):
        warn(f"{path.name}: the library has another sound with this file name, not added")
        return ""
    rel, missing = import_game_sound(path)
    if missing:
        warn(f"{path.name}: files of the sound not found: {', '.join(missing)}")
    found = next((m for m in A._sound_assets() if m.library is None and m.tm_asset_properties.sound.game_sound == rel), None)
    if found is None:
        found = A._new_sound_asset(asset.get("Id") or path.name.split(".")[0], rel)
        found.tm_asset_properties.exported_path = ""        # that is an absolute path
    return found.name


def _set_preview(mat) -> None:
    """thumbnail from the texture: rendered previews are not finished before a background Blender ends"""
    from ..utils.AssetLibraryFunctions import asset_image
    from ..utils.InternalGameAssets import TYPE_COLOR, _set_type_preview
    props = mat.tm_asset_properties
    if props.asset_type not in TYPE_COLOR:
        return
    source = {"CUSTOMMATERIAL": props.custom_material, "TEXTURESET": props.texture_set}.get(props.asset_type)
    image_asset = source.color_image if source is not None else mat
    image = asset_image(image_asset.tm_asset_properties) if image_asset is not None else None
    _set_type_preview(mat, image, props.asset_type)
