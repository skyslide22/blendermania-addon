import bpy
import bpy.utils.previews
from bpy.props import *

from ..utils.Dotnet import *

from ..utils.ItemsIcon import generate_world_node
from ..utils.Functions import *
from ..utils.FunctionsV2 import *
from ..utils.Constants import *


class EnumProps():
    """this needs to be returned by bpy.props.EnumProperty"""
    def __init__(self):
        self.index= 0
        self._list= []

    def add(self, id:str, name:str, desc:str="", icon:str="NONE"):
        self._list.append(
            (id, name, desc, icon, self.index)
        )
        self.index += 1
        return self

    def to_list(self) -> list:
        return self._list

    def remove(self, id: str) -> None:
        self._list = filter(lambda item: item[0] != id, self._list)

    def as_json(self) -> str:
        return json.dumps(self._list)

    def from_json(self, json_str: str) -> None:
        enum_props = json.loads(json_str)
        self._list = enum_props




ERROR_ENUM_ID    = "ERROR"
ERROR_ENUM_PROPS = EnumProps().add(id=ERROR_ENUM_ID, name ="Nothing found", desc=ERROR_ENUM_ID, icon="ERROR").to_list()
material_physics = ERROR_ENUM_PROPS
material_links   = ERROR_ENUM_PROPS


def is_convert_panel_active() -> bool:
    return get_global_props().CB_showConvertPanel


def errorEnumPropsIfNadeoINIisNotValid(func) -> callable:
    #func has to return tuple with tuples: ( (3x str or 4x str and unique index), )
    def wrapper(self, context):
        return func(self, context) if is_selected_nadeoini_file_name_ok() else ERROR_ENUM_PROPS        
    return wrapper


def getNadeoImportersManiaplanet() -> list:
    # importers = ["NadeoImporter_2019_10_09.zip"]
    importers = ["2019_10_09.zip"]
    isFirst = True

    items = EnumProps()
    for imp in importers:
        name = " (latest)" if isFirst else ""

        items.add(
            id=imp,
            name=imp.lower().replace("nadeoimporter_","v. ").replace(".zip", "")+name,
            desc=imp,
            icon=ICON_UPDATE)

        isFirst = False
    
    return items.to_list()


def getNadeoImportersTrackmania2020() -> list:
    importers = ["2022_07_12.zip", "2021_10_15.zip", "2021_07_07.zip"]
    isFirst = True

    items = EnumProps()
    for imp in importers:
        name = " (latest)" if isFirst else ""

        items.add(
            id=imp,
            name=imp.lower().replace("nadeoimporter_","v. ").replace(".zip", "")+name,
            desc=imp,
            icon=ICON_UPDATE)

        isFirst = False

    return items.to_list()


def updateINI(prop) -> None:
    is_nadeoimporter_installed(prop)
    global nadeo_ini_settings
    global nadeoimporter_materiallib_materials
    nadeo_ini_settings.clear() #reset when changed
    nadeoimporter_materiallib_materials.clear()
    try:
        gameTypeGotUpdated()
    except AttributeError:
        pass # debug("Error trying to change settings related to game type")



def defaultINI(prop) -> str:
    """return nadeo.ini path from envi variable, or empty string"""
    ini = ""
    if   prop.upper().endswith("TM"): ini = os.getenv("NADEO_INI_PATH_TM") or ""
    elif prop.upper().endswith("MP"): ini = os.getenv("NADEO_INI_PATH_MP") or ""
    
    return ini



def getGameTypes()->list:
    return EnumProps().add(
        id   = GAMETYPE_MANIAPLANET,
        name = GAMETYPE_MANIAPLANET,
        desc = GAMETYPE_MANIAPLANET,
        icon = get_addon_icon(GAMETYPE_MANIAPLANET)
    ).add(
        id   = GAMETYPE_TRACKMANIA2020,
        name = GAMETYPE_TRACKMANIA2020,
        desc = GAMETYPE_TRACKMANIA2020,
        icon = get_addon_icon(GAMETYPE_TRACKMANIA2020)
    ).to_list()
    


def gameTypeGotUpdated(self=None,context=None)->None:
    """reset important variables to fit new gameType environment"""
    is_nadeoimporter_installed()
    reset_nadeoini_settings()
    
    global material_links, material_physics, nadeoimporter_materiallib_materials
    material_links   = ERROR_ENUM_PROPS
    material_physics = ERROR_ENUM_PROPS
    parse_nadeoimporter_materiallibrary()

    tm_props     = get_global_props()
    colIsStadium = tm_props.LI_materialCollection.lower() == "stadium"

    if is_game_trackmania2020() and not colIsStadium:
        tm_props.LI_materialCollection = "Stadium"

    if is_game_trackmania2020():
        tm_props.LI_DL_TextureEnvi = "Stadium"
    
    update_installed_nadeoimporter_version_ui()

    redraw_all_panels()

    return None


def get_grid_helper_area_sizes_xy()->list:
    return EnumProps()\
        .add("16","16",)\
        .add("32","32")\
        .add("64","64")\
        .to_list()

def get_grid_helper_area_sizes_z()->list:
    return EnumProps()\
        .add("4","4",)\
        .add("8","8")\
        .add("16","16")\
        .to_list()

def get_grid_helper_min_steps()->list:
    return EnumProps()\
        .add("2","2",)\
        .add("4","4")\
        .add("16","16")\
        .to_list()


def get_map_volume_sizes_xy()->list:
    return EnumProps()\
        .add("32","32",)\
        .add("48","48")\
        .add("64","64")\
        .add("128","128")\
        .add("255","255")\
        .to_list()

def get_map_volume_sizes_z()->list:
    return get_map_volume_sizes_xy()


def getGameTextureZipFileNames()->list:
    return EnumProps().add(
        id   = ENVI_NAME_STADIUM,
        name = ENVI_NAME_STADIUM,
        desc = ENVI_NAME_STADIUM,
        icon = get_addon_icon("ENVI_STADIUM")
    ).add(
        id   = ENVI_NAME_VALLEY,
        name = ENVI_NAME_VALLEY,
        desc = ENVI_NAME_VALLEY,
        icon = get_addon_icon("ENVI_VALLEY")
    ).add(
        id   = ENVI_NAME_CANYON,
        name = ENVI_NAME_CANYON,
        desc = ENVI_NAME_CANYON,
        icon = get_addon_icon("ENVI_CANYON")
    ).add(
        id   = ENVI_NAME_LAGOON,
        name = ENVI_NAME_LAGOON,
        desc = ENVI_NAME_LAGOON,
        icon = get_addon_icon("ENVI_LAGOON")
    ).add(
        id   = ENVI_NAME_SHOOTMANIA,
        name = ENVI_NAME_SHOOTMANIA,
        desc = ENVI_NAME_SHOOTMANIA,
        icon = get_addon_icon("ENVI_STORM")
    ).to_list()



def getExportTypes()->list:
    return EnumProps().add(
        id   = "EXPORT",
        name = "Export only",
        desc = "Export only",
        icon = "EXPORT"
    ).add(
        id   = "EXPORT_CONVERT",
        name = "Export and Convert",
        desc = "Export fbx and convert to gbx",
        icon = "CON_FOLLOWPATH"
    ).to_list()



def getExportFolderTypes(self,context)->list:
    folders = EnumProps().add(
        id   = "Base",
        name = "/",
        desc = "Base folder(Documents/Work/Items/)",
        icon = "HOME"
    ).add(
        id   = "Custom",
        name = "Custom Folder",
        desc = "Custom folder, needs to be in Documents/Work/Items/",
        icon = "HELP"
    )
    if is_game_maniaplanet():
        folders.add(
            id   = "Stadium",
            name = "Stadium",
            desc = "Stadium",
            icon = get_addon_icon("ENVI_STADIUM")
        ).add(
            id   = "Valley",
            name = "Valley",
            desc = "Valley",
            icon = get_addon_icon("ENVI_VALLEY")
        ).add(
            id   = "Canyon",
            name = "Canyon",
            desc = "Canyon",
            icon = get_addon_icon("ENVI_CANYON")
        ).add(
            id   = "Lagoon",
            name = "Lagoon",
            desc = "Lagoon",
            icon = get_addon_icon("ENVI_LAGOON")
        ).add(
            id   = "Shootmania",
            name = "Shootmania",
            desc = "Shootmania",
            icon = get_addon_icon("ENVI_STORM")
        )
    return folders.to_list()



def getExportWhichObjects() -> list:
    return EnumProps().add(
        id   = "SELECTED",
        name = "Selected",
        desc = "Selected objects(their collection) only",
        icon = "RESTRICT_SELECT_OFF"
    ).add(
        id   = "VISIBLE",
        name = "Visible",
        desc = "Visible objects(their collection) only",
        icon = "HIDE_OFF"
    ).to_list()



def getExportWhichObjTypes() -> list:
    return EnumProps().add(
        id   = "MESH_LIGHT_EMPTY",
        name = "All object types",
        desc = "Normal meshes, lights and empties",
        icon = "SCENE_DATA"
    ).add(
        id   = "MESH_LIGHT",
        name = "Mesh, Light",
        desc = "Normal meshes, lights, no empties",
        icon = "LIGHT_SUN"
    ).add(
        id   = "MESH_EMPTY",
        name = "Mesh, Empty",
        desc = "Normal meshes, empties(like _socket_START), no lights",
        icon = "EMPTY_ARROWS"
    ).to_list()






def updateGridAndLevi(self, context) -> None:
    tm_props = get_global_props()
    place_xy = tm_props.NU_xml_gridAndLeviX
    place_z  = tm_props.NU_xml_gridAndLeviY
    tm_props.NU_xml_gridX = place_xy
    tm_props.NU_xml_gridY = place_z
    tm_props.NU_xml_leviX = place_xy
    tm_props.NU_xml_leviY = place_z
    
    offset_xy = tm_props.NU_xml_gridAndLeviOffsetX
    offset_z  = tm_props.NU_xml_gridAndLeviOffsetY
    tm_props.NU_xml_gridXoffset = offset_xy
    tm_props.NU_xml_gridYoffset = offset_z
    tm_props.NU_xml_leviXoffset = offset_xy
    tm_props.NU_xml_leviYoffset = offset_z


def getWayPointVariations() -> list:
    col = "COLLECTION_"
    return EnumProps().add(
        id   = "Start",
        name = "Start",
        desc = "Object will be a start",
        icon = col + COLLECTION_COLOR_TAG_GREEN
    ).add(
        id   = "Checkpoint",
        name = "Checkpoint",
        desc = "Object will be a checkpoint",
        icon = col + COLLECTION_COLOR_TAG_BLUE
    ).add(
        id   = "Finish",
        name = "Finish",
        desc = "Object will be a finish",
        icon = col + COLLECTION_COLOR_TAG_RED
    ).add(
        id   = "StartFinish",
        name = "Multilap (StartFinish)",
        desc = "Object will be a multilap, start and finish will be the same",
        icon = col + COLLECTION_COLOR_TAG_YELLOW
    ).add(
        id   = "None",
        name = "Default",
        desc = "Object will not be a waypoint",
        icon = "AUTO" 
    ).to_list()

     

def onWaypointUpdate(self,context) -> None:
    redraw_panels(self,context)
    set_waypointtype_of_active_collection()


def getItemXMLCollections() -> list:
    return EnumProps().add(
        id   = "Stadium",
        name = "Stadium",
        desc = "",
        icon = get_addon_icon("ENVI_STADIUM"),
    ).add(
        id   = "Canyon",
        name = "Canyon",
        desc = "",
        icon = get_addon_icon("ENVI_CANYON"),
    ).add(
        id   = "Valley",
        name = "Valley",
        desc = "",
        icon = get_addon_icon("ENVI_VALLEY"),
    ).add(
        id   = "Lagoon",
        name = "Lagoon",
        desc = "",
        icon = get_addon_icon("ENVI_LAGOON"),
    ).add(
        id   = "Storm",
        name = "Storm",
        desc = "",
        icon = get_addon_icon("ENVI_STORM"),
    ).add(
        id   = "Common",
        name = "Common",
        desc = "",
        icon = get_addon_icon("ENVI_COMMON"),
    ).add(
        id   = "SMCommon",
        name = "SMCommon",
        desc = "",
        icon = get_addon_icon("ENVI_COMMON"),
    ).to_list()


def getItemXMLType() -> list:
    return EnumProps().add(
        id   = "StaticObject",
        name = "StaticObject",
        desc = "Static Object",
        icon = "KEYFRAME",
    ).add(
        id   = "DynaObject",
        name = "DynaObject",
        desc = "Dynamic Object",
        icon = "KEYFRAME_HLT",
    ).to_list()



def getMeshXMLType() -> list:
    return EnumProps().add(
        id   = "Static",
        name = "Static",
        desc = "Static",
        icon = "KEYFRAME",
    ).add(
        id   = "Dynamic",
        name = "Dynamic",
        desc = "Dynamic",
        icon = "KEYFRAME_HLT",
    ).to_list()




def getImportTypes() -> list:
    return EnumProps().add(
        id   = "FILES",
        name = "Files",
        desc = "Files",
        icon = "FILE",
    ).add(
        id   = "FOLDER",
        name = "Folder",
        desc = "Folder",
        icon = "FILE_FOLDER",
    ).to_list()






@errorEnumPropsIfNadeoINIisNotValid
def getWorkItemsRootFolderNames(s,c) -> list:
    """return all root folders of ../Work/Items/foldernames[]"""
    rootFolderNames = []
    
    for folder in os.listdir( get_game_doc_path_work_items() ):
        if os.path.isdir( get_game_doc_path_work_items() + folder ):
            rootFolderNames.append(3*(folder,))    
    
    return rootFolderNames








def getIconPerspectives() -> list:
    return EnumProps().add(
        id   = "CLASSIC_SE",
        name = "Classic_SE",
        desc = "Bird view SE",
        icon = "FILE_TEXT",
    ).add(
        id   = "CLASSIC_SW",
        name = "Classic_SW",
        desc = "Bird view SW",
        icon = "FILE_TEXT",
    ).add(
        id   = "CLASSIC_NW",
        name = "Classic_NW",
        desc = "Bird view NW",
        icon = "FILE_TEXT",
    ).add(
        id   = "CLASSIC_NE",
        name = "Classic_NE",
        desc = "Bird view NE",
        icon = "FILE_TEXT", 
    ).add(
        id   = "TOP",
        name = "Top",
        desc = "From Top",
        icon = "ANCHOR_TOP",
    ).add(
        id   = "FRONT",
        name = "Front",
        desc = "From front",
        icon = "ANCHOR_CENTER",
    ).add(
        id   = "BACK",
        name = "Back",
        desc = "From back",
        icon = "ANCHOR_CENTER",
    ).add(
        id   = "LEFT",
        name = "Left",
        desc = "From left",
        icon = "ANCHOR_LEFT",
    ).add(
        id   = "RIGHT",
        name = "Right",
        desc = "From right",
        icon = "ANCHOR_RIGHT",
    ).add(
        id   = "BOTTOM",
        name = "Bottom",
        desc = "From bottom",
        icon = "ANCHOR_BOTTOM",
    ).to_list()


def getIconWorlds() -> list:
    return EnumProps().add(
        id   = "STANDARD",
        name = "Standard",
        desc = "Standard world with colorable background",
        icon = "WORLD",
    ).add(
        id   = "TM2020-STADIUM",
        name = "Stadium Day",
        desc = "TM2020 stadium day",
        icon = "IMAGE_DATA",
    ).add(
        id   = "TM2020-STADIUM-NIGHT",
        name = "Stadium Night",
        desc = "TM2020 stadium night",
        icon = "IMAGE_DATA",
    ).add(
        id   = "TM2020-STADIUM-SUNSET",
        name = "Stadium Sunset",
        desc = "TM2020 stadium sunset",
        icon = "IMAGE_DATA",
    ).add(
        id   = "TM2020-STADIUM-SUNRISE",
        name = "Stadium Sunrise",
        desc = "TM2020 stadium sunrise",
        icon = "IMAGE_DATA",
    ).add(
        id   = "HDRI",
        name = "HDRI",
        desc = "Any world HDRI Blender knows: built-in, your own studio lights and installed HDRI extensions",
        icon = "WORLD_DATA",
    ).to_list()


def get_world_studio_lights() -> dict:
    """name -> file path of every world HDRI in Blender's studio lights (built-in, user, extensions)"""
    return {sl.name: sl.path for sl in bpy.context.preferences.studio_lights if sl.type == 'WORLD' and sl.path}


_view_transform_cache: dict = {}
_view_transform_items: list = []   # enum items must stay referenced while Blender shows them

def get_view_transforms() -> list:
    """view transforms of the current color management config and display (Standard, AgX, Filmic, ...)"""
    import os
    display = getattr(getattr(bpy.context.scene, "display_settings", None), "display_device", "sRGB")
    path = os.environ.get("OCIO") or os.path.join(bpy.utils.system_resource("DATAFILES"), "colormanagement", "config.ocio")
    key = (path, display)
    if key not in _view_transform_cache:
        views = []
        try:
            import PyOpenColorIO as OCIO   # bundled with Blender; readable in draw (no scene writes)
            views = list(OCIO.Config.CreateFromFile(path).getViews(display))
        except Exception:
            pass
        if not views:
            # fallback: an invalid assignment raises a TypeError listing the valid identifiers (not possible in draw)
            import re
            try:
                bpy.context.scene.view_settings.view_transform = "__list__"
            except TypeError as e:
                found = re.search(r"not found in \((.*)\)", str(e))
                views = re.findall(r"'([^']*)'", found.group(1)) if found else []
            except AttributeError:
                return ["Standard"]   # draw context, try again later
        _view_transform_cache[key] = views or ["Standard"]
    return _view_transform_cache[key]


def get_icon_background(self) -> int:
    if self.CB_icon_transparentBG:
        return 0
    if self.LI_icon_world == "STANDARD":
        return 2   # the standard world is the background color
    return 1 if self.CB_icon_worldBackground else 2


def set_icon_background(self, value: int) -> None:
    self.CB_icon_transparentBG = value == 0
    if value:
        self.CB_icon_worldBackground = value == 1


def icon_view_transform_items(self, context) -> list:
    global _view_transform_items
    scene_vt = getattr(getattr(context.scene, "view_settings", None), "view_transform", "") if context else ""
    _view_transform_items = [("__SCENE__", f"Scene ({scene_vt})" if scene_vt else "Scene",
                              "Use the scene's color management (view transform, look, exposure)")]
    _view_transform_items += [(v, v, f"Icon colors with the {v} view transform") for v in get_view_transforms()]
    return _view_transform_items


def get_icon_view_transform(self) -> int:
    """0 = the scene's view transform (stored as an empty name), else 1 + index"""
    views = get_view_transforms()
    name = self.ST_icon_viewTransform
    return views.index(name) + 1 if name in views else 0


def set_icon_view_transform(self, value: int) -> None:
    views = get_view_transforms()
    self.ST_icon_viewTransform = views[value - 1] if 1 <= value <= len(views) else ""


def search_icon_hdris(self, context, edit_text) -> list:
    text = (edit_text or "").lower()
    return [name for name in get_world_studio_lights() if text in name.lower()]


# obsolete
def getIconPXdimensions() -> list:
    return EnumProps().add(
        id   = "64",
        name = "64 px",
        desc = "Icon size in pixel",
        icon = "FILE_IMAGE",
    ).add(
        id   = "128",
        name = "128 px",
        desc = "Icon size in pixel",
        icon = "FILE_IMAGE",
    ).add(
        id   = "256",
        name = "256 px",
        desc = "Icon  size in pixel",
        icon = "FILE_IMAGE",
    ).to_list()


def updateWorldBG(s,c) -> None:
    # only updates the icon world if it exists: the icon render builds it and sets the color itself.
    # (it used to build the world here, which also made it the scene's world)
    world = bpy.data.worlds.get("tm_icon_world")
    node  = world.node_tree.nodes.get("TM_BACKGROUND") if world and world.node_tree else None
    if node is not None:
        node.inputs[0].default_value = c.scene.tm_props.NU_icon_bgColor





def getMaterials(self, context):
    material_prop_list = EnumProps()
    materials          = bpy.data.materials
    
    if len(materials) == 0: 
        return ERROR_ENUM_PROPS
    
    for mat in materials:
        material_prop_list.add(
            id   = mat.name,
            name = mat.name,
            desc = mat.name,
            icon = "MATERIAL"
        )

    return material_prop_list.to_list()


def searchUpdatableMaterials(self, context, edit_text):
    """Update material field (Standard): materials of this file, not the ones of an asset library (read-only)"""
    from ..utils.MaterialAssetsLibrary import is_updatable_material
    text = (edit_text or "").lower()
    return [m.name for m in bpy.data.materials if is_updatable_material(m) and text in m.name.lower()]


def _show_material_link(tm_props, mat) -> None:
    """Standard panel Environment + Link fields for a material's link: its collection when that holds the link (old
    materials: their legacy environment), else the Supported / Experimental group or the collection that has it"""
    from ..utils.MaterialAssetsLibrary import materiallib_link_of
    from ..utils.materialLib import (get_materiallibrary_material_names, is_experimental_material,
                                     sync_link_search_collection, GROUP_SUPPORTED, GROUP_EXPERIMENTAL)
    mapped = materiallib_link_of(mat)
    if mapped is None:
        return
    collection, link = mapped
    current = str(tm_props.LI_materialCollectionLibrary)
    target = current if link in get_materiallibrary_material_names(current) else None
    if target is None and link in get_materiallibrary_material_names(collection):
        target = collection
    if target is None:
        group = GROUP_EXPERIMENTAL if is_experimental_material(link) else GROUP_SUPPORTED
        if link in get_materiallibrary_material_names(group):
            target = group
    if target is None:
        return
    try:
        if target != current:
            tm_props.LI_materialCollectionLibrary = target  # its update selects the first link
        tm_props.LI_materialLinkLibrary = link
    except TypeError:
        return
    sync_link_search_collection(str(tm_props.LI_materialCollectionLibrary))


def updateMaterialSettings(self, context):
    tm_props    = get_global_props()
    matToUpdate = get_global_props().ST_selectedExistingMaterial
    matToUpdate = bpy.data.materials.get(matToUpdate, None)

    if matToUpdate is None:
        debug("try to get selected material but failed")
        return

    from ..utils.MaterialAssetsLibrary import current_material_color, exports_color
    currentColor = current_material_color(matToUpdate)

    assignments = [
        ("tm_props.ST_materialAddName"      , "matToUpdate.name"),
        ("tm_props.LI_materialCollection"   , "matToUpdate.environment"),
        ("tm_props.LI_materialPhysicsId"    , "matToUpdate.physicsId"),
        ("tm_props.LI_materialModel"        , "matToUpdate.model"),
        ("tm_props.ST_selectedLinkedMat"    , "matToUpdate.link"),
        ("tm_props.ST_materialBaseTexture"  , "matToUpdate.baseTexture"),
        ("tm_props.NU_materialCustomColor"  , "currentColor"),
    ]

    for assignment in assignments:
        variable   = assignment[0]
        value      = assignment[1]
        assignment = f"{variable} = {value}" #"""tm_props.ST_materialAddName = matToUpdate.name"""
        try:
            exec(assignment)
        except TypeError:
            pass

    # V2 (materiallib) Environment + Link, also for old (legacy) link materials: their link looked up in the MaterialLib
    if matToUpdate.link and is_game_trackmania2020():
        try:
            _show_material_link(tm_props, matToUpdate)
        except Exception as e:      # no MaterialLib.txt yet etc.: the fields keep their values
            debug(f"link of {matToUpdate.name} not shown: {e}")

    # physic / gameplay / color of the selected material (else the Create inputs stay in the fields); after the link,
    # whose update turns the color on for colorable links. Color: what the export does (old materials: legacy rule)
    for prop, value in (
        ("CB_materialUsePhysicsId", matToUpdate.usePhysicsId),
        ("CB_materialUseGameplayId", matToUpdate.useGameplayId),
        ("LI_materialGameplayId", matToUpdate.gameplayId),
        ("CB_materialUseCustomColor", exports_color(matToUpdate)),
    ):
        try:
            setattr(tm_props, prop, value)
        except (TypeError, ValueError):
            pass

    if matToUpdate.baseTexture != "":
        tm_props.LI_materialChooseSource = "CUSTOM"
    else:
        tm_props.LI_materialChooseSource = "LINK"

    # Materials V2 type switch follows the selected material
    asset_props = getattr(matToUpdate, "tm_asset_properties", None)
    if asset_props is not None and asset_props.is_asset and asset_props.asset_type in ("TEXTURESET", "CUSTOMMATERIAL"):
        tm_props.LI_materialKind = asset_props.asset_type
    else:
        tm_props.LI_materialKind = "LINK"

    
    setCurrentMatBackupColor()
    redraw_panels(self,context)


# Create and Update share the material fields: the Create inputs are kept while Update shows a material.
# Restore order matters: the environment refills the link list, a new link rewrites the name (both in Create)
_CREATE_INPUT_PROPS = (
    "LI_materialKind", "LI_materialCollectionLibrary", "LI_materialLinkLibrary",
    "LI_materialCollection", "LI_materialModel", "ST_selectedLinkedMat", "ST_materialBaseTexture",
    "LI_materialChooseSource", "CB_materialUseAssetLibraryShader",
    "CB_materialUsePhysicsId", "LI_materialPhysicsId", "CB_materialUseGameplayId", "LI_materialGameplayId",
    "CB_materialUseCustomColor", "NU_materialCustomColor",
    "ST_materialAddName",
)
_create_inputs: dict = {}                   # in memory only: not saved, gone after a restart


def _stash_create_inputs(props) -> None:
    values = {}
    for name in _CREATE_INPUT_PROPS:
        try:
            value = getattr(props, name)
        except AttributeError:
            continue
        values[name] = tuple(value) if hasattr(value, "__len__") and not isinstance(value, str) else value
    _create_inputs.clear()
    _create_inputs.update(values)


def _restore_create_inputs(props) -> None:
    values = _create_inputs
    for name in _CREATE_INPUT_PROPS:
        if name in values:
            try:
                setattr(props, name, values[name])
            except (TypeError, ValueError, AttributeError):
                pass        # enum item gone (other environment / library): keep the current value


def onMaterialActionChanged(self, context):
    """Update: the fields show the selected material (the active object's material if none is selected);
    back to Create: the Create inputs typed before come back"""
    if self.LI_materialAction != "UPDATE":
        _restore_create_inputs(self)
        redraw_panels(self, context)
        return
    _stash_create_inputs(self)
    from ..utils.MaterialAssetsLibrary import is_updatable_material
    selected = bpy.data.materials.get(self.ST_selectedExistingMaterial)
    if selected is None or not is_updatable_material(selected):
        ob = getattr(context, "object", None)
        mat = getattr(ob, "active_material", None) if ob is not None else None
        if mat is not None and is_updatable_material(mat):
            self.ST_selectedExistingMaterial = mat.name     # its update callback fills the fields
            return
    updateMaterialSettings(self, context)


def setCurrentMatBackupColor() -> None:
    tm_props = get_global_props()
    method_is_update = tm_props.LI_materialAction == "UPDATE"

    if method_is_update is False:
        return
    
    mat = tm_props.ST_selectedExistingMaterial
    mat = bpy.data.materials.get(mat, None)
    
    tm_props.NU_materialCustomColorOld = mat.diffuse_color
    if mat.use_nodes:
        old_color = (0,0,0, 1)
        if "cus_color" in mat.node_tree.nodes:
            old_color = mat.node_tree.nodes["cus_color"].outputs[0].default_value
        elif "Principled BSDF" in mat.node_tree.nodes:
            old_color = mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value
        tm_props.NU_materialCustomColorOld = old_color


def _set_material_preview_color(mat, color) -> None:
    """color preview of the material panel; library shaders (TM2020 Material Assets Library) only get the cus_color tint"""
    asset_props = getattr(mat, "tm_asset_properties", None)
    if asset_props is not None and asset_props.is_asset and asset_props.asset_type in ("TEXTURESET", "CUSTOMMATERIAL"):
        return   # own preview from their textures, no color
    nodes = mat.node_tree.nodes if mat.use_nodes and mat.node_tree else {}
    if getattr(mat, "libraryAsset", ""):
        if "cus_color" in nodes:
            nodes["cus_color"].outputs[0].default_value = color
        return
    mat.diffuse_color = color
    if "cus_color" in nodes:
        nodes["cus_color"].outputs[0].default_value = color
    if "Principled BSDF" in nodes:
        nodes["Principled BSDF"].inputs["Base Color"].default_value = color


def applyMaterialLiveChanges() -> None:
    tm_props = get_global_props()
    method_is_update = tm_props.LI_materialAction == "UPDATE"

    if method_is_update is False:
        return
    
    mat = tm_props.ST_selectedExistingMaterial
    mat = bpy.data.materials.get(mat, None)

    if mat is not None:
        color = tm_props.NU_materialCustomColor
        _set_material_preview_color(mat, color)
        
        tm_props.NU_materialCustomColorOld = color


def setMaterialCustomColorLiveChanges(self, context) -> None:
    tm_props = get_global_props()
    method_is_update = tm_props.LI_materialAction == "UPDATE"

    if method_is_update is False:
        return
    
    mat = tm_props.ST_selectedExistingMaterial
    mat = bpy.data.materials.get(mat, None)

    if mat is not None:
        color = tm_props.NU_materialCustomColor
        _set_material_preview_color(mat, color)



def revertMaterialCustomColorLiveChanges() -> None:
    tm_props = get_global_props()
    method_is_update = tm_props.LI_materialAction == "UPDATE"

    if method_is_update is False:
        return
    
    mat = tm_props.ST_selectedExistingMaterial
    mat = bpy.data.materials.get(mat, None)

    if mat is not None:
        old_color = tm_props.NU_materialCustomColorOld
        _set_material_preview_color(mat, old_color)
        tm_props.NU_materialCustomColor = old_color




def getMaterialModelTypes()->list:
    return EnumProps().add(
        id   = "TDSN",
        name = "TDSN",
        desc = "Raw texture (_D.dds, _S.dds, _N.dds)",
        icon = get_addon_icon("MODEL_TDSN")
    ).add(
        id   = "TDOSN",
        name = "TDOSN",
        desc = "TDSN + 1bit transparency (100% or 0%)",
        icon = get_addon_icon("MODEL_TDOSN") 
    ).add(
        id   = "TDOBSN",
        name = "TDOBSN",
        desc = "TDSN + 256bit transparency (glass for example)",
        icon = get_addon_icon("MODEL_TDOBSN")
    ).add(
        id   = "TDSNI",
        name = "TDSNI",
        desc = "TDSN + glow, additional texture required: _I.dds",
        icon = get_addon_icon("MODEL_TDSNI")
    ).add(
        id   = "TDSNI_Night",
        name = "TDSNI_Night",
        desc = "TDSNI, but only in night and sunset mood",
        icon = get_addon_icon("MODEL_TDSNI_Night")
    ).add(
        id   = "TIAdd",
        name = "TIAdd",
        desc = "Glowing 256bit transparency, only _I.dds is used",
        icon = get_addon_icon("MODEL_TIADD")
    ).to_list()



def getMaterialCollectionTypes()->list:
    return EnumProps().add(
        id   = "Stadium",
        name = "Stadium",
        desc = "",
        icon = get_addon_icon("ENVI_STADIUM"),
    ).add(
        id   = "Canyon",
        name = "Canyon",
        desc = "",
        icon = get_addon_icon("ENVI_CANYON"),
    ).add(
        id   = "Valley",
        name = "Valley",
        desc = "",
        icon = get_addon_icon("ENVI_VALLEY"),
    ).add(
        id   = "Lagoon",
        name = "Lagoon",
        desc = "",
        icon = get_addon_icon("ENVI_LAGOON"),
    ).add(
        id   = "Storm",
        name = "Storm",
        desc = "",
        icon = get_addon_icon("ENVI_STORM"),
    ).add(
        id   = "Common",
        name = "Common",
        desc = "",
        icon = get_addon_icon("ENVI_COMMON"),
    ).to_list()


def getMaterialActions()->list:
    return EnumProps().add(
        id   = "CREATE",
        name = "Create",
        desc = "Create",
        icon = "ADD",
    ).add(
        id   = "UPDATE",
        name = "Update",
        desc = "Update",
        icon = "FILE_REFRESH",
    ).to_list()


def getMaterialTextureSourceOptions()->list:
    return EnumProps().add(
        id   = "LINK",
        name = "Link",
        desc = "Link",
        icon = "LINKED",
    ).add(
        id   = "CUSTOM",
        name = "Custom",
        desc = "Custom",
        icon = "FILE_IMAGE",
    ).to_list()


@errorEnumPropsIfNadeoINIisNotValid
def getMaterialPhysicIds(self=None, context=None)->list:
    """get physics from nadeoLibParser() and return as list(tuples)"""
    global material_physics #create global variable to read libfile only once
    
    if len(material_physics) > 1:
        return material_physics
    
    #calling get_nadeo_importer_lib_path while addon is registering not allowed:
    #AttributeError: "_RestrictedContext" object has no attribute "scene"
    #return tuple "ERROR" the first few milliseconds to fix it
    #then assign list of physics to matPhysics, to read file only once
    try:    libfile =  get_nadeo_importer_lib_path()
    except  AttributeError:
        return material_physics
    
    if not libfile.endswith("Lib.txt"):
        return material_physics
    
    try:
        libmats = get_nadeoimporter_materiallibrary_materials()
    except AttributeError:
        return material_physics
    
    if is_game_trackmania2020():
        # same list as the Material Type / Physics field of texture sets and custom materials
        from ..utils.ItemsExportV2Models import MaterialId
        items = EnumProps()
        for m in MaterialId:
            items.add(id=m.value, name=m.value, desc=m.value,
                      icon="FUND" if m.value in FAVORITE_PHYSIC_IDS else "AUTO")
        material_physics = items.to_list()
        return material_physics

    physics = []


    for envi in libmats:
        for mat in libmats[envi]:
            mat = libmats[envi][mat]
            phy = mat["PhysicsId"]
            if phy not in physics:
                physics.append(phy)
    
    #some physics are not used by nadeo but exist.
    known = {p.lower() for p in physics}
    for missingPhysic in MISSING_PHYSIC_IDS_IN_NADEOLIB:
        if missingPhysic.lower() not in known:
            known.add(missingPhysic.lower())
            physics.append(missingPhysic)

    physics.sort(key=str.lower)
    physicsWithIcons = EnumProps()
    
    for phy in physics:
        icon = "FUND" if phy in FAVORITE_PHYSIC_IDS else "AUTO"
        physicsWithIcons.add(
            id   = phy,
            name = phy,
            desc = phy,
            icon = icon  
        )

    material_physics = physicsWithIcons.to_list()
    return material_physics


def getMaterialLinks(self, context)-> list:
    global material_links
    tm_props = get_global_props()

    if material_links is not ERROR_ENUM_PROPS:
        return material_links


    try:    libfile =  get_nadeo_importer_lib_path()
    except  AttributeError:
        return material_links

    if not libfile.endswith("Lib.txt"):
        return material_links
    
    materials    = []
    libmats      = get_nadeoimporter_materiallibrary_materials()
    selectedEnvi = str(tm_props.LI_materialCollection).lower()
    i = 0

    for envi in libmats:
        if envi.lower() == selectedEnvi:
            for mat in libmats[envi]:
                if mat not in materials:
                    materials.append((mat, mat, mat))
                    i += 1
            break
    
    materials.sort()
    material_links = materials
    return material_links


# V2 (TM2020 materiallib driven) material enums, independent from the legacy material enums above.
# Lists are cached on module level, Blender needs the strings of enum callbacks to stay alive.
_material_collections_library = ERROR_ENUM_PROPS
_material_links_library       = ERROR_ENUM_PROPS

def getMaterialCollectionTypesLibrary(self=None, context=None)->list:
    global _material_collections_library
    from ..utils.materialLib import get_materiallibrary_collection_names, GROUP_SUPPORTED, GROUP_EXPERIMENTAL

    names = get_materiallibrary_collection_names()
    if not names:
        return ERROR_ENUM_PROPS

    # the two groups first (Supported = index 0 = default), a separator line, then the MaterialLib collections
    enum_items = EnumProps()
    enum_items.add(id=GROUP_SUPPORTED, name="TM2020 Supported",
                   desc="All materials the game supports for items, from every environment", icon="CHECKMARK")
    enum_items.add(id=GROUP_EXPERIMENTAL, name="Experimental",
                   desc="Native game materials that are not officially supported for items (Experimental_*). "
                        "They may look or behave wrong in game", icon="EXPERIMENTAL")
    for name in names:
        try:    icon = get_addon_icon(f"ENVI_{name.upper()}")
        except  Exception: icon = "NONE"
        enum_items.add(id=name, name=name, desc=name, icon=icon)
    items = enum_items.to_list()
    _material_collections_library = items[:2] + [None] + items[2:]
    return _material_collections_library


def getMaterialLinksLibrary(self, context)->list:
    global _material_links_library
    from ..utils.materialLib import get_materiallibrary_material_names

    names = get_materiallibrary_material_names(str(self.LI_materialCollectionLibrary))
    if not names:
        return ERROR_ENUM_PROPS

    _material_links_library = [(name, name, name) for name in names]
    return _material_links_library


def getMaterialGameplayIds(self, context)->None:
    gameplay_id_props_list = EnumProps()

    for gameplay_id in GAMEPLAY_IDS_TM2020:
        gameplay_id_props_list.add(
            id   = gameplay_id,
            name = gameplay_id,
            desc = gameplay_id,
            icon = "AUTO"
        )
    return gameplay_id_props_list.to_list()



def get_texture_sources() -> list:
    return EnumProps().add(
        id   = "CUSTOM",
        name = "Custom",
        desc = "Custom path",
        # icon = "FILE_FOLDER"
    ).add(
        id   = "DEFAULT",
        name = "Default",
        desc = "Default path",
        # icon = "FILE_FOLDER"
    ).add(
        id   = "MODWORK",
        name = "ModWork",
        desc = "Take textures from active modwork/image folder",
        # icon = "NEWFOLDER"
    ).add(
        id   = "MOD",
        name = "Mod",
        desc = "Take textures from a texture mod (zip or folder in Skins/Stadium/Mod)",
    ).to_list()


def get_texture_sources_prefer_kind() -> list:
    return EnumProps().add(
        id   = "DDS",
        name = "DDS",
    ).add(
        id   = "PSD",
        name = "PSD",
    ).add(
        id   = "TGA",
        name = "TGA",
    ).to_list()


def get_car_names() -> list:
    return EnumProps().add(
        id   = ADDON_ITEM_FILEPATH_CAR_TRACKMANIA2020_STADIUM,
        name = "Car Stadium",
        desc = "Stadium",
        icon = get_addon_icon("TRACKMANIA2020")
    ).add(
        id   = ADDON_ITEM_FILEPATH_CAR_TRACKMANIA2020_SNOW,
        name = "Car Snow",
        desc = "Stadium",
        icon = get_addon_icon("TRACKMANIA2020")
    ).add(
        id   = ADDON_ITEM_FILEPATH_CAR_TRACKMANIA2020_RALLY,
        name = "Car Rally",
        desc = "Stadium",
        icon = get_addon_icon("TRACKMANIA2020")
    ).add(
        id   = ADDON_ITEM_FILEPATH_CAR_MANIAPLANET_STADIUM,
        name = "Car Stadium",
        desc = "Stadium",
        icon = get_addon_icon("MANIAPLANET")
    ).add(
        id   = ADDON_ITEM_FILEPATH_CAR_MANIAPLANET_CANYON,
        name = "Car Canyon",
        desc = "Canyon",
        icon = get_addon_icon("MANIAPLANET")
    ).add(
        id   = ADDON_ITEM_FILEPATH_CAR_MANIAPLANET_VALLEY,
        name = "Car Valley",
        desc = "Valley",
        icon = get_addon_icon("MANIAPLANET")
    ).add(
        id   = ADDON_ITEM_FILEPATH_CAR_MANIAPLANET_LAGOON,
        name = "Car Lagoon",
        desc = "Lagoon",
        icon = get_addon_icon("MANIAPLANET")
    ).to_list()


def getTriggerNames() -> list:
    return EnumProps().add(
        id   = ADDON_ITEM_FILEPATH_TRIGGER_WALL_32x8,
        name = "Wall 32x8",
        desc = "Wall 32x8",
        # icon = "SELECT_INTERSECT"
    ).to_list()


vanilla_items:List[str] = None
def get_ingame_vanilla_item_names(self, context, edit_text) -> List[str]:
    global vanilla_items
    
    if vanilla_items:
        return vanilla_items

    items = []
    fpath = fix_slash(get_addon_assets_path() + "/misc/item_list.txt")

    with open(fpath, "r") as file:
        for line in file.readlines():
            match = re.search(r"^(?P<name>\w+|\-+)", line, flags=re.IGNORECASE)
            name = match.group("name")

            if name:
                items.append(name)
    
    vanilla_items = items
    return vanilla_items



def getWorkspaceNames(self, context) -> list:
    workspaces = [w.name for w in bpy.data.workspaces]
    enums = EnumProps()
    
    # filter so a "UV" workspace is the default
    for wspace in workspaces:
        if "UV" in wspace:
            workspaces.remove(wspace)
            workspaces.insert(0, wspace) 
            break

    for wspace in workspaces:
        enums.add(wspace, "Workspace: "+wspace, wspace, "GREASEPENCIL")
    
    return enums.to_list()


def get_itemxml_display_menu() -> list:
    return EnumProps().add(
        "simple",
        "Simple",
        "Minimal settings",
    ).add(
        "advanced",
        "Advanced",
        "Advanced settings"
    ).add(
        "template",
        "Templates",
        "Use & Configure Templates"
    ).to_list()


def getGridSizes() -> list:
    return EnumProps().add(
        "1",
        "1",
        "1x1 grid"
    ).add(
        "8",
        "8",
        "8x8 grid",
    ).add(
        "16",
        "16",
        "16x16 grid",
    ).add(
        "32",
        "32",
        "32x32 grid",
    ).add(
        "64",
        "64",
        "64x64 grid",
    ).to_list()


def getGridDivisionSizes() -> None:
    return EnumProps().add(
        "1",
        "1",
    ).add(
        "8",
        "8",
    ).add(
        "16",
        "16",
    ).add(
        "32",
        "32",
    ).add(
        "64",
        "64",
    ).to_list()


def getClipStartSizes() -> None:
    return EnumProps().add(
        "0.01",
        "Min",
    ).add(
        "4",
        "Normal",
    ).add(
        "64",
        "Max",
    ).to_list()

def getClipEndSizes() -> None:
    return EnumProps().add(
        "64",
        "Min",
    ).add(
        "1000",
        "Normal",
    ).add(
        "20000",
        "Max",
    ).to_list()


def getSimpleGridParams() -> list:
    # grids = [0, 0.5, 1, 2, 4, 8, 16, 32]
    # enums = EnumProps()
    # for grid in grids:
    #     enums.add(str(grid), str(grid))

    enums = EnumProps()
    enums.add("0",  "", icon=ICON_MAGNET)
    # enums.add("0.5","0.5",)
    enums.add("1",  "1",)
    enums.add("2",  "2",)
    enums.add("4",  "4",)
    enums.add("8",  "8",)
    enums.add("16", "16",)
    enums.add("32", "32",)
    # enums.add("64", "64",)
    return enums.to_list()


def get_itemxml_template_names_enum(self, context) -> list:
    templates = EnumProps()
    for template in context.scene.tm_props_itemxml_templates:
        templates.add(
            id=template.name,
            name=template.name,
        )
    return templates.to_list() or ERROR_ENUM_PROPS


_placement_template_enum_items: list = []  # Blender does not copy dynamic enum strings, they must stay referenced

def get_item_config_template_names_enum(self, context) -> list:
    from ..utils.ItemsExportV2Models import list_placement_templates, TEMPLATE_SOURCE_BLEND
    global _placement_template_enum_items
    templates = EnumProps()
    for template_id, source, _ in list_placement_templates():
        templates.add(
            id=template_id,
            name=template_id,
            desc="Embedded in the blend file" if source == TEMPLATE_SOURCE_BLEND else "Local template",
        )
    _placement_template_enum_items = templates.to_list() or ERROR_ENUM_PROPS
    return _placement_template_enum_items

class MediaTrackerClips:
    current_names:list[str] = []

def provide_current_map_mt_clip_names(self, context, edit_text) -> list:
    return MediaTrackerClips.current_names



def get_animphaseoffset_values():
    enums = EnumProps()
    for val in DOTNET_ITEM_ANIMATION_PHASE_OFFSETS:
        enums.add(val, val)
    return enums.to_list()


def get_lightmapquality_values():
    enums = EnumProps()
    for val in DOTNET_ITEM_LIGHTMAP_QUALITIES:
        enums.add(val, val)
    return enums.to_list()



def get_difficultycolor_values():
    enums = EnumProps()
    for val in DOTNET_ITEM_DIFFICULTY_COLORS:
        enums.add(val, val, "", DIFFICULTYCOLOR_ICON_MAP.get(val, ICON_QUESTION))
    return enums.to_list()


def get_dangerous_manual_manipulation_types():
    props = EnumProps()
    for prop in DANGEROUS_MANUAL_MANIPULATION_TYPES:
        props.add(prop, prop.title())
    return props.to_list()

def getCompatiblePatchGroups() -> list:
    return [
        (group, group, "")
        for group in PLACEMENT_KNOWN_PATCH_GROUPS
    ]

def _alternation(items):
    return "|".join(re.escape(i) for i in items)

# build after the SPECIAL_NAME_* constants are defined
_PREFIX_RE = re.compile(rf"^(?:{_alternation(SPECIAL_NAME_PREFIXES)})+", re.IGNORECASE)
_SUFFIX_RE = re.compile(rf"(?:{_alternation(SPECIAL_NAME_SUFFIXES)})+$", re.IGNORECASE)


def toggleNameSpecialPrefix(obj, prefix: str) -> None:
    name = obj.name
    had_prefix = name.lower().startswith(prefix.lower())
    name = _PREFIX_RE.sub("", name)          # strip all special prefixes at the start
    obj.name = name if had_prefix else prefix + name


def toggleNameSpecialSuffix(obj, suffix: str) -> None:
    name = obj.name
    had_suffix = name.lower().endswith(suffix.lower())
    name = _SUFFIX_RE.sub("", name)          # strip all special suffixes at the end
    obj.name = name if had_suffix else name + suffix


def toggle_infix(obj, infix: str) -> None:
    name = obj.name
    infix_re = re.compile(re.escape(infix), re.IGNORECASE)

    if infix_re.search(name):
        obj.name = infix_re.sub("", name)
    else:
        m = _PREFIX_RE.match(name)           # insert after any special prefixes
        pos = m.end() if m else 0
        obj.name = name[:pos] + infix + name[pos:]


_PREFIX_TOKEN_RE = re.compile(_alternation(sorted(SPECIAL_NAME_PREFIXES, key=len, reverse=True)), re.IGNORECASE)


def _prefix_run(name: str) -> tuple[str, list[str]]:
    """the special prefixes at the start of the name: (run, [prefixes in order])"""
    m = _PREFIX_RE.match(name)
    run = m.group(0) if m else ""
    return run, _PREFIX_TOKEN_RE.findall(run)


def has_prefix(name: str, prefix: str) -> bool:
    """prefix anywhere in the special prefixes at the start ("_ignore__socket_X" has both)"""
    return any(t.lower() == prefix.lower() for t in _prefix_run(name)[1])


def set_name_prefix(obj, prefix: str, on: bool) -> None:
    """add or remove one special prefix to match a flag; other prefixes and infixes stay"""
    if has_prefix(obj.name, prefix) == bool(on):
        return
    run, tokens = _prefix_run(obj.name)
    rest = obj.name[len(run):]
    tokens = [prefix] + tokens if on else [t for t in tokens if t.lower() != prefix.lower()]
    obj.name = "".join(tokens) + rest


def set_infix(obj, infix: str, on: bool) -> None:
    """add or remove an infix to match a flag"""
    if has_infix(obj.name, infix) != bool(on):
        toggle_infix(obj, infix)

def has_suffix(name: str, suffix: str) -> bool:
    return name.lower().endswith(suffix.lower())

def has_infix(name: str, infix: str) -> bool:
    return infix.lower() in name.lower()

#collection
def apply_collection_type(collection: bpy.types.Collection, type_id: str) -> None:
    from ..utils.CollectionTypes import get_type_color_tag
    color_tag = get_type_color_tag(type_id)
    if color_tag is not None:
        collection.color_tag = color_tag
    else:
        collection.color_tag = WAYPOINTS[getattr(collection, CollectionProp.WAYPOINT_TYPE, "None")]