import bpy

from ...properties.PropertyIdentifiers import CollectionProp
from ...utils.ExportNames import export_path_for_ui, has_export_name, export_name_of


def draw_export_name(layout, collection: bpy.types.Collection) -> None:
    """export name + the path it leads to (only if this collection or a folder above it has one: else it is the outliner)"""
    layout.prop(collection, CollectionProp.EXPORT_NAME, text="Export Name", placeholder=export_name_of(collection))
    path = export_path_for_ui(collection)
    if has_export_name(collection) or path.rsplit("/", 1)[0] != _plain_folder(collection):
        col = layout.column(align=True)
        col.scale_y = 0.8
        col.enabled = False
        col.label(text=f"Items/{path}", icon="FILE_FOLDER")


def _plain_folder(collection: bpy.types.Collection) -> str:
    """folder path made of collection names only"""
    from ...utils.Functions import safe_name, strip_ignore_prefix
    from ...utils.FunctionsV2 import get_parent_collection
    parts, seen, col = [], {collection.name}, get_parent_collection(collection, bpy.context.scene)
    while col is not None and col.name not in seen:
        seen.add(col.name)
        parts.append(safe_name(strip_ignore_prefix(col.name)))
        col = get_parent_collection(col, bpy.context.scene)
    return "/".join(reversed(parts)) if parts else export_name_of(collection)
