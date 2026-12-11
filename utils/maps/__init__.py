"""Map export / import: a map collection (_map_) is mirrored into a .Map.Gbx (plan: Blendermania/Plans/MapExport_Plan.md)."""
import bpy
from bpy.app.handlers import persistent


@persistent
def _on_save_post(_dummy):
    """index of the item collections of this .blend, for Place Item in other files"""
    try:
        from .sources import write_blend_index
        write_blend_index()
    except Exception as err:     # never break saving
        print("Blendermania: writing the map item index failed:", err)


def _map_collection_poll(self, col):
    from ..FunctionsV2 import is_map_collection
    return is_map_collection(col)


def register() -> None:
    from ...properties.MapProperties import MAP_PROPERTY_CLASSES, register_map_properties
    from ...operators.OT_Map import MAP_OPERATOR_CLASSES
    from ...panels.PT_Map import MAP_PANEL_CLASSES
    for cls in (*MAP_PROPERTY_CLASSES, *MAP_OPERATOR_CLASSES, *MAP_PANEL_CLASSES):
        bpy.utils.register_class(cls)
    register_map_properties()
    bpy.types.Scene.tm_map_collection = bpy.props.PointerProperty(
        type=bpy.types.Collection, name="Map Collection", description="Map collection to export",
        poll=_map_collection_poll)
    if _on_save_post not in bpy.app.handlers.save_post:
        bpy.app.handlers.save_post.append(_on_save_post)


def unregister() -> None:
    from ...properties.MapProperties import MAP_PROPERTY_CLASSES, unregister_map_properties
    from ...operators.OT_Map import MAP_OPERATOR_CLASSES
    from ...panels.PT_Map import MAP_PANEL_CLASSES
    from ...operators.OT_Map import unregister_previews
    if _on_save_post in bpy.app.handlers.save_post:
        bpy.app.handlers.save_post.remove(_on_save_post)
    unregister_previews()
    if hasattr(bpy.types.Scene, "tm_map_collection"):
        del bpy.types.Scene.tm_map_collection
    unregister_map_properties()
    for cls in reversed((*MAP_PROPERTY_CLASSES, *MAP_OPERATOR_CLASSES, *MAP_PANEL_CLASSES)):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
