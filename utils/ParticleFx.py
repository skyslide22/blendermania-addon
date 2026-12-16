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


def _get_moving_fx_issues(objs, fx_objs) -> list[str]:
    """fx are placed on the item root at their world position: inside a moving group they would stay static
    (the converter fails for instances with a moving group, the other cases would be silently static)"""
    errors = []
    for obj in sorted(fx_objs, key=lambda o: o.name):
        group = get_object_moving_group(obj)
        if group is not None:
            errors.append(f"<{obj.name}>: particle fx in moving groups are not supported (moving group <{group.name}>)")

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
            errors.append(f"<{empty.name}>: instances a collection with particle fx ({', '.join(sorted(o.name for o in fx))}) "
                          f"inside moving group <{group.name}>, particle fx in moving groups are not supported")
    return errors
