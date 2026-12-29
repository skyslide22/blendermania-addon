"""Export name of a collection: the folder / file name it gets in Items instead of its Blender name.

Collection names are unique in a .blend ("Low" twice = "Low" + "Low.001"), folder names in Items don't have to be:
"Peony_Low" and "Willow_Low" can both be exported as a folder "Low". Empty = the Blender name, as always."""
import bpy

from ..properties.PropertyIdentifiers import CollectionProp


def export_name_of(col: bpy.types.Collection) -> str:
    """folder / file name of the collection below Items (allowed characters only)"""
    from .Functions import safe_name, strip_ignore_prefix
    return safe_name(getattr(col, CollectionProp.EXPORT_NAME, "").strip() or strip_ignore_prefix(col.name))


def has_export_name(col: bpy.types.Collection) -> bool:
    return bool(getattr(col, CollectionProp.EXPORT_NAME, "").strip())


def export_path_for_ui(col: bpy.types.Collection) -> str:
    """path below Items for panels (parents come from the ui cache, get_coll_relative_path scans all collections)"""
    from .FunctionsV2 import get_parent_collection
    from .Projects import in_project
    scene, parts, seen = bpy.context.scene, [], set()
    while col is not None and col.name not in seen:
        seen.add(col.name)
        parts.append(export_name_of(col))
        col = get_parent_collection(col, scene)
    return in_project("/".join(reversed(parts)))


def _all_export_paths() -> dict[int, str]:
    """collection pointer -> path below Items of every collection of this file, = get_coll_relative_path, which is too
    slow to ask for thousands of collections"""
    from .Functions import get_coll_relative_path
    from .Projects import in_project
    parents: dict[int, list[bpy.types.Collection]] = {}
    for col in bpy.data.collections:
        for child in col.children:
            parents.setdefault(child.as_pointer(), []).append(col)
    paths: dict[int, str | None] = {}

    def path_of(col: bpy.types.Collection) -> str | None:
        """None: linked into several collections somewhere above"""
        key = col.as_pointer()
        if key not in paths:
            above = parents.get(key, ())
            if len(above) > 1:
                paths[key] = None
            elif above:
                folder = path_of(above[0])
                paths[key] = None if folder is None else f"{folder}/{export_name_of(col)}"
            else:
                paths[key] = export_name_of(col)
        return paths[key]

    local = [c for c in bpy.data.collections if c.library is None]
    return {c.as_pointer(): in_project(path) if (path := path_of(c)) else get_coll_relative_path(c) for c in local}


def find_path_conflicts(cols: list[bpy.types.Collection]) -> dict[str, list[str]]:
    """collection name -> other item collections of this file that would be written to the same Item.Gbx.
    Without export names there are none (Blender names are unique), so nothing is searched then"""
    from .FunctionsV2 import R_PATH_OVERRIDES, is_collection_exportable
    if not any(has_export_name(c) for c in bpy.data.collections):
        return {}
    by_path: dict[str, list[bpy.types.Collection]] = {}
    paths = _all_export_paths()
    for col in bpy.data.collections:
        if col.library is None and col.name not in R_PATH_OVERRIDES:
            by_path.setdefault(paths[col.as_pointer()].lower(), []).append(col)      # Windows ignores the case
    wanted = {c.name for c in cols}
    conflicts = {}
    for same in by_path.values():
        if len(same) > 1 and any(c.name in wanted for c in same):
            items = [c for c in same if is_collection_exportable(c, hidden_ok=True)]         # equal folders are fine
            for c in items if len(items) > 1 else ():
                conflicts[c.name] = [o.name for o in items if o != c]
    return conflicts
