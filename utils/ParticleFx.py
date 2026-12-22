"""Validation of particle fx empties (see FX package, ItemConfig.ParticleFx)."""
from __future__ import annotations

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


def get_item_emitter_count(objs) -> int:
    """particle emitters of an item: its own fx empties plus those of instanced collections (once per collection, the
    instances share one fx)"""
    from ..FX import api as fx_api

    fx_objs = [o for o in objs if is_particle_fx_node(o)] + get_instanced_particle_fx(objs)
    return sum(fx_api.fx_emitter_count(o) for o in dict.fromkeys(fx_objs))


def get_item_emitter_warning(objs) -> str:
    """'' or why the item has too many particle emitters (the game crashes when a map with it loads)"""
    from ..FX.api import ITEM_EMITTER_LIMIT

    count = get_item_emitter_count(objs)
    if count <= ITEM_EMITTER_LIMIT:
        return ""
    return (f"{count} particle emitters: more than about {ITEM_EMITTER_LIMIT} in one item crash the game when the map "
            "loads")


def get_map_emitter_warning(items: dict[str, int]) -> str:
    """'' or why the different items of a map ({item name: emitters}) have too many particle emitters together.
    Every item counts once, however often it is placed."""
    from ..FX.api import MAP_EMITTER_BUDGET, MAP_EMITTER_LIMIT

    total = sum(items.values())
    if total <= MAP_EMITTER_BUDGET:
        return ""
    top = sorted((i for i in items.items() if i[1]), key=lambda i: (-i[1], i[0]))
    names = ", ".join(f"{name} ({count})" for name, count in top[:3])
    if total >= MAP_EMITTER_LIMIT:
        what = f"over the game's limit of {MAP_EMITTER_LIMIT} per map: effects look broken and the game crashes"
    else:
        what = (f"close to the game's limit of {MAP_EMITTER_LIMIT} per map, which includes the game's own effects "
                f"(keep it below {MAP_EMITTER_BUDGET})")
    return f"{total} particle emitters in {len(top)} different FX items, {what}. Most: {names}"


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
