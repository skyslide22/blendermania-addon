"""Placeholder proxies for items without a collection in Blender (Item.Gbx files, later vanilla items).

A proxy is a collection in "Map Proxies" (flagged ignore, excluded from the view layer, never exported) holding a placeholder
model; collection instances of it are placements like any other. The proxy carries the item path in the same
property an exported item collection does (tm_item_gbx_path, origin 0,0,0), so the map export needs no special case.
An item that exists only embedded in a map is read from its extracted copy (tm_map_proxy_source, map importer); its
tm_item_gbx_path stays the path in the map.

Placeholder models come from PLACEHOLDER_STYLES (only a box sized to the item bounds for now).
"""
from __future__ import annotations

import os
from typing import Callable

import bpy
from mathutils import Vector

from ...properties.PropertyIdentifiers import CollectionProp
from ...ui import Colors

PROXY_ROOT_NAME = "Map Proxies"       # flagged ignore (the flag strips an _ignore_ prefix from names)
PROXY_ROOT_MARK = "ROOT"              # tm_map_proxy of the root
PROXY_ITEM_FILE = "ITEM_FILE"         # proxy kinds (tm_map_proxy): Item.Gbx below Items, tm_item_gbx_path = its path
PROXY_VANILLA = "VANILLA"             # game item (map import only for now), tm_item_gbx_path = its name
BOX_MESH_NAME = "BM Placeholder Box"
DEFAULT_MIN = (-2.0, 0.0, -2.0)      # TM item space (Y up), item without readable geometry
DEFAULT_MAX = (2.0, 4.0, 2.0)

# placeholder colour (viewport display) per waypoint type
WAYPOINT_COLORS = Colors.MAP_WAYPOINT


def tm_bounds_to_blender(tm_min, tm_max) -> tuple[Vector, Vector]:
    """TM item space (x, y up, z) -> Blender (x, -z, y)"""
    lo = Vector((tm_min[0], -tm_max[2], tm_min[1]))
    hi = Vector((tm_max[0], -tm_min[2], tm_max[1]))
    return lo, hi


def find_proxy_root() -> bpy.types.Collection | None:
    return next((c for c in bpy.data.collections
                 if c.library is None and getattr(c, CollectionProp.MAP_PROXY, "") == PROXY_ROOT_MARK), None)


def proxy_root(scene: bpy.types.Scene) -> bpy.types.Collection:
    root = find_proxy_root()
    if root is None:
        root = bpy.data.collections.new(PROXY_ROOT_NAME)
        setattr(root, CollectionProp.MAP_PROXY, PROXY_ROOT_MARK)
    if not getattr(root, CollectionProp.IGNORE, False):
        setattr(root, CollectionProp.IGNORE, True)
    if root.name not in scene.collection.children:
        scene.collection.children.link(root)
    for view_layer in scene.view_layers:
        layer = view_layer.layer_collection.children.get(root.name)
        if layer is not None and not layer.exclude:
            layer.exclude = True
    return root


def proxy_kind(col: bpy.types.Collection | None) -> str:
    return "" if col is None else getattr(col, CollectionProp.MAP_PROXY, "")


def is_proxy(col: bpy.types.Collection | None) -> bool:
    return col is not None and getattr(col, CollectionProp.MAP_PROXY, "") not in ("", PROXY_ROOT_MARK)


def find_proxy(gbx_path: str) -> bpy.types.Collection | None:
    root = find_proxy_root()
    if root is None:
        return None
    for col in root.children:
        if is_proxy(col) and getattr(col, CollectionProp.ITEM_GBX_PATH, "").lower() == gbx_path.lower():
            return col
    return None


def ensure_proxy(scene: bpy.types.Scene, kind: str, gbx_path: str, info: dict | None,
                 source: str | None = None) -> bpy.types.Collection:
    """proxy collection of an item (created or rebuilt with the current item info).
    source: file to read the item from (rel. to Items) when not gbx_path ("" = gbx_path, None = keep)"""
    col = find_proxy(gbx_path)
    root = proxy_root(scene)
    if col is None:
        name = os.path.basename(gbx_path)
        name = name[:-len(".Item.Gbx")] if name.lower().endswith(".item.gbx") else name
        col = bpy.data.collections.new(name)
        root.children.link(col)
    setattr(col, CollectionProp.MAP_PROXY, kind)
    setattr(col, CollectionProp.ITEM_GBX_PATH, gbx_path)
    if source is not None:
        setattr(col, CollectionProp.MAP_PROXY_SOURCE, source)
    setattr(col, CollectionProp.ITEM_ORIGIN, (0.0, 0.0, 0.0))
    col.instance_offset = (0.0, 0.0, 0.0)
    build_placeholder(col, info or {})
    return col


def proxy_source(col: bpy.types.Collection) -> str:
    """Item.Gbx (rel. to Items) a proxy reads its info and real mesh from: the extracted copy of an item only embedded
    in a map, else its item path"""
    return getattr(col, CollectionProp.MAP_PROXY_SOURCE, "") or getattr(col, CollectionProp.ITEM_GBX_PATH, "")


def proxy_info(col: bpy.types.Collection) -> dict:
    """item info a proxy is built from (cached read-item-info for item files, the name for vanilla items)"""
    from .sources import load_item_info
    if proxy_kind(col) == PROXY_VANILLA:
        return {"Name": getattr(col, CollectionProp.ITEM_GBX_PATH, "")}
    return load_item_info().get(proxy_source(col).lower(), {})


def auto_style(info: dict) -> str:
    """placeholder style for an item: waypoints -> gate, trees, lights, effects, else a box"""
    if (info.get("WaypointType") or "None") != "None":
        return "GATE"
    kinds = set(info.get("Kinds") or ())
    for kind, style in (("Tree", "TREE"), ("Light", "LIGHT"), ("Fx", "FX")):
        if kind in kinds:
            return style
    return "BOX"


def placeholder_objects(col: bpy.types.Collection) -> list[bpy.types.Object]:
    return list(col.objects)


def build_placeholder(col: bpy.types.Collection, info: dict) -> None:
    """(re)build the placeholder model of a proxy, style from its setting (AUTO: auto_style)"""
    for obj in placeholder_objects(col):
        bpy.data.objects.remove(obj, do_unlink=True)
    style = getattr(col, CollectionProp.MAP_PROXY_STYLE, STYLE_AUTO)
    if style == STYLE_AUTO or style not in PLACEHOLDER_STYLES:
        style = auto_style(info)
    _build_style(col, info, style)
    if real_mesh_collection(col) is not None and getattr(col, CollectionProp.MAP_PROXY_REAL, False):
        for obj in placeholder_objects(col):
            obj.hide_viewport = True


def rebuild_proxy(col: bpy.types.Collection) -> None:
    build_placeholder(col, proxy_info(col))


def _material(waypoint: str) -> bpy.types.Material:
    name = f"BM Placeholder {waypoint}"
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        mat.diffuse_color = WAYPOINT_COLORS.get(waypoint, WAYPOINT_COLORS["None"])
    return mat


# ---------------------------------------------------------------- unit meshes (0..1 cube space, shared)

def _unit_box(bm, lo, hi):
    import bmesh
    from mathutils import Matrix as M
    size = Vector(hi) - Vector(lo)
    center = (Vector(lo) + Vector(hi)) / 2
    bmesh.ops.create_cube(bm, size=1.0, matrix=M.Translation(center) @ M.Diagonal((*size, 1.0)))


def _shape_box(bm):
    _unit_box(bm, (0, 0, 0), (1, 1, 1))


def _shape_gate(bm):
    _unit_box(bm, (0.0, 0.3, 0.0), (0.1, 0.7, 1.0))       # posts
    _unit_box(bm, (0.9, 0.3, 0.0), (1.0, 0.7, 1.0))
    _unit_box(bm, (0.0, 0.3, 0.85), (1.0, 0.7, 1.0))      # top bar
    _unit_box(bm, (0.1, 0.0, 0.0), (0.9, 1.0, 0.03))      # floor line


def _shape_tree(bm):
    import bmesh
    from mathutils import Matrix as M
    bmesh.ops.create_cone(bm, cap_ends=True, segments=10, radius1=0.08, radius2=0.08, depth=0.35,
                          matrix=M.Translation((0.5, 0.5, 0.175)))
    bmesh.ops.create_cone(bm, cap_ends=True, segments=12, radius1=0.5, radius2=0.0, depth=0.75,
                          matrix=M.Translation((0.5, 0.5, 0.625)))


def _shape_light(bm):
    import bmesh
    from mathutils import Matrix as M
    _unit_box(bm, (0.46, 0.46, 0.0), (0.54, 0.54, 0.7))
    bmesh.ops.create_icosphere(bm, subdivisions=2, radius=0.3, matrix=M.Translation((0.5, 0.5, 0.7)))


def _shape_fx(bm):
    import bmesh
    from mathutils import Matrix as M
    bmesh.ops.create_icosphere(bm, subdivisions=2, radius=0.5, matrix=M.Translation((0.5, 0.5, 0.5)))


def _style_mesh(style: str) -> bpy.types.Mesh:
    import bmesh
    name = f"BM Placeholder {style.title()}"
    mesh = bpy.data.meshes.get(name)
    if mesh is None:
        bm = bmesh.new()
        PLACEHOLDER_STYLES[style][1](bm)
        mesh = bpy.data.meshes.new(name)
        bm.to_mesh(mesh)
        bm.free()
        mesh.materials.append(None)                  # one slot, filled per object
    return mesh


def _build_style(col: bpy.types.Collection, info: dict, style: str) -> None:
    lo, hi = tm_bounds_to_blender(info.get("Min") or DEFAULT_MIN, info.get("Max") or DEFAULT_MAX)
    size = Vector([max(h - l, 0.05) for l, h in zip(lo, hi)])
    waypoint = info.get("WaypointType") or "None"

    shape = bpy.data.objects.new(f"{col.name} {style.title()}", _style_mesh(style))
    shape.location = lo
    shape.scale = size
    shape.show_wire = True
    if style == "FX":
        shape.display_type = "WIRE"
    col.objects.link(shape)
    shape.material_slots[0].link = "OBJECT"            # the mesh is shared, the colour is per object
    shape.material_slots[0].material = _material(waypoint)

    curve = bpy.data.curves.new(f"{col.name} Label", "FONT")
    curve.body = info.get("Name") or col.name
    curve.align_x = "CENTER"
    curve.size = max(0.5, min(2.0, size.x * 0.25))
    label = bpy.data.objects.new(f"{col.name} Label", curve)
    label.location = ((lo.x + hi.x) / 2, lo.y - 0.05, hi.z + 0.2)
    label.rotation_euler = (1.5708, 0.0, 0.0)
    label.color = WAYPOINT_COLORS.get(waypoint, WAYPOINT_COLORS["None"])
    col.objects.link(label)


STYLE_AUTO = "AUTO"
# id -> (label, unit mesh builder); new styles only need an entry here (+ an auto_style rule)
PLACEHOLDER_STYLES: dict[str, tuple[str, Callable]] = {
    "BOX": ("Box", _shape_box),
    "GATE": ("Gate", _shape_gate),
    "TREE": ("Tree", _shape_tree),
    "LIGHT": ("Light", _shape_light),
    "FX": ("Effect", _shape_fx),
}


_STYLE_ITEMS: list[tuple] = []     # kept alive for Blender (dynamic enum strings must not be freed)


def style_enum_items(self, context):
    if not _STYLE_ITEMS:
        _STYLE_ITEMS.append((STYLE_AUTO, "Auto", "Picked from the item (waypoint, tree, light, effect)"))
        _STYLE_ITEMS.extend((k, label, "") for k, (label, _) in PLACEHOLDER_STYLES.items())
    return _STYLE_ITEMS


# ---------------------------------------------------------------- real mesh (importer)

ROLE_REAL_MESH = "REAL_MESH"


def real_mesh_collection(col: bpy.types.Collection) -> bpy.types.Collection | None:
    return next((c for c in col.children if getattr(c, CollectionProp.MAP_ROLE, "") == ROLE_REAL_MESH), None)


_real_mesh_session = None     # ImportSession shared by the real meshes of one action (real_mesh_batch)


class real_mesh_batch:
    """with real_mesh_batch(): ... - real meshes imported inside share one ImportSession (materials created once,
    library materials appended once)"""

    def __enter__(self):
        global _real_mesh_session
        from ...importer.session import ImportSession
        from ..MaterialAssetsLibrary import library_batch
        self.outer = _real_mesh_session
        self.library = library_batch()
        self.library.__enter__()
        if self.outer is None:
            _real_mesh_session = ImportSession()
        return _real_mesh_session

    def __exit__(self, *exc):
        global _real_mesh_session
        if self.outer is None:
            _real_mesh_session = None
        self.library.__exit__(*exc)
        return False


def set_real_mesh(col: bpy.types.Collection, show: bool) -> list[str]:
    """show the imported item (importer, Item.Gbx -> Blender) instead of the placeholder; imported once, kept"""
    from ..Functions import get_game_doc_path_items
    warnings: list[str] = []
    real = real_mesh_collection(col)
    if show and real is None:
        if proxy_kind(col) != PROXY_ITEM_FILE:
            return ["Real meshes are only available for item files"]
        path = get_game_doc_path_items() + proxy_source(col)
        if not os.path.isfile(path):
            return [f"{path} not found"]
        real, warnings = _import_real_mesh(col, path)
        if real is None:
            return warnings
    if real is not None:
        for obj in real.all_objects:
            obj.hide_viewport = not show
    for obj in placeholder_objects(col):
        obj.hide_viewport = bool(show and real is not None)
    return warnings


def _import_real_mesh(col: bpy.types.Collection, path: str):
    scene = bpy.context.scene
    root = proxy_root(scene)
    layer = bpy.context.view_layer.layer_collection.children.get(root.name)
    was_excluded = bool(layer and layer.exclude)
    if layer is not None:
        layer.exclude = False                         # the glTF import needs a visible target
    try:
        with real_mesh_batch() as session:
            session.options.parent_collection = col
            result = session.import_file(path)
    finally:
        if layer is not None:
            layer.exclude = was_excluded
    if not result.ok:
        return None, [result.error or f"{os.path.basename(path)}: import failed"]
    real = result.collection
    setattr(real, CollectionProp.MAP_ROLE, ROLE_REAL_MESH)
    setattr(real, CollectionProp.IGNORE, True)
    return real, list(result.warnings)
