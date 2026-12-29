"""Validation of particle fx empties (see FX package, ItemConfig.ParticleFx)."""
from __future__ import annotations

import os

from .FunctionsV2 import (is_particle_fx_node, is_collection_instance, get_instanced_collections,
                          get_instanced_particle_fx, get_object_moving_group)


def get_particle_fx_issues(objs=()) -> list[str]:
    """errors of all particle fx empties among the exported objects of an item, those of instanced collections included"""
    from ..FX import api as fx_api

    fx_objs = [o for o in objs if is_particle_fx_node(o)]
    fx_objs = list(dict.fromkeys(fx_objs + get_instanced_particle_fx(objs)))

    errors: list[str] = []
    for obj in sorted(fx_objs, key=lambda o: o.name):
        errors += fx_api.get_fx_issues(obj)
    errors += _get_moving_fx_issues(objs, fx_objs)
    return list(dict.fromkeys(errors))


def get_item_emitters(objs) -> tuple:
    """keys of the particle emitters of an item (fx_api.fx_emitters): its own fx empties plus those of instanced
    collections (once per collection, the instances share one fx)"""
    from ..FX import api as fx_api

    fx_objs = [o for o in objs if is_particle_fx_node(o)] + get_instanced_particle_fx(objs)
    return tuple(key for o in dict.fromkeys(fx_objs) for key in fx_api.fx_emitters(o))


def get_item_emitter_warning(objs) -> str:
    """'' or why the item has too many particle emitters (the game crashes when a map with it loads, sharing equal
    emitters doesn't help)"""
    from ..FX.api import ITEM_EMITTER_LIMIT

    count = len(get_item_emitters(objs))
    if count <= ITEM_EMITTER_LIMIT:
        return ""
    return (f"{count} particle emitters: more than about {ITEM_EMITTER_LIMIT} in one item crash the game when the map "
            "loads")


def get_map_emitter_warning(items: dict[str, tuple[tuple, str]]) -> str:
    """'' or why the different items of a map ({item name: (emitter keys, folder of the shared emitter files or '')})
    have too many particle emitters together. Every item counts once, however often it is placed, a shared emitter once
    for all items that reference it in the same folder (as the game sees it: AssetFolderLinks.shared_emitter_folder)."""
    from ..FX.api import MAP_EMITTER_BUDGET, MAP_EMITTER_LIMIT

    embedded = {name: len(keys) for name, (keys, folder) in items.items() if not folder}
    shared = {(folder, key) for keys, folder in items.values() if folder for key in keys}
    total = sum(embedded.values()) + len(shared)
    if total <= MAP_EMITTER_BUDGET:
        return ""
    top = sorted(embedded.items() or ((n, len(set(k))) for n, (k, _) in items.items()), key=lambda i: (-i[1], i[0]))
    names = ", ".join(f"{name} ({count})" for name, count in top[:3])
    if total >= MAP_EMITTER_LIMIT:
        what = f"over the game's limit of {MAP_EMITTER_LIMIT} per map: effects look broken and the game can crash"
    else:
        what = (f"more than about {MAP_EMITTER_BUDGET} per map: some effects keep glowing instead of ending "
                "(use fewer different FX items, copies of one item are free)")
    hint = f". {len(embedded)} items don't share equal emitters: export them again with 'Share FX emitters'" \
        if len(embedded) > 1 else ""
    # EmbedItems puts all items into one folder of the map: a shared emitter counts once for all of them (FxShare8)
    real = {folder: os.path.realpath(folder) if os.path.isabs(folder) else "" for folder, _ in shared}
    in_map = sum(embedded.values()) + len({(real[folder], key) for folder, key in shared})
    if in_map < total:
        hint += f". With the items embedded in the map (EmbedItems) it's {in_map}"
    return f"{total} particle emitters in {len(items)} different FX items, {what}. Most: {names}{hint}"


def _get_moving_fx_issues(objs, fx_objs) -> list[str]:
    """fx are placed on the item root at their world position: inside a moving group they would stay static
    (the converter fails for instances with a moving group, the other cases would be silently static)"""
    errors = []
    for obj in sorted(fx_objs, key=lambda o: o.name):
        group = get_object_moving_group(obj)
        if group is not None:
            errors.append(f"<{obj.name}>: FX in moving groups are not supported (moving group <{group.name}>)")

    # instancing empties in a moving group (item level and nested) whose collection contains fx, nested instances included
    empties = {o.name: o for o in objs if is_collection_instance(o)}
    for col in get_instanced_collections(objs):
        for o in col.all_objects:
            if is_collection_instance(o):
                empties.setdefault(o.name, o)
    for name in sorted(empties):
        empty = empties[name]
        group = get_object_moving_group(empty)
        if group is None:
            continue
        fx = get_instanced_particle_fx([empty])
        if fx:
            errors.append(f"<{empty.name}>: instances a collection with FX ({', '.join(sorted(o.name for o in fx))}) "
                          f"inside moving group <{group.name}>, FX in moving groups are not supported")
    return errors
