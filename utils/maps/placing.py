"""Placing items in a map collection: resolve a Place Item source to a collection, create collection instances."""
from __future__ import annotations

import os
import uuid

import bpy
from mathutils import Matrix

from ...properties.PropertyIdentifiers import ObjectProp
from ..FunctionsV2 import get_map_collection_of, is_collection_instance, is_container_collection
from ..ObjectLookups import collections_of, object_lookups
from .proxies import ensure_proxy
from .sources import KIND_BLEND, KIND_ITEM_FILE, KIND_ONE_TIME, KIND_THIS_FILE, ItemSource, ensure_item_info


def linked_collection(blend_path: str, name: str) -> bpy.types.Collection | None:
    """collection `name` of another .blend, linked once (library link)"""
    target = os.path.normcase(os.path.realpath(blend_path))
    for col in bpy.data.collections:
        lib = col.library
        if lib is not None and col.name == name \
                and os.path.normcase(os.path.realpath(bpy.path.abspath(lib.filepath))) == target:
            return col
    try:
        with bpy.data.libraries.load(blend_path, link=True, relative=True) as (src, dst):
            if name not in src.collections:
                return None
            dst.collections = [name]
    except OSError:
        return None
    return dst.collections[0] if dst.collections else None


def resolve_source(source: ItemSource, scene: bpy.types.Scene) -> tuple[bpy.types.Collection | None, list[str]]:
    """collection to instance for a source (proxies are created, other blend items linked)"""
    if source.kind in (KIND_THIS_FILE, KIND_ONE_TIME):
        col = bpy.data.collections.get(source.collection_name)
        return col, ([] if col else [f"Collection {source.collection_name} not found"])
    if source.kind == KIND_BLEND:
        col = linked_collection(source.blend_path, source.collection_name)
        return col, ([] if col else [f"{source.collection_name} not found in {source.blend_path}"])
    if source.kind == KIND_ITEM_FILE:
        info, errors = ensure_item_info([source.gbx_path])
        col = ensure_proxy(scene, KIND_ITEM_FILE, source.gbx_path, info.get(source.gbx_path.lower()))
        return col, errors
    return None, [f"Unknown item source {source.kind}"]


def target_collection(context, map_col: bpy.types.Collection) -> bpy.types.Collection:
    """the active collection when it is the map or a map folder, else the map collection"""
    active = context.view_layer.active_layer_collection.collection if context.view_layer.active_layer_collection else None
    if active is not None and get_map_collection_of(active) == map_col \
            and (active == map_col or is_container_collection(active)):
        return active
    return map_col


def new_placement(collection: bpy.types.Collection, target: bpy.types.Collection, matrix: Matrix,
                  name: str | None = None) -> bpy.types.Object:
    empty = bpy.data.objects.new(name or collection.name, None)
    empty.instance_type = "COLLECTION"
    empty.instance_collection = collection
    empty.empty_display_size = 0.5
    empty.matrix_world = matrix
    target.objects.link(empty)
    getattr(empty, ObjectProp.MAP_PLACEMENT).uid = uuid.uuid4().hex
    return empty


def copy_placement(obj: bpy.types.Object) -> bpy.types.Object:
    """copy of a placement (same collections, settings) with a new uid"""
    copy = obj.copy()
    for col in obj.users_collection:
        col.objects.link(copy)
    getattr(copy, ObjectProp.MAP_PLACEMENT).uid = uuid.uuid4().hex
    return copy


@object_lookups()
def selected_placements(context, map_col: bpy.types.Collection) -> list[bpy.types.Object]:
    return [o for o in context.selected_objects
            if is_collection_instance(o) and (cols := collections_of(o))
            and get_map_collection_of(cols[0]) == map_col]


def refresh_proxies(scene: bpy.types.Scene, map_col: bpy.types.Collection) -> list[str]:
    """rebuild the proxies used by the map with the current item info (item files changed on disk)"""
    from .walk import collect_map
    from .proxies import PROXY_VANILLA, is_proxy, proxy_kind, proxy_source
    from ...properties.PropertyIdentifiers import CollectionProp
    proxies = {p.collection for p in collect_map(map_col).placements if is_proxy(p.collection)}
    info, errors = ensure_item_info([proxy_source(c) for c in proxies if proxy_kind(c) != PROXY_VANILLA])
    for col in proxies:
        path = getattr(col, CollectionProp.ITEM_GBX_PATH)
        ensure_proxy(scene, getattr(col, CollectionProp.MAP_PROXY), path, info.get(proxy_source(col).lower()))
    return errors



# ---------------------------------------------------------------- placing with the mouse (Item list)

def item_origin_offset(collection: bpy.types.Collection):
    """item origin in the collection's space minus its instance offset (a placement matrix puts it back)"""
    from mathutils import Vector
    from ...properties.PropertyIdentifiers import CollectionProp
    return Vector(getattr(collection, CollectionProp.ITEM_ORIGIN, (0.0, 0.0, 0.0))) - Vector(collection.instance_offset)


def _is_part_of(obj, matrix, placement) -> bool:
    """ray cast hit on the instanced geometry of `placement` itself (other placements of the same item count)"""
    if placement is None:
        return False
    if obj == placement:
        return True
    col = placement.instance_collection
    if col is None or obj.name not in col.all_objects or col.all_objects[obj.name] != obj:
        return False
    expected = placement.matrix_world @ Matrix.Translation(-col.instance_offset) @ obj.matrix_world
    return (expected.translation - matrix.translation).length < 1e-3 \
        and all(abs(a - b) < 1e-4 for ra, rb in zip(expected, matrix) for a, b in zip(ra, rb))


def ray_hit(context, region, rv3d, coord, ignore=None):
    """first surface under a region pixel (items, blocks, stadium mock-up), else the ground plane (z 0); None: none"""
    from bpy_extras import view3d_utils
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord).normalized()
    depsgraph = context.evaluated_depsgraph_get()
    start = origin
    for _ in range(16):
        hit, loc, _normal, _index, obj, matrix = context.scene.ray_cast(depsgraph, start, direction)
        if not hit:
            break
        if not _is_part_of(obj, matrix, ignore) and not obj.get("tm_map_ground"):
            return loc                   # the stadium ground quad lies a bit lower: the ground plane below is exact
        start = loc + direction * 1e-3
    if abs(direction.z) > 1e-6:
        t = -origin.z / direction.z
        if t > 0:
            return origin + direction * t
    return None


def drop_matrix(collection: bpy.types.Collection, location, yaw: float, grid: float = 0.0) -> Matrix:
    """placement matrix that puts the item origin at location (x / y snapped to grid), turned by yaw around z"""
    from mathutils import Vector
    loc = Vector(location)
    if grid > 0:
        loc.x = round(loc.x / grid) * grid
        loc.y = round(loc.y / grid) * grid
    return Matrix.Translation(loc) @ Matrix.Rotation(yaw, 4, "Z") @ Matrix.Translation(-item_origin_offset(collection))
