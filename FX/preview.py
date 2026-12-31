"""Approximate particle preview, drawn as a viewport overlay.

NOT the game: only fields with a clear meaning are used. Nothing is added to the
scene (no objects, collections, meshes or materials), so nothing can be exported by
accident. Particles are simulated from the timeline time (deterministic, scrubbing
works) and drawn as camera facing sprites with the GPU model's bitmap asset.

Taken from every GPU model of the effect:
    LifeMax, LifeVar01              lifetime and its randomness (s)
    SizeMax, SizeVar01              start size and its randomness
    SizeEndScale                    size at the end of life (linear over life)
    Weight x gravity scale          vertical acceleration in m/s² (sign tested in game: < 0 falls, magnitude a guess)
    Viscosity                       linear air drag (1/s; 0 keeps the speed, 10 stops at once, tested in game)
    Intensity                       brightness of the sprite
    IntensityFadeIn/Out, IntensityPower, IntensityVariation
                                    fade in/out as fraction of the life, power-shaped fade out (power 0 = no fade),
                                    per particle brightness (can be switched off)
    EffectNode U09 (DOVExpr)        particles travel along -DOV (tested in game: default float3(0,0,-1) emits
                                    towards TM +Z = Blender -Y of the empty)
    EffectNode U02 / U03            local offset (rotates with the empty) / world offset (float3 constants only)
    EffectNode U12                  DOVAndUpAreLocalSpace: 0 = direction and shape in world axes
    Bitmap, TextureAtlasDimX/Y      texture; atlas cells first / over life / random (how the game picks is unknown)
GPU spawn (in-game tests, option "From GPU spawn"): U04 rate, U11 speed, U12 speed variation, U13 cone half angle,
U10 vertical speed, U15 shape: 1 sphere (U16/U17 radius, U18/U19 pitch; pitch 0 = a line ahead), 2 ring (U20 radius, U21 width, U25 arc, U22/U23
axial start/end, U24 arc start, U26 outward / U27 sideways speed as in the game's shader), 3 box (U28 centre + size,
TM axes).
U08 max particles (no new particle while the pool is full), U01 rate mode 0 (approximated: keeps the pool full).
GPU model look: rotation (c002_U13 on/off, Rotation + RotationVariation turns/s), additive glow (c002_U10/U11),
distortion (c002_U04, drawn faint), hue (UseEmitterHue + UseHueShift with node LinearHue01 / HueLightness,
UseHueShift alone: Hue), UseEnergyOverLife (white -> red), reverse direction (c000_U04), loop period
(c000_U02, short stop at the end of each period, guess).
Expressions ("Use expressions", FX/fxexpr.py): per particle birth the system's variable updates and the
emitter's conditions are evaluated, then its rate multiplier (U05), local/world offset (U02/U03), direction
(U09), hue (U14), lightness (U15) and ambient light (U07, 0 dark .. 3 bright). Unknown inputs are 0.
Preview only (never exported): shape, size, spread, rate and speed when "From GPU spawn" is off.

Veget tree propagation (falling leaves of TreeModel collections, ``VegetTreeProperties``):
    propagation_emission_positions  emitters, relative to the tree model (its first mesh, location + rotation)
    propagation_emission_spawn_radius  random spawn disc (horizontal, at the position's height) around each position
    propagation_leaf_per_second     leaves per second (all positions together) x preview rate factor
    propagation_cone_half_angle     fall direction cone around straight down
    propagation_leaf_size           leaf size
    propagation_base_color, _atlas_grid  texture, one random atlas cell per leaf
Preview only: rate factor, fall speed, spin and leaf life; leaves die after the life, or at the tree
mesh's height when they started above it.
Not used: ground gen point count (meaning unknown), normal bitmap.
"""
import colorsys
import heapq
import itertools
import math
import re
import struct
import time

import bpy
import gpu
import numpy as np
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector

from . import bridge, fxexpr
from ..ui import Colors
from .props import OBJECT_ATTR, is_fx_node, settings_of

PREVIEW_ATTR = "tm_fx_preview"
GPU_MODEL = "CPlugParticleGpuModel"
LEGACY_NAMES = ("_ignore_TMFX_Preview", "TMFX_Preview")   # scene data of the old particle system preview

SHAPES = [("POINT", "Point", "Spawn at the empty"),
          ("SPHERE", "Sphere", "Spawn inside a sphere around the empty"),
          ("BOX", "Box", "Spawn inside a cube around the empty")]
ATLAS = [("LIFE", "Over life", "Step through the atlas cells over the particle life"),
         ("RANDOM", "Random", "One random atlas cell per particle"),
         ("FIRST", "First cell", "Always the first (top left) cell")]
# distance of the camera the preview simulates for LodZMin (metres), set from the preview settings
CAMERA_METERS = [20.0]
CAMERA_ZOOM = 0.38366      # LodZMin = zoom * (metres - 1), the usual race camera (tested in game)
FRAME_SECONDS = 1.0 / 60.0
# UISequence value the preview simulates ('' = map editor, where the game sets no phase); set from the preview settings
UI_SEQUENCE = [""]
GAME_PHASES = [("EDITOR", "Editor", "As in the map editor and its test drive: no game phase (UISequence == 'Playing' "
                "is false, != 'Podium' is true)"),
               ("Playing", "Playing", "Driving in play mode (UISequence 'Playing')"),
               ("Intro", "Intro", "Map intro before the start (UISequence 'Intro')"),
               ("Finish", "Finish", "After crossing the finish (UISequence 'Finish')"),
               ("EndRound", "End Round", "End of the round (UISequence 'EndRound')"),
               ("Podium", "Podium", "Podium after the race (UISequence 'Podium')")]


SCOPES = [("ACTIVE", "Active", "Only the active FX empty"),
          ("ALL", "All", "Every visible FX empty of the scene")]


def _redraw(self=None, context=None):
    wm = bpy.context.window_manager
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def _toggled(self=None, context=None):
    """keep the shared preview clock (Blendermania > Preview) running when an overlay is switched on"""
    from ..utils.Animations import on_preview_toggled
    on_preview_toggled(bpy.context.scene)
    _redraw()


def preview_time_s(scene) -> float:
    """shared preview clock (own clock or timeline, see utils.Animations.current_time_ms) in seconds"""
    from ..utils.Animations import current_time_ms
    return current_time_ms(scene) / 1000.0


class FXPreview(bpy.types.PropertyGroup):
    show: BoolProperty(name="FX Preview", default=False, update=_toggled,
                       description="Preview FX in the viewport: approximate particles (overlay, adds nothing to the scene) and sounds while the clock runs")
    scope: EnumProperty(name="Show", items=SCOPES, default="ACTIVE", update=_redraw)   # unused, kept for saved files
    shape: EnumProperty(name="Shape", items=SHAPES, default="POINT", update=_redraw)
    radius: FloatProperty(name="Spawn size", default=0.5, min=0.0, update=_redraw, description="Preview only")
    use_spawn: BoolProperty(name="From GPU spawn", default=True, update=_redraw,
                            description="Shape, cone, rate and speeds from the GPU spawn fields found in game tests "
                                        "(the manual shape, size, rate, speed and spread below are ignored)")
    use_expressions: BoolProperty(name="Use expressions", default=True, update=_redraw,
                                  description="Evaluate the effect node expressions per particle birth: Time, "
                                              "variables, conditions, rate multiplier, offsets, direction, hue, ambient "
                                              "light. Off: only constant values (faster)")
    rate: FloatProperty(name="Rate /s", default=20.0, min=0.1, soft_max=500.0, update=_redraw, description="Preview only")
    speed: FloatProperty(name="Speed", default=0.5, min=0.0, update=_redraw,
                         description="Preview only: start speed along the emission direction (-DOV of the effect node, "
                                     "default TM +Z = Blender -Y of the empty; sphere/box: outwards)")
    spread: FloatProperty(name="Spread", default=0.2, min=0.0, max=1.0, subtype="FACTOR", update=_redraw,
                          description="Preview only: random direction added to the start speed")
    gravity: FloatProperty(name="Gravity scale", default=1.0, soft_min=0.0, soft_max=2.0, update=_redraw,
                           description="Vertical acceleration = Weight x this in m/s² (Weight < 0 falls, > 0 rises, "
                                       "tested in game; the magnitude is a guess)")
    atlas: EnumProperty(name="Atlas", items=ATLAS, default="LIFE", update=_redraw)
    fade: BoolProperty(name="Fade (guess)", default=True, update=_redraw,
                       description="Fade in over IntensityFadeIn, fade out from IntensityFadeOut (fractions of the life) "
                                   "with IntensityPower as curve exponent; IntensityVariation varies the brightness")
    max_fx: IntProperty(name="Max FX systems", default=8, min=1, soft_max=64, update=_redraw,
                        description="FX placements drawn at once: the active and selected ones first, then the nearest "
                                    "to the view. A big active collection (hundreds of FX) would make every redraw slow")
    max_particles: IntProperty(name="Max particles", default=2000, min=10, soft_max=10000, update=_redraw,
                               description="Per GPU model / tree model, keeps the viewport responsive")
    game_phase: EnumProperty(name="Game Phase", items=GAME_PHASES, default="EDITOR", update=_redraw,
                             description="Game phase the preview simulates for FX that read UISequence (Input Context "
                                         "arena state): e.g. Podium to see a podium effect")
    camera_distance: FloatProperty(name="Camera Distance", default=20.0, min=1.0, soft_max=500.0, subtype="DISTANCE",
                                   update=_redraw,
                                   description="Camera distance the preview simulates for FX that read LodZMin (e.g. "
                                               "the variable template Camera Distance). The view does not count. "
                                               "Variables that remember something, like 'seconds since', are only "
                                               "right in the game")
    sound: BoolProperty(name="FX Sound", default=True,
                        description="While the preview clock runs, play sound emitter nodes when their conditions "
                                    "turn true (Play once) or while they are true. Not positional")
    # veget tree propagation
    show_trees: BoolProperty(name="Tree Leaves", default=False, update=_toggled,
                             description="Draw the falling leaves of every visible tree model with Leaf Animation enabled (overlay)")
    leaf_fall_speed: FloatProperty(name="Fall speed", default=1.0, min=0.01, soft_max=5.0, unit="VELOCITY",
                                   update=_redraw, description="Preview only: how fast leaves fall")
    leaf_rate: FloatProperty(name="Rate factor", default=0.1, min=0.0, soft_max=1.0, subtype="FACTOR", update=_redraw,
                             description="Preview only: multiplies Leaves Per Second. The game shows fewer leaves than the "
                                         "setting suggests; 0.1 matched the game in a test")
    leaf_life: FloatProperty(name="Leaf life", default=8.0, min=0.1, soft_max=10.0, unit="TIME_ABSOLUTE", update=_redraw,
                             description="Preview only: leaves disappear after this time or when they reach the ground. "
                                         "No tree setting is known for it; 8 s matched the game in a test")
    leaf_spin: FloatProperty(name="Spin", default=1.0, min=0.0, soft_max=5.0, update=_redraw,
                             description="Preview only: leaf rotation speed (turns per second, randomised)")


# ------------------------------------------------------------------ simulation (pure)
def _rnd(i: int, k: int, seed: int) -> float:
    """Deterministic hash -> [0, 1): particle ``i`` (int or int64 array), channel ``k``."""
    x = (i * 73856093 ^ k * 19349663 ^ seed * 83492791) & 0xFFFFFFFF
    x ^= x >> 13
    x = (x * 0x5BD1E995) & 0xFFFFFFFF
    x ^= x >> 15
    return x / 4294967296.0


TM_FORWARD = (0.0, 0.0, -1.0)   # default emitter forward axis (EffectNode expression), Trackmania space


def tm_to_blender(v) -> Vector:
    """Trackmania (Y up, -Z forward) -> Blender (Z up, +Y forward) axes: (x, y, z) -> (x, -z, y)."""
    return Vector((v[0], -v[2], v[1]))


def parse_float3(expr):
    """``float3(a,b,c)`` / ``float3(a)`` -> (a, b, c); None for anything else (variables, functions)."""
    import re
    m = re.fullmatch(r"\s*float3\(([^()]*)\)\s*", expr or "")
    if not m:
        return None
    try:
        parts = [float(x) for x in m.group(1).split(",")]
    except ValueError:
        return None
    if len(parts) == 1:
        parts = parts * 3
    return tuple(parts) if len(parts) == 3 else None


# Per-particle start values only depend on the particle index (birth = i / rate), never on the time. They are computed for
# all particles born in a time span at once (numpy) and kept, so a frame only picks the ones alive at its time. fx nodes
# with the same emitter share them. Least recently used entries are dropped; the limit grows with the emitters one redraw
# needs (a master + its White twin = 210 emitters overflowed a fixed 128 and cleared the cache every frame).
_SIM_CACHE = {}         # emitter key -> _Emission, oldest first
_SIM_CACHE_MIN = 256
_SIM_CACHE_MAX = [_SIM_CACHE_MIN]   # set by _draw: 2 x the emitters simulated in the last redraw
_LOOKAHEAD_S = 2.0      # births computed ahead of the clock: one batch for ~100 frames costs about the same as for one


def _value_key(v):
    """hashable fingerprint of a model value (dicts, lists, vectors, compiled expressions)"""
    if isinstance(v, dict):
        return tuple(sorted((k, _value_key(x)) for k, x in v.items()))
    if isinstance(v, (list, tuple)):
        return tuple(_value_key(x) for x in v)
    if isinstance(v, Vector):
        return tuple(v)
    if isinstance(v, fxexpr.Expr):
        return ("expr", v.text)
    return v


_SIM_PREVIEW_KEYS = ("shape", "radius", "rate", "speed", "spread", "max_particles", "use_spawn")

# start values of a particle, one row of floats per particle in an (n, PARTICLE_WIDTH) array:
# (name, width, default when neither the particle nor the model has a value). Add a field here and fill it in _births.
PARTICLE_FIELDS = (("pos", 3, (0.0, 0.0, 0.0)), ("vel", 3, (0.0, 0.0, 0.0)), ("vertical", 1, 0.0),
                   ("life", 1, 1.0), ("size", 1, 0.0), ("r", 1, 0.0), ("r2", 1, 0.0),
                   ("angle0", 1, 0.0), ("spin", 1, 0.0),
                   ("local_offset", 3, (0.0, 0.0, 0.0)), ("world_offset", 3, (0.0, 0.0, 0.0)),
                   ("rgb", 3, (1.0, 1.0, 1.0)))
PCOL = {}               # field name -> column index (width 1) or slice (width 3) of a particle row
_w = 0
for _name, _width, _default in PARTICLE_FIELDS:
    PCOL[_name] = _w if _width == 1 else slice(_w, _w + _width)
    _w += _width
PARTICLE_WIDTH = _w
del _w, _name, _width, _default


def clear_simulation_cache():
    _SIM_CACHE.clear()


def _pick(vals: dict, sel) -> dict:
    """evaluated node values of the particles ``sel`` (constants stay as they are)"""
    one = lambda v: v[sel] if isinstance(v, np.ndarray) else v
    return {k: tuple(one(x) for x in v) if isinstance(v, tuple) else one(v) for k, v in vals.items()}


def _births(i, m, p, seed, spawn, rate, life_max) -> tuple:
    """(index, birth, life, start value rows) of the particles with the indices ``i`` (int64 array) that are emitted"""
    period, prog, vals = m.get("loop_period", 0.0), m.get("program"), {}
    if period > 0.0:
        i = i[(i / rate / period) % 1.0 <= 0.95]     # short stop at the end of each period (guess)
    if prog is not None:
        rnd = lambda site: _rnd(i, 21 + site, seed)
        active = program_active(prog, i / rate * 1000.0, rnd)
        i = i[active] if isinstance(active, np.ndarray) else i if active else i[:0]
        if len(i):                                   # else: a condition above the emitter is false, nothing to evaluate
            vals = program_values(prog, i / rate * 1000.0, rnd)
    emitted = _rnd(i, 13, seed) < vals.get("rate", m.get("rate_mul", 1.0))   # SpawnFreqModifier: <= 0 stops, 0.5 halves
    i, vals = i[emitted], _pick(vals, emitted)
    n = len(i)
    rows = np.empty((n, PARTICLE_WIDTH))
    if not n:
        return i, np.zeros(0), np.zeros(0), rows
    node = _apply_node_values({}, vals, m)
    for name, _width, default in PARTICLE_FIELDS:
        rows[:, PCOL[name]] = node.get(name, m.get(name, default))
    life = life_max * (1.0 - min(0.99, max(0.0, m["LifeVar01"])) * _rnd(i, 0, seed))
    forward = np.array(node.get("forward", m.get("forward", (0.0, -1.0, 0.0))), dtype=np.float64).reshape(-1, 3)
    if spawn:
        pos, vel = _spawn_particles(spawn, forward, i, seed)
    else:
        pos, vel = _manual_particles(p, forward, i, seed)
    rows[:, PCOL["pos"]], rows[:, PCOL["vel"]], rows[:, PCOL["life"]] = pos, vel, life
    rows[:, PCOL["vertical"]] = spawn["vertical"] if spawn else 0.0
    rows[:, PCOL["size"]] = m["SizeMax"] * (1.0 - min(1.0, max(0.0, m["SizeVar01"])) * _rnd(i, 9, seed))
    rows[:, PCOL["rgb"]] = _birth_colour(m, *(np.broadcast_to(node.get(k, m.get(k, d)), n)
                                              for k, d in (("node_hue", -1.0), ("node_light", 0.5), ("ambient", 1.0))))
    rows[:, PCOL["r"]], rows[:, PCOL["r2"]] = _rnd(i, 10, seed), _rnd(i, 11, seed)
    if m.get("rotate", True):
        rows[:, PCOL["angle0"]] = 2.0 * math.pi * _rnd(i, 14, seed)
        rows[:, PCOL["spin"]] = 2.0 * math.pi * (m.get("Rotation", 0.0)
                                                 + (2.0 * _rnd(i, 15, seed) - 1.0) * m.get("RotationVariation", 0.0))
    return i, i / rate, life, rows


class _Emission:
    """emitted particles of one emitter with an index in lo..hi, in index order"""
    def __init__(self, first: int):
        self.lo, self.hi = first, first - 1
        self.parts = (np.zeros(0, dtype=np.int64), np.zeros(0), np.zeros(0), np.zeros((0, PARTICLE_WIDTH)))
        self.deaths = []            # heap: death times of the particles that fill the pool

    def extend(self, new: tuple, last: int, pool: int) -> None:
        if pool and len(new[0]):
            keep = []
            for birth, life in zip(new[1].tolist(), new[2].tolist()):
                while self.deaths and self.deaths[0] <= birth:
                    heapq.heappop(self.deaths)
                keep.append(len(self.deaths) < pool)       # pool full: no new particle until one dies
                if keep[-1]:
                    heapq.heappush(self.deaths, birth + life)
            keep = np.array(keep)
            new = tuple(c[keep] for c in new)
        self.parts = tuple(np.concatenate(c) for c in zip(self.parts, new))
        self.hi = last

    def drop_before(self, first: int) -> None:
        old = int(np.searchsorted(self.parts[0], first))
        if old:
            self.parts = tuple(c[old:] for c in self.parts)
        self.lo = max(self.lo, first)


def _sim_range(m: dict, p: dict, t: float) -> tuple:
    """(spawn, life max, pool, rate, first, last particle index) of emitter ``m`` at time ``t``"""
    spawn = m.get("spawn") if p.get("use_spawn") else None
    life_max = max(0.01, m["LifeMax"])
    pool = int(spawn["max"]) if spawn and spawn.get("max", 0) >= 1 else 0
    if spawn and spawn.get("rate_mode", 1) == 0 and pool:
        rate = pool / life_max            # rate ignored (in-game: far more particles): keep the pool full (guess)
    else:
        rate = spawn["rate"] if spawn else p["rate"]
    rate = max(0.1, rate)
    if pool and pool >= rate * life_max:
        pool = 0                           # the pool never fills up: no effect
    history = life_max * (3.0 if pool else 1.0)   # the pool needs earlier particles to know what is alive
    # pre-warm by negative indices (born before 0 s), never by shifting t: a shift of LifeMax put every emitter of a
    # system at its own time (a smoke trail 3.5 s ahead of the rocket next to it)
    first = math.floor((t - history) * rate)
    last = math.floor(t * rate)
    limit = p["max_particles"] * (20 if pool else 1)
    if last - first > limit:
        first = last - limit
    return spawn, life_max, pool, rate, first, last


def _sim_key(m: dict, p: dict, seed: int) -> tuple:
    mkey = m.get("_simkey")
    return (seed, mkey if mkey is not None else _value_key(m), tuple(p.get(k) for k in _SIM_PREVIEW_KEYS),
            UI_SEQUENCE[0], CAMERA_METERS[0])     # they change what conditions on UISequence / LodZMin emit


def sim_is_cheap(m: dict, p: dict, t: float, seed: int = 0) -> bool:
    """emitted(m, p, t, seed) only continues a cached run (no particle history to compute from scratch)"""
    if m.get("inactive"):
        return True
    entry = _SIM_CACHE.get(_sim_key(m, p, seed))
    return entry is not None and entry.lo <= _sim_range(m, p, t)[4] <= entry.hi + 1


def emitted(m: dict, p: dict, t: float, seed: int = 0) -> tuple | None:
    """Particles of an emitter that may be alive at time ``t`` (s), for GPU model values ``m`` and preview settings ``p``:
    (births, lives, rows) numpy arrays, a row per particle with its start values (columns: ``PCOL[name]``,
    PARTICLE_FIELDS; ``pos`` / ``vel`` in emitter space), None without any. Particle ``i`` is born at ``i / rate``.
    Views of the kept arrays: read only."""
    if m.get("inactive"):
        return None
    spawn, life_max, pool, rate, first, last = _sim_range(m, p, t)
    key = _sim_key(m, p, seed)
    entry = _SIM_CACHE.pop(key, None)     # re-inserted below: most recently used last
    if entry is None or first < entry.lo or first > entry.hi + 1:       # new, or the time jumped
        if len(_SIM_CACHE) >= _SIM_CACHE_MAX[0]:
            for k in list(_SIM_CACHE)[:len(_SIM_CACHE) - _SIM_CACHE_MAX[0] * 3 // 4]:
                del _SIM_CACHE[k]
        entry = _Emission(first)
        ahead_s = _LOOKAHEAD_S * _rnd(len(_SIM_CACHE), 0, seed)     # emitters started together: not all in one frame later
    else:
        ahead_s = _LOOKAHEAD_S
    _SIM_CACHE[key] = entry
    if last > entry.hi:
        entry.drop_before(first)
        ahead = last + min(p["max_particles"], math.ceil(rate * ahead_s))
        with np.errstate(all="ignore"):
            new = _births(np.arange(entry.hi + 1, ahead + 1, dtype=np.int64), m, p, seed, spawn, rate, life_max)
        entry.extend(new, ahead, pool)
    index, birth, life, rows = entry.parts
    if not len(index) or index[0] > last or index[-1] < first:
        return None
    a, b = index.searchsorted((first, last + 1))
    if b - a > p["max_particles"]:
        alive = a + np.flatnonzero(t - birth[a:b] < life[a:b])[-p["max_particles"]:]
        return birth[alive], life[alive], rows[alive]
    return (birth[a:b], life[a:b], rows[a:b]) if b > a else None


def _columns(*xyz):
    return np.stack(np.broadcast_arrays(*xyz), axis=-1)


def _unit(v, fallback):
    """rows of ``v`` with length 1 (``fallback`` for zero rows)"""
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return np.where(n < 1e-6, fallback, v / np.where(n < 1e-6, 1.0, n))


def _directions(i, k, seed):
    """random unit vectors"""
    z = 2.0 * _rnd(i, k, seed) - 1.0
    a = 2.0 * math.pi * _rnd(i, k + 1, seed)
    r = np.sqrt(np.maximum(0.0, 1.0 - z * z))
    return _columns(r * np.cos(a), r * np.sin(a), z)


def _manual_particles(p: dict, forward, i, seed: int) -> tuple:
    """(start offsets, start velocities) from the preview's own shape settings ("From GPU spawn" off)"""
    if p["shape"] == "SPHERE":
        base = _directions(i, 1, seed)
        pos = base * (p["radius"] * _rnd(i, 3, seed) ** (1.0 / 3.0))[:, None]
    elif p["shape"] == "BOX":
        pos = _columns(*((2.0 * _rnd(i, 4 + a, seed) - 1.0) * p["radius"] for a in range(3)))
        base = _unit(pos, forward)
    else:
        pos, base = np.zeros((len(i), 3)), forward
    return pos, _unit(base + _directions(i, 7, seed) * p["spread"], 0.0) * p["speed"]


def _spawn_particles(s: dict, forward, i, seed: int) -> tuple:
    """(start offsets, start velocities) of the particles ``i`` from GPU spawn values, emitter space (Blender axes);
    ``forward``: one direction per particle, or one for all (1, 3).

    In-game tests + the game's spawn shader: shape 1 sphere (radius and pitch range), shape 2 ring around the emission
    axis (radius, width, arc, axial start/end, outward / sideways speed), shape 3 box (centre + size, TM axes),
    cone half angle U13 around the direction, speed U11 +- U12. The vertical speed U10 is added by the caller."""
    helper = np.where(np.abs(forward[:, 2:]) < 0.9, (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))
    u = _unit(np.cross(forward, helper), 0.0)          # two unit vectors perpendicular to the direction
    v = _unit(np.cross(forward, u), 0.0)
    col = lambda x: np.asarray(x)[:, None]
    shape, pos = s["shape"], np.zeros((len(i), 3))
    if shape == 2:
        a = np.radians(s["arc_start"] + (s["arc_deg"] - s["arc_start"]) * _rnd(i, 1, seed))
        radial = u * col(np.cos(a)) + v * col(np.sin(a))
        r = np.maximum(0.0, s["ring_radius"] + s["ring_width"] * _rnd(i, 2, seed))
        axial = s["axial_start"] + (s["axial_end"] - s["axial_start"]) * _rnd(i, 3, seed)
        pos = radial * col(r) + forward * col(axial)
    elif shape == 3:
        c, size = s["box"][:3], s["box"][3:]
        x, y, z = (c[k] + (_rnd(i, 4 + k, seed) - 0.5) * size[k] for k in range(3))
        pos = _columns(x, -z, y)                       # tm_to_blender
    elif shape == 1:
        r0, r1 = s["sphere_from"], s["sphere_to"]
        if r1 > 0.001:                                 # the game ignores the shape below that
            r = r0 + (r1 - r0) * _rnd(i, 3, seed) ** (0.5 + 0.5 * min(1.0, max(0.0, r0 / r1)))
            c0, c1 = (math.cos(math.radians(s[k])) for k in ("pitch_from", "pitch_to"))
            c = c0 + (c1 - c0) * _rnd(i, 2, seed)
            side, a = r * np.sqrt(np.maximum(0.0, 1.0 - c * c)), 2.0 * math.pi * _rnd(i, 1, seed)
            pos = forward * col(r * c) + u * col(side * np.cos(a)) + v * col(side * np.sin(a))
    # direction inside the cone (uniform on the spherical cap)
    cone = math.radians(min(180.0, max(0.0, s["cone_deg"])))
    cos_t = 1.0 - _rnd(i, 7, seed) * (1.0 - math.cos(cone))
    sin_t = np.sqrt(np.maximum(0.0, 1.0 - cos_t * cos_t))
    phi = 2.0 * math.pi * _rnd(i, 8, seed)
    direction = forward * col(cos_t) + (u * col(np.cos(phi)) + v * col(np.sin(phi))) * col(sin_t)
    vel = direction * col(np.maximum(0.0, s["speed"] + (2.0 * _rnd(i, 12, seed) - 1.0) * s["speed_var"]))
    if shape == 2:
        vel = vel + radial * s["outward"] + np.cross(forward, radial) * s["swirl"]
    return pos, vel


# what a frame needs from a GPU model, one row per emitter (_look_row)
_LOOK = ("Weight", "Viscosity", "SizeEndScale", "IntensityFadeIn", "IntensityFadeOut", "IntensityPower",
         "IntensityVariation", "TextureAtlasDimX", "TextureAtlasDimY", "energy", "local_space")


def _look_row(m: dict) -> list:
    return [float(m[k]) for k in _LOOK]


def particles_at(items: list, placements: list, p: dict, t: float) -> tuple | None:
    """All visible particles of a frame in one go (numpy costs about the same for 20 and for 5000 particles).
    ``items``: (look row, index of its placement, births, lives, rows) per emitter with particles (``emitted``),
    ``placements``: world matrices. Returns (item index, world position (n, 3), size, alpha, atlas cell, angle, rgb (n, 3))."""
    if not items:
        return None
    owner = np.repeat(np.arange(len(items)), [len(it[2]) for it in items])
    birth, life, rows = (np.concatenate([it[k] for it in items]) for k in (2, 3, 4))
    age = t - birth
    alive = (age >= 0.0) & (age < life)
    owner, age, life, rows = owner[alive], age[alive], life[alive], rows[alive]
    if not len(owner):
        return None
    look = dict(zip(_LOOK, np.array([it[0] for it in items])[owner].T))
    place = np.array([it[1] for it in items])[owner]
    rot = np.array([mw.to_3x3().normalized() for mw in placements])[place]
    origin = np.array([mw.translation[:] for mw in placements])[place]
    turn = lambda name: np.einsum("nij,nj->ni", rot, rows[:, PCOL[name]])
    in_frame = lambda name: np.where(look["local_space"][:, None] != 0.0, turn(name), rows[:, PCOL[name]])   # node U12
    v0 = in_frame("vel")
    v0[:, 2] += rows[:, PCOL["vertical"]]
    # linear air drag (1/s, Viscosity); Weight: negative falls, positive rises (in-game tests), magnitude taken as
    # m/s² x the scale setting
    free = look["Viscosity"] < 1e-4
    drag = np.where(free, 1.0, look["Viscosity"])
    path = np.where(free, age, (1.0 - np.exp(-drag * age)) / drag)
    world = origin + turn("local_offset") + rows[:, PCOL["world_offset"]] + in_frame("pos") + v0 * path[:, None]
    world[:, 2] += look["Weight"] * p["gravity"] * np.where(free, 0.5 * age * age, (age - path) / drag)
    f = age / life
    size = rows[:, PCOL["size"]] * (1.0 + (look["SizeEndScale"] - 1.0) * f)
    alpha = np.ones_like(f)
    if p["fade"]:
        fade_in, fade_out = look["IntensityFadeIn"], look["IntensityFadeOut"]
        # IntensityPower 0 = no fade (in-game test)
        left = np.clip((1.0 - f) / np.maximum(1.0 - fade_out, 1e-9), 0.0, 1.0)
        alpha = np.where(f > fade_out, left ** np.maximum(0.0, look["IntensityPower"]), alpha)
        alpha = np.where(f < fade_in, f / np.maximum(fade_in, 1e-9), alpha)
        alpha *= 1.0 - np.clip(look["IntensityVariation"], 0.0, 1.0) * rows[:, PCOL["r2"]]
    cells = look["TextureAtlasDimX"] * look["TextureAtlasDimY"]
    step = f if p["atlas"] == "LIFE" else rows[:, PCOL["r"]] if p["atlas"] == "RANDOM" else np.zeros_like(f)
    cell = np.minimum(cells - 1.0, np.floor(step * cells)).astype(np.int64)
    angle = rows[:, PCOL["angle0"]] + rows[:, PCOL["spin"]] * age
    rgb = rows[:, PCOL["rgb"]].copy()
    burn = look["energy"] * f                          # UseEnergyOverLife: white -> red over the life
    rgb[:, 1] *= 1.0 - 0.8 * burn
    rgb[:, 2] *= 1.0 - np.minimum(1.0, 1.6 * burn)
    shown = (size > 0.0) & (alpha > 0.0)
    return tuple(c[shown] for c in (owner, world, size, alpha, cell, angle, rgb))


LEAF_MAX_LIFE = 20.0   # s, leaves that never reach the ground disappear after this


def simulate_propagation(tv: dict, p: dict, t: float, seed: int = 0) -> list:
    """Falling leaves alive at time ``t`` for tree values ``tv``.

    ``tv["positions"]`` are emitter positions relative to the item origin (Blender axes),
    the ground is at z = 0 (the tree's height). Returns dicts with ``pos`` (relative to the
    item origin), ``age``, ``life``, ``size``, ``r`` and ``angle``.
    """
    positions = tv["positions"]
    rate = tv["rate"] * p["leaf_rate"]
    if not positions or rate <= 0.0:
        return []
    cone = math.radians(min(89.9, max(0.0, tv["cone_deg"])))
    speed = max(0.01, p["leaf_fall_speed"])
    max_life = min(LEAF_MAX_LIFE, max(0.1, p["leaf_life"]))
    first = max(0, math.floor((t - max_life) * rate))
    last = math.floor(t * rate)
    if last - first > p["max_particles"] * 4:
        first = last - p["max_particles"] * 4
    out = []
    for i in range(first, last + 1):
        age = t - i / rate
        if age < 0.0:
            continue
        origin = Vector(positions[min(len(positions) - 1, int(_rnd(i, 0, seed) * len(positions)))])
        # uniform in a horizontal disc: the game spawns leaves in one plane at the emission height
        a0 = 2.0 * math.pi * _rnd(i, 1, seed)
        d0 = tv["radius"] * math.sqrt(_rnd(i, 3, seed))
        start = origin + Vector((math.cos(a0) * d0, math.sin(a0) * d0, 0.0))
        # direction inside the cone around -Z
        a = 2.0 * math.pi * _rnd(i, 4, seed)
        tilt = math.acos(1.0 - _rnd(i, 5, seed) * (1.0 - math.cos(cone)))
        direction = Vector((math.sin(tilt) * math.cos(a), math.sin(tilt) * math.sin(a), -math.cos(tilt)))
        fall = -direction.z * speed
        # the tree's height only ends leaves that started above it; emitters at or below it use the full life
        life = min(max_life, start.z / fall) if start.z > 0.0 else max_life
        if age >= life:
            continue
        # gentle sway (preview only)
        sway = Vector((math.sin(age * 2.1 + 6.0 * _rnd(i, 6, seed)),
                       math.cos(age * 1.7 + 6.0 * _rnd(i, 7, seed)), 0.0))
        pos = start + direction * (speed * age) + sway * (0.15 * min(1.0, age))
        spin = (2.0 * _rnd(i, 8, seed) - 1.0) * p["leaf_spin"] * 2.0 * math.pi
        out.append({"pos": pos, "age": age, "life": life, "size": tv["size"], "r": _rnd(i, 9, seed),
                    "angle": 2.0 * math.pi * _rnd(i, 10, seed) + spin * age})
    if len(out) > p["max_particles"]:
        out = out[-p["max_particles"]:]
    return out


def leaf_alpha(q: dict) -> float:
    """Short fade in after spawning and before touching the ground."""
    life = q["life"]
    return max(0.0, min(1.0, q["age"] / 0.2, (life - q["age"]) / 0.3)) if life > 0.0 else 0.0


# ------------------------------------------------------------------ model gathering
def _spawn_values(spawn):
    """Values of a GPU spawn's Spawn struct (meanings from in-game tests, see the overlay)."""
    if spawn is None:
        return None
    g = lambda k: float(getattr(spawn, k, 0.0) or 0.0)
    shape = getattr(spawn, "U15", 1)
    try:
        shape = int(shape)
    except (TypeError, ValueError):
        shape = 1
    box = getattr(spawn, "U28", None)
    try:
        rate_mode = int(getattr(spawn, "U01", 1))
    except (TypeError, ValueError):
        rate_mode = 1
    return {"rate": g("U04"), "rate_mode": rate_mode, "max": g("U08"), "speed": g("U11"), "speed_var": g("U12"),
            "cone_deg": g("U13"), "vertical": g("U10"), "shape": shape,
            "sphere_from": g("U16"), "sphere_to": g("U17"),              # shape 1
            "pitch_from": g("U18"), "pitch_to": g("U19"),
            "ring_radius": g("U20"), "ring_width": g("U21"),             # shape 2
            "axial_start": g("U22"), "axial_end": g("U23"), "arc_deg": g("U25"),
            "arc_start": g("U24"), "outward": g("U26"), "swirl": g("U27"),
            "box": [float(x) for x in box] if box is not None and len(box) == 6 else [0.0] * 6}  # shape 3


def _model_values(gm, node=None, spawn=None, settings=None, node_path="", use_expressions=True,
                  system=None) -> dict:
    """GPU model values; ``node`` is its effect node (direction / offset / colour expressions), ``spawn`` the sibling
    GPU spawn's Spawn struct, if any. With ``use_expressions`` the node's expressions, variables and conditions are
    evaluated per particle birth (``m["program"]``); otherwise only float3/number constants are read. ``system``:
    system_program of the settings, shared by its emitters."""
    g = lambda k, d: getattr(gm, k, d)
    num = lambda k, d: _const_float(getattr(node, k, ""), d) if node is not None else d
    dov = parse_float3(getattr(node, "U09", "")) if node is not None else None
    local_off = parse_float3(getattr(node, "U02", "")) if node is not None else None
    world_off = parse_float3(getattr(node, "U03", "")) if node is not None else None
    reverse = bool(g("c000_U04", False))
    m = {
        "spawn": _spawn_values(spawn),
        "reverse": reverse,
        "forward": _direction(dov, reverse),
        "local_offset": tm_to_blender(local_off) if local_off else Vector(),
        "world_offset": tm_to_blender(world_off) if world_off else Vector(),
        "local_space": _int(getattr(node, "U12", 1), 1) != 0 if node is not None else True,
        "node_hue": num("U14", -1.0), "node_light": num("U15", 0.5), "ambient": num("U07", 1.0),
        "rate_mul": num("U05", 1.0),
        "program": None,
        "Viscosity": max(0.0, float(g("Viscosity", 0.0))),
        "IntensityPower": float(g("IntensityPower", 1.0)), "IntensityVariation": float(g("IntensityVariation", 0.0)),
        "LifeMax": float(g("LifeMax", 1.0)), "LifeVar01": float(g("LifeVar01", 0.0)),
        "SizeMax": float(g("SizeMax", 0.2)), "SizeVar01": float(g("SizeVar01", 0.0)),
        "SizeEndScale": float(g("SizeEndScale", 1.0)), "Weight": float(g("Weight", 0.0)),
        "Intensity": float(g("Intensity", 1.0)),
        "IntensityFadeIn": float(g("IntensityFadeIn", 0.0)), "IntensityFadeOut": float(g("IntensityFadeOut", 1.0)),
        "TextureAtlasDimX": max(1, int(g("TextureAtlasDimX", 1))),
        "TextureAtlasDimY": max(1, int(g("TextureAtlasDimY", 1))),
        # look (in-game tests, see the overlays)
        "rotate": _int(g("c002_U13", 1), 1) != 0,
        "Rotation": float(g("Rotation", 0.0)), "RotationVariation": float(g("RotationVariation", 0.0)),
        "use_emitter_hue": bool(g("UseEmitterHue", False)), "use_hue_shift": bool(g("UseHueShift", False)),
        "Hue": float(g("Hue", 0.0)), "energy": bool(g("UseEnergyOverLife", False)),
        "glow": float(g("c002_U10", 0.0)) > 0.0 or bool(g("c002_U11", False)),
        "distortion": bool(g("c002_U04", False)),
        "loop_period": max(0.0, float(g("c000_U02", 0.0))),
    }
    if use_expressions and node is not None and settings is not None and node_path:
        prog = build_program(settings, node_path, node, system)
        if prog["dynamic"]:
            m["program"] = prog
        else:   # constant: evaluate once
            vals = evaluate_program(prog, 0.0, lambda site: 0.5)
            if vals is None:
                m["inactive"] = True        # a condition is never true: the game shows nothing
            else:
                _apply_node_values(m, vals, m)
    return m


def _int(v, default):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _const_float(text, default):
    try:
        return float(str(text).strip().rstrip("fF"))
    except (TypeError, ValueError):
        return default


def _direction(dov, reverse=False):
    """emission direction (Blender axes) for a DOV vector (TM axes): particles travel along -DOV. A Vector, or an
    (n, 3) array when a component has one value per particle"""
    x, y, z = dov or TM_FORWARD
    if any(isinstance(c, np.ndarray) for c in (x, y, z)):
        fwd = _unit(_columns(-x, z, -y), (0.0, -1.0, 0.0))
    else:
        fwd = tm_to_blender((-x, -y, -z))
        fwd = fwd.normalized() if fwd.length >= 1e-6 else Vector((0.0, -1.0, 0.0))
    return -fwd if reverse else fwd


def _offset(v):
    """TM offset -> Blender axes, a Vector or an (n, 3) array (see _direction)"""
    if any(isinstance(c, np.ndarray) for c in v):
        return _columns(v[0], -v[2], v[1])
    return tm_to_blender(v)


def _apply_node_values(dst: dict, vals: dict | None, m: dict) -> dict:
    """evaluated node values -> particle/model keys (Blender axes)"""
    if not vals:
        return dst
    if "dov" in vals:
        dst["forward"] = _direction(vals["dov"], m.get("reverse", False))
    if "local" in vals:
        dst["local_offset"] = _offset(vals["local"])
    if "world" in vals:
        dst["world_offset"] = _offset(vals["world"])
    for src, key in (("hue", "node_hue"), ("light", "node_light"), ("ambient", "ambient"), ("rate", "rate_mul")):
        if src in vals:
            dst[key] = vals[src]
    return dst


def _asset_image(mat):
    """Source image of an Image/Bitmap asset material, or None."""
    props = getattr(mat, "tm_asset_properties", None)
    from ..utils.AssetLibraryFunctions import asset_image
    return asset_image(props) if props is not None and props.is_asset else None


def _bitmap_image(gm):
    """Source image of the GPU model's bitmap asset, or None."""
    if getattr(gm, "BitmapIsFile", False):
        return None
    return _asset_image(getattr(gm, "Bitmap", None))


# ------------------------------------------------------------------ effect tree program (expressions)
_NODE_SEG = re.compile(r"\.(?:Children|Child)\[\d+\]")


def _node_type(node) -> int:
    try:
        return int(getattr(node, "Type", 0))
    except (TypeError, ValueError):
        return 0


def _float_bits(i) -> float:
    try:
        return struct.unpack("<f", struct.pack("<i", int(i)))[0]
    except (struct.error, TypeError, ValueError, OverflowError):
        return 0.0


def _walk_nodes(node, conds, out):
    """(conditions, node) of every effect node below ``node`` in tree order"""
    t = _node_type(node)
    here = conds + [getattr(node, "Condition", "")] if t == 1 else conds
    out.append((conds, node))
    for child in getattr(node, "Children", ()) if t == 0 else ():
        _walk_nodes(child, here, out)
    if t == 1:
        for child in getattr(node, "Child", ()):
            _walk_nodes(child, here, out)
    return out


def _compile_all(texts):
    return [e for e in (fxexpr.compile_expr(x) for x in texts) if e is not None]


def system_program(settings, overrides=None) -> dict:
    """variables and variable updates (with their conditions) of an fx system, the same for all its emitters.
    ``overrides``: variable defaults of an fx node using a master (api.fx_overrides)."""
    variables, types = {}, {}
    for v in getattr(settings.vfx, "Variables", ()):
        t = _node_type(v)
        types[v.Name] = t
        if t == 2:
            variables[v.Name] = _float_bits(getattr(v, "U02", 0))      # range U09/U10: not enforced in game
        elif t == 1:
            variables[v.Name] = float(getattr(v, "U02", 0))
        elif t == 0:
            variables[v.Name] = 1.0 if getattr(v, "U01", False) else 0.0
        else:
            variables[v.Name] = 0.0
        if overrides and v.Name in overrides and t in (0, 1, 2):
            val = float(overrides[v.Name])
            variables[v.Name] = val if t == 2 else float(round(val)) if t == 1 else (1.0 if val else 0.0)
    updates, sites = [], 0
    try:
        for conds, n in _walk_nodes(bridge.resolve(settings, "vfx.Root"), [], []):
            if _node_type(n) == 3 and n.VariableName:
                e = fxexpr.compile_expr(n.Expression)
                if e is not None and n.VariableName in types:   # undeclared target: the exporter refuses it (crash)
                    conds, sites = _with_sites(_compile_all(conds), sites)
                    updates.append((conds, n.VariableName, types[n.VariableName], e, sites))
                    sites += e.randoms
    except (AttributeError, IndexError, KeyError):
        pass
    return {"variables": variables, "updates": updates, "sites": sites}


def _with_sites(exprs, sites: int) -> tuple:
    """([(expression, number of its first rand call)], next free number): every rand call of a system has its own number,
    so its value does not depend on which expressions are evaluated"""
    out = []
    for e in exprs:
        out.append((e, sites))
        sites += e.randoms
    return out, sites


def _needed(system: dict, exprs) -> tuple:
    """(variable defaults, updates) that ``exprs`` depend on; the rest of a system costs nothing"""
    names, updates = set().union(*(e.names for e in exprs)) if exprs else set(), []
    for upd in reversed(system["updates"]):
        conds, name, _type, e, _site = upd
        if name in names:
            updates.append(upd)
            names |= e.names.union(*(c.names for c, _s in conds))
    return {k: v for k, v in system["variables"].items() if k in names}, updates[::-1]


def build_program(settings, node_path: str, node, system: dict | None = None) -> dict:
    """Expressions that drive one emitter node: the conditions above it and its own expressions (TM axes), each with the
    variable updates of the system it needs. Evaluated per particle birth. ``system``: system_program(settings)."""
    system = system or system_program(settings)
    conds = []
    for m in _NODE_SEG.finditer(node_path):   # ancestors of the emitter node (the last match is the node itself)
        if m.end() >= len(node_path):
            break
        try:
            anc = bridge.resolve(settings, node_path[:m.end()])
        except (AttributeError, IndexError, KeyError):
            continue
        if _node_type(anc) == 1:
            c = fxexpr.compile_expr(anc.Condition)
            conds.append(c if c is not None else fxexpr.compile_expr("0"))   # broken condition: never true
    conds, sites = _with_sites(conds, system["sites"])
    values = {}
    for key, field in (("rate", "U05"), ("hue", "U14"), ("light", "U15"), ("ambient", "U07"),
                       ("local", "U02"), ("world", "U03"), ("dov", "U09")):
        e = fxexpr.compile_expr(getattr(node, field, ""))
        if e is not None:
            values[key] = (e, sites)
            sites += e.randoms
    exprs = [e for e, _s in values.values()]
    return {"conds": conds, "values": values,
            "cond_state": _needed(system, [c for c, _s in conds]), "value_state": _needed(system, exprs),
            "dynamic": any(not e.const for e in exprs + [c for c, _s in conds])}


def _phase_value(p) -> str:
    v = getattr(p, "game_phase", "EDITOR")
    return "" if v == "EDITOR" else v


def _eval(e, site: int, env: dict, rnd):
    return e.eval(env, (lambda n: rnd(site + n)) if e.randoms else None)


def _all_true(conds, env: dict, rnd):
    """bool, or a bool array for a value per particle"""
    out = True
    for c, site in conds:
        out = out & fxexpr.truthy(_eval(c, site, env, rnd))
    return out


def _variables_at(state: tuple, time_ms, rnd) -> dict:
    """variables after the UpdateVar nodes of ``state`` (_needed) at ``time_ms``"""
    variables, updates = state
    env = dict(variables, Time=time_ms, UISequence=UI_SEQUENCE[0], Period=FRAME_SECONDS,
               LodZMin=CAMERA_ZOOM * max(0.0, CAMERA_METERS[0] - 1.0))
    for conds, name, var_type, e, site in updates:
        on = _all_true(conds, env, rnd)
        if on.any() if isinstance(on, np.ndarray) else on:
            env[name] = fxexpr.where(on, fxexpr.as_type(_eval(e, site, env, rnd), var_type), env[name])
    return env


def program_active(prog: dict, time_ms, rnd):
    """whether the conditions above the node hold (bool, or an array when ``time_ms`` is one)"""
    return _all_true(prog["conds"], _variables_at(prog["cond_state"], time_ms, rnd), rnd) if prog["conds"] else True


def program_values(prog: dict, time_ms, rnd) -> dict:
    """node values at ``time_ms``; numbers, or arrays with one value per particle when ``time_ms`` is an array;
    vectors as tuples in TM axes"""
    env = _variables_at(prog["value_state"], time_ms, rnd)
    out = {}
    for key, (e, site) in prog["values"].items():
        v = _eval(e, site, env, rnd)
        if key in ("local", "world", "dov"):
            if isinstance(v, tuple):
                if len(v) >= 3:
                    out[key] = v[:3]
            elif not isinstance(v, str):
                out[key] = (v,) * 3
        else:
            v = v[0] if isinstance(v, tuple) else v
            out[key] = 0.0 if isinstance(v, str) else v
    return out


def evaluate_program(prog: dict, time_ms: float, rnd=None) -> dict | None:
    """node values at one time (None when a condition is false)"""
    rnd = rnd or (lambda site: 0.5)
    return program_values(prog, time_ms, rnd) if program_active(prog, time_ms, rnd) else None


def gpu_emitters(settings) -> list:
    """(GPU model, its effect node or None, sibling GPU spawn's Spawn struct or None, effect node path)
    for every GPU model."""
    out = []
    spawn_rows = {r.path.rsplit(".", 1)[0]: r.path for r in settings.outline if r.cls == "CPlugParticleGpuSpawn"}
    for row in settings.outline:
        if row.cls != GPU_MODEL:
            continue
        try:
            gm = bridge.resolve(settings, row.path)
        except (AttributeError, IndexError, KeyError):
            continue
        node, node_path = None, ""
        if ".Emitter" in row.path:
            node_path = row.path.rsplit(".Emitter", 1)[0]
            try:
                node = bridge.resolve(settings, node_path)
            except (AttributeError, IndexError, KeyError):
                node = None
        spawn = None
        spawn_path = spawn_rows.get(row.path.rsplit(".", 1)[0])
        if spawn_path is not None:
            try:
                spawn = bridge.resolve(settings, spawn_path + ".Spawn")
            except (AttributeError, IndexError, KeyError):
                spawn = None
        out.append((gm, node, spawn, node_path))
    return out


def gpu_models(settings) -> list:
    """Every GPU model of the effect."""
    return [e[0] for e in gpu_emitters(settings)]


def _tree_values(tree) -> dict:
    g = lambda k, d: getattr(tree, k, d)
    gx, gy = g("propagation_atlas_grid", (1, 1))
    return {
        "positions": [tuple(e.value) for e in g("propagation_emission_positions", [])],
        "radius": float(g("propagation_emission_spawn_radius", 0.0)),
        "rate": float(g("propagation_leaf_per_second", 0)),
        "cone_deg": math.degrees(g("propagation_cone_half_angle_degree", 0.0)),
        "size": float(g("propagation_leaf_size", 0.1)),
        "atlas": (max(1, int(gx)), max(1, int(gy))),
    }


def tree_anchor(col):
    """World transform (location + rotation, no scale) of the tree model: its first mesh object by name,
    the node the converter places the tree at. None for a tree model without meshes."""
    from ..utils.FunctionsV2 import get_item_collection_objects
    meshes = sorted((o for o in get_item_collection_objects(col) if o.type == "MESH"), key=lambda o: o.name)
    if not meshes:
        return None
    loc, rot, _ = meshes[0].matrix_world.decompose()
    return Matrix.Translation(loc) @ rot.to_matrix().to_4x4()


def tree_models(context) -> list:
    """(collection, tree settings, tree anchor matrix) of every visible tree model with propagation enabled."""
    from ..properties.PropertyIdentifiers import CollectionProp
    from ..utils.FunctionsV2 import is_tree_model_collection
    from ..utils.Animations import scope_collection, scope_collections
    scope = scope_collection(context.scene, context)
    out = []
    for col in bpy.data.collections if scope is None else scope_collections(scope).values():
        if not is_tree_model_collection(col) or col.hide_viewport:
            continue
        tree = getattr(col, CollectionProp.VEGET_TREE, None)
        if tree is None or not tree.enable_propagation:
            continue
        anchor = tree_anchor(col)
        if anchor is not None:
            out.append((col, tree, anchor))
    return out


_shown = {}             # 3D view pointer -> UiCache.Kept with its fx nodes


def _fx_objects(context, p) -> list:
    """(fx node, world matrix or None = its own) of every visible fx node of the preview scope (Preview panel 'Active
    Collection Only'), plus the fx nodes shown by collection instances (map placements, also of linked items) at each
    instance. Looked up when something changed (visibility, objects, scope), from the visible objects only: hidden
    items and their fx cost nothing."""
    from ..utils.Animations import scope_collection
    from ..utils import UiCache
    scope = scope_collection(context.scene, context)
    view = context.space_data.as_pointer()
    if view not in _shown and len(_shown) > 16:
        _shown.clear()
    key = (context.view_layer.as_pointer(), context.scene.as_pointer(), scope.as_pointer() if scope is not None else 0)
    return _shown.setdefault(view, UiCache.Kept()).get(key, lambda: _find_fx_objects(context, scope))


def _find_fx_objects(context, scope) -> list:
    from ..utils.Animations import object_in_scope
    visible = context.visible_objects                # of this 3D view (local view, hidden object types)
    out = [(ob, None) for ob in visible if is_fx_node(ob) and object_in_scope(ob, scope)]
    known = {}

    def has_fx(col) -> bool:
        key = col.as_pointer()
        if key not in known:
            known[key] = False       # instancing loop
            known[key] = any(is_fx_node(o) or shows_fx(o) for o in col.all_objects)
        return known[key]

    def shows_fx(o) -> bool:
        """a collection instance with fx inside (nested ones included), or vertex / face / geometry nodes instancing
        (not looked into)"""
        if o.instance_type == "COLLECTION":
            return o.instance_collection is not None and has_fx(o.instance_collection)
        return o.instance_type != "NONE" or any(m.type == "NODES" for m in o.modifiers)

    if not any(shows_fx(o) for o in visible):
        return out                   # the loop below visits every visible object and instance
    for inst in context.evaluated_depsgraph_get().object_instances:
        if not inst.is_instance:
            continue
        ob = inst.object.original
        if not is_fx_node(ob):
            continue
        parent = inst.parent.original if inst.parent is not None else None
        if not object_in_scope(ob, scope) and not (parent and object_in_scope(parent, scope)):
            continue
        out.append((ob, inst.matrix_world.copy()))
    return out


# ------------------------------------------------------------------ drawing
_gpu = {"shader": None, "white": None, "textures": {}}


def _shader():
    if _gpu["shader"] is None:
        info = gpu.types.GPUShaderCreateInfo()
        info.push_constant("MAT4", "ViewProjectionMatrix")
        info.sampler(0, "FLOAT_2D", "image")
        info.vertex_in(0, "VEC3", "pos")
        info.vertex_in(1, "VEC2", "uv")
        info.vertex_in(2, "VEC4", "col")
        iface = gpu.types.GPUStageInterfaceInfo("tmfx_preview_iface")
        iface.smooth("VEC2", "uvInterp")
        iface.smooth("VEC4", "colInterp")
        info.vertex_out(iface)
        info.fragment_out(0, "VEC4", "FragColor")
        info.vertex_source(
            "void main() { uvInterp = uv; colInterp = col; gl_Position = ViewProjectionMatrix * vec4(pos, 1.0); }")
        info.fragment_source("void main() { FragColor = texture(image, uvInterp) * colInterp; }")
        _gpu["shader"] = gpu.shader.create_from_info(info)
    return _gpu["shader"]


def _texture(image):
    if image is None:
        if _gpu["white"] is None:
            buf = gpu.types.Buffer("FLOAT", 4, [1.0, 1.0, 1.0, 1.0])
            _gpu["white"] = gpu.types.GPUTexture((1, 1), format="RGBA16F", data=buf)
        return _gpu["white"]
    key = (image.name, image.as_pointer(), image.size[0], image.size[1])
    tex = _gpu["textures"].get(key)
    if tex is None:
        tex = gpu.texture.from_image(image)
        _gpu["textures"][key] = tex
    return tex


_QUAD = [0, 1, 2, 0, 2, 3]      # two triangles per particle quad


def _build(parts, atlas, tint, alpha_scale, view_rot, view_pos):
    """Camera facing quads (pos, uv, col) for the particle columns ``parts`` = (world (n, 3), size, alpha, cell,
    angle, rgb (n, 3)) as numpy arrays (particles_at / _tree_parts), back to front. float32 arrays, None without particles."""
    if parts is None or not len(parts[0]):
        return None
    w, size, alpha, cell, angle, rgb = parts
    order = np.argsort(-np.linalg.norm(w - np.array(view_pos[:]), axis=1), kind="stable")   # far first
    w, size, alpha, cell, angle, rgb = w[order], size[order], alpha[order], cell[order], angle[order], rgb[order]
    right0, up0 = np.array(view_rot.col[0][:]), np.array(view_rot.col[1][:])
    h = (size * 0.5)[:, None]
    c, sn = np.cos(angle)[:, None], np.sin(angle)[:, None]
    r = (right0 * c + up0 * sn) * h
    u = (up0 * c - right0 * sn) * h
    corners = np.stack((w - r - u, w + r - u, w + r + u, w - r + u), axis=1)        # (n, 4, 3)
    dx, dy = atlas
    cx, cy = cell % dx, cell // dx
    u0, u1 = cx / dx, (cx + 1) / dx
    v1, v0 = 1.0 - cy / dy, 1.0 - (cy + 1) / dy
    uvs = np.stack((np.stack((u0, v0), -1), np.stack((u1, v0), -1),
                    np.stack((u1, v1), -1), np.stack((u0, v1), -1)), axis=1)        # (n, 4, 2)
    colour = np.column_stack((tint[0] * rgb[:, 0], tint[1] * rgb[:, 1], tint[2] * rgb[:, 2], alpha * alpha_scale))
    pos = np.ascontiguousarray(corners[:, _QUAD].reshape(-1, 3), dtype=np.float32)
    uv = np.ascontiguousarray(uvs[:, _QUAD].reshape(-1, 2), dtype=np.float32)
    col = np.ascontiguousarray(np.repeat(colour, 6, axis=0), dtype=np.float32)
    return pos, uv, col


def _hls_rgb(h, light, sat):
    """colorsys.hls_to_rgb for numpy arrays ``h``, ``light`` (n,) and a scalar saturation"""
    h = np.mod(h, 1.0)
    m2 = np.where(light <= 0.5, light * (1.0 + sat), light + sat - light * sat)
    m1 = 2.0 * light - m2

    def v(x):
        x = np.mod(x, 1.0)
        return np.where(x < 1 / 6, m1 + (m2 - m1) * x * 6.0,
                        np.where(x < 0.5, m2, np.where(x < 2 / 3, m1 + (m2 - m1) * (2 / 3 - x) * 6.0, m1)))
    return np.stack((v(h + 1 / 3), v(h), v(h - 1 / 3)), axis=1)


def _birth_colour(m: dict, hue, light, ambient):
    """(n, 3) RGB multipliers of new particles (in-game tests, approximations):
    - UseEmitterHue + UseHueShift: node LinearHue01 / HueLightness (outside [0;1] -> hue 0 = red, lightness 0.5)
    - UseHueShift alone: GPU model Hue (untested, mild)
    - node LAmbient (U07): 0 dark, 1 normal, 3 bright"""
    if m.get("use_hue_shift") and m.get("use_emitter_hue"):
        out = (hue < 0.0) | (hue > 1.0)
        rgb = _hls_rgb(np.where(out, 0.0, hue), np.clip(np.where(out, 0.5, light), 0.0, 1.0), 1.0)
    elif m.get("use_hue_shift"):
        rgb = np.array([colorsys.hls_to_rgb(m.get("Hue", 0.0) % 1.0, 0.6, 0.5)])
    else:
        rgb = np.ones((1, 3))
    return rgb * (0.3 + 0.7 * np.clip(ambient, 0.0, 3.0))[:, None]


def _tree_parts(tv, origin, p, t, seed):
    cells = tv["atlas"][0] * tv["atlas"][1]
    parts = []
    for q in simulate_propagation(tv, p, t + LEAF_MAX_LIFE, seed):   # pre-warmed: running at the first frame
        alpha = leaf_alpha(q)
        if alpha > 0.0:
            parts.append(((origin + q["pos"])[:], q["size"], alpha, min(cells - 1, int(q["r"] * cells)), q["angle"]))
    if not parts:
        return None
    w, size, alpha, cell, angle = (np.array(c, dtype=np.float64) for c in zip(*parts))
    return w.reshape(-1, 3), size, alpha, cell.astype(np.int64), angle, np.ones((len(parts), 3))


def _batch(shader, image, quads):
    if quads is None:
        return
    pos, uv, col = quads
    if len(pos):
        shader.uniform_sampler("image", _texture(image))
        batch_for_shader(shader, "TRIS", {"pos": pos, "uv": uv, "col": col}).draw(shader)


_KEY_IDS = {}           # _value_key -> number: hashing the whole key for every emitter on every frame is slow
_new_id = itertools.count().__next__


def _key_id(key) -> int:
    if len(_KEY_IDS) > 20000:
        _KEY_IDS.clear()        # numbers are never used twice: at worst a simulation starts over
    if key not in _KEY_IDS:
        _KEY_IDS[key] = _new_id()
    return _KEY_IDS[key]


_LOOKS = {}             # (fx node pointer, use_expressions) -> (api.fx_cache_key, looks)


def _looks_ready(ob, use_expressions) -> bool:
    from . import api
    hit = _LOOKS.get((ob.as_pointer(), bool(use_expressions)))
    return hit is not None and hit[0] == api.fx_cache_key(ob)


def _emitter_looks(ob, use_expressions) -> list:
    """(seed, model values, bitmap image, tint, alpha scale) of every GPU emitter of fx node ``ob``, cached until the
    fx data changes (rebuilding and compiling every emitter on each frame cost ~30 ms for 100 emitters)"""
    from . import api
    ck = (ob.as_pointer(), bool(use_expressions))
    key = api.fx_cache_key(ob)
    hit = _LOOKS.get(ck)
    if hit is not None and hit[0] == key:
        return hit[1]
    if len(_LOOKS) > 256:
        _LOOKS.clear()
    out = _build_looks(ob, use_expressions)
    _LOOKS[ck] = (key, out)
    return out


def _build_looks(ob, use_expressions) -> list:
    from . import api
    settings = getattr(api.fx_source(ob), OBJECT_ATTR)      # a master's system with this node's variable defaults
    system = system_program(settings, api.fx_overrides(ob)) if use_expressions else None
    out = []
    for seed, (gm, node, spawn, node_path) in enumerate(gpu_emitters(settings)):
        m = _model_values(gm, node, spawn, settings, node_path, use_expressions, system)
        image = _bitmap_image(gm)
        k = max(0.0, m["Intensity"])
        tint = (k, k, k) if image is not None else (k, 0.85 * k, 0.5 * k)
        alpha_scale = 1.0 if image is not None else 0.6
        if m.get("distortion"):
            alpha_scale *= 0.25            # heat haze: only a faint hint, the blur is not drawn
        m["_look"] = _look_row(m)
        m["_simkey"] = _key_id(_value_key(m))       # what the simulation depends on, as number
        out.append((seed, m, image, tint, alpha_scale))
    return out


# A redraw computes new work (emitter looks, particle history of emitters not simulated yet) for at most
# _BUDGET_S, draws what is ready and asks for another redraw: activating a collection with 120 FX (12,600
# emitters) froze Blender for ~16 s in one draw. The particles of one time are kept (_FRAME) so UI redraws (menus,
# hover, panel edits, orbiting) don't redo them.
_BUDGET_S = 0.04
STATUS = {"shown": 0, "total": 0, "pending": 0}
_FRAME = {"key": None, "particles": None, "groups": []}     # key: time, settings, looks and matrices of the fx shown
_FOLLOW_UP = [False]


def _follow_up():
    _FOLLOW_UP[0] = False
    _redraw()
    return None


def _ranked(context, pairs, view_pos, limit):
    """the ``limit`` FX placements to draw: active, then selected, then nearest to the view"""
    if len(pairs) <= limit:
        return pairs
    active = context.view_layer.objects.active if context.view_layer else None

    def rank(pair):
        ob, mw = pair
        return (0 if ob == active else 1 if ob.select_get() else 2, (mw.translation - view_pos).length_squared)
    return sorted(pairs, key=rank)[:limit]


def _frame(context, p, pd: dict, t: float, view_pos) -> tuple:
    """(particles (particles_at, with the draw group instead of the item index) or None, draw groups (image, atlas, tint,
    alpha scale, additive), fx nodes drawn) of the fx shown at time ``t``. A draw group = emitters with the same look:
    they share one batch (100 emitters = 1 draw)."""
    pairs = _fx_objects(context, p)
    STATUS["total"] = len(pairs)
    pairs = _ranked(context, [(ob, ob.matrix_world if mw is None else mw) for ob, mw in pairs], view_pos, p.max_fx)
    STATUS["shown"] = len(pairs)
    deadline = time.perf_counter() + _BUDGET_S
    pending, looks = 0, {}                 # fx node -> its emitters (an item and its placements draw the same node)
    for ob, _mw in pairs:
        key = ob.as_pointer()
        if key not in looks:
            if not _looks_ready(ob, p.use_expressions) and time.perf_counter() > deadline:
                pending += 1
                continue
            looks[key] = _emitter_looks(ob, p.use_expressions)
    placed = [(looks[ob.as_pointer()], mw) for ob, mw in pairs if ob.as_pointer() in looks]
    fx_obs = [ob for ob, _mw in pairs]
    from . import api
    frame_key = (t, tuple(pd.values()), UI_SEQUENCE[0], CAMERA_METERS[0], bool(p.use_expressions),
                 tuple((api.fx_cache_key(ob), tuple(map(tuple, mw))) for ob, mw in pairs))
    if _FRAME["key"] != frame_key or pending:
        _SIM_CACHE_MAX[0] = max(_SIM_CACHE_MIN, 2 * sum(len(e) for e in looks.values()))
        items, group_of, groups = [], [], {}
        for n, (emitters, _mw) in enumerate(placed):
            for seed, m, image, tint, alpha_scale in emitters:
                if time.perf_counter() > deadline and not sim_is_cheap(m, pd, t, seed):
                    pending += 1
                    continue
                born = emitted(m, pd, t, seed)
                if born is None:
                    continue
                items.append((m["_look"], n, *born))
                atlas = (m["TextureAtlasDimX"], m["TextureAtlasDimY"])
                look = (image, atlas, tint, alpha_scale, bool(m.get("glow")))
                key = (image.as_pointer() if image is not None else 0, *look[1:])
                group_of.append(groups.setdefault(key, (len(groups), look))[0])
        particles = particles_at(items, [mw for _e, mw in placed], pd, t)
        if particles is not None:
            particles = (np.array(group_of)[particles[0]], *particles[1:])
        _FRAME.update(key=None if pending else frame_key, particles=particles, groups=[look for _g, look in groups.values()])
    STATUS["pending"] = pending
    if pending and not _FOLLOW_UP[0]:      # continue on the next redraw (this one shows what is ready)
        _FOLLOW_UP[0] = True
        bpy.app.timers.register(_follow_up, first_interval=0.01)
    return _FRAME["particles"], _FRAME["groups"], fx_obs


def _draw():
    context = bpy.context
    scene = context.scene
    p = getattr(scene, PREVIEW_ATTR, None)
    rv3d = context.region_data
    if p is None or not (p.show or p.show_trees) or rv3d is None:
        return
    t = preview_time_s(scene)
    UI_SEQUENCE[0] = _phase_value(p)
    CAMERA_METERS[0] = p.camera_distance
    pd ={k: getattr(p, k) for k in ("shape", "radius", "rate", "speed", "spread", "gravity",
                                      "atlas", "fade", "max_particles", "use_spawn", "leaf_fall_speed", "leaf_spin", "leaf_life", "leaf_rate")}
    view_inv = rv3d.view_matrix.inverted()
    view_rot, view_pos = view_inv.to_3x3(), view_inv.translation
    shader = _shader()
    gpu.state.blend_set("ALPHA")
    gpu.state.depth_test_set("LESS_EQUAL")
    gpu.state.depth_mask_set(False)
    try:
        shader.bind()
        shader.uniform_float("ViewProjectionMatrix", rv3d.perspective_matrix)
        particles, groups, fx_obs = _frame(context, p, pd, t, view_pos) if p.show else (None, [], [])
        if p.show:
            _sound_tick(context, p, fx_obs, t)
        for g, (image, atlas, tint, alpha_scale, glow) in enumerate(groups) if particles is not None else ():
            mine = particles[0] == g
            quads = _build(tuple(c[mine] for c in particles[1:]), atlas, tint, alpha_scale, view_rot, view_pos)
            gpu.state.blend_set("ADDITIVE" if glow else "ALPHA")   # additive glow (sparks)
            _batch(shader, image, quads)
        gpu.state.blend_set("ALPHA")
        for seed, (col, tree, anchor) in enumerate(tree_models(context) if p.show_trees else ()):
            tv = _tree_values(tree)
            origin = anchor.translation   # leaves fall in world -Z down to the tree's height
            tv["positions"] = [tuple(anchor @ Vector(v) - origin) for v in tv["positions"]]
            image = _asset_image(getattr(tree, "propagation_base_color", None))
            tint = (1.0, 1.0, 1.0) if image is not None else Colors.FX_TREE_PLACEHOLDER
            quads = _build(_tree_parts(tv, origin, pd, t, 1000 + seed), tv["atlas"], tint,
                           1.0 if image is not None else 0.7, view_rot, view_pos)
            _batch(shader, image, quads)
    except Exception as e:   # never break the viewport
        print("tm_fx preview:", e)
    finally:
        gpu.state.depth_mask_set(True)
        gpu.state.depth_test_set("NONE")
        gpu.state.blend_set("NONE")


# ------------------------------------------------------------------ legacy cleanup
def legacy_data():
    """Objects/collections/... left over from the old particle system preview."""
    found = []
    for base in LEGACY_NAMES:
        for coll, names in ((bpy.data.objects, (base + "_Emitter", base + "_Blob")),
                            (bpy.data.collections, (base,)), (bpy.data.particles, (base,)),
                            (bpy.data.materials, (base + "_Mat",)),
                            (bpy.data.meshes, (base + "_Emitter", base + "_Blob", base + "_Sprite"))):
            found += [(coll, n) for n in names if coll.get(n) is not None]
    return found


class TMFX_OT_preview_cleanup(bpy.types.Operator):
    """Remove the objects/collection created by the old particle system preview"""
    bl_idname, bl_label = "tm_fx.preview_cleanup", "Remove old preview objects"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        found = legacy_data()
        for coll, name in found:   # objects first (listed first), then their data
            item = coll.get(name)
            if item is not None:
                coll.remove(item)
        self.report({"INFO"}, f"Removed {len(found)} old preview data-blocks")
        return {"FINISHED"}


class TMFX_PT_preview(bpy.types.Panel):
    bl_label, bl_idname, bl_parent_id = "Preview (approximate)", "TMFX_PT_preview", "TMFX_PT_main"
    bl_category, bl_space_type, bl_region_type = "Blendermania", "VIEW_3D", "UI"
    bl_options = {"DEFAULT_CLOSED"}
    bl_order = 10

    @classmethod
    def poll(cls, context):
        return settings_of(context) is not None

    def draw_header(self, context):
        self.layout.prop(getattr(context.scene, PREVIEW_ATTR), "show", text="")

    def draw(self, context):
        p = getattr(context.scene, PREVIEW_ATTR)
        lay = self.layout
        lay.label(text="Overlay only, not the game.", icon="INFO")
        lay.label(text="Play / time: Blendermania > Preview panel", icon="PLAY")
        n = len(_emitter_looks(context.object, p.use_expressions)) if context.object is not None else 0   # cached
        if p.show and not n:
            lay.label(text="No GPU model in this effect: add an Emitter in Structure", icon="ERROR")
        col = lay.column(align=True)
        col.enabled = p.show
        col.label(text="Spawn")
        col.prop(p, "use_spawn")
        col.prop(p, "use_expressions")
        sub = col.column(align=True)
        sub.enabled = not p.use_spawn
        sub.prop(p, "shape")
        sub.prop(p, "radius")
        sub.prop(p, "rate")
        sub.prop(p, "speed")
        sub.prop(p, "spread")
        col.separator()
        col.label(text="Interpretation")
        col.prop(p, "gravity")
        col.prop(p, "atlas")
        col.prop(p, "fade")
        col.prop(p, "max_fx")
        col.prop(p, "max_particles")
        col.prop(p, "sound")
        col.prop(p, "game_phase")
        col.prop(p, "camera_distance")
        lay.label(text=f"{n} GPU model(s) in this effect", icon="PARTICLES")
        if p.show and STATUS["total"] > STATUS["shown"]:
            lay.label(text=f"Showing {STATUS['shown']} of {STATUS['total']} FX (active, selected, nearest)",
                      icon="HIDE_OFF")
        if p.show and STATUS["pending"]:
            lay.label(text="Preview still loading...", icon="SORTTIME")
        if legacy_data():
            lay.operator(TMFX_OT_preview_cleanup.bl_idname, icon="TRASH")


def tree_preview_issues(col, tree) -> list:
    """Why the propagation preview of this tree model shows nothing (empty list = it draws)."""
    issues = []
    if tree_anchor(col) is None:
        issues.append("No mesh in the tree model: leaves are placed relative to its first mesh")
    if not len(tree.propagation_emission_positions):
        issues.append("No emission positions")
    if tree.propagation_leaf_per_second <= 0:
        issues.append("Leaves Per Second is 0")
    if col.hide_viewport:
        issues.append("Tree model collection is disabled in viewports")
    return issues


def draw_tree_preview(layout, context, collection=None):
    """Leaf animation preview settings, drawn in the tree model collection panel."""
    p = getattr(context.scene, PREVIEW_ATTR)
    box = layout.box()
    box.prop(p, "show_trees", text="Show Leaf Animation", icon="PLAY" if p.show_trees else "HIDE_ON")
    if p.show_trees and collection is not None:
        from ..properties.PropertyIdentifiers import CollectionProp
        for msg in tree_preview_issues(collection, getattr(collection, CollectionProp.VEGET_TREE)):
            box.label(text=msg, icon="ERROR")
    col = box.column(align=True)
    col.enabled = p.show_trees
    col.prop(p, "leaf_rate", slider=True)
    col.prop(p, "leaf_fall_speed")
    col.prop(p, "leaf_life")
    col.prop(p, "leaf_spin")
    col.label(text="Overlay only, these settings are not exported.", icon="INFO")
    col.label(text="Play / time: Blendermania > Preview panel", icon="PLAY")


# ------------------------------------------------------------------ sound emitters (EffectNode Type 5)
_SOUNDS = {}            # fx node pointer -> (cache key, [(node path, program, sound asset material, play once)])
_SOUND_STATE = {"t": None, "active": {}}   # last preview time (s) + which sound nodes were active then


def _sound_nodes(settings) -> list:
    """(node, node path) of every sound emitter node, in tree order"""
    out = []

    def walk(node, path):
        t = _node_type(node)
        if t == 5:
            out.append((node, path))
        if t == 0:
            for i, c in enumerate(getattr(node, "Children", ())):
                walk(c, f"{path}.Children[{i}]")
        elif t == 1:
            for i, c in enumerate(getattr(node, "Child", ())):
                walk(c, f"{path}.Child[{i}]")
    try:
        walk(bridge.resolve(settings, "vfx.Root"), "vfx.Root")
    except (AttributeError, IndexError, KeyError):
        pass
    return out


def _sound_programs(ob) -> list:
    from . import api
    key = api.fx_cache_key(ob)
    hit = _SOUNDS.get(ob.as_pointer())
    if hit is not None and hit[0] == key:
        return hit[1]
    settings = getattr(api.fx_source(ob), OBJECT_ATTR)
    system = system_program(settings, api.fx_overrides(ob))
    out = []
    for node, path in _sound_nodes(settings):
        mat = getattr(node, "Sound", None)
        if mat is None:
            continue
        out.append((path, build_program(settings, path, node, system), mat, int(getattr(node, "U17", 1)) == 1,
                    (_number(getattr(node, "U19", "4"), 4.0) / 4.0, _number(getattr(node, "U21", "1"), 1.0),
                     _intensity(getattr(node, "U22", "-1")))))
    _SOUNDS[ob.as_pointer()] = (key, out)
    return out


def _number(text, default: float) -> float:
    """a plain number expression ("4", "0.5"); anything else (a real expression) -> default"""
    try:
        return max(0.0, float(str(text).strip()))
    except ValueError:
        return default


def _intensity(text) -> float:
    """U22 (intensity input) as plain number, -1 when it is a real expression"""
    try:
        return float(str(text).strip())
    except ValueError:
        return -1.0


def _clock_running(context) -> bool:
    scene = context.scene
    if getattr(scene, "tm_preview_use_timeline", False):
        return bool(context.screen and context.screen.is_animation_playing)
    return bool(getattr(scene, "tm_preview_playing", False))


def _sound_tick(context, p, objects, t: float) -> None:
    """start / stop sounds for preview time ``t`` (s). Called from the draw callback, once per new time."""
    from ..utils import SoundAssets
    st = _SOUND_STATE
    if st["t"] == t:
        return                              # another viewport already handled this time
    last, st["t"] = st["t"], t
    if not p.sound or not _clock_running(context):
        if st["active"]:
            SoundAssets.stop_all("fx")
            st["active"] = {}
        return
    jumped = last is None or t < last or t - last > 0.5     # scrub / loop / start: only take the state, play nothing
    seen = set()
    for ob in objects:
        if ob.as_pointer() in seen:
            continue                        # an item and its placements: play once
        seen.add(ob.as_pointer())
        for path, prog, mat, once, gains in _sound_programs(ob):
            key = ("fx", ob.as_pointer(), path)
            try:
                active = evaluate_program(prog, t * 1000.0, None) is not None
            except Exception:
                active = False
            was = st["active"].get(key, False)
            st["active"][key] = active
            if jumped:
                if not active:
                    SoundAssets.stop(key)
                continue
            if once:
                if active and not was:
                    _play_sound_asset(key, mat, gains)
            elif active and not SoundAssets.is_playing(key):
                _play_sound_asset(key, mat, gains)       # repeats while active (game: restarts when it ends)
            elif not active and was:
                SoundAssets.stop(key, mat.tm_asset_properties.sound.fade_out)   # cut / faded when inactive


def _play_sound_asset(key, mat, gains=(1.0, 1.0, -1.0)) -> None:
    """``gains``: node volume factor (U19 / 4), pitch (U21) and intensity (U22), as plain numbers"""
    from ..utils import SoundAssets
    SoundAssets.play_asset(key, mat, *gains)


_CLASSES = (FXPreview, TMFX_OT_preview_cleanup, TMFX_PT_preview)
_handle = {"draw": None}


@bpy.app.handlers.persistent
def _fx_changed(scene, depsgraph=None):
    from . import api
    if depsgraph is not None:
        api.on_depsgraph_update(scene, depsgraph)


@bpy.app.handlers.persistent
def _fx_reloaded(*_args):
    from . import api
    api.on_reload()
    _LOOKS.clear()
    _KEY_IDS.clear()
    _SOUNDS.clear()
    from ..utils import SoundAssets
    SoundAssets.stop_all("fx")
    clear_simulation_cache()


_HANDLERS = (("depsgraph_update_post", _fx_changed), ("load_post", _fx_reloaded), ("undo_post", _fx_reloaded),
             ("redo_post", _fx_reloaded))


def register():
    for c in _CLASSES:
        bpy.utils.register_class(c)
    for name, fn in _HANDLERS:
        hs = getattr(bpy.app.handlers, name)
        if fn not in hs:
            hs.append(fn)
    setattr(bpy.types.Scene, PREVIEW_ATTR, PointerProperty(type=FXPreview))
    if not bpy.app.background:
        _handle["draw"] = bpy.types.SpaceView3D.draw_handler_add(_draw, (), "WINDOW", "POST_VIEW")


def unregister():
    for name, fn in _HANDLERS:
        hs = getattr(bpy.app.handlers, name)
        if fn in hs:
            hs.remove(fn)
    if _handle["draw"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_handle["draw"], "WINDOW")
        _handle["draw"] = None
    _gpu.update(shader=None, white=None, textures={})
    delattr(bpy.types.Scene, PREVIEW_ATTR)
    for c in reversed(_CLASSES):
        bpy.utils.unregister_class(c)
