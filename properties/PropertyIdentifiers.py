from enum import StrEnum, unique

@unique
class ObjectProp(StrEnum):
    #Flags
    NON_COLLIDABLE   = "tm_non_collidable"
    INVISIBLE        = "tm_invisible"
    TRIGGER_WAYPOINT = "tm_trigger_waypoint"
    TRIGGER_EFFECT   = "tm_trigger_effect"
    SOCKET           = "tm_socket"
    IGNORE           = "tm_ignore"
    PIVOT            = "tm_pivot"
    MAGNET           = "tm_magnet"
    ORIGIN           = "tm_origin"
    NO_MERGE         = "tm_no_merge"
    PARTICLE_FX      = "tm_particle_fx"   # empty is a particle fx node (FX package, ItemConfig.ParticleFx)

    #other
    TRIGGER_EFFECT_TYPE = "tm_trigger_effect_type"
    GAMEPLAY_MAIN_DIR   = "tm_gameplay_main_dir"
    GAMEPLAY_STRENGTH   = "tm_gameplay_strength"
    ENABLE_LODS          = "tm_enable_lods"
    LOD_INDEXES          = "tm_lod_indexes"

    OVERRIDE_LIGHTMAP_SIZE          = "tm_override_lightmap_size"
    LIGHTMAP_SIZE          = "tm_lightmap_size"

    ICON_ONLY = "tm_icon_only"
    MAP_PLACEMENT = "tm_map_placement"   # placement settings of a collection instance inside a map collection

    OVERRIDE_MATERIAL = "tm_override_material"
    SURFACE_MATERIAL_TYPE = "tm_surface_material"


@unique
class CollectionProp(StrEnum):
    CONFIG = "tm_item_config"

    COLLECTION_TYPE = "tm_collection_type"
    MOVING_GROUP = "tm_moving_group"  # read-only bool derived from COLLECTION_TYPE
    CONTAINER_GROUP = "tm_container_group"    # read-only bool derived from COLLECTION_TYPE
    ATTACHMENTS_GROUP = "tm_attachments_group"    # read-only bool derived from COLLECTION_TYPE
    ATTACHMENT_GROUP = "tm_attachment_group"      # read-only bool derived from COLLECTION_TYPE
    ATTACHMENT = "tm_attachment"    # OLD: attachment settings of an _attachment_ collection, only read by the migration
    ATTACHMENT_SLOTS = "tm_attachment_slots"   # attachment slots (layout, options, point sources) of an item / variant
    VARIANT_GROUP = "tm_variant_group"            # read-only bool derived from COLLECTION_TYPE
    VARIANT = "tm_variant"          # variant settings (tags, ...) of a collection of type Variant
    TREE_MODEL_GROUP = "tm_tree_model_group"      # read-only bool derived from COLLECTION_TYPE
    VEGET_TREE = "tm_veget_tree"    # veget tree settings of a collection of type TreeModel
    ITEM_MODE = "tm_item_mode"      # SINGLE or VARIANTS, how an item collection is split into variants
    EXPORT_NAME = "tm_export_name"      # folder / file name in Items instead of the collection name (utils/ExportNames.py)
    ITEM_GBX_PATH = "tm_item_gbx_path"  # written by item export: Item.Gbx of the last successful export, relative to Items
    ITEM_ORIGIN = "tm_item_origin"      # written by item export: world position used as the item origin by that export
    MAP_SETTINGS = "tm_map"             # map settings of a map collection
    MAP_PLACEMENT = "tm_map_placement"  # placement settings of a one-time item (map export)
    MAP_PROXY_STYLE = "tm_map_proxy_style"   # placeholder style of a proxy (AUTO or a PLACEHOLDER_STYLES id)
    MAP_PROXY_REAL = "tm_map_proxy_real"     # proxy shows the imported item instead of the placeholder
    MAP_ROLE = "tm_map_role"            # helper collections of a map: REFERENCE, BLOCKS, MEDIATRACKER, CLIP_GROUP, CLIP, REAL_MESH
    MAP_CLIP = "tm_map_clip"            # MediaTracker clip name of a CLIP collection (trigger cells)
    MAP_CLIP_GROUP = "tm_map_clip_group"  # MediaTracker clip group (InGame / EndRace) of a CLIP / CLIP_GROUP collection
    MAP_PROXY = "tm_map_proxy"          # placeholder proxy of an item without collection (utils/maps/proxies.py): source kind
    MAP_PROXY_SOURCE = "tm_map_proxy_source"  # file a proxy is read from (rel. to Items) when not its tm_item_gbx_path: embedded only, extracted from the map
    
    LODS = "tm_lods"
    SELECTED_LODS = "tm_selected_lods"
    WAYPOINT_TYPE = "tm_waypoint_type"
    NO_RESPAWN = "tm_waypoint_no_respawn"
    IGNORE = "tm_collection_ignore"

    DEFAULT_GRAVITY_SPAWN = "tm_default_gravity_spawn"
    TORQUE_X = "tm_torque_x"
    TORQUE_DURATION = "tm_torque_duration"

    MOVING_ANCHOR = "tm_moving_anchor"
    RELATIVE_MOVING_GROUP = "tm_relative_moving_group"

    KINEMATIC_CAST_SHADOW = "tm_kinematic_cast_shadow"
    KINEMATIC_IS_KINEMATIC = "tm_kinematic_is_kinematic"
    KINEMATIC_PERIODIC_SC = "tm_kinematic_periodic_sc"
    KINEMATIC_PERIODIC_SC_MAX = "tm_kinematic_periodic_sc_max"
    KINEMATIC_PHASE_01 = "tm_kinematic_phase_01"
    KINEMATIC_PHASE_01_MAX = "tm_kinematic_phase_01_max"
    KINEMATIC_TEXTURE_ID = "tm_kinematic_texture_id"

    KINEMATIC_TRANS_AXIS = "tm_kinematic_trans_axis"
    KINEMATIC_TRANS_MIN = "tm_kinematic_trans_min"
    KINEMATIC_TRANS_MAX = "tm_kinematic_trans_max"
    KINEMATIC_ROT_AXIS = "tm_kinematic_rot_axis"
    KINEMATIC_ROT_MIN = "tm_kinematic_angle_min"
    KINEMATIC_ROT_MAX = "tm_kinematic_angle_max"
    KINEMATIC_HAS_TRANSLATION = "tm_kinematic_has_translation"
    KINEMATIC_HAS_ROTATION = "tm_kinematic_has_rotation"
    KINEMATIC_TRANS_ANIMS = "tm_kinematic_trans_anims"
    KINEMATIC_ROT_ANIMS = "tm_kinematic_rot_anims"

    KINEMATIC_HAS_MOVING_TEXTURE = "tm_kinematic_has_moving_texture"
    KINEMATIC_MOVING_TEXTURE_NUM = "tm_kinematic_moving_texture_num"
    KINEMATIC_MOVING_TEXTURE_PER_LINE = "tm_kinematic_moving_texture_per_line"
    KINEMATIC_MOVING_TEXTURE_PER_COLUMN = "tm_kinematic_moving_texture_per_column"
    KINEMATIC_MOVING_TEXTURE_TOP_TO_BOTTOM = "tm_kinematic_moving_texture_top_to_bottom"
    KINEMATIC_MOVING_TEXTURE_ANIMS = "tm_kinematic_moving_texture_anims"

    ANALYZED_FBXGBX_PLAN = "tm_analyzed_fbxgbx_plan"

    ICON_PHYSICS_MODE = "tm_icon_physics_mode"
    ICON_PHYSICS_BADGE_1 = "tm_icon_physics_badge_1"
    ICON_PHYSICS_BADGE_2 = "tm_icon_physics_badge_2"
    ICON_PHYSICS_BADGE_3 = "tm_icon_physics_badge_3"
    ICON_PHYSICS_BADGE_4 = "tm_icon_physics_badge_4"
    ICON_PHYSICS_CUSTOM_1 = "tm_icon_physics_custom_1"   # own badge name, used when the badge slot is CUSTOM
    ICON_PHYSICS_CUSTOM_2 = "tm_icon_physics_custom_2"
    ICON_PHYSICS_CUSTOM_3 = "tm_icon_physics_custom_3"
    ICON_PHYSICS_CUSTOM_4 = "tm_icon_physics_custom_4"

    SCALE_ITEM = "tm_scale_item"
    SCALE_MODE = "tm_scale_mode"
    SCALE_FROM = "tm_scale_from"
    SCALE_TO = "tm_scale_to"
    SCALE_FACTOR = "tm_scale_factor"
    SCALE_VALUES = "tm_scale_values"
    SCALE_SELECTED_VALUE = "tm_scale_selected_value"

    SCALE_PIVOTS = "tm_scale_pivots"
    SCALE_MAGNETS = "tm_scale_magnets"
    SCALE_LIGHT_DISTANCE = "tm_scale_light_distance"
    SCALE_ANIMATION_DISTANCE = "tm_scale_animation_distance"
    SCALE_ANIMATION_TIME = "tm_scale_animation_time"
    SCALE_LIGHTMAP_SIZE = "tm_scale_lightmap_size"

    ITEM_OVERRIDE_LIGHTMAP_SIZE = "tm_item_override_lightmap_size"    # one size for all lightmap groups of the item
    ITEM_LIGHTMAP_SIZE = "tm_item_lightmap_size"

    DISABLE_AUTO_CREATE_SOUND = "tm_disable_auto_create_sound"
    FX_COLOR_SKINS = "tm_fx_color_skins"          # colour of the fx can be picked in the map editor, as for Nadeo's sparklers

    MOVING_MESH_SHARING = "tm_moving_mesh_sharing"   # MovingMeshSharingMode of the converter

    SHARED_PARTS = "tm_shared_parts"              # instance collections -> own part files under Items/_Blendermania/GbxAssets/ItemParts
    SHARED_PART_FILES = "tm_shared_part_files"    # part files of the last export, rel. to Items, one per line

@unique
class LightProp(StrEnum):
    LIGHT_NIGHT_ONLY = "night_only" # backwards compatibility
    LIGHT_EMITTING_RADIUS = "tm_light_emitting_radius"
    LIGHT_EMITTING_LENGTH = "tm_light_emitting_length"

    LIGHT_CONFIG_TYPE = "tm_light_config_type"
    LIGHT_ENABLE_SPECULAR = "tm_light_enable_specular"
    LIGHT_ENABLED = "tm_light_enabled"
    LIGHT_ATTENUATION_TENSION = "tm_light_attenuation_tension"
    LIGHT_ATTENUATION_DERIVATIVE_AT_ZERO = "tm_light_attenuation_derivative_at_zero"
    LIGHT_ATTENUATION_HDR_RADIUS_COEFF = "tm_light_attenuation_hdr_radius_coefficient"
    LIGHT_INVERTED = "tm_light_inverted"
    LIGHT_SPOT_COUNT = "tm_light_spot_count"
    LIGHT_ANIM = "tm_light_anim"
    LIGHT_ANIM_TIMER = "tm_light_anim_timer"
    LIGHT_ANIM_PERIOD = "tm_light_anim_period"
    LIGHT_ANIM_RANDOM = "tm_light_anim_random"
    LIGHT_ANIM_PERIOD_MAX = "tm_light_anim_period_max"

@unique
class AssetProp(StrEnum):

    IS_ASSET = "is_asset"
    TYPE = "asset_type"
    RELATIVE_PATH = "relative_path"
    SOURCE_PATH = "image"
