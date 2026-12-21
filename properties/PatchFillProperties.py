"""PatchFill: the fill rule of a patch (game: NPlugItemPlacement PatchLayout without its group filter).

Shared by the PlacementClass patch layouts (PlacementPatchProperties) and, later, by curve sources of attachment
slots. The fields are added to every owner with `with_patch_fill`, so they keep their names on the owner (existing
.blend data of the patch layouts stays valid). Mapping to/from the config and sampling: utils/PatchFill.py.
"""
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty

from ..utils.Constants import CHAR_HORIZONTAL, CHAR_LEFT, CHAR_RIGHT, CHAR_VERTICAL


FILL_ALIGN_ITEMS = [
    ('FRONT', CHAR_RIGHT + " Front", "Align items from the front"),
    ('CENTER', CHAR_HORIZONTAL + " Center", "Align items from the center"),
    ('BACK', CHAR_LEFT + " Back", "Align items from the back"),
]
FILL_DIR_ITEMS = [
    ('LEFT/RIGHT', CHAR_HORIZONTAL + " Left/Right", "Fill items from the left/right"),
    ('FRONT/BACK', CHAR_VERTICAL + " Front/Back", "Fill items from the front/back"),
]

# names of the PatchFill fields, in ui order
PATCH_FILL_FIELDS = (
    "autoItemCount", "itemCount", "itemSpacing", "fillAlignment", "fillDirection",
    "normedPos", "altitude", "fillOffsetU", "fillOffsetV",
)


def patch_fill_annotations() -> dict:
    """fresh property definitions of the PatchFill fields (a definition can't be shared between two classes)"""
    return {
        "autoItemCount": BoolProperty(
            name="Auto Item Count",
            description="Automatically determine item count in this patch from spacing.",
            default=True),
        "itemCount": IntProperty(
            name="Item Count",
            description="Number of items to place in this patch",
            default=0, min=0, step=1),
        "itemSpacing": FloatProperty(
            name="Item Spacing",
            description="Spacing between items in this patch",
            default=0.0, soft_min=0, step=100.0),
        "fillAlignment": EnumProperty(
            name="Fill Alignment",
            description="Alignment of items in this patch.",
            items=FILL_ALIGN_ITEMS, default='CENTER'),
        "fillDirection": EnumProperty(
            name="Fill Direction",
            description="Direction to fill items in this patch.",
            items=FILL_DIR_ITEMS, default='LEFT/RIGHT'),
        "fillOffsetU": FloatProperty(
            name="Fill Offset U",
            description="Offset in the left/right direction before filling items in this patch.",
            default=0.0, step=100),
        "fillOffsetV": FloatProperty(
            name="Fill Offset V",
            description="Offset in the front/back direction before filling items in this patch.",
            default=0.0, step=100),
        "normedPos": FloatProperty(
            name="Horizontal Position",
            description="Horizontal position of the item in this patch",
            subtype='FACTOR', default=0.5, min=0, max=1),
        "altitude": FloatProperty(
            name="OffsetV",
            description="Altitude of the item in this patch",
            default=0, step=1.0),
    }


def with_patch_fill(cls):
    """class decorator: adds the PatchFill fields to a PropertyGroup (before its own fields)"""
    cls.__annotations__ = {**patch_fill_annotations(), **cls.__dict__.get("__annotations__", {})}
    return cls


@with_patch_fill
class PatchFillProperties(bpy.types.PropertyGroup):
    """a standalone PatchFill (curve sources of attachment slots)"""
    pass
