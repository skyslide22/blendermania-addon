"""
Shared template picker, save and manage operators for every template kind (utils/TemplateLibrary.py).

Each kind registers one KindHandler (register_kind) with what the generic operators need:
    get_data(context)              -> (data, error)  current values for "save as local template"
    apply(context, data, action)   -> message         use a template's data (INSERT / ADD)
    check(context)                 -> error or ""    before the picker opens (optional)
Placement parameters are special (assigned by name, blend file templates): pick_items / pick_apply.

Context pointers (set by the drawing code with layout.context_pointer_set, only present during invoke; the picker
keeps them for its execute):
    tm_placement      PlacementProperties  - placement insert / save, placement class insert / save
    tm_placement_ref  PlacementPropertiesRef - placement assignment by name
    tm_attachment     AttachmentSlotProperties - attachment option templates
    tm_collection     Collection - moving group templates
Particle fx use the active particle fx empty, light animations the first selected light (as the light panel).
"""
from dataclasses import dataclass
from typing import Callable

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy.types import Operator

from ...utils import TemplateLibrary as TL

ACTIONS = [("ASSIGN", "Assign", "Use the template by name (placement parameters)"),
           ("INSERT", "Insert", "Copy the template's values"),
           ("ADD", "Add", "Add the template's entries to the current ones")]

CONTEXT_KEYS = ("tm_placement", "tm_placement_ref", "tm_attachment", "tm_collection")

_items_cache: list = []        # Blender keeps no reference to dynamic enum strings
_target: dict = {}             # context pointers of the running pick (only in the context during invoke)


def _owner(context, key):
    return getattr(context, key, None) or _target.get(key)


def _require(context, key, what):
    v = _owner(context, key)
    if v is None:
        raise RuntimeError(f"no {what} in context")
    return v


def _warn(warnings: list) -> str:
    for w in warnings:
        print("tm template:", w)
    return f"{len(warnings)} warning(s), see console: {warnings[0]}" if warnings else ""


# ------------------------------------------------------------------ kind handlers
@dataclass
class KindHandler:
    get_data: Callable                       # context -> (data | None, error)
    apply: Callable = None                   # (context, data, action) -> message
    check: Callable = None                   # context -> error ("" = ok)
    pick_items: Callable = None              # () -> [(id, label, description, icon)], default: built-in + local files
    pick_apply: Callable = None              # (context, choice id, action) -> message, default: read file + apply
    after_local_change: Callable = None      # () -> None


HANDLERS: dict[str, KindHandler] = {}


def register_kind(kind: str, handler: KindHandler, label: str | None = None):
    HANDLERS[kind] = handler
    if label:
        TL.KIND_LABELS[kind] = label


def _owner_data(key, what, to_data):
    """get_data for kinds that read one context pointer"""
    def get(context):
        owner = _owner(context, key)
        if owner is None:
            return None, f"No {what} in context"
        return to_data(owner), ""
    return get


# placement parameters (assigned by name; blend file templates)
def _placement_items():
    from ...utils.ItemsExportV2Models import list_placement_templates
    return [(tid, tid, TL.SOURCE_LABELS[source], TL.SOURCE_ICONS[source]) for tid, source, _t in list_placement_templates()]


def _placement_pick(context, choice, action):
    from ...utils.ItemsExportV2Models import load_itemconfig_placement_template
    if action == "ASSIGN":
        _require(context, "tm_placement_ref", "placement reference").template_name = choice
    else:
        load_itemconfig_placement_template(_require(context, "tm_placement", "placement"), choice)
    return ""


def _placement_reload():
    from ...operators.OT_Settings import reload_local_placement_templates
    reload_local_placement_templates()


def _placement_dict(p):
    from ...utils.FunctionsV2 import props_to_dict
    return props_to_dict(p)


def _placement_class_dict(p):
    from ...utils.Placement import placement_class_dict
    return placement_class_dict(p)


def _placement_class_apply(context, data, action):
    from ...utils.Placement import apply_placement_class_dict
    apply_placement_class_dict(_require(context, "tm_placement", "placement"), data)
    return ""


# particle fx
def _fx_settings(context):
    from ...FX.props import settings_of
    return settings_of(context)


def _fx_data(context):
    s = _fx_settings(context)
    if s is None:
        return None, "Select an FX empty"
    from ...FX import api
    return api.export_fx(context.object), ""     # a master's system with this node's overrides


def _fx_apply(context, data, action):
    from ...FX import templates as fx_templates
    return _warn(fx_templates.apply(_fx_settings(context), data, add=action == "ADD"))


# variables for an fx: groups of update nodes added in front of its emitters
def _fx_variables_check(context):
    s = _fx_settings(context)
    if s is None:
        return "Select an FX empty"
    return "This FX uses a master: insert the variables there" if s.source is not None else ""


def _fx_variables_data(context):
    s = _fx_settings(context)
    if s is None:
        return None, "Select an FX empty"
    from ...FX import templates as fx_templates
    doc = fx_templates.variables_document(s)
    return doc, "" if doc else "This FX has no variable updates"


def _fx_variables_apply(context, data, action):
    from ...FX import templates as fx_templates
    warnings, info = fx_templates.insert_variables(_fx_settings(context), data)
    if info and not bpy.app.background:
        def draw(menu, _context):
            for icon, text in info:
                menu.layout.label(text=text, icon=icon)
        context.window_manager.popup_menu(draw, title="Variables ready to use", icon="DRIVER")
    return _warn(warnings)


# light animation
def _light_animation(context):
    """(light, its light animation) of the first selected object, the one the light panel shows"""
    from ...properties.PropertyIdentifiers import LightProp
    obj = context.selected_objects[0] if context.selected_objects else None
    light = obj.data if obj is not None and obj.type == "LIGHT" else None
    return light, getattr(light, LightProp.LIGHT_ANIM, None) if light is not None else None


def _light_data(context):
    light, anim = _light_animation(context)
    if anim is None:
        return None, "Select a light with an animation"
    from ...utils.LightAnimations import template_from
    return template_from(anim, light), ""


def _light_apply(context, data, action):
    # only the ramp: period/timer belong to the lights; changes every light using this animation
    _light, anim = _light_animation(context)
    if anim is None or anim.library is not None:
        raise RuntimeError("select a light with an editable (not linked) animation")
    from ...utils.LightAnimations import apply_template
    apply_template(anim, data)
    return ""


# attachment options (appended to the slot's options)
def _options_data(slot):
    from ...properties.AttachmentProperties import option_template_from
    return option_template_from(slot)


def _options_apply(context, data, action):
    from ...properties.AttachmentProperties import apply_option_template
    n = apply_option_template(_require(context, "tm_attachment", "attachment"), data)
    return "" if n else "The template has no options"


# moving group: whole + per channel
def _moving_apply(context, data, action):
    from ...utils.MovingTemplates import apply_moving
    return _warn(apply_moving(_require(context, "tm_collection", "moving group"), data))


def _channel_handler(channel):
    from ...utils import MovingTemplates as MT

    def get(context):
        coll = _owner(context, "tm_collection")
        if coll is None:
            return None, "No moving group in context"
        return MT.channel_dict(coll, channel), ""

    def apply(context, data, action):
        return _warn(MT.apply_channel(_require(context, "tm_collection", "moving group"), channel, data))
    return KindHandler(get_data=get, apply=apply)


def _moving_data(coll):
    from ...utils.MovingTemplates import moving_dict
    return moving_dict(coll)


def _register_builtin_kinds():
    from ...utils import MovingTemplates as MT
    register_kind(TL.KIND_PLACEMENT, KindHandler(get_data=_owner_data("tm_placement", "placement", _placement_dict),
                                                 pick_items=_placement_items, pick_apply=_placement_pick,
                                                 after_local_change=_placement_reload))
    register_kind(TL.KIND_PLACEMENT_CLASS, KindHandler(
        get_data=_owner_data("tm_placement", "placement", _placement_class_dict), apply=_placement_class_apply))
    register_kind(TL.KIND_PARTICLE_FX, KindHandler(
        get_data=_fx_data, apply=_fx_apply, check=lambda c: "" if _fx_settings(c) is not None else "Select an FX empty"))
    register_kind(TL.KIND_FX_VARIABLES, KindHandler(
        get_data=_fx_variables_data, apply=_fx_variables_apply, check=_fx_variables_check))
    register_kind(TL.KIND_LIGHT_ANIMATION, KindHandler(get_data=_light_data, apply=_light_apply))
    register_kind(TL.KIND_ATTACHMENT_OPTIONS, KindHandler(
        get_data=_owner_data("tm_attachment", "attachment", _options_data), apply=_options_apply))
    register_kind(TL.KIND_MOVING, KindHandler(
        get_data=_owner_data("tm_collection", "moving group", _moving_data), apply=_moving_apply))
    register_kind(TL.KIND_MOVING_TRANSLATION, _channel_handler(MT.CHANNEL_TRANSLATION))
    register_kind(TL.KIND_MOVING_ROTATION, _channel_handler(MT.CHANNEL_ROTATION))
    register_kind(TL.KIND_MOVING_FLIPBOOK, _channel_handler(MT.CHANNEL_FLIPBOOK))


_register_builtin_kinds()


def _handler(kind: str) -> KindHandler:
    h = HANDLERS.get(kind)
    if h is None:
        raise RuntimeError(f"unknown template kind {kind}")
    return h


# ------------------------------------------------------------------ items per kind
def template_items(kind: str) -> list:
    """(id, label, description, icon, number) for a picker"""
    h = HANDLERS.get(kind)
    if h is not None and h.pick_items is not None:
        items = h.pick_items()
    else:
        items = [(e.id, e.label, TL.SOURCE_LABELS[e.source], TL.SOURCE_ICONS[e.source]) for e in TL.file_entries(kind)]
    return [(i, lbl, desc, icon, n) for n, (i, lbl, desc, icon) in enumerate(items)]


def _pick_items(self, context):
    global _items_cache
    _items_cache = template_items(self.kind) or [("NONE", "No templates", "", "INFO", 0)]
    return _items_cache


def _local_data(kind: str, context):
    """data of the current thing for 'save as local template', or (None, error)"""
    h = HANDLERS.get(kind)
    if h is None:
        return None, f"Unknown template kind {kind}"
    return h.get_data(context)


def _after_local_change(kind: str):
    h = HANDLERS.get(kind)
    if h is not None and h.after_local_change is not None:
        h.after_local_change()


def _redraw(context):
    for area in context.screen.areas if context.screen else []:
        area.tag_redraw()


# ------------------------------------------------------------------ operators
class TM_OT_TemplatePick(Operator):
    bl_idname = "tm.template_pick"
    bl_label = "Choose Template"
    bl_description = "Search templates (built-in, local and blend file) and use one"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}
    bl_property = "choice"

    kind: StringProperty(options={"HIDDEN"})
    action: EnumProperty(items=ACTIONS, options={"HIDDEN"})
    choice: EnumProperty(name="Template", items=_pick_items)

    def invoke(self, context, event):
        _target.clear()
        for key in CONTEXT_KEYS:
            v = getattr(context, key, None)
            if v is not None:
                _target[key] = v
        h = HANDLERS.get(self.kind)
        err = h.check(context) if h is not None and h.check is not None else ""
        if err:
            self.report({"ERROR"}, err)
            return {"CANCELLED"}
        context.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        if self.choice == "NONE":
            return {"CANCELLED"}
        try:
            msg = self._apply(context)
        except Exception as e:   # template files are user data: report instead of failing silently
            self.report({"ERROR"}, f"Template '{self.choice}' could not be used: {e}")
            return {"CANCELLED"}
        finally:
            _target.clear()
        if msg:
            self.report({"WARNING"}, msg)
        _redraw(context)
        return {"FINISHED"}

    def _apply(self, context) -> str:
        h = _handler(self.kind)
        if h.pick_apply is not None:
            return h.pick_apply(context, self.choice, self.action)
        entry = TL.find_entry(self.kind, self.choice)
        if entry is None:
            raise RuntimeError("template not found")
        return h.apply(context, TL.read(entry), self.action)


class TM_OT_TemplateSaveLocal(Operator):
    bl_idname = "tm.template_save_local"
    bl_label = "Save as Local Template"
    bl_description = "Save the current values as a template on this computer (not in the blend file)"
    bl_options = {"REGISTER", "INTERNAL"}

    kind: StringProperty(options={"HIDDEN"})
    template_name: StringProperty(name="Name")
    overwrite: BoolProperty(name="Overwrite existing", default=False)

    def invoke(self, context, event):
        data, err = _local_data(self.kind, context)
        if data is None:
            self.report({"ERROR"}, err)
            return {"CANCELLED"}
        self._data = data
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        lay = self.layout
        lay.label(text=TL.KIND_LABELS.get(self.kind, self.kind), icon=TL.SOURCE_ICONS[TL.SOURCE_LOCAL])
        lay.prop(self, "template_name")
        if self.template_name.strip() and TL.find_local(self.kind, self.template_name.strip()):
            lay.label(text="A local template with this name exists.", icon="ERROR")
            lay.prop(self, "overwrite")

    def execute(self, context):
        data = getattr(self, "_data", None)
        if data is None:
            data, err = _local_data(self.kind, context)
            if data is None:
                self.report({"ERROR"}, err)
                return {"CANCELLED"}
        name = self.template_name.strip()
        if not name:
            self.report({"ERROR"}, "Name cannot be empty")
            return {"CANCELLED"}
        if TL.find_local(self.kind, name) and not self.overwrite:
            self.report({"ERROR"}, f"'{name}' already exists locally (tick Overwrite)")
            return {"CANCELLED"}
        path = TL.save_local(self.kind, name, data)
        _after_local_change(self.kind)
        self.report({"INFO"}, f"Saved local template '{name}' ({path})")
        _redraw(context)
        return {"FINISHED"}


class TM_OT_TemplateDeleteLocal(Operator):
    bl_idname = "tm.template_delete_local"
    bl_label = "Delete Local Template"
    bl_description = "Delete this template from this computer (built-in and blend file templates are not affected)"
    bl_options = {"REGISTER", "INTERNAL"}

    kind: StringProperty(options={"HIDDEN"})
    template_name: StringProperty(options={"HIDDEN"})

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event, message=f"Delete local template '{self.template_name}'?")

    def execute(self, context):
        if not TL.delete_local(self.kind, self.template_name):
            self.report({"ERROR"}, f"No local template '{self.template_name}'")
            return {"CANCELLED"}
        _after_local_change(self.kind)
        _redraw(context)
        return {"FINISHED"}


class TM_OT_TemplateOpenFolder(Operator):
    bl_idname = "tm.template_open_folder"
    bl_label = "Open Local Template Folder"
    bl_description = "Open the folder with this computer's templates (files can be copied to other computers)"
    bl_options = {"INTERNAL"}

    kind: StringProperty(options={"HIDDEN"})

    def execute(self, context):
        bpy.ops.wm.path_open(filepath=TL.local_dir(self.kind, create=True))
        return {"FINISHED"}


class TM_OT_TemplateManageLocal(Operator):
    bl_idname = "tm.template_manage_local"
    bl_label = "Local Templates"
    bl_description = "List, delete and open this computer's templates of this kind"
    bl_options = {"INTERNAL"}

    kind: StringProperty(options={"HIDDEN"})

    def invoke(self, context, event):
        kind = self.kind

        def draw(menu, _context):
            lay = menu.layout
            entries = TL.local_entries(kind)
            if not entries:
                lay.label(text="No local templates yet", icon="INFO")
            for e in entries:
                op = lay.operator(TM_OT_TemplateDeleteLocal.bl_idname, text=e.name, icon="TRASH")
                op.kind, op.template_name = kind, e.name
            lay.separator()
            lay.operator(TM_OT_TemplateOpenFolder.bl_idname, icon="FILE_FOLDER").kind = kind

        context.window_manager.popup_menu(draw, title=f"Local {TL.KIND_LABELS.get(kind, kind)} Templates")
        return {"FINISHED"}


def draw_template_buttons(layout, kind: str, action: str = "INSERT", text: str = "Insert Template...",
                          save: bool = True, manage: bool = True):
    """picker button (+ save local / manage local); set context pointers on ``layout`` before calling"""
    row = layout.row(align=True)
    op = row.operator(TM_OT_TemplatePick.bl_idname, text=text, icon="IMPORT")
    op.kind, op.action = kind, action
    if save:
        row.operator(TM_OT_TemplateSaveLocal.bl_idname, text="", icon="FILE_NEW").kind = kind
    if manage:
        row.operator(TM_OT_TemplateManageLocal.bl_idname, text="", icon="PRESET").kind = kind
    return row


classes = (TM_OT_TemplatePick, TM_OT_TemplateSaveLocal, TM_OT_TemplateDeleteLocal, TM_OT_TemplateOpenFolder,
           TM_OT_TemplateManageLocal)
