"""PatchFill: config mapping and sampling of the shared fill rule (properties/PatchFillProperties.py).

Config: the PlacementClass PatchLayouts (export, template loading, importer) all map through here.

Sampling: points of a fill on a patch made of edge A (a polyline) and an optional edge B. Used for curve sources of
attachment slots (our own points) and later for a preview of PlacementClass items on patches.
  V = along edge A (arc length), U = across from edge A (0) to edge B (1); edge B is paired by arc length fraction.
  Fill Front/Back fills along V at U = normedPos, fill Left/Right fills across at V = normedPos.
  Auto count with spacing s on length L: floor(L / s) cells, Center puts one item in the middle of each cell
  (game, Items/Claude/PlacementStrip2: 32 m / 16 -> 8 and 24, 16.0000015 m -> 8, 15.999997 m -> none; a strip of
  exactly 16 m got none in game, here it gets one). Count given: a row with spacing s, Begin starts at 0, End ends
  at L, Center centres it. Not verified against the game: Begin/End with auto count and what U/V offsets do.
Frames: X = across (toward edge B), Y = forward (along edge A), Z = up; altitude moves along Z.
"""
from __future__ import annotations

import math
from typing import Any, Iterable, Sequence

import bpy
from mathutils import Matrix, Vector


# -----------------------------
# config mapping
# -----------------------------
FILL_DIR_TO_CONFIG = {'LEFT/RIGHT': 0, 'FRONT/BACK': 1}
FILL_ALIGN_TO_CONFIG = {'CENTER': 0, 'FRONT': 1, 'BACK': 2}
# config values come as names (templates, FillDir/FillAlign enums) or numbers (exported configs)
FILL_DIR_FROM_CONFIG = {"U": 'LEFT/RIGHT', "V": 'FRONT/BACK', 0: 'LEFT/RIGHT', 1: 'FRONT/BACK'}
FILL_ALIGN_FROM_CONFIG = {"Center": 'CENTER', "Begin": 'FRONT', "End": 'BACK', 0: 'CENTER', 1: 'FRONT', 2: 'BACK'}


def _plain(value: Any) -> Any:
    """enum member -> its value"""
    return getattr(value, "value", value)


def fill_to_layout(fill, layout):
    """write the PatchFill fields into a PlacementPatchLayout (config dataclass), returns the layout"""
    layout.ItemCount = 0 if fill.autoItemCount else int(fill.itemCount)
    layout.ItemSpacing = float(fill.itemSpacing)
    layout.FillDir = FILL_DIR_TO_CONFIG.get(fill.fillDirection, 0)
    layout.FillAlign = FILL_ALIGN_TO_CONFIG.get(fill.fillAlignment, 0)
    layout.FillOffsetU = float(fill.fillOffsetU)
    layout.FillOffsetV = float(fill.fillOffsetV)
    layout.NormedPos = float(fill.normedPos)
    layout.Altitude = float(fill.altitude)
    return layout


def fill_from_dict(fill, layout: dict) -> None:
    """set the PatchFill fields from a PatchLayout dict (config json / template)"""
    count = int(layout.get("ItemCount", 0) or 0)
    fill.autoItemCount = count == 0
    if count:
        fill.itemCount = count
    fill.itemSpacing = float(layout.get("ItemSpacing", 0) or 0)
    fill.fillDirection = FILL_DIR_FROM_CONFIG.get(_plain(layout.get("FillDir")), 'LEFT/RIGHT')
    fill.fillAlignment = FILL_ALIGN_FROM_CONFIG.get(_plain(layout.get("FillAlign")), 'CENTER')
    fill.fillOffsetU = float(layout.get("FillOffsetU", 0) or 0)
    fill.fillOffsetV = float(layout.get("FillOffsetV", 0) or 0)
    normed = layout.get("NormedPos")
    fill.normedPos = 0.5 if normed is None else float(normed)
    fill.altitude = float(layout.get("Altitude", 0) or 0)


def fill_from_layout(fill, layout) -> None:
    """set the PatchFill fields from a PlacementPatchLayout (config dataclass)"""
    fill_from_dict(fill, {k: getattr(layout, k, None) for k in (
        "ItemCount", "ItemSpacing", "FillDir", "FillAlign", "FillOffsetU", "FillOffsetV", "NormedPos", "Altitude")})


# -----------------------------
# polylines
# -----------------------------
class Polyline:
    """points with arc length lookup"""

    def __init__(self, points: Iterable[Sequence[float]]):
        pts: list[Vector] = []
        for p in points:
            v = Vector(p)
            if not pts or (v - pts[-1]).length > 1e-9:   # drop duplicate points (zero length segments)
                pts.append(v)
        self.points = pts
        self.cumulative = [0.0]
        for a, b in zip(pts, pts[1:]):
            self.cumulative.append(self.cumulative[-1] + (b - a).length)

    @property
    def length(self) -> float:
        return self.cumulative[-1]

    def _segment(self, s: float) -> tuple[int, float]:
        """segment index and factor at arc length s (clamped)"""
        n = len(self.points)
        if n < 2:
            return 0, 0.0
        s = min(max(s, 0.0), self.length)
        lo, hi = 0, n - 2
        while lo < hi:   # last segment whose start <= s
            mid = (lo + hi + 1) // 2
            if self.cumulative[mid] <= s:
                lo = mid
            else:
                hi = mid - 1
        seg_len = self.cumulative[lo + 1] - self.cumulative[lo]
        return lo, (s - self.cumulative[lo]) / seg_len if seg_len > 0 else 0.0

    def point_at(self, s: float) -> Vector:
        if len(self.points) < 2:
            return self.points[0].copy() if self.points else Vector()
        i, f = self._segment(s)
        return self.points[i].lerp(self.points[i + 1], f)

    def tangent_at(self, s: float) -> Vector:
        if len(self.points) < 2:
            return Vector((0.0, 1.0, 0.0))
        i, _f = self._segment(s)
        return (self.points[i + 1] - self.points[i]).normalized()

    def closest_point(self, p: Vector) -> Vector:
        """nearest point on the polyline"""
        from mathutils.geometry import intersect_point_line
        if len(self.points) < 2:
            return self.points[0].copy() if self.points else Vector(p)
        best, best_d = None, None
        for a, b in zip(self.points, self.points[1:]):
            q, f = intersect_point_line(p, a, b)
            q = a if f <= 0 else (b if f >= 1 else q)
            d = (q - p).length_squared
            if best_d is None or d < best_d:
                best, best_d = q, d
        return best.copy()

    def at_fraction(self, t: float) -> tuple[Vector, Vector]:
        s = t * self.length
        return self.point_at(s), self.tangent_at(s)


def _world_matrix(obj: bpy.types.Object) -> Matrix:
    """world matrix from location/rotation/scale + parents (matrix_world can be stale)"""
    m = obj.matrix_basis.copy()
    if obj.parent is not None:
        m = _world_matrix(obj.parent) @ obj.matrix_parent_inverse @ m
    return m


def curve_polylines(obj: bpy.types.Object, depsgraph=None) -> list[list[Vector]]:
    """world space centre lines of a curve object, one polyline per spline (Bezier splines sampled with the
    curve's resolution). Read from the splines, so bevel/extrude don't matter; modifiers are not applied."""
    from mathutils.geometry import interpolate_bezier

    mw = _world_matrix(obj)
    lines: list[list[Vector]] = []
    for spline in obj.data.splines:
        pts: list[Vector] = []
        if spline.type == 'BEZIER':
            bps = list(spline.bezier_points)
            res = max(1, spline.resolution_u)
            pairs = list(zip(bps, bps[1:]))
            if spline.use_cyclic_u and len(bps) > 1:
                pairs.append((bps[-1], bps[0]))
            for i, (p0, p1) in enumerate(pairs):
                seg = interpolate_bezier(p0.co, p0.handle_right, p1.handle_left, p1.co, res + 1)
                pts += seg if i == 0 else seg[1:]
            if len(bps) == 1:
                pts = [bps[0].co.copy()]
        else:   # POLY / NURBS: control points (NURBS approximated by its control polygon)
            pts = [p.co.xyz for p in spline.points]
            if spline.use_cyclic_u and len(pts) > 2:
                pts.append(pts[0].copy())
        if len(pts) > 1:
            lines.append([mw @ Vector(p) for p in pts])
    return lines


# -----------------------------
# sampling
# -----------------------------
# length tolerance of our own sampling (curve sources): a curve drawn 32 m long measures 31.99999 m in float32 and
# must still get 32 / 4 = 8 cells. A preview of the game's behaviour passes tolerance=0 (game: 15.999997 m / 16 -> none)
OWN_TOLERANCE = 1e-3


def fill_positions(fill, length: float, tolerance: float = 0.0) -> list[float]:
    """positions (0..length) along the fill axis"""
    spacing = max(float(fill.itemSpacing), 0.0)
    align = fill.fillAlignment
    auto = fill.autoItemCount or int(fill.itemCount) <= 0

    if auto and spacing > 0.0:
        cells = int(math.floor((length + tolerance) / spacing))
        if cells <= 0:
            return []
        rest = max(0.0, length - cells * spacing)
        start = {'FRONT': 0.0, 'BACK': rest}.get(align, rest * 0.5) + spacing * 0.5
        return [start + spacing * i for i in range(cells)]

    count = 1 if auto else int(fill.itemCount)
    if spacing <= 0.0:
        # no spacing: spread evenly, each item centred in its cell
        if count == 1:
            return [{'FRONT': 0.0, 'BACK': length}.get(align, length * 0.5)]
        cell = length / count
        return [cell * (i + 0.5) for i in range(count)]

    span = spacing * (count - 1)
    start = {'FRONT': 0.0, 'BACK': length - span}.get(align, (length - span) * 0.5)
    return [start + spacing * i for i in range(count)]


def _frame(right: Vector, forward: Vector, up_hint: Vector) -> tuple[Vector, Vector, Vector]:
    """orthonormal right/forward/up from a forward direction and a right (or, if degenerate, an up) hint"""
    forward = forward.normalized() if forward.length > 1e-9 else Vector((0.0, 1.0, 0.0))
    right = right - forward * right.dot(forward)
    if right.length < 1e-6:
        right = forward.cross(up_hint)
        if right.length < 1e-6:
            right = forward.orthogonal()
    right.normalize()
    up = right.cross(forward).normalized()
    return right, forward, up


def sample_patch_fill(fill, edge_a: Sequence[Sequence[float]],
                      edge_b: Sequence[Sequence[float]] | None = None,
                      up_hint: Vector = Vector((0.0, 0.0, 1.0)), tolerance: float = 0.0) -> list[Matrix]:
    """world matrices of the points the fill puts on the patch edge A (+ edge B), see the module doc"""
    a = Polyline(edge_a)
    b = Polyline(edge_b) if edge_b else None
    if a.length <= 0.0:
        return []

    def frame_at(t: float, u: float, u_offset: float) -> Matrix:
        pa, ta = a.at_fraction(t)
        if b is not None and b.length > 0.0:
            pb, tb = b.at_fraction(t)
            across = pb - pa
            forward = ta + tb if (ta + tb).length > 1e-6 else ta
        else:
            pb, across, forward = pa, Vector(), ta
        right, forward, up = _frame(across, forward, up_hint)
        pos = pa.lerp(pb, u) + right * u_offset + up * float(fill.altitude)
        m = Matrix.Identity(4)
        m.col[0][:3], m.col[1][:3], m.col[2][:3], m.col[3][:3] = right, forward, up, pos
        return m

    def width_at(t: float) -> float:
        if b is None:
            return 0.0
        return (b.at_fraction(t)[0] - a.at_fraction(t)[0]).length

    u = min(max(float(fill.normedPos), 0.0), 1.0)
    matrices: list[Matrix] = []
    eps = 1e-4
    if fill.fillDirection == 'FRONT/BACK':
        length = a.length
        for s in fill_positions(fill, length, tolerance):
            s += float(fill.fillOffsetV)
            if -eps <= s <= length + eps:
                matrices.append(frame_at(min(max(s, 0.0), length) / length, u, float(fill.fillOffsetU)))
    else:
        t = u
        width = width_at(t)
        for s in fill_positions(fill, width, tolerance):
            s += float(fill.fillOffsetU)
            if -eps <= s <= width + eps:
                frac = s / width if width > 0.0 else 0.0
                m = frame_at(t, frac, 0.0)
                m.col[3][:3] = Vector(m.col[3][:3]) + Vector(m.col[1][:3]) * float(fill.fillOffsetV)
                matrices.append(m)
    return matrices
