from enum import IntFlag

import bpy
import math
import json
import subprocess
import threading

from .Constants      import *
from .Functions      import *


DOTNET_RETURN_CODE_SUCCESS = 0
DOTNET_RETURN_CODE_UNKNOWN_ERROR = 1
DOTNET_RETURN_CODE_GBX_ERROR = 2
DOTNET_RETURN_CODE_INVALID_PAYLOAD = 3

DOTNET_RETURN_CODES = {
    DOTNET_RETURN_CODE_SUCCESS: "Success",
    DOTNET_RETURN_CODE_UNKNOWN_ERROR: "Blendermania_Dotnet.exe returned an unknown error.",
    DOTNET_RETURN_CODE_GBX_ERROR: "Blendermania_Dotnet.exe encountered an error while processing the GBX file.",
    DOTNET_RETURN_CODE_INVALID_PAYLOAD: "Blendermania_Dotnet.exe received an invalid payload path, perhaps file does not exist.",
}

DOTNET_BLOCKS_DIRECTION = (
    DOTNET_BLOCKS_DIRECTION_NORTH   := 0,
    DOTNET_BLOCKS_DIRECTION_EAST    := 1,
    DOTNET_BLOCKS_DIRECTION_SOUTH   := 2,
    DOTNET_BLOCKS_DIRECTION_WEST    := 3,
)

DOTNET_ITEM_ANIMATION_PHASE_OFFSETS = (
    DOTNET_ITEM_ANIMATION_PHASE_OFFSET_NONE := "None",
    DOTNET_ITEM_ANIMATION_PHASE_OFFSET_ONE8TH := "One8th",
    DOTNET_ITEM_ANIMATION_PHASE_OFFSET_TWO8TH := "Two8th",
    DOTNET_ITEM_ANIMATION_PHASE_OFFSET_THREE8TH := "Three8th",
    DOTNET_ITEM_ANIMATION_PHASE_OFFSET_FOUR8TH := "Four8th",
    DOTNET_ITEM_ANIMATION_PHASE_OFFSET_FIVE8TH := "Five8th",
    DOTNET_ITEM_ANIMATION_PHASE_OFFSET_SIX8TH := "Six8th",
    DOTNET_ITEM_ANIMATION_PHASE_OFFSET_SEVEN8TH := "Seven8th"
)

DOTNET_ITEM_DIFFICULTY_COLORS = (
    DOTNET_ITEM_DIFFICULTY_COLOR_DEFAULT := "Default",
    DOTNET_ITEM_DIFFICULTY_COLOR_WHITE := "White",
    DOTNET_ITEM_DIFFICULTY_COLOR_GREEN := "Green",
    DOTNET_ITEM_DIFFICULTY_COLOR_BLUE := "Blue",
    DOTNET_ITEM_DIFFICULTY_COLOR_RED := "Red",
    DOTNET_ITEM_DIFFICULTY_COLOR_BLACK := "Black"
)

DIFFICULTYCOLOR_ICON_MAP = {
    DOTNET_ITEM_DIFFICULTY_COLOR_DEFAULT: ICON_COLOR_GRAY,
    DOTNET_ITEM_DIFFICULTY_COLOR_WHITE: ICON_COLOR_WHITE,
    DOTNET_ITEM_DIFFICULTY_COLOR_GREEN: ICON_COLOR_GREEN,
    DOTNET_ITEM_DIFFICULTY_COLOR_BLUE: ICON_COLOR_BLUE,
    DOTNET_ITEM_DIFFICULTY_COLOR_RED: ICON_COLOR_RED,
    DOTNET_ITEM_DIFFICULTY_COLOR_BLACK: ICON_COLOR_BLACK,
}

DOTNET_ITEM_LIGHTMAP_QUALITIES = (
    DOTNET_ITEM_LIGHTMAP_QUALITY_NORMAL := "Normal",
    DOTNET_ITEM_LIGHTMAP_QUALITY_HIGH := "High",
    DOTNET_ITEM_LIGHTMAP_QUALITY_VERYHIGH := "VeryHigh",
    DOTNET_ITEM_LIGHTMAP_QUALITY_HIGHEST := "Highest",
    DOTNET_ITEM_LIGHTMAP_QUALITY_LOW := "Low",
    DOTNET_ITEM_LIGHTMAP_QUALITY_VERYLOW := "VeryLow",
    DOTNET_ITEM_LIGHTMAP_QUALITY_LOWEST := "Lowest",
)

def get_block_dir_for_angle(angle: int) -> int:
    print(math.copysign(angle%360, angle))
    return DOTNET_BLOCKS_DIRECTION_EAST


class DotnetExecResult:
    success: bool
    message: str
    stdout: str = ""
    stderr: str = ""
    def __init__(self, message: str, success: bool, stdout: str = "", stderr: str = ""):
        self.success = success
        self.message = message
        self.stdout = stdout
        self.stderr = stderr


# Dotnet types
class DotnetVector3:
    def __init__(self, X: float = 0, Y: float = 0, Z: float = 0) -> None:
        self.X = X
        self.Y = Y
        self.Z = Z

    def jsonable(self):
        return self.__dict__


class DotnetVec2:
    """GBX.NET Vec2, serialized as [x, y] (see Vec2ArrayConverter)."""
    def __init__(self, X: float = 0, Y: float = 0) -> None:
        self.X = X
        self.Y = Y

    def jsonable(self):
        return [self.X, self.Y]


class DotnetColor:
    """System.Drawing.Color, components 0..1, serialized as [r, g, b, a] (see ColorArrayConverter)."""
    def __init__(self, R: float = 0, G: float = 0, B: float = 0, A: float = 1) -> None:
        self.R = R
        self.G = G
        self.B = B
        self.A = A

    @classmethod
    def from_seq(cls, values):
        return cls(*values)

    def jsonable(self):
        return [self.R, self.G, self.B, self.A]


class DotnetInt3:
    def __init__(self, X: int = 0, Y: int = 0, Z: int = 0) -> None:
        self.X = X
        self.Y = Y
        self.Z = Z

    def jsonable(self):
        return self.__dict__


class DotnetBlock:
    def __init__(self, Name: str, Direction: int, Position: DotnetInt3):
        if Direction > 3:
            Direction = 0

        self.Name = Name
        self.Dir = Direction
        self.Position = Position
    
    def jsonable(self):
        return self.__dict__


class DotnetItem:
    def __init__(self, 
                 Name: str,
                Path: str,
                Position: DotnetVector3,
                Rotation: DotnetVector3 = DotnetVector3(),
                Pivot: DotnetVector3 = DotnetVector3(),
                AnimPhaseOffset: str = "",
                DifficultyColor: str = "",
                LightmapQuality: str = ""):
        self.Name = Name
        self.Path = Path
        self.Position = Position
        self.Rotation = Rotation
        self.Pivot = Pivot
        self.AnimPhaseOffset = AnimPhaseOffset
        self.DifficultyColor = DifficultyColor
        self.LightmapQuality = LightmapQuality
    
    def jsonable(self):
        return self.__dict__


class DotnetMediatrackerClip:
    def __init__(
        self, 
        Name: str, 
        Positions: list[DotnetVector3]):
            self.Name = Name
            self.Positions = Positions
    
    def jsonable(self):
        return self.__dict__


class DotnetPlaceObjectsOnMap:
    def __init__(
        self,
        MapPath: str,
        Blocks: list[DotnetBlock],
        Items: list[DotnetItem],
        ShouldOverwrite: bool = False,
        MapSuffix: str = "_modified",
        CleanBlocks: bool = True,
        CleanItems: bool = True,
        Env: str = "Stadium2020"):
            self.MapPath = MapPath
            self.Blocks = Blocks
            self.Items = Items
            self.ShouldOverwrite = ShouldOverwrite
            self.MapSuffix = MapSuffix
            self.CleanBlocks = CleanBlocks
            self.CleanItems = CleanItems
            self.Env = Env

    def jsonable(self):
        return self.__dict__


class DotnetPlaceMediatrackerClipsOnMap:
    def __init__(
        self,
        MapPath: str,
        Clips: list[DotnetItem]):
            self.MapPath = MapPath
            self.Clips = Clips

    def jsonable(self):
        return self.__dict__


class DotnetConvertItemToObj:
    def __init__(
        self,
        ItemPath: str,
        OutputDir: str,
    ):
        self.ItemPath = ItemPath
        self.OutputDir = OutputDir

    def jsonable(self):
        return self.__dict__

class ComplexEncoder(json.JSONEncoder):
    def default(self, obj):
        if hasattr(obj,'jsonable'):
            return obj.jsonable()
        else:
            return json.JSONEncoder.default(self, obj)


class ItemModel(str, Enum):
    Prefab = CUSTOM_IMPORTER_ITEM_TYPE_PREFAB
    MeshModeler = CUSTOM_IMPORTER_ITEM_TYPE_MESH_MODELER
    
class OptimizationOptions(IntFlag):
    None_ = 0
    PreferNadeoImporterStructure = 1 << 0
    AllowMerging = 1 << 1
    ProhibitInstanceSharing = 1 << 2

class ConvertFbxToGbxPayload:
    _TARGET_TO_INT = {
        ItemModel.Prefab: 0,
        ItemModel.MeshModeler: 1,
    }
    
    def __init__(
        self,
        FbxPath: str,
        MaterialLibraryPath: str,
        ItemOutputPath: str,
        IconPath: str,
        Target: ItemModel, 
        Optimization: OptimizationOptions
    ):
        self.FbxPath = FbxPath
        self.MaterialLibraryPath = MaterialLibraryPath
        self.ItemOutputPath = ItemOutputPath
        self.IconPath = IconPath
        self.Target = Target
        self.Optimization = Optimization

    def jsonable(self):
        d = dict(self.__dict__)
        d["Target"] = self._TARGET_TO_INT[ItemModel(d["Target"])]
        d["Optimization"] = int(d["Optimization"])  # works if it's an IntEnum or plain int
        return d



class ConvertAssetPayload:
    # must match the AssetType enum order in ConvertAsset.cs
    _ASSET_TYPE_TO_INT = {"BITMAP": 0, "SOUND": 1}

    def __init__(self, AssetType: str, AssetPath: str, BitmapPayload: dict | None = None,
                 SoundPayload: dict | None = None):
        self.AssetType = AssetType
        self.AssetPath = AssetPath
        self.BitmapPayload = BitmapPayload
        self.SoundPayload = SoundPayload

    def jsonable(self):
        d = dict(self.__dict__)
        d["AssetType"] = self._ASSET_TYPE_TO_INT[d["AssetType"]]
        return d


# Dotnet commands
def run_place_objects_on_map(
    map_path: str,
    blocks: list[DotnetBlock] = [],
    items: list[DotnetItem] = [],
    should_overwrite: bool = False,
    map_suffix: str = "_modified",
    clean_blocks: bool = True,
    clean_items: bool = True,
    env: str = True,
) -> DotnetExecResult:
    config_path = fix_slash(os.path.dirname(get_abs_path(map_path)))+'/map-export.json'
    with open(config_path, 'w+', encoding='utf-8') as outfile:
        json.dump(DotnetPlaceObjectsOnMap(
                map_path,
                blocks,
                items,
                should_overwrite,
                map_suffix,
                clean_blocks,
                clean_items,
                env,
        ), outfile, cls=ComplexEncoder, ensure_ascii=False, indent=4)
        outfile.close()

        res = _run_dotnet(PLACE_OBJECTS_ON_MAP, config_path)
        debug("run place objects on map: ", res.message, res.success)
        if not BLENDER_INSTANCE_IS_DEV:
            try:
                os.remove(config_path)
            except FileNotFoundError:
                pass
        return res


def run_convert_item_to_obj(
    item_path: str,
    output_dir: str,
) -> DotnetExecResult:
    config_path = fix_slash(os.path.dirname(get_abs_path(item_path)))+'/convert-item.json'
    with open(config_path, 'w+', encoding='utf-8') as outfile:
        json.dump(DotnetConvertItemToObj(item_path, output_dir), outfile, cls=ComplexEncoder, ensure_ascii=False, indent=4)
        outfile.close()

        res = _run_dotnet(CONVERT_ITEM_TO_OBJ, config_path)
        res.message = res.message.replace("SUCCESS: ", "")
        print(res)
        if not BLENDER_INSTANCE_IS_DEV:
            try:
                os.remove(config_path)
            except FileNotFoundError:
                pass
        return res


def run_get_mediatracker_clips(map_path: str) -> DotnetExecResult:
    return _run_dotnet(GET_MEDIATRACKER_CLIPS, map_path)

def run_place_mediatracker_clips_on_map(
    map_path: str,
    clips: list[DotnetMediatrackerClip] = [],
) -> DotnetExecResult:
    config_path = fix_slash(os.path.dirname(get_abs_path(map_path)))+'/mediatracker-export.json'
    with open(config_path, 'w+', encoding='utf-8') as outfile:
        json.dump(
            DotnetPlaceMediatrackerClipsOnMap(map_path, clips), 
            outfile, 
            cls=ComplexEncoder, 
            ensure_ascii=False, 
            indent=4)
        outfile.close()

        res = _run_dotnet(PLACE_MEDIATRACKER_CLIPS_ON_MAP, config_path)
        if not BLENDER_INSTANCE_IS_DEV:
            try:
                os.remove(config_path)
            except FileNotFoundError:
                pass
        return res

def _ensure_output_dir(item_output_path: str) -> None:
    # TM_GenericMapping FileUtils.ResolveRealPath throws DirectoryNotFoundException
    # for a not yet existing output folder (first export into a new folder)
    if not item_output_path:
        return
    try:
        os.makedirs(os.path.dirname(os.path.abspath(item_output_path)), exist_ok=True)
    except OSError:
        pass

def run_convert_fbx_to_gbx(
    fbx_path: str,
    material_library_path: str,
    item_output_path: str,
    icon_path: str,
    target: ItemModel,
    optimization: OptimizationOptions,
)-> DotnetExecResult:
    _ensure_output_dir(item_output_path)
    payload = ConvertFbxToGbxPayload(
        fbx_path,
        material_library_path,
        item_output_path,
        icon_path,
        target,
        optimization
    )
    text = json.dumps(payload, cls=ComplexEncoder, ensure_ascii=False)
    if (res := CONVERT_SERVERS.convert(text)) is not None:
        return res
    return _run_dotnet(CONVERT_FBX_TO_GBX, text)

def run_plan_fbx_to_gbx(
    fbx_path: str,
    material_library_path: str,
    item_output_path: str,
    icon_path: str,
    target: ItemModel,
    optimization: OptimizationOptions,
) -> DotnetExecResult:
    _ensure_output_dir(item_output_path)
    payload = ConvertFbxToGbxPayload(
        fbx_path,
        material_library_path,
        item_output_path,
        icon_path,
        target,
        optimization
    )
    res = _run_dotnet(PLAN_FBX_TO_GBX, json.dumps(payload, cls=ComplexEncoder, ensure_ascii=False))
    return res

def run_convert_asset(
    asset_type: str,
    asset_path: str,
    bitmap_payload: dict | None = None,
    sound_payload: dict | None = None,
) -> DotnetExecResult:
    payload = ConvertAssetPayload(asset_type, asset_path, bitmap_payload, sound_payload)
    return _run_dotnet(CONVERT_ASSET, json.dumps(payload, cls=ComplexEncoder, ensure_ascii=False))

def run_convert_fx_to_json(gbx_path: str, output_path: str) -> DotnetExecResult:
    """particle GBX (*.ParticleModel.Gbx / *.FxSys.Gbx) -> "tm-fx/1" json for the FX editor"""
    payload = {"GbxPath": gbx_path, "OutputPath": output_path}
    return _run_dotnet(CONVERT_FX_TO_JSON, json.dumps(payload, ensure_ascii=False))

def run_read_bitmaps(files: list[str], output_path: str) -> DotnetExecResult:
    """*.Texture.Gbx files -> json list [{"Path", "Image" (file or null), "Config" (bitmap settings), "Error"}]"""
    return _run_dotnet_with_payload_file(READ_BITMAPS, {"Files": files, "OutputPath": output_path})

def run_convert_gbx_to_gltf(gbx_path: str, material_library_path: str, glb_output_path: str, config_output_path: str, sounds_dir: str = "") -> DotnetExecResult:
    """*.Item.Gbx -> .glb + ItemConfig .json (Import panel); not converted parts are printed as "WARNING: ..." lines.
    sounds_dir: folder for sounds embedded in the item's fx (they get their own .Sound.Gbx, Sound assets). No bpy here,
    this runs in threads"""
    payload = {
        "GbxPath": gbx_path,
        "MaterialLibraryPath": material_library_path,
        "GlbOutputPath": glb_output_path,
        "ConfigOutputPath": config_output_path,
    }
    if sounds_dir:
        payload["ExtractDirectory"] = sounds_dir
    return _run_dotnet(CONVERT_GBX_TO_GLTF, json.dumps(payload, ensure_ascii=False))

def run_sync_map(payload: dict) -> DotnetExecResult:
    """mirror placements into a map (map export), payload = blendermania-dotnet SyncMapPayload; stdout = json report"""
    return _run_dotnet_with_payload_file(SYNC_MAP, payload)

def run_read_map(map_path: str, blocks: bool = False, extract_embedded_to: str = "",
                 source: dict | None = None) -> DotnetExecResult:
    """map content as json on stdout (items, manifest, embedded files, clips; blocks on request).
    extract_embedded_to: folder the embedded files are written to (zip paths kept: <folder>/Items/...)
    source: maps/export.py export_source, its placements are marked "Own" in the manifest"""
    from .Folders import map_manifests_dir
    manifests = map_manifests_dir()
    from .Functions import get_game_doc_path_items
    payload = {"MapPath": map_path, "Blocks": blocks, "ExtractEmbeddedTo": extract_embedded_to,
               "ItemsDir": get_game_doc_path_items() or "",     # embedded items the user has are not extracted
               "ManifestDir": str(manifests) if manifests else ""}
    if source:
        payload["Source"] = source
    if not blocks:
        return _run_dotnet(READ_MAP, json.dumps(payload, ensure_ascii=False))
    import tempfile
    fd, out = tempfile.mkstemp(prefix="blendermania-map-", suffix=".json")   # thousands of blocks: via a file
    os.close(fd)
    try:
        payload["OutputPath"] = out
        res = _run_dotnet(READ_MAP, json.dumps(payload, ensure_ascii=False))
        if res.success:
            with open(out, encoding="utf-8") as f:
                res.stdout = f.read()
        return res
    finally:
        try:
            os.remove(out)
        except OSError:
            pass

def run_read_item_info(entries: list[dict]) -> DotnetExecResult:
    """entries: {"Path": Item.Gbx, "IconPath": .webp or ""} -> json {"Items": [...]} on stdout (bbox, waypoint, icon)"""
    return _run_dotnet_with_payload_file(READ_ITEM_INFO, {"Items": entries})

def run_convert_part(fbx_path: str, material_library_path: str, output_directory: str, part_name: str) -> DotnetExecResult:
    """shared part fbx (+ config json next to it) -> part files in output_directory; stdout: json [{"Path", "Class"}]"""
    payload = {"FbxPath": fbx_path, "MaterialLibraryPath": material_library_path,
               "OutputDirectory": output_directory, "PartName": part_name}
    return _run_dotnet(CONVERT_PART, json.dumps(payload, ensure_ascii=False))

def _run_dotnet_with_payload_file(command: str, payload: dict) -> DotnetExecResult:
    """big payloads (thousands of placements) exceed the command line length: pass a temp file"""
    import tempfile
    fd, path = tempfile.mkstemp(prefix="blendermania-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        return _run_dotnet(command, path)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass

def _exec_result(returncode: int, out_msg: str, err_msg: str = "") -> DotnetExecResult:
    messages = out_msg + ("\n" + err_msg if len(err_msg) > 0 else "")
    if returncode == DOTNET_RETURN_CODE_SUCCESS:
        return DotnetExecResult(message=messages, success=True, stdout=out_msg, stderr=err_msg)
    messages = DOTNET_RETURN_CODES.get(returncode, "Unknown Error") + "\n" + messages
    return DotnetExecResult(message=messages, success=False, stdout=out_msg, stderr=err_msg)


# no console window, and Blender itself stays responsive while they use the cpu
BACKGROUND_PROCESS_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)


class ConvertServers:
    """converter processes that stay open during an item export (convert-server): a new process per item spends
    ~1.4 of ~1.5 s on its start. Used from the convert threads; one process converts one item at a time."""

    def __init__(self):
        self._lock = threading.Lock()
        self._idle: list[subprocess.Popen] = []
        self._all: set[subprocess.Popen] = set()
        self._open = False
        self._kills = 0

    def open(self) -> None:
        """from now on converts keep their process for the next item, until close()"""
        with self._lock:
            self._open = True

    def close(self) -> None:
        """idle processes end now, busy ones after their item"""
        with self._lock:
            self._open = False
            idle, self._idle = self._idle, []
        for proc in idle:
            self._end(proc)

    def kill(self) -> None:
        """cancelled export / Blender quits: also stops running converts"""
        with self._lock:
            self._open = False
            self._kills += 1
            procs, self._idle = list(self._all), []
        for proc in procs:
            try:
                proc.kill()
            except OSError:
                pass

    def convert(self, payload: str) -> DotnetExecResult | None:
        """None: no server available (not opened, not startable, died): the caller starts a normal process"""
        with self._lock:
            if not self._open:
                return None
            kills = self._kills
            proc = self._idle.pop() if self._idle else None
        try:
            if proc is None:
                proc = subprocess.Popen([get_blendermania_dotnet_path(), CONVERT_SERVER, "-"], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        creationflags=BACKGROUND_PROCESS_FLAGS)
                with self._lock:
                    self._all.add(proc)
            proc.stdin.write(payload.encode("utf-8") + b"\n")
            proc.stdin.flush()
            answer = json.loads(proc.stdout.readline())   # empty (process died) = ValueError
            result = _exec_result(int(answer["ExitCode"]), answer["Output"].strip())
        except (OSError, ValueError, KeyError, TypeError) as err:
            if proc is not None:
                self._end(proc, kill=True)
            if self._kills != kills:
                return _exec_result(DOTNET_RETURN_CODE_UNKNOWN_ERROR, "Cancelled")
            debug(f"convert server failed, using a normal converter process: {err}")
            return None
        with self._lock:
            if self._open:
                self._idle.append(proc)
                return result
        self._end(proc)
        return result

    def _end(self, proc: subprocess.Popen, kill: bool = False) -> None:
        with self._lock:
            self._all.discard(proc)
        try:
            proc.stdin.close()    # end of input ends the process
        except OSError:
            pass
        if kill:
            try:
                proc.kill()
            except OSError:
                pass


CONVERT_SERVERS = ConvertServers()


def _run_dotnet(command: str, payload: str) -> DotnetExecResult:
    dotnet_exe = get_blendermania_dotnet_path()

    try:
        process = subprocess.Popen(args=[
            dotnet_exe,
            command,
            payload.strip('"'),
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as err:   # exe missing / blocked by antivirus / payload too long for the command line
        msg = f"Could not start {dotnet_exe}: {err}\nReinstall the addon or the Blendermania dotnet tool (Settings)."
        return DotnetExecResult(message=msg, success=False, stdout="", stderr=msg)

    out, err = process.communicate()

    # console output is not always utf-8 (localized Windows/.NET error texts)
    out_msg = out.decode("utf-8", errors="replace").strip()
    err_msg = err.decode("utf-8", errors="replace").strip()

    return _exec_result(process.returncode, out_msg, err_msg)