"""LightConfig -> the Blender light the glTF importer created for it (KHR_lights_punctual, node name = config name).

Reverse of ItemConfigBuilder._get_light_configs. The glTF light only carries a preview (type, color, cone); every
exported value is set from the config here.
"""
from __future__ import annotations

import math
import os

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
    if wanted == "SPOT":
        count = int(cfg.get("SpotLightCount", 1) or 1)
        if count > 4:
            ctx.warn(f"light '{obj.name}': {count} spots, Blendermania offers at most 4")
        setattr(light, LightProp.LIGHT_SPOT_COUNT, max(1, min(4, count)))

    _apply_animation_timing(light, cfg.get("Animation"))
    _apply_animation_image(ctx, obj, cfg.get("Animation"))

    advanced = cfg.get("Advanced")
    # animation / spot count are Advanced settings (full game light); the converter's defaults = Advanced defaults
    full_light = advanced or cfg.get("Animation") or (wanted == "SPOT" and int(cfg.get("SpotLightCount", 1) or 1) > 1)
    setattr(light, LightProp.LIGHT_CONFIG_TYPE, "ADVANCED" if full_light else "SIMPLE")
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


def _apply_animation_timing(light, animation: dict | None) -> None:
    """timer + periods of LightConfig.Animation (the image itself becomes a light animation asset in phase 3)"""
    if not animation:
        return
    timer = str(animation.get("Timer") or "")
    # names outside the menu (empty, LocalDayTime, ChallengeStartLight, ...) behave like GameTime in game
    known = ("RaceTime", "GameTime", "TurboRoulette")
    setattr(light, LightProp.LIGHT_ANIM_TIMER, timer if timer in known else "GameTime")
    period = max(0.01, float(animation.get("PeriodMin", 1) or 1))
    period_max = max(period, float(animation.get("PeriodMax", period) or period))
    setattr(light, LightProp.LIGHT_ANIM_PERIOD, period)
    setattr(light, LightProp.LIGHT_ANIM_PERIOD_MAX, period_max)
    setattr(light, LightProp.LIGHT_ANIM_RANDOM, period_max > period)


def _apply_animation_image(ctx, obj, animation: dict | None) -> None:
    """the strip becomes a light animation (color ramp); lights that shared a file share the animation again"""
    light = obj.data
    if not animation:
        setattr(light, LightProp.LIGHT_ANIM, None)
        return
    from ..material_identity import asset_file_path
    from ...utils.LightAnimations import light_animation_from_strip

    asset = ctx.config.assets.get(animation.get("Image", ""))
    path = asset_file_path(asset) if asset else ""
    if not path or not os.path.isfile(path):
        ctx.warn(f"light '{obj.name}': animation image not found ({(asset or {}).get('Path', animation.get('Image'))})")
        return

    cache = ctx.session.__dict__.setdefault("light_animations", {})     # real path -> (material, loop scale)
    key = os.path.normcase(path)
    if key not in cache:
        try:
            cache[key] = light_animation_from_strip(path, os.path.splitext(os.path.basename(path))[0])
        except (OSError, RuntimeError, IndexError) as e:
            ctx.warn(f"light '{obj.name}': animation image can't be read ({path}): {e}")
            return
    mat, scale = cache[key]
    setattr(light, LightProp.LIGHT_ANIM, mat)
    if abs(scale - 1.0) > 1e-6:
        # not a 512 px RGB strip: the game loops it in period x scale; the bake writes 512 px RGB, so keep the timing
        period, period_max = (max(0.01, getattr(light, p) * scale)
                              for p in (LightProp.LIGHT_ANIM_PERIOD, LightProp.LIGHT_ANIM_PERIOD_MAX))
        setattr(light, LightProp.LIGHT_ANIM_PERIOD, period)          # first: its update may raise the max
        setattr(light, LightProp.LIGHT_ANIM_PERIOD_MAX, period_max)
        ctx.info(f"light '{obj.name}': period scaled by {scale:g} (the image is not a 512 px colour strip)")
