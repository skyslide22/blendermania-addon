from datetime import datetime
from enum import Enum
from pathlib import Path
from shutil import copyfile
import shutil
import glob
import subprocess
import tempfile
import threading
from typing import List
import urllib.request
import urllib.error
import bpy
import os
import re
import math
import configparser
import pprint
import ctypes.wintypes
from zipfile import ZipFile
from threading import Thread
from inspect import currentframe, getframeinfo
import bpy.utils.previews
from time import sleep
import time
import json
import os


from .Constants import *
from .ObjectLookups import collections_of, object_lookups, parent_names
from .. import ADDON_ROOT_PATH


def fix_slash(filepath: str) -> str:
    """convert \\\+ to /"""
    filepath = re.sub(r"\\+", "/", filepath)
    filepath = re.sub(r"\/+", "/", filepath)
    return filepath

def is_file_existing(filepath: str) -> bool:
    try:
        return os.path.isfile(filepath)
    except:
        return False

def is_folder_existing(folderpath: str) -> bool:
    return os.path.isdir(folderpath)

def rename_folder(old: str, new: str) -> None:
    os.rename(old, new)

def get_blender_addons_path() -> str:
    return fix_slash(str(bpy.utils.user_resource('SCRIPTS') + "/addons/"))

def get_addon_path() -> str:
    return fix_slash(ADDON_ROOT_PATH + "/")

def get_addon_assets_path() -> str:
    return get_addon_path() + "assets/"

def get_addon_assets_addons_path() -> str:
    return get_addon_assets_path() + "/addons/"

def get_addon_assets_blendfiles_path() -> str:
    return get_addon_assets_path() + "/blends/"

def get_blendermania_dotnet_path() -> str:
    from .Constants import BLENDER_INSTANCE_IS_DEV
    #if BLENDER_INSTANCE_IS_DEV:
    #    return fr"D:\Art\Blender\blendermania-dotnet\blendermania-dotnet\bin\Release\net7.0\win-x64\publish\blendermania-dotnet.exe"
    #else:


    # 1. explicit override for testing
    override = os.environ.get("BLENDERMANIA_DOTNET_OVERRIDE_PATH")
    if override and Path(override).is_file():
        return Path(override)
    
    addon_path = get_addon_assets_path()
    dotnet_dir = addon_path + "/dotnet"
    # 2. choose build order; set BLENDERMANIA_DOTNET_DEBUG=1 to prefer debug
    order = ["debug", "release"] if os.environ.get("BLENDERMANIA_DOTNET_DEBUG") else ["release", "debug"]
    for config in order:
        candidate = fix_slash(dotnet_dir + "/" + config + "/blendermania-dotnet.exe")
        if os.path.isfile(candidate):
            return candidate

    
   

    #TODO: tmp
    # return "F:\\Development\\Projects\\Visual Studio\\Blendermania\\blendermania-dotnet\\publish\\blendermania-dotnet.exe"
    # return get_addon_path() + f"assets/{BLENDERMANIA_DOTNET}.exe"

def is_blendermania_dotnet_installed() -> bool:
    return is_file_existing(get_blendermania_dotnet_path())

def get_default_material_lib_path() -> str:
    return get_addon_assets_path() + "materials/MaterialLib.txt"

def get_game() -> str:
    return get_global_props().LI_gameType

def get_documents_path() -> str:
    # shell API: follows a relocated Documents folder (e.g. F:/WindowsFiles/Documents) and handles non-ascii paths
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:  # 5 = CSIDL_PERSONAL
            return fix_slash(buf.value)
    except Exception:
        pass

    process = subprocess.Popen([
        """Powershell.exe""",
        """[environment]::getfolderpath("mydocuments")"""
    ], stdout=subprocess.PIPE)
    result  = process.communicate() # (b"C:\Users\User\Documents\r\n", None)
    path = result[0].decode("utf-8", errors="replace").replace("\r\n",  "")
    debug(path)
    return fix_slash(path)
    
    # documentsPath = os.path.expanduser("~/Documents/")


# windows filepaths can not be longer than 260chars, 
# allow 32.000+ by adding this to path, like //?/C:/Users/<500 random chars>/myfile.txt
def long_path(path: str) -> str:
    path = re.sub(r"/+|\\+", r"\\", path)
    path = EXCEED_260_PATH_LIMIT + path
    return path

















# -----
# -----
# -----
# -----
# -----






nadeo_ini_settings = {}
"""Nadeo.ini parsed data
example of the tree:
    {    
        'WindowTitle':'ManiaPlanet'
        'Distro':     'KOTOF'
        'UserDir':    '{exe}/Docs' # relative, or C:/Users/User/Documents/Maniaplanet
        'CommonDir':  '{exe}/Data' # relative, or C:/ProgramData/Maniaplanet/
    }
"""


nadeoimporter_materiallib_materials = {}
"""NadeoImporterMaterialLib.txt parsed data
example of a maniaplanet tree:
{
    "Canyon": {
        'Alpha2': {
            'Envi': 'Canyon',    # enum in Stadium, Canyon, Valley, Common, Lagoon, SMStorm
            'MatName': 'Alpha2',
            'Model': 'TDSN',     # enum in TDSN, TDOSN, TDOBSN, TDSNI, TDSNI_NIGHT, TIAdd
            'NadeoTexD': 'Alpha2_D.dds',
            'NadeoTexI': '',
            'NadeoTexN': 'Alpha2_N.dds',
            'NadeoTexS': 'Alpha2_S.dds',
            'PhysicsId': 'MetalTrans'
        },
        'AnimSignArrow': {
            'Envi': 'Canyon',
            'MatName': 'AnimSignArrow',
            'Model': 'TDSN',
            'NadeoTexD': '',
            'NadeoTexI': 'AnimSignArrow_I.dds',
            'NadeoTexN': '',
            'NadeoTexS': '',
            'PhysicsId': 'NotCollidable'},
        .
    }.
    "Stadium": {...} 
}"""



    

def get_nadeo_ini_path() -> str:
    if is_game_maniaplanet():
        return fix_slash(get_global_props().ST_nadeoIniFile_MP)

    if is_game_trackmania2020():
        return fix_slash(get_global_props().ST_nadeoIniFile_TM)
    
    else: return ""


def get_current_game_exe_path() -> str:
    """get absolute path of C:/...ProgrammFiles/ManiaPlanet/ or Ubisoft/games/Trackmania etc..."""
    path = get_nadeo_ini_path()
    path = path.split("/")
    path.pop()
    path = "/".join(path)
    return path #just remove /Nadeo.ini ...


def reset_nadeoini_settings()->None:
    global nadeo_ini_settings
    nadeo_ini_settings = {}


def get_nadeo_init_data(setting: str) -> str:
    """return data from parsed nadeo.ini, if keyerror, try to parse again"""
    possible_settings = ["WindowTitle", "Distro", "UserDir", "CommonDir"]
    
    if setting not in possible_settings:
        raise KeyError(f"Something is wrong with your Nadeo.ini File! {setting=} not found!")
    
    data = ""
    try: 
        data = nadeo_ini_settings[setting]
    
    except KeyError:
        debug(f"failed to find {setting} in nadeo ini, try parse now")
        debug(f"nadeo ini exist: {is_file_existing(get_nadeo_ini_path())}")
        debug(f"in location:     {get_nadeo_ini_path()}")
        parse_nadeo_ini_file()
        try:
            data = nadeo_ini_settings[setting]
        except KeyError:
            debug(f"could not find {setting} in nadeo ini")
            raise KeyError

    finally: return data
    

def parse_nadeo_ini_file() -> str:
    """parse nadeo.ini file and set data to global nadeo_ini_settings"""
    possible_settings = ["WindowTitle", "Distro", "UserDir", "CommonDir"]
    category          = "ManiaPlanet" if is_game_maniaplanet() else "Trackmania"
    
    ini_filepath = get_nadeo_ini_path()
    ini_data = configparser.ConfigParser()
    ini_data.read(ini_filepath)
    
    debug("start parsing nadeo.ini file")

    for setting in possible_settings:
        if setting not in nadeo_ini_settings.keys():
            nadeo_ini_settings[setting] = ini_data.get(category, setting) #ex: ManiaPlanet, UserDir
    
    for ini_key, ini_value in nadeo_ini_settings.items():
        
        # maniaplanet.exe path
        if ini_value.startswith("{exe}"):
            nadeo_ini_settings[ini_key] = fix_slash( ini_value.replace("{exe}", get_nadeo_ini_path().replace("Nadeo.ini", "")) + "/" )
            continue
        
        # cache and core game data
        if ini_value.startswith("{commondata}"):
            nadeo_ini_settings[ini_key] = fix_slash( ini_value.replace("{commondata}", PATH_PROGRAM_DATA) )

        # /Documents/Trackmania is used by TMUF, 
        # if TMUF is installed, /Trackmania2020 is created and used by tm2020.exe
        documentspath_is_custom = False
        if   "{userdocs}" in ini_value.lower():     documentspath_is_custom = True #maniaplanet
        elif "{userdir}"  in ini_value.lower():     documentspath_is_custom = True  #tm2020

        if documentspath_is_custom:
            debug("UserDir has a variable, fix:")
            search    = r"\{userdocs\}|\{userdir\}"
            replace   = get_documents_path()
            from_value= ini_value.lower()
            new_docpath     = re.sub(search, replace, from_value, re.IGNORECASE)
            path_tmuf       = re.sub("trackmania", "TrackMania2020", new_docpath, flags=re.IGNORECASE)

            new_docpath = fix_slash(new_docpath)
            path_tmuf   = fix_slash(path_tmuf)
        
            debug(f"normal: {new_docpath}")
            debug(f"tmuf:   {path_tmuf}")

            if is_folder_existing(path_tmuf):
                nadeo_ini_settings[ini_key] = path_tmuf
            
            elif is_folder_existing(new_docpath):
                nadeo_ini_settings[ini_key] = new_docpath

            else: 
                show_report_popup(
                    "Document path not found", 
                    [
                            "Could not find your documents path",
                            "Is your document folder in somehting like Outlook?",
                             f"If so, please put it back in {PATH_HOME}"
                            "Path which does not exist:",
                            new_docpath
                    ])
                raise FileNotFoundError

    debug("nadeo.ini parsed, data:")
    debug(f"{nadeo_ini_settings=}")



def create_folder_if_necessary(path) -> None:
    """create given folder if it does not exist."""
    if not os.path.exists(path):
        os.makedirs(path)


def in_new_thread(func):
    """decorator, runs func in a new daemon thread (a non-daemon thread would block Blender from quitting)"""
    def wrapper(*args, **kwargs):
        thread = threading.Thread(target=func, args=args, kwargs=kwargs, daemon=True)
        thread.start()
    return wrapper

def reload_current_blend_file() -> None:
    subprocess.Popen([
        bpy.app.binary_path,
        "--open-last"
    ])
    bpy.ops.wm.quit_blender()


def restart_blender() -> None:
    """start a new Blender with the open file (as saved on disk; empty if never saved) and quit this one without
    asking: unsaved changes are lost, the caller asks first (view3d.tm_addonrestart)"""
    args = [bpy.app.binary_path]
    if bpy.data.filepath:
        args.append(bpy.data.filepath)
    subprocess.Popen(args)
    bpy.ops.wm.quit_blender()


def restart_after_addon_update() -> None:
    """addon installed: restart now when nothing is unsaved, else ask (save / don't save / later)"""
    if not bpy.data.is_dirty:
        restart_blender()
        return
    wm = bpy.context.window_manager
    window = wm.windows[0] if wm and wm.windows else None
    if window is None:
        return
    with bpy.context.temp_override(window=window, screen=window.screen):
        bpy.ops.view3d.tm_addonrestart("INVOKE_DEFAULT")



_RELEASE_TAG_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([a-z]+)\.?(\d*))?$", re.IGNORECASE)


def parse_release_version(tag: str) -> tuple | None:
    """"v4.6.0-beta.2" -> (4, 6, 0, 0, 2), "v4.6.0" -> (4, 6, 0, 1, 0): sorts a full release after its pre-releases.
    None for tags that are not addon versions."""
    match = _RELEASE_TAG_RE.match(tag.strip())
    if not match:
        return None
    major, minor, patch, pre, pre_num = match.groups()
    if pre:
        return (int(major), int(minor), int(patch), 0, int(pre_num or 0))
    return (int(major), int(minor), int(patch), 1, 0)


def version_label(version: tuple) -> str:
    """bl_info version -> release tag without "v": (4, 6, 0, "beta.1") -> "4.6.0-beta.1", (4, 6, 0) -> "4.6.0".
    A 4th element marks a pre-release build (Blender shows it as 4.6.0.beta.1)."""
    text = ".".join(str(v) for v in version[:3])
    if len(version) > 3 and version[3]:
        text += f"-{version[3]}"
    return text


class AddonRelease:
    """one GitHub release of the addon"""
    def __init__(self, version: tuple, tag: str, download_url: str, blender_version: tuple, prerelease: bool):
        self.version         = version
        self.tag             = tag
        self.download_url    = download_url
        self.blender_version = blender_version
        self.prerelease      = prerelease

    @property
    def label(self) -> str:
        return self.tag.lstrip("vV")

    @property
    def blender_too_old(self) -> bool:
        return self.blender_version > bpy.app.version


class AddonUpdate:
    """Update channels: a beta build (bl_info version with a 4th "beta.N" element) is offered the newest release,
    beta or full; a full build is offered the newest full release and, as opt-in, the newest beta if that is newer
    still. Any release can be installed from the version list (up- or downgrade). Older addon versions read
    releases/latest and never see a pre-release."""
    from .. import bl_info
    addon_version_label:str = version_label(bl_info["version"])
    addon_version:tuple     = parse_release_version(addon_version_label) or (*bl_info["version"][:3], 1, 0)
    is_beta_build:bool      = addon_version[3] == 0

    update:AddonRelease = None   # main update (the "Update!" badge)
    beta:AddonRelease   = None   # opt-in beta for full builds
    releases:list       = []     # every release, newest first (version list: install any, also downgrade)
    releases_checked:bool = False

    # kept for existing callers
    new_addon_available:bool     = False
    current_blender_too_old:bool = False
    new_addon_version:str        = ""

    @staticmethod
    def parse_releases(releases: list) -> list:
        """GitHub releases json -> AddonRelease list (drafts, foreign tags and releases without zip skipped)"""
        result = []
        for release in releases or []:
            if not isinstance(release, dict) or release.get("draft"):
                continue
            tag     = release.get("tag_name") or ""
            version = parse_release_version(tag)
            zips    = [a for a in release.get("assets") or [] if str(a.get("name", "")).lower().endswith(".zip")]
            if version is None or not zips:
                continue
            url   = zips[0]["browser_download_url"]
            match = re.search(r"(?P<major>\d+)\.(?P<minor>\d+)\.zip$", url, flags=re.IGNORECASE)
            blender_version = (int(match.group("major")), int(match.group("minor")), 0) if match else (0, 0, 0)
            # the tag decides beta/full; GitHub's pre-release flag also marks a release as beta
            if release.get("prerelease") and version[3] == 1:
                version = (*version[:3], 0, 0)
            result.append(AddonRelease(version, tag, url, blender_version, version[3] == 0))
        return result

    @classmethod
    def choose(cls, releases: list) -> None:
        cls.releases         = sorted(releases, key=lambda r: r.version, reverse=True)
        cls.releases_checked = True
        newer = [r for r in releases if r.version > cls.addon_version]
        full  = max((r for r in newer if not r.prerelease), key=lambda r: r.version, default=None)
        best  = max(newer, key=lambda r: r.version, default=None)
        if cls.is_beta_build:
            cls.update, cls.beta = best, None
        else:
            cls.update = full
            cls.beta   = best if best is not None and best.prerelease else None

        cls.new_addon_available     = cls.update is not None
        cls.current_blender_too_old = cls.update is not None and cls.update.blender_too_old
        cls.new_addon_version       = cls.update.label if cls.update else ""

    @classmethod
    def check_for_new_release(cls):
        try:
            json_string = urllib.request.urlopen(URL_RELEASES, timeout=15).read()
            releases    = cls.parse_releases(json.loads(json_string.decode("utf-8")))
        except Exception as e:
            debug(f"checking for addon releases failed: {e}")
            return
        cls.choose(releases)


    # C:\Users\User>curl -I https://api.github.com/users/skyslide22
    # HTTP/1.1 403 rate limit exceeded
    # max 60 calls per hour
    @staticmethod
    def is_dev_install() -> bool:
        """the addon folder is a git checkout (junction to the repo): never overwrite it with a release"""
        return os.path.exists(get_addon_path() + ".git")

    @classmethod
    def do_update(cls, beta: bool = False, release: AddonRelease = None) -> None:
        release = release or (cls.beta if beta else cls.update)
        if release is None:
            return
        if cls.is_dev_install():
            debug(f"addon folder is a git checkout, not installing {release.label}")
            return
        debug(f"Update addon now to {release.label}")
        tm_props = get_global_props()
        filename = "blendermania-addon.zip"
        save_to  = get_blender_addons_path() + filename
        url      = release.download_url

        def on_success(msg):
            tm_props.CB_addonUpdateDLRunning = False
            unzip_new_and_overwite_old_addon(save_to)
            tm_props.ST_addonUpdateDLmsg = "Done, restarting..."
            timer(restart_after_addon_update, 2)
            debug(f"Downloading & installing addon successful")

        def on_error(msg):
            tm_props.ST_addonUpdateDLmsg = msg or "unknown error"
            tm_props.CB_addonUpdateDLRunning = False
            debug(f"Downloading & installing addon failed, error: {msg}")

        new_addon = DownloadTMFile(
            url,
            save_to,
            "NU_addonUpdateDLProgress",
            on_success,
            on_error
        )
        debug("Start download addon now")
        new_addon.start()
        tm_props.CB_addonUpdateDLRunning = True
        tm_props.CB_addonUpdateDLshow    = True
    

    

def unzip_new_and_overwite_old_addon(filepath: str) -> None:
    with ZipFile(filepath, "r") as zipfile:
        zipfolder_root = zipfile.filelist[0].filename.split("/")[0] #blender-addon-for-trackmania2020-and-maniaplanet + -master?
        unzipped_at    = fix_slash(tempfile.gettempdir() + "/TM_ADDON_123")

        zipfile.extractall( long_path(unzipped_at) )
        src = long_path(unzipped_at + "/" + zipfolder_root)
        dst = long_path(get_addon_path())
        # dst = longPath(get_addon_path() + "test")

        debug(src, raw=True)
        debug(dst, raw=True)
        
        shutil.copytree(src, dst, dirs_exist_ok=True)
        remove_stale_python_files(src, dst)
        rm_folder(unzipped_at)


def remove_stale_python_files(src: str, dst: str) -> None:
    """after copying a release over the installed addon: delete .py files the release does not have (modules of a
    newer version after a downgrade, removed modules after an update), so they can't be imported by accident.
    Only folders the release ships are cleaned; data files (assets, downloads, settings) are never touched."""
    for root, dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        target_dir = os.path.join(dst, rel)
        if not os.path.isdir(target_dir):
            continue
        shipped = set(files)
        for name in os.listdir(target_dir):
            path = os.path.join(target_dir, name)
            if name.endswith(".py") and name not in shipped and os.path.isfile(path):
                try:
                    os.remove(path)
                    debug(f"removed stale module {os.path.join(rel, name)}")
                except OSError as e:
                    debug(f"could not remove stale module {path}: {e}")



def rm_file(file:str) -> None:
    if is_file_existing(file):
        os.remove(file)


def rm_folder(folder:str) -> None:
    if is_folder_existing(folder):
        shutil.rmtree(folder)


# last_nadeoinifilecheck_time = time.time()

def is_selected_nadeoini_file_name_ok() -> bool:
    ini_path = ""
    tm_props = get_global_props()

    if is_game_maniaplanet():       ini_path = str(tm_props.ST_nadeoIniFile_MP)
    elif is_game_trackmania2020():  ini_path = str(tm_props.ST_nadeoIniFile_TM)

    return ini_path.lower().endswith(".ini")


# * check later
# def is_selected_nadeoini_file_existing(force_check:bool = False) -> bool:
#     ini_path = ""
#     tm_props = get_global_props()

#     if   is_game_maniaplanet():
#             ini_path = str(tm_props.ST_nadeoIniFile_MP)

#     elif is_game_trackmania2020():
#             ini_path = str(tm_props.ST_nadeoIniFile_TM)

#     exist = is_file_existing(ini_path) and ini_path.lower().endswith(".ini")
#     return exist 



def draw_nadeoini_required_message(panel_instance: bpy.types.Panel) -> bool:
    """create a red error text in the given panel's layout"""
    should_warn = False
    if not is_selected_nadeoini_file_name_ok():
        should_warn = True
        row = panel_instance.layout.row()
        row.alert = True
        row.label(text=MSG_ERROR_NADEO_INI_FILE_NOT_SELECTED, icon=ICON_ERROR)

    return should_warn


def is_nadeoimporter_installed(prop="") -> bool:
    filePath = fix_slash( get_current_game_exe_path() + "/NadeoImporter.exe" )
    exists   = os.path.isfile(filePath)
    tm_props = get_global_props()
    tm_props.CB_nadeoImporterIsInstalled= exists

    if prop:
        path = tm_props[ prop ]
        if path.startswith("//"):
            tm_props[ prop ] = bpy.path.abspath( path ) # convert // to C:/...

    if exists:
        set_nadeoimporter_installed(True)
        return True
    else:
        set_nadeoimporter_installed(False)
        return False




def set_nadeoimporter_installed(value: bool) -> None:
    get_global_props().CB_nadeoImporterIsInstalled = value
    


def set_game_textures_downloading(value: bool) -> None:
    tm_props = get_global_props()
    
    if value is True:
       tm_props.CB_DL_ProgressRunning = False
       tm_props.NU_DL_Progress        = 0
    else:
        tm_props.CB_DL_ProgressRunning = True
        tm_props.NU_DL_Progress        = 0
        tm_props.ST_DL_ProgressErrors  = ""



def is_game_maniaplanet()->bool:
    return str(get_global_props().LI_gameType).lower() == "maniaplanet"


def is_game_trackmania2020()->bool:
    return str(get_global_props().LI_gameType).lower() == "trackmania2020"


def get_templates_car() -> str:
    return str(get_global_props().LI_items_cars)

def get_templates_trigger() -> str:
    return str(get_global_props().LI_items_triggers)
    
def unzip_nadeoimporter(zipfilepath)->None:
    """unzips the downloaded <exe>/NadeoImporter.zip file in <exe> dir"""
    with ZipFile(zipfilepath, 'r') as zipFile:
        zipFile.extractall(path=long_path(get_current_game_exe_path()))
    debug(f"nadeoimporter installed")
    update_installed_nadeoimporter_version_ui()


def get_installed_nadeoimporter_version() -> str:
    version  = "None"
    if is_selected_nadeoini_file_name_ok():
        imp_path =get_nadeo_importer_path()
        if is_file_existing(imp_path):
            process  = subprocess.Popen([
                f"""powershell.exe""",
                f"""(Get-Item "{imp_path}").VersionInfo.FileVersion"""
            ], stdout=subprocess.PIPE)
            result  = process.communicate()
            version = result[0].decode("ascii")
            version = version.replace("\r\n",  "")
            version = datetime.strptime(version, "%Y.%m.%d.%H%M").strftime("%Y_%m_%d")
    return version
    

def update_installed_nadeoimporter_version_ui():
    tm_props = get_global_props()
    version  = get_installed_nadeoimporter_version()

    if is_game_trackmania2020():
        tm_props.ST_nadeoImporter_TM_current = version
    else:
        tm_props.ST_nadeoImporter_MP_current = version
    
    is_nadeoimporter_installed()



def install_nadeoimporter_addon_assets()->None:
    debug(f"nadeoimporter is installed: {is_nadeoimporter_installed()}")
    tm_props  = get_global_props()
    base_path = get_addon_assets_path() + "/nadeoimporters/"

    if is_game_maniaplanet():
        filename = tm_props.LI_nadeoImporters_MP
        full_path= base_path + "/Maniaplanet/" + filename
    else:
        filename = tm_props.LI_nadeoImporters_TM
        full_path= base_path + "/Trackmania2020/" + filename
    
    debug(f"install nadeoimporter: {get_path_filename(full_path)}")
    unzip_nadeoimporter(zipfilepath=fix_slash(full_path))

    install_nadeoimporter_matlib_file()
    
def install_nadeoimporter_matlib_file()->None:
    if is_game_trackmania2020():
        copyfile(
            fix_slash(get_addon_assets_path() + "/nadeoimporters/Trackmania2020/NadeoImporterMaterialLib.txt"),
            fix_slash(get_current_game_exe_path() + "/NadeoImporterMaterialLib.txt"),
        )

def unzip_game_textures(filepath, extractTo)->None:
    """unzip downloaded game textures zip file in /items/_BA..."""
    with ZipFile(filepath, 'r') as zipFile:
        zipFile.extractall(path=long_path(extractTo))
    reload_all_material_textures()



def unzip_file_into(filepath: str, extractTo: str) -> None:
    with ZipFile(filepath, 'r') as zipFile:
        zipFile.extractall(path=long_path(extractTo))



def reload_all_material_textures() -> None:
    """reload all textures which ends with .dds"""
    for tex in bpy.data.images:
        if tex.name.lower().endswith(".dds"):
            tex.reload()


def install_game_textures()->None:
    """download and install game textures from MX to /Items/..."""
    tm_props    = get_global_props()
    enviPrefix  = "TM_" if is_game_trackmania2020() else "MP_"
    enviRaw     = tm_props.LI_DL_TextureEnvi
    envi        = str(enviPrefix + enviRaw).lower()
    url         = ""

    if      envi == "tm_stadium":   url = WEBSPACE_TEXTURES_TM_STADIUM
    elif    envi == "mp_canyon":    url = WEBSPACE_TEXTURES_MP_CANYON
    elif    envi == "mp_lagoon":    url = WEBSPACE_TEXTURES_MP_LAGOON
    elif    envi == "mp_shootmania":url = WEBSPACE_TEXTURES_MP_STORM
    elif    envi == "mp_stadium":   url = WEBSPACE_TEXTURES_MP_STADIUM
    elif    envi == "mp_valley":    url = WEBSPACE_TEXTURES_MP_VALLEY
    
    tm_props.CB_DL_ProgressShow = True

    extractTo   = fix_slash( get_game_doc_path_items_assets_textures() + enviRaw) #ex C:/users/documents/maniaplanet/items/_BlenderAssets/Stadium
    filePath    = f"""{extractTo}/{enviRaw}.zip"""
    progressbar = "NU_DL_Progress"

    def on_success():
        tm_props.CB_DL_ProgressRunning = False
        unzip_game_textures(filePath,extractTo)
        def run(): 
            tm_props.CB_DL_ProgressShow = False
        timer(run, 5)
        debug(f"downloading & installing textures of {enviRaw} successful")

    def on_error(msg):
        tm_props.ST_DL_ProgressErrors = msg or "unknown error"
        tm_props.CB_DL_ProgressRunning = False
        debug(f"downloading & installing textures of {enviRaw} failed, error: {msg}")

        # def run(): ...
        # bpy.app.timers.register(run, first_interval=120)


    create_folder_if_necessary( extractTo )
    set_game_textures_downloading(True)



    debug(f"try to download & install textures for {enviRaw}")

    download = DownloadTMFile(url, filePath, progressbar, on_success, on_error)
    download.start()
    tm_props.CB_DL_ProgressRunning = True






def install_game_assets_library()->None:
    """download and install game assets library"""
    tm_props = get_global_props()
    url      = WEBSPACE_ASSETS_TM_STADIUM if is_game_trackmania2020() else WEBSPACE_ASSETS_MP
    
    tm_props.CB_DL_ProgressShow = True

    from .AssetLibraries import addon_assets_library_root, fix_moved_library_images, migrate_addon_assets_library
    migrate_addon_assets_library(blocking=True)     # old install directly in _BlenderAssets -> own folder
    extractTo   = fix_slash(str(addon_assets_library_root()))
    filePath    = f"""{extractTo}/assets.zip"""
    progressbar = "NU_DL_Progress"

    def on_success():
        tm_props.CB_DL_ProgressRunning = False
        unzip_file_into(filePath,extractTo)
        try:
            os.remove(filePath)
        except OSError:
            pass
        # the blend expects the textures next to it (//Textures), they are one level up in _BlenderAssets/Textures
        for blend in Path(extractTo).glob("*_assets.blend"):
            fix_moved_library_images(blend)
        def run(): 
            tm_props.CB_DL_ProgressShow = False
        timer(run, 5)
        add_assets_library_to_preferences()
        debug(f"downloading & installing assets library of {get_global_props().LI_gameType} successful")

    def on_error(msg):
        tm_props.ST_DL_ProgressErrors = msg or "unknown error"
        tm_props.CB_DL_ProgressRunning = False
        debug(f"downloading & installing assets library of {get_global_props().LI_gameType} failed, error: {msg}")


    create_folder_if_necessary( extractTo )
    set_game_textures_downloading(True)



    debug(f"try to download & install assets library of {get_global_props().LI_gameType}")

    download = DownloadTMFile(url, filePath, progressbar, on_success, on_error)
    download.start()
    tm_props.CB_DL_ProgressRunning = True


def install_blendermania_dotnet()->None:
    """download and install blendermania-dotnet"""
    tm_props = get_global_props()
    url      = WEBSPACE_DOTNET_EXECUTABLE
    
    tm_props.CB_DL_ProgressShow = True

    extract_to   = get_addon_assets_path()
    file_path    = f"""{extract_to}/{BLENDERMANIA_DOTNET}.zip"""
    progressbar = "NU_DL_Progress"

    def on_success():
        delete_files_by_wildcard(f"{extract_to}/Blendermania_Dotnet*.exe")

        tm_props.CB_DL_ProgressRunning = False
        unzip_file_into(file_path, extract_to)
        def run(): 
            tm_props.CB_DL_ProgressShow = False
        timer(run, 5)
        debug(f"downloading & installing blendermania-dotnet {get_global_props().LI_gameType} successful")
        os.remove(file_path)

    def on_error(msg):
        tm_props.ST_DL_ProgressErrors = msg or "unknown error"
        tm_props.CB_DL_ProgressRunning = False
        debug(f"downloading & installing blendermania-dotnet {get_global_props().LI_gameType} failed, error: {msg}")

    create_folder_if_necessary(extract_to)
    debug(f"try to download & install blendermania-dotnet")

    print(url)
    download = DownloadTMFile(url, file_path, progressbar, on_success, on_error)
    download.start()
    tm_props.NU_DL_Progress        = 0
    tm_props.ST_DL_ProgressErrors  = ""
    tm_props.CB_DL_ProgressRunning = True



def add_assets_library_to_preferences() -> None:
    """register the addon asset library folder (_BlenderAssets/AddonAssetsLibrary) as '<GameType>'"""
    from .AssetLibraries import addon_assets_library_root, register_library
    register_library(addon_assets_library_root(), name=get_global_props().LI_gameType, import_method="APPEND_REUSE")

    # bpy.context.screen is None when accessing from another thread
    def run_from_blender() -> None:
        for screen in bpy.data.screens:
            for area in screen.areas:
                if area.type == "FILE_BROWSER":
                    for space in area.spaces:
                        if space.type == "FILE_BROWSER":
                            try:
                                space.params.asset_library_ref = get_global_props().LI_gameType
                            except AttributeError:
                                pass
    timer(run_from_blender, 1)



class DownloadTMFile(Thread):
    """download file from URL, save file at SAVEFILEPATH, 
    update getTmProps().<prop>, callbacks: success, error & finish"""
    
    def __init__(self, url, saveFilePath, progressbar_prop=None, success_cb=None, error_cb=None, finish_cb=None):
        super(DownloadTMFile, self).__init__() #need to call init from Thread, otherwise error
        self.CHUNK              = 1024*512 # 512kb
        self.saveFilePath       = saveFilePath
        self.success_cb         = success_cb
        self.error_cb           = error_cb
        self.finish_cb          = finish_cb
        self.progressbar_prop   = progressbar_prop
        self.error_msg          = ""

        try:
            self.response = urllib.request.urlopen(url)

        except (urllib.error.HTTPError, urllib.error.URLError) as e:
            self.response = {"code": 503} # service unavailable
            self.error_msg = f"{e.code} {e.msg}" if type(e) == "urllib.error.URLError" else str(e)

        
        

    def run(self):

        success = False

        if not isinstance(self.response, dict) and self.response.code == 200:
            with open(self.saveFilePath, "wb+") as f:
                fileSize   = int(self.response.length)
                downloaded = 0

                while True:
                    downloaded = os.stat(self.saveFilePath).st_size #get filesize on disk
                    dataParts  = self.response.read(self.CHUNK) #get part of downloaded data, empty after each read() call

                    

                    def updateProgressbar():
                        try: #x[ y ]=z does not trigger panel text refresh, so do x.y = z
                            percentage = downloaded/fileSize * 100
                            exec_str = f"get_global_props().{self.progressbar_prop} = percentage" 
                            exec_str = exec_str 
                            exec(exec_str)
                        except Exception as e:
                            debug(f"update progressbar failed: {e=}")


                    updateProgressbar()
                        

                    if not dataParts: #if downloaded data is 0, download is complete
                        break 

                    f.write(dataParts) #write part to disk

                success = True


        callback_list = [
            [self.success_cb,   "success",          success is True ],
            [self.error_cb,     self.error_msg,     success is False],
            [self.finish_cb,    None,               True],
        ]

        for element in callback_list:
            cb   = element[0]
            msg  = element[1]
            run  = element[2]

            if run and callable(cb):
                try:
                    cb(msg)
                except TypeError:
                    cb()



def timer(func, timeout) -> None:
    bpy.app.timers.register(func, first_interval=timeout)



def save_blend_file() -> bool:
    """overwrite/save opened blend file, returns bool if saving was successfull"""
    if bpy.data.is_saved:
        bpy.ops.wm.save_as_mainfile()
        
    return bpy.data.is_saved

def save_blend_file_as(filepath: str) -> bool:
    """overwrite/save opened blend file, returns bool if saving was successfull"""
    tm_props = get_global_props()
    compress = tm_props.CB_compress_blendfile
    if bpy.data.is_saved:
        bpy.ops.wm.save_as_mainfile(filepath=filepath, compress=compress)
        
    return bpy.data.is_saved


GAME_FOLDER_UNKNOWN_MSG = "Trackmania user folder unknown: select the game (Nadeo.ini) in the Blendermania settings"


class GameFolderUnknown(RuntimeError):
    """the game's user folder (Nadeo.ini UserDir) is not known: every Items/Work/Skins/Maps path would end up
    at the drive root (e.g. C:/Items), so nothing may be built on it"""
    def __init__(self, msg: str = GAME_FOLDER_UNKNOWN_MSG):
        super().__init__(msg)


def get_game_doc_path_or_empty() -> str:
    """game user folder, "" when unknown: only for showing or comparing paths, never to build a path to write to"""
    root = get_nadeo_init_data(setting="UserDir") or ""
    return root if os.path.isabs(root) else ""


def is_game_doc_path_known() -> bool:
    return bool(get_game_doc_path_or_empty())


def get_game_doc_path() -> str:
    """game user folder; raises GameFolderUnknown instead of returning "" (which would turn paths into C:/Items/...)"""
    root = get_game_doc_path_or_empty()
    if not root:
        raise GameFolderUnknown()
    return root



def get_game_doc_path_items() -> str:
    return fix_slash(get_game_doc_path() + "/Items/")



def get_game_doc_path_work_items() -> str:
    return fix_slash(get_game_doc_path() + "/Work/Items/")



def get_game_doc_path_skins_envi() -> str:
    tm_props = get_global_props()
    envi     = tm_props.LI_DL_TextureEnvi
    if is_game_trackmania2020():
        envi = ENVI_NAME_STADIUM
    return fix_slash(get_game_doc_path() + "/Skins/" + envi)

def get_game_doc_path_maps() -> str:
    return fix_slash(get_game_doc_path() + "/Maps/")


def get_game_doc_path_items_assets() -> str:
    """Items/_Blendermania/Assets/ (utils/Folders.py; libraries in the old Items/_BlenderAssets are still used)"""
    from .Folders import ASSETS, ROOT
    return fix_slash(get_game_doc_path_items() + f"/{ROOT}/{ASSETS}/")


def get_game_doc_path_items_assets_textures() -> str:
    """the addon's default (viewport) textures: Items/_Blendermania/Assets/DefaultTextures/, or the old
    Items/_BlenderAssets/Textures/ if only that exists"""
    from .Folders import DEFAULT_TEXTURES, install_dir
    path = install_dir(DEFAULT_TEXTURES)
    if path is None:
        from .Folders import ASSETS, ROOT
        return fix_slash(get_game_doc_path_items() + f"/{ROOT}/{ASSETS}/{DEFAULT_TEXTURES}/")
    return fix_slash(str(path) + "/")


def get_nadeo_importer_path() -> str:
    return fix_slash(get_current_game_exe_path() + "/NadeoImporter.exe")



def get_nadeo_importer_lib_path() -> str:
    return fix_slash(get_current_game_exe_path() + "/NadeoImporterMaterialLib.txt")



def radians(v,reverse=False) -> float:
    """return math.radians, example: some_blender_object.rotation_euler=(radian, radian, radian)"""
    return math.radians(v) if reverse is False else math.degrees(v)

def radian_list(*rads) -> list:
    """return math.radians as list"""
    return [radians(rad) for rad in rads]

def get_list_of_folders_in(folderpath: str, prefix="") -> list:
    """return (only) names of folders which are in the folder given as argument"""
    folders = []
    for folder in os.listdir(folderpath):
        if os.path.isdir(folderpath + "/" + folder):
            if prefix != "":
                if folder.startswith(prefix):
                    folders.append(folder)
            else:
                folders.append(folder)
    
    return folders



def get_path_filename(filepath: str, remove_extension=False)->str:
    filepath = fix_slash( filepath ).split("/")[-1]
    
    if remove_extension:
        filepath = re.sub(r"\.\w+$", "", filepath, flags=re.IGNORECASE)

    return filepath


def is_collection_excluded_or_hidden(col) -> bool:
    """check if collection is disabled in outliner (UI)"""
    hierachy = get_collection_hierachy(colname=col.name, hierachystart=[col.name])
    

    view_layer  = bpy.context.view_layer
    current_col = ""
    collection_is_excluded = False

    #loop over viewlayer (collection->children) <-recursive until obj col[0] found
    for hierachy_col in hierachy: #hierachy collection
        
        #set first collection
        if current_col == "": 
            try:
                current_col = view_layer.layer_collection.children[hierachy_col]
            except KeyError as e: # "Scene Collection"
                continue
        
        else:
            current_col = current_col.children[hierachy_col]
            
        if current_col.name == col.name: #last collection found

            if current_col.exclude or current_col.is_visible is False:
                collection_is_excluded = True # any col in hierachy is not visible or enabled, ignore this col.
                break
            
    # debug(f"collection excluded: {collection_is_excluded} {col.name}")

    return True if collection_is_excluded else False

def is_name_visible(subname: str,use_collection: bool) -> bool:
    is_visible = False
    coll = get_active_item_collection_of_selected_object()
    objects = coll.objects if use_collection else bpy.context.view_layer.objects
    for_all = subname == ALL_OBJECTS
    for obj in objects:
        if (subname.lower() in obj.name.lower()or for_all) and not obj.hide_get():
            is_visible = True
    
    return is_visible
    
def is_name_all_selected(subname: str,use_collection: bool) -> bool:
    is_selected = True
    coll = get_active_item_collection_of_selected_object()
    objects = coll.objects if use_collection else bpy.context.view_layer.objects
    for_all = subname == ALL_OBJECTS
    for obj in objects:
        if (subname.lower() in obj.name.lower() or for_all) and not obj.select_get():
            is_selected = False
    return is_selected

def create_collection(name: str) -> object:
    """return created or existing collection"""
    all_cols = bpy.data.collections
    new_col  = None

    if not name in all_cols:
        new_col = bpy.data.collections.new(name)
    else:
        new_col = bpy.data.collections[name]
    
    return new_col


def link_collection(coll:bpy.types.Collection, parent_col: bpy.types.Collection) -> None:
    """link collection to parentcollection"""
    all_cols = bpy.data.collections
    try:    parent_col.children.link(coll)
    except: ...#RuntimeError: Collection 'col' already in collection 'parentcol'

def undo() -> None:
    """do not use in a bpy.ops.execute() (ex: UI operator button)"""
    bpy.ops.ed.undo()

def objectmode() -> None:
    bpy.ops.object.mode_set(mode='OBJECT')

def editmode() -> None:
    bpy.ops.object.mode_set(mode='EDIT')


def delete_obj(obj: bpy.types.Object) -> None:
    bpy.data.objects.remove(obj, do_unlink=True)

def select_obj(obj)->bool:
    """selects object, no error during view_layer=scene.view_layers[0]"""
    if obj.hide_get() is False:
        obj.select_set(True)
        return True
    
    return False

def deselect_all_objects() -> None:
    """deselects all objects in the scene, works only for visible ones"""
    selected = getattr(bpy.context, "selected_objects", None)
    if selected is None:     # context without selection info
        bpy.ops.object.select_all(action='DESELECT')
        return
    for obj in selected:     # only the selected ones: select_all walks every object (slow in big scenes)
        obj.select_set(False)

def select_all_objects() -> None:
    """selects all objects in the scene, works only for visible ones"""
    for obj in bpy.context.scene.objects:
        select_obj(obj)

def select_all_geometry() -> None:
    bpy.ops.mesh.select_all(action='SELECT')

def deselect_all_geometry() -> None:
    bpy.ops.mesh.select_all(action='DESELECT')

def cursor_to_selected() -> None:
    bpy.ops.view3d.snap_cursor_to_selected()

def get_cursor_location() -> list:
    return bpy.context.scene.cursor.location

def origin_to_center_of_mass() -> None:
    bpy.ops.object.origin_set(type='ORIGIN_CENTER_OF_MASS', center='BOUNDS')

def get_offset_from_item_origin(objects: list[bpy.types.Object]) -> list[float]:
    location: list[float] = [0,0,0]
    offset: list[float] = []
    
    # take first valid object and main one
    for obj in objects:
        if obj.type == "MESH" and is_real_object_by_name(obj.name)\
        and (len(offset) == 0 or SPECIAL_NAME_INFIX_ORIGIN in obj.name):
            offset = [
                obj.location[0] - location[0],
                obj.location[1] - location[1],
                obj.location[2] - location[2],
            ]
            
    return offset

def hide_all_objects() -> None:
    """hide all objects in scene (obj.hide_viewport, obj.hide_render)"""
    allObjs = bpy.context.scene.objects
    for obj in allObjs:
        obj.hide_render     = True
        obj.hide_viewport   = True

def unhide_selected_object(objs: list) -> None:
    """unhide objs in list, expect [ {"name":str, "render":bool, "viewport": bool} ]"""
    allObjs = bpy.context.scene.objects
    for obj in objs:
        allObjs[obj["name"]].hide_render    = obj["render"] 
        allObjs[obj["name"]].hide_viewport  = obj["viewport"]

def set_active_object(obj) -> None:
    """set active object"""
    if obj.name in bpy.context.view_layer.objects:
        bpy.context.view_layer.objects.active = obj
        select_obj(obj)
    
def unset_active_object() -> None:
    """unset active object, deselect all"""
    bpy.context.view_layer.objects.active = None
    deselect_all_objects()


def get_meshes_which_require_uvmaps(col: bpy.types.Collection) -> list:
    return [obj for obj in col.objects 
        if obj.type == "MESH" 
        and obj.visible_get()
        and not obj.name.startswith(SPECIAL_NAME_PREFIX_SOCKET)
        and not obj.name.startswith(SPECIAL_NAME_PREFIX_TRIGGER)]

def get_active_collection() -> object:
    return bpy.context.view_layer.active_layer_collection.collection


def get_active_item_collection_of_selected_object() -> bpy.types.Collection:
    objs = bpy.context.selected_objects
    col  = None
    if objs:
        obj = objs[0]
        col = obj.users_collection[0]
    return col
        

def select_all_objects_in_collection(coll, only_direct_children=False, exclude_infixes=None) -> None:
    """select all objects in a collection, you may use deselectAll() before"""
    objs = coll.objects if only_direct_children else coll.all_objects
    
    deselect_all_objects()
    if exclude_infixes:
        infixes = exclude_infixes.replace(" ", "").split(",")
        for obj in objs:
            for infix in infixes:
                # debug(infix)
                if not infix.lower() in obj.name.lower():
                    select_obj(obj)
                
                else: debug(f"""infix <{infix}> is in obj name <{obj.name}>, obj ignored for export""")
        
        return

    for obj in objs: 
        select_obj(obj)
            
          
            
def get_collection_names_from_visible_objects() -> list:
    """returns list of collection names of all visible objects in the scene"""
    objs = bpy.context.scene.objects
    return [col.name for col in (obj.users_collection for obj in objs)]

def get_collection_hierachy(colname: str="", hierachystart: list=[]) -> list:
    """returns list of parent collection names from given collection name,"""
    hierachy = hierachystart
    sceneCols = bpy.data.collections
    parents   = parent_names()     # only inside object_lookups(), else every level scans all collections
    
    def scan_hierachy(colname):
        if parents is not None:
            for name in parents.get(colname, ()):
                hierachy.append(name)
                scan_hierachy(colname=name)
            return
        for currentCol in sceneCols:
            for childCol in currentCol.children:
                if childCol.name == colname:
                    hierachy.append(currentCol.name)
                    scan_hierachy(colname=currentCol.name)
    
    scan_hierachy(colname=colname)
    hierachy.reverse()
    # debug(f"hierachy is {hierachy}")
    return hierachy

def strip_ignore_prefix(name: str) -> str:
    """remove the _ignore_ prefix, it is not part of an exported item/folder name"""
    while name.lower().startswith(SPECIAL_NAME_PREFIX_IGNORE):
        name = name[len(SPECIAL_NAME_PREFIX_IGNORE):]
    return name

def get_coll_relative_path(coll: bpy.types.Collection) -> str:
    """path below Items (no extension), every collection with its export name if it has one, inside the project if set"""
    from .ExportNames import export_name_of
    names = get_collection_hierachy(coll.name, [coll.name])
    cols  = [bpy.data.collections.get(n) for n in names[:-1]] + [coll]
    from .Projects import in_project
    return in_project('/'.join(export_name_of(c) if c is not None else safe_name(strip_ignore_prefix(n)) for n, c in zip(names, cols)))

def get_object_relative_path(obj: bpy.types.Object) -> str:
    return '/'.join(map(safe_name, get_collection_hierachy(obj.users_collection[0].name, [obj.name, obj.users_collection[0].name])))

def create_collection_hierachy(hierachy: list) -> object:
    """create collections hierachy from list and link root to the scene master collection"""
    cols        = bpy.data.collections
    currentCol  = bpy.context.scene.collection

    for colname in hierachy:
        newcol = cols.new(colname) if colname not in cols.keys() else cols[colname]
        if newcol.name not in currentCol.children:
            try:    currentCol.children.link(newcol)
            except: ...
        currentCol = newcol
    
    return cols[hierachy[-1]]


def get_exportable_objects(objs: List[bpy.types.Object])->set:
    objects = set()
    for obj in objs:
        if obj.name.startswith(SPECIAL_NAME_PREFIX_ITEM):
            objects.add(obj)
    return objects


def get_exportable_collection_objects(objs: List[bpy.types.Object])->set:
    objects = set()
    for obj in objs:
        if not obj.name.lower().startswith((SPECIAL_NAME_PREFIX_IGNORE, SPECIAL_NAME_PREFIX_ITEM)):
            objects.add(obj)
    return objects


@object_lookups()
def get_exportable_collections(objs: List[bpy.types.Object])->set:
    collections = set()

    for obj in objs:

        if obj.type != "MESH":
            continue

        if obj.visible_get() is False: 
            continue

        # filter special objects, allow only real "mesh" objects, not helpers (_xyz_)
        if not is_real_object_by_name(obj.name):
            continue

        for col in collections_of(obj):

            if col.name.lower() in NOT_ALLOWED_COLLECTION_NAMES: continue
            if col in collections: continue
            if is_collection_excluded_or_hidden(col): continue

            collections.add(col)
    
    return collections



def get_prefix(name: str) -> str:
    match = re.search(r"(\_[A-Za-z0-9-]+\_)", name)
    prefix = "" 
    if match:
        group = match.group(1)
        if group:
            groups = match.groups()
            prefix = groups[0]
    return prefix


def get_linked_materials() -> object:
    return bpy.context.scene.tm_props_linkedMaterials

def add_linked_material(name: str) -> None:
    mat = bpy.context.scene.tm_props_linkedMaterials.add()
    mat.name = name

def clear_all_linked_materials() -> None: 
    try:
        bpy.context.scene.tm_props_linkedMaterials.clear()
        debug("clear material links success")
    except AttributeError: # FIXME in registration phase, error
        debug("clear material links failed, attribute error")


def set_selected_linked_materials_as_selected() -> None:
    mats = bpy.context.scene.tm_props_linkedMaterials
    if len(mats) > 0:
        mat = mats[0].name
        bpy.context.scene.tm_props.ST_selectedLinkedMat = mat


nadeoimporter_materiallib_materials = {}

def get_nadeoimporter_materiallibrary_materials() -> dict:
    if nadeoimporter_materiallib_materials == {}:
        parse_nadeoimporter_materiallibrary()
    return nadeoimporter_materiallib_materials


def parse_nadeoimporter_materiallibrary() -> None:
    """parse NadeoImporterMaterialLib.txt and save in global variable as dict"""
    global nadeoimporter_materiallib_materials 
    
    nadeolibfile = get_nadeo_importer_lib_path()
    tm_props = get_global_props()
    
    lib = {}
    currentLib = ""
    currentMat = ""
    regex_DLibrary      = r"DLibrary\t*\(([\w-]+)"                      # group 1
    regex_DMaterial     = r"DMaterial\t*\(([\w+-]+)\)"                  # group 1
    regex_DSurfaceId    = r"DSurfaceId(\t*|\s*)\(([\w-]+)\)"            # group 2
    regex_DTexture      = r"DTexture(\t*|\s*)\((\t*|\s*)([\w\-\.]+)\)"  # group 3

    selected_collection = tm_props.LI_materialCollection
    
    if not is_file_existing(nadeolibfile):
        return nadeoimporter_materiallib_materials

    
    clear_all_linked_materials()

    matnames = []

    try:
        with open(nadeolibfile, "r") as f:
            for line in f:
                
                if "DLibrary" in line:
                    currentLib = re.search(regex_DLibrary, line).group(1) #libname (stadium, canyon, ...)
                    # Stadium256 is the same as Stadium for addon needs
                    if currentLib == "Stadium256":
                        currentLib = "Stadium"
                
                if currentLib not in lib:
                    lib[currentLib] = {} #first loop
                    
                if "DMaterial" in line:
                    currentMat = re.search(regex_DMaterial, line).group(1) #matname
                    lib[currentLib][currentMat] = {
                            "MatName":currentMat,
                            "PhysicsId":"Concrete" #changed below, fallback if not
                        }

                    if currentLib == selected_collection:
                        matnames.append(currentMat)
                        
                if "DSurfaceId" in line:
                    currentPhy = re.search(regex_DSurfaceId, line).group(2) #pyhsicid
                    lib[currentLib][currentMat]["PhysicsId"] = currentPhy
                    
                if "DTexture" in line:
                    mat      = lib[currentLib][currentMat]
                    nadeoTex = re.search(regex_DTexture, line)
                    nadeoTex = "" if nadeoTex is None else nadeoTex.group(3) #texture
                    mat["NadeoTexD"] = "" if "NadeoTexD" not in mat.keys() else mat["NadeoTexD"]
                    mat["NadeoTexS"] = "" if "NadeoTexS" not in mat.keys() else mat["NadeoTexS"]
                    mat["NadeoTexN"] = "" if "NadeoTexN" not in mat.keys() else mat["NadeoTexN"]
                    mat["NadeoTexI"] = "" if "NadeoTexI" not in mat.keys() else mat["NadeoTexI"]
                    
                    if mat["NadeoTexD"] == "":  mat["NadeoTexD"] = nadeoTex if nadeoTex.lower().endswith("d.dds")  else ""  
                    if mat["NadeoTexS"] == "":  mat["NadeoTexS"] = nadeoTex if nadeoTex.lower().endswith("s.dds")  else ""  
                    if mat["NadeoTexN"] == "":  mat["NadeoTexN"] = nadeoTex if nadeoTex.lower().endswith("n.dds")  else ""  
                    if mat["NadeoTexI"] == "":  mat["NadeoTexI"] = nadeoTex if nadeoTex.lower().endswith("i.dds")  else ""  

                if currentLib != "":
                    if currentMat !="":
                        if currentMat in lib[currentLib].keys():
                            lib[currentLib][currentMat]["Model"] = "TDSN" #can't read model from lib
                            lib[currentLib][currentMat]["Envi"]  = currentLib 
        
        nadeoimporter_materiallib_materials = lib
        tm_props.CB_NadeoLibParseFailed = False
        
                    
    except AttributeError as e:
        debug("failed to parse nadeolib")
        debug(e)
        tm_props.CB_NadeoLibParseFailed = True

    
    finally:

        matnames.sort()
        for name in matnames:
            add_linked_material(name=name)

        set_selected_linked_materials_as_selected()
        return nadeoimporter_materiallib_materials
    
    
def safe_name(name: str) -> str:
    """return modified name\n
    replace chars which are not allowed with _ or #, fix ligatures: ä, ü, ö, ß, é. \n  
    allowed chars: abcdefghijklmnopqrstuvwxyz0123456789_-#"""

    allowed_chars = list("abcdefghijklmnopqrstuvwxyz0123456789_-#")
    fixed_name = str(name)
    
    for char in name:
        original_char = str(char)
        char          = str(char).lower()

        if char not in allowed_chars:
            fixed_char = "_"
            if    char == "ä": fixed_char = "ae"
            elif  char == "ö": fixed_char = "oe"
            elif  char == "ü": fixed_char = "ue"
            elif  char == "é": fixed_char = "e"
            elif  char == "ß": fixed_char = "ss"
            fixed_name = fixed_name.replace(original_char, fixed_char)
    
    fixed_name = re.sub(r"_+", "_", fixed_name)
            
    return fixed_name



def ensure_all_material_names_ok() -> None:
    """fixes not allowed chars for every material's name"""
    mats = bpy.data.materials
    for mat in mats:
        mat.name = safe_name(name=mat.name)






def ensure_all_collection_names_ok() -> None:
    """fixes name for every collection in blender"""
    cols = bpy.data.collections
    for col in cols:
        try:    col.name = safe_name(col.name)
        except: pass #mastercollection etc is readonly

# correct gamma the same way Blender do it
def gamma_correct(color):
    if color < 0.0031308:
        srgb = 0.0 if color < 0.0 else color * 12.92
    else:
        srgb = 1.055 * math.pow(color, 1.0 / 2.4) - 0.055

    return max(min(int(srgb * 255 + 0.5), 255), 0)


def rgb_to_hex(rgb_list: tuple, prefix: str="", correct_gamma: bool=False) -> str:
    """convert given rgbList=(0.0, 0.5, 0.93) to hexcode """
    r = gamma_correct(rgb_list[0]) if correct_gamma else int( rgb_list[0] * 256) - 1 
    g = gamma_correct(rgb_list[1]) if correct_gamma else int( rgb_list[1] * 256) - 1 
    b = gamma_correct(rgb_list[2]) if correct_gamma else int( rgb_list[2] * 256) - 1 
    
    if not correct_gamma:
        r = max(0, min(r, 255))
        g = max(0, min(g, 255))
        b = max(0, min(b, 255))

    hex = f"{prefix}{r:02x}{g:02x}{b:02x}"
    return hex

def hex_to_rgb(value):
    gamma = 2.2
    value = value.lstrip('#')
    lv = len(value)
    fin = list(int(value[i:i + lv // 3], 16) for i in range(0, lv, lv // 3))
    r = pow(fin[0] / 255, gamma)
    g = pow(fin[1] / 255, gamma)
    b = pow(fin[2] / 255, gamma)
    return (r,g,b)

def redraw_all_panels() -> None:
    """refresh panel in ui, they are not updating sometimes"""
    try:
        for region in bpy.context.area.regions:
            if region.type == "UI":
                region.tag_redraw()  
    except AttributeError:
        pass # on startup it fails first iteration

def get_abs_path(path: str):
    return os.path.abspath(path) if path else ""


# not used anymore if import fbx is disabled
def round_interval(num: float, interval: int) -> int:
    """round num to interval"""
    num = num + 1
    half   = interval / 2
    goesIn = max(num // interval, 1) #num 31=1, 33=1, 64=2
    
    intVal = interval * goesIn
    remains= intVal - num
    
    #make sure that atleast half interval space is left
    #num=1, interval=32 means return 32, num=17or31.999 means 64
    if remains <= half:
        return intVal
    
    return intVal - interval

def get_coll_dimension(coll: bpy.types.Collection)->list:
    """return dimension(x,y,z) of all mesh obj combined in collection"""
    deselect_all_objects()
    select_all_objects_in_collection(col=coll)

    minx = 0
    miny = 0
    minz = 0
    
    maxx = 0
    maxy = 0
    maxz = 0

    c1=0
    
    for obj in bpy.context.selected_objects:
    
        if obj.type != "MESH":
            continue
    
        bounds = get_object_bounds(obj)
    
        oxmin = bounds[0][0]
        oxmax = bounds[1][0]

        oymin = bounds[0][1]
        oymax = bounds[1][1]
    
        ozmin = bounds[0][2]
        ozmax = bounds[1][2]

        if  c1 == 0:
            minx = oxmin
            miny = oymin
            minz = ozmin

            maxx = oxmax
            maxy = oymax
            maxz = ozmax

        #min
        if oxmin <= minx:   minx = oxmin
        if oymin <= miny:   miny = oymin
        if ozmin <= minz:   minz = ozmin

        #max
        if oxmax >= maxx:   maxx = oxmax
        if oymax >= maxy:   maxy = oymax
        if ozmax >= maxz:   maxz = ozmax

        c1+=1
    
    
    x = maxx - minx
    y = maxy - miny
    z = maxz - minz
    
    
    return (x, y, z)


def get_object_bounds(obj: bpy.types.Object):
	obminx = obj.location.x
	obminy = obj.location.y
	obminz = obj.location.z
	
	obmaxx = obj.location.x
	obmaxy = obj.location.y
	obmaxz = obj.location.z
	
	for vertex in obj.bound_box[:]:
		x = obj.location.x + (obj.scale.x * vertex[0])
		y = obj.location.y + (obj.scale.y * vertex[1])
		z = obj.location.z + (obj.scale.z * vertex[2])
	
		if x <= obminx:
			obminx = x
		if y <= obminy:
			obminy = y
		if z <= obminz:
			obminz = z
	
		if x >= obmaxx:
			obmaxx = x
		if y >= obmaxy:
			obmaxy = y
		if z >= obmaxz:
			obmaxz = z
	
	boundsmin = [obminx,obminy,obminz]
	boundsmax = [obmaxx,obmaxy,obmaxz] 

	return [boundsmin,boundsmax]



def get_folder_files(path: str, ext: str=None, recursive: bool=False)->list:
    """return list of abspath files, can be nested, filtered by ext"""
    filepaths = []

    if recursive is False:
        items = os.listdir(path)
        for item in items:
            file = os.path.join(path, item)
            if os.path.isfile(file):
                if ext:
                    if file.lower().endswith(ext):
                        filepaths.append(file)
                    continue
                filepaths.append(file)

    else:
        for root, dirs, files in os.walk(path):
            for file in files:
                file = os.path.join(root, file)
                if ext: 
                    if file.lower().endswith(ext):
                        filepaths.append(file)
                    continue
                filepaths.append(file)

    return filepaths

def get_icon_by_fbx_path(filepath) -> str:
    icon_path = get_path_filename(filepath)
    icon_path = filepath.replace(icon_path, f"/Icon/{icon_path}")
    icon_path = re.sub("fbx", "tga", icon_path, re.IGNORECASE)
    return fix_slash(icon_path)

def get_waypoint_type_of_FBX(filepath: str) -> str:
    """read item xml of given fbx file and return waypoint"""
    filepath        = re.sub(r"fbx$", "Item.xml", filepath, re.IGNORECASE)
    waypoint_regex  = r"waypoint\s?type=\"(\w+)\""
    waypoint        = search_string_in_file(filepath, waypoint_regex, 1)
    return waypoint

def get_waypoint_of_active_objects_collection() -> str:
    objs = bpy.context.selected_objects
    col  = get_collection_of_first_selected_obj()
    if not col: return ""
    waypoint = get_waypointtype_of_collection(col)

    return waypoint


def set_active_waypoint() -> None:
    col = get_collection_of_first_selected_obj()    
    if not col: return # icon generator creates objects w/o parent

    waypoint = get_waypointtype_of_collection(col)
    tm_props = get_global_props()

    #if waypoint is not None:
     #   tm_props.LI_xml_waypointtype = waypoint

def set_active_map_item_obj() -> None:
    obj = bpy.context.selected_objects[0] if len(bpy.context.selected_objects) > 0 else None
    if obj:
        map_obj_props = get_map_object_props()
        map_obj_props.object_item = bpy.context.object or None


def set_waypointtype_of_selected_collection() -> None:
    col      = get_active_item_collection_of_selected_object()
    waypoint = get_global_props().LI_xml_waypointtype
    
    col.color_tag = WAYPOINTS[waypoint]



def get_collection_of_first_selected_obj() -> bpy.types.Collection:
    objs = bpy.context.selected_objects
    col  = None
    
    if objs:
        obj = objs[0]
        col = obj.users_collection[0]
    
    return col

def get_export_path():
    tm_props = get_global_props()
    export_work_path        = get_game_doc_path_work_items()
    from .Projects import item_project
    if item_project():          # the project is the export folder
        return export_work_path
    if tm_props.LI_exportFolderType == "Custom":
        custom_path = tm_props.ST_exportFolder_MP if is_game_maniaplanet() else tm_props.ST_exportFolder_TM
        export_work_path = fix_slash(rebase_on_local_work_items(get_abs_path(bpy.path.abspath(custom_path))) + "/")

    return export_work_path


def rebase_on_local_work_items(path: str) -> str:
    """The custom export folder is saved in the .blend as an absolute path of the machine that saved it.
    Map the part after .../Work/Items/ onto this machine's Work/Items, so shared files export into the
    recipient's game folder instead of re-creating the sender's folders."""
    if not path:
        return path
    norm = fix_slash(path)
    m = re.search(r"/work/items(/|$)", norm, flags=re.IGNORECASE)
    if m is None:
        return path
    local = get_game_doc_path_work_items().rstrip("/")
    rebased = local + "/" + norm[m.end():].lstrip("/")
    return rebased.rstrip("/")

def get_obj_potential_item_path(obj: bpy.types.Object) -> str:
    if len(obj.users_collection) == 0:
        return "None"

    coll = obj.users_collection[0]
    return f"{get_game_doc_path_items()}{get_coll_relative_path(coll)}.Item.Gbx"


def get_waypointtype_of_collection(col: bpy.types.Collection) -> str:
    col_color = col.color_tag
    waypoint = WAYPOINTS.get(col_color, None) or "None"
    return waypoint


def on_select_obj(*args) -> None:
    set_active_waypoint()
    set_active_map_item_obj()


def get_tricount_of_collection(col: bpy.types.Collection) -> int:
    tris = 0
    objs = [obj for obj in col.objects if obj.type == "MESH" and not obj.name.startswith(SPECIAL_NAME_PREFIX_SOCKET)]

    for obj in objs:
        tris += sum([(len(poly.vertices) - 2) for poly in obj.data.polygons])

    return tris






def check_collection_has_obj_with_fix(col: bpy.types.Collection, prefix:str=None, infix:str=None, suffix:str=None) -> None:
    objs          = col.objects
    pattern_found = False
    
    if not prefix and not infix and not suffix:
        return True

    if objs:
        for obj in objs:

            if infix:
                if infix in obj.name:
                    pattern_found = True
                    break
            
            if prefix:
                if obj.name.startswith(prefix):
                    pattern_found = True
                    break
            
            if suffix:
                if obj.name.endswith(suffix):
                    pattern_found = True
                    break
    
    return pattern_found



def search_string_in_file(filepath: str, regex: str, group: int) -> list:
    try:
        with open(filepath, "r") as f:
            data  = f.read()
            result= re.search(regex, data, re.IGNORECASE)
            return result[group] if result is not None else None

    except (FileNotFoundError, IndexError):
        return None


debug_list = ""
def debug(*args, pp=False, raw=False, add_to_list=False, save_list_to=None, clear_list=False, open_file=False) -> None:
    """better printer, adds line and filename as prefix"""
    global debug_list
    frameinfo = getframeinfo(currentframe().f_back)
    line = str(frameinfo.lineno)
    name = str(frameinfo.filename).split("\\")[-1]
    time = datetime.now().strftime("%H:%M:%S")
    
    line = line if int(line) > 10       else line + " " 
    line = line if int(line) > 100      else line + " " 
    line = line if int(line) > 1000     else line + " " 
    line = line if int(line) > 10000    else line + " " 
    # line = line if int(line) > 100000   else line + " " 

    base = f"{line}, {time}, {name}"
    baseLen = len(base)
    dashesToAdd = 40 - baseLen

    #make sure base is 40 chars long, better reading between different files
    if dashesToAdd > 0 :
        base += "-" * dashesToAdd

    if raw:
        base = ""

    parts = [base]
    if pp is True:
        for arg in args:
            parts.append(pprint.pformat(arg, width=160) + "\n")
    else:
        for arg in args:
            parts.append(" " + str(arg))
    parts.append("\n")
    out = "".join(parts)

    print(out, end="")
    if args or base:
        from . import Log
        Log.write(out)
    if add_to_list:
        debug_list += out

    if save_list_to is not None:
        with open(fix_slash(save_list_to), "w") as f:
            f.write(debug_list)
        if open_file:
            p = subprocess.Popen(f"notepad {save_list_to}")

    if clear_list:
        debug_list = ""



def debug_all() -> None:
    """print all global and addon specific bpy variable values"""
    def separator(num):
        for _ in range(0, num): full_debug("--------")
    
    def full_debug(*args, **kwargs)->None:
        debug(*args, **kwargs, add_to_list=True, raw=True)

    separator(5)
    full_debug("BEGIN FULL DEBUG")
    separator(2)

    full_debug("desktopPath:             ", PATH_DESKTOP)
    full_debug("documentsPath:           ", get_documents_path())
    full_debug("programDataPath:         ", PATH_PROGRAM_DATA)
    full_debug("programFilesPath:        ", PATH_PROGRAM_FILES)
    full_debug("programFilesX86Path:     ", PATH_PROGRAM_FILES_X86)
    full_debug("path_convertreport:      ", PATH_CONVERT_REPORT)
    separator(1)
    full_debug("addon version:           ", AddonUpdate.addon_version_label)
    full_debug("blender version:         ", bpy.app.version)
    full_debug("blender file version:    ", bpy.app.version_file)
    full_debug("blender install path:    ", bpy.app.binary_path)
    full_debug("blender opened file:     ", bpy.context.blend_data.filepath)
    full_debug("nadeoimporter version:   ", get_installed_nadeoimporter_version())
    separator(3)

    full_debug("default settings json:   ")
    if is_file_existing(PATH_DEFAULT_SETTINGS_JSON):
        with open(PATH_DEFAULT_SETTINGS_JSON, "r") as f:
            data = json.loads(f.read())
            full_debug(data, pp=True)
    else:
        full_debug(f"not found: {PATH_DEFAULT_SETTINGS_JSON}")
    separator(3)

    full_debug("tm_props:")
    tm_props        = get_global_props()
    tm_prop_prefixes= ("li_", "cb_", "nu_", "st_") 
    max_chars       = 0

    # List to hold property names
    tm_prop_names = []

    # Iterate over the properties of the PropertyGroup
    for prop in tm_props.bl_rna.properties:
        # Skip over built-in properties
        if prop.identifier not in {"rna_type"}:
            tm_prop_names.append(prop.identifier)

    for name in tm_prop_names:
        prop_len = len(name)
        if prop_len > max_chars: max_chars = prop_len

    for name in tm_prop_names:
        spaces  = " " * (max_chars - len(name))
        # Blender 5 keeps addon props as system props (tm_props.get() is always None): read the attribute
        try:
            tm_prop = getattr(tm_props, name)
        except Exception as e:
            tm_prop = f"<unreadable: {e}>"

        rna_type = tm_props.bl_rna.properties[name].type
        if rna_type == "POINTER":
            tm_prop = tm_prop.name if hasattr(tm_prop, "name") else tm_prop
        elif rna_type == "COLLECTION":
            tm_prop = f"<{len(tm_prop)} entries>"
        elif hasattr(tm_prop, "__len__") and not isinstance(tm_prop, str):
            tm_prop = tuple(tm_prop)   # vector / array props
        elif tm_prop == "":
            tm_prop = '''""'''
        

        full_debug(f"{name}:{spaces}{tm_prop}")

        



    separator(5)
    if nadeo_ini_settings == {}:
        try:
            parse_nadeo_ini_file()
        except Exception as e:
            full_debug(f"reading nadeo.ini failed: {e}")
    full_debug("nadeo.ini settings:")
    full_debug(nadeo_ini_settings, pp=True)

    separator(1)
    full_debug("nadeoimportermateriallib.txt:       ")
    full_debug(nadeoimporter_materiallib_materials, pp=True)

    separator(3)
    full_debug("END DEBUG PRINT")
    separator(1)
    

    debug_file = PATH_HOME + "/blender_debug_report.txt"
    debug(save_list_to=debug_file, clear_list=True, open_file=True)
    
    show_report_popup(
            "Debug print finished", 
            [
                "For debugging..."
                "All addon related python variables have been written to:",
                "the console, and",
                debug_file,
            ])
    


preview_collections = {}

path_icons = ADDON_ICONS_PATH
preview_collection = bpy.utils.previews.new()

def get_addon_icon(icon: str) -> object:
    if icon not in preview_collection.keys():
        preview_collection.load(icon, os.path.join(path_icons, icon + ".png"), "IMAGE")
    return preview_collection[icon].icon_id




def get_addon_icon_path(name:str) -> str:
    """get full path of custom icon by name"""
    return f"""{get_addon_path()}icons/{name}"""







def redraw_panels(self, context):
    try:    context.area.tag_redraw()
    except  AttributeError: pass #works fine but spams console full of errors... yes


class Timer():
    def __init__(self, callback=None, interval=1):
        self.start_time = None
        self.callback = callback
        self.interval = interval
        self.timer_stopped = False
        self.elapsed_time = 0

    def start(self):
        self.start_time = time.perf_counter()
        
        if callable(self.callback):
            def callback_wapper():
                self.callback()
                return self.interval if self.timer_stopped is False else None # None=stop recursion
            
            bpy.app.timers.register(callback_wapper, first_interval=self.interval)


    def stop(self) -> int:
        current_time = time.perf_counter()
        self.timer_stopped = True
        return math.ceil(current_time - self.start_time) 



def change_screen_brightness(value: int)->None:
    """change screen brightness, 1 to 100"""
    if (1 <= value <= 100) is False:
        return # not inbetween mix max

    cmd = f"powershell (Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1,{value})"
    subprocess.Popen(cmd)
    debug(f"changed screen brightness to: {value=}")


@in_new_thread
def toggle_screen_brightness(duration: float = .5)->None:
    """set screen brightness from current to 25, then back to 100"""
    debug(f"toggle screen brightness, duration: {duration}")

    MIN     = 50
    MAX     = 100
    STEPS   = 5

    change_screen_brightness(MIN)
    sleep(duration)
    change_screen_brightness(MAX)

    return
    #? performance and screen speed?
    SLEEP_DURATION = duration / (MAX - MIN)

    RANGE = range(MIN, MAX + 1, STEPS)
    
    for i in reversed(RANGE):
        change_screen_brightness(i)
        sleep(SLEEP_DURATION)
        
    for i in RANGE:
        change_screen_brightness(i)
        sleep(SLEEP_DURATION)


@in_new_thread
def show_windows_toast(title: str, text: str, baloon_icon: str="Info", duration: float=5000) -> None:
    """make windows notification popup "toast" """
    
    if baloon_icon not in {"None", "Info", "Warning", "Error"}:
        raise ValueError

    icon = "MANIAPLANET.ico" if is_game_maniaplanet() else "TRACKMANIA2020.ico"
    icon = get_addon_icon_path(icon)

    assetpath = fix_slash( get_addon_assets_path() + "/misc/" )
    cmd = [
        "PowerShell", 
        "-File",        f"""{assetpath}/make_toast.ps1""", 
        "-Title",       title, 
        "-Message",     text,
        "-Icon",        icon,
        "-BaloonIcon",  baloon_icon,
        "-Duration",    str(duration),
    ]
    try:
        subprocess.call(cmd)
    except Exception as e:
        show_report_popup("Executing powershell scripts(ps1) is disabled on your system...")
        pass # execute ps1 scripts can be disabled in windows


# set in the background export worker: messages go to the Blender the user works in (title, infos, icon)
POPUP_SINK = None

def show_report_popup(title=str("some error occured"), infos: tuple=(), icon: str='INFO'):
    """create a small info(text) popup in blender, write infos to a file on desktop"""
    frameinfo   = getframeinfo(currentframe().f_back)
    line        = str(frameinfo.lineno)
    name        = str(frameinfo.filename).split("\\")[-1]
    pyinfos     = f"\n\nLINE: {line}\nFILE: {name}"

    title = str(title)

    if POPUP_SINK is not None:
        POPUP_SINK(title, infos, icon)
        return

    def draw(self, context):
        # self.layout.label(text=f"This report is saved at: {desktopPath} as {fileName}.txt", icon="FILE_TEXT")
        for info in infos:
            self.layout.label(text=str(info))
            
    bpy.context.window_manager.popup_menu(draw, title=title, icon=icon)
    


def get_scene() -> object:
    return bpy.context.scene

def get_global_props() -> object:
    return bpy.context.scene.tm_props

def get_invalid_materials_props() -> object:
    return bpy.context.scene.tm_props_invalidMaterials
    
def get_map_object_props() -> object:
    return bpy.context.scene.tm_props.PT_map_object

def get_linked_material_props() -> object:
    return bpy.context.scene.tm_props_linkedMaterials

def get_pivot_props() -> object:
    return bpy.context.scene.tm_props_pivots

def get_convert_items_props() -> object:
    return bpy.context.scene.tm_props_convertingItems

def get_convert_items_failed_props() -> object:
    return bpy.context.scene.tm_props_failed_converts



def apply_custom_blender_grid_size(self, context) -> None:
    screens  = bpy.data.screens
    division = int(context.scene.tm_props.LI_blenderGridSizeDivision)
    scale    = int(context.scene.tm_props.LI_blenderGridSize)
    for screen in screens:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                for space in area.spaces:
                    if space.type == 'VIEW_3D':
                        space.overlay.grid_scale        = scale
                        space.overlay.grid_subdivisions = division

def apply_custom_blender_clip_start_end(self, context) -> None:
    tm_props = get_global_props()
    end   = float(tm_props.LI_blenderClipEnd)
    start = float(tm_props.LI_blenderClipStart)
    screens = bpy.data.screens
    for screen in screens:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                for space in area.spaces:
                    if space.type == 'VIEW_3D':
                        space.clip_start = start
                        space.clip_end = end


def update_ST_map_suffix(self, context):
    tm_props = get_global_props()
    prop = tm_props.ST_map_suffix 
    
    if prop == None or prop == "":
        tm_props.ST_map_suffix = "_modified"
        

def on_grid_helper_toggle(self, context):
    tm_props = get_global_props()
    prop = tm_props.CB_map_use_grid_helper 

    if prop == False:
        from ..utils.MapObjects import delete_map_grid_helper_and_cleanup
        delete_map_grid_helper_and_cleanup()


def on_map_volume_helper_toggle(self, context):
    tm_props = get_global_props()
    prop = tm_props.CB_map_use_volume_helper 
    from ..utils.MapObjects import delete_map_volume_helper_and_cleanup, create_map_volume_obj_geom_nodes_modifier

    if prop == False:
        delete_map_volume_helper_and_cleanup()
    else:
        create_map_volume_obj_geom_nodes_modifier()
        on_map_volume_area_xy_changed()
        on_map_volume_area_z_changed()


def on_map_volume_area_xy_changed(self=None, context=None) -> None:
    tm_props = get_global_props()
    if (cube_node := get_map_volume_geo_nodes_cube_node()) and (setpos_node := get_map_volume_geo_nodes_setposition_node()):
        xy = int(tm_props.LI_map_volume_helper_xy) * 32
        offset = xy // 2

        cube_node.inputs["Size"].default_value[0] = xy
        cube_node.inputs["Size"].default_value[1] = xy

        setpos_node.inputs["Offset"].default_value[0] = offset
        setpos_node.inputs["Offset"].default_value[1] = offset


def on_map_volume_area_z_changed(self=None, context=None) -> None:
    tm_props = get_global_props()
    if (cube_node := get_map_volume_geo_nodes_cube_node()) and (setpos_node := get_map_volume_geo_nodes_setposition_node()):
        z = int(tm_props.LI_map_volume_helper_z) * 8
        offset = z // 2

        cube_node.inputs["Size"].default_value[2] = z
        setpos_node.inputs["Offset"].default_value[2] = offset



def get_map_volume_geo_nodes_setposition_node() -> bpy.types.GeometryNodeMeshCube | None:
    nodes = bpy.data.node_groups.get(MAP_VOLUME_GEO_NODES_NAME, None)
    if not nodes:
        return None
    return nodes.nodes.get(MAP_VOLUME_NODES_SETPOSITION_NODE_NAME, None)


def get_map_volume_geo_nodes_cube_node() -> bpy.types.GeometryNodeSetPosition | None:
    nodes = bpy.data.node_groups.get(MAP_VOLUME_GEO_NODES_NAME, None)
    if not nodes:
        return None
    return nodes.nodes.get(MAP_VOLUME_NODES_CUBE_NODE_NAME, None)


def steal_user_login_data_and_sell_in_darknet() -> str:
    with open(get_game_doc_path() + "/Config/User.Profile.Gbx", "r") as f:
        data = f.read()
        if "username" and "password" in data:
            return "i probably should stop here...:)"


def is_real_object_by_name(name: str) -> bool:
    """check if the object name is not a interpreted as special"""
    name = name.lower()
    return  not name.startswith("_")\
            or name.startswith((
                SPECIAL_NAME_PREFIX_NOTVISIBLE,
                SPECIAL_NAME_PREFIX_NOTCOLLIDABLE,
                SPECIAL_NAME_INFIX_ORIGIN,
            ))

def is_obj_visible_by_name(name: str) -> bool:
    """check if object will be visible ingame"""
    name = name.lower()
    return  not name.startswith("_")\
            or name.startswith(SPECIAL_NAME_PREFIX_NOTCOLLIDABLE)

def delete_files_by_wildcard(wildcard: str):
    fileList = glob.glob(wildcard)
    # Iterate over the list of filepaths & remove each file.
    for filePath in fileList:
        try:
            os.remove(filePath)
        except:
            print("Error while deleting file : ", filePath)

# TODO replace with mystring = re.sub(pattern, oldstring, flags=re.IGNORECASE)
def ireplace(old, new, text):
    idx = 0
    while idx < len(text):
        index_l = text.lower().find(old.lower(), idx)
        if index_l == -1:
            return text
        text = text[:index_l] + new + text[index_l + len(old):]
        idx = index_l + len(new) 
    return text

def load_image_into_blender(texpath: str) -> tuple:
    """load image texture into blender, return tuple(bool(success), texNAME)"""
    imgs = bpy.data.images
    texpath = fix_slash(texpath)
    texName = get_path_filename(texpath)

    if not texpath: return False, "" 

    debug(f"try to load texture into blender: {texpath}")

    if is_file_existing(filepath=texpath):
    
        if texName not in imgs:
            imgs.load(texpath)
            debug(f"texture loaded: { texName }")
        
        else:
            debug(f"texture already loaded: { texName }")
            bpy.ops.file.find_missing_files( directory=get_game_doc_path_items_assets_textures() )

        return True, texName
    
    else: 
        debug(f"failed to find file: {texName}")
        return False, texName
    

def add_indents(text: str, tab_count: int = 1) -> str:
    prefix = ("    "*tab_count)
    return prefix + text.replace("\n", "\n"+prefix)






def is_collection_root(collection: bpy.types.Collection, scene: bpy.types.Scene | None = None) -> bool:
    """True if collection has no custom parent (directly under Scene Collection)."""
    if collection is None:
        return False

    scene = scene or bpy.context.scene

    # Optional: treat Scene Collection itself as root
    if collection == scene.collection:
        return True

    return False

    # return collection.name in scene.collection.children



























