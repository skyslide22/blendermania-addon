"""Public API used by the item exporter (utils/ItemConfigBuilder.py) and the panels.

    from ..FX import api as fx_api
    if fx_api.is_fx_node(obj):
        doc = fx_api.export_fx(obj, asset_ref)   # ItemConfig.ParticleFx[].Fx

Master FX: an fx node can use another fx node's system (``tm_fx.source``, same file or linked) and only override
variable defaults (``tm_fx.overrides``), so many items share one definition without a copy each:

    fx_api.set_fx_source(item_fx, master_fx, {"Height": 120.0, "Hue": 0.3})
    fx_api.export_fx(item_fx)    # the master's document with these variable defaults
"""
import copy
import json
import struct
import time

import bpy

from . import bridge, codec, fxexpr
from .codec import ROOT_CLASS
from .props import OBJECT_ATTR, get_schema, is_fx_node  # noqa: F401  (re-exported)


def _settings(obj):
    return getattr(obj, OBJECT_ATTR)


# ---- master FX (source + variable overrides)
def fx_chain(obj) -> list:
    """``[obj, its master, the master's master, ...]``; stops at a node without master, a master that is no fx node
    or a cycle (see fx_source_problem)"""
    chain, seen = [obj], {obj.as_pointer()}
    src = getattr(_settings(obj), "source", None)
    while src is not None and is_fx_node(src) and src.as_pointer() not in seen:
        chain.append(src)
        seen.add(src.as_pointer())
        src = getattr(_settings(src), "source", None)
    return chain


def fx_source(obj):
    """the fx node whose system ``obj`` uses (``obj`` itself when it has no master)"""
    return fx_chain(obj)[-1]


def fx_source_problem(obj) -> str:
    """why the master chain of ``obj`` is broken ('' = fine)"""
    chain = fx_chain(obj)
    src = getattr(_settings(chain[-1]), "source", None)
    if src is None:
        return ""
    if not is_fx_node(src):
        return f"master <{src.name}> is no FX empty"
    return f"master chain loops back to <{src.name}>"


def fx_overrides(obj) -> dict:
    """variable name -> default of ``obj`` and its masters (the nearest one wins)"""
    out = {}
    for ob in reversed(fx_chain(obj)[:-1]):
        for o in _settings(ob).overrides:
            if o.name:
                out[o.name] = o.value
    return out


def _bits(value: float) -> int:
    return struct.unpack("<i", struct.pack("<f", float(value)))[0]


def _from_bits(i) -> float:
    try:
        return struct.unpack("<f", struct.pack("<i", int(i)))[0]
    except (struct.error, TypeError, ValueError, OverflowError):
        return 0.0


def variable_value(var_props: dict):
    """default of a wire Variable (``props``) as number, None for types without a number default"""
    t = var_props.get("Type", 2)
    if t == 2:
        return _from_bits(var_props.get("U02", 0))
    if t == 1:
        return float(var_props.get("U02", 0))
    if t == 0:
        return 1.0 if var_props.get("U01") else 0.0
    return None


def apply_overrides(vfx: dict, overrides: dict) -> list:
    """write ``overrides`` (name -> number) as variable defaults into wire system ``vfx``; returns the names that are
    no variable of it (or of a type without a number default)"""
    found = set()
    for v in (vfx.get("props") or {}).get("Variables") or []:
        p = v.setdefault("props", {})
        name = p.get("Name")
        if name not in overrides:
            continue
        val, t = overrides[name], p.get("Type", 2)
        if t == 2:
            p["U02"] = _bits(val)
        elif t == 1:
            p["U02"] = int(round(val))
        elif t == 0:
            p["U01"] = bool(val)
        else:
            continue
        found.add(name)
    return [n for n in overrides if n not in found]


_VARS = {}              # fx node pointer -> (fx_cache_key, fx_variables), the panel draws them every redraw


def fx_variables(obj) -> list[tuple[str, int, float | None]]:
    """(name, type, default) of the variables ``obj`` exports, without the overrides of ``obj`` itself (= what the
    master gives it). Cached until the fx data changes."""
    key = (fx_cache_key(obj), _source_state(obj)[0])
    hit = _VARS.get(obj.as_pointer())
    if hit is not None and hit[0] == key:
        return hit[1]
    if len(_VARS) > 256:
        _VARS.clear()
    out = _fx_variables(obj)
    _VARS[obj.as_pointer()] = (key, out)
    return out


def _fx_variables(obj) -> list:
    info = _source_info(obj)
    if info["error"]:
        return []
    doc = {"vfx": {"props": {"Variables": copy.deepcopy(info["variables"])}}}
    chain = fx_chain(obj)
    inherited = {}
    for ob in reversed(chain[1:-1]):
        inherited.update({o.name: o.value for o in _settings(ob).overrides if o.name})
    apply_overrides(doc["vfx"], inherited)
    out = []
    for v in doc["vfx"].get("props", {}).get("Variables") or []:
        p = v.get("props") or {}
        out.append((p.get("Name", ""), p.get("Type", 2), variable_value(p)))
    return out


def set_fx_source(obj, master, overrides: dict | None = None, replace: bool = True) -> None:
    """Make ``obj`` (an empty, marked as FX if it is not yet) use ``master``'s fx system with ``overrides``
    (variable name -> default: float for Type 2, int for Type 1, 0/1 for Type 0). ``master`` None removes the master
    (``obj`` gets an empty fx system, see detach_fx_source to keep the result). ``replace`` False keeps the other
    overrides. ``obj``'s own fx data is freed: only the pointer and the overrides are stored."""
    from ..properties.PropertyIdentifiers import ObjectProp
    if master is not None:
        if not is_fx_node(master):
            raise ValueError(f"{master.name} is no FX empty")
        if obj in fx_chain(master):
            raise ValueError(f"{master.name} uses {obj.name}: masters can not loop")
    if not getattr(obj, ObjectProp.PARTICLE_FX, False):
        setattr(obj, ObjectProp.PARTICLE_FX, True)
    s = _settings(obj)
    free_data(s)
    s.source = master          # update callback: inits an own (empty) system when master is None
    if overrides is not None:
        set_fx_overrides(obj, overrides, replace)
    touch(obj)


def set_fx_overrides(obj, overrides: dict, replace: bool = True) -> None:
    """set variable default overrides (name -> number); ``replace`` drops the overrides not in ``overrides``"""
    s = _settings(obj)
    old = {o.name: o.value for o in s.overrides} if not replace else {}
    old.update({str(k): float(v) for k, v in overrides.items()})
    s.overrides.clear()
    for name in sorted(old):
        o = s.overrides.add()
        o.name, o.value = name, old[name]
    touch(obj)


def detach_fx_source(obj) -> list:
    """give ``obj`` its own copy of the resolved fx system (master + overrides) and remove the master"""
    doc = export_fx(obj)
    s = _settings(obj)
    s.source = None
    s.overrides.clear()
    free_data(s)
    touch(obj)
    return bridge.import_document(s, doc)


def free_data(s) -> None:
    """drop the stored fx system of settings ``s`` (it may be a full copy of ~0.5 MB)"""
    s.outline.clear()
    s.template_json = ""
    s.schema_id = ""
    s.selected_path = "vfx"
    s.property_unset("vfx")


def export_fx(obj, asset_ref=None):
    """``{"format", "vfx"}`` document. ``asset_ref(material) -> asset id`` registers the
    bitmap assets of the item (see ItemConfigBuilder._asset_ref); default: material name.
    A node with a master exports the master's system with the override variable defaults."""
    doc = bridge.export_document(_settings(fx_source(obj)), asset_ref)
    overrides = fx_overrides(obj)
    if overrides:
        apply_overrides(doc["vfx"], overrides)
    _drop_empty_sounds(doc["vfx"].get("props", {}).get("Root"))
    return doc


def _empty_sound(node) -> bool:
    p = node.get("props") if isinstance(node, dict) else None
    return isinstance(p, dict) and p.get("Type") == 5 and not p.get("Sound")


def _drop_empty_sounds(node) -> int:
    """remove sound emitter nodes without a sound (templates leave the sound to pick; an empty sound node was never
    tested in game). A Condition whose child is such a node gets an empty group. Returns the number removed."""
    p = node.get("props") if isinstance(node, dict) else None
    if not isinstance(p, dict):
        return 0
    n = 0
    kids = p.get("Children")
    if isinstance(kids, list):
        keep = [k for k in kids if not _empty_sound(k)]
        n += len(kids) - len(keep)
        p["Children"] = keep
        for k in keep:
            n += _drop_empty_sounds(k)
    child = p.get("Child")
    if _empty_sound(child):
        p["Child"] = {"$struct": "CPlugFxSystem.EffectNode", "props": {"Type": 0, "Name": "", "Children": []}}
        n += 1
    elif isinstance(child, dict):
        n += _drop_empty_sounds(child)
    return n


def import_fx(obj, data, as_template=False) -> list:
    return bridge.import_document(_settings(obj), data, as_template)


def init_fx(obj) -> None:
    """Called when an object becomes a particle fx node."""
    if is_fx_node(obj) and _settings(obj).source is None:
        bridge.init_document(_settings(obj))


def get_fx_issues(obj) -> list:
    """Errors that make the converter fail (empty list = exportable)."""
    issues = []
    problem = fx_source_problem(obj)
    if problem:
        issues.append(f"<{obj.name}>: {problem}")
    s = _settings(fx_source(obj))
    try:
        doc = export_fx(obj)
        assets = bridge.used_document_assets(s)
    except Exception as e:   # never let validation break the export dialog
        return [f"<{obj.name}>: fx data can not be read ({e})"]
    issues += _document_issues(obj, doc["vfx"], assets, expression_problems(doc["vfx"])[0])
    return list(dict.fromkeys(issues))


def _document_issues(obj, vfx, assets, expression_errors) -> list:
    issues = []
    root = vfx["props"].get("Root") or {}
    if root.get("props", {}).get("Type", -1) < 0:
        issues.append(f"<{obj.name}>: root effect node has no type")
    from .schema import ASSET_REFS
    for mat in assets:
        if mat.tm_asset_properties.asset_type not in ASSET_REFS.values():
            issues.append(f"<{obj.name}>: asset <{mat.name}> is no bitmap or sound asset")
    return issues + [f"<{obj.name}>: {m}" for m in expression_errors]


# ---- change tracking: the panel and the preview cache per fx node until its data changes
_EPOCH = [0]            # bumped on file load / undo / redo: every cache is stale
_GEN = {}               # fx node pointer -> edit generation (depsgraph updates that are not transform only)
_TOUCHED = {}           # fx node pointer -> time of its last edit
_REPORTS = {}           # fx node pointer -> (key, (issues, warnings))


def fx_cache_key(obj) -> tuple:
    """changes whenever the fx data of ``obj`` (or of its masters) may have changed (edits, import, undo, file load)"""
    return (_EPOCH[0],) + tuple((o.as_pointer(), _GEN.get(o.as_pointer(), 0)) for o in fx_chain(obj))


def touch(obj=None) -> None:
    """mark ``obj``'s fx data (None: all) as changed"""
    if obj is None:
        _EPOCH[0] += 1
    else:
        key = obj.as_pointer()
        _GEN[key] = _GEN.get(key, 0) + 1
        _TOUCHED[key] = time.monotonic()


def on_depsgraph_update(scene, depsgraph) -> None:
    for u in depsgraph.updates:
        ob = u.id
        if isinstance(ob, bpy.types.Object) and not (u.is_updated_transform and not u.is_updated_geometry
                                                     and not u.is_updated_shading):
            ob = ob.original
            if is_fx_node(ob):
                touch(ob)


def on_reload(*_args) -> None:
    touch()
    _REPORTS.clear()
    _VARS.clear()
    _EMITTERS.clear()
    _SOURCES.clear()
    _TOUCHED.clear()


# ---- what the panel shows of an fx system: read once per change of the system, shared by all nodes using it
_SOURCES = {}           # fx node pointer (master resolved) -> (key, info)
_SETTLE_S = 0.4         # an edit going on (slider drag) keeps the last info, read again when it stops
_REFRESH = [False]


def _read_source(src) -> dict:
    mats = []
    try:
        doc = bridge.export_document(_settings(src), lambda mat: mats.append(mat) or mat.name)
    except Exception as e:
        return {"error": str(e) or type(e).__name__}
    vfx = doc["vfx"]
    props = vfx.get("props") or {}
    info = {"error": "", "assets": mats, "emitters": count_emitters(vfx), "variables": props.get("Variables") or []}
    info["empty_sounds"] = _drop_empty_sounds(props.get("Root"))
    info["problems"] = expression_problems(vfx)
    info["vfx"] = {"props": {"Root": {"props": {"Type": ((props.get("Root") or {}).get("props") or {}).get("Type", -1)}}}}
    return info


def _source_state(obj) -> tuple:
    """(key, info) of the system ``obj`` uses. Reading takes ~0.1 s for a big one: while it is being edited the info
    of the last read stays, a timer redraws the panel after the last edit"""
    src = fx_source(obj)
    ptr, key = src.as_pointer(), fx_cache_key(src)
    hit = _SOURCES.get(ptr)
    if hit is not None and hit[0] != key and time.monotonic() - _TOUCHED.get(ptr, 0.0) < _SETTLE_S:
        if not _REFRESH[0]:
            _REFRESH[0] = True
            bpy.app.timers.register(_refresh_panels, first_interval=_SETTLE_S)
        return hit
    if hit is None or hit[0] != key:
        if len(_SOURCES) > 64:
            _SOURCES.clear()
        hit = _SOURCES[ptr] = (key, _read_source(src))
    return hit


def _source_info(obj) -> dict:
    return _source_state(obj)[1]


def _refresh_panels():
    _REFRESH[0] = False
    wm = bpy.context.window_manager
    for win in wm.windows if wm else ():
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                for region in area.regions:
                    if region.type == "UI":
                        region.tag_redraw()
    return None


# ---- emitter limits of the game (tested in the map editor 2026-12-21/22, FxResearch/findings.md round 39 + FxLimit2)
MAP_EMITTER_BUDGET = 990    # emitters of all different items of a map: with more (about 1024) some effects keep glowing
MAP_EMITTER_LIMIT = 2048    # the game logs an overrun above it (its own effects included, 29 on the test maps)
ITEM_EMITTER_LIMIT = 1000   # emitters of one item: 1000 load, 1024 crash the game on map load
_EMITTERS = {}              # fx node pointer (master resolved) -> (key, emitter keys)


def count_emitters(vfx: dict) -> int:
    """particle emitter nodes of an fx system wire tree"""
    return sum(1 for p in _effect_nodes((vfx.get("props") or {}).get("Root")) if p.get("Type") == 4)


def fx_emitters(obj) -> tuple:
    """key of every particle emitter of the system ``obj`` uses (its master's), cached until the fx data changes.
    Equal keys = equal emitter settings = one file when the export shares emitters"""
    src = fx_source(obj)
    key = fx_cache_key(src)
    hit = _EMITTERS.get(src.as_pointer())
    if hit is None or hit[0] != key:
        try:
            vfx = bridge.export_document(_settings(src))["vfx"]
            emitters = tuple(hash(json.dumps(p.get("Emitter"), sort_keys=True))
                             for p in _effect_nodes((vfx.get("props") or {}).get("Root")) if p.get("Type") == 4)
        except Exception:       # unreadable fx data is reported by get_fx_issues
            return ()
        hit = _EMITTERS[src.as_pointer()] = (key, emitters)
    return hit[1]


def fx_report(obj) -> tuple[list, list]:
    """(get_fx_issues, get_fx_warnings) of ``obj``, cached until its fx data changes (the panel draws every frame
    while the preview plays: a full export per redraw made selected fx nodes unusable)"""
    key = (fx_cache_key(obj), _source_state(obj)[0])
    hit = _REPORTS.get(obj.as_pointer())
    if hit is not None and hit[0] == key:
        return hit[1]
    if len(_REPORTS) > 256:
        _REPORTS.clear()
    rep = _report(obj, _source_info(obj))
    _REPORTS[obj.as_pointer()] = (key, rep)
    return rep


def _report(obj, info) -> tuple[list, list]:
    """(issues, warnings) from the info of the system (get_fx_issues / get_fx_warnings read it from Blender)"""
    problem = fx_source_problem(obj)
    issues = [f"<{obj.name}>: {problem}"] if problem else []
    if info["error"]:
        return issues + [f"<{obj.name}>: fx data can not be read ({info['error']})"], []
    issues += _document_issues(obj, info["vfx"], info["assets"], info["problems"][0])
    unknown = apply_overrides({"props": {"Variables": copy.deepcopy(info["variables"])}}, fx_overrides(obj))
    return (list(dict.fromkeys(issues)),
            _document_warnings(obj, info["problems"][1], unknown, info["emitters"], info["empty_sounds"]))


def get_fx_warnings(obj) -> list:
    """Expressions the game ignores (no crash, but the node does nothing) and variables that can not hold a number."""
    try:
        doc = bridge.export_document(_settings(fx_source(obj)))
        unknown = apply_overrides(doc["vfx"], fx_overrides(obj))
        empty = _drop_empty_sounds(doc["vfx"].get("props", {}).get("Root"))
        return _document_warnings(obj, expression_problems(doc["vfx"])[1], unknown, count_emitters(doc["vfx"]), empty)
    except Exception:
        return []


def _document_warnings(obj, expression_warnings, unknown, emitters, empty) -> list:
    out = [f"<{obj.name}>: {m}" for m in expression_warnings]
    own = fx_overrides(obj)
    if any(n.startswith("StartViewA") and not own.get(n, v) for n, _t, v in fx_variables(obj)):
        out.append(f"<{obj.name}>: race clock without a race start, it misses every restart (use Set Race Start)")
    out += [f"<{obj.name}>: override '{n}' is no number variable of the master: ignored" for n in unknown]
    if emitters > ITEM_EMITTER_LIMIT:
        out.append(f"<{obj.name}>: {emitters} particle emitters, more than about {ITEM_EMITTER_LIMIT} in one item "
                   "crash the game when the map loads")
    if empty:
        out.append(f"<{obj.name}>: {empty} sound node(s) without a sound: left out on export (pick a Sound asset)")
    return out


# effect node fields holding expressions, by node type (names from the game)
_EXPR_FIELDS = {
    1: ("Condition",),
    3: ("Expression",),
    4: ("U02", "U03", "U04", "U05", "U06", "U07", "U08", "U09", "U10", "U11", "U14", "U15"),
}
_NO_CONTEXT = (-1, 0xFFFFFFFF)


def _effect_nodes(node):
    if not isinstance(node, dict):
        return
    p = node.get("props") or {}
    yield p
    for k in ("Children", "Child"):
        v = p.get(k)
        for c in (v if isinstance(v, list) else [v]):
            yield from _effect_nodes(c)


def _gpu_models(node):
    """props of every gpu model below a wire node"""
    if isinstance(node, dict):
        if node.get("$class") == "CPlugParticleGpuModel":
            yield node.setdefault("props", {})
        node = list(node.values())
    if isinstance(node, list):
        for child in node:
            yield from _gpu_models(child)


def _same_look_hue(gpus: list) -> tuple[str, str]:
    """(hue, lightness) that keep the look of an emitter without node hue once it reads one"""
    hue = next((g.get("Hue", 0.0) for g in gpus if g.get("UseHueShift")), None)     # colour of the gpu model itself
    if hue is not None:
        return f"{float(hue) % 1.0:.4f}", "0.5"
    return "0", "0.5" if any(g.get("UseEnergyOverLife") for g in gpus) else "1"


def _emitters(obj) -> list:
    """(effect node, [gpu model]) property groups of every particle emitter of ``obj``'s own fx system"""
    out = []
    for pg, cname in bridge.walk(_settings(obj).vfx, ROOT_CLASS):
        if cname == f"{ROOT_CLASS}.EffectNode" and str(pg.Type) == "4":
            out.append((pg, [g for g, c in bridge.walk(pg, cname) if c == _GPU_MODEL]))
    return out


_GPU_MODEL = "CPlugParticleGpuModel"


def _takes_hue(gpus: list) -> bool:
    """a colour ramp wins over every hue"""
    return any(not (g.UseColorOverLife and g.BitmapOverLife) for g in gpus)


def _switch_hue_on(gpus: list) -> None:
    for g in gpus:
        for key in ("UseHueShift", "UseEmitterHue"):
            bridge.set_written(g, _GPU_MODEL, key, True)


def enable_color_skins(obj) -> tuple[int, int]:
    """every emitter of ``obj`` takes the colour skin of the map editor, its look without a skin stays the same.
    Returns (emitters that take it, emitters left alone because of their colour ramp)"""
    takes = ramps = 0
    for node, gpus in _emitters(obj):
        if not _takes_hue(gpus):
            ramps += bool(gpus)
            continue
        takes += 1
        if all(g.UseHueShift and g.UseEmitterHue for g in gpus):
            continue
        node.U14, node.U15 = _same_look_hue([{k: getattr(g, k) for k in ("UseHueShift", "Hue", "UseEnergyOverLife")} for g in gpus])
        _switch_hue_on(gpus)
    touch(obj)
    return takes, ramps


def set_emitter_color(obj, hue: float, lightness: float) -> tuple[int, int]:
    """the same colour for every emitter of ``obj``, returns the counts of enable_color_skins"""
    takes = ramps = 0
    for node, gpus in _emitters(obj):
        if not _takes_hue(gpus):
            ramps += bool(gpus)
            continue
        takes += 1
        node.U14, node.U15 = f"{hue:.3f}", f"{lightness:.3f}"
        _switch_hue_on(gpus)
    touch(obj)
    return takes, ramps


def has_color_emitter(obj) -> bool:
    """an emitter of ``obj`` (or its master) reads the hue of its node"""
    return any(g.UseHueShift and g.UseEmitterHue for _, gpus in _emitters(fx_source(obj)) for g in gpus)


def enable_emitter_hue(docs: list) -> None:
    """Lets the colour skins of the map editor (they set LinearHue01 + HueLightness of the emitter nodes) colour the
    exported fx documents of an item. Emitters that read both already are left alone, and then the others too: the
    author chose which ones have a colour. Else all of them get it, with a default that looks as before:
    white, or red for Energy Over Life (it goes from white to the hue, red without one)."""
    emitters = [(p, list(_gpu_models(p.get("Emitter")))) for doc in docs
                for p in _effect_nodes((doc["vfx"].get("props") or {}).get("Root")) if p.get("Type") == 4]
    if any(g.get("UseHueShift") and g.get("UseEmitterHue") for _, gpus in emitters for g in gpus):
        return
    for p, gpus in emitters:
        p["U14"], p["U15"] = _same_look_hue(gpus)
        for g in gpus:
            g["UseHueShift"] = g["UseEmitterHue"] = True


def expression_problems(vfx: dict) -> tuple[list, list]:
    """(errors, warnings) of every expression of an fx system wire tree (sub fx systems included).
    errors crash the game in tests: unknown function / name, undeclared UpdateVar target, nesting > 128."""
    errors, warnings = [], []
    props = vfx.get("props") or {}
    variables = props.get("Variables") or []
    names = [(v.get("props") or {}).get("Name") for v in variables]
    context = props.get("InputClassId", -1) not in _NO_CONTEXT
    for v in variables:
        vp = v.get("props") or {}
        if vp.get("Type") == 0:
            warnings.append(f"variable '{vp.get('Name')}' is Type 0 (bool): it holds only 0/1, use Type 2 (float) "
                            "for numbers")
    for p in _effect_nodes(props.get("Root")):
        t = p.get("Type")
        if t == 3 and p.get("VariableName") and p["VariableName"] not in names:
            errors.append(f"update of '{p['VariableName']}', which is not in Variables (crashes the game)")
        if t == 2 and isinstance(p.get("SubSystem"), dict):
            e, w = expression_problems(p["SubSystem"])
            errors += e
            warnings += w
        for k in _EXPR_FIELDS.get(t, ()):
            e, w = fxexpr.check_expr(p.get(k), names, context)
            errors += e
            warnings += w
    return list(dict.fromkeys(errors)), list(dict.fromkeys(warnings))


def validate_fx(obj) -> list:
    """Non-fatal findings of the schema validation (unknown enum values, unsorted curve keys, ...)."""
    try:
        return codec.validate(get_schema(), export_fx(obj)["vfx"], ROOT_CLASS)
    except Exception as e:
        return [str(e)]
