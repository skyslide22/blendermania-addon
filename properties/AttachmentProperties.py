import bpy
from bpy.props import *

from .PatchFillProperties import PatchFillProperties


# mirrors the enums of ItemPlacementUtils (GetPlacement*Tag), values as they are written into the item config
ATTACHMENT_KEY_TYPE        = "Type"
ATTACHMENT_KEY_SIZE        = "Size"
ATTACHMENT_KEY_PILOT_SLOT  = "PilotSlot"
ATTACHMENT_KEY_SLOT        = "Slot"
ATTACHMENT_KEY_PLACEMENT   = "Placement"
ATTACHMENT_KEY_VARIANT     = "Variant"
ATTACHMENT_KEY_MAT_MODIFIER = "MatModifier"

# slots are written as zero padded integers: 01, 02, ...
ATTACHMENT_INT_KEYS = (ATTACHMENT_KEY_SLOT, ATTACHMENT_KEY_PILOT_SLOT)

ATTACHMENT_KNOWN_VALUES: dict[str, tuple[str, ...]] = {
    ATTACHMENT_KEY_TYPE: (
        "Bush", "Cactus", "CherryTree", "Cypress", "CypressDirt", "Fir", "FirSnow", "Flag", "Flower", "Fogger",
        "Lamp", "LightTube", "PalmTree", "PalmTreeSugar", "Pillar", "Plant", "Podium", "Ramp", "Rig", "RoadSign",
        "RotorFrame", "Screen", "Show", "Spectator", "SpringTree", "SupportTruss", "SupportTrussConnector",
        "TrackBarrier", "Tree", "TreeBushy", "TreeFir", "TreePineDead", "TreeThin", "TreeThinBushy",
        "TunnelSupportArch", "TunnelSupportArchCenter", "TunnelSupportHalfArch", "TunnelSupportPillar",
        "TunnelSupportPillarLarge",
    ),
    ATTACHMENT_KEY_SIZE: (
        "16m", "1x1", "2m", "2x1", "32m", "4m", "6x1", "8m", "Big", "Curve1", "Curve2", "Curve3",
        "Medium", "Small", "Tall", "VerySmall",
    ),
    ATTACHMENT_KEY_PLACEMENT: (
        "Back", "BackStage", "Ecotone", "Forest", "Front", "Grove", "PalmEcotone", "PalmForest", "PalmGrove",
        "Show", "ShowFull", "ShowRace", "Synthetic", "Top/Bottom", "Wild",
    ),
    ATTACHMENT_KEY_VARIANT: (
        "A", "B", "C", "D", "DiagCube", "DiagSquare", "E", "F", "In", "Light", "OnTruss", "OnTruss16m",
        "OnTruss8m", "Out", "Speaker", "Str", "Curve",
    ),
    ATTACHMENT_KEY_MAT_MODIFIER: ("Dirt", "Grass", "Ice"),
}

# order in the ui
ATTACHMENT_KNOWN_KEYS = (
    ATTACHMENT_KEY_TYPE,
    ATTACHMENT_KEY_SIZE,
    ATTACHMENT_KEY_PILOT_SLOT,
    ATTACHMENT_KEY_SLOT,
    ATTACHMENT_KEY_PLACEMENT,
    ATTACHMENT_KEY_VARIANT,
    ATTACHMENT_KEY_MAT_MODIFIER,
)


def format_attachment_slot(value: int) -> str:
    return f"{int(value):02d}"


def _key_search(self, context, edit_text):
    needle = edit_text.lower()
    return [k for k in ATTACHMENT_KNOWN_KEYS if needle in k.lower()]

def _value_search(self, context, edit_text):
    needle = edit_text.lower()
    return [v for v in ATTACHMENT_KNOWN_VALUES.get(self.key, ()) if needle in v.lower()]


class AttachmentOptionEntryProperties(bpy.types.PropertyGroup):
    """one key/value pair of an attachment option"""
    key: StringProperty(
        name="Key",
        description="Option key, pick a known one or write your own",
        default=ATTACHMENT_KEY_TYPE,
        search=_key_search,
        search_options={'SUGGESTION'},
    )
    value: StringProperty(
        name="Value",
        description="Option value, pick a known one or write your own",
        default="",
        search=_value_search,
        search_options={'SUGGESTION'},
    )
    intValue: IntProperty(
        name="Value",
        description="Slot number, written as 01, 02, ...",
        default=1, soft_min=1, soft_max=99,
    )


class AttachmentOptionProperties(bpy.types.PropertyGroup):
    """one option (set of key/value pairs) of an attachment definition"""
    entries: CollectionProperty(name="Entries", type=AttachmentOptionEntryProperties)
    entries_index: IntProperty(name="Entries Index", default=-1)


class AttachmentProperties(bpy.types.PropertyGroup):
    """OLD attachment definition of an _attachment_ collection; only read by the migration to attachment slots"""
    layout: IntProperty(
        name="Layout",
        description="Layout index/id of the attachment definition",
        default=0, min=0,
    )
    options: CollectionProperty(name="Options", type=AttachmentOptionProperties)
    options_index: IntProperty(name="Options Index", default=-1)


# -----------------------------
# attachment slots (on the item / variant collection)
# -----------------------------
SOURCE_COLLECTION = "COLLECTION"
SOURCE_EMPTY = "EMPTY"
SOURCE_PARTICLES = "PARTICLES"
SOURCE_CURVE = "CURVE"
SOURCE_VERTEX_GROUP = "VERTEX_GROUP"
SOURCE_GENERATED = "GENERATED"
# points are filled along lines: fill, orientation and reference settings are shared
LINE_SOURCES = (SOURCE_CURVE, SOURCE_VERTEX_GROUP)

ORIENT_PATCH = "PATCH"
ORIENT_ALWAYS_UP = "ALWAYS_UP"
ORIENT_TOWARD_REFERENCE = "TOWARD_REFERENCE"
ORIENT_WORLD_DIR = "WORLD_DIR"
ORIENTATION_ITEMS = [
    (ORIENT_PATCH, "Patch", "Forward along the curve, right toward the reference curve, up = patch normal (follows slopes and banking)"),
    (ORIENT_ALWAYS_UP, "Always Up", "Up is world up, forward along the curve (horizontal)"),
    (ORIENT_TOWARD_REFERENCE, "Toward Reference", "Up is world up, the front of the attached item faces the reference curve (without one: the curve's right)"),
    (ORIENT_WORLD_DIR, "World Direction", "Up is world up, the front of the attached item faces a fixed world direction"),
]

# orientation of point sources (collection / empty / particles / generated points); LINE_SOURCES use ORIENTATION_ITEMS
ORIENT_OWN = "OWN"
POINT_ORIENTATION_ITEMS = [
    (ORIENT_OWN, "Own Rotation", "Every point keeps its own rotation (empty / particle)"),
    (ORIENT_ALWAYS_UP, "Always Up", "Up is world up, the point keeps its own heading (made horizontal)"),
    (ORIENT_TOWARD_REFERENCE, "Toward Reference", "Up is world up, the front of the attached item faces the nearest point of the reference curve"),
    (ORIENT_WORLD_DIR, "World Direction", "Up is world up, the front of the attached item faces a fixed world direction"),
]

SOURCE_KIND_ITEMS = [
    (SOURCE_COLLECTION, "Collection of Empties", "Every empty in the collection, nested collections included", 'OUTLINER_COLLECTION', 0),
    (SOURCE_EMPTY, "Single Empty", "One empty: its position and rotation", 'EMPTY_AXIS', 1),
    (SOURCE_PARTICLES, "Particles", "Every particle of an object's particle systems", 'PARTICLES', 2),
    (SOURCE_CURVE, "Curve", "Points generated along a curve by a fill rule (like a patch layout), oriented by the "
     "curve, an optional reference curve or a world direction. Modifiers of the curve are included", 'CURVE_DATA', 3),
    (SOURCE_VERTEX_GROUP, "Vertex Group", "Like Curve, along the edges between the vertices of a vertex group. Up comes "
     "from the faces of the mesh, modifiers are included", 'GROUP_VERTEX', 5),
    (SOURCE_GENERATED, "Generated Points", "What an object's geometry nodes make: every instance is a point, without "
     "instances every point (turned by the point attribute 'rotation')", 'GEOMETRY_NODES', 4),
]


def _storage_of(prop_owner):
    """_attachments_ collection of the item / variant collection holding this source or patch"""
    from ..utils.AttachmentSlots import get_slot_storage
    owner = prop_owner.id_data
    return get_slot_storage(owner) if isinstance(owner, bpy.types.Collection) else None

def _in_storage(self, obj) -> bool:
    """pickers only offer helpers of the own _attachments_ collection (anything else would be exported as part of
    the item, or belongs to another item)"""
    storage = _storage_of(self)
    return storage is not None and storage.all_objects.get(obj.name) is obj

def _poll_collection(self, col):
    storage = _storage_of(self)
    return storage is not None and (col == storage or col in storage.children_recursive)

def _poll_empty(self, obj):
    return obj.type == 'EMPTY' and obj.instance_type != 'COLLECTION' and _in_storage(self, obj)

def _poll_emitter(self, obj):
    return len(obj.particle_systems) > 0 and _in_storage(self, obj)

def _poll_generator(self, obj):
    return any(m.type == 'NODES' for m in obj.modifiers) and _in_storage(self, obj)

def _poll_curve(self, obj):
    return obj.type == 'CURVE' and _in_storage(self, obj)

def _poll_patch_line(self, obj):
    """a curve of the own _attachments_ collection, or a mesh (vertex group) of the item / variant itself or from there"""
    if obj.type != 'MESH':
        return _poll_curve(self, obj)
    owner = self.id_data
    return _in_storage(self, obj) or (isinstance(owner, bpy.types.Collection) and owner.all_objects.get(obj.name) is obj)

def _poll_group_mesh(self, obj):
    return obj.type == 'MESH' and _poll_patch_line(self, obj)

def _redraw_patch_preview(self, context):
    """the patch outline / arrows are drawn by a viewport handler: redraw after a change"""
    for area in getattr(context.screen, "areas", ()) if context and context.screen else ():
        if area.type == 'VIEW_3D':
            area.tag_redraw()

def _vertex_group_property(name: str, lines: str = "one line"):
    return StringProperty(
        name=name, update=_redraw_patch_preview,
        description=f"Vertex group of the mesh: {lines} of vertices joined by edges. The order of the vertices doesn't "
                    "matter; modifiers are included")

def _on_kind_changed(self, context):
    # a new line source: fill along the line, on the line, every 4 m (a PatchFill defaults to across/centre)
    if self.kind in LINE_SOURCES and not self.get("fill_initialised"):
        self["fill_initialised"] = True
        self.fill.fillDirection = 'FRONT/BACK'
        self.fill.normedPos = 0.0
        self.fill.itemSpacing = 4.0

def _particle_system_search(self, context, edit_text):
    obj = self.object
    if obj is None:
        return []
    needle = edit_text.lower()
    return [p.name for p in obj.particle_systems if needle in p.name.lower()]


class AttachmentSlotSourceProperties(bpy.types.PropertyGroup):
    """where the points of a slot come from; objects are referenced, the same object can feed several slots"""
    kind: EnumProperty(name="Source", items=SOURCE_KIND_ITEMS, default=SOURCE_COLLECTION, update=_on_kind_changed)
    collection: PointerProperty(
        name="Collection", type=bpy.types.Collection, poll=_poll_collection,
        description="Collection holding the points (empties), nested collections included")
    empty: PointerProperty(
        name="Empty", type=bpy.types.Object, poll=_poll_empty,
        description="Empty defining one point")
    object: PointerProperty(
        name="Emitter", type=bpy.types.Object, poll=_poll_emitter,
        description="Object with particle systems")
    particle_system: StringProperty(
        name="Particle System", default="",
        description="Only this particle system, empty: all particle systems of the object",
        search=_particle_system_search)
    ignore_rotation: BoolProperty(
        name="Ignore Rotation", default=False,
        description="Use only the particle positions, points keep the emitter's rotation")
    # generated points
    generator: PointerProperty(
        name="Object", type=bpy.types.Object, poll=_poll_generator,
        description="Object with a geometry nodes modifier that makes instances or points")
    # curve
    curve: PointerProperty(
        name="Curve", type=bpy.types.Object, poll=_poll_curve,
        description="Curve the points are generated along (inner edge of the patch), every spline is filled")
    # vertex group
    mesh: PointerProperty(
        name="Mesh", type=bpy.types.Object, poll=_poll_group_mesh, update=_redraw_patch_preview,
        description="Mesh of the item or of its _attachments_ collection with a vertex group, the points are generated "
                    "along every line of vertices in it")
    vertex_group: _vertex_group_property("Vertex Group", "one or more lines")
    reverse: BoolProperty(
        name="Reverse", default=False, update=_redraw_patch_preview,
        description="Run the lines the other way: the points turn around (up stays) and the fill begins at the other end. "
                    "Vertices have no order; by default a reference is on the right, without one all lines run alike")
    reference: PointerProperty(
        name="Reference", type=bpy.types.Object, poll=_poll_patch_line, update=_redraw_patch_preview,
        description="Curve or mesh with a vertex group. Curve / vertex group sources: optional second line (outer edge), "
                    "across direction, Pos (norm) moves the points toward it; between two curves spline i pairs with "
                    "spline i (or the first one), with a vertex group the nearest lines pair. "
                    "Point sources: the line Toward Reference turns the points to")
    reference_vertex_group: _vertex_group_property("Reference Vertex Group", "one or more lines")
    fill: PointerProperty(name="Fill", type=PatchFillProperties)
    orientation: EnumProperty(name="Orientation", items=ORIENTATION_ITEMS, default=ORIENT_PATCH)
    point_orientation: EnumProperty(
        name="Orientation", items=POINT_ORIENTATION_ITEMS, default=ORIENT_OWN,
        description="Rotation of the points of this source (Toward Reference uses the Reference curve)")
    world_dir: FloatVectorProperty(
        name="World Direction", subtype='XYZ', size=3, default=(0.0, 1.0, 0.0),
        description="Direction (Blender world axes, any length) the front of the attached items faces; only its "
                    "horizontal part counts. The export converts the rotations to game axes")
    tilt_to_reference: BoolProperty(
        name="Tilt Toward Reference", default=False,
        description="Toward Reference: point the item's front straight at the reference, height difference included "
                    "(pitch). Off: only turn around the vertical axis. Items that are Always Up themselves stay level")
    yaw_offset: FloatProperty(
        name="Yaw Offset", subtype='ANGLE', default=0.0,
        description="Extra rotation of every point around its up axis (world vertical, except Own Rotation: "
                    "the point's own up)")


class AttachmentSlotProperties(bpy.types.PropertyGroup):
    """one attachment slot (game: SPlacement): a layout, options (one must fit a variant's tags) and point sources"""
    name: StringProperty(name="Name", default="Slot")
    uid: StringProperty(name="Id", default="", options={'HIDDEN'},
                        description="Links the attachment to its container in the _attachments_ collection")
    layout: IntProperty(
        name="Layout", default=0, min=0,
        description="Layout index: right click on the placed item cycles the layouts")
    options: CollectionProperty(name="Options", type=AttachmentOptionProperties)
    options_index: IntProperty(name="Options Index", default=-1)
    sources: CollectionProperty(name="Sources", type=AttachmentSlotSourceProperties)
    sources_index: IntProperty(name="Sources Index", default=-1)
    show_placeholder: BoolProperty(
        name="Show Placeholder", default=True,
        description="Draw the placeholder model at the points of this attachment (needs the placeholder models, see Show Placeholders)")


def _patch_group_search(self, context, edit_text):
    from ..utils.Constants import PLACEMENT_KNOWN_PATCH_GROUPS
    return [g for g in PLACEMENT_KNOWN_PATCH_GROUPS if edit_text.lower() in g.lower()]


class PatchProfileCurveProperties(bpy.types.PropertyGroup):
    """curve(s) on the surface between the edges of a patch: a curve object or a vertex group of a mesh"""
    curve: PointerProperty(
        name="Profile Curve", type=bpy.types.Object, poll=_poll_patch_line, update=_redraw_patch_preview,
        description="Curve on the surface between the inner and the outer edge, running along the patch like them, or a mesh with "
                    "a vertex group. Every spline (also from modifiers like Array) or separate line of vertices is one "
                    "profile curve. Order and direction don't matter")
    vertex_group: _vertex_group_property("Vertex Group")


class ItemPatchProperties(bpy.types.PropertyGroup):
    """a placement patch of the item: the strip between edge A (ui: inner) and edge B (outer), PlacementClass items whose compatible
    groups contain the group snap onto it (like on a block border). Written as a CPlugPlacementPatch."""
    name: StringProperty(name="Name", default="Patch")
    group: StringProperty(
        name="Group", default="Border", search=_patch_group_search, search_options={'SUGGESTION'},
        description="Patch group: items with this group in their Compatible Groups (Placement) snap onto the patch")
    edge_a: PointerProperty(
        name="Edge Inner", type=bpy.types.Object, poll=_poll_patch_line, update=_redraw_patch_preview,
        description="Curve of the inner edge (U = 0); V runs from its first to its last point. Or a mesh of the item with a "
                    "vertex group: V then runs so that items stand on the faces")
    edge_a_vertex_group: _vertex_group_property("Edge Inner Vertex Group")
    edge_b: PointerProperty(
        name="Edge Outer", type=bpy.types.Object, poll=_poll_patch_line, update=_redraw_patch_preview,
        description="Curve of the outer edge (U = 1), same direction as the inner edge. Or a mesh of the item with a vertex group")
    edge_b_vertex_group: _vertex_group_property("Edge Outer Vertex Group")
    profile_curves: CollectionProperty(
        name="Profile Curves", type=PatchProfileCurveProperties,
        description="Curves on the surface between the edges (humps, bowls); none: straight from the inner to the outer edge")
    point_spacing: FloatProperty(
        name="Point Spacing", default=1.0, update=_redraw_patch_preview, min=0.05, soft_max=8.0, unit='LENGTH',
        description="Both edges are resampled with the same number of points, about this far apart (vanilla blocks: 1 m)")
    frame_yaw: FloatProperty(
        name="Frame Yaw", default=90.0, update=_redraw_patch_preview, soft_min=-180.0, soft_max=180.0,
        description="Rotation of the patch frame around up in degrees (vanilla borders 90, curved roads 0, tops 180). "
                    "Effect not fully known yet")
    # each changes one arrow of the preview only, see Attachments.get_patch_edges / patch_yaw
    turn_around: BoolProperty(
        name="Reverse Direction", default=False, update=_redraw_patch_preview,
        description="Run the patch the other way (white arrow), items keep their up and front. Their position across "
                    "the patch is then measured from the other edge. The curves are not changed")
    flip_up: BoolProperty(
        name="Flip Up", default=False, update=_redraw_patch_preview,
        description="Turn the items placed on this patch upside down (blue / red arrow), run direction and front stay. "
                    "Their position across the patch is then measured from the other edge")
    # not in the ui. Set by Swap Edges: run and up stay those of the edges before the swap, the front turns
    edges_swapped: BoolProperty(default=False, options={'HIDDEN'}, update=_redraw_patch_preview)
    # not in the ui: only the run direction, so up changes with it. Older files, where it was the Reverse Direction button
    reverse: BoolProperty(default=False, options={'HIDDEN'}, update=_redraw_patch_preview)
    show_preview: BoolProperty(name="Show", default=True, update=_redraw_patch_preview, description="Draw the patch outline in the viewport")


class AttachmentSlotsProperties(bpy.types.PropertyGroup):
    """attachment slots and placement patches of an item or variant collection"""
    slots: CollectionProperty(name="Variant Attachments", type=AttachmentSlotProperties)
    slots_index: IntProperty(name="Slots Index", default=-1)
    patches: CollectionProperty(name="Patch Attachments", type=ItemPatchProperties)
    patches_index: IntProperty(name="Patches Index", default=-1, update=_redraw_patch_preview)


ATTACHMENT_PODIUM_REQUIRED_SLOTS = (1, 2, 3)

def get_podium_slots(attachment: AttachmentProperties) -> tuple[set[int], set[int]] | None:
    """(pilot slots, slots) of the Podium options of an attachment, None if it has no Podium option.
    A podium is built from separate attachments, each with one option (Type=Podium + PilotSlot or Slot)."""
    pilot: set[int] = set()
    slot: set[int] = set()
    is_podium = False
    for option in attachment.options:
        if not any(e.key.strip() == ATTACHMENT_KEY_TYPE and e.value.strip().lower() == "podium" for e in option.entries):
            continue
        is_podium = True
        for e in option.entries:
            key = e.key.strip()
            if key == ATTACHMENT_KEY_PILOT_SLOT:
                pilot.add(e.intValue)
            elif key == ATTACHMENT_KEY_SLOT:
                slot.add(e.intValue)
    return (pilot, slot) if is_podium else None


# predefined attachment configs: name -> list of options (key -> value, slots as int)
ATTACHMENT_PRESETS: dict[str, list[dict[str, str | int]]] = {
   "Podium Pilot": [
        {ATTACHMENT_KEY_TYPE: "Podium", ATTACHMENT_KEY_PILOT_SLOT: 1},
    ],
    "Podium Car": [
        {ATTACHMENT_KEY_TYPE: "Podium", ATTACHMENT_KEY_SLOT: 1},
    ],
    "Spectator": [
        {ATTACHMENT_KEY_TYPE: "Spectator"},
    ],
    "Rig 4m": [
        {ATTACHMENT_KEY_TYPE: "Rig", ATTACHMENT_KEY_SIZE: "4m"},
    ],
    "Show Full 4m": [
        {ATTACHMENT_KEY_TYPE: "Show", ATTACHMENT_KEY_SIZE: "Small", ATTACHMENT_KEY_PLACEMENT: "ShowFull", ATTACHMENT_KEY_VARIANT: "Light"},
    ],
    "Vegetation Big": [
        {ATTACHMENT_KEY_SIZE: "Big", ATTACHMENT_KEY_PLACEMENT: "Synthetic", ATTACHMENT_KEY_MAT_MODIFIER: "Dirt"},
    ],
}

# slot set presets: name -> (ATTACHMENT_PRESETS name, slot number) per slot
ATTACHMENTS_PRESETS: dict[str, list[tuple[str, int | None]]] = {
    "Podium": [(preset, n) for preset in ("Podium Pilot", "Podium Car") for n in ATTACHMENT_PODIUM_REQUIRED_SLOTS],
}

def apply_attachment_preset(attachment: AttachmentProperties, name: str, slot: int | None = None) -> bool:
    """append the options of a preset to the attachment; slot overrides the slot number of Slot/PilotSlot entries"""
    preset = ATTACHMENT_PRESETS.get(name)
    if preset is None:
        return False
    for option_def in preset:
        option = attachment.options.add()
        for key, value in option_def.items():
            entry = option.entries.add()
            entry.key = key
            if key in ATTACHMENT_INT_KEYS:
                entry.intValue = int(slot if slot is not None else value)
            else:
                entry.value = str(value)
    return True


def option_template_from(attachment: AttachmentProperties) -> dict:
    """options of a slot as template data {"Options": [[[key, value], ...], ...]} (pairs keep duplicate keys)"""
    return {"Options": [pairs for pairs in (get_option_pairs(o) for o in attachment.options) if pairs]}


def apply_option_template(attachment: AttachmentProperties, data: dict) -> int:
    """append the options of template data (see option_template_from); returns the number of options added"""
    options = data.get("Options") if isinstance(data, dict) else None
    if not isinstance(options, list):
        raise ValueError("expected {\"Options\": [[[key, value], ...], ...]}")
    added = 0
    for pairs in options:
        if isinstance(pairs, dict):     # hand-written {"Type": "Rig", ...} is accepted too
            pairs = list(pairs.items())
        pairs = [p for p in pairs or [] if isinstance(p, (list, tuple)) and len(p) == 2 and str(p[0]).strip()]
        if not pairs:
            continue
        option = attachment.options.add()
        for key, value in pairs:
            entry = option.entries.add()
            entry.key = str(key).strip()
            if entry.key in ATTACHMENT_INT_KEYS:
                try:
                    entry.intValue = int(value)
                except (TypeError, ValueError):
                    entry.intValue = 1
            else:
                entry.value = str(value)
        added += 1
    return added


def get_option_pairs(option: AttachmentOptionProperties) -> list[list[str]]:
    """key/value pairs in order, duplicate keys kept (variant tags: MatModifier=Grass, MatModifier=Dirt, ...);
    empty keys/values are skipped"""
    pairs: list[list[str]] = []
    for entry in option.entries:
        key = entry.key.strip()
        if not key:
            continue
        if key in ATTACHMENT_INT_KEYS:
            pairs.append([key, format_attachment_slot(entry.intValue)])
        elif entry.value.strip():
            pairs.append([key, entry.value.strip()])
    return pairs


def get_option_dict(option: AttachmentOptionProperties) -> dict[str, str]:
    """one option (key/value pairs) as written into the config, empty keys/values are skipped"""
    return dict(get_option_pairs(option))


def get_attachment_option_dicts(attachment: AttachmentProperties) -> list[dict[str, str]]:
    """options as written into the config, empty options dropped"""
    return [pairs for pairs in (get_option_dict(option) for option in attachment.options) if pairs]
