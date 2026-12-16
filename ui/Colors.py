"""
Colors of everything the add-on draws or shows itself: viewport / UV editor overlays, gizmos, preview placeholders and
the viewport colors of map helper objects. Change the look here, not where it is drawn.

An entry is an RGBA tuple, or a ThemeColor: a color of the user's Blender theme (HIGHLIGHT = the blue of pressed /
selected buttons), so overlays match the panels, e.g. the playing row of the moving group lists. Resolve any entry
with rgba(entry) when drawing; ThemeColor.with_alpha() derives fills / outlines from one color.
"""
from __future__ import annotations

import bpy


class ThemeColor:
    """color read from the active Blender theme when drawing (follows theme changes), fallback without a theme"""

    def __init__(self, path: str, fallback: tuple, alpha: float | None = None):
        self.path = path            # attribute path below preferences.themes[0], e.g. "user_interface.wcol_tool.inner_sel"
        self.fallback = fallback
        self.alpha = alpha          # None: the theme's own alpha

    def with_alpha(self, alpha: float) -> "ThemeColor":
        return ThemeColor(self.path, self.fallback, alpha)

    def rgba(self) -> tuple[float, float, float, float]:
        try:
            value = bpy.context.preferences.themes[0]
            for part in self.path.split("."):
                value = getattr(value, part)
            color = tuple(value)
        except (AttributeError, IndexError, TypeError):
            color = tuple(self.fallback)
        if len(color) == 3:
            color = (*color, 1.0)
        return color[:3] + (self.alpha,) if self.alpha is not None else color


def rgba(entry) -> tuple[float, float, float, float]:
    """RGBA of a registry entry (tuple or ThemeColor)"""
    if isinstance(entry, ThemeColor):
        return entry.rgba()
    return tuple(entry) if len(entry) == 4 else (*entry, 1.0)


# ---------- common ----------
# Blender's highlight blue: pressed buttons (the playing row of the moving group lists is a pressed button)
HIGHLIGHT = ThemeColor("user_interface.wcol_tool.inner_sel", (0.278, 0.447, 0.702, 1.0))
TEXT = (1.0, 1.0, 1.0, 0.95)
TEXT_DIM = (0.7, 0.7, 0.7, 0.6)
TEXT_ON_HIGHLIGHT = (1.0, 1.0, 1.0, 1.0)

# ---------- UV editor: atlas overlay / cell view (utils/AtlasUvOverlay.py) ----------
ATLAS_GRID = (1.0, 1.0, 1.0, 0.55)              # cell borders
ATLAS_UNREACHABLE = (0.0, 0.0, 0.0, 0.35)       # cells beyond the texture / frame count
ATLAS_CURRENT_FILL = HIGHLIGHT.with_alpha(0.3)  # the cell the preview shows
ATLAS_CURRENT_OUTLINE = HIGHLIGHT.with_alpha(1.0)
ATLAS_LABEL = TEXT                              # cell numbers the animation plays
ATLAS_LABEL_UNUSED = TEXT_DIM                   # cell numbers it never plays
ATLAS_LABEL_CURRENT = TEXT_ON_HIGHLIGHT
CELL_VIEW_FRAME = HIGHLIGHT.with_alpha(0.9)     # frame around UV 0..1 in cell view
CELL_VIEW_LABEL = HIGHLIGHT.with_alpha(1.0)

# ---------- viewport gizmos / overlays ----------
GAMEPLAY_DIR_ARROW = (1.0, 0.55, 0.1, 1.0)      # gameplay direction arrow (ui/drawers/gameplay_dir.py)
GIZMO_AXIS_X = (1.0, 0.2, 0.32)                 # its drag handles, Blender's axis colors
GIZMO_AXIS_Y = (0.55, 0.86, 0.0)
GIZMO_AXIS_Z = (0.16, 0.55, 1.0)

# ---------- particle fx preview (FX/preview.py) ----------
FX_TREE_PLACEHOLDER = (0.45, 0.8, 0.3)          # falling leaves of a tree model without a base color image

# ---------- map helper objects (viewport colors, utils/maps/) ----------
MAP_BLOCK = (0.35, 0.37, 0.42, 1.0)             # "Map Blocks" placeholders
MAP_MEDIATRACKER = (0.75, 0.3, 0.9, 1.0)        # MediaTracker trigger cells
MAP_STADIUM_GROUND = (0.22, 0.42, 0.18, 1.0)
MAP_STADIUM_GROUND_2 = (0.17, 0.34, 0.14, 1.0)  # checker
MAP_STADIUM_STANDS = (0.55, 0.56, 0.6, 1.0)
MAP_WAYPOINT = {                                # item placeholders per waypoint type
    "None": (0.55, 0.55, 0.6, 1.0),
    "Start": (0.2, 0.75, 0.25, 1.0),
    "Finish": (0.85, 0.2, 0.2, 1.0),
    "Checkpoint": (0.2, 0.45, 0.9, 1.0),
    "StartFinish": (0.65, 0.3, 0.85, 1.0),
}
