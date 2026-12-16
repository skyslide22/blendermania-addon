"""What makes two materials "the same" for the game: the identity both sides of the round trip agree on.

Config side:   a MaterialConfig dict as written by the Gbx converter (ids only when they differ from the library)
Blender side:  the MaterialConfig the V2 export would write for the material (ItemConfigBuilder), so whatever
               the exporter considers equal is equal here too.

Both are normalized: effective physics/gameplay ids (library defaults filled in), lower-case links, sRGB hex colors,
texture references as resolved files / game paths. Names are NOT part of the identity.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import bpy

_TEXTURE_FIELDS = ("ColorImage", "NormalImage", "RoughnessImage", "SelfIllumImage", "EnergyImage",
                   "DiffuseBitmap", "NormalBitmap", "RoughnessBitmap")


@dataclass(frozen=True)
class MaterialIdentity:
    kind: str                       # Link | Custom | TextureSet
    link: str
    color: str | None
    physics: str
    gameplay: str
    model: str
    textures: tuple                 # ((field, file-or-game-path), ...)


def _library_entry(link: str, collection: str) -> dict:
    from ..utils.materialLib import get_materiallibrary_materials
    lib = get_materiallibrary_materials() or {}
    entry = lib.get(collection or "Stadium", {}).get(link)
    if entry is None:
        entry = next((env.get(link) for env in lib.values() if link in env), None)
    return entry or {}


def _norm_color(value) -> str | None:
    if not value:
        return None
    text = str(value).strip().lstrip("#").lower()
    return text[:6] if len(text) >= 6 else None


def _norm_path(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def asset_file_path(asset: dict) -> str:
    """absolute file of an ImgFile/Bitmap asset; converter paths may be relative to the Trackmania user folder"""
    path = (asset.get("Path") or "").replace("/", os.sep).replace("\\", os.sep)
    if path and not os.path.isabs(path):
        from ..utils.Functions import get_game_doc_path_or_empty
        root = get_game_doc_path_or_empty()
        if root:
            path = os.path.join(root, path)
    return os.path.realpath(path) if path else ""


def asset_key(asset: dict | None) -> str:
    if not asset:
        return ""
    if asset.get("Type") == "GameTexture":
        return "game:" + (asset.get("Path") or "").replace("/", "\\").strip().lower()
    return "file:" + _norm_path(asset_file_path(asset))


def identity_from_config(mat_cfg: dict, assets: dict, collection: str) -> MaterialIdentity:
    kind = mat_cfg.get("Type") or "Link"
    link = mat_cfg.get("Link") or ""
    entry = _library_entry(link, collection) if kind == "Link" else {}
    physics = mat_cfg.get("PhysicsId") or entry.get("PhysicsId") or ""
    gameplay = mat_cfg.get("GameplayId") or entry.get("GameplayId") or "None"
    textures = tuple(sorted((f, asset_key(assets.get(mat_cfg[f]))) for f in _TEXTURE_FIELDS
                            if mat_cfg.get(f) and not (kind == "Custom" and f == "RoughnessImage")))  # custom: not exported
    model = str(mat_cfg.get("Model") or "") if kind != "Link" else ""
    if kind == "TextureSet":   # converter: explicit kind, else bark with physics, leaves without
        veget = mat_cfg.get("VegetMaterialKind")
        model = f"veget{veget if veget is not None else (0 if mat_cfg.get('PhysicsId') else 1)}"
    return MaterialIdentity(kind, link.lower(), _norm_color(mat_cfg.get("Color")), str(physics), str(gameplay),
                            model, textures)


class _SlotProxy:
    def __init__(self, mat): self.material = mat


class _ObjectProxy:
    """what ItemConfigBuilder._get_material_configs reads from an object"""
    type = "MESH"

    def __init__(self, mat): self.material_slots = [_SlotProxy(mat)]


def identity_from_blender(mat: bpy.types.Material, collection: str) -> MaterialIdentity | None:
    from ..utils import ItemConfigBuilder as icb
    dropped, warnings = list(icb.DROPPED_ASSETS), list(icb.CONFIG_WARNINGS)
    try:
        assets = {}
        configs = icb._get_material_configs([_ObjectProxy(mat)], assets)
    except Exception:
        return None
    finally:   # the export keeps its own report lists, don't leave entries from this probe behind
        icb.DROPPED_ASSETS[:] = dropped
        icb.CONFIG_WARNINGS[:] = warnings
    if not configs:
        return None
    cfg = configs[0]
    data = {
        "Type": getattr(cfg.Type, "value", cfg.Type),
        "Link": cfg.Link,
        "Color": getattr(cfg.Color, "Hex", cfg.Color),
        "PhysicsId": getattr(cfg.PhysicsId, "value", cfg.PhysicsId),
        "GameplayId": getattr(cfg.GameplayId, "value", cfg.GameplayId),
        "Model": cfg.Model,
        "VegetMaterialKind": getattr(cfg, "VegetMaterialKind", None),
    }
    asset_dicts = {}
    for f in _TEXTURE_FIELDS:
        ref = getattr(cfg, f, None)
        if ref:
            data[f] = ref
            a = assets.get(ref)
            if a is not None:
                asset_dicts[ref] = {"Path": a.Path, "Type": getattr(a.Type, "value", a.Type)}
    return identity_from_config(data, asset_dicts, mat.libraryEnvironment or collection)
