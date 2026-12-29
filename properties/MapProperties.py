"""Properties of the map export (utils/maps): map settings on map collections, placement settings on placed items."""
import bpy
from bpy.props import (
    BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, PointerProperty,
    StringProperty,
)

from .PropertyIdentifiers import CollectionProp, ObjectProp
from ..utils.maps.params import KIND_ENUM, KIND_INT, PLACEMENT_PARAMS


MAP_WRITE_OVERWRITE = "OVERWRITE"
MAP_WRITE_NEW_FILE = "NEW_FILE"
MAP_ITEMS_MIRROR = "MIRROR"
MAP_ITEMS_REMOVE_ALL = "REMOVE_ALL"


def _placement_annotations() -> dict:
    annotations = {
        "uid": StringProperty(
            name="Placement Id",
            description="Identifies this placement between map exports (assigned automatically)",
            default="",
        ),
        "place_original": BoolProperty(
            name="Place Original",
            description="One-time items: place the item where it is modelled. Off: the collection only defines the "
                        "item, place it with collection instances",
            default=True,
        ),
    }
    # imported placements (utils/maps/importer.py): the map item it came from. While the placement is not moved, the
    # export writes these exact values (no float drift, pivot kept); src_key = that item's key, so the export takes
    # over (replaces) an item that was placed in the game editor
    annotations["has_src"] = BoolProperty(default=False, options={"HIDDEN"})
    annotations["src_model"] = StringProperty(default="", options={"HIDDEN"})
    annotations["src_key"] = StringProperty(default="", options={"HIDDEN"})
    annotations["src_position"] = FloatVectorProperty(size=3, options={"HIDDEN"})
    annotations["src_ypr"] = FloatVectorProperty(size=3, options={"HIDDEN"})
    annotations["src_pivot"] = FloatVectorProperty(size=3, options={"HIDDEN"})
    # waypoint tag of the map item (Spawn, Checkpoint, ...): used when the item's waypoint type is not known
    # (vanilla items), utils/maps/export.py waypoint_tag
    annotations["src_waypoint_tag"] = StringProperty(default="", options={"HIDDEN"})
    for p in PLACEMENT_PARAMS:
        kw = {"update": _phase_update} if p.prop == "anim_phase_offset" else {}
        if p.kind == KIND_ENUM:
            annotations[p.prop] = EnumProperty(name=p.label, description=p.description,
                                               items=[(v, v, "") for v in p.values], default=p.default, **kw)
        elif p.kind == KIND_INT:
            annotations[p.prop] = IntProperty(name=p.label, description=p.description, default=p.default,
                                              min=p.minimum, **kw)
        else:
            annotations[p.prop] = StringProperty(name=p.label, description=p.description, default=p.default, **kw)
    return annotations


def _phase_update(self, context):
    """moving parts preview on: show the new phase right away (utils/maps/phase.py)"""
    scene = context.scene
    if scene is not None and getattr(scene, "tm_preview_enabled", False):
        from ..utils.Animations import apply_preview
        from ..utils.maps.phase import sync_phase_copies
        sync_phase_copies(scene, force=True)
        apply_preview(scene)


MapPlacementProperties = type("MapPlacementProperties", (bpy.types.PropertyGroup,), {
    "__annotations__": _placement_annotations(),
    "__doc__": "Settings of one placed map item (anchored object)",
})


class MapSettingsProperties(bpy.types.PropertyGroup):
    """Settings of a map collection"""
    map_file: StringProperty(
        name="Map File",
        description="Map (.Map.Gbx) the collection is exported into. Create the map in the game editor first",
        default="",
        subtype="FILE_PATH",
    )
    write_mode: EnumProperty(
        name="Write To",
        items=(
            (MAP_WRITE_OVERWRITE, "Overwrite", "Write into the map file (a backup of the previous version is kept)"),
            (MAP_WRITE_NEW_FILE, "New File", "Write a copy with a suffix, map name and file name both get the suffix"),
        ),
        default=MAP_WRITE_OVERWRITE,
    )
    suffix: StringProperty(name="Suffix", description="Suffix of the copy (New File)", default="_blender")
    items_mode: EnumProperty(
        name="Existing Items",
        items=(
            (MAP_ITEMS_MIRROR, "Mirror",
             "Replace the items this map collection exported before with the current ones. Items placed in the game "
             "editor and items exported from other .blend files stay"),
            (MAP_ITEMS_REMOVE_ALL, "Remove All Items", "Remove every item of the map before placing, also those "
             "exported from other .blend files"),
        ),
        default=MAP_ITEMS_MIRROR,
    )
    embed_one_time: BoolProperty(
        name="Embed One-Time Items",
        description="Embed the one-time items of this map (and their textures) into the map file",
        default=True,
    )
    embed_custom: BoolProperty(
        name="Embed Other Custom Items",
        description="Also embed the other custom items used in the map",
        default=False,
    )
    item_files_folder: StringProperty(
        name="Item Files Folder",
        description="Folder below Items whose Item.Gbx files Place Item lists (empty: the whole Items folder)",
        default="",
    )
    one_time_folder: StringProperty(
        name="One-Time Item Folder",
        description="Folder for one-time items below the export folder: <export folder>/<this>/<map name>/",
        default="Maps",
    )
    origin_offset: FloatVectorProperty(
        name="Map Origin",
        description="Added to every placement (Blender space) before the conversion: Blender 0,0,0 lands here in the map",
        size=3,
        default=(0.0, 0.0, 8.0),
        subtype="TRANSLATION",
    )
    # several .blends can export into one map: the map keeps one manifest per source id (utils/maps/export.py
    # export_source), so an export only replaces its own items. taken_uids: placements a map import took over from other
    # exports (space separated), so deleting one here removes it from the map too
    source_id: StringProperty(default="", options={"HIDDEN"})
    taken_uids: StringProperty(default="", options={"HIDDEN"})
    # "Items Placed in Game" of the map import (OWN / REFERENCE / SKIP): Update From Map handles new game items the same
    game_items: StringProperty(default="OWN", options={"HIDDEN"})
    last_report: StringProperty(name="Last Export", default="")
    last_embeditems: StringProperty(
        name="Needs EmbedItems",
        description="Items of the last export whose files the map export can't embed so that they load in game "
                    "(file names, separated by '|')",
        default="",
    )
    show_stadium: BoolProperty(
        name="Stadium Mock-up",
        description="Show a rough model of the Stadium (48 x 48 block ground with its grid, stands) around the map. "
                    "Never exported; placing items snaps onto it",
        default=False,
        update=lambda self, context: _stadium_update(self, context),
    )
    real_meshes: BoolProperty(
        name="Real Meshes",
        description="Item files of the map show their real items (imported once from their Item.Gbx) instead of "
                    "placeholders",
        default=False,
    )
    show_clips: BoolProperty(
        name="Show MediaTracker Clips",
        description="Show the MediaTracker trigger cells in the viewport and the outliner. Hidden clips are still "
                    "written by the map export",
        default=True,
        update=lambda self, context: _clips_view_update(self, context),
    )
    clip_group: EnumProperty(
        name="Clip Group",
        description="MediaTracker clip group whose trigger cells are shown (the export writes every group)",
        items=(("InGame", "In Game", "Clips played while driving"),
               ("EndRace", "End Race", "Clips played after the finish")),
        default="InGame",
        update=lambda self, context: _clips_view_update(self, context),
    )
    clips_wireframe: BoolProperty(
        name="Wireframe",
        description="Draw the trigger cells as wireframe boxes (off: solid boxes)",
        default=True,
        update=lambda self, context: _clips_view_update(self, context),
    )
    mediatracker: PointerProperty(
        name="MediaTracker", type=bpy.types.Collection,
        description="MediaTracker collection of the map, kept here while it is hidden (unlinked from the map)",
    )
    place_grid: FloatProperty(
        name="Grid",
        description="Placing from the item list snaps the position to this grid (x / y, meters; 0 = off, "
                    "hold Ctrl while placing for no snapping)",
        default=1.0, min=0.0, soft_max=32.0, step=100,
    )


def _clips_view_update(self, context):
    from ..utils.maps.mediatracker import apply_clips_view
    apply_clips_view(self.id_data)


def _stadium_update(self, context):
    from ..utils.maps.stadium import set_stadium
    set_stadium(self.id_data, self.show_stadium)


class MapPaletteEntry(bpy.types.PropertyGroup):
    """one row of the map item list (window manager, not saved)"""
    ident: StringProperty()
    kind: StringProperty()
    folder: StringProperty()
    icon: IntProperty()


PALETTE_KINDS = (
    ("ALL", "All", "Every item source"),
    ("THIS_FILE", "This File", "Items of this .blend"),
    ("ONE_TIME", "This Map", "One-time items of the map"),
    ("BLEND", "Other Blends", "Items of other .blend files"),
    ("ITEM_FILE", "Item Files", "Item.Gbx files in Items (Item Files Folder)"),
)


def _proxy_style_update(self, context):
    from ..utils.maps.proxies import is_proxy, rebuild_proxy
    if is_proxy(self):
        rebuild_proxy(self)


def _proxy_real_update(self, context):
    from ..utils.maps.proxies import is_proxy, set_real_mesh
    if is_proxy(self):
        for warning in set_real_mesh(self, getattr(self, CollectionProp.MAP_PROXY_REAL)):
            print("Blendermania real mesh:", warning)


def _proxy_style_items(self, context):
    from ..utils.maps.proxies import style_enum_items
    return style_enum_items(self, context)


def register_map_properties() -> None:
    setattr(bpy.types.Collection, CollectionProp.MAP_SETTINGS, PointerProperty(type=MapSettingsProperties))
    setattr(bpy.types.Collection, CollectionProp.MAP_PLACEMENT, PointerProperty(type=MapPlacementProperties))
    setattr(bpy.types.Object, ObjectProp.MAP_PLACEMENT, PointerProperty(type=MapPlacementProperties))
    setattr(bpy.types.Collection, CollectionProp.MAP_PROXY, StringProperty(default=""))
    setattr(bpy.types.Collection, CollectionProp.MAP_PROXY_SOURCE, StringProperty(default=""))
    setattr(bpy.types.Collection, CollectionProp.MAP_PROXY_STYLE, EnumProperty(
        name="Placeholder", description="Placeholder model of this item (all its placements)",
        items=_proxy_style_items, update=_proxy_style_update))
    setattr(bpy.types.Collection, CollectionProp.MAP_PROXY_REAL, BoolProperty(
        name="Show Real Mesh", description="Show the item itself (imported from its Item.Gbx) instead of the placeholder",
        default=False, update=_proxy_real_update))
    setattr(bpy.types.Collection, CollectionProp.MAP_ROLE, StringProperty(default=""))
    setattr(bpy.types.Collection, CollectionProp.MAP_CLIP, StringProperty(default=""))
    setattr(bpy.types.Collection, CollectionProp.MAP_CLIP_GROUP, StringProperty(default=""))
    wm = bpy.types.WindowManager
    wm.tm_map_palette = CollectionProperty(type=MapPaletteEntry)
    wm.tm_map_palette_index = IntProperty(default=0)
    wm.tm_map_palette_search = StringProperty(name="Search", description="Filter the items by name and folder",
                                              default="", options={"TEXTEDIT_UPDATE"})
    wm.tm_map_palette_kind = EnumProperty(name="Source", items=PALETTE_KINDS, default="ALL")


def unregister_map_properties() -> None:
    for owner, prop in ((bpy.types.Collection, CollectionProp.MAP_SETTINGS),
                        (bpy.types.Collection, CollectionProp.MAP_PLACEMENT),
                        (bpy.types.Collection, CollectionProp.MAP_PROXY),
                        (bpy.types.Collection, CollectionProp.MAP_PROXY_SOURCE),
                        (bpy.types.Collection, CollectionProp.MAP_PROXY_STYLE),
                        (bpy.types.Collection, CollectionProp.MAP_PROXY_REAL),
                        (bpy.types.Collection, CollectionProp.MAP_ROLE),
                        (bpy.types.Collection, CollectionProp.MAP_CLIP),
                        (bpy.types.Collection, CollectionProp.MAP_CLIP_GROUP),
                        (bpy.types.Object, ObjectProp.MAP_PLACEMENT),
                        (bpy.types.WindowManager, "tm_map_palette"),
                        (bpy.types.WindowManager, "tm_map_palette_index"),
                        (bpy.types.WindowManager, "tm_map_palette_search"),
                        (bpy.types.WindowManager, "tm_map_palette_kind")):
        if hasattr(owner, prop):
            delattr(owner, prop)


MAP_PROPERTY_CLASSES = (MapPlacementProperties, MapSettingsProperties, MapPaletteEntry)
