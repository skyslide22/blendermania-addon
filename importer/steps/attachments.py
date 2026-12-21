"""VariantAttachments -> variant attachments (slots) on the item / variant collection (one per config entry: layout + options), each with
a Collection of Empties source: a container in the _attachments_ collection holding one empty per point.

Reverse of utils/Attachments.get_attachment_configs: positions relative to the item origin, rotations XYZ Euler in
degrees. The config is in Blender space (ConfigAxes.ToBlender).
"""
from __future__ import annotations

import math

import bpy
from mathutils import Euler

from ...properties.AttachmentProperties import SOURCE_COLLECTION
from ...properties.PropertyIdentifiers import CollectionProp
from ...utils.Constants import COLLECTION_GROUP_CONTAINER
from ..config import parse_vec3
from ...utils.AttachmentSlots import get_or_create_slot_storage, link_container, slot_key
from ..structure import new_collection, owner_collection
from .variants import set_option_entries

SECTIONS = ("VariantAttachments",)


def _label(attachment: dict, index: int) -> str:
    options = attachment.get("Options") or []
    first = options[0] if options else {}
    text = "_".join(str(v) for v in first.values())[:24] if first else ""
    return text or f"Attachment_{index + 1}"


def apply(ctx) -> None:
    attachments = ctx.config.list("VariantAttachments")
    if not attachments:
        return
    storages: dict = {}   # owner collection -> its slot storage
    for i, attachment in enumerate(attachments):
        owner = owner_collection(ctx, attachment.get("Variant"))
        storage = storages.get(owner.name)
        if storage is None:
            storage = storages[owner.name] = get_or_create_slot_storage(owner)

        label = _label(attachment, i)
        slot = getattr(owner, CollectionProp.ATTACHMENT_SLOTS).slots.add()
        slot.name = label
        slot.layout = max(0, int(attachment.get("Layout", 0) or 0))
        for option in attachment.get("Options") or []:
            set_option_entries(slot.options.add(), option)

        points = new_collection(storage, label, COLLECTION_GROUP_CONTAINER)
        link_container(points, slot_key(slot))
        source = slot.sources.add()
        source.kind = SOURCE_COLLECTION
        source.collection = points

        positions = attachment.get("Positions") or []
        rotations = attachment.get("Rotations") or []
        for j, pos in enumerate(positions):
            empty = bpy.data.objects.new(f"{points.name}_{j + 1:02d}", None)
            empty.empty_display_type = "ARROWS"
            empty.location = parse_vec3(pos) or (0.0, 0.0, 0.0)
            rot = parse_vec3(rotations[j]) if j < len(rotations) else None
            if rot is not None:
                empty.rotation_euler = Euler([math.radians(a) for a in rot], "XYZ")
            points.objects.link(empty)
