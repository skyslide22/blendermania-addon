"""
Staged editing of asset settings (Custom Material, Texture Set, Bitmap), like the Update flow of linked materials:
the panels edit a copy (Scene.tm_asset_edit), the material only changes when "Update" is pressed.

- The copy is loaded for the material shown in the panel. Panels may not write data while drawing, so draw() only
  schedules the load (bpy.app.timers) and shows the material's own values until then.
- Linked (library) materials are read-only: drawn from their own data, never staged.
- Update copies the copy onto the material (preview rebuilt once) and keeps the copy in sync.
- No revert button: selecting the material again (or another one) reloads the copy from the material.
"""
import bpy
from bpy.props import PointerProperty, StringProperty
from bpy.types import Operator, PropertyGroup

from ..properties.AssetProperties import (AssetBitmapProperties, AssetCustomMaterialProperties,
                                          AssetTextureSetProperties)

KINDS = {"CUSTOMMATERIAL": "custom_material", "TEXTURESET": "texture_set", "BITMAP": "bitmap"}
_pending_load: set = set()


class TM_AssetEditStaging(PropertyGroup):
    material_name: StringProperty()                   # name_full of the staged material ("" = nothing staged)
    kind: StringProperty()
    custom_material: PointerProperty(type=AssetCustomMaterialProperties)
    texture_set: PointerProperty(type=AssetTextureSetProperties)
    bitmap: PointerProperty(type=AssetBitmapProperties)


# -----------------------------
# generic PropertyGroup copy / compare
# -----------------------------
def _props(pg):
    for prop in pg.bl_rna.properties:
        if prop.identifier in ("rna_type", "name"):
            continue
        yield prop


def copy_group(src, dst) -> None:
    """deep copy of a PropertyGroup (nested groups, collections, ID pointers)"""
    for prop in _props(src):
        key = prop.identifier
        if prop.type == "POINTER":
            value = getattr(src, key)
            if not _rna_is_id(prop.fixed_type):          # nested PropertyGroup: copy its values
                copy_group(value, getattr(dst, key))
            elif not prop.is_readonly and getattr(dst, key) != value:
                setattr(dst, key, value)
        elif prop.type == "COLLECTION":
            items_src, items_dst = getattr(src, key), getattr(dst, key)
            items_dst.clear()
            for item in items_src:
                copy_group(item, items_dst.add())
        elif not prop.is_readonly:
            value = getattr(src, key)
            if getattr(prop, "is_array", False) and prop.array_length > 0:
                value = tuple(value)
                if tuple(getattr(dst, key)) != value:
                    setattr(dst, key, value)
            elif getattr(dst, key) != value:
                setattr(dst, key, value)


def _rna_is_id(rna) -> bool:
    """POINTER target is an ID (assigned) rather than a PropertyGroup (copied recursively)"""
    while rna is not None:
        if rna.identifier == "ID":
            return True
        rna = rna.base
    return False


def group_state(pg):
    """comparable snapshot of a PropertyGroup"""
    out = []
    for prop in _props(pg):
        key = prop.identifier
        value = getattr(pg, key)
        if prop.type == "POINTER":
            if _rna_is_id(prop.fixed_type):
                out.append((key, value.name_full if value is not None else None))
            else:
                out.append((key, group_state(value)))
        elif prop.type == "COLLECTION":
            out.append((key, tuple(group_state(item) for item in value)))
        elif getattr(prop, "is_array", False) and prop.array_length > 0:
            out.append((key, tuple(round(v, 6) if isinstance(v, float) else v for v in value)))
        else:
            out.append((key, round(value, 6) if isinstance(value, float) else value))
    return tuple(out)


# -----------------------------
# staging
# -----------------------------
def _staging(scene=None):
    scene = scene or bpy.context.scene
    return getattr(scene, "tm_asset_edit", None) if scene else None


def _material_group(mat, kind):
    return getattr(mat.tm_asset_properties, KINDS[kind])


def load(mat, kind: str, scene=None) -> None:
    staging = _staging(scene)
    if staging is None or mat is None:
        return
    copy_group(_material_group(mat, kind), getattr(staging, KINDS[kind]))
    staging.kind = kind
    staging.material_name = mat.name_full


def _schedule_load(mat_name: str, kind: str) -> None:
    key = (mat_name, kind)
    if key in _pending_load:
        return
    _pending_load.add(key)

    def run():
        _pending_load.discard(key)
        mat = next((m for m in bpy.data.materials if m.name_full == mat_name), None)
        if mat is not None:
            load(mat, kind)
            for win in bpy.context.window_manager.windows:
                for area in win.screen.areas:
                    area.tag_redraw()
        return None

    bpy.app.timers.register(run, first_interval=0.0)


def is_staged(mat, kind: str) -> bool:
    staging = _staging()
    return staging is not None and mat is not None and staging.material_name == mat.name_full and staging.kind == kind


def edit_target(mat, kind: str):
    """PropertyGroup the panel should draw: the staged copy (local material, loaded), else the material's data"""
    if mat is None:
        return None
    if mat.library is not None:
        return _material_group(mat, kind)
    if is_staged(mat, kind):
        return getattr(_staging(), KINDS[kind])
    _schedule_load(mat.name_full, kind)
    return _material_group(mat, kind)


def is_modified(mat, kind: str) -> bool:
    if mat is None or mat.library is not None or not is_staged(mat, kind):
        return False
    return group_state(getattr(_staging(), KINDS[kind])) != group_state(_material_group(mat, kind))


def draw_update_button(layout, mat, kind: str) -> None:
    """Update button below a staged editor (enabled when there are changes)"""
    if mat is None or mat.library is not None:
        return
    modified = is_modified(mat, kind)
    col = layout.column(align=True)
    row = col.row(align=True)
    row.scale_y = 1.5
    row.enabled = modified
    op = row.operator(TM_OT_ApplyAssetEdit.bl_idname, text=f"Update {mat.name}", icon="FILE_REFRESH")
    op.material_name = mat.name_full
    op.kind = kind
    if modified:
        note = col.row()
        note.scale_y = 0.8
        note.label(text="Changes are applied with Update", icon="INFO")


class TM_OT_ApplyAssetEdit(Operator):
    bl_idname = "tm.apply_asset_edit"
    bl_label = "Update Asset"
    bl_description = "Apply the changed settings to the material (until then the material keeps its old settings)"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    material_name: StringProperty(options={"HIDDEN"})
    kind: StringProperty(options={"HIDDEN"})

    def execute(self, context):
        mat = next((m for m in bpy.data.materials if m.name_full == self.material_name), None)
        if mat is None or mat.library is not None or self.kind not in KINDS:
            self.report({"ERROR"}, "Material not found or read-only")
            return {"CANCELLED"}
        if not is_staged(mat, self.kind):
            self.report({"WARNING"}, "Nothing staged for this material")
            return {"CANCELLED"}
        from . import AssetLibraryFunctions as ALF
        with ALF.suppressed_preview_sync():
            copy_group(getattr(_staging(), KINDS[self.kind]), _material_group(mat, self.kind))
        ALF.sync_preview(mat)
        self.report({"INFO"}, f"Updated {mat.name}")
        for area in context.screen.areas if context.screen else []:
            area.tag_redraw()
        return {"FINISHED"}


class TM_OT_MakeAssetMaterialLocal(Operator):
    bl_idname = "tm.make_asset_material_local"
    bl_label = "Make Local Copy"
    bl_description = ("Editable copy of this linked material in this file. Its textures stay linked from their "
                      "library (game textures are still not embedded). Objects using the linked material get the copy")
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    material_name: StringProperty(options={"HIDDEN"})

    def execute(self, context):
        mat = next((m for m in bpy.data.materials if m.name_full == self.material_name), None)
        if mat is None or mat.library is None:
            self.report({"ERROR"}, "No linked material")
            return {"CANCELLED"}
        local = mat.copy()                      # a copy of a linked ID is local, its ID pointers stay linked
        local.asset_clear() if local.asset_data is not None else None
        from .AssetLibraryFunctions import use_rendered_preview
        use_rendered_preview(local)             # its own rendered thumbnail, follows the edits
        for obj in bpy.data.objects:
            if obj.library is not None:
                continue
            for slot in obj.material_slots:
                if slot.material == mat:
                    slot.material = local
        context.scene.tm_props.ST_selectedExistingMaterial = local.name
        self.report({"INFO"}, f"Local copy {local.name} created")
        return {"FINISHED"}


classes = (TM_AssetEditStaging, TM_OT_ApplyAssetEdit, TM_OT_MakeAssetMaterialLocal)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.tm_asset_edit = PointerProperty(type=TM_AssetEditStaging)


def unregister():
    if hasattr(bpy.types.Scene, "tm_asset_edit"):
        del bpy.types.Scene.tm_asset_edit
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
