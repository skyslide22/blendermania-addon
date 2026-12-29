"""
Shared parts (Plans/SharedParts_Plan.md): items with the collection flag "Shared Parts" (CollectionProp.SHARED_PARTS)
don't copy reused content into their Item.Gbx. Each source is exported once as a part: its own fbx + config, converted
by the dotnet command `convert-part` into files under Items/_Blendermania/GbxAssets/ItemParts/<source blend>/
(older versions: Items/_Shared/<source blend>/, still referenced by items exported then; index entries there are
converted again into the new folder) (the converter decides which files,
e.g. .Mesh.Gbx + .Shape.Gbx). The item config places the part (InstanceConfig -> InstanceCollectionConfig with
PartFiles) and the converter references the files.

Sources (PART_SOURCES, one collector per kind, nothing else switches on the kind):
- every collection the item instances, nested ones included. A part file holds only the collection's own content; its
  nested instances become placements of their own parts in the item (at the combined transform, with the moving group
  and variant of the item-level instance).
- mesh objects of the item whose mesh is linked from a library or used by several objects (only plain ones: no
  modifiers, object materials, scale, children, LODs, flags; anything else stays embedded).

Identity: source blend (library blend for linked data) + kind + datablock name (+ settings that change the part) +
item scale + game. Work/Items/_Shared/index.json: identity -> files, hash, users. A part whose hash (Blender data +
config + converter build) didn't change and whose files exist is not exported again. The index is a cache.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Callable

import bpy
import numpy as np
from mathutils import Matrix

from .Functions import (debug, fix_slash, safe_name, create_folder_if_necessary, get_game_doc_path_items,
                        get_game_doc_path_work_items, get_blendermania_dotnet_path, get_global_props,
                        is_game_trackmania2020)
from .FunctionsV2 import (SUSPENDED_INSTANCERS, is_collection_instance, fresh_world_matrix, item_gbx_relative_path, get_template_objects,
                          get_object_tree_model, is_helper_collection)
from .Evaluated import offscreen_evaluation
from .ItemsExportV2Models import ExportedItem
from . import ObjectLookups
from ..properties.PropertyIdentifiers import CollectionProp, ObjectProp

INDEX_VERSION = 1
UNSAVED_BLEND_STEM = "Unsaved"


def is_enabled(col: bpy.types.Collection | None) -> bool:
    return col is not None and bool(getattr(col, CollectionProp.SHARED_PARTS, False)) and is_game_trackmania2020()


# -----------------------------
# sources
# -----------------------------
@dataclass
class PartSource:
    kind: str                     # opaque outside its collector
    datablock: bpy.types.ID       # defines the source blend
    name: str                     # file name base
    config_name: str              # InstanceCollectionConfig.Name the item config places
    variant: str = ""             # settings that change the part (empty: defaults), part of the identity
    has_content: bool = True      # False: nothing of its own to build (only nested parts), no file, no placement
    make_scene: Callable | None = None    # (source) -> context manager yielding (temp collection, objects to export)
    hash_objects: Callable | None = None  # (source) -> [(object, matrix in part space)]


@dataclass
class Placement:
    node: str                     # fbx node name
    config_name: str              # part placed there
    owner: bpy.types.Object       # item object it belongs to: moving group, variant
    relative: Matrix | None = None   # None: the node is an item object; else a temp empty at owner world @ relative
    replaces_mesh: bool = False   # the node is a mesh object exported as an empty (its mesh config is dropped)


@dataclass
class PartPlan:
    sources: dict[str, PartSource] = field(default_factory=dict)   # config name -> source
    placements: list[Placement] = field(default_factory=list)
    empty_instancers: list[bpy.types.Object] = field(default_factory=list)   # collection instances -> plain empties
    hidden_collections: set[str] = field(default_factory=set)      # instanced collections without own content

    @property
    def replaced_meshes(self) -> set[str]:
        return {p.node for p in self.placements if p.replaces_mesh}


_TEMP_NAME = "TM Shared Part Export"


class _TempCollection:
    def __enter__(self):
        self.col = bpy.data.collections.new(_TEMP_NAME)
        bpy.context.scene.collection.children.link(self.col)
        self.objects: list[bpy.types.Object] = []
        ObjectLookups.changed()
        return self

    def add(self, obj: bpy.types.Object) -> bpy.types.Object:
        self.col.objects.link(obj)
        self.objects.append(obj)
        ObjectLookups.changed()
        return obj

    def __exit__(self, *exc):
        for o in self.objects:
            bpy.data.objects.remove(o)
        bpy.data.collections.remove(self.col)
        ObjectLookups.changed()
        return False


# --- collections ---
def _own_objects(col: bpy.types.Collection, to_part: Matrix = Matrix.Identity(4)):
    """(object, matrix in part space) of the collection's own content (nested instances are parts of their own)"""
    to_part = to_part @ Matrix.Translation(-col.instance_offset)
    for o in sorted(col.all_objects, key=lambda o: o.name):
        if not is_collection_instance(o):
            yield o, to_part @ fresh_world_matrix(o)


def _uses_lods(col: bpy.types.Collection) -> bool:
    """objects of the collection (nested collections included) with their own lod levels"""
    return any(getattr(o, ObjectProp.ENABLE_LODS, False) and len(getattr(o, ObjectProp.LOD_INDEXES, [])) > 0
               for o in col.all_objects if o.type == "MESH")


def _lod_setup(owner: bpy.types.Object, item_col: bpy.types.Collection, inner_lods: bool = False) -> tuple[tuple, tuple]:
    """(lod indexes of the object, lod distances of the item): decides in which lods its meshes show, so a part built
    for one setup can't serve another. Indexes () = the objects keep their own lods (inner_lods: a collection whose
    objects have lod levels, which then need the item's distances). () () when no lods are involved."""
    distances = tuple(round(float(l.distance), 4) for l in getattr(item_col, CollectionProp.LODS, []))
    indexes = ()
    if getattr(owner, ObjectProp.ENABLE_LODS, False):
        indexes = tuple(sorted(int(l.value) for l in getattr(owner, ObjectProp.LOD_INDEXES, [])))
    if not distances or not (indexes or inner_lods):
        return (), ()
    return indexes, distances


def _variant_hash(*values) -> str:
    return hashlib.sha1(repr(values).encode()).hexdigest()[:6]


def _apply_lods(temp: "_TempCollection", obj: bpy.types.Object, lods: tuple) -> None:
    indexes, distances = lods
    for d in distances:
        getattr(temp.col, CollectionProp.LODS).add().distance = d
    if not indexes:
        return
    setattr(obj, ObjectProp.ENABLE_LODS, True)
    lod_indexes = getattr(obj, ObjectProp.LOD_INDEXES)
    lod_indexes.clear()
    for i in indexes:
        lod_indexes.add().value = i


class _collection_scene:
    """an empty at the origin instancing the collection: the part is exported and configured like an item holding
    that instance (the converter flattens it inside the part). Nested instances are plain empties meanwhile."""

    def __init__(self, source: PartSource):
        self.source = source

    def __enter__(self):
        col = self.source.datablock
        self.nested = [o for o in col.all_objects if is_collection_instance(o)]
        for o in self.nested:
            o.instance_type = "NONE"
        self.temp = _TempCollection().__enter__()
        empty = bpy.data.objects.new(f"{safe_name(self.source.name)}_Part", None)
        empty.instance_type = "COLLECTION"
        empty.instance_collection = col
        self.temp.add(empty)
        _apply_lods(self.temp, empty, self.source.lods)
        bpy.context.view_layer.update()
        return self.temp.col, [empty]

    def __exit__(self, *exc):
        self.temp.__exit__(*exc)
        for o in self.nested:
            o.instance_type = "COLLECTION"
        return False


def _collection_source(col: bpy.types.Collection, lods: tuple) -> PartSource:
    variant = f"L{_variant_hash(lods)}" if lods[1] else ""
    source = PartSource("COLLECTION", col, col.name + (f"_{variant}" if variant else ""),
                        col.name + (f"@{variant}" if variant else ""), variant,
                        has_content=bool(get_template_objects(col)),
                        make_scene=_collection_scene, hash_objects=lambda s: list(_own_objects(s.datablock)))
    source.lods = lods
    return source


def _short(name: str, n: int) -> str:
    return name if len(name) <= n else name[:n]


def _collect_collections(item: ExportedItem, plan: PartPlan) -> None:
    """item-level collection instances (made plain empties) and, recursively, the instances inside them (temp empties).
    Nested content uses the lod setup of the item-level instance (as when instances are embedded)."""
    taken = {o.name for o in item.objects}

    def node_name(owner: bpy.types.Object, nested: bpy.types.Object) -> str:
        base = f"{_short(owner.name, 28)}>{_short(nested.name, 28)}"
        name, i = base, 1
        while name in taken:
            i += 1
            name = f"{base}.{i}"
        taken.add(name)
        return name

    def source_of(col: bpy.types.Collection, lods: tuple) -> PartSource:
        source = _collection_source(col, lods)
        return plan.sources.setdefault(source.config_name, source)

    def walk(owner: bpy.types.Object, col: bpy.types.Collection, relative: Matrix, lods: tuple, stack: tuple) -> None:
        to_owner = relative @ Matrix.Translation(-col.instance_offset)
        for o in sorted(col.all_objects, key=lambda o: o.name):
            if not is_collection_instance(o) or o.instance_collection.name in stack:
                continue
            inner = o.instance_collection
            # lods of the item-level instance win, else the inner objects keep their own lod levels
            inner_lods = lods if lods[0] else _lod_setup(owner, item.collection, _uses_lods(inner))
            source = source_of(inner, inner_lods)
            rel = to_owner @ fresh_world_matrix(o)
            if source.has_content:
                plan.placements.append(Placement(node_name(owner, o), source.config_name, owner, rel))
            walk(owner, inner, rel, inner_lods if lods[0] else lods, stack + (inner.name,))

    for obj in item.objects:
        if not is_collection_instance(obj):
            continue
        col = obj.instance_collection
        lods = _lod_setup(obj, item.collection, _uses_lods(col))
        source = source_of(col, lods)
        plan.empty_instancers.append(obj)
        if source.has_content:
            plan.placements.append(Placement(obj.name, source.config_name, obj))
        walk(obj, col, Matrix.Identity(4), lods, (col.name,))
    plan.hidden_collections |= {s.datablock.name for s in plan.sources.values()
                                if s.kind == "COLLECTION" and not s.has_content}


# --- shared meshes ---
# objects that are not a plain "visible mesh + collision" stay in the item
_NOT_SHAREABLE_PROPS = (ObjectProp.IGNORE, ObjectProp.ICON_ONLY, ObjectProp.ORIGIN, ObjectProp.PIVOT, ObjectProp.MAGNET)


# not settings: ui state and the measured time (differs between equal objects)
_NOT_MODIFIER_SETTINGS = {"rna_type", "name", "show_expanded", "is_active", "is_override_data_editable", "persistent_uid",
                          "execution_time", "show_group_selector", "show_manage_panel"}


def _plain_value(value):
    if isinstance(value, bpy.types.ID):
        return value.name_full
    if hasattr(value, "__len__") and not isinstance(value, (str, set)):
        return tuple(_plain_value(v) for v in value)
    return value


def _geometry_nodes_inputs(modifier: bpy.types.Modifier) -> list[tuple] | None:
    """(socket, setting, value) of every input of the node group; None when one is an object / a collection"""
    values = []
    properties = getattr(modifier, "properties", None)      # None without a node group
    for socket in properties.inputs.bl_rna.properties if properties is not None else ():
        if socket.type != "POINTER" or socket.identifier == "rna_type":
            continue
        data = getattr(properties.inputs, socket.identifier)
        for setting in ("type", "value", "attribute_name", "layer_name"):
            value = getattr(data, setting, None)
            if isinstance(value, (bpy.types.Object, bpy.types.Collection)):
                return None
            values.append((socket.identifier, setting, repr(_plain_value(value))))
    return values


def _modifier_signature(obj: bpy.types.Object) -> tuple | None:
    """settings of the active modifiers; None when one depends on another object (its result changes with that
    object's position, a part built at the origin would be wrong)"""
    sig = []
    for m in obj.modifiers:
        if not m.show_viewport:
            continue
        values = [m.type]
        for prop in m.bl_rna.properties:
            pid = prop.identifier
            if pid in _NOT_MODIFIER_SETTINGS or pid.startswith("open_"):
                continue
            value = getattr(m, pid, None)
            if prop.type == "POINTER":
                if isinstance(value, bpy.types.Object):
                    return None
                value = value.name_full if isinstance(value, bpy.types.ID) else None
            elif prop.type == "COLLECTION":
                continue
            elif hasattr(value, "__len__") and not isinstance(value, str):
                value = tuple(value)
            values.append((pid, repr(value)))
        if m.type == "NODES":
            inputs = _geometry_nodes_inputs(m)
            if inputs is None:
                return None
            values += inputs
        sig.append(tuple(values))
    return tuple(sig)


def _split_world(obj: bpy.types.Object) -> tuple[Matrix, tuple] | None:
    """world matrix without scale (what the item places) and the scale (baked into the part); None for mirrored or
    sheared transforms"""
    world = fresh_world_matrix(obj)
    if world.determinant() <= 0:
        return None
    loc, rot, scale = world.decompose()
    rebuilt = Matrix.LocRotScale(loc, rot, scale)
    if any(abs(a - b) > 1e-4 for ra, rb in zip(world, rebuilt) for a, b in zip(ra, rb)):
        return None
    return Matrix.LocRotScale(loc, rot, None), tuple(round(v, 5) for v in scale)


def _is_shareable_mesh_object(obj: bpy.types.Object, mesh_users: dict) -> bool:
    from .ItemConfigBuilder import _get_mesh_flags
    from .ItemsExportV2Models import MeshFlags
    mesh = obj.data
    if obj.type != "MESH" or obj.library is not None or mesh is None:
        return False
    if not (mesh.library is not None or mesh.override_library is not None or mesh_users.get(mesh.name_full, 0) > 1):
        return False
    if obj.name.lower().startswith("delete"):
        return False
    if any(getattr(obj, p, False) for p in _NOT_SHAREABLE_PROPS) or _get_mesh_flags(obj) != MeshFlags.None_:
        return False
    if get_object_tree_model(obj) is not None or any(is_helper_collection(c) for c in ObjectLookups.collections_of(obj)):
        return False
    return _modifier_signature(obj) is not None and _split_world(obj) is not None


def _mesh_variant(obj: bpy.types.Object, scale: tuple, lods: tuple) -> str:
    """everything on the object that ends up in the part; '' when it all is default (plain copy of the mesh)"""
    rna = obj.bl_rna.properties
    direction = tuple(round(v, 4) for v in getattr(obj, ObjectProp.GAMEPLAY_MAIN_DIR))
    strength = round(getattr(obj, ObjectProp.GAMEPLAY_STRENGTH, 1.0), 4)
    lightmap = round(getattr(obj, ObjectProp.LIGHTMAP_SIZE), 4) if getattr(obj, ObjectProp.OVERRIDE_LIGHTMAP_SIZE, False) else None
    materials = tuple(s.material.name_full if s.material else "" for s in obj.material_slots if s.link == "OBJECT")
    settings = (direction, strength, lightmap, _modifier_signature(obj), materials, scale, lods)
    defaults = (tuple(round(v, 4) for v in rna[ObjectProp.GAMEPLAY_MAIN_DIR].default_array),
                round(rna[ObjectProp.GAMEPLAY_STRENGTH].default, 4), None, (), (), (1.0, 1.0, 1.0), ((), ()))
    return "" if settings == defaults else _variant_hash(*settings)


class _mesh_scene:
    """a copy of one object of this variant (modifiers, object materials, lods), at the origin with its scale"""

    def __init__(self, source: PartSource):
        self.source = source

    def __enter__(self):
        self.temp = _TempCollection().__enter__()
        copy = self.source.example.copy()
        copy.name = f"{safe_name(self.source.name)}_Part"
        copy.animation_data_clear()
        copy.constraints.clear()
        copy.parent = None
        copy.matrix_basis = Matrix.LocRotScale(None, None, self.source.scale)
        setattr(copy, ObjectProp.ENABLE_LODS, False)
        self.temp.add(copy)
        _apply_lods(self.temp, copy, self.source.lods)
        bpy.context.view_layer.update()
        return self.temp.col, [copy]

    def __exit__(self, *exc):
        self.temp.__exit__(*exc)
        return False


def _collect_shared_meshes(item: ExportedItem, plan: PartPlan) -> None:
    mesh_users: dict[str, int] = {}
    for o in bpy.data.objects:
        if o.type == "MESH" and o.data is not None:
            mesh_users[o.data.name_full] = mesh_users.get(o.data.name_full, 0) + 1
    for obj in item.objects:
        if not _is_shareable_mesh_object(obj, mesh_users):
            continue
        mesh = obj.data
        placed, scale = _split_world(obj)
        lods = _lod_setup(obj, item.collection)
        variant = _mesh_variant(obj, scale, lods)
        config_name = f"SharedMesh:{mesh.name_full}" + (f":{variant}" if variant else "")
        if config_name not in plan.sources:
            source = PartSource("MESH", mesh, mesh.name + (f"_{variant}" if variant else ""), config_name, variant,
                                make_scene=_mesh_scene,
                                hash_objects=lambda s: [(s.example, Matrix.LocRotScale(None, None, s.scale))])
            source.example, source.scale, source.lods = obj, scale, lods
            plan.sources[config_name] = source
        plan.placements.append(Placement(obj.name, config_name, obj, replaces_mesh=True))


PART_SOURCES: list[Callable[[ExportedItem, PartPlan], None]] = [
    _collect_collections,
    _collect_shared_meshes,
]


def plan_item(item: ExportedItem) -> PartPlan | None:
    """part sources + placements of an item with the flag on (None: flag off or nothing to share)"""
    if not is_enabled(item.collection):
        return None
    plan = PartPlan()
    with offscreen_evaluation():      # suspended instances: the collections' objects are not in the view layer
        for collector in PART_SOURCES:
            collector(item, plan)
    return plan if plan.sources else None


# instancing switched off for a whole export run: every switch of instance_type rebuilds the dependency graph of the
# whole scene (~0.3 s with thousands of objects), once per item made big exports slow
_BATCH: list | None = None


def suspend_instancing(objs) -> bool:
    """collection instances -> plain empties until resume_instancing; True if anything changed"""
    changed = False
    for o in objs:
        key = o.as_pointer()
        if key in SUSPENDED_INSTANCERS or o.instance_type != "COLLECTION":
            continue
        o.instance_type = "NONE"
        SUSPENDED_INSTANCERS[key] = o
        changed = True
    return changed


def resume_instancing(objs=None) -> None:
    """instancing back on for objs (None: all suspended ones)"""
    if objs is None:
        targets = list(SUSPENDED_INSTANCERS.items())
    else:
        targets = [(o.as_pointer(), o) for o in objs if o.as_pointer() in SUSPENDED_INSTANCERS]
    for key, o in targets:
        try:
            o.instance_type = "COLLECTION"
        except ReferenceError:
            pass
        SUSPENDED_INSTANCERS.pop(key, None)


class instancing_batch:
    """one item export run: the first item fbx switches the instances of all shared-parts items off together,
    the end of the run (also on errors) switches them back on"""

    def __init__(self, cols):
        self.cols = cols

    def __enter__(self):
        global _BATCH
        _BATCH = [o for c in self.cols if is_enabled(c) for o in c.all_objects if is_collection_instance(o)]
        return self

    def __exit__(self, *exc):
        global _BATCH
        _BATCH = None
        resume_instancing()
        return False


class item_fbx_view:
    """while the item fbx is written: collection instances and shared mesh objects are plain empties (name +
    transform), nested part placements are temp empties; no part geometry ends up in the item fbx"""

    def __init__(self, item: ExportedItem, plan: PartPlan | None):
        self.item, self.plan = item, plan

    def __enter__(self):
        self.swapped: list[tuple[bpy.types.Object, bpy.types.Object, str]] = []   # (original, empty, original name)
        self.reparented: list[tuple] = []   # (child, parent, parent_type, matrix_parent_inverse)
        self.temps: list[bpy.types.Object] = []
        self.objects = self.item.objects
        if self.plan is None:
            return self
        try:
            suspend_instancing(list(self.plan.empty_instancers) + (_BATCH or []))
            objs = list(self.item.objects)
            for p in self.plan.placements:
                if p.replaces_mesh:
                    orig = p.owner
                    name = orig.name
                    placed, _ = _split_world(orig)
                    orig.name = f"{_short(name, 50)}~shared"
                    empty = bpy.data.objects.new(name, None)
                    empty.matrix_basis = placed   # world without scale: the scale is in the part
                    for c in orig.users_collection:
                        c.objects.link(empty)
                    for child in orig.children:   # children keep their world transform, now under the empty
                        child_world = fresh_world_matrix(child)
                        self.reparented.append((child, child.parent, child.parent_type, child.matrix_parent_inverse.copy()))
                        child.parent = empty
                        child.parent_type = "OBJECT"
                        child.matrix_parent_inverse = placed.inverted() @ child_world @ child.matrix_basis.inverted()
                    self.swapped.append((orig, empty, name))
                    objs[objs.index(orig)] = empty
                elif p.relative is not None:
                    empty = bpy.data.objects.new(p.node, None)
                    if empty.name != p.node:
                        raise RuntimeError(f"an object named '{p.node}' already exists, rename it")
                    empty.matrix_basis = fresh_world_matrix(p.owner) @ p.relative
                    self.item.collection.objects.link(empty)
                    self.temps.append(empty)
                    objs.append(empty)
            self.item.objects = objs
            ObjectLookups.changed()
            bpy.context.view_layer.update()
        except Exception:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *exc):
        self.item.objects = self.objects
        if self.plan is None:
            return False
        for o in self.temps:
            bpy.data.objects.remove(o)
        for child, parent, parent_type, inverse in reversed(self.reparented):
            child.parent = parent
            child.parent_type = parent_type
            child.matrix_parent_inverse = inverse
        for orig, empty, name in self.swapped:
            bpy.data.objects.remove(empty)
            orig.name = name
        ObjectLookups.changed()
        if _BATCH is None:      # inside an export run they stay off until its end
            resume_instancing(self.plan.empty_instancers)
        return False


# -----------------------------
# identity, paths, index
# -----------------------------
def _source_blend(datablock: bpy.types.ID) -> str:
    """blend file the datablock is defined in: the library for linked (or overridden) data, else this file"""
    lib = datablock.library
    if lib is None and datablock.override_library is not None:
        lib = datablock.override_library.reference.library
    path = bpy.path.abspath(lib.filepath, library=lib.library) if lib is not None else bpy.data.filepath
    if not path:
        return ""
    return fix_slash(os.path.realpath(path))


def _blend_stem(blend: str) -> str:
    return safe_name(os.path.splitext(os.path.basename(blend))[0]) if blend else UNSAVED_BLEND_STEM


def _scale_text(scale: float) -> str:
    return f"{scale:g}"


def identity_key(source: PartSource, scale: float) -> str:
    from .Projects import active_project
    project = active_project()          # every project has its own part files
    return "|".join((_source_blend(source.datablock).lower(), source.kind, source.datablock.name, source.variant,
                     _scale_text(scale), "TM2020", *([project.lower()] if project else [])))


def shared_items_dir() -> str:
    from .Folders import GBX_ASSETS, ITEM_PARTS, PROJECT_GBX, ROOT
    from .Projects import active_project
    if project := active_project():
        return fix_slash(get_game_doc_path_items() + f"/{project}/{PROJECT_GBX}/{ITEM_PARTS}/")
    return fix_slash(get_game_doc_path_items() + f"/{ROOT}/{GBX_ASSETS}/{ITEM_PARTS}/")


def shared_work_dir() -> str:
    return fix_slash(get_game_doc_path_work_items() + "/_Shared/")


def index_path() -> str:
    return shared_work_dir() + "index.json"


def load_index() -> dict:
    try:
        with open(index_path(), encoding="utf-8") as f:
            index = json.load(f)
        if index.get("version") == INDEX_VERSION and isinstance(index.get("parts"), dict):
            return index
    except (OSError, ValueError):
        pass
    return {"version": INDEX_VERSION, "parts": {}}


def save_index(index: dict) -> None:
    create_folder_if_necessary(shared_work_dir())
    tmp = index_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=2)
    os.replace(tmp, index_path())


def _adopt_entry_of_same_source(index: dict, key: str, source: PartSource, scale: float) -> None:
    """an entry written for the same source under an older identity format moves to the current key (keeps its files)"""
    if key in index["parts"]:
        return
    from .Projects import active_project
    want = {"blend": _source_blend(source.datablock), "kind": source.kind, "name": source.datablock.name,
            "variant": source.variant, "scale": scale, "project": active_project()}
    for old_key, entry in list(index["parts"].items()):
        src = dict(entry.get("source") or {})
        src.setdefault("variant", "")
        src.setdefault("project", "")
        if {k: src.get(k) for k in want} == want:
            index["parts"][key] = index["parts"].pop(old_key)
            return


def _part_stem(index: dict, key: str, source: PartSource, scale: float) -> tuple[str, str | None]:
    """'<blend stem>/<name>[_s<scale>]' and a warning when another source already uses that name"""
    stem = f"{_blend_stem(_source_blend(source.datablock))}/{safe_name(source.name)}"
    if scale != 1:
        stem += f"_s{_scale_text(scale).replace('.', '_')}"
    if (entry := index["parts"].get(key)) is not None and entry.get("stem"):
        return entry["stem"], None
    from .Projects import active_project
    taken = {e.get("stem", "").lower() for k, e in index["parts"].items()
             if k != key and (e.get("source") or {}).get("project", "") == active_project()}
    if stem.lower() not in taken:
        return stem, None
    unique = f"{stem}_{hashlib.sha1(key.encode()).hexdigest()[:6]}"
    return unique, f"'{source.name}': another part already uses the file name '{stem}', using '{unique}'"


# -----------------------------
# hash: what changes the built part
# -----------------------------
def _converter_stamp() -> str:
    try:
        st = os.stat(get_blendermania_dotnet_path())
        return f"{st.st_size}:{int(st.st_mtime)}"
    except OSError:
        return "?"


def _hash_mesh(h, obj: bpy.types.Object, depsgraph) -> None:
    try:
        ev = obj.evaluated_get(depsgraph)
        mesh = ev.to_mesh()
        owner = ev
    except (RuntimeError, ReferenceError):
        mesh, owner = obj.data, None
    try:
        def put(coll, attr, n, dtype):
            arr = np.empty(n, dtype=dtype)
            coll.foreach_get(attr, arr)
            h.update(arr.tobytes())
        put(mesh.vertices, "co", len(mesh.vertices) * 3, np.float32)
        put(mesh.loops, "vertex_index", len(mesh.loops), np.int32)
        put(mesh.polygons, "loop_total", len(mesh.polygons), np.int32)
        put(mesh.polygons, "material_index", len(mesh.polygons), np.int32)
        put(mesh.polygons, "use_smooth", len(mesh.polygons), np.bool_)
        # uvs from the base mesh + modifier settings: evaluated uvs of some modifiers (bevel) are not deterministic
        base = obj.data
        for uv in base.uv_layers:
            h.update(uv.name.encode())
            put(uv.data, "uv", len(uv.data) * 2, np.float32)
        h.update(repr(_modifier_signature(obj)).encode())
        h.update("|".join(s.material.name if s.material else "" for s in obj.material_slots).encode())
    finally:
        if owner is not None:
            owner.to_mesh_clear()


def part_hash(source: PartSource, config_json: str) -> str:
    h = hashlib.sha256()
    h.update(config_json.encode())
    h.update(_converter_stamp().encode())
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for obj, matrix in source.hash_objects(source):
        h.update(f"{obj.type}|".encode())
        h.update(np.array([v for row in matrix for v in row], dtype=np.float32).tobytes())
        if obj.type == "MESH":
            _hash_mesh(h, obj, depsgraph)
    return h.hexdigest()


# -----------------------------
# export + convert
# -----------------------------
@dataclass
class PartResult:
    files: list[str] = field(default_factory=list)   # absolute paths
    built: bool = False
    error: str | None = None
    warnings: list[str] = field(default_factory=list)
    other_users: list[str] = field(default_factory=list)   # items using the part before it changed
    work_fbx: str = ""   # fbx + config of the part (Work/Items/_Shared), e.g. for the lightmap group analysis


class ExportSession:
    """one item export run: the index (loaded on first use), items exported so far, warnings"""

    def __init__(self):
        self._index: dict | None = None
        self.users: set[str] = set()
        self.warnings: list[str] = []
        self.changed: dict[str, set[str]] = {}   # part name -> items that used it before it changed
        self.parts: dict[str, PartResult] = {}   # identity key -> result: checked (hashed / built) once per run

    @property
    def index(self) -> dict:
        if self._index is None:
            self._index = load_index()
        return self._index

    def finish(self) -> list[str]:
        """saves the index; warnings, without items this run exported again anyway"""
        if self._index is not None:
            try:
                save_index(self._index)
            except OSError as e:
                self.warnings.append(f"could not write the shared part index: {e}")
        for name, users in self.changed.items():
            others = sorted(users - self.users)
            if others:
                self.warnings.append(f"'{name}' changed, these items use it too and change in game without a new "
                                     f"export: {', '.join(others[:6])}" + (" ..." if len(others) > 6 else ""))
        return list(dict.fromkeys(self.warnings))


def _parse_part_files(stdout: str) -> list[dict]:
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if line.startswith("["):
            return json.loads(line)
    raise ValueError("convert-part printed no file list")


def build_part(source: PartSource, scale: float, item_rel_path: str, index: dict) -> PartResult:
    """exports + converts the part unless the index says it is up to date; records it in the index"""
    from .ItemConfigBuilder import generate_item_config
    from .ItemsExportV2Models import item_config_to_dict
    from .ItemsExportV2 import _export_item_FBX
    from .ObjectAnimation import get_animated_objects, muted_transform_animation
    from .Dotnet import run_convert_part
    from .Projects import active_project

    result = PartResult()
    key = identity_key(source, scale)
    _adopt_entry_of_same_source(index, key, source, scale)
    stem, clash = _part_stem(index, key, source, scale)
    if clash:
        result.warnings.append(clash)
    work_fbx = f"{shared_work_dir()}{stem}.fbx"
    result.work_fbx = work_fbx
    out_dir = os.path.dirname(f"{shared_items_dir()}{stem}")
    part_name = os.path.basename(stem)
    entry = index["parts"].get(key)

    with source.make_scene(source) as (temp_col, temp_objects):
        part_item = ExportedItem()
        part_item.name = part_name
        part_item.name_raw = source.name
        part_item.collection = temp_col
        part_item.objects = temp_objects
        part_item.scale = scale
        part_item.fbx_path = work_fbx
        config = generate_item_config(part_item)
        config.Name = part_name
        config_json = json.dumps(item_config_to_dict(config), ensure_ascii=False, indent=4)
        digest = part_hash(source, config_json)

        files_ok = entry is not None and entry.get("files") and all(
            os.path.isfile(shared_items_dir() + f["path"]) for f in entry["files"])
        if files_ok and entry.get("hash") == digest:
            result.files = [fix_slash(shared_items_dir() + f["path"]) for f in entry["files"]]
        else:
            create_folder_if_necessary(os.path.dirname(work_fbx))
            with open(work_fbx[:-4] + ".json", "w", encoding="utf-8") as f:
                f.write(config_json)
            templates = [o for o, _ in source.hash_objects(source)]
            with muted_transform_animation(get_animated_objects(templates)):
                _export_item_FBX(part_item)

            res = run_convert_part(work_fbx, get_global_props().ST_materialLibPath, out_dir, part_name)
            if not res.success:
                result.error = _readable_error(res.stdout or res.message)
                return result
            try:
                produced = _parse_part_files(res.stdout)
            except ValueError as err:
                result.error = f"{err}\n{res.message}"
                return result
            result.files = [fix_slash(p["Path"]) for p in produced]
            result.built = True
            if entry is not None and entry.get("hash"):
                result.other_users = [u for u in entry.get("used_by", []) if u != item_rel_path]
            entry = {
                "stem": stem,
                "files": [{"path": os.path.relpath(p, shared_items_dir()).replace("\\", "/"), "class": c["Class"]}
                          for p, c in zip(result.files, produced)],
                "hash": digest,
                "source": {"blend": _source_blend(source.datablock), "kind": source.kind,
                           "name": source.datablock.name, "variant": source.variant, "scale": scale,
                           "project": active_project()},
                "used_by": (entry or {}).get("used_by", []),
            }
            index["parts"][key] = entry

    if item_rel_path not in entry.setdefault("used_by", []):
        entry["used_by"].append(item_rel_path)
    return result


def _readable_error(text: str) -> str:
    """converter output without the exit code line and the 'Error: <code>' line when a readable text follows"""
    lines = [l.rstrip() for l in text.strip().splitlines() if l.strip()]
    if lines and lines[0].startswith("Error: ") and len(lines) > 1:
        lines = lines[1:]
    return "\n".join(lines) or text.strip()


def build_item_parts(item: ExportedItem, plan: PartPlan, session: ExportSession) -> str | None:
    """builds the parts of one exported item and sets item.part_files (config name -> files); returns an error text"""
    item.part_files = {}
    item.part_work = {}
    rel = item_gbx_relative_path(item.fbx_path)
    for config_name, source in plan.sources.items():
        if not source.has_content:
            continue
        key = identity_key(source, item.scale)
        part = session.parts.get(key)
        reused = part is not None
        if not reused:
            # Blender data does not change during one export run: hash / build each part once, not once per item
            part = build_part(source, item.scale, rel, session.index)
            session.warnings += part.warnings
            if part.other_users:
                session.changed.setdefault(source.name, set()).update(part.other_users)
            if part.error:
                return f"shared part '{source.name}': {part.error}"
            session.parts[key] = part
        else:
            entry = session.index["parts"].get(key)
            if entry is not None and rel not in entry.setdefault("used_by", []):
                entry["used_by"].append(rel)
        item.part_files[config_name] = part.files
        item.part_work[config_name] = (source, part.work_fbx)
        debug(f"shared part {source.name} (scale {item.scale}): {'reused' if reused else 'built' if part.built else 'up to date'} {part.files}")
    session.users.add(rel)
    _store_part_files(item)
    return None


def _store_part_files(item: ExportedItem) -> None:
    col = item.collection
    if col is None or col.library is not None:
        return
    items_dir = get_game_doc_path_items()
    rels = sorted({os.path.relpath(p, items_dir).replace("\\", "/") for files in (item.part_files or {}).values() for p in files})
    setattr(col, CollectionProp.SHARED_PART_FILES, "\n".join(rels))
