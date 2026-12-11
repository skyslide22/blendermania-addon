"""
Moving Texture preview of moving groups (kinematic ShaderTc TransSubTexture), part of the Moving Parts preview.

In game the moving group picks the atlas cell: TextureAnims is a loop of (TextureID, Duration ms); the atlas has
SubTexturesPerLine cells per row and SubTexturesPerColumn rows, counted from the bottom row (TopToBottom: from the
top row); a TextureID >= SubTextures shows the last texture. The mesh UVs cover the whole atlas, the shader shrinks
them to one cell: uv * (1/PerLine, 1/PerColumn) + cell offset (same convention as the library's atlas groups).

Animated library shaders (BigthirstyTM Material Assets Library) bring their own atlas animation: a node group with a
"UV" in/output and a "Manual Frame (-1 = timeline)" input, driven by the timeline and with the library's own grid.
The switch is the node group TM Moving Texture UV (ensure_node_group; inputs Mesh UV, Own UV, output UV): while an
object is inside a previewed moving group with a moving texture, the UV comes from the moving group's grid and cell,
else Own UV passes through. Materials that implement the contract themselves carry CONTRACT_PROP; for library
materials without it, wire_material inserts the group after their atlas groups. The cell is not a node value
(that would make every frame a material update, see UvAnimPreview): per object, the preview writes two hidden custom
props read by Attribute nodes (type Object), so one material can show different cells on different items:
  CELL_PROP  (offset u, offset v, 1 = active)    missing = (0, 0, 0) -> the library animation as before
  SCALE_PROP (1 / PerLine, 1 / PerColumn, 1)
Linked materials (Asset Browser with import method Link) can't get the nodes and keep the library animation.
"""
import bpy

from ..properties.PropertyIdentifiers import CollectionProp

CELL_PROP = "_tm_mt_cell"       # "_": hidden in the Custom Properties panel
SCALE_PROP = "_tm_mt_scale"
NODE_PREFIX = "GBX_MT"
_MANUAL_FRAME_INPUT = "Manual Frame (-1 = timeline)"

_written: dict[int, bpy.types.Object] = {}   # ob.as_pointer() -> object carrying the props


# ---------- game semantics (pure) ----------
def grid(col) -> tuple[int, int, int]:
    """(per line, per column, texture count) of the moving texture of col"""
    per_line = max(1, getattr(col, CollectionProp.KINEMATIC_MOVING_TEXTURE_PER_LINE))
    per_column = max(1, getattr(col, CollectionProp.KINEMATIC_MOVING_TEXTURE_PER_COLUMN))
    count = getattr(col, CollectionProp.KINEMATIC_MOVING_TEXTURE_NUM)
    return per_line, per_column, (count if count > 0 else per_line * per_column)


def texture_id_at(anims, t_ms: float) -> int:
    """TextureID shown at t_ms: the anims loop, each one for its duration (empty / zero length: the first cell)"""
    total = sum(max(0, d) for d, _ in anims)
    if total <= 0:
        return anims[0][1] if anims else 0
    t, cursor = t_ms % total, 0
    for dur, tex in anims:
        cursor += max(0, dur)
        if t < cursor:
            return tex
    return anims[-1][1]


def cell_uv(col, t_ms: float) -> tuple[float, float, float, float]:
    """(scale u, scale v, offset u, offset v) of the cell col shows at t_ms (Blender V up: row 0 = bottom)"""
    per_line, per_column, count = grid(col)
    anims = [(int(a.duration), int(a.textureIndex)) for a in getattr(col, CollectionProp.KINEMATIC_MOVING_TEXTURE_ANIMS)]
    phase = col.get("tm_phase", 0.0)              # map placement phase offset (utils/maps/phase.py)
    if phase:
        t_ms += phase * sum(max(0, d) for d, _ in anims)
    idx = min(max(texture_id_at(anims, t_ms), 0), count - 1)
    column, row = idx % per_line, (idx // per_line) % per_column
    if getattr(col, CollectionProp.KINEMATIC_MOVING_TEXTURE_TOP_TO_BOTTOM):
        row = per_column - 1 - row
    return 1.0 / per_line, 1.0 / per_column, column / per_line, row / per_column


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
_OLD_NODE_KINDS = ("Cell", "Scale", "Shrink", "Offset", "Active", "Mix")   # loose nodes of the first fallback draft


def _build_group(ng) -> None:
    """(re)build the contents of the TM Moving Texture UV group: Mesh UV, Own UV -> UV"""
    ng.nodes.clear()
    ng.interface.clear()
    ng.interface.new_socket("Mesh UV", in_out="INPUT", socket_type="NodeSocketVector",
                            description="Mesh UV covering the whole atlas (UV map BaseMaterial)")
    ng.interface.new_socket("Own UV", in_out="INPUT", socket_type="NodeSocketVector",
                            description="UV the material uses without a moving texture (its own animation)")
    ng.interface.new_socket("UV", in_out="OUTPUT", socket_type="NodeSocketVector",
                            description="Atlas UV: the moving group's cell while previewed, else Own UV")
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
    mix = node("ShaderNodeMix", "Switch", (200, 0))
    mix.data_type = "VECTOR"
    links.new(active.outputs["Z"], mix.inputs["Factor"])
    links.new(gin.outputs["Own UV"], mix.inputs[4])       # A (vector)
    links.new(offset.outputs[0], mix.inputs[5])           # B (vector)
    links.new(mix.outputs[1], gout.inputs["UV"])          # Result (vector)
    ng[CONTRACT_PROP] = CONTRACT_VERSION


def ensure_node_group():
    """the local TM Moving Texture UV group, created or brought up to date (a copy brought by a material library
    with the same name and contract version is used as it is)"""
    ng = next((g for g in bpy.data.node_groups
               if g.library is None and g.bl_idname == "ShaderNodeTree" and _base_group_name(g.name) == GROUP_NAME
               and int(g.get(CONTRACT_PROP, 0)) >= CONTRACT_VERSION), None)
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


def _atlas_groups(nt) -> list:
    """the library's atlas animation groups of a node tree"""
    return [n for n in nt.nodes
            if n.type == "GROUP" and n.node_tree is not None and _MANUAL_FRAME_INPUT in n.inputs
            and "UV" in n.inputs and "UV" in n.outputs]


def _implements_contract(mat) -> bool:
    return int(mat.get(CONTRACT_PROP, 0)) >= CONTRACT_VERSION


def needs_wiring(mat) -> bool:
    """fallback for library materials without the contract (local only: linked ones can't be edited)"""
    nt = mat.node_tree if mat is not None else None
    return bool(nt is not None and mat.library is None and not _implements_contract(mat)
                and any(f"{NODE_PREFIX}_{g.name}" not in nt.nodes for g in _atlas_groups(nt)))


def _remove_old_draft_nodes(nt, group) -> None:
    """first fallback draft: loose nodes + a Mix; its targets go back to the library group"""
    mix = nt.nodes.get(f"{NODE_PREFIX}_Mix_{group.name}")
    if mix is None:
        return
    for link in list(mix.outputs[1].links):
        nt.links.new(group.outputs["UV"], link.to_socket)
    for kind in _OLD_NODE_KINDS:
        old = nt.nodes.get(f"{NODE_PREFIX}_{kind}_{group.name}")
        if old is not None:
            nt.nodes.remove(old)


def wire_material(mat) -> bool:
    """fallback for library materials without the contract: a TM Moving Texture UV node after each library atlas group
    (idempotent); True if nodes were added"""
    if not needs_wiring(mat):
        return False
    nt = mat.node_tree
    for group in _atlas_groups(nt):
        name = f"{NODE_PREFIX}_{group.name}"
        if name in nt.nodes:
            continue
        _remove_old_draft_nodes(nt, group)
        targets = [link.to_socket for link in group.outputs["UV"].links]
        uv_in = group.inputs["UV"]
        if uv_in.is_linked:
            mesh_uv = uv_in.links[0].from_socket
        else:
            uv_node = nt.nodes.get(f"{NODE_PREFIX}_UV_{group.name}") or nt.nodes.new("ShaderNodeUVMap")
            uv_node.name = uv_node.label = f"{NODE_PREFIX}_UV_{group.name}"
            uv_node.location = (group.location.x - 200, group.location.y - 300)
            mesh_uv = uv_node.outputs["UV"]
        add_group_node(nt, mesh_uv, group.outputs["UV"], targets, name,
                       (group.location.x + 250, group.location.y))
    return True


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
                if slot.material is not None and needs_wiring(slot.material):
                    wire_material(slot.material)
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
