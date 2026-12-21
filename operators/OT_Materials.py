
import bpy
import re

from bpy.types import (Operator)

from ..utils.Materials import create_material_shader
from ..utils.Functions  import *
from ..utils.materialLib import material_supports_color
from ..utils.MaterialAssetsLibrary import (
    find_library_material, new_material_from_library, replace_material_with_library,
    is_library_shader_material, apply_library_material_color,
)
from ..properties.Functions import revertMaterialCustomColorLiveChanges, applyMaterialLiveChanges
from ..utils.Constants  import * 

class TM_OT_Materials_Create(Operator):
    bl_idname = "view3d.tm_creatematerial"
    bl_options = {"UNDO"}
    bl_label = "create materials"
    bl_description = "create material"
   
    def execute(self, context):
        _create_or_update_material("CREATE")
        context.region.tag_redraw()
        return {"FINISHED"}
    
class TM_OT_Materials_Update(Operator):
    bl_idname = "view3d.tm_updatematerial"
    bl_options = {"UNDO"}
    bl_label = "update materials"
    bl_description = "update material"
   
    def execute(self, context):
        _create_or_update_material("UPDATE")
        context.region.tag_redraw()
        return {"FINISHED"}

class TM_OT_Materials_CreateLocal(Operator):
    """Texture set / custom material only in this .blend (no file on disk, not marked as Blender asset).
    Same data as the asset library types, so the export treats both alike"""
    bl_idname = "view3d.tm_createlocalmaterial"
    bl_label = "Create Local Material"
    bl_description = "Create a texture set / custom material in this .blend (images still come from Image assets)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from ..utils.AssetLibraryFunctions import sync_preview
        tm_props = get_global_props()
        kind = tm_props.LI_materialKind
        if kind not in ("TEXTURESET", "CUSTOMMATERIAL"):
            return {"CANCELLED"}
        name = safe_name(tm_props.ST_materialAddName)
        if not name:
            self.report({"ERROR"}, "Enter a name")
            return {"CANCELLED"}
        if not name.startswith("TM_"):
            name = "TM_" + name
        if name in bpy.data.materials:
            self.report({"ERROR"}, f"Material {name} already exists")
            return {"CANCELLED"}

        mat = bpy.data.materials.new(name)
        mat.gameType = tm_props.LI_gameType
        props = mat.tm_asset_properties
        props.is_asset = True
        props.asset_type = kind
        if kind == "TEXTURESET":
            props.texture_set.veget_material_kind = "BARK"   # explicit: unset ones are migrated by the old rule
        sync_preview(mat)

        # continue editing it right here
        tm_props.LI_materialAction = "UPDATE"
        tm_props.ST_selectedExistingMaterial = mat.name
        self.report({"INFO"}, f"Created {mat.name}")
        if context.region:
            context.region.tag_redraw()
        return {"FINISHED"}


class TM_OT_Materials_RenameLocal(Operator):
    bl_idname = "view3d.tm_renamelocalmaterial"
    bl_label = "Rename Material"
    bl_description = "Rename the selected texture set / custom material"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        tm_props = get_global_props()
        mat = bpy.data.materials.get(tm_props.ST_selectedExistingMaterial)
        name = safe_name(tm_props.ST_materialAddName)
        if mat is None or not name:
            return {"CANCELLED"}
        if not name.startswith("TM_"):
            name = "TM_" + name
        mat.name = name
        tm_props.ST_selectedExistingMaterial = mat.name
        if context.region:
            context.region.tag_redraw()
        return {"FINISHED"}


class TM_OT_Materials_MigrateToLibrary(Operator):
    bl_idname = "view3d.tm_migratematerialstolibrary"
    bl_label = "Migrate to Material Library"
    bl_description = ("Give old link materials (addon shader) the shader of the Material Library material of their "
                      "link. Name, physic, gameplay and color stay, every user gets the new material")
    bl_options = {"REGISTER", "UNDO"}

    material_name: bpy.props.StringProperty(default="", options={"SKIP_SAVE"})   # empty = all

    @classmethod
    def poll(cls, context):
        from ..utils.MaterialAssetsLibrary import has_material_library
        return has_material_library()

    def execute(self, context):
        from ..utils.MaterialAssetsLibrary import migratable_link_materials, migrate_link_materials
        from ..properties.Functions import updateMaterialSettings
        mats = migratable_link_materials()
        if self.material_name:
            mats = [m for m in mats if m.name == self.material_name]
        if not mats:
            self.report({"INFO"}, "No material to migrate")
            return {"CANCELLED"}
        done, errors = migrate_link_materials(mats)
        for error in errors:
            debug(f"material migration: {error}")
        tm_props = get_global_props()
        if tm_props.LI_materialAction == "UPDATE":
            updateMaterialSettings(tm_props, context)   # the selected material may be a new one now (same name)
        if errors:
            show_report_popup(title=f"{done} material(s) migrated, {len(errors)} failed", infos=errors, icon=ICON_ERROR)
        else:
            self.report({"INFO"}, f"{done} material(s) migrated to the Material Library")
        redraw_all_panels()
        return {"FINISHED"}


class TM_OT_Materials_ClearBaseMaterial(Operator):
    bl_idname = "view3d.tm_clearbasetexture"
    bl_options = {"UNDO"}
    bl_label = "clear basematerial"
    bl_description = "clear basematerial"
   
    def execute(self, context):
        get_global_props()["ST_materialBaseTexture"] = ""
        context.region.tag_redraw()
        return {"FINISHED"}

class TM_OT_Materials_RevertCustomColor(Operator):
    bl_idname = "view3d.tm_revertcustomcolor"
    bl_options = {"UNDO"}
    bl_label = "reset custom color"
    bl_description = "reset custom color"
   
    def execute(self, context):
        revertMaterialCustomColorLiveChanges()
        context.region.tag_redraw()
        return {"FINISHED"}

def _create_or_update_material(action)->None:
    """create a export/convert ready material for TM and MP"""
    tm_props = get_global_props()
    
    TM_PREFIX = "TM_"
    MP_PREFIX = "MP_"

    matName          = tm_props.ST_selectedExistingMaterial
    matNameNew       = safe_name( tm_props.ST_materialAddName )
    matGameType      = tm_props.LI_gameType

    use_v2_library_flow = bool(tm_props.CB_blendermaniaV2 and is_game_trackmania2020())
    matCollection    = tm_props.LI_materialCollectionLibrary if use_v2_library_flow else tm_props.LI_materialCollection
    matPhysicsId     = tm_props.LI_materialPhysicsId
    matUsePhysicsId  = tm_props.CB_materialUsePhysicsId
    matGameplayId    = tm_props.LI_materialGameplayId
    matUseGameplayId = tm_props.CB_materialUseGameplayId
    matModel         = tm_props.LI_materialModel
    matLink          = tm_props.LI_materialLinkLibrary if use_v2_library_flow else tm_props.ST_selectedLinkedMat
    if use_v2_library_flow:     # Supported / Experimental group -> the material's real MaterialLib collection
        from ..utils.materialLib import resolve_collection
        matCollection = resolve_collection(str(matLink), str(matCollection))
    matBaseTexture   = tm_props.ST_materialBaseTexture
    matColor         = tm_props.NU_materialCustomColor
    matUseColor      = bool(use_v2_library_flow and tm_props.CB_materialUseCustomColor and material_supports_color(matLink, matCollection))
    MAT              = None

    selected_mat = matLink
    can_use_gameplay = True if use_v2_library_flow else selected_mat in LINKED_MATERIALS_COMPATIBLE_WITH_GAMEPLAY_ID

    matTexSourceIsCustom = tm_props.LI_materialChooseSource == "CUSTOM"

    if is_game_trackmania2020():
        if not matNameNew.startswith(TM_PREFIX):
            matNameNew = TM_PREFIX + matNameNew.replace(MP_PREFIX, "") 

    if is_game_maniaplanet():
        if not matNameNew.startswith(MP_PREFIX):
            matNameNew = MP_PREFIX + matNameNew.replace(TM_PREFIX, "") 


    if action == "CREATE" and matNameNew in bpy.data.materials:
        show_report_popup(
            title="Material with this name already exists", 
            infos=["Creation failed"], 
            icon=ICON_ERROR)
        debug(f"Material {matNameNew} creation failed")
        return

    # V2: shader copied from the TM2020 Material Assets Library material with the same link (if installed)
    library_material = None
    if use_v2_library_flow and tm_props.CB_materialUseAssetLibraryShader:
        library_material = find_library_material(matLink, matCollection)

    if action == "CREATE":
        MAT = new_material_from_library(library_material, matNameNew) if library_material else None
        if MAT is None:
            MAT = bpy.data.materials.new(name=matNameNew)
    else:
        MAT = bpy.data.materials[matName]
        if library_material and MAT.libraryAsset != library_material:
            # link changed (or switched to the library shader): new shader copy, users are remapped
            MAT = replace_material_with_library(MAT, library_material) or MAT  # keeps the name
        elif not library_material and MAT.libraryAsset:
            MAT.libraryAsset = ""  # back to the addon shader, rebuilt below

    MAT.gameType      = matGameType
    if use_v2_library_flow:
        # V2: library collections are free text, the static legacy enum only gets a value if it knows the collection
        MAT.libraryEnvironment = matCollection
        try:    MAT.environment = matCollection
        except  TypeError: pass
    else:
        MAT.libraryEnvironment = ""
        MAT.environment = matCollection
    MAT.usePhysicsId  = matUsePhysicsId
    MAT.physicsId     = matPhysicsId
    MAT.useGameplayId = matUseGameplayId if can_use_gameplay else False
    MAT.gameplayId    = matGameplayId
    MAT.isLibraryMaterial = use_v2_library_flow
    MAT.useColor      = matUseColor
    MAT.model         = matModel
    MAT.link          = matLink
    MAT.baseTexture   = matBaseTexture if matTexSourceIsCustom          else ""
    MAT.name          = matNameNew
    MAT.surfaceColor  = matColor[:3]

    if action == "CREATE":
        show_report_popup(
            title=f"Material {matNameNew} successfully created!",
            icon ="CHECKMARK"
        )
        debug(f"Material {matNameNew} created")
    else: #UPDATE
        show_report_popup(
            title=f"Material {matName} sucessfully updated", 
            icon=ICON_SUCCESS
        )
        debug(f"Material {matName} updated")

    if is_library_shader_material(MAT):
        apply_library_material_color(MAT, matColor, MAT.useColor)
    else:
        create_material_shader(MAT)
        applyMaterialLiveChanges()

    if action == "CREATE":
        keep_name = tm_props.ST_materialAddName
        tm_props.ST_selectedLinkedMat = ""  # its update callback overwrites the name field
        tm_props.ST_materialAddName = keep_name






class TM_OT_Materials_CloseInvalidPanel(Operator):
    bl_idname = "view3d.tm_closeinvalidmaterialpanel"
    bl_label = "Close"
    bl_description = "close invalid materials panel"
   
    def execute(self, context):
        get_invalid_materials_props().clear()
        context.scene.tm_props.CB_showInvalidMatsPanel = False
        context.region.tag_redraw()
        return {"FINISHED"}