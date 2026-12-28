import bpy
from bpy.props import *
from .Functions import has_infix, has_prefix, set_infix, set_name_prefix
from .PropertyFunctions import enum_items, subscribe_to_msgbus
from .PropertyIdentifiers import ObjectProp
from ..utils.Constants import *
from ..utils.ItemsExportV2Models import LegacyGameplayId, MaterialId

# when prop A is turned ON, these props are turned OFF
EXCLUSIVE_PROPERTIES = {
    ObjectProp.NON_COLLIDABLE:    [ObjectProp.INVISIBLE, ObjectProp.SOCKET],
    ObjectProp.INVISIBLE:         [ObjectProp.NON_COLLIDABLE, ObjectProp.SOCKET],
    ObjectProp.SOCKET:            [ObjectProp.NON_COLLIDABLE, ObjectProp.INVISIBLE, ObjectProp.TRIGGER_WAYPOINT, ObjectProp.TRIGGER_EFFECT],
    ObjectProp.TRIGGER_EFFECT:    [ObjectProp.TRIGGER_WAYPOINT, ObjectProp.SOCKET],
    ObjectProp.TRIGGER_WAYPOINT:  [ObjectProp.TRIGGER_EFFECT, ObjectProp.SOCKET],
}

class TM_LodIndex(bpy.types.PropertyGroup):
    value: IntProperty()

def _make_update(prop, extra_update=None):
    def update(self, context):
        if getattr(self, prop):
            for other in EXCLUSIVE_PROPERTIES.get(prop, []):
                if getattr(self, other):
                    setattr(self, other, False)  # may trigger other's update, which returns early (it's OFF now)
        if extra_update:
            extra_update(self, context)
    return update

def _bool(name, desc, prop, update=None):
    return BoolProperty(name=name, description=desc, default=False,
                        update=_make_update(prop, extra_update=update))


def register_object_properties():
    setattr(bpy.types.Object, ObjectProp.NON_COLLIDABLE, _bool("Not Collidable", "Object should not collide", ObjectProp.NON_COLLIDABLE, _update_tm_non_collidable))
    setattr(bpy.types.Object, ObjectProp.INVISIBLE, _bool("Invisible", "Object should not be visible", ObjectProp.INVISIBLE, _update_tm_invisible))
    setattr(bpy.types.Object, ObjectProp.TRIGGER_WAYPOINT, _bool("Trigger Waypoint", "Object is a waypoint trigger", ObjectProp.TRIGGER_WAYPOINT, _update_tm_trigger_waypoint))
    setattr(bpy.types.Object, ObjectProp.TRIGGER_EFFECT, _bool("Trigger Effect", "Object is an effect trigger", ObjectProp.TRIGGER_EFFECT, _update_tm_trigger_effect))
    setattr(bpy.types.Object, ObjectProp.SOCKET, _bool("Spawn", "Object is a spawn point", ObjectProp.SOCKET, _update_tm_socket))
    setattr(bpy.types.Object, ObjectProp.IGNORE, _bool("Ignore", "Object should be ignored", ObjectProp.IGNORE, _update_tm_ignore))
    setattr(bpy.types.Object, ObjectProp.PIVOT, _bool("Pivot", "Object is a pivot point", ObjectProp.PIVOT, _update_tm_pivot))
    setattr(bpy.types.Object, ObjectProp.MAGNET, _bool("Magnet", "Object is a magnet point", ObjectProp.MAGNET, _update_tm_magnet))

    setattr(bpy.types.Object, ObjectProp.ORIGIN, _bool("Origin", "Object is an origin point", ObjectProp.ORIGIN, _update_tm_origin))
    setattr(bpy.types.Object, ObjectProp.NO_MERGE, _bool("No Merge", "Object handled as separate entity within the item receiving its own lightmap", ObjectProp.NO_MERGE, _update_tm_no_merge))
    setattr(bpy.types.Object, ObjectProp.PARTICLE_FX, _bool("FX", "Empty places an FX system (particles, sounds, conditions), edited in the FX panel", ObjectProp.PARTICLE_FX, _update_tm_particle_fx))

    setattr(bpy.types.Object, ObjectProp.TRIGGER_EFFECT_TYPE, EnumProperty(name="Trigger Effect Type", description="Type of trigger effect", items=enum_items(LegacyGameplayId), default=LegacyGameplayId.None_.value,))
    setattr(bpy.types.Object, ObjectProp.GAMEPLAY_MAIN_DIR, FloatVectorProperty(name="Gameplay Main Dir", description="Main direction for gameplay", subtype='XYZ', size=3, default=(0.0, -1.0, 0.0)))
    setattr(bpy.types.Object, ObjectProp.GAMEPLAY_STRENGTH, FloatProperty(name="Gameplay Strength", description="Strength for gameplay effect", default=1.0, min=0.0,  step=100))

    setattr(bpy.types.Object, ObjectProp.ENABLE_LODS, BoolProperty(name="LODs", description="Enable Level of Detail for this object", default=False))
    setattr(bpy.types.Object, ObjectProp.LOD_INDEXES, CollectionProperty(type=TM_LodIndex)) 
    
    setattr(bpy.types.Object, ObjectProp.OVERRIDE_LIGHTMAP_SIZE, _bool("Override Lightmap Size", "Override lightmap size", ObjectProp.OVERRIDE_LIGHTMAP_SIZE))
    setattr(bpy.types.Object, ObjectProp.LIGHTMAP_SIZE, FloatProperty(name="Lightmap Size", description="Lightmap size", default=100.0, soft_min=0.0))

    setattr(bpy.types.Object, ObjectProp.ICON_ONLY, _bool("Icon Only", "Object is only for icon generation", ObjectProp.ICON_ONLY, update=_update_tm_icon_only))


    
    subscribe_to_msgbus(_msgbus_owner, bpy.types.Object, "name", _on_object_renamed)
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    if _on_depsgraph_new_objects not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_new_objects)

def unregister_object_properties():
    if _on_depsgraph_new_objects in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_new_objects)
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    bpy.msgbus.clear_by_owner(_msgbus_owner)

    for prop in ObjectProp:
        if hasattr(bpy.types.Object, prop):
            delattr(bpy.types.Object, prop)


# automatic renames on property change
def _update_tm_ignore(self, context):
    if _syncing: return
    set_name_prefix(self, SPECIAL_NAME_PREFIX_IGNORE, getattr(self, ObjectProp.IGNORE))

def _update_tm_socket(self, context):
    if _syncing: return
    set_name_prefix(self, SPECIAL_NAME_PREFIX_SOCKET, getattr(self, ObjectProp.SOCKET))

def _update_tm_origin(self, context):
    if _syncing: return
    set_infix(self, SPECIAL_NAME_INFIX_ORIGIN, getattr(self, ObjectProp.ORIGIN))

def _update_tm_no_merge(self, context):
    if _syncing: return
    set_infix(self, SPECIAL_NAME_INFIX_NOMERGE, getattr(self, ObjectProp.NO_MERGE))

def _update_tm_particle_fx(self, context):
    if not _syncing:
        set_infix(self, SPECIAL_NAME_INFIX_PARTICLEFX, getattr(self, ObjectProp.PARTICLE_FX))
    if getattr(self, ObjectProp.PARTICLE_FX):
        from ..FX import api as fx_api
        fx_api.init_fx(self)

def _update_tm_pivot(self, context):
    if _syncing: return
    set_infix(self, SPECIAL_NAME_INFIX_PIVOT, getattr(self, ObjectProp.PIVOT))

def _update_tm_magnet(self, context):
    if _syncing: return
    set_infix(self, SPECIAL_NAME_INFIX_MAGNET, getattr(self, ObjectProp.MAGNET))

def _update_tm_trigger_effect(self, context):
    if _syncing: return
    set_infix(self, SPECIAL_NAME_INFIX_TRIGGEREFFECT, getattr(self, ObjectProp.TRIGGER_EFFECT))

def _update_tm_trigger_waypoint(self, context):
    if _syncing: return
    set_infix(self, SPECIAL_NAME_INFIX_TRIGGERWAYPOINT, getattr(self, ObjectProp.TRIGGER_WAYPOINT))

def _update_tm_invisible(self, context):
    if _syncing: return
    set_infix(self, SPECIAL_NAME_INFIX_NOTVISIBLE, getattr(self, ObjectProp.INVISIBLE))

def _update_tm_non_collidable(self, context):
    if _syncing: return
    set_infix(self, SPECIAL_NAME_INFIX_NOTCOLLIDABLE, getattr(self, ObjectProp.NON_COLLIDABLE))

def _update_tm_icon_only(self, context):
    if _syncing: return
    set_name_prefix(self, SPECIAL_NAME_PREFIX_ICON_ONLY, getattr(self, ObjectProp.ICON_ONLY))



# name changes sets property
# syncing to avoid infinite loops
from bpy.app.handlers import persistent

_msgbus_owner = object()
_syncing = False

def _on_object_renamed():
    _sync_objects(bpy.data.objects)    # the msgbus doesn't say which object was renamed

def _sync_objects(objects):
    global _syncing
    if _syncing: return
    _syncing = True
    try:
        for obj in objects:
            # all properties that should be a part of the node name must update here

            # prefixes
            if getattr(obj, ObjectProp.IGNORE) != has_prefix(obj.name, SPECIAL_NAME_PREFIX_IGNORE):
                setattr(obj, ObjectProp.IGNORE, has_prefix(obj.name, SPECIAL_NAME_PREFIX_IGNORE))
            if getattr(obj, ObjectProp.SOCKET) != has_prefix(obj.name, SPECIAL_NAME_PREFIX_SOCKET):
                setattr(obj, ObjectProp.SOCKET, has_prefix(obj.name, SPECIAL_NAME_PREFIX_SOCKET))
            if getattr(obj, ObjectProp.ICON_ONLY) != has_prefix(obj.name, SPECIAL_NAME_PREFIX_ICON_ONLY):
                setattr(obj, ObjectProp.ICON_ONLY, has_prefix(obj.name, SPECIAL_NAME_PREFIX_ICON_ONLY))


            # infixes
            if getattr(obj, ObjectProp.ORIGIN) != has_infix(obj.name, SPECIAL_NAME_INFIX_ORIGIN):
                setattr(obj, ObjectProp.ORIGIN, has_infix(obj.name, SPECIAL_NAME_INFIX_ORIGIN))
            if getattr(obj, ObjectProp.PIVOT) != has_infix(obj.name, SPECIAL_NAME_INFIX_PIVOT):
                setattr(obj, ObjectProp.PIVOT, has_infix(obj.name, SPECIAL_NAME_INFIX_PIVOT))
            if getattr(obj, ObjectProp.MAGNET) != has_infix(obj.name, SPECIAL_NAME_INFIX_MAGNET):
                setattr(obj, ObjectProp.MAGNET, has_infix(obj.name, SPECIAL_NAME_INFIX_MAGNET))
            if getattr(obj, ObjectProp.TRIGGER_EFFECT) != has_infix(obj.name, SPECIAL_NAME_INFIX_TRIGGEREFFECT):
                setattr(obj, ObjectProp.TRIGGER_EFFECT, has_infix(obj.name, SPECIAL_NAME_INFIX_TRIGGEREFFECT))
            if getattr(obj, ObjectProp.TRIGGER_WAYPOINT) != has_infix(obj.name, SPECIAL_NAME_INFIX_TRIGGERWAYPOINT):
                setattr(obj, ObjectProp.TRIGGER_WAYPOINT, has_infix(obj.name, SPECIAL_NAME_INFIX_TRIGGERWAYPOINT))
            if getattr(obj, ObjectProp.NON_COLLIDABLE) != has_infix(obj.name, SPECIAL_NAME_INFIX_NOTCOLLIDABLE):
                setattr(obj, ObjectProp.NON_COLLIDABLE, has_infix(obj.name, SPECIAL_NAME_INFIX_NOTCOLLIDABLE))
            if getattr(obj, ObjectProp.INVISIBLE) != has_infix(obj.name, SPECIAL_NAME_INFIX_NOTVISIBLE):
                setattr(obj, ObjectProp.INVISIBLE, has_infix(obj.name, SPECIAL_NAME_INFIX_NOTVISIBLE))
            if getattr(obj, ObjectProp.NO_MERGE) != has_infix(obj.name, SPECIAL_NAME_INFIX_NOMERGE):
                setattr(obj, ObjectProp.NO_MERGE, has_infix(obj.name, SPECIAL_NAME_INFIX_NOMERGE))
            if getattr(obj, ObjectProp.PARTICLE_FX) != has_infix(obj.name, SPECIAL_NAME_INFIX_PARTICLEFX):
                setattr(obj, ObjectProp.PARTICLE_FX, has_infix(obj.name, SPECIAL_NAME_INFIX_PARTICLEFX))
    finally:
        _syncing = False

_known_objects = {}          # session uid -> name

@persistent
def _on_depsgraph_new_objects(_scene=None, depsgraph=None):
    """new objects (new/duplicate/import) do not trigger the name msgbus, sync them here"""
    global _known_objects
    if depsgraph is not None and len(bpy.data.objects) == len(_known_objects):
        if not depsgraph.id_type_updated('OBJECT'):
            return
        # same number: only updated ones can be new or renamed (never all of the file: this runs on every edit)
        names = {u.id.original.session_uid: u.id.name for u in depsgraph.updates if isinstance(u.id, bpy.types.Object)}
        added = {name for uid, name in names.items() if _known_objects.get(uid) != name}
        _known_objects.update(names)
    else:
        names = {o.session_uid: o.name for o in bpy.data.objects}
        added = {name for uid, name in names.items() if _known_objects.get(uid) != name}
        _known_objects = names
    if added:
        by_name = {}        # one pass: objects.get(name) is a linear search, after loading all names are new
        for obj in bpy.data.objects:
            by_name.setdefault(obj.name, obj)
        _sync_objects([by_name[n] for n in added if n in by_name])   # only the new ones

@persistent
def _on_load_post(_):
    subscribe_to_msgbus(_msgbus_owner, bpy.types.Object, "name", _on_object_renamed)

def sync_object_properties_with_names():
    _on_object_renamed()

