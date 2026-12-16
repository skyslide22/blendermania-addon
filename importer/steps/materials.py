"""MaterialConfig (+ Assets) -> Blender materials, replacing the glTF placeholder materials.

Per config material, first hit wins:
1. same material already created in this import session (multi/map import)
2. reconnect: a material of this file (local or linked) the exporter would write identically
   (material_identity: link, color, effective ids, model, texture files; names don't matter)
3. create one:
   collision-only  (used only by invisible meshes: the converter guesses its link from the surface id)
                   -> neutral see-through material with the link props, no library shader
   Link            -> library shader copy (TM2020 Material Assets Library, like the V2 material panel),
                      addon shader if the library isn't installed / the option is off
   Custom          -> local custom material, texture slots reconnected to Image assets (importer.assets)
   other           -> link material, reported
"""
from __future__ import annotations

import bpy

from ...utils.Constants import GAMETYPE_TRACKMANIA2020
from ...utils.ItemsExportV2Models import MeshFlags
from ..config import base_name, parse_color, parse_mesh_flags, srgb_to_linear
from ..material_identity import MaterialIdentity, identity_from_blender, identity_from_config

SECTIONS = ("Materials", "Assets")

_TEXTURE_FIELDS = {
    "ColorImage": "color_image",
    "NormalImage": "normal_image",
    "SelfIllumImage": "selfillum_image",
    "EnergyImage": "energy_image",
}

COLLISION_COLOR = (0.35, 0.55, 0.9, 0.25)


def apply(ctx) -> None:
    collection = ctx.config.get("Collection", "") or "Stadium"
    collision_only = _collision_only_materials(ctx)
    reconnected = []

    for name, mat_cfg in ctx.config.materials.items():
        identity = identity_from_config(mat_cfg, ctx.config.assets, collection)
        is_collision = name in collision_only
        key = (identity, is_collision)

        mat = ctx.session.material_cache.get(key)
        if mat is not None and mat.name not in bpy.data.materials:
            mat = None
        if mat is None and ctx.options.reuse_materials and not is_collision:
            mat = find_existing(ctx, identity, name)
            if mat is not None:
                reconnected.append(mat.name)
        if mat is None:
            mat = _create_material(ctx, name, mat_cfg, collection, is_collision)
        ctx.session.material_cache[key] = mat
        ctx.materials[name] = mat

    _replace_placeholders(ctx)
    if reconnected:
        ctx.info(f"reconnected to existing materials: {', '.join(sorted(set(reconnected)))}")


def _collision_only_materials(ctx) -> set[str]:
    """config material names whose glTF placeholders are only used by invisible meshes"""
    visible, invisible = set(), set()
    for obj in ctx.objects:
        mesh_cfg = ctx.config.meshes.get(base_name(obj.name))
        hidden = mesh_cfg is not None and bool(parse_mesh_flags(mesh_cfg.get("MeshFlags")) & MeshFlags.Invisible)
        for slot in getattr(obj, "material_slots", ()):
            if slot.material is not None:
                (invisible if hidden else visible).add(base_name(slot.material.name))
    return invisible - visible


# -----------------------------
# reconnect
# -----------------------------
def _colors_close(a: str | None, b: str | None) -> bool:
    if a is None or b is None:
        return a == b
    try:
        return all(abs(int(a[i:i + 2], 16) - int(b[i:i + 2], 16)) <= 2 for i in (0, 2, 4))
    except ValueError:
        return a == b


def _same(a: MaterialIdentity, b: MaterialIdentity) -> bool:
    return (a.kind == b.kind and a.link == b.link and a.physics == b.physics and a.gameplay == b.gameplay
            and a.model == b.model and a.textures == b.textures and _colors_close(a.color, b.color))


def _existing_identities(ctx) -> list:
    """(material, identity) of the materials that were in the file before this session (computed once)"""
    cache = ctx.session.existing_materials
    if cache is None:
        collection = ctx.config.get("Collection", "") or "Stadium"
        placeholders = set(ctx.placeholder_materials.values())
        cache = []
        for mat in bpy.data.materials:
            if mat in placeholders or mat.is_grease_pencil or "tm_library_template" in mat:
                continue   # library_batch templates are removed when the batch ends
            props = getattr(mat, "tm_asset_properties", None)
            if props is not None and props.is_asset and props.asset_type in ("IMAGE", "BITMAP"):
                continue   # texture assets, not surface materials
            if not mat.link and not (props is not None and props.is_asset):
                continue   # not a Blendermania material
            identity = identity_from_blender(mat, collection)
            if identity is not None:
                cache.append((mat, identity))
        ctx.session.existing_materials = cache
    return cache


def find_existing(ctx, identity: MaterialIdentity, name: str):
    matches = [mat for mat, other in _existing_identities(ctx) if _same(identity, other)]
    if not matches:
        return None
    # same name first, then local over linked, then whatever is used most
    return min(matches, key=lambda m: (base_name(m.name) != name, m.library is not None, -m.users))


# -----------------------------
# placeholders
# -----------------------------
def _replace_placeholders(ctx) -> None:
    for obj in ctx.objects:
        for slot in getattr(obj, "material_slots", ()):
            if slot.material is None:
                continue
            target = ctx.materials.get(base_name(slot.material.name))
            if target is not None and slot.material != target:
                slot.material = target
    for name, placeholder in ctx.placeholder_materials.items():
        if placeholder.users == 0 and placeholder not in ctx.materials.values():
            bpy.data.materials.remove(placeholder)
        elif name not in ctx.config.materials:
            ctx.warn(f"material '{name}' is not in the config, kept the glTF material")
    # the placeholders held the config names while the materials were created: give them back
    for name, mat in ctx.materials.items():
        if mat.library is None and mat.name != name and base_name(mat.name) == name and name not in bpy.data.materials:
            mat.name = name


# -----------------------------
# create
# -----------------------------
def _create_material(ctx, name: str, mat_cfg: dict, collection: str, is_collision: bool) -> bpy.types.Material:
    mat_type = mat_cfg.get("Type") or "Link"
    if mat_type == "Custom":
        return _create_custom_material(ctx, name, mat_cfg)
    if mat_type == "TextureSet":
        return _create_texture_set_material(ctx, name, mat_cfg)
    if mat_type != "Link":
        ctx.warn(f"material '{name}': {mat_type} materials are not imported yet, created as a link material")
    if is_collision:
        return _create_collision_material(ctx, name, mat_cfg, collection)
    return _create_link_material(ctx, name, mat_cfg, collection)


def _set_link_props(mat, mat_cfg: dict, collection: str) -> None:
    mat.gameType = GAMETYPE_TRACKMANIA2020
    mat.isLibraryMaterial = True
    mat.libraryEnvironment = collection
    try:
        mat.environment = collection
    except TypeError:
        pass
    mat.link = mat_cfg.get("Link", "") or ""
    if mat_cfg.get("PhysicsId"):
        mat.usePhysicsId = True
        mat.physicsId = str(mat_cfg["PhysicsId"])
    if mat_cfg.get("GameplayId") and mat_cfg["GameplayId"] != "None":
        mat.useGameplayId = True
        mat.gameplayId = str(mat_cfg["GameplayId"])
    if mat_cfg.get("BaseTexture"):
        mat.baseTexture = mat_cfg["BaseTexture"]


def _create_collision_material(ctx, name: str, mat_cfg: dict, collection: str) -> bpy.types.Material:
    """invisible collision geometry: only the surface ids matter in game, the link is a guess of the converter"""
    mat = bpy.data.materials.new(name)
    _set_link_props(mat, mat_cfg, collection)
    mat.diffuse_color = COLLISION_COLOR
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = (*COLLISION_COLOR[:3], 1.0)
        bsdf.inputs["Alpha"].default_value = COLLISION_COLOR[3]
    try:
        mat.surface_render_method = "BLENDED"
    except (AttributeError, TypeError):
        pass
    return mat


def _create_link_material(ctx, name: str, mat_cfg: dict, collection: str) -> bpy.types.Material:
    from ...utils.MaterialAssetsLibrary import (
        find_library_material, new_material_from_library, is_library_shader_material, apply_library_material_color,
    )
    from ...utils.Materials import create_material_shader

    link = mat_cfg.get("Link", "") or ""
    mat = None
    if ctx.options.use_library_shaders and link:
        library_material = find_library_material(link, collection)
        if library_material:
            mat = new_material_from_library(library_material, name)
    if mat is None:
        mat = bpy.data.materials.new(name)
    _set_link_props(mat, mat_cfg, collection)

    srgb = parse_color(mat_cfg.get("Color"))
    linear = tuple(srgb_to_linear(c) for c in srgb) if srgb else None
    mat.useColor = linear is not None
    if linear is not None:
        mat.surfaceColor = linear

    if is_library_shader_material(mat):
        apply_library_material_color(mat, (*linear, 1.0) if linear else (1, 1, 1, 1), mat.useColor)
    else:
        try:
            create_material_shader(mat)
        except Exception as e:  # missing textures etc.: the material is still valid for export
            ctx.warn(f"material '{name}': shader not created ({e})")
        if linear is not None:
            mat.diffuse_color = (*linear, 1.0)
    return mat


def _create_custom_material(ctx, name: str, mat_cfg: dict) -> bpy.types.Material:
    from ...utils.AssetLibraryFunctions import sync_preview
    from ..assets import resolve_image_asset

    mat = bpy.data.materials.new(name)
    mat.gameType = GAMETYPE_TRACKMANIA2020
    props = mat.tm_asset_properties
    props.is_asset = True
    props.asset_type = "CUSTOMMATERIAL"
    cm = props.custom_material

    def set_enum(prop, value, label):
        if value is None:
            return
        try:
            setattr(cm, prop, value)
        except TypeError:
            ctx.warn(f"material '{name}': unknown {label} '{value}'")

    set_enum("model", mat_cfg.get("Model"), "model")
    set_enum("surface_material", mat_cfg.get("PhysicsId"), "physics id")
    set_enum("gameplay_effect", mat_cfg.get("GameplayId"), "gameplay id")
    if mat_cfg.get("TilingU") or mat_cfg.get("TilingV"):
        cm.use_tiling = True
        set_enum("tiling_u", mat_cfg.get("TilingU") or "Wrap", "tiling")
        set_enum("tiling_v", mat_cfg.get("TilingV") or "Wrap", "tiling")
    if mat_cfg.get("SelfIllumScale") is not None:
        cm.selfillum_scale = float(mat_cfg["SelfIllumScale"])

    for anim_cfg in mat_cfg.get("UvAnims") or []:
        anim = cm.uv_anims.add()
        anim.layer = anim_cfg.get("Layer", anim.layer) or anim.layer
        for prop, key in (("anim_type", "Type"), ("input_val", "InputVal")):
            try:
                setattr(anim, prop, anim_cfg.get(key) or getattr(anim, prop))
            except TypeError:
                ctx.warn(f"material '{name}': unknown uv animation {key} '{anim_cfg.get(key)}'")
        for prop, key in (("period", "Period"), ("speed_u", "SpeedU"), ("speed_v", "SpeedV")):
            if anim_cfg.get(key) is not None:
                setattr(anim, prop, float(anim_cfg[key]))
        for prop, key in (("frame_count", "FrameCount"), ("frames_x", "FramesX"), ("frames_y", "FramesY")):
            if anim_cfg.get(key) is not None:
                setattr(anim, prop, int(anim_cfg[key]))

    for field, prop in _TEXTURE_FIELDS.items():
        asset_id = mat_cfg.get(field)
        if not asset_id:
            continue
        asset = ctx.config.assets.get(asset_id)
        if asset is None:
            ctx.warn(f"material '{name}': asset '{asset_id}' is not in the config, {field} left empty")
            continue
        image_asset = resolve_image_asset(asset, lambda msg: ctx.warn(f"material '{name}': {msg}"))
        if image_asset is None:
            ctx.warn(f"material '{name}': no Image asset for '{asset.get('Path')}', {field} left empty")
            continue
        setattr(cm, prop, image_asset)

    try:
        sync_preview(mat)
    except Exception:
        pass
    return mat


# -----------------------------
# texture sets (tree models)
# -----------------------------
_TEXTURE_SET_IMAGES = {"ColorImage": "color_image", "NormalImage": "normal_image", "RoughnessImage": "roughness_image"}
_TEXTURE_SET_BITMAPS = {"DiffuseBitmap": "color_texture", "NormalBitmap": "normal_texture", "RoughnessBitmap": "roughness_texture"}


def _create_texture_set_material(ctx, name: str, mat_cfg: dict) -> bpy.types.Material:
    """local TEXTURESET asset material (reverse of ItemConfigBuilder._add_texture_set_assets)"""
    from ...utils.AssetLibraryFunctions import sync_preview
    from ..assets import resolve_bitmap_asset, resolve_image_asset

    mat = bpy.data.materials.new(name)
    mat.gameType = GAMETYPE_TRACKMANIA2020
    props = mat.tm_asset_properties
    props.is_asset = True
    props.asset_type = "TEXTURESET"
    ts = props.texture_set
    from ...properties.AssetProperties import VEGET_KIND_FROM_CONFIG
    kind = mat_cfg.get("VegetMaterialKind")
    if kind is None:      # configs from before the kind: bark with physics, leaves without (converter rule)
        kind = 0 if mat_cfg.get("PhysicsId") else 1
    try:
        ts.veget_material_kind = VEGET_KIND_FROM_CONFIG[int(kind)]
    except (KeyError, ValueError, TypeError):
        ctx.warn(f"material '{name}': unknown veget material kind {kind!r}, set to Bark")
        ts.veget_material_kind = "BARK"

    if mat_cfg.get("PhysicsId"):
        try:
            ts.surface_material = str(mat_cfg["PhysicsId"])
            ts.use_surface_material = True
        except TypeError:
            ctx.warn(f"material '{name}': unknown physics id '{mat_cfg['PhysicsId']}'")
    if mat_cfg.get("GameplayId") and mat_cfg["GameplayId"] != "None":
        try:
            ts.gameplay_effect = str(mat_cfg["GameplayId"])
            ts.use_gameplay_effect = True
        except TypeError:
            ctx.warn(f"material '{name}': unknown gameplay id '{mat_cfg['GameplayId']}'")

    for fields, resolve in ((_TEXTURE_SET_IMAGES, resolve_image_asset), (_TEXTURE_SET_BITMAPS, resolve_bitmap_asset)):
        for field, prop in fields.items():
            asset_id = mat_cfg.get(field)
            if not asset_id:
                continue
            asset = ctx.config.assets.get(asset_id)
            found = resolve(asset, lambda msg: ctx.warn(f"material '{name}': {msg}")) if asset else None
            if found is None:
                ctx.warn(f"material '{name}': no asset for '{asset.get('Path') if asset else asset_id}', {field} left empty")
                continue
            setattr(ts, prop, found)
    try:
        sync_preview(mat)
    except Exception:
        pass
    return mat
