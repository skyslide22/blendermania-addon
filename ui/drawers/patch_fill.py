"""ui of a PatchFill (properties/PatchFillProperties.py): PlacementClass patch layouts, curve sources of attachment slots"""
from ...utils.Constants import CHAR_HORIZONTAL, CHAR_VERTICAL


def draw_patch_fill(layout, fill) -> None:
    row = layout.row(align=True)
    row.prop(fill, "autoItemCount", text="", icon='AUTO', toggle=True)   # tooltip still shows the full name
    count = row.row(align=True)
    count.enabled = not fill.autoItemCount
    count.prop(fill, "itemCount", text="Count")
    row.prop(fill, "itemSpacing", text=CHAR_HORIZONTAL + " Spacing")

    align_row = layout.row(align=True)
    align_row.label(text="Fill Alignment:")
    align_row.prop(fill, "fillAlignment", text="Fill Alignment", expand=True)

    dir_row = layout.row(align=True)
    dir_row.label(text="Fill Direction:")
    dir_row.prop(fill, "fillDirection", text="Fill Direction", expand=True)

    row = layout.row(align=True)
    row.prop(fill, "normedPos", text=CHAR_HORIZONTAL + " Pos (norm)")
    row.prop(fill, "altitude", text=CHAR_VERTICAL + " Vertical Offset")

    row = layout.row(align=True)
    row.prop(fill, "fillOffsetU", text=CHAR_HORIZONTAL + " Fill Offset")
    row.prop(fill, "fillOffsetV", text=CHAR_VERTICAL + " Fill Offset")
