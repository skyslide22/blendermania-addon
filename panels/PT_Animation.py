
import bpy
from bpy.types import (Panel, Operator)
from ..ui.widgets.panels import ViewPanelMixin, is_hidden
from ..utils.Constants import PANEL_CLASS_COMMON_DEFAULT_PROPS

HEADER_VIEW_ID = "preview_header"
PLAY_SHORTCUT = "Shift Alt Space"


class MY_OT_reset_value(Operator):
    bl_idname = "tm.reset_animation_time"
    bl_label = "Reset"
    bl_description = "Pause the preview and set its time back to 0 (timeline: stop playback, go to the start frame)"

    def execute(self, context):
        scene = context.scene
        if scene.tm_preview_use_timeline:
            screen = context.screen
            if screen is not None and screen.is_animation_playing:
                bpy.ops.screen.animation_cancel(restore_frame=False)
            scene.frame_set(scene.frame_start)
        else:
            scene.tm_preview_playing = False
            scene.tm_preview_time = 0
        return {'FINISHED'}


class TM_OT_PreviewFitTimeline(Operator):
    bl_idname = "tm.preview_fit_timeline"
    bl_label = "Fit Timeline"
    bl_description = ("Set the frame range to 0 .. the longest animation cycle of the previewed moving groups "
                      "(at the current fps and preview speed), so the timeline loops one full cycle")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        from ..utils.Animations import longest_cycle, fit_timeline_end
        scene = context.scene
        cycle_ms, _col = longest_cycle(scene, max_age=0.0)
        if cycle_ms <= 0:
            self.report({'WARNING'}, "No animated moving group in the preview scope")
            return {'CANCELLED'}
        scene.frame_start = 0
        scene.frame_end = fit_timeline_end(scene, cycle_ms)
        self.report({'INFO'}, f"Timeline 0 - {scene.frame_end} ({cycle_ms / 1000:.2f} s cycle)")
        return {'FINISHED'}


class TM_OT_PreviewTogglePlay(Operator):
    bl_idname = "tm.preview_toggle_play"
    bl_label = "Play / Pause Preview"
    bl_description = (f"Play or pause the Blendermania preview ({PLAY_SHORTCUT}). "
                      "Turns the moving parts preview on if no preview is active")

    def execute(self, context):
        from ..utils.Animations import any_preview_active
        scene = context.scene
        if not any_preview_active(scene):
            scene.tm_preview_enabled = True
            self.report({'INFO'}, "Moving parts preview on")
        if scene.tm_preview_use_timeline:
            bpy.ops.screen.animation_play()
        else:
            scene.tm_preview_playing = not scene.tm_preview_playing
        return {'FINISHED'}


class TM_OT_PreviewAllOff(Operator):
    bl_idname = "tm.preview_all_off"
    bl_label = "Preview Off"
    bl_description = ("Switch every Blendermania preview off (moving parts, UV, FX, tree leaves, lights) and pause "
                      "the clock: nothing is computed or drawn for the preview anymore")

    def execute(self, context):
        scene = context.scene
        if scene.tm_preview_use_timeline:
            screen = context.screen
            if screen is not None and screen.is_animation_playing:
                bpy.ops.screen.animation_cancel(restore_frame=False)
        else:
            scene.tm_preview_playing = False
        fx = getattr(scene, "tm_fx_preview", None)
        if fx is not None:
            fx.show = False
            fx.show_trees = False
        for prop in ("tm_preview_uv_anims", "tm_preview_light_anims", "tm_preview_enabled"):
            if getattr(scene, prop, False):
                setattr(scene, prop, False)
        return {'FINISHED'}


def draw_auto_keying_warning(layout, context) -> bool:
    """Blender's Auto Keying turns every move into a keyframe; keyframes make objects jump back on frame
    changes and are ignored by Trackmania. Returns True when the warning was drawn."""
    ts = context.scene.tool_settings
    if not ts.use_keyframe_insert_auto:
        return False
    box = layout.box()
    col = box.column(align=True)
    col.alert = True
    col.label(text="Auto Keying is on", icon='ERROR')
    col.label(text="Moving objects creates keyframes")
    col.label(text="-> objects jump back on frame change")
    col.label(text="-> Trackmania ignores them")
    row = box.row()
    row.prop(ts, "use_keyframe_insert_auto", text="Turn Auto Keying off", toggle=True, icon='REC')
    return True


def _is_playing(scene, context) -> bool:
    if scene.tm_preview_use_timeline:
        return bool(context.screen and context.screen.is_animation_playing)
    return scene.tm_preview_playing


def draw_cycle_info(layout, scene):
    """timeline mode: hint when the longest moving group cycle does not fit into the frame range"""
    from ..utils.Animations import longest_cycle, timeline_ms
    cycle_ms, col = longest_cycle(scene)
    if cycle_ms <= 0 or scene.tm_preview_speed <= 0 or cycle_ms <= timeline_ms(scene) + 1e-3:
        return
    box = layout.box()
    c = box.column(align=True)
    c.label(text=f"Cycle {cycle_ms / 1000:.2f} s > timeline {timeline_ms(scene) / 1000:.2f} s", icon='INFO')
    if col is not None:
        c.label(text=f"Longest: {col.name}", icon='OUTLINER_COLLECTION')
    c.operator(TM_OT_PreviewFitTimeline.bl_idname, icon='PREVIEW_RANGE')


def _viewport_shows_lights(ctx) -> bool:
    """any 3D view in Rendered shading, or Material Preview with scene lights (Solid never shows light power/colour)"""
    for area in ctx.screen.areas if ctx.screen else ():
        if area.type == "VIEW_3D":
            shading = area.spaces.active.shading
            if shading.type == "RENDERED" or (shading.type == "MATERIAL" and shading.use_scene_lights):
                return True
    return False


def draw_preview(l, ctx):
    """full preview controls, used by the sidebar panel and the viewport header popover"""
    s = ctx.scene
    fx = getattr(s, "tm_fx_preview", None)

    # toggles in two rows: one column per kind (FX with its sound below it)
    grid = l.row(align=False)
    c = grid.column(align=True)
    c.prop(s, "tm_preview_enabled", text="Moving", toggle=True, icon='ANIM')
    if hasattr(s, "tm_preview_uv_anims"):
        c.prop(s, "tm_preview_uv_anims", text="UV", toggle=True, icon='UV')
    if fx is not None:
        c = grid.column(align=True)
        c.prop(fx, "show", text="FX", toggle=True, icon='PARTICLES')
        r = c.row(align=True)
        r.active = fx.show
        r.prop(fx, "sound", text="Sound", toggle=True, icon='SPEAKER')
    c = grid.column(align=True)
    if fx is not None:
        c.prop(fx, "show_trees", text="Leaves", toggle=True, icon='OUTLINER_OB_FORCE_FIELD')
    if hasattr(s, "tm_preview_light_anims"):
        c.prop(s, "tm_preview_light_anims", text="Lights", toggle=True, icon='LIGHT')
    if fx is not None and fx.show:
        header, body = l.panel("tm_preview_fx_options", default_closed=True)
        header.label(text="FX Options", icon='PARTICLES')
        if body is not None:
            body.use_property_split = True
            body.use_property_decorate = False
            body.prop(fx, "game_phase")
            body.prop(fx, "max_fx")
        from ..FX.preview import STATUS
        if STATUS["total"] > STATUS["shown"]:
            l.label(text=f"FX: showing {STATUS['shown']} of {STATUS['total']} (active, selected, nearest)", icon='INFO')
    if getattr(s, "tm_preview_light_anims", False) and not _viewport_shows_lights(ctx):
        l.label(text="Lights show in Rendered view, or Material Preview with Scene Lights", icon='INFO')

    col = l.column(align=True)
    playing = _is_playing(s, ctx)
    r = col.row(align=True)
    r.scale_y = 1.2
    r.operator(TM_OT_PreviewTogglePlay.bl_idname, text="Pause" if playing else "Play",
               icon='PAUSE' if playing else 'PLAY', depress=playing)
    from ..utils.Animations import any_preview_active
    if any_preview_active(s):
        r.operator(TM_OT_PreviewAllOff.bl_idname, text="Off", icon='QUIT')
    r = col.row(align=True)
    if s.tm_preview_use_timeline:
        r.label(text=f"Timeline: frame {s.frame_current}", icon='TIME')
    else:
        r.prop(s, "tm_preview_time")
    r.operator("tm.reset_animation_time", text="", icon='LOOP_BACK')
    col.prop(s, "tm_preview_speed")
    if s.tm_preview_use_timeline:
        draw_cycle_info(l, s)
    if hasattr(s, "tm_preview_active_collection_only"):
        from ..utils.Animations import scope_collection
        r = l.row(align=True)
        r.prop(s, "tm_preview_active_collection_only")
        if s.tm_preview_active_collection_only:
            scope = scope_collection(s, ctx)
            r.label(text=scope.name if scope else "(all)", icon='OUTLINER_COLLECTION')
    l.prop(s, "tm_preview_use_timeline")
    l.label(text=f"Play/Pause: {PLAY_SHORTCUT}", icon='INFO')

    draw_auto_keying_warning(l, ctx)


class TM_PT_Animation_Preview(ViewPanelMixin, Panel):
    """one preview clock for moving parts, particle fx and tree propagation"""
    view_id = "animation_preview"
    view_label = "Preview"

    bl_label   = "Preview"
    bl_idname  = "TM_PT_Animation_Preview"
    locals().update( PANEL_CLASS_COMMON_DEFAULT_PROPS )
    bl_order = 10  # Blendermania tab: settings 0, preview 10, manipulations 20, export 30, map 40, materials 50, asset library 60, textures 65, editor trails 70, NICE 80, imports 90, project 100

    @classmethod
    def view_poll(self, context):
        return True

    def draw_header(self, ctx):
        self.layout.label(icon='PLAY')

    def draw_header_preset(self, ctx):
        from .LibraryInstallUI import draw_info_button
        draw_info_button(self.layout, "Preview", (
            "One clock for all previews: moving parts, FX and tree leaves",
            "",
            "Moving Parts: moves the objects of moving groups while active,",
            "-> they are restored when switched off and before every export",
            "FX / Tree Leaves: viewport overlays only, nothing is added to the scene",
            "-> their settings are in the FX / tree model panels",
            "",
            f"Quick access: viewport header (play, time, ▾ for all settings), {PLAY_SHORTCUT}",
            "-> the header controls can be hidden in Settings > Views",
            "",
            "The own clock never changes the Blender frame, so no keyframes are evaluated",
            "-> 'Sync with Timeline' uses the Blender timeline instead (Space plays)",
            "Speed also scales the timeline time (slow motion); fps only changes the smoothness",
            "Trackmania ignores Blender keyframes: keep Auto Keying off",
        ))

    def draw(self, ctx):
        draw_preview(self.layout, ctx)


class TM_PT_Preview_Header(ViewPanelMixin, Panel):
    """popover of the viewport header controls; its view toggle also hides the header controls"""
    view_id = HEADER_VIEW_ID
    view_label = "Preview (viewport header)"

    bl_label = "Blendermania Preview"
    bl_idname = "TM_PT_Preview_Header"
    bl_space_type = "VIEW_3D"
    bl_region_type = "HEADER"
    bl_ui_units_x = 12

    def draw(self, ctx):
        self.layout.label(text="Blendermania Preview", icon='PLAY')
        draw_preview(self.layout, ctx)


def draw_header_controls(self, context):
    """compact preview controls in the 3D viewport header: play/pause, time, popover with everything else"""
    try:
        if is_hidden(HEADER_VIEW_ID, context):
            return
    except KeyError:   # addon preferences missing (imported, not enabled)
        pass
    from ..utils.Animations import any_preview_active
    s = context.scene
    if not hasattr(s, "tm_preview_enabled"):
        return
    active = any_preview_active(s)
    playing = _is_playing(s, context)

    row = self.layout.row(align=True)
    row.operator(TM_OT_PreviewTogglePlay.bl_idname, text="", icon='PAUSE' if playing else 'PLAY', depress=playing)
    if active and not s.tm_preview_use_timeline:
        sub = row.row(align=True)
        sub.ui_units_x = 4.5
        sub.prop(s, "tm_preview_time", text="")
    if s.tm_preview_use_timeline or active:
        row.operator(MY_OT_reset_value.bl_idname, text="", icon='LOOP_BACK')
    if active:
        row.operator(TM_OT_PreviewAllOff.bl_idname, text="", icon='QUIT')
    row.popover(panel=TM_PT_Preview_Header.bl_idname, text="" if active else "Preview")


_keymaps = []


def register_preview_header():
    bpy.utils.register_class(TM_OT_PreviewTogglePlay)
    bpy.utils.register_class(TM_OT_PreviewFitTimeline)
    bpy.utils.register_class(TM_OT_PreviewAllOff)
    bpy.types.VIEW3D_HT_header.append(draw_header_controls)
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name="3D View", space_type="VIEW_3D")
        kmi = km.keymap_items.new(TM_OT_PreviewTogglePlay.bl_idname, "SPACE", "PRESS", shift=True, alt=True)
        _keymaps.append((km, kmi))


def unregister_preview_header():
    for km, kmi in _keymaps:
        km.keymap_items.remove(kmi)
    _keymaps.clear()
    bpy.types.VIEW3D_HT_header.remove(draw_header_controls)
    bpy.utils.unregister_class(TM_OT_PreviewAllOff)
    bpy.utils.unregister_class(TM_OT_PreviewFitTimeline)
    bpy.utils.unregister_class(TM_OT_PreviewTogglePlay)
