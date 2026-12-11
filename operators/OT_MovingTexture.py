"""Shader Editor: add the TM Moving Texture UV node group (moving group atlas cell, utils/MovingTexturePreview.py)."""

import bpy
from bpy.types import Operator

from ..utils import MovingTexturePreview as MT


class TM_OT_AddMovingTextureUV(Operator):
    bl_idname = "tm.add_moving_texture_uv"
    bl_label = "Moving Texture UV"
    bl_description = ("Add the TM Moving Texture UV node group: moving groups with a moving texture pick the atlas "
                      "cell in the Moving Parts preview. With an Image Texture node active it is inserted in front of it "
                      "(Own UV = its current UV, Mesh UV = UV map BaseMaterial) and the material is marked as "
                      "supporting the moving texture contract")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        space = context.space_data
        return (space is not None and space.type == "NODE_EDITOR" and space.tree_type == "ShaderNodeTree"
                and space.edit_tree is not None and space.edit_tree.library is None)

    def execute(self, context):
        space = context.space_data
        nt = space.edit_tree
        tex = nt.nodes.active
        for n in nt.nodes:
            n.select = False
        if tex is not None and tex.type == "TEX_IMAGE":
            vec = tex.inputs["Vector"]
            if vec.is_linked and MT.is_moving_texture_group_node(vec.links[0].from_node):
                self.report({"INFO"}, "This texture already uses TM Moving Texture UV")
                return {"CANCELLED"}
            uv = nt.nodes.new("ShaderNodeUVMap")
            uv.uv_map = "BaseMaterial"
            uv.location = (tex.location.x - 600, tex.location.y - 220)
            own = vec.links[0].from_socket if vec.is_linked else uv.outputs["UV"]
            node = MT.add_group_node(nt, uv.outputs["UV"], own, [vec], "TM Moving Texture UV",
                                     (tex.location.x - 300, tex.location.y))
            mat = space.id if isinstance(space.id, bpy.types.Material) else None
            if mat is not None and nt == mat.node_tree:
                mat[MT.CONTRACT_PROP] = MT.CONTRACT_VERSION
        else:
            node = MT.add_group_node(nt, None, None, [], "TM Moving Texture UV", tuple(space.cursor_location))
        node.select = True
        nt.nodes.active = node
        return {"FINISHED"}


class TM_OT_MovingTextureMakeLocal(Operator):
    bl_idname = "tm.moving_texture_make_local"
    bl_label = "Make Materials Local"
    bl_description = ("Replace the linked / packed library materials of this moving group with editable local copies, "
                      "so the Moving Parts preview can show its moving texture on them. The copies no longer follow "
                      "the library file")
    bl_options = {"REGISTER", "UNDO"}

    collection: bpy.props.StringProperty()

    def execute(self, context):
        col = bpy.data.collections.get(self.collection)
        if col is None:
            return {"CANCELLED"}
        count = MT.make_materials_local(MT.locked_materials(col))
        MT.refresh()
        self.report({"INFO"}, f"Made {count} material(s) local")
        return {"FINISHED"}


def draw_locked_materials(layout, col) -> None:
    """Moving Texture panel: warning for library materials the preview can't drive, with Make Local"""
    mats = MT.locked_materials(col)
    if not mats:
        return
    box = layout.box()
    box.alert = True
    c = box.column(align=True)
    c.label(text="Preview can't show the moving texture on linked/packed materials:", icon="ERROR")
    for mat in mats:
        c.label(text=mat.name, icon="LIBRARY_DATA_DIRECT")
    box.alert = False
    box.operator(TM_OT_MovingTextureMakeLocal.bl_idname, icon="FILE_BLEND").collection = col.name


def draw_add_menu(self, context):
    if getattr(context.space_data, "tree_type", "") == "ShaderNodeTree":
        self.layout.separator()
        self.layout.operator(TM_OT_AddMovingTextureUV.bl_idname, icon="UV")


classes = (TM_OT_AddMovingTextureUV, TM_OT_MovingTextureMakeLocal)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    if hasattr(bpy.types, "NODE_MT_add"):
        bpy.types.NODE_MT_add.append(draw_add_menu)


def unregister():
    if hasattr(bpy.types, "NODE_MT_add"):
        bpy.types.NODE_MT_add.remove(draw_add_menu)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
