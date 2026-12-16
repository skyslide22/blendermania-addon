"""
Moving Texture preview of moving groups (kinematic ShaderTc TransSubTexture), part of the Moving Parts preview.

In game the moving group picks the atlas cell: TextureAnims is a loop of (TextureID, Duration ms); the atlas has
SubTexturesPerLine cells per row and SubTexturesPerColumn rows, counted from the bottom row (TopToBottom: from the
top row). The mesh UVs cover the whole atlas, the shader shrinks them to one cell: uv * (1/PerLine, 1/PerColumn) +
cell offset (same convention as the library's atlas groups).
SubTextures (in-game test 2026-12-15, Items/Claude/FlipbookNumTextures): a TextureID >= SubTextures shows
SubTextures - 1, 0 = no limit, it never changes the cell size; PerColumn 0 = SubTextures / PerLine. A cell past the
grid (row >= PerColumn) is blank in game. The addon no longer has a Num Textures field: the export writes
PerLine x PerColumn (grid), so every id inside the atlas shows its cell; the importer folds a smaller SubTextures into
the ids (fold_sub_textures). Blender can't blank the cell (the 4th texture repeats), so ids past the grid show the
wrapped cell in the preview and a warning in the panel (outside_atlas).

Which materials (in-game tests 2026-12-11): only materials on the shaders Tech3_Block_TDSN_CubeOut_DispIn and
..._DispIn_Parallax (MOVING_TEXTURE_SHADERS), whatever their own animation, and only their 4th texture (MulInside:
usually _I, the screen image on Ad/Warp screens; node tex_I, slot4_texture). D, R, N, H and _L stay. Custom materials
(NadeoImporter models) never take it. Some library materials bring their own atlas animation (a group with "UV"
in/output and a "Manual Frame (-1 = timeline)" input); the moving texture replaces it.
The switch is the node group TM Moving Texture UV (ensure_node_group; inputs Mesh UV, Own UV, output UV): while an
object is inside a previewed moving group with a moving texture, the UV comes from the moving group's grid and cell,
else Own UV passes through. Materials that implement the contract themselves carry CONTRACT_PROP; for library
materials without it, wire_material inserts the group in front of the 4th texture (Own UV = what fed it, Mesh UV =
UV map BaseMaterial: the material's own UV scale doesn't apply to the cell in game). unwire_material removes switches earlier versions put into materials on
other shaders (scroll groups). The cell is not a node value
(that would make every frame a material update, see UvAnimPreview): per object, the preview writes two hidden custom
props read by Attribute nodes (type Object), so one material can show different cells on different items:
  CELL_PROP  (offset u, offset v, 1 = active)    missing = (0, 0, 0) -> the library animation as before
  SCALE_PROP (1 / PerLine, 1 / PerColumn, 1)
Linked or packed library materials (Asset Browser import method Link / Pack) are wired too: Python may edit them in
memory (tested 5.3). Linked ones are read from the library again on load (the switch is gone, apply adds it again);
packed ones are saved with the switch but not with its local group (a packed ID can't point to local data): the node
comes back without sockets and the texture without its UV. repair_material (load_post: repair_all, and before
wiring) removes such nodes and links the texture to what fed it before (OWN_UV_PROP, recorded on the switch).
"""
import bpy

from ..properties.PropertyIdentifiers import CollectionProp

CELL_PROP = "_tm_mt_cell"       # "_": hidden in the Custom Properties panel
SCALE_PROP = "_tm_mt_scale"
NODE_PREFIX = "GBX_MT"
OWN_UV_PROP = "tm_own_uv"       # switch node prop: [node name, socket identifier] that fed the texture before, [] = none

_written: dict[int, bpy.types.Object] = {}   # ob.as_pointer() -> object carrying the props


# ---------- game semantics (pure) ----------
def grid(col) -> tuple[int, int, int]:
    """(per line, per column, texture count) of the flipbook of col; the count is the whole grid (what the export
    writes as SubTextures)"""
    per_line = max(1, getattr(col, CollectionProp.KINEMATIC_MOVING_TEXTURE_PER_LINE))
    per_column = max(1, getattr(col, CollectionProp.KINEMATIC_MOVING_TEXTURE_PER_COLUMN))
    return per_line, per_column, per_line * per_column


def outside_atlas(col, idx: int) -> bool:
    """texture id idx is past the grid: blank in game"""
    return idx >= grid(col)[2]


def fold_sub_textures(sub_textures: int, per_line: int, per_column: int, ids: list[int]) -> tuple[int, list[int]]:
    """(per column, ids) that look the same in game with SubTextures = per line x per column as the imported
    SubTextures did: PerColumn 0 came from SubTextures / PerLine (rounded up, untested for non-multiples), ids at or
    above SubTextures showed SubTextures - 1"""
    per_line = max(1, per_line)
    if per_column <= 0:
        per_column = max(1, -(-sub_textures // per_line)) if sub_textures > 0 else 1
    if sub_textures > 0:
        ids = [min(i, sub_textures - 1) for i in ids]
    return per_column, ids


def anim_index_at(anims, t_ms: float) -> int:
    """index of the anim (duration, TextureID) playing at t_ms: the anims loop, each one for its duration
    (empty: -1, zero length: the first one)"""
    total = sum(max(0, d) for d, _ in anims)
    if total <= 0:
        return 0 if anims else -1
    t, cursor = t_ms % total, 0
    for i, (dur, _tex) in enumerate(anims):
        cursor += max(0, dur)
        if t < cursor:
            return i
    return len(anims) - 1


def texture_id_at(anims, t_ms: float) -> int:
    """TextureID shown at t_ms (no anims: the first cell)"""
    i = anim_index_at(anims, t_ms)
    return anims[i][1] if i >= 0 else 0


def _anims(col) -> list[tuple[int, int]]:
    return [(int(a.duration), int(a.textureIndex)) for a in getattr(col, CollectionProp.KINEMATIC_MOVING_TEXTURE_ANIMS)]


def _phased(col, anims, t_ms: float) -> float:
    phase = col.get("tm_phase", 0.0)              # map placement phase offset (utils/maps/phase.py)
    return t_ms + phase * sum(max(0, d) for d, _ in anims) if phase else t_ms


def cell_of_index(col, idx: int) -> tuple[float, float, float, float]:
    """(scale u, scale v, offset u, offset v) of atlas cell idx (Blender V up: row 0 = bottom, TopToBottom counts
    from the top row; ids past the grid wrap to the first row: blank in game, see outside_atlas)"""
    per_line, per_column, _count = grid(col)
    idx = max(idx, 0)
    column, row = idx % per_line, (idx // per_line) % per_column
    if getattr(col, CollectionProp.KINEMATIC_MOVING_TEXTURE_TOP_TO_BOTTOM):
        row = per_column - 1 - row
    return 1.0 / per_line, 1.0 / per_column, column / per_line, row / per_column


def current_texture_id(col, t_ms: float) -> int:
    anims = _anims(col)
    return texture_id_at(anims, _phased(col, anims, t_ms))


def cell_uv(col, t_ms: float) -> tuple[float, float, float, float]:
    """(scale u, scale v, offset u, offset v) of the cell col shows at t_ms"""
    return cell_of_index(col, current_texture_id(col, t_ms))


def active_anim(col, scene=None):
    """(index, progress 0..1) of the moving texture anim the Moving Parts preview shows for col right now; None while
    the preview is off, col is outside its scope or has no (enabled) moving texture"""
    from .Animations import collection_in_scope, scope_collection, current_time_ms
    scene = scene or bpy.context.scene
    if scene is None or not getattr(scene, "tm_preview_enabled", False) or not has_moving_texture(col):
        return None
    if not collection_in_scope(col, scope_collection(scene)):
        return None
    anims = _anims(col)
    t_ms = _phased(col, anims, current_time_ms(scene))
    i = anim_index_at(anims, t_ms)
    if i < 0:
        return None
    total = sum(max(0, d) for d, _ in anims)
    start = sum(max(0, d) for d, _ in anims[:i])
    dur = max(0, anims[i][0])
    return i, (min(1.0, ((t_ms % total) - start) / dur) if total > 0 and dur > 0 else 1.0)


def has_moving_texture(col) -> bool:
    return bool(getattr(col, CollectionProp.MOVING_GROUP) and getattr(col, CollectionProp.KINEMATIC_HAS_MOVING_TEXTURE))


def _own_objects(col) -> set:
    """objects of col, without those of moving groups nested in it (they have their own moving texture or none)"""
    objs = set(col.all_objects)
    for child in col.children_recursive:
        if getattr(child, CollectionProp.MOVING_GROUP):
            objs.difference_update(child.all_objects)
    return objs


# ---------- shader nodes ----------
GROUP_NAME = "TM Moving Texture UV"
CONTRACT_PROP = "tm_moving_texture_contract"   # material / node group prop: contract version it implements
CONTRACT_VERSION = 1
MOVING_TEXTURE_SHADERS = ("Tech3_Block_TDSN_CubeOut_DispIn", "Tech3_Block_TDSN_CubeOut_DispIn_Parallax")
MESH_UV_MAP = "BaseMaterial"                 # the cell covers this UV map 0..1
TAKES_INPUT = "Takes Flipbook"               # group input: 0 = the material doesn't take the flipbook in game (still)
_MAP_SHADER_KEY = "TDSN_CubeOut_DispIn"        # Textures key in materials-map-trackmania2020 (both shaders)


def _build_group(ng) -> None:
    """(re)build the contents of the TM Moving Texture UV group: Mesh UV, Own UV -> UV"""
    ng.nodes.clear()
    # sockets that exist stay (their identifiers keep the links of the nodes using the group), missing ones are added
    have = {(getattr(i, "in_out", ""), i.name) for i in ng.interface.items_tree if getattr(i, "item_type", "") == "SOCKET"}

    def socket(name, in_out, kind, description):
        if (in_out, name) not in have:
            return ng.interface.new_socket(name, in_out=in_out, socket_type=kind, description=description)
        return None

    socket("Mesh UV", "INPUT", "NodeSocketVector", "Mesh UV covering the whole atlas (UV map BaseMaterial)")
    socket("Own UV", "INPUT", "NodeSocketVector", "UV the material uses without a moving texture (its own animation)")
    takes = socket(TAKES_INPUT, "INPUT", "NodeSocketFloat",
                   "1 = the material takes the flipbook in game; set by the preview (0 for materials the game "
                   "doesn't animate: they stay still)")
    if takes is not None:
        takes.default_value, takes.min_value, takes.max_value = 1.0, 0.0, 1.0
    socket("UV", "OUTPUT", "NodeSocketVector", "Atlas UV: the moving group's cell while previewed, else Own UV")
    nodes, links = ng.nodes, ng.links

    def node(kind, name, location):
        n = nodes.new(kind)
        n.name = n.label = name
        n.location = location
        return n

    gin = node("NodeGroupInput", "Input", (-700, 0))
    gout = node("NodeGroupOutput", "Output", (500, 0))
    cell = node("ShaderNodeAttribute", "Cell", (-700, -250))
    cell.attribute_type, cell.attribute_name = "OBJECT", CELL_PROP
    scale = node("ShaderNodeAttribute", "Scale", (-700, -450))
    scale.attribute_type, scale.attribute_name = "OBJECT", SCALE_PROP
    shrink = node("ShaderNodeVectorMath", "Shrink to cell", (-400, -200))
    shrink.operation = "MULTIPLY"
    links.new(gin.outputs["Mesh UV"], shrink.inputs[0])
    links.new(scale.outputs["Vector"], shrink.inputs[1])
    offset = node("ShaderNodeVectorMath", "Cell UV", (-200, -200))
    offset.operation = "ADD"
    links.new(shrink.outputs[0], offset.inputs[0])
    links.new(cell.outputs["Vector"], offset.inputs[1])
    active = node("ShaderNodeSeparateXYZ", "Active", (-400, -400))
    links.new(cell.outputs["Vector"], active.inputs[0])
    gate = node("ShaderNodeMath", "Takes flipbook", (-200, -400))
    gate.operation = "MULTIPLY"
    links.new(active.outputs["Z"], gate.inputs[0])
    links.new(gin.outputs[TAKES_INPUT], gate.inputs[1])
    mix = node("ShaderNodeMix", "Switch", (200, 0))
    mix.data_type = "VECTOR"
    links.new(gate.outputs[0], mix.inputs["Factor"])
    links.new(gin.outputs["Own UV"], mix.inputs[4])       # A (vector)
    links.new(offset.outputs[0], mix.inputs[5])           # B (vector)
    links.new(mix.outputs[1], gout.inputs["UV"])          # Result (vector)
    ng[CONTRACT_PROP] = CONTRACT_VERSION


def _has_takes_input(ng) -> bool:
    return any(getattr(i, "in_out", "") == "INPUT" and i.name == TAKES_INPUT for i in ng.interface.items_tree)


def ensure_node_group():
    """the local TM Moving Texture UV group, created or brought up to date (a copy brought by a material library
    with the same name and contract version is used as it is, once it has the Takes Flipbook input)"""
    ng = next((g for g in bpy.data.node_groups
               if g.library is None and g.bl_idname == "ShaderNodeTree" and _base_group_name(g.name) == GROUP_NAME
               and int(g.get(CONTRACT_PROP, 0)) >= CONTRACT_VERSION and _has_takes_input(g)), None)
    if ng is not None:
        return ng
    ng = next((g for g in bpy.data.node_groups
               if g.library is None and g.bl_idname == "ShaderNodeTree" and g.name == GROUP_NAME), None)
    if ng is None:
        ng = bpy.data.node_groups.new(GROUP_NAME, "ShaderNodeTree")
    _build_group(ng)        # new, or an outdated copy: rebuilt in place, its users keep it
    return ng


def _base_group_name(name: str) -> str:
    base, _, suffix = name.rpartition(".")
    return base if base and suffix.isdigit() else name


def is_moving_texture_group_node(node) -> bool:
    return node.type == "GROUP" and node.node_tree is not None and _base_group_name(node.node_tree.name) == GROUP_NAME


def add_group_node(nt, mesh_uv, own_uv, targets, name: str, location):
    """a TM Moving Texture UV node fed by mesh_uv / own_uv (sockets or None), its UV linked to targets"""
    node = nt.nodes.new("ShaderNodeGroup")
    node.node_tree = ensure_node_group()
    node.name = name
    node.label = GROUP_NAME
    node.location = location
    if mesh_uv is not None:
        nt.links.new(mesh_uv, node.inputs["Mesh UV"])
    if own_uv is not None:
        nt.links.new(own_uv, node.inputs["Own UV"])
    for socket in targets:
        nt.links.new(node.outputs["UV"], socket)
    return node


def material_shader(mat) -> str:
    """game shader of a library material ("" if unknown): recorded by the BigthirstyTM library (tm_exact_shader_resource,
    tm_vista_shader on the InWorld variants), else from the addon's material map by the material's link"""
    res = (mat.get("tm_exact_shader_resource") or mat.get("tm_vista_shader")) if mat is not None else None   # vista: InWorld variants
    if res:
        name = str(res).replace("\\", "/").rsplit("/", 1)[-1]
        return name[:-len(".Shader.Gbx")] if name.lower().endswith(".shader.gbx") else name
    from .Constants import MATERIALS_MAP_TM2020
    entry = MATERIALS_MAP_TM2020.get(getattr(mat, "link", "") or "")
    if entry and _MAP_SHADER_KEY in entry.get("Textures", {}):
        return MOVING_TEXTURE_SHADERS[0]        # the map doesn't tell DispIn from DispIn_Parallax: both take it
    return ""


def takes_moving_texture(mat) -> bool:
    """in game a moving group's moving texture only changes materials on these shaders (tested 2026-12-11); never
    the addon's Custom Materials (NadeoImporter models)"""
    props = getattr(mat, "tm_asset_properties", None)
    if props is not None and getattr(props, "asset_type", "") == "CUSTOMMATERIAL":
        return False
    return material_shader(mat) in MOVING_TEXTURE_SHADERS


def slot4_texture(nt):
    """Image Texture node of the shader's 4th texture (MulInside: _I, or the screen image of Ad/Warp screens), the only
    texture a moving texture moves: tex_I in library and addon materials, "... MulInside" in the InWorld variants"""
    node = nt.nodes.get("tex_I") if nt is not None else None
    if node is not None and node.type == "TEX_IMAGE":
        return node
    for node in nt.nodes if nt is not None else ():
        if node.type == "TEX_IMAGE" and ("MulInside" in node.name or "MulInside" in node.label):
            return node
    return None


def _implements_contract(mat) -> bool:
    return int(mat.get(CONTRACT_PROP, 0)) >= CONTRACT_VERSION


def _fed_by_switch(tex) -> bool:
    vec = tex.inputs["Vector"]
    return vec.is_linked and is_moving_texture_group_node(vec.links[0].from_node)


def _wants_switch(mat) -> bool:
    nt = mat.node_tree if mat is not None else None
    if nt is None or _implements_contract(mat) or not takes_moving_texture(mat):
        return False
    tex = slot4_texture(nt)
    return tex is not None and not _fed_by_switch(tex)


def _is_base_uv(socket) -> bool:
    return socket is not None and socket.node.type == "UVMAP" and socket.node.uv_map == MESH_UV_MAP


def _stale_switch(mat):
    """a switch this fallback added whose Mesh UV isn't the plain UV map (earlier versions fed it the material's scaled
    UV); None if there is none"""
    nt = mat.node_tree if mat is not None else None
    tex = slot4_texture(nt) if nt is not None and not _implements_contract(mat) else None
    if tex is None or not _fed_by_switch(tex):
        return None
    node = tex.inputs["Vector"].links[0].from_node
    mesh = node.inputs["Mesh UV"]
    if not node.name.startswith(NODE_PREFIX) or (mesh.is_linked and _is_base_uv(mesh.links[0].from_socket)):
        return None
    return node


def needs_wiring(mat) -> bool:
    """fallback for library materials without the contract (local, linked or packed: see the module doc)"""
    return bool(mat is not None and (_wants_switch(mat) or _stale_switch(mat) is not None))


def repair_material(mat) -> bool:
    """switch nodes whose group got lost (packed material saved with the switch): removed, the texture gets the UV it
    had before the switch back. True if something was repaired."""
    nt = mat.node_tree if mat is not None else None
    if nt is None:
        return False
    broken = [n for n in nt.nodes if n.type == "GROUP" and n.node_tree is None and n.name.startswith(NODE_PREFIX)]
    if not broken:
        return False
    tex = slot4_texture(nt)
    for node in broken:
        own = list(node.get(OWN_UV_PROP, ()))
        src = nt.nodes.get(own[0]) if len(own) == 2 else None
        socket = next((o for o in src.outputs if o.identifier == own[1]), None) if src is not None else None
        nt.nodes.remove(node)
        if socket is not None and tex is not None and not tex.inputs["Vector"].is_linked:
            nt.links.new(socket, tex.inputs["Vector"])
    for node in [n for n in nt.nodes if n.name.startswith(f"{NODE_PREFIX}_UV_")]:
        if not any(o.is_linked for o in node.outputs):
            nt.nodes.remove(node)
    return True


def repair_all() -> int:
    """load_post: repair the packed library materials of the file"""
    return sum(1 for mat in bpy.data.materials if mat.library is not None and repair_material(mat))


def _switch_nodes(mat) -> list:
    nt = mat.node_tree if mat is not None else None
    return [n for n in nt.nodes if is_moving_texture_group_node(n)] if nt is not None else []


def _use_current_group(nt, node) -> None:
    """a switch node on a copy of the group without the Takes Flipbook input (earlier versions, library copies):
    moved to the current group, links kept by socket name"""
    ins = {s.name: [l.from_socket for l in s.links] for s in node.inputs}
    outs = {s.name: [l.to_socket for l in s.links] for s in node.outputs}
    node.node_tree = ensure_node_group()
    for name, sources in ins.items():
        for src in sources:
            if name in node.inputs:
                nt.links.new(src, node.inputs[name])
    for name, targets in outs.items():
        for dst in targets:
            if name in node.outputs:
                nt.links.new(node.outputs[name], dst)


def sync_takes_flipbook(mat) -> None:
    """the switch nodes get Takes Flipbook = 1 / 0 by whether the game animates the material, so the preview leaves
    materials still that the game doesn't change (only written when it changes)"""
    if mat is None:
        return
    value = 1.0 if takes_moving_texture(mat) else 0.0
    for node in _switch_nodes(mat):
        if TAKES_INPUT not in node.inputs:
            _use_current_group(mat.node_tree, node)
        sock = node.inputs.get(TAKES_INPUT)
        if sock is not None and sock.default_value != value:
            sock.default_value = value


def unsupported_materials(col) -> list:
    """materials on the objects of moving group col that the game doesn't animate with the flipbook (everything but
    the screen texture of DispIn materials, Custom materials never): they stay still, in game and in the preview"""
    mats = {}
    for ob in _own_objects(col):
        if ob.type != "MESH":
            continue
        for slot in ob.material_slots:
            if slot.material is not None and not takes_moving_texture(slot.material):
                mats[slot.material.as_pointer()] = slot.material
    return sorted(mats.values(), key=lambda m: m.name)


def _base_uv_socket(nt, tex):
    """UV map BaseMaterial node of the switch in front of tex (created once)"""
    uv_node = nt.nodes.get(f"{NODE_PREFIX}_UV_{tex.name}") or nt.nodes.new("ShaderNodeUVMap")
    uv_node.name = uv_node.label = f"{NODE_PREFIX}_UV_{tex.name}"
    uv_node.uv_map = MESH_UV_MAP
    uv_node.location = (tex.location.x - 500, tex.location.y - 250)
    return uv_node.outputs["UV"]


def wire_material(mat) -> bool:
    """fallback for library materials without the contract: a TM Moving Texture UV node in front of the 4th texture
    (idempotent); True if nodes were added or fixed. Own UV = what fed it (the library's atlas group or its UVs);
    Mesh UV = UV map BaseMaterial: in game the cell covers the mesh UV 0..1 and the material's own UV scale doesn't
    apply while the moving texture is active (tested 2026-12-11, MT_17_UvScale)."""
    repaired = repair_material(mat)
    if not needs_wiring(mat):
        return repaired
    nt = mat.node_tree
    tex = slot4_texture(nt)
    stale = _stale_switch(mat)
    if stale is not None:           # wired by an earlier version: only the Mesh UV changes
        nt.links.new(_base_uv_socket(nt, tex), stale.inputs["Mesh UV"])
        return True
    vec = tex.inputs["Vector"]
    src = vec.links[0].from_socket if vec.is_linked else None
    mesh_uv = _base_uv_socket(nt, tex)
    node = add_group_node(nt, mesh_uv, src if src is not None else mesh_uv, [vec], f"{NODE_PREFIX}_{tex.name}",
                          (tex.location.x - 250, tex.location.y))
    node[OWN_UV_PROP] = [src.node.name, src.identifier] if src is not None else []
    return True


def unwire_material(mat) -> bool:
    """removes switches the addon added to a material whose shader doesn't take a moving texture (earlier versions
    matched any atlas group, e.g. scroll groups, and wired every Custom Material texture); their targets get Own UV
    back. True if something was removed."""
    nt = mat.node_tree if mat is not None else None
    if nt is None or takes_moving_texture(mat):
        return False
    ours = [n for n in nt.nodes if n.name.startswith((NODE_PREFIX, "GBX_CM_")) and is_moving_texture_group_node(n)]
    for node in ours:
        own = node.inputs["Own UV"].links[0].from_socket if node.inputs["Own UV"].is_linked else None
        for link in list(node.outputs["UV"].links):
            if own is not None:
                nt.links.new(own, link.to_socket)
            else:
                nt.links.remove(link)
        nt.nodes.remove(node)
    for node in [n for n in nt.nodes if n.name.startswith(f"{NODE_PREFIX}_UV_")]:
        if not any(o.is_linked for o in node.outputs):
            nt.nodes.remove(node)
    return bool(ours)


# ---------- per object props ----------
def _set_props(ob, cell, scale) -> None:
    if tuple(ob.get(CELL_PROP, ())) != cell or tuple(ob.get(SCALE_PROP, ())) != scale:
        ob[CELL_PROP] = cell
        ob[SCALE_PROP] = scale
        ob.update_tag()


def _clear_props(ob) -> None:
    try:
        if CELL_PROP in ob or SCALE_PROP in ob:
            ob.pop(CELL_PROP, None)
            ob.pop(SCALE_PROP, None)
            ob.update_tag()
    except ReferenceError:
        pass


def apply(cols, t_ms: float) -> None:
    """write the cells of the previewed moving groups (cols) at t_ms onto their objects; others lose the props"""
    seen = {}
    for col in cols:
        if not has_moving_texture(col):
            continue
        su, sv, ou, ov = cell_uv(col, t_ms)
        cell, scale = (float(ou), float(ov), 1.0), (float(su), float(sv), 1.0)
        for ob in _own_objects(col):
            if ob.type != "MESH":
                continue
            for slot in ob.material_slots:
                if slot.material is not None:
                    wire_material(slot.material) or unwire_material(slot.material)
                    sync_takes_flipbook(slot.material)
            _set_props(ob, cell, scale)
            seen[ob.as_pointer()] = ob
    for key, ob in list(_written.items()):
        if key not in seen:
            _clear_props(ob)
    _written.clear()
    _written.update(seen)


def refresh(self=None, context=None) -> None:
    """update= callback of the moving texture settings: show the change without moving the clock"""
    scene = bpy.context.scene
    if scene is not None and getattr(scene, "tm_preview_enabled", False):
        from .Animations import apply_preview
        apply_preview(scene)


def clear_all() -> None:
    """preview off / file loaded with the preview off: back to the library animation"""
    _written.clear()
    for ob in bpy.data.objects:
        if ob.library is None:
            _clear_props(ob)
