
import json
import bpy
import re

from bpy.types import (
    Panel,
    Operator,
)
from ..ui.widgets.path_field import draw_path_field
from ..ui.widgets.panels import ViewPanelMixin
from ..utils.materialLib import material_supports_color, is_link_search_synced, request_link_search_sync
from ..utils.MaterialAssetsLibrary import has_material_library, find_library_material

from ..operators.OT_Settings import TM_OT_Settings_OpenMessageBox
from ..utils.Functions  import *
from ..utils.Constants  import * 




class TM_PT_Materials(Panel):
    bl_label = "Materials"
    bl_idname = "OBJECT_PT_TM_Materials"
    bl_order = 50
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )

    @classmethod
    def poll(self, context):
        tm_props = get_global_props()
        if tm_props.CB_blendermaniaV2:
            return False
        return is_selected_nadeoini_file_name_ok()

    def draw_header(self, context):
        layout = self.layout
        layout.label(icon=ICON_MATERIAL)
    
    def draw_header_preset(self, context):
        layout = self.layout
        tm_props = get_global_props()
        row = layout.row(align=True)
    
        col = row.column(align=True)
        op = col.operator("view3d.tm_open_messagebox", text="", icon=ICON_QUESTION)
        op.link = ""
        op.title = "Material Infos"
        op.infos = TM_OT_Settings_OpenMessageBox.get_text(
            "Here you can configure your materials",
            "-> Materials need to be created or updated with the addon",
            "-> Materials can have any name, TM_ or MP_ will be added automatically to differ from other materials",
            "-> Materials can have optionally a custom physic, if not set, default will be used",
            "-> Some Materials can be colored (TM2020 only)",
            "-> Some Materials can have a second physic called 'Gameplay' (TM2020 only)",
            "-> Materials need to be linked to an existing material created by nadeo",
            "----> Those materials are pre defined in the NadeoImporerMaterialLib.txt file",
            "-> Materials can have custom, non game, textures (Maniaplanet only)",
        ) 


    def draw_trackmania2020(self, left, right, tm_props, use_physicsId, use_gameplayId, action_is_update) -> None:
        
        left.label(text="Link")
        row = right.row()
        row.prop_search(
            tm_props, "ST_selectedLinkedMat", # value of selection
            bpy.context.scene, "tm_props_linkedMaterials", # list to search in 
            icon=ICON_LINKED,
            text="") 
        
        # TODO disable physicsid based on customxxx materials ??
        left.label(text="Physic")
        row = right.row(align=True)
        col = row.column()

        link = tm_props.ST_selectedLinkedMat.lower()
        can_use_physicsid = not link.startswith("custom") or link.startswith("custommod")
        
        if not can_use_physicsid:
            col.enabled = False
            col.label(text="Not supported")
            # col.operator("view3d.tm_open_url", text=f"Show Workaround", icon=ICON_QUESTION).url = URL_WORKAROUND_PHYSICID
            

        elif use_physicsId:
            col.prop(tm_props, "LI_materialPhysicsId", text="")
            col = row.column()
            col.prop(tm_props, "CB_materialUsePhysicsId", text="", toggle=True, icon=ICON_CHECKED)

        else:
            col.enabled = False
            col.label(text="Disabled")
            col = row.column()
            col.prop(tm_props, "CB_materialUsePhysicsId", text="", toggle=True, icon=ICON_CHECKED)


        selected_mat = tm_props.ST_selectedLinkedMat
        can_use_gameplay = selected_mat in LINKED_MATERIALS_COMPATIBLE_WITH_GAMEPLAY_ID
    
        left.label(text="Gameplay")
        row = right.row(align=True)
        col = row.column()
        
        if not can_use_gameplay:
            col.enabled = False
            col.label(text="Not supported")

        elif use_gameplayId:
            col.prop(tm_props, "LI_materialGameplayId", text="")
            col = row.column()
            col.prop(tm_props, "CB_materialUseGameplayId", text="", toggle=True, icon=ICON_CHECKED)
        
        else:
            col.enabled = False
            col.label(text="Disabled")
            col = row.column()
            col.prop(tm_props, "CB_materialUseGameplayId", text="", toggle=True, icon=ICON_CHECKED)
            
        
        # custom color for materials starts with "custom"
        can_use_custom_color = selected_mat.lower().startswith("custom")

        left.label(text="Color")
        row = right.row(align=True)
        if can_use_custom_color:
            row.prop(tm_props, "NU_materialCustomColor", text="")
            if action_is_update:
                row.operator("view3d.tm_revertcustomcolor", icon=ICON_UPDATE, text="")
        
        else:
            row.enabled = False
            row.label(text="Not supported")



    def draw_maniaplanet(self, left, right, tm_props, use_physicsId) -> None:
        left.label(text="Envi")
        right.prop(tm_props, "LI_materialCollection", text="")
        
        left.label(text="Physic")
        row = right.row(align=True)
        col = row.column()
        if use_physicsId:
            col.prop(tm_props, "LI_materialPhysicsId", text="")
        else:
            col.enabled = False
            col.label(text="Disabled")
        col = row.column()
        col.prop(tm_props, "CB_materialUsePhysicsId", text="", toggle=True, icon=ICON_CHECKED)
        
        left.label(text="Texture")
        right.row().prop(tm_props, "LI_materialChooseSource", expand=True)
        
        using_custom_texture = tm_props.LI_materialChooseSource == "CUSTOM"

        if using_custom_texture:
            left.label(text="Path")
            row=right.row(align=True)
            row.alert = True if "/Items/" not in fix_slash(tm_props.ST_materialBaseTexture) else False
            draw_path_field(row, tm_props, "ST_materialBaseTexture", "ITEMS", glob="*.dds", text="")
            row.operator("view3d.tm_clearbasetexture", icon=ICON_CANCEL, text="")

            if row.alert:
                left.label(text="")
                row=right.row()
                row.alert = True
                row.label(text=".dds file in Documents/Maniaplanet/Items/")

            # model
            left.label(text="Model")
            right.row().prop(tm_props, "LI_materialModel", text="")
        

        # link
        else:
            left.label(text="Link")
            right.row().prop_search(
                tm_props, "ST_selectedLinkedMat", # value of selection
                bpy.context.scene, "tm_props_linkedMaterials", # list to search in 
                icon=ICON_LINKED,
                text="") 



    def draw(self, context):

        layout   = self.layout
        tm_props = get_global_props()

        action      = tm_props.LI_materialAction
        mat_name     = tm_props.ST_materialAddName
        mat_name_old  = tm_props.ST_selectedExistingMaterial

        action_is_update = action == "UPDATE"
    
        use_physicsId   = tm_props.CB_materialUsePhysicsId
        use_gameplayId  = tm_props.CB_materialUseGameplayId

        #uncomment it during development if you need to generate new assets library file
        #box = layout.box()
        #row = box.row()
        #row.operator("view3d.tm_createassetlib", text=f"Create {tm_props.LI_gameType} Assets Library", icon="ADD")

        row = layout.row()
        left = row.column(align=True)
        left.scale_x = 0.8
        right = row.column(align=True)

        
        left.label(text="Method")
        right.row().prop(tm_props, "LI_materialAction", expand=True)

        left.separator(factor=2)
        right.separator(factor=2)

        if action_is_update:
            left.label(text="Material")
            right.prop_search(tm_props, "ST_selectedExistingMaterial", bpy.data, "materials", text="") 
    
        left.label(text="Name")
        right.prop(tm_props, "ST_materialAddName", text="")


        if is_game_maniaplanet():
            self.draw_maniaplanet(left, right, tm_props, use_physicsId)


        elif is_game_trackmania2020():
            self.draw_trackmania2020(left, right, tm_props, use_physicsId, use_gameplayId, action_is_update)


        layout.separator(factor=UI_SPACER_FACTOR)

        row = layout.row()
        row.scale_y = 1.5

        mat_is_not_none       = tm_props.ST_selectedExistingMaterial != ""
        mat_name_is_not_empty = tm_props.ST_materialAddName != ""
        link_is_not_empty     = tm_props.ST_selectedLinkedMat != ""

        enable_button = mat_name_is_not_empty

        if is_game_trackmania2020():
            enable_button = enable_button and link_is_not_empty

        if action_is_update:
            row.enabled = enable_button and mat_is_not_none
            row.operator("view3d.tm_updatematerial", text=f"Update {mat_name_old}", icon=ICON_UPDATE)

        else:
            row.enabled = enable_button
            row.operator("view3d.tm_creatematerial", text=f"Create {mat_name}",    icon=ICON_ADD)


        layout.separator(factor=UI_SPACER_FACTOR)


            
        


def _material_data_separator(left, right) -> None:
    """line between the material selection and the data of the selected material (both columns: one line)"""
    for col in (left, right):
        col.separator(factor=1.0, type='LINE')


def _effective_kind(tm_props, action_is_update: bool) -> str:
    """type switch value; on update the type of the selected material"""
    if not action_is_update:
        return tm_props.LI_materialKind
    mat = bpy.data.materials.get(tm_props.ST_selectedExistingMaterial)
    props = getattr(mat, "tm_asset_properties", None) if mat else None
    if props is not None and props.is_asset and props.asset_type in ("TEXTURESET", "CUSTOMMATERIAL"):
        return props.asset_type
    return "LINK"


class TM_PT_Materials_Library(ViewPanelMixin, Panel):
    view_id = "materials_v2"
    view_label = "Materials"
    #view_group = "materials"

    bl_label = "Materials"
    bl_idname = "OBJECT_PT_TM_Materials_V2"
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_order = 50

    @classmethod
    def view_poll(self, context):
        tm_props = get_global_props()
        return tm_props.CB_blendermaniaV2 and is_selected_nadeoini_file_name_ok()
    
    def draw_header(self, context):
        layout = self.layout
        layout.label(icon=ICON_MATERIAL)

    def draw_header_preset(self, context):
        layout = self.layout
        tm_props = get_global_props()
        row = layout.row(align=True)
    
        col = row.column(align=True)
        op = col.operator("view3d.tm_open_messagebox", text="", icon=ICON_QUESTION)
        op.link = ""
        op.title = "Materials Help"
        op.infos = TM_OT_Settings_OpenMessageBox.get_text(
            "Quick way: drag a material from the Material Library in the Asset Browser",
            "----> onto your mesh, it exports as it is",
            "Use this panel to change color, physic or gameplay, or for custom textures",
            "",
            "Types (TM2020):",
            "- Linked (default): a game material from the Material Lib (MaterialLib.txt)",
            "----> optional physic, gameplay and color (some links only)",
            "- Custom: textures on a Nadeo shading model",
            "----> game textures (Internal Game Assets): nothing to embed",
            "----> own textures: embedded in maps with EmbedItems (advanced)",
            "- Texture Set: tree model material made of Image assets (advanced)",
            "",
            "TM_ or MP_ is added to the name automatically",
        ) 

    def draw_library_shader(self, left, right, tm_props, collection_name: str) -> None:
        """TM2020 Material Assets Library: shader of the library material with the same link is copied on create/update"""
        left.label(text="Shader")
        row = right.row(align=True)
        if not has_material_library():
            # installed from the Asset Library panel (or Settings > Asset Libraries)
            row.alert = PROMOTE_MATERIAL_ASSETS_LIBRARY
            row.label(text="Addon shader (no Material Library)", icon=ICON_INFO)
            op = row.operator("view3d.tm_open_messagebox", text="", icon=ICON_QUESTION)
            op.link = ""
            op.title = "Material Library not installed"
            op.infos = TM_OT_Settings_OpenMessageBox.get_text(
                "The TM2020 Material Library is not installed.",
                "Install it in Blendermania > Asset Library > Material Library.",
                "-> game-like shaders for your materials and the MaterialLib.txt for the export",
                *(() if PROMOTE_MATERIAL_ASSETS_LIBRARY else
                  ("", "Optional: without it the addon shaders and addon textures are used.",)),
            )
            return
        library_material = find_library_material(str(tm_props.LI_materialLinkLibrary), collection_name)
        use_library = tm_props.CB_materialUseAssetLibraryShader
        col = row.column()
        col.enabled = use_library and library_material is not None
        if not use_library:
            col.label(text="Addon shader")
        elif library_material:
            col.label(text=library_material, icon=ICON_ASSETS)
        else:
            col.label(text="No library match, addon shader")
        row.prop(tm_props, "CB_materialUseAssetLibraryShader", text="", toggle=True, icon=ICON_CHECKED)

    def draw_selected_link_state(self, layout, mat) -> bool:
        """notes below the fields for the selected link material; False: not updatable, draw nothing else"""
        from ..utils.MaterialAssetsLibrary import (is_updatable_material, migratable_link_materials,
                                                   materiallib_link_of)
        if not is_updatable_material(mat):
            col = layout.column(align=True)
            col.label(text="Asset library material: read-only", icon="LINKED")
            col.label(text="Create a material with its link to change it", icon="BLANK1")
            return False
        if not mat.link or not is_game_trackmania2020():
            return True
        if materiallib_link_of(mat) is None:
            row = layout.row()
            row.alert = True
            row.label(text=f"Link '{mat.link}' is not in the MaterialLib.txt", icon="ERROR")
        elif has_material_library() and mat in migratable_link_materials():
            col = layout.column(align=True)
            col.label(text="Old link material (addon shader)", icon=ICON_INFO)
            op = col.operator("view3d.tm_migratematerialstolibrary", text="Migrate to Material Library", icon=ICON_ASSETS)
            op.material_name = mat.name
        return True

    def draw_local_material(self, layout, left, right, tm_props, action_is_update: bool) -> None:
        """texture set / custom material of this .blend: same data and drawer as the asset library types,
        edited on a staged copy and applied with Update (like linked materials)"""
        from ..ui.drawers.custom_material import draw_custom_material, draw_texture_set
        kind = _effective_kind(tm_props, action_is_update)
        mat = bpy.data.materials.get(tm_props.ST_selectedExistingMaterial) if action_is_update else None

        if action_is_update:
            left.label(text="Material")
            right.prop(tm_props, "ST_selectedExistingMaterial", text="", icon="MATERIAL")
            _material_data_separator(left, right)
        left.label(text="Blender Name")
        right.prop(tm_props, "ST_materialAddName", text="")

        layout.separator(factor=UI_SPACER_FACTOR)
        if not action_is_update:
            row = layout.row()
            row.scale_y = 1.5
            row.enabled = tm_props.ST_materialAddName != ""
            label = "Texture Set" if kind == "TEXTURESET" else "Custom Material"
            row.operator("view3d.tm_createlocalmaterial", text=f"Create {label} {tm_props.ST_materialAddName}", icon=ICON_ADD)
            col = layout.column(align=True)
            col.scale_y = 0.8
            if kind == "CUSTOMMATERIAL":
                col.label(text="Use game textures (Internal Game Assets):", icon=ICON_INFO)
                col.label(text="nothing has to be embedded", icon="BLANK1")
                col.label(text="Ready-made: drag CM_ materials from the Asset Browser", icon="BLANK1")
            else:
                col.label(text="Texture set images are embedded in maps", icon=ICON_INFO)
            return

        if mat is None:
            return
        if mat.name != tm_props.ST_materialAddName:
            row = layout.row()
            row.enabled = tm_props.ST_materialAddName != ""
            row.operator("view3d.tm_renamelocalmaterial", text=f"Rename to {tm_props.ST_materialAddName}", icon="GREASEPENCIL")
        from ..utils.AssetEditStaging import edit_target, draw_update_button
        box = layout.box()
        box.enabled = mat.library is None
        if mat.library is not None:
            row = layout.row(align=True)
            row.label(text="Linked from an asset library (read-only)", icon="LINKED")
            row.operator("tm.make_asset_material_local", text="Make Local Copy", icon="DUPLICATE").material_name = mat.name_full
        elif mat.asset_data is not None:
            box.label(text="Asset library material", icon="ASSET_MANAGER")
        props = mat.tm_asset_properties
        kind = "TEXTURESET" if props.asset_type == "TEXTURESET" else "CUSTOMMATERIAL"
        if kind == "TEXTURESET":
            draw_texture_set(box, edit_target(mat, kind))
        else:
            draw_custom_material(box, edit_target(mat, kind))
        layout.separator(factor=UI_SPACER_FACTOR)
        draw_update_button(layout, mat, kind)

    def draw(self, context):
        layout = self.layout
        tm_props = get_global_props()

        action = tm_props.LI_materialAction
        action_is_update = action == "UPDATE"

        from ..utils.MaterialAssetsLibrary import missing_library_material_count
        missing = missing_library_material_count()
        if missing:
            box = layout.box()
            box.alert = True
            box.label(text=f"{missing} material(s) with missing library files or textures", icon="ERROR")
            box.operator("view3d.tm_repair_library_materials", icon="FILE_REFRESH")

        if is_game_trackmania2020() and has_material_library():
            from ..utils.MaterialAssetsLibrary import migratable_link_materials
            old = len(migratable_link_materials())
            if old:
                box = layout.box()
                col = box.column(align=True)
                col.label(text=f"{old} link material(s) without Material Library shader", icon=ICON_INFO)
                col.operator("view3d.tm_migratematerialstolibrary", text="Migrate All to Material Library", icon=ICON_ASSETS)

        row = layout.row(align=True)
        left = row.column(align=True)
        left.scale_x = 0.8
        right = row.column(align=True)

        left.label(text="Method")
        right.row().prop(tm_props, "LI_materialAction", expand=True)

        if is_game_trackmania2020():
            # Linked (material library) / Texture Set / Custom; local types follow the selected material on update
            left.label(text="Type")
            row_kind = right.row()
            if action_is_update:
                kinds = {"LINK": "Linked", "TEXTURESET": "Texture Set", "CUSTOMMATERIAL": "Custom"}
                row_kind.enabled = False
                row_kind.label(text=kinds[_effective_kind(tm_props, True)])
            else:
                row_kind.prop(tm_props, "LI_materialKind", expand=True)

        left.separator(factor=2)
        right.separator(factor=2)

        if is_game_trackmania2020() and _effective_kind(tm_props, action_is_update) != "LINK":
            self.draw_local_material(layout, left, right, tm_props, action_is_update)
            return

        selected = bpy.data.materials.get(tm_props.ST_selectedExistingMaterial) if action_is_update else None
        if action_is_update:
            left.label(text="Material")
            right.prop(tm_props, "ST_selectedExistingMaterial", text="", icon="MATERIAL")
            _material_data_separator(left, right)
            if selected is not None and not self.draw_selected_link_state(layout, selected):
                return

        left.label(text="Blender Name")
        right.prop(tm_props, "ST_materialAddName", text="")

        if is_game_trackmania2020() and not action_is_update:
            pass
            #hint = layout.column(align=True)
            #hint.scale_y = 0.8
            #hint.label(text="Tip: drag library materials from the Asset Browser", icon=ICON_INFO)
            #hint.label(text="directly. Create here to change color/physic/gameplay", icon="BLANK1")

        if is_game_trackmania2020():
            left.label(text="Environment")
            right.prop(tm_props, "LI_materialCollectionLibrary", text="")

            left.label(text="Link")
            collection_name = str(tm_props.LI_materialCollectionLibrary)
            link_row = right.row(align=True)
            if is_link_search_synced(collection_name):
                link_row.prop_search(
                    tm_props, "ST_materialLinkSearchLibrary", # value of selection
                    bpy.context.scene, "tm_props_linkedMaterialsLibrary", # list to search in
                    icon=ICON_LINKED,
                    text="")
            else:
                request_link_search_sync()
                link_row.prop(tm_props, "LI_materialLinkLibrary", text="")
            # like the asset fields of custom materials: take the material selected in the Asset Browser
            link_row.operator("tm.material_link_from_asset", text="", icon="EYEDROPPER")

            self.draw_library_shader(left, right, tm_props, collection_name)

            left.label(text="Physic")
            row_physic = right.row(align=True)
            col = row_physic.column()
            link = str(tm_props.LI_materialLinkLibrary).lower()
            can_use_physicsid = True #not link.startswith("custom") or link.startswith("custommod")

            if not can_use_physicsid:
                col.enabled = False
                col.label(text="Not supported")
                col2 = row_physic.column()
                col2.prop(tm_props, "CB_materialUsePhysicsId", text="", toggle=True, icon=ICON_CHECKED)
            elif tm_props.CB_materialUsePhysicsId:
                col.prop(tm_props, "LI_materialPhysicsId", text="")
                col2 = row_physic.column()
                col2.prop(tm_props, "CB_materialUsePhysicsId", text="", toggle=True, icon=ICON_CHECKED)
            else:
                col.enabled = False
                col.label(text="Disabled")
                col2 = row_physic.column()
                col2.prop(tm_props, "CB_materialUsePhysicsId", text="", toggle=True, icon=ICON_CHECKED)

            if tm_props.LI_materialLinkLibrary:
                selected_mat = str(tm_props.LI_materialLinkLibrary)
                can_use_gameplay = True#selected_mat in LINKED_MATERIALS_COMPATIBLE_WITH_GAMEPLAY_ID
                left.label(text="Gameplay")
                row_gameplay = right.row(align=True)
                col = row_gameplay.column()
                if not can_use_gameplay:
                    col.enabled = False
                    col.label(text="Not supported")
                    col2 = row_gameplay.column()
                    col2.prop(tm_props, "CB_materialUsePhysicsId", text="", toggle=True, icon=ICON_CHECKED)
                elif tm_props.CB_materialUseGameplayId:
                    col.prop(tm_props, "LI_materialGameplayId", text="")
                    col2 = row_gameplay.column()
                    col2.prop(tm_props, "CB_materialUseGameplayId", text="", toggle=True, icon=ICON_CHECKED)
                else:
                    col.enabled = False
                    col.label(text="Disabled")
                    col2 = row_gameplay.column()
                    col2.prop(tm_props, "CB_materialUseGameplayId", text="", toggle=True, icon=ICON_CHECKED)

                supports_color = material_supports_color(tm_props.LI_materialLinkLibrary, tm_props.LI_materialCollectionLibrary)
                can_use_custom_color = supports_color
                left.label(text="Color")
                row_color = right.row(align=True)
                if can_use_custom_color:
                    col = row_color.column()
                    if tm_props.CB_materialUseCustomColor:
                        col.prop(tm_props, "NU_materialCustomColor", text="")
                        if action_is_update:
                            col.operator("view3d.tm_revertcustomcolor", icon=ICON_UPDATE, text="")
                    else:
                        col.enabled = False
                        col.label(text="Disabled")
                    col2 = row_color.column()
                    col2.prop(tm_props, "CB_materialUseCustomColor", text="", toggle=True, icon=ICON_CHECKED)
                else:
                    row_color.enabled = False
                    row_color.label(text="Not supported")

        layout.separator(factor=UI_SPACER_FACTOR)

        row = layout.row()
        row.scale_y = 1.5
        mat_name_old = tm_props.ST_selectedExistingMaterial
        mat_name = tm_props.ST_materialAddName
        mat_is_not_none = tm_props.ST_selectedExistingMaterial != ""
        mat_name_is_not_empty = tm_props.ST_materialAddName != ""
        link_is_not_empty = tm_props.LI_materialLinkLibrary != "" if is_game_trackmania2020() else tm_props.ST_selectedLinkedMat != ""
        enable_button = mat_name_is_not_empty and link_is_not_empty if is_game_trackmania2020() else mat_name_is_not_empty

        if action_is_update:
            row.enabled = enable_button and mat_is_not_none
            row.operator("view3d.tm_updatematerial", text=f"Update {mat_name_old}", icon=ICON_UPDATE)
        else:
            row.enabled = enable_button
            row.operator("view3d.tm_creatematerial", text=f"Create {mat_name}", icon=ICON_ADD)

