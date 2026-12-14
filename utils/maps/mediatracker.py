"""MediaTracker clips in the map collection: trigger cells as objects.

"MediaTracker" (flagged ignore, never placed) holds one collection per clip group with triggers ("In Game", "End Race";
Intro / Podium / Ambiance are single clips without triggers), each holds one collection per clip (tm_map_clip = clip
name, tm_map_clip_group = group); each object in it is one trigger cell. Cells are 1/3 block in x and z (32/3 m) and
one block unit high (8 m), on the block grid (cell (x, y, z) spans x*32/3 .. +32/3, (y-8)*8 .. +8, z*32/3 .. +32/3 in
map space). Move / duplicate / delete cells in Blender; the map export writes the cells of every clip collection
(clips are created in the game editor, the export matches them by group + name; deleting a clip collection leaves that
clip untouched). Files from before the groups have the clip collections directly in "MediaTracker": In Game.

View (map settings): show_clips off unlinks "MediaTracker" from the map (viewport + outliner), the settings'
`mediatracker` pointer keeps it; clip_group hides the other groups (collection hide_viewport); clips_wireframe sets
the cells' display type. Hidden clips are still exported.
"""
from __future__ import annotations

import bpy
from mathutils import Vector

from ...properties.PropertyIdentifiers import CollectionProp
from ...ui import Colors
from ..FunctionsV2 import fresh_world_matrix
from .transforms import AXES, AXES_INV

ROLE_MEDIATRACKER = "MEDIATRACKER"
ROLE_CLIP_GROUP = "CLIP_GROUP"
ROLE_CLIP = "CLIP"
MEDIATRACKER_COLLECTION = "MediaTracker"
GROUP_IN_GAME = "InGame"
GROUP_END_RACE = "EndRace"
GROUP_LABELS = {GROUP_IN_GAME: "In Game", GROUP_END_RACE: "End Race"}
CELL_XZ = 32.0 / 3.0
CELL_Y = 8.0
Y_OFFSET = 8
CELL_MESH = "BM Trigger Cell"
COLOR = Colors.MAP_MEDIATRACKER


def _role(col) -> str:
    return getattr(col, CollectionProp.MAP_ROLE, "")


def mediatracker_collection(map_col: bpy.types.Collection) -> bpy.types.Collection | None:
    """the map's MediaTracker collection, linked (shown) or kept by the settings (hidden)"""
    linked = next((c for c in map_col.children if _role(c) == ROLE_MEDIATRACKER), None)
    if linked is not None:
        return linked
    kept = getattr(map_col, CollectionProp.MAP_SETTINGS).mediatracker
    return kept if kept is not None and _role(kept) == ROLE_MEDIATRACKER else None


def group_collections(mt: bpy.types.Collection) -> list[bpy.types.Collection]:
    return [c for c in mt.children if _role(c) == ROLE_CLIP_GROUP]


def group_collection(mt: bpy.types.Collection, group: str, create: bool = False) -> bpy.types.Collection | None:
    col = next((c for c in group_collections(mt) if getattr(c, CollectionProp.MAP_CLIP_GROUP, "") == group), None)
    if col is None and create:
        col = bpy.data.collections.new(GROUP_LABELS.get(group, group))
        mt.children.link(col)
        setattr(col, CollectionProp.MAP_ROLE, ROLE_CLIP_GROUP)
        setattr(col, CollectionProp.MAP_CLIP_GROUP, group)
    return col


def clip_group_of(clip_col: bpy.types.Collection) -> str:
    return getattr(clip_col, CollectionProp.MAP_CLIP_GROUP, "") or GROUP_IN_GAME


def clip_collections(map_col: bpy.types.Collection) -> list[bpy.types.Collection]:
    mt = mediatracker_collection(map_col)
    if mt is None:
        return []
    result = [c for c in mt.children if _role(c) == ROLE_CLIP]          # before the groups: In Game
    for group in group_collections(mt):
        result += [c for c in group.children if _role(c) == ROLE_CLIP]
    return result


def clip_of_object(obj: bpy.types.Object) -> str | None:
    """clip name of a trigger cell object"""
    col = clip_collection_of_object(obj)
    return (getattr(col, CollectionProp.MAP_CLIP, "") or col.name) if col is not None else None


def clip_collection_of_object(obj: bpy.types.Object) -> bpy.types.Collection | None:
    return next((c for c in obj.users_collection if _role(c) == ROLE_CLIP), None)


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


def new_cell(clip_col: bpy.types.Collection, coord, origin_offset, wireframe: bool = True) -> bpy.types.Object:
    obj = bpy.data.objects.new(f"{getattr(clip_col, CollectionProp.MAP_CLIP, '') or clip_col.name} Cell", _cell_mesh())
    obj.location = cell_location(coord, origin_offset)
    obj.display_type = "WIRE" if wireframe else "SOLID"
    obj.show_in_front = True
    obj.lock_rotation = (True, True, True)
    obj.lock_scale = (True, True, True)
    clip_col.objects.link(obj)
    return obj


def _clear(mt: bpy.types.Collection) -> None:
    for col in list(mt.children_recursive):
        for obj in list(col.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
    for col in list(mt.children_recursive):
        bpy.data.collections.remove(col)


def load_clips(map_col: bpy.types.Collection, clips: list[dict], origin_offset) -> int:
    """(re)creates the MediaTracker collection from the clips of a map (read-map "Clips"), returns the number of
    cells"""
    settings = getattr(map_col, CollectionProp.MAP_SETTINGS)
    mt = mediatracker_collection(map_col)
    if mt is not None:
        _clear(mt)
    else:
        mt = bpy.data.collections.new(MEDIATRACKER_COLLECTION)
        map_col.children.link(mt)
        setattr(mt, CollectionProp.MAP_ROLE, ROLE_MEDIATRACKER)
        setattr(mt, CollectionProp.IGNORE, True)
    cells = 0
    for clip in clips:
        group = clip.get("Group") or GROUP_IN_GAME
        col = bpy.data.collections.new(clip["Name"] or "Clip")
        group_collection(mt, group, create=True).children.link(col)
        setattr(col, CollectionProp.MAP_ROLE, ROLE_CLIP)
        setattr(col, CollectionProp.MAP_CLIP, clip["Name"])
        setattr(col, CollectionProp.MAP_CLIP_GROUP, group)
        for coord in clip.get("Coords") or []:
            new_cell(col, coord, origin_offset, settings.clips_wireframe)
            cells += 1
    apply_clips_view(map_col)
    return cells


def apply_clips_view(map_col: bpy.types.Collection) -> None:
    """applies the map settings show_clips / clip_group / clips_wireframe to the MediaTracker collection"""
    settings = getattr(map_col, CollectionProp.MAP_SETTINGS)
    mt = mediatracker_collection(map_col)
    if mt is None:
        return
    if settings.mediatracker != mt:
        settings.mediatracker = mt                  # the pointer keeps it while it is unlinked
    linked = any(c == mt for c in map_col.children)
    if settings.show_clips and not linked:
        map_col.children.link(mt)
    elif not settings.show_clips and linked:
        if bpy.context.view_layer.objects.active in set(mt.all_objects):
            bpy.context.view_layer.objects.active = None
        map_col.children.unlink(mt)
    for group in group_collections(mt):
        group.hide_viewport = getattr(group, CollectionProp.MAP_CLIP_GROUP, "") != settings.clip_group
    for loose in (c for c in mt.children if _role(c) == ROLE_CLIP):   # before the groups: In Game
        loose.hide_viewport = settings.clip_group != GROUP_IN_GAME
    display = "WIRE" if settings.clips_wireframe else "SOLID"
    for obj in mt.all_objects:
        if obj.type == "MESH" and obj.display_type != display:
            obj.display_type = display


def clips_payload(map_col: bpy.types.Collection, origin_offset) -> list[dict] | None:
    """sync-map "Clips": trigger cells of every clip collection of every group, shown or not (None: no MediaTracker
    collection, clips untouched)"""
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
        payload.append({"Group": clip_group_of(col), "Name": getattr(col, CollectionProp.MAP_CLIP, "") or col.name,
                        "Coords": coords})
    return payload
