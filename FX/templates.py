"""Particle fx templates (built-in: assets/templates/particle_fx/*.json, local: utils/TemplateLibrary).

A template is a "tm-fx/1" document as written by bridge.export_document: bitmaps are bitmap asset names.
Built-in templates use the internal game asset library's names (BMP_FoggerSmoke, BMP_Sparkler_D, ...); missing
ones are linked from the installed internal game asset library when a template is used.
"""
import copy
import re

import bpy

from . import bridge
from .codec import ROOT_CLASS


def _bitmap_names(node, out: set) -> set:
    if isinstance(node, dict):
        if node.get("$class") == "CPlugParticleGpuModel":
            name = (node.get("props") or {}).get("Bitmap")
            if isinstance(name, str) and name:
                out.add(name)
        for v in node.values():
            _bitmap_names(v, out)
    elif isinstance(node, list):
        for v in node:
            _bitmap_names(v, out)
    return out


def link_missing_bitmaps(names) -> list:
    """link bitmap assets that are not in this file from the internal game asset library; returns warnings"""
    missing = [n for n in sorted(names) if bpy.data.materials.get(n) is None]
    if not missing:
        return []
    from ..ui.widgets.asset_picker import _internal_library_materials
    blend, available = _internal_library_materials()
    if blend is None:
        return [f"internal game asset library not installed: bitmap(s) {', '.join(missing)} left empty "
                "(Blendermania > Asset Library)"]
    wanted = [n for n in missing if n in available]
    if wanted:
        with bpy.data.libraries.load(str(blend), link=True) as (_src, dst):
            dst.materials = wanted
    return [f"bitmap '{n}' is not in the internal game asset library, left empty" for n in missing if n not in available]


def _merge(current: dict, extra: dict) -> dict:
    """``current`` fx system + the effect nodes (emitters, variable updates, conditions) and variables of ``extra``"""
    out = copy.deepcopy(current)
    root = out["props"]["Root"]["props"]
    kids = list(root.get("Children") or [])
    kids += copy.deepcopy((extra["props"]["Root"]["props"].get("Children") or []))
    root["Children"] = kids
    known = {v["props"].get("Name") for v in (out["props"].get("Variables") or [])}
    variables = list(out["props"].get("Variables") or [])
    for v in extra["props"].get("Variables") or []:
        if v["props"].get("Name") not in known:
            variables.append(copy.deepcopy(v))
    out["props"]["Variables"] = variables
    # expressions of the added nodes may need the input context of the template (e.g. DecorationColorHSL)
    if out["props"].get("InputClassId") in (None, 4294967295):
        out["props"]["InputClassId"] = extra["props"].get("InputClassId", out["props"].get("InputClassId"))
    return out


def apply(settings, doc: dict, add: bool = False) -> list:
    """insert (replace the effect, it becomes the 'changed values' baseline) or add the template's emitters"""
    root = doc.get("vfx", doc)
    if root.get("$class") != ROOT_CLASS:
        return [f"template root is {root.get('$class')}, expected {ROOT_CLASS}: nothing changed"]
    warnings = link_missing_bitmaps(_bitmap_names(root, set()))
    if not add:
        return warnings + bridge.import_document(settings, {"vfx": root}, as_template=True)
    baseline = settings.template_json
    current = bridge.read_node(settings.vfx, ROOT_CLASS)
    warnings += bridge.import_document(settings, {"vfx": _merge(current, root)}, as_template=False)
    settings.template_json = baseline          # adding emitters keeps the previous baseline
    return warnings


# ------------------------------------------------------------------ variable templates
# "tm-fx/1" document whose root holds only groups of variable updates ("Variables: ..."), plus
#   "shared"  names of groups other templates use too: added once, later templates use the ones that are there
#   "help"    {"outputs": [[variable, text]], "settings": [[variable, text]], "example": text}
_NAME = re.compile(r"'[^']*'|(?<![\w.])[A-Za-z_]\w*")
_NO_CONTEXT = (None, -1, 4294967295)


def _nodes(node):
    """props of an effect node and everything below it"""
    p = (node or {}).get("props") or {}
    if p:
        yield p
        for c in [*(p.get("Children") or []), p.get("Child")]:
            yield from _nodes(c)


def _only_updates(node) -> bool:
    types = [p.get("Type") for p in _nodes(node)]
    return 3 in types and all(t in (0, 1, 3) for t in types)


def _assigned(node) -> set:
    return {p.get("VariableName") for p in _nodes(node) if p.get("Type") == 3}


def _names(node) -> set:
    """names used in a group: assigned variables and everything its expressions read"""
    out = _assigned(node)
    for p in _nodes(node):
        for k in ("Condition", "Expression"):
            out |= {m[0] for m in _NAME.finditer(p.get(k) or "")}
    return out


def _rename(node, names: dict):
    """rename variables in a group (changes ``node``)"""
    swap = lambda text: _NAME.sub(lambda m: names.get(m[0], m[0]), text)
    for p in _nodes(node):
        for k in ("Condition", "Expression"):
            if p.get(k):
                p[k] = swap(p[k])
        if p.get("Type") == 3:
            old = p.get("VariableName")
            p["VariableName"] = names.get(old, old)
            if p.get("Name"):
                p["Name"] = swap(p["Name"])


def variables_document(settings) -> dict | None:
    """the variable updates of an fx (groups / nodes directly below the root) as a variable template"""
    vfx = bridge.read_node(settings.vfx, ROOT_CLASS)
    props = vfx["props"]
    kids = [c for c in (props["Root"]["props"].get("Children") or []) if _only_updates(c)]
    if not kids:
        return None
    used = set().union(*(_names(k) for k in kids))
    props["Root"]["props"]["Children"] = kids
    props["Variables"] = [v for v in props.get("Variables") or [] if v["props"].get("Name") in used]
    return {"format": "tm-fx/1", "vfx": vfx}


def insert_variables(settings, doc: dict) -> tuple[list, list]:
    """add the variables of a variable template and their updates in front of the emitters.
    Returns (warnings, [(icon, text)] explaining what can be used now)."""
    root = copy.deepcopy(doc.get("vfx", doc))
    if root.get("$class") != ROOT_CLASS:
        return [f"template root is {root.get('$class')}, expected {ROOT_CLASS}: nothing changed"], []
    warnings, extra = [], root["props"]
    current = bridge.read_node(settings.vfx, ROOT_CLASS)
    props = current["props"]
    kids = list(props["Root"]["props"].get("Children") or [])
    variables = list(props.get("Variables") or [])
    known = {v["props"].get("Name") for v in variables}

    shared, mine, reused = set(doc.get("shared") or ()), [], set()
    for g in extra["Root"]["props"].get("Children") or []:
        there = g["props"].get("Name") in shared and any(
            k["props"].get("Name") == g["props"]["Name"] and _assigned(g) <= _assigned(k) for k in kids)
        if there and _assigned(g) <= known:
            reused |= _names(g)
        else:
            mine.append(g)
    new = [v for v in extra.get("Variables") or [] if not (v["props"].get("Name") in reused and v["props"]["Name"] in known)]
    names = {v["props"]["Name"] for v in new}
    renamed = {}
    if names & known:                      # a second set, or a name the fx already uses for something else
        n = 2
        while {f"{x}{n}" for x in names} & (known | names):
            n += 1
        renamed = {x: f"{x}{n}" for x in names}
        for g in mine:
            _rename(g, renamed)
            g["props"]["Name"] = f"{g['props'].get('Name') or 'Variables'} {n}"
        for v in new:
            v["props"]["Name"] = renamed[v["props"]["Name"]]

    at = 0                                 # after the updates that are already in front of the emitters
    while at < len(kids) and _only_updates(kids[at]):
        at += 1
    props["Root"]["props"]["Children"] = kids[:at] + mine + kids[at:]
    props["Variables"] = variables + new
    context = extra.get("InputClassId")
    if context not in _NO_CONTEXT:
        if props.get("InputClassId") in _NO_CONTEXT:
            props["InputClassId"] = context
        elif props["InputClassId"] != context:
            warnings.append(f"these variables need the input context {context}, this FX uses {props['InputClassId']}")
    baseline = settings.template_json
    warnings += bridge.import_document(settings, {"vfx": current}, as_template=False)
    settings.template_json = baseline      # like adding emitters: the previous baseline stays

    text, info = doc.get("help") or {}, []
    for icon, key in (("DRIVER", "outputs"), ("PREFERENCES", "settings")):
        info += [(icon, f"{renamed.get(name, name)}: {what}") for name, what in text.get(key) or []]
    if text.get("example"):
        info.append(("INFO", "Example: " + _NAME.sub(lambda m: renamed.get(m[0], m[0]), text["example"])))
    if text.get("note"):
        info.append(("ERROR", text["note"]))
    return warnings, info
