
from email import header
from itertools import count

import bpy
from bpy.types import Panel, UIList
from bpy.types import Operator
from ..properties.CollectionProperties import ScaleValueItem, apply_scale_to_name
from ..ui.widgets.progress import draw_task_status
from ..ui.widgets.panels import ViewPanelMixin
from ..utils.materialLib import has_material_with_gameplay_effect



from ..operators.OT_Settings import TM_OT_Settings_OpenMessageBox

from ..properties.Functions import ERROR_ENUM_ID
from ..utils.FunctionsV2 import *
from ..utils.Constants import * 
from ..utils.InstanceSource import draw_back_button, opened as opened_instance_source
from ..utils import UiCache
from ..utils.MovingMeshSharing import MeshSharing, get_mesh_sharing
from ..utils.IconBadges import CUSTOM_BADGE, clean_badge_name, get_custom_badge_problem
from ..properties.PropertyIdentifiers import ObjectProp, CollectionProp, LightProp
from ..ui.widgets.lists import *
from ..ui.widgets.foldouts import *
from ..ui.drawers.placement import draw_item_placement_editor, draw_item_placement_template_selection
from ..ui.drawers.attachments import draw_attachments_collection, draw_attachment_slots
from ..utils.Attachments import get_slot_owner
from ..ui.drawers.collection_types import draw_collection_type_toggle, draw_collection_type_toggles
from ..utils.CollectionTypes import get_type_def
from ..ui.drawers.export_name import draw_export_name
from ..ui.drawers.variants import draw_item_mode, draw_variant_collection
from ..ui.drawers.tree_model import draw_tree_model_collection


    
class TM_PT_ObjectManipulationsV2(ViewPanelMixin, Panel):
    view_id = "object_manipulations_v2"
    view_label = "Manipulations"

    bl_label   = "Manipulations"
    bl_idname  = "TM_PT_ObjectManipulationsV2"
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_order = 20
    
    
    @classmethod
    def view_poll(self, context):
        tm_props = get_global_props()
        return tm_props.CB_blendermaniaV2 and is_selected_nadeoini_file_name_ok()

    def draw_header(self, context):
        layout = self.layout
        layout.label(icon="TOOL_SETTINGS")


    def draw_header_preset(self, context):
        layout = self.layout
        tm_props = get_global_props()
        row = layout.row(align=True)

        col = row.column(align=True)
        op = col.operator("view3d.tm_open_messagebox", text="", icon=ICON_QUESTION)
        op.link = ""
        op.title = "Manipulations Help"
        op.infos = TM_OT_Settings_OpenMessageBox.get_text(
            "Set how the selected object and its collections are exported.",
            "",
            "Item collection (the collection that becomes one item):",
            "- No Export: the collection is skipped",
            "- Waypoint type (checkpoint, start, finish, ...), placement, lightmap and scale",
            "- LODs: distance list, objects pick their LODs with the LOD buttons",
            "- UV layers: show or edit one UV layer on all meshes of the collection",
            "",
            "Collection types (sub collections):",
            "- Moving Group: animated part, with anchor and translation/rotation animations",
            "- Container: structure only, no item data",
            "- Attachments / Attachment: attachment points and options",
            "- Variant: one full model of an item with variants",
            "- Tree Model: vegetation tree (texture set materials, propagation)",
            "",
            "Objects:",
            "- No Export: only this object is skipped",
            "- Origin / Pivot / Magnet: helper objects (empty or mesh)",
            "- Not Visible: invisible, still collides",
            "- Not Collidable: visible, no collision",
            "- Trigger Effect / Trigger Waypoint: trigger meshes (gameplay effect or waypoint)",
            "- No Merge: keep the mesh separate in the item",
            "- Spawn: location and rotation are used for respawns",
            "- Override Lightmap Size, shading, transform locks (Blender only)",
            "- Empties: FX; lights: day/night, color, power, radius",
        )


    def draw(self, context):
        pass

class TM_PT_Items_ObjectManipulationV2(Panel):
    # region bl_
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = ""
    bl_idname = "TM_PT_Items_ObjectManipulationV2"
    bl_parent_id = "TM_PT_ObjectManipulationsV2"
    # endregion
    bl_order = 10


    def draw_header(self, context):
        layout = self.layout
        layout.enabled = len(bpy.context.selected_objects) > 0
        
        objs = bpy.context.selected_objects
        obj_name = objs[0].name if len(objs) > 0 else "No object selected"

        row = layout.row()

        col_text = row.column(align=True)
        row = col_text.row(align=True)
        row.label(text=obj_name, icon=ICON_OBJECT)


    def draw_header_preset(self, context):
        layout = self.layout
        tm_props = get_global_props()
        row = layout.row(align=True)

        objs = bpy.context.selected_objects   # same object as the header label and the panel body
        row.enabled = len(objs) > 0
        name = objs[0].name if objs else "None"

        row.operator("wm.tm_renameobject", text="", icon=ICON_EDIT).obj_name = name       


    def draw(self, context):
        layout = self.layout
        tm_props        = get_global_props()

        current_item_collection      = get_active_item_collection_of_selected_object()
        if current_item_collection is None:
            col = layout.column(align=True)
            col.scale_y = 0.8
            if bpy.context.selected_objects:
                col.label(text="Not part of an exportable item", icon=ICON_INFO)
                col.label(text="Move it into an item collection", icon="BLANK1")
            return

        obj          = None
        obj_name_raw = "No object selected"
        obj_name     = "No object selected"

        if bpy.context.selected_objects:
            obj           = bpy.context.selected_objects[0]
            obj_name      = obj.name
            # obj_name_raw  = cleanObjNameFromSpecialProps(obj.name)
            obj_name_raw  = obj_name


        is_Light   = (obj.type == "LIGHT") if obj is not None else False
        is_Mesh    = (obj.type == "MESH")  if obj is not None else False
        is_Empty   = (obj.type == "EMPTY") if obj is not None else False
            
        obj_box = layout
        row = obj_box.row(align=True)
         
        row.prop(obj, ObjectProp.IGNORE, text="No Export", icon_value=get_addon_icon("CANCEL"))

        if is_Mesh:
            col = layout.column()
            col.enabled = not getattr(obj, ObjectProp.IGNORE)

            row = col.row(align=True)
            row.prop(obj, ObjectProp.ORIGIN, text="Origin", icon=ICON_ORIGIN)
            row.prop(obj, ObjectProp.PIVOT, text="Pivot", icon=ICON_PIVOTS)
            row.prop(obj, ObjectProp.MAGNET, text="Magnet", icon=ICON_MAGNET)

            row = col.row(align=True)
            row.prop(obj, ObjectProp.INVISIBLE, text="Not Visible", icon=ICON_HIDDEN, toggle=True)
            row.prop(obj, ObjectProp.NON_COLLIDABLE, text="Not Collidable", icon=ICON_GHOSTMODE, toggle=True)

            is_tree_object = get_object_tree_model(obj) is not None   # trees: no trigger/waypoint/no merge/spawn

            row = col.row(align=True)
            row.prop(obj, ObjectProp.TRIGGER_EFFECT, text="Trigger Effect", toggle=True)
            row.prop(obj, ObjectProp.TRIGGER_WAYPOINT, text="Trigger Waypoint", toggle=True)
            row.enabled = not is_tree_object

            mat_gameplay_effect = has_material_with_gameplay_effect(obj)
            if getattr(obj, ObjectProp.TRIGGER_EFFECT) and not is_tree_object:
                #col = row.column(align=True)
                row = col.row(align=True)
                row.prop(obj, ObjectProp.TRIGGER_EFFECT_TYPE, text="Effect")
                #row = row.row(align=True)
                row = col.row(align=True)
                row.prop(obj, ObjectProp.GAMEPLAY_MAIN_DIR, text="Gameplay Dir")
                row = col.row(align=True)
                row.label(text="Effect Strength", icon=ICON_FORCE)
                row.prop(obj, ObjectProp.GAMEPLAY_STRENGTH, text="")

            elif mat_gameplay_effect:
                row = col.row(align=True)
                row.prop(obj, ObjectProp.GAMEPLAY_MAIN_DIR, text=f"Gameplay Dir")
                row = col.row(align=True)
                row.label(text=f"Effect Strength ({mat_gameplay_effect})", icon=ICON_FORCE)
                row.prop(obj, ObjectProp.GAMEPLAY_STRENGTH, text="")

                

            row = col.row(align=True)
            row.prop(obj, ObjectProp.NO_MERGE, text="No Merge", toggle=True)
            row.prop(obj, ObjectProp.SOCKET, text="Spawn", toggle=True)
            row.enabled = not is_tree_object

            row = col.row(align=True)
            row.prop(obj, ObjectProp.ENABLE_LODS, text="LODs", toggle=True)
            self._draw_lod_toggles(col, obj, current_item_collection)


            row = col.row(align=True)
            row.prop(obj, ObjectProp.OVERRIDE_LIGHTMAP_SIZE, text="", icon=ICON_DAYTIME, toggle=True)
            row = row.row(align=True)
            row.enabled = getattr(obj, ObjectProp.OVERRIDE_LIGHTMAP_SIZE)
            row.prop(obj, ObjectProp.LIGHTMAP_SIZE, text="Override Lightmap Size", )

            if obj and obj.type == "MESH":
                    col = obj_box.column(align=True)
                    row = col.row(align=True)
                    editmode = obj.mode == "EDIT"
                    row.operator("object.shade_smooth" if not editmode else "mesh.faces_shade_smooth", icon=ICON_SMOOTH)
                    row.operator("object.shade_flat"   if not editmode else "mesh.faces_shade_flat", icon=ICON_FLAT)

                    if bpy.app.version >= (4, 1, 0):  # adds the "Smooth by Angle" modifier (object mode only)
                        sub = row.row(align=True)
                        sub.enabled = not editmode
                        sub.operator("object.shade_auto_smooth", text="Shade Auto Smooth", icon=ICON_FLAT_SMOOTH)

                    if bpy.app.version < (4, 1, 0): # 4.1 changed auto smooth to geo nodes AHHHH
                        row= col.row(align=True)
                        innercol = row.column(align=True)
                        innercol.scale_x = 1.2
                        innercol.prop(obj.data, "use_auto_smooth", toggle=True, icon=ICON_FLAT_SMOOTH)
                        innercol = row.column(align=True)
                        innercol.prop(obj.data, "auto_smooth_angle", text="")



        if is_Light:
            light = obj.data
            ignored = getattr(obj, ObjectProp.IGNORE)

            row = layout.row(align=True)
            row.enabled = not ignored
            row.prop(light, LightProp.LIGHT_CONFIG_TYPE, expand=True)
            is_advanced = getattr(light, LightProp.LIGHT_CONFIG_TYPE) == "ADVANCED"

            light_box = layout.box()
            light_box.enabled = not ignored
            
            col = light_box.column(align=True)
            is_spotlight  = obj.data.type == "SPOT"
            is_pointlight = obj.data.type == "POINT"


            selected_lights = [obj for obj in bpy.context.selected_objects if obj.type == "LIGHT"]
            if len(selected_lights) > 1:
                is_spotlight  = all([self.is_light_of(obj, "SPOT") for obj in selected_lights]) or None
                is_pointlight = all([self.is_light_of(obj, "POINT") for obj in selected_lights]) or None

            row = col.row(align=True)
            row.operator("view3d.tm_togglelighttype", text="Spot" , icon=ICON_LIGHT_SPOT , depress=(is_spotlight  is True)).light_type = "SPOT"
            row.operator("view3d.tm_togglelighttype", text="Point", icon=ICON_LIGHT_POINT, depress=(is_pointlight is True)).light_type = "POINT"

           

            light_is_nightonly = obj.data.night_only
            if len(selected_lights) > 1:
                all_false = all([obj.data.night_only is False for obj in selected_lights])
                all_true =  all([obj.data.night_only is True  for obj in selected_lights])
                
                if all_false:
                    light_is_nightonly = False
                elif all_true:
                    light_is_nightonly = True
                else:
                    light_is_nightonly = None


            row = col.row(align=True)
            row.operator("view3d.tm_togglenightonly", text="Day+Night" , icon=ICON_DAYTIME, depress=(light_is_nightonly is False)).night_only = False
            row.operator("view3d.tm_togglenightonly", text="Night Only", icon=ICON_DAYTIME, depress=(light_is_nightonly is True) ).night_only = True

            if is_advanced:
                row = col.row(align=True)
                row.prop(light, LightProp.LIGHT_ENABLED, text="Enabled", toggle=True,icon=ICON_LIGHT)
                row.prop(light, LightProp.LIGHT_ENABLE_SPECULAR, text="Specular", toggle=True,icon=ICON_SPECULAR)

                row = col.row(align=True)
                row.prop(light, "use_shadow", emboss=True, text="Cast Shadow", toggle=True, icon=ICON_SHADOW)
                row.prop(light, LightProp.LIGHT_INVERTED, emboss=True, text="Inverted", toggle=True, icon=ICON_INVERTED)

            row = col.row(align=True)
            row.label(text="Color", icon=ICON_LIGHT_COLOR)
            row.prop(light, "color",  text="")

            row = col.row(align=True)
            row.label(text="Power", icon=ICON_LIGHT_POWER)
            row.prop(light, "energy", text="")

            row = col.row(align=True)
            row.label(text="Radius", icon=ICON_LIGHT_RADIUS)
            row.row().prop(light, "shadow_soft_size", text="")

            if is_spotlight is True:
                row = col.row(align=True)
                row.label(text="Outer angle", icon=ICON_LIGHT_RADIUS_OUT)
                row.row().prop(light, "spot_size", text="")

                row = col.row(align=True)
                row.label(text="Inner angle", icon=ICON_LIGHT_RADIUS_IN)
                row.row().prop(light, "spot_blend", text="", slider=True)

            row = col.row(align=True)
            row.label(text="Area Emitting Radius")
            row.row().prop(light, LightProp.LIGHT_EMITTING_RADIUS, text="")
            row = col.row(align=True)
            row.label(text="Area Emitting Length")
            row.row().prop(light, LightProp.LIGHT_EMITTING_LENGTH, text="")

            if is_spotlight is True and is_advanced:
                # tested in game: the count splits the cone into spots in a line, the emitting radius spreads them
                col.separator()
                row = col.row(align=True)
                row.label(text="Spot Count")
                row.row().prop(light, LightProp.LIGHT_SPOT_COUNT, text="")
                if getattr(light, LightProp.LIGHT_SPOT_COUNT) > 1:
                    col.label(text="Area Emitting Radius spreads the spots", icon="INFO")

            if is_advanced:
                # fall-off of the full game light (CPlugLight); visible in game
                col = light_box.column(align=True)
                col.label(text="Attenuation")
                row = col.row(align=True)
                row.label(text="Tension")
                row.row().prop(light, LightProp.LIGHT_ATTENUATION_TENSION, text="")
                row = col.row(align=True)
                row.label(text="Derivative At Zero")
                row.row().prop(light, LightProp.LIGHT_ATTENUATION_DERIVATIVE_AT_ZERO, text="")
                row = col.row(align=True)
                row.label(text="HDR Radius Coefficient")
                row.row().prop(light, LightProp.LIGHT_ATTENUATION_HDR_RADIUS_COEFF, text="")

            if is_advanced:
                self._draw_light_animation(light_box, light, is_spotlight is True)
            elif getattr(light, LightProp.LIGHT_ANIM) is not None or \
                    (is_spotlight is True and getattr(light, LightProp.LIGHT_SPOT_COUNT) > 1):
                light_box.label(text="Animation / spot count set: only exported in Advanced", icon="INFO")

            if get_object_moving_group(obj) is not None:
                box = light_box.box()
                box.label(text="Lights don't move with moving groups:", icon="ERROR")
                box.label(text="the game keeps it at its start position")


        if is_Empty:
            col = layout.column()
            row = col.row(align=True)
            row.prop(obj, ObjectProp.ORIGIN, text="Origin", icon=ICON_ORIGIN)
            row.prop(obj, ObjectProp.PIVOT, text="Pivot", icon=ICON_PIVOTS)
            row.prop(obj, ObjectProp.MAGNET, text="Magnet", icon=ICON_MAGNET)

            if not is_collection_instance(obj):
                row = col.row(align=True)
                row.enabled = not getattr(obj, ObjectProp.IGNORE)
                row.prop(obj, ObjectProp.PARTICLE_FX, text="FX", icon="PARTICLES", toggle=True)

            if is_collection_instance(obj):
                col = col.column()
                col.enabled = not getattr(obj, ObjectProp.IGNORE)
                
                row = col.row(align=True)
                row.prop(obj, ObjectProp.ENABLE_LODS, text="LODs", toggle=True)
                self._draw_lod_toggles(col, obj, current_item_collection)


        # lights
        # lights
        # lights
       
        layout.separator(factor=1)

    def _draw_lod_toggles(self, col, obj, item_collection):
        if not getattr(obj, ObjectProp.ENABLE_LODS):
            return
        item_lods = getattr(item_collection, "tm_lods", [])
        lod_count = len(item_lods)
        selected_lods = get_lod_indexes(obj)
        lod_col = col.column(align=True)
        lod_row = None
        for i in range(lod_count + 1):
            if i % 10 == 0:
                lod_row = lod_col.row(align=True)
            op = lod_row.operator("tm.toggle_lod", text=str(i), depress=i in selected_lods)
            op.index = i
            start = item_lods[i - 1].distance if i > 0 else 0.0
            end   = item_lods[i].distance if i < lod_count - 1 else -1
            op.tip = f"{start:g} → {f'{end:g}' if end >= 0 else '∞'}"


    def _draw_light_animation(self, layout, light, is_spot):
        from ..ui.widgets.asset_picker import draw_asset_field
        from ..utils.LightAnimations import get_ramp_node

        col = layout.column(align=True)
        col.separator()
        row = draw_asset_field(col, light, LightProp.LIGHT_ANIM, "LIGHTANIM", text="Animation")
        row.operator_menu_enum("tm.new_light_animation", "template", text="", icon="ADD")

        anim = getattr(light, LightProp.LIGHT_ANIM)
        if anim is None:
            return

        box = layout.box()
        node = get_ramp_node(anim)
        if node is None:
            box.label(text=f"'{anim.name}' has no color ramp", icon="ERROR")
        else:
            row = box.row(align=True)
            users = sum(1 for l in bpy.data.lights if getattr(l, LightProp.LIGHT_ANIM) == anim)
            row.label(text="One loop, left to right" if users < 2 else f"Shared by {users} lights", icon="TIME")
            from ..ui.widgets.template_picker import draw_template_buttons
            from ..utils.TemplateLibrary import KIND_LIGHT_ANIMATION
            sub = row.row(align=True)
            sub.enabled = anim.library is None
            draw_template_buttons(sub, KIND_LIGHT_ANIMATION, text="Template")
            ramp = box.column()
            ramp.enabled = anim.library is None
            ramp.template_color_ramp(node, "color_ramp", expand=True)

        col = box.column(align=True)
        col.prop(light, LightProp.LIGHT_ANIM_TIMER)
        col.prop(light, LightProp.LIGHT_ANIM_PERIOD)
        row = col.row(align=True)
        row.prop(light, LightProp.LIGHT_ANIM_RANDOM, toggle=True)
        sub = row.row(align=True)
        sub.enabled = getattr(light, LightProp.LIGHT_ANIM_RANDOM)
        sub.prop(light, LightProp.LIGHT_ANIM_PERIOD_MAX, text="Max")
        if is_spot:
            box.label(text="Spot animations play in test mode, not in the map editor", icon="INFO")


    def is_light_of(self, o, kind):
        return o.type == 'LIGHT' and o.data.type == kind

class TM_PT_Items_DefaultCollectionManipulationV2(Panel):
    # region bl_
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = ""
    bl_idname = "TM_PT_Items_DefaultCollectionManipulationV2"
    bl_parent_id = "TM_PT_ObjectManipulationsV2"
    # endregion
    bl_order = 30

    def draw_header(self, context):
        layout = self.layout
        current_collection      = get_active_item_collection()

        layout.enabled = current_collection is not None
        

        current_collection_name = current_collection.name if current_collection is not None else "No item collection"

        row = layout.row()

        col_text = row.column(align=True)
        row = col_text.row(align=True)

        icon = ICON_COLLECTION
        if current_collection and current_collection.color_tag != 'NONE':
            icon = 'COLLECTION_' + current_collection.color_tag 

        row.label(text=current_collection_name.split("_#SCALE")[0], icon=icon)


    def draw_header_preset(self, context):
        layout = self.layout
        tm_props = get_global_props()
        row = layout.row(align=True)
    
        current_collection      = get_active_item_collection()
        current_collection_name = current_collection.name if current_collection is not None else "No item collection"

        row.operator("wm.tm_renameobject", text="", icon=ICON_EDIT).col_name = current_collection_name        
        

    def draw(self, context):
        layout = self.layout
        current_collection      = get_active_item_collection()
        layout.enabled = current_collection is not None
        tm_props = get_global_props()

        
        current_collection_name = current_collection.name if current_collection is not None else "No item collection"

        if current_collection is None:
            return

        
        row = layout.row(align=True)
        row.prop(current_collection, CollectionProp.IGNORE, icon_value=get_addon_icon("CANCEL"))

        toggle_area = layout.column()   # type toggles, created before col so they are drawn above its content
        col = layout.column()
        col.enabled = not getattr(current_collection, CollectionProp.IGNORE)
        


        is_moving_group_collection = getattr(current_collection, CollectionProp.MOVING_GROUP, False)
        is_container = getattr(current_collection, CollectionProp.CONTAINER_GROUP, False)
        is_default = not is_moving_group_collection and not is_container

        draw_collection_type_toggles(toggle_area, current_collection, enabled=col.enabled)



        if is_default:
            draw_export_name(col, current_collection)

            row = col.row(align=True)

            row.prop(current_collection,CollectionProp.WAYPOINT_TYPE, text="Type")
            row = row.row(align=True)
            row.prop(current_collection, CollectionProp.NO_RESPAWN, text="No Respawn", )
            row.enabled = is_waypoint_collection(current_collection)

            waypoint_type = getattr(current_collection, CollectionProp.WAYPOINT_TYPE, WAYPOINT_NAME_NONE)
            if waypoint_type != WAYPOINT_NAME_NONE:
                # only objects that are exported count (ignored/hidden spawns and triggers don't)
                item_objs = [obj for obj in get_item_collection_objects(current_collection) if is_object_exportable(obj)]
                # every waypoint except Finish needs a spawn (with No Respawn only a Start still does: the race
                # starts there); every waypoint except Start needs a trigger (a Start with only a spawn is valid in game)
                spawn_missing = waypoint_type != WAYPOINT_NAME_FINISH \
                    and not (waypoint_type != WAYPOINT_NAME_START and getattr(current_collection, CollectionProp.NO_RESPAWN, False)) \
                    and not any(getattr(obj, ObjectProp.SOCKET, False) for obj in item_objs)
                trigger_missing = waypoint_type != WAYPOINT_NAME_START \
                    and not any(getattr(obj, ObjectProp.TRIGGER_WAYPOINT, False) for obj in item_objs)

                if spawn_missing or trigger_missing:
                    err_box = col.box()
                    err_box.alert = True
                if spawn_missing:
                    row = err_box.row()
                    row.label(text=f"{waypoint_type} requires a spawn (_socket_)!", icon=ICON_ERROR)
                    row = err_box.row(align=True)
                    row.operator("tm.add_spawn", text="Add Spawn", icon=ICON_ADD).collection_name = current_collection.name
                    row.prop(tm_props, "LI_items_cars", text="")
                if trigger_missing:
                    row = err_box.row()
                    row.label(text=f"{waypoint_type} requires a waypoint trigger!", icon=ICON_ERROR)
                    row = err_box.row(align=True)
                    row.operator("tm.add_trigger", text="Add Trigger", icon=ICON_ADD).collection_name = current_collection.name
                    row.prop(tm_props, "LI_items_triggers", text="")

            draw_item_mode(col, current_collection)

            if False: # disable until we know what it does and where
                row = col.row(align=True)
                row.prop(current_collection, CollectionProp.DEFAULT_GRAVITY_SPAWN)
                row = col.row(align=True)
                row.prop(current_collection, CollectionProp.TORQUE_X)
                row = col.row(align=True)
                row.prop(current_collection, CollectionProp.TORQUE_DURATION)


            # BaseMaterial UV show/edit buttons hidden for now (operators view3d.tm_showuvmap_v2 / tm_edituvmap_v2 kept)

            #uv_row = row.column(align=True).row(align=True)
            # uv_row.operator("view3d.tm_showuvmap", text="LightMap",     icon=ICON_VISIBLE, depress=depress_lightmap).uv_name = UV_LAYER_NAME_LIGHTMAP
            # uv_row.operator("view3d.tm_edituvmap", text="",             icon=ICON_EDIT).uv_name = UV_LAYER_NAME_LIGHTMAP



        return




class TM_PT_ItemCollection_LOD(Panel):
    # region bl_
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = "LODs"
    bl_idname = "TM_PT_Items_CollectionManipulation_LOD"
    bl_parent_id = "TM_PT_Items_DefaultCollectionManipulationV2"
    # endregion

    @classmethod
    def register_callbacks(self):
        register_list_hooks(bpy.types.Collection, CollectionProp.LODS, after_add=self.on_lod_add, after_remove=self.on_lod_remove)

    @classmethod
    def unregister_callbacks(self):
        unregister_list_hooks(bpy.types.Collection, CollectionProp.LODS)

    @classmethod
    def poll(cls, context):
        current_collection      = get_active_item_collection()
        return current_collection is not None and getattr(current_collection, CollectionProp.COLLECTION_TYPE) == COLLECTION_TYPE_DEFAULT

    def draw(self, context):
        layout = self.layout
        current_collection = get_active_item_collection()
        if current_collection is None:
            return
        layout.enabled = not getattr(current_collection, CollectionProp.IGNORE)
        lods = layout.column(align=True)
        item_list(lods,
                  owner=current_collection,
                  collection=CollectionProp.LODS,
                  draw_item=self.draw_lod_row,
                  add=WIDGET_ADD_BUTTON_BOTTOM,
                  add_text="Add LOD",
                  draw_footer=self.draw_lod_footer)

    def draw_lod_row(self, layout, item, index):
        row = layout.split(factor=0.25, align=True)
        row.label(text=f"LOD {index}")          # clicking here selects the row
        row.prop(item, "distance", text="")     # clicking here edits the value

    @staticmethod
    def on_lod_add(owner, item, index):
        last_distance = getattr(owner, CollectionProp.LODS)[index - 1].distance if index > 0 else 0.0
        item.distance = last_distance + 64.0

    @staticmethod
    def on_lod_remove(owner, index):
        col = owner
        for obj in get_item_collection_objects(col):
            entries = getattr(obj, ObjectProp.LOD_INDEXES)
            for pos in range(len(entries) - 1, -1, -1):
                entry = entries[pos]
                if entry.value == index:    # adjust the field name to your TM_LodIndex
                    entries.remove(pos)
                elif entry.value > index:
                    entry.value -= 1

    def draw_lod_footer(self, layout, last_item, last_index):
        row = layout.split(factor=0.25, align=True)
        row.enabled = False
        row.label(text=f"LOD {last_index + 1}")          # clicking here selects the row
        last_distance = last_item.distance if last_item is not None else 0.0
        row.label(text=f"{last_distance:g} → ∞")     # clicking here edits the value


class TM_PT_ItemCollection_MovingMeshes(Panel):
    # region bl_
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = "Share Moving Meshes"
    bl_idname = "TM_PT_Items_CollectionManipulation_MovingMeshes"
    bl_parent_id = "TM_PT_Items_DefaultCollectionManipulationV2"
    # endregion

    _sharing = UiCache.Kept(1.0)

    @classmethod
    def get_sharing(cls, col) -> MeshSharing:
        return cls._sharing.get(col.as_pointer(), lambda: get_mesh_sharing(col))

    @classmethod
    def poll(cls, context):
        current_collection      = get_active_item_collection()
        return current_collection is not None and getattr(current_collection, CollectionProp.COLLECTION_TYPE) == COLLECTION_TYPE_DEFAULT

    def draw_header_preset(self, context):
        """yellow warning: moving groups store copies of the same mesh, one of the other modes would share it"""
        current_collection = get_active_item_collection()
        if current_collection is None or getattr(current_collection, CollectionProp.IGNORE) \
                or getattr(current_collection, CollectionProp.MOVING_MESH_SHARING) != "Auto":
            return
        count = self.get_sharing(current_collection).copied_groups
        if not count:
            return
        op = self.layout.operator("view3d.tm_open_messagebox", text="", icon_value=get_addon_icon("WARNING_YELLOW"), emboss=False)
        op.link = ""
        op.title = "Moving meshes are not shared"
        op.infos = TM_OT_Settings_OpenMessageBox.get_text(
            f"{count} moving groups use the same mesh as another one, but with a different anchor.",
            "The item stores a copy of the mesh for each different anchor.",
            "",
            "Keep Collision or No Collision in this panel stores it once.")

    def draw(self, context):
        layout = self.layout
        current_collection = get_active_item_collection()
        if current_collection is None:
            return
        layout.enabled = not getattr(current_collection, CollectionProp.IGNORE) and self.get_sharing(current_collection).is_possible
        layout.row(align=True).prop(current_collection, CollectionProp.MOVING_MESH_SHARING, text="")


class TM_PT_ItemCollection_Advanced(Panel):
    # region bl_
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = "Advanced"
    bl_idname = "TM_PT_Items_CollectionManipulation_Advanced"
    bl_parent_id = "TM_PT_Items_DefaultCollectionManipulationV2"
    # endregion

    @classmethod
    def poll(cls, context):
        current_collection      = get_active_item_collection()
        return current_collection is not None and getattr(current_collection, CollectionProp.COLLECTION_TYPE) == COLLECTION_TYPE_DEFAULT

    def draw(self, context):
        layout = self.layout
        current_collection = get_active_item_collection()
        if current_collection is None:
            return
        layout.enabled = not getattr(current_collection, CollectionProp.IGNORE)
        row = layout.row(align=True)
        row.prop(current_collection, CollectionProp.DISABLE_AUTO_CREATE_SOUND, text="Disable Auto Sound FX", toggle=True, icon=ICON_SOUND_FX)
        row = layout.row(align=True)
        row.prop(current_collection, CollectionProp.FX_COLOR_SKINS, toggle=True, icon="COLOR")
        row.operator("tm_fx.create_color_skin", text="New Custom Skin...", icon="ADD")

        row = layout.row(align=True)
        row.prop(current_collection, CollectionProp.SHARED_PARTS, text="Shared Parts (separate files)", toggle=True, icon="LINKED")
        if getattr(current_collection, CollectionProp.SHARED_PARTS, False):
            box = layout.box()
            col = box.column(align=True)
            col.scale_y = 0.8
            col.label(text="Collection instances (also nested ones) and meshes used by", icon="INFO")
            col.label(text="several objects or linked from a library are exported once")
            col.label(text="to Items/_Blendermania/GbxAssets/ItemParts and referenced, other items reuse them.")
            col.label(text="Maps using this item need it embedded (map export does this).")
            col.label(text="Parts: meshes + collision only, not scaled per instance.")
            col.label(text="Mesh objects with modifiers, scale or flags stay in the item.")
            files = [f for f in getattr(current_collection, CollectionProp.SHARED_PART_FILES, "").splitlines() if f]
            if files:
                col.separator()
                col.label(text=f"Part files of the last export ({len(files)}):")
                for f in files[:12]:
                    col.label(text=f"  {f}", icon="FILE")
                if len(files) > 12:
                    col.label(text=f"  ... and {len(files) - 12} more")


class TM_PT_ItemCollection_Placement(Panel):
    # region bl_
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = "Placement Configuration"
    bl_idname = "TM_PT_Items_CollectionManipulation_Placement"
    bl_parent_id = "TM_PT_Items_DefaultCollectionManipulationV2"
    # endregion

    @classmethod
    def poll(cls, context):
        current_collection      = get_active_item_collection()
        return current_collection is not None and getattr(current_collection, CollectionProp.COLLECTION_TYPE) == COLLECTION_TYPE_DEFAULT

    def draw(self, context):
        layout = self.layout
        current_collection      = get_active_item_collection()
        layout.enabled = current_collection is not None

        if current_collection is None:
            return
        item_config = getattr(current_collection, CollectionProp.CONFIG)
        placement_ref = getattr(item_config, "placement")
        row = layout.row(align=True)
        row.prop(placement_ref, "mode", expand=True)
        mode = placement_ref.mode
        if mode == 'INHERIT':
            row = layout.row(align=True)
            row.enabled = False
            row.label(text="Inherit from export settings")
        if mode == 'CUSTOM':
            draw_item_placement_editor(layout, context, placement_ref.placement, section="Placement")
        if mode == 'TEMPLATE':
            draw_item_placement_template_selection(layout, context, placement_ref, section="Placement Template")


class TM_PT_ItemCollection_AttachmentSlots(Panel):
    # region bl_
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = "Attachments"
    bl_idname = "TM_PT_ItemCollection_AttachmentSlots"
    bl_parent_id = "TM_PT_Items_DefaultCollectionManipulationV2"
    bl_options = {"DEFAULT_CLOSED"}
    # endregion

    @classmethod
    def poll(cls, context):
        current_collection = get_active_item_collection()
        return current_collection is not None and getattr(current_collection, CollectionProp.COLLECTION_TYPE) == COLLECTION_TYPE_DEFAULT

    def draw_header(self, context):
        col = get_active_item_collection()
        count = len(getattr(col, CollectionProp.ATTACHMENT_SLOTS).slots) if col is not None else 0
        if count:
            self.layout.label(text=f"({count})")

    def draw(self, context):
        current_collection = get_active_item_collection()
        if current_collection is not None:
            draw_attachment_slots(self.layout, current_collection)


class TM_PT_GroupCollection_AttachmentSlots(Panel):
    """slots of a variant, or of the item / variant owning the active slot storage"""
    # region bl_
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = "Attachments"
    bl_idname = "TM_PT_GroupCollection_AttachmentSlots"
    bl_parent_id = "TM_PT_Items_SpecialCollectionManipulationV2"
    # endregion

    @staticmethod
    def _owner():
        col = get_active_group_collection()
        if col is None:
            return None
        if is_variant_collection(col) or is_attachments_collection(col) or is_inside_attachments_collection(col):
            return get_slot_owner(col)
        return None

    @classmethod
    def poll(cls, context):
        return cls._owner() is not None

    def draw_header(self, context):
        owner = self._owner()
        if owner is not None:
            self.layout.label(text=f"of {owner.name}")

    def draw(self, context):
        owner = self._owner()
        if owner is not None:
            draw_attachment_slots(self.layout, owner)


def _group_targets(g) -> tuple[list[str], bool]:
    """names of the objects behind a lightmap group's nodes (the instance empty for instanced nodes) and whether
    one of them is selected"""
    names, selected = [], False
    view_objects = bpy.context.view_layer.objects
    for n in g.nodes:
        target = n.instance_obj if n.instance_obj else n.obj
        if target is None:
            continue
        names.append(target.name)
        if not selected and target.name in view_objects and target.select_get():
            selected = True
    return names, selected


class TM_PT_ItemCollection_Lightmap(Panel):
    # region bl_
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = "Lightmap Configuration"
    bl_idname = "TM_PT_Items_CollectionManipulation_Lightmap"
    bl_parent_id = "TM_PT_Items_DefaultCollectionManipulationV2"
    # endregion

    @classmethod
    def poll(cls, context):
        if opened_instance_source() is not None:
            return True     # the way back, whatever type the source collection has
        current_collection      = get_active_item_collection()
        return current_collection is not None and getattr(current_collection, CollectionProp.COLLECTION_TYPE) == COLLECTION_TYPE_DEFAULT
    
    def draw(self, context):
        layout = self.layout
        current_collection      = get_active_item_collection()
        draw_back_button(layout)
        if current_collection is None or getattr(current_collection, CollectionProp.COLLECTION_TYPE) != COLLECTION_TYPE_DEFAULT:
            return
        plan = getattr(current_collection, CollectionProp.ANALYZED_FBXGBX_PLAN, None)
        item_override = getattr(current_collection, CollectionProp.ITEM_OVERRIDE_LIGHTMAP_SIZE)
        row = layout.row(align=True)
        row.prop(current_collection, CollectionProp.ITEM_OVERRIDE_LIGHTMAP_SIZE, text="Override Entire Item",
                 icon=ICON_DAYTIME, toggle=True)
        field = row.row(align=True)
        field.enabled = item_override
        field.prop(current_collection, CollectionProp.ITEM_LIGHTMAP_SIZE, text="")
        layout.operator("view3d.analyze_groups", text="Analyze Lightmap Groups", icon='FILE_REFRESH')
        draw_task_status(layout, "view3d.analyze_groups", show_bar=True)

        row = layout.row(align=True)
        op = row.operator("view3d.analyze_uv_overlaps", text="Find UV Overlap")
        op.collection_name = current_collection.name if current_collection else ""
        op.group_index = -1
        

        if plan is None or not plan.is_valid:
            layout.label(text="Not analyzed", icon='INFO')
            return
        if plan.is_stale:
            box = layout.box()
            box.alert = True
            box.label(text="Collection changed, re-analyze", icon='ERROR')
        #layout.label(text=f"{len(plan.groups)} groups")
        
        for i, g in enumerate(plan.groups):
            box = layout.box()
            # header: expand toggle + summary
            header_row = box.row(align=True)
            row = header_row.row(align=True)
            row.prop(g, "show_expanded", text="", emboss=False,
                        icon='TRIA_DOWN' if g.show_expanded else 'TRIA_RIGHT')
            # one of its objects selected (outliner / viewport): orange icon (ui text has no colour, the collection
            # colour icons have) on a framed button; click selects the group's objects
            targets, selected = _group_targets(g)
            op = row.operator("view3d.select_node_objects", text=f"{g.group_type} [{len(g.nodes)}]",
                              icon='COLLECTION_COLOR_02' if selected else 'GROUP', emboss=selected)
            op.obj_names = "|".join(targets)
           

            row = header_row.row(align=True)
            if g.has_uv_overlap:
                row.alert = True
                row.label(text="", icon='ERROR')
                row.separator(factor=2)
                row.alert = False
            else:
                row.label(text="", icon='BLANK1')
                row.separator(factor=2.1)
            row.operator("view3d.tm_showgrouplightmap", text="", icon=ICON_VISIBLE).group_index = i   # text did not fit
            row.operator("view3d.tm_editgrouplightmap", text="",icon=ICON_EDIT).group_index = i

            if g.shared_part:
                # an own file used by other items too: no per item override, the size comes from the part's objects
                row.operator("view3d.tm_info_tip", text="", icon='LINKED', emboss=False).tip = (
                    f"Lightmap size of shared part '{g.shared_part}': set it on the part's objects (Override Lightmap "
                    "Size of each object). The part is its own file used by every item that uses it, an override "
                    "here would only belong to this item")

            if g.shared_part:
                # own row: next to the group type and buttons the name did not fit at the default sidebar width
                part_row = box.row(align=True)
                part_row.alignment = 'LEFT'
                part_row.separator(factor=2)
                part_row.operator("view3d.tm_info_tip", text=f"Shared: {g.shared_part}", icon='LINKED', emboss=False).tip = (
                    f"'{g.shared_part}' is a shared part: its own file in Items/_Blendermania/GbxAssets/ItemParts, referenced by this item "
                    "instead of embedded. Other items using the same collection / mesh use the same file")

            # actions always visible; move into the expanded part if you prefer
            # draw_group_actions(box, col.name, i)

            if not g.show_expanded:
                continue
            if not g.shared_part:
                # own line: in the header the toggle and field squeezed the group name and buttons
                size_row = box.row(align=True)
                size_row.enabled = not item_override
                size_row.separator(factor=2)
                size_row.prop(g, "override_lightmap_size", text="Override Lightmap Size", icon=ICON_DAYTIME, toggle=True)
                field = size_row.row(align=True)
                field.enabled = g.override_lightmap_size
                field.prop(g, "lightmap_size", text="")
            uv_overlap = box.column(align=True)
            row = uv_overlap.row(align=True)
            row.separator(factor=2)
            row.label(text=f"UV Overlaps: {g.num_uv_overlap_faces}")
            op = row.operator("view3d.analyze_uv_overlaps", text="Find UV Overlap")
            op.collection_name = current_collection.name if current_collection else ""
            op.group_index = i
            if g.uv_shared_sources:
                # an object instanced more than once into this group: every copy uses the same lightmap uvs
                row = uv_overlap.row(align=True)
                row.alert = True
                row.separator(factor=2)
                row.operator("view3d.tm_info_tip", text=f"Instanced in this group: {g.uv_shared_sources}",
                             icon='ERROR', emboss=False).tip = (
                    "These objects are instanced more than once into the same lightmap group, the copies share "
                    "their lightmap UVs and overlap each other completely. Use separate instances that end up in "
                    "their own groups, or make the copies real objects with their own lightmap UVs")

            
            # read-only details
            
            if g.lod_distances:
                info = box.row(align=True)
                info.separator(factor=2)
                info.label(text=f"LOD distances: {g.lod_distances}")

            

            nodes = box.column(align=True)
            
            for n in g.nodes:
                r = nodes.row()
                r.separator(factor=2)
                split = r.split(factor=0.85, align=True)
                original_name = n.original_node or n.name
                # generated by the fbx exporter from a collection instance, not a blender object itself
                is_instanced_node = n.name != original_name
                # instanced nodes point to their instance (the empty in the item), the object inside the
                # instanced collection usually is not selectable (excluded collection)
                target = n.instance_obj if n.instance_obj else n.obj
                if target:
                    in_view_layer = target.name in bpy.context.view_layer.objects
                    op = split.operator(
                        "view3d.select_node_objects",
                        text=f"{target.name} > {n.obj.name}" if n.instance_obj and n.obj else target.name,
                        icon='OUTLINER_OB_GROUP_INSTANCE' if is_instanced_node else 'OBJECT_DATA',
                        emboss=True,
                        depress=target.select_get() if in_view_layer else False,
                    )
                    op.obj_names = target.name
                else:
                    split.label(text=f"Missing Object: {original_name}", icon='ERROR')
                split.label(text=str(n.lod_indices))

                if n.has_uv_overlap:
                    row = r.row(align=True)
                    row.alert = True
                    row.label(text=f"UV x{n.uv_shared_count}" if n.uv_shared_count > 1 else "UV", icon='ERROR')
                    sub = row.row(align=True)
                    # hidden in the source collection of an instance: the operator asks to open it
                    sub.enabled = n.obj is not None
                    op = sub.operator("tm.select_all_uvs", text="", icon=ICON_EDIT)
                    op.node_name = n.obj.name if n.obj else ""
                    op.keep_visible= ",".join([n.obj.name for n in g.nodes if n.obj])
                    op.layer_name = UV_LAYER_NAME_LIGHTMAP


class TM_PT_ItemCollection_Scale(Panel):
    # region bl_
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = "Scale Configuration"
    bl_idname = "TM_PT_Items_CollectionManipulation_Scale"
    bl_parent_id = "TM_PT_Items_DefaultCollectionManipulationV2"
    # endregion

    @classmethod
    def register_callbacks(self):
        register_list_hooks(bpy.types.Collection, CollectionProp.SCALE_VALUES, after_remove=self._on_scale_value_remove, after_add=self._on_scale_value_add)
        register_row_drawer(ScaleValueItem, self._draw_scale_row)

    @classmethod
    def unregister_callbacks(self):
        unregister_list_hooks(bpy.types.Collection, CollectionProp.SCALE_VALUES)
        unregister_row_drawer(ScaleValueItem)

    @classmethod
    def poll(cls, context):
        current_collection      = get_active_item_collection()
        return current_collection is not None and getattr(current_collection, CollectionProp.COLLECTION_TYPE) == COLLECTION_TYPE_DEFAULT
    
    def draw_header(self, context):
        current_collection      = get_active_item_collection()
        layout = self.layout
        row = layout.row(align=True)
        row.prop(current_collection, CollectionProp.SCALE_ITEM, text="",)

    def draw(self, context):
        layout = self.layout
        current_collection      = get_active_item_collection()
        
        row = layout.row(align=True)
        row.operator("tm.copyhierarchyscale",icon=ICON_RECURSIVE,text="Copy Scale to Hierarchy")

        layout = layout.box()
        layout.enabled = getattr(current_collection, CollectionProp.SCALE_ITEM, False)
        generated_files = []
        raw_col_name    =  name_without_scale(current_collection.name)
        current_scale = 1

        row = layout.row(align=True)
        row.prop(current_collection, CollectionProp.SCALE_MODE, expand=True)


        mode = getattr(current_collection, CollectionProp.SCALE_MODE, "LINEAR")
        is_linear = mode == "LINEAR"
        is_values = mode == "VALUES"
  
        if is_linear:
            row = layout.row(align=True)
            col = row.column(align=True)
            col.prop(current_collection, CollectionProp.SCALE_FROM, text="From")
            col = row.column(align=True)
            col.prop(current_collection, CollectionProp.SCALE_TO, text="To")
            col = row.column(align=True)
            col.prop(current_collection, CollectionProp.SCALE_FACTOR, text="Factor")

            layout.separator(factor=UI_SPACER_FACTOR)

            row = layout.row()
            row.scale_y = .5
            row.label(text=f"{current_collection.name}")

            layout.separator(factor=UI_SPACER_FACTOR)

            scale_from = getattr(current_collection, CollectionProp.SCALE_FROM, 0)
            scale_to = getattr(current_collection, CollectionProp.SCALE_TO, 0)

            scale_step_raw  = getattr(current_collection, CollectionProp.SCALE_FACTOR, 1)
            scale_step      = 1 / scale_step_raw

            if not (scale_from > scale_to):
                row = layout.row()
                row.alert = True
                row.label(text="FROM needs to be bigger than TO")
                return
            
            reverse_range = list(reversed(range(scale_to, scale_from+1)))
            for scale in reverse_range:
                generated_files.append([
                    f"{raw_col_name}_#{scale}.fbx    %.2f%%" % (current_scale * 100),
                    current_scale
                ])
                current_scale -= scale_step


        if is_values:
            list_inspector(
                layout, 
                current_collection, 
                CollectionProp.SCALE_VALUES, 
                CollectionProp.SCALE_SELECTED_VALUE, 
                rows=5,
                show_move=False, 
                # show_clipboard=True, 
                copy_on_add='SELECTED')

            values = getattr(current_collection, CollectionProp.SCALE_VALUES, [])
            num_values = len(values)
            for idx, scaleProp in list(enumerate(values)):
                scale_value = getattr(scaleProp, "value", 1.0)
                generated_files.append([
                    f"{raw_col_name}_#{num_values - idx}.fbx    %.2f%%" % scale_value,
                    scale_value
                ])


        col = layout.column(align=True)
        row = col.row(align=True)
        row.prop(current_collection, CollectionProp.SCALE_LIGHT_DISTANCE, toggle=True)
        row.prop(current_collection, CollectionProp.SCALE_LIGHTMAP_SIZE, toggle=True)

        row = col.row(align=True)
        row.prop(current_collection, CollectionProp.SCALE_ANIMATION_DISTANCE, toggle=True)
        row.prop(current_collection, CollectionProp.SCALE_ANIMATION_TIME, toggle=True)


        row = col.row(align=True)
        row.prop(current_collection, CollectionProp.SCALE_PIVOTS, toggle=True)
        row.prop(current_collection, CollectionProp.SCALE_MAGNETS, toggle=True)


        layout.separator(factor=UI_SPACER_FACTOR)
        row = layout.row()
        row.scale_y = .5
        row.label(text="Exported files like:")
        for file in generated_files:
            text, scale = file
            
            is_invalid = scale <= 0.06 # 0.0 == 0 is False for some reason
            text       = text if not is_invalid else text + " - increase factor?"
            
            row = layout.row()
            row.scale_y = .5
            row.alert = is_invalid
            row.label(text=text)

    @classmethod
    def _draw_scale_row(self, layout, item, index):
        row = layout.row(align=True)
        row.alignment = "CENTER"
        row.label(text=f"Scale {index + 1}")
        layout.prop(item, "value", slider=False)

    @staticmethod
    def _on_scale_value_remove(owner, index):
        apply_scale_to_name(owner)

    @staticmethod
    def _on_scale_value_add(owner, item, index):
        apply_scale_to_name(owner)


class TM_PT_ItemCollection_Icon(Panel):
    # region bl_
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = "Icon"
    bl_idname = "TM_PT_Items_CollectionManipulation_Icon"
    bl_parent_id = "TM_PT_Items_DefaultCollectionManipulationV2"
    bl_options = {"DEFAULT_CLOSED"}
    # endregion

    @classmethod
    def poll(cls, context):
        current_collection      = get_active_item_collection()
        return current_collection is not None and getattr(current_collection, CollectionProp.COLLECTION_TYPE) == COLLECTION_TYPE_DEFAULT

    def draw(self, context):
        layout = self.layout
        current_collection = get_active_item_collection()
        if current_collection is None:
            return
        tm_props = context.scene.tm_props
        layout.use_property_split = True
        layout.use_property_decorate = False

        col = layout.column()
        col.enabled = tm_props.CB_icon_badges
        col.row().prop(current_collection, CollectionProp.ICON_PHYSICS_MODE, expand=True)
        if getattr(current_collection, CollectionProp.ICON_PHYSICS_MODE) == 'FIXED':
            slots = col.column(align=True)
            for prop, custom in ((CollectionProp.ICON_PHYSICS_BADGE_1, CollectionProp.ICON_PHYSICS_CUSTOM_1),
                                 (CollectionProp.ICON_PHYSICS_BADGE_2, CollectionProp.ICON_PHYSICS_CUSTOM_2),
                                 (CollectionProp.ICON_PHYSICS_BADGE_3, CollectionProp.ICON_PHYSICS_CUSTOM_3),
                                 (CollectionProp.ICON_PHYSICS_BADGE_4, CollectionProp.ICON_PHYSICS_CUSTOM_4)):
                slots.prop(current_collection, prop)
                if getattr(current_collection, prop) != CUSTOM_BADGE:
                    continue
                slots.prop(current_collection, custom, text="Name")
                if problem := get_custom_badge_problem(clean_badge_name(getattr(current_collection, custom))):
                    row = slots.row()
                    row.alert = True
                    row.label(text=problem, icon="ERROR")
        elif not tm_props.CB_icon_badgePhysics:
            col.label(text="Physics badges are off in the icon settings", icon=ICON_INFO)
        else:
            col.label(text=f"Up to {tm_props.NU_icon_badgePhysicsMax} badges, chosen from the materials", icon=ICON_INFO)
        if not tm_props.CB_icon_badges:
            layout.label(text="Icon badges are off in the icon settings", icon=ICON_INFO)


class TM_PT_Items_SpecialCollectionManipulationV2(Panel):
    # region bl_
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = ""
    bl_idname = "TM_PT_Items_SpecialCollectionManipulationV2"
    bl_parent_id = "TM_PT_ObjectManipulationsV2"
    bl_order = 20
    # endregion


    def draw_header(self, context):
        layout = self.layout
        current_collection      = get_active_group_collection()
        layout.enabled = current_collection is not None
  
        current_collection_name = current_collection.name if current_collection is not None else "No collection"

        row = layout.row()

        col_text = row.column(align=True)
        row = col_text.row(align=True)

        icon = ICON_COLLECTION
        if current_collection and current_collection.color_tag != 'NONE':
            icon = 'COLLECTION_' + current_collection.color_tag 

        row.label(text=current_collection_name.split("_#SCALE")[0], icon=icon)


    def draw_header_preset(self, context):
        layout = self.layout
        tm_props = get_global_props()
        row = layout.row(align=True)
    
        current_collection      = get_active_group_collection()
        current_collection_name = current_collection.name if current_collection is not None else "No collection"

        row.operator("wm.tm_renameobject", text="", icon=ICON_EDIT).col_name = current_collection_name        


    def draw(self, context):
        layout = self.layout
        current_collection      = get_active_group_collection()
        layout.enabled = current_collection is not None
        tm_props = get_global_props()

        if current_collection is None:
            return

      
        row = layout.row(align=True)
        row.prop(current_collection, CollectionProp.IGNORE, icon_value=get_addon_icon("CANCEL"))

        toggle_area = layout.column()   # type toggles, created before col so they are drawn above its content
        col = layout.column()
        col.enabled = not getattr(current_collection, CollectionProp.IGNORE)
       

        is_moving_group_collection = getattr(current_collection, CollectionProp.MOVING_GROUP, False)
        is_container = getattr(current_collection, CollectionProp.CONTAINER_GROUP, False)
        is_attachments = getattr(current_collection, CollectionProp.ATTACHMENTS_GROUP, False)

        # inside the slot storage: only containers (organisation), the slots are drawn by TM_PT_GroupCollection_AttachmentSlots
        if is_inside_attachments_collection(current_collection):
            row = toggle_area.row(align=True)
            row.enabled = col.enabled
            draw_collection_type_toggle(row, current_collection, get_type_def(COLLECTION_GROUP_CONTAINER))
            draw_attachments_collection(col, current_collection)
            return
    
        draw_collection_type_toggles(toggle_area, current_collection, enabled=col.enabled)

        if is_container:
            draw_export_name(col, current_collection)

        if is_variant_collection(current_collection):
            draw_variant_collection(col, current_collection)

        if is_tree_model_collection(current_collection):
            draw_tree_model_collection(col, current_collection)

        if is_attachments:
            draw_attachments_collection(col, current_collection)

        if is_moving_group_collection:
            row = col.row(align=True)
            row.prop(current_collection, CollectionProp.MOVING_ANCHOR, text="Anchor", icon=ICON_ORIENTATION_LOCAL)
            op = row.operator("tm.create_anchor", text="", icon='EMPTY_AXIS')
            op.collection_name = current_collection.name

            row = col.row(align=True)
            row.prop(current_collection, CollectionProp.RELATIVE_MOVING_GROUP, text="Parent Group", icon=ICON_CON_CHILDOF)
            row.label(text="", icon='BLANK1')     # same width as an icon button

            row = col.row(align=True)
            row.prop(current_collection, CollectionProp.KINEMATIC_IS_KINEMATIC, text="Is Kinematic", toggle=True)
            row.prop(current_collection, CollectionProp.KINEMATIC_CAST_SHADOW, text="Cast Shadow", toggle=True)

            from ..ui.widgets.template_picker import draw_template_buttons
            from ..utils import TemplateLibrary as TL
            row = col.row(align=True)
            row.context_pointer_set("tm_collection", current_collection)
            draw_template_buttons(row, TL.KIND_MOVING, text="Moving Group Template...")

            if False: # disable until we know what it does and where
                row = col.row(align=True)
                row.prop(current_collection, CollectionProp.KINEMATIC_PERIODIC_SC, text="PeriodicSC", toggle=True)
                row.prop(current_collection, CollectionProp.KINEMATIC_PERIODIC_SC_MAX, text="Max", toggle=True)
                row = col.row(align=True)
                row.prop(current_collection, CollectionProp.KINEMATIC_PHASE_01, text="Phase01", toggle=True)
                row.prop(current_collection, CollectionProp.KINEMATIC_PHASE_01_MAX, text="Max", toggle=True)
                row = col.row(align=True)
                row.prop(current_collection, CollectionProp.KINEMATIC_TEXTURE_ID, text="TextureID", toggle=True)

            from ..utils.Animations import active_segment
            self.draw_channel(col, tm_props, current_collection, "CB_cfg_show_trans_anims", "Translation", TL.KIND_MOVING_TRANSLATION,
                              CollectionProp.KINEMATIC_HAS_TRANSLATION, CollectionProp.KINEMATIC_TRANS_AXIS,
                              CollectionProp.KINEMATIC_TRANS_MIN, CollectionProp.KINEMATIC_TRANS_MAX,
                              CollectionProp.KINEMATIC_TRANS_ANIMS, active_segment(current_collection, "TRANS"))
            self.draw_channel(col, tm_props, current_collection, "CB_cfg_show_rot_anims", "Rotation", TL.KIND_MOVING_ROTATION,
                              CollectionProp.KINEMATIC_HAS_ROTATION, CollectionProp.KINEMATIC_ROT_AXIS,
                              CollectionProp.KINEMATIC_ROT_MIN, CollectionProp.KINEMATIC_ROT_MAX,
                              CollectionProp.KINEMATIC_ROT_ANIMS, active_segment(current_collection, "ROT"))

            # tex anims
            tex_body, tex_header = foldout_toggle(col,
                                                  tm_props,
                                                  "CB_objMpl_show_moving_tex_anims",
                                                  enable_prop=CollectionProp.KINEMATIC_HAS_MOVING_TEXTURE,
                                                  enable_owner=current_collection,
                                                  label=f"Flipbook Texture Animation",
                                                  indent = UI_FOLDOUT_INDENT)
            self.draw_header_templates(tex_header, current_collection, TL.KIND_MOVING_FLIPBOOK)
            if tex_body:
                # no Num Textures field: the export writes per line x per column (MovingTexturePreview.grid)
                row = tex_body.row(align=True)
                row.prop(current_collection, CollectionProp.KINEMATIC_MOVING_TEXTURE_PER_LINE, text="Textures Per Line")
                row.prop(current_collection, CollectionProp.KINEMATIC_MOVING_TEXTURE_PER_COLUMN, text="Textures Per Column")
                row = tex_body.row(align=True)
                row.prop(current_collection, CollectionProp.KINEMATIC_MOVING_TEXTURE_TOP_TO_BOTTOM, text="Top to Bottom", toggle=True)
                from ..operators.OT_MovingTexture import draw_unsupported_materials
                draw_unsupported_materials(tex_body, current_collection)

                tex_anims = getattr(current_collection, CollectionProp.KINEMATIC_MOVING_TEXTURE_ANIMS)
                anim_count = len(tex_anims)
                tex_anim_body, tex_anim_header = foldout_toggle(tex_body,
                                                      tm_props,
                                                      "CB_objMpl_show_moving_tex",
                                                      label=f"Flipbook Steps ({anim_count}/{MAX_TEXTURE_ANIMS})",
                                                      indent = UI_FOLDOUT_INDENT)
                if tex_anim_body:
                    from ..utils.MovingTexturePreview import active_anim
                    item_list(tex_anim_body,
                            current_collection,
                            CollectionProp.KINEMATIC_MOVING_TEXTURE_ANIMS,
                            draw_item=self.draw_tex_anim_row,
                            add_text="Add Flipbook Step",
                            numbered=True, show_move=True, show_clipboard=True, inline_buttons=True,
                            active=active_anim(current_collection))
                    row = tex_anim_body.row(align=True)
                    row.enabled = anim_count < MAX_TEXTURE_ANIMS
                    list_add_button(row,
                                    current_collection,
                                    CollectionProp.KINEMATIC_MOVING_TEXTURE_ANIMS,
                                    text="Add Flipbook Step",
                                    icon=ICON_ADD,
                                    copy_from=WIDGET_NEW_ENTRY_MODE_LAST)
                
        if is_container:
            row = col.row(align=True)

    @staticmethod
    def draw_header_templates(header, coll, kind):
        """template buttons at the right of a channel foldout header (usable while the channel is off or collapsed:
        using a template turns the channel on)"""
        from ..ui.widgets.template_picker import draw_template_buttons
        row = header.row(align=True)
        row.alignment = 'RIGHT'
        row.context_pointer_set("tm_collection", coll)
        draw_template_buttons(row, kind, text="Template")

    def draw_channel(self, layout, tm_props, coll, show_prop, label, template_kind, enable_prop, axis_prop, min_prop,
                     max_prop, anims_prop, active):
        """translation / rotation foldout: enable toggle (off = default values in the export), axis, min/max and the
        segments, one row each; active = (index, progress) of the segment the preview plays"""
        anims = getattr(coll, anims_prop)
        count = len(anims)
        body, header = foldout_toggle(layout,
                                       tm_props,
                                       show_prop,
                                       enable_prop=enable_prop,
                                       enable_owner=coll,
                                       label=f"{label} Animations ({count}/{MAX_ANIMS})",
                                       indent=UI_FOLDOUT_INDENT)
        self.draw_header_templates(header, coll, template_kind)
        if not body:
            return
        if not getattr(coll, enable_prop):
            body.label(text=f"Disabled: exported without {label.lower()}", icon='INFO')
        row = body.row(align=True)
        row.prop(coll, axis_prop, text=f"{label} Axis")
        row = body.row(align=True)
        row.prop(coll, min_prop)
        row.prop(coll, max_prop)
        body.separator(factor=1.0)      # gap between the range and the segments
        if count == 0:
            body.label(text=f"No {label.lower()} animations", icon='INFO')
        item_list(body,
                  coll,
                  anims_prop,
                  draw_item=self.draw_anim_row,
                  add_text=f"Add {label} Animation",
                  numbered=True, show_move=True, show_clipboard=True, inline_buttons=True,
                  active=active)
        row = body.row(align=True)
        row.enabled = count < MAX_ANIMS
        list_add_button(row,
                        coll,
                        anims_prop,
                        text=f"Add {label} Animation",
                        icon=ICON_ADD,
                        copy_from=WIDGET_NEW_ENTRY_MODE_LAST)

    def draw_anim_row(self, layout, item, index):
        row = layout.row(align=True)
        row.prop(item, "reverse", text="", icon='ARROW_LEFTRIGHT', toggle=True)
        split = row.split(factor=0.5, align=True)
        split.prop(item, "duration", text="")
        split.prop(item, "ease", text="")

    def draw_tex_anim_row(self, layout, item, index):
        from ..utils.MovingTexturePreview import outside_atlas, grid
        row = layout.row(align=True)
        row.prop(item, "duration", text="Duration Millis")
        sub = row.row(align=True)
        outside = outside_atlas(item.id_data, item.textureIndex)
        sub.alert = outside
        sub.prop(item, "textureIndex", text="Texture Id")
        if outside:
            layout.label(text=f"Outside the atlas (Texture Id 0-{grid(item.id_data)[2] - 1}): blank in game", icon='ERROR')


class TM_PT_DangerousManualManipulationsV2(Panel):
    # region bl_
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = ""
    bl_idname = "TM_PT_DangerousManualManipulationsV2"
    bl_parent_id = "TM_PT_ObjectManipulationsV2"
    # endregion

    @classmethod
    def poll(cls, context):
        # Replace `your_boolean_condition` with the actual condition you want to check.
        # For example, it could be a property of the context or a custom property you've defined.
        return bpy.context.scene.tm_props.CB_allow_dangerous_manual_manipulations

    def draw_header(self, context):
        layout = self.layout
        layout.row().label(text="Dangerous Manual Manipulations", icon=ICON_ERROR)     


    def draw(self, context):
        layout = self.layout
        layout.enabled = len(bpy.context.selected_objects) > 0
        tm_props = get_global_props()
        
        row = layout.row()
        row.alert = True
        row.label(text="Edits here can break blendermania", icon=ICON_ERROR)
        
        layout.prop(tm_props, "LI_dangerous_manual_manipulation_types", expand=True)
        mtype = tm_props.LI_dangerous_manual_manipulation_types

        layout.row().separator(factor=1)

        if mtype == DANGEROUS_MANUAL_MANIPULATION_TYPE_MATERIAL:
            draw_dangerous_manual_manipulation_material(self, layout)

        elif mtype == DANGEROUS_MANUAL_MANIPULATION_TYPE_OBJECT:
            draw_dangerous_manual_manipulation_object(self, layout)
        
        elif mtype == DANGEROUS_MANUAL_MANIPULATION_TYPE_TM_PROPS:
            draw_dangerous_manual_manipulation_tm_props(self, layout)


class TM_UL_lods(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.split(factor=0.25, align=True)
        row.label(text=f"LOD {index}")          # clicking here selects the row
        row.prop(item, "distance", text="")     # clicking here edits the value

    def draw_filter(self, context, layout):
        pass            


def draw_dangerous_manual_manipulation_material(self, layout):
    tm_props = get_global_props()
    mat = tm_props.LI_dangerous_manual_manipulation_mat
    
    box = layout.box()
    split = box.row(align=True).split(factor=.35)
    left = split.column()
    right = split.column()

    left.label(text="Material")
    right.prop(tm_props, "LI_dangerous_manual_manipulation_mat", text="")

    if not mat:
        layout.label(text="Select or add a material")
        return
    
    left.separator(factor=0.8)
    right.separator(factor=0.8)

    left.label(text="Game Type")
    right.prop(mat, "gameType", text="")

    left.label(text="BaseTexture")
    right.prop(mat, "baseTexture", text="")

    left.label(text="Link")
    right.prop(mat, "link", text="")

    left.label(text="PhysicsID")
    right.prop(mat, "physicsId", text="")

    left.label(text="PhysicsID")
    right.prop(mat, "usePhysicsId", text="Use Physics ID")

    left.label(text="GameplayID")
    right.prop(mat, "gameplayId", text="")

    left.label(text="GameplayID")
    right.prop(mat, "useGameplayId", text="Use Gameplay ID")

    left.label(text="Model")
    right.prop(mat, "model", text="")

    left.label(text="Environment")
    right.prop(mat, "environment", text="")

    left.label(text="Surface Color")
    right.prop(mat, "surfaceColor", text="")


def draw_dangerous_manual_manipulation_object(self, layout):
    tm_props = get_global_props()
    obj = bpy.context.object
    if not obj:
        layout.label(text="No object selected")
        return
    
    if len(bpy.context.selected_objects) > 1:
        layout.label(text="Select only one object")
        return

    # object
    box = layout.box()
    split = box.row(align=True).split(factor=.35)
    left = split.column()
    right = split.column()

    left.label(text="Name")
    right.prop(obj, "name", text="")

    left.label(text="Item Type")
    right.prop(obj, "tm_map_object_kind", text="")

    left.label(text="Item Path")
    right.prop(obj, "tm_map_object_path", text="")

    left.label(text="AnimPhaseOffset")
    right.prop(obj, "tm_map_object_animphaseoffset", text="")

    left.label(text="DifficultyColor")
    right.prop(obj, "tm_map_object_difficultycolor", text="")

    left.label(text="LightmapQuality")
    right.prop(obj, "tm_map_object_lightmapquality", text="")

    left.label(text="MTClip Name")
    right.prop(obj, "tm_map_clip_name", text="")

    left.label(text="Grid Helper")
    right.prop(obj, "tm_force_grid_helper", text="Force")

    left.label(text="Grid Helper X")
    right.prop(obj, "tm_forced_grid_helper_step_x", text="")

    left.label(text="Grid Helper Y")
    right.prop(obj, "tm_forced_grid_helper_step_y", text="")

    left.label(text="Grid Helper Z")
    right.prop(obj, "tm_forced_grid_helper_step_z", text="") 
    
    is_light = obj.type == "LIGHT"
    lrow = left.row()
    lrow.enabled = is_light
    lrow.label(text="Night Only")
    rrow = right.row()
    rrow.enabled = is_light
    if is_light:
        rrow.prop(obj.data, "night_only", text="Disable in day & sunrise")     
    else:
        rrow.label(text="Only for lights")
        

def draw_dangerous_manual_manipulation_collection(self, layout):
    ...

def draw_dangerous_manual_manipulation_tm_props(self, layout):
    
    tm_props = get_global_props()
    tm_prop_names = []

    # Iterate over the properties of the PropertyGroup
    for prop in tm_props.bl_rna.properties:
        # Skip over built-in properties
        if prop.identifier not in {"rna_type", "name"}:
            tm_prop_names.append(prop.identifier)

    box = layout.box()
    split = box.row(align=True).split(factor=.35)
    left = split.column()
    right = split.column()

    for prop in tm_prop_names:
        left.label(text=prop)
        right.prop(tm_props, prop, text="")