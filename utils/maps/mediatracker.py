"""MediaTracker in-game clips in the map collection: trigger cells as objects.

"MediaTracker" (flagged ignore, never placed) holds one collection per clip (tm_map_clip = clip name); each object in
it is one trigger cell. Cells are 1/3 block in x and z (32/3 m) and one block unit high (8 m), on the block grid
(cell (x, y, z) spans x*32/3 .. +32/3, (y-8)*8 .. +8, z*32/3 .. +32/3 in map space). Move / duplicate / delete cells
in Blender; the map export writes the cells of every clip collection (clips are created in the game editor, the
export matches them by name; deleting a clip collection leaves that clip untouched).
"""
from __future__ import annotations

import bpy
from mathutils import Vector

from ...properties.PropertyIdentifiers import CollectionProp
from ...ui import Colors
from ..FunctionsV2 import fresh_world_matrix
from .transforms import AXES, AXES_INV

ROLE_MEDIATRACKER = "MEDIATRACKER"
ROLE_CLIP = "CLIP"
MEDIATRACKER_COLLECTION = "MediaTracker"
CELL_XZ = 32.0 / 3.0
CELL_Y = 8.0
Y_OFFSET = 8
CELL_MESH = "BM Trigger Cell"
COLOR = Colors.MAP_MEDIATRACKER


def mediatracker_collection(map_col: bpy.types.Collection) -> bpy.types.Collection | None:
    return next((c for c in map_col.children if getattr(c, CollectionProp.MAP_ROLE, "") == ROLE_MEDIATRACKER), None)


def clip_collections(map_col: bpy.types.Collection) -> list[bpy.types.Collection]:
    mt = mediatracker_collection(map_col)
    return [c for c in mt.children if getattr(c, CollectionProp.MAP_ROLE, "") == ROLE_CLIP] if mt else []


def clip_of_object(obj: bpy.types.Object) -> str | None:
    """clip name of a trigger cell object"""
    for col in obj.users_collection:
        if getattr(col, CollectionProp.MAP_ROLE, "") == ROLE_CLIP:
            return getattr(col, CollectionProp.MAP_CLIP, "") or col.name
    return None


def cell_location(coord, origin_offset) -> Vector:
    """Blender location of a trigger cell object (its mesh spans +x, -y, +z from there)"""
    x, y, z = coord
    tm = Vector((x * CELL_XZ, (y - Y_OFFSET) * CELL_Y, z * CELL_XZ))
    return AXES_INV @ tm - Vector(origin_offset)


def cell_coord(location, origin_offset) -> list[int]:
    tm = AXES @ (Vector(location) + Vector(origin_offset))
    return [round(tm.x / CELL_XZ), round(tm.y / CELL_Y) + Y_OFFSET, round(tm.z / CELL_XZ)]


def _cell_mesh() -> bpy.types.Mesh:
    mesh = bpy.data.meshes.get(CELL_MESH)
    if mesh is None:
        s, h = CELL_XZ, CELL_Y
        verts = [(x * s, -y * s, z * h) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
        faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
        mesh = bpy.data.meshes.new(CELL_MESH)
        mesh.from_pydata(verts, [], faces)
        mesh.update()
        mat = bpy.data.materials.get("BM Trigger") or bpy.data.materials.new("BM Trigger")
        mat.diffuse_color = COLOR
        mesh.materials.append(mat)
    return mesh


def new_cell(clip_col: bpy.types.Collection, coord, origin_offset) -> bpy.types.Object:
    obj = bpy.data.objects.new(f"{getattr(clip_col, CollectionProp.MAP_CLIP, '') or clip_col.name} Cell", _cell_mesh())
    obj.location = cell_location(coord, origin_offset)
    obj.display_type = "WIRE"
    obj.show_in_front = True
    obj.lock_rotation = (True, True, True)
    obj.lock_scale = (True, True, True)
    clip_col.objects.link(obj)
    return obj


def load_clips(map_col: bpy.types.Collection, clips: list[dict], origin_offset) -> int:
    """(re)creates the MediaTracker collection from the clips of a map, returns the number of cells"""
    mt = mediatracker_collection(map_col)
    if mt is not None:
        for col in list(mt.children):
            for obj in list(col.objects):
                bpy.data.objects.remove(obj, do_unlink=True)
            bpy.data.collections.remove(col)
    else:
        mt = bpy.data.collections.new(MEDIATRACKER_COLLECTION)
        map_col.children.link(mt)
        setattr(mt, CollectionProp.MAP_ROLE, ROLE_MEDIATRACKER)
        setattr(mt, CollectionProp.IGNORE, True)
    cells = 0
    for clip in clips:
        col = bpy.data.collections.new(clip["Name"] or "Clip")
        mt.children.link(col)
        setattr(col, CollectionProp.MAP_ROLE, ROLE_CLIP)
        setattr(col, CollectionProp.MAP_CLIP, clip["Name"])
        for coord in clip.get("Coords") or []:
            new_cell(col, coord, origin_offset)
            cells += 1
    return cells


def clips_payload(map_col: bpy.types.Collection, origin_offset) -> list[dict] | None:
    """sync-map "Clips": trigger cells of every clip collection (None: no MediaTracker collection, clips untouched)"""
    if mediatracker_collection(map_col) is None:
        return None
    payload = []
    for col in clip_collections(map_col):
        coords, seen = [], set()
        for obj in col.all_objects:
            if obj.type != "MESH":
                continue
            c = tuple(cell_coord(fresh_world_matrix(obj).translation, origin_offset))
            if c not in seen:
                seen.add(c)
                coords.append(list(c))
        payload.append({"Name": getattr(col, CollectionProp.MAP_CLIP, "") or col.name, "Coords": coords})
    return payload
