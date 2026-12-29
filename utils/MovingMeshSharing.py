"""
Which moving groups of an item use the same mesh, for the Share Moving Meshes panel (the sharing itself is done by the
converter, MovingMeshSharing.cs): a mesh is stored relative to the anchor of its group, so turning groups with different
anchors to the same mesh each store a copy.
"""
from __future__ import annotations

from typing import NamedTuple

import bpy
from mathutils import Matrix

from . import Animations, Evaluated
from .FunctionsV2 import (get_instanced_collections, get_instanced_moving_groups, get_item_collection_objects,
                          get_item_moving_groups, is_collection_ignored, is_collection_instance, is_group_collection,
                          is_helper_collection, is_moving_group_collection)
from ..properties.PropertyIdentifiers import CollectionProp, ObjectProp

TOLERANCE = 0.002


class MeshSharing(NamedTuple):
    is_possible: bool        # two or more moving groups have the same mesh(es)
    copied_groups: int       # groups whose anchors keep them from sharing (without the option)


def get_mesh_sharing(item: bpy.types.Collection) -> MeshSharing:
    instanced = get_instanced_collections(get_item_collection_objects(item))
    groups = {g.as_pointer(): g for g in get_item_moving_groups(item) + get_instanced_moving_groups(instanced)}

    same_meshes: dict[tuple, list[tuple[bpy.types.Collection, list]]] = {}
    for group in groups.values():
        meshes = sorted(_visible_meshes(_group_objects(group), Matrix.Identity(4), ()), key=lambda m: m[:2])
        if meshes:
            same_meshes.setdefault(tuple(m[0] for m in meshes), []).append((group, [m[2] for m in meshes]))

    shared = [users for users in same_meshes.values() if len(users) > 1]
    return MeshSharing(bool(shared), sum(len(users) for users in shared if _are_copied(users)))


def _are_copied(users: list) -> bool:
    """turning groups need the exact anchor, sliding ones only its axes, the others can take any (like the converter)"""
    turning, moving = [], []
    for group, matrices in users:
        turns, slides = _has_range(group, CollectionProp.KINEMATIC_HAS_ROTATION, CollectionProp.KINEMATIC_ROT_MIN, CollectionProp.KINEMATIC_ROT_MAX), \
            _has_range(group, CollectionProp.KINEMATIC_HAS_TRANSLATION, CollectionProp.KINEMATIC_TRANS_MIN, CollectionProp.KINEMATIC_TRANS_MAX)
        if not turns and not slides:
            continue
        to_anchor = _anchor(group, matrices[0]).inverted_safe()
        local = [to_anchor @ m for m in matrices]
        if turns:
            turning.append(local)
        moving.append([m.to_3x3() for m in local])
    return any(not _is_same(turning[0], other) for other in turning[1:]) \
        or any(not _is_same(moving[0], other) for other in moving[1:])


def _has_range(group, enabled: str, minimum: str, maximum: str) -> bool:
    return getattr(group, enabled, True) and (getattr(group, minimum) != 0 or getattr(group, maximum) != 0)


def _is_same(a: list, b: list) -> bool:
    return all(abs(x - y) <= TOLERANCE for m, n in zip(a, b) for r, s in zip(m, n) for x, y in zip(r, s))


def _anchor(group: bpy.types.Collection, first_mesh: Matrix) -> Matrix:
    """the anchor object without its scale, else the place of the mesh without its rotation"""
    anchor = getattr(group, CollectionProp.MOVING_ANCHOR, None)
    if anchor is None:
        return Matrix.Translation(first_mesh.translation)
    location, rotation, _ = _rest(anchor).decompose()
    return Matrix.LocRotScale(location, rotation, None)


def _rest(obj: bpy.types.Object) -> Matrix:
    """world matrix, without the movement of a running preview"""
    return Animations.rest_matrix(obj) if Animations.has_rest(obj) else Evaluated.world_matrix(obj)


def _group_objects(col: bpy.types.Collection):
    yield from col.objects
    for child in col.children:   # a moving group inside is a group of its own
        if is_group_collection(child) and not is_moving_group_collection(child) \
                and not is_helper_collection(child) and not is_collection_ignored(child):
            yield from _group_objects(child)


def _visible_meshes(objs, parent: Matrix, path: tuple):
    """(mesh key, object name, world matrix), also of collection instances. path: instances around it (against cycles)"""
    for obj in objs:
        if any(getattr(obj, flag, False) for flag in (ObjectProp.IGNORE, ObjectProp.ICON_ONLY, ObjectProp.INVISIBLE)):
            continue
        if obj.type == "MESH":
            yield _mesh_key(obj), obj.name, parent @ _rest(obj)
        elif is_collection_instance(obj) and (source := obj.instance_collection) is not None and source not in path:
            yield from _visible_meshes(source.all_objects, parent @ _rest(obj) @ Matrix.Translation(-source.instance_offset),
                                       (*path, source))


def _mesh_key(obj: bpy.types.Object) -> int:
    """the fbx exporter writes linked mesh data once, but its own copy for an object with modifiers or object materials"""
    own = any(m.show_viewport for m in obj.modifiers) or any(slot.link == "OBJECT" for slot in obj.material_slots)
    return obj.as_pointer() if own else obj.data.as_pointer()
