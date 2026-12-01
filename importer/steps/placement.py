"""PlacementConfig -> the item's own placement settings (item config mode Custom).

Reverse of ItemsExportV2Models.get_placement_config_from_properties: pivots and magnets go into the placement
lists (LI_pivots / LI_magnets), not into empties, so they export exactly as they came in.
"""
from __future__ import annotations

import math

from mathutils import Quaternion

from ...properties.PropertyIdentifiers import CollectionProp
from ..config import parse_vec3

SECTIONS = ("Placement",)

_FILL_DIR = {"U": "LEFT/RIGHT", "V": "FRONT/BACK", 0: "LEFT/RIGHT", 1: "FRONT/BACK"}
_FILL_ALIGN = {"Center": "CENTER", "Begin": "FRONT", "End": "BACK", 0: "CENTER", 1: "FRONT", 2: "BACK"}


def apply(ctx) -> None:
    cfg = ctx.config.get("Placement")
    if not cfg:
        return
    ref = getattr(ctx.collection, CollectionProp.CONFIG).placement
    ref.mode = "CUSTOM"
    p = ref.placement

    p.LI_simpleOrAdvanced = "ADVANCED"
    grid_h, grid_v = float(cfg.get("GridSnapHStep", 0)), float(cfg.get("GridSnapVStep", 0))
    off_h, off_v = float(cfg.get("GridSnapHOffset", 0)), float(cfg.get("GridSnapVOffset", 0))
    fly_v, fly_off = float(cfg.get("FlyVStep", 0)), float(cfg.get("FlyVOffset", 0))
    # the sync fields drive grid + levitation together (update callback), only usable when both match
    p.CB_syncGridLevi = False
    p.NU_gridX, p.NU_gridY = grid_h, grid_v
    p.NU_gridXoffset, p.NU_gridYoffset = off_h, off_v
    p.NU_leviX, p.NU_leviXoffset = grid_h, off_h
    p.NU_leviY, p.NU_leviYoffset = fly_v, fly_off
    if grid_v == fly_v and off_v == fly_off:
        p.NU_gridAndLeviX, p.NU_gridAndLeviY = grid_h, grid_v
        p.NU_gridAndLeviOffsetX, p.NU_gridAndLeviOffsetY = off_h, off_v
        p.CB_syncGridLevi = True

    p.CB_autoRot = bool(cfg.get("AutoRotation", False))
    p.CB_notOnItem = bool(cfg.get("NotOnObject", False))
    p.CB_ghostMode = bool(cfg.get("GhostMode", True))
    p.CB_hasPath = bool(cfg.get("HasPath", False))
    p.CB_attachment_placement_only = not bool(cfg.get("IsFreelyAnchorable", True))
    p.CB_oneAxisRot = bool(cfg.get("YawOnly", False))
    p.CB_pivotSwitch = bool(cfg.get("SwitchPivotManually", False))
    p.NU_pivotSnapDis = float(cfg.get("PivotSnapDistance", 0))
    p.NU_cubeSize = float(cfg.get("CubeSize", 0))
    p.PT_cubeCenter = parse_vec3(cfg.get("CubeCenter")) or (0.0, 0.0, 0.0)
    p.CB_placementCube = p.NU_cubeSize > 0

    _apply_points(p.LI_pivots, cfg.get("PivotPositions") or [], cfg.get("PivotRotations") or [], _quat_to_euler)
    _apply_points(p.LI_magnets, cfg.get("MagnetPositions") or [], cfg.get("MagnetRotations") or [], _degrees_to_euler)
    p.CB_pivots = len(p.LI_pivots) > 0 or p.CB_pivots

    placement_class = cfg.get("PlacementClass")
    p.CB_attachmentConfiguration = bool(placement_class)
    if placement_class:
        _apply_placement_class(p, placement_class)


def _quat_to_euler(value):
    if isinstance(value, dict):
        q = Quaternion((float(value.get("W", 1)), float(value.get("X", 0)), float(value.get("Y", 0)), float(value.get("Z", 0))))
    else:
        parts = [float(v) for v in str(value).split()] if isinstance(value, str) else list(value)
        q = Quaternion((parts[3], parts[0], parts[1], parts[2])) if len(parts) == 4 else Quaternion()
    return tuple(q.to_euler("XYZ"))


def _degrees_to_euler(value):
    v = parse_vec3(value) or (0.0, 0.0, 0.0)
    return tuple(math.radians(a) for a in v)


def _apply_points(collection, positions, rotations, to_euler) -> None:
    collection.clear()
    for i, pos in enumerate(positions):
        item = collection.add()
        item.FV_position = parse_vec3(pos) or (0.0, 0.0, 0.0)
        if i < len(rotations) and rotations[i] is not None:
            item.FV_rotation = to_euler(rotations[i])


def _apply_placement_class(p, pc: dict) -> None:
    p.ST_sizeGroup = str(pc.get("SizeGroup") or "0x0")
    p.CB_alwaysUp = bool(pc.get("AlwaysUp", False))
    # the two align flags switch each other off in their update callbacks: set the one that is on last
    interior, world = bool(pc.get("AlignToInterior", False)), bool(pc.get("AlignToWorldDir", False))
    p.CB_alignToInterior, p.CB_alignToWorldDir = False, False
    if world:
        p.CB_alignToWorldDir = True
    if interior:
        p.CB_alignToInterior = True
    p.PT_worldDir = parse_vec3(pc.get("WorldDir")) or (0.0, -1.0, 0.0)

    p.LI_compatibleGroups.clear()
    for group in pc.get("CompatibleGroupsIds") or []:
        p.LI_compatibleGroups.add().name = str(group)

    p.LI_patchLayouts.clear()
    for i, layout in enumerate(pc.get("PatchLayouts") or []):
        plp = p.LI_patchLayouts.add()
        plp.name = f"Patch Layout {i + 1}"
        count = int(layout.get("ItemCount", 0) or 0)
        plp.autoItemCount = count == 0
        if count:
            plp.itemCount = count
        plp.itemSpacing = float(layout.get("ItemSpacing", 0))
        plp.fillDirection = _FILL_DIR.get(layout.get("FillDir"), "LEFT/RIGHT")
        plp.fillAlignment = _FILL_ALIGN.get(layout.get("FillAlign"), "CENTER")
        plp.fillOffsetU = float(layout.get("FillOffsetU", 0))
        plp.fillOffsetV = float(layout.get("FillOffsetV", 0))
        plp.normedPos = float(layout.get("NormedPos", 0.5))
        plp.altitude = float(layout.get("Altitude", 0))
        for group in layout.get("OnlyOnGroups") or []:
            plp.validForGroups.add().name = str(group)
