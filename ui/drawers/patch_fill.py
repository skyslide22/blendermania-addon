"""ui of a PatchFill (properties/PatchFillProperties.py): PlacementClass patch layouts, curve sources of attachment slots"""
from ...utils.Constants import CHAR_HORIZONTAL, CHAR_VERTICAL


def _format_spacing(spacings) -> str:
    values = [s for s in spacings if s is not None]
    if not values:
        return "-"
    lo, hi = min(values), max(values)
    return f"{lo:.2f} m" if hi - lo < 0.005 else f"{lo:.2f}-{hi:.2f} m"


def draw_patch_fill(layout, fill, used_spacings=None) -> None:
    """used_spacings: None for fills without the spacing modes (patch layouts), else the spacings the fitted modes
    really use (one per curve line) for the label"""
    row = layout.row(align=True)
    row.prop(fill, "autoItemCount", text="", icon='AUTO', toggle=True)   # tooltip still shows the full name
    count = row.row(align=True)
    count.enabled = not fill.autoItemCount
    count.prop(fill, "itemCount", text="Count")
    row.prop(fill, "itemSpacing", text=CHAR_HORIZONTAL + " Spacing")
    fitted = False
    if used_spacings is not None:
        row.prop(fill, "spacingBoundary", text="", icon='MOD_ARRAY', toggle=True)
        row.prop(fill, "spacingEndpoints", text="", icon='SNAP_VERTEX', toggle=True)
        fitted = fill.spacingBoundary or fill.spacingEndpoints
        if fitted:
            label = row.row(align=True)
            label.ui_units_x = 3.5
            label.label(text="= " + _format_spacing(used_spacings))

    align_row = layout.row(align=True)
    align_row.enabled = not fitted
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
