"""Map export: mirror a map collection into its .Map.Gbx.

1. collect placements (walk.py)
2. export the one-time items of the map (normal item export, synchronous, into <export folder>/<folder>/<map>/)
3. resolve every placement to an exported Item.Gbx + origin, convert transforms
4. blendermania-dotnet sync-map: replaces the items this map collection exported before (manifest: sidecar file, its id in
   the map, one per export_source), keeps the rest: items placed in the game and items other .blends exported
"""
from __future__ import annotations

import datetime
import glob
import hashlib
import json
import math
import os
import re
import shutil
import uuid
from dataclasses import dataclass, field

import bpy

from ...properties.MapProperties import MAP_ITEMS_REMOVE_ALL, MAP_WRITE_NEW_FILE
from ...properties.PropertyIdentifiers import CollectionProp, ObjectProp
from ..Dotnet import run_sync_map
from ..Functions import (
    debug, fix_slash, get_abs_path, get_game_doc_path, get_game_doc_path_items, get_global_props, is_game_trackmania2020,
)
from ..FunctionsV2 import (
    MAP_EXPORT_COLLECTIONS, R_PATH_OVERRIDES, is_map_collection, item_gbx_relative_path, store_exported_item_info,
)
from .params import params_to_payload, skin_outside_game_folder, waypoint_tag
from .mediatracker import clips_payload
from .proxies import PROXY_VANILLA, is_proxy, proxy_kind
from .transforms import pivot_origin, same_placement
from .transforms import matrix_to_placement
from .walk import (
    ITEM_CUSTOM, MapContent, Placement, collect_map, exported_item, is_one_time_item_of, item_file_exists,
    map_name_of, one_time_r_path, placement_matrix,
)

AUTHOR_CUSTOM = "Blendermania"
AUTHOR_VANILLA = "Nadeo"
BACKUP_DIR = ".blendermania_backups"
BACKUPS_KEPT = 5
SCALE_EPSILON = 1e-4
EMBEDITEMS_URL = "https://github.com/AchimBunke/EmbedItems"


@dataclass
class MapExportResult:
    success: bool = False
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    report: dict = field(default_factory=dict)
    output_path: str = ""
    needs_embeditems: dict[str, list[str]] = field(default_factory=dict)   # item (Items-relative) -> reasons

    @property
    def replaced(self) -> int:
        """own items of the previous export (and game items taken over) that are not placed the same anymore"""
        r = self.report
        return r.get("Removed", 0) + r.get("Adopted", 0) - r.get("Unchanged", 0)

    def summary(self) -> str:
        r = self.report
        if not r:
            return ""
        new = r.get("Added", 0) - r.get("Unchanged", 0)
        parts = [f"+{new} new", f"{r.get('Unchanged', 0)} unchanged", f"-{self.replaced} removed"]
        if r.get("ClipsUpdated"):
            parts.append(f"{r['ClipsUpdated']} clips")
        if r.get("Adopted"):
            parts.append(f"{r['Adopted']} game items taken over")
        if r.get("RemovedOthers"):
            parts.append(f"-{r['RemovedOthers']} other items removed")
        if r.get("KeptOtherBlends"):
            parts.append(f"{r['KeptOtherBlends']} of other .blends kept")
        if r.get("ChangedInGame"):
            parts.append(f"{r['ChangedInGame']} changed in game (kept)")
        if r.get("SkippedDuplicates"):
            parts.append(f"{r['SkippedDuplicates']} duplicates skipped")
        parts.append(f"{r.get('ItemsInMap', 0)} items in map")
        return " · ".join(parts)


def map_output_path(map_col: bpy.types.Collection) -> tuple[str, str | None]:
    """(file written, new map name or None)"""
    settings = getattr(map_col, CollectionProp.MAP_SETTINGS)
    path = fix_slash(get_abs_path(bpy.path.abspath(settings.map_file)))
    if settings.write_mode != MAP_WRITE_NEW_FILE:
        return path, None
    folder, file = os.path.split(path)
    stem = re.sub(r"\.map\.gbx$", "", file, flags=re.IGNORECASE)
    suffix = settings.suffix.strip() or "_blender"
    return fix_slash(os.path.join(folder, f"{stem}{suffix}.Map.Gbx")), f"{stem}{suffix}"


def separate_copied_map(map_col: bpy.types.Collection) -> None:
    """a duplicated map collection has the ids of the original: exported into the same map, both would replace each
    other's items. The first one (by name) keeps them"""
    output = map_output_path(map_col)[0]
    settings = getattr(map_col, CollectionProp.MAP_SETTINGS)
    for other in bpy.data.collections:
        if other.name >= map_col.name or other.library is not None or not is_map_collection(other) \
                or map_output_path(other)[0] != output:
            continue
        if getattr(other, CollectionProp.MAP_SETTINGS).source_id == settings.source_id:
            settings.source_id = settings.taken_uids = ""
        uids = {p.settings.uid for p in collect_map(other).placements}
        for p in collect_map(map_col).placements:
            if p.settings.uid in uids:
                p.settings.uid = uuid.uuid4().hex


def export_source(map_col: bpy.types.Collection) -> dict:
    """who exports (dotnet MapExportSource): the id of the map collection, "" before its first export"""
    settings = getattr(map_col, CollectionProp.MAP_SETTINGS)
    path = bpy.data.filepath
    return {
        "Id": settings.source_id,
        "TakenUids": settings.taken_uids.split(),
        "Info": {
            "blend": os.path.basename(path),
            "file": hashlib.sha1(os.path.normcase(os.path.realpath(path)).encode("utf-8")).hexdigest()[:16] if path else "",
            "collection": map_col.name,
            "exported": datetime.datetime.now().isoformat(timespec="seconds"),
        },
    }


def export_map(map_col: bpy.types.Collection) -> MapExportResult:
    result = MapExportResult()
    settings = getattr(map_col, CollectionProp.MAP_SETTINGS)

    if not is_game_trackmania2020():
        result.errors.append("Map export supports Trackmania 2020 only")
        return result
    map_path = fix_slash(get_abs_path(bpy.path.abspath(settings.map_file))) if settings.map_file else ""
    if not map_path or not os.path.isfile(map_path):
        result.errors.append(f"Map file not found: '{settings.map_file}'. Create the map in the game editor first")
        return result

    separate_copied_map(map_col)
    content = collect_map(map_col)
    result.errors += content.errors
    result.warnings += content.warnings
    if result.errors:
        return result

    _warn_emitters(content, result.warnings)

    # one-time items first: their Item.Gbx path and origin come from this export
    one_time = _export_one_time_items(map_col, content, result)
    if result.errors:
        return result

    placements = _build_placements(map_col, content, one_time, result)
    if result.errors:
        return result

    embed = _build_embed_list(map_col, content, one_time, placements, result)

    output, new_name = map_output_path(map_col)
    _warn_name_mismatch(map_path, output, new_name, result)
    if output == map_path:
        _backup(map_path)

    from ..Folders import map_manifests_dir, write_maps_readme
    manifests = map_manifests_dir()
    if manifests is None:
        result.errors.append("Trackmania Maps folder not found (needed for the map manifest)")
        return result
    write_maps_readme()
    payload = {
        "ManifestDir": str(manifests),
        "MapPath": map_path,
        "OutputPath": output,
        "Mode": "RemoveAll" if settings.items_mode == MAP_ITEMS_REMOVE_ALL else "Mirror",
        "MapName": new_name,
        "Placements": placements,
        "Embed": embed,
        "ItemsDir": fix_slash(get_game_doc_path_items()),   # drops stale embedded copies of local items
        "Clips": clips_payload(map_col, settings.origin_offset),
        "Source": export_source(map_col),
    }
    res = run_sync_map(payload)
    debug("sync-map:", res.message)
    if not res.success:
        result.errors.append(f"Writing the map failed: {res.message}")
        return result
    try:
        result.report = json.loads(res.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        result.report = {}
    result.warnings += [line[9:] for line in res.stdout.splitlines() if line.startswith("WARNING: ")]
    if result.report.get("PreviousManifest") == "missing":
        result.warnings.append("The map's Blendermania manifest file is not in Maps/_Blendermania/MapManifests "
                               "(exported on another computer?): items of earlier exports that moved or were deleted "
                               "since then are still in the map")
    if result.report.get("PreviousBlend") and result.replaced > 0:
        result.warnings.append(f"{result.replaced} items exported from '{result.report['PreviousBlend']}' were replaced: this "
                               ".blend was saved from it and counts as the same one. To add items next to it, "
                               "use a new .blend or a new map collection")
    settings.source_id = result.report.get("Source") or settings.source_id
    result.output_path = output
    result.success = True
    settings.last_report = result.summary()
    settings.last_embeditems = "|".join(os.path.basename(i) for i in result.needs_embeditems)
    return result


def _warn_emitters(content: MapContent, warnings: list[str]) -> None:
    """too many particle emitters in one item / in all different items of the map (first in the list: they crash the
    game). Counted from the collections: item files without a model in Blender can't be counted."""
    from ..Functions import get_coll_relative_path
    from ..FunctionsV2 import get_item_collection_objects
    from ..AssetFolderLinks import shared_emitter_folder
    from ..Folders import items_dir
    from ..ParticleFx import get_item_emitter_warning, get_item_emitters, get_map_emitter_warning
    found, emitters, items = [], {}, items_dir()
    for col in dict.fromkeys(p.collection for p in content.placements):
        objs = [o for o in get_item_collection_objects(col) if not getattr(o, ObjectProp.IGNORE, False)]
        keys = get_item_emitters(objs)
        gbx = getattr(col, CollectionProp.ITEM_GBX_PATH, "")
        exported = items / gbx if items is not None and gbx else None
        if not keys:
            continue
        if exported is not None and exported.is_file():
            folder = shared_emitter_folder(str(exported))
        else:       # not exported yet: as the export would write it
            shares = get_global_props().CB_shareFxEmitters or getattr(col, CollectionProp.FX_COLOR_SKINS, False)
            folder = f"to export: {os.path.dirname(get_coll_relative_path(col))}" if shares else ""
        emitters[col.name_full] = (keys, folder)
        if message := get_item_emitter_warning(objs):
            found.append(f"<{col.name}>: {message}")
    if message := get_map_emitter_warning(emitters):
        found.insert(0, message)
    warnings[:0] = found


@dataclass
class MapCheck:
    """dry run of the map export: what would be placed, what has to be exported first"""
    placements: int = 0
    one_time_items: int = 0
    proxies: int = 0
    linked: int = 0
    export_here: list = field(default_factory=list)            # item collections of this file not exported (or file gone)
    export_elsewhere: list[str] = field(default_factory=list)  # linked items, to export in their own .blend
    missing_files: list[str] = field(default_factory=list)     # proxies whose Item.Gbx is gone
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not (self.errors or self.export_here or self.export_elsewhere)    # missing item files: warning

    def lines(self) -> list[str]:
        lines = [f"{self.placements} placements ({self.one_time_items} one-time items, {self.linked} linked items, "
                 f"{self.proxies} item files)"]
        if self.export_here:
            lines.append(f"Not exported yet: {', '.join(c.name for c in self.export_here)}")
        if self.export_elsewhere:
            lines.append(f"Export in their own .blend: {', '.join(self.export_elsewhere)}")
        if self.missing_files:
            lines.append(f"Item files not on disk (placed by path): {', '.join(self.missing_files)}")
        return lines + self.errors + self.warnings


def check_map(map_col: bpy.types.Collection) -> MapCheck:
    check = MapCheck()
    settings = getattr(map_col, CollectionProp.MAP_SETTINGS)
    map_path = fix_slash(get_abs_path(bpy.path.abspath(settings.map_file))) if settings.map_file else ""
    if not map_path or not os.path.isfile(map_path):
        check.errors.append("No map file: create the map in the game editor and pick its .Map.Gbx")
    content = collect_map(map_col)
    check.errors += content.errors
    check.warnings += content.warnings
    _warn_emitters(content, check.warnings)
    check.one_time_items = len(content.one_time_items)
    check.placements = len(content.placements)
    seen = set()
    for p in content.placements:
        col = p.collection
        if col.name_full in seen or is_one_time_item_of(col, map_col):
            continue
        seen.add(col.name_full)
        found = exported_item(col)
        ok = found is not None and (proxy_kind(col) == PROXY_VANILLA or item_file_exists(found[0]))
        if is_proxy(col):
            check.proxies += 1
            if not ok:
                check.missing_files.append(found[0] if found else col.name)
        elif col.library is not None:
            check.linked += 1
            if not ok:
                check.export_elsewhere.append(f"{col.name} ({os.path.basename(col.library.filepath)})")
        elif not ok:
            check.export_here.append(col)
    return check


# -----------------------------
# one-time items
# -----------------------------
@dataclass
class _OneTime:
    rel_path: str
    origin: tuple
    fbx_path: str


def _export_one_time_items(map_col, content: MapContent, result: MapExportResult) -> dict[str, _OneTime]:
    """export + convert the one-time items synchronously; {collection name: exported item}"""
    from ..ItemsExportV2 import export_collections, sync_name_and_properties
    from ..CustomImporter import ItemConvert, generate_and_save_item_config
    from ..Dotnet import ItemModel

    items = content.one_time_items
    if not items:
        return {}
    tm_props = bpy.context.scene.tm_props
    exported: dict[str, _OneTime] = {}

    sync_name_and_properties()
    MAP_EXPORT_COLLECTIONS.update(c.name for c in items)
    R_PATH_OVERRIDES.update({c.name: one_time_r_path(map_col, c) for c in items})
    try:
        planned = export_collections(items, plan_only=True) or []
    finally:
        MAP_EXPORT_COLLECTIONS.clear()
        R_PATH_OVERRIDES.clear()

    by_collection = {}
    for item in planned:
        if item.collection is not None and (item.collection.name not in by_collection or item.scale == 1):
            by_collection[item.collection.name] = item
    for col in items:
        item = by_collection.get(col.name)
        if item is None:
            result.errors.append(f"One-time item <{col.name}> could not be exported (see the export messages)")
            continue
        item.game = "Trackmania2020"
        item.target_type = ItemModel.Prefab if tm_props.LI_exportTargetType == ItemModel.Prefab else ItemModel.MeshModeler
        item.material_lib_path = tm_props.ST_materialLibPath
        try:
            generate_and_save_item_config(item)
        except OSError as err:
            result.errors.append(f"One-time item <{col.name}>: could not write the item config: {err}")
            continue
        conv = ItemConvert(fbxfilepath=item.fbx_path, game=item.game, icon_path=item.icon_path,
                           material_lib_path=item.material_lib_path, target_type=item.target_type)
        conv.run()   # synchronous: the map needs the item
        if conv.convert_has_failed or not os.path.isfile(conv.gbx_item_filepath):
            result.errors.append(f"One-time item <{col.name}> failed to convert: {(conv.convert_message_item_gbx or '')[-400:]}")
            continue
        rel = item_gbx_relative_path(item.fbx_path)
        store_exported_item_info(col.name, rel, item.origin)
        exported[col.name] = _OneTime(rel, tuple(item.origin), item.fbx_path)
    return exported


# -----------------------------
# placements
# -----------------------------
def _resolve(map_col, p: Placement, one_time: dict[str, _OneTime], result: MapExportResult):
    """(item id, author, origin) or None (error recorded)"""
    col = p.collection
    if is_one_time_item_of(col, map_col):
        info = one_time.get(col.name)
        if info is None:
            return None   # its export failed, already reported
        return info.rel_path, AUTHOR_CUSTOM, info.origin
    if proxy_kind(col) == PROXY_VANILLA:
        return getattr(col, CollectionProp.ITEM_GBX_PATH), AUTHOR_VANILLA, (0.0, 0.0, 0.0)
    found = exported_item(col)
    if found is None:
        where = f" (in {col.library.filepath})" if col.library else ""
        result.errors.append(f"<{p.name}>: item <{col.name}>{where} has not been exported yet, export it first")
        return None
    rel, origin = found
    if not item_file_exists(rel):
        if is_proxy(col):     # placed by path; fine when the map embeds the item (imported maps)
            result.warnings.append(f"<{p.name}>: Items/{rel} is not on disk, placed by path (it must be embedded "
                                   "in the map or installed for players)")
            return rel, AUTHOR_CUSTOM, tuple(origin)
        result.errors.append(f"<{p.name}>: Items/{rel} does not exist anymore, export <{col.name}> again")
        return None
    return rel, AUTHOR_CUSTOM, tuple(origin)


def _src_model_matches(src_model: str, model_id: str, col) -> bool:
    """the imported model is still placed; an item edited in the map (editing.py) counts as the model it was made from
    (the position check still decides whether the placement moved)"""
    from .editing import EDITED_FROM
    src = src_model.lower()
    return src == model_id.lower() or bool(src) and src == str(col.get(EDITED_FROM, "")).lower()


def _build_placements(map_col, content: MapContent, one_time, result: MapExportResult) -> list[dict]:
    from mathutils import Vector
    settings = getattr(map_col, CollectionProp.MAP_SETTINGS)
    bpy.context.view_layer.update()
    placements = []
    for p in content.placements:
        resolved = _resolve(map_col, p, one_time, result)
        if resolved is None:
            continue
        item_id, author, origin = resolved
        model_id = item_id.replace("/", "\\")
        matrix = placement_matrix(p, Vector(origin))
        pos, ypr, scale = matrix_to_placement(matrix, settings.origin_offset)
        if any(abs(s - 1.0) > SCALE_EPSILON for s in scale):
            # the anchored object has a Scale field, but Trackmania 2020 ignores it (tested 0.25 .. 7.7, custom and
            # Nadeo items): written unscaled
            result.warnings.append(f"<{p.name}> is scaled {tuple(round(s, 3) for s in scale)}: Trackmania does not "
                                   "scale placed items, it is written at its modelled size")
        st = p.settings
        pivot = (0.0, 0.0, 0.0)
        # imported, not moved. Also at the spot an import before the pivot fix put it (origin = position, pivot
        # ignored): unmoved too, else the export would move it in the map
        if st.has_src and _src_model_matches(st.src_model, model_id, p.collection) and (
                same_placement(pos, ypr, pivot_origin(st.src_position, st.src_ypr, st.src_pivot), st.src_ypr)
                or (any(st.src_pivot) and same_placement(pos, ypr, st.src_position, st.src_ypr))):
            src_ypr = tuple(st.src_ypr)
            if abs(abs(src_ypr[1]) - math.pi / 2) < 1e-4 and abs(src_ypr[2]) > 1e-6:
                src_ypr = ypr        # pitch +-90 with roll: the game turns it differently, write it as the game saves it
            pos, ypr, pivot = tuple(st.src_position), src_ypr, tuple(st.src_pivot)   # imported, not moved
        params = params_to_payload(st)
        params["WaypointTag"] = waypoint_tag(p.collection, st)
        for key in ("Skin", "ForegroundSkin"):
            if skin_outside_game_folder(params[key]) and not params[key + "Url"]:
                result.warnings.append(f"<{p.name}>: {key} {params[key]} is not below Documents/Trackmania and has "
                                       "no URL: players will not see it")
        placements.append({
            "Uid": st.uid,
            "Model": {"Id": model_id, "Author": author},
            "Position": list(pos),
            "YawPitchRoll": list(ypr),
            "Pivot": list(pivot),
            "Params": params,
            "Replaces": st.src_key or None,
        })
    return placements


# -----------------------------
# embedding
# -----------------------------
def _build_embed_list(map_col, content: MapContent, one_time: dict[str, _OneTime], placements: list[dict],
                      result: MapExportResult) -> list[dict]:
    """files written into the map zip: one-time items (+ other custom items) with everything they reference"""
    from ..EmbedSize import collect_referenced_files
    from ..CustomImporter import custom_material_texture_sizes
    settings = getattr(map_col, CollectionProp.MAP_SETTINGS)
    items_dir = fix_slash(get_game_doc_path_items())
    user_dir = os.path.realpath(get_game_doc_path())

    roots: dict[str, str] = {}   # item file -> config json (custom material textures)
    if settings.embed_one_time:
        for info in one_time.values():
            roots[items_dir + info.rel_path] = info.fbx_path[:-4] + ".json"
    if settings.embed_custom:
        for p in placements:
            if p["Model"]["Author"] != AUTHOR_CUSTOM:
                continue
            path = items_dir + p["Model"]["Id"].replace("\\", "/")
            roots.setdefault(path, "")

    files: list[str] = []
    for item_path, cfg in roots.items():
        files.append(item_path)
        files += collect_referenced_files([item_path])
        if cfg:
            files += list(custom_material_texture_sizes(cfg, item_path, {}).keys())
        outside, missing = _check_item_refs(item_path, items_dir)
        if outside:
            result.needs_embeditems[_items_rel(item_path, items_dir)] = outside
        if missing:
            more = f" (+{len(missing) - 1} more)" if len(missing) > 1 else ""
            result.warnings.append(f"{_items_rel(item_path, items_dir)}: {len(missing)} file(s) it uses are not on "
                                   f"disk, not embedded (missing textures show black): {missing[0]}{more}")
    _warn_needs_embeditems(result)

    embed, seen = [], set()
    for path in files:
        real = os.path.realpath(path)
        try:
            rel = os.path.relpath(real, user_dir)
        except ValueError:
            rel = ".."
        if rel.startswith(".."):
            result.warnings.append(f"Not embedded (outside the Trackmania folder): {path}")
            continue
        name = fix_slash(rel)
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        embed.append({"Path": real, "Name": name})
    return embed


def _items_rel(path: str, items_dir: str) -> str:
    real, items = os.path.realpath(path), os.path.realpath(items_dir)
    try:
        rel = os.path.relpath(real, items)
    except ValueError:
        return fix_slash(real)
    return fix_slash(real) if rel.startswith("..") else fix_slash(rel)


def _check_item_refs(item_path: str, items_dir: str) -> tuple[list[str], list[str]]:
    """(references outside the referencing file's own folder, references to missing files in the Items folder) of the
    item and everything it uses, recursively.
    The game only loads an embedded file's dependencies from below that file's folder in the map, and the map export
    copies files unchanged at their own path: a reference above it finds nothing in game for players without the file
    (shared parts in Items/_Shared, textures/materials of a library folder, ...). EmbedItems moves and rewrites them."""
    from ..EmbedSize import read_gbx_references
    items_real = os.path.normcase(os.path.realpath(items_dir)).rstrip("\\/") + os.sep
    outside: list[str] = []
    missing: list[str] = []
    seen = {os.path.normcase(os.path.realpath(item_path))}
    stack = [os.path.realpath(item_path)]
    while stack:
        current = stack.pop()
        if not current.lower().endswith(".gbx"):
            continue
        folder = os.path.normcase(os.path.dirname(current)) + os.sep
        for ref in read_gbx_references(current):
            ref = os.path.realpath(ref)
            key = os.path.normcase(ref)
            line = f"{os.path.basename(current)} uses Items/{_items_rel(ref, items_dir)}"
            if not os.path.isfile(ref):
                if key.startswith(items_real) and line not in missing:
                    missing.append(line)
                continue
            if not key.startswith(folder):
                outside.append(line)
            if key not in seen:
                seen.add(key)
                stack.append(ref)
    return outside, missing


def _warn_needs_embeditems(result: MapExportResult) -> None:
    items = result.needs_embeditems
    if not items:
        return
    result.warnings.append(f"{len(items)} item(s) use files outside their own folder, which the game doesn't load "
                           f"from a map: embed the exported map with EmbedItems ({EMBEDITEMS_URL})")
    for item, reasons in list(items.items())[:8]:
        more = f" (+{len(reasons) - 2} more)" if len(reasons) > 2 else ""
        result.warnings.append(f"  {item}: {'; '.join(reasons[:2])}{more}")


# -----------------------------
# files
# -----------------------------
def _warn_name_mismatch(map_path: str, output: str, new_name: str | None, result: MapExportResult) -> None:
    """the game editor saves a map as <map name>.Map.Gbx: a different file name forks the file on the next save"""
    if new_name is not None:
        return
    stem = re.sub(r"\.map\.gbx$", "", os.path.basename(output), flags=re.IGNORECASE)
    try:
        from ..Dotnet import run_read_map
        res = run_read_map(map_path)
        name = json.loads(res.stdout).get("MapName") if res.success else None
    except (ValueError, AttributeError):
        name = None
    if name and name != stem:
        result.warnings.append(f"Map name '{name}' differs from the file name '{stem}': saving in the game editor "
                               f"writes '{name}.Map.Gbx' (a new file), the next export would miss those changes")


def _backup(map_path: str) -> None:
    folder = os.path.join(os.path.dirname(map_path), BACKUP_DIR)
    os.makedirs(folder, exist_ok=True)
    stem = re.sub(r"\.map\.gbx$", "", os.path.basename(map_path), flags=re.IGNORECASE)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    shutil.copy2(map_path, os.path.join(folder, f"{stem}_{stamp}.Map.Gbx"))
    old = sorted(glob.glob(os.path.join(glob.escape(folder), glob.escape(stem) + "_*.Map.Gbx")))
    for path in old[:-BACKUPS_KEPT]:
        try:
            os.remove(path)
        except OSError:
            pass
