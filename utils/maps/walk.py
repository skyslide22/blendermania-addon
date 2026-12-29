"""What a map collection places: collection instances and one-time items.

Rules (below the map collection):
- collections flagged ignore are skipped, containers are walked into (map folders)
- any other collection is a one-time item (its content follows the normal item rules, instances inside it are part
  of the item); it is placed where it is modelled unless "Place Original" is off
- collection instances directly in the map or a map folder are placed items
- other objects directly in the map or a map folder are reported (put them into a collection to make an item)
"""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field

import bpy
from mathutils import Matrix, Vector

from ...properties.PropertyIdentifiers import CollectionProp, ObjectProp
from .phase import item_of
from ..CollectionTypes import get_collection_type_def
from ..ExportNames import export_name_of
from ..Functions import fix_slash, get_game_doc_path_items, safe_name, strip_ignore_prefix
from ..FunctionsV2 import (
    get_map_collection_of, is_collection_ignored, is_collection_instance, is_container_collection,
    is_group_collection, is_map_collection,
)

MAP_INFIX = "_map_"

ITEM_CUSTOM = "CUSTOM"
ITEM_VANILLA = "VANILLA"


@dataclass
class Placement:
    """one item placed in the map"""
    name: str
    owner: bpy.types.ID                    # instance empty (Object) or one-time item (Collection): holds the settings
    collection: bpy.types.Collection       # the placed item collection
    instance: bpy.types.Object | None      # None: one-time item placed where it is modelled

    @property
    def settings(self):
        return getattr(self.owner, ObjectProp.MAP_PLACEMENT if isinstance(self.owner, bpy.types.Object)
                       else CollectionProp.MAP_PLACEMENT)


@dataclass
class MapContent:
    map_collection: bpy.types.Collection
    placements: list[Placement] = field(default_factory=list)
    one_time_items: list[bpy.types.Collection] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def map_name_of(map_col: bpy.types.Collection) -> str:
    """map collection name without the type infix and special prefixes"""
    import re
    name = re.sub(re.escape(MAP_INFIX), "", map_col.name, flags=re.IGNORECASE)
    return strip_ignore_prefix(name).strip(" _") or "Map"


def collect_map(map_col: bpy.types.Collection) -> MapContent:
    content = MapContent(map_col)
    if not is_map_collection(map_col):
        content.errors.append(f"<{map_col.name}> is not a map collection")
        return content

    def walk(col: bpy.types.Collection) -> None:
        for obj in col.objects:
            if is_collection_instance(obj):
                content.placements.append(Placement(obj.name, obj, item_of(obj.instance_collection), obj))
            elif obj.type != "EMPTY" or obj.children:
                content.warnings.append(
                    f"<{obj.name}> is not placed: put it into a collection to make it a one-time item")
        for child in col.children:
            if is_collection_ignored(child):
                continue
            if is_map_collection(child):
                content.errors.append(f"<{child.name}>: map collections can not be nested")
            elif is_container_collection(child):
                walk(child)
            elif is_group_collection(child):
                label = get_collection_type_def(child).label
                content.errors.append(f"<{child.name}>: a {label} collection must be inside an item, not directly in the map")
            else:
                content.one_time_items.append(child)
                if getattr(child, CollectionProp.MAP_PLACEMENT).place_original:
                    content.placements.append(Placement(child.name, child, child, None))

    walk(map_col)
    _ensure_unique_uids(content)
    return content


def _ensure_unique_uids(content: MapContent) -> None:
    """every placement needs its own id; duplicated empties (Shift+D) copy the id, the copy gets a new one"""
    seen: set[str] = set()
    for p in content.placements:
        settings = p.settings
        if not settings.uid or settings.uid in seen:
            settings.uid = uuid.uuid4().hex
        seen.add(settings.uid)


def is_one_time_item_of(col: bpy.types.Collection, map_col: bpy.types.Collection) -> bool:
    return get_map_collection_of(col) == map_col and not is_group_collection(col) and not is_map_collection(col)


def one_time_r_path(map_col: bpy.types.Collection, item: bpy.types.Collection) -> str:
    """path below the export folder (no extension) of a one-time item"""
    folder = fix_slash(getattr(map_col, CollectionProp.MAP_SETTINGS).one_time_folder).strip("/")
    parts = [p for p in (folder, safe_name(map_name_of(map_col)), export_name_of(item)) if p]
    return "/".join(parts)


def exported_item(col: bpy.types.Collection) -> tuple[str, Vector] | None:
    """(Item.Gbx relative to Items, origin) of the last successful export of an item collection.
    Stored on the collection by the export; items exported before that (or a .blend not saved after its export):
    found on disk, see found_exported_item"""
    rel = getattr(col, CollectionProp.ITEM_GBX_PATH, "")
    if rel:
        return rel, Vector(getattr(col, CollectionProp.ITEM_ORIGIN))
    return found_exported_item(col)


_FOUND: dict[tuple, tuple] = {}          # (collection, library) -> (time, result)
_NAME_INDEX: list = [0.0, {}]            # time, lower file name -> [rel paths] of every Item.Gbx in Items
FOUND_TTL = 30.0
NAME_INDEX_TTL = 600.0


def _items_by_name() -> dict[str, list[str]]:
    import time
    if time.time() - _NAME_INDEX[0] > NAME_INDEX_TTL:
        from .sources import SKIPPED_ITEM_FOLDERS
        index: dict[str, list[str]] = {}
        items = get_game_doc_path_items()
        if items and os.path.isdir(items):
            for dirpath, dirnames, filenames in os.walk(items):
                dirnames[:] = [d for d in dirnames if d.lower() not in SKIPPED_ITEM_FOLDERS and not d.startswith(".")]
                for name in filenames:
                    if name.lower().endswith(".item.gbx"):
                        index.setdefault(name.lower(), []).append(
                            fix_slash(os.path.relpath(os.path.join(dirpath, name), items)))
        _NAME_INDEX[:] = [time.time(), index]
    return _NAME_INDEX[1]


def clear_found_items() -> None:
    _FOUND.clear()
    _NAME_INDEX[0] = 0.0


def unscaled_variant_index(col: bpy.types.Collection) -> int | None:
    """scale item (_#SCALE_): number of its scale 1 copy (<name>_#<n>.Item.Gbx, the one item export stores for the
    collection, see ItemsExportV2._duplicate_scaled), None if it has none / is no scale item"""
    if not getattr(col, CollectionProp.SCALE_ITEM, False):
        return None
    if getattr(col, CollectionProp.SCALE_MODE, "") == "LINEAR":
        lo, hi = sorted((getattr(col, CollectionProp.SCALE_FROM, 1), getattr(col, CollectionProp.SCALE_TO, 1)))
        return hi                                    # largest index = scale 1
    values = [v.value for v in getattr(col, CollectionProp.SCALE_VALUES, [])]
    return next((i + 1 for i, v in enumerate(reversed(values)) if abs(v - 100) < 1e-6), None)


def _exported_names(col: bpy.types.Collection, rel_path: str) -> tuple[str, str] | None:
    """(path rel. to the export folder, file name) the export gives the collection (scale items: their scale 1 copy)"""
    *folders, name = rel_path.split("/")
    if getattr(col, CollectionProp.SCALE_ITEM, False):
        from ..ItemsExportV2 import _name_without_scale_sanitized
        index = unscaled_variant_index(col)
        if index is None:
            return None
        name = f"{_name_without_scale_sanitized(name)}_#{index}"
    return "/".join(folders + [name]), name


def found_exported_item(col: bpy.types.Collection) -> tuple[str, Vector] | None:
    """Item.Gbx of an item collection without a stored export: where this file's export settings put it, else the
    only Item.Gbx in Items with the collection's name (scale items: their scale 1 copy). Origin as the export
    computes it (current model)."""
    import time
    from ..Functions import get_coll_relative_path, get_export_path
    from ..FunctionsV2 import get_item_collection_objects, get_offset_from_item_origin, item_gbx_relative_path
    key = (col.name, col.library.filepath if col.library else "")
    hit = _FOUND.get(key)
    if hit is not None and time.time() - hit[0] < FOUND_TTL:
        return hit[1]
    rel = None
    names = _exported_names(col, get_coll_relative_path(col))
    if names is not None:
        try:
            expected = item_gbx_relative_path(f"{get_export_path()}{names[0]}.fbx")
            if item_file_exists(expected):
                rel = expected
        except Exception:
            pass
        if rel is None:
            same_name = _items_by_name().get(f"{names[1]}.item.gbx".lower(), [])
            if len(same_name) == 1:
                rel = same_name[0]
    result = None
    if rel is not None:
        result = (rel, Vector(get_offset_from_item_origin(get_item_collection_objects(col))))
    _FOUND[key] = (time.time(), result)
    return result


def item_file_exists(rel_path: str) -> bool:
    return os.path.isfile(fix_slash(get_game_doc_path_items() + rel_path))


def placement_matrix(p: Placement, origin: Vector) -> Matrix:
    """Blender world matrix of the placed item origin.
    Instances show the collection content moved by -instance_offset, the item origin sits at (origin - offset) there.
    One-time items placed as modelled: the export only moves the origin to 0,0,0 (no rotation)."""
    if p.instance is None:
        return Matrix.Translation(origin)
    offset = Vector(p.collection.instance_offset)
    return p.instance.matrix_world @ Matrix.Translation(origin - offset)
