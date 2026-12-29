"""Map import: a .Map.Gbx -> a new map collection with one placement per map item.

- read-map gives the items, the manifest of the last Blendermania export and the embedded files
- items listed in a manifest (one per exporting .blend) are Blendermania placements: they get their placement id back,
  the next export takes them over from the .blend that exported them (MapSettings.taken_uids)
- items placed in the game editor (not in the manifest), option "Items Placed in Game":
  OWN        placements of the map collection; the next export takes the game item over (sync-map "Replaces")
  REFERENCE  locked, in a "Map Reference" collection flagged ignore: shown, never exported, the game item stays
  SKIP       not imported
- models: an item collection of this file or of another .blend (index) with the same Item.Gbx path -> instance
  (this file: the stored export path, else the file found as map export finds it, then stored);
  else an Item.Gbx in Items -> placeholder proxy; an item only embedded in the map -> placeholder proxy read from its
  extracted copy (read-map extracts the embedded files with their shared parts to sources.map_embed_cache), placed by
  its path in the map; game items -> vanilla proxy (default box until vanilla support)
- each placement keeps the exact map values (src_*): unmoved, the export writes them back bit for bit (pivot too)
"""
from __future__ import annotations

import os
import re
import struct
from dataclasses import dataclass, field

import bpy
from mathutils import Matrix, Vector

from ...properties.PropertyIdentifiers import CollectionProp
from ..Constants import COLLECTION_GROUP_MAP
from ..Functions import fix_slash, get_game_doc_path_items
from ..FunctionsV2 import store_exported_item_info
from .params import params_from_payload
from .placing import item_origin_offset as _origin_of, linked_collection, new_placement
from .proxies import PROXY_ITEM_FILE, PROXY_VANILLA, ensure_proxy
from .sources import blend_sources, ensure_item_info, map_embed_cache, this_file_item_collections
from .transforms import pivot_origin, placement_to_matrix
from .walk import found_exported_item

GAME_ITEMS_OWN = "OWN"
GAME_ITEMS_REFERENCE = "REFERENCE"
GAME_ITEMS_SKIP = "SKIP"
ROLE_REFERENCE = "REFERENCE"
REFERENCE_COLLECTION = "Map Reference"
SCALE_EPSILON = 1e-4


@dataclass
class MapImportResult:
    success: bool = False
    map_collection: bpy.types.Collection | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    blender_items: int = 0       # from the manifest
    game_items: int = 0          # placed in the game editor, imported (own or reference)
    skipped: int = 0
    blocks: int = 0
    clips: int = 0
    clip_cells: int = 0

    def summary(self) -> str:
        parts = [f"{self.blender_items} Blendermania placements", f"{self.game_items} game editor items"]
        if self.skipped:
            parts.append(f"{self.skipped} skipped")
        if self.blocks:
            parts.append(f"{self.blocks} blocks (context)")
        if self.clips:
            parts.append(f"{self.clips} MediaTracker clips")
        return " · ".join(parts)


# ---------------------------------------------------------------- keys (same as dotnet MapPlacementKey)

def _bits(value: float) -> str:
    if value == 0.0:
        value = 0.0                      # -0 == 0
    return "%08X" % struct.unpack("<I", struct.pack("<f", value))[0]


def placement_key(model: str, pos, ypr, pivot) -> str:
    return "|".join([model.lower(), *(_bits(v) for v in (*pos, *ypr, *pivot))])


def clean_map_name(name: str) -> str:
    """map name without $ format codes"""
    name = re.sub(r"\$([0-9a-fA-F]{1,3}|[lLhHpP]\[[^\]]*\]|.)", "", name or "")
    return name.strip()


# ---------------------------------------------------------------- model resolution

class ModelResolver:
    """map item model id -> collection to instance (cached per id)"""

    def __init__(self, scene: bpy.types.Scene, embedded: list[str], extracted: list[str] | None = None,
                 extract_rel: str = ""):
        self.scene = scene
        self.items_dir = get_game_doc_path_items()
        self.embedded = {e.lower() for e in embedded}
        # zip path (lower) -> extracted copy relative to Items
        self.extracted = {e.lower(): extract_rel + fix_slash(e) for e in (extracted or ())
                          if extract_rel and os.path.isfile(self.items_dir + extract_rel + fix_slash(e))}
        self.cache: dict[str, bpy.types.Collection] = {}
        self.warnings: list[str] = []
        # Item.Gbx -> item collection: the stored export, else found in Items as map export finds it (items exported
        # before the export stored it); found ones get it stored when the map uses them (placements need the origin)
        self.own: dict[str, bpy.types.Collection] = {}
        self.found: dict[str, tuple[str, Vector]] = {}
        for c in this_file_item_collections(scene):
            stored = getattr(c, CollectionProp.ITEM_GBX_PATH, "")
            if stored:
                self.own[stored.lower()] = c
                continue
            found = found_exported_item(c)
            if found is not None and found[0].lower() not in self.own:
                self.own[found[0].lower()] = c
                self.found[c.name] = found
        self.blends = {s.gbx_path.lower(): s for s in blend_sources() if s.gbx_path}

    @staticmethod
    def is_vanilla(model: dict) -> bool:
        return not model["Id"].lower().endswith(".item.gbx")

    def _candidates(self, model_id: str) -> list[str]:
        rel = fix_slash(model_id).strip("/")
        found = [rel]
        if rel.lower().startswith("items/"):
            found.append(rel[6:])
        return found

    def _on_disk(self, model_id: str) -> str | None:
        return next((r for r in self._candidates(model_id) if os.path.isfile(self.items_dir + r)), None)

    def _extracted_copy(self, model_id: str) -> str | None:
        """extracted copy (rel. to Items) of an item that is embedded in the map"""
        return next((self.extracted[f"items/{r.lower()}"] for r in self._candidates(model_id)
                     if f"items/{r.lower()}" in self.extracted), None)

    def item_files(self, models: list[dict]) -> list[str]:
        """Item.Gbx files (on disk, else extracted from the map) the proxies of these models need (read in one batch)"""
        files = []
        for m in models:
            if self.is_vanilla(m) or self._blend_match(m["Id"]) is not None:
                continue
            rel = self._on_disk(m["Id"]) or self._extracted_copy(m["Id"])
            if rel:
                files.append(rel)
        return files

    def _blend_match(self, model_id: str):
        for rel in self._candidates(model_id):
            if rel.lower() in self.own:
                return self.own[rel.lower()]
            if rel.lower() in self.blends:
                return self.blends[rel.lower()]
        return None

    def resolve(self, model: dict, info: dict[str, dict]) -> bpy.types.Collection:
        key = model["Id"].lower()
        if key in self.cache:
            return self.cache[key]
        col = None
        if self.is_vanilla(model):
            col = ensure_proxy(self.scene, PROXY_VANILLA, model["Id"], {"Name": model["Id"]})
        else:
            match = self._blend_match(model["Id"])
            if isinstance(match, bpy.types.Collection):
                col = match
                found = self.found.pop(col.name, None)
                if found is not None:
                    store_exported_item_info(col.name, found[0], found[1])
            elif match is not None:
                col = linked_collection(match.blend_path, match.collection_name)
                if col is None:
                    self.warnings.append(f"{match.collection_name} not found in {match.blend_path}, placeholder used")
            if col is None:
                rel, source = self._on_disk(model["Id"]), ""
                if rel is None:
                    rel = self._candidates(model["Id"])[0]
                    source = self._extracted_copy(model["Id"]) or ""
                    if not source:
                        where = ("only embedded in the map, not extracted" if f"items/{rel.lower()}" in self.embedded
                                 else "not found")
                        self.warnings.append(f"Items/{rel}: {where}, placeholder used (the export places it by path)")
                col = ensure_proxy(self.scene, PROXY_ITEM_FILE, rel, info.get((source or rel).lower()), source)
        self.cache[key] = col
        return col


# ---------------------------------------------------------------- import

def read_map(map_path: str, blocks: bool = False, extract_to: str = "",
             source: dict | None = None) -> tuple[dict | None, str]:
    """read-map json; extract_to: absolute folder for the embedded files ("" = not extracted); source: export_source"""
    import json
    from ..Dotnet import run_read_map
    res = run_read_map(map_path, blocks, extract_to, source)
    if not res.success:
        return None, res.message
    try:
        data = json.loads(res.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None, "read-map: unreadable output"
    from ..TextureMods import remember_map_mod
    remember_map_mod(map_path, data)   # texture mod: Map panel "Import Mod"
    return data, ""


def manifest_uids(manifest_text: str | None) -> dict[str, list[str]]:
    """placement key -> uids of the last Blendermania export"""
    import json
    uids: dict[str, list[str]] = {}
    if not manifest_text:
        return uids
    try:
        manifest = json.loads(manifest_text)
    except ValueError:
        return uids
    for e in manifest.get("Placements") or []:
        key = placement_key(e.get("Model", ""), e.get("Position", [0] * 3), e.get("YawPitchRoll", [0] * 3),
                            e.get("Pivot", [0] * 3))
        uids.setdefault(key, []).append(e.get("Uid", ""))
    return uids


def manifest_keys(manifest_text: str | None) -> dict[str, str]:
    """uid -> placement key of every placement of the last Blendermania export"""
    import json
    keys: dict[str, str] = {}
    try:
        manifest = json.loads(manifest_text) if manifest_text else {}
    except ValueError:
        return keys
    for e in manifest.get("Placements") or []:
        if e.get("Uid"):
            keys[e["Uid"]] = placement_key(e.get("Model", ""), e.get("Position", [0] * 3),
                                           e.get("YawPitchRoll", [0] * 3), e.get("Pivot", [0] * 3))
    return keys


def other_blend_uids(manifest_text: str | None) -> set[str]:
    """uids of the placements other .blends exported (read_map with a source)"""
    import json
    try:
        manifest = json.loads(manifest_text) if manifest_text else {}
    except ValueError:
        return set()
    return {e["Uid"] for e in manifest.get("Placements") or [] if e.get("Uid") and not e.get("Own")}


def reference_collection(map_col: bpy.types.Collection, create: bool = False) -> bpy.types.Collection | None:
    """"Map Reference" collection of the map (game items shown locked, never exported)"""
    col = next((c for c in map_col.children if getattr(c, CollectionProp.MAP_ROLE, "") == ROLE_REFERENCE), None)
    if col is None and create:
        col = bpy.data.collections.new(REFERENCE_COLLECTION)
        map_col.children.link(col)
        setattr(col, CollectionProp.MAP_ROLE, ROLE_REFERENCE)
        setattr(col, CollectionProp.IGNORE, True)
    return col


def map_item_matrix(it: dict, col: bpy.types.Collection, origin_offset) -> Matrix:
    """world matrix of a placement (instance of col) showing the map item `it`"""
    pos, ypr, pivot = it["Position"], it["YawPitchRoll"], it["Pivot"]
    return placement_to_matrix(pivot_origin(pos, ypr, pivot), ypr, origin_offset) @ Matrix.Translation(-_origin_of(col))


def set_placement_source(st, it: dict, src_key: str) -> None:
    """remember the map item a placement shows: unmoved, the export writes these exact values"""
    model = it["Model"]
    st.has_src = True
    st.src_model = model["Id"]
    st.src_position, st.src_ypr, st.src_pivot = it["Position"], it["YawPitchRoll"], it["Pivot"]
    st.src_key = src_key
    params_from_payload(st, it.get("Params") or {})
    st.src_waypoint_tag = (it.get("Params") or {}).get("WaypointTag", "")


def place_map_item(it: dict, col: bpy.types.Collection, target: bpy.types.Collection, origin_offset, uid: str = "",
                   src_key: str = "", locked: bool = False) -> bpy.types.Object:
    """new placement (instance of col in target) for the map item `it` (read-map item)"""
    model_id = it["Model"]["Id"]
    name = os.path.basename(fix_slash(model_id))[:-len(".Item.Gbx")] if model_id.lower().endswith(".item.gbx") \
        else model_id
    obj = new_placement(col, target, map_item_matrix(it, col, origin_offset), name=name)
    st = getattr(obj, "tm_map_placement")
    if uid:
        st.uid = uid
    set_placement_source(st, it, src_key)
    if locked:
        obj.hide_select = True
    return obj


def import_map(map_path: str, game_items: str = GAME_ITEMS_OWN, scene: bpy.types.Scene | None = None,
               blocks: bool = True, clips: bool = True) -> MapImportResult:
    steps = import_map_steps(map_path, game_items, scene, blocks, clips)
    while True:
        try:
            next(steps)
        except StopIteration as stop:
            return stop.value


PLACEMENT_YIELD_EVERY = 50      # placements created between progress updates


def import_map_steps(map_path: str, game_items: str = GAME_ITEMS_OWN, scene: bpy.types.Scene | None = None,
                     blocks: bool = True, clips: bool = True):
    """import_map as a generator for ProgressTaskMixin: yields (fraction, text), returns the MapImportResult"""
    scene = scene or bpy.context.scene
    result = MapImportResult()
    map_path = fix_slash(os.path.abspath(bpy.path.abspath(map_path)))
    if not os.path.isfile(map_path):
        result.errors.append(f"Map not found: {map_path}")
        return result
    extract_rel = map_embed_cache(map_path) or ""
    yield 0.0, "Reading the map file"
    data, err = read_map(map_path, blocks, get_game_doc_path_items() + extract_rel if extract_rel else "")
    if data is None:
        result.errors.append(f"Reading the map failed: {err}")
        return result
    result.warnings += [f"Embedded file not extracted: {e}" for e in (data.get("ExtractErrors") or [])[:10]]

    stem = re.sub(r"\.map\.gbx$", "", os.path.basename(map_path), flags=re.IGNORECASE)
    map_col = bpy.data.collections.new(clean_map_name(data.get("MapName", "")) or stem)
    scene.collection.children.link(map_col)
    setattr(map_col, CollectionProp.COLLECTION_TYPE, COLLECTION_GROUP_MAP)    # adds the _map_ infix
    settings = getattr(map_col, CollectionProp.MAP_SETTINGS)
    settings.map_file = map_path
    settings.game_items = game_items
    scene.tm_map_collection = map_col
    result.map_collection = map_col

    reference_col = None
    uids = manifest_uids(data.get("Manifest"))
    if data.get("ManifestStatus") in ("missing", "partial"):
        result.warnings.append("The map has Blender exports whose manifest file is not in Maps/_Blendermania/MapManifests "
                               "(exported on another computer?): their placements are imported as game items")
    taken_uids = []
    items = data.get("Items") or []
    resolver = ModelResolver(scene, data.get("Embedded") or [], data.get("Extracted"), extract_rel)
    unique = list({it["Model"]["Id"].lower(): it["Model"] for it in items}.values())
    yield 0.15, f"Reading {len(unique)} item files"
    info, errors = ensure_item_info(resolver.item_files(unique))
    result.warnings += errors[:10]
    origin_offset = settings.origin_offset
    pivots = scaled = 0

    for n, it in enumerate(items):
        if n % PLACEMENT_YIELD_EVERY == 0:
            yield 0.25 + 0.6 * n / len(items), f"Placing items {n}/{len(items)}"
        model = it["Model"]
        pos, ypr, pivot = it["Position"], it["YawPitchRoll"], it["Pivot"]
        key = placement_key(model["Id"], pos, ypr, pivot)
        owned = uids.get(key)
        uid = owned.pop(0) if owned else ""
        if uid:
            target = map_col
            taken_uids.append(uid)
            result.blender_items += 1
        elif game_items == GAME_ITEMS_SKIP:
            result.skipped += 1
            continue
        else:
            result.game_items += 1
            if game_items == GAME_ITEMS_REFERENCE:
                reference_col = reference_col or reference_collection(map_col, create=True)
                target = reference_col
            else:
                target = map_col

        if abs((it.get("Scale", 1.0) or 1.0) - 1.0) > SCALE_EPSILON:
            scaled += 1          # Trackmania 2020 ignores the scale of placed items: shown as the game shows it
        if any(pivot):
            pivots += 1
        place_map_item(it, resolver.resolve(model, info), target, origin_offset, uid=uid,
                       src_key=key if (not uid and target is map_col) else "", locked=target is reference_col)

    if blocks and data.get("Blocks"):
        yield 0.85, f"Creating {len(data['Blocks'])} blocks"
        from .blocks import build_block_context
        result.blocks = build_block_context(map_col, data["Blocks"], origin_offset)
    if clips and data.get("Clips"):
        yield 0.95, "Loading MediaTracker clips"
        from .mediatracker import load_clips
        result.clip_cells = load_clips(map_col, data["Clips"], origin_offset)
        result.clips = len(data["Clips"])
    result.warnings += resolver.warnings
    if scaled:
        result.warnings.append(f"{scaled} items have a scale value: Trackmania ignores it, shown at their modelled "
                               "size")
    if pivots:
        result.warnings.append(f"{pivots} items use a pivot: kept while they are not moved in Blender, a moved one is "
                               "written without pivot (same spot)")
    settings.taken_uids = " ".join(taken_uids)
    missing = sum(len(v) for v in uids.values())
    if missing:
        result.warnings.append(f"{missing} placements of the last export were changed in the game editor (imported "
                               "as game editor items)")
    result.success = True
    return result
