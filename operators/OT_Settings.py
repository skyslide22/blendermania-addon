import bpy
import os.path
import string
import webbrowser
import addon_utils
from bpy.types import Operator
from bpy.props import StringProperty, EnumProperty
from ..ui.widgets.progress import ProgressTaskMixin
from ..utils.Constants      import *
from ..utils.Functions      import *
from ..utils.NadeoXML       import (
    add_itemxml_template
)
from ..utils.FunctionsV2      import props_to_dict, props_from_dict

# from ..properties.ItemXMLTemplatesProperties import (
#     ItemXMLTemplate
# )

class TM_OT_Settings_AutoFindNadeoIni(Operator):
    bl_idname = "view3d.tm_autofindnadeoini"
    bl_description = "Automatic find NadeoIni"
    bl_label = "Automatic find NadeoIni"
        
    def execute(self, context):
        autoFindNadeoIni()
        return {"FINISHED"}


class TM_OT_Settings_OpenUrl(Operator):
    bl_idname = "view3d.tm_open_url"
    bl_description = "Execute help"
    bl_label = "Execute help"

    url: StringProperty("")
        
    def execute(self, context):
        open_url(self.url)
        return {"FINISHED"}

class TM_OT_Settings_OpenMessageBox(Operator):
    bl_idname = "view3d.tm_open_messagebox"
    bl_description = "Execute help"
    bl_label = "Execute help"

    @classmethod
    def get_text(*args: [str]) -> str:
        return __class__.text_splitter.join(args[1:]) # first item is bpy rna ?? skip..

    text_splitter = "%%%"

    link: StringProperty("")
    title: StringProperty("")
    infos: StringProperty("")
        
    def execute(self, context):
        if len(self.link) > 1:
            webbrowser.open(self.link, new=2)
        else:
            show_report_popup(self.title, [s for s in self.infos.split(__class__.text_splitter)], icon=ICON_INFO)
        return {"FINISHED"}


class TM_OT_Settings_OpenFolder(Operator):
    bl_idname = "view3d.tm_open_folder"
    bl_description = "Execute help"
    bl_label = "Execute help"

    folder: StringProperty("")
        
    def execute(self, context):
        open_folder(self.folder)
        return {"FINISHED"}


class TM_OT_Settings_OpenBlendermaniaFolder(Operator):
    """Open a folder of Items/_Blendermania (created if missing, with its README)"""
    bl_idname = "view3d.tm_open_blendermania_folder"
    bl_label = "Open Blendermania folder"
    bl_description = "Open the folder in the file explorer (Items/_Blendermania, see its README.txt)"

    folder: EnumProperty(items=[
        ("ROOT", "Blendermania", "Items/_Blendermania: everything the addon writes into Items, README.txt says what is safe to delete"),
        ("ASSETS", "Assets", "Asset libraries: installs (can be installed again) and your own libraries"),
        ("CACHE", "Cache", "Safe to delete: rebuilt when needed"),
        ("GBX_ASSETS", "GbxAssets", "Files exported items reference (light animations, shared parts): NOT safe to delete"),
    ], default="ROOT")

    @classmethod
    def description(cls, context, props):
        return next(i[2] for i in cls.__annotations__["folder"].keywords["items"] if i[0] == props.folder)

    def execute(self, context):
        from ..utils import Folders
        path = {"ROOT": Folders.root, "ASSETS": Folders.assets_dir, "CACHE": Folders.cache_dir,
                "GBX_ASSETS": Folders.gbx_assets_dir}[self.folder]()
        if path is None:
            self.report({"ERROR"}, "Game Items folder unknown: select the game / Nadeo.ini first")
            return {"CANCELLED"}
        Folders.write_readme()
        path.mkdir(parents=True, exist_ok=True)
        open_folder(str(path))
        return {"FINISHED"}


class TM_OT_Settings_ClearCache(Operator):
    bl_idname = "view3d.tm_clear_cache"
    bl_label = "Clear Cache"
    bl_description = ("Delete Items/_Blendermania/Cache (map item list, item icons, items extracted from imported maps, "
                      "unpacked texture mods). Everything is rebuilt when needed")
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        import shutil
        from ..utils import Folders
        path = Folders.cache_dir()
        if path is None or not path.is_dir():
            self.report({"INFO"}, "Cache is empty")
            return {"FINISHED"}
        size = Folders.folder_size(path)
        errors = []
        for entry in path.iterdir():
            try:
                shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
            except OSError as e:
                errors.append(f"{entry.name}: {e}")
        Folders.invalidate_size_cache()
        if errors:
            self.report({"WARNING"}, f"Some files are in use and were kept: {errors[0]}")
        else:
            self.report({"INFO"}, f"Cache cleared ({size / 1048576:.1f} MB)")
        return {"FINISHED"}


class TM_OT_Settings_DebugAll(Operator):
    bl_idname = "view3d.tm_debug_all"
    bl_description = "Execute help"
    bl_label = "Execute help"

    def execute(self, context):
        debug_all()
        return {"FINISHED"}


class TM_OT_Settings_OpenConvertReport(Operator):
    bl_idname = "view3d.tm_open_convert_report"
    bl_description = "Execute help"
    bl_label = "Execute help"

    def execute(self, context):
        open_convert_report()
        return {"FINISHED"}




class TM_OT_Settings_InstallNadeoImporter(Operator):
    bl_idname = "view3d.tm_installnadeoimporter"
    bl_description = "install nando importerino"
    bl_label = "Install Nadeoimporter"
        
    def execute(self, context):
        # installNadeoImporter()
        install_nadeoimporter_addon_assets()
        return {"FINISHED"}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)
    
    def draw(self, context):
        layout = self.layout
        layout.label(text="Are you sure you want to install the nadeoimporter?")

class TM_OT_Settings_InstallGameTextures(Operator):
    bl_idname = "view3d.tm_installgametextures"
    bl_description = "Download game textures and install in /Items/Textures/<>"
    bl_label = "Download Game Textures"
        
    def execute(self, context):
        install_game_textures()
        return {"FINISHED"}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)
    
    def draw(self, context):
        layout = self.layout
        layout.label(text="Are you sure you want to install the game textures?")

class TM_OT_Settings_InstallGameAssetsLIbrary(Operator):
    bl_idname = "view3d.tm_installgameassetslibrary"
    bl_description = "Download assets library (download textures as well to see them in blender)"
    bl_label = "Download Game Assets Library"
        
    def execute(self, context):
        install_game_assets_library()
        return {"FINISHED"}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)
    
    def draw(self, context):
        layout = self.layout
        layout.label(text="Are you sure you want to install the asset library?")

class TM_OT_Settings_InstallBlendermaniaDotnet(Operator):
    bl_idname = "view3d.tm_install_blendermania_dotnet"
    bl_description = "Download blendermania-dotnet for activate map manipulation pannels"
    bl_label = "Download nlendermania-dotnet"
        
    def execute(self, context):
        install_blendermania_dotnet()
        return {"FINISHED"}



class TM_OT_Settings_UpdateAddonResetSettings(Operator):
    """open convert report"""
    bl_idname = "view3d.tm_resetaddonupdatesettings"
    bl_description = "Reset settings after update"
    bl_icon = 'MATERIAL'
    bl_label = "Reset settings after update"
        
    def execute(self, context):
        tm_props = get_global_props()
        tm_props.CB_addonUpdateDLRunning  = False
        tm_props.NU_addonUpdateDLProgress = 0
        tm_props.ST_addonUpdateDLmsg    = ""
        tm_props.CB_addonUpdateDLshow     = False
        return {"FINISHED"}


class TM_OT_Settings_UpdateAddon(Operator):
    bl_idname = "view3d.tm_updateaddonrestartblender"
    bl_description = "fetch latest version from github, install and restart blender (asks about unsaved changes)"
    bl_label = "Update addon"
    bl_options = {"REGISTER"}

    beta: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})

    @classmethod
    def description(cls, context, properties):
        if properties.beta:
            return ("Install the newest beta (pre-release), restart blender (asks about unsaved changes). "
                    "Beta builds are offered newer betas and full releases from then on")
        return "fetch latest version from github, install and restart blender (asks about unsaved changes)"

    def execute(self, context):
        if AddonUpdate.is_dev_install():
            show_report_popup("Dev environment", ["The addon folder is a git checkout, update it with git"], "ERROR")
            return {"CANCELLED"}
        # nothing is saved here: before the restart view3d.tm_addonrestart asks about unsaved changes
        updateAddon(self.beta)
        return {"FINISHED"}


class TM_OT_AddonRestart(Operator):
    """asked after an addon update was installed while the file has unsaved changes"""
    bl_idname = "view3d.tm_addonrestart"
    bl_label = "Restart Blender"
    bl_description = "Restart Blender to use the installed addon version"
    bl_options = {"INTERNAL"}

    action: EnumProperty(name="Unsaved changes", items=(
        ("SAVE", "Save and restart", "Save the file, then restart Blender with it"),
        ("DISCARD", "Restart without saving", "Unsaved changes are lost; the file opens as last saved"),
    ), options={"SKIP_SAVE"})

    def invoke(self, context, event):
        self.action = "SAVE" if bpy.data.filepath else "DISCARD"
        return context.window_manager.invoke_props_dialog(self, width=380, title="Addon updated: restart Blender?",
                                                          confirm_text="Restart")

    def draw(self, context):
        col = self.layout.column(align=True)
        name = os.path.basename(bpy.data.filepath) if bpy.data.filepath else "This file (never saved)"
        col.label(text=f"{name} has unsaved changes.", icon="ERROR")
        col.separator()
        row = col.row()
        row.enabled = bool(bpy.data.filepath)
        row.prop_enum(self, "action", "SAVE")
        col.prop_enum(self, "action", "DISCARD")
        col.separator()
        if not bpy.data.filepath:
            col.label(text="To keep it: Cancel, File > Save As, then restart Blender.", icon="INFO")
        col.label(text="Cancel: the new version is used after the next restart.", icon="INFO")

    def execute(self, context):
        if self.action == "SAVE":
            if not bpy.data.filepath:
                return {"CANCELLED"}
            try:
                bpy.ops.wm.save_mainfile()
            except RuntimeError as e:
                show_report_popup("FILE NOT SAVED!", [str(e), "Blender was not restarted"], "ERROR")
                return {"CANCELLED"}
            if bpy.data.is_dirty:
                return {"CANCELLED"}
        restart_blender()
        return {"FINISHED"}

    def cancel(self, context):
        get_global_props().ST_addonUpdateDLmsg = "Installed: used after the next Blender restart"



_ADDON_VERSION_ITEMS = []   # dynamic enum items must stay referenced
# releases up to this one read releases/latest only: once installed they never offer a beta again
LAST_VERSION_WITHOUT_BETA_CHANNEL = (4, 5, 6, 1, 0)


def _addon_version_items(self, context):
    _ADDON_VERSION_ITEMS.clear()
    for release in AddonUpdate.releases:
        if release.version == AddonUpdate.addon_version:
            note = " (installed)"
        elif release.version > AddonUpdate.addon_version:
            note = ""
        else:
            note = " (older)"
        beta    = " beta" if release.prerelease else ""
        blender = f"Blender {release.blender_version[0]}.{release.blender_version[1]}" if release.blender_version[0] else "Blender ?"
        _ADDON_VERSION_ITEMS.append((release.tag, f"{release.label}{note}", f"{release.tag}{beta}, for {blender}"))
    if not _ADDON_VERSION_ITEMS:
        _ADDON_VERSION_ITEMS.append(("NONE", "No releases found", "GitHub could not be reached"))
    return _ADDON_VERSION_ITEMS


class TM_OT_Settings_InstallAddonVersion(Operator):
    bl_idname = "view3d.tm_installaddonversion"
    bl_description = "Install any released version (also older ones or betas) and restart blender (asks about unsaved changes)"
    bl_label = "Install addon version"
    bl_options = {"REGISTER"}

    version: bpy.props.EnumProperty(name="Version", items=_addon_version_items)

    def selected(self):
        return next((r for r in AddonUpdate.releases if r.tag == self.version), None)

    def invoke(self, context, event):
        if AddonUpdate.is_dev_install():
            show_report_popup("Dev environment", ["The addon folder is a git checkout, update it with git"], "ERROR")
            return {"CANCELLED"}
        if not AddonUpdate.releases_checked:
            AddonUpdate.check_for_new_release()
        if not AddonUpdate.releases:
            show_report_popup("No releases found", ["GitHub could not be reached, try again later"], "ERROR")
            return {"CANCELLED"}
        return context.window_manager.invoke_props_dialog(self, width=360, confirm_text="Install & restart")

    def draw(self, context):
        layout = self.layout
        layout.label(text=f"Installed: {AddonUpdate.addon_version_label}")
        layout.prop(self, "version")
        release = self.selected()
        if release is None:
            return
        col = layout.column(align=True)
        if release.version == AddonUpdate.addon_version:
            col.label(text="This version is installed already (reinstalls it)", icon="INFO")
        elif release.version < AddonUpdate.addon_version:
            col.label(text="Downgrade: settings added later are lost", icon="ERROR")
            col.label(text="in blend files you save with the older version.")
        if release.prerelease:
            col.label(text="Beta: you get beta updates from then on", icon="EXPERIMENTAL")
        elif AddonUpdate.is_beta_build:
            col.label(text="Full release: you leave the beta channel", icon="INFO")
        if release.version <= LAST_VERSION_WITHOUT_BETA_CHANNEL:
            col.label(text="This version only updates to full releases", icon="INFO")
        if release.blender_too_old:
            col.alert = True
            col.label(text=f"Needs Blender {release.blender_version[0]}.{release.blender_version[1]}", icon="CANCEL")
        elif release.blender_version[:2] < bpy.app.version[:2] and release.blender_version[0]:
            col.label(text=f"Made for Blender {release.blender_version[0]}.{release.blender_version[1]}, may not work", icon="ERROR")

    def execute(self, context):
        release = self.selected()
        if release is None:
            return {"CANCELLED"}
        if release.blender_too_old:
            show_report_popup("Blender too old", [f"{release.label} needs Blender "
                              f"{release.blender_version[0]}.{release.blender_version[1]}"], "ERROR")
            return {"CANCELLED"}
        AddonUpdate.do_update(release=release)
        return {"FINISHED"}


class TM_OT_Settings_UpdateAddonCheckForNewRelease(Operator):
    bl_idname = "view3d.tm_checkfornewaddonrelease"
    bl_description = "check if new addon release is available"
    bl_label = "check for new release"
    bl_options = {"REGISTER"}
        
    def execute(self, context):
        AddonUpdate.check_for_new_release()
        if not AddonUpdate.new_addon_available and AddonUpdate.beta is None:
            show_report_popup(
"No update available")
        return {"FINISHED"}




def find_nadeo_ini_trackmania2020():
    tm_props          = get_global_props()
    program_data_paths= [ fix_slash(PATH_PROGRAM_FILES_X86), fix_slash(PATH_PROGRAM_FILES) ]
    steamapps         = "Steam/steamapps/common"
    mp_envis          = ["TMStadium", "TMCanyon", "SMStorm", "TMValley", "TMLagoon"]
    alphabet          = list(string.ascii_lowercase) #[a-z]
    paths = []

    if is_file_existing(tm_props.ST_nadeoIniFile_TM):
        debug("Saved Nadeo.ini for trackmania2020 already found, keep using it.")
        return

    for pd_path in program_data_paths:
        paths.append(f"{pd_path}/Ubisoft/Ubisoft Game Launcher/games/Trackmania/Nadeo.ini".replace("/", "\\"))
        paths.append(f"{pd_path}/Epic Games/TrackmaniaNext/Nadeo.ini".replace("/", "\\"))
        paths.append(f"{pd_path}/Trackmania/Nadeo.ini".replace("/", "\\"))
        paths.append(f"{pd_path}/{steamapps}/Trackmania/Nadeo.ini".replace("/", "\\"))

    for char in alphabet:
        paths.append(fr"{char}:\Trackmania\Nadeo.ini")
        paths.append(fr"{char}:\Games\Trackmania\Nadeo.ini")
        paths.append(fr"{char}:\Ubisoft\Ubisoft Game Launcher\games\Trackmania\Nadeo.ini")
        paths.append(fr"{char}:\Ubisoft Games\Trackmania\Nadeo.ini")
        paths.append(fr"{char}:\Ubisoft Game Launcher\games\Trackmania\Nadeo.ini")
        paths.append(fr"{char}:\Epic Games\TrackmaniaNext\Nadeo.ini")
        paths.append(fr"{char}:\games\uplay\Trackmania\Nadeo.ini")

    debug("Try to find Nadeo.ini for trackmania2020 in most used installation paths:")

    ini = ""

    for path in paths:
        debug(path)
        if os.path.isfile(path):
            ini = path
            debug("Found!")
            break

    if ini == "": 
        ini=MSG_ERROR_NADEO_INI_NOT_FOUND
        debug("Nadeo.ini for trackmania2020 not found!")

    tm_props.ST_nadeoIniFile_TM = ini

    


def find_nadeo_ini_maniaplanet():
    tm_props          = get_global_props()
    program_data_paths= [ fix_slash(PATH_PROGRAM_FILES_X86), fix_slash(PATH_PROGRAM_FILES) ]
    steamapps         = "Steam/steamapps/common"
    mp_envis          = ["TMStadium", "TMCanyon", "SMStorm", "TMValley", "TMLagoon"]
    alphabet          = list(string.ascii_lowercase) #[a-z]
    paths = []

    if is_file_existing(tm_props.ST_nadeoIniFile_MP):
        debug("Saved Nadeo.ini for maniaplanet already found, keep using it.")
        return

    for pd_path in program_data_paths:
        paths.append(f"{pd_path}/ManiaPlanet/Nadeo.ini".replace("/", "\\"))

    for char in alphabet:
        paths.append(fr"{char}:\ManiaPlanet\Nadeo.ini")
        paths.append(fr"{char}:\Games\ManiaPlanet\Nadeo.ini")
        paths.append(fr"{char}:\Spiele\ManiaPlanet\Nadeo.ini")

    for envi in mp_envis:
        for pd_path in program_data_paths:
            paths.append(f"{pd_path}/{steamapps}/ManiaPlanet_{envi}/Nadeo.ini".replace("/", "\\"))

    debug("Try to find Nadeo.ini for maniaplanet in most used installation paths:")

    ini = ""

    for path in paths:
        debug(path)
        if os.path.isfile(path):
            ini = path
            debug("Found!")
            break

    if ini == "": 
        ini=MSG_ERROR_NADEO_INI_NOT_FOUND
        debug("Nadeo.ini for maniaplanet not found!")

    tm_props.ST_nadeoIniFile_MP = ini
    




def autoFindNadeoIni()->None:
    find_nadeo_ini_maniaplanet()
    find_nadeo_ini_trackmania2020()





# TODO snake_case & rename & separate get_defaults()
def getDefaultSettingsJSON() -> dict:
    file_exist = is_file_existing(PATH_DEFAULT_SETTINGS_JSON)

    def get_defaults() -> str:
        return  {
            SETTINGS_AUTHOR_NAME:               "",
            SETTINGS_NADEO_INI_TRACKMANIA2020:  "",
            SETTINGS_NADEO_INI_MANIAPLANET:     "",
            SETTINGS_BLENDER_GRID_SIZE:         "",
            SETTINGS_BLENDER_GRID_DIVISION :    "",
            SETTINGS_ITEM_XML_TEMPLATES:        [],
            SETTINGS_NEW_BLEND_PREFERRED_GAME:  "",
            SETTINGS_MATERIALLIB:                "",
            SETTINGS_PAK_EXTRACT:                "",
            SETTINGS_ITEM_PLACEMENT_TEMPLATES:  []
        }

    if not file_exist:
        debug("default settings file does not exist, use defaults")
        return get_defaults()

    else:
        with open(PATH_DEFAULT_SETTINGS_JSON, "r") as settingsfile:
            data = settingsfile.read()
            if data == "":
                return get_defaults()
            else:        
                try:
                    data = dict(json.loads(data))
                except: #  json.JSONDecodeError ??
                    data = get_defaults()
            return data




def loadDefaultSettingsJSON() -> None:
    debug("load default settings.json")
    tm_props = get_global_props()
    # create settings.json if not exist
    data = getDefaultSettingsJSON()
    fromjson_author_name        = data.get(SETTINGS_AUTHOR_NAME)
    fromjson_nadeoini_tm        = data.get(SETTINGS_NADEO_INI_TRACKMANIA2020)
    fromjson_nadeoini_mp        = data.get(SETTINGS_NADEO_INI_MANIAPLANET)
    fromjson_grid_size          = data.get(SETTINGS_BLENDER_GRID_SIZE)
    fromjson_grid_division      = data.get(SETTINGS_BLENDER_GRID_DIVISION)
    fromjson_itemxml_templates  = data.get(SETTINGS_ITEM_XML_TEMPLATES, [])
    fromjson_itemplacement_templates  = data.get(SETTINGS_ITEM_PLACEMENT_TEMPLATES, [])
    fromjson_new_blend_pref_game= data.get(SETTINGS_NEW_BLEND_PREFERRED_GAME)
    fromjson_material_lib_path  = data.get(SETTINGS_MATERIALLIB)
    tm_props["ST_pakExtractPath"] = data.get(SETTINGS_PAK_EXTRACT) or tm_props.ST_pakExtractPath  # item access: no save callback

    tm_props.ST_author                  = fromjson_author_name   or tm_props.ST_author
    tm_props.LI_blenderGridSize         = fromjson_grid_size     or tm_props.LI_blenderGridSize 
    tm_props.LI_blenderGridSizeDivision = fromjson_grid_division or tm_props.LI_blenderGridSizeDivision 

    is_new_blendfile = bpy.data.filepath == ""
    if is_new_blendfile:
        debug(f"new blendfile, load pref game: {fromjson_new_blend_pref_game}")
        if fromjson_new_blend_pref_game:
            tm_props.LI_gameType = fromjson_new_blend_pref_game
    else:
        debug(f"not a new blend file, keep selected game ({tm_props.LI_gameType})")

    debug("default settings loaded, data:")
    debug(data, pp=True, raw=True)


    # tm2020
    if is_file_existing(fromjson_nadeoini_tm):
        tm_props.ST_nadeoIniFile_TM = fromjson_nadeoini_tm
    elif is_file_existing(tm_props.ST_nadeoIniFile_TM) is False:
        autoFindNadeoIni()
    else:
        debug("tm2020 nadeo ini not found from json & blendfile")

    # maniaplanet
    if is_file_existing(fromjson_nadeoini_mp):
        tm_props.ST_nadeoIniFile_MP = fromjson_nadeoini_mp
    elif is_file_existing(tm_props.ST_nadeoIniFile_MP) is False:
        autoFindNadeoIni()
    else:
        debug("maniaplanet nadeo ini not found from json & blendfile")

    
    bpy.context.scene.tm_props_itemxml_templates.clear() # CollectionProperty

    for template_dict in fromjson_itemxml_templates:
        add_itemxml_template(template_dict)
    # placement templates: local ones are kept apart from the blend file's embedded ones
    reload_local_placement_templates()

    if is_file_existing(fromjson_material_lib_path):
        tm_props.ST_materialLibPath = fromjson_material_lib_path
    elif is_file_existing(tm_props.ST_materialLibPath) is False:
        tm_props.ST_materialLibPath = DEFAULT_MATERIAL_LIB_FILEPATH_TM2020
    else:
        debug("material lib not found from json & blendfile")



def _json_default(o):
    try:
        return list(o)  # mathutils Vector/Color/Matrix, sets, ...
    except TypeError:
        return str(o)


def reload_local_placement_templates() -> None:
    """(re)load the local placement templates (utils/TemplateLibrary: %APPDATA%/Blendermania/templates/placement)
    into the runtime-only window manager collection. Moves the old settings.json templates there once."""
    from ..utils import TemplateLibrary as TL
    try:
        moved = TL.migrate_settings_json_placement(getDefaultSettingsJSON().get(SETTINGS_ITEM_PLACEMENT_TEMPLATES, []))
        if moved:
            debug(f"moved {moved} placement template(s) from settings.json to {TL.local_dir(TL.KIND_PLACEMENT)}")
    except OSError as e:
        debug(f"moving placement templates failed: {e}")
    local = bpy.context.window_manager.tm_local_placement_templates
    local.clear()
    for entry in TL.local_entries(TL.KIND_PLACEMENT):
        try:
            data = TL.read(entry)
        except (OSError, ValueError) as e:
            debug(f"placement template {entry.path} unreadable: {e}")
            continue
        t = local.add()
        t.name = entry.name
        props_from_dict(t.config, data or {})


def save_local_placement_template(name: str, config) -> None:
    """store/overwrite local template `name` (config: PlacementProperties)"""
    from ..utils import TemplateLibrary as TL
    TL.save_local(TL.KIND_PLACEMENT, name, props_to_dict(config))
    reload_local_placement_templates()


def remove_local_placement_template(name: str) -> None:
    from ..utils import TemplateLibrary as TL
    TL.delete_local(TL.KIND_PLACEMENT, name)
    reload_local_placement_templates()


def saveDefaultSettingsJSON() -> None:
    debug("save default settings.json")
    tm_props = get_global_props()
    old_data = getDefaultSettingsJSON()
    new_data = {
            SETTINGS_AUTHOR_NAME                : tm_props.ST_author or old_data[SETTINGS_AUTHOR_NAME],
            SETTINGS_NADEO_INI_MANIAPLANET      : tm_props.ST_nadeoIniFile_MP or old_data[SETTINGS_NADEO_INI_MANIAPLANET],
            SETTINGS_NADEO_INI_TRACKMANIA2020   : tm_props.ST_nadeoIniFile_TM or old_data[SETTINGS_NADEO_INI_TRACKMANIA2020],
            SETTINGS_BLENDER_GRID_SIZE          : tm_props.LI_blenderGridSize or old_data[SETTINGS_BLENDER_GRID_SIZE],
            SETTINGS_BLENDER_GRID_DIVISION      : tm_props.LI_blenderGridSizeDivision or old_data[SETTINGS_BLENDER_GRID_DIVISION],
            SETTINGS_ITEM_XML_TEMPLATES         : [temp.to_dict() for temp in bpy.context.scene.tm_props_itemxml_templates],
            SETTINGS_ITEM_PLACEMENT_TEMPLATES   : old_data.get(SETTINGS_ITEM_PLACEMENT_TEMPLATES, []),  # blend templates are not merged into local ones

            SETTINGS_MATERIALLIB                : tm_props.ST_materialLibPath or old_data[SETTINGS_MATERIALLIB],
            SETTINGS_PAK_EXTRACT                : tm_props.ST_pakExtractPath or old_data.get(SETTINGS_PAK_EXTRACT, ""),
            SETTINGS_NEW_BLEND_PREFERRED_GAME   : get_game()
        }

    new_text = json.dumps(new_data, indent=4, sort_keys=True, default=_json_default)

    # compare serialized text (normalizes tuples/lists, key order, missing keys)
    old_text = None
    if is_file_existing(PATH_DEFAULT_SETTINGS_JSON):
        with open(PATH_DEFAULT_SETTINGS_JSON, "r") as settingsfile:
            old_text = settingsfile.read()
    if new_text == old_text:
        debug("settings.json unchanged, skip write")
        return

    debug("new settings.json data:")
    debug(new_data, pp=True, raw=True)
    with open(PATH_DEFAULT_SETTINGS_JSON, "w+") as settingsfile:
        settingsfile.write(new_text)






def updateAddon(beta: bool = False) -> None:
    """update the addon if a new version exist and restart blender to use new version (beta: the opt-in beta)"""
    AddonUpdate.do_update(beta)




UVPACKER_ADDON_NAME = "UV-Packer"

def installUvPackerAddon() -> None:
    try:
        addon_is_installed = False
        for mod in addon_utils.modules():
            if(mod.bl_info.get('name') == UVPACKER_ADDON_NAME):
                addon_is_installed = True
        
        debug(f"UVPacker addon installed: {addon_is_installed}")
        if not addon_is_installed:
            debug(f"install now")
            bpy.ops.preferences.addon_install(filepath=get_addon_assets_addons_path() + 'UV-Packer-Blender-Addon_1.01.01.zip', overwrite=True)
            debug(f"installed")

        debug(f"enable addon")
        bpy.ops.preferences.addon_enable(module=UVPACKER_ADDON_NAME)
        debug(f"addon enabled")
    except:
        pass # first try always fails




def open_folder(folder_abs: str) -> None:
    cmd = f"""explorer "{folder_abs}" """
    cmd = cmd.replace("/", "\\")
    cmd = cmd.replace("\\\\", "\\")
    subprocess.Popen(cmd, stdout=subprocess.PIPE)


def open_url(url: str) -> None:
    webbrowser.open(url)

def open_convert_report() -> None:
    open_url(fix_slash(PATH_CONVERT_REPORT))

# def open_convert_report() -> None:
#     subprocess.Popen(['start', fix_slash(PATH_CONVERT_REPORT)], shell=True)







