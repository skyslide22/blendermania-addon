"""Stadium mock-up (map setting "Stadium Mock-up"): a rough model of the Stadium around the map, never exported.

"Stadium Mock-up" in the map collection (flagged ignore, locked): the 48 x 48 block ground (one quad, a checker of
the blocks in its material; grass at map height 8 = Blender z 0 with the default map origin) and simple stands around
it. The ground quad sits GROUND_SINK below so it does not flicker with items / blocks standing on the ground; placing
items skips it (GROUND_MARK) and lands on the exact ground plane instead.
"""
from __future__ import annotations

import bpy
from mathutils import Vector

from ...properties.PropertyIdentifiers import CollectionProp
from ...ui import Colors
from .transforms import AXES_INV

ROLE_STADIUM = "STADIUM"
STADIUM_COLLECTION = "Stadium Mock-up"
BLOCKS = 48
BLOCK = 32.0
GROUND = 8.0                     # map height of the grass
STAND_DEPTH = 96.0
STAND_HEIGHT = 48.0
WALL_HEIGHT = 8.0
GROUND_SINK = 0.05
GROUND_MARK = "tm_map_ground"    # object custom property: placing ignores it (lands on z 0)
GROUND_COLOR = Colors.MAP_STADIUM_GROUND
GROUND_COLOR_2 = Colors.MAP_STADIUM_GROUND_2
STAND_COLOR = Colors.MAP_STADIUM_STANDS
CLIP_START = 0.1                 # view clipping while the stadium is shown (depth precision: end / start)
CLIP_END = 4000.0


def stadium_collection(map_col: bpy.types.Collection) -> bpy.types.Collection | None:
    return next((c for c in map_col.children if getattr(c, CollectionProp.MAP_ROLE, "") == ROLE_STADIUM), None)


def _material(name: str, color, checker=None) -> bpy.types.Material:
    """solid view colour + node tree for Material Preview / Rendered (EEVEE, Cycles); checker: second colour of a
    checker with one square per block (uv 0..1 over the ground)"""
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.diffuse_color = color
    mat.roughness = 0.9
    if mat.node_tree is None:
        mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.9
    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    if checker is None:
        bsdf.inputs["Base Color"].default_value = color
    else:
        tex = nodes.new("ShaderNodeTexChecker")
        tex.inputs["Scale"].default_value = BLOCKS
        tex.inputs["Color1"].default_value = color
        tex.inputs["Color2"].default_value = checker
        coords = nodes.new("ShaderNodeTexCoord")
        links.new(coords.outputs["UV"], tex.inputs["Vector"])
        links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    return mat


def _object(col, name: str, verts, faces, mat, wire: bool = False) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    mesh.materials.append(mat)
    obj = bpy.data.objects.new(name, mesh)
    obj.hide_select = True
    obj.show_wire = wire
    col.objects.link(obj)
    return obj


def _ground(to_blender):
    size, y = BLOCKS * BLOCK, GROUND - GROUND_SINK
    verts = [to_blender(0, y, 0), to_blender(size, y, 0), to_blender(size, y, size), to_blender(0, y, size)]
    return verts, [(3, 2, 1, 0)]       # normal up in Blender (map z is Blender -y)


def _stands(to_blender):
    """four sloped stands (wall, then rising outwards) and the corner blocks between them"""
    size = BLOCKS * BLOCK
    d, top, wall = STAND_DEPTH, GROUND + STAND_HEIGHT, GROUND + WALL_HEIGHT
    profile = [(0.0, GROUND), (0.0, wall), (d, top), (d, GROUND)]      # (outwards, height)
    sides = [  # point on the side at t along it, outward direction
        (lambda t, o, h: (t, h, -o)), (lambda t, o, h: (t, h, size + o)),
        (lambda t, o, h: (-o, h, t)), (lambda t, o, h: (size + o, h, t)),
    ]
    verts, faces = [], []
    for side in sides:
        base = len(verts)
        for t in (0.0, size):
            verts += [to_blender(*side(t, o, h)) for o, h in profile]
        # no end caps: they would lie in the faces of the corner blocks (flicker)
        faces += [(base + i, base + (i + 1) % 4, base + 4 + (i + 1) % 4, base + 4 + i) for i in range(4)]
    for cx, cz in ((-d, -d), (size, -d), (-d, size), (size, size)):
        base = len(verts)
        verts += [to_blender(cx + x * d, GROUND + y * STAND_HEIGHT, cz + z * d) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
        faces += [tuple(base + i for i in f) for f in
                  ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))]
    return verts, faces


def remove_stadium(map_col: bpy.types.Collection) -> None:
    col = stadium_collection(map_col)
    if col is None:
        return
    for obj in list(col.objects):
        mesh = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)
    bpy.data.collections.remove(col)


def build_stadium(map_col: bpy.types.Collection, origin_offset) -> bpy.types.Collection:
    remove_stadium(map_col)
    col = bpy.data.collections.new(STADIUM_COLLECTION)
    map_col.children.link(col)
    setattr(col, CollectionProp.MAP_ROLE, ROLE_STADIUM)
    setattr(col, CollectionProp.IGNORE, True)
    offset = Vector(origin_offset)

    def to_blender(x, y, z):
        return AXES_INV @ Vector((x, y, z)) - offset

    ground = _object(col, "Stadium Ground", *_ground(to_blender),
                     _material("BM Stadium Ground", GROUND_COLOR, checker=GROUND_COLOR_2))
    ground[GROUND_MARK] = True
    uv = ground.data.uv_layers.new(name="UVMap")
    for loop, co in zip(ground.data.loops, ((0, 1), (1, 1), (1, 0), (0, 0))):
        uv.data[loop.index].uv = co
    _object(col, "Stadium Stands", *_stands(to_blender), _material("BM Stadium Stands", STAND_COLOR))
    return col


def _extend_view_clipping() -> None:
    """3D views clip at 1000 m by default, the stadium is 1.7 km wide. The near clip goes up a bit with it: depth
    precision depends on end / start, 0.01 .. 4000 makes large faces flicker"""
    for screen in bpy.data.screens:
        for area in screen.areas:
            for space in area.spaces:
                if space.type == "VIEW_3D":
                    space.clip_end = CLIP_END
                    space.clip_start = max(space.clip_start, CLIP_START)


def set_stadium(map_col: bpy.types.Collection, show: bool) -> None:
    settings = getattr(map_col, CollectionProp.MAP_SETTINGS)
    if show:
        build_stadium(map_col, settings.origin_offset)
        _extend_view_clipping()
    else:
        remove_stadium(map_col)
