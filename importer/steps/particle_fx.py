"""ParticleFx -> particle fx empties (ObjectProp.PARTICLE_FX) at the scene node of the same name, fx data loaded
with FX.api.import_fx. Bitmap members of the fx are asset ids in the config; they are resolved to Bitmap asset
materials first (the FX editor references bitmaps by asset material name).
"""
from __future__ import annotations

import copy

import bpy

from ...properties.PropertyIdentifiers import ObjectProp
from ..assets import resolve_bitmap_asset
from ..structure import move_object, owner_collection

SECTIONS = ("ParticleFx",)


def apply(ctx) -> None:
    from ...FX import api as fx_api

    bitmap_ids = {aid: a for aid, a in ctx.config.assets.items() if a.get("Type") == "Bitmap"}
    resolved: dict[str, str] = {}

    for fx_cfg in ctx.config.list("ParticleFx"):
        name = fx_cfg.get("Name", "")
        obj = ctx.objects_by_name.get(name)
        if obj is None:
            obj = bpy.data.objects.new(name, None)
            ctx.collection.objects.link(obj)
            ctx.warn(f"particle fx '{name}' was not in the scene, created at the item origin")
        elif obj.type != "EMPTY":
            ctx.warn(f"particle fx '{name}' is not an empty in the scene, skipped")
            continue

        setattr(obj, ObjectProp.PARTICLE_FX, True)   # update callback initializes the fx data
        doc = fx_cfg.get("Fx")
        if doc:
            doc = _replace_bitmaps(ctx, copy.deepcopy(doc), bitmap_ids, resolved)
            for warning in fx_api.import_fx(obj, doc) or []:
                ctx.warn(f"particle fx '{name}': {warning}")
        if fx_cfg.get("Variant"):
            move_object(obj, owner_collection(ctx, fx_cfg["Variant"]))


def _replace_bitmaps(ctx, node, bitmap_ids: dict, resolved: dict):
    """asset ids -> Bitmap asset material names, everywhere in the document (only exact asset id strings)"""
    if isinstance(node, dict):
        return {k: _replace_bitmaps(ctx, v, bitmap_ids, resolved) for k, v in node.items()}
    if isinstance(node, list):
        return [_replace_bitmaps(ctx, v, bitmap_ids, resolved) for v in node]
    if isinstance(node, str) and node in bitmap_ids:
        if node not in resolved:
            mat = resolve_bitmap_asset(bitmap_ids[node], lambda m: ctx.warn(f"particle fx: {m}"))
            resolved[node] = mat.name if mat is not None else ""
        return resolved[node]
    return node
