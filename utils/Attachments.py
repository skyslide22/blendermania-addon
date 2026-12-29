from __future__ import annotations

import math
import os

import bpy
from mathutils import Matrix, Vector

from ..properties.PropertyIdentifiers import CollectionProp, ObjectProp
from ..properties.AttachmentProperties import (
    SOURCE_COLLECTION, SOURCE_EMPTY, SOURCE_PARTICLES, SOURCE_CURVE, SOURCE_VERTEX_GROUP, SOURCE_GENERATED, LINE_SOURCES,
    ORIENT_PATCH, ORIENT_ALWAYS_UP, ORIENT_TOWARD_REFERENCE, ORIENT_WORLD_DIR, ORIENT_OWN,
    ATTACHMENT_KEY_TYPE,
    ATTACHMENT_KEY_SLOT,
    ATTACHMENT_KEY_PILOT_SLOT,
    get_attachment_option_dicts,
    get_podium_slots,
    format_attachment_slot,
    ATTACHMENT_PODIUM_REQUIRED_SLOTS,
)
from .FunctionsV2 import (
    fresh_world_matrix,
    get_offset_from_item_origin,
    get_parent_collection,
    is_collection_ignored,
    is_collection_instance,
    is_group_collection,
    is_particle_fx_node,
    is_variant_collection,
)
from . import Evaluated
from .ItemsExportV2Models import VariantAttachmentConfig, PatchAttachmentConfig, Vec3
from .Variants import VariantResolver
from .PatchFill import OWN_TOLERANCE, Polyline, curve_polylines, fill_axis_lengths, fill_spacing, sample_patch_fill
from .Constants import ADDON_ITEM_FILEPATH_LAMP, ADDON_ITEM_FILEPATH_SPECTATOR, ADDON_ITEM_FILEPATH_CAR_TRACKMANIA2020_STADIUM


# -----------------------------
# slot owners
# -----------------------------
# Attachment slots live on the item collection and on its variant collections (CollectionProp.ATTACHMENT_SLOTS).
# Their sources reference objects / collections anywhere; helper objects are kept in the _attachments_ storage
# collection (never exported, may hold containers).
def get_slots(col: bpy.types.Collection | None):
    """slot list of a collection, None if it has none"""
    props = getattr(col, CollectionProp.ATTACHMENT_SLOTS, None) if col is not None else None
    return props.slots if props is not None else None

def get_slot_owners(item: bpy.types.Collection) -> list[bpy.types.Collection]:
    """collections whose slots belong to the item: the item and its variant collections"""
    owners = [item]
    owners += [c for c in item.children if is_variant_collection(c) and not is_collection_ignored(c)]
    return owners

def get_slot_owner(col: bpy.types.Collection | None, scene=None) -> bpy.types.Collection | None:
    """the collection whose slots are shown for col: col itself if it is a variant / item, else the nearest variant
    or item above it (containers, moving groups, the _attachments_ storage and everything inside it)"""
    scene = scene or bpy.context.scene
    seen: set[str] = set()
    while col is not None and col.name not in seen:
        seen.add(col.name)
        if is_variant_collection(col) or not is_group_collection(col):
            return col
        col = get_parent_collection(col, scene)
    return None


# -----------------------------
# sources
# -----------------------------
def _is_point_empty(o: bpy.types.Object) -> bool:
    return (o.type == 'EMPTY' and not is_collection_instance(o) and not is_particle_fx_node(o)
            and not getattr(o, ObjectProp.IGNORE, False))

def _collection_points(col: bpy.types.Collection) -> list[Matrix]:
    """every empty in the collection, nested collections (containers) included, sorted by name"""
    empties = {o.name: o for o in col.all_objects if _is_point_empty(o)}
    return [fresh_world_matrix(empties[n]) for n in sorted(empties)]

def _particle_points(source, depsgraph) -> list[Matrix]:
    obj = source.object
    if obj is None or not obj.particle_systems:
        return []
    wanted = source.particle_system.strip()

    def read(obj_eval, graph) -> list[Matrix]:
        return [m for psys in obj_eval.particle_systems if not wanted or psys.name == wanted
                for m in _particle_matrices(obj_eval, psys, graph)]

    obj_eval = obj.evaluated_get(depsgraph)
    matrices = read(obj_eval, depsgraph) if obj_eval.is_evaluated else []
    if not matrices and not obj.visible_get():      # particles of a helper that is not in the view layer
        matrices = Evaluated.read_evaluated(obj, read, geometry=True) or []
    if source.ignore_rotation:
        rot = fresh_world_matrix(obj).to_quaternion().to_matrix().to_4x4()
        matrices = [Matrix.Translation(m.to_translation()) @ rot for m in matrices]
    return matrices

_UP = Vector((0.0, 0.0, 1.0))

def _horizontal(v: Vector) -> Vector | None:
    h = Vector((v.x, v.y, 0.0))
    return h.normalized() if h.length > 1e-6 else None

def _toward(loc: Vector, refs: list, tilt: bool = False) -> Vector | None:
    """direction from loc to the nearest point of the reference polylines: horizontal, or 3D with tilt"""
    if not refs:
        return None
    nearest = min((r.closest_point(loc) for r in refs), key=lambda q: (q - loc).length_squared)
    if tilt:
        d = nearest - loc
        return d.normalized() if d.length > 1e-6 else None
    return _horizontal(nearest - loc)

def _facing_rotation(forward: Vector) -> Matrix:
    """rotation with Y = forward (any direction) and Z as close to world up as possible (no roll)"""
    right = forward.cross(_UP)
    if right.length < 1e-6:                 # straight up/down: keep world X as right
        right = Vector((1.0, 0.0, 0.0))
    right.normalize()
    up = right.cross(forward).normalized()
    return Matrix((right, forward, up)).transposed().to_4x4()

def _orient(m: Matrix, source, refs: list | None = None) -> Matrix:
    """the sampled patch frame (X across toward the reference, Y along, Z up) -> the source's orientation.
    Toward Reference faces the nearest point of the reference curve (refs), like point sources: the patch frame's X
    only points at the point at the same position along the reference, which is off when the curves differ"""
    x, y, z = (Vector(m.col[i][:3]) for i in range(3))
    mode = source.orientation
    if mode == ORIENT_PATCH:
        right, forward, up = x, y, z
    elif mode == ORIENT_ALWAYS_UP:
        forward = _horizontal(y) or Vector((0.0, 1.0, 0.0))
        up = _UP.copy()
        right = forward.cross(up).normalized()
    else:
        # the attached item's front is -Y (game forward +Z): it faces the reference / the world direction
        tilt = mode == ORIENT_TOWARD_REFERENCE and source.tilt_to_reference
        if mode == ORIENT_TOWARD_REFERENCE:
            facing = _toward(m.to_translation(), refs, tilt)
        else:
            facing = _horizontal(Vector(source.world_dir))
        facing = facing or _horizontal(x) or Vector((0.0, -1.0, 0.0))
        forward = -facing
        up = _UP.copy()
        right = forward.cross(up).normalized() if not tilt else None
    rot = (_facing_rotation(forward) if right is None
           else Matrix((right, forward, up)).transposed().to_4x4())   # columns = axes
    if source.yaw_offset:
        rot = rot @ Matrix.Rotation(source.yaw_offset, 4, 'Z')
    return Matrix.Translation(m.to_translation()) @ rot

def _orient_points(matrices: list[Matrix], source) -> list[Matrix]:
    """orientation of point sources (collection / empty / particles / generated): own rotation, levelled, toward the nearest point
    of the reference curve or a world direction; then the yaw offset"""
    mode = source.point_orientation
    if mode == ORIENT_OWN and not source.yaw_offset:
        return matrices
    refs = [Polyline(l) for l in _reference_lines(source)] if mode == ORIENT_TOWARD_REFERENCE else []
    yaw = Matrix.Rotation(source.yaw_offset, 4, 'Z') if source.yaw_offset else None
    out = []
    for m in matrices:
        loc = m.to_translation()
        rot = m.to_quaternion().to_matrix().to_4x4()
        own_forward = Vector(rot.col[1][:3])
        # facing modes: the attached item's front is -Y (game forward +Z), so +Y points away from the target
        forward = None
        tilt = mode == ORIENT_TOWARD_REFERENCE and source.tilt_to_reference
        if mode == ORIENT_ALWAYS_UP:
            forward = _horizontal(own_forward)
        elif mode == ORIENT_TOWARD_REFERENCE:
            facing = _toward(loc, refs, tilt)
            forward = -facing if facing is not None else None
        elif mode == ORIENT_WORLD_DIR:
            facing = _horizontal(Vector(source.world_dir))
            forward = -facing if facing is not None else None
        if mode != ORIENT_OWN:
            forward = forward or _horizontal(own_forward) or Vector((0.0, 1.0, 0.0))
            if tilt:
                rot = _facing_rotation(forward)
            else:
                right = forward.cross(_UP).normalized()
                rot = Matrix((right, forward, _UP)).transposed().to_4x4()
        if yaw is not None:
            rot = rot @ yaw
        out.append(Matrix.Translation(loc) @ rot)
    return out

def _fill_line(source) -> LineSource | None:
    """the curve or vertex group a LINE_SOURCES source is filled along"""
    if source.kind == SOURCE_VERTEX_GROUP:
        return _line_source(source.mesh, source.vertex_group)
    return _line_source(source.curve, "") if source.kind == SOURCE_CURVE else None

def _reference_line(source) -> LineSource | None:
    return _line_source(source.reference, source.reference_vertex_group)

def _reference_lines(source) -> list[list[Vector]]:
    reference = _reference_line(source)
    return [line.points for line in _source_lines(reference)] if reference is not None else []

def _is_closed(points: list[Vector]) -> bool:
    return len(points) > 2 and (points[0] - points[-1]).length < 1e-5

def _surface_ups(line: Evaluated.GroupLine) -> list[Vector]:
    """up per segment of Polyline(line.points): the normal of the surface the line runs on. At the border of a solid
    (top and side face) that is the most horizontal face, followed along the line so that it does not jump to the side
    in a steep banking. World up without faces"""
    faces, last = [], None
    for i, p in enumerate(line.points):
        if last is None or (p - last).length > 1e-9:    # the points Polyline keeps
            if last is not None:
                faces.append(line.faces[i - 1])
            last = p
    clearest = max(((round(abs(n.z), 3), n.z, -i) for i, normals in enumerate(faces) for n in normals), default=None)
    if clearest is None:
        return [_UP.copy() for _ in faces]
    start = -clearest[2]
    first = max(faces[start], key=lambda n: (round(abs(n.z), 3), n.z))
    ups: list[Vector] = [first] * len(faces)
    for order in (range(start, len(faces)), range(start - 1, -1, -1)):
        previous = ups[start]
        for i in order:
            if faces[i]:
                nearest = max(faces[i], key=previous.dot)
                # both sides of a line on a bent surface, not the side of a solid
                previous = sum((n for n in faces[i] if n.dot(nearest) > 0.7), Vector()).normalized()
            ups[i] = previous
    return ups

def _paired_reference(points: list[Vector], refs: list[list[Vector]]) -> list[Vector] | None:
    """the reference line nearest to a line, run alongside it (vertex groups have no order: neither of their lines nor
    of the points in one); a closed one starts next to the start of the line"""
    line = Polyline(points)
    fractions = [i / 7 for i in range(8)]
    targets = [line.point_at(line.length * f) for f in fractions]
    best, best_distance = None, 0.0
    for ref in refs:
        if _is_closed(ref):
            start = min(range(len(ref) - 1), key=lambda i: (ref[i] - points[0]).length)
            ref = ref[start:-1] + ref[:start + 1]
        for candidate in (ref, ref[::-1]):
            other = Polyline(candidate)
            distance = sum((other.point_at(other.length * f) - t).length for f, t in zip(fractions, targets))
            if best is None or distance < best_distance - 1e-6:
                best, best_distance = candidate, distance
    return best

def _directed(lines: list[Evaluated.GroupLine], refs: list[list[Vector]], reverse: bool) -> list[Evaluated.GroupLine]:
    """gives lines of a vertex group a direction: reference on the right (seen from up), else closed ones
    counterclockwise and open ones like the first"""
    out: list[Evaluated.GroupLine] = []
    along = None
    for line in lines:
        polyline = Polyline(line.points)
        if polyline.length <= 0.0:
            continue
        points, ups = polyline.points, _surface_ups(line)
        segments = list(zip(points, points[1:], ups))
        ref = _paired_reference(points, refs)
        if ref is not None:
            opposite = Polyline(ref)
            side = 0.0
            for i, (p, q, up) in enumerate(segments):
                middle = (polyline.cumulative[i] + polyline.cumulative[i + 1]) / 2
                across = opposite.point_at(middle / polyline.length * opposite.length) - (p + q) / 2
                side += across.cross(q - p).dot(up)
        elif _is_closed(points):
            side = sum((p - points[0]).cross(q - points[0]).dot(up) for p, q, up in segments)
        else:
            direction = points[-1] - points[0]
            along = along or direction
            side = direction.dot(along)
        out.append(_turned(line) if (side < 0.0) != reverse else line)
    return out

def _filled_lines(source) -> list[tuple[list[Vector], list[Vector] | None, list[Vector] | None]]:
    """(line, its reference line, up per segment) for every line a LINE_SOURCES source fills; no ups for curves"""
    own = _fill_line(source)
    if own is None:
        return []
    lines, refs = _source_lines(own), _reference_lines(source)
    is_group = own[0].type == 'MESH'
    if is_group:
        lines = _directed(lines, refs, source.reverse)
    if is_group or (source.reference is not None and source.reference.type == 'MESH'):
        paired = [_paired_reference(line.points, refs) for line in lines]
    else:       # two curves: by the order of their splines
        paired = [refs[i] if i < len(refs) else (refs[0] if refs else None) for i in range(len(lines))]
    return [(line.points, ref, _surface_ups(line) if is_group else None) for line, ref in zip(lines, paired)]

def _line_points(source) -> list[Matrix]:
    ref_lines = [Polyline(l) for l in _reference_lines(source)] if source.orientation == ORIENT_TOWARD_REFERENCE else []
    return [_orient(m, source, ref_lines) for line, ref, ups in _filled_lines(source)
            for m in sample_patch_fill(source.fill, line, ref, tolerance=OWN_TOLERANCE, ups=ups)]

def source_used_spacings(source) -> list[float | None]:
    """LINE_SOURCES: the spacing each line really gets (fitted spacing modes), for the ui label"""
    return [fill_spacing(source.fill, length, OWN_TOLERANCE) for line, ref, _ups in _filled_lines(source)
            for length in fill_axis_lengths(source.fill, [line], [ref] if ref is not None else [])]

def get_source_matrices(source, depsgraph=None) -> list[Matrix]:
    """world matrices of the points of one source"""
    kind = source.kind
    if kind in LINE_SOURCES:
        return _line_points(source)
    if kind == SOURCE_COLLECTION:
        points = _collection_points(source.collection) if source.collection is not None else []
    elif kind == SOURCE_EMPTY:
        e = source.empty
        points = [fresh_world_matrix(e)] if e is not None and not getattr(e, ObjectProp.IGNORE, False) else []
    elif kind == SOURCE_PARTICLES:
        points = _particle_points(source, depsgraph or bpy.context.evaluated_depsgraph_get())
    elif kind == SOURCE_GENERATED:
        points = Evaluated.generated_points(source.generator) if source.generator is not None else []
    else:
        return []
    return _orient_points(points, source)

def get_slot_matrices(slot, depsgraph=None) -> list[Matrix]:
    """world matrices of all points of a slot, in source order (only particles need the depsgraph: it evaluates the scene)"""
    matrices: list[Matrix] = []
    for source in slot.sources:
        matrices += get_source_matrices(source, depsgraph)
    return matrices

# matrices per slot for the ui and the viewport overlay (they redraw often, particles/curves are costly);
# cleared on every depsgraph update / frame change (AttachmentSlots registers the handlers), keyed by a signature of
# the slot's settings so ui edits that don't trigger a depsgraph update are seen too
_matrix_cache: dict = {}

def _source_signature(s) -> tuple:
    target = source_target(s)
    f = s.fill
    return (s.kind, target.name if target else None, s.particle_system, s.ignore_rotation, s.vertex_group, s.reverse,
            s.reference.name if s.reference else None, s.reference_vertex_group, s.orientation, s.point_orientation,
            tuple(s.world_dir), s.yaw_offset, s.tilt_to_reference,
            f.autoItemCount, f.itemCount, f.itemSpacing, f.fillAlignment, f.fillDirection, f.normedPos,
            f.altitude, f.fillOffsetU, f.fillOffsetV, f.spacingBoundary, f.spacingEndpoints)

def _cached_matrices(key: tuple, read) -> list[Matrix]:
    matrices = _matrix_cache.get(key)
    if matrices is None:
        if len(_matrix_cache) > 512:
            _matrix_cache.clear()
        matrices = _matrix_cache[key] = read()
    return matrices

def get_slot_matrices_cached(slot) -> list[Matrix]:
    key = ("SLOT", slot.as_pointer(), tuple(_source_signature(s) for s in slot.sources))
    return _cached_matrices(key, lambda: get_slot_matrices(slot))

def get_source_matrices_cached(source) -> list[Matrix]:
    return _cached_matrices(("SOURCE", source.as_pointer(), _source_signature(source)), lambda: get_source_matrices(source))

def clear_matrix_cache(depsgraph=None) -> None:
    _matrix_cache.clear()
    Evaluated.clear_cache(depsgraph)

def source_target(source):
    """the referenced object / collection of a source (None: not set)"""
    return {SOURCE_COLLECTION: source.collection, SOURCE_EMPTY: source.empty,
            SOURCE_PARTICLES: source.object, SOURCE_CURVE: source.curve,
            SOURCE_VERTEX_GROUP: source.mesh, SOURCE_GENERATED: source.generator}.get(source.kind)

def is_slot_particle_source(obj: bpy.types.Object) -> bool:
    """the object is the emitter of a Particles source of any slot: a helper, never exported"""
    if not obj.particle_systems:
        return False
    for col in bpy.data.collections:
        slots = get_slots(col)
        if not slots:
            continue
        for slot in slots:
            for source in slot.sources:
                if source.kind == SOURCE_PARTICLES and source.object == obj:
                    return True
    return False


# -----------------------------
# checks
# -----------------------------
def get_slot_warnings(slot) -> list[str]:
    warnings: list[str] = []
    if not get_attachment_option_dicts(slot):
        warnings.append("No options: nothing is ever attached here")
    if not slot.sources:
        warnings.append("No sources: add points")
    for i, source in enumerate(slot.sources):
        if source_target(source) is None:
            warnings.append(f"Source {i + 1}: nothing selected")
            continue
        if (source.kind not in LINE_SOURCES and source.point_orientation == ORIENT_TOWARD_REFERENCE
                and source.reference is None):
            warnings.append(f"Source {i + 1}: Toward Reference needs a reference")
        if (line := _fill_line(source)) is not None:
            warnings += _line_warnings(f"Source {i + 1}", line, several=True)
        if _uses_reference(source) and (line := _reference_line(source)) is not None:
            warnings += _line_warnings(f"Source {i + 1} Reference", line, several=True)
    return warnings

def get_evaluation_hints(objs, generators=()) -> list[str]:
    """ui: helpers whose modifiers / constraints are not (all) used"""
    hints = []
    for obj in dict.fromkeys(objs):
        if hint := Evaluated.evaluation_hint(obj, points=obj in generators):
            hints.append(f"{obj.name}: {hint}")
    return hints

def _particle_hint(source) -> str | None:
    """ui: the emitter has particles, but Blender makes none for the preview"""
    obj = source.object if source.kind == SOURCE_PARTICLES else None
    if obj is None or not obj.particle_systems or obj.visible_get() or get_source_matrices(source):
        return None
    return f"{obj.name}: {Evaluated.PARTICLES_DISABLED if obj.hide_viewport else Evaluated.NO_PARTICLES}"

def get_slot_hints(slot) -> list[str]:
    hints = get_evaluation_hints([o for s in slot.sources for o in source_objects(s)],
                                 [s.generator for s in slot.sources if s.kind == SOURCE_GENERATED])
    lines = [l for s in slot.sources for l in (_fill_line(s), _reference_line(s) if _uses_reference(s) else None)]
    return hints + _group_hints(l[0] for l in lines if l is not None) + [h for s in slot.sources if (h := _particle_hint(s))]

def get_item_attachment_warnings(item_collection: bpy.types.Collection) -> list[str]:
    """a podium consists of separate slots (Type=Podium + PilotSlot/Slot); the item needs at least PilotSlot and Slot 01, 02, 03"""
    pilot: set[int] = set()
    slot_numbers: set[int] = set()
    found = False
    for owner in get_slot_owners(item_collection):
        for slot in get_slots(owner) or ():
            slots = get_podium_slots(slot)
            if slots is None:
                continue
            found = True
            pilot |= slots[0]
            slot_numbers |= slots[1]
    if not found:
        return []

    warnings: list[str] = []
    for key, used in (("PilotSlot", pilot), ("Slot", slot_numbers)):
        missing = [format_attachment_slot(s) for s in ATTACHMENT_PODIUM_REQUIRED_SLOTS if s not in used]
        if missing:
            warnings.append(f"Podium: {key} {', '.join(missing)} missing (01, 02, 03 required)")
    return warnings


# -----------------------------
# config
# -----------------------------
def _iter_instance_occurrences(objs, stack: tuple = ()):
    """(instanced collection, matrix from the collection space to world, instancing empty of the item) for every instance occurrence, nested instances included"""
    for inst in sorted((o for o in objs if is_collection_instance(o)), key=lambda o: o.name):
        for col, to_world in _walk_instance(inst, fresh_world_matrix(inst), stack):
            yield col, to_world, inst

def _walk_instance(inst: bpy.types.Object, inst_world: Matrix, stack: tuple):
    col = inst.instance_collection
    if col.name in stack:   # instance cycle
        return
    to_world = inst_world @ Matrix.Translation(-Vector(col.instance_offset))
    yield col, to_world
    for o in col.all_objects:
        if is_collection_instance(o):
            yield from _walk_instance(o, to_world @ fresh_world_matrix(o), stack + (col.name,))

def get_attachment_helpers(item_collection: bpy.types.Collection, item_objects: list[bpy.types.Object]) -> list[bpy.types.Object]:
    """every object the slots and patches of the item (its variants and the collections it instances) are made from"""
    cols, pending = [item_collection], list(item_objects)
    while pending:
        obj = pending.pop()
        if is_collection_instance(obj) and obj.instance_collection not in cols:
            cols.append(obj.instance_collection)
            pending += obj.instance_collection.all_objects
    helpers = []
    for owner in (o for col in cols for o in get_slot_owners(col)):
        helpers += [o for slot in get_slots(owner) or () for s in slot.sources for o in source_objects(s)]
        helpers += [o for patch in get_patches(owner) or () for o in patch_objects(patch)]
    return list(dict.fromkeys(helpers))

def get_attachment_configs(item_collection: bpy.types.Collection, item_objects: list[bpy.types.Object], variants: VariantResolver | None = None) -> list[VariantAttachmentConfig]:
    """
    one VariantAttachmentConfig per attachment slot (of the item, its variants and the collections it instances), holding all
    points of the slot's sources; a slot of an instanced collection adds its points once per instance.
    Positions/rotations are relative to the item origin (the same origin the fbx is exported with).
    In a variant item a slot of a variant collection (or of an instance inside one) gets that variant.
    """
    offset = get_offset_from_item_origin(item_objects) or [0.0, 0.0, 0.0]
    variants = variants or VariantResolver(item_collection)

    configs: dict[tuple[str, int, str | None], VariantAttachmentConfig] = {}

    def add(owner: bpy.types.Collection, to_world: Matrix, variant: str | None) -> None:
        for index, slot in enumerate(get_slots(owner) or ()):
            matrices = get_slot_matrices(slot)
            if not matrices:
                continue
            key = (owner.name, index, variant)
            config = configs.get(key)
            if config is None:
                config = configs[key] = VariantAttachmentConfig(
                    Layout=int(slot.layout),
                    Options=get_attachment_option_dicts(slot),
                    Variant=variant,
                )
            for world in matrices:
                loc, rot, _scale = (to_world @ world).decompose()
                euler = rot.to_euler('XYZ')
                config.Positions.append(Vec3(loc.x - offset[0], loc.y - offset[1], loc.z - offset[2]))
                config.Rotations.append(Vec3.from_seq([math.degrees(a) for a in euler]))

    identity = Matrix.Identity(4)
    for owner in get_slot_owners(item_collection):
        add(owner, identity, variants.of_collection(owner))
    for inst_col, to_world, inst in _iter_instance_occurrences(item_objects):
        for owner in get_slot_owners(inst_col):
            add(owner, to_world, variants.of_object(inst))

    return list(configs.values())


# -----------------------------
# placement patches
# -----------------------------
def get_patches(col: bpy.types.Collection | None):
    """placement patch list of a collection, None if it has none"""
    props = getattr(col, CollectionProp.ATTACHMENT_SLOTS, None) if col is not None else None
    return props.patches if props is not None else None

def patch_frame(patch, edges=None):
    """frame of a placed item at the middle of the patch (world space) or None:
    (mid point, run direction V, across direction A->B, item up, item front).
    Item up = V x across: vanilla patches (OpenTechRoadStraight/Curve2 dump, 2026-12-21) all give world up with it,
    whichever side of the road they are on. A patch whose edge B lies on the other side of its run direction gives
    up = down: the item is placed upside down there (seen in game 2026-12-21).
    Item front = V turned by the frame yaw (U19) around that up; not verified in game, items with Align To Interior
    may ignore it."""
    edges = edges or get_patch_edges(patch)
    if edges is None:
        return None
    a, b = edges
    # everything from both edges and around the middle, so running the other way gives the same place
    lo, hi = (len(a) - 1) // 2, len(a) // 2
    profiles = get_patch_profiles(patch, edges)
    mid = sum((surface_point([a[i], *(p[i] for p in profiles), b[i]], 0.5) for i in (lo, hi)), Vector()) / 2
    across = b[lo] + b[hi] - a[lo] - a[hi]
    if lo == hi:
        lo, hi = lo - 1, hi + 1
    v = a[hi] + b[hi] - a[lo] - b[lo]
    if v.length < 1e-6 or across.length < 1e-6:
        return None
    v.normalize()
    across.normalize()
    up = v.cross(across)
    if up.length < 1e-6:
        return None
    up.normalize()
    front = Matrix.Rotation(math.radians(patch_yaw(patch)), 3, up) @ v
    return mid, v, across, up, front

def patch_yaw(patch) -> float:
    """frame yaw as exported: Reverse Direction and Flip Up turn it along, so the items keep their front; Swap Edges
    turns only the front (at 90 it points from the inner to the outer edge)"""
    yaw = patch.frame_yaw
    if patch.turn_around != patch.edges_swapped:
        yaw += 180.0
    if patch.flip_up:
        yaw = -yaw
    return yaw if yaw == patch.frame_yaw else wrap_degrees(yaw)

def is_outer_first(patch) -> bool:
    """get_patch_edges gives the outer edge first (the side positions across the patch are measured from)"""
    return (patch.turn_around != patch.flip_up) != patch.edges_swapped

def wrap_degrees(angle: float) -> float:
    """-180 (excluded) to 180"""
    return 180.0 - (180.0 - angle) % 360.0

# an edge or profile curve comes from a curve object or from a vertex group of a mesh: (object, group, "" for a curve)
LineSource = tuple[bpy.types.Object, str]

def _line_source(obj: bpy.types.Object | None, vertex_group: str) -> LineSource | None:
    return (obj, vertex_group if obj.type == 'MESH' else "") if obj is not None else None

def _edge_sources(patch) -> tuple[LineSource | None, LineSource | None]:
    return _line_source(patch.edge_a, patch.edge_a_vertex_group), _line_source(patch.edge_b, patch.edge_b_vertex_group)

def _profile_sources(patch) -> list[LineSource]:
    return [s for p in patch.profile_curves if (s := _line_source(p.curve, p.vertex_group)) is not None]

def _source_lines(source: LineSource) -> list[Evaluated.GroupLine]:
    """world space lines of a curve object (normals zero) or a vertex group"""
    obj, group = source
    if obj.type != 'MESH':
        return [Evaluated.GroupLine(points, [Vector()] * len(points), [[]] * (len(points) - 1))
                for points in curve_polylines(obj)]
    if not group:
        return []
    world = fresh_world_matrix(obj)
    turn = world.to_3x3().inverted_safe().transposed()
    return [Evaluated.GroupLine([world @ p for p in line.points], [(turn @ n).normalized() for n in line.normals],
                                [[(turn @ n).normalized() for n in normals] for normals in line.faces])
            for line in Evaluated.vertex_group_lines(obj, group).lines]

def _line_warnings(label: str, source: LineSource, several: bool = False) -> list[str]:
    """what is wrong with a vertex group as a line; several: as lines to fill, which may be closed"""
    obj, group = source
    if obj.type != 'MESH':
        return []
    if not group:
        return [f"{label}: choose a vertex group of {obj.name}"]
    lines, branched = Evaluated.vertex_group_lines(obj, group)
    if not lines:
        if obj.vertex_groups.get(group) is None:
            return [f"{label}: {obj.name} has no vertex group '{group}'"]
        return [f"{label}: no vertices joined by an edge in vertex group '{group}'"]
    if branched and several:
        return [f"{label}: vertex group '{group}' branches, its lines must not meet"]
    if branched:
        return [f"{label}: vertex group '{group}' branches, it must be a single line of vertices"]
    if not several and any(len(line.points) > 2 and line.points[0] == line.points[-1] for line in lines):
        return [f"{label}: vertex group '{group}' is a closed loop without a start, leave out a vertex"]
    return []

def get_patch_warnings(patch) -> list[str]:
    warnings = []
    edges, profiles = _edge_sources(patch), _profile_sources(patch)
    if None in edges:
        warnings.append("Needs a curve or vertex group for the inner and the outer edge")
    elif edges[0] == edges[1] and (edges[0][0].type != 'MESH' or edges[0][1]):
        warnings.append("The inner and the outer edge are the same " + ("vertex group" if edges[0][1] else "curve"))
    else:
        for label, source in zip(("Inner", "Outer"), edges):
            if found := _line_warnings(f"Edge {label}", source):
                warnings += found
            elif len(_source_lines(source)) > 1:
                warnings.append(f"Edge {label} has several lines, only the longest is used" if source[0].type == 'MESH'
                                else f"Edge {label} has several splines, only the first is used")
    if len(profiles) < len(patch.profile_curves):
        warnings.append("Profile curve without a curve selected")
    if any(s in edges for s in profiles if s[0].type != 'MESH' or s[1]):
        warnings.append("An edge is also used as profile curve")
    for i, entry in enumerate(patch.profile_curves):
        if (source := _line_source(entry.curve, entry.vertex_group)) is not None and source not in edges:
            warnings += _line_warnings(f"Profile {i + 1}", source)
    if not patch.group.strip():
        warnings.append("No group: nothing can snap onto this patch attachment")
    return warnings

def get_patch_hints(patch) -> list[str]:
    objs = patch_objects(patch)
    return get_evaluation_hints(objs) + _group_hints(objs)

def _group_hints(objs) -> list[str]:
    return [f"{o.name}: {hint}" for o in dict.fromkeys(objs)
            if o.type == 'MESH' and (hint := Evaluated.group_lines_hint(o))]

def _turned(line: Evaluated.GroupLine) -> Evaluated.GroupLine:
    return Evaluated.GroupLine(line.points[::-1], line.normals[::-1], line.faces[::-1])

def _is_up(line_a: Evaluated.GroupLine, line_b: Evaluated.GroupLine) -> bool:
    """item up (run direction x across, see patch_frame) points out of the faces along the edges; world up decides
    without faces. Summed along the patch, a loop has no single up"""
    faces = world = 0.0
    for line, other, sign in ((line_a, line_b, 1.0), (line_b, line_a, -1.0)):
        opposite = Polyline(other.points)
        cumulative = [0.0]
        for p, q in zip(line.points, line.points[1:]):
            cumulative.append(cumulative[-1] + (q - p).length)
        scale = opposite.length / max(cumulative[-1], 1e-9)
        for i, (p, q) in enumerate(zip(line.points, line.points[1:])):
            across = opposite.point_at((cumulative[i] + cumulative[i + 1]) / 2 * scale) - (p + q) / 2
            up = (q - p).cross(across) * sign
            faces += up.dot(line.normals[i] + line.normals[i + 1])
            world += up.z
    return (faces if abs(faces) > 1e-6 else world) >= 0.0

def _direct_edges(line_a, line_b, a_is_free: bool, b_is_free: bool):
    """gives edges from vertex groups (free: no direction of their own) one: side by side with the other edge, two of
    them so that items stand on the faces"""
    a, b = line_a.points, line_b.points
    opposed = ((a[0] - b[0]).length + (a[-1] - b[-1]).length > (a[0] - b[-1]).length + (a[-1] - b[0]).length)
    if opposed and b_is_free:
        line_b = _turned(line_b)
    elif opposed and a_is_free:
        line_a = _turned(line_a)
    if a_is_free and b_is_free and not _is_up(line_a, line_b):
        line_a, line_b = _turned(line_a), _turned(line_b)
    return line_a, line_b

def get_patch_edges(patch) -> tuple[list[Vector], list[Vector]] | None:
    """world space points of edge A and edge B (first spline / longest line of each), resampled to the same count by arc
    length fraction, about point_spacing apart; None if an edge is missing or empty"""
    source_a, source_b = _edge_sources(patch)
    if patch.edges_swapped:
        source_a, source_b = source_b, source_a
    if source_a is None or source_b is None:
        return None
    lines_a, lines_b = _source_lines(source_a), _source_lines(source_b)
    if not lines_a or not lines_b:
        return None
    line_a, line_b = _direct_edges(lines_a[0], lines_b[0], source_a[0].type == 'MESH', source_b[0].type == 'MESH')
    a, b = Polyline(line_a.points), Polyline(line_b.points)
    if len(a.points) < 2 or len(b.points) < 2:
        return None
    spacing = max(patch.point_spacing, 0.05)
    n = max(2, math.ceil(max(a.length, b.length) / spacing - 1e-6) + 1)
    edge_a = [a.point_at(a.length * i / (n - 1)) for i in range(n)]
    edge_b = [b.point_at(b.length * i / (n - 1)) for i in range(n)]
    if patch.reverse:
        edge_a.reverse()
        edge_b.reverse()
    # item up is run x across (A -> B): to change the run or up alone the sides change too
    if patch.turn_around:
        edge_a, edge_b = edge_b[::-1], edge_a[::-1]
    if patch.flip_up:
        edge_a, edge_b = edge_b, edge_a
    return edge_a, edge_b

def get_patch_profiles(patch, edges=None) -> list[list[Vector]]:
    """world space points of the profile curves (every spline of a curve, every line of a vertex group): on the surface between the edges, with
    the point count and run direction of the edges, sorted from edge A to edge B"""
    sources = [s for s in _profile_sources(patch) if s not in _edge_sources(patch)]
    edges = (edges or get_patch_edges(patch)) if sources else None
    if edges is None:
        return []
    a, b = edges
    n = len(a)

    def fraction(p: Vector, i: int) -> float:
        across = b[i] - a[i]
        return (p - a[i]).dot(across) / max(across.length_squared, 1e-9)

    def distance(p: Vector, i: int) -> float:
        return (p - a[i].lerp(b[i], min(max(fraction(p, i), 0.0), 1.0))).length

    found = []
    for source in dict.fromkeys(sources):
        for line in (Polyline(l.points) for l in _source_lines(source)):
            if len(line.points) < 2:
                continue
            points = [line.point_at(line.length * i / (n - 1)) for i in range(n)]
            if distance(points[-1], 0) + distance(points[0], n - 1) < distance(points[0], 0) + distance(points[-1], n - 1):
                points.reverse()
            found.append((sum(fraction(p, i) for i, p in enumerate(points)) / n, points))
    return [points for _f, points in sorted(found, key=lambda e: e[0])]

def surface_point(section: list[Vector], fraction: float) -> Vector:
    """point of a cross section (edge A, profile curves, edge B) at a fraction of its length along the surface, as the
    game measures it (Items/Claude/PatchCurves1)"""
    line = Polyline(section)
    return line.point_at(line.length * fraction)

def patch_objects(patch) -> list[bpy.types.Object]:
    return [o for o in (patch.edge_a, patch.edge_b, *(p.curve for p in patch.profile_curves)) if o is not None]

def source_objects(source) -> list[bpy.types.Object]:
    """the objects a slot source uses (points, emitter, curve, mesh, reference)"""
    objs: list[bpy.types.Object] = []
    if source.kind == SOURCE_COLLECTION and source.collection is not None:
        objs = sorted((o for o in source.collection.all_objects if _is_point_empty(o)), key=lambda o: o.name)
    elif source.kind == SOURCE_EMPTY and source.empty is not None:
        objs = [source.empty]
    elif source.kind == SOURCE_PARTICLES and source.object is not None:
        objs = [source.object]
    elif source.kind == SOURCE_CURVE and source.curve is not None:
        objs = [source.curve]
    elif source.kind == SOURCE_VERTEX_GROUP and source.mesh is not None:
        objs = [source.mesh]
    elif source.kind == SOURCE_GENERATED and source.generator is not None:
        objs = [source.generator]
    if _uses_reference(source) and source.reference is not None:
        objs.append(source.reference)
    return objs

def _uses_reference(source) -> bool:
    return source.kind in LINE_SOURCES or source.point_orientation == ORIENT_TOWARD_REFERENCE

def get_patch_configs(item_collection: bpy.types.Collection, item_objects: list[bpy.types.Object], variants: VariantResolver | None = None) -> list[PatchAttachmentConfig]:
    """one PatchAttachmentConfig per patch of the item, its variants and the collections it instances (once per
    instance); edges relative to the item origin"""
    offset = Vector(get_offset_from_item_origin(item_objects) or (0.0, 0.0, 0.0))
    variants = variants or VariantResolver(item_collection)
    configs: list[PatchAttachmentConfig] = []

    def add(owner: bpy.types.Collection, to_world: Matrix, variant: str | None) -> None:
        for patch in get_patches(owner) or ():
            edges = get_patch_edges(patch)
            if edges is None:
                continue
            def local(points):
                return [Vec3.from_seq(to_world @ p - offset) for p in points]
            configs.append(PatchAttachmentConfig(
                Name=patch.name or None, Variant=variant, Group=patch.group.strip() or "Border",
                EdgeA=local(edges[0]), EdgeB=local(edges[1]),
                ProfileCurves=[local(p) for p in get_patch_profiles(patch, edges)], Yaw=round(patch_yaw(patch), 4)))

    identity = Matrix.Identity(4)
    for owner in get_slot_owners(item_collection):
        add(owner, identity, variants.of_collection(owner))
    for inst_col, to_world, inst in _iter_instance_occurrences(item_objects):
        for owner in get_slot_owners(inst_col):
            add(owner, to_world, variants.of_object(inst))
    return configs


# -----------------------------
# particles
# -----------------------------
PLACEHOLDER_OBJECT_PREFIX = "_ignore_placeholder_"

# placeholder kind -> fbx file (None: not available yet). Add new placeholder models here.
PLACEHOLDER_FILES: dict[str, str | None] = {
    "Spectator":  ADDON_ITEM_FILEPATH_SPECTATOR,
    "StadiumCar": ADDON_ITEM_FILEPATH_CAR_TRACKMANIA2020_STADIUM,
    # boilerplate, set a file once a model exists:
    "Lamp":       ADDON_ITEM_FILEPATH_LAMP,
    "Tree":       ADDON_ITEM_FILEPATH_LAMP,
    "Rig":        ADDON_ITEM_FILEPATH_LAMP,
    "Show":       ADDON_ITEM_FILEPATH_LAMP,
    "Flag":       ADDON_ITEM_FILEPATH_LAMP,
    "Screen":     ADDON_ITEM_FILEPATH_LAMP,
}

# which placeholder an attachment shows: (option key, option value or None for any value, placeholder kind), first match wins
PLACEHOLDER_RULES: list[tuple[str, str | None, str]] = [
    (ATTACHMENT_KEY_PILOT_SLOT, None,        "Spectator"),
    (ATTACHMENT_KEY_SLOT,       None,        "StadiumCar"),
    (ATTACHMENT_KEY_TYPE,       "Spectator", "Spectator"),
    # boilerplate for the other types
    (ATTACHMENT_KEY_TYPE,       "Lamp",      "Lamp"),
    (ATTACHMENT_KEY_TYPE,       "Tree",      "Tree"),
    (ATTACHMENT_KEY_TYPE,       "Rig",       "Rig"),
    (ATTACHMENT_KEY_TYPE,       "Show",      "Show"),
    (ATTACHMENT_KEY_TYPE,       "Flag",      "Flag"),
    (ATTACHMENT_KEY_TYPE,       "Screen",    "Screen"),
]

def get_attachment_placeholder_kind(attachment) -> str | None:
    """placeholder kind of an attachment definition (see PLACEHOLDER_RULES), None if there is none (with a file)"""
    if attachment is None:
        return None
    for key, value, kind in PLACEHOLDER_RULES:
        if not PLACEHOLDER_FILES.get(kind):
            continue
        for option in attachment.options:
            for entry in option.entries:
                if entry.key.strip() != key:
                    continue
                if value is None or entry.value.strip().lower() == value.lower():
                    return kind
    return None

def get_placeholder_object(kind: str) -> bpy.types.Object | None:
    """the placeholder object of the kind if it was already created, never imports anything"""
    return bpy.data.objects.get(PLACEHOLDER_OBJECT_PREFIX + kind)

def get_particle_placeholder(kind: str = "Spectator") -> bpy.types.Object | None:
    """placeholder object of the kind (fbx of PLACEHOLDER_FILES), imported once. Drawn by the viewport overlay at the
    attachment points (ui/drawers/attachments.py), never used as particle render object."""
    obj = get_placeholder_object(kind)
    if obj is not None:
        return obj
    filepath = PLACEHOLDER_FILES.get(kind)
    if not filepath or not os.path.isfile(filepath):
        return None

    before = set(bpy.data.objects.keys())
    bpy.ops.import_scene.fbx(filepath=filepath)
    new_objs = [o for o in bpy.data.objects if o.name not in before]
    meshes = [o for o in new_objs if o.type == 'MESH']
    if not meshes:
        for o in new_objs:
            bpy.data.objects.remove(o)
        return None

    # one object, transforms applied so the instance matrices only hold the particle transform
    bpy.ops.object.select_all(action='DESELECT')
    for o in new_objs:
        if o not in meshes:
            bpy.data.objects.remove(o)
    for o in meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    if len(meshes) > 1:
        bpy.ops.object.join()
    obj = bpy.context.view_layer.objects.active
    bpy.ops.object.parent_clear(type='CLEAR_KEEP_TRANSFORM')
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    obj.name = PLACEHOLDER_OBJECT_PREFIX + kind

    # not linked to any collection: it stays out of the scene/outliner, only the viewport overlay draws it
    obj.select_set(False)
    obj.use_fake_user = True   # unlinked objects are not saved otherwise
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    return obj

def renders_placeholder(settings) -> bool:
    """the particle settings render a placeholder object (older addon versions set it as render object)"""
    inst = settings.instance_object
    return settings.render_type == 'OBJECT' and inst is not None and inst.name.startswith(PLACEHOLDER_OBJECT_PREFIX)

def release_particle_placeholders(objs) -> bool:
    """undo the placeholder render object older addon versions set on particle systems. Blender's object instancing
    shows the placeholder too small (particle size) and turned (hair: Y along the strand), so the placeholders are
    drawn by the viewport overlay instead."""
    changed = False
    for obj in objs:
        for psys in obj.particle_systems:
            settings = psys.settings
            if renders_placeholder(settings):
                settings.instance_object = None
                settings.render_type = 'PATH' if settings.type == 'HAIR' else 'HALO'   # Blender defaults
                changed = True
    return changed

def _particle_instance_matrices(obj_eval: bpy.types.Object, psys, depsgraph) -> list[Matrix] | None:
    """
    World matrices of the objects Blender instances for this particle system (render as Object/Collection of the
    user's own choice). They include everything of the Rotation panel (global Z, randomize, phase, ...), which
    hair/emitter data does not expose. None if the system does not instance objects or only renders a placeholder.
    """
    if psys.settings.render_type not in ('OBJECT', 'COLLECTION') or renders_placeholder(psys.settings):
        return None
    matrices = [inst.matrix_world.copy() for inst in depsgraph.object_instances
                if inst.is_instance
                and inst.parent is not None and inst.parent.name == obj_eval.name
                and getattr(inst.particle_system, "name", None) == psys.name]
    return matrices or None

def _particle_matrices(obj_eval: bpy.types.Object, psys, depsgraph) -> list[Matrix]:
    instanced = _particle_instance_matrices(obj_eval, psys, depsgraph)
    if instanced is not None:
        return instanced

    matrices: list[Matrix] = []
    if psys.settings.type == 'HAIR':
        mod = next((m for m in obj_eval.modifiers if m.type == 'PARTICLE_SYSTEM' and m.particle_system.name == psys.name), None)
        if mod is None:
            return matrices
        for p in psys.particles:
            if len(p.hair_keys) < 2:
                continue
            root = obj_eval.matrix_world @ p.hair_keys[0].co_object(obj_eval, mod, p)
            tip  = obj_eval.matrix_world @ p.hair_keys[1].co_object(obj_eval, mod, p)
            rot  = (tip - root).to_track_quat('Z', 'Y')
            matrices.append(Matrix.Translation(root) @ rot.to_matrix().to_4x4())
    else:
        for p in psys.particles:
            if p.alive_state != 'ALIVE':
                continue
            rot = p.rotation.normalized()   # particle quaternions are not guaranteed to be unit length
            matrices.append(Matrix.Translation(p.location) @ rot.to_matrix().to_4x4())
    return matrices
