from ast import main
import re
import bpy
from bpy.types import (Panel)
from ..ui.widgets.panels import ViewPanelMixin

from ..ui.widgets.path_field import draw_path_field
from ..ui.drawers.export_results import draw_exported_item_name
from ..ui.drawers.placement import draw_item_placement_editor, draw_item_placement_template_selection
from ..utils.diagnostics import timed, performance

from ..operators.OT_Items_ExportV2 import TM_OT_Items_ExportV2
from ..utils.CustomImporter import get_convert_batch, get_convert_overview, is_batch_running

from ..operators.OT_Settings import TM_OT_Settings_OpenMessageBox

from ..utils.FunctionsV2      import *
from ..utils.Projects         import item_project
from ..utils.Wiki             import CONVERTER_EXTENDED
from ..properties.Functions   import is_convert_panel_active

class TM_PT_Items_ExportV2(ViewPanelMixin, Panel):
    view_id = "items_export_v2"
    view_label = "Export Items"

    bl_label   = "Export Items"
    bl_idname  = "TM_PT_Items_ExportV2"
    bl_context = "objectmode"
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_order = 30

    @classmethod
    def view_poll(self, context):
        tm_props = get_global_props()
        return tm_props.CB_blendermaniaV2 and is_selected_nadeoini_file_name_ok()


    def draw_header(self, context):
        layout = self.layout
        layout.label(icon=ICON_EXPORT)

    def draw_header_preset(self, context):
        layout = self.layout
        tm_props = get_global_props()
        row = layout.row(align=True)

        col = row.column(align=True)
        op = col.operator("view3d.tm_open_messagebox", text="", icon=ICON_QUESTION)
        op.link = ""
        op.title = "Export Help"
        op.infos = TM_OT_Settings_OpenMessageBox.get_text(
            f"Export and convert your items with the {CONVERTER_EXTENDED}",
            "1. Game: Trackmania 2020 or ManiaPlanet",
            "2. Folder: destination below Work/Items (items exported into a project: see Project panel)",
            "3. Limit by: items of the selected or of all visible objects",
            "4. Type: Prefab (all features) or MeshModeler (mesh only, editable in game)",
            "5. Export: converts every item found, or only the selected collections",
            "",
            "Collections are exported, not single objects:",
            "-> each item collection becomes one item",
            "",
            "Embed size = compressed item size + referenced files (textures, Texture.Gbx, ...)",
            "-> per item shown as '<item> +<files> kB', shared files count once in 'Embed all'",
            "-> game files (Nadeo materials) are not embedded and not counted",
            "Known embed size limits of a map:",
            f"-> Trackmania 2020: {MAX_EMBED_SIZE_TRACKMANIA2020} kilobytes (7 MB) on servers,",
            "----> no limit known for maps played offline",
            f"-> Maniaplanet: {MAX_EMBED_SIZE_MANIAPLANET} kilobytes",
            "",
            "Items using custom textures (own assets, internal game assets, Material Library):",
            "-> the editor embeds only the item, not the files it uses",
            "-> embed them into the map with EmbedItems, otherwise other players",
            "----> don't see the textures (shown after export when needed)",
            "-> 'Don't show again' hides it for this .blend, the (i) next to",
            "----> 'Items / files' shows it again",
        )


    def draw(self, context):
        tm_props = get_global_props()
        show_convert_panel = tm_props.CB_showConvertPanel
        show_invalid_materials_panel = tm_props.CB_showInvalidMatsPanel

        if show_invalid_materials_panel:
            draw_invalid_materials_panel(self)
        elif show_convert_panel:
            draw_convert_panel(self)
        else:
            draw_export_panel(self)

        
        

def draw_export_panel(self:Panel) -> None:
    layout = self.layout
    
    tm_props = get_global_props()

    exportFolderType        = tm_props.LI_exportFolderType
    project                 = item_project()        # the project is the folder then
    exportCustomFolder      = not project and str(exportFolderType).lower() == "custom"
    exportCustomFolderProp  = "ST_exportFolder_MP" if is_game_maniaplanet() else "ST_exportFolder_TM"
    exportType              = tm_props.LI_exportType
    exportActionIsSelected  = tm_props.LI_exportWhichObjs == "SELECTED"

    main_row = layout.row(align=True)
    
    left_col  = main_row.column(align=True)
    left_col.scale_x = 0.8
    
    left_col.label(text="Game")
    left_col.label(text="Folder")
    left_col.label(text="Limit by")
    left_col.label(text="Type")

    right_col = main_row.column(align=True)
    right_col.scale_x = 1

    
    right_col.prop(tm_props, "LI_gameType", text="")
    if project:
        right_col.label(text=f"Items/{project}", icon="PACKAGE")
    else:
        right_col.prop(tm_props, "LI_exportFolderType", text="")
    right_col.row().prop(tm_props, "LI_exportWhichObjs", expand=True)
    right_col.prop(tm_props, "LI_exportTargetType", text="")
    #right_col.prop(tm_props, "ST_materialLibPath", text="")


    # if is_game_trackmania2020():
    #         right_col.prop(tm_props, "CB_generateMeshAndShapeGBX", text="Meshmodeler importable", toggle=True, icon=ICON_IMPORT)
    
    if exportCustomFolder:
        row_path = layout.row()

        attr = getattr(tm_props, exportCustomFolderProp)

        if "/work/" not in fix_slash(attr.lower()):
            row_error= layout.row()
            row_error.alert = True
            row_error.label(text="Folder has to be in /Work/Items/ ...", icon=ICON_ERROR)
            row_path.alert=True

        if ".." in attr:
            row = layout.row()
            row.alert = True
            row.label(text="""Please use an absolute path!""", icon=ICON_ERROR)

        draw_path_field(row_path, tm_props, exportCustomFolderProp, "WORK_ITEMS", folder=True)

        # folder saved on another machine (shared .blend): export goes to this machine's Work/Items
        effective = get_export_path().rstrip("/")
        if attr and fix_slash(bpy.path.abspath(attr)).rstrip("/").lower() != effective.lower():
            col = layout.column(align=True)
            col.scale_y = 0.8
            col.label(text="Folder from another PC, exporting to:", icon=ICON_INFO)
            parts = re.split(r"/work/items", effective, maxsplit=1, flags=re.IGNORECASE)
            col.label(text=("Work/Items" + parts[1]) if len(parts) == 2 else effective)



    # simple export button

    selected_objects = bpy.context.selected_objects
    visible_objects  = bpy.context.visible_objects

    objs = selected_objects if exportActionIsSelected else visible_objects

    # counting the exportable collections per redraw kills performance -> name the scope instead of a count
    enableExportButton = len(objs) > 0

    if enableExportButton:
        text = "Export & Convert Selected" if exportActionIsSelected else "Export & Convert All Visible"
    else:
        text = "Nothing selected" if exportActionIsSelected else "Nothing visible"
    row = layout.row(align=True)
    row.scale_y = 1.5
    row.enabled = enableExportButton
    row.alert   = not enableExportButton #red button, 0 selected
    row.operator(TM_OT_Items_ExportV2.bl_idname, text=text, icon=ICON_CONVERT)

    row = layout.row(align=True)
    op = row.operator(TM_OT_Items_ExportV2.bl_idname, text="Export Selected Collections", icon="OUTLINER_COLLECTION")
    op.scope = "COLLECTIONS"





def draw_invalid_materials_panel(self:Panel) -> None:
    layout = self.layout
    tm_props = get_global_props()
    mats = get_invalid_materials_props()
    SPACER_FACTOR = 1

    invalid_count = len(mats)

    row = layout.row()
    row.alert = True
    row.label(text=f"""Export failed, {invalid_count} invalid material{"s" if invalid_count > 1 else ""} found!""")

    row = layout.row()
    row.operator("view3d.tm_closeinvalidmaterialpanel", text="Ok")

    op = row.operator("view3d.tm_open_messagebox", text="How to fix", icon=ICON_QUESTION)
    op.link = ""
    op.title = "How to fix"
    op.infos = TM_OT_Settings_OpenMessageBox.get_text(
        "Check the following:",
        f"""-> Link{" or BaseTexture" if is_game_maniaplanet() else ""} should not be None""",
        "-> PhysicsId should not be None when enabled",
        "----> If you use Physicsid, you can disable it here, then the default will be used", 
        "-> GameplayId should not be None when enabled",
        "----> If you use GameplayId, you can disable it here, then the default will be used", 
        "----> Most materials do not support GameplayId!", 
        "-> Update the material in the materials tab and export again",
        "----> Materials need some extra information to be exportable", 
        "----> You can add/update them(Link, PhysicId, etc..) with the addon", 
    )
    
    is_tm2020 = is_game_trackmania2020()
    is_maniaplanet = is_game_maniaplanet()

    for prop in mats:
        mat = prop.material

        if mat is None:
            continue

        box = layout.box()

        row = box.row()
        row.label(text=mat.name, icon=ICON_MATERIAL)

        row = box.row()
        col1 = row.column(align=True)
        col1.scale_x = 0.8
        col1.scale_y = 0.8
        col2 = row.column(align=True)
        col2.scale_y = 0.8

        # col1.label(text="Name")
        # col2.label(text=mat.name)

        # col1.separator(factor=SPACER_FACTOR)
        # col2.separator(factor=SPACER_FACTOR)
        
        col1.label(text="Link")
        valid_link = mat.link != ""
        col2.alert = not valid_link
        col2.label(text=(mat.link if valid_link else "None"))
        col2.alert = False

        if is_maniaplanet:
            col1.label(text="BaseTexture")
            valid_btex = mat.baseTexture != ""
            col2.label(text=(mat.baseTexture if valid_btex else "None"))

        col1.separator(factor=SPACER_FACTOR)
        col2.separator(factor=SPACER_FACTOR)

        col1.label(text="PhysicsId")
        valid_physicsId = mat.physicsId != ""
        use_physicsId   = mat.usePhysicsId
        col2.alert = use_physicsId and not valid_physicsId
        col2.label(text=(mat.physicsId if valid_physicsId else "None"))
        col2.alert = False

        col1.label(text="Use PhysicsId")
        col2.prop(mat, "usePhysicsId", text="")

        col1.separator(factor=SPACER_FACTOR)
        col2.separator(factor=SPACER_FACTOR)

        col1.label(text="GameplayId")
        valid_gameplayId = mat.gameplayId != ""
        use_gameplayId   = mat.useGameplayId
        col2.alert = use_gameplayId and not valid_gameplayId
        col2.label(text=(mat.gameplayId if valid_gameplayId else "None"))
        col2.alert = False

        col1.label(text="Use GameplayId")
        col2.prop(mat, "useGameplayId", text="")

        # col2.prop(prop, "material", text="")
        

def draw_embed_items_hint(layout, file_count: int) -> None:
    """exported items reference files outside the game packs (textures, Texture.Gbx): the map needs EmbedItems"""
    hint = layout.box()
    col = hint.column(align=True)
    col.scale_y = .8
    row = col.row(align=True)
    row.label(text=f"Items use {file_count} custom file(s) (textures, ...)", icon=ICON_INFO)
    row.operator("tm.toggle_embed_items_hint", text="", icon="X", emboss=False).hide = True
    col.label(text="The editor doesn't embed them into the map,")
    col.label(text="use EmbedItems so other players see them")
    row = hint.row(align=True)
    row.operator("wm.url_open", text="Get EmbedItems", icon=ICON_WEBSITE).url = URL_EMBED_ITEMS
    row.operator("tm.toggle_embed_items_hint", text="Don't show again").hide = True


def draw_convert_panel(self:Panel) -> None:
    layout = self.layout
    tm_props = get_global_props()

    atlest_1_convert_failed  = tm_props.NU_convertedError > 0
    converted                = tm_props.NU_convertedRaw
    convert_count            = tm_props.NU_convertCount
    convert_failed_count     = tm_props.NU_convertedError

    layout.separator(factor=UI_SPACER_FACTOR)
    box = layout.box()
    box.use_property_split = True

    overview = get_convert_overview()
    items_space = overview.items_kb
    shared_refs = overview.shared_refs
    refs_space = sum(shared_refs.values())

    MAX_EMBED_SIZE = MAX_EMBED_SIZE_TRACKMANIA2020 if is_game_trackmania2020() else MAX_EMBED_SIZE_MANIAPLANET

    embed_space = int(items_space + refs_space)
    embed_space_in_percent = int(embed_space / MAX_EMBED_SIZE * 100)

    row = box.row()
    row.scale_y = .7
    row.alert = embed_space > MAX_EMBED_SIZE
    row.label(text="Embed all:")
    limit_name = "of server limit" if is_game_trackmania2020() else "of limit"   # TM2020: 7 MB is the known server limit
    row.label(text=f"{embed_space} kB ({embed_space_in_percent}% {limit_name})")
    if shared_refs:
        row = box.row()
        row.scale_y = .7
        row.label(text="Items / files:")
        row.label(text=f"{int(items_space)} kB + {int(refs_space)} kB ({len(shared_refs)} files)")
        from ..operators.OT_AssetLibraries import embed_items_hint_hidden
        if embed_items_hint_hidden():
            # hidden for this file: small button brings it back
            row.operator("tm.toggle_embed_items_hint", text="", icon=ICON_INFO, emboss=False).hide = False
        else:
            draw_embed_items_hint(box, len(shared_refs))

    #progress bar
    convert_duration_since_start = tm_props.NU_convertDurationSinceStart
    prev_convert_time            = tm_props.NU_prevConvertDuration

    # convert time since start
    row = box.row()
    row.scale_y = .7
    row.label(text=f"""Duration:""")
    row.label(text=f"""{convert_duration_since_start}s """) #— {prev_convert_time}s?""")
    
    if atlest_1_convert_failed:
        row = box.row()
        row.scale_y = .7
        row.alert = True
        row.label(text=f"""Failed:""")
        row.label(text=f"""{convert_failed_count} of {convert_count}""")


    col = layout.column(align=True)
    row = col.row(align=True)
    # row.alert   = atlest_1_convert_failed
    row.prop(tm_props, "NU_converted", text=f"{converted} of {convert_count}")
    if is_batch_running():
        row.operator("view3d.tm_cancel_export", text="", icon=ICON_CANCEL)
    if (batch := get_convert_batch()) is not None and batch.messages:
        layout.operator("view3d.tm_show_export_messages", text=f"Show {len(batch.messages)} export message(s)", icon=ICON_INFO)

    row = col.row(align=True)
    # row.alert   = atlest_1_convert_failed
    row.scale_y = 1.25
    
    # SHOW ERROR BUTTON
    if(atlest_1_convert_failed):
        bcol = row.column(align=True)
        bcol.scale_x = 1.25
        bcol.operator("view3d.tm_open_convert_report", text="Show errors",  icon="HELP")
        bcol = row.column(align=True)
        bcol.operator("view3d.tm_create_bug_report", text="", icon="ERROR").items = "FAILED"
 

    # OK BUTTON
    bcol = row.column(align=True)
    bcol.enabled = True # if any([convertDone, stopConverting]) else False
    bcol.operator("view3d.tm_closeconvertsubpanel", text="OK", icon=ICON_SUCCESS)


    # CONVERT AGAIN BUTTON
    if atlest_1_convert_failed:
        row = layout.row()
        row.scale_y = 1.5
        row.alert = True
        row.operator("view3d.tm_export_failed_ones_v2", text="Convert failed ones again", icon=ICON_CONVERT)

    if overview.count > 1:
        layout.row().prop(tm_props, "LI_convertSort")

    # split = layout.row(align=True).split(factor=.6)
    split = layout.row(align=True).split(factor=.75)
    left = split.column()
    right = split.column()

    row = left.row()
    row.enabled = False
    col = row.column().label(text="", icon="BLANK1")
    col = row.column().label(text=f"""Name""")
    col = row.column()
    col.alignment = "RIGHT"
    col.label(text=f"""Time""")
    
    row = right.row()
    row.enabled = False
    rsplit = row.split(factor=1)
    # rsplit = row.split(factor=.6)
    col = rsplit.column()
    col.alignment = "RIGHT"
    col.label(text=f"""Embed""")
    # col = rsplit.column()
    # col.alignment = "RIGHT"
    # col.label(text=f"""%""")

    items = get_convert_items_props()
    for index in overview.rows:
        if index >= len(items):
            break
        item = items[index]
        duration = str(int(item.convert_duration))+"s" if item.converted and not item.failed else ".."
        embed_size = f"{int(item.embed_size)}" if item.embed_size > 0 else ".."
        if item.embed_refs_size > 0:
            embed_size += f" +{int(item.embed_refs_size)}"  # + referenced textures etc.
        embed_size_percent = f" {int(item.embed_size / MAX_EMBED_SIZE * 100)}" if item.embed_size > 0 else ".."

        row = left.row()
        row.alert = item.failed

        # state RUNNING | SUCCESS | FAILURE
        col = row.column()
        col.label(text=f"", icon=item.icon)
            
        draw_exported_item_name(row.column(), item)

        # convert duration in seconds
        col = row.column()
        # col.scale_x = 0.3
        col.alignment = "RIGHT"
        col.label(text=f"""{duration}""")
            
        # # split = right.split(factor=.6)

        row = right.row()
        row.alert = item.failed

        # rsplit = row.split(factor=.6)
        rsplit = row.split(factor=1)
            
        col = rsplit.column()
        col.alignment = "RIGHT"
        col.label(text=f"""{embed_size} kB""")

        # col = rsplit.column()
        # col.alignment = "RIGHT"
        # col.label(text=f"""{embed_size_percent}""")

    if (more := overview.count - len(overview.rows)) > 0:
        layout.label(text=f"... and {more} more items")

    draw_far_reference_notes(layout, overview)


def draw_far_reference_notes(layout, overview) -> None:
    """asset files too far above an item (AssetFolderLinks: max 4 up, depth + up <= 10): links made / warnings"""
    if not overview.warnings and not overview.notes:
        return
    box = layout.box()
    col = box.column(align=True)
    if overview.warnings:
        col.label(text="Far asset files: these items won't work in the editor", icon="ERROR")
    else:
        col.label(text="Far asset files: reached through folder links", icon="LINKED")
    for found, alert in ((overview.warnings, True), (overview.notes, False)):
        for number, (line, names) in enumerate(found.items()):
            row = col.row()
            row.alert = alert
            if number >= 20:
                row.label(text=f"... and {len(found) - number} more")
                break
            others = f" and {len(names) - 1} more" if len(names) > 1 else ""
            row.label(text=f"{names[0]}{others}: {line}")


class TM_PT_ExportV2_Options(Panel):
    """general export options (checks, what the converter may generate), collapsed by default"""
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = "Options"
    bl_idname = "TM_PT_ExportV2_Options"
    bl_parent_id = "TM_PT_Items_ExportV2"

    @classmethod
    def poll(cls, context):
        # the export panel shows the conversion results instead of the settings after an export
        return not is_convert_panel_active()

    def draw(self, context):
        tm_props = get_global_props()
        col = self.layout.column()
        col.prop(tm_props, "CB_errorOnMeshesWithoutMaterial")
        col.prop(tm_props, "CB_assetFolderLinks")
        col.prop(tm_props, "CB_shareFxEmitters")
        col.prop(tm_props, "CB_discardAttachedCollision")
        col.prop(tm_props, "CB_exportInBackground")
        row = col.split(factor=0.65, align=True)
        row.label(text="Moving w/o collision")
        row.prop(tm_props, "LI_movingMissingCollision", text="")


class TM_PT_ExportV2_Placement(Panel):
    # region bl_
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_label = "Placement Configuration"
    bl_idname = "TM_PT_ExportV2_Placement"
    bl_parent_id = "TM_PT_Items_ExportV2"
    # endregion

    @classmethod
    def poll(cls, context):
        # the export panel shows the conversion results instead of the settings after an export
        return not is_convert_panel_active()

    # def draw_header(self, context):
    #     layout = self.layout
    #     tm_props = get_global_props()


    def draw_header_preset(self, context):
        layout = self.layout
        tm_props = get_global_props()
        row = layout.row(align=True)

        col = row.column(align=True)
        col.prop(tm_props, "CB_cfg_ignore_assigned_templates",         text="Force", icon=ICON_UPDATE,)

        col = row.column(align=True)
        op = col.operator("view3d.tm_open_messagebox", text="", icon=ICON_QUESTION)
        op.link = ""
        op.title = "Placement Configuration Help"
        op.infos = TM_OT_Settings_OpenMessageBox.get_text(
            "Here you can configure the global exported item placement",
            "-> This will only be used if 'Force' is enabled, or the collection has 'Auto' enabled.",
            "",
            "Simple config",
            "-> Choose a placement value for X and Y axis in meters",
            "-> Choose a placement value for the Z axis in meters (one block in-game is 32x32x8 meters)",
            "-> 'Ghostmode' will allow you to place it inside/ontop other objects",
            "-> 'Auto Rotation' will auto rotate your object based on the location (grid X, Y & Z needs to be 0 or magnet)",
            "",
            "Advanced config",
            "-> You can sync the placement settings for X, Y & Z ",
            "-> Set the placement params for X, Y & Z ",
            "-> Set the placement offset (0 is recommended from docs) ",
            "-> 'Ghostmode' will allow you to place it inside/ontop other objects",
            "-> 'Auto Rotation' will auto rotate your object based on the location (grid X, Y & Z needs to be 0 or magnet)",
            "-> 'Not on Item' the item cannot be placed on another item",
            "-> 'One Axis Rotation' the item can only be rotated around the Z axis (! might be wrong)",
            "-> 'Pivots' are placement variants, aka offsets from the original origin (choose custom positions)",
            "----> If the switch is activated, you need to manually pivot with the Q/A key",
            "----> Snap distance will snap other items to this pivot", 
            # "-> ",
            # "-> ",
            # "-> ",
            # "-> ",
            # "----> ", 
            # "----> ", 
            # "----> ", 
            # "----> ", 

        )        
    
    def draw(self, context):
        layout = self.layout
        tm_props        = get_global_props()

        item_config = tm_props.PT_cfg_export_config

        placement_ref = getattr(item_config, "placement")

        row = layout.row(align=True)
        row.prop_enum(placement_ref, "mode", 'TEMPLATE')
        row.prop_enum(placement_ref, "mode", 'CUSTOM')
        mode = placement_ref.mode
        if mode == 'AUTO':
            placement_ref.mode = 'CUSTOM'
        if mode == 'CUSTOM':
            draw_item_placement_editor(layout, context, placement_ref.placement, section="Placement")
        if mode == 'TEMPLATE':
            draw_item_placement_template_selection(layout, context, placement_ref, section="Placement Template")




