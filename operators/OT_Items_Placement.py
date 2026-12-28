from bpy.types import (Operator)
from ..properties.PlacementProperties import PlacementProperties
from ..properties.AttachmentProperties import ATTACHMENT_PRESETS, ATTACHMENTS_PRESETS, apply_attachment_preset
from ..properties.PropertyIdentifiers import CollectionProp
from ..properties.Functions import *
from ..utils.Functions import *
from ..utils.NadeoXML import * 
from ..utils.ItemsExportV2Models import *
    
class TM_OT_Items_ItemConfig_SaveItemPlacementTemplate(Operator):
    bl_idname = "view3d.tm_save_item_config_placement_template"
    bl_description = "Save these placement parameters as a template"
    bl_icon = 'ADD'
    bl_label = "Save as Template"

    template_name: bpy.props.StringProperty("")
    overwrite: bpy.props.BoolProperty(name="Overwrite existing", default=False)


    def invoke(self, context, event):
        self._placement = getattr(context, "tm_placement", None)
        if self._placement is None:
            self.report({'ERROR'}, "No placement in context")
            return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        placement = getattr(self, "_placement", None)
        if placement is None:
            self.report({'ERROR'}, "No placement")
            return {'CANCELLED'}

        if not self.template_name:
            self.report({'ERROR'}, "Name cannot be empty")
            return {'CANCELLED'}

        local_names = [t.name for t in context.window_manager.tm_local_placement_templates]
        if self.template_name in local_names and not self.overwrite:
            self.report({'ERROR'}, f"'{self.template_name}' already exists locally (tick Overwrite)")
            return {'CANCELLED'}

        from .OT_Settings import save_local_placement_template
        save_local_placement_template(self.template_name, placement)
        return {'FINISHED'}
    
    def draw(self, context):
        tm_props = get_global_props()
        layout   = self.layout
        layout.prop(self, "template_name", text="Name")
        if self.template_name in [t.name for t in context.window_manager.tm_local_placement_templates]:
            layout.label(text="A local template with this name exists.", icon='ERROR')
            layout.prop(self, "overwrite")

class TM_OT_Items_ItemConfig_RemoveItemPlacementTemplate(Operator):
    bl_idname = "view3d.tm_remove_item_config_placement_template"
    bl_description = "Remove the selected template from where it is stored (blend file or local disk)"
    bl_icon = 'ADD'
    bl_label = "Remove Item Config Template"

    template_name: bpy.props.StringProperty("")

        
    def execute(self, context):
        source, template = find_placement_template(self.template_name)
        if template is None:
            return {"CANCELLED"}
        if source == TEMPLATE_SOURCE_LOCAL:
            from .OT_Settings import remove_local_placement_template
            remove_local_placement_template(template.name)
        else:
            remove_itemconfig_placement_template(template.name)
        return {"FINISHED"}

class TM_OT_Items_ItemConfig_CopyPlacementTemplateToLocal(Operator):
    bl_idname = "view3d.tm_copy_item_config_placement_template_to_local"
    bl_description = "Save the selected blend file template to your local templates"
    bl_label = "Save Template Locally"

    template_name: bpy.props.StringProperty("")

    def execute(self, context):
        source, template = find_placement_template(self.template_name)
        if template is None or source != TEMPLATE_SOURCE_BLEND:
            return {"CANCELLED"}
        from .OT_Settings import save_local_placement_template
        save_local_placement_template(template.name, template.config)
        return {"FINISHED"}
    
class TM_OT_Items_ItemConfig_UpdateBlendPlacementTemplate(Operator):
    bl_idname = "view3d.tm_update_blend_placement_template"
    bl_label = "Update Blend Copy from Local"
    bl_description = ("Overwrite the template embedded in the blend file with your local template of the same name "
                      "(everyone who opens the file then exports with the new values)")
    bl_options = {"REGISTER", "UNDO"}

    template_name: bpy.props.StringProperty("")

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event, message=f"Overwrite blend template '{self.template_name}' with the local one?")

    def execute(self, context):
        if not update_blend_placement_template(self.template_name):
            self.report({"ERROR"}, f"'{self.template_name}' needs a blend and a local template")
            return {"CANCELLED"}
        return {"FINISHED"}


class TM_OT_Items_ItemConfig_RemoveUnusedBlendPlacementTemplates(Operator):
    bl_idname = "view3d.tm_remove_unused_blend_placement_templates"
    bl_label = "Remove Unused Blend Templates"
    bl_description = "Remove templates embedded in the blend file that no item (and not the export default) uses by name"
    bl_options = {"REGISTER", "UNDO"}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        removed = remove_unused_blend_placement_templates()
        self.report({"INFO"}, f"Removed {len(removed)} template(s)" + (f": {', '.join(removed)}" if removed else ""))
        return {"FINISHED"}


class TM_OT_Items_Config_AddCompatiblePatchGroup(Operator):
    bl_idname = "view3d.tm_add_compatible_patch_group"
    bl_options = {"UNDO"}
    bl_label = "Add a compatible patch group"
    bl_description = "Add a compatible patch group"

    def execute(self, context):
        item = context.scene.tm_props.LI_cfg_compatibleGroups.add()  # empty, user picks or types
        item.value = "Border"   # default value, user can change it
        return {'FINISHED'}


class TM_OT_Items_Config_RemoveCompatiblePatchGroup(Operator):
    bl_idname = "view3d.tm_remove_compatible_patch_group"
    bl_options = {"UNDO"}
    bl_label = "Remove compatible patch group"

    index: bpy.props.IntProperty()

    def execute(self, context):
        context.scene.tm_props.LI_cfg_compatibleGroups.remove(self.index)
        return {'FINISHED'}

class TM_OT_Items_Config_AddPatchLayoutGroup(bpy.types.Operator):
    bl_idname = "view3d.tm_add_patch_group_ref"
    bl_options = {"UNDO"}
    bl_label = "Add Group"
    patch_index: bpy.props.IntProperty()

    def execute(self, context):
        tm_props = get_global_props()
        tm_props.LI_cfg_patchLayouts[self.patch_index].validForGroups.add()
        return {'FINISHED'}

class TM_OT_Items_Config_RemovePatchLayoutGroup(bpy.types.Operator):
    bl_idname = "view3d.tm_remove_patch_group_ref"
    bl_options = {"UNDO"}
    bl_label = "Remove Group"
    patch_index: bpy.props.IntProperty()
    group_index: bpy.props.IntProperty()

    def execute(self, context):
        tm_props = get_global_props()
        tm_props.LI_cfg_patchLayouts[self.patch_index].validForGroups.remove(self.group_index)
        return {'FINISHED'}

class TM_OT_Items_Config_AddPatchLayout(bpy.types.Operator):
    bl_idname = "view3d.tm_add_patch_layout"
    bl_options = {"UNDO"}
    bl_label = "Add Patch Layout"
    bl_description = "Add a new patch layout definition"

    def execute(self, context):
        tm_props = get_global_props()
        patch = tm_props.LI_cfg_patchLayouts.add()
        index = len(tm_props.LI_cfg_patchLayouts)
        patch.name = f"Patch Layout {index}"
        return {'FINISHED'}


class TM_OT_Items_Config_RemovePatchLayout(bpy.types.Operator):
    bl_idname = "view3d.tm_remove_patch_layout"
    bl_options = {"UNDO"}
    bl_label = "Remove Patch Layout"
    bl_description = "Remove this patch layout definition"

    index: bpy.props.IntProperty()

    def execute(self, context):
        tm_props = get_global_props()
        if 0 <= self.index < len(tm_props.LI_cfg_patchLayouts):
            tm_props.LI_cfg_patchLayouts.remove(self.index)
        return {'FINISHED'}

def draw_nightonly_option(self, context):
    layout = self.layout
    # return
    layout.split()
    row=layout.row()
    # row.alert = True
    row.prop(context.object.data, "night_only", text="Night & Sunset only")


class TM_OT_Items_Attachment_SelectSources(Operator):
    bl_idname = "view3d.tm_attachment_select_sources"
    bl_label = "Select Sources"
    bl_description = "Select the objects this attachment uses (points, emitters, curves, reference curves) in the viewport"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from ..utils.Attachments import source_objects, patch_objects
        slot = getattr(context, "tm_slot", None)
        patch = getattr(context, "tm_patch", None)
        if slot is not None:
            objs = [o for s in slot.sources for o in source_objects(s)]
        elif patch is not None:
            objs = patch_objects(patch)
        else:
            self.report({'ERROR'}, "No attachment in context")
            return {'CANCELLED'}
        layer = context.view_layer
        for o in layer.objects:
            if o.select_get():
                o.select_set(False)
        selected, hidden = [], 0
        for o in dict.fromkeys(objs):
            if layer.objects.get(o.name) is o and o.visible_get():
                o.select_set(True)
                selected.append(o)
            else:
                hidden += 1
        if selected:
            layer.objects.active = selected[0]
        msg = f"Selected {len(selected)} object(s)" + (f", {hidden} hidden or excluded" if hidden else "")
        self.report({'INFO'} if selected else {'WARNING'}, msg)
        return {'FINISHED'}


CREATE_TARGETS = [
    ("TARGET", "Source", "The source's object / collection"),
    ("REFERENCE", "Reference", "The reference curve of the source"),
    ("EDGE_A", "Edge A", "Edge A curve of the patch"),
    ("EDGE_B", "Edge B", "Edge B curve of the patch"),
    ("PROFILE", "Profile Curve", "Profile curve of the patch, halfway between its edges"),
]


def _slot_of_source(source):
    """the slot a source belongs to (sources live in slot.sources)"""
    path = source.path_from_id()          # tm_attachment_slots.slots[2].sources[0]
    return source.id_data.path_resolve(path.rsplit(".sources", 1)[0])


def _new_curve(name, start, direction, length=8.0):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    sp = cu.splines.new("BEZIER")
    sp.bezier_points.add(1)
    for i, p in enumerate(sp.bezier_points):
        p.co = start + direction * (length * i)
        p.handle_left_type = p.handle_right_type = 'AUTO'
    return bpy.data.objects.new(name, cu)


def _new_profile_curve(patch, name):
    """a curve halfway between the edges (to be moved onto the surface), None without edges"""
    from ..utils.Attachments import get_patch_edges, get_patch_profiles, surface_point
    edges = get_patch_edges(patch)
    if edges is None:
        return None
    lines = [edges[0], *get_patch_profiles(patch, edges), edges[1]]
    middle = [surface_point(list(section), 0.5) for section in zip(*lines)]
    chord = middle[-1] - middle[0]
    bent = any((p - middle[0]).cross(chord).length > 0.01 * chord.length for p in middle)
    count = min(len(middle), 5) if bent else 2
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    sp = cu.splines.new("BEZIER")
    sp.bezier_points.add(count - 1)
    for i, p in enumerate(sp.bezier_points):
        p.co = middle[round(i * (len(middle) - 1) / (count - 1))]
        p.handle_left_type = p.handle_right_type = 'AUTO'
    return bpy.data.objects.new(name, cu)


def _new_emitter(name, location):
    me = bpy.data.meshes.new(name)
    s = 2.0
    me.from_pydata([(-s, -s, 0), (s, -s, 0), (s, s, 0), (-s, s, 0)], [], [(0, 1, 2, 3)])
    ob = bpy.data.objects.new(name, me)
    ob.location = location
    mod = ob.modifiers.new("Points", 'PARTICLE_SYSTEM')
    ps = mod.particle_system.settings
    ps.type = 'HAIR'
    ps.count = 20
    ps.hair_length = 1.0
    ps.emit_from = 'FACE'
    ps.use_even_distribution = True
    return ob


def _points_node_group():
    """starter nodes of a Generated Points source: a point every 4 m along the curve, Y along it, Z up"""
    name = "TM Points On Curve"
    tree = next((t for t in bpy.data.node_groups if t.name == name and t.library is None), None)
    if tree is not None:
        return tree
    tree = bpy.data.node_groups.new(name, "GeometryNodeTree")
    tree.is_modifier = True
    tree.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    spacing = tree.interface.new_socket("Spacing", in_out="INPUT", socket_type="NodeSocketFloat")
    spacing.default_value, spacing.min_value, spacing.subtype = 4.0, 0.05, 'DISTANCE'
    tree.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")

    def node(kind, x, **settings):
        n = tree.nodes.new(kind)
        n.location.x = x
        for key, value in settings.items():
            setattr(n, key, value)
        return n
    start, end = node("NodeGroupInput", 0), node("NodeGroupOutput", 800)
    points = node("GeometryNodeCurveToPoints", 200, mode='LENGTH')
    align = node("FunctionNodeAlignRotationToVector", 400, axis='Y', pivot_axis='Z')
    store = node("GeometryNodeStoreNamedAttribute", 600, data_type='QUATERNION', domain='POINT')
    store.inputs["Name"].default_value = "rotation"      # read by Evaluated.generated_points
    link = tree.links.new
    link(start.outputs["Geometry"], points.inputs["Curve"])
    link(start.outputs["Spacing"], points.inputs["Length"])
    link(points.outputs["Tangent"], align.inputs["Vector"])
    link(points.outputs["Points"], store.inputs["Geometry"])
    link(align.outputs["Rotation"], next(s for s in store.inputs if s.name == "Value" and s.enabled))
    link(store.outputs["Geometry"], end.inputs["Geometry"])
    return tree


class TM_OT_Items_Attachment_CreateSource(Operator):
    bl_idname = "view3d.tm_attachment_create_source"
    bl_label = "Create"
    bl_description = ("Create the helper for this field at the 3D cursor (points collection with an empty, empty, "
                      "emitter plane with a hair particle system, curve or curve with point nodes) in the attachment's container of the "
                      "_attachments_ collection")
    bl_options = {"REGISTER", "UNDO"}

    target: bpy.props.EnumProperty(items=CREATE_TARGETS, default="TARGET")

    def execute(self, context):
        from mathutils import Vector
        from ..utils.AttachmentSlots import get_or_create_container, slot_container, PATCHES_KEY
        from ..properties.AttachmentProperties import (SOURCE_COLLECTION, SOURCE_EMPTY, SOURCE_PARTICLES, SOURCE_CURVE,
                                                       SOURCE_GENERATED)
        cursor = context.scene.cursor.location.copy()
        made = None
        if self.target in ("EDGE_A", "EDGE_B"):
            patch = getattr(context, "tm_patch", None)
            if patch is None:
                return {'CANCELLED'}
            owner = patch.id_data
            container = get_or_create_container(owner, PATCHES_KEY, "Patches")
            offset = Vector((0.0, 0.0, 0.0)) if self.target == "EDGE_A" else Vector((2.0, 0.0, 0.0))
            made = _new_curve(f"{patch.name} {self.target[-1]}", cursor + offset, Vector((0.0, 1.0, 0.0)))
            container.objects.link(made)
            setattr(patch, self.target.lower(), made)
        elif self.target == "PROFILE":
            entry = getattr(context, "tm_patch_profile", None)
            if entry is None:
                return {'CANCELLED'}
            patch = entry.id_data.path_resolve(entry.path_from_id().rsplit(".profile_curves", 1)[0])
            made = _new_profile_curve(patch, f"{patch.name} Profile")
            if made is None:
                self.report({'ERROR'}, "The patch needs edge A and edge B first")
                return {'CANCELLED'}
            get_or_create_container(entry.id_data, PATCHES_KEY, "Patches").objects.link(made)
            entry.curve = made
        else:
            source = getattr(context, "tm_slot_source", None)
            if source is None:
                return {'CANCELLED'}
            slot = _slot_of_source(source)
            owner = source.id_data
            container = slot_container(owner, slot)
            if self.target == "REFERENCE":
                made = _new_curve(f"{slot.name} Reference", cursor + Vector((0.0, 4.0, 0.0)), Vector((1.0, 0.0, 0.0)))
                container.objects.link(made)
                source.reference = made
            elif source.kind == SOURCE_COLLECTION:
                made = bpy.data.objects.new(f"{slot.name} Point", None)
                made.empty_display_type = 'ARROWS'
                made.location = cursor
                container.objects.link(made)
                source.collection = container
            elif source.kind == SOURCE_EMPTY:
                made = bpy.data.objects.new(f"{slot.name} Point", None)
                made.empty_display_type = 'ARROWS'
                made.location = cursor
                container.objects.link(made)
                source.empty = made
            elif source.kind == SOURCE_PARTICLES:
                made = _new_emitter(f"{slot.name} Emitter", cursor)
                container.objects.link(made)
                source.object = made
            elif source.kind == SOURCE_CURVE:
                made = _new_curve(f"{slot.name} Curve", cursor, Vector((1.0, 0.0, 0.0)))
                container.objects.link(made)
                source.curve = made
            elif source.kind == SOURCE_GENERATED:
                made = _new_curve(f"{slot.name} Points", cursor, Vector((1.0, 0.0, 0.0)))
                made.modifiers.new("Points", 'NODES').node_group = _points_node_group()
                container.objects.link(made)
                source.generator = made
        if made is not None and context.view_layer.objects.get(made.name) is made:
            for o in context.view_layer.objects:
                if o.select_get():
                    o.select_set(False)
            made.select_set(True)
            context.view_layer.objects.active = made
        return {'FINISHED'}


class TM_OT_Items_Patch_SwapEdges(Operator):
    bl_idname = "view3d.tm_patch_swap_edges"
    bl_label = "Swap Edges"
    bl_description = "Swap edge A and edge B (the patch side U 0 / U 1 changes)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        patch = getattr(context, "tm_patch", None)
        if patch is None:
            self.report({'ERROR'}, "No patch in context")
            return {'CANCELLED'}
        patch.edge_a, patch.edge_b = patch.edge_b, patch.edge_a
        _redraw_viewports(context)
        return {'FINISHED'}


def _redraw_viewports(context):
    for area in context.screen.areas if context.screen else ():
        area.tag_redraw()


class TM_OT_Items_Patch_FlipUp(Operator):
    bl_idname = "view3d.tm_patch_flip_up"
    bl_label = "Flip Up"
    bl_description = ("Turn the items placed on this patch upside down (their up = run direction x edge A->B). "
                      "Done by Reverse Direction or Swap Edges, whichever keeps the item front (yellow arrow)")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from ..utils.Attachments import patch_frame
        patch = getattr(context, "tm_patch", None)
        if patch is None:
            self.report({'ERROR'}, "No patch in context")
            return {'CANCELLED'}
        before = patch_frame(patch)
        if before is None:
            self.report({'ERROR'}, "The patch needs edge A and edge B")
            return {'CANCELLED'}
        front = before[4]
        patch.reverse = not patch.reverse
        after = patch_frame(patch)
        keep_reverse = after is not None and after[4].dot(front)
        patch.reverse = not patch.reverse
        patch.edge_a, patch.edge_b = patch.edge_b, patch.edge_a
        after = patch_frame(patch)
        keep_swap = after is not None and after[4].dot(front)
        if keep_reverse is not None and keep_reverse > keep_swap + 1e-6:
            patch.edge_a, patch.edge_b = patch.edge_b, patch.edge_a   # undo the swap, reverse instead
            patch.reverse = not patch.reverse
            self.report({'INFO'}, "Flipped up by reversing the direction")
        else:
            self.report({'INFO'}, "Flipped up by swapping the edges")
        _redraw_viewports(context)
        return {'FINISHED'}


class TM_OT_Items_Patch_ProfileCurve(Operator):
    bl_idname = "view3d.tm_patch_profile_curve"
    bl_label = "Profile Curves"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty(default=-1, options={'HIDDEN'})     # entry to remove, -1: add one

    @classmethod
    def description(cls, context, properties):
        if properties.index >= 0:
            return "Remove this profile curve from the patch (the curve object stays)"
        return ("Add a curve on the surface between edge A and edge B, so attached items follow a hump or a bowl "
                "instead of the straight line between the edges")

    def execute(self, context):
        patch = getattr(context, "tm_patch", None)
        if patch is None:
            self.report({'ERROR'}, "No patch in context")
            return {'CANCELLED'}
        if self.index < 0:
            patch.profile_curves.add()
        else:
            patch.profile_curves.remove(self.index)
        _redraw_viewports(context)
        return {'FINISHED'}


class TM_OT_Items_Attachment_HidePlaceholder(Operator):
    bl_idname = "view3d.tm_attachment_hide_placeholder"
    bl_label = "Hide Placeholders"
    bl_description = "Hide the placeholder models of all variant attachments of this item / variant (viewport preview)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        owner = getattr(context, "tm_slot_owner", None)
        if owner is None:
            self.report({'ERROR'}, "No slot owner in context")
            return {'CANCELLED'}
        for slot in getattr(owner, CollectionProp.ATTACHMENT_SLOTS).slots:
            slot.show_placeholder = False
        for area in context.screen.areas:
            area.tag_redraw()
        return {'FINISHED'}


class TM_OT_Items_Patch_ShowAll(Operator):
    bl_idname = "view3d.tm_patch_show_all"
    bl_label = "Show / Hide Patch Outlines"
    bl_description = "Show or hide the viewport outline of all patch attachments of this item / variant"
    bl_options = {"REGISTER", "UNDO"}

    show: bpy.props.BoolProperty(name="Show", default=True)

    def execute(self, context):
        owner = getattr(context, "tm_slot_owner", None)
        if owner is None:
            self.report({'ERROR'}, "No attachment owner in context")
            return {'CANCELLED'}
        for patch in getattr(owner, CollectionProp.ATTACHMENT_SLOTS).patches:
            patch.show_preview = self.show
        for area in context.screen.areas:
            area.tag_redraw()
        return {'FINISHED'}


class TM_OT_Items_Attachment_ParticlePlaceholder(Operator):
    bl_idname = "view3d.tm_attachment_particle_placeholder"
    bl_label = "Show Placeholders"
    bl_description = "Show the placeholder model matching each variant attachment's options (Spectator for PilotSlot, car for Slot, ...) at its points"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        owner = getattr(context, "tm_slot_owner", None)
        if owner is None:
            self.report({'ERROR'}, "No slot owner in context")
            return {'CANCELLED'}
        from ..utils.Attachments import get_particle_placeholder, get_attachment_placeholder_kind, get_slots
        # create the placeholders of all slots of the scene (the viewport overlay draws every slot that shows one)
        kinds = set()
        for c in [owner, *context.scene.collection.children_recursive]:
            for slot in get_slots(c) or ():
                kind = get_attachment_placeholder_kind(slot)
                if kind:
                    kinds.add(kind)
        for kind in kinds:
            get_particle_placeholder(kind)
        own = getattr(owner, CollectionProp.ATTACHMENT_SLOTS).slots
        for slot in own:
            slot.show_placeholder = True
        if not any(get_attachment_placeholder_kind(slot) for slot in own):
            self.report({'INFO'}, "No placeholder model for these attachments' options")
        for area in context.screen.areas:
            area.tag_redraw()
        return {'FINISHED'}


class TM_OT_Items_Attachments_LoadPreset(Operator):
    bl_idname = "view3d.tm_load_attachments_preset"
    bl_label = "Insert Attachments Preset"
    bl_description = "Choose a predefined set of slots: adds the slots, each with one empty (in the slot storage) at the 3D cursor"
    bl_options = {"REGISTER", "UNDO"}

    preset: bpy.props.StringProperty(default="", options={'SKIP_SAVE'})

    def invoke(self, context, event):
        owner = getattr(context, "tm_slot_owner", None)
        if owner is None:
            self.report({'ERROR'}, "No slot owner in context")
            return {'CANCELLED'}
        if self.preset:
            return self.execute(context)

        def draw(menu, _context):
            menu.layout.context_pointer_set("tm_slot_owner", owner)
            for name in ATTACHMENTS_PRESETS:
                menu.layout.operator(self.bl_idname, text=name).preset = name

        context.window_manager.popup_menu(draw, title="Insert Attachments Preset")
        return {'FINISHED'}

    def execute(self, context):
        from ..utils.AttachmentSlots import get_or_create_slot_storage
        from ..properties.AttachmentProperties import SOURCE_EMPTY
        owner = getattr(context, "tm_slot_owner", None)
        names = ATTACHMENTS_PRESETS.get(self.preset)
        if owner is None or names is None:
            self.report({'ERROR'}, "Preset could not be applied")
            return {'CANCELLED'}
        from ..utils.AttachmentSlots import link_container, slot_key
        storage = get_or_create_slot_storage(owner)
        # the preset's points go into one container of their own (named after the preset), linked to its slots
        container = bpy.data.collections.new(self.preset)
        storage.children.link(container)
        setattr(container, CollectionProp.COLLECTION_TYPE, COLLECTION_GROUP_CONTAINER)
        slots = getattr(owner, CollectionProp.ATTACHMENT_SLOTS)
        for preset_name, number in names:
            name = f"{preset_name} {number:02d}" if number is not None else preset_name
            slot = slots.slots.add()
            slot.name = name
            apply_attachment_preset(slot, preset_name, number)
            # point at the 3D cursor, move/rotate it afterwards
            empty = bpy.data.objects.new(f"{name} Point", None)
            empty.empty_display_type = 'ARROWS'
            empty.empty_display_size = 1.0
            empty.location = context.scene.cursor.location
            container.objects.link(empty)
            link_container(container, slot_key(slot))
            source = slot.sources.add()
            source.kind = SOURCE_EMPTY
            source.empty = empty
        slots.slots_index = len(slots.slots) - 1
        return {'FINISHED'}



