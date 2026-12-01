"""MeshConfig -> object flags (name infixes follow via the property updates), LODs, lightmap size, gameplay."""
from __future__ import annotations

from mathutils import Vector

from ...properties.PropertyIdentifiers import ObjectProp
from ...utils.ItemsExportV2Models import MeshFlags
from ..config import parse_mesh_flags, parse_vec3

SECTIONS = ("Meshes",)

_FLAG_PROPS = (
    (MeshFlags.NonCollidable,   ObjectProp.NON_COLLIDABLE),
    (MeshFlags.Invisible,       ObjectProp.INVISIBLE),
    (MeshFlags.TriggerWaypoint, ObjectProp.TRIGGER_WAYPOINT),
    (MeshFlags.TriggerEffect,   ObjectProp.TRIGGER_EFFECT),
    (MeshFlags.Socket,          ObjectProp.SOCKET),
    (MeshFlags.SingleMesh,      ObjectProp.NO_MERGE),
    (MeshFlags.Skip,            ObjectProp.IGNORE),   # disabled mesh: kept in the .blend, not exported
)

# MovingGroup / Variant / VegetTree place the object into collections: steps moving_groups, variants, trees


def apply(ctx) -> None:
    for name, mesh_cfg in ctx.config.meshes.items():
        obj = ctx.objects_by_name.get(name)
        if obj is None:
            ctx.warn(f"mesh '{name}' is in the config but not in the scene")
            continue
        _apply_mesh(ctx, obj, mesh_cfg)

    for name, obj in ctx.objects_by_name.items():
        if obj.type == "MESH" and name not in ctx.config.meshes and ctx.config.meshes:
            ctx.warn(f"object '{name}' has no mesh config, imported without settings")


def _apply_mesh(ctx, obj, mesh_cfg: dict) -> None:
    flags = parse_mesh_flags(mesh_cfg.get("MeshFlags"))
    # Moving is derived from the moving group on export, not an object flag
    for flag, prop in _FLAG_PROPS:
        if flags & flag:
            setattr(obj, prop, True)

    lods = mesh_cfg.get("Lods") or []
    if lods:
        setattr(obj, ObjectProp.ENABLE_LODS, True)
        indexes = getattr(obj, ObjectProp.LOD_INDEXES)
        indexes.clear()
        for lod in lods:
            indexes.add().value = int(lod)

    if mesh_cfg.get("LightmapSize") is not None:
        setattr(obj, ObjectProp.OVERRIDE_LIGHTMAP_SIZE, True)
        setattr(obj, ObjectProp.LIGHTMAP_SIZE, float(mesh_cfg["LightmapSize"]))

    if mesh_cfg.get("TriggerEffect"):
        try:
            setattr(obj, ObjectProp.TRIGGER_EFFECT_TYPE, mesh_cfg["TriggerEffect"])
        except TypeError:
            ctx.warn(f"mesh '{obj.name}': unknown trigger effect '{mesh_cfg['TriggerEffect']}'")

    direction = parse_vec3(mesh_cfg.get("GameplayMainDir"))
    if direction is not None and Vector(direction).length > 1e-6:
        v = Vector(direction)
        setattr(obj, ObjectProp.GAMEPLAY_MAIN_DIR, v.normalized())
        setattr(obj, ObjectProp.GAMEPLAY_STRENGTH, v.length)
