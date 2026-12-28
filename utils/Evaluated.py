"""What Blender makes of an object: position after constraints, curve lines and points after modifiers / geometry nodes.

The fbx exporter writes evaluated objects, everything else of an item (attachment points, patches, origin, pivots,
magnets) is read here so it matches. Objects without constraints / modifiers are read from their own values as before:
no depsgraph needed, and right while the export moves the item around.

Blender only evaluates what the view layer shows: helpers in an excluded collection or one disabled in viewports have no
evaluated copy, or one without geometry when something visible refers to them. Inside ``offscreen_evaluation()`` (config generation) those are
linked into a temporary scene; the ui never does that, it shows the unmodified object and evaluation_hint().
"""
from __future__ import annotations

from typing import Callable

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from . import ObjectLookups

NOT_EVALUATED = ("its collection is excluded or disabled in viewports: previewed without modifiers and constraints "
                 "(the export includes them)")
DISABLED = "disabled in viewports: its modifiers and constraints are ignored, also in the export"
NO_LINE = ("its modifiers leave no curve or edges to follow, the unmodified curve is used. Points and instances: use "
           "the source Generated Points")
NO_PARTICLES = "its collection is excluded or disabled in viewports: no particles in the preview (the export includes them)"
PARTICLES_DISABLED = "disabled in viewports: its particles are ignored, also in the export"
BEVELED = "bevel / extrude with modifiers has no centre line, the unmodified curve is used: set bevel and extrude to 0"
NO_POINTS = "its geometry nodes make no points or instances"

Lines = list[list[Vector]]


# -----------------------------
# reading evaluated objects
# -----------------------------
class _Offscreen:
    """temporary scene for objects the view layer does not evaluate; they stay linked until the end (linking and
    unlinking rebuilds the dependency graph of every scene)"""

    def __init__(self, candidates: Callable | None):
        self.candidates = candidates
        self.scene = None
        self.problems: list[tuple[str, str]] = []
        self.lines: dict[int, tuple[Lines, str | None]] = {}
        self.points: dict[int, list[Matrix]] = {}

    def read(self, obj: bpy.types.Object, fn: Callable):
        if self.scene is None:
            self.scene = bpy.data.scenes.new("TM_EVALUATE")
            self.scene.frame_current = bpy.context.scene.frame_current
        linked = self.scene.collection.objects
        wanted = [obj]
        if self.candidates is not None:     # all at once, see the class doc
            wanted += [o for o in self.candidates() if not o.visible_get()]
            self.candidates = None
        for o in wanted:
            if linked.get(o.name) != o:
                linked.link(o)
        ObjectLookups.changed()
        layer = self.scene.view_layers[0]
        layer.update()
        return _try_read(obj, fn, layer.depsgraph)

    def remove(self) -> None:
        if self.scene is not None:
            bpy.data.scenes.remove(self.scene)
            ObjectLookups.changed()


_offscreen: _Offscreen | None = None


class offscreen_evaluation:
    """``with offscreen_evaluation(candidates) as problems:`` objects outside the view layer are evaluated too.
    Nothing may change the scene inside (results are kept until the end). candidates: () -> objects that will be
    asked for. problems: [(object name, reason)] of objects whose modifiers / constraints could not be used"""

    def __init__(self, candidates: Callable | None = None):
        self.candidates = candidates

    def __enter__(self) -> list[tuple[str, str]]:
        global _offscreen
        self.outer, _offscreen = _offscreen, _Offscreen(self.candidates)
        return _offscreen.problems

    def __exit__(self, *exc):
        global _offscreen
        inner, _offscreen = _offscreen, self.outer
        inner.remove()
        return False


def _problem(obj: bpy.types.Object, reason: str) -> None:
    if _offscreen is not None and (obj.name, reason) not in _offscreen.problems:
        _offscreen.problems.append((obj.name, reason))


def _try_read(obj: bpy.types.Object, fn: Callable, depsgraph):
    ev = obj.evaluated_get(depsgraph)
    if not ev.is_evaluated:
        return None
    try:
        return fn(ev, depsgraph)
    except TypeError:       # evaluated_geometry(): only its transform is evaluated
        return None


def read_evaluated(obj: bpy.types.Object, fn: Callable, geometry: bool = False):
    """fn(evaluated object, depsgraph), None if Blender does not evaluate the object. fn must return plain data.
    geometry: fn reads more than the transform, which can be missing or outdated for an object that is not visible"""
    result = None
    if _offscreen is None or not geometry or obj.visible_get():
        result = _try_read(obj, fn, bpy.context.evaluated_depsgraph_get())
    if result is None and _offscreen is not None:
        result = _offscreen.read(obj, fn)
        if result is None:
            _problem(obj, DISABLED)
    return result


# -----------------------------
# position
# -----------------------------
def has_active_constraints(obj: bpy.types.Object) -> bool:
    return any(not c.mute and c.influence > 0.0 for c in obj.constraints)


def is_placed_by_evaluation(obj: bpy.types.Object) -> bool:
    """location / rotation / scale of the object and its parents don't tell where it is"""
    while obj is not None:
        if has_active_constraints(obj):
            return True
        parent = obj.parent
        if parent is not None and (obj.parent_type in {'BONE', 'VERTEX', 'VERTEX_3'}
                                   or (parent.type == 'CURVE' and parent.data.use_path)):
            return True
        obj = parent
    return False


def _own_world(obj: bpy.types.Object) -> Matrix:
    matrix = obj.matrix_basis.copy()
    if obj.parent is not None:
        matrix = _own_world(obj.parent) @ obj.matrix_parent_inverse @ matrix
    return matrix


def world_matrix(obj: bpy.types.Object) -> Matrix:
    """current world matrix: from location / rotation / scale of the object and its parents (matrix_world can be stale),
    evaluated when constraints, bones, vertices or a path place it"""
    if is_placed_by_evaluation(obj):
        matrix = read_evaluated(obj, lambda ev, _: ev.matrix_world.copy())
        if matrix is not None:
            return matrix
    return _own_world(obj)


def parent_matrix(obj: bpy.types.Object) -> Matrix:
    """what the parent does to the object: world = parent_matrix @ matrix_basis (without constraints)"""
    if obj.parent is None:
        return Matrix.Identity(4)
    if is_placed_by_evaluation(obj):
        # matrix_local = parent^-1 @ world, both with constraints: the parent part is left (bones, vertices, paths too)
        matrix = read_evaluated(obj, lambda ev, _: ev.matrix_world @ ev.matrix_local.inverted_safe())
        if matrix is not None:
            return matrix @ obj.matrix_parent_inverse
    return _own_world(obj.parent) @ obj.matrix_parent_inverse


# -----------------------------
# curve lines
# -----------------------------
def is_shaped_by_evaluation(obj: bpy.types.Object) -> bool:
    """modifiers (shown in the viewport, like in the fbx) or shape keys change the geometry"""
    return any(m.show_viewport for m in obj.modifiers) or getattr(obj.data, "shape_keys", None) is not None


def _attribute(curves, name: str, index: int, default, field: str = "value"):
    attribute = curves.attributes.get(name)
    return getattr(attribute.data[index], field) if attribute is not None else default


def _catmull_rom(pts: list[Vector], cyclic: bool, resolution: int) -> list[Vector]:
    n = len(pts)
    if n < 3:
        return pts
    out = []
    for i in range(n if cyclic else n - 1):
        a, b, c, d = (pts[(i + k) % n] if cyclic else pts[min(max(i + k, 0), n - 1)] for k in (-1, 0, 1, 2))
        for step in range(resolution):
            t = step / resolution
            out.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t
                              + (3 * b - a - 3 * c + d) * t * t * t))
    out.append(pts[0].copy() if cyclic else pts[-1].copy())
    return out


def _curves_lines(curves) -> Lines:
    """one polyline per curve; NURBS by their control points, like PatchFill.curve_polylines"""
    from mathutils.geometry import interpolate_bezier
    CATMULL_ROM, BEZIER = 0, 2
    lines = []
    for c in curves.curves:
        first, count = c.first_point_index, c.points_length
        pts = [Vector(curves.points[first + i].position) for i in range(count)]
        kind = _attribute(curves, "curve_type", c.index, CATMULL_ROM)
        cyclic = bool(_attribute(curves, "cyclic", c.index, False))
        resolution = max(1, _attribute(curves, "resolution", c.index, 12))
        if kind == BEZIER and count > 1:
            line = [pts[0]]
            for i in range(count if cyclic else count - 1):
                j = (i + 1) % count
                right = Vector(_attribute(curves, "handle_right", first + i, pts[i], "vector"))
                left = Vector(_attribute(curves, "handle_left", first + j, pts[j], "vector"))
                line += interpolate_bezier(pts[i], right, left, pts[j], resolution + 1)[1:]
            pts = line
        elif kind == CATMULL_ROM:
            pts = _catmull_rom(pts, cyclic, resolution)
        elif cyclic and count > 2:
            pts.append(pts[0].copy())
        if len(pts) > 1:
            lines.append(pts)
    return lines


def _edge_lines(mesh) -> Lines:
    """chains of the edges without faces (Array, Mirror, Curve, ... turn a curve into edges). A chain starts at its first
    vertex, so it keeps the direction of the curve; vertices with more than two edges end chains"""
    neighbours: dict[int, list[int]] = {}
    for e in mesh.edges:
        if e.is_loose:
            a, b = e.vertices
            neighbours.setdefault(a, []).append(b)
            neighbours.setdefault(b, []).append(a)
    used: set[frozenset] = set()
    chains = []

    def follow(start: int, second: int) -> None:
        chain = [start]
        previous, current = start, second
        while True:
            used.add(frozenset((previous, current)))
            chain.append(current)
            if current == start or len(neighbours[current]) != 2:
                break
            following = next((n for n in neighbours[current] if frozenset((current, n)) not in used), None)
            if following is None:
                break
            previous, current = current, following
        chains.append(chain)

    ends = sorted(v for v, n in neighbours.items() if len(n) != 2)
    for v in ends + sorted(neighbours):         # open chains first, what is left are closed ones
        for n in sorted(neighbours[v]):
            if frozenset((v, n)) not in used:
                follow(v, n)
    return [[mesh.vertices[i].co.copy() for i in chain] for chain in sorted(chains)]


def _read_lines(ev, _depsgraph) -> tuple[Lines, bool]:
    geometry = ev.evaluated_geometry()
    lines = _curves_lines(geometry.curves) if geometry.curves is not None else []
    if geometry.mesh is not None:
        lines += _edge_lines(geometry.mesh)
    return lines, ev.data.bevel_depth > 0.0 or ev.data.extrude > 0.0 or ev.data.bevel_mode == 'OBJECT'


# results for the ui, which redraws often; cleared with the matrix cache of Attachments on every depsgraph update
_ui_lines: dict[int, tuple[Lines, str | None]] = {}
_ui_points: dict[int, list[Matrix]] = {}


def clear_cache() -> None:
    _ui_lines.clear()
    _ui_points.clear()


def _modified_lines(obj: bpy.types.Object) -> tuple[Lines, str | None]:
    """(lines in object space, None) or ([], why the unmodified curve has to do)"""
    cache = _offscreen.lines if _offscreen is not None else _ui_lines
    key = obj.as_pointer()
    if key not in cache:
        read = read_evaluated(obj, _read_lines, geometry=True)
        if read is None:
            cache[key] = [], DISABLED if obj.hide_viewport else NOT_EVALUATED
        else:
            lines, beveled = read
            cache[key] = lines, None if lines else BEVELED if beveled else NO_LINE
    lines, problem = cache[key]
    if problem in (BEVELED, NO_LINE):
        _problem(obj, problem)
    return lines, problem


def modified_curve_lines(obj: bpy.types.Object) -> Lines | None:
    """lines of a curve object after its modifiers in object space, None: use its splines (nothing modifies them, or the
    result has no lines: evaluation_hint tells why)"""
    if not is_shaped_by_evaluation(obj):
        return None
    return _modified_lines(obj)[0] or None


# -----------------------------
# generated points
# -----------------------------
def has_geometry_nodes(obj: bpy.types.Object) -> bool:
    return any(m.type == 'NODES' for m in obj.modifiers)


def _read_points(ev, _depsgraph) -> list[Matrix]:
    geometry = ev.evaluated_geometry()
    instances = geometry.instances_pointcloud()
    if instances is not None and len(instances.points):
        return [Matrix(d.value) for d in instances.attributes["instance_transform"].data]
    cloud = geometry.pointcloud
    if cloud is None:
        return []
    rotation = cloud.attributes.get("rotation")
    if rotation is not None and rotation.data_type not in ('QUATERNION', 'FLOAT_VECTOR'):
        rotation = None
    matrices = []
    for i, point in enumerate(cloud.points):
        turn = Quaternion()
        if rotation is not None and rotation.data_type == 'QUATERNION':
            turn = Quaternion(tuple(rotation.data[i].value))
        elif rotation is not None:
            turn = Euler(tuple(rotation.data[i].vector)).to_quaternion()
        matrices.append(Matrix.LocRotScale(Vector(point.co), turn, None))
    return matrices


def generated_points(obj: bpy.types.Object) -> list[Matrix]:
    """world matrices of what the geometry nodes of the object make: its instances (one point each, whatever is
    instanced), without instances its points, turned by a point attribute "rotation" if there is one"""
    cache = _offscreen.points if _offscreen is not None else _ui_points
    key = obj.as_pointer()
    if key not in cache:
        read = read_evaluated(obj, _read_points, geometry=True)
        if read == []:
            _problem(obj, NO_POINTS)
        cache[key] = read or []
    points = cache[key]
    world = world_matrix(obj)
    return [world @ m for m in points]


# -----------------------------
# ui
# -----------------------------
def evaluation_hint(obj: bpy.types.Object | None, points: bool = False) -> str | None:
    """why modifiers / constraints of a helper are not (all) used, None: they are. points: a Generated Points source"""
    if obj is None:
        return None
    shaped = obj.type in ('CURVE', 'MESH', 'CURVES', 'POINTCLOUD') and is_shaped_by_evaluation(obj)
    if not (shaped or points or is_placed_by_evaluation(obj)):
        return None
    missing = DISABLED if obj.hide_viewport else NOT_EVALUATED
    if points and not generated_points(obj):
        return NO_POINTS if read_evaluated(obj, _read_points, geometry=True) is not None else missing
    if shaped and obj.type == 'CURVE' and not points and (problem := _modified_lines(obj)[1]):
        return problem
    if is_placed_by_evaluation(obj) and read_evaluated(obj, lambda ev, _: True) is None:
        return missing
    return None
