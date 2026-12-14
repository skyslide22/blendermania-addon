"""MovingGroups -> Moving Group collections with the kinematic settings; meshes (MeshConfig.MovingGroup) and the
rotation anchor empty are moved into their group, the parent group becomes the relative moving group.

Reverse of ItemConfigBuilder._get_moving_group_config. The config is in Blender space (ConfigAxes.ToBlender), so axes
and values are taken over as they are. A group is created inside the variant of its meshes when they all belong to
one variant, else in the item.
"""
from __future__ import annotations

import math

from ...properties.PropertyIdentifiers import CollectionProp as CP
from ...utils.Constants import COLLECTION_GROUP_MOVING
from ..structure import move_object, new_collection, owner_collection

SECTIONS = ("MovingGroups",)


def apply(ctx) -> None:
    groups = ctx.config.list("MovingGroups")
    if not groups:
        return
    members: dict[str, list] = {}
    for name, mesh_cfg in ctx.config.meshes.items():
        if mesh_cfg.get("MovingGroup") and name in ctx.objects_by_name:
            members.setdefault(mesh_cfg["MovingGroup"], []).append((ctx.objects_by_name[name], mesh_cfg.get("Variant")))

    created = {}
    for group in groups:
        group_id = group.get("MovingGroupId") or "MovingGroup"
        objs = members.get(group_id, [])
        variants = {v for _o, v in objs}
        parent = owner_collection(ctx, variants.pop()) if len(variants) == 1 else ctx.collection
        if len(variants) > 0:
            ctx.warn(f"moving group '{group_id}' has meshes of several variants, created in the item")
        col = new_collection(parent, group_id, COLLECTION_GROUP_MOVING)
        created[group_id] = col
        _apply_settings(ctx, col, group)
        for obj, _variant in objs:
            move_object(obj, col)

        anchor_name = group.get("RotationAnchorNode")
        if anchor_name:
            anchor = ctx.objects_by_name.get(anchor_name)
            if anchor is None:
                ctx.warn(f"moving group '{group_id}': anchor '{anchor_name}' is not in the scene")
            else:
                move_object(anchor, col)
                setattr(col, CP.MOVING_ANCHOR, anchor)

    for group in groups:
        parent_id = group.get("ParentMovingGroupId")
        if parent_id:
            col, parent = created.get(group.get("MovingGroupId")), created.get(parent_id)
            if col is not None and parent is not None:
                setattr(col, CP.RELATIVE_MOVING_GROUP, parent)
            else:
                ctx.warn(f"moving group '{group.get('MovingGroupId')}': parent '{parent_id}' not found")


def _set_enum(ctx, col, prop, value, label):
    if value is None:
        return
    try:
        setattr(col, prop, str(value))
    except TypeError:
        ctx.warn(f"moving group '{col.name}': unknown {label} '{value}'")


def _fill_anims(ctx, collection, anims) -> None:
    collection.clear()
    for anim in anims or []:
        item = collection.add()
        item.reverse = bool(anim.get("Reverse", False))
        item.duration = max(0, int(anim.get("Duration", 0)))
        try:
            item.ease = str(anim.get("Ease", "Constant"))
        except TypeError:
            ctx.warn(f"unknown animation ease '{anim.get('Ease')}'")


def _apply_settings(ctx, col, group: dict) -> None:
    model = group.get("KinematicModel") or {}
    for prop, key in ((CP.KINEMATIC_CAST_SHADOW, "CastStaticShadow"), (CP.KINEMATIC_IS_KINEMATIC, "IsKinematic")):
        if model.get(key) is not None:
            setattr(col, prop, bool(model[key]))
    for prop, key in ((CP.KINEMATIC_PERIODIC_SC, "PeriodicSc"), (CP.KINEMATIC_PERIODIC_SC_MAX, "PeriodicScMax"),
                      (CP.KINEMATIC_PHASE_01, "Phase01"), (CP.KINEMATIC_PHASE_01_MAX, "Phase01Max")):
        if model.get(key) is not None:
            setattr(col, prop, float(model[key]))
    if model.get("TextureId") is not None:
        setattr(col, CP.KINEMATIC_TEXTURE_ID, max(0, int(model["TextureId"])))

    movement = group.get("KinematicMovement") or {}
    _set_enum(ctx, col, CP.KINEMATIC_TRANS_AXIS, movement.get("TransAxis"), "translation axis")
    _set_enum(ctx, col, CP.KINEMATIC_ROT_AXIS, movement.get("RotAxis"), "rotation axis")
    setattr(col, CP.KINEMATIC_TRANS_MIN, float(movement.get("TransMin", 0)))
    setattr(col, CP.KINEMATIC_TRANS_MAX, float(movement.get("TransMax", 0)))
    setattr(col, CP.KINEMATIC_ROT_MIN, math.radians(float(movement.get("AngleMinDeg", 0))))
    setattr(col, CP.KINEMATIC_ROT_MAX, math.radians(float(movement.get("AngleMaxDeg", 0))))
    _fill_anims(ctx, getattr(col, CP.KINEMATIC_TRANS_ANIMS), movement.get("TranslationAnims"))
    _fill_anims(ctx, getattr(col, CP.KINEMATIC_ROT_ANIMS), movement.get("RotationAnims"))
    # toggles off only for channels that are all defaults (export writes the same then)
    setattr(col, CP.KINEMATIC_HAS_TRANSLATION, bool(movement.get("TranslationAnims")
                                                    or float(movement.get("TransMin", 0)) or float(movement.get("TransMax", 0))))
    setattr(col, CP.KINEMATIC_HAS_ROTATION, bool(movement.get("RotationAnims")
                                                 or float(movement.get("AngleMinDeg", 0)) or float(movement.get("AngleMaxDeg", 0))))

    texture = movement.get("MovingTexture")
    setattr(col, CP.KINEMATIC_HAS_MOVING_TEXTURE, bool(texture))
    if texture:
        # the export writes SubTextures = per line x per column: fold a smaller one into the ids (same look in game)
        from ...utils.MovingTexturePreview import fold_sub_textures
        sub_textures = int(texture.get("SubTextures", 0))
        per_line = max(1, int(texture.get("SubTexturesPerLine", 0)))
        # the python model calls it SubTexturePerColumn, C# SubTexturesPerColumn
        per_column = int(texture.get("SubTexturesPerColumn", texture.get("SubTexturePerColumn", 0)))
        steps = texture.get("TextureAnims") or []
        per_column, ids = fold_sub_textures(sub_textures, per_line, per_column,
                                            [max(0, int(a.get("TextureID", 0))) for a in steps])
        setattr(col, CP.KINEMATIC_MOVING_TEXTURE_NUM, per_line * per_column)
        setattr(col, CP.KINEMATIC_MOVING_TEXTURE_PER_LINE, per_line)
        setattr(col, CP.KINEMATIC_MOVING_TEXTURE_PER_COLUMN, per_column)
        setattr(col, CP.KINEMATIC_MOVING_TEXTURE_TOP_TO_BOTTOM, bool(texture.get("TopToBottom", False)))
        anims = getattr(col, CP.KINEMATIC_MOVING_TEXTURE_ANIMS)
        anims.clear()
        for anim, tex_id in zip(steps, ids):
            item = anims.add()
            item.textureIndex = tex_id
            item.duration = max(0, int(anim.get("Duration", 0)))
