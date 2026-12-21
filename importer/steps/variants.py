"""Variants -> item mode Variants + one Variant collection per variant (tags, manual cycle), meshes moved into
their variant. Lights, fx and attachments of a variant are placed by their own steps (structure.owner_collection).

Runs before the moving group / tree model steps: those create their collections inside the variant.
"""
from __future__ import annotations

from ...properties.AttachmentProperties import ATTACHMENT_INT_KEYS
from ...properties.PropertyIdentifiers import CollectionProp
from ...utils.CollectionTypes import ITEM_MODE_VARIANTS
from ...utils.Constants import COLLECTION_GROUP_VARIANT
from ...utils.Variants import get_variant_name
from ..structure import move_object, new_collection, owner_collection

SECTIONS = ("Variants",)


def apply(ctx) -> None:
    variants = ctx.config.list("Variants")
    if variants:
        setattr(ctx.collection, CollectionProp.ITEM_MODE, ITEM_MODE_VARIANTS)
    for variant in variants:
        name = variant.get("Name") or f"Variant_{len(ctx.variant_collections) + 1}"
        col = new_collection(ctx.collection, name, COLLECTION_GROUP_VARIANT)
        if get_variant_name(col) != name:
            # collection names are global: another item has this variant name already. The Gbx has no variant
            # names (the converter numbers them), so the item name makes it unique without losing meaning
            col.name = f"{ctx.collection.name}_{name}"
            setattr(col, CollectionProp.COLLECTION_TYPE, COLLECTION_GROUP_VARIANT)
        props = getattr(col, CollectionProp.VARIANT)
        props.hidden_in_manual_cycle = bool(variant.get("HiddenInManualCycle", False))
        set_option_entries(props.tags, variant.get("Tags") or [])
        ctx.variant_collections[name] = col

    for name, mesh_cfg in ctx.config.meshes.items():
        obj = ctx.objects_by_name.get(name)
        if obj is not None and mesh_cfg.get("Variant"):
            move_object(obj, owner_collection(ctx, mesh_cfg["Variant"]))


def set_option_entries(option, pairs) -> None:
    """key/value pairs into an AttachmentOptionProperties (Slot/PilotSlot are ints, written as 01, 02, ...).
    pairs: dict, or a list of [key, value] (variant tags, duplicate keys allowed)"""
    option.entries.clear()
    items = pairs.items() if isinstance(pairs, dict) else (tuple(p) if isinstance(p, (list, tuple)) else (p.get("Key", ""), p.get("Value", "")) for p in pairs)
    for key, value in items:
        entry = option.entries.add()
        entry.key = str(key)
        if key in ATTACHMENT_INT_KEYS:
            try:
                entry.intValue = int(str(value))
            except ValueError:
                entry.value = str(value)
        else:
            entry.value = str(value)
