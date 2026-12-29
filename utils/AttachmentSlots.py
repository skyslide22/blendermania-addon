"""Attachment slots: slot storage collection and the migration of the old attachment collections.

Old structure: `_attachments_` collection > `_attachment_` collections (layout + options), points = empties and
particle emitters inside each. New structure: slots on the item / variant collection (CollectionProp.ATTACHMENT_SLOTS),
sources reference objects/collections; helpers live in the `_attachments_` storage collection.

Migration (on file load and when the addon is enabled), per `_attachment_` collection:
  slot on the nearest item / variant above it, same name/layout/options, a Collection of Empties source on the old
  collection when it holds empties, a Particles source per emitter; the old collection becomes a container inside the
  storage. `_attachments_` names get the new infix.
"""
from __future__ import annotations

import re

import bpy
from bpy.app.handlers import persistent

from ..properties.AttachmentProperties import SOURCE_COLLECTION, SOURCE_PARTICLES
from ..properties.PropertyIdentifiers import CollectionProp, ObjectProp
from . import Constants as C
from .CollectionTypes import get_collection_type_def, get_type_def, is_collection_of_type


# -----------------------------
# storage
# -----------------------------
def get_slot_storage(owner: bpy.types.Collection) -> bpy.types.Collection | None:
    """the _attachments_ collection directly inside the owner, None if there is none"""
    return next((c for c in owner.children if is_collection_of_type(c, C.COLLECTION_GROUP_ATTACHMENTS)), None)


def get_or_create_slot_storage(owner: bpy.types.Collection) -> bpy.types.Collection:
    storage = get_slot_storage(owner)
    if storage is None:
        storage = bpy.data.collections.new("Helpers")
        owner.children.link(storage)
        setattr(storage, CollectionProp.COLLECTION_TYPE, C.COLLECTION_GROUP_ATTACHMENTS)   # also adds the name infix
    return storage


# containers inside the storage that hold a slot's helper objects: found by key (custom property "tm_slot_keys",
# comma separated), never by name - slots and collections can be renamed independently
CONTAINER_KEY_PROP = "tm_slot_keys"
PATCHES_KEY = "patches"

def slot_key(slot) -> str:
    if not slot.uid:
        import uuid
        slot.uid = uuid.uuid4().hex[:12]
    return slot.uid

def link_container(container: bpy.types.Collection, key: str) -> None:
    keys = [k for k in str(container.get(CONTAINER_KEY_PROP, "")).split(",") if k]
    if key not in keys:
        container[CONTAINER_KEY_PROP] = ",".join(keys + [key])

def find_container(owner: bpy.types.Collection, key: str) -> bpy.types.Collection | None:
    storage = get_slot_storage(owner)
    if storage is None:
        return None
    for col in storage.children_recursive:
        if key in str(col.get(CONTAINER_KEY_PROP, "")).split(","):
            return col
    return None

def get_or_create_container(owner: bpy.types.Collection, key: str, name: str) -> bpy.types.Collection:
    """the container of a slot (key = slot_key) or of the patches (PATCHES_KEY) in the owner's storage"""
    col = find_container(owner, key)
    if col is None:
        col = bpy.data.collections.new(name)
        get_or_create_slot_storage(owner).children.link(col)
        setattr(col, CollectionProp.COLLECTION_TYPE, C.COLLECTION_GROUP_CONTAINER)
        link_container(col, key)
    return col


def container_display_name(name: str) -> str:
    """collection name without type infixes and Blender's .001 suffix"""
    from .CollectionTypes import TYPES_WITH_INFIX, all_infixes
    for d in TYPES_WITH_INFIX:
        for infix in all_infixes(d):
            name = name.replace(infix, "")
    base, dot, num = name.rpartition(".")
    if dot and num.isdigit() and len(num) == 3:
        name = base
    return name.strip(" _")


def _container_keys(col: bpy.types.Collection) -> list[str]:
    return [k for k in str(col.get(CONTAINER_KEY_PROP, "")).split(",") if k]


def slot_container(owner: bpy.types.Collection, slot) -> bpy.types.Collection:
    """the collection new helper objects of a slot go into: one named after the slot.
    A slot duplicated with "+" carries the uid of its original: it gets its own uid first. When the slot's container
    is shared (preset containers), a sub collection named after the slot takes over the key (sources keep pointing at
    their objects, wherever they are). The slot's own container follows a renamed slot."""
    slots = getattr(owner, CollectionProp.ATTACHMENT_SLOTS).slots
    if slot.uid and any(s.uid == slot.uid for s in slots if s.as_pointer() != slot.as_pointer()):
        slot.uid = ""
    key = slot_key(slot)
    name = slot.name.strip() or f"Layout {slot.layout}"
    col = find_container(owner, key)
    if col is None:
        return get_or_create_container(owner, key, name)
    if _container_keys(col) == [key]:
        shown = container_display_name(col.name)
        if shown != name and shown and shown in col.name:
            col.name = col.name.replace(shown, name, 1)     # keeps the type infix
        return col
    sub = bpy.data.collections.new(name)
    col.children.link(sub)
    setattr(sub, CollectionProp.COLLECTION_TYPE, C.COLLECTION_GROUP_CONTAINER)
    col[CONTAINER_KEY_PROP] = ",".join(k for k in _container_keys(col) if k != key)
    link_container(sub, key)
    return sub


# -----------------------------
# migration
# -----------------------------
def _parents(col: bpy.types.Collection) -> list[bpy.types.Collection]:
    return [c for c in bpy.data.collections if col.name in c.children]


def _owner_above(col: bpy.types.Collection) -> bpy.types.Collection | None:
    """nearest variant or item (non group) collection above col"""
    seen = {col.name}
    parents = _parents(col)
    while parents:
        parent = parents[0]
        if parent.name in seen:
            return None
        seen.add(parent.name)
        type_def = get_collection_type_def(parent)
        if parent and (type_def.id == C.COLLECTION_GROUP_VARIANT or not type_def.is_group):
            return parent
        parents = _parents(parent)
    return None


def _plain_name(name: str) -> str:
    name = re.sub(re.escape(get_type_def(C.COLLECTION_GROUP_ATTACHMENT).infix), "", name, flags=re.IGNORECASE)
    if name.startswith(C.SPECIAL_NAME_PREFIX_IGNORE):
        name = name[len(C.SPECIAL_NAME_PREFIX_IGNORE):]
    return name.strip("_ ") or "Slot"


def _copy_options(src, dst) -> None:
    dst.options.clear()
    for option in src.options:
        new = dst.options.add()
        for entry in option.entries:
            e = new.entries.add()
            e.key, e.value, e.intValue = entry.key, entry.value, entry.intValue


def _rename_legacy_storage(col: bpy.types.Collection) -> bool:
    type_def = get_type_def(C.COLLECTION_GROUP_ATTACHMENTS)
    for legacy in type_def.legacy_infixes:
        if legacy.lower() in col.name.lower():
            col.name = re.sub(re.escape(legacy), type_def.infix, col.name, flags=re.IGNORECASE)
            return True
    return False


def migrate_old_attachments() -> int:
    """convert every old _attachment_ collection of this file into a slot; returns the number of slots made"""
    made = 0
    for col in list(bpy.data.collections):
        if col.library is not None:
            continue
        if is_collection_of_type(col, C.COLLECTION_GROUP_ATTACHMENTS):
            _rename_legacy_storage(col)
            continue
        if not is_collection_of_type(col, C.COLLECTION_GROUP_ATTACHMENT):
            continue
        owner = _owner_above(col)
        if owner is None:
            print(f"Blendermania: old attachment '{col.name}' has no item above it, not converted")
            continue
        old = getattr(col, CollectionProp.ATTACHMENT)
        slot = getattr(owner, CollectionProp.ATTACHMENT_SLOTS).slots.add()
        slot.name = _plain_name(col.name)
        slot.layout = old.layout
        _copy_options(old, slot)
        slot.show_placeholder = not bool(col.get("tm_placeholder_hidden", False))

        objs = [o for o in col.all_objects if not getattr(o, ObjectProp.IGNORE, False)]
        if any(o.type == 'EMPTY' and o.instance_type != 'COLLECTION' for o in objs):
            source = slot.sources.add()
            source.kind = SOURCE_COLLECTION
            source.collection = col
        for o in sorted((o for o in objs if o.particle_systems), key=lambda o: o.name):
            source = slot.sources.add()
            source.kind = SOURCE_PARTICLES
            source.object = o

        # the old collection stays as an organising container inside the storage
        setattr(col, CollectionProp.COLLECTION_TYPE, C.COLLECTION_GROUP_CONTAINER)
        link_container(col, slot_key(slot))
        made += 1
        print(f"Blendermania: old attachment '{col.name}' -> slot '{slot.name}' on '{owner.name}'")
    return made


@persistent
def _on_load_post(_):
    try:
        migrate_old_attachments()
    except Exception as e:   # never block loading a file
        print(f"Blendermania: attachment migration failed: {e}")


def _migrate_open_file():
    _on_load_post(None)
    return None   # timer: run once


@persistent
def _clear_cache(_scene=None, depsgraph=None):
    from .Attachments import clear_matrix_cache
    clear_matrix_cache(depsgraph)


def register_attachment_slots():
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    for handlers in (bpy.app.handlers.depsgraph_update_post, bpy.app.handlers.frame_change_post):
        if _clear_cache not in handlers:
            handlers.append(_clear_cache)
    bpy.app.timers.register(_migrate_open_file, first_interval=0.0)   # file already open when the addon is enabled


def unregister_attachment_slots():
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    for handlers in (bpy.app.handlers.depsgraph_update_post, bpy.app.handlers.frame_change_post):
        if _clear_cache in handlers:
            handlers.remove(_clear_cache)
    if bpy.app.timers.is_registered(_migrate_open_file):
        bpy.app.timers.unregister(_migrate_open_file)
