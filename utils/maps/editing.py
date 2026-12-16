"""Editing the item of a placement inside the map: the item becomes a one-time item of the map.

- Open Source Blend: the .blend the item comes from (library of a linked item, the blend index entry that exports
  the item's Item.Gbx), opened in a second Blender (the map file stays open)
- Edit Here / Edit All: copy of the item (objects and meshes copied, linked data made local) as a child collection
  of the map collection = a one-time item (walk.py) placed by instances (Place Original off). The placement (or every
  placement of the item) instances the copy; the map export exports it into the map folder and embeds it.
  Item.Gbx proxies are copied from their real mesh (imported first when needed); game items have no mesh to copy.

The copy remembers the model it was made from (EDITED_FROM): while a placement is not moved, the export keeps its
exact imported position (src_*), see export._src_matches.
"""
from __future__ import annotations

import os
import time

import bpy

from ...properties.PropertyIdentifiers import CollectionProp, ObjectProp
from ..Functions import strip_ignore_prefix
from .phase import item_of
from .proxies import PROXY_ITEM_FILE, PROXY_VANILLA, is_proxy, proxy_kind, real_mesh_collection, set_real_mesh
from .walk import exported_item, is_one_time_item_of

EDITED_FROM = "tm_map_edited_from"     # copy root: model id ("Folder\\Item.Item.Gbx") of the item it was made from
EDITED_BLEND = "tm_map_edited_blend"   # copy root: .blend of that item ("" = none known)
EDIT_SUFFIX = "Edit"
NAME_MAX = 63


# ---------------------------------------------------------------- source blend

_BLEND_BY_GBX: list = [0.0, {}]       # time, lower Item.Gbx path -> blend path (blend index)
BLEND_INDEX_TTL = 10.0


def _blend_by_gbx() -> dict[str, str]:
    if time.time() - _BLEND_BY_GBX[0] > BLEND_INDEX_TTL:
        from .sources import blend_sources
        index = {}
        for source in blend_sources():
            if source.gbx_path:
                index.setdefault(source.gbx_path.lower(), source.blend_path)
        _BLEND_BY_GBX[:] = [time.time(), index]
    return _BLEND_BY_GBX[1]


def source_blend(item: bpy.types.Collection | None) -> tuple[str, str]:
    """(.blend path, "") or ("", why there is none) for the item a placement shows"""
    item = item_of(item)
    if item is None:
        return "", "No item"
    if item.library is not None:
        path = os.path.normpath(bpy.path.abspath(item.library.filepath))
        return (path, "") if os.path.isfile(path) else ("", f"Library file not found: {path}")
    remembered = item.get(EDITED_BLEND, "")
    if remembered:
        return (remembered, "") if os.path.isfile(remembered) else ("", f"Source file not found: {remembered}")
    kind = proxy_kind(item)
    if kind == PROXY_VANILLA:
        return "", "Game item: there is no .blend for it"
    gbx = getattr(item, CollectionProp.ITEM_GBX_PATH, "")
    if is_proxy(item) or item.get(EDITED_FROM):
        if not gbx and item.get(EDITED_FROM):
            gbx = item[EDITED_FROM].replace("\\", "/")
        blend = _blend_by_gbx().get(gbx.lower(), "") if gbx else ""
        if blend:
            return blend, ""
        return "", "Item file only: no saved .blend exports it"
    return "", "The item is in this file (no other source)"


def open_blend(path: str) -> None:
    """a second Blender with the file (the current one keeps the map)"""
    import subprocess
    subprocess.Popen([bpy.app.binary_path, path])


# ---------------------------------------------------------------- what can be edited

def edit_source(item: bpy.types.Collection | None) -> tuple[bpy.types.Collection | None, str]:
    """(collection whose content is copied, "") or (None, why the item can not be edited here).
    The collection may be None with no reason for an Item.Gbx proxy whose real mesh is not imported yet."""
    item = item_of(item)
    if item is None:
        return None, "No item"
    kind = proxy_kind(item)
    if kind == PROXY_VANILLA:
        return None, "Game item: there is no mesh to edit"
    if kind == PROXY_ITEM_FILE:
        return real_mesh_collection(item), ""
    if is_proxy(item):
        return None, "This placeholder has no mesh to edit"
    return item, ""


def placements_of(map_col: bpy.types.Collection, item: bpy.types.Collection) -> list[bpy.types.Object]:
    """instances in the map that place item"""
    from ..FunctionsV2 import is_collection_ignored, is_collection_instance, is_container_collection
    item = item_of(item)
    found = []

    def walk(col):           # as walk.collect_map, without its side effects (ids): the panel calls this when drawing
        for obj in col.objects:
            if is_collection_instance(obj) and item_of(obj.instance_collection) == item:
                found.append(obj)
        for child in col.children:
            if not is_collection_ignored(child) and is_container_collection(child):
                walk(child)

    if item is not None:
        walk(map_col)
    return found


# ---------------------------------------------------------------- copying

def _unique(name: str, taken: set[str]) -> str:
    """Blender's convention: name, name.001, ... (checked against linked names too: they are not unique)"""
    name = name[:NAME_MAX]
    if name not in taken:
        taken.add(name)
        return name
    i = 1
    while True:
        candidate = f"{name[:NAME_MAX - 4]}.{i:03d}"
        if candidate not in taken:
            taken.add(candidate)
            return candidate
        i += 1


def _item_name(item: bpy.types.Collection, taken: set[str]) -> str:
    """'<item> Edit', '<item> Edit 2', ... (the one-time item file is named after it)"""
    base = strip_ignore_prefix(item.name).strip() or "Item"
    base = base[:NAME_MAX - len(EDIT_SUFFIX) - 4]
    name, i = f"{base} {EDIT_SUFFIX}", 2
    while name in taken:
        name, i = f"{base} {EDIT_SUFFIX} {i}", i + 1
    taken.add(name)
    return name


def _copy_tree(col, objects: dict, collections: dict, col_names: set, obj_names: set) -> bpy.types.Collection:
    new = col.copy()                    # keeps the collection settings (item / moving group settings, offset)
    if new.library is not None:
        new = new.make_local()
    new.name = _unique(col.name, col_names)
    collections[col] = new
    for child in list(new.children):
        new.children.unlink(child)
        new.children.link(_copy_tree(child, objects, collections, col_names, obj_names))
    for obj in list(new.objects):
        new.objects.unlink(obj)
        copy = objects.get(obj)
        if copy is None:
            copy = obj.copy()
            if copy.library is not None:
                copy = copy.make_local()
            if obj.data is not None and isinstance(obj.data, (bpy.types.Mesh, bpy.types.Curve)):
                data = obj.data.copy()
                if data.library is not None:
                    data = data.make_local()
                copy.data = data
            copy.name = _unique(obj.name, obj_names)
            copy.hide_viewport = False          # real meshes are hidden while the placeholder shows
            if "tm_rest" in copy:
                del copy["tm_rest"]
            objects[obj] = copy
        new.objects.link(copy)
    return new


def _model_id(item: bpy.types.Collection) -> str:
    if item.get(EDITED_FROM) and not getattr(item, CollectionProp.ITEM_GBX_PATH, ""):
        return item[EDITED_FROM]
    found = exported_item(item)
    return found[0].replace("/", "\\") if found else ""


def make_local_copy(map_col: bpy.types.Collection, item: bpy.types.Collection) -> tuple[bpy.types.Collection | None, list[str]]:
    """copy of the item as a one-time item of the map (not placed yet)"""
    from .phase import _remap
    item = item_of(item)
    source, reason = edit_source(item)
    warnings: list[str] = []
    if reason:
        return None, [reason]
    if source is None:                 # Item.Gbx proxy without its real mesh: import it (kept, like Real Mesh)
        shown = getattr(item, CollectionProp.MAP_PROXY_REAL, False)
        warnings += set_real_mesh(item, True)
        if not shown:
            set_real_mesh(item, False)
        source = real_mesh_collection(item)
        if source is None:
            return None, warnings or [f"{item.name}: the item file could not be imported"]

    objects, collections = {}, {}
    col_names = {c.name for c in bpy.data.collections}
    obj_names = {o.name for o in bpy.data.objects}
    copy = _copy_tree(source, objects, collections, col_names, obj_names)
    _remap(objects, collections)

    if getattr(copy, CollectionProp.IGNORE, False):
        setattr(copy, CollectionProp.IGNORE, False)  # real mesh collections are flagged ignore (renames)
    col_names.discard(copy.name)
    copy.name = _item_name(item, col_names)
    for c in collections.values():
        for prop in (CollectionProp.MAP_ROLE, CollectionProp.MAP_PROXY):
            if getattr(c, prop, ""):
                setattr(c, prop, "")
    setattr(copy, CollectionProp.ITEM_GBX_PATH, "")  # exported by the map export, into the map folder
    setattr(copy, CollectionProp.ITEM_ORIGIN, (0.0, 0.0, 0.0))
    copy.instance_offset = item.instance_offset      # real meshes: the proxy's (placements are relative to it)
    getattr(copy, CollectionProp.MAP_PLACEMENT).place_original = False
    for prop in ("tm_phase", "tm_phase_of"):
        if prop in copy:
            del copy[prop]
    copy[EDITED_FROM] = _model_id(item)
    copy[EDITED_BLEND] = source_blend(item)[0]
    map_col.children.link(copy)
    return copy, warnings


def edit_item(map_col: bpy.types.Collection, placements: list[bpy.types.Object]) -> tuple[bpy.types.Collection | None, list[str]]:
    """one local copy of the placements' item, instanced by all of them"""
    if not placements:
        return None, ["No placement"]
    item = item_of(placements[0].instance_collection)
    copy, warnings = make_local_copy(map_col, item)
    if copy is None:
        return None, warnings
    for obj in placements:
        obj.instance_collection = copy
    return copy, warnings


def edit_all_reason(map_col: bpy.types.Collection, item: bpy.types.Collection | None) -> str:
    """why Edit All does not apply ("" = it does)"""
    item = item_of(item)
    if item is not None and is_one_time_item_of(item, map_col):
        return "Already a one-time item of this map: edit its collection directly"
    return edit_source(item)[1]
