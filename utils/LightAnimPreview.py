"""
Viewport preview of light animations (Preview panel toggle 'Lights', scene.tm_preview_light_anims).

The game multiplies the light (colour x power) with the animation's colour at time t (one loop per period). Blender
lights have no shader for that in EEVEE, so the preview writes power + colour of the light data while it is on and
keeps the user's values in an ID property; switching off (and saving) puts them back. An edit while the preview runs
(power/colour differs from what the preview wrote) becomes the new base value.
"""
from __future__ import annotations

import zlib

import bpy

from ..properties.PropertyIdentifiers import LightProp
from . import UiCache

REST = "_tm_light_anim_rest"        # [base power, base r, g, b, written power, written r, g, b]


def _enabled(scene) -> bool:
    return bool(getattr(scene, "tm_preview_light_anims", False))


def _restore(light) -> None:
    rest = light.get(REST)
    if rest is None:
        return
    light.energy = rest[0]
    light.color = rest[1:4]
    del light[REST]


_lights = UiCache.Kept(0.25)     # light objects of the preview scope


def restore_all() -> None:
    for light in bpy.data.lights:
        if REST in light:
            _restore(light)


def _base(light) -> tuple[float, tuple]:
    """the user's power + colour; captured on first use, taken over again when the user edited the light"""
    rest = light.get(REST)
    if rest is None:
        return light.energy, tuple(light.color)
    # power and colour separately: editing one must not turn the other's preview value into the base
    energy = rest[0] if abs(light.energy - rest[4]) < 1e-5 else light.energy
    color_edited = any(abs(a - b) > 1e-5 for a, b in zip(light.color, rest[5:8]))
    return energy, tuple(light.color) if color_edited else tuple(rest[1:4])


def base_values(light) -> tuple[float, tuple]:
    """the user's power + colour of a light, also while the preview shows another moment of its animation
    (exports read these, never light.energy / light.color directly)"""
    return _base(light)


def _period(obj, light) -> float:
    """'random period per copy': every object gets its own fixed period in [min, max] (stable per name)"""
    period = max(0.01, getattr(light, LightProp.LIGHT_ANIM_PERIOD, 1.0))
    if getattr(light, LightProp.LIGHT_ANIM_RANDOM, False):
        period_max = max(period, getattr(light, LightProp.LIGHT_ANIM_PERIOD_MAX, period))
        u = (zlib.crc32(obj.name.encode()) & 0xFFFF) / 0xFFFF
        period += (period_max - period) * u
    return period


def apply(scene) -> None:
    """per tick: every animated light in the preview scope follows the clock; the others are restored"""
    if scene is None:
        return
    if not _enabled(scene):
        restore_all()
        return
    from .Animations import current_time_ms, scope_collection, scope_objects
    from .LightAnimations import get_ramp

    t_s = current_time_ms(scene) / 1000.0
    scope = scope_collection(scene)
    done = set()

    def lights():
        objs = scene.objects if scope is None else scope_objects(scope).values()
        return [o for o in objs if o.type == "LIGHT" and (scope is None or scene in o.users_scene)]
    for obj in _lights.get((scene.as_pointer(), scope.as_pointer() if scope is not None else 0), lights):
        light = obj.data
        if light.as_pointer() in done or light.library is not None:
            continue
        anim = getattr(light, LightProp.LIGHT_ANIM, None)
        if getattr(light, LightProp.LIGHT_CONFIG_TYPE, "") != "ADVANCED":
            anim = None                     # exported only in Advanced: the preview shows what the game gets
        ramp = get_ramp(anim) if anim is not None else None
        if ramp is None:
            continue
        done.add(light.as_pointer())

        energy, color = _base(light)
        r, g, b, _a = ramp.evaluate((t_s / _period(obj, light)) % 1.0)
        # per channel like the game: colour x sample; Blender keeps the brightest channel in the power
        peak = max(r, g, b)
        new_color = tuple(c * s / peak for c, s in zip(color, (r, g, b))) if peak > 0 else tuple(color)
        new_energy = energy * peak
        light.energy = new_energy
        light.color = new_color
        light[REST] = [energy, *color, light.energy, *light.color]   # read back: Blender may round

    for light in bpy.data.lights:          # left the scope / animation removed: back to the user's values
        if REST in light and light.as_pointer() not in done:
            _restore(light)
