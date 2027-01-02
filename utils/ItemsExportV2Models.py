from __future__ import annotations
import math
from mathutils import Euler, Quaternion

from dataclasses import dataclass, field, asdict, is_dataclass, fields
from enum import Enum, IntFlag
from typing import Any, Union, get_args, get_origin, get_type_hints

from ..utils.Dotnet import ItemModel

from ..properties.PropertyIdentifiers import CollectionProp


    
from ..properties.PlacementProperties import PlacementProperties
from ..utils.Functions import *
from ..utils.FunctionsV2 import copy_props, props_from_dict, props_to_dict
from ..utils.PatchFill import fill_to_layout
import types



# -----------------------------
# Flexible enum-like aliases
# -----------------------------
# In C#, these come from GBX.NET enums.
# Keep as str for now to avoid locking wrong value sets.
MaterialId = str
GameplayId = str
PlacementPatchGroup = str

class MaterialId(str, Enum):
    Concrete = "Concrete"
    Pavement = "Pavement"
    Grass = "Grass"
    Ice = "Ice"
    Metal = "Metal"
    Sand = "Sand"
    Dirt = "Dirt"
    Turbo_Deprecated = "Turbo_Deprecated"
    DirtRoad = "DirtRoad"
    Rubber = "Rubber"
    SlidingRubber = "SlidingRubber"
    Test = "Test"
    Rock = "Rock"
    Water = "Water"
    Wood = "Wood"
    Danger = "Danger"
    Asphalt = "Asphalt"
    WetDirtRoad = "WetDirtRoad"
    WetAsphalt = "WetAsphalt"
    WetPavement = "WetPavement"
    WetGrass = "WetGrass"
    Snow = "Snow"
    ResonantMetal = "ResonantMetal"
    GolfBall = "GolfBall"
    GolfWall = "GolfWall"
    GolfGround = "GolfGround"
    Turbo2_Deprecated = "Turbo2_Deprecated"
    Bumper_Deprecated = "Bumper_Deprecated"
    NotCollidable = "NotCollidable"
    FreeWheeling_Deprecated = "FreeWheeling_Deprecated"
    TurboRoulette_Deprecated = "TurboRoulette_Deprecated"
    WallJump = "WallJump"
    MetalTrans = "MetalTrans"
    Stone = "Stone"
    Player = "Player"
    Trunk = "Trunk"
    TechLaser = "TechLaser"
    SlidingWood = "SlidingWood"
    PlayerOnly = "PlayerOnly"
    Tech = "Tech"
    TechArmor = "TechArmor"
    TechSafe = "TechSafe"
    OffZone = "OffZone"
    Bullet = "Bullet"
    TechHook = "TechHook"
    TechGround = "TechGround"
    TechWall = "TechWall"
    TechArrow = "TechArrow"
    TechHook2 = "TechHook2"
    Forest = "Forest"
    Wheat = "Wheat"
    TechTarget = "TechTarget"
    PavementStair = "PavementStair"
    TechTeleport = "TechTeleport"
    Energy = "Energy"
    TechMagnetic = "TechMagnetic"
    TurboTechMagnetic_Deprecated = "TurboTechMagnetic_Deprecated"
    Turbo2TechMagnetic_Deprecated = "Turbo2TechMagnetic_Deprecated"
    TurboWood_Deprecated = "TurboWood_Deprecated"
    Turbo2Wood_Deprecated = "Turbo2Wood_Deprecated"
    FreeWheelingTechMagnetic_Deprecated = "FreeWheelingTechMagnetic_Deprecated"
    FreeWheelingWood_Deprecated = "FreeWheelingWood_Deprecated"
    TechSuperMagnetic = "TechSuperMagnetic"
    TechNucleus = "TechNucleus"
    TechMagneticAccel = "TechMagneticAccel"
    MetalFence = "MetalFence"
    TechGravityChange = "TechGravityChange"
    TechGravityReset = "TechGravityReset"
    RubberBand = "RubberBand"
    Gravel = "Gravel"
    Hack_NoGrip_Deprecated = "Hack_NoGrip_Deprecated"
    Bumper2_Deprecated = "Bumper2_Deprecated"
    NoSteering_Deprecated = "NoSteering_Deprecated"
    NoBrakes_Deprecated = "NoBrakes_Deprecated"
    RoadIce = "RoadIce"
    RoadSynthetic = "RoadSynthetic"
    Green = "Green"
    Plastic = "Plastic"
    Tarmac = "Tarmac"   # id 79, GBX.NET 2.5.3 (Nadeo-internal "RoadVista", 2026-12 update)
    DevDebug = "DevDebug"
    Free3 = "Free3"
    XXX_Null = "XXX_Null"
    
class LegacyGameplayId(str, Enum):
    None_ = "None"
    Turbo = "Turbo"
    Turbo2 = "Turbo2"
    TurboRoulette = "TurboRoulette"
    FreeWheeling = "FreeWheeling"
    NoGrip = "NoGrip"
    NoSteering = "NoSteering"
    ForceAcceleration = "ForceAcceleration"
    Reset = "Reset"
    SlowMotion = "SlowMotion"
    Bumper = "Bumper"
    Bumper2 = "Bumper2"
    Boost1LegacyUp = "Boost1LegacyUp"
    Fragile = "Fragile"
    Boost2LegacyUp = "Boost2LegacyUp"
    NoBrakes = "NoBrakes"
    Cruise = "Cruise"
    ReactorBoost_Oriented = "ReactorBoost_Oriented"
    ReactorBoost2_Oriented = "ReactorBoost2_Oriented"
    VehicleTransform_Reset = "VehicleTransform_Reset"
    VehicleTransform_CarSnow = "VehicleTransform_CarSnow"
    VehicleTransform_CarRally = "VehicleTransform_CarRally"
    VehicleTransform_CarDesert = "VehicleTransform_CarDesert"

class AnimEase(str, Enum):
    Constant = "Constant"
    Linear = "Linear"
    QuadIn = "QuadIn"
    QuadOut = "QuadOut"
    QuadInOut = "QuadInOut"
    # for some reason the others are not supported even though they are in gbx-net?
    # CubicIn = "CubicIn"
    # CubicOut = "CubicOut"
    # CubicInOut = "CubicInOut"
    # QuartIn = "QuartIn"
    # QuartOut = "QuartOut"
    # QuartInOut = "QuartInOut"
    # QuintIn = "QuintIn"
    # QuintOut = "QuintOut"
    # QuintInOut = "QuintInOut"
    # SineIn = "SineIn"
    # SineOut = "SineOut"
    # SineInOut = "SineInOut"
    # ExpIn = "ExpIn"
    # ExpOut = "ExpOut"
    # ExpInOut = "ExpInOut"
    # CircIn = "CircIn"
    # CircOut = "CircOut"
    # CircInOut = "CircInOut"
    # BackIn = "BackIn"
    # BackOut = "BackOut"
    # BackInOut = "BackInOut"
    # ElasticIn = "ElasticIn"
    # ElasticOut = "ElasticOut"
    # ElasticInOut = "ElasticInOut"
    # ElasticIn2 = "ElasticIn2"
    # ElasticOut2 = "ElasticOut2"
    # ElasticInOut2 = "ElasticInOut2"
    # BounceIn = "BounceIn"
    # BounceOut = "BounceOut"
    # BounceInOut = "BounceInOut"



class EWaypointType(str, Enum):
    Start = "Start"
    Checkpoint = "Checkpoint"
    Finish = "Finish"
    StartFinish = "StartFinish"

class FillAlign(str, Enum):
    Center = "Center"
    Begin = "Begin"
    End = "End"

class FillDir(str, Enum):
    U = "U"
    V = "V"
    


class EAxis(str, Enum):
    X = "X"
    Y = "Y"
    Z = "Z"


class LightType(int, Enum):
    Point = 0
    Spot = 1

class AssetType(str, Enum):
    ImgFile = "ImgFile"
    Bitmap = "Bitmap"
    GameTexture = "GameTexture"   # path inside the game data (custom materials), nothing is shipped
    Part = "Part"                 # shared part file (Items/_Blendermania/GbxAssets/ItemParts/...), see utils/SharedParts.py
    Sound = "Sound"               # .Sound.Gbx referenced by particle fx sound emitters (asset type SOUND)

class MaterialConfigType(str, Enum):
    Link = "Link"
    Custom = "Custom"
    TextureSet = "TextureSet"

class ETexAddress(str, Enum):
    Wrap = "Wrap"
    Mirror = "Mirror"
    Clamp = "Clamp"
    Border = "Border"

class EPlaneComputeMode(str, Enum):
    BoundingBoxBorder = "BoundingBoxBorder"
    BoundingBoxCenter = "BoundingBoxCenter"
    TrunkBoundingBoxCenter = "TrunkBoundingBoxCenter"
    Zero = "Zero"
    HorizontalPlaneBottom = "HorizontalPlaneBottom"

class ItemConversionOptions(IntFlag):
    None_ = 0
    MeshConfigFromObjectNames = 1 << 0
    IgnoreMeshesWithInvalidMaterials = 1 << 1
    SkipStaticItemGrouping = 1 << 2, # todo later


class MovingMeshSharingMode(str, Enum):
    """how moving groups with the same mesh but different anchors share it (C# MovingMeshSharing)"""
    Auto = "Auto"                    # only what needs no additional moving object
    KeepCollision = "KeepCollision"  # mesh attached to a carrier that keeps the collision
    NoCollision = "NoCollision"      # mesh + collision attached: not hittable



class MeshFlags(IntFlag):
    None_ = 0
    NonCollidable = 1 << 0
    Invisible = 1 << 1
    Moving = 1 << 2
    TriggerEffect = 1 << 3
    TriggerWaypoint = 1 << 4
    Socket = 1 << 5
    SingleMesh = 1 << 6  # [ItemConfig.md](http://_vscodecontentref_/1) calls this "NoMerge"
    Skip = 1 << 7

@dataclass
class Int2:
    X: int = 0
    Y: int = 0

    @staticmethod
    def from_string(value: str) -> "Int2":
        x, y = value.strip().split()
        return Int2(int(x), int(y))

    def to_string(self) -> str:
        return f"{self.X} {self.Y}"

    @staticmethod
    def from_seq(seq) -> "Int2":
        x, y = seq
        return Int2(int(x), int(y))
    
    def to_tuple(self) -> tuple:
        return (self.X, self.Y)

    
@dataclass
class Vec2:
    X: float = 0.0
    Y: float = 0.0

    @staticmethod
    def from_string(value: str) -> "Vec2":
        x, y = value.strip().split()
        return Vec2(float(x), float(y))

    def to_string(self) -> str:
        return f"{self.X:.9g} {self.Y:.9g}"

    @staticmethod
    def from_seq(seq) -> "Vec2":
        x, y = seq
        return Vec2(float(x), float(y))
    
    def to_tuple(self) -> tuple:
        return (self.X, self.Y)
    
@dataclass
class Vec3:
    X: float = 0.0
    Y: float = 0.0
    Z: float = 0.0

    @staticmethod
    def from_string(value: str) -> "Vec3":
        x, y, z = value.strip().split()
        return Vec3(float(x), float(y), float(z))

    def to_string(self) -> str:
        return f"{self.X:.9g} {self.Y:.9g} {self.Z:.9g}"

    @staticmethod
    def from_seq(seq) -> "Vec3":
        x, y, z = seq
        return Vec3(float(x), float(y), float(z))
    
    def to_tuple(self) -> tuple:
        return (self.X, self.Y, self.Z)


def quat_from_euler(vec, degrees=True, order="XYZ") -> Quaternion:
    angles = [math.radians(a) for a in vec] if degrees else list(vec)
    return Euler(angles, order).to_quaternion()


@dataclass
class Color:
    # RGB hex expected by converter docs, e.g. #FFAABB
    Hex: str = "#000000"


@dataclass
class Waypoint:
    Type: EWaypointType = EWaypointType.Checkpoint
    NoRespawn: bool = False
    DefaultGravitySpawn: Vec3 | None = field(default_factory=lambda: Vec3(0.0, -1.0, 0.0))
    TorqueX: float | None = 0.0
    TorqueDuration: int | None = 0


@dataclass
class PlacementPatchLayout:
    ItemCount: int = 0
    ItemSpacing: float = 0.0
    FillDir: FillDir = FillDir.U
    FillAlign: FillAlign = FillAlign.Center
    NormedPos: float = 0.5
    FillOffsetU: float = 0.0
    FillOffsetV: float = 0.0
    OnlyOnGroups: list[PlacementPatchGroup] | None = field(default_factory=list)
    Altitude: float = 0.0


@dataclass
class PlacementClass:
    SizeGroup: str | None = "0x0"  # effect unknown
    CompatibleGroupsIds: list[PlacementPatchGroup] | None = field(default_factory=list)
    AlwaysUp: bool = False
    AlignToInterior: bool = False
    AlignToWorldDir: bool = False
    WorldDir: Vec3 | None = None
    PatchLayouts: list[PlacementPatchLayout] | None = field(default_factory=list)
    GroupCurPatchLayouts: list[int] | None = field(default_factory=list)


@dataclass
class PlacementConfig:
    YawOnly: bool = False
    NotOnObject: bool = False
    AutoRotation: bool = False
    SwitchPivotManually: bool = False
    GhostMode: bool = True
    HasPath: bool = False
    IsFreelyAnchorable: bool = True
    CubeCenter: Vec3 | None = None
    CubeSize: float = 0.0
    GridSnapHStep: float = 0.0
    GridSnapVStep: float = 0.0
    GridSnapHOffset: float = 0.0
    GridSnapVOffset: float = 0.0
    FlyVStep: float = 0.0
    FlyVOffset: float = 0.0
    PivotSnapDistance: float = 0.0
    PivotPositions: list[Vec3] | None = field(default_factory=list)
    PivotRotations: list[Quaternion] | None = field(default_factory=list)
    MagnetPositions: list[Vec3] | None = field(default_factory=list)
    MagnetRotations: list[Vec3] | None = field(default_factory=list)
    PlacementClass: PlacementClass | None = None


@dataclass
class UvAnimConfig:
    Layer: str = "SelfIllum"
    Type: str = "TransLinear"
    Period: float = 1.0
    InputVal: str = "GameTime"
    SpeedU: float = 0.0
    SpeedV: float = 0.0
    FrameCount: int = 0
    FramesX: int = 0
    FramesY: int = 0


@dataclass
class MaterialConfig:
    Name: str = ""
    Type: MaterialConfigType | None = None   # None = converter default (Link)
    Link: str = ""
    Color: Color | None = None
    PhysicsId: MaterialId | None = None
    GameplayId: GameplayId | None = None
    BaseTexture: str | None = None
    Model: str | None = None
    ColorImage: str | None = None       # asset ids (ItemConfig.Assets) of a texture set material
    NormalImage: str | None = None
    RoughnessImage: str | None = None
    DiffuseBitmap: str | None = None
    NormalBitmap: str | None = None
    RoughnessBitmap: str | None = None
    VegetMaterialKind: int | None = None   # TextureSet.U09: 0 bark, 1 leaf cards, 2 bark variant (None = by physics)
    SelfIllumImage: str | None = None   # Custom: self illumination / energy texture (asset ids)
    EnergyImage: str | None = None
    SelfIllumScale: float | None = None
    TilingU: ETexAddress | None = None
    TilingV: ETexAddress | None = None
    UvAnims: list[UvAnimConfig] | None = None


@dataclass
class AssetConfig:
    Id: str = ""
    Path: str = ""
    Type: AssetType = AssetType.ImgFile   # ImgFile | Bitmap | GameTexture


@dataclass
class VegetTreeConfig:
    Name: str = ""
    AngleMaxRotXZDeg: float | None = None
    EnableRandomRotationY: bool | None = None
    ForceNoCollision: bool | None = None
    ImpostorAllPlanesVisible: bool | None = None
    LodDistAtFov90: float | None = None
    PlaneComputeMode: EPlaneComputeMode | None = None
    EnablePropagation: bool | None = None
    PropagationBaseColorBitmap: str | None = None
    PropagationNormalBitmap: str | None = None
    PropagationAtlasGrid: Int2 | None = None
    PropagationConeHalfAngleDeg: float | None = None
    PropagationEmissionPositions: list[Vec3] | None = None
    PropagationEmissionSpawnRadius: float | None = None
    PropagationGroundGenPointCount: int | None = None
    PropagationLeafPerSecondCount: int | None = None
    PropagationLeafSize: float | None = None
    MaxRandomScaleReductionPerInstance: float | None = None
    ReceivePSSM: bool | None = None


@dataclass
class InstanceConfig:
    # an instancing empty: node name in the fbx -> the collection it instances (defined once in InstanceCollections)
    Name: str = ""
    Collection: str = ""
    MovingGroup: str | None = None   # moving group the empty lives in
    Lods: list[int] = field(default_factory=list)
    Variant: str | None = None       # variant (ItemConfig.Variants[].Name) it belongs to, None: part of every variant


@dataclass
class InstanceCollectionConfig:
    # content of an instanced collection, defined once no matter how often it is instanced.
    # all entries are original object names: Meshes -> ItemConfig.Meshes, Lights -> ItemConfig.Lights,
    # ParticleFx -> ItemConfig.ParticleFx, Instances -> ItemConfig.Instances (nested instancing empties)
    Name: str = ""
    Meshes: list[str] = field(default_factory=list)
    Lights: list[str] = field(default_factory=list)
    ParticleFx: list[str] = field(default_factory=list)
    Instances: list[str] = field(default_factory=list)
    PartFiles: list[str] = field(default_factory=list)   # asset ids (AssetType.Part): instances reference these files



@dataclass
class LodParameters:
    MaxLodDistances: list[float] = field(default_factory=list)


@dataclass
class MeshConfig:
    Name: str = ""
    MeshFlags: MeshFlags = MeshFlags.None_
    TriggerEffect: LegacyGameplayId | None = None
    WaypointType: EWaypointType | None = None
    GameplayMainDir: Vec3 | None = None
    MovingGroup: str | None = None
    LightmapSize: float | None = None
    Lods: list[int] = field(default_factory=list)
    Variant: str | None = None       # variant (ItemConfig.Variants[].Name) it belongs to, None: part of every variant
    VegetTree: str | None = None     # ItemConfig.VegetTrees[].Name, set for meshes of a tree model


@dataclass
class LightConfig:
    Name: str = ""
    Type: LightType = LightType.Point
    Color: Color = field(default_factory=Color)
    Intensity: float = 0.0
    Distance: float = 0.0
    NightOnly: bool = False
    PointEmissionRadius: float = 0.0
    PointEmissionLength: float = 0.0
    SpotInnerAngle: float = 40.0
    SpotOuterAngle: float = 60.0
    SpotEmissionRadius: float = 0.0
    SpotEmissionLength: float = 0.0
    Advanced: AdvancedLightConfig | None = None
    Animation: LightAnimationConfig | None = None   # image strip animation; forces a full game light (CPlugLight)
    SpotLightCount: int = 1          # spot only: spots side by side in the cone (SubLightCountX), spread = SpotEmissionRadius
    Variant: str | None = None       # variant (ItemConfig.Variants[].Name) it belongs to, None: part of every variant

@dataclass
class LightAnimationConfig:
    Image: str = ""                  # asset id of an ImgFile asset (.tga/.png, power-of-two width, no alpha, bottom row)
    Timer: str = "RaceTime"          # game timer: RaceTime / GameTime / TurboRoulette
    PeriodMin: float = 1.0           # seconds per pass; each placed copy picks a random period in [min, max]
    PeriodMax: float = 1.0

@dataclass
class AdvancedLightConfig:
    LightingEnabled: bool = True
    SpecularEnabled: bool = True
    CastShadows: bool = True
    AttenuationTension: float = 0.3
    AttenuationDerivativeAtZero: float = -1.5
    AttenuationHdrRadiusCoefficient: float = 0.015625




@dataclass
class SubAnimFunc:
    Ease: AnimEase = AnimEase.Constant
    Reverse: bool = False
    Duration: int = 0  # milliseconds, uint in C#


@dataclass
class TextureAnim:
    Duration: int = 0  # milliseconds, uint in C#
    TextureID: int = 0


@dataclass
class MovingTextureConfig:
    SubTextures: int = 0
    SubTexturesPerLine: int = 0
    SubTexturesPerColumn: int = 0   # C# JsonPropertyName "SubTexturesPerColumn"
    TopToBottom: bool = False
    TextureAnims: list[TextureAnim] = field(default_factory=list)


@dataclass
class KinematicMovement:
    TransAxis: EAxis = EAxis.X
    TransMin: float = 0.0
    TransMax: float = 0.0
    RotAxis: EAxis = EAxis.X
    AngleMinDeg: float = 0.0
    AngleMaxDeg: float = 0.0
    TranslationAnims: list[SubAnimFunc] = field(default_factory=list)
    RotationAnims: list[SubAnimFunc] = field(default_factory=list)
    MovingTexture: MovingTextureConfig | None = None


@dataclass
class KinematicModelConfig:
    CastStaticShadow: bool = False
    IsKinematic: bool = True
    PeriodicSc: float = 1.0
    PeriodicScMax: float = -1.0
    Phase01: float = -1.0
    Phase01Max: float = -1.0
    TextureId: int = 0


@dataclass
class MovingGroupConfig:
    MovingGroupId: str = ""
    ParentMovingGroupId: str | None = None
    RotationAnchorNode: str | None = None
    CollisionPlaceholder: str | None = None     # "Point" / "Below": generated collision when the group has none
    KinematicMovement: KinematicMovement = field(default_factory=KinematicMovement)
    KinematicModel: KinematicModelConfig = field(default_factory=KinematicModelConfig)

@dataclass
class ScaleConfig:
    ScaleAnimationDistance: bool = True
    ScaleAnimationTime: bool = False
    ScalePivots: bool = True
    ScaleMagnets: bool = True
    ScaleLightRadius: bool = True
    ScaleLightmapSizeOverrides: bool = True

@dataclass
class VariantAttachmentConfig:
    # one per attachment slot (and variant); positions/rotations (relative to the item origin) are index-aligned
    Layout: int = 0
    Options: list[dict[str, str]] = field(default_factory=list)
    Positions: list[Vec3] = field(default_factory=list)
    Rotations: list[Vec3] = field(default_factory=list)
    Variant: str | None = None       # variant (ItemConfig.Variants[].Name) it belongs to, None: part of every variant


@dataclass
class PatchAttachmentConfig:
    # one per placement patch (and variant): edges relative to the item origin, same point count, V along the points
    Name: str | None = None
    Variant: str | None = None       # variant (ItemConfig.Variants[].Name) it belongs to, None: part of every variant
    Group: str = "Border"
    EdgeA: list[Vec3] = field(default_factory=list)
    EdgeB: list[Vec3] = field(default_factory=list)
    ProfileCurves: list[list[Vec3]] = field(default_factory=list)   # on the surface between the edges, A -> B
    Yaw: float = 90.0                # chunk 09128000 U19, rotation around up in degrees


@dataclass
class VariantConfig:
    # one per Variant collection of an item in variants mode
    Name: str = ""
    # [[key, value], ...]: a list, not a dict - the game allows duplicate keys (MatModifier=Grass, MatModifier=Dirt)
    Tags: list[list[str]] = field(default_factory=list)
    HiddenInManualCycle: bool = False


@dataclass
class ParticleFxConfig:
    # one per particle fx empty (FX package); placed at the fbx node named Name (object name, contains _FX_)
    Name: str = ""
    Variant: str | None = None       # variant (ItemConfig.Variants[].Name) it belongs to, None: part of every variant
    Fx: dict[str, Any] = field(default_factory=dict)   # tm-fx/1 document, root CPlugFxSystem (FX.api.export_fx)


@dataclass
class IconBadgeConfig:
    Enabled: bool = True
    Directory: str | None = None   # folder with replacement badge PNGs, None = the converter's built-in ones
    BadgeSize: int = 12            # px on the 64 px icon, 8-24
    Waypoint: bool = True
    Variant: bool = True
    Moving: bool = True
    Podium: bool = True
    Spectator: bool = True
    Placement: bool = True
    ParticleFx: bool = True
    Lights: bool = True
    VegetTree: bool = True
    Embedded: bool = True
    Lods: bool = True
    Effect: bool = True
    Physics: bool = True
    PhysicsIcons: list[str] | None = None   # fixed physics badge names (e.g. "Ice"), bottom first; None = chosen from the materials, [] = none
    MaxPhysics: int = 1                     # physics badges chosen from the materials, 1-4
    Ghost: bool = True
    Scale: bool = True


@dataclass
class ItemConfig:
    Version: int = 1
    Type: str = "StaticObject"
    Collection: str = "Stadium"
    AuthorName: str = ""
    Generator: str | None = None   # tool + version, part of the open mark in the item (converter ItemMark)
    Name: str | None = None
    Description: str | None = None
    Waypoint: Waypoint | None = None
    Placement: PlacementConfig | None = None
    VariantAttachments: list[VariantAttachmentConfig] = field(default_factory=list)
    PatchAttachments: list[PatchAttachmentConfig] = field(default_factory=list)
    Variants: list[VariantConfig] = field(default_factory=list)
    Scale: float = 1.0
    ScaleOptions: ScaleConfig | None = None
    DisableAutoCreateSound: bool | None = False
    MovingMeshSharing: MovingMeshSharingMode = MovingMeshSharingMode.Auto
    DiscardAttachedCollision: bool = False   # moving groups with a parent group: placeholder instead of their shape
    Materials: list[MaterialConfig] = field(default_factory=list)
    Meshes: list[MeshConfig] = field(default_factory=list)
    Lights: list[LightConfig] = field(default_factory=list)
    Instances: list[InstanceConfig] = field(default_factory=list)
    InstanceCollections: list[InstanceCollectionConfig] = field(default_factory=list)
    MovingGroups: list[MovingGroupConfig] = field(default_factory=list)
    Assets: list[AssetConfig] = field(default_factory=list)
    VegetTrees: list[VegetTreeConfig] = field(default_factory=list)
    ParticleFx: list[ParticleFxConfig] = field(default_factory=list)
    FxEmitterFolder: str | None = None   # equal emitters are saved once there (None: embedded)
    SkinFolder: str | None = None        # skins to pick in the map editor, needs FxEmitterFolder for items with fx
    LodParameters: LodParameters | None = None
    IconBadges: IconBadgeConfig | None = None
    ConversionOptions: ItemConversionOptions = ItemConversionOptions.None_



class ExportedItem:
    name:           str = ""
    name_raw:       str = ""
    r_path:         str = ""   # relative path, no extension
    item_path:      str = ""
    icon_path:      str = ""
    fbx_path:       str = ""
    material_lib_path: str = ""
    objects:        list[bpy.types.Object] = field(default_factory=list)
    collection:     bpy.types.Collection | None = None
    config:         "ItemConfig | None" = None
    game:           str = ""
    is_single_item: bool = False
    assigned_index: int = -1
    scale:          int  = 1
    target_type:    ItemModel = ItemModel.Prefab
    for_plan:       bool = False               # config for "Analyze Lightmap Groups", nothing is converted
    folder_links:   bool = True                # far asset refs through folder links (AssetFolderLinks)
    origin:         tuple = (0.0, 0.0, 0.0)   # world position the export moved to 0,0,0 (item origin)
    part_files:     "dict[str, list[str]] | None" = None   # shared parts: config collection name -> part files (abs)
    part_plan:      "object | None" = None                  # shared parts: SharedParts.PartPlan of the item
    part_work:      "dict | None" = None                    # shared parts: config collection name -> (PartSource, work fbx)

# -----------------------------
# JSON-ready conversion helpers
# -----------------------------
def _encode(value: Any) -> Any:
    if isinstance(value, Vec3):
        return value.to_string()
    if isinstance(value, Quaternion):  # mathutils order is (w, x, y, z); C# Quaternion fields are X, Y, Z, W
        return {"X": value.x, "Y": value.y, "Z": value.z, "W": value.w}
    if is_dataclass(value) and not isinstance(value, type):
        # shallow field walk, so nested Vec3/enums reach _encode themselves
        return {f.name: _encode(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, IntFlag):
        if type(value) is MeshFlags:
            if value == MeshFlags.None_:
                return "None"
            names = [flag.name for flag in MeshFlags if flag != MeshFlags.None_ and (value & flag)]
            return ", ".join(names)
        return int(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (list, tuple)):
        return [_encode(v) for v in value]
    if isinstance(value, dict):
        return {k: _encode(v) for k, v in value.items()}
    return value


def _drop_nones(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _drop_nones(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_drop_nones(v) for v in obj]
    return obj


def item_config_to_dict(item: ItemConfig, drop_none: bool = True) -> dict[str, Any]:
    data = _encode(item)

    # Match docs: omit these sections when not configured.
    if item.Waypoint is None:
        data.pop("Waypoint", None)
    if item.Placement is None:
        data.pop("Placement", None)
    if item.LodParameters is None:
        data.pop("LodParameters", None)
    if not item.Variants:
        data.pop("Variants", None)
    if not item.Assets:
        data.pop("Assets", None)
    if not item.VegetTrees:
        data.pop("VegetTrees", None)
    if not item.ParticleFx:
        data.pop("ParticleFx", None)

    return _drop_nones(data) if drop_none else data


def _is_optional(tp: Any) -> bool:
    return (
        get_origin(tp) in (Union, types.UnionType)
        and type(None) in get_args(tp)
    )


def _decode_mesh_flags(value: Any) -> MeshFlags:
    if isinstance(value, int):  # tolerate raw ints
        return MeshFlags(value)
    if value in ("None", ""):
        return MeshFlags.None_
    result = MeshFlags.None_
    for name in value.split(", "):
        result |= MeshFlags[name.strip()]
    return result


def _decode(tp: Any, value: Any, exact_nones: bool = False) -> Any:
    if value is None or tp is Any:
        return value

    origin = get_origin(tp)
    args = get_args(tp)

    if origin in (Union, types.UnionType):
        for arg in args:
            if arg is type(None):
                continue
            try:
                return _decode(arg, value, exact_nones)
            except (TypeError, ValueError, KeyError, AttributeError):
                continue
        raise ValueError(f"Cannot decode {value!r} as {tp}")

    if origin in (list, set, frozenset):
        item_tp = args[0] if args else Any
        return origin(_decode(item_tp, v, exact_nones) for v in value)
    if origin is tuple:
        if len(args) == 2 and args[1] is Ellipsis:
            return tuple(_decode(args[0], v, exact_nones) for v in value)
        return tuple(_decode(t, v, exact_nones) for t, v in zip(args, value))
    if origin is dict:
        key_tp, val_tp = args if args else (Any, Any)
        return {
            _decode(key_tp, k, exact_nones): _decode(val_tp, v, exact_nones)
            for k, v in value.items()
        }

    if isinstance(tp, type):
        if tp is Vec3:  # before generic dataclass
            if isinstance(value, str):
                return Vec3.from_string(value)
            if isinstance(value, dict):  # tolerate {"X":..,"Y":..,"Z":..}
                return Vec3(float(value.get("X", 0.0)),
                            float(value.get("Y", 0.0)),
                            float(value.get("Z", 0.0)))
            if isinstance(value, (list, tuple)):
                return Vec3.from_seq(value)
            raise ValueError(f"Cannot decode {value!r} as Vec3")
        if is_dataclass(tp):
            hints = get_type_hints(tp)
            kwargs = {}
            for f in fields(tp):
                if not f.init:
                    continue
                if f.name in value:
                    kwargs[f.name] = _decode(hints[f.name], value[f.name], exact_nones)
                elif exact_nones and _is_optional(hints[f.name]):
                    kwargs[f.name] = None  # was dropped by _drop_nones
            return tp(**kwargs)
        if tp is Quaternion:
            return Quaternion((float(value.get("W", 1.0)), float(value.get("X", 0.0)),
                               float(value.get("Y", 0.0)), float(value.get("Z", 0.0))))
        if tp is MeshFlags:  # before generic IntFlag
            return _decode_mesh_flags(value)
        if issubclass(tp, IntFlag):  # before generic Enum
            return tp(int(value))
        if issubclass(tp, Enum):
            return tp(value)

    return value


def item_config_from_dict(data: dict[str, Any], exact_nones: bool = False) -> ItemConfig:
    return _decode(ItemConfig, data, exact_nones)

def add_or_update_itemconfig_placement_template(name: str, placement: PlacementProperties) -> None:
    templates = bpy.context.scene.tm_props_cfg_placement_templates
    template = templates.get(name) or templates.add()
    template.name = name
    copy_props(placement, template.config)

def remove_itemconfig_placement_template(template_name: str) -> None:
    templates = bpy.context.scene.tm_props_cfg_placement_templates

    for i, template in enumerate(templates):
        if template.name == template_name:
            templates.remove(i)
            break

def load_itemconfig_placement_template(placement: PlacementProperties, template_name: str) -> None:
    if placement is None:
        return
    cfg = get_item_placement_template(template_name)
    if cfg is None:
        return
    copy_props(cfg, placement)
  

def placement_class_from_properties(placement_props: PlacementProperties) -> PlacementClass:
    """attachment configuration (placement class) of placement properties"""
    pc = PlacementClass()
    pc.SizeGroup = str(placement_props.ST_sizeGroup)
    pc.AlwaysUp = bool(placement_props.CB_alwaysUp)
    pc.AlignToInterior = bool(placement_props.CB_alignToInterior)
    pc.AlignToWorldDir = bool(placement_props.CB_alignToWorldDir)
    world_dir = placement_props.PT_worldDir
    pc.WorldDir = Vec3.from_seq(world_dir)
    pc.CompatibleGroupsIds = [
            str(g.name) 
            for g in placement_props.LI_compatibleGroups
        ]
    pc.PatchLayouts = []
    for plp in placement_props.LI_patchLayouts:
        patchLayout = fill_to_layout(plp, PlacementPatchLayout())
        patchLayout.OnlyOnGroups = [g.name for g in plp.validForGroups]

        pc.PatchLayouts.append(patchLayout)
    return pc


def get_placement_config_from_properties(placement_props: PlacementProperties) -> PlacementConfig:
    
    pivots = placement_props.LI_pivots
    

    use_simple_ui       = placement_props.LI_simpleOrAdvanced.upper() == "SIMPLE"
    
    placement = PlacementConfig()
    placement.GridSnapHStep = float(placement_props.NU_gridX if not use_simple_ui else placement_props.LI_simpleGridXY)
    placement.GridSnapVStep = float(placement_props.NU_gridY if not use_simple_ui else placement_props.LI_simpleGridZ)
    placement.FlyVStep = float(placement_props.NU_leviY if not use_simple_ui else placement_props.LI_simpleGridZ)
    placement.AutoRotation = bool(placement_props.CB_autoRot)
    placement.NotOnObject = bool(placement_props.CB_notOnItem)
    placement.GhostMode = bool(placement_props.CB_ghostMode)
    placement.HasPath = bool(placement_props.CB_hasPath)
    placement.IsFreelyAnchorable = not bool(placement_props.CB_attachment_placement_only)

    if(use_simple_ui):
        return placement # early out, other properties cannot be configured in simple mode
    
    placement.YawOnly = bool(placement_props.CB_oneAxisRot)
    placement.SwitchPivotManually = bool(placement_props.CB_pivotSwitch)
    placement.GridSnapHOffset = float(placement_props.NU_gridXoffset)
    placement.GridSnapVOffset = float(placement_props.NU_gridYoffset)
    placement.FlyVOffset = float(placement_props.NU_leviYoffset)   # vertical levitation offset (↕), not the horizontal one
    placement.PivotSnapDistance = float(placement_props.NU_pivotSnapDis)
    placement.CubeSize = float(placement_props.NU_cubeSize)
    placement.CubeCenter = Vec3.from_seq(placement_props.PT_cubeCenter)

    placement.PivotPositions = [
        Vec3.from_seq(p.FV_position)
        for p in pivots
    ]
    placement.PivotRotations = [
        quat_from_euler(p.FV_rotation, degrees=False, order="XYZ")
        for p in pivots
    ]
    placement.MagnetPositions = [
        Vec3.from_seq(m.FV_position)
        for m in placement_props.LI_magnets
    ]
    placement.MagnetRotations = [
        Vec3.from_seq(math.degrees(v) for v in m.FV_rotation)
        for m in placement_props.LI_magnets
    ]

    if bool(placement_props.CB_attachmentConfiguration):
        placement.PlacementClass = placement_class_from_properties(placement_props)

    return placement

def generate_placement_config(collection: bpy.types.Collection) -> PlacementConfig:
    tm_props        = get_global_props()

    force_export_override = tm_props.CB_cfg_ignore_assigned_templates

    collection_cfg = getattr(collection,CollectionProp.CONFIG)
    placement_ref = collection_cfg.placement

    if force_export_override or placement_ref.mode == "INHERIT":
        export_cfg = tm_props.PT_cfg_export_config
        placement_ref = export_cfg.placement

    placement = placement_ref.placement
    if placement_ref.mode == "TEMPLATE":
        selected_template = placement_ref.template_name
        template_placement = get_item_placement_template(selected_template)
        placement = template_placement if template_placement is not None else placement

    return get_placement_config_from_properties(placement)

TEMPLATE_SOURCE_BLEND = 'BLEND'
TEMPLATE_SOURCE_LOCAL = 'LOCAL'
LOCAL_TEMPLATE_SUFFIX = " (local)"

def list_placement_templates() -> list[tuple[str, str, Any]]:
    """All selectable placement templates as (id, source, template).
    Blend-embedded templates (scene) keep their plain name; local ones (window manager, loaded from the local template folder)
    are skipped when identical to the blend one and get a ' (local)' suffix when their content differs."""
    result = []
    blend_by_name = {}
    for t in bpy.context.scene.tm_props_cfg_placement_templates:
        result.append((t.name, TEMPLATE_SOURCE_BLEND, t))
        blend_by_name[t.name] = t

    for t in bpy.context.window_manager.tm_local_placement_templates:
        blend_t = blend_by_name.get(t.name)
        if blend_t is None:
            result.append((t.name, TEMPLATE_SOURCE_LOCAL, t))
        elif props_to_dict(blend_t.config) != props_to_dict(t.config):
            result.append((t.name + LOCAL_TEMPLATE_SUFFIX, TEMPLATE_SOURCE_LOCAL, t))
    return result

def find_placement_template(template_id: str):
    """(source, template) for a template id from list_placement_templates(), or (None, None)"""
    for tid, source, template in list_placement_templates():
        if tid == template_id:
            return source, template
    return None, None

def get_item_placement_template(name: str) -> PlacementProperties | None:
    _, template = find_placement_template(name)
    return template.config if template is not None else None

def _placement_refs():
    """(owner label, PlacementPropertiesRef) of the export panel default and every collection's item config"""
    tm_props = get_global_props()
    export_cfg = getattr(tm_props, "PT_cfg_export_config", None)
    if export_cfg is not None:
        yield "Export default", export_cfg.placement
    for col in bpy.data.collections:
        cfg = getattr(col, CollectionProp.CONFIG, None)
        if cfg is not None:
            yield col.name, cfg.placement

def referenced_placement_template_names() -> set[str]:
    """template names assigned by name (mode Template) anywhere in this blend file"""
    return {ref.template_name for _o, ref in _placement_refs() if ref.mode == "TEMPLATE" and ref.template_name}

def embed_local_placement_templates() -> None:
    """before saving: copy the templates that are ASSIGNED by name and only exist locally into the blend file,
    so the file exports the same on every machine. Unused local templates stay local, existing blend templates
    are never changed here (see update_blend_placement_template)."""
    templates = bpy.context.scene.tm_props_cfg_placement_templates
    for name in sorted(referenced_placement_template_names()):
        if name in templates:
            continue
        source, template = find_placement_template(name)
        if source == TEMPLATE_SOURCE_LOCAL:
            embedded = templates.add()
            embedded.name = name                      # "X (local)" keeps its id: assignments stay valid
            props_from_dict(embedded.config, props_to_dict(template.config))

def update_blend_placement_template(name: str) -> bool:
    """overwrite the blend copy ``name`` with the local template of the same name"""
    templates = bpy.context.scene.tm_props_cfg_placement_templates
    blend_t = templates.get(name)
    local_t = bpy.context.window_manager.tm_local_placement_templates.get(name)
    if blend_t is None or local_t is None:
        return False
    copy_props(local_t.config, blend_t.config)
    return True

def remove_unused_blend_placement_templates() -> list[str]:
    """remove blend templates no item (or the export default) uses by name; returns the removed names"""
    used = referenced_placement_template_names()
    templates = bpy.context.scene.tm_props_cfg_placement_templates
    removed = [t.name for t in templates if t.name not in used]
    for name in removed:
        templates.remove(templates.find(name))
    return removed

def migrate_placement_template_refs() -> int:
    """fill template_name from the legacy dynamic enum (stored as an index; blend templates came first, in the
    same order, so the index still resolves to the right blend template). Only refs in Template mode."""
    n = 0
    for _owner, ref in _placement_refs():
        if ref.template_name or ref.mode != "TEMPLATE":
            continue
        try:
            legacy = ref.template
        except Exception:
            continue
        if legacy and find_placement_template(legacy)[1] is not None:
            ref.template_name = legacy
            n += 1
    return n
