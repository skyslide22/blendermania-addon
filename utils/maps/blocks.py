"""Map blocks as context (map import / Load Blocks): one mesh per block name in "Map Blocks" (flagged ignore, locked).

The map stores no block sizes (they are in the game's block infos), so every block is shown as one block unit
(32 x 8 x 32 m) at its grid cell; free blocks at their position and rotation. Grid: a block at coord (x, y, z) spans
x*32 .. +32, (y-8)*8 .. +8, z*32 .. +32 in map space (ground blocks are at y = 9).
"""
from __future__ import annotations

import bpy
from mathutils import Matrix, Vector

from ...properties.PropertyIdentifiers import CollectionProp
from ...ui import Colors
from .transforms import AXES_INV, ypr_to_rotation

ROLE_BLOCKS = "BLOCKS"
BLOCKS_COLLECTION = "Map Blocks"
UNIT = (32.0, 8.0, 32.0)
Y_OFFSET = 8
COLOR = Colors.MAP_BLOCK

_CORNERS = [(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
_FACES = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]


def short_name(name: str) -> str:
    """'Stadium\\GrassRemover.Block.Gbx_CustomBlock' -> 'GrassRemover'"""
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    return name.split(".Block.Gbx", 1)[0]


def is_skipped(name: str) -> bool:
    low = name.lower()
    return low == "grass" or "grassremover" in low


def block_corners(block: dict, origin_offset) -> list[Vector]:
    """the 8 corners of the block unit in Blender space"""
    if block.get("IsFree") and block.get("Position"):
        rot = ypr_to_rotation(*(block.get("YawPitchRoll") or (0, 0, 0)))
        corner = Vector(block["Position"])
    else:
        x, y, z = block["Coord"]
        rot = Matrix.Identity(3)
        corner = Vector((x * UNIT[0], (y - Y_OFFSET) * UNIT[1], z * UNIT[2]))
    offset = Vector(origin_offset)
    return [AXES_INV @ (rot @ Vector((cx * UNIT[0], cy * UNIT[1], cz * UNIT[2])) + corner) - offset
            for cx, cy, cz in _CORNERS]


def blocks_collection(map_col: bpy.types.Collection) -> bpy.types.Collection | None:
    return next((c for c in map_col.children if getattr(c, CollectionProp.MAP_ROLE, "") == ROLE_BLOCKS), None)


def _material() -> bpy.types.Material:
    mat = bpy.data.materials.get("BM Block Context")
    if mat is None:
        mat = bpy.data.materials.new("BM Block Context")
        mat.diffuse_color = COLOR
    return mat


def build_block_context(map_col: bpy.types.Collection, blocks: list[dict], origin_offset) -> int:
    """(re)creates the block context of a map collection, returns the number of blocks shown"""
    col = blocks_collection(map_col)
    if col is not None:
        for obj in list(col.objects):
            mesh = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if mesh is not None and mesh.users == 0:
                bpy.data.meshes.remove(mesh)
    else:
        col = bpy.data.collections.new(BLOCKS_COLLECTION)
        map_col.children.link(col)
        setattr(col, CollectionProp.MAP_ROLE, ROLE_BLOCKS)
        setattr(col, CollectionProp.IGNORE, True)

    groups: dict[str, list[dict]] = {}
    for b in blocks:
        if not is_skipped(b["Name"]):
            groups.setdefault(short_name(b["Name"]), []).append(b)

    count = 0
    mat = _material()
    for name, group in sorted(groups.items()):
        verts, faces = [], []
        for b in group:
            base = len(verts)
            verts += block_corners(b, origin_offset)
            faces += [tuple(base + i for i in f) for f in _FACES]
        mesh = bpy.data.meshes.new(f"Block {name}")
        mesh.from_pydata(verts, [], faces)
        mesh.update()
        mesh.materials.append(mat)
        obj = bpy.data.objects.new(f"{name} ({len(group)})", mesh)
        obj.show_wire = True
        obj.hide_select = True
        col.objects.link(obj)
        count += len(group)
    return count
