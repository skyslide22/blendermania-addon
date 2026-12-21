"""Template data of moving groups (template kinds moving, moving_translation, moving_rotation, moving_flipbook).

Per channel (readable json, rotation angles in degrees):
    translation  {"Axis": "Y", "Min": 0.0, "Max": 8.0, "Segments": [{"Duration": 1000, "Ease": "QuadInOut", "Reverse": false}]}
    rotation     {"Axis": "Z", "Min": 0.0, "Max": 360.0, "Segments": [...]}
    flipbook     {"PerLine": 4, "PerColumn": 4, "TopToBottom": false, "Steps": [{"Duration": 250, "Texture": 0}]}
Whole moving group: {"IsKinematic": true, "CastShadow": false, "Translation": {...} | null, "Rotation": ..., "Flipbook": ...}
(null / missing channel = channel off). Anchor and parent group belong to the blend file and are never stored.
Applying a channel turns it on and replaces its segments / steps.
"""
from __future__ import annotations

import math

from ..properties.PropertyIdentifiers import CollectionProp as CP

CHANNEL_TRANSLATION = "translation"
CHANNEL_ROTATION = "rotation"
CHANNEL_FLIPBOOK = "flipbook"

# channel -> (enable prop, axis, min, max, segments); flipbook has its own layout
_AXIS_CHANNELS = {
    CHANNEL_TRANSLATION: (CP.KINEMATIC_HAS_TRANSLATION, CP.KINEMATIC_TRANS_AXIS, CP.KINEMATIC_TRANS_MIN,
                          CP.KINEMATIC_TRANS_MAX, CP.KINEMATIC_TRANS_ANIMS),
    CHANNEL_ROTATION: (CP.KINEMATIC_HAS_ROTATION, CP.KINEMATIC_ROT_AXIS, CP.KINEMATIC_ROT_MIN,
                       CP.KINEMATIC_ROT_MAX, CP.KINEMATIC_ROT_ANIMS),
}
_WHOLE_KEYS = {CHANNEL_TRANSLATION: "Translation", CHANNEL_ROTATION: "Rotation", CHANNEL_FLIPBOOK: "Flipbook"}


def _num(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def channel_enabled(coll, channel: str) -> bool:
    prop = CP.KINEMATIC_HAS_MOVING_TEXTURE if channel == CHANNEL_FLIPBOOK else _AXIS_CHANNELS[channel][0]
    return bool(getattr(coll, prop))


# ------------------------------------------------------------------ read
def channel_dict(coll, channel: str) -> dict:
    if channel == CHANNEL_FLIPBOOK:
        return {
            "PerLine": getattr(coll, CP.KINEMATIC_MOVING_TEXTURE_PER_LINE),
            "PerColumn": getattr(coll, CP.KINEMATIC_MOVING_TEXTURE_PER_COLUMN),
            "TopToBottom": getattr(coll, CP.KINEMATIC_MOVING_TEXTURE_TOP_TO_BOTTOM),
            "Steps": [{"Duration": a.duration, "Texture": a.textureIndex}
                      for a in getattr(coll, CP.KINEMATIC_MOVING_TEXTURE_ANIMS)],
        }
    _enable, axis, lo, hi, anims = _AXIS_CHANNELS[channel]
    conv = math.degrees if channel == CHANNEL_ROTATION else float
    return {
        "Axis": getattr(coll, axis),
        "Min": round(conv(getattr(coll, lo)), 6),
        "Max": round(conv(getattr(coll, hi)), 6),
        "Segments": [{"Duration": a.duration, "Ease": a.ease, "Reverse": a.reverse} for a in getattr(coll, anims)],
    }


def moving_dict(coll) -> dict:
    out = {"IsKinematic": getattr(coll, CP.KINEMATIC_IS_KINEMATIC),
           "CastShadow": getattr(coll, CP.KINEMATIC_CAST_SHADOW)}
    for channel, key in _WHOLE_KEYS.items():
        out[key] = channel_dict(coll, channel) if channel_enabled(coll, channel) else None
    return out


# ------------------------------------------------------------------ write
def apply_channel(coll, channel: str, data: dict) -> list[str]:
    """turn the channel on and set it from ``data``; returns warnings"""
    warnings: list[str] = []
    if not isinstance(data, dict):
        raise ValueError(f"{channel}: expected an object")
    if channel == CHANNEL_FLIPBOOK:
        setattr(coll, CP.KINEMATIC_HAS_MOVING_TEXTURE, True)
        setattr(coll, CP.KINEMATIC_MOVING_TEXTURE_PER_LINE, max(1, int(_num(data.get("PerLine"), 1))))
        setattr(coll, CP.KINEMATIC_MOVING_TEXTURE_PER_COLUMN, max(1, int(_num(data.get("PerColumn"), 1))))
        setattr(coll, CP.KINEMATIC_MOVING_TEXTURE_TOP_TO_BOTTOM, bool(data.get("TopToBottom", False)))
        anims = getattr(coll, CP.KINEMATIC_MOVING_TEXTURE_ANIMS)
        anims.clear()
        for step in data.get("Steps") or []:
            a = anims.add()
            a.duration = max(0, int(_num(step.get("Duration"), 1000)))
            a.textureIndex = max(0, int(_num(step.get("Texture"), 0)))
        return warnings

    from .ItemsExportV2Models import AnimEase
    eases = {e.value for e in AnimEase}
    enable, axis, lo, hi, anims_prop = _AXIS_CHANNELS[channel]
    setattr(coll, enable, True)
    ax = str(data.get("Axis", "X")).upper()
    if ax not in ("X", "Y", "Z"):
        warnings.append(f"{channel}: unknown axis '{ax}', X used")
        ax = "X"
    setattr(coll, axis, ax)
    conv = math.radians if channel == CHANNEL_ROTATION else float
    setattr(coll, lo, conv(_num(data.get("Min"))))
    setattr(coll, hi, conv(_num(data.get("Max"))))
    anims = getattr(coll, anims_prop)
    anims.clear()
    for seg in data.get("Segments") or []:
        a = anims.add()
        a.duration = max(0, int(_num(seg.get("Duration"), 1000)))
        a.reverse = bool(seg.get("Reverse", False))
        ease = str(seg.get("Ease", "Constant"))
        if ease not in eases:
            warnings.append(f"{channel}: ease '{ease}' not supported, Linear used")
            ease = "Linear"
        a.ease = ease
    return warnings


def apply_moving(coll, data: dict) -> list[str]:
    """whole moving group: kinematic flags + every channel (missing / null channel = off)"""
    if not isinstance(data, dict):
        raise ValueError("expected an object")
    warnings: list[str] = []
    if "IsKinematic" in data:
        setattr(coll, CP.KINEMATIC_IS_KINEMATIC, bool(data["IsKinematic"]))
    if "CastShadow" in data:
        setattr(coll, CP.KINEMATIC_CAST_SHADOW, bool(data["CastShadow"]))
    for channel, key in _WHOLE_KEYS.items():
        ch = data.get(key)
        if ch:
            warnings += apply_channel(coll, channel, ch)
        else:
            prop = CP.KINEMATIC_HAS_MOVING_TEXTURE if channel == CHANNEL_FLIPBOOK else _AXIS_CHANNELS[channel][0]
            setattr(coll, prop, False)
    return warnings
