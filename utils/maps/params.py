"""Placement options of placed map items (anchored object settings).

Single registry: the property group, the panel, the export payload and the import all read PLACEMENT_PARAMS.
Adding an option = one entry here + one line in the dotnet PlacementParams (key -> anchored object member).
Values travel as strings (enums by name, integers as text).

Not in the registry: the waypoint tag (derived from the item's waypoint type, waypoint_tag below). No scale: the
anchored object has a Scale field, but Trackmania 2020 ignores it (tested in game 2026-12-07).
"""
from __future__ import annotations

from dataclasses import dataclass

from ..Dotnet import DOTNET_ITEM_ANIMATION_PHASE_OFFSETS, DOTNET_ITEM_DIFFICULTY_COLORS, DOTNET_ITEM_LIGHTMAP_QUALITIES

KIND_ENUM = "ENUM"
KIND_INT = "INT"
KIND_TEXT = "TEXT"

SHOW_ALWAYS = ""
SHOW_CHECKPOINT = "CHECKPOINT"     # items with waypoint type Checkpoint


@dataclass(frozen=True)
class PlacementParam:
    key: str            # dotnet key (PlacementParams)
    prop: str           # property name in MapPlacementProperties
    label: str
    description: str
    kind: str = KIND_ENUM
    values: tuple[str, ...] = ()        # KIND_ENUM
    default: str | int = ""
    minimum: int = 0                    # KIND_INT
    show: str = SHOW_ALWAYS
    group: str = ""                     # panel sub heading


PLACEMENT_PARAMS: tuple[PlacementParam, ...] = (
    PlacementParam("Color", "color", "Color", "Difficulty color of the item (items supporting colors)",
                   values=DOTNET_ITEM_DIFFICULTY_COLORS, default="Default"),
    PlacementParam("AnimPhaseOffset", "anim_phase_offset", "Phase Offset", "Start offset of the item animation",
                   values=DOTNET_ITEM_ANIMATION_PHASE_OFFSETS, default="None"),
    PlacementParam("LightmapQuality", "lightmap_quality", "Lightmap Quality", "Lightmap quality of the item",
                   values=DOTNET_ITEM_LIGHTMAP_QUALITIES, default="Normal"),
    PlacementParam("WaypointOrder", "waypoint_order", "Linked Group",
                   "Linked checkpoints: checkpoints with the same group number count as one checkpoint "
                   "(0 = a normal checkpoint)", kind=KIND_INT, default=0, minimum=0, show=SHOW_CHECKPOINT),
    PlacementParam("Skin", "skin", "Skin",
                   "Skin of items with a skin slot (signs, screens, lights...): file below Documents/Trackmania, e.g. "
                   "Skins\\Any\\Advertisement2x1\\Blue.zip. Empty = the item's default", kind=KIND_TEXT, group="Skin"),
    PlacementParam("SkinUrl", "skin_url", "Skin URL",
                   "Download link of the skin for players who do not have the file", kind=KIND_TEXT, group="Skin"),
    PlacementParam("ForegroundSkin", "foreground_skin", "Foreground",
                   "Foreground skin (screens with an overlay), file below Documents/Trackmania", kind=KIND_TEXT,
                   group="Skin"),
    PlacementParam("ForegroundSkinUrl", "foreground_skin_url", "Foreground URL",
                   "Download link of the foreground skin", kind=KIND_TEXT, group="Skin"),
)


def _to_text(p: PlacementParam, value) -> str:
    return str(int(value)) if p.kind == KIND_INT else str(value)


def params_to_payload(group) -> dict[str, str]:
    payload = {p.key: _to_text(p, getattr(group, p.prop)) for p in PLACEMENT_PARAMS}
    for key in ("Skin", "ForegroundSkin"):
        payload[key] = skin_relative_path(payload[key])
    return payload


def params_from_payload(group, values: dict) -> None:
    for p in PLACEMENT_PARAMS:
        value = values.get(p.key)
        if value is None:
            continue
        if p.kind == KIND_ENUM:
            if value in p.values:
                setattr(group, p.prop, value)
        elif p.kind == KIND_INT:
            try:
                setattr(group, p.prop, max(p.minimum, int(value)))
            except ValueError:
                pass
        else:
            setattr(group, p.prop, value)


def skin_relative_path(path: str) -> str:
    """skin as the game stores it: below Documents/Trackmania, backslashes (an absolute path from the file browser
    inside that folder is made relative; anything else is kept as typed)"""
    import os
    path = (path or "").strip()
    if not path:
        return ""
    if os.path.isabs(path) or path.startswith("//"):
        from ..Functions import fix_slash, get_game_doc_path
        import bpy
        full = os.path.realpath(bpy.path.abspath(path))
        root = os.path.realpath(get_game_doc_path())
        try:
            rel = os.path.relpath(full, root)
        except ValueError:          # other drive
            return fix_slash(full).replace("/", "\\")
        if not rel.startswith(".."):
            path = rel
    return path.replace("/", "\\")


def skin_outside_game_folder(path: str) -> bool:
    import os
    rel = skin_relative_path(path)
    return bool(rel) and os.path.isabs(rel.replace("\\", "/"))


# ---------------------------------------------------------------- waypoints
# item waypoint type -> tag of the anchored object (as the game editor writes them)
WAYPOINT_TAGS = {"Start": "Spawn", "Finish": "Goal", "StartFinish": "StartFinish", "Checkpoint": "Checkpoint"}
TAG_WAYPOINTS = {"Spawn": "Start", "Goal": "Finish", "StartFinish": "StartFinish", "Checkpoint": "Checkpoint",
                 "LinkedCheckpoint": "Checkpoint"}


def item_waypoint_type(item) -> str | None:
    """waypoint type of an item (Start, Finish, StartFinish, Checkpoint, None); None = not known (vanilla items)"""
    from ...properties.PropertyIdentifiers import CollectionProp
    from .proxies import PROXY_VANILLA, is_proxy, proxy_info, proxy_kind
    if item is None:
        return None
    if is_proxy(item):
        if proxy_kind(item) == PROXY_VANILLA:
            return None
        return proxy_info(item).get("WaypointType") or "None"
    return getattr(item, CollectionProp.WAYPOINT_TYPE, "None") or "None"


def placement_waypoint_type(item, settings) -> str:
    known = item_waypoint_type(item)
    if known is None:
        return TAG_WAYPOINTS.get(settings.src_waypoint_tag, "None")
    return known


def waypoint_tag(item, settings) -> str:
    """tag written into the map ("" = not a waypoint); a checkpoint with a linked group is a LinkedCheckpoint"""
    tag = WAYPOINT_TAGS.get(placement_waypoint_type(item, settings), "")
    if tag == "Checkpoint" and settings.waypoint_order > 0:
        tag = "LinkedCheckpoint"
    return tag


def param_shown(p: PlacementParam, item, settings) -> bool:
    if p.show == SHOW_CHECKPOINT:
        return placement_waypoint_type(item, settings) == "Checkpoint"
    return True
