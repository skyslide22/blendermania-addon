
import bpy
import bpy.utils.previews
from bpy.props import *

from ..properties.ItemConfigProperties import ItemConfigProperties

from .PlacementProperties   import *
from .PlacementPatchProperties   import *
from ..utils.Descriptions   import *
from .Functions             import *
from .MapObjectProperties   import *
from ..utils.Animations import *
from ..utils.Wiki import NAME_CLASSIC, NAME_EXTENDED, CONVERTER_CLASSIC, CONVERTER_EXTENDED



# def get_itemxml_template_names(self, context) -> list:#
#     return context.scene.tm_props_itemxml_templates.templates_ui.to_list() or ERROR_ENUM_PROPS


def _make_texsrc_abspath(self, context):
    path = self.ST_TextureSource
    if path.startswith("//"):
        self.ST_TextureSource = bpy.path.abspath(path)


def _set_ST_materialAddName_when_select_link(self, context):
    tm_props = get_global_props()
    if tm_props.LI_materialAction == "CREATE":
        self.ST_materialAddName = tm_props.ST_selectedLinkedMat


def _sync_material_collection_library(self, context):
    tm_props = get_global_props()
    if getattr(self, "LI_materialCollectionLibrary", None):
        # the link enum index is stored as number, a new collection has a different list -> select its first link
        from ..utils.materialLib import get_materiallibrary_material_names, sync_link_search_collection
        names = get_materiallibrary_material_names(str(self.LI_materialCollectionLibrary))
        if names:
            try:    self.LI_materialLinkLibrary = names[0]
            except  TypeError: pass
        sync_link_search_collection(str(self.LI_materialCollectionLibrary))
        redraw_all_panels()

def _save_settings(self, context):
    from ..operators.OT_Settings import saveDefaultSettingsJSON
    saveDefaultSettingsJSON()


def _update_materiallib_path(self, context):
    from ..utils.materialLib import reset_materiallibrary_cache
    reset_materiallibrary_cache()
    gameTypeGotUpdated()
    _sync_material_collection_library(self, context)


def _get_ST_materialLinkSearchLibrary(self) -> str:
    try:    return str(self.LI_materialLinkLibrary)
    except  Exception: return ""


def _set_ST_materialLinkSearchLibrary(self, value: str) -> None:
    """V2 link search field: only existing links of the selected collection can be chosen"""
    from ..utils.materialLib import get_materiallibrary_material_names
    names = get_materiallibrary_material_names(str(self.LI_materialCollectionLibrary))
    if value not in names and value:
        # a Material Library asset dropped from the Asset Browser types its name (TM_RoadTech_asset): its MaterialLib name
        try:
            from ..utils.MaterialAssetsLibrary import materiallib_entry_for_asset
            found = materiallib_entry_for_asset(value)
        except Exception:
            found = None
        if found is not None and found[1] in names:
            value = found[1]
    if value in names:
        self.LI_materialLinkLibrary = value


def _set_ST_materialAddName_when_select_link_library(self, context):
    tm_props = get_global_props()
    if tm_props.LI_materialAction == "CREATE":
        self.ST_materialAddName = str(tm_props.LI_materialLinkLibrary)
    # a link that takes a color starts with the color override on (loading a material sets its own value afterwards)
    from ..utils.materialLib import material_supports_color
    try:
        if material_supports_color(str(self.LI_materialLinkLibrary), str(self.LI_materialCollectionLibrary)):
            self.CB_materialUseCustomColor = True
    except Exception as e:
        debug(f"color check of link failed: {e}")


def _set_CB_cfg_alignToWorldDir_when_set_interior(self, context):
    tm_props = get_global_props()
    if tm_props.CB_cfg_alignToInterior is True:
        tm_props.CB_cfg_alignToWorldDir = False

def _set_CB_cfg_alignToInterior_when_set_world(self, context):
    tm_props = get_global_props()
    if tm_props.CB_cfg_alignToWorldDir is True:
        tm_props.CB_cfg_alignToInterior = False


#? CB = CheckBox => BoolProperty
#? LI = List     => EnumProperty
#? NU = Number   => IntProperty, FloatProperty
#? ST = String   => StringProperty

class PannelsPropertyGroup(bpy.types.PropertyGroup):
    """general trackmania properties"""
    LI_gameType                 : EnumProperty(  name="Game",    items=getGameTypes(),   update=gameTypeGotUpdated, default=GAMETYPE_TRACKMANIA2020)
    ST_nadeoIniFile_MP          : StringProperty(name="",        subtype="FILE_PATH",    update=lambda s, c: updateINI("ST_nadeoIniFile_MP"), default=defaultINI("ST_nadeoIniFile_MP"))
    ST_nadeoIniFile_TM          : StringProperty(name="",        subtype="FILE_PATH",    update=lambda s, c: updateINI("ST_nadeoIniFile_TM"), default=defaultINI("ST_nadeoIniFile_TM"))
    ST_author                   : StringProperty(name="Author",  default="")
    CB_nadeoImporterIsInstalled : BoolProperty(  name="NadeoImporter installed", default=False)
    NU_nadeoImporterDLProgress  : FloatProperty( min=0, max=100, default=0, subtype="PERCENTAGE", update=redraw_panels)
    CB_nadeoImporterDLRunning   : BoolProperty(  default=False,  update=redraw_panels)
    ST_nadeoImporterDLError     : StringProperty(name="Status",  default="", update=redraw_panels)
    CB_nadeoImporterDLshow      : BoolProperty(  default=False,  update=redraw_panels)
    LI_nadeoImporters_MP        : EnumProperty(items=getNadeoImportersManiaplanet(), name="Select NadeoImporter Version")
    ST_nadeoImporter_MP_current : StringProperty("None found")
    LI_nadeoImporters_TM        : EnumProperty(items=getNadeoImportersTrackmania2020(), name="Select NadeoImporter Version")
    ST_nadeoImporter_TM_current : StringProperty("None found")
    CB_NadeoLibParseFailed      : BoolProperty("NadeoMatLib.txt parse attempt", default=False)
    LI_blenderGridSize          : EnumProperty(items=getGridSizes(),         default=3, update=apply_custom_blender_grid_size)
    LI_blenderGridSizeDivision  : EnumProperty(items=getGridDivisionSizes(), default=3, update=apply_custom_blender_grid_size)
    LI_blenderClipStart         : EnumProperty(items=getClipStartSizes(),    default=1, update=apply_custom_blender_clip_start_end)
    LI_blenderClipEnd           : EnumProperty(items=getClipEndSizes(),      default=1, update=apply_custom_blender_clip_start_end)

    # stored flag (kept for saved files): True = Standard workflow, False = Legacy
    CB_blendermaniaV2           : BoolProperty(  name=NAME_EXTENDED, default=True, description=f"On: {NAME_EXTENDED} ({CONVERTER_EXTENDED}). Off: {NAME_CLASSIC} ({CONVERTER_CLASSIC})", update=lambda s, c: disable_animation_preview())
    # the checkbox shown in Settings, inverse view of CB_blendermaniaV2
    CB_legacyWorkflow           : BoolProperty(  name=NAME_CLASSIC, description=f"On: {NAME_CLASSIC}, the original workflow that exports with the {CONVERTER_CLASSIC} (Nadeo's NadeoImporter.exe), UI unchanged. Off (default): {NAME_EXTENDED}, exports with the {CONVERTER_EXTENDED} (variants, tree models, FX, assets, attachments)",
                                                 get=lambda s: not s.CB_blendermaniaV2,
                                                 set=lambda s, v: setattr(s, "CB_blendermaniaV2", not v))


    # textures
    CB_modwork_tm_stadium_enabled     : BoolProperty(default=False)
    CB_modwork_mp_stadium_enabled     : BoolProperty(default=False)
    CB_modwork_mp_canyon_enabled      : BoolProperty(default=False)
    CB_modwork_mp_valley_enabled      : BoolProperty(default=False)
    CB_modwork_mp_lagoon_enabled      : BoolProperty(default=False)
    CB_modwork_mp_shootmania_enabled  : BoolProperty(default=False)

    #performance
    CB_allow_complex_panel_drawing: BoolProperty(default=True)
    CB_compress_blendfile:          BoolProperty(default=True)

    #settings
    CB_allow_dangerous_manual_manipulations: BoolProperty(default=False)
    LI_dangerous_manual_manipulation_mat: PointerProperty(type=bpy.types.Material)
    LI_dangerous_manual_manipulation_types: EnumProperty(items=get_dangerous_manual_manipulation_types())


    CB_addonUpdateDLRunning   : BoolProperty(       default=False,  update=redraw_panels)
    NU_addonUpdateDLProgress  : FloatProperty(      min=0, max=100, default=0, subtype="PERCENTAGE", update=redraw_panels)
    ST_addonUpdateDLmsg       : StringProperty(     name="Status",  default="", update=redraw_panels)
    CB_addonUpdateDLshow      : BoolProperty(       default=False,  update=redraw_panels)

    #map manipulation
    ST_map_filepath           : StringProperty(name="Map file", default="")   # path fields without subtype: ui/widgets/path_field.py
    CB_map_use_overwrite      : BoolProperty(name="Overwrite selected map", default=False)
    ST_map_suffix             : StringProperty(name="Suffix", default="_modified", update=update_ST_map_suffix)
    PT_map_collection         : PointerProperty(type=bpy.types.Collection)
    PT_map_object             : PointerProperty(type=MapObjectProperties)
    CB_map_clean_blocks       : BoolProperty(name="Clean existed blocks", default=False, description="Blocks are very unstable at the moment")
    CB_map_clean_items        : BoolProperty(name="Clean existed items", default=True)
    ST_map_clip_name          : StringProperty(name="", search=provide_current_map_mt_clip_names)
    # map other
    CB_map_use_grid_helper:             BoolProperty(default=False, name="Map Grid Helper",     update=on_grid_helper_toggle)
    LI_map_grid_helper_area_size_xy:    EnumProperty(items=get_grid_helper_area_sizes_xy(),     name="Area Size", default=1)
    LI_map_grid_helper_area_size_z:     EnumProperty(items=get_grid_helper_area_sizes_z(),      name="Area Size", default=1)
    LI_map_grid_helper_area_min_step:   EnumProperty(items=get_grid_helper_min_steps(),         name="Area Size", default=1)
    CB_map_use_volume_helper:           BoolProperty(default=False, name="Map Volume Helper",   update=on_map_volume_helper_toggle)
    LI_map_volume_helper_xy:            EnumProperty(items=get_map_volume_sizes_xy(),           name="Volume Size", default=1, update=on_map_volume_area_xy_changed)
    LI_map_volume_helper_z:             EnumProperty(items=get_map_volume_sizes_z(),            name="Volume Size", default=1, update=on_map_volume_area_z_changed)


    #object manipulation
    NU_objMplScaleFrom      : IntProperty(default=7, min=1, max=20)
    NU_objMplScaleTo        : IntProperty(default=4, min=1, max=20)
    NU_objMplScaleFactor    : IntProperty(default=4, min=1, max=20)
    CB_objMplScaleRecursive : BoolProperty(default=True, description="Affect child collections")

    #scale
    LI_objMplScaleType : EnumProperty(items=[("Formula", "Formula", ""),("Values", "Values", "")], name="Scale Type", default="Formula")

    #visibility and selection controls toggle
    CB_visSel_use_visibility       : BoolProperty(name="", default=False, description="Switch between Visibility and Selection Controls")

    #editor trails
    CB_etrail_overwriteOnImport         : BoolProperty(default=True)
    NU_etrail_animationProgress         : FloatProperty(min=0, max=100, default=0, subtype="PERCENTAGE")


    # manipulations
    NU_objMpl_lods_index:       IntProperty()
    CB_objMpl_show_moving_tex        : BoolProperty(default=False)
    CB_objMpl_show_moving_tex_anims        : BoolProperty(default=False)

    #export
    LI_exportType               : EnumProperty(items=getExportTypes(),        name="Action", default=1)
    LI_exportFolderType         : EnumProperty(items=getExportFolderTypes,    name="Folder", default=0)
    ST_exportFolder_MP          : StringProperty(name="Folder", default="") #update=lambda self, context: makeItemsPathRelative("ST_exportFolder")
    ST_exportFolder_TM          : StringProperty(name="Folder", default="") #update=lambda self, context: makeItemsPathRelative("ST_exportFolder")
    LI_exportWhichObjs          : EnumProperty(items=getExportWhichObjects(), name="Export by?")
    LI_exportValidTypes         : EnumProperty(name="Export",      items=getExportWhichObjTypes())
    NU_exportObjScale           : FloatProperty(name="Scale", min=0, soft_max=16)
    NU_multiScaleExportFactor   : FloatProperty(name="Steps", min=0, soft_max=8, default=0.25)
    CB_useMultiScaleExport      : BoolProperty(default=True, name="Scale exports", description=DESC_MULTI_SCALE_EXPORT)
    CB_overwriteMultiScaleFactor: BoolProperty(default=False, name="Step factor" , description=DESC_MULTI_SCALE_EXPORT)

    ST_pakExtractPath           : StringProperty(name="Pak Extract", default="", subtype="DIR_PATH", update=_save_settings,
                                                 description="Folder of an extracted game pak (contains GameData/ and pak.index.json), used to build the internal game asset library")
    ST_materialLibPath          : StringProperty(name="MaterialLib Path", default=DEFAULT_MATERIAL_LIB_FILEPATH_TM2020,   subtype="FILE_PATH", update=_update_materiallib_path) #update=lambda self, context: makeItemsPathRelative("ST_exportFolder")

    LI_exportTargetType         : EnumProperty(items=[(ItemModel.Prefab, "Prefab", "Supports all features. Not editable in MeshModeler."), (ItemModel.MeshModeler, "MeshModeler", "Only Mesh and limited features. Can be edited in MeshModeler.")], name="Target Type", default=ItemModel.Prefab, description="Prefab = All features, MeshModeler = Only limited features, editable in MeshModeler.")
    
    #convert
    NU_convertCount              : IntProperty(min=0,               default=0, update=redraw_panels)
    NU_convertedRaw              : IntProperty(min=0,               default=0, update=redraw_panels)
    NU_converted                 : IntProperty(min=0, max=100,      default=0, subtype="PERCENTAGE", update=redraw_panels) 
    NU_convertedSuccess          : IntProperty(min=0,               default=0, update=redraw_panels)
    NU_convertedError            : IntProperty(min=0,               default=0, update=redraw_panels)
    ST_convertedErrorList        : StringProperty(default="",       update=redraw_panels)
    LI_convertSort               : EnumProperty(name="Sort by", description="Order of the exported items", items=[
                                                    ("EXPORT", "Export Order", "In the order they were exported"),
                                                    ("FAILED", "Failed First", "Failed items first, then the waiting ones"),
                                                    ("NAME",   "Name",         "By name"),
                                                    ("SIZE",   "Size",         "Largest items first, with the files they use")])
    CB_showConvertPanel          : BoolProperty(default=False,      update=redraw_panels)
    CB_stopAllNextConverts       : BoolProperty(default=False,      update=redraw_panels, name="Stop all next converts")
    CB_converting                : BoolProperty(default=False,      update=redraw_panels)
    
    # obsolete
    CB_convertMultiThreaded      : BoolProperty(default=False,      update=redraw_panels, description="Don't convert all at the same time (converts can be cancelled")
    # obsolete
    CB_notifyPopupWhenDone       : BoolProperty(default=True,       name="Notify toast when done")
    
    NU_convertDurationSinceStart : IntProperty(min=-1,              default=-1,   update=redraw_panels)
    NU_convertStartedAt          : IntProperty(min=-1,              default=-1,   update=redraw_panels)
    NU_currentConvertDuration    : IntProperty(min=0,               default=0,    update=redraw_panels)
    NU_prevConvertDuration       : IntProperty(min=0,               default=0,    update=redraw_panels)
    CB_generateMeshAndShapeGBX   : BoolProperty(default=False,      update=redraw_panels, description="To import your item in meshmodeler, those 2 additional files are required")

    #import
    LI_importMatFailed        : StringProperty()
    LI_importType             : EnumProperty(items=getImportTypes())
    CB_importFolderRecursive  : BoolProperty(name="Recursive", default=False)

    #icons
    CB_icon_overwriteIcons  : BoolProperty(name="Overwrite Icons",        default=True, update=redraw_panels)
    LI_icon_perspective     : EnumProperty(items=getIconPerspectives(),   name="Perspective")
    LI_icon_world           : EnumProperty(items=getIconWorlds(),         name="World", default="STANDARD")
    LI_icon_pxDimension     : EnumProperty(items=getIconPXdimensions(),   name="Size")
    NU_icon_padding         : IntProperty(min=0, max=100,     default=80, subtype="PERCENTAGE", update=redraw_panels) 
    NU_icon_bgColor         : FloatVectorProperty(name='BG Color',        subtype='COLOR', min=0, max=1, size=4, default=(1,1,1,1), update=updateWorldBG)
    # applied only while an icon renders (the scene's own render/world settings are restored afterwards)
    CB_icon_transparentBG   : BoolProperty(name="Transparent Background", default=False,
                                           description="Render the icon without background (only for the icon, the scene setting is not changed)")
    CB_icon_worldBackground : BoolProperty(name="World Background", default=True,
                                           description="Show the world (HDRI/Trackmania sky) behind the icon, otherwise the background color (lighting stays the world's)")
    LI_icon_background      : EnumProperty(name="Background", get=get_icon_background, set=set_icon_background, items=[
                                               ("NONE",  "None",  "Transparent background", "GHOST_DISABLED", 0),
                                               ("WORLD", "World", "The world (HDRI/sky) behind the item", "WORLD", 1),
                                               ("COLOR", "Color", "Solid background color, the world still lights the item", "COLOR", 2)],
                                           description="Icon background (only for the icon, the scene settings are not changed)")
    ST_icon_hdri            : StringProperty(name="HDRI", default="forest.exr", search=search_icon_hdris, search_options={'SORT'},
                                             description="World HDRI from Blender's studio lights: the built-in ones, your own and installed HDRI extensions (e.g. BigthirstyTM Studio Lights)")
    NU_icon_hdriRotation    : FloatProperty(name="Rotation", default=0.0, subtype="ANGLE", description="Rotation of the HDRI around the up axis")
    ST_icon_viewTransform   : StringProperty(name="Style", default="")   # "" = the scene's, stored by name, edited via LI_icon_viewTransform
    LI_icon_viewTransform   : EnumProperty(name="Style", items=icon_view_transform_items, get=get_icon_view_transform, set=set_icon_view_transform,
                                           description="Color view transform of the icon (only for the icon, the scene's color management is not changed). Standard keeps colors as picked, AgX/Filmic tone map and desaturate")
    NU_icon_hdriStrength    : FloatProperty(name="Strength", default=1.0, min=0.0, soft_max=5.0, description="Light strength of the HDRI")
    # icon badges: drawn by the converter onto the item's icon (the rendered .tga stays clean), sent as IconBadges in the item config
    CB_icon_badges          : BoolProperty(name="Badges",      default=True, update=redraw_panels,
                                           description="Draw small badges onto the item icon showing what's inside the item (waypoint, moving, effect, scale, ...)")
    ST_icon_badgeFolder     : StringProperty(name="Badge Folder", default="", update=redraw_panels,
                                             description="Optional folder with your own badge PNGs (drawn at the badge size, 12x12 by default). A file named like a built-in badge (e.g. moving.png, waypoint_Start.png, physics_Ice.png) replaces it, "
                                                         "physics_<name>.png with a new name can be picked as Custom in the collection's fixed physics badges. Empty = built-in badges")
    NU_icon_badgeSize       : IntProperty(name="Badge Size", default=12, min=8, max=24, subtype="PIXEL",
                                          description="Size of the waypoint, top row, physics and ghost badges on the 64 px icon. Bigger badges leave room for fewer of them. "
                                                      "The built-in badges are drawn for 12 px (24 px also stays sharp), own badges stay sharp when drawn at this size")
    CB_icon_badgeWaypoint   : BoolProperty(name="Waypoint",    default=True, description="Top-left: start, finish, checkpoint, multilap, dispenser")
    CB_icon_badgeVariant    : BoolProperty(name="Variants",    default=True, description="Top row: the item is a variant item")
    CB_icon_badgeMoving     : BoolProperty(name="Moving",      default=True, description="Top row: the item has moving groups")
    CB_icon_badgePodium     : BoolProperty(name="Podium",      default=True, description="Top row: the item has podium slots")
    CB_icon_badgeSpectator  : BoolProperty(name="Spectators",  default=True, description="Top row: the item spawns spectators")
    CB_icon_badgePlacement  : BoolProperty(name="Placement",   default=True, description="Top row: complex placement (attaches to placement groups or has patch layouts)")
    CB_icon_badgeParticleFx : BoolProperty(name="FX", default=True, description="Top row: the item has FX (one badge: particles, sound, or both)")
    CB_icon_badgeLights     : BoolProperty(name="Lights",      default=True, description="Top row: the item has lights (moon = night only)")
    CB_icon_badgeVegetTree  : BoolProperty(name="Veget Tree",  default=True, description="Top row: the item has vegetation trees")
    CB_icon_badgeEmbedded   : BoolProperty(name="Embedded",    default=True, description="Top row: the item uses own textures/assets, which get embedded into the map")
    CB_icon_badgeLods       : BoolProperty(name="LODs",        default=False, description="Top row: the item has LODs")
    CB_icon_badgeEffect     : BoolProperty(name="Effect",      default=True, description="Bottom-right: gameplay effect of a trigger or surface (turbo, reset, ...)")
    CB_icon_badgePhysics    : BoolProperty(name="Physics",     default=True, description="Left edge: surface physics, the most special ones of the item first (Auto mode of the collection's Icon panel)")
    NU_icon_badgePhysicsMax : IntProperty(name="Max Physics",  default=2, min=1, max=4,
                                          description="How many physics badges Auto mode stacks up the left edge, by priority")
    CB_icon_badgeGhost      : BoolProperty(name="Ghost",       default=True, description="Bottom-left: nothing of the item collides")
    CB_icon_badgeScale      : BoolProperty(name="Scale",       default=True, description="Bottom: scale of the item in percent (scaled exports, hidden at 100%)")
    # obsolete
    CB_icon_genIcons        : BoolProperty(name="Generate Icons",         default=True, update=redraw_panels)

    # export validation
    CB_errorOnMeshesWithoutMaterial : BoolProperty(name="Error on meshes without material",
        description="Skip an item and show an error when one of its meshes has faces without a material. "
                    "Otherwise those meshes are silently left out of the item. Triggers, spawns and helper objects "
                    "(origin, pivot, magnet, icon only) need no material and are not checked",
        default=False)
    CB_exportInBackground : BoolProperty(name="Export in background",
        description="Bigger exports run in hidden Blender processes that open the saved file, so you can keep working. "
                    "Changes made after the export started are not part of it. Off: Blender is blocked while exporting",
        default=True, update=redraw_panels)
    CB_assetFolderLinks : BoolProperty(name="Folder links for far assets",
        description="The game only loads asset files (textures, sounds of the asset library) that are close enough "
                    "above an item: at most 4 folders, and item depth + folders up at most 10. On: a folder link "
                    "(junction) to the library is made close enough above the item and the item uses it (no copies, "
                    "works in the editor, maps embed it normally). Off: only a warning",
        default=True)
    CB_shareFxEmitters : BoolProperty(name="Share FX emitters",
        description="A map can hold about 1000 particle emitters of different items, with more some effects keep glowing. "
                    "On: emitters with equal settings are saved once, in _Blendermania/GbxAssets/FxEmitters, "
                    "and count once for all items in the same folder (position, timing and colour can differ). "
                    "The items need these files, like their textures. Off: every item holds its own copies, "
                    "except items with FX Color Skins, they always need the files",
        default=True)
    CB_discardAttachedCollision : BoolProperty(name="Discard collision of relative groups",
        description="Moving groups with a Parent Group have no collision in the game. On: their collision shape is left out "
                    "of the item (one tiny placeholder instead, the game needs one), which makes it smaller. "
                    "Shared parts keep theirs. Off: the shapes are written, although nothing hits them",
        default=True)
    # a dyna needs collision (the game crashes without): what the converter generates for a moving group that has none
    # of its own and no collision-only shared part in it. Real collision, so only on request (not guaranteed unhittable)
    LI_movingMissingCollision : EnumProperty(name="Moving Group w/o Collision",
        description="What the converter does with a moving group that has no collision of its own "
                    "(no collidable mesh, no collision-only shared part in it). The game needs collision on every moving group",
        items=[
            ("NONE",  "Error",       "The item fails: make a mesh collidable or add a collision-only shared part"),
            ("POINT", "Point",       "Generate one zero-area triangle in the middle of the group's meshes. "
                                     "Not noticed in game tests, but it is real collision"),
            ("BELOW", "10 km Below", "Generate one zero-area triangle 10 km below the group's meshes (along the group's own "
                                     "down axis: a rotating group swings it around). Out of reach, but still real collision"),
        ],
        default="NONE")

    #uvmaps
    CB_uv_genLightMap             : BoolProperty(name="Overwrite LightMap",                        default=True,       update=redraw_panels)
    CB_uv_fixLightMap               : BoolProperty(name="Re-generate only when the lightmap uv layer has overlapping islands",                  default=False,       update=redraw_panels)
    NU_uv_angleLimitLM              : FloatProperty(name="Angle Limit",                             default=radians(89.0),    min=0, max=radians(89.0), subtype="ANGLE")
    NU_uv_islandMarginLM            : FloatProperty(name="Island Margin",                           default=0.1,        min=0, max=1)
    NU_uv_areaWeightLM              : FloatProperty(name="Area Weight",                             default=0.0,        min=0, max=1)
    CB_uv_correctAspectLM           : BoolProperty(name="Correct Aspect",                           default=True,       update=redraw_panels)
    CB_uv_scaleToBoundsLM           : BoolProperty(name="Scale To Bounds",                          default=False,      update=redraw_panels)
    CB_uv_genBaseMaterialCubeMap    : BoolProperty(name="Generate BaseMaterial with Cube Project",  default=False,      update=redraw_panels)
    NU_uv_cubeProjectSize           : FloatProperty(name="Cube Project",                            default=0.2,        min=0, max=100)
    
    #workspaces
    LI_workspaces : EnumProperty(items=getWorkspaceNames, name="Workspace", default=3)

    #xml
    LI_xml_simpleOrAdvanced     : EnumProperty(items=get_itemxml_display_menu())
    LI_xml_simpleGridXY         : EnumProperty(items=getSimpleGridParams())
    LI_xml_simpleGridZ          : EnumProperty(items=getSimpleGridParams())
    CB_xml_syncGridLevi         : BoolProperty(name="Sync Grid & Levi steps",   default=True)
    CB_xml_overwriteMeshXML     : BoolProperty(name="Overwrite Mesh XML",       default=True, update=redraw_panels)
    CB_xml_overwriteItemXML     : BoolProperty(name="Overwrite Item XML",       default=True, update=redraw_panels)
    # both obsolete
    CB_xml_genItemXML           : BoolProperty(name="Generate Item XML",        default=True, update=redraw_panels)
    CB_xml_genMeshXML           : BoolProperty(name="Generate Mesh XML",        default=True, update=redraw_panels)
    
    LI_xml_meshtype             : EnumProperty( name="Type",                    items=getMeshXMLType())
    NU_xml_scale                : FloatProperty(name="Obj Scales",               default=1.0, min=0, soft_max=256, step=100)
    CB_xml_scale                : BoolProperty( name="Obj Scale",               default=False)
    CB_xml_lightPower           : BoolProperty( name="Lightpower",              default=False)
    NU_xml_lightPower           : FloatProperty(name="Lightpower",              default=1.0, min=0, soft_max=256, step=1)
    CB_xml_lightGlobColor       : BoolProperty(name="Lightcolor",               default=False)
    NU_xml_lightGlobColor       : FloatVectorProperty(name='Lightcolor',        subtype='COLOR', min=0, soft_max=1, step=1000, default=(0.0,0.319,0.855))
    CB_xml_lightGlobDistance    : BoolProperty(name="Light Distance",            default=False)
    NU_xml_lightGlobDistance    : FloatProperty(name="Light Distance",           default=32.0, min=0, soft_max=256, step=1)
    LI_xml_itemtype             : EnumProperty( name="Type",            items=getItemXMLType())
    LI_xml_waypointtype         : EnumProperty( name="Waypoint",        items=getWayPointVariations(), update=onWaypointUpdate)
    LI_xml_enviType             : EnumProperty( name="Envi",            items=getItemXMLCollections())
    NU_xml_gridAndLeviX         : FloatProperty(name="Sync X",          default=8.0,       min=0,    soft_max=256, step=100, update=updateGridAndLevi)
    NU_xml_gridAndLeviY         : FloatProperty(name="Synx Y",          default=8.0,       min=0,    soft_max=256, step=100, update=updateGridAndLevi)
    NU_xml_gridAndLeviOffsetX   : FloatProperty(name="Sync X",          default=8.0,  soft_min=-256, soft_max=256, step=100, update=updateGridAndLevi)
    NU_xml_gridAndLeviOffsetY   : FloatProperty(name="Synx Y",          default=8.0,  soft_min=-256, soft_max=256, step=100, update=updateGridAndLevi)
    NU_xml_gridX                : FloatProperty(name="X Grid",          default=8.0,       min=0,    soft_max=256, step=100)
    NU_xml_gridXoffset          : FloatProperty(name="X Offset",        default=0.0,  soft_min=-256, soft_max=256, step=100)
    NU_xml_gridY                : FloatProperty(name="Y Grid",          default=8.0,       min=0,    soft_max=256, step=100)
    NU_xml_gridYoffset          : FloatProperty(name="Y Offset",        default=0.0,  soft_min=-256, soft_max=256, step=100)
    NU_xml_leviX                : FloatProperty(name="X Levitation",    default=8.0,       min=0,    soft_max=256, step=100)
    NU_xml_leviXoffset          : FloatProperty(name="X Offset",        default=0.0,  soft_min=-256, soft_max=256, step=100)
    NU_xml_leviY                : FloatProperty(name="Y Levitation",    default=8.0,       min=0,    soft_max=256, step=100)
    NU_xml_leviYoffset          : FloatProperty(name="Y Offset",        default=0.0,  soft_min=-256, soft_max=256, step=100)
    CB_xml_ghostMode            : BoolProperty(name="Ghostmode",        default=True)
    CB_xml_autoRot              : BoolProperty(name="Auto Rotation",    default=False, description="Grid needs to be set to 0")
    CB_xml_oneAxisRot           : BoolProperty(name="OneAxisRot",       default=False)
    CB_xml_notOnItem            : BoolProperty(name="Not on Item",      default=True)
    CB_xml_pivots               : BoolProperty(name="Pivots (ingame Q Key)",default=True)
    CB_xml_pivotSwitch          : BoolProperty(name="Pivot switch",     default=False)
    NU_xml_pivotSnapDis         : FloatProperty(name="Pivot snap distance", default=0.0,  min=0, soft_max=256, step=100)

    CB_xml_format_itemxml   : BoolProperty(name="Pretty Print File",     default=False)
    CB_xml_format_meshxml   : BoolProperty(name="Pretty Print File",     default=False)

    LI_xml_item_template_globally   : EnumProperty(name="Template", items=get_itemxml_template_names_enum)
    LI_xml_item_template_to_add     : EnumProperty(name="Template", items=get_itemxml_template_names_enum) 
    ST_xml_item_template_add_name   : StringProperty(default="default_template_name")
    CB_xml_ignore_assigned_templates: BoolProperty(name="Ignore the template that has been assigned to the collection(s)", default=False)

    #cfg
    PT_cfg_export_config      : PointerProperty(type=ItemConfigProperties)


    CB_cfg_show_attachmentConfiguration     : BoolProperty(name="Show Attachment Configuration", default=False)

    CB_cfg_showCompatibleGroups     : BoolProperty(name="Show Compatible Groups", description="Show or hide the compatible groups section", default=True,)
   
    CB_cfg_showPatchLayouts     : BoolProperty(name="Show Patch Layouts", description="Show or hide the patch layout definitions", default=True,)

    CB_cfg_showValidForGroups     : BoolProperty(name="Show Valid For Groups", description="Show or hide the valid for groups section", default=True,)

    CB_cfg_ignore_assigned_templates: BoolProperty(name="Ignore the template that has been assigned to the collection(s)", default=False)
    CB_cfg_magnets              : BoolProperty(name="Magnets", default=True)

    #
    CB_cfg_show_anim_texture_anims      : BoolProperty(name="Show Anim Texture Anims", default=True, description="Show or hide the animation texture animations section")
    CB_cfg_show_leaf_animation   : BoolProperty(name="Show Leaf Animation", default=True, description="Show or hide the leaf animation settings of tree models")
    CB_cfg_show_trans_anims      : BoolProperty(name="Show Translation Anims", default=True, description="Show or hide the translation animations section")
    CB_cfg_show_rot_anims      : BoolProperty(name="Show Rotation Anims", default=True, description="Show or hide the rotation animations section")



    #materials          
    ST_selectedExistingMaterial : StringProperty(name="Material",                 update=updateMaterialSettings,
                                                 search=searchUpdatableMaterials,
                                                 description="Material of this file to update (asset library materials are not listed)")
    #LI_materials                : EnumProperty(name="Material",                   items=getMaterials, update=updateMaterialSettings)
    LI_materialAction           : EnumProperty(name="Material Action",            default=0, items=getMaterialActions(), update=onMaterialActionChanged)
    LI_materialKind             : EnumProperty(name="Material Type", default="LINK", items=[
        # display order: Linked (default), Custom, Texture Set; the numbers are the stored values
        ("LINK", "Linked", "Default. A game material from the material library, optionally with color, physics or "
                           "gameplay changes. Library materials can also be dragged from the Asset Browser directly", "LINKED", 0),
        ("CUSTOMMATERIAL", "Custom", "Textures on a Nadeo shading model. Game textures (Internal Game Assets) need no "
                                     "embedding; own textures do (advanced)", "SHADING_TEXTURE", 2),
        ("TEXTURESET", "Texture Set", "Tree model material made of Image assets (embedded in maps, advanced)",
         "OUTLINER_OB_POINTCLOUD", 1),
    ])
    ST_materialAddName          : StringProperty(name="Name",                     default="")
    LI_materialCollection       : EnumProperty(name="Collection",                 items=getMaterialCollectionTypes(), update=gameTypeGotUpdated)
    CB_materialUseAssetLibraryShader: BoolProperty(name="Use Asset Library Shader", default=True, description="Copy the shader of the TM2020 Material Assets Library material with the same link (if installed) instead of building the addon shader")
    LI_materialCollectionLibrary: EnumProperty(name="Environment",               items=getMaterialCollectionTypesLibrary, update=_sync_material_collection_library)
    LI_materialLinkLibrary      : EnumProperty(name="Link",                      items=getMaterialLinksLibrary, update=_set_ST_materialAddName_when_select_link_library)
    CB_materialUsePhysicsId     : BoolProperty(name="Use PhysicsId",              default=False)
    LI_materialPhysicsId        : EnumProperty(name="PhysicId",                   items=getMaterialPhysicIds)
    CB_materialUseGameplayId    : BoolProperty(name="Use GameplayId",             default=False)
    CB_materialUseCustomColor   : BoolProperty(name="Use Color",                   default=False)
    ST_materialLinkSearchLibrary: StringProperty(name="Link", default="", get=_get_ST_materialLinkSearchLibrary, set=_set_ST_materialLinkSearchLibrary)
    LI_materialGameplayId       : EnumProperty(name="GameplayId",                 items=getMaterialGameplayIds)
    LI_materialModel            : EnumProperty(name="Model",                      items=getMaterialModelTypes())
    #LI_materialLink             : EnumProperty(name="Link",                       items=getMaterialLinks)
    NU_materialCustomColorOld   : FloatVectorProperty(name='OldLightcolor',       subtype='COLOR', min=0, max=1, step=1000, default=(0.0,0.319,0.855, 1.0), size=4,) # as backup, when BELOW changes(live preview)
    NU_materialCustomColor      : FloatVectorProperty(name='Lightcolor',          subtype='COLOR', min=0, max=1, step=1000, default=(0.0,0.319,0.855, 1.0), size=4, update=setMaterialCustomColorLiveChanges)
    ST_materialBaseTexture      : StringProperty(name="BaseTexture",              default="", description="Custom texture located in Documents / Items / <Folders?> / <YouTexturename_D.dds>")
    LI_materialChooseSource     : EnumProperty(name="Custom Texture or Link",     items=getMaterialTextureSourceOptions())
    ST_selectedLinkedMat        : StringProperty(name="Linked mat", default="",   update=_set_ST_materialAddName_when_select_link)
    CB_showInvalidMatsPanel     : BoolProperty(name="Show invalid materials", default=False)

    #textures
    LI_DL_TextureEnvi      : EnumProperty(items=getGameTextureZipFileNames(), update=redraw_panels)
    CB_DL_ProgressRunning  : BoolProperty(name="Downloading...",              default=False, update=redraw_panels)
    NU_DL_Progress         : FloatProperty(min=0, max=100,                    default=0, subtype="PERCENTAGE", update=redraw_panels)
    ST_DL_ProgressErrors   : StringProperty(name="Status",                    default="")
    CB_DL_ProgressShow     : BoolProperty(default=False,                      update=redraw_panels)
    ST_TextureSource            : StringProperty(name="Texture Source", update=_make_texsrc_abspath)
    LI_TextureSources           : EnumProperty(items=get_texture_sources(), update=redraw_panels)
    LI_TextureSourcePreferKind  : EnumProperty(items=get_texture_sources_prefer_kind(), update=redraw_panels)
    ST_TextureMod               : StringProperty(name="Mod", description="Texture mod: zip or folder, usually in Skins/Stadium/Mod")
    ST_TextureModUrl            : StringProperty(name="Mod Url", description="Download url of a texture mod zip (empty: mod of the current map)")
    # cars
    LI_items_cars     : EnumProperty(name="Car",     items=get_car_names())
    LI_items_triggers : EnumProperty(name="Trigger", items=getTriggerNames())




class InvalidMaterial(bpy.types.PropertyGroup):
    material: PointerProperty(type=bpy.types.Material)