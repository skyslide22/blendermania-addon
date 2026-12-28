"""Animation phase offset of map placements in the moving parts preview.

All placements of an item show the same collection, so they would all move in sync. While the preview is on, a
placement of an animated item with a Phase Offset shows a copy of the item instead: "Map Phase Previews" (flagged
ignore, excluded) holds one copy per (item, phase); objects are copies sharing the mesh data, every copied collection
carries PHASE_PROP (fraction of the cycle) and the preview shifts its animation time by it (utils/Animations.py).
Switching the preview off restores the placements and removes the copies. The map export resolves a copy to its item
(item_of) in any case.
"""
from __future__ import annotations

import time

import bpy

from ...properties.PropertyIdentifiers import CollectionProp, ObjectProp
from .. import UiCache

PHASE_ROOT_NAME = "Map Phase Previews"
ROLE_PHASE_ROOT = "PHASE_ROOT"
PHASE_PROP = "tm_phase"                 # fraction 0..1 on every collection of a copy
ORIGINAL_PROP = "tm_phase_of"           # copy root -> item collection (ID property)
PHASES = {"None": 0.0, "One8th": 1 / 8, "Two8th": 2 / 8, "Three8th": 3 / 8, "Four8th": 4 / 8,
          "Five8th": 5 / 8, "Six8th": 6 / 8, "Seven8th": 7 / 8}
SYNC_INTERVAL = 0.5
_last_sync = [0.0]


def item_of(col: bpy.types.Collection | None) -> bpy.types.Collection | None:
    """the item collection a placement shows (a phase copy -> its item)"""
    if col is not None:
        original = col.get(ORIGINAL_PROP)
        if isinstance(original, bpy.types.Collection):
            return original
    return col


def _is_animated(col: bpy.types.Collection) -> bool:
    return any(getattr(c, CollectionProp.MOVING_GROUP, False) for c in (col, *col.children_recursive))


def _root(scene: bpy.types.Scene, create: bool) -> bpy.types.Collection | None:
    root = next((c for c in bpy.data.collections if c.get(ROLE_PHASE_ROOT)), None)
    if root is None and create:
        root = bpy.data.collections.new(PHASE_ROOT_NAME)
        root[ROLE_PHASE_ROOT] = True
        scene.collection.children.link(root)
        setattr(root, CollectionProp.IGNORE, True)
        for vl in scene.view_layers:
            lc = _layer_collection(vl.layer_collection, root)
            if lc is not None:
                lc.exclude = True
    return root


def _layer_collection(lc, col):
    if lc.collection == col:
        return lc
    for child in lc.children:
        found = _layer_collection(child, col)
        if found is not None:
            return found
    return None


def _copy_name(name: str, suffix: str) -> str:
    """own names: copies of a linked item would otherwise carry the linked names (not unique across libraries)"""
    return f"{name[:60 - len(suffix)]} {suffix}"


def _copy_tree(col, phase, objects: dict, collections: dict, suffix: str) -> bpy.types.Collection:
    new = col.copy()                    # keeps the collection settings (moving group animation, ...)
    if new.library is not None:
        new = new.make_local()
    new.name = _copy_name(col.name, suffix)
    collections[col] = new
    new[PHASE_PROP] = phase
    for child in list(new.children):
        new.children.unlink(child)
        new.children.link(_copy_tree(child, phase, objects, collections, suffix))
    for obj in list(new.objects):
        new.objects.unlink(obj)
        copy = objects.get(obj)
        if copy is None:
            copy = objects[obj] = obj.copy()
            if copy.library is not None:
                copy = objects[obj] = copy.make_local()
            copy.name = _copy_name(obj.name, suffix)
            if "tm_rest" in copy:
                del copy["tm_rest"]
        new.objects.link(copy)
    return new


def _remap(objects: dict, collections: dict) -> None:
    """pointers inside the copy go to the copied objects / collections"""
    for copy in objects.values():
        if copy.parent in objects:
            mpi = copy.matrix_parent_inverse.copy()
            copy.parent = objects[copy.parent]
            copy.matrix_parent_inverse = mpi
    # made while the preview runs: the originals are posed, start the copies from their rest transforms
    def depth(obj):
        return 0 if obj.parent is None else 1 + depth(obj.parent)
    from mathutils import Matrix
    from ..Animations import set_world
    for original in sorted(objects, key=depth):
        rest = original.get("tm_rest")
        if rest:
            set_world(objects[original], Matrix([rest[i * 4:i * 4 + 4] for i in range(4)]))
    for new in collections.values():
        anchor = getattr(new, CollectionProp.MOVING_ANCHOR, None)
        if anchor in objects:
            setattr(new, CollectionProp.MOVING_ANCHOR, objects[anchor])
        parent = getattr(new, CollectionProp.RELATIVE_MOVING_GROUP, None)
        if parent in collections:
            setattr(new, CollectionProp.RELATIVE_MOVING_GROUP, collections[parent])


def _copy_key(item: bpy.types.Collection, phase: float) -> tuple[int, int]:
    return item.as_pointer(), round(phase * 8)


def _existing_copies(root: bpy.types.Collection | None) -> dict:
    """(item, phase) key -> copy collection under root"""
    found = {}
    for c in root.children if root is not None else ():
        original = c.get(ORIGINAL_PROP)
        if isinstance(original, bpy.types.Collection):
            found[_copy_key(original, c.get(PHASE_PROP, -1.0))] = c
    return found


def phase_copy(scene, item: bpy.types.Collection, phase_name: str, root=None, existing: dict | None = None) -> bpy.types.Collection:
    """root / existing: passed by sync_phase_copies so many placements do not rescan bpy.data.collections each"""
    root = root or _root(scene, True)
    phase = PHASES[phase_name]
    if existing is None:
        existing = _existing_copies(root)
    found = existing.get(_copy_key(item, phase))
    if found is not None:
        return found
    objects, collections = {}, {}
    copy = _copy_tree(item, phase, objects, collections, f"~phase{round(phase * 8)}")
    _remap(objects, collections)
    copy.name = f"{item.name} ({phase_name})"
    copy[ORIGINAL_PROP] = item
    root.children.link(copy)
    existing[_copy_key(item, phase)] = copy
    return copy


_maps = UiCache.Kept(float("inf"))      # only collection changes matter


def _placements(scene):
    from ..FunctionsV2 import is_map_collection
    for col in _maps.get(None, lambda: [c for c in bpy.data.collections if c.library is None and is_map_collection(c)]):
        for obj in col.all_objects:
            if obj.instance_type == "COLLECTION" and obj.instance_collection is not None:
                yield obj


def sync_phase_copies(scene, force: bool = False) -> None:
    """placements of animated items with a phase offset show their phase copy (preview on)"""
    now = time.monotonic()
    if not force and now - _last_sync[0] < SYNC_INTERVAL:
        return
    _last_sync[0] = now
    used = set()
    root = _root(scene, False)
    existing = _existing_copies(root)
    animated = {}                       # item pointer -> bool, once per sync (children_recursive is slow)
    changed = False
    for obj in _placements(scene):
        item = item_of(obj.instance_collection)
        phase = getattr(getattr(obj, ObjectProp.MAP_PLACEMENT), "anim_phase_offset", "None")
        want = item
        if PHASES.get(phase, 0.0) > 0:
            key = item.as_pointer()
            if key not in animated:
                animated[key] = _is_animated(item)
            if animated[key]:
                if root is None:
                    root = _root(scene, True)
                want = phase_copy(scene, item, phase, root, existing)
                used.add(want.as_pointer())
        if obj.instance_collection != want:
            obj.instance_collection = want
            changed = True
    if root is not None:
        for c in list(root.children):
            if c.as_pointer() not in used:
                _remove_copy(c)
                changed = True
    if changed:
        from ..Animations import invalidate_scope_cache
        invalidate_scope_cache()


def _remove_copy(copy: bpy.types.Collection) -> None:
    cols = [copy, *copy.children_recursive]
    for obj in {o for c in cols for o in c.objects}:
        bpy.data.objects.remove(obj, do_unlink=True)
    for c in reversed(cols):
        bpy.data.collections.remove(c)


def clear_phase_copies(scene=None) -> None:
    """placements back to their items, copies removed (preview off, before an export)"""
    scene = scene or bpy.context.scene
    root = _root(scene, False)
    if root is None:
        return
    for obj in _placements(scene):
        item = item_of(obj.instance_collection)
        if obj.instance_collection != item:
            obj.instance_collection = item
    for c in list(root.children):
        _remove_copy(c)
    bpy.data.collections.remove(root)
