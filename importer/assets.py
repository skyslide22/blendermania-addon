"""AssetConfig -> Image asset material (what a custom material's texture slot points at).

Lookup order, first hit wins:
1. Image assets already in this file (local or linked) that resolve to the same file / game path
2. GameTexture, or a file inside a game pak extract (items imported from the pak): the internal game asset library
   asset with that game path (its copy lies below Items, a pak file can't be referenced by an item)
3. ImgFile: the asset library .blend that owns the file (the folders above it up to Items/, Blendermania
   libraries keep their images below their .blend), its Image assets are linked
4. ImgFile: a new local Image asset referencing the file in place (needs a saved .blend, like any image asset)
"""
from __future__ import annotations

import os
from pathlib import Path

import bpy

from .material_identity import asset_file_path, asset_key


def locate_missing_files(assets: dict, source: Path, located: dict[Path, str]) -> list[str]:
    """An item names its own textures by their path below the game's Items folder. An item that is somewhere else
    (unzipped download, extracted from a map) has them there: point the assets without a file at the one below the
    folders above the item, or next to it. Returns the names of the files found.
    located (kept for the import session): file -> path used for it, the copy an earlier import made in the image store
    of this .blend or of a linked library if there is one. One path per file, else equal materials would not be
    recognized as equal."""
    found = []
    for asset in assets.values():
        if asset.get("Type", "ImgFile") not in ("ImgFile", "Bitmap") or not asset.get("Path"):
            continue
        file = Path(asset_file_path(asset))
        if file.is_file():
            # not used here, but a library linked in this file (or this file) has a copy: use that one
            if asset.get("Type", "ImgFile") == "ImgFile" and not pak_game_path(str(file)):
                if file not in located:
                    located[file] = "" if find_loaded(asset_key(asset)) is not None else _stored_copy(file)
                asset["Path"] = located[file] or asset["Path"]
            elif located.get(file):         # Bitmap: the asset library_restore made or found for it
                asset["Path"] = located[file]
            continue
        parts = [p for p in asset["Path"].replace("\\", "/").split("/") if p]
        items = next((i for i, p in enumerate(parts) if p.lower() == "items"), -1)
        below_items = Path(*parts[items + 1:]) if items >= 0 and parts[items + 1:] else Path(parts[-1])
        candidates = [folder / below_items for folder in source.parents] + [source.parent / parts[-1]]
        path = next((c for c in candidates if c.is_file()), None)
        if path is not None:
            if path not in located:
                located[path] = _stored_copy(path) or str(path)
            asset["Path"] = located[path]
            found.append(path.name)
    return found


def _stored_copy(path: Path) -> str:
    """the same file in the image store of this .blend or of a library that is linked here, "" if there is none"""
    from ..utils.AssetLibraryFunctions import is_reference_record, resolve_image_file, sha256_file
    records = [i for i in bpy.data.images if i.tm_image_asset.is_managed and not is_reference_record(i)
               and (i.library is not None or bpy.data.filepath)]
    if not records:
        return ""
    sha = sha256_file(path)
    for record in sorted((i for i in records if i.tm_image_asset.sha256 == sha), key=lambda i: i.library is not None):
        copy = resolve_image_file(record)
        if copy.is_file():
            return str(copy)
    return ""


def _image_assets():
    for mat in bpy.data.materials:
        props = getattr(mat, "tm_asset_properties", None)
        if props is not None and props.is_asset and props.asset_type == "IMAGE":
            yield mat


def image_asset_key(mat) -> str:
    """same key as material_identity.asset_key for the asset the exporter would write for this Image asset"""
    from ..utils.ItemConfigBuilder import image_game_path
    try:
        game_path = image_game_path(mat)
    except Exception:
        game_path = ""
    if game_path:
        return asset_key({"Type": "GameTexture", "Path": game_path})
    img = mat.tm_asset_properties.image
    if img is None:
        return ""
    try:
        from ..utils.AssetLibraryFunctions import resolve_image_file
        return asset_key({"Type": "ImgFile", "Path": str(resolve_image_file(img))})
    except Exception:
        return ""


def _file_key(mat) -> str:
    """file key even for game images (a game image asset also has a file, e.g. inside the internal library)"""
    img = mat.tm_asset_properties.image
    if img is None:
        return ""
    try:
        from ..utils.AssetLibraryFunctions import resolve_image_file
        return asset_key({"Type": "ImgFile", "Path": str(resolve_image_file(img))})
    except Exception:
        return ""


def find_loaded(key: str):
    for mat in _image_assets():
        if image_asset_key(mat) == key or (key.startswith("file:") and _file_key(mat) == key):
            return mat
    return None


def resolve_image_asset(asset: dict, warn) -> bpy.types.Material | None:
    key = asset_key(asset)
    found = find_loaded(key)
    if found is not None:
        return found

    asset_type = asset.get("Type", "ImgFile")
    if asset_type == "GameTexture":
        return _link_default_image_asset(asset.get("Path", ""), key)
    if asset_type != "ImgFile":
        warn(f"{asset_type} assets are not imported yet ({asset.get('Path')})")
        return None

    path = asset_file_path(asset)
    game_path = pak_game_path(path)
    if game_path:
        found = _internal_image_by_game_path(game_path)
        if found is not None:
            return found
        warn(f"{Path(path).name} is a file of the game pak: install the Internal Game Assets to use its copy below "
             "Items (referenced from the pak extract for now, items can't use that in game)")
    if not path or not os.path.isfile(path):
        warn(f"texture file not found: {asset.get('Path')}")
        return None
    found = _link_from_owning_library(Path(path), key)
    if found is not None:
        return found
    if bpy.data.filepath:
        return _create_local_image_asset(Path(path), warn)
    fallback = _default_image_with_file_name(Path(path).name)
    if fallback is not None:
        warn(f"{Path(path).name}: linked the internal game asset {fallback.name} with the same file name (save the .blend "
             "before importing to reference the item's own file instead)")
        return fallback
    warn(f"save the .blend first to reconnect image files ({Path(path).name} left empty)")
    return None


# -----------------------------
# internal game asset library
# -----------------------------
def pak_game_path(path: str) -> str:
    """game path ("Stadium/Media/Texture/Image/X.dds") of a file inside a pak extract (below a GameData folder or the
    Pak Extract setting), "" for any other file"""
    if not path:
        return ""
    norm = os.path.normpath(os.path.abspath(path)).replace("\\", "/")
    roots = []
    try:
        pak = bpy.context.scene.tm_props.ST_pakExtractPath
        if pak:
            root = os.path.normpath(os.path.abspath(bpy.path.abspath(pak))).replace("\\", "/")
            roots += [root + "/GameData", root]
    except AttributeError:
        pass
    for root in roots:
        if norm.lower().startswith(root.lower() + "/"):
            return norm[len(root) + 1:]
    marker = norm.lower().rfind("/gamedata/")
    return norm[marker + len("/gamedata/"):] if marker >= 0 else ""


def _internal_by_game_path(game_path: str, prefix: str, match):
    """links the internal library asset (prefix IMG_/BMP_) whose game path is game_path; match(mat, game_path)"""
    from ..ui.widgets.asset_picker import _internal_library_materials
    blend, available = _internal_library_materials()
    if blend is None:
        return None
    base = os.path.basename(game_path)
    stem = base.split(".")[0].lower()
    candidates = [n for n in available if n.lower().startswith(prefix) and n.lower().endswith(stem)]
    before = set(bpy.data.materials)
    _link_materials(blend, candidates)
    found = next((m for m in bpy.data.materials if m.library is not None and match(m, game_path)), None)
    _drop_unused_links(before, keep=found)
    return found


def _internal_image_by_game_path(game_path: str):
    from ..utils.ItemConfigBuilder import image_game_path

    def match(mat, gp):
        props = getattr(mat, "tm_asset_properties", None)
        return (props is not None and props.asset_type == "IMAGE"
                and image_game_path(mat).replace("\\", "/").lower() == gp.lower())
    return _internal_by_game_path(game_path, "img_", match)


def _internal_bitmap_by_game_path(game_path: str):
    """the library's bitmaps write their Texture.Gbx under the game path (relative_path)"""
    def match(mat, gp):
        props = getattr(mat, "tm_asset_properties", None)
        return (props is not None and props.asset_type == "BITMAP"
                and props.relative_path.replace("\\", "/").lower() == gp.lower())
    return _internal_by_game_path(game_path, "bmp_", match)


def _link_default_image_asset(game_path: str, key: str):
    """links the internal library's Image asset(s) named like the file (IMG_<stem>, IMG_<env>_<stem>)"""
    from ..ui.widgets.asset_picker import _internal_library_materials
    blend, available = _internal_library_materials()
    if blend is None:
        return None
    stem = os.path.basename(game_path.replace("\\", "/")).split(".")[0].lower()
    candidates = [n for n in available if n.lower().startswith("img_") and n.lower().endswith(stem)]
    _link_materials(blend, candidates)
    return find_loaded(key)


# -----------------------------
# own asset libraries (_BlenderAssets/<lib>/<lib>.blend with Texture/... below)
# -----------------------------
def _library_blends_above(path: Path) -> list[Path]:
    from ..utils.AssetLibraries import MARKER_FILE, _read_marker
    out = []
    for folder in path.parents:
        if folder.name.lower() == "items" or folder.parent == folder:
            break
        listed = [folder / b for b in _read_marker(folder).get("blends", [])] if (folder / MARKER_FILE).is_file() else []
        blends = listed or sorted(folder.glob("*.blend"))
        out.extend(b for b in blends if b.is_file())
        if out:
            break
    return out


def _link_materials(blend: Path, names: list[str]) -> None:
    wanted = [n for n in names if not any(m.name == n and m.library and
                                           os.path.normcase(bpy.path.abspath(m.library.filepath)) == os.path.normcase(str(blend))
                                           for m in bpy.data.materials)]
    if not wanted:
        return
    with bpy.data.libraries.load(str(blend), link=True) as (src, dst):
        dst.materials = [n for n in wanted if n in src.materials]


def _link_from_owning_library(path: Path, key: str):
    stem = path.name.split(".")[0].lower()
    for blend in _library_blends_above(path):
        if os.path.normcase(str(blend)) == os.path.normcase(bpy.data.filepath or ""):
            continue   # this file: its assets are already loaded
        try:
            with bpy.data.libraries.load(str(blend), link=True) as (src, _dst):
                names = list(src.materials)
        except OSError:
            continue
        before = set(bpy.data.materials)
        # Image assets are usually named after their image; link those first, everything else only if needed
        likely = [n for n in names if stem in n.lower()]
        _link_materials(blend, likely)
        found = find_loaded(key)
        if found is None:
            rest = [n for n in names if n not in likely]
            _link_materials(blend, rest)
            found = find_loaded(key)
        _drop_unused_links(before, keep=found)
        if found is not None:
            return found
    return None


def _drop_unused_links(before: set, keep) -> None:
    """materials linked here only to look at them are removed again (the kept one stays)"""
    for mat in [m for m in bpy.data.materials if m not in before]:
        if mat is not keep and mat.library is not None and not mat.users:
            bpy.data.materials.remove(mat)


# -----------------------------
# new local image asset
# -----------------------------
def _default_image_with_file_name(file_name: str):
    """internal game asset library Image asset whose image file has the same name (IMG_<stem>, IMG_<env>_<stem>)"""
    from ..ui.widgets.asset_picker import _internal_library_materials
    blend, available = _internal_library_materials()
    if blend is None:
        return None
    stem = file_name.split(".")[0].lower()
    candidates = [n for n in available if n.lower().startswith("img_") and n.lower().endswith(stem)]
    before = set(bpy.data.materials)
    _link_materials(blend, candidates)
    found = next((m for m in _image_assets() if os.path.basename(_file_key(m)).lower() == file_name.lower()), None)
    _drop_unused_links(before, keep=found)
    return found


def _norm(path) -> str:
    return os.path.normcase(os.path.realpath(path))


def _create_local_image_asset(path: Path, warn):
    from ..utils.AssetLibraryFunctions import import_image_file, sync_preview
    if not bpy.data.filepath:
        warn(f"save the .blend first to reconnect image files ({path.name} left empty)")
        return None
    from ..utils.Folders import cache_dir
    cache = cache_dir()         # files extracted from a map: may be deleted any time, copied next to the .blend
    in_cache = cache is not None and _norm(path).startswith(_norm(cache) + os.sep)
    try:
        record, created = import_image_file(str(path), copy=in_cache)
    except Exception as e:
        warn(f"image {path.name} could not be added: {e}")
        return None
    if not created:             # same content under another path (copied into the image store before)
        found = next((m for m in _image_assets() if m.library is None and m.tm_asset_properties.image == record), None)
        if found is not None:
            return found
    mat = bpy.data.materials.new("IMG_" + path.name.split(".")[0])
    props = mat.tm_asset_properties
    props.is_asset = True
    props.asset_type = "IMAGE"
    props.image = record
    try:
        sync_preview(mat)
    except Exception:
        pass
    return mat


# -----------------------------
# bitmaps (Texture.Gbx): tree propagation bitmaps, particle fx bitmaps
# -----------------------------
def _bitmap_assets():
    for mat in bpy.data.materials:
        props = getattr(mat, "tm_asset_properties", None)
        if props is not None and props.is_asset and props.asset_type == "BITMAP":
            yield mat


def bitmap_asset_key(mat) -> str:
    """file the exporter writes for this Bitmap asset (ItemConfigBuilder._asset_ref)"""
    from ..utils.AssetLibraryFunctions import blend_dir, gbx_rel_path
    try:
        return asset_key({"Type": "Bitmap", "Path": str(blend_dir(mat) / gbx_rel_path(mat))})
    except Exception:
        exported = mat.tm_asset_properties.exported_path
        return asset_key({"Type": "Bitmap", "Path": exported}) if exported else ""


def find_loaded_bitmap(key: str):
    return next((m for m in _bitmap_assets() if bitmap_asset_key(m) == key), None)


def resolve_bitmap_asset(asset: dict, warn) -> bpy.types.Material | None:
    """Bitmap asset material for a Bitmap AssetConfig: loaded ones, else the asset library .blend above the file
    (internal game assets and own libraries keep their Texture.Gbx below their .blend). Nothing is created here: that
    needs a place for the new Texture.Gbx, see library_restore (runs before the import, its assets are loaded ones)."""
    key = asset_key(asset)
    found = find_loaded_bitmap(key)
    if found is not None:
        return found
    path = asset_file_path(asset)
    if not path:
        warn(f"bitmap without path ({asset.get('Id')})")
        return None
    game_path = pak_game_path(path)
    if game_path:
        found = _internal_bitmap_by_game_path(game_path)
        if found is not None:
            return found
    found = _link_bitmap_from_owning_library(Path(path), key)
    if found is not None:
        return found
    fallback = _default_bitmap_with_file_name(Path(path).name)
    if fallback is not None:
        warn(f"no Bitmap asset exports {asset.get('Path')}: linked the internal game asset {fallback.name} with the same "
             "file name instead (exports to the internal library's file)")
        return fallback
    warn(f"no Bitmap asset found for {asset.get('Path')} (open/import the asset library that exports it)")
    return None


def _link_bitmap_from_owning_library(path: Path, key: str):
    stem = path.name.split(".")[0].lower()
    for blend in _library_blends_above(path):
        if os.path.normcase(str(blend)) == os.path.normcase(bpy.data.filepath or ""):
            continue
        try:
            with bpy.data.libraries.load(str(blend), link=True) as (src, _dst):
                names = list(src.materials)
        except OSError:
            continue
        before = set(bpy.data.materials)
        likely = [n for n in names if stem in n.lower()]
        _link_materials(blend, likely)
        found = find_loaded_bitmap(key)
        if found is None:
            _link_materials(blend, [n for n in names if n not in likely])
            found = find_loaded_bitmap(key)
        _drop_unused_links(before, keep=found)
        if found is not None:
            return found
    return None


# -----------------------------
# sounds (.Sound.Gbx): particle fx sound emitters
# -----------------------------
def _sound_assets():
    for mat in bpy.data.materials:
        props = getattr(mat, "tm_asset_properties", None)
        if props is not None and props.is_asset and props.asset_type == "SOUND":
            yield mat


def sound_asset_key(mat) -> str:
    """file the exporter references for this Sound asset (ItemConfigBuilder._asset_ref)"""
    from ..utils.AssetLibraryFunctions import blend_dir, gbx_rel_path
    try:
        return asset_key({"Type": "Sound", "Path": str(blend_dir(mat) / gbx_rel_path(mat))})
    except Exception:
        s = mat.tm_asset_properties.sound
        path = s.game_sound if s.game_sound and os.path.isabs(s.game_sound) else mat.tm_asset_properties.exported_path
        return asset_key({"Type": "Sound", "Path": path}) if path else ""


def find_loaded_sound(key: str):
    return next((m for m in _sound_assets() if sound_asset_key(m) == key), None)


def resolve_sound_asset(asset: dict, warn) -> bpy.types.Material | None:
    """Sound asset material for a Sound AssetConfig: a loaded one, else one of the asset library .blend above the
    file, else a new Sound asset in this file that uses the .Sound.Gbx as it is (unlike a Texture.Gbx, a .Sound.Gbx
    is complete: its settings are in the file)."""
    key = asset_key(asset)
    found = find_loaded_sound(key)
    if found is not None:
        return found
    path = asset_file_path(asset)
    if not path:
        warn(f"sound without path ({asset.get('Id')})")
        return None
    for blend in _library_blends_above(Path(path)):
        if os.path.normcase(str(blend)) == os.path.normcase(bpy.data.filepath or ""):
            continue
        try:
            with bpy.data.libraries.load(str(blend), link=True) as (src, _dst):
                names = list(src.materials)
        except OSError:
            continue
        before = set(bpy.data.materials)
        _link_materials(blend, names)
        found = find_loaded_sound(key)
        _drop_unused_links(before, keep=found)
        if found is not None:
            return found
    if not os.path.isfile(path):
        warn(f"sound file missing: {path}")
        return None
    return _new_sound_asset(asset.get("Id") or Path(path).name.split(".")[0], path)


def _new_sound_asset(asset_id: str, path: str) -> bpy.types.Material:
    """local Sound asset that uses an existing .Sound.Gbx as it is (absolute path, no library needed)"""
    from ..utils.AssetLibraryFunctions import sync_preview
    name = asset_id if asset_id.upper().startswith("SND_") else f"SND_{asset_id}"
    mat = bpy.data.materials.new(name)
    props = mat.tm_asset_properties
    props.is_asset = True
    props.asset_type = "SOUND"
    props.sound.game_sound = path
    props.exported_path = path
    sync_preview(mat)
    return mat


def _default_bitmap_with_file_name(file_name: str):
    """internal game asset library bitmap whose Texture.Gbx has the same file name (BMP_<stem>, BMP_<env>_<stem>)"""
    from ..ui.widgets.asset_picker import _internal_library_materials
    blend, available = _internal_library_materials()
    if blend is None:
        return None
    stem = file_name.split(".")[0].lower()
    candidates = [n for n in available if n.lower().startswith("bmp_") and n.lower().endswith(stem)]
    before = set(bpy.data.materials)
    _link_materials(blend, candidates)
    found = next((m for m in _bitmap_assets()
                  if os.path.basename(bitmap_asset_key(m)).lower() == file_name.lower()), None)
    _drop_unused_links(before, keep=found)
    return found
