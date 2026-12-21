import re

import bpy
from bpy.props import *
from ..utils.Functions import get_global_props
from ..utils.Constants import * 
# fill fields (count, spacing, align, direction, position, offsets): shared PatchFill
from .PatchFillProperties import FILL_ALIGN_ITEMS, FILL_DIR_ITEMS, with_patch_fill


def compatible_group_search(self, context, edit_text):
    # must return an iterable of plain strings
    return [ident for ident in PLACEMENT_KNOWN_PATCH_GROUPS
            if edit_text.lower() in ident.lower()]

# matches the last path segment, e.g. ".validForGroups[0]" or '.patches["Name"]'
_LAST_SEGMENT = re.compile(r'\.[^.\[\]]+(?:\[(?:\d+|"[^"]*")\])?$')

def find_owner_with(prop: bpy.types.PropertyGroup, attr: str):
    """Walk up from a property group until an ancestor has `attr`."""
    id_data = prop.id_data
    path = prop.path_from_id()          # e.g. "tm_props.placement.patches[2].validForGroups[0]"
    while path:
        path = _LAST_SEGMENT.sub("", path, count=1) if _LAST_SEGMENT.search(path) else ""
        if not path:
            break
        parent = id_data.path_resolve(path)
        if hasattr(parent, attr):
            return parent
    return None

def valid_for_group_search(self, context, edit_text):
    try:
        owner = find_owner_with(self, "LI_compatibleGroups")
    except ValueError:                  # not reachable from an ID
        return []
    if owner is None:
        return []

    needle = edit_text.lower()
    return [g.name for g in owner.LI_compatibleGroups if needle in g.name.lower()]

class CompatiblePatchGroupProperty(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(
        name="Group",
        description="Compatible patch group",
        search=compatible_group_search,
        search_options={'SUGGESTION'},  # SUGGESTION = custom text allowed
    )

class PatchGroupRef(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(
        name="Group",
        description="Valid for patch group",
        search=valid_for_group_search,
        search_options={'SUGGESTION'},  # SUGGESTION = custom text allowed
    )

@with_patch_fill
class PlacementPatchProperties(bpy.types.PropertyGroup):
    """one PatchLayout of the item's PlacementClass: a PatchFill + the groups it is valid for"""
    validForGroups: bpy.props.CollectionProperty(
        name="Patch Layouts", 
        type=PatchGroupRef,
        description="For which groups this layout is valid.")

    validForGroups_index: bpy.props.IntProperty(name="Patch Layouts", default=-1)

