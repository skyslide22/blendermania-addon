import time

import bpy
from bpy.props import *
from bpy.app.handlers import persistent
from mathutils import Matrix, Vector, Euler
import math

from ..properties.PropertyIdentifiers import CollectionProp, ObjectProp
from ..utils.ItemsExportV2Models import AnimEase
from . import UiCache


def _in_out(f_in):
    """Derive Out and InOut from an In function."""
    f_out = lambda t: 1 - f_in(1 - t)
    f_io  = lambda t: f_in(2*t) / 2 if t < 0.5 else 1 - f_in(2*(1 - t)) / 2
    return f_out, f_io

def _bounce_out(t):
    n, d = 7.5625, 2.75
    if t < 1/d:     return n*t*t
    if t < 2/d:     t -= 1.5/d;   return n*t*t + 0.75
    if t < 2.5/d:   t -= 2.25/d;  return n*t*t + 0.9375
    t -= 2.625/d;                  return n*t*t + 0.984375

_C1 = 1.70158
_C2 = _C1 * 1.525
_C4 = 2*math.pi/3
_C5 = 2*math.pi/4.5

_IN = {
    "Quad":  lambda t: t**2,
    "Cubic": lambda t: t**3,
    "Quart": lambda t: t**4,
    "Quint": lambda t: t**5,
    "Sine":  lambda t: 1 - math.cos(t*math.pi/2),
    "Exp":   lambda t: 0.0 if t <= 0 else 2**(10*t - 10),
    "Circ":  lambda t: 1 - math.sqrt(max(0.0, 1 - t*t)),
    "Back":  lambda t: t*t*((_C1 + 1)*t - _C1),
    "Elastic": lambda t: 0.0 if t <= 0 else (1.0 if t >= 1 else
                -2**(10*t - 10) * math.sin((t*10 - 10.75) * _C4)),
    "Bounce": lambda t: 1 - _bounce_out(1 - t),
}

EASE = {"Constant": lambda t: 0.0, "Linear": lambda t: t}

for name, f_in in _IN.items():
    f_out, f_io = _in_out(f_in)
    EASE[name + "In"], EASE[name + "Out"], EASE[name + "InOut"] = f_in, f_out, f_io

# The generic InOut composition differs slightly from the canonical curves for these two:
EASE["BackInOut"] = lambda t: (
    ((2*t)**2 * ((_C2 + 1)*2*t - _C2)) / 2 if t < 0.5
    else ((2*t - 2)**2 * ((_C2 + 1)*(2*t - 2) + _C2) + 2) / 2)

def _elastic_io(t):
    if t <= 0: return 0.0
    if t >= 1: return 1.0
    s = math.sin((20*t - 11.125) * _C5)
    return -(2**(20*t - 10) * s) / 2 if t < 0.5 else (2**(-20*t + 10) * s) / 2 + 1
EASE["ElasticInOut"] = _elastic_io

# TODO: verify against the game, aliased for now
EASE["ElasticIn2"]    = EASE["ElasticIn"]
EASE["ElasticOut2"]   = EASE["ElasticOut"]
EASE["ElasticInOut2"] = EASE["ElasticInOut"]

def ease(u, kind):
    u = min(1.0, max(0.0, u))
    return EASE[kind](u)

# TM (Y-up) -> Blender (Z-up). Verify signs against the game once.
# Each entry: (blender axis index, sign)
AXIS_MAP = {"X": (0, 1.0), "Y": (1, 1.0), "Z": (2, 1.0)}

def read_defs(coll_prop):
    return [(d.duration, d.ease, d.reverse) for d in coll_prop]


def eval_channel(defs, t_ms, lo, hi):
    total = sum(d[0] for d in defs)
    if total <= 0:
        return lo
    t = t_ms % total
    cursor = 0.0
    for dur, easing, reverse in defs:
        if t < cursor + dur:
            a, b = (hi, lo) if reverse else (lo, hi)
            u = ease((t - cursor) / dur, easing)
            return a + (b - a) * u
        cursor += dur
    return lo

def segment_at(defs, t_ms):
    """(index, progress 0..1) of the segment the channel plays at t_ms; (-1, 0) without a playable segment.
    Same loop as eval_channel."""
    total = sum(d[0] for d in defs)
    if total <= 0:
        return -1, 0.0
    t = t_ms % total
    cursor = 0.0
    for i, d in enumerate(defs):
        dur = d[0]
        if t < cursor + dur:
            return i, (t - cursor) / dur
        cursor += dur
    return len(defs) - 1, 1.0

def channel_enabled(col, kind) -> bool:
    """translation / rotation toggle of the Moving Group panel ("TRANS" / "ROT"); off = the game default (no motion)"""
    prop = CollectionProp.KINEMATIC_HAS_TRANSLATION if kind == "TRANS" else CollectionProp.KINEMATIC_HAS_ROTATION
    return bool(getattr(col, prop, True))

def active_segment(col, kind, scene=None):
    """(index, progress) of the translation ("TRANS") / rotation ("ROT") segment the Moving Parts preview shows
    for col right now, None while the preview is off, col is outside its scope or the channel is disabled"""
    scene = scene or bpy.context.scene
    if scene is None or not scene.tm_preview_enabled or not channel_enabled(col, kind):
        return None
    if not collection_in_scope(col, scope_collection(scene)):
        return None
    prop = CollectionProp.KINEMATIC_TRANS_ANIMS if kind == "TRANS" else CollectionProp.KINEMATIC_ROT_ANIMS
    defs = read_defs(getattr(col, prop))
    idx, u = segment_at(defs, _phased(defs, current_time_ms(scene), col.get("tm_phase", 0.0)))
    return None if idx < 0 else (idx, u)

def world_of(ob):
    """world matrix from location/rotation/scale and the parents: matrix_world is never evaluated for objects that are
    not in the view layer (map proxies are excluded) and holds stale values there (e.g. after loading the file)"""
    m = ob.matrix_basis.copy()
    if ob.parent is not None:
        m = world_of(ob.parent) @ ob.matrix_parent_inverse @ m
    return m

def set_world(ob, m):
    """counterpart of world_of (the matrix_world setter uses the parent's possibly stale matrix_world)"""
    if ob.parent is not None:
        m = (world_of(ob.parent) @ ob.matrix_parent_inverse).inverted_safe() @ m
    ob.matrix_basis = m

def rest_matrix(ob):
    f = ob.get("tm_rest") if has_rest(ob) else None
    return Matrix([f[i*4:i*4+4] for i in range(4)]) if f else world_of(ob)

def item_origin_object(col):
    origin = None
    for ob in col.all_objects:        # use the same iteration/order as your export
        if ob.type == 'MESH' and (origin is None or getattr(ob, ObjectProp.ORIGIN)):
            origin = ob
    return origin

def pivot_object(col):
    """Object whose rest position is the rotation pivot."""
    return getattr(col, CollectionProp.MOVING_ANCHOR) or item_origin_object(col)

def anchor_orientation(col):
    """Rotation (3x3) of the moving anchor at rest; identity if no anchor is set."""
    anchor = getattr(col, CollectionProp.MOVING_ANCHOR)
    if not anchor:
        return Matrix.Identity(3)
    return rest_matrix(anchor).to_3x3().normalized()

def _phased(defs, t_ms, phase):
    """time shifted by a fraction of the channel's cycle (map placement phase offset, utils/maps/phase.py)"""
    return t_ms + phase * sum(d[0] for d in defs) if phase else t_ms

_settings_cache = {}     # collection pointer -> (time read, settings tuple)
SETTINGS_MAX_AGE = 0.25

def _channel_settings(col):
    """moving group settings local_matrix needs, read from RNA at most every SETTINGS_MAX_AGE seconds: maps with
    hundreds of moving groups spent most of a preview frame reading the same properties again.
    Rest poses (tm_rest of anchor / pivot) are not cached, edits change them."""
    key = col.as_pointer()
    now = time.monotonic()
    hit = _settings_cache.get(key)
    if hit is not None and now - hit[0] <= SETTINGS_MAX_AGE:
        anchor, pv = hit[1][1], hit[1][2]
        if (anchor is None or _alive(anchor)) and (pv is None or _alive(pv)):     # removed since: read again
            return hit[1]
    g = lambda k: getattr(col, k)
    tdefs = read_defs(g(CollectionProp.KINEMATIC_TRANS_ANIMS))
    rdefs = read_defs(g(CollectionProp.KINEMATIC_ROT_ANIMS))
    trans = rot = None
    if channel_enabled(col, "TRANS") and (tdefs or g(CollectionProp.KINEMATIC_TRANS_MIN)):     # no segments: the game holds the minimum
        trans = (tdefs, AXIS_MAP[g(CollectionProp.KINEMATIC_TRANS_AXIS)],
                 g(CollectionProp.KINEMATIC_TRANS_MIN), g(CollectionProp.KINEMATIC_TRANS_MAX))
    if channel_enabled(col, "ROT") and (rdefs or g(CollectionProp.KINEMATIC_ROT_MIN)):
        rot = (rdefs, AXIS_MAP[g(CollectionProp.KINEMATIC_ROT_AXIS)],
               g(CollectionProp.KINEMATIC_ROT_MIN), g(CollectionProp.KINEMATIC_ROT_MAX))
    settings = (col.get("tm_phase", 0.0), getattr(col, CollectionProp.MOVING_ANCHOR), pivot_object(col), trans, rot)
    if len(_settings_cache) > 20000:
        _settings_cache.clear()
    _settings_cache[key] = (now, settings)
    return settings

def local_matrix(col, t_ms, rot=True):
    phase, anchor, pv, trans, rotation = _channel_settings(col)
    orient = rest_matrix(anchor).to_3x3().normalized() if anchor else Matrix.Identity(3)
    # translation (axis is in anchor local space)
    loc = Vector()
    if trans is not None:
        tdefs, (idx, sign), lo, hi = trans
        local = Vector(); local[idx] = sign * eval_channel(tdefs, _phased(tdefs, t_ms, phase), lo, hi)
        loc = orient @ local
    # rotation about the anchor point = rest position of the anchor object (angles are already radians via subtype ANGLE)
    R = Matrix.Identity(4)
    if rotation is not None and rot:
        rdefs, (idx, sign), lo, hi = rotation
        ang = sign * eval_channel(rdefs, _phased(rdefs, t_ms, phase), lo, hi)
        axis = Vector(); axis[idx] = 1.0
        axis = orient @ axis
        p = rest_matrix(pv).translation if pv else Vector()
        R = Matrix.Translation(p) @ Matrix.Rotation(ang, 4, axis) @ Matrix.Translation(-p)
    return Matrix.Translation(loc) @ R   # order rotate-then-translate: verify in game

def total_matrix(col, t_ms, cache, stack=(), no_rot=False):
    key = col.as_pointer()          # never names: a linked item and its local phase copy share them
    if not no_rot and key in cache:
        return cache[key]
    if key in stack:
        return Matrix.Identity(4)
    m = local_matrix(col, t_ms, rot=not no_rot)
    parent = getattr(col, CollectionProp.RELATIVE_MOVING_GROUP)
    if parent and getattr(parent, CollectionProp.MOVING_GROUP):
        m = total_matrix(parent, t_ms, cache, stack + (key,)) @ m
    if not no_rot:
        cache[key] = m
    return m




# ---------- rest pose ----------
_written = {}      # ob.as_pointer() -> (ob, M applied, matrix_world read back after writing, moving collection)
_busy = [False]
_t = [0.0]
_scoped = [set()]  # names of the moving collections currently previewed

def _moving_collections():
    return [c for c in bpy.data.collections if getattr(c, CollectionProp.MOVING_GROUP)]

# ---------- scope (active collection only) ----------
def scope_collection(scene=None, context=None):
    """collection the previews are limited to, None = everything"""
    scene = scene or (context or bpy.context).scene
    if scene is None or not getattr(scene, "tm_preview_active_collection_only", False):
        return None
    return selected_item(scene, context)

def selected_item(scene=None, context=None):
    """the item (root) of the selected active object, else of the active collection, so a moving group / tree model inside
    it counts for the whole item. None: the scene collection is active"""
    context = context or bpy.context
    scene = scene or context.scene
    if scene is None:
        return None
    vl = getattr(context, "view_layer", None)
    if vl is None:
        return None
    # asked every frame and on every redraw; users_collection and get_item_root scan all collections in Python, so
    # the answer is kept until another object / collection is active or something changed
    ob = vl.objects.active
    selected = ob is not None and ob.select_get(view_layer=vl)
    if selected:
        col, key = None, ("OB", ob.as_pointer())   # its collection is looked up on a cache miss
    elif vl.active_layer_collection is not None:
        col = vl.active_layer_collection.collection
        key = ("COL", col.as_pointer())
    else:
        return None
    key = key + (scene.as_pointer(), vl.active_layer_collection.collection.as_pointer()
                 if key[0] == "OB" and vl.active_layer_collection is not None else 0)

    def find():
        with UiCache.drawing():          # only reads: the parent lookups share one map
            return _find_scope_root(key[0] == "OB", ob, col, scene, vl)
    root = _scope_root.get(key, find)
    if root is not None and not _alive(root):
        _scope_root.clear()
        root = _scope_root.get(key, find)
    return root

def _find_scope_root(by_object, ob, col, scene, vl):
    if by_object:
        users = UiCache.collections_of(ob)
        own = users[0] if users else None
        if ob.instance_type == 'COLLECTION' and ob.instance_collection and _is_placement(own, scene):
            col = ob.instance_collection # selected map placement: the item it shows
        elif own is not None:
            col = own                    # selected active object wins (clicking a collection deselects objects);
                                         # a collection instance inside an item (shared part) stands for that item
        elif vl.active_layer_collection is not None:
            col = vl.active_layer_collection.collection
    if col is None or col == scene.collection:
        root = None                      # scene collection active = everything
    else:
        from .FunctionsV2 import get_item_root
        root = get_item_root(col, scene) or col
    return root

_scope_root = UiCache.Kept()

def _is_placement(own, scene) -> bool:
    """collection instance in a map, or loose in the scene collection (not part of an item)"""
    if own is None or own == scene.collection:
        return True
    from .FunctionsV2 import is_inside_map_collection
    return is_inside_map_collection(own)

# What the scope holds, collected from the scope itself (never by testing every collection / object of the file).
# Moved objects change it only through what they instance: looked at again at most 4 times a second then.
_scope_cols = UiCache.Kept(0.25)
_scope_objects = UiCache.Kept(0.25)

def invalidate_scope_cache():
    """placements changed what they instance (phase copies): rebuild the scope sets on the next query"""
    _scope_cols.clear()
    _scope_objects.clear()

def scope_collections(scope) -> dict:
    """pointer -> collection of the scope: its own, and those shown by its collection instances (map placements), all
    with their children. By identity: names are not unique (linked collections, local copies of them)"""
    def build():
        found = {}
        instanced = {o.instance_collection for o in scope.all_objects
                     if o.instance_type == 'COLLECTION' and o.instance_collection is not None}
        for c in (scope, *instanced):
            if c.as_pointer() not in found:
                found[c.as_pointer()] = c
                found.update((ch.as_pointer(), ch) for ch in c.children_recursive)
        return found
    return _scope_cols.get(scope.as_pointer(), build)

def scope_objects(scope) -> dict:
    """pointer -> object of every collection of the scope"""
    return _scope_objects.get(scope.as_pointer(), lambda: {
        o.as_pointer(): o for c in scope_collections(scope).values() for o in c.objects})

def collection_in_scope(col, scope) -> bool:
    return scope is None or col.as_pointer() in scope_collections(scope)

def object_in_scope(ob, scope) -> bool:
    return scope is None or ob.as_pointer() in scope_objects(scope)

def _scoped_moving_collections(scene):
    scope = scope_collection(scene)
    if scope is None:
        return _moving_collections()
    return sorted((c for c in scope_collections(scope).values() if getattr(c, CollectionProp.MOVING_GROUP)),
                  key=lambda c: c.name)

def _objects_to_track(col):
    objs = set(col.all_objects)
    return objs

def _store_rest(ob, m):
    ob["tm_rest"] = [v for row in m for v in row]
    ob["tm_rest_uid"] = ob.session_uid

def has_rest(ob) -> bool:
    """tm_rest stored for this object: a copy (Shift+D, duplicated collection) carries its source's tm_rest and
    tm_rest_uid, but gets a new session_uid (kept by undo, new after loading: restamp_rests)"""
    return "tm_rest" in ob and ob.get("tm_rest_uid") == ob.session_uid

def _drop_rest(ob):
    for k in ("tm_rest", "tm_rest_uid"):
        if k in ob:
            del ob[k]

def restamp_rests():
    """after loading a file session_uids are new: the stored rests belong to their objects"""
    for ob in bpy.data.objects:
        if "tm_rest" in ob and ob.library is None:
            try:
                ob["tm_rest_uid"] = ob.session_uid
            except Exception:
                pass

def _same(a, b, eps=1e-4):
    if a == b:
        return True                 # usual case: nothing moved since the preview wrote it (exact, cheap)
    # relative tolerance: float32 noise grows with coordinate magnitude
    for ra, rb in zip(a, b):
        for x, y in zip(ra, rb):
            if abs(x - y) > eps * (1.0 + abs(x)):
                return False
    return True

def commit_edits():
    edited, pivot_changed = set(), False
    for key, (ob, M, written, col) in list(_written.items()):
        try:
            if not has_rest(ob):
                raise ReferenceError
        except ReferenceError:               # removed, or back at rest
            _written.pop(key, None)
            continue
        cur = world_of(ob)
        if _same(cur, written):
            continue
        rest = M.inverted_safe() @ cur
        if _alive(col) and pivot_object(col) == ob:
            Mt = total_matrix(col, _t[0], {}, no_rot=True)
            new_p = Mt.inverted_safe() @ cur.translation
            old_p = rest_matrix(ob).translation
            rest.translation = new_p
            if (new_p - old_p).length > 1e-3:
                pivot_changed = True
        _store_rest(ob, rest)
        edited.add(key)

    if not edited:
        return
    cache = {}                                   # built AFTER the new rests are stored
    for key, (ob, M, written, col) in list(_written.items()):
        if not _alive(ob) or not _alive(col) or not has_rest(ob):
            continue
        M_new = total_matrix(col, _t[0], cache)
        if pivot_changed and key not in edited:
            # keep the geometry where it is displayed, relative to the new pivot
            _store_rest(ob, M_new.inverted_safe() @ world_of(ob))
        _written[key] = (ob, M_new, world_of(ob), col)

def _adopt_new_objects(cols):
    """objects added to previewed collections since the last frame (new anchor, Shift+D copy carrying its source's
    tm_rest), maybe moved since: their rest is where they are shown now, under the pose of the time on screen
    (_t), not of the time about to be applied (moving the clock would shift them by the motion in between)"""
    cache = {}
    for col in cols:
        M = None
        for ob in _objects_to_track(col):
            if has_rest(ob):
                continue
            if M is None:
                M = total_matrix(col, _t[0], cache)
            _store_rest(ob, M.inverted_safe() @ world_of(ob))

def _alive(idb) -> bool:
    try:
        return idb is not None and idb.name is not None
    except ReferenceError:
        return False

def capture_rest(cols=None, t_shown=None):
    """objects of collections entering the preview are at rest; a copy (foreign tm_rest) is shown where its
    source was posed at the time on screen: adopted like _adopt_new_objects"""
    cache = {}
    for col in (_moving_collections() if cols is None else cols):
        for ob in _objects_to_track(col):
            if has_rest(ob):
                continue
            if "tm_rest" in ob:
                _store_rest(ob, total_matrix(col, _t[0] if t_shown is None else t_shown, cache).inverted_safe() @ world_of(ob))
            else:
                _store_rest(ob, world_of(ob))

def _depth(ob) -> int:
    return 0 if ob.parent is None else 1 + _depth(ob.parent)

def _restore_objects(objs):
    for ob in sorted(objs, key=_depth):  # parents first: set_world of a child reads its parent's pose
        if has_rest(ob):
            f = ob["tm_rest"]
            set_world(ob, Matrix([f[i*4:i*4+4] for i in range(4)]))
        _drop_rest(ob)                   # a copy's foreign rest is dropped, the copy stays where it is
        _written.pop(ob.as_pointer(), None)

def restore_rest():
    commit_edits()
    for ob in sorted((o for o in bpy.data.objects if "tm_rest" in o), key=_depth):    # parents first
        if has_rest(ob):
            f = ob["tm_rest"]
            set_world(ob, Matrix([f[i*4:i*4+4] for i in range(4)]))
        _drop_rest(ob)
    _written.clear()
    _scoped[0] = set()
    from .MovingTexturePreview import clear_all as clear_moving_textures
    clear_moving_textures()

# ---------- evaluation ----------
# The own clock lives here, not in the scene: writing any property of the scene makes Blender evaluate the scene again
# and redraw every editor (60 ms per tick with 12,000 objects). Scene.tm_preview_time reads / sets it for the panels.
_clock = [0.0]


def current_time_ms(scene):
    """shared preview clock (moving parts, particle fx, tree propagation): own clock in ms,
    or the timeline (frame_start = 0 ms, scaled by the preview speed) when 'Sync with timeline' is on"""
    if scene.tm_preview_use_timeline:
        return (scene.frame_current + scene.frame_subframe - scene.frame_start) / scene_fps(scene) * 1000.0 \
            * scene.tm_preview_speed
    return _clock[0]


def scene_fps(scene) -> float:
    return scene.render.fps / scene.render.fps_base


def channel_cycle_ms(col, kind) -> float:
    """loop length of one channel: eval_channel plays the segments one after another and wraps at their sum
    (a 'reverse' segment plays max->min once, it is not a ping-pong); a phase offset only shifts the start"""
    if not channel_enabled(col, kind):
        return 0.0
    prop = CollectionProp.KINEMATIC_TRANS_ANIMS if kind == "TRANS" else CollectionProp.KINEMATIC_ROT_ANIMS
    return float(sum(d[0] for d in read_defs(getattr(col, prop))))


_cycle_cache = [None, 0.0, (0.0, None)]

def longest_cycle(scene, max_age=0.5):
    """(cycle ms, collection) of the longest looping channel among the moving groups in the preview scope;
    cached for max_age seconds (drawn in panels)"""
    scope = scope_collection(scene)
    key = (scene.as_pointer(), scope.as_pointer() if scope is not None else None)
    now = time.monotonic()
    if _cycle_cache[0] != key or now - _cycle_cache[1] > max_age:
        best = (0.0, None)
        for col in _scoped_moving_collections(scene):
            ms = max(channel_cycle_ms(col, "TRANS"), channel_cycle_ms(col, "ROT"))
            if ms > best[0]:
                best = (ms, col)
        _cycle_cache[:] = [key, now, best]
    return _cycle_cache[2]


def timeline_ms(scene) -> float:
    """preview time covered by the scene frame range (frame_end included) at the current speed"""
    frames = scene.frame_end - scene.frame_start + 1
    return frames / scene_fps(scene) * 1000.0 * scene.tm_preview_speed


def fit_timeline_end(scene, cycle_ms) -> int:
    """frame_end for frame_start = 0 so the range plays cycle_ms once: the frame after frame_end would show
    cycle_ms = 0 ms again, so the loop has no doubled frame"""
    speed = scene.tm_preview_speed if scene.tm_preview_speed > 0 else 1.0
    return max(1, math.ceil(cycle_ms / (1000.0 * speed) * scene_fps(scene) - 1e-6) - 1)


def any_preview_active(scene) -> bool:
    fx = getattr(scene, "tm_fx_preview", None)
    return bool(scene.tm_preview_enabled or getattr(scene, "tm_preview_uv_anims", False)
                or getattr(scene, "tm_preview_light_anims", False)
                or (fx is not None and (fx.show or fx.show_trees)))


def apply_uv_anims(scene) -> None:
    """custom material UV animations and light animations follow the clock"""
    if getattr(scene, "tm_preview_uv_anims", False):
        from .UvAnimPreview import set_time
        set_time(scene)
    if getattr(scene, "tm_preview_light_anims", False):
        from .LightAnimPreview import apply as apply_light_anims
        apply_light_anims(scene)


_ui_redraw = [0.0]


def redraw_viewports(throttle_ui=False):
    """redraw 3D views / image editors. ``throttle_ui`` (playing clock): the viewports every call, their sidebars
    (clock rows, the open item / particle fx panels) at most 5 times a second - redrawing every panel at 60 Hz made
    playback crawl while a big fx node was selected"""
    wm = bpy.context.window_manager
    now = time.perf_counter()
    ui = not throttle_ui or now - _ui_redraw[0] >= 0.2
    if ui:
        _ui_redraw[0] = now
    for win in wm.windows if wm else ():
        for area in win.screen.areas:
            if area.type not in ("VIEW_3D", "IMAGE_EDITOR"):  # sidebar rows + UV editor atlas overlay follow the clock
                continue
            if ui:
                area.tag_redraw()
            else:
                for region in area.regions:
                    if region.type == "WINDOW":
                        region.tag_redraw()

def apply_preview(scene):
    if not scene.tm_preview_enabled or _busy[0]:
        return
    _busy[0] = True
    try:
        try:
            from .maps.phase import sync_phase_copies
            sync_phase_copies(scene)     # placements with a phase offset show their phase copy
        except Exception as err:
            print("Blendermania phase preview:", err)
        commit_edits()
        cols = _scoped_moving_collections(scene)
        names = {c.as_pointer() for c in cols}      # identities, not names (linked items / phase copies)
        _adopt_new_objects([c for c in cols if c.as_pointer() in _scoped[0]])
        t_shown, t_ms = _t[0], current_time_ms(scene)
        _t[0] = t_ms
        cache = {}
        if names != _scoped[0]:
            # scope changed: objects leaving it go back to rest, entering ones are captured at rest
            keep = set()
            for c in cols:
                keep.update(_objects_to_track(c))
            _restore_objects([o for c in _moving_collections() if c.as_pointer() not in names
                              for o in _objects_to_track(c) if o not in keep])
            capture_rest([c for c in cols if c.as_pointer() not in _scoped[0]], t_shown)
            _scoped[0] = names
        for col in cols:
            M = total_matrix(col, t_ms, cache)
            objs = _objects_to_track(col)
            for ob in sorted(objs, key=_depth):         # parents first: a child's pose is read after its parent's write
                if not has_rest(ob):
                    # object added while the preview is on, not yet adopted (collection entering the scope)
                    _store_rest(ob, M.inverted_safe() @ world_of(ob))
                prev = _written.get(ob.as_pointer())
                if prev is not None and prev[1] == M:
                    continue            # pose unchanged (commit_edits already took over edits): skip the write
                if not (ob.parent and ob.parent in objs):
                    set_world(ob, M @ rest_matrix(ob))
                # children follow their parent, but are tracked too: commit_edits takes over their own edits
                _written[ob.as_pointer()] = (ob, M.copy(), world_of(ob), col)
        try:
            from .MovingTexturePreview import apply as apply_moving_textures
            apply_moving_textures(cols, t_ms)    # atlas cells of moving groups with a moving texture
        except Exception as err:
            print("Blendermania moving texture preview:", err)
    finally:
        _busy[0] = False

@persistent
def tm_preview_handler(scene, depsgraph=None):
    if scene.tm_preview_use_timeline:
        apply_preview(scene)
        apply_uv_anims(scene)
        scr = bpy.context.screen
        redraw_viewports(throttle_ui=bool(scr and scr.is_animation_playing))    # active segment rows / UV editor overlay

@persistent
def tm_detect_edits(scene, depsgraph):
    if _busy[0] or not scene.tm_preview_enabled:
        return
    if not depsgraph.id_type_updated('OBJECT'):
        return
    scr = bpy.context.screen
    if scr and scr.is_animation_playing:
        return                      # never commit during playback
    if abs(current_time_ms(scene) - _t[0]) > 1e-6:
        return                      # time moved: apply_preview will commit with the matching M
    _busy[0] = True
    try:
        commit_edits()
    finally:
        _busy[0] = False

@persistent
def tm_undo_redo(scene, depsgraph=None):
    _written.clear()                         # tm_rest and matrix_world are undone together
    from .MaterialAssetsLibrary import invalidate_missing_library_state
    invalidate_missing_library_state()       # undone material replacement / library relink
    apply_preview(bpy.context.scene)

# ---------- manual playback ----------
_last = [0.0]

# Mouse input pauses the own clock. After a press Blender waits to tell a click from a drag; any data change in
# that time refreshes the transform gizmo, which then hides itself (WM_GIZMOGROUPTYPE_DELAY_REFRESH_FOR_TWEAK):
# the drag misses the gizmo arrow and becomes a box select. So nothing is written from a press in a 3D view until
# its release, nor while a transform runs (the moved objects would fight the clock).
_hold = {"pressed": False, "since": 0.0, "modal_seen": False}
_HOLD_TIMEOUT = 3.0          # a release eaten by a popup / gesture without a modal operator never reaches the watcher
# no MIDDLEMOUSE: it navigates the view (orbit / pan / zoom) and never starts an edit; inside a running transform
# it picks the axis, and a transform holds the clock anyway (_transform_running)
_MOUSE_BUTTONS = {"LEFTMOUSE", "RIGHTMOUSE", "PEN", "ERASER"}


def _transform_running() -> bool:
    wm = bpy.context.window_manager
    for win in wm.windows if wm else ():
        for op in getattr(win, "modal_operators", ()):
            if op.bl_idname.startswith(("TRANSFORM_OT", "VIEW3D_OT_select_box", "VIEW3D_OT_select_lasso",
                                        "VIEW3D_OT_select_circle", "GIZMOGROUP_OT", "GIZMO_OT")):
                return True
    return False


def input_holds_clock() -> bool:
    """True while a mouse button pressed in a 3D view is down or a transform / gizmo drag runs"""
    if _transform_running():
        _hold["modal_seen"] = True
        return True
    if _hold["pressed"]:
        # the modal operator started by the press consumed the release: it is over now
        if _hold["modal_seen"] or time.perf_counter() - _hold["since"] > _HOLD_TIMEOUT:
            _hold["pressed"] = False
    _hold["modal_seen"] = False
    return _hold["pressed"]


def _in_view3d(win, x, y) -> bool:
    for area in win.screen.areas if win.screen else ():
        if area.type == "VIEW_3D":
            for region in area.regions:
                if region.type == "WINDOW" and region.x <= x < region.x + region.width \
                        and region.y <= y < region.y + region.height:
                    return True
    return False


class TM_OT_PreviewInputWatch(bpy.types.Operator):
    """passive: notes mouse presses in 3D views while the own clock plays (see _hold), passes every event on"""
    bl_idname = "tm.preview_input_watch"
    bl_label = "Preview Input Watch"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        scene = context.scene
        if scene is None or not scene.tm_preview_playing or scene.tm_preview_use_timeline:
            _hold["pressed"] = False
            return {'FINISHED', 'PASS_THROUGH'}
        if event.type in _MOUSE_BUTTONS:
            if event.value == "PRESS" and _in_view3d(context.window, event.mouse_x, event.mouse_y):
                _hold.update(pressed=True, since=time.perf_counter(), modal_seen=False)
            elif event.value == "RELEASE":
                _hold["pressed"] = False
        return {'PASS_THROUGH'}


def _watching(win) -> bool:
    return any(op.bl_idname == "TM_OT_preview_input_watch" for op in getattr(win, "modal_operators", ()))


def _start_input_watch():
    wm = bpy.context.window_manager
    for win in wm.windows if wm else ():
        if _watching(win):
            continue
        try:
            with bpy.context.temp_override(window=win, screen=win.screen):
                bpy.ops.tm.preview_input_watch('INVOKE_DEFAULT')
        except Exception as err:
            print("Blendermania preview input watch:", err)


def _tick():
    """own clock: never touches the timeline (no frame changes -> no keyframe evaluation / auto keying)"""
    scene = bpy.context.scene
    if scene is None or not scene.tm_preview_playing or scene.tm_preview_use_timeline or not any_preview_active(scene):
        return None
    now = time.perf_counter()
    dt, _last[0] = now - _last[0], now
    if input_holds_clock():
        return 1 / 60                                               # paused while the mouse edits (see _hold)
    _clock[0] += dt * 1000.0 * scene.tm_preview_speed
    apply_preview(scene)
    apply_uv_anims(scene)
    redraw_viewports(throttle_ui=True)                              # overlays (particles, trees) read the clock on draw
    return 1 / 60

def _start_tick():
    _last[0] = time.perf_counter()
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick)
    # a timer has no window context: start the watcher right after
    if not bpy.app.timers.is_registered(_start_input_watch):
        bpy.app.timers.register(_start_input_watch, first_interval=0.0)

# ---------- scope watcher ----------
_scope_key = [None]

def _current_scope_key(scene):
    scope = scope_collection(scene)
    return scope.as_pointer() if scope is not None else None

def _scope_watch():
    """the active collection has no update callback: poll it while a preview is on"""
    scene = bpy.context.scene
    if scene is None or not any_preview_active(scene):
        _scope_key[0] = None
        return None
    key = _current_scope_key(scene)
    if key != _scope_key[0]:
        _scope_key[0] = key
        apply_preview(scene)
        apply_uv_anims(scene)
        redraw_viewports()
    return 0.25

def _start_scope_watch():
    if not bpy.app.timers.is_registered(_scope_watch):
        bpy.app.timers.register(_scope_watch, first_interval=0.25)

def _u_scope(self, ctx):
    _scope_key[0] = _current_scope_key(self)
    apply_preview(self)
    apply_uv_anims(self)
    redraw_viewports()

# ---------- update callbacks ----------
def _u_enabled(self, ctx):
    if self.tm_preview_enabled:
        _scoped[0] = set()
        apply_preview(self)          # captures the rest of the collections in scope
        _start_scope_watch()
        if self.tm_preview_playing and not self.tm_preview_use_timeline:
            _start_tick()
    else:
        restore_rest()
        _clear_phase_copies(self)

def _clear_phase_copies(scene=None):
    try:
        from .maps.phase import clear_phase_copies
        clear_phase_copies(scene)
    except Exception as err:
        print("Blendermania phase preview:", err)

def _get_time(self):
    return _clock[0]

def _set_time(self, value):
    _clock[0] = max(0.0, value)

def _u_time(self, ctx):
    """time set in the panel / by a script; the playing clock (_tick) never comes here"""
    if not self.tm_preview_use_timeline:
        apply_preview(self)
        apply_uv_anims(self)
        redraw_viewports()

def _u_mode(self, ctx):
    if self.tm_preview_use_timeline:
        self.tm_preview_playing = False   # the timeline plays now (Space)
    apply_preview(self)
    apply_uv_anims(self)
    redraw_viewports()

def _u_speed(self, ctx):
    if self.tm_preview_use_timeline:      # the timeline time is scaled: the pose at this frame changes
        apply_preview(self)
        apply_uv_anims(self)
        redraw_viewports()

def _u_playing(self, ctx):
    if self.tm_preview_playing and not self.tm_preview_use_timeline:
        _start_tick()

def _u_uv_anims(self, ctx):
    from .UvAnimPreview import set_time
    set_time(self)                        # off: time 0 = offset 0
    on_preview_toggled(self)

def _u_light_anims(self, ctx):
    from .LightAnimPreview import apply as apply_light_anims
    apply_light_anims(self)               # off: restores the lights' own power/colour
    on_preview_toggled(self)


@persistent
def tm_light_anims_save_pre(_dummy=None):
    """never save the preview's power/colour: the user's values go into the file"""
    from .LightAnimPreview import restore_all
    restore_all()


@persistent
def tm_light_anims_save_post(_dummy=None):
    scene = bpy.context.scene
    if scene is not None and getattr(scene, "tm_preview_light_anims", False):
        from .LightAnimPreview import apply as apply_light_anims
        apply_light_anims(scene)


def on_preview_toggled(scene):
    """an overlay preview (particles / trees) was switched on: keep a running clock going"""
    if any_preview_active(scene):
        _start_scope_watch()
    if scene.tm_preview_playing and not scene.tm_preview_use_timeline and any_preview_active(scene):
        _start_tick()

@persistent
def tm_preview_load(_dummy=None):
    """a saved 'playing' state has no timer after loading: restart it"""
    _clock[0] = 0.0
    restamp_rests()                       # session_uids are new after loading
    from .MovingTexturePreview import repair_all as repair_moving_texture_switches
    repair_moving_texture_switches()      # packed library materials saved with the preview's switch
    from .MaterialAssetsLibrary import relink_library_versions
    relink_library_versions()             # linked library materials of an older library version folder
    from .MaterialAssetsLibrary import check_missing_library
    check_missing_library()               # library file gone: count for the panel button (no popup, no repair)
    scene = bpy.context.scene
    if scene is not None and not getattr(scene, "tm_preview_enabled", False):
        _clear_phase_copies(scene)        # saved while the preview was on
        from .MovingTexturePreview import clear_all as clear_moving_textures
        clear_moving_textures()
    if scene is not None and (getattr(scene, "tm_preview_playing", False) or any_preview_active(scene)):
        on_preview_toggled(scene)

def disable_animation_preview(scene=None):
    """turn the preview off and restore all objects to their rest transforms"""
    scene = scene or bpy.context.scene
    if getattr(scene, "tm_preview_enabled", False):
        scene.tm_preview_enabled = False   # update callback restores the rest matrices
    else:
        restore_rest()
    try:
        bpy.context.view_layer.update()    # rests are written as loc/rot/scale: matrix_world for the export
    except Exception:
        pass

_PROPS = ("enabled", "use_timeline", "time", "speed", "playing", "show_range", "uv_anims", "light_anims",
          "active_collection_only")

def register_animation_preview():
    S = bpy.types.Scene
    S.tm_preview_enabled = BoolProperty(name="Moving Parts", default=False, update=_u_enabled,
                                        description="Preview moving groups (translation/rotation animations, flipbook texture cells). "
                                                    "Moves the objects while active, restored when switched off")
    S.tm_preview_use_timeline = BoolProperty(name="Sync with Timeline", default=False, update=_u_mode,
                                             description="Use the Blender timeline as preview clock (frame start = 0 s) "
                                                         "instead of the own clock. Beware of Auto Keying when moving "
                                                         "objects while scrubbing")
    S.tm_preview_time = FloatProperty(name="Time (ms)", min=0.0, step=1000, get=_get_time, set=_set_time, update=_u_time)
    S.tm_preview_speed = FloatProperty(name="Speed", default=1.0, min=0.0, soft_max=4.0, update=_u_speed,
                                       description="Preview speed, also with 'Sync with Timeline' (time = frames "
                                                   "since frame start / fps x speed). Below 1 = slow motion. "
                                                   "Blender's frame rate (fps) changes the smoothness, not the speed")
    S.tm_preview_playing = BoolProperty(name="Play", default=False, update=_u_playing)
    S.tm_preview_show_range = BoolProperty(name="Show Range", default=False)
    S.tm_preview_uv_anims = BoolProperty(name="UV Anims", default=False, update=_u_uv_anims,
                                         description="Preview the UV animations of custom materials (TIAdd glow) "
                                                     "in Material Preview / Rendered shading")
    S.tm_preview_light_anims = BoolProperty(name="Light Anims", default=False, update=_u_light_anims,
                                            description="Preview light animations: power and colour of animated "
                                                        "lights follow the clock (restored when switched off)")
    S.tm_preview_active_collection_only = BoolProperty(
        name="Active Collection Only", default=True, update=_u_scope,
        description="Preview only the item of the selected active object, else of the active collection (moving parts, FX, tree leaves, "
                    "UV animations). Scene Collection active = everything")
    bpy.utils.register_class(TM_OT_PreviewInputWatch)
    H = bpy.app.handlers
    H.frame_change_post.append(tm_preview_handler)
    H.depsgraph_update_post.append(tm_detect_edits)
    H.undo_post.append(tm_undo_redo)
    H.redo_post.append(tm_undo_redo)
    H.load_post.append(tm_preview_load)
    H.save_pre.append(tm_light_anims_save_pre)
    H.save_post.append(tm_light_anims_save_post)

def unregister_animation_preview():
    H = bpy.app.handlers
    for lst, fn in ((H.frame_change_post, tm_preview_handler),
                    (H.depsgraph_update_post, tm_detect_edits),
                    (H.undo_post, tm_undo_redo),
                    (H.redo_post, tm_undo_redo),
                    (H.load_post, tm_preview_load),
                    (H.save_pre, tm_light_anims_save_pre),
                    (H.save_post, tm_light_anims_save_post)):
        if fn in lst:
            lst.remove(fn)
    for fn in (_tick, _scope_watch, _start_input_watch):
        if bpy.app.timers.is_registered(fn):
            bpy.app.timers.unregister(fn)
    restore_rest()
    _clear_phase_copies()
    from .LightAnimPreview import restore_all as restore_lights
    restore_lights()
    for n in _PROPS:
        delattr(bpy.types.Scene, "tm_preview_" + n)
    _hold["pressed"] = False
    bpy.utils.unregister_class(TM_OT_PreviewInputWatch)   # running watchers end with their class
