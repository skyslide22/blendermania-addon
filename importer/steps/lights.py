"""LightConfig -> the Blender light the glTF importer created for it (KHR_lights_punctual, node name = config name).

Reverse of ItemConfigBuilder._get_light_configs. The glTF light only carries a preview (type, color, cone); every
exported value is set from the config here.
"""
from __future__ import annotations

import math

import bpy

from ...properties.PropertyIdentifiers import LightProp
from ..config import parse_color
from ..structure import move_object, owner_collection

SECTIONS = ("Lights",)


def apply(ctx) -> None:
    for light_cfg in ctx.config.list("Lights"):
        name = light_cfg.get("Name", "")
        obj = ctx.objects_by_name.get(name)
        if obj is None:
            obj = _create_light(ctx, name, light_cfg)
            ctx.warn(f"light '{name}' was not in the scene, created at the item origin")
        elif obj.type != "LIGHT":
            ctx.warn(f"'{name}' is not a light in the scene, skipped")
            continue
        _apply_light(ctx, obj, light_cfg)
        if light_cfg.get("Variant"):
            move_object(obj, owner_collection(ctx, light_cfg["Variant"]))


def _blender_type(light_cfg) -> str:
    t = light_cfg.get("Type", "Point")
    return "SPOT" if str(t).lower() in ("spot", "1") else "POINT"


def _create_light(ctx, name, light_cfg) -> bpy.types.Object:
    data = bpy.data.lights.new(name, _blender_type(light_cfg))
    obj = bpy.data.objects.new(name, data)
    ctx.collection.objects.link(obj)
    return obj


def _apply_light(ctx, obj, cfg: dict) -> None:
    light = obj.data
    wanted = _blender_type(cfg)
    if light.type != wanted:
        light.type = wanted
        light = obj.data

    rgb = parse_color(cfg.get("Color"))
    if rgb is not None:
        light.color = rgb          # the export writes int(c * 255) without gamma, so this is its inverse
    intensity = float(cfg.get("Intensity", 0))
    light.shadow_soft_size = float(cfg.get("Distance", 0))
    setattr(light, LightProp.LIGHT_NIGHT_ONLY, bool(cfg.get("NightOnly", False)))

    if wanted == "SPOT":
        outer = float(cfg.get("SpotOuterAngle", 0) or 0)
        inner = float(cfg.get("SpotInnerAngle", 0) or 0)
        light.spot_size = math.radians(outer) if outer > 0 else light.spot_size
        light.spot_blend = max(0.0, min(1.0, inner / outer)) if outer > 0 else 0.0
        radius, length = cfg.get("SpotEmissionRadius", 0), cfg.get("SpotEmissionLength", 0)
    else:
        radius, length = cfg.get("PointEmissionRadius", 0), cfg.get("PointEmissionLength", 0)
    setattr(light, LightProp.LIGHT_EMITTING_RADIUS, float(radius or 0))
    setattr(light, LightProp.LIGHT_EMITTING_LENGTH, float(length or 0))

    advanced = cfg.get("Advanced")
    setattr(light, LightProp.LIGHT_CONFIG_TYPE, "ADVANCED" if advanced else "SIMPLE")
    inverted = False
    if advanced:
        setattr(light, LightProp.LIGHT_ENABLED, bool(advanced.get("LightingEnabled", True)))
        setattr(light, LightProp.LIGHT_ENABLE_SPECULAR, bool(advanced.get("SpecularEnabled", True)))
        light.use_shadow = bool(advanced.get("CastShadows", True))
        setattr(light, LightProp.LIGHT_ATTENUATION_TENSION, float(advanced.get("AttenuationTension", 0.3)))
        setattr(light, LightProp.LIGHT_ATTENUATION_DERIVATIVE_AT_ZERO, float(advanced.get("AttenuationDerivativeAtZero", -1.5)))
        setattr(light, LightProp.LIGHT_ATTENUATION_HDR_RADIUS_COEFF, float(advanced.get("AttenuationHdrRadiusCoefficient", 0.015625)))
        inverted = intensity < 0     # the export negates the intensity of inverted advanced lights
    setattr(light, LightProp.LIGHT_INVERTED, inverted)
    light.energy = abs(intensity) if inverted else intensity
