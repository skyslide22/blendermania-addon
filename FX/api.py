"""Public API used by the item exporter (utils/ItemConfigBuilder.py) and the panels.

    from ..FX import api as fx_api
    if fx_api.is_fx_node(obj):
        doc = fx_api.export_fx(obj, asset_ref)   # ItemConfig.ParticleFx[].Fx
"""
import bpy

from . import bridge, codec, fxexpr
from .codec import ROOT_CLASS
from .props import OBJECT_ATTR, get_schema, is_fx_node  # noqa: F401  (re-exported)


def _settings(obj):
    return getattr(obj, OBJECT_ATTR)


def export_fx(obj, asset_ref=None):
    """``{"format", "vfx"}`` document. ``asset_ref(material) -> asset id`` registers the
    bitmap assets of the item (see ItemConfigBuilder._asset_ref); default: material name."""
    doc = bridge.export_document(_settings(obj), asset_ref)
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
    if is_fx_node(obj):
        bridge.init_document(_settings(obj))


def get_fx_issues(obj) -> list:
    """Errors that make the converter fail (empty list = exportable)."""
    issues = []
    s = _settings(obj)
    try:
        doc = export_fx(obj)
    except Exception as e:   # never let validation break the export dialog
        return [f"<{obj.name}>: fx data can not be read ({e})"]
    root = doc["vfx"]["props"].get("Root") or {}
    if root.get("props", {}).get("Type", -1) < 0:
        issues.append(f"<{obj.name}>: root effect node has no type")
    from .schema import ASSET_REFS
    for mat in bridge.used_assets(s.vfx, ROOT_CLASS):
        props = mat.tm_asset_properties
        if props.asset_type not in ASSET_REFS.values():
            issues.append(f"<{obj.name}>: asset <{mat.name}> is no bitmap or sound asset")
    issues += [f"<{obj.name}>: {m}" for m in expression_problems(doc["vfx"])[0]]
    return list(dict.fromkeys(issues))


# ---- change tracking: the panel and the preview cache per fx node until its data changes
_EPOCH = [0]            # bumped on file load / undo / redo: every cache is stale
_GEN = {}               # fx node pointer -> edit generation (depsgraph updates that are not transform only)
_REPORTS = {}           # fx node pointer -> (key, (issues, warnings))


def fx_cache_key(obj) -> tuple:
    """changes whenever the fx data of ``obj`` may have changed (edits, import, undo, file load)"""
    return (_EPOCH[0], _GEN.get(obj.as_pointer(), 0))


def touch(obj=None) -> None:
    """mark ``obj``'s fx data (None: all) as changed"""
    if obj is None:
        _EPOCH[0] += 1
    else:
        key = obj.as_pointer()
        _GEN[key] = _GEN.get(key, 0) + 1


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


def fx_report(obj) -> tuple[list, list]:
    """(get_fx_issues, get_fx_warnings) of ``obj``, cached until its fx data changes (the panel draws every frame
    while the preview plays: a full export per redraw made selected fx nodes unusable)"""
    key = fx_cache_key(obj)
    hit = _REPORTS.get(obj.as_pointer())
    if hit is not None and hit[0] == key:
        return hit[1]
    if len(_REPORTS) > 256:
        _REPORTS.clear()
    rep = (get_fx_issues(obj), get_fx_warnings(obj))
    _REPORTS[obj.as_pointer()] = (key, rep)
    return rep


def get_fx_warnings(obj) -> list:
    """Expressions the game ignores (no crash, but the node does nothing) and variables that can not hold a number."""
    try:
        doc = bridge.export_document(_settings(obj))
        empty = _drop_empty_sounds(doc["vfx"].get("props", {}).get("Root"))
        out = [f"<{obj.name}>: {m}" for m in expression_problems(doc["vfx"])[1]]
        if empty:
            out.append(f"<{obj.name}>: {empty} sound node(s) without a sound: left out on export (pick a Sound asset)")
        return out
    except Exception:
        return []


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
