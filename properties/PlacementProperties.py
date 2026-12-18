import bpy
from bpy.props import *

from ..properties.PlacementPatchProperties import CompatiblePatchGroupProperty, PlacementPatchProperties
from ..properties.Functions import getSimpleGridParams
from ..utils.Constants import PLACEMENT_SIZE_GROUPS


# Size Group dropdown: a view on ST_sizeGroup (the stored string, exported/saved as before)
_SIZE_NONE, _SIZE_OTHER = 100, 101

def _size_group_items():
    items = []
    for i, (name, x, y, z, used_by) in enumerate(PLACEMENT_SIZE_GROUPS):
        size = f"{x:g} x {y:g} x {z:g} m" if y else f"{x:g} x {z:g} m"
        desc = f"Footprint {size} (Z across the block's attachment strip; must fit it to snap)"
        desc += f". Vanilla: {used_by}" if used_by else ". Not used by vanilla items"
        items.append((name, name, desc, "NONE", i))
    items.append(("NONE", "None", "No size group: the item never snaps to blocks", "ERROR", _SIZE_NONE))
    items.append(("OTHER", "Other", "A name that is not in the game's size table: the item never snaps to blocks", "ERROR", _SIZE_OTHER))
    return items

SIZE_GROUP_ITEMS = _size_group_items()
_SIZE_INDEX = {s[0]: i for i, s in enumerate(PLACEMENT_SIZE_GROUPS)}

def _get_size_group(self):
    value = self.ST_sizeGroup
    if not value:
        return _SIZE_NONE
    return _SIZE_INDEX.get(value, _SIZE_OTHER)

def _set_size_group(self, value):
    if value == _SIZE_NONE:
        self.ST_sizeGroup = ""
    elif value != _SIZE_OTHER:               # "Other" keeps the current custom name
        self.ST_sizeGroup = PLACEMENT_SIZE_GROUPS[value][0]


class PivotsProperties(bpy.types.PropertyGroup):
    """trackmania properties generated for pivots/magnets (item xml)"""
    FV_position   : FloatVectorProperty(name="Pivot Position", size=3, subtype='XYZ', default=(0.0, 0.0, 0.0), step=100)
    FV_rotation   : FloatVectorProperty(name="Pivot Rotation", size=3, subtype='EULER', default=(0.0, 0.0, 0.0), step=100)


    # NU_pivotX   : FloatProperty(name="X", default=0.0, min=-1024, max=1024, soft_min=-8, soft_max=8, step=10)
    # NU_pivotY   : FloatProperty(name="Y", default=0.0, min=-1024, max=1024, soft_min=-8, soft_max=8, step=10)
    # NU_pivotZ   : FloatProperty(name="Z", default=0.0, min=-1024, max=1024, soft_min=-8, soft_max=8, step=10)

    # NU_pivotRotX   : FloatProperty(name="X", default=0.0, min=0, max=360, soft_min=0, soft_max=360, step=10)
    # NU_pivotRotY   : FloatProperty(name="Y", default=0.0, min=0, max=360, soft_min=0, soft_max=360, step=10)
    # NU_pivotRotZ   : FloatProperty(name="Z", default=0.0, min=0, max=360, soft_min=0, soft_max=360, step=10)


def _set_CB_alignToWorldDir_when_set_interior(self, context):
    if self.CB_alignToInterior is True:
        self.CB_alignToWorldDir = False

def _set_CB_alignToInterior_when_set_world(self, context):
    if self.CB_alignToWorldDir is True:
        self.CB_alignToInterior = False

def _updateGridAndLevi(self, context) -> None:
    place_xy = self.NU_gridAndLeviX
    place_z  = self.NU_gridAndLeviY
    self.NU_gridX = place_xy
    self.NU_gridY = place_z
    self.NU_leviX = place_xy
    self.NU_leviY = place_z
    
    offset_xy = self.NU_gridAndLeviOffsetX
    offset_z  = self.NU_gridAndLeviOffsetY
    self.NU_gridXoffset = offset_xy
    self.NU_gridYoffset = offset_z
    self.NU_leviXoffset = offset_xy
    self.NU_leviYoffset = offset_z

SIMPLE_OR_ADVANCED_ITEMS = [
    ('SIMPLE',  "Simple",  "Minimal settings"),
    ('ADVANCED', "Advanced", "Advanced settings"),
]

class PlacementProperties(bpy.types.PropertyGroup):
    LI_simpleOrAdvanced     : EnumProperty(items=SIMPLE_OR_ADVANCED_ITEMS)
    LI_simpleGridXY         : EnumProperty(items=getSimpleGridParams(),  default='16')
    LI_simpleGridZ          : EnumProperty(items=getSimpleGridParams(), default='8')
    CB_syncGridLevi         : BoolProperty(name="Sync Grid & Levi steps",   default=True)
    NU_gridAndLeviX         : FloatProperty(name="Sync X",          default=16.0,       min=0,    soft_max=256, step=100, update=_updateGridAndLevi)
    NU_gridAndLeviY         : FloatProperty(name="Sync Y",          default=8.0,       min=0,    soft_max=256, step=100, update=_updateGridAndLevi)
    NU_gridAndLeviOffsetX   : FloatProperty(name="Sync X",          default=0.0,  soft_min=-256, soft_max=256, step=100, update=_updateGridAndLevi)
    NU_gridAndLeviOffsetY   : FloatProperty(name="Sync Y",          default=0.0,  soft_min=-256, soft_max=256, step=100, update=_updateGridAndLevi)
    NU_gridX                : FloatProperty(name="X Grid",          default=16.0,       min=0,    soft_max=256, step=100)
    NU_gridXoffset          : FloatProperty(name="X Offset",        default=0.0,  soft_min=-256, soft_max=256, step=100)
    NU_gridY                : FloatProperty(name="Y Grid",          default=8.0,       min=0,    soft_max=256, step=100)
    NU_gridYoffset          : FloatProperty(name="Y Offset",        default=0.0,  soft_min=-256, soft_max=256, step=100)
    NU_leviX                : FloatProperty(name="X Levitation",    default=16.0,       min=0,    soft_max=256, step=100)
    NU_leviXoffset          : FloatProperty(name="X Offset",        default=0.0,  soft_min=-256, soft_max=256, step=100)
    NU_leviY                : FloatProperty(name="Y Levitation",    default=8.0,       min=0,    soft_max=256, step=100)
    NU_leviYoffset          : FloatProperty(name="Y Offset",        default=0.0,  soft_min=-256, soft_max=256, step=100)
    CB_ghostMode            : BoolProperty(name="Ghostmode",        default=True, description="Allow item to be placed in ghost mode, ignoring collisions with other items.")
    CB_autoRot              : BoolProperty(name="Auto Rotation",    default=False, description="Automatically rotate item when snapping to pivots.")
    CB_oneAxisRot           : BoolProperty(name="OneAxisRot",       default=False, description="Item can only be rotated around one axis (Z).")
    CB_notOnItem            : BoolProperty(name="Not on Item",      default=False, description="Prevent item placement on other items.")
    CB_hasPath              : BoolProperty(name="Has Path",        default=False, description="HasPath effect is not discovered yet!")
    CB_attachment_placement_only     : BoolProperty(name="Attachment Placement Only", default=False, description="Items can only be placed with attachment configuration, preventing free placement.")
    CB_pivots               : BoolProperty(name="Pivots (ingame Q Key)",default=True)
    CB_pivotSwitch          : BoolProperty(name="Pivot switch",     default=False)
    NU_pivotSnapDis         : FloatProperty(name="Pivot snap distance", default=0.0,  min=0, soft_max=256, step=100)

    CB_placementCube        : BoolProperty(name="Placement Cube", default=False, description="Prevent item placement within the cube.")
    NU_cubeSize             : FloatProperty(name="Cube Size", default=0.0,  min=0, soft_max=256, step=100)
    PT_cubeCenter           : FloatVectorProperty(name="Cube Center", size=3, subtype='XYZ', default=(0.0, 0.0, 0.0), step=100)
    CB_attachmentConfiguration     : BoolProperty(name="Attachment Configuration", default=False, description="Enable attachment pattern for item placement onto blocks.")
    
    ST_sizeGroup            : StringProperty(name="Size Group",    default="0x0")
    LI_sizeGroup            : EnumProperty(name="Size Group", items=SIZE_GROUP_ITEMS, get=_get_size_group, set=_set_size_group,
                                           description="Item footprint used when attaching to blocks: it must fit the block's attachment strip")
    CB_alwaysUp             : BoolProperty(name="Always Up",    default=False, description="Ensure items are always oriented upright during patch placement.")
    CB_alignToInterior      : BoolProperty(name="Align to Interior", default=False, description="Align items to the interior during patch placement.", update=_set_CB_alignToWorldDir_when_set_interior)
    CB_alignToWorldDir      : BoolProperty(name="Align to World Dir", default=False, description="Align items to the given world direction during patch placement.", update=_set_CB_alignToInterior_when_set_world)
    PT_worldDir             : FloatVectorProperty(name="World Dir", size=3, subtype='XYZ', default=(0.0, -1.0, 0.0), step=100)
    LI_compatibleGroups     : CollectionProperty(name="Compatible Groups", type=CompatiblePatchGroupProperty, description="Select compatible groups for item patch attachments.",)
    NU_compatibleGroups_index : IntProperty(name="Compatible Groups Index", default=-1)

    LI_patchLayouts         : CollectionProperty(name="Patch Layouts", type=PlacementPatchProperties, description="Define layouts for item patches.",)
    NU_patchLayouts_index   : IntProperty(name="Patch Layouts Index", default=-1)

    LI_pivots                : CollectionProperty(name="Pivots", type=PivotsProperties, description="Define pivot points for item placement.",)
    LI_magnets               : CollectionProperty(name="Magnets", type=PivotsProperties, description="Define magnet points for item placement.",)


