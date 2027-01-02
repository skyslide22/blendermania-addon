import math

import bpy
from bpy.props import *

from ..properties.ItemPlanProperties import FbxGbxPlanProperties
from ..properties.ItemConfigProperties import ItemConfigProperties
from ..properties.AttachmentProperties import AttachmentProperties, AttachmentSlotsProperties
from ..properties.VariantProperties import VariantProperties
from ..properties.VegetTreeProperties import VegetTreeProperties
from .Functions import has_infix, has_prefix, apply_collection_type, set_name_prefix, toggle_infix
from .PropertyFunctions import enum_items, subscribe_to_msgbus
from .PropertyIdentifiers import CollectionProp
from ..utils.Constants import *
from ..utils.CollectionTypes import (
    COLLECTION_TYPE_ENUM_ITEMS, ITEM_MODE_ENUM_ITEMS, ITEM_MODE_SINGLE, TYPES_WITH_INFIX, TYPES_WITH_TOGGLE, all_infixes,
)
from ..utils.IconBadges import CUSTOM_BADGE, get_custom_badge_names
from ..utils.FunctionsV2 import SCALE_RE, build_scale_token, get_active_item_collection, get_item_collection_objects, get_item_moving_groups, parse_scale_from_name
from ..utils.ItemsExportV2Models import EAxis, AnimEase, ItemConfig

_sorting = False

def _sort_lods(self, context):
    global _sorting
    if _sorting: return
    lods = self.id_data.tm_lods
    values = [l.distance for l in lods]
    if values == sorted(values): return
    _sorting = True
    try:
        for l, v in zip(lods, sorted(values)):
            l.distance = v
    finally:
        _sorting = False

        
class TM_LodDistanceProperties(bpy.types.PropertyGroup):
    distance: FloatProperty(name="Distance", default=64.0, min=0.0, step=100, update=_sort_lods)

def _on_moving_texture_update(self, context):
    from ..utils.MovingTexturePreview import refresh
    refresh()

class TM_TextureAnimProperties(bpy.types.PropertyGroup):
    duration: IntProperty(name="Duration", subtype='UNSIGNED', default=1000, min=0, step=100, update=_on_moving_texture_update)
    textureIndex: IntProperty(name="Texture ID",subtype='UNSIGNED', default=0, min=0, update=_on_moving_texture_update)

class TM_SubAnimProperties(bpy.types.PropertyGroup):
    reverse: BoolProperty(name="Reverse", default=False, description="Play this segment from max to min")
    duration: IntProperty(name="Duration", description="Duration of this segment in milliseconds",
                          subtype='UNSIGNED', default=1000, min=0, step=100)
    ease: EnumProperty(
        name="Ease",
        description="Easing function for the animation",
        items=enum_items(AnimEase),
        default=AnimEase.Constant.value)

class ScaleValueItem(bpy.types.PropertyGroup):
    value: FloatProperty(
        name="Scale (%)", default=100.0, min=0.0000, soft_max=200.0, step=100, precision=1,
        update=lambda self, ctx: apply_scale_to_name(self.id_data),  # id_data = Collection
    )


def _icon_for_tag(tag):
    return 'OUTLINER_COLLECTION' if tag == 'NONE' else f"COLLECTION_{tag}"

WAYPOINT_ENUM_ITEMS = [
    (name, name, f"Mark collection as {name}", _icon_for_tag(WAYPOINTS[name]), i)
    for i, name in enumerate(WAYPOINT_ORDER)
]
AXIS_ENUM_ITEMS = [
    ('X', 'X', "X Axis", 'NONE', 0),
    ('Y', 'Y', "Y Axis", 'NONE', 1),
    ('Z', 'Z', "Z Axis", 'NONE', 2),
]

ICON_PHYSICS_MODE_ENUM_ITEMS = [
    ('AUTO',  'Auto',  "The converter picks the badge of the most special surface of the item's materials"),
    ('FIXED', 'Fixed', "Always draw the chosen physics badges (up to 4, stacked up the left edge)"),
]

# badge names of the converter (IconBadgeRenderer.PhysicsBadges, file physics_<name>.png), highest priority first
ICON_PHYSICS_BADGE_ENUM_ITEMS = [
    ('NONE',              'None',           "No badge in this slot"),
    ('TechSuperMagnetic', 'Super Magnetic', "TechSuperMagnetic"),
    ('TechMagnetic',      'Magnetic',       "TechMagnetic, TechMagneticAccel"),
    ('Ice',               'Ice',            "Ice, RoadIce"),
    ('Water',             'Water',          "Water"),
    ('Wood',              'Wood',           "Wood, SlidingWood"),
    ('Dirt',              'Dirt',           "Dirt, DirtRoad, WetDirtRoad"),
    ('Grass',             'Grass',          "Green: drivable grass (PlatformGrass, CustomGrass)"),
    ('Plastic',           'Plastic',        "Plastic"),
    ('Tarmac',            'Tarmac',         "Tarmac"),
    ('Asphalt',           'Asphalt',        "Asphalt (RoadTech, PlatformTech), WetAsphalt, RoadSynthetic"),
    ('Concrete',          'Concrete',       "Concrete, Pavement, WetPavement, PavementStair, Rock, Stone"),
    ('Snow',              'Snow',           "Snow"),
    ('Sand',              'Sand',           "Sand"),
    ('GrassPenalty',      'Penalty Grass',  "Grass, WetGrass: the slow grass (Penalty, deco hills)"),
    (CUSTOM_BADGE,        'Custom',         "Your own physics_<name>.png from the badge folder (icon badge settings)"),   # saved by index: keep last
]

def _search_custom_badges(self, context, edit_text) -> list[str]:
    text = edit_text.lower()
    return [name for name in get_custom_badge_names({item[0] for item in ICON_PHYSICS_BADGE_ENUM_ITEMS}) if text in name.lower()]

SCALE_MODE_ENUM_ITEMS = [
    ('LINEAR', 'Linear', "Linear scaling"),
    ('VALUES', 'Values', "Scaling based on values"),
]

def _type_from_name(name):
    for type_def in TYPES_WITH_INFIX:
        if any(has_infix(name, infix) for infix in all_infixes(type_def)):
            return type_def.id
    return COLLECTION_TYPE_DEFAULT

def _apply_type_to_name(col, type_id):
    """remove all type infixes from the name, add the one of type_id"""
    for type_def in TYPES_WITH_INFIX:
        for infix in all_infixes(type_def):
            if has_infix(col.name, infix):
                toggle_infix(col, infix)
    for type_def in TYPES_WITH_INFIX:
        if type_def.id == type_id:
            toggle_infix(col, type_def.infix)

def _type_toggle_getter(type_id):
    return lambda self: getattr(self, CollectionProp.COLLECTION_TYPE) == type_id

def _type_toggle_setter(type_id):
    def _set(self, value):
        current = getattr(self, CollectionProp.COLLECTION_TYPE)
        if value:
            setattr(self, CollectionProp.COLLECTION_TYPE, type_id)
        elif current == type_id:
            setattr(self, CollectionProp.COLLECTION_TYPE, COLLECTION_TYPE_DEFAULT)
    return _set

def register_collection_properties():

    bpy.types.Collection.tm_itemxml_template = StringProperty(
        name="Item XML Template", 
        default=""
    )

    setattr(bpy.types.Collection, CollectionProp.CONFIG, PointerProperty(
        name="Item Config",
        description="Item configuration for the collection",
        type=ItemConfigProperties
    ))

    setattr(bpy.types.Collection, CollectionProp.NO_RESPAWN, BoolProperty(
        name="No Respawn",
        description="Indicates if the waypoint should not respawn",
        default=False
    ))

    setattr(bpy.types.Collection, CollectionProp.WAYPOINT_TYPE, EnumProperty(
        name="Waypoint",
        description="Type of the waypoint",
        items=WAYPOINT_ENUM_ITEMS,
        default=WAYPOINT_NAME_NONE,
        update=_update_waypoint
    ))
    setattr(bpy.types.Collection, CollectionProp.COLLECTION_TYPE, EnumProperty(
        name="Collection Type",
        description="Type of the collection",
        items=COLLECTION_TYPE_ENUM_ITEMS,
        default=COLLECTION_TYPE_DEFAULT,
        update=_update_collection_type
    ))
    # toggle buttons, one per type of the registry: enabling sets the type, disabling falls back to Default
    for type_def in TYPES_WITH_TOGGLE:
        setattr(bpy.types.Collection, type_def.toggle_prop, BoolProperty(
            name=type_def.label,
            description=f"Collection type is {type_def.label}: {type_def.description}",
            get=_type_toggle_getter(type_def.id),
            set=_type_toggle_setter(type_def.id),
        ))
    setattr(bpy.types.Collection, CollectionProp.ATTACHMENT, PointerProperty(
        name="Attachment",
        description="Attachment definition (layout and options)",
        type=AttachmentProperties
    ))
    setattr(bpy.types.Collection, CollectionProp.ATTACHMENT_SLOTS, PointerProperty(
        name="Attachments",
        description="Variant and patch attachments of the item / variant",
        type=AttachmentSlotsProperties
    ))
    setattr(bpy.types.Collection, CollectionProp.VARIANT, PointerProperty(
        name="Variant",
        description="Variant definition (tags and options)",
        type=VariantProperties
    ))
    setattr(bpy.types.Collection, CollectionProp.VEGET_TREE, PointerProperty(
        name="Veget Tree",
        description="Veget tree definition of a tree model",
        type=VegetTreeProperties
    ))
    setattr(bpy.types.Collection, CollectionProp.ITEM_MODE, EnumProperty(
        name="Item Mode",
        description="Single model, or an item made of variants (variant collections directly inside the item)",
        items=ITEM_MODE_ENUM_ITEMS,
        default=ITEM_MODE_SINGLE,
    ))

    setattr(bpy.types.Collection, CollectionProp.EXPORT_NAME, StringProperty(
        name="Export Name",
        description="Name of the folder / Item.Gbx in Items. Empty: the collection name. Several collections can have the "
                    "same export name (in different folders), collection names are unique in Blender",
        default="",
    ))

    setattr(bpy.types.Collection, CollectionProp.ITEM_GBX_PATH, StringProperty(
        name="Exported Item",
        description="Item.Gbx of the last successful export of this item, relative to the Items folder (used by map export)",
        default="",
    ))
    setattr(bpy.types.Collection, CollectionProp.ITEM_ORIGIN, FloatVectorProperty(
        name="Exported Origin",
        description="World position the last export used as the item origin (used by map export)",
        size=3, default=(0.0, 0.0, 0.0), subtype="TRANSLATION",
    ))

    setattr(bpy.types.Collection, CollectionProp.LODS, CollectionProperty(
        name="LODs",
        description="LOD distance settings for the collection",
        type=TM_LodDistanceProperties
    ))

    setattr(bpy.types.Collection, CollectionProp.IGNORE, BoolProperty(
        name="Ignore Collection",
        description="Indicates if the collection should be ignored",
        default=False,
        update=_update_ignore
    ))

    setattr(bpy.types.Collection, CollectionProp.TORQUE_X, FloatProperty(
        name="TorqueX",
        description="Torque around the X axis",
        default=0.0,
    ))
    setattr(bpy.types.Collection, CollectionProp.TORQUE_DURATION, IntProperty(
        name="Torque Duration (ms)",
        description="Duration of the torque effect",
        default=0,
        min=0,
    ))
    setattr(bpy.types.Collection, CollectionProp.DEFAULT_GRAVITY_SPAWN, FloatVectorProperty(
        name="Default Gravity Spawn", 
        description="Default gravity spawn",
        size=3,
        default=(0.0, 0.0, -1.0)   # Blender space (the converter maps it to TM (0,-1,0)); was (0,1,0) = TM (0,0,-1)
    ))

    # moving group
    setattr(bpy.types.Collection, CollectionProp.MOVING_ANCHOR, PointerProperty(
        name="Moving Anchor", 
        description="Moving anchor round which is rotated in the animation",
        type=bpy.types.Object,
        poll=_anchor_poll,
    ))
    setattr(bpy.types.Collection, CollectionProp.RELATIVE_MOVING_GROUP, PointerProperty(
        name="Attached to Moving Group",
        description="Animations are attached to this moving group, so they are relative to it",
        type=bpy.types.Collection,
        poll=_moving_group_poll,
    ))


    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_CAST_SHADOW, BoolProperty(
        name="Cast Shadow",
        description="Indicates if the kinematic object should cast shadows",
        default=False
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_IS_KINEMATIC, BoolProperty(
        name="Is Kinematic",
        description="Indicates if the object is kinematic",
        default=True
    ))

    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_PERIODIC_SC, FloatProperty(
        name="Periodic SC",
        description="Periodic SC value for the kinematic object",
        default=1.0
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_PERIODIC_SC_MAX, FloatProperty(
        name="Periodic SC Max",
        description="Maximum Periodic SC value for the kinematic object",
        default=-1.0
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_PHASE_01, FloatProperty(
        name="Phase 01",
        description="Phase 01 value for the kinematic object",
        default=-1.0
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_PHASE_01_MAX, FloatProperty(
        name="Phase 01 Max",
        description="Maximum Phase 01 value for the kinematic object",
        default=-1.0
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_TEXTURE_ID, IntProperty(
        name="Texture ID",
        description="Texture ID for the kinematic object",
        subtype='UNSIGNED',
        default=0,
        min=0
    ))

    # moving params
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_HAS_TRANSLATION, BoolProperty(
        name="Translation",
        description="Export the translation animation. Off: the item gets the default translation (none)",
        default=True,
        update=_on_moving_texture_update,
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_HAS_ROTATION, BoolProperty(
        name="Rotation",
        description="Export the rotation animation. Off: the item gets the default rotation (none)",
        default=True,
        update=_on_moving_texture_update,
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_TRANS_AXIS, EnumProperty(
        name="Translation Axis",
        description="Axis of translation for the kinematic object",
        items=AXIS_ENUM_ITEMS,
        default=EAxis.X
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_TRANS_MIN, FloatProperty(
        name="Translation Min",
        description="Start translation value for the kinematic object",
        default=0.0,
        step=100,
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_TRANS_MAX, FloatProperty(
        name="Translation Max",
        description="End translation value for the kinematic object",
        default=0.0,
        step=100,
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_ROT_AXIS, EnumProperty(
        name="Rotation Axis",
        description="Axis of rotation for the kinematic object",
        items=AXIS_ENUM_ITEMS,
        default=EAxis.X
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_ROT_MIN, FloatProperty(
        name="Angle Min",
        description="Start rotation angle for the kinematic object",
        subtype='ANGLE',
        default=0.0,
        step=100,
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_ROT_MAX, FloatProperty(
        name="Angle Max",
        description="End rotation angle for the kinematic object",
        subtype='ANGLE',
        default=0.0,
        step=100,
    ))

    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_TRANS_ANIMS, CollectionProperty(
        name="Translation Animations",
        description="Animation settings for the translation of the kinematic object",
        type=TM_SubAnimProperties
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_ROT_ANIMS, CollectionProperty(
        name="Rotation Animations",
        description="Animation settings for the rotation of the kinematic object",
        type=TM_SubAnimProperties
    ))


    # Flipbook Texture Animation (config/identifiers keep the old name MovingTexture)
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_HAS_MOVING_TEXTURE, BoolProperty(
        name="Flipbook Texture Animation",
        description="The meshes of this moving group show one cell (sub-texture) of an atlas texture at a time and switch cells over time",
        default=False,
        update=_on_moving_texture_update,
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_MOVING_TEXTURE_NUM, IntProperty(
        name="Num Textures",
        description="Not used any more (kept for old files): the export writes Textures Per Line x Textures Per Column",
        subtype='UNSIGNED',
        default=8,
        min=0,
        update=_on_moving_texture_update,
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_MOVING_TEXTURE_PER_LINE, IntProperty(
        name="Textures Per Line",
        description="Number of atlas cells per line (row) of the flipbook texture",
        subtype='UNSIGNED',
        default=1,
        min=1,
        update=_on_moving_texture_update,
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_MOVING_TEXTURE_PER_COLUMN, IntProperty(
        name="Textures Per Column",
        description="Number of atlas cells per column (= rows) of the flipbook texture",
        subtype='UNSIGNED',
        default=8,
        min=1,
        update=_on_moving_texture_update,
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_MOVING_TEXTURE_TOP_TO_BOTTOM, BoolProperty(
        name="Top to Bottom",
        description="The flipbook atlas cells are counted from the top row down",
        default=False,
        update=_on_moving_texture_update,
    ))
    setattr(bpy.types.Collection, CollectionProp.KINEMATIC_MOVING_TEXTURE_ANIMS, CollectionProperty(
        name="Flipbook Steps",
        description="Steps of the flipbook texture animation: atlas cell (Texture Id) and how long it is shown",
        type=TM_TextureAnimProperties
    ))

    setattr(bpy.types.Collection, CollectionProp.ANALYZED_FBXGBX_PLAN, PointerProperty(
        name="Analyzed FBXGBX Plan",
        description="Analyzed FBXGBX plan for the collection",
        type=FbxGbxPlanProperties
    ))

    setattr(bpy.types.Collection, CollectionProp.SCALE_ITEM, BoolProperty(
        name="Scale Item", default=False, update=_on_scale_prop_update))
    setattr(bpy.types.Collection, CollectionProp.SCALE_MODE, EnumProperty(
        name="Scale Mode", items=SCALE_MODE_ENUM_ITEMS, default='LINEAR',
        update=_on_scale_prop_update))
    setattr(bpy.types.Collection, CollectionProp.SCALE_FROM, IntProperty(
        name="Scale From", subtype='UNSIGNED', default=10, min=1, soft_min=1, soft_max=10, step=1,
        update=_on_scale_prop_update))
    setattr(bpy.types.Collection, CollectionProp.SCALE_TO, IntProperty(
        name="Scale To", subtype='UNSIGNED', default=1, min=1, soft_min=1, soft_max=10, step = 1,
        update=_on_scale_prop_update))
    setattr(bpy.types.Collection, CollectionProp.SCALE_FACTOR, IntProperty(
        name="Scale Factor", subtype='UNSIGNED', default=10, soft_min=1, soft_max=10, min=1, step = 1,
        update=_on_scale_prop_update))
    setattr(bpy.types.Collection, CollectionProp.SCALE_VALUES, CollectionProperty(
        name="Scale Values", type=ScaleValueItem))
    setattr(bpy.types.Collection, CollectionProp.SCALE_SELECTED_VALUE, IntProperty(
        name="Scale Selected Value", subtype='UNSIGNED', default=0,))


    setattr(bpy.types.Collection, CollectionProp.SCALE_PIVOTS, BoolProperty(
        name="Scale Pivots", default=True))
    setattr(bpy.types.Collection, CollectionProp.SCALE_MAGNETS, BoolProperty(
        name="Scale Magnets", default=True))
    setattr(bpy.types.Collection, CollectionProp.SCALE_LIGHT_DISTANCE, BoolProperty(
        name="Scale Light Distance", default=True))
    setattr(bpy.types.Collection, CollectionProp.SCALE_ANIMATION_DISTANCE, BoolProperty(
        name="Scale Animation Distance", default=True))
    setattr(bpy.types.Collection, CollectionProp.SCALE_ANIMATION_TIME, BoolProperty(
        name="Scale Animation Time", default=False))
    setattr(bpy.types.Collection, CollectionProp.SCALE_LIGHTMAP_SIZE, BoolProperty(
        name="Scale Lightmap Size", default=True))

    setattr(bpy.types.Collection, CollectionProp.ICON_PHYSICS_MODE, EnumProperty(
        name="Physics Badge", items=ICON_PHYSICS_MODE_ENUM_ITEMS, default='AUTO',
        description="How the physics badge (bottom-left of the icon) is chosen"))
    for i, (prop, default) in enumerate(((CollectionProp.ICON_PHYSICS_BADGE_1, 'Ice'), (CollectionProp.ICON_PHYSICS_BADGE_2, 'NONE'),
                                         (CollectionProp.ICON_PHYSICS_BADGE_3, 'NONE'), (CollectionProp.ICON_PHYSICS_BADGE_4, 'NONE')), 1):
        setattr(bpy.types.Collection, prop, EnumProperty(
            name=f"Badge {i}", items=ICON_PHYSICS_BADGE_ENUM_ITEMS, default=default,
            description=f"Fixed physics badge {i}, counted from the bottom of the left edge"))
    for i, prop in enumerate((CollectionProp.ICON_PHYSICS_CUSTOM_1, CollectionProp.ICON_PHYSICS_CUSTOM_2,
                              CollectionProp.ICON_PHYSICS_CUSTOM_3, CollectionProp.ICON_PHYSICS_CUSTOM_4), 1):
        setattr(bpy.types.Collection, prop, StringProperty(
            name=f"Custom Badge {i}", default="", search=_search_custom_badges, search_options={'SUGGESTION'},
            description="Name of your badge: physics_<name>.png in the badge folder"))

    setattr(bpy.types.Collection, CollectionProp.ITEM_OVERRIDE_LIGHTMAP_SIZE, BoolProperty(
        name="Override Lightmap Size (Item)", default=False,
        description="Use one lightmap size for all lightmap groups of this item, no analyzing needed. The sizes set on "
                    "groups and objects are ignored meanwhile. Shared parts keep their own size"))
    setattr(bpy.types.Collection, CollectionProp.ITEM_LIGHTMAP_SIZE, FloatProperty(
        name="Lightmap Size", description="Lightmap size of every lightmap group of this item", default=100.0, min=0.0))

    setattr(bpy.types.Collection, CollectionProp.DISABLE_AUTO_CREATE_SOUND, BoolProperty(
        name="Disable Auto Create Sound", default=False, description="Disable automatic creation of 'woosh' sound fx when driving past."))

    setattr(bpy.types.Collection, CollectionProp.FX_COLOR_SKINS, BoolProperty(
        name="FX Color Skins", default=False,
        description="The color of this item's FX can be picked in the map editor, like for Nadeo's sparklers (same skins). "
                    "Without a skin the FX keep their own color. Emitters with Use Hue Shift + Use Emitter Hue take the "
                    "color; if no emitter of the item has both on, all of them do. Emitters with a color ramp "
                    "(Use Color Over Life) keep their colors. Always shares the FX emitters of this item, the game "
                    "can crash without"))

    setattr(bpy.types.Collection, CollectionProp.MOVING_MESH_SHARING, EnumProperty(
        name="Share Moving Meshes",
        description="How moving groups with the same mesh, but a different anchor to it, store that mesh",
        items=[
            ("Auto", "Auto", "Share a mesh when it costs nothing: same anchor, or a group that only slides or stands still. "
                             "Turning groups with different anchors each store their own copy"),
            ("KeepCollision", "Keep Collision", "The visual mesh gets shared by creating an additional moving group container. "
                                                "The collision shape is copied per group"),
            ("NoCollision", "No Collision", "The visual mesh and the collision shape get shared by creating an additional "
                                            "moving group container. Smallest item, but cars drive through these groups"),
        ],
        default="Auto"))

    setattr(bpy.types.Collection, CollectionProp.SHARED_PARTS, BoolProperty(
        name="Shared Parts", default=False,
        description="Keep reused content in separate files: every collection instance of this item is exported once as a "
                    "shared part (Items/_Blendermania/GbxAssets/ItemParts) and referenced instead of copied into the item. Other items with this "
                    "option reuse the same files. Maps using the item need its files embedded (map export does this)"))
    setattr(bpy.types.Collection, CollectionProp.SHARED_PART_FILES, StringProperty(
        name="Shared Part Files", default="", options={"HIDDEN"},
        description="Part files the last export referenced, relative to Items"))


    subscribe_to_msgbus(_msgbus_owner, bpy.types.Collection, "name", _on_collection_renamed)
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    if _on_depsgraph_new_collections not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_new_collections)


def unregister_collection_properties():
    if _on_depsgraph_new_collections in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_new_collections)
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    bpy.msgbus.clear_by_owner(_msgbus_owner)

    del bpy.types.Collection.tm_itemxml_template

    for prop in CollectionProp:
        if hasattr(bpy.types.Collection, prop):
            delattr(bpy.types.Collection, prop)



#
def _update_collection_type(self, context):
    if _syncing: return
    type_id = getattr(self, CollectionProp.COLLECTION_TYPE)
    _apply_type_to_name(self, type_id)
    apply_collection_type(self, type_id)


def _update_waypoint(self, context):
    waypoint = getattr(self, CollectionProp.WAYPOINT_TYPE)
    self.color_tag = WAYPOINTS[waypoint]

def _update_ignore(self, context):
    if _syncing: return
    set_name_prefix(self, SPECIAL_NAME_PREFIX_IGNORE, getattr(self, CollectionProp.IGNORE))

def _anchor_poll(self, obj):
    # self = the owner of the property (here: the PropertyGroup)
    coll = get_active_item_collection()
    if coll is None: return False
    return obj in get_item_collection_objects(coll)   # containers/moving groups flattened, nested items excluded

def _moving_group_poll(self, obj):
    # self = the owner of the property (here: the PropertyGroup)
    coll = get_active_item_collection()
    if coll is None: return False
    self_coll = getattr(self, "id_data", self)
    return obj != self_coll and obj in get_item_moving_groups(coll)

def apply_scale_to_name(coll):
    if _syncing:
        return
    name = coll.name
    if getattr(coll, CollectionProp.SCALE_ITEM):
        token = build_scale_token(coll)
        if SCALE_RE.search(name):
            new = SCALE_RE.sub(lambda _: token, name, count=1)  # replace in place
        else:
            new = name + token                                   # append
    else:
        new = SCALE_RE.sub("", name)

    if new != name:
        coll.name = new

def _on_scale_prop_update(self, context):
    apply_scale_to_name(self)  


# name changes sets property
# syncing to avoid infinite loops
from bpy.app.handlers import persistent

_msgbus_owner = object()
_syncing = False

def _sync_values_in_place(coll, new_values):
    items = getattr(coll, CollectionProp.SCALE_VALUES)

    # 1. update existing items in place, only where the value differs
    for item, v in zip(items, new_values):
        if not math.isclose(item.value, v, rel_tol=1e-6, abs_tol=1e-9):
            item.value = v

    # 2. append missing items
    for v in new_values[len(items):]:
        items.add().value = v

    # 3. trim surplus items from the end
    while len(items) > len(new_values):
        items.remove(len(items) - 1)

    # 4. keep the active index valid (don't reset it unless it's out of range)
    if items:
        if getattr(coll, CollectionProp.SCALE_SELECTED_VALUE) >= len(items):
            setattr(coll, CollectionProp.SCALE_SELECTED_VALUE, len(items) - 1)
    else:
        setattr(coll, CollectionProp.SCALE_SELECTED_VALUE, 0)


def _values_equal(items, new_values):
    return (len(items) == len(new_values) and
            all(math.isclose(i.value, v, rel_tol=1e-6, abs_tol=1e-9)
                for i, v in zip(items, new_values)))

def sync_scale_props_from_name(coll):
    parsed = parse_scale_from_name(coll.name)
    if parsed is None:
        if getattr(coll, CollectionProp.SCALE_ITEM):
            setattr(coll, CollectionProp.SCALE_ITEM, False)
        return

    if not getattr(coll, CollectionProp.SCALE_ITEM):
        setattr(coll, CollectionProp.SCALE_ITEM, True)

    if getattr(coll, CollectionProp.SCALE_MODE) != parsed["mode"]:
        setattr(coll, CollectionProp.SCALE_MODE, parsed["mode"])

    if parsed["mode"] == 'LINEAR':
        for prop, key in ((CollectionProp.SCALE_FROM, "from"),
                            (CollectionProp.SCALE_TO, "to"),
                            (CollectionProp.SCALE_FACTOR, "factor")):
            if getattr(coll, prop) != parsed[key]:
                setattr(coll, prop, parsed[key])
    else:
        items = getattr(coll, CollectionProp.SCALE_VALUES)
        if not _values_equal(items, parsed["values"]):
            _sync_values_in_place(coll, parsed["values"])

def _on_collection_renamed():
    global _syncing
    if _syncing: return
    _syncing = True
    try:
        for obj in bpy.data.collections:
            sync_scale_props_from_name(obj)

            # all properties that should be a part of the collection name must update here
            # prefix
            if getattr(obj, CollectionProp.IGNORE) != has_prefix(obj.name, SPECIAL_NAME_PREFIX_IGNORE):
                setattr(obj, CollectionProp.IGNORE, has_prefix(obj.name, SPECIAL_NAME_PREFIX_IGNORE))

            # infixes
            name_type = _type_from_name(obj.name)
            if getattr(obj, CollectionProp.COLLECTION_TYPE) != name_type:
                setattr(obj, CollectionProp.COLLECTION_TYPE, name_type)
                apply_collection_type(obj, name_type)
    finally:
        _syncing = False


_known_collections = {}          # session uid -> name

@persistent
def _on_depsgraph_new_collections(_scene=None, depsgraph=None):
    """new collections (new/duplicate/import) do not trigger the name msgbus, sync them here"""
    global _known_collections
    if depsgraph is not None and len(bpy.data.collections) == len(_known_collections):
        if not depsgraph.id_type_updated('COLLECTION'):
            return
        # same number: only updated ones can be new or renamed (never all of the file: this runs on every edit)
        # (the scene's own collection is reported too, it is not in bpy.data.collections)
        names = {u.id.original.session_uid: u.id.name for u in depsgraph.updates
                 if isinstance(u.id, bpy.types.Collection) and not u.id.original.is_embedded_data}
        added = {name for uid, name in names.items() if _known_collections.get(uid) != name}
        _known_collections.update(names)
    else:
        names = {c.session_uid: c.name for c in bpy.data.collections}
        added = {name for uid, name in names.items() if _known_collections.get(uid) != name}
        _known_collections = names
    if added:
        _on_collection_renamed()

@persistent
def _on_load_post(_):
    subscribe_to_msgbus(_msgbus_owner, bpy.types.Collection, "name", _on_collection_renamed)

def sync_collection_properties_with_names():
    _on_collection_renamed()