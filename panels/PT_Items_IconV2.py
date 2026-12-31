import bpy
import statistics as stats
from bpy.types import (
    Panel,
    Operator,
)

from ..ui.widgets.path_field import draw_path_field
from ..operators.OT_Settings import TM_OT_Settings_OpenMessageBox
from ..utils.Functions import *
from ..utils.Constants import * 
from ..utils.IconBadges import get_badge_folder
from ..properties.Functions import *
   
        
class TM_PT_Items_IconV2(Panel):
    # region bl_
    """Creates a Panel in the Object properties window"""
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = ""
    bl_idname = "TM_PT_Items_IconV2"
    bl_parent_id = "TM_PT_Items_ExportV2"
    # endregion
    
    @classmethod
    def poll(cls, context):
        return not is_convert_panel_active()
    
    def draw_header(self, context):
        layout = self.layout
        tm_props = get_global_props()
        row = layout.row()
        row.enabled = tm_props.CB_icon_overwriteIcons
        row.label(text="Item Icon")
    
    def draw_header_preset(self, context):
        layout = self.layout
        tm_props = get_global_props()
        row = layout.row(align=True)

        # col = row.column(align=True)
        # col.prop(tm_props, "CB_icon_genIcons",   text="", icon=ICON_CHECKED)

        col = row.column(align=True)
        col.prop(tm_props, "CB_icon_overwriteIcons",         text="", icon=ICON_UPDATE,)
        
        col = row.column(align=True)
        op = col.operator("view3d.tm_open_messagebox", text="", icon=ICON_QUESTION)
        op.link = ""
        op.title = "Icon Help"
        op.infos = TM_OT_Settings_OpenMessageBox.get_text(
            "Here you can configure the generated icon file",
            "-> This file is optional",
            "-> Choose a world, used for lighting",
            "-> Choose a camera position/angle style",
            "-> Choose a color style",
            "-> Set the padding for the icon (distance to border)",
            "-> Set the background color, none means transparent",
            "-> Choose a size for your icon, 256px is recommended",
            "----> Your icon will NOT be embedded in the map file, so icon size does not matter", 
        )

    
    def draw(self, context):
        scene  = context.scene
        layout = self.layout
        tm_props        = scene.tm_props
        tm_props_pivots = scene.tm_props_pivots

        layout.enabled = tm_props.CB_icon_overwriteIcons

        # row = layout.row()
        # row.prop(tm_props, "CB_icon_overwriteIcons",   text="Re-generate icon on each export")

        row = layout.row()
        row.prop(tm_props, "LI_icon_world", text="World")
        
        row = layout.row()
        row.prop(tm_props, "LI_icon_perspective", text="Cam")

        #bpy.context.scene.view_settings.view_transform = 'Standard'

        row = layout.row()
        row.prop(tm_props, "LI_icon_viewTransform", text="Style")   # icon-only, applied during the icon render

        row = layout.row()
        row.prop(tm_props, "NU_icon_padding", text="Fill space", expand=True)

        row = layout.row(align=True)
        row2= row.row(align=True)
        row2.label(text="Bground")
        
        row2 = row.row(align=True)
        # icon-only settings, applied during the icon render (was the scene's film_transparent)
        row2.prop_enum(tm_props, "LI_icon_background", "NONE")
        if tm_props.LI_icon_world != "STANDARD":
            row2.prop_enum(tm_props, "LI_icon_background", "WORLD", text="HDRI" if tm_props.LI_icon_world == "HDRI" else "Sky")
        row2.prop_enum(tm_props, "LI_icon_background", "COLOR")

        row3 = row.row(align=True)
        row3.enabled = tm_props.LI_icon_background == "COLOR"
        row3.prop(tm_props, "NU_icon_bgColor",  text="")

        if tm_props.LI_icon_world == "HDRI":
            col = layout.column(align=True)
            col.prop(tm_props, "ST_icon_hdri", text="HDRI", icon="WORLD_DATA")
            row = col.row(align=True)
            row.prop(tm_props, "NU_icon_hdriRotation")
            row.prop(tm_props, "NU_icon_hdriStrength")
            if tm_props.ST_icon_hdri not in get_world_studio_lights():
                row = col.row()
                row.alert = True
                row.label(text="HDRI not found in Blender's studio lights", icon="ERROR")
            try:
                from ..utils.MaterialAssetsLibrary import get_extra, get_extra_state
                extra = get_extra("studio_lights")
                if extra and not get_extra_state(extra)["installed"]:
                    row = col.row()
                    row.scale_y = 0.8
                    row.label(text="20 Trackmania HDRIs: Asset Library > Helpful Plugins", icon="INFO")
            except Exception:
                pass


        # row = layout.row(align=True)
        # row2= row.row(align=True)
        # row2.label(text="Size")
        
        # row2 = row.row(align=True)
        # row2.prop(tm_props, "LI_icon_pxDimension", expand=True)

        layout.separator(factor=UI_SPACER_FACTOR)

        row = layout.row()
        row.scale_y = 1
        row.operator("view3d.tm_make_test_icon_v2", text="Do a test render", icon=ICON_ICON)


class TM_PT_Items_IconBadgesV2(Panel):
    """Badges the converter draws onto the icon (not part of the rendered .tga, so not in the test render).
    Separate from the icon generation: badges are also drawn onto an icon that isn't re-generated"""
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = ""
    bl_idname = "TM_PT_Items_IconBadgesV2"
    bl_parent_id = "TM_PT_Items_ExportV2"

    @classmethod
    def poll(cls, context):
        return not is_convert_panel_active()

    def draw_header(self, context):
        tm_props = get_global_props()
        row = self.layout.row()
        row.enabled = tm_props.CB_icon_badges
        row.label(text="Icon Badges")

    def draw_header_preset(self, context):
        tm_props = get_global_props()
        row = self.layout.row(align=True)
        col = row.column(align=True)
        col.prop(tm_props, "CB_icon_badges", text="", icon=ICON_UPDATE)
        col = row.column(align=True)
        op = col.operator("view3d.tm_open_messagebox", text="", icon=ICON_QUESTION)
        op.link = ""
        op.title = "Icon Badges Help"
        op.infos = TM_OT_Settings_OpenMessageBox.get_text(
            "Small badges the converter draws onto the item icon",
            "-> Works on a newly rendered icon and on an existing one",
            "-> Top row: waypoint, moving, placement, lights, ...",
            "-> Bottom: physics, scale, gameplay effects",
            "-> Physics badge per collection: Auto or Fixed (collection > Icon)",
            "-> Badge Folder: your own PNGs (as big as Badge Size), a file named like a built-in badge replaces it:",
            "     moving.png, variant.png, lights.png, waypoint_Start.png, physics_Ice.png, ...",
            "-> physics_<name>.png with a new name: pick it as Custom in the collection's Fixed badges",
        )

    def draw(self, context):
        layout = self.layout
        tm_props = get_global_props()
        layout.enabled = tm_props.CB_icon_badges

        col = layout.column(align=True)
        col.label(text="Top")
        grid = col.grid_flow(columns=2, even_columns=True, align=True)
        for prop in ("CB_icon_badgeWaypoint", "CB_icon_badgeVariant", "CB_icon_badgeMoving", "CB_icon_badgePodium",
                     "CB_icon_badgeSpectator", "CB_icon_badgePlacement", "CB_icon_badgeParticleFx", "CB_icon_badgeLights", "CB_icon_badgeVegetTree",
                     "CB_icon_badgeEmbedded", "CB_icon_badgeLods"):
            grid.prop(tm_props, prop, toggle=True)

        col = layout.column(align=True)
        col.label(text="Bottom")
        grid = col.grid_flow(columns=2, even_columns=True, align=True)
        for prop in ("CB_icon_badgePhysics", "CB_icon_badgeGhost", "CB_icon_badgeEffect", "CB_icon_badgeScale"):
            grid.prop(tm_props, prop, toggle=True)
        row = col.row(align=True)
        row.enabled = tm_props.CB_icon_badgePhysics
        row.prop(tm_props, "NU_icon_badgePhysicsMax", text="Max physics badges (Auto)")

        col = layout.column(align=True)
        col.prop(tm_props, "NU_icon_badgeSize")

        col = layout.column(align=True)
        col.label(text="Own Badges")
        draw_path_field(col, tm_props, "ST_icon_badgeFolder", "ROOT", folder=True, relative=True, text="", placeholder="Folder with PNGs")
        if tm_props.ST_icon_badgeFolder.strip() and get_badge_folder() is None:
            row = col.row()
            row.alert = True
            row.label(text="Folder not found, using the built-in badges", icon="ERROR")

        row = layout.row()
        row.scale_y = 0.8
        row.label(text="Added during conversion, not in the test render", icon="INFO")
            
 