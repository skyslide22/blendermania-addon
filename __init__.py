import bpy
import bpy.utils.previews
from bpy.props import *
from bpy.app.handlers import persistent

import os















ADDON_ROOT_PATH = os.path.dirname(__file__)


bl_info = {
    "name"          : "Blendermania",
    "author"        : "Achioto, skyslide22, juice & schadocalex",
    "description"   : "Makes creating objects for Trackmania more easy and fun!",
    "blender"       : (5, 3, 0),
    "version"       : (5, 0, 0),        # beta build: (4, 6, 0, "beta.1") -> tag v4.6.0-beta.1, marked pre-release
    "location"      : "View3D",
    "warning"       : "",
    "category"      : "Generic",
}


from .utils.Constants      import *
from .utils.Wiki           import NAME_EXTENDED
from .utils.Descriptions   import *
from .utils.Dotnet         import *
from .utils.Functions      import *
from .utils.ItemsExport    import *
from .utils.ItemsIcon      import *
from .utils.ItemsIconV2    import *
from .utils.ItemsImport    import *
from .utils.ItemsUVs       import *
from .utils.Materials      import *
from .utils.Models         import *
from .utils.NadeoImporter  import *
from .utils.NadeoXML       import *
from .utils.BlenderObjects import *
from .utils.ItemsExportV2Models       import *
from .utils.OutlinerMenus import *
from .utils.HeaderMenus import *

from .utils.KeyMappings import *

from .utils.Server import run_server

from .properties.Functions                  import *
from .properties.ConvertingItemsProperties  import *
from .properties.GeneratedProperties        import *
from .properties.ItemXMLTemplatesProperties import *
from .properties.LinkedMaterialsProperties  import *
from .properties.MapObjectProperties        import *
from .properties.PannelsPropertyGroup       import *
from .properties.PlacementProperties        import *
from .properties.AttachmentProperties       import AttachmentOptionEntryProperties, AttachmentOptionProperties, AttachmentProperties, AttachmentSlotSourceProperties, AttachmentSlotProperties, PatchProfileCurveProperties, ItemPatchProperties, AttachmentSlotsProperties
from .properties.VariantProperties          import VariantProperties
from .properties.VegetTreeProperties        import PositionProperties, VegetTreeProperties
from .properties.CollectionProperties       import *
from .properties.ObjectProperties           import *
from .properties.PatchFillProperties   import PatchFillProperties
from .properties.PlacementPatchProperties   import *
from .properties.LightProperties            import *
from .properties.ItemConfigProperties       import *
from .properties.ItemPlanProperties       import *
from .properties.AssetProperties            import register_asset_properties, unregister_asset_properties

from .operators.OT_Map_Manipulate          import *
from .operators.OT_NinjaRipper             import *
from .operators.OT_Settings                import *
from .operators.OT_BugReport               import TM_OT_CreateBugReport
from .operators.OT_LibraryRepair           import TM_OT_RepairLibraryMaterials
from .operators.OT_Items_Export            import *
from .operators.OT_Materials               import *
from .operators.OT_TextureMods             import TEXTURE_MOD_CLASSES
from .operators.OT_Items_XML               import *
from .operators.OT_Items_Icon              import *
from .operators.OT_Items_Manipulate        import *
from .operators.OT_Items_ManipulateV2      import *
from .operators.OT_UV_Manipulate           import *
from .operators.OT_Assets_Library          import *
from .operators.OT_Items_Templates         import * 
from .operators.OT_WikiLink                import * 
from .operators.OT_Textures                import * 
from .operators.OT_Imports                 import * 
from .ui.widgets.path_field               import PATH_FIELD_CLASSES
from .operators.OT_ItemImport              import classes as item_import_operator_classes
from .operators.OT_VisibilitySelection     import *
from .operators.OT_Items_Placement          import *
from .operators.OT_Items_ExportV2           import *
from .operators.OT_Items_IconV2             import *
from .operators.OT_Items_AnalyzeGroups import *
from .utils.InstanceSource import TM_OT_CloseInstanceSource
from .operators.OT_AssetLibrary         import register as register_asset_library_operators, unregister as unregister_asset_library_operators
from .operators.OT_LightAnimations      import register as register_light_animation_operators, unregister as unregister_light_animation_operators


from .panels.PT_Map_Manipulate          import *
from .panels.PT_Imports                 import *
from .panels.PT_ItemImport              import TM_PT_ItemImport   # view panel, registered with the views
from .panels.PT_Settings                import *
from .panels.PT_Items_Export            import *
from .panels.PT_Items_ExportV2          import *
from .panels.PT_Materials               import *
from .panels.PT_Items_XML               import *
from .panels.PT_Items_UVMaps            import *
from .panels.PT_Items_Icon              import *
from .panels.PT_Items_IconV2            import *
from .panels.PT_Items_Manipulate        import *
from .panels.PT_Items_ManipulateV2      import *
from .panels.PT_UV_Manipulate           import *
from .panels.PT_Textures                import *
from .panels.PT_VisibilitySelection     import *
from .panels.PT_EditorTrails            import *
from .panels.PT_Items_Placement         import *
from .panels.PT_Animation               import *
from .panels.PT_AssetLibrary             import register as register_asset_library_panels, unregister as unregister_asset_library_panels
from .panels.PT_AssetLibraries           import TM_PT_AssetLibraries, ASSET_LIBRARY_SUBPANELS   # view panel, registered with the views
from .panels.PT_Project                  import TM_PT_Project   # view panel, registered with the views
from .operators                         import OT_AssetLibraries
from .operators                         import OT_Projects
from .operators                         import OT_MovingTexture
from .utils                             import AtlasUvOverlay
from .utils                             import UvLayerTools
from .utils                             import AssetLibraries
from .utils                             import Projects

from .utils.Placement import register_placement_templates, unregister_placement_templates


from .ui.widgets.lists import *
from .ui.widgets.foldouts import *
from .ui.widgets.template_picker import classes as template_picker_classes
from .ui.drawers.placement import register_placement_callbacks, unregister_placement_callbacks
from .ui.drawers.attachments import register_attachment_callbacks, unregister_attachment_callbacks
from .ui.widgets.panels import register_panel_widgets, unregister_panel_widgets
from .ui.widgets.progress import register as register_progress, unregister as unregister_progress
from .ui.drawers.bitmap import register as register_bitmap_drawers, unregister as unregister_bitmap_drawers
from .ui.drawers.tree_model import register as register_tree_model_drawers, unregister as unregister_tree_model_drawers
from .ui.drawers.custom_material import register as register_custom_material_drawers, unregister as unregister_custom_material_drawers

from .NICE.nice import NICE_register, NICE_unregister
from . import FX as TM_FX
from . import importer as TM_Importer
from .utils import maps as TM_Maps


# owner of the object eventlistener
object_eventlistner_owner = object()


# register order matters for UI panel ordering
classes = (
    PatchFillProperties,
    AttachmentOptionEntryProperties,
    AttachmentOptionProperties,
    AttachmentProperties,
    AttachmentSlotSourceProperties,
    AttachmentSlotProperties,
    PatchProfileCurveProperties,
    ItemPatchProperties,
    AttachmentSlotsProperties,
    VariantProperties,
    PositionProperties,
    VegetTreeProperties,
    MapObjectProperties,
    #CubeCenterProperties,

    CompatiblePatchGroupProperty,
    PatchGroupRef,
    PlacementPatchProperties,
    #WorldDirProperties,
    ScaleValueItem,
    PivotsProperties,
    FBXPlanNodeProperties,
    FbxGbxPlanGroupProperties,
    FbxGbxPlanProperties,
    PlacementProperties,
    PlacementPropertiesRef,
    ItemConfigProperties,
    PannelsPropertyGroup,
    GeneratedProperties,

    TM_LodDistanceProperties,
    TM_TextureAnimProperties,
    TM_SubAnimProperties,
    TM_LodIndex,
    ConvertingItemsProperties,
    LinkedMaterialsProperties,
    ItemXMLTemplate,
    ItemPlacementTemplate,
    InvalidMaterial,
    FailedConvertObject,
    FailedConvertCollection,
    FailedConverts,

    # settings
    TM_PT_Settings,
    TM_PT_Settings_BlenderRelated,
    TM_PT_Settings_NadeoImporter,
    TM_PT_Settings_Performance,
    TM_PT_Settings_Materials,
    TM_OT_Settings_AutoFindNadeoIni,
    TM_OT_Settings_InstallNadeoImporter,
    TM_OT_Settings_InstallGameTextures,
    TM_OT_Settings_InstallGameAssetsLIbrary,
    TM_OT_Settings_InstallBlendermaniaDotnet,
    TM_OT_Settings_UpdateAddon,
    TM_OT_AddonRestart,
    TM_OT_Settings_UpdateAddonResetSettings,
    TM_OT_Settings_UpdateAddonCheckForNewRelease,
    TM_OT_Settings_InstallAddonVersion,
    TM_OT_Settings_OpenUrl,
    TM_OT_Settings_OpenFolder,
    TM_OT_Settings_OpenBlendermaniaFolder,
    TM_OT_Settings_ClearCache,
    TM_OT_Settings_DebugAll,
    TM_OT_CreateBugReport,
    TM_OT_RepairLibraryMaterials,
    TM_OT_Settings_OpenConvertReport,
    TM_PT_Settings_Experimentals,
    TM_PT_Settings_Views,
    
    # object manipulation
    TM_PT_ObjectManipulations,
    TM_PT_Items_CollectionManipulation,
    TM_PT_Items_ObjectManipulation,
    #TM_PT_ObjectManipulationsV2,
    TM_PT_Items_DefaultCollectionManipulationV2,
    TM_PT_ItemCollection_Lightmap,
    TM_PT_ItemCollection_Scale,
    TM_PT_ItemCollection_Placement,
    TM_PT_ItemCollection_AttachmentSlots,
    TM_PT_ItemCollection_LOD,
    TM_PT_ItemCollection_MovingMeshes,
    TM_PT_ItemCollection_Icon,
    TM_PT_ItemCollection_Advanced,

    TM_PT_Items_SpecialCollectionManipulationV2,
    TM_PT_GroupCollection_AttachmentSlots,
    TM_PT_Items_ObjectManipulationV2,
    TM_OT_Items_ObjectManipulationAddSocketItem,
    TM_OT_Items_ObjectManipulationAddTriggerItem,
    TM_OT_Items_ObjectManipulationToggleIgnore,
    TM_OT_Items_ObjectManipulationToggleItem,
    TM_OT_Items_ObjectManipulationToggleIconOnly,
    TM_OT_Items_CollectionManipulationToggleIgnore,
    TM_OT_Items_ObjectManipulationToggleNotvisible,
    TM_OT_Items_ObjectManipulationToggleNotcollidable,
    TM_OT_Items_ObjectManipulationToggleSocket,
    TM_OT_Items_ObjectManipulationToggleTrigger,
    TM_OT_Items_ObjectManipulationToggleLod0,
    TM_OT_Items_ObjectManipulationToggleLod1,
    TM_OT_Items_ObjectManipulationToggleDoublesided,
    TM_OT_Items_ObjectManipulationToggleOrigin,
    TM_OT_Items_ObjectManipulationTogglePivot,
    TM_OT_Items_ObjectManipulationChangeCollectionScale,
    TM_OT_Items_ObjectManipulations_CopyScaleToHierarchyV2,
    TM_OT_Items_SetItemXMLTemplateOfCollection,
    TM_OT_Items_ToggleLightType,
    TM_OT_Items_ToggleNightOnly,
    TM_OT_Items_RenameObject,
    TM_OT_Items_EditUVMap,
    TM_OT_Items_EditUVMapV2,
    OT_ITEMS_select_node_objects,
    TM_OT_Items_EditGroupLightmap,
    TM_OT_Items_ShowUVMap,
    TM_OT_Items_ShowUVMapV2,
    TM_OT_Items_ShowGroupLightmap,
    TM_OT_Items_CollectionManipulationToggleNICE,
    TM_OT_Items_ObjectManipulationToggleGate,


    # object visibility and selection controls
    TM_PT_VisibilitySelection,
    TM_OT_VisibilitySelection_Toggle,

    # uv manipulation
    TM_PT_UVManipulations,
    TM_OT_Items_UVManipulationsFollowActiveQuadsForFaceLoop,

    # export
    TM_PT_Items_Export,
    TM_OT_Items_Export_ExportAndOrConvert,
    TM_OT_Items_Export_CloseConvertSubPanel,
    TM_OT_Items_Export_ExportAndOrConverFailedOnes,

    #TM_PT_Items_ExportV2,
    TM_PT_ExportV2_Options,
    TM_PT_ExportV2_Placement,
    TM_OT_Items_ExportV2,
    TM_OT_Items_Export_ExportAndOrConverFailedOnesV2,
    TM_OT_Items_CancelExport,
    TM_OT_Items_ShowExportMessages,
    TM_OT_Items_ShowExportedItem,


    # xml,
    TM_PT_Items_MeshXML,
    TM_PT_Items_ItemXML,
    TM_OT_Items_ItemXML_AddPivot,
    TM_OT_Items_ItemXML_RemovePivot,
    TM_OT_Items_ItemXML_SaveItemPlacementTemplate,
    TM_OT_Items_ItemXML_RemoveItemPlacementTemplate,

    # cfg
    TM_OT_Items_Config_AddCompatiblePatchGroup,
    TM_OT_Items_Config_RemoveCompatiblePatchGroup,
    TM_OT_Items_Config_AddPatchLayoutGroup,
    TM_OT_Items_Config_RemovePatchLayoutGroup,
    TM_OT_Items_Config_AddPatchLayout,
    TM_OT_Items_Config_RemovePatchLayout,
    TM_OT_Items_ItemConfig_SaveItemPlacementTemplate,
    TM_OT_Items_ItemConfig_RemoveItemPlacementTemplate,
    TM_OT_Items_ItemConfig_CopyPlacementTemplateToLocal,
    TM_OT_Items_ItemConfig_UpdateBlendPlacementTemplate,
    TM_OT_Items_ItemConfig_RemoveUnusedBlendPlacementTemplates,
    *template_picker_classes,
    TM_OT_Items_Attachments_LoadPreset,
    TM_OT_Items_Patch_ShowAll,
    TM_OT_Items_Attachment_ParticlePlaceholder,
    TM_OT_Items_Attachment_HidePlaceholder,
    TM_OT_Items_Attachment_SelectSources,
    TM_OT_Items_Patch_SwapEdges,
    TM_OT_Items_Attachment_CreateSource,

    # Export Options V2
    # TM_PT_Items_ItemPlacement,

    # manipulation v2
    TM_OT_Lod_Add,
    TM_OT_Lod_Remove,
    TM_OT_Toggle_Lod,
    TM_OT_Toggle_Collection_Type,
    TM_OT_Create_Anchor,
    TM_OT_Add_Spawn,
    TM_OT_Add_Trigger,

    TM_OT_Texture_Anim_Add,
    TM_OT_Texture_Anim_Remove,
    TM_OT_Trans_Anim_Add,
    TM_OT_Trans_Anim_Remove,
    TM_OT_Rot_Anim_Add,
    TM_OT_Rot_Anim_Remove,

    # icons,
    TM_PT_Items_Icon,
    TM_OT_Items_Icon_Test,


    TM_PT_Items_IconV2,
    TM_PT_Items_IconBadgesV2,
    TM_OT_Items_Icon_TestV2,
    TM_PT_Items_UVmaps_LightMapV2,
    TM_PT_Items_UVmaps_BaseMaterial_CubeProjectV2,

    # uvs
    TM_PT_Items_UVmaps_LightMap,
    TM_PT_Items_UVmaps_BaseMaterial_CubeProject,


    OT_ITEMS_analyze_groups,
    OT_ITEMS_info_tip,
    OT_ITEMS_analyze_uv_overlaps,
    TM_OT_select_all_uvs,
    TM_OT_CloseInstanceSource,
    #anim
    MY_OT_reset_value,
    #TM_PT_Animation_Preview,


    # materials
    TM_PT_Materials,
    #TM_PT_Materials_Library,
    TM_OT_Materials_Create,
    TM_OT_Materials_Update,
    TM_OT_Materials_Create_Asset_Lib,
    TM_OT_Materials_ClearBaseMaterial,
    TM_OT_Materials_CreateLocal,
    TM_OT_Materials_RenameLocal,
    TM_OT_Materials_MigrateToLibrary,
    TM_OT_Materials_RevertCustomColor,
    TM_OT_Materials_CloseInvalidPanel,
    

    # textures
    #TM_PT_Textures,
    TM_PT_Textures_Install,
    *ASSET_LIBRARY_SUBPANELS,     # subpanels of TM_PT_AssetLibraries (registered before, with the views)
    TM_OT_Textures_ToggleModwork,
    TM_OT_Textures_UpdateTextureSource,
    *TEXTURE_MOD_CLASSES,
    
    # ninja
    TM_OT_Ninja17Install,
    TM_OT_Ninja20Install,

    # imports
    TM_OT_ImportItem,
    #TM_PT_Imports,

    # templates
    OT_ItemsCarsTemplates,
    OT_ItemsEnviTemplates,
    OT_MediaTrackerClipTriggerTemplates,

    # map
    OT_UICollectionToMap,
    OT_UIValidateMapCollection,
    #PT_UIMapManipulation,
    PT_UIMapExport,                  # Legacy only (poll), Standard: map export of utils/maps (panels/PT_Map.py)
    PT_UIMapObjectsManipulation,
    OT_UICreateUpdateMapItemBlock,
    OT_UIImportMediatrackerClips,
    OT_UIExportMediatrackerClips,
    PT_UIMediatrackerClips,
    OT_UIChangeMediatrackerTriggerClipName,
    OT_UIRefreshMediatrackerTriggerClipNamesFromMap,
    OT_UISelectMediatrackerTriggersByName,
    PT_UIMapHelpers,
    
    # editor trails
    #TM_PT_UIEditorTrails,

    # util
    OT_UIWikiLink,
    TM_OT_Settings_OpenMessageBox,

    # experimental/dangerous
    TM_PT_DangerousManualManipulations,

    # items manipulate v2
    TM_UL_lods,

    # widgets
    *PATH_FIELD_CLASSES,
    TM_OT_List_Add,
    TM_OT_List_Remove,
    TM_OT_List_Move,
    TM_OT_List_Clipboard,
    TM_OT_List_Playing,
    TM_MT_List_Clipboard,
    TM_UL_Generic,
    
)



from collections import Counter

# register classes 
def _add_nice_view_polls():
    """NICE is a submodule (upstream gbx-py, no local commits): its panels get the Views toggle and
    tab order from here (the importer panel only exists with deps); shown in the Legacy workflow only"""
    from .ui.widgets.panels import add_view_poll, NICE_VIEW_ID
    from .NICE.nice import TM_PT_NICE_installer
    TM_PT_NICE_installer.bl_order = 80
    add_view_poll(TM_PT_NICE_installer, NICE_VIEW_ID, legacy_only=True)
    try:
        from .NICE.blender.importer import TM_PT_NICE
        TM_PT_NICE.bl_order = 80
        add_view_poll(TM_PT_NICE, NICE_VIEW_ID, legacy_only=True)
    except ModuleNotFoundError:
        pass


def register():
    from .utils import Log
    Log.install(f"Blendermania {AddonUpdate.addon_version_label} | Blender {bpy.app.version_string}")

    from .utils import UiCache
    from .FX import preview, ui     # noqa: F401  panels not imported yet
    from .panels import PT_Map      # noqa: F401
    UiCache.register(__package__)   # before any panel is registered
    from .utils import InstanceSource
    InstanceSource.register()

    register_panel_widgets()

    for cls in classes:
        print(f"Registering: {cls!r}, type: {type(cls)}")
        bpy.utils.register_class(cls)

    
    bpy.types.Scene.tm_props                  = PointerProperty(   type=PannelsPropertyGroup)
    bpy.types.Scene.tm_props_pivots           = CollectionProperty(type=PivotsProperties)
    bpy.types.Scene.tm_props_pivots_index           = IntProperty(default=-1)

    bpy.types.Scene.tm_props_generated        = CollectionProperty(type=GeneratedProperties)
    bpy.types.Scene.tm_props_convertingItems  = CollectionProperty(type=ConvertingItemsProperties)
    bpy.types.Scene.tm_props_linkedMaterials  = CollectionProperty(type=LinkedMaterialsProperties)
    bpy.types.Scene.tm_props_linkedMaterialsLibrary = CollectionProperty(type=LinkedMaterialsProperties)
    bpy.types.Scene.tm_props_invalidMaterials = CollectionProperty(type=InvalidMaterial)
    bpy.types.Scene.tm_props_failed_converts  = PointerProperty(type=FailedConverts)
    # bpy.types.Scene.tm_props_itemxml_templates= CollectionProperty(type=ItemXMLTemplatesProperties)
    bpy.types.Scene.tm_props_itemxml_templates_ui     = EnumProperty(items=get_itemxml_template_names_enum)
    bpy.types.Scene.tm_props_itemxml_templates        = CollectionProperty(type=ItemXMLTemplate)
    bpy.types.Scene.tm_props_cfg_placement_templates     = CollectionProperty(type=ItemPlacementTemplate)
    bpy.types.Scene.tm_props_cfg_placement_template_ui  = EnumProperty(items=get_item_config_template_names_enum)
    # local templates (settings.json), runtime only: not saved into the blend file
    bpy.types.WindowManager.tm_local_placement_templates = CollectionProperty(type=ItemPlacementTemplate)
    bpy.types.WindowManager.tm_show_addon_folders = BoolProperty(name="Addon folders", default=False,
        description="Show the folders Blendermania writes into Items (Items/_Blendermania)")
    bpy.types.DATA_PT_EEVEE_light.append(draw_nightonly_option)

    bpy.types.VIEW3D_MT_add.prepend(OT_MediaTrackerClipTriggerTemplates.add_menu_item)
    bpy.types.VIEW3D_MT_add.prepend(OT_ItemsCarsTemplates.add_menu_item)
    bpy.types.VIEW3D_MT_add.prepend(OT_ItemsEnviTemplates.add_menu_item)

    # object extra props
    bpy.types.Object.tm_map_object_kind             = StringProperty(name="Item (soon Block)", default="Item")
    bpy.types.Object.tm_map_object_path             = StringProperty(name="Name/Path of Item or Block", default="")
    bpy.types.Object.tm_map_object_animphaseoffset  = EnumProperty(name="Animation Phase Offset", items=get_animphaseoffset_values())
    bpy.types.Object.tm_map_object_difficultycolor  = EnumProperty(name="Difficulty Color", items=get_difficultycolor_values())
    bpy.types.Object.tm_map_object_lightmapquality  = EnumProperty(name="Lightmap Quality", items=get_lightmapquality_values())
    bpy.types.Object.tm_map_clip_name               = StringProperty(name="Name of mediatracker clip", default="")
    bpy.types.Object.tm_force_grid_helper         = BoolProperty(default=False)
    bpy.types.Object.tm_forced_grid_helper_step_x = FloatProperty(default=0.0)
    bpy.types.Object.tm_forced_grid_helper_step_y = FloatProperty(default=0.0)
    bpy.types.Object.tm_forced_grid_helper_step_z = FloatProperty(default=0.0)


    # collections callbacks
    register_progress()
    register_collection_properties()
    register_object_properties()
    register_light_properties()
    register_placement_callbacks()
    register_attachment_callbacks()
    from .utils.AttachmentSlots import register_attachment_slots
    register_attachment_slots()
    register_animation_preview()
    from .utils import ObjectAnimation, ExternalData
    ObjectAnimation.register()
    ExternalData.register()
    register_bitmap_drawers()
    register_tree_model_drawers()
    register_custom_material_drawers()
    # templates
    register_placement_templates()

    register_asset_properties()
    from .utils import AssetEditStaging
    AssetEditStaging.register()
    register_asset_library_operators()
    register_light_animation_operators()
    Projects.register()                 # before the libraries: their handlers need the project
    AssetLibraries.register()
    OT_AssetLibraries.register()
    OT_Projects.register()
    OT_MovingTexture.register()
    UvLayerTools.register()             # before the Atlas panel: first in the UV editor's Blendermania tab
    AtlasUvOverlay.register()

    register_asset_library_panels()



    # material extra props
    bpy.types.Material.gameType         = EnumProperty(         name="Game",                default=0, items=getGameTypes())
    bpy.types.Material.baseTexture      = StringProperty(       name="BaseTexture",         default="")
    bpy.types.Material.link             = StringProperty(       name="Link",                default="")
    bpy.types.Material.physicsId        = StringProperty(       name="PhysicsId",           default="")
    bpy.types.Material.usePhysicsId     = BoolProperty(         name="Use PhysicsId",       default=False)
    bpy.types.Material.gameplayId       = StringProperty(       name="GameplayId",          default="")
    bpy.types.Material.useGameplayId    = BoolProperty(         name="Use GameplayId",      default=False)
    bpy.types.Material.useColor         = BoolProperty(         name="Use Color",           default=False)
    bpy.types.Material.isLibraryMaterial = BoolProperty(        name=f"Created with materiallib ({NAME_EXTENDED})", default=False)
    bpy.types.Material.libraryEnvironment = StringProperty(     name=f"Materiallib collection ({NAME_EXTENDED})", default="")
    bpy.types.Material.libraryAsset     = StringProperty(       name=f"TM2020 Material Assets Library material the shader was copied from ({NAME_EXTENDED})", default="")
    bpy.types.Material.model            = EnumProperty(         name="Model",               default="TDSN",    items=getMaterialModelTypes())
    bpy.types.Material.environment      = EnumProperty(         name="Collection",          default="Stadium", items=getMaterialCollectionTypes())#Material."collection" not allowed
    # the size should be 4 (for BSDF) but to keep backward compability we have to keep it with size=3 (we convert it later in the code)
    bpy.types.Material.surfaceColor     = FloatVectorProperty(  name='Surface Color ',      subtype='COLOR', min=0, max=1, step=1000, default=(0.0,0.319,0.855))

    # object listeners
    from .utils.MapObjects import listen_object_move
    
    try:
        bpy.app.handlers.depsgraph_update_post.remove(listen_object_move)
    except:
        pass
    
    bpy.app.handlers.depsgraph_update_post.append(listen_object_move)
    bpy.types.Object.location_before = FloatVectorProperty(name="old pos", subtype="TRANSLATION")


    TM_PT_ItemCollection_LOD.register_callbacks()
    TM_PT_ItemCollection_Scale.register_callbacks()

    from .ui.drawers.gameplay_dir import register_gameplay_dir
    register_gameplay_dir()
    
    _add_nice_view_polls()
    NICE_register()
    TM_FX.register()
    TM_Importer.register()
    TM_Maps.register()
    for cls in item_import_operator_classes:
        bpy.utils.register_class(cls)

    register_keymaps()
    register_outliner_menus()
    register_header_menus()
    from .utils.CustomImporter import register_convert_batch
    register_convert_batch()
    from .panels.PT_Animation import register_preview_header
    register_preview_header()


    # addon enabled in a running session: load_post did not run yet
    try:
        from .operators.OT_Settings import reload_local_placement_templates
        reload_local_placement_templates()
    except Exception as e:
        debug(f"loading local placement templates failed: {e}")
    



# delete classes
def unregister():
    from .utils import UiCache
    UiCache.unregister()
    from .utils import InstanceSource
    InstanceSource.unregister()
    from .utils.CustomImporter import unregister_convert_batch
    unregister_convert_batch()
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.Scene.tm_props
    del bpy.types.Scene.tm_props_generated
    del bpy.types.Scene.tm_props_pivots
    del bpy.types.Scene.tm_props_convertingItems
    del bpy.types.Scene.tm_props_linkedMaterials
    del bpy.types.Scene.tm_props_linkedMaterialsLibrary
    del bpy.types.Scene.tm_props_itemxml_templates_ui
    del bpy.types.Scene.tm_props_itemxml_templates

    del bpy.types.Scene.tm_props_cfg_placement_templates
    del bpy.types.Scene.tm_props_cfg_placement_template_ui
    del bpy.types.WindowManager.tm_local_placement_templates
    del bpy.types.WindowManager.tm_show_addon_folders
    # del bpy.types.Scene.tm_props_itemxml_templates
    del bpy.types.Object.location_before 

    unregister_progress()
    unregister_panel_widgets()

    unregister_collection_properties()
    unregister_object_properties()

    unregister_placement_callbacks()
    unregister_attachment_callbacks()
    from .utils.AttachmentSlots import unregister_attachment_slots
    unregister_attachment_slots()
    unregister_animation_preview()
    from .utils import ObjectAnimation, ExternalData
    ExternalData.unregister()
    ObjectAnimation.unregister()
    unregister_bitmap_drawers()
    unregister_tree_model_drawers()
    unregister_custom_material_drawers()

    unregister_placement_templates()

    AtlasUvOverlay.unregister()
    UvLayerTools.unregister()
    OT_MovingTexture.unregister()
    OT_Projects.unregister()
    OT_AssetLibraries.unregister()
    AssetLibraries.unregister()
    Projects.unregister()
    from .utils import AssetEditStaging
    AssetEditStaging.unregister()
    unregister_asset_properties()
    unregister_asset_library_panels()
    unregister_light_animation_operators()
    unregister_asset_library_operators()

    bpy.types.DATA_PT_EEVEE_light.remove(draw_nightonly_option)
    bpy.types.VIEW3D_MT_add.remove(OT_ItemsCarsTemplates.add_menu_item)
    bpy.types.VIEW3D_MT_add.remove(OT_ItemsEnviTemplates.add_menu_item)
    bpy.types.VIEW3D_MT_add.remove(OT_MediaTrackerClipTriggerTemplates.add_menu_item)
    
    # icons
    for pcoll in preview_collections.values():
        bpy.utils.previews.remove(pcoll)
    
    preview_collections.clear()
    
    from .utils.MapObjects import listen_object_move
    try:
        bpy.app.handlers.depsgraph_update_post.remove(listen_object_move)
    except:
        pass


    TM_PT_ItemCollection_LOD.unregister_callbacks()
    TM_PT_ItemCollection_Scale.unregister_callbacks()

    from .ui.drawers.gameplay_dir import unregister_gameplay_dir
    unregister_gameplay_dir()

    for cls in reversed(item_import_operator_classes):
        bpy.utils.unregister_class(cls)
    TM_Maps.unregister()
    TM_Importer.unregister()
    TM_FX.unregister()
    NICE_unregister()
    unregister_keymaps()
    unregister_outliner_menus()
    unregister_header_menus()
    from .panels.PT_Animation import unregister_preview_header
    unregister_preview_header()
    from .utils import Log
    Log.uninstall()

@persistent
def on_save_pre(what, idontknow) -> None:
    """embed the local placement templates into the blend file"""
    try:
        from .utils.ItemsExportV2Models import embed_local_placement_templates
        embed_local_placement_templates()
    except Exception as e:
        debug(f"embedding placement templates failed: {e}")

@persistent
def on_save(what, idontknow) -> None: # on quit?
    """run on blender save"""
    saveDefaultSettingsJSON()

# TODO runs 10 times on new blend file ??
@persistent
def on_startup(dummy) -> None:
    """run on blender startup, load blend file & reload current file"""
    
    # can be opened on save
    try:
        bpy.ops.view3d.tm_closeconvertsubpanel()
        bpy.ops.view3d.tm_resetaddonupdatesettings()

        tm_props = get_global_props()
        tm_props.CB_DL_ProgressRunning  = False
        tm_props.NU_DL_Progress         = 0
        tm_props.ST_DL_ProgressErrors   = ""
        tm_props.CB_DL_ProgressShow     = False


        # so grid_subdivisions is editable
        bpy.context.scene.unit_settings.system = 'NONE'
                    
    except AttributeError as error:
        debug(error)
        pass # fails on first startup when open_mainfile used

    loadDefaultSettingsJSON()

    # placement templates were assigned through a dynamic enum (stored as an index): convert to names once
    try:
        from .utils.ItemsExportV2Models import migrate_placement_template_refs
        n = migrate_placement_template_refs()
        if n:
            debug(f"placement templates: {n} assignment(s) converted to template names")
    except Exception as e:
        debug(f"converting placement template assignments failed: {e}")

    from .utils.BackgroundExport import is_worker
    if is_worker():     # short-lived export process: no downloads or installs
        return

    @in_new_thread
    def checkUpdate():
        AddonUpdate.check_for_new_release()
    checkUpdate()

    # external addons
    installUvPackerAddon()

    # remove possible error text
    is_nadeoimporter_installed()
    update_installed_nadeoimporter_version_ui()

    # modwork
    check_modwork_folders_enabled()
    
    from .utils.MapObjects import delete_map_grid_helper_and_cleanup
    delete_map_grid_helper_and_cleanup()

    # this mat is auto created by blender, remove due appearance in mat list 
    stroke_mat = bpy.data.materials.get("Dots Stroke", None)
    if stroke_mat is not None:
        bpy.data.materials.remove(stroke_mat)


    # clear before add to avoid multi register
    bpy.msgbus.clear_by_owner(object_eventlistner_owner)

    # eventlistner when a object gets selected
    try:
        bpy.msgbus.subscribe_rna(
            key=(bpy.types.LayerObjects, 'active'),
            owner=object_eventlistner_owner,
            args=(),
            notify=on_select_obj
        )
    except RuntimeError:
        pass # first try always fails
        # RuntimeError: subscribe_rna, missing bl_rna attribute from 'Scene' instance (may not be registered)

    try:
        run_server()
    except:
        print("server died hm..")


# drop stale handlers from previous addon (re)loads, otherwise they run multiple times
for _handlers, _fn in ((bpy.app.handlers.load_post, on_startup), (bpy.app.handlers.save_post, on_save), (bpy.app.handlers.save_pre, on_save_pre)):
    for _h in list(_handlers):
        if getattr(_h, "__name__", None) == _fn.__name__ and getattr(_h, "__module__", "") == _fn.__module__:
            _handlers.remove(_h)
    _handlers.append(_fn)

