import json
import re

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper

from ..utils.LastFolders import StartFolderMixin, remember_folder, start_folder
from . import bridge, codec, color_skins, curves, race_start
from .codec import ROOT_CLASS
from .props import class_name_of, get_schema, settings_of

_ITEM = re.compile(r"^(.*)\.(\w+)\[(\d+)\]$")


def _s(context):
    return settings_of(context)


def _select(settings, path):
    settings.selected_path = path
    bridge.rebuild_outline(settings)


class _Base(bpy.types.Operator):
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return settings_of(context) is not None


class TMFX_OT_import(_Base, StartFolderMixin, ImportHelper):
    """Load a tm-fx/1 document (root CPlugFxSystem), e.g. dumped from a working item"""
    bl_idname, bl_label = "tm_fx.import_json", "Import FX JSON"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})
    as_template: BoolProperty(name="Use as template", default=True,
                              description="Changed values are highlighted relative to this file")

    def execute(self, context):
        self.remember()
        with open(self.filepath, encoding="utf-8") as fh:
            data = json.load(fh)
        for w in bridge.import_document(_s(context), data, self.as_template)[:8]:
            self.report({"WARNING"}, w)
        return {"FINISHED"}


class TMFX_OT_import_gbx(_Base, StartFolderMixin, ImportHelper):
    """Load a particle GBX from the game (*.ParticleModel.Gbx emitter or *.FxSys.Gbx), e.g. from a pak extract.
    Bitmaps are matched to bitmap assets by name; other references are left empty"""
    bl_idname, bl_label = "tm_fx.import_gbx", "Import FX GBX"
    start_game_folder = "PAK"
    filter_glob: StringProperty(default="*.Gbx;*.gbx", options={"HIDDEN"})
    as_template: BoolProperty(name="Use as template", default=True,
                              description="Changed values are highlighted relative to this file")

    def execute(self, context):
        self.remember()
        import os
        import tempfile
        from ..utils.Dotnet import run_convert_fx_to_json

        out = os.path.join(tempfile.gettempdir(), "tm_fx_import.json")
        res = run_convert_fx_to_json(self.filepath, out)
        if not res.success:
            self.report({"ERROR"}, res.message[:400])
            return {"CANCELLED"}
        with open(out, encoding="utf-8") as fh:
            data = json.load(fh)
        try:
            os.remove(out)
        except OSError:
            pass
        schema = get_schema()
        root = data.get("vfx", data)
        if root.get("$class") == "CPlugParticleEmitterModel":
            name = os.path.basename(self.filepath).split(".")[0]
            root = codec.wrap_emitter(schema, root, name)
        elif root.get("$class") != ROOT_CLASS:
            self.report({"ERROR"}, f"{root.get('$class')} is not a particle emitter or FX system")
            return {"CANCELLED"}
        warnings = [line[len("WARNING: "):] for line in res.stdout.splitlines() if line.startswith("WARNING: ")]
        warnings += bridge.import_document(_s(context), {"vfx": root}, self.as_template)
        for w in warnings[:8]:
            self.report({"WARNING"}, w)
        self.report({"INFO"}, f"Imported {os.path.basename(self.filepath)}"
                              + (f" ({len(warnings)} warnings, see console)" if warnings else ""))
        for w in warnings:
            print("tm_fx import:", w)
        return {"FINISHED"}


class TMFX_OT_export(_Base, ExportHelper):
    """Save the fx document as it is written to the item config (bitmaps as asset names)"""
    bl_idname, bl_label = "tm_fx.export_json", "Export FX JSON"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def invoke(self, context, event):
        self.filepath = start_folder(self.bl_idname, "ITEMS") + bpy.path.clean_name(context.object.name) + ".json"
        return super().invoke(context, event)

    def execute(self, context):
        import os
        from . import api
        remember_folder(self.bl_idname, os.path.dirname(self.filepath))
        doc = api.export_fx(context.object)      # a master's system with this node's overrides
        for p in codec.validate(get_schema(), doc["vfx"])[:8]:
            self.report({"WARNING"}, p)
        with open(self.filepath, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        return {"FINISHED"}


class TMFX_OT_template(_Base):
    bl_idname, bl_label = "tm_fx.template", "Template"
    action: EnumProperty(items=[("SET", "Set", ""), ("CLEAR", "Clear", "")])

    def execute(self, context):
        s = _s(context)
        s.template_json = json.dumps(bridge.read_node(s.vfx, ROOT_CLASS)) if self.action == "SET" else ""
        return {"FINISHED"}


class TMFX_OT_add(_Base):
    bl_idname, bl_label = "tm_fx.add", "Add"
    path: StringProperty()
    key: StringProperty()
    preset: BoolProperty(default=False)

    def execute(self, context):
        s, schema = _s(context), get_schema()
        pg = bridge.resolve(s, self.path)
        cs = schema[class_name_of(pg)]
        f = cs.field(self.key)
        coll, warn = getattr(pg, self.key), []
        if f.boxed and len(coll):              # single child: at most one item
            _select(s, f"{self.path}.{self.key}[0]")
            return {"FINISHED"}
        item = coll.add()
        if self.preset:   # structure only, values are schema defaults
            wire = codec.preset_emitter_node(schema, f"Emitter{len(coll)}")
        else:
            wire = codec.new_item_wire(schema, f.ref)
        (bridge.write_node if schema[f.ref].kind == "node" else bridge.write_struct)(item, f.ref, wire, warn)
        _select(s, f"{self.path}.{self.key}[{len(coll) - 1}]")
        return {"FINISHED"}


class TMFX_OT_item(_Base):
    """Remove / duplicate / move the selected outline item."""
    bl_idname, bl_label = "tm_fx.item", "Item"
    action: EnumProperty(items=[(a, a.title(), "") for a in ("REMOVE", "DUPLICATE", "UP", "DOWN")])

    def execute(self, context):
        s, schema = _s(context), get_schema()
        m = _ITEM.match(s.selected_path)
        if not m:
            if self.action == "REMOVE" and s.selected_path != "vfx":   # single child node: switch it off
                parent, key = s.selected_path.rsplit(".", 1)
                parent_pg = bridge.resolve(s, parent)
                if hasattr(parent_pg, "on_" + key):    # inline structs can not be removed
                    setattr(parent_pg, "on_" + key, False)
                    _select(s, parent)
            return {"FINISHED"}
        parent_path, key, i = m.group(1), m.group(2), int(m.group(3))
        parent = bridge.resolve(s, parent_path)
        coll = getattr(parent, key)
        f = schema[class_name_of(parent)].field(key)
        if f.boxed and self.action != "REMOVE":   # single child: nothing to duplicate or move
            return {"FINISHED"}
        if self.action == "REMOVE":
            coll.remove(i)
            _select(s, parent_path)
        elif self.action == "DUPLICATE":
            kind = schema[f.ref].kind
            read = bridge.read_node if kind == "node" else bridge.read_struct
            write = bridge.write_node if kind == "node" else bridge.write_struct
            wire = read(coll[i], f.ref)
            write(coll.add(), f.ref, wire, [])
            coll.move(len(coll) - 1, i + 1)
            _select(s, f"{parent_path}.{key}[{i + 1}]")
        else:
            j = i - 1 if self.action == "UP" else i + 1
            if 0 <= j < len(coll):
                coll.move(i, j)
                _select(s, f"{parent_path}.{key}[{j}]")
        return {"FINISHED"}


class TMFX_OT_reset(_Base):
    bl_idname, bl_label = "tm_fx.reset", "Reset to template/default"
    path: StringProperty()
    key: StringProperty()

    def execute(self, context):
        s = _s(context)
        pg = bridge.resolve(s, self.path)
        f = get_schema()[class_name_of(pg)].field(self.key)
        bridge.set_value(pg, f, bridge.baseline(s, self.path, f))
        return {"FINISHED"}


class TMFX_OT_edit(_Base):
    """Add/remove entries of curves and scalar lists."""
    bl_idname, bl_label = "tm_fx.edit", "Edit list"
    path: StringProperty()
    key: StringProperty()
    action: EnumProperty(items=[(a, a.title(), "") for a in ("ADD", "REMOVE", "SORT")])

    def execute(self, context):
        pg = bridge.resolve(_s(context), self.path)
        f = get_schema()[class_name_of(pg)].field(self.key)
        if f.type == "curve":
            c = getattr(pg, self.key)
            if self.action == "ADD":
                curves.create(c)
            elif self.action == "REMOVE":
                curves.clear(c)
        else:
            coll = getattr(pg, self.key)
            coll.add() if self.action == "ADD" else (coll.remove(len(coll) - 1) if len(coll) else None)
        return {"FINISHED"}


class TMFX_OT_goto(_Base):
    bl_idname, bl_label = "tm_fx.goto", "Open in outline"
    path: StringProperty()

    def execute(self, context):
        _select(_s(context), self.path)
        return {"FINISHED"}


class TMFX_OT_override(_Base):
    """Override the default of this variable (ADD) or follow the master again (REMOVE)"""
    bl_idname, bl_label = "tm_fx.override", "Override variable"
    name: StringProperty()
    action: EnumProperty(items=[(a, a.title(), "") for a in ("ADD", "REMOVE")])

    @classmethod
    def description(cls, context, props):
        return ("Follow the master's default again" if props.action == "REMOVE"
                else "Override the master's default of this variable for this FX empty")

    def execute(self, context):
        from . import api
        obj = context.object
        if self.action == "ADD":
            value = next((v for n, _t, v in api.fx_variables(obj) if n == self.name), 0.0)
            api.set_fx_overrides(obj, {self.name: value or 0.0}, replace=False)
        else:
            ov = _s(context).overrides
            for i in reversed(range(len(ov))):
                if ov[i].name == self.name:
                    ov.remove(i)
            api.touch(obj)
        return {"FINISHED"}


class TMFX_OT_source(_Base):
    bl_idname, bl_label = "tm_fx.source", "Master FX"
    action: EnumProperty(items=[("SELECT", "Select", ""), ("DETACH", "Make Local", "")])

    @classmethod
    def description(cls, context, props):
        return ("Select the master FX empty to edit it (edits reach every FX empty using it)"
                if props.action == "SELECT" else
                "Copy the master's FX system with these overrides into this FX empty and remove the master "
                "(the copy is stored in this object: large FX systems make the file bigger)")

    def execute(self, context):
        from . import api
        obj = context.object
        if self.action == "DETACH":
            for w in api.detach_fx_source(obj):
                print("tm_fx detach:", w)
            return {"FINISHED"}
        master = _s(context).source
        if master is None:
            return {"CANCELLED"}
        if master.name not in context.view_layer.objects:
            self.report({"WARNING"}, f"<{master.name}> is not in this view layer (linked or excluded): "
                                     "edit it in its own file / collection")
            return {"CANCELLED"}
        for o in context.selected_objects:
            o.select_set(False)
        master.hide_set(False)
        master.select_set(True)
        context.view_layer.objects.active = master
        return {"FINISHED"}


def map_positions(fx_obj) -> list:
    """[(map collection name, position in that map)] of every place the item of this FX empty has, Trackmania axes"""
    from mathutils import Matrix
    from ..properties.PropertyIdentifiers import CollectionProp
    from ..utils.FunctionsV2 import is_map_collection
    from ..utils.maps.transforms import matrix_to_placement
    from ..utils.maps.walk import collect_map
    out = []
    for col in bpy.data.collections:
        if col.library is not None or not is_map_collection(col):
            continue
        offset = getattr(col, CollectionProp.MAP_SETTINGS).origin_offset
        for p in collect_map(col).placements:
            if not any(o == fx_obj for o in p.collection.all_objects):
                continue
            m = fx_obj.matrix_world
            if p.instance is not None:
                m = p.instance.matrix_world @ Matrix.Translation(-p.collection.instance_offset) @ m
            out.append((col.name, matrix_to_placement(m, offset)[0]))
    return out


RACE_CAR, RACE_DIRECTION = "tm_fx_race_car", "tm_fx_race_direction"      # on the scene: every fx of a map has the same start
_DIRECTIONS = [("0", "+Z", "The car looks along +Z"), ("90", "+X", "The car looks along +X"),
               ("180", "-Z", "The car looks along -Z"), ("270", "-X", "The car looks along -X")]


class TMFX_OT_race_start(_Base):
    bl_idname, bl_label = "tm_fx.race_start", "Set Race Start"
    bl_description = ("Calculate the camera distances at the race start (StartViewA to G) for the variables of the "
                      "template Race Clock for One Place. Run it again after moving the item or the start")
    fx_position: FloatVectorProperty(name="FX Position", size=3, precision=3,
                                     description="Position of this FX empty in the map, in Trackmania axes (y = up)")

    def invoke(self, context, event):
        found = map_positions(context.object)
        self._found = len(found)
        if found:
            self.fx_position = found[0][1]
        return context.window_manager.invoke_props_dialog(self, width=360)

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        lay.label(text="Positions in the map, metres, y = up")
        lay.prop(context.scene, RACE_CAR)
        lay.prop(context.scene, RACE_DIRECTION)
        lay.prop(self, "fx_position")
        n = getattr(self, "_found", 0)
        if n == 1:
            lay.label(text="FX position read from the map collection", icon="CHECKMARK")
        elif n > 1:
            lay.label(text=f"The item is placed {n} times: the clock is only right at this place", icon="ERROR")

    def execute(self, context):
        import math
        from . import api
        obj, s, scene = context.object, _s(context), context.scene
        car = tuple(getattr(scene, RACE_CAR))
        if math.dist(car, (0, 0, 0)) < 0.001:
            self.report({"ERROR"}, "Enter the position of the car while it stands at the start")
            return {"CANCELLED"}
        views = race_start.start_views(tuple(self.fx_position), car, math.radians(float(getattr(scene, RACE_DIRECTION))))
        names = [v.Name for v in api._settings(api.fx_source(obj)).vfx.Variables]
        values = race_start.view_values(names, views)
        if not values:
            self.report({"ERROR"}, "Insert the variables Race Clock for One Place first")
            return {"CANCELLED"}
        if s.source is not None:                   # a master may be used at several places: only this empty changes
            api.set_fx_overrides(obj, values, replace=False)
        else:
            for v in s.vfx.Variables:
                if v.Name in values:
                    v.U02 = api._bits(values[v.Name])
            api.touch(obj)
        self.report({"INFO"}, f"Race start set for <{obj.name}>")
        return {"FINISHED"}


def _get_color(self):
    return color_skins.hue_to_rgb(self.hue, self.lightness)


def _set_color(self, value):
    self.hue, self.lightness = color_skins.rgb_to_hue(value, self.hue)


class _ColorMixin:
    """hue + lightness, all the game knows about an fx colour, also as colour field"""
    hue: FloatProperty(name="Hue", default=0.8, min=0.0, max=1.0, precision=3, description="0 red, 0.2 yellow, 0.35 green, 0.5 aqua, 0.6 blue, 0.8 purple")
    lightness: FloatProperty(name="Lightness", default=0.5, min=0.0, max=1.0, precision=3, description="0.5 = full color, 1 = white, lower = darker")
    color: FloatVectorProperty(name="Color", size=3, subtype="COLOR_GAMMA", min=0.0, max=1.0, get=_get_color, set=_set_color,
                               options={"SKIP_SAVE"}, description="Picks hue and lightness. FX have no pale or greyish colors")

    def draw_color(self, layout):
        col = layout.column(align=True)
        col.prop(self, "color")
        col.prop(self, "hue", slider=True)
        col.prop(self, "lightness", slider=True)


def _skins_dir():
    """the game's Skins folder, None if the game folder is unknown"""
    from pathlib import Path
    from ..utils.Functions import get_game_doc_path_or_empty
    root = get_game_doc_path_or_empty()
    return Path(root, "Skins") if root else None


class TMFX_OT_create_color_skin(_ColorMixin, bpy.types.Operator):
    bl_idname, bl_label = "tm_fx.create_color_skin", "New Custom Skin"
    bl_description = ("Create your own color for the map editor. It is saved in Skins/Stadium/Sparkler and can be picked for "
                      "items with FX Color Skins and for Nadeo's sparklers")
    bl_options = {"REGISTER"}

    name: StringProperty(name="Name", description="Name in the map editor", options={"SKIP_SAVE"})
    url: StringProperty(name="Download Link", options={"SKIP_SAVE"},
                        description="Optional: direct link to the same zip on the web. Other players' games load the skin from there, "
                                    "without it they see the FX in their own color")

    @classmethod
    def poll(cls, context):
        if _skins_dir() is None:
            cls.poll_message_set("Trackmania user folder unknown: select the game in the Blendermania settings")
            return False
        return True

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=360, confirm_text="Create")

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        lay.prop(self, "name")
        self.draw_color(lay)
        lay.prop(self, "url")
        error = (color_skins.name_error(self.name) if self.name else "") or color_skins.url_error(self.url)
        if error:
            lay.label(text=error, icon="ERROR")
        elif self.name:
            skin = color_skins.skin_path(_skins_dir(), self.name)
            if skin.exists():
                lay.label(text=f"{skin.name} exists and will be replaced", icon="ERROR")
                if not self.url.strip() and color_skins.link_path(skin).exists():
                    lay.label(text="Its download link stays: upload the new file there", icon="INFO")

    def execute(self, context):
        error = color_skins.name_error(self.name) or color_skins.url_error(self.url)
        if error:
            self.report({"ERROR"}, error)
            return {"CANCELLED"}
        skin = color_skins.skin_path(_skins_dir(), self.name)
        try:
            color_skins.write_skin(skin, self.hue, self.lightness, self.url)
        except OSError as e:
            self.report({"ERROR"}, f"{skin} can't be written: {e.strerror or e}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Color skin saved: {skin}")
        return {"FINISHED"}


class _EmitterAction(_Base):
    """changes the emitters of the active fx empty itself"""
    @classmethod
    def poll(cls, context):
        s = settings_of(context)
        return s is not None and s.source is None and context.object.library is None


def _ramp_text(ramps: int) -> str:
    return f", {ramps} keep the colors of their color ramp" if ramps else ""


class TMFX_OT_enable_color_skins(_EmitterAction):
    bl_idname, bl_label = "tm_fx.enable_color_skins", "Enable FX Color Skins"
    bl_description = ("Let the color of this FX be picked in the map editor: turns on Use Hue Shift + Use Emitter Hue for all its "
                      "emitters and FX Color Skins for the item. Without a skin the FX look as before")

    def execute(self, context):
        from . import api
        from ..properties.PropertyIdentifiers import CollectionProp
        from ..utils.Constants import COLLECTION_TYPE_DEFAULT
        from ..utils.FunctionsV2 import get_item_root
        obj = context.object
        items = {get_item_root(c, context.scene) for c in obj.users_collection if c != context.scene.collection}
        items = [c for c in items if c is not None and c.library is None
                 and getattr(c, CollectionProp.COLLECTION_TYPE) == COLLECTION_TYPE_DEFAULT]
        takes, ramps = api.enable_color_skins(obj)
        if not takes:
            self.report({"WARNING"}, "No emitter can take a color" + _ramp_text(ramps))
            return {"FINISHED"}
        for col in items:
            setattr(col, CollectionProp.FX_COLOR_SKINS, True)
        others = sorted({o.name for c in items for o in c.all_objects if o != obj and api.is_fx_node(o) and not api.has_color_emitter(o)})
        text = f"{takes} emitter(s) take the color skin" + _ramp_text(ramps)
        if not items:
            self.report({"WARNING"}, text + ". This FX is in no item: turn on FX Color Skins for its item")
        elif others:
            self.report({"WARNING"}, text + ". Other FX of the item keep their color: " + ", ".join(others))
        else:
            self.report({"INFO"}, text)
        return {"FINISHED"}


class TMFX_OT_set_color(_ColorMixin, _EmitterAction):
    bl_idname, bl_label = "tm_fx.set_color", "Set Color"
    bl_description = "Give all emitters of this FX the same color. Replaces their Hue and Hue Lightness, also animated ones"

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=300)

    def draw(self, context):
        self.layout.use_property_split = True
        self.draw_color(self.layout)

    def execute(self, context):
        from . import api
        takes, ramps = api.set_emitter_color(context.object, self.hue, self.lightness)
        self.report({"INFO"} if takes else {"WARNING"},
                    (f"Color set for {takes} emitter(s)" if takes else "No emitter can take a color") + _ramp_text(ramps))
        return {"FINISHED"}


_CLASSES = (TMFX_OT_create_color_skin, TMFX_OT_enable_color_skins, TMFX_OT_set_color, TMFX_OT_race_start, TMFX_OT_override, TMFX_OT_source, TMFX_OT_import, TMFX_OT_import_gbx, TMFX_OT_export, TMFX_OT_template, TMFX_OT_add, TMFX_OT_item,
            TMFX_OT_reset, TMFX_OT_edit, TMFX_OT_goto)


def register():
    for c in _CLASSES:
        bpy.utils.register_class(c)
    setattr(bpy.types.Scene, RACE_CAR, FloatVectorProperty(
        name="Car Position", size=3, precision=3,
        description="Position of the car while it stands at the race start, in Trackmania axes (y = up), e.g. read with "
                    "Openplanet. Must be exact to about 0.2 m"))
    setattr(bpy.types.Scene, RACE_DIRECTION, EnumProperty(name="Car Direction", items=_DIRECTIONS))


def unregister():
    for name in (RACE_CAR, RACE_DIRECTION):
        if hasattr(bpy.types.Scene, name):
            delattr(bpy.types.Scene, name)
    for c in reversed(_CLASSES):
        bpy.utils.unregister_class(c)
