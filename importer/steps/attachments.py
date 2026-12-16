"""Attachments -> an Attachments collection with one Attachment collection per definition (layout + options) and one
empty per attachment point.

Reverse of utils/Attachments.get_attachment_configs: points are empties (locator source EMPTIES), positions relative to
the item origin, rotations XYZ Euler in degrees. The config is in Blender space (ConfigAxes.ToBlender).
"""
from __future__ import annotations

import math

import bpy
from mathutils import Euler

from ...properties.PropertyIdentifiers import CollectionProp
from ...utils.Constants import COLLECTION_GROUP_ATTACHMENT, COLLECTION_GROUP_ATTACHMENTS
from ..config import parse_vec3
from ..structure import new_collection, owner_collection
from .variants import set_option_entries

SECTIONS = ("Attachments",)


def _label(attachment: dict, index: int) -> str:
    options = attachment.get("Options") or []
    first = options[0] if options else {}
    text = "_".join(str(v) for v in first.values())[:24] if first else ""
    return text or f"Attachment_{index + 1}"


def apply(ctx) -> None:
    attachments = ctx.config.list("Attachments")
    if not attachments:
        return
    groups: dict = {}   # owner collection -> its Attachments collection
    for i, attachment in enumerate(attachments):
        owner = owner_collection(ctx, attachment.get("Variant"))
        group = groups.get(owner.name)
        if group is None:
            group = groups[owner.name] = new_collection(owner, "Attachments", COLLECTION_GROUP_ATTACHMENTS)

        col = new_collection(group, _label(attachment, i), COLLECTION_GROUP_ATTACHMENT)
        props = getattr(col, CollectionProp.ATTACHMENT)
        props.layout = max(0, int(attachment.get("Layout", 0) or 0))
        props.options.clear()
        for option in attachment.get("Options") or []:
            set_option_entries(props.options.add(), option)

        positions = attachment.get("Positions") or []
        rotations = attachment.get("Rotations") or []
        for j, pos in enumerate(positions):
            empty = bpy.data.objects.new(f"{col.name}_{j + 1:02d}", None)
            empty.empty_display_type = "ARROWS"
            empty.location = parse_vec3(pos) or (0.0, 0.0, 0.0)
            rot = parse_vec3(rotations[j]) if j < len(rotations) else None
            if rot is not None:
                empty.rotation_euler = Euler([math.radians(a) for a in rot], "XYZ")
            col.objects.link(empty)
