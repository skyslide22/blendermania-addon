"""VegetTrees -> Tree Model collections with the veget tree settings; meshes (MeshConfig.VegetTree) are moved in.

Reverse of ItemConfigBuilder._get_veget_tree_configs (angles are radians in Blender, degrees in the config).
Propagation bitmaps are Bitmap assets (importer.assets.resolve_bitmap_asset).
"""
from __future__ import annotations

import math

from ...properties.PropertyIdentifiers import CollectionProp
from ...utils.Constants import COLLECTION_GROUP_TREE_MODEL
from ..assets import resolve_bitmap_asset
from ..config import parse_vec3
from ..structure import move_object, new_collection, owner_collection

SECTIONS = ("VegetTrees",)


def apply(ctx) -> None:
    trees = ctx.config.list("VegetTrees")
    if not trees:
        return
    members: dict[str, list] = {}
    for name, mesh_cfg in ctx.config.meshes.items():
        if mesh_cfg.get("VegetTree") and name in ctx.objects_by_name:
            members.setdefault(mesh_cfg["VegetTree"], []).append((ctx.objects_by_name[name], mesh_cfg.get("Variant")))

    for tree in trees:
        tree_name = tree.get("Name") or "Tree"
        objs = members.get(tree_name, [])
        variants = {v for _o, v in objs}
        parent = owner_collection(ctx, next(iter(variants))) if len(variants) == 1 else ctx.collection
        col = new_collection(parent, tree_name, COLLECTION_GROUP_TREE_MODEL)
        for obj, _variant in objs:
            move_object(obj, col)
            _name_tree_uv_layers(obj)
        _apply_settings(ctx, getattr(col, CollectionProp.VEGET_TREE), tree)


def _name_tree_uv_layers(obj) -> None:
    """UV maps keep their Gbx positions: leaf cards' 2nd map is data (not a lightmap, so the lightmap generator
    leaves it alone), a 3rd map is kept as is"""
    from ...properties.AssetProperties import VEGET_UV_DATA, VEGET_UV_EXTRA, is_leaf_mesh
    if obj.type != "MESH":
        return
    layers = list(obj.data.uv_layers)
    if len(layers) > 1 and is_leaf_mesh(obj):
        layers[1].name = VEGET_UV_DATA
    if len(layers) > 2:
        layers[2].name = VEGET_UV_EXTRA


def _apply_settings(ctx, t, cfg: dict) -> None:
    def get(key, default):
        value = cfg.get(key)
        return default if value is None else value

    t.angle_max_rot_xz_deg = math.radians(float(get("AngleMaxRotXZDeg", 0.0)))
    t.enable_random_rotation_y = bool(get("EnableRandomRotationY", False))
    t.force_no_collision = bool(get("ForceNoCollision", False))
    t.impostor_all_planes_visible = bool(get("ImpostorAllPlanesVisible", False))
    t.lod_dist_at_fov90 = float(get("LodDistAtFov90", 100.0))
    try:
        t.plane_compute_mode = str(get("PlaneComputeMode", "Zero"))
    except TypeError:
        ctx.warn(f"tree '{cfg.get('Name')}': unknown plane compute mode '{cfg.get('PlaneComputeMode')}'")
    # C# writes ReceivesPSSM, the python model ReceivePSSM
    pssm = cfg.get("ReceivesPSSM", cfg.get("ReceivePSSM"))
    t.receive_pssm = True if pssm is None else bool(pssm)
    t.propagation_max_random_scale_reduction_per_instance = float(get("MaxRandomScaleReductionPerInstance", 0.1))

    t.enable_propagation = bool(get("EnablePropagation", False))
    grid = cfg.get("PropagationAtlasGrid") or {}
    t.propagation_atlas_grid = (max(1, int(grid.get("X", 1))), max(1, int(grid.get("Y", 1))))
    t.propagation_cone_half_angle_degree = math.radians(float(get("PropagationConeHalfAngleDeg", 45.0)))
    t.propagation_emission_spawn_radius = float(get("PropagationEmissionSpawnRadius", 2.5))
    t.propagation_ground_gen_point_count = int(get("PropagationGroundGenPointCount", 300))
    t.propagation_leaf_per_second = int(get("PropagationLeafPerSecondCount", 20))
    t.propagation_leaf_size = float(get("PropagationLeafSize", 0.1))
    t.propagation_emission_positions.clear()
    for pos in cfg.get("PropagationEmissionPositions") or []:
        v = parse_vec3(pos)
        if v is not None:
            t.propagation_emission_positions.add().value = v

    for prop, key in (("propagation_base_color", "PropagationBaseColorBitmap"), ("propagation_normal", "PropagationNormalBitmap")):
        asset_id = cfg.get(key)
        if not asset_id:
            continue
        asset = ctx.config.assets.get(asset_id)
        mat = resolve_bitmap_asset(asset, lambda m: ctx.warn(f"tree '{cfg.get('Name')}': {m}")) if asset else None
        if mat is not None:
            setattr(t, prop, mat)
        elif asset is None:
            ctx.warn(f"tree '{cfg.get('Name')}': asset '{asset_id}' is not in the config")
