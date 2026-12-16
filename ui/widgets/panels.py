import bpy
from bpy.props import StringProperty, CollectionProperty, BoolProperty

# root package of the addon ("blendermania-addon", "blendermania-addon-master", "bl_ext.<repo>.blendermania", ...):
# AddonPreferences.bl_idname and preferences.addons[] key must match the installed module name
ADDON_ID = __package__.rsplit(".ui.widgets", 1)[0]

class TM_HiddenView(bpy.types.PropertyGroup):
    view_id: StringProperty()

def _prefs_changed(self, context):
    context.preferences.is_dirty = True    # saved with the preferences on quit (never save_userpref here)


class TM_Preferences(bpy.types.AddonPreferences):
    bl_idname = ADDON_ID

    hidden_views: CollectionProperty(type=TM_HiddenView)
    online_material_library_dont_ask: BoolProperty(
        name="Don't ask again",
        description="Blender 5.3+: don't ask on startup to add the online material library while none is installed",
        default=False, update=_prefs_changed)

    def draw(self, context):
        self.layout.label(text="Panel visibility is managed in the 'Views' panel.")
        self.layout.prop(self, "online_material_library_dont_ask", text="Don't ask to add the material library on startup")


def get_prefs(context=None):
    context = context or bpy.context
    addons = context.preferences.addons
    return context.preferences.addons[ADDON_ID].preferences

def is_hidden(view_id, context=None):
    return any(h.view_id == view_id for h in get_prefs(context).hidden_views)

def set_hidden(view_id, hidden, context=None):
    prefs = get_prefs(context)
    idx = next((i for i, h in enumerate(prefs.hidden_views)
                if h.view_id == view_id), -1)
    if hidden and idx < 0:
        prefs.hidden_views.add().view_id = view_id
    elif not hidden and idx >= 0:
        prefs.hidden_views.remove(idx)

# Registry

VIEW_REGISTRY = []   # list of panel classes that can be toggled


class ExternalView:
    """toggle for panels registered elsewhere (e.g. NICE, registered late): their poll checks is_hidden(view_id)"""
    def __init__(self, view_id, view_label, view_group="Core", legacy_only=False):
        self.view_id, self.view_label, self.view_group = view_id, view_label, view_group
        self.legacy_only = legacy_only      # panel only exists in the Legacy workflow: no toggle in Standard

NICE_VIEW_ID = "nice"
EXTERNAL_VIEWS = [ExternalView(NICE_VIEW_ID, "NICE", "Map & Tools", legacy_only=True)]

def _legacy_active():
    from ...utils.Wiki import is_extended_active
    return not is_extended_active()

def add_view_poll(panel_cls, view_id, legacy_only=False):
    """hide a panel registered outside VIEW_REGISTRY via the Views settings (call before it is registered,
    Blender only calls a poll that exists at registration); keeps the panel's own poll.
    legacy_only: also hidden while the Standard workflow is active"""
    if panel_cls.__dict__.get("_view_poll_id") == view_id:     # already wrapped (addon re-registered)
        return
    panel_cls._view_poll_id = view_id
    own = panel_cls.__dict__.get("poll")
    own = own.__func__ if isinstance(own, classmethod) else None

    def poll(cls, context):
        if is_hidden(view_id, context) or (legacy_only and not _legacy_active()):
            return False
        return own(cls, context) if own else True
    panel_cls.poll = classmethod(poll)

def all_views():
    """everything the Views settings / presets toggle"""
    return [*VIEW_REGISTRY, *EXTERNAL_VIEWS]

def visible_views():
    """views listed in the Views panel: legacy only ones only while Legacy is active"""
    legacy = _legacy_active()
    return [v for v in all_views() if legacy or not getattr(v, "legacy_only", False)]

class ViewPanelMixin:
    view_id = ""          # stable id, never change once released
    view_label = ""       # shown in the Views panel
    view_group = "Core"   # used to group the toggles
 
    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if cls.view_id:
            VIEW_REGISTRY.append(cls)
 
    @classmethod
    def poll(cls, context):
        if is_hidden(cls.view_id, context):
            return False
        return cls.view_poll(context)
 
    @classmethod
    def view_poll(cls, context):
        """Override: panel-specific conditions."""
        return True


# --------------------------------------------------------------------------
# Operators
# --------------------------------------------------------------------------
 
class TM_OT_toggle_view(bpy.types.Operator):
    bl_idname = "tm.toggle_view"
    bl_label = "Toggle View"
    bl_options = {'INTERNAL'}
 
    view_id: StringProperty()
 
    def execute(self, context):
        set_hidden(self.view_id, not is_hidden(self.view_id, context), context)
        _redraw()
        return {'FINISHED'}
 
 
class TM_OT_view_preset(bpy.types.Operator):
    bl_idname = "tm.view_preset"
    bl_label = "Apply View Preset"
    bl_options = {'INTERNAL'}
 
    preset: StringProperty()   # "ALL", "MINIMAL" or a group name
 
    def execute(self, context):
        for cls in all_views():
            if self.preset == "ALL":
                hide = False
            elif self.preset == "NONE":
                hide = True
            elif self.preset == "MINIMAL":
                hide = cls.view_group != "Core"
            else:   # show only the named group
                hide = cls.view_group != self.preset
            set_hidden(cls.view_id, hide, context)
        _redraw()
        return {'FINISHED'}
 
 
def _redraw():
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()

# registration

def _classes():
    return (
        TM_HiddenView,
        TM_Preferences,        
        TM_OT_toggle_view,
        TM_OT_view_preset,
        *VIEW_REGISTRY,
    )


def register_panel_widgets():
    for cls in _classes():
        bpy.utils.register_class(cls)
 
 
def unregister_panel_widgets():
    for cls in reversed(_classes()):
        bpy.utils.unregister_class(cls)