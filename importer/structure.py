"""Collection layout helpers for the import steps (item / variant / moving group / tree model / attachments).

The collection type is set through CollectionProp.COLLECTION_TYPE, which also adds the type's name infix and
outliner color, exactly like the toggle buttons in the panels do.
"""
from __future__ import annotations

import bpy

from ..properties.PropertyIdentifiers import CollectionProp


def new_collection(parent: bpy.types.Collection, name: str, type_id: str | None = None) -> bpy.types.Collection:
    col = bpy.data.collections.new(name)
    parent.children.link(col)
    if type_id is not None:
        setattr(col, CollectionProp.COLLECTION_TYPE, type_id)
    return col


def move_object(obj: bpy.types.Object, target: bpy.types.Collection) -> None:
    """obj ends up in target only (children of a parented object follow on their own)"""
    if target not in obj.users_collection:
        target.objects.link(obj)
    for col in list(obj.users_collection):
        if col != target:
            col.objects.unlink(obj)


def owner_collection(ctx, variant: str | None) -> bpy.types.Collection:
    """where an element of a variant goes: its variant collection, shared elements stay in the item"""
    if variant and variant in ctx.variant_collections:
        return ctx.variant_collections[variant]
    if variant:
        ctx.warn(f"variant '{variant}' is not in the config, element kept in the item")
    return ctx.collection
