"""Update From Map: bring the changes made in the game editor into an existing map collection.

Every placement that the map already has is known by its exact map key (model + position + rotation + pivot, the
same key sync-map uses):
- placements of a Blendermania export: the key the manifest stored for their uid
- imported placements not exported yet: src_key (game items taken over) or their src_* values
- Map Reference objects: their src_* values
Then the map items are compared with those keys:
- key still in the map         unchanged: the placement is left as it is (Blender edits not exported yet stay)
- key gone + a new map item of the same model: moved in the game (nearest one): the placement moves there and takes
                                the game item over on the next export (src_key)
- key gone, nothing to pair    removed in the game: the placement is removed (or kept, option)
- new map item, nothing paired  placed in the game: added like the import does (Own / Reference / Skip)
- items of the manifest whose placement was deleted in Blender stay ignored (the next export removes them)
- items other .blends exported into the map stay theirs: only shown when new game items come in as Reference
Placements never exported (made in Blender) have no key and are never touched.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import bpy

from ...properties.PropertyIdentifiers import CollectionProp, ObjectProp
from ..Functions import fix_slash, get_game_doc_path_items
from .importer import (
    GAME_ITEMS_OWN, GAME_ITEMS_REFERENCE, GAME_ITEMS_SKIP, PLACEMENT_YIELD_EVERY, ModelResolver, manifest_keys,
    map_item_matrix, other_blend_uids, place_map_item, placement_key, read_map, reference_collection, set_placement_source,
)
from .phase import item_of
from .sources import ensure_item_info, map_embed_cache
from .walk import collect_map

REMOVED_DELETE = "DELETE"
REMOVED_KEEP = "KEEP"


@dataclass
class MapUpdateResult:
    success: bool = False
    map_path: str = ""
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    unchanged: int = 0
    moved: int = 0
    removed: int = 0
    kept_removed: int = 0
    added: int = 0
    skipped: int = 0
    deleted_in_blender: int = 0
    other_blends: int = 0
    blocks: int = 0
    clip_cells: int = 0

    @property
    def changed(self) -> bool:
        return bool(self.moved or self.removed or self.added)

    def summary(self) -> str:
        parts = [f"{self.added} added", f"{self.moved} moved", f"{self.removed} removed", f"{self.unchanged} unchanged"]
        if self.kept_removed:
            parts.append(f"{self.kept_removed} removed in game, kept")
        if self.skipped:
            parts.append(f"{self.skipped} game items skipped")
        if self.other_blends:
            parts.append(f"{self.other_blends} of other .blends")
        if self.blocks:
            parts.append(f"{self.blocks} blocks")
        return " · ".join(parts)


@dataclass
class _Owner:
    """something in Blender that shows one map item"""
    key: str
    model: str
    obj: bpy.types.Object | None          # None: one-time item placed where it is modelled
    name: str
    settings: object
    reference: bool = False
    from_manifest: bool = False


def update_map_path(map_col: bpy.types.Collection) -> str:
    """the file the game editor works on: the file the export writes (New File: the copy), else the map file"""
    from .export import map_output_path
    out = map_output_path(map_col)[0]
    if os.path.isfile(out):
        return out
    return fix_slash(os.path.abspath(bpy.path.abspath(getattr(map_col, CollectionProp.MAP_SETTINGS).map_file)))


def _src_key(st) -> str:
    return placement_key(st.src_model, st.src_position, st.src_ypr, st.src_pivot) if st.has_src else ""


def _model_of_key(key: str) -> str:
    return key.split("|", 1)[0]


def _owners(map_col: bpy.types.Collection, uid_keys: dict[str, str], other_uids: set[str],
            result: MapUpdateResult) -> list[_Owner]:
    owners = []
    content = collect_map(map_col)          # also gives new placements their uid (as the export does)
    fallback = []
    for p in content.placements:
        st = p.settings
        if st.uid in uid_keys:
            owners.append(_Owner(uid_keys[st.uid], _model_of_key(uid_keys[st.uid]), p.instance, p.name, st,
                                 from_manifest=True))
        elif st.has_src:
            fallback.append(p)
    # not exported yet: the imported map item. A copy (Shift+D, Duplicate) carries the same source: only one claims it
    taken = {o.key for o in owners}
    for p in fallback:
        key = p.settings.src_key or _src_key(p.settings)
        if key not in taken:
            taken.add(key)
            owners.append(_Owner(key, _model_of_key(key), p.instance, p.name, p.settings))
    ref = reference_collection(map_col)
    if ref is not None:
        for obj in ref.all_objects:
            st = getattr(obj, ObjectProp.MAP_PLACEMENT)
            key = _src_key(st)
            if key and obj.instance_type == "COLLECTION":
                owners.append(_Owner(key, _model_of_key(key), obj, obj.name, st, reference=True))
    known = {o.settings.uid for o in owners}
    result.deleted_in_blender = sum(1 for uid in uid_keys if uid not in known and uid not in other_uids)
    return owners


def _distance2(a, b) -> float:
    return sum((x - y) ** 2 for x, y in zip(a, b))


def _key_position(key: str):
    import struct
    bits = key.split("|")[1:4]
    return tuple(struct.unpack("<f", struct.pack("<I", int(b, 16)))[0] for b in bits)


def update_map(map_col: bpy.types.Collection, **kwargs) -> MapUpdateResult:
    steps = update_map_steps(map_col, **kwargs)
    while True:
        try:
            next(steps)
        except StopIteration as stop:
            return stop.value


def update_map_steps(map_col: bpy.types.Collection, game_items: str = GAME_ITEMS_OWN,
                     removed: str = REMOVED_DELETE, blocks: bool = False, clips: bool = False,
                     scene: bpy.types.Scene | None = None):
    """generator for ProgressTaskMixin: yields (fraction, text), returns the MapUpdateResult"""
    scene = scene or bpy.context.scene
    result = MapUpdateResult()
    settings = getattr(map_col, CollectionProp.MAP_SETTINGS)
    map_path = result.map_path = update_map_path(map_col)
    if not os.path.isfile(map_path):
        result.errors.append(f"Map not found: {map_path}")
        return result
    extract_rel = map_embed_cache(map_path) or ""
    yield 0.0, "Reading the map file"
    from .export import export_source, separate_copied_map
    separate_copied_map(map_col)
    data, err = read_map(map_path, blocks, get_game_doc_path_items() + extract_rel if extract_rel else "",
                         export_source(map_col))
    if data is None:
        result.errors.append(f"Reading the map failed: {err}")
        return result
    result.warnings += [f"Embedded file not extracted: {e}" for e in (data.get("ExtractErrors") or [])[:10]]
    if data.get("ManifestStatus") == "missing":
        result.warnings.append("The map's Blendermania manifest file is not in Maps/_Blendermania/MapManifests: "
                               "placements are matched by their imported position only")
    elif data.get("ManifestStatus") == "partial" and game_items == GAME_ITEMS_OWN:
        result.warnings.append("The map also has items exported from .blends on other computers. They can't be told "
                               "from items placed in the game: use Reference or Skip to not take them over")

    # 1. who shows which map key
    uid_keys = manifest_keys(data.get("Manifest"))
    other_uids = other_blend_uids(data.get("Manifest"))
    owners = _owners(map_col, uid_keys, other_uids, result)
    deleted_keys: dict[str, int] = {}             # manifest items whose placement was deleted in Blender
    other_keys: dict[str, int] = {}               # items other .blends exported
    known_uids = {o.settings.uid for o in owners}
    for uid, key in uid_keys.items():
        if uid not in known_uids:
            keys = other_keys if uid in other_uids else deleted_keys
            keys[key] = keys.get(key, 0) + 1

    # 2. map items: claimed by an owner (unchanged), ignored (deleted in Blender) or new
    yield 0.1, "Comparing the placements"
    available: dict[str, list[dict]] = {}
    for it in data.get("Items") or []:
        key = placement_key(it["Model"]["Id"], it["Position"], it["YawPitchRoll"], it["Pivot"])
        available.setdefault(key, []).append(it)
    missing: list[_Owner] = []
    for o in owners:
        found = available.get(o.key)
        if found:
            found.pop()
            result.unchanged += 1
            if not o.from_manifest and not o.reference and o.obj is not None:
                o.settings.src_key = o.key     # not in the manifest: the export takes the map item over
        else:
            missing.append(o)
    new_items: list[tuple[str, dict]] = []
    from_others: set[int] = set()                 # indices in new_items
    for key, rest in available.items():
        rest = rest[deleted_keys.get(key, 0):]
        others = min(other_keys.get(key, 0), len(rest))
        result.other_blends += others
        if game_items == GAME_ITEMS_REFERENCE:
            from_others.update(range(len(new_items), len(new_items) + others))
        else:
            rest = rest[others:]
        new_items += [(key, it) for it in rest]

    # 3. moved in the game: a missing placement and a new item of the same model, nearest first
    pairs = []
    for i, o in enumerate(missing):
        here = _key_position(o.key)
        for j, (key, it) in enumerate(new_items):
            if _model_of_key(key) == o.model and (o.reference or j not in from_others):
                pairs.append((_distance2(here, it["Position"]), i, j))
    pairs.sort()
    used_owner, used_item, moves = set(), set(), []
    for _, i, j in pairs:
        if i not in used_owner and j not in used_item:
            used_owner.add(i)
            used_item.add(j)
            moves.append((missing[i], new_items[j]))

    resolver = ModelResolver(scene, data.get("Embedded") or [], data.get("Extracted"), extract_rel)
    added = [new_items[j] for j in range(len(new_items)) if j not in used_item]
    if game_items == GAME_ITEMS_SKIP:
        result.skipped = len(added)
        added = []
    unique = list({it["Model"]["Id"].lower(): it["Model"] for _, it in added}.values())
    yield 0.2, f"Reading {len(unique)} item files"
    info, errors = ensure_item_info(resolver.item_files(unique))
    result.warnings += errors[:10]
    origin_offset = settings.origin_offset

    for o, (key, it) in moves:
        if o.obj is None:
            result.warnings.append(f"<{o.name}> was moved in the game: one-time items stay where they are modelled "
                                   "(the next export puts it back)")
            continue
        col = item_of(o.obj.instance_collection)
        o.obj.matrix_world = map_item_matrix(it, col, origin_offset)
        # the export takes the moved game item over (Replaces); references are never exported
        set_placement_source(o.settings, it, "" if o.reference else key)
        result.moved += 1

    gone = [missing[i] for i in range(len(missing)) if i not in used_owner]
    for o in gone:
        if o.obj is None:
            result.kept_removed += 1
            result.warnings.append(f"<{o.name}> was removed in the game: one-time items stay in Blender "
                                   "(the next export places it again)")
        elif removed == REMOVED_DELETE or o.reference:
            bpy.data.objects.remove(o.obj, do_unlink=True)
            result.removed += 1
        else:
            o.settings.has_src = False         # kept: the next export places it again
            o.settings.src_key = ""
            result.kept_removed += 1

    reference_col = None
    for n, (key, it) in enumerate(added):
        if n % PLACEMENT_YIELD_EVERY == 0:
            yield 0.3 + 0.5 * n / len(added), f"Placing new items {n}/{len(added)}"
        col = resolver.resolve(it["Model"], info)
        if game_items == GAME_ITEMS_REFERENCE:
            reference_col = reference_col or reference_collection(map_col, create=True)
            place_map_item(it, col, reference_col, origin_offset, locked=True)
        else:
            place_map_item(it, col, map_col, origin_offset, src_key=key)
        result.added += 1
    result.warnings += resolver.warnings

    # 4. item files changed on disk: placeholders read again; new placeholders follow Real Meshes
    yield 0.85, "Refreshing placeholders"
    from .placing import refresh_proxies
    from .proxies import PROXY_VANILLA, is_proxy, proxy_kind
    result.warnings += refresh_proxies(scene, map_col)[:10]
    if settings.real_meshes:
        for col in resolver.cache.values():
            if is_proxy(col) and proxy_kind(col) != PROXY_VANILLA and not getattr(col, CollectionProp.MAP_PROXY_REAL):
                setattr(col, CollectionProp.MAP_PROXY_REAL, True)

    if blocks and data.get("Blocks") is not None:
        yield 0.9, "Updating blocks"
        from .blocks import build_block_context
        result.blocks = build_block_context(map_col, data["Blocks"], origin_offset)
    if clips and data.get("Clips") is not None:
        yield 0.95, "Updating MediaTracker clips"
        from .mediatracker import load_clips
        result.clip_cells = load_clips(map_col, data["Clips"], origin_offset)

    if result.changed and getattr(scene, "tm_preview_enabled", False):
        from .phase import sync_phase_copies
        sync_phase_copies(scene, force=True)
    result.success = True
    return result
