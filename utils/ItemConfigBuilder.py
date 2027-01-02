"""
Builds the ItemConfig (the json the converter reads) of an exported item.

generate_item_config() is the only entry point, everything below is split by what it builds:
    item level      waypoint, lods, scale, placement
    placement       pivots / magnets (also inside instanced collections)
    meshes, lights, materials, instances, moving groups
Variants: meshes, lights, instances and attachments get the Variant name of the variant collection they live in
(see utils/Variants.py), None means shared by every variant.
"""
from __future__ import annotations

import copy
import math
import os
import re

import bpy
from mathutils import Matrix, Quaternion, Vector

from . import Constants
from .Attachments import get_attachment_configs, get_attachment_helpers, get_patch_configs
from .AssetLibraryFunctions import asset_image, blend_dir, dds_is_block_compressed, gbx_rel_path, resolve_image_file
from .Evaluated import offscreen_evaluation
from .Folders import FX_EMITTERS, gbx_assets_sub, write_readme
from .FunctionsV2 import *
from .IconBadges import CUSTOM_BADGE, clean_badge_name, get_badge_folder
from .ItemsExportV2Models import *
from .MovingTexturePreview import grid as flipbook_grid
from .Variants import VariantResolver, get_variant_configs
from ..properties.PropertyIdentifiers import CollectionProp, LightProp, ObjectProp


# -----------------------------
# entry point
# -----------------------------
def generate_item_config(item: ExportedItem) -> ItemConfig:
    DROPPED_ASSETS.clear()
    CONFIG_WARNINGS.clear()
    TREE_UV_WARNINGS.clear()
    with offscreen_evaluation(lambda: get_attachment_helpers(item.collection, item.objects)) as problems:
        cfg = _generate_item_config(item)
    for name, reason in problems:
        _warn(name, reason)
    return cfg


def _generate_item_config(item: ExportedItem) -> ItemConfig:
    from ..FX import api as fx_api
    from ..FX.color_skins import SPARKLER_SKINS
    cfg = ItemConfig()
    tm_props = get_global_props()

    collection = item.collection
    variants = VariantResolver(collection)

    cfg.AuthorName = tm_props.ST_author or ""
    cfg.Generator = f"Blendermania {AddonUpdate.addon_version_label}"
    cfg.Collection = tm_props.LI_materialCollection if getattr(tm_props, "LI_materialCollection", None) else cfg.Collection
    cfg.Name = collection.name
    cfg.Description = collection.get("description", "N/A")
    cfg.LodParameters = _get_lod_parameters(collection)
    cfg.Waypoint = _get_waypoint(collection)
    cfg.Placement = generate_placement_config(collection)
    instanced = _get_instanced_objects_with_world(item.objects)   # (object, world matrix) per instance occurrence
    _add_pivots_to_placement(cfg.Placement, item.objects, instanced)
    _add_magnets_to_placement(cfg.Placement, item.objects, instanced)
    cfg.VariantAttachments = get_attachment_configs(collection, item.objects, variants)
    cfg.PatchAttachments = get_patch_configs(collection, item.objects, variants)
    cfg.Variants = get_variant_configs(collection)
    cfg.Scale = item.scale
    # objects living in instanced collections share the flat Materials/Lights/Meshes lists (object names are unique in blender)
    # an object can be part of the item AND of a collection it instances: list it once (duplicate keys break the converter)
    all_objs = list(dict.fromkeys(list(item.objects) + get_instanced_template_objects(item.objects)))
    assets: dict[str, AssetConfig] = {}
    cfg.Materials = _get_material_configs(all_objs, assets)
    cfg.VegetTrees = _get_veget_tree_configs(collection, all_objs, assets)
    item_dir = os.path.dirname(item.item_path) if item.item_path else None
    cfg.Lights = _get_light_configs(all_objs, variants, assets, item_dir)
    # fx empties of instanced collections are template entries like their meshes/lights, the converter clones them per instance
    fx_objs = list(dict.fromkeys(list(item.objects) + get_instanced_particle_fx(item.objects)))
    cfg.ParticleFx = _get_particle_fx_configs(fx_objs, variants, assets)
    cfg.Meshes = _get_mesh_configs(all_objs, collection, variants)
    cfg.Instances = _get_instance_configs(item.objects, variants)
    cfg.InstanceCollections = _get_instance_collection_configs(item.objects)
    if item.part_plan is not None:
        _apply_shared_parts(cfg, item.part_plan, item.part_files, variants, assets)
    cfg.MovingGroups = _get_moving_group_configs(collection, get_instanced_collections(item.objects), all_objs)
    _apply_plan_lightmap_overrides(cfg.Meshes, collection)
    if getattr(collection, CollectionProp.ITEM_OVERRIDE_LIGHTMAP_SIZE, False) and not item.for_plan:
        # wins over groups and objects. Not in the plan: it would replace the sizes set on the groups
        for mesh in cfg.Meshes:
            mesh.LightmapSize = getattr(collection, CollectionProp.ITEM_LIGHTMAP_SIZE)
    cfg.ScaleOptions = _get_scale_config(collection)
    cfg.IconBadges = _get_icon_badge_config(tm_props, collection)

    cfg.DisableAutoCreateSound = getattr(collection, CollectionProp.DISABLE_AUTO_CREATE_SOUND, False)
    cfg.MovingMeshSharing = MovingMeshSharingMode(getattr(collection, CollectionProp.MOVING_MESH_SHARING, "Auto"))
    cfg.DiscardAttachedCollision = tm_props.CB_discardAttachedCollision
    cfg.Assets = list(assets.values())
    color_skins = getattr(collection, CollectionProp.FX_COLOR_SKINS, False)
    if cfg.ParticleFx and (tm_props.CB_shareFxEmitters or color_skins):
        cfg.FxEmitterFolder, all_shared = _get_fx_emitter_folder(cfg.Assets)
        if color_skins and all_shared:
            cfg.SkinFolder = SPARKLER_SKINS
            fx_api.enable_emitter_hue([fx.Fx for fx in cfg.ParticleFx])
        elif color_skins:       # never skins with an emitter inside the item: it disappears, shadows crash the game
            _warn("FX Color Skins", "left out, the emitters can't be saved as files of their own (is the .blend saved?)")
    return cfg


def _get_fx_emitter_folder(assets: list[AssetConfig]) -> tuple[str | None, bool]:
    """folder for the emitter files shared by the items of this .blend (named like the one of its light animations) or of
    its project (one folder: the files are named by content), with a folder link to every texture folder the item uses.
    Second value: every emitter can be saved there"""
    from .AssetFolderLinks import link_texture_folder
    from .LightAnimations import shared_strip_dir
    from .Projects import active_project
    root = gbx_assets_sub(FX_EMITTERS)
    if root is None or not bpy.data.filepath:
        return None, False
    folder = root if active_project() else root / shared_strip_dir(root, bpy.data.filepath).name
    folder.mkdir(parents=True, exist_ok=True)
    write_readme()
    base, all_shared = os.path.realpath(folder), True
    for textures in dict.fromkeys(os.path.dirname(os.path.realpath(a.Path)) for a in assets if a.Type == AssetType.Bitmap):
        if problem := link_texture_folder(base, textures):
            _warn("Share FX emitters", f"{problem}. The emitters with these textures are copied into the item")
            all_shared = False
    return base, all_shared


# -----------------------------
# item level
# -----------------------------
def _get_icon_badge_config(tm_props, collection: bpy.types.Collection) -> IconBadgeConfig | None:
    """badges the converter draws onto the icon, None = no badges (the converter's default)"""
    if not tm_props.CB_icon_badges:
        return None
    fixed_physics = None   # None = Auto, [] = Fixed without badges
    if getattr(collection, CollectionProp.ICON_PHYSICS_MODE, "AUTO") == "FIXED":
        slots = ((CollectionProp.ICON_PHYSICS_BADGE_1, CollectionProp.ICON_PHYSICS_CUSTOM_1),
                 (CollectionProp.ICON_PHYSICS_BADGE_2, CollectionProp.ICON_PHYSICS_CUSTOM_2),
                 (CollectionProp.ICON_PHYSICS_BADGE_3, CollectionProp.ICON_PHYSICS_CUSTOM_3),
                 (CollectionProp.ICON_PHYSICS_BADGE_4, CollectionProp.ICON_PHYSICS_CUSTOM_4))
        fixed_physics = []
        for slot, custom in slots:
            badge = getattr(collection, slot, "NONE")
            if badge == CUSTOM_BADGE:
                badge = clean_badge_name(getattr(collection, custom, ""))
            if badge and badge != "NONE":
                fixed_physics.append(badge)
    return IconBadgeConfig(
        Directory  = get_badge_folder(),
        BadgeSize  = tm_props.NU_icon_badgeSize,
        Waypoint   = tm_props.CB_icon_badgeWaypoint,
        Variant    = tm_props.CB_icon_badgeVariant,
        Moving     = tm_props.CB_icon_badgeMoving,
        Podium     = tm_props.CB_icon_badgePodium,
        Spectator  = tm_props.CB_icon_badgeSpectator,
        Placement  = tm_props.CB_icon_badgePlacement,
        ParticleFx = tm_props.CB_icon_badgeParticleFx,
        Lights     = tm_props.CB_icon_badgeLights,
        VegetTree  = tm_props.CB_icon_badgeVegetTree,
        Embedded   = tm_props.CB_icon_badgeEmbedded,
        Lods       = tm_props.CB_icon_badgeLods,
        Effect     = tm_props.CB_icon_badgeEffect,
        Physics    = tm_props.CB_icon_badgePhysics,
        PhysicsIcons = fixed_physics,
        MaxPhysics = tm_props.NU_icon_badgePhysicsMax,
        Ghost      = tm_props.CB_icon_badgeGhost,
        Scale      = tm_props.CB_icon_badgeScale,
    )


def _get_lod_parameters(collection: bpy.types.Collection) -> LodParameters | None:
    distances = [float(lod.distance) for lod in getattr(collection, CollectionProp.LODS, [])]
    if not distances:
        return None
    return LodParameters(MaxLodDistances=distances)

def _get_waypoint_type(collection: bpy.types.Collection) -> EWaypointType | None:
    match getattr(collection, CollectionProp.WAYPOINT_TYPE, None):
        case Constants.WAYPOINT_NAME_CHECKPOINT:
            return EWaypointType.Checkpoint
        case Constants.WAYPOINT_NAME_START:
            return EWaypointType.Start
        case Constants.WAYPOINT_NAME_FINISH:
            return EWaypointType.Finish
        case Constants.WAYPOINT_NAME_STARTFINISH:
            return EWaypointType.StartFinish
        case _:
            return None

def _get_waypoint(collection: bpy.types.Collection) -> Waypoint | None:
    waypoint_type = _get_waypoint_type(collection)
    if not waypoint_type:
        return None

    wp = Waypoint()
    wp.Type = waypoint_type
    wp.NoRespawn = getattr(collection, CollectionProp.NO_RESPAWN, False)
    wp.TorqueX = getattr(collection, CollectionProp.TORQUE_X)
    wp.TorqueDuration = getattr(collection, CollectionProp.TORQUE_DURATION)
    wp.DefaultGravitySpawn = Vec3.from_seq(getattr(collection, CollectionProp.DEFAULT_GRAVITY_SPAWN))
    return wp

def _get_scale_config(collection: bpy.types.Collection) -> ScaleConfig | None:
    if getattr(collection, CollectionProp.SCALE_ITEM, False) is False:
        return None
    return ScaleConfig(
        ScaleAnimationDistance=getattr(collection, CollectionProp.SCALE_ANIMATION_DISTANCE, True),
        ScaleAnimationTime=getattr(collection, CollectionProp.SCALE_ANIMATION_TIME, False),
        ScalePivots=getattr(collection, CollectionProp.SCALE_PIVOTS, True),
        ScaleMagnets=getattr(collection, CollectionProp.SCALE_MAGNETS, True),
        ScaleLightRadius=getattr(collection, CollectionProp.SCALE_LIGHT_DISTANCE, True),
        ScaleLightmapSizeOverrides=getattr(collection, CollectionProp.SCALE_LIGHTMAP_SIZE, True),
    )

def _apply_plan_lightmap_overrides(meshes: list[MeshConfig], collection: bpy.types.Collection) -> None:
    """
    Lightmap size overrides set on the groups of the analyzed plan win over the object overrides.
    Nodes are mapped to their source object through original_node. Meshes of instanced collections
    are shared by all instances, so the last overriding group wins for those.
    """
    plan = getattr(collection, CollectionProp.ANALYZED_FBXGBX_PLAN, None)
    if plan is None or not plan.is_valid:
        return
    by_name = {m.Name: m for m in meshes}
    for group in plan.groups:
        if not group.override_lightmap_size or group.shared_part:   # parts are own files, see the part's objects
            continue
        for node in group.nodes:
            mesh = by_name.get(node.original_node or node.name)
            if mesh is not None:
                mesh.LightmapSize = group.lightmap_size


# -----------------------------
# particle fx
# -----------------------------
def _get_particle_fx_configs(objs, variants: VariantResolver, assets: dict[str, AssetConfig]) -> list[ParticleFxConfig]:
    """one entry per particle fx empty, placed at the fbx node of the same name. Empties of instanced collections are
    templates (listed in InstanceCollections[].ParticleFx), the converter clones them per instance copy.
    Bitmaps of the fx are Bitmap assets of the item, referenced by asset id like the veget tree bitmaps."""
    from ..FX import api as fx_api

    configs = []
    for obj in sorted(objs, key=lambda o: o.name):
        if not is_particle_fx_node(obj):
            continue
        configs.append(ParticleFxConfig(
            Name=obj.name,
            Variant=variants.of_object(obj),
            Fx=fx_api.export_fx(obj, lambda mat: _fx_bitmap_ref(mat, assets)),
        ))
    return configs


# -----------------------------
# instances
# -----------------------------
def _get_instance_configs(objs, variants: VariantResolver) -> list[InstanceConfig]:
    """flat list of all instancing empties: the ones of the item and the nested ones inside instanced collections"""
    empties: dict[str, bpy.types.Object] = {o.name: o for o in objs if is_collection_instance(o)}
    for col in get_instanced_collections(objs):
        for o in col.all_objects:
            if is_collection_instance(o):
                empties.setdefault(o.name, o)

    configs = []
    for name in sorted(empties):
        empty = empties[name]
        moving_group = get_object_moving_group(empty)
        lods = []
        if getattr(empty, ObjectProp.ENABLE_LODS, False):
            lods = [int(lod.value) for lod in getattr(empty, ObjectProp.LOD_INDEXES, [])]
        configs.append(InstanceConfig(
            Name=name,
            Collection=empty.instance_collection.name,
            MovingGroup=moving_group.name if moving_group else None,
            Lods=lods,
            Variant=variants.of_object(empty),
        ))
    return configs

def _get_instance_collection_configs(objs) -> list[InstanceCollectionConfig]:
    """one entry per instanced collection (nested ones included), however often it is instanced"""
    return [
        InstanceCollectionConfig(
            Name=col.name,
            # same objects as get_instanced_template_objects (helper collections like attachments excluded), every listed
            # node needs a mesh/light config
            Meshes=sorted(o.name for o in get_template_objects(col) if o.type == EXPORTABLE_OBJECT_MESH),
            Lights=sorted(o.name for o in get_template_objects(col) if o.type == EXPORTABLE_OBJECT_LIGHT
                          and o.data.type in (LIGHT_TYPE_POINT, LIGHT_TYPE_SPOT)),
            ParticleFx=sorted(o.name for o in get_template_particle_fx(col)),
            Instances=sorted(o.name for o in col.all_objects if is_collection_instance(o)),
        )
        for col in get_instanced_collections(objs)
    ]

def _apply_shared_parts(cfg: ItemConfig, plan, part_files: dict | None, variants: VariantResolver,
                        assets: dict[str, AssetConfig]) -> None:
    """shared parts (utils/SharedParts.py): every part placement is an instance of a collection config listing the
    part files; the converter references them instead of building geometry. Shared mesh objects are exported as empties
    (their mesh configs go), collections without own content are not placed at all."""
    replaced = plan.replaced_meshes
    cfg.Meshes = [m for m in cfg.Meshes if m.Name not in replaced]
    # every instanced collection is a part: only the placements are instances (the instancing empties inside the
    # collections are not in the item fbx, their content is placed by the plan)
    placed = {p.node for p in plan.placements}
    cfg.Instances = [i for i in cfg.Instances if i.Name in placed]
    cfg.InstanceCollections = [c for c in cfg.InstanceCollections if c.Name not in plan.hidden_collections]
    for c in cfg.InstanceCollections:
        c.Instances = []
    known = {i.Name: i for i in cfg.Instances}
    for p in plan.placements:
        if p.node in known:
            known[p.node].Collection = p.config_name   # lod variants of a collection are their own parts
            continue
        moving_group = get_object_moving_group(p.owner)
        cfg.Instances.append(InstanceConfig(Name=p.node, Collection=p.config_name,
                                            MovingGroup=moving_group.name if moving_group else None,
                                            Variant=variants.of_object(p.owner)))
    by_name = {c.Name: c for c in cfg.InstanceCollections}
    for name in dict.fromkeys(p.config_name for p in plan.placements):
        icc = by_name.get(name)
        if icc is None:
            icc = by_name[name] = InstanceCollectionConfig(Name=name)
            cfg.InstanceCollections.append(icc)
        icc.PartFiles = []
        for i, path in enumerate((part_files or {}).get(name, [])):
            asset_id = f"SharedPart:{name}:{i}"
            assets[asset_id] = AssetConfig(Id=asset_id, Path=path.replace("/", "\\"), Type=AssetType.Part)
            icc.PartFiles.append(asset_id)

def _get_instanced_objects_with_world(objs) -> list[tuple[bpy.types.Object, Matrix]]:
    """
    (object, world matrix) of every object inside instanced collections, once per instance occurrence,
    nested instances included. Matrices are rebuilt from local values (see fresh_world_matrix).
    """
    result = []
    for inst in sorted((o for o in objs if is_collection_instance(o)), key=lambda o: o.name):
        result += _walk_instance(inst, fresh_world_matrix(inst), ())
    return result

def _walk_instance(inst: bpy.types.Object, inst_world: Matrix, stack: tuple) -> list[tuple[bpy.types.Object, Matrix]]:
    col = inst.instance_collection
    if col.name in stack:   # instance cycle
        return []
    to_world = inst_world @ Matrix.Translation(-Vector(col.instance_offset))
    result = []
    for o in col.all_objects:
        world = to_world @ fresh_world_matrix(o)
        if is_collection_instance(o):
            result += _walk_instance(o, world, stack + (col.name,))
        else:
            result.append((o, world))
    return result


# -----------------------------
# placement: pivots and magnets
# -----------------------------
def _collect_marked_objects(objs, instanced, prop: str) -> list[tuple[bpy.types.Object, Matrix, bool]]:
    """(object, world matrix, is_instanced) of all objects with the given flag set, direct ones first"""
    marked = [(o, fresh_world_matrix(o), False) for o in objs
              if getattr(o, prop, False) and not getattr(o, ObjectProp.IGNORE, False)]
    marked += [(o, w, True) for o, w in instanced
               if getattr(o, prop, False) and not getattr(o, ObjectProp.IGNORE, False)]
    return marked

def _add_pivots_to_placement(placement: PlacementConfig, objs: list[bpy.types.Object], instanced=()) -> None:
    """append all objects marked as pivot (also inside instanced collections) to the placement pivots (position relative to the item origin)"""
    pivots = _collect_marked_objects(objs, instanced, ObjectProp.PIVOT)
    if not pivots:
        return

    offset = get_offset_from_item_origin(objs) or [0.0, 0.0, 0.0]

    if placement.PivotPositions is None:
        placement.PivotPositions = []
    if placement.PivotRotations is None:
        placement.PivotRotations = []

    # keep rotations aligned with positions
    while len(placement.PivotRotations) < len(placement.PivotPositions):
        placement.PivotRotations.append(Quaternion())

    for _obj, world, _ in pivots:
        # matrix_world can be stale here: the export moved the objects by the origin offset and back again
        # without a depsgraph update, so the offset would be subtracted twice. world is rebuilt from the current local values.
        loc = world.translation
        placement.PivotPositions.append(Vec3(loc.x - offset[0], loc.y - offset[1], loc.z - offset[2]))
        placement.PivotRotations.append(world.to_euler('XYZ').to_quaternion())

def _add_magnets_to_placement(placement: PlacementConfig, objs: list[bpy.types.Object], instanced=()) -> None:
    """append all objects marked as magnet (also inside instanced collections) to the placement magnets (position relative to the item origin)"""
    magnets = _collect_marked_objects(objs, instanced, ObjectProp.MAGNET)
    if not magnets:
        return

    offset = get_offset_from_item_origin(objs) or [0.0, 0.0, 0.0]

    if placement.MagnetPositions is None:
        placement.MagnetPositions = []
    if placement.MagnetRotations is None:
        placement.MagnetRotations = []

    # keep rotations aligned with positions
    while len(placement.MagnetRotations) < len(placement.MagnetPositions):
        placement.MagnetRotations.append(Vec3())

    for _obj, world, _ in magnets:
        loc = world.translation
        placement.MagnetPositions.append(Vec3(loc.x - offset[0], loc.y - offset[1], loc.z - offset[2]))
        placement.MagnetRotations.append(Vec3.from_seq([math.degrees(v) for v in world.to_euler('XYZ')]))


# -----------------------------
# lights
# -----------------------------
def _get_light_configs(objs: list[bpy.types.Object], variants: VariantResolver, assets: dict[str, AssetConfig] | None = None,
                       item_dir: str | None = None) -> list[LightConfig]:
    light_configs = []

    for obj in objs:
        if obj.type != EXPORTABLE_OBJECT_LIGHT:
            continue

        light: bpy.types.Light = obj.data
        light_is_spot = light.type == LIGHT_TYPE_SPOT
        light_is_point = light.type == LIGHT_TYPE_POINT

        if not (light_is_spot or light_is_point):
            continue

        light_cfg = LightConfig()

        light_cfg.Name = obj.name
        light_cfg.Type = light.type
        light_cfg.Variant = variants.of_object(obj)

        # the user's values, not what a running light animation preview shows right now
        from .LightAnimPreview import base_values
        energy, color = base_values(light)
        # light colors can exceed 1.0 in blender (HDR), the config needs exactly 6 hex digits
        light_cfg.Color = "".join(f"{min(max(int(c * 255), 0), 255):02x}" for c in color[:3])
        light_cfg.Intensity = energy
        light_cfg.NightOnly = getattr(light, LightProp.LIGHT_NIGHT_ONLY, False)
        light_cfg.Distance = light.shadow_soft_size

        light_cfg.PointEmissionRadius = getattr(light, LightProp.LIGHT_EMITTING_RADIUS, 0)
        light_cfg.PointEmissionLength = getattr(light, LightProp.LIGHT_EMITTING_LENGTH, 0)
        light_cfg.SpotEmissionRadius = getattr(light, LightProp.LIGHT_EMITTING_RADIUS, 0)
        light_cfg.SpotEmissionLength = getattr(light, LightProp.LIGHT_EMITTING_LENGTH, 0)

        spot_size_degree = math.degrees(light.spot_size) if light_is_spot else 0.0
        light_cfg.SpotInnerAngle = spot_size_degree * getattr(light, "spot_blend", 0)
        light_cfg.SpotOuterAngle = spot_size_degree
        # spot count and animation make a full game light (CPlugLight): Advanced only, like its other settings
        is_advanced = getattr(light, LightProp.LIGHT_CONFIG_TYPE, False) == "ADVANCED"
        # SubLightCountX: spots in a line inside the cone, spread by SpotEmissionRadius (spot only)
        light_cfg.SpotLightCount = getattr(light, LightProp.LIGHT_SPOT_COUNT, 1) if light_is_spot and is_advanced else 1
        if assets is not None and is_advanced:
            light_cfg.Animation = _get_light_animation(light, assets, item_dir)

        if is_advanced:
            light_cfg.Advanced = AdvancedLightConfig(
                LightingEnabled=getattr(light, LightProp.LIGHT_ENABLED, True),
                SpecularEnabled=getattr(light, LightProp.LIGHT_ENABLE_SPECULAR, True),
                CastShadows=getattr(light, "use_shadow", True),
                AttenuationTension=getattr(light, LightProp.LIGHT_ATTENUATION_TENSION, 0.3),
                AttenuationDerivativeAtZero=getattr(light, LightProp.LIGHT_ATTENUATION_DERIVATIVE_AT_ZERO, -1.5),
                AttenuationHdrRadiusCoefficient=getattr(light, LightProp.LIGHT_ATTENUATION_HDR_RADIUS_COEFF, 0.015625),
            )
            if getattr(light, LightProp.LIGHT_INVERTED, False):
                light_cfg.Intensity *= -1.0

        light_configs.append(light_cfg)

    return light_configs


def _get_light_animation(light: bpy.types.Light, assets: dict[str, AssetConfig],
                         item_dir: str | None = None) -> LightAnimationConfig | None:
    """bakes the light's animation (color ramp) to its strip file and registers it as ImgFile asset"""
    anim = getattr(light, LightProp.LIGHT_ANIM, None)
    if anim is None:
        return None
    if getattr(anim, "is_missing", False):
        _drop(anim, f"library file missing ({anim.library.filepath if anim.library else '?'})")
        return None
    from .LightAnimations import bake_strip, is_light_animation
    if not is_light_animation(anim):
        _drop(anim, "is no light animation")
        return None
    try:
        path = bake_strip(anim, item_dir)
    except (OSError, RuntimeError, ValueError) as e:
        _drop(anim, str(e))
        return None
    assets.setdefault(anim.name, AssetConfig(Id=anim.name, Path=str(path), Type=AssetType.ImgFile))
    period = getattr(light, LightProp.LIGHT_ANIM_PERIOD, 1.0)
    random = getattr(light, LightProp.LIGHT_ANIM_RANDOM, False)
    return LightAnimationConfig(
        Image=anim.name,
        Timer=getattr(light, LightProp.LIGHT_ANIM_TIMER, "RaceTime"),
        PeriodMin=period,
        PeriodMax=max(period, getattr(light, LightProp.LIGHT_ANIM_PERIOD_MAX, period)) if random else period,
    )


# -----------------------------
# materials
# -----------------------------
def _get_material_configs(objs: list[bpy.types.Object], assets: dict[str, AssetConfig]) -> list[MaterialConfig]:
    material_configs = []

    materials = set()
    for obj in objs:
        if obj.type != EXPORTABLE_OBJECT_MESH:
            continue
        for mat_slot in obj.material_slots:
            materials.add(mat_slot.material)

    # a local material and a linked one (or two linked from different libraries) can share mat.name, the only name
    # the fbx and the config know: export each name once (local first), warn about the copies
    written: dict[str, tuple[bpy.types.Material, MaterialConfig]] = {}

    for mat in sorted((m for m in materials if m is not None), key=lambda m: (m.library is not None, m.name_full)):

        mat_is_asset = getattr(mat, "tm_asset_properties", None) is not None and mat.tm_asset_properties.is_asset
        mat_game_is_tm2020      = mat.gameType.lower() == "trackmania2020" or mat_is_asset
        mat_game_is_maniaplanet = mat.gameType.lower() == "maniaplanet"
        mat_physic_id           = mat.physicsId
        mat_use_physicid        = mat.usePhysicsId and mat_physic_id # can be empty
        mat_link                = mat.link
        mat_basetexture         = fix_slash(mat.baseTexture)
        mat_basetexture         = re.sub(r"(?i)items/(?:_+|\-+)", r"Items/", mat_basetexture)
        mat_color               = mat.diffuse_color     # extract diffuse collor by default


        mat_use_gamplay_effect = False
        if mat_is_asset and mat.tm_asset_properties.asset_type == "TEXTURESET":
            ts = mat.tm_asset_properties.texture_set
            mat_physic_id = ts.surface_material
            mat_use_physicid = ts.use_surface_material

            mat_use_gamplay_effect = ts.use_gameplay_effect
            mat_gameplay_effect = ts.gameplay_effect


        nodes = mat.node_tree.nodes if mat.use_nodes else {}
        if "cus_color" in nodes or "Principled BSDF" in nodes: # replace with BSDF color (texture sets have neither)
            if "cus_color" in mat.node_tree.nodes:
                mat_color = mat.node_tree.nodes["cus_color"].outputs[0].default_value
            else:
                mat_color = mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value

        mat_custom_color     = rgb_to_hex(mat_color, "", True) # convert to Hex with gamma correction
        mat_use_custom_color = mat_color[3] > 0                # use custom color only if material color has Alpha > 0

        # maniaplanet related (external texture in Maniaplanet/Items/blabla_D.dds)
        if mat_basetexture:
            mat_basetexture = fix_slash(mat_basetexture)
            mat_basetexture = re.sub(r".*/Items/|_?(D|N|S|I)\.dds", "", mat_basetexture, flags=re.IGNORECASE)
            mat_basetexture = "/Items/" + mat_basetexture
        else:
            mat_basetexture = mat_link

        mat_config = MaterialConfig()
        mat_config.Name = mat.name

        if mat_game_is_tm2020:
            if mat.isLibraryMaterial or _is_asset_library_material(mat):
                # new materiallib flow and materials assigned directly from an asset library: explicit "use color" only,
                # otherwise every Custom* asset would export the library's default color
                use_custom_color_attr = mat.useColor
            else:                     # legacy flow
                use_custom_color_attr = mat_use_custom_color and mat_link.lower().startswith("custom")
            mat_config.Link = mat_link
            if use_custom_color_attr:
                mat_config.Color = mat_custom_color
            if mat_use_physicid:
                mat_config.PhysicsId = _valid_enum_value(MaterialId, mat_physic_id, mat.name, "PhysicsId")
            if mat.useGameplayId:
                mat_config.GameplayId = _valid_enum_value(LegacyGameplayId, mat.gameplayId, mat.name, "GameplayId")
            if mat_is_asset and mat_use_gamplay_effect:
                mat_config.GameplayId = _valid_enum_value(LegacyGameplayId, mat_gameplay_effect, mat.name, "GameplayId")
        elif mat_game_is_maniaplanet:
            mat_config.Model = mat.model
            mat_config.BaseTexture = mat_basetexture
            mat_config.PhysicsId = _valid_enum_value(MaterialId, mat_physic_id, mat.name, "PhysicsId")

        first = written.get(mat.name)
        if first is not None:
            _warn(mat.name, _duplicate_material_reason(first[0], mat, first[1] == _material_config_preview(mat, mat_config)))
            continue

        if mat_is_asset and mat.tm_asset_properties.asset_type == "CUSTOMMATERIAL":
            mat_config = _get_custom_material_config(mat, assets)
        else:
            _add_texture_set_assets(mat, mat_config, assets)
        written[mat.name] = (mat, mat_config)
        material_configs.append(mat_config)

    return material_configs


def _material_config_preview(mat: bpy.types.Material, mat_config: MaterialConfig) -> MaterialConfig:
    """config a duplicate material would get, without adding its assets or drop warnings to the export"""
    dropped = list(DROPPED_ASSETS)
    try:
        if getattr(mat, "tm_asset_properties", None) is not None and mat.tm_asset_properties.is_asset \
                and mat.tm_asset_properties.asset_type == "CUSTOMMATERIAL":
            return _get_custom_material_config(mat, {})
        preview = copy.deepcopy(mat_config)
        _add_texture_set_assets(mat, preview, {})
        return preview
    finally:
        DROPPED_ASSETS[:] = dropped


def _material_source(mat: bpy.types.Material) -> str:
    return f"linked from {bpy.path.basename(mat.library.filepath)}" if mat.library else "local"


def _duplicate_material_reason(kept: bpy.types.Material, dup: bpy.types.Material, same_settings: bool) -> str:
    reason = f"material exists twice ({_material_source(kept)} + {_material_source(dup)}), exported once"
    if not same_settings:
        reason += f" with the {_material_source(kept)} settings (the copies differ)"
    return reason + "; Outliner > Blender File > Remap Users to merge"

_ASSET_LIBRARY_MATERIAL_NAME = re.compile(r"(?i)^TM_.+_asset(\.\d{3,})?$")


def _is_asset_library_material(mat: bpy.types.Material) -> bool:
    """material appended from the TM2020 Material Assets Library (tm_asset_id) or the old addon assets library (TM_<link>_asset)"""
    return "tm_asset_id" in mat or bool(_ASSET_LIBRARY_MATERIAL_NAME.match(mat.name))


# assets that could not be resolved by the last generate_item_config(): (asset name, reason), shown after export
DROPPED_ASSETS: list[tuple[str, str]] = []
# values the config generation had to leave out (unknown ids, references to objects that are not exported): (name, reason)
CONFIG_WARNINGS: list[tuple[str, str]] = []


# tree meshes whose UV maps don't fit the kind of their texture sets: (object name, hint), shown after export
TREE_UV_WARNINGS: list[tuple[str, str]] = []


def _warn(name: str, reason: str) -> None:
    entry = (name, reason)
    if entry not in CONFIG_WARNINGS:
        CONFIG_WARNINGS.append(entry)


def check_tree_uv_maps(obj) -> list[str]:
    """hints for a tree mesh whose UV maps don't fit the kind of its texture sets. UV maps are exported by position:
    1 texture, 2 unwrap (Bark) or per-card data (Leaves), 3 extra; the game's trees have at most 3"""
    from ..properties.AssetProperties import (VEGET_UV_DATA, VEGET_UV_RANGE, resolved_veget_kind_id)
    from .Constants import UV_LAYER_NAME_LIGHTMAP
    sets = [s.material.tm_asset_properties.texture_set for s in obj.material_slots
            if s.material is not None and s.material.tm_asset_properties.asset_type == "TEXTURESET"]
    if obj.type != "MESH" or not sets:
        return []
    # invisible meshes (the tree's collision) only feed the collision surface: no visual, no UV maps needed
    if _get_mesh_flags(obj) & MeshFlags.Invisible:
        return []
    kinds = {resolved_veget_kind_id(ts) for ts in sets}
    names = [layer.name for layer in obj.data.uv_layers]
    hints = []
    if len(names) > 3:
        hints.append(f"{len(names)} UV maps, trees use at most 3: {', '.join(names[3:])} not exported")
    if "LEAVES" in kinds and len(kinds) > 1:
        hints.append("mixes Leaves and Bark texture sets: UV maps 2/3 can only mean one (split the mesh)")
        return hints
    kind = next(iter(kinds))
    low, high = VEGET_UV_RANGE[kind]
    label = {"BARK": "Bark", "LEAVES": "Leaves", "BARK_VARIANT": "Bark Variant"}[kind]
    if len(names) < low:
        hints.append(f"{label}: {len(names)} UV map(s), the game's {label.lower()} meshes have {low}"
                     + ("" if low == high else f"-{high}"))
    if len(names) > 1:
        if kind == "LEAVES" and names[1] == UV_LAYER_NAME_LIGHTMAP:
            hints.append("Leaves: UV map 2 'LightMap' is exported as per-card data, not as a lightmap")
        elif kind != "LEAVES" and names[1] == VEGET_UV_DATA:
            hints.append(f"{label}: UV map 2 '{VEGET_UV_DATA}' (leaf data) is exported as the unwrap/lightmap")
    return hints


def _valid_enum_value(enum_cls, value, owner: str, field: str) -> str | None:
    """value of a free text id field, normalized to the enum spelling the converter accepts; None (+ warning) if unknown"""
    value = str(value or "").strip()
    if not value:
        return None
    for member in enum_cls:
        if member.value.lower() == value.lower():
            return member.value
    _warn(owner, f"unknown {field} '{value}', left out")
    return None


def _drop(asset_mat: bpy.types.Material, reason: str) -> None:
    entry = (asset_mat.name, reason)
    if entry not in DROPPED_ASSETS:
        DROPPED_ASSETS.append(entry)


def _asset_ref(asset_mat: bpy.types.Material | None, assets: dict[str, AssetConfig]) -> str | None:
    """asset id (the asset name) of an Image/Bitmap asset, registers it in the assets of the item"""
    if asset_mat is None:
        return None
    if getattr(asset_mat, "is_missing", False):
        lib = asset_mat.library.filepath if asset_mat.library else "?"
        _drop(asset_mat, f"library file missing ({lib})")
        return None
    props = asset_mat.tm_asset_properties
    # The path is derived from the current asset state (same rules as the exporter), so it can never be stale.
    # exported_path is only a fallback: it can be outdated after a rename / moved .blend.
    try:
        if props.asset_type == "IMAGE":
            img = props.image
            if img is None:
                _drop(asset_mat, "no image assigned")
                return None
            path = str(resolve_image_file(img))
            asset = AssetConfig(Id=asset_mat.name, Path=path, Type=AssetType.ImgFile)
        elif props.asset_type == "BITMAP":
            path = str(blend_dir(asset_mat) / gbx_rel_path(asset_mat))
            asset = AssetConfig(Id=asset_mat.name, Path=path, Type=AssetType.Bitmap)
            if not os.path.isfile(path):
                from .InternalGameAssets import is_internal_assets_blend_name
                lib = asset_mat.library
                if lib is not None and is_internal_assets_blend_name(bpy.path.abspath(lib.filepath)):
                    _drop(asset_mat, "Texture.Gbx of the Internal Game Assets not exported yet (Asset Library tab > "
                                     "Open Library .blend, then TM Asset > Export > Export All)")
                else:
                    _drop(asset_mat, "Texture.Gbx not exported yet (Export All in its .blend)")
        elif props.asset_type == "SOUND":
            path = str(blend_dir(asset_mat) / gbx_rel_path(asset_mat))
            asset = AssetConfig(Id=asset_mat.name, Path=path, Type=AssetType.Sound)
            if not os.path.isfile(path):
                _drop(asset_mat, "Sound.Gbx not exported yet (Asset Library > Export in its .blend)")
                return None
        else:
            return None
    except (RuntimeError, ValueError) as e:
        if not props.exported_path:
            _drop(asset_mat, str(e) or "path can't be resolved")
            return None
        asset = AssetConfig(
            Id=asset_mat.name,
            Path=props.exported_path,
            Type={"IMAGE": AssetType.ImgFile, "SOUND": AssetType.Sound}.get(props.asset_type, AssetType.Bitmap),
        )
    # resolve links (Documents/Trackmania -> real folder): the converter writes the item to its real path, and a
    # gbx reference can only be made relative if the asset path is on the same real drive/folder tree
    asset.Path = os.path.realpath(asset.Path)
    assets.setdefault(asset.Id, asset)
    return asset.Id

def _add_texture_set_assets(mat: bpy.types.Material, mat_config: MaterialConfig, assets: dict[str, AssetConfig]) -> None:
    props = getattr(mat, "tm_asset_properties", None)
    if props is None or not props.is_asset or props.asset_type != "TEXTURESET":
        return
    ts = props.texture_set
    mat_config.ColorImage     = _asset_ref(ts.color_image, assets)
    mat_config.NormalImage    = _asset_ref(ts.normal_image, assets)
    mat_config.RoughnessImage = _asset_ref(ts.roughness_image, assets)
    mat_config.DiffuseBitmap   = _asset_ref(ts.color_texture, assets)
    mat_config.NormalBitmap    = _asset_ref(ts.normal_texture, assets)
    mat_config.RoughnessBitmap = _asset_ref(ts.roughness_texture, assets)
    mat_config.Type = MaterialConfigType.TextureSet
    from ..properties.AssetProperties import resolved_veget_kind
    mat_config.VegetMaterialKind = resolved_veget_kind(ts)
    if not (mat_config.ColorImage or mat_config.NormalImage or mat_config.RoughnessImage):
        # the converter only builds a TextureSet from the images (Veget.Images); bitmaps alone are ignored
        _drop(mat, "texture set has no Color/Normal/Roughness image (bitmaps alone are not exported)")

def image_game_path(asset_mat: bpy.types.Material | None) -> str:
    """path of an Image asset inside the game data ("" = unknown): the asset's game_path, else derived for images
    of the internal game assets library (stored there under their game path)"""
    if asset_mat is None:
        return ""
    props = asset_mat.tm_asset_properties
    if props.asset_type != "IMAGE":
        return ""
    if props.game_path.strip():
        return props.game_path.strip()
    from .InternalGameAssets import is_internal_assets_blend_name
    lib = asset_mat.library
    lib_file = os.path.basename(bpy.path.abspath(lib.filepath)) if lib else os.path.basename(bpy.data.filepath)
    img = props.image
    if is_internal_assets_blend_name(lib_file) and img is not None and img.tm_image_asset.rel_path:
        return img.tm_image_asset.rel_path
    return ""


def _fx_bitmap_ref(asset_mat: bpy.types.Material | None, assets: dict[str, AssetConfig]) -> str | None:
    """asset id of a particle fx bitmap (_asset_ref), warns when its image is an uncompressed .dds: the game draws
    no particles with it (round 34: same image as DXT5 shows)"""
    ref = _asset_ref(asset_mat, assets)
    if ref and asset_mat is not None:
        try:
            img = asset_image(asset_mat.tm_asset_properties)
            path = resolve_image_file(img) if img is not None and img.tm_image_asset.rel_path else None
        except (RuntimeError, ValueError, AttributeError):
            path = None
        if path is not None and dds_is_block_compressed(path) is False:
            _warn(asset_mat.name, f"uncompressed .dds ({os.path.basename(path)}): particles with it are invisible "
                                  "in game. Save the image as DXT5 / BC3 with mipmaps (e.g. texconv -f BC3_UNORM)")
    return ref


def _custom_texture_ref(asset_mat: bpy.types.Material | None, assets: dict[str, AssetConfig]) -> str | None:
    """asset id of a custom material texture: a game texture when the image is a game image (nothing is shipped,
    works in shared maps), else the dds file (ImgFile, must lie below Items)"""
    if asset_mat is None:
        return None
    game_path = image_game_path(asset_mat)
    if not game_path:
        ref = _asset_ref(asset_mat, assets)
        asset = assets.get(ref) if ref else None
        if asset is not None and asset.Type == AssetType.ImgFile:
            if not asset.Path.lower().endswith(".dds"):
                _drop(asset_mat, "custom material textures must be .dds files (full mip chain)")
            elif "/items/" not in asset.Path.replace("\\", "/").lower():
                _drop(asset_mat, "custom material textures must lie below the Trackmania Items folder")
        return ref
    asset_id = f"{asset_mat.name}#game"
    assets.setdefault(asset_id, AssetConfig(Id=asset_id, Path=game_path.replace("/", "\\"), Type=AssetType.GameTexture))
    return asset_id


def _get_custom_material_config(mat: bpy.types.Material, assets: dict[str, AssetConfig]) -> MaterialConfig:
    from ..properties.AssetProperties import CUSTOM_MATERIAL_SLOTS, SELFILLUM_SCALE_MODELS, UV_ANIM_MODELS
    cm = mat.tm_asset_properties.custom_material
    cfg = MaterialConfig(Name=mat.name, Type=MaterialConfigType.Custom, Link="", Model=cm.model)
    cfg.PhysicsId = cm.surface_material                 # always written: there is no "no physics"
    cfg.GameplayId = cm.gameplay_effect
    slots = CUSTOM_MATERIAL_SLOTS.get(cm.model, ())
    fields = {"color_image": "ColorImage", "normal_image": "NormalImage",
              "selfillum_image": "SelfIllumImage", "energy_image": "EnergyImage"}
    for prop, field in fields.items():
        if prop in slots:
            setattr(cfg, field, _custom_texture_ref(getattr(cm, prop), assets))
    if not any(getattr(cfg, f) for f in fields.values()):
        _drop(mat, f"custom material ({cm.model}) has no texture")
    if cm.model in SELFILLUM_SCALE_MODELS:
        cfg.SelfIllumScale = cm.selfillum_scale
    if cm.use_tiling:
        cfg.TilingU = cm.tiling_u
        cfg.TilingV = cm.tiling_v
    if len(cm.uv_anims) and cm.model in UV_ANIM_MODELS:   # other models don't animate (kept in the .blend)
        cfg.UvAnims = [UvAnimConfig(Layer=a.layer, Type=a.anim_type, Period=a.period, InputVal=a.input_val,
                                    SpeedU=a.speed_u, SpeedV=a.speed_v, FrameCount=a.frame_count,
                                    FramesX=a.frames_x, FramesY=a.frames_y)
                       for a in cm.uv_anims][:2]   # the game importer uses at most 2
    return cfg


def _veget_tree_name(tree_model: bpy.types.Collection) -> str:
    return tree_model.name

def _get_veget_tree_configs(collection: bpy.types.Collection, objs, assets: dict[str, AssetConfig]) -> list[VegetTreeConfig]:
    """one entry per tree model of the item, the lod distances are the ones of the item.
    emission positions are relative to the tree model (its mesh) and written unchanged"""
    configs: dict[str, VegetTreeConfig] = {}
    for tree_model in get_item_tree_models(collection, objs):
        tree = getattr(tree_model, CollectionProp.VEGET_TREE)
        cfg = VegetTreeConfig(Name=_veget_tree_name(tree_model))
        cfg.AngleMaxRotXZDeg = math.degrees(getattr(tree, "angle_max_rot_xz_deg", 0.0))
        cfg.EnableRandomRotationY = getattr(tree, "enable_random_rotation_y", False)
        cfg.ForceNoCollision = getattr(tree, "force_no_collision", False)
        cfg.ImpostorAllPlanesVisible = getattr(tree, "impostor_all_planes_visible", False)
        cfg.LodDistAtFov90 = getattr(tree, "lod_dist_at_fov90", 100.0)
        cfg.PlaneComputeMode = EPlaneComputeMode(getattr(tree, "plane_compute_mode", 'ZERO'))
        cfg.EnablePropagation = getattr(tree, "enable_propagation", False)
        cfg.ReceivePSSM = getattr(tree, "receive_pssm", True)
        # tree random size (ScaleVar01), independent of propagation despite the config name
        cfg.MaxRandomScaleReductionPerInstance = getattr(tree, "propagation_max_random_scale_reduction_per_instance", 0.1)

        if cfg.EnablePropagation:
            base_color_mat = getattr(tree, "propagation_base_color", None)
            if base_color_mat is not None:
                cfg.PropagationBaseColorBitmap = _asset_ref(base_color_mat, assets)
            normal_mat = getattr(tree, "propagation_normal", None)
            if normal_mat is not None:
                cfg.PropagationNormalBitmap = _asset_ref(normal_mat, assets)
            x, y = getattr(tree, "propagation_atlas_grid", (1, 1))
            cfg.PropagationAtlasGrid = Int2(int(x), int(y))
            cfg.PropagationConeHalfAngleDeg = math.degrees(getattr(tree, "propagation_cone_half_angle_degree", 45.0))

            cfg.PropagationEmissionPositions = [Vec3(pos.value[0], pos.value[1], pos.value[2]) for pos in getattr(tree, "propagation_emission_positions", [])]
            cfg.PropagationEmissionSpawnRadius = getattr(tree, "propagation_emission_spawn_radius", 2.5)
            cfg.PropagationGroundGenPointCount = getattr(tree, "propagation_ground_gen_point_count", 300)
            cfg.PropagationLeafPerSecondCount = getattr(tree, "propagation_leaf_per_second", 20)
            cfg.PropagationLeafSize = getattr(tree, "propagation_leaf_size", 0.1)
        
  

        configs.setdefault(cfg.Name, cfg)
    return list(configs.values())


# -----------------------------
# meshes
# -----------------------------
def _get_mesh_flags(obj: bpy.types.Object) -> MeshFlags:
    flags = MeshFlags.None_
    for prop, flag in (
        (ObjectProp.NON_COLLIDABLE,   MeshFlags.NonCollidable),
        (ObjectProp.INVISIBLE,        MeshFlags.Invisible),
        (ObjectProp.TRIGGER_WAYPOINT, MeshFlags.TriggerWaypoint),
        (ObjectProp.TRIGGER_EFFECT,   MeshFlags.TriggerEffect),
        (ObjectProp.SOCKET,           MeshFlags.Socket),
        (ObjectProp.NO_MERGE,         MeshFlags.SingleMesh),
    ):
        if getattr(obj, prop, False):
            flags |= flag
    return flags

def _get_mesh_configs(objs: list[bpy.types.Object], collection: bpy.types.Collection, variants: VariantResolver) -> list[MeshConfig]:
    mesh_configs = []

    for obj in objs:
        if obj.type != EXPORTABLE_OBJECT_MESH:
            continue

        mesh_cfg = MeshConfig()
        mesh_cfg.Name = obj.name
        mesh_cfg.Variant = variants.of_object(obj)

        mesh_flags = _get_mesh_flags(obj)

        tree_model = get_object_tree_model(obj)
        if tree_model is not None:   # trees can not be triggers, spawns or single meshes
            mesh_flags &= ~(MeshFlags.TriggerWaypoint | MeshFlags.TriggerEffect | MeshFlags.Socket | MeshFlags.SingleMesh)
            mesh_cfg.VegetTree = _veget_tree_name(tree_model)
            for hint in check_tree_uv_maps(obj):
                entry = (obj.name, hint)
                if entry not in TREE_UV_WARNINGS:
                    TREE_UV_WARNINGS.append(entry)

        gameplay_dir = Vector(getattr(obj, ObjectProp.GAMEPLAY_MAIN_DIR, None))
        gameplay_dir.normalize()
        gameplay_strength = getattr(obj, ObjectProp.GAMEPLAY_STRENGTH, 1.0)
        mesh_cfg.GameplayMainDir = Vec3.from_seq(gameplay_dir * gameplay_strength)

        if mesh_flags & MeshFlags.TriggerWaypoint:
            mesh_cfg.WaypointType = _get_waypoint_type(collection)
        if mesh_flags & MeshFlags.TriggerEffect:
            mesh_cfg.TriggerEffect = getattr(obj, ObjectProp.TRIGGER_EFFECT_TYPE, None)

        if getattr(obj, ObjectProp.ENABLE_LODS, False):
            mesh_cfg.Lods = [int(lod.value) for lod in getattr(obj, ObjectProp.LOD_INDEXES, [])]

        if getattr(obj, ObjectProp.OVERRIDE_LIGHTMAP_SIZE, False):
            mesh_cfg.LightmapSize = getattr(obj, ObjectProp.LIGHTMAP_SIZE, None)

        moving_group = get_object_moving_group(obj)
        if moving_group is not None:
            mesh_cfg.MovingGroup = moving_group.name
            mesh_flags |= MeshFlags.Moving

        mesh_cfg.MeshFlags = mesh_flags
        mesh_configs.append(mesh_cfg)

    return mesh_configs


# -----------------------------
# moving groups
# -----------------------------
def _get_sub_anims(anims) -> list[SubAnimFunc]:
    return [SubAnimFunc(Ease=AnimEase(p.ease), Reverse=bool(p.reverse), Duration=max(0, p.duration)) for p in anims]

def _get_moving_group_config(col: bpy.types.Collection, group_names=None, exported_names=None) -> MovingGroupConfig:
    """group_names: moving groups exported with this item, exported_names: objects written into the fbx
    (None: no check). References to anything else would point to nothing in the converter."""
    cfg = MovingGroupConfig()
    cfg.MovingGroupId = col.name
    relative_moving_group = getattr(col, CollectionProp.RELATIVE_MOVING_GROUP, None)
    if relative_moving_group:
        if relative_moving_group == col:
            _warn(col.name, "relative moving group is the group itself, left out")
        elif group_names is not None and relative_moving_group.name not in group_names:
            _warn(col.name, f"relative moving group <{relative_moving_group.name}> is not an exported moving group of this item, left out")
        else:
            cfg.ParentMovingGroupId = relative_moving_group.name
    anchor = getattr(col, CollectionProp.MOVING_ANCHOR, None)
    if anchor:
        if exported_names is not None and anchor.name not in exported_names:
            _warn(col.name, f"anchor <{anchor.name}> is not exported (ignored, icon only or outside the item), left out")
        else:
            cfg.RotationAnchorNode = anchor.name
    cfg.CollisionPlaceholder = {"POINT": "Point", "BELOW": "Below"}.get(
        getattr(get_global_props(), "LI_movingMissingCollision", "NONE"))

    cfg.KinematicModel = KinematicModelConfig(
        CastStaticShadow=getattr(col, CollectionProp.KINEMATIC_CAST_SHADOW),
        IsKinematic=getattr(col, CollectionProp.KINEMATIC_IS_KINEMATIC),
        PeriodicSc=getattr(col, CollectionProp.KINEMATIC_PERIODIC_SC),
        PeriodicScMax=getattr(col, CollectionProp.KINEMATIC_PERIODIC_SC_MAX),
        Phase01=getattr(col, CollectionProp.KINEMATIC_PHASE_01),
        Phase01Max=getattr(col, CollectionProp.KINEMATIC_PHASE_01_MAX),
        TextureId=getattr(col, CollectionProp.KINEMATIC_TEXTURE_ID),
    )

    movement = KinematicMovement()      # a disabled channel (panel toggle) keeps the defaults: no motion
    if getattr(col, CollectionProp.KINEMATIC_HAS_TRANSLATION, True):
        movement.TransAxis = getattr(col, CollectionProp.KINEMATIC_TRANS_AXIS)
        movement.TransMin = getattr(col, CollectionProp.KINEMATIC_TRANS_MIN)
        movement.TransMax = getattr(col, CollectionProp.KINEMATIC_TRANS_MAX)
        movement.TranslationAnims = _get_sub_anims(getattr(col, CollectionProp.KINEMATIC_TRANS_ANIMS))
    if getattr(col, CollectionProp.KINEMATIC_HAS_ROTATION, True):
        movement.RotAxis = getattr(col, CollectionProp.KINEMATIC_ROT_AXIS)
        movement.AngleMinDeg = math.degrees(getattr(col, CollectionProp.KINEMATIC_ROT_MIN))
        movement.AngleMaxDeg = math.degrees(getattr(col, CollectionProp.KINEMATIC_ROT_MAX))
        movement.RotationAnims = _get_sub_anims(getattr(col, CollectionProp.KINEMATIC_ROT_ANIMS))
    if getattr(col, CollectionProp.KINEMATIC_HAS_MOVING_TEXTURE):
        # SubTextures only clamps ids (id >= SubTextures shows SubTextures - 1) and stands in for a PerColumn of 0
        # (in-game test 2026-12-15, Items/Claude/FlipbookNumTextures): the grid size never clamps an id that fits
        per_line, per_column, count = flipbook_grid(col)
        movement.MovingTexture = MovingTextureConfig(
            SubTextures=count,
            SubTexturesPerLine=per_line,
            SubTexturesPerColumn=per_column,
            TopToBottom=getattr(col, CollectionProp.KINEMATIC_MOVING_TEXTURE_TOP_TO_BOTTOM),
            TextureAnims=[
                TextureAnim(TextureID=int(p.textureIndex), Duration=int(p.duration))
                for p in getattr(col, CollectionProp.KINEMATIC_MOVING_TEXTURE_ANIMS)
            ],
        )
    cfg.KinematicMovement = movement
    return cfg

def _get_moving_group_configs(collection: bpy.types.Collection, instanced_collections=(), objs=None) -> list[MovingGroupConfig]:
    groups = get_item_moving_groups(collection)
    known = {c.name for c in groups}
    groups += [c for c in get_instanced_moving_groups(list(instanced_collections)) if c.name not in known]
    groups = [col for col in groups if is_moving_group_collection(col)]
    group_names = {col.name for col in groups}
    exported_names = None
    if objs is not None:
        # same rule as the fbx selection (ItemsExportV2._export_item_FBX)
        exported_names = {o.name for o in objs
                          if not getattr(o, ObjectProp.IGNORE, False) and not getattr(o, ObjectProp.ICON_ONLY, False)
                          and not o.name.lower().startswith("delete")}
        # everything inside instanced collections is written by the fbx exporter as instance copies (empties too)
        for inst_col in instanced_collections:
            exported_names.update(o.name for o in inst_col.all_objects)
    return [_get_moving_group_config(col, group_names, exported_names) for col in groups]
