"""PatchAttachments -> patch attachments on the item / variant collection: one entry per config patch, its two edges (and
profile curves: one object, a spline each) as poly curves in a "Patches" container of the _attachments_ collection.

Reverse of utils/Attachments.get_patch_configs: edge points relative to the item origin, Blender space
(ConfigAxes.ToBlender).
"""
from __future__ import annotations

import bpy

from ...properties.PropertyIdentifiers import CollectionProp
from ...utils.AttachmentSlots import PATCHES_KEY, get_or_create_container
from ..config import parse_vec3
from ..structure import owner_collection

SECTIONS = ("PatchAttachments",)


def _poly_curve(name: str, lines: list, target: bpy.types.Collection) -> bpy.types.Object | None:
    """curve object with a poly spline per point list, None if no list has 2 points"""
    lines = [[p for p in (parse_vec3(v) for v in points or ()) if p is not None] for points in lines or ()]
    lines = [coords for coords in lines if len(coords) >= 2]
    if not lines:
        return None
    data = bpy.data.curves.new(name, "CURVE")
    data.dimensions = "3D"
    for coords in lines:
        spline = data.splines.new("POLY")
        spline.points.add(len(coords) - 1)
        for point, co in zip(spline.points, coords):
            point.co = (co[0], co[1], co[2], 1.0)
    obj = bpy.data.objects.new(name, data)
    target.objects.link(obj)
    return obj


def _length(obj: bpy.types.Object) -> float:
    pts = [p.co.xyz for p in obj.data.splines[0].points]
    return sum((b - a).length for a, b in zip(pts, pts[1:]))


def apply(ctx) -> None:
    patches = ctx.config.list("PatchAttachments")
    if not patches:
        return
    containers: dict = {}   # owner collection -> its Patches container
    for i, cfg in enumerate(patches):
        owner = owner_collection(ctx, cfg.get("Variant"))
        container = containers.get(owner.name)
        if container is None:
            container = containers[owner.name] = get_or_create_container(owner, PATCHES_KEY, "Patches")
        group = str(cfg.get("Group") or "Border")
        label = str(cfg.get("Name") or f"{group} {i + 1}")
        edge_a = _poly_curve(f"{label}_Inner", [cfg.get("EdgeA")], container)
        edge_b = _poly_curve(f"{label}_Outer", [cfg.get("EdgeB")], container)
        if edge_a is None or edge_b is None:
            ctx.warn(f"patch '{label}' has an edge with less than 2 points, skipped")
            continue
        patch = getattr(owner, CollectionProp.ATTACHMENT_SLOTS).patches.add()
        patch.name = label
        patch.group = group
        patch.edge_a = edge_a
        patch.edge_b = edge_b
        profile = _poly_curve(f"{label}_Profile", cfg.get("ProfileCurves"), container)
        if profile is not None:
            patch.profile_curves.add().curve = profile
        patch.frame_yaw = float(cfg.get("Yaw", 90.0) or 0.0)
        # keep the point count: spacing = the longer edge / segments (re-export resamples with it)
        spacing = max(_length(edge_a), _length(edge_b)) / (max(len(edge_a.data.splines[0].points), 2) - 1)
        patch.point_spacing = max(spacing, 0.05)
