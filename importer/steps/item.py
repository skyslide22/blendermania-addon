"""Item level settings: name, description, LOD distances, waypoint, sound, item origin.

Origin: without an Origin object the V2 export takes the first mesh as item origin and shifts everything (geometry,
pivots, magnets, attachments) by its position. A Gbx's origin is (0, 0, 0), so an Origin empty is placed there.
"""
from __future__ import annotations

import bpy

from ...properties.PropertyIdentifiers import CollectionProp, ObjectProp
from ...utils import Constants
from ...FX.color_skins import SPARKLER_SKINS
from ..config import parse_vec3

SECTIONS = ("Name", "Description", "LodParameters", "Waypoint", "DisableAutoCreateSound",
            "SkinFolder")

_WAYPOINT_TYPES = {
    "Checkpoint": Constants.WAYPOINT_NAME_CHECKPOINT,
    "Start": Constants.WAYPOINT_NAME_START,
    "Finish": Constants.WAYPOINT_NAME_FINISH,
    "StartFinish": Constants.WAYPOINT_NAME_STARTFINISH,
}


def apply(ctx) -> None:
    cfg, col = ctx.config, ctx.collection

    description = cfg.get("Description")
    if description and description != "N/A":
        col["description"] = description

    distances = cfg.get("LodParameters", {}).get("MaxLodDistances") or []
    lods = getattr(col, CollectionProp.LODS)
    lods.clear()
    for distance in sorted(float(d) for d in distances):
        lods.add().distance = distance

    _apply_waypoint(ctx, cfg.get("Waypoint"))

    if cfg.get("DisableAutoCreateSound"):
        setattr(col, CollectionProp.DISABLE_AUTO_CREATE_SOUND, True)
    if skins := cfg.get("SkinFolder"):
        if skins.lower() == SPARKLER_SKINS.lower():
            setattr(col, CollectionProp.FX_COLOR_SKINS, True)
        else:
            ctx.warn(f"skin folder '{skins}' is not supported, the item loses its skins")

    origin = bpy.data.objects.new("Origin", None)
    origin.empty_display_type = "PLAIN_AXES"
    col.objects.link(origin)
    setattr(origin, ObjectProp.ORIGIN, True)


def _apply_waypoint(ctx, waypoint: dict | None) -> None:
    if not waypoint:
        return
    col = ctx.collection
    wp_type = _WAYPOINT_TYPES.get(str(waypoint.get("Type", "")))
    if wp_type is None:
        ctx.warn(f"unknown waypoint type '{waypoint.get('Type')}'")
        return
    setattr(col, CollectionProp.WAYPOINT_TYPE, wp_type)
    setattr(col, CollectionProp.NO_RESPAWN, bool(waypoint.get("NoRespawn", False)))
    if waypoint.get("TorqueX") is not None:
        setattr(col, CollectionProp.TORQUE_X, float(waypoint["TorqueX"]))
    if waypoint.get("TorqueDuration") is not None:
        setattr(col, CollectionProp.TORQUE_DURATION, int(waypoint["TorqueDuration"]))
    gravity = parse_vec3(waypoint.get("DefaultGravitySpawn"))
    if gravity is not None:
        setattr(col, CollectionProp.DEFAULT_GRAVITY_SPAWN, gravity)
