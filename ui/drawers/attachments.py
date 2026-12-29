import bpy
import gpu
import numpy as np
from mathutils import Vector
from gpu_extras.batch import batch_for_shader

from ...properties.AttachmentProperties import (
    AttachmentOptionProperties,
    AttachmentSlotProperties,
    AttachmentSlotsProperties,
    AttachmentSlotSourceProperties,
    ItemPatchProperties,
    ATTACHMENT_INT_KEYS,
    ATTACHMENT_KNOWN_KEYS,
    SOURCE_COLLECTION, SOURCE_EMPTY, SOURCE_PARTICLES, SOURCE_CURVE, SOURCE_VERTEX_GROUP, SOURCE_GENERATED, LINE_SOURCES, ORIENT_WORLD_DIR, ORIENT_TOWARD_REFERENCE, ORIENT_OWN,
    get_podium_slots, _redraw_patch_preview,
)
from ...properties.PropertyIdentifiers import CollectionProp
from ...utils import UiCache
from ...utils.Animations import selected_item
from ...utils.Constants import *
from ...utils.Attachments import (
    get_item_attachment_warnings, get_slots, get_slot_matrices_cached, get_source_matrices_cached, get_slot_owner, get_slot_warnings,
    get_attachment_placeholder_kind, get_placeholder_object, source_used_spacings,
    get_patches, get_patch_edges, get_patch_profiles, get_patch_warnings, patch_frame,
    get_patch_hints, get_slot_hints, is_outer_first,
)
from ...utils.FunctionsV2 import (
    get_item_root, is_attachments_collection, is_collection_ignored, is_inside_attachments_collection,
)
from ...ui.widgets.lists import *
from .patch_fill import draw_patch_fill
from ...ui.widgets.foldouts import *


# callbacks for list items
def _attachment_entry_added(owner, item, index):
    # preselect the first known key which is not used in this option yet
    used = {e.key for e in owner.entries if e != item}
    item.key = next((k for k in ATTACHMENT_KNOWN_KEYS if k not in used), item.key)

def _slot_added(owner, item, index):
    if not item.name or item.name == "Slot":
        item.name = f"Attachment {index + 1}"

def _patch_added(owner, item, index):
    if not item.name or item.name == "Patch":
        item.name = f"Patch {index + 1}"

def _draw_patch_row(layout, item, index):
    row = layout.row(align=True)
    row.prop(item, "name", text="", emboss=False, icon='MOD_CURVE')
    sub = row.row(align=True)
    sub.alignment = 'RIGHT'
    sub.label(text=item.group or "-")
    sub.prop(item, "show_preview", text="", emboss=False, icon='HIDE_OFF' if item.show_preview else 'HIDE_ON')

def _draw_slot_row(layout, item, index):
    row = layout.row(align=True)
    row.prop(item, "name", text="", emboss=False, icon='EMPTY_AXIS')
    sub = row.row(align=True)
    sub.alignment = 'RIGHT'
    sub.label(text=f"L{item.layout}  {len(item.sources)} src  {len(item.options)} opt")
    sub.prop(item, "show_placeholder", text="", emboss=False,
             icon='HIDE_OFF' if item.show_placeholder else 'HIDE_ON')

def _profile_curve_removed(patch, index):
    _redraw_patch_preview(patch, bpy.context)

def register_attachment_callbacks():
    global _draw_handle
    register_list_hooks(AttachmentOptionProperties, "entries", after_add=_attachment_entry_added)
    register_list_hooks(AttachmentSlotsProperties, "slots", after_add=_slot_added)
    register_row_drawer(AttachmentSlotProperties, _draw_slot_row)
    register_list_hooks(AttachmentSlotsProperties, "patches", after_add=_patch_added)
    register_row_drawer(ItemPatchProperties, _draw_patch_row)
    register_list_hooks(ItemPatchProperties, "profile_curves", after_remove=_profile_curve_removed)
    if _draw_handle is None:
        _draw_handle = bpy.types.SpaceView3D.draw_handler_add(_draw_attachment_placeholders, (), 'WINDOW', 'POST_VIEW')

def unregister_attachment_callbacks():
    global _draw_handle
    unregister_list_hooks(AttachmentOptionProperties, "entries")
    unregister_list_hooks(AttachmentSlotsProperties, "slots")
    unregister_row_drawer(AttachmentSlotProperties)
    unregister_list_hooks(AttachmentSlotsProperties, "patches")
    unregister_row_drawer(ItemPatchProperties)
    unregister_list_hooks(ItemPatchProperties, "profile_curves")
    if _draw_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, 'WINDOW')
        _draw_handle = None


# viewport preview of the placeholder models (original material colors) at the attachment points of every attachment
# (empties and particles, the same matrices the export writes, at real size), nothing is added to the scene/item.
# Which model is shown depends on the attachment (see PLACEHOLDER_RULES). Needs the placeholder objects to exist
# (created by the "Show Placeholder" button).
_draw_handle = None
_batch_cache: dict = {}
_LIGHT_DIR = np.array([0.35, 0.45, 0.82], dtype=np.float32) / np.linalg.norm([0.35, 0.45, 0.82])

def _material_image(mat):
    """the color image of the material (image node linked to the base color, else any image node)"""
    tree = getattr(mat, "node_tree", None) if mat else None
    if tree is None:
        return None
    bsdf = next((n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    node = None
    if bsdf is not None and "Base Color" in bsdf.inputs and bsdf.inputs["Base Color"].is_linked:
        node = bsdf.inputs["Base Color"].links[0].from_node
    if node is None or node.type != 'TEX_IMAGE':
        node = next((n for n in tree.nodes if n.type == 'TEX_IMAGE' and n.image), None)
    image = getattr(node, "image", None)
    if image is None or not image.size[0] or not image.size[1]:
        return None
    return image

def _material_color(mat) -> tuple[float, float, float, float]:
    """base color of the material (principled bsdf of the fbx import), falls back to the viewport color"""
    if mat is None:
        return (0.8, 0.8, 0.8, 1.0)
    # viewport color is what the solid viewport (and particle instances) show
    viewport = tuple(mat.diffuse_color)
    if any(abs(c - 0.8) > 0.01 for c in viewport[:3]):
        return viewport
    tree = getattr(mat, "node_tree", None)
    if tree is not None:
        bsdf = next((n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if bsdf is not None and "Base Color" in bsdf.inputs:
            base = bsdf.inputs["Base Color"]
            if not base.is_linked:
                return tuple(base.default_value)
            # linked to an image: use its average color
            node = base.links[0].from_node
            image = getattr(node, "image", None)
            if image is not None and image.size[0] and image.size[1]:
                px = np.empty(image.size[0] * image.size[1] * image.channels, dtype=np.float32)
                image.pixels.foreach_get(px)
                avg = px.reshape(-1, image.channels).mean(axis=0)
                return (float(avg[0]), float(avg[1]), float(avg[2]), 1.0)
    return viewport

def _get_placeholder_batch(mesh):
    key = (mesh.name, len(mesh.vertices), len(mesh.polygons), len(mesh.materials))
    batch = _batch_cache.get(key)
    if batch is None:
        mesh.calc_loop_triangles()
        tri_count = len(mesh.loop_triangles)
        verts = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
        mesh.vertices.foreach_get("co", verts)
        tri_verts = np.empty(tri_count * 3, dtype=np.int32)
        mesh.loop_triangles.foreach_get("vertices", tri_verts)
        normals = np.empty(tri_count * 3, dtype=np.float32)
        mesh.loop_triangles.foreach_get("normal", normals)
        mat_index = np.empty(tri_count, dtype=np.int32)
        mesh.loop_triangles.foreach_get("material_index", mat_index)

        palette = np.array([_material_color(m) for m in mesh.materials] or [(0.8, 0.8, 0.8, 1.0)], dtype=np.float32)
        mat_index = np.clip(mat_index, 0, len(palette) - 1)
        # constant material colors are linear -> display
        disp = np.power(np.clip(palette[mat_index][:, :3], 0.0, 1.0), 1.0 / 2.2)

        # textured materials: sample the image at the uv centroid of each triangle
        uv_layer = mesh.uv_layers.active
        if uv_layer is not None:
            uvs = np.empty(len(mesh.loops) * 2, dtype=np.float32)
            uv_layer.uv.foreach_get("vector", uvs)
            uvs = uvs.reshape(-1, 2)
            tri_loops = np.empty(tri_count * 3, dtype=np.int32)
            mesh.loop_triangles.foreach_get("loops", tri_loops)
            centroid = uvs[tri_loops.reshape(-1, 3)].mean(axis=1)
            for index, mat in enumerate(mesh.materials):
                image = _material_image(mat)
                sel = mat_index == index
                if image is None or not sel.any():
                    continue
                w, h, ch = image.size[0], image.size[1], image.channels
                px = np.empty(w * h * ch, dtype=np.float32)
                image.pixels.foreach_get(px)
                px = px.reshape(h, w, ch)[:, :, :3]
                x = np.clip((centroid[sel, 0] % 1.0 * w).astype(np.int32), 0, w - 1)
                y = np.clip((centroid[sel, 1] % 1.0 * h).astype(np.int32), 0, h - 1)
                disp[sel] = np.clip(px[y, x], 0.0, 1.0)

        # simple fixed light so the shape is readable
        shade = 0.45 + 0.55 * np.clip(normals.reshape(-1, 3) @ _LIGHT_DIR, 0.0, 1.0)
        rgb = disp * shade[:, None]
        rgba = np.concatenate([rgb, np.ones((tri_count, 1), dtype=np.float32)], axis=1)

        pos = verts.reshape(-1, 3)[tri_verts]
        col = np.repeat(rgba, 3, axis=0).astype(np.float32)
        shader = gpu.shader.from_builtin('SMOOTH_COLOR')
        batch = batch_for_shader(shader, 'TRIS', {"pos": pos, "color": col})
        _batch_cache.clear() if len(_batch_cache) > 16 else None
        _batch_cache[key] = batch
    return batch

_slot_owners = UiCache.Kept(float("inf"))     # only collection changes matter (the slots are collection settings)


def _slot_owner_collections(item) -> tuple:
    """the item and the collections in it (variants) that have attachments, kept until collections change: the draw runs
    on every viewport redraw (each preview frame)"""
    return _slot_owners.get(item.as_pointer(), lambda: tuple(
        c for c in (item, *item.children_recursive) if get_slots(c) or get_patches(c)))


_curve_slots: list = []
_preview_patches: list = []
_PATCH_COLOR_A = (1.0, 0.55, 0.1, 1.0)    # edge A orange
_PATCH_COLOR_B = (0.2, 0.8, 1.0, 1.0)     # edge B cyan
_PATCH_COLOR_RUNG = (0.9, 0.9, 0.9, 0.5)
_PATCH_COLOR_FRONT = (1.0, 0.9, 0.1, 1.0)      # expected item front of the selected patch, yellow
_PATCH_COLOR_UP = (0.35, 0.55, 1.0, 1.0)       # item up, blue
_PATCH_COLOR_DOWN = (1.0, 0.15, 0.15, 1.0)     # item up pointing down (placed upside down), red
_active_patches: list = []   # the selected patch of every owner: gets the run + facing arrows


def _arrow(pos, col, base, direction, length, color):
    """line + 2 head strokes (in the horizontal plane) from base along direction"""
    d = Vector(direction)
    if d.length < 1e-6:
        return
    d.normalize()
    tip = base + d * length
    side = d.cross(Vector((0.0, 0.0, 1.0)))
    if side.length < 1e-6:
        side = Vector((1.0, 0.0, 0.0))
    side.normalize()
    head = length * 0.25
    for p, q in ((base, tip), (tip, tip - d * head + side * head * 0.6), (tip, tip - d * head - side * head * 0.6)):
        pos += [p[:], q[:]]
        col += [color, color]


def _draw_patches():
    """outline of the placement patches: edge A orange, edge B cyan, a rung every few points, an arrow along V"""
    pos, col = [], []
    for patch in _preview_patches:
        try:
            edges = get_patch_edges(patch)
        except ReferenceError:
            continue
        if edges is None:
            continue
        a, b = edges
        profiles = get_patch_profiles(patch, edges)
        inner, outer = (b, a) if is_outer_first(patch) else (a, b)
        for pts, c in ((inner, _PATCH_COLOR_A), (outer, _PATCH_COLOR_B), *((p, _PATCH_COLOR_RUNG) for p in profiles)):
            for p, q in zip(pts, pts[1:]):
                pos += [p[:], q[:]]
                col += [c, c]
        step = max(1, len(a) // 16)
        for i in list(range(0, len(a), step)) + [len(a) - 1]:
            section = [a[i], *(p[i] for p in profiles), b[i]]     # along the surface
            for p, q in zip(section, section[1:]):
                pos += [p[:], q[:]]
                col += [_PATCH_COLOR_RUNG] * 2
        # arrow at the start, in the middle between the edges, pointing along V
        if len(a) >= 2:
            mid0 = (a[0] + b[0]) / 2
            mid1 = (a[1] + b[1]) / 2
            d = mid1 - mid0
            if d.length > 1e-6:
                d.normalize()
                tip = mid0 + d * 1.5
                pos += [mid0[:], tip[:]]
                col += [_PATCH_COLOR_RUNG] * 2
    for patch in _active_patches:
        try:
            frame = patch_frame(patch)
        except ReferenceError:
            continue
        if frame is None:
            continue
        mid, v, across, up, front = frame
        base = mid + Vector((0.0, 0.0, 0.05))
        _arrow(pos, col, base, v, 2.5, _PATCH_COLOR_RUNG)
        _arrow(pos, col, base, front, 3.5, _PATCH_COLOR_FRONT)
        _arrow(pos, col, base, up, 3.0, _PATCH_COLOR_UP if up.z >= 0.0 else _PATCH_COLOR_DOWN)
    _preview_patches.clear()
    _active_patches.clear()
    if not pos:
        return
    shader = gpu.shader.from_builtin('SMOOTH_COLOR')
    batch = batch_for_shader(shader, 'LINES', {"pos": pos, "color": col})
    gpu.state.line_width_set(2.0)
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('LESS_EQUAL')
    batch.draw(shader)
    gpu.state.depth_test_set('NONE')
    gpu.state.blend_set('NONE')
    gpu.state.line_width_set(1.0)
_AXIS_LEN = 0.75
_AXIS_COLORS = ((1.0, 0.25, 0.25, 1.0), (0.3, 1.0, 0.3, 1.0), (0.35, 0.55, 1.0, 1.0))


def _draw_curve_points():
    """small axes (X red / Y green / Z blue) at the points of curve / vertex group / generated sources: they have no object of their own"""
    pos, col = [], []
    for slot in _curve_slots:
        try:
            sources = [s for s in slot.sources if s.kind in (*LINE_SOURCES, SOURCE_GENERATED)]
        except ReferenceError:
            continue
        for source in sources:
            for m in get_source_matrices_cached(source):
                o = m.to_translation()
                for axis in range(3):
                    tip = o + m.col[axis].xyz.normalized() * _AXIS_LEN
                    pos += [o[:], tip[:]]
                    col += [_AXIS_COLORS[axis]] * 2
    _curve_slots.clear()
    if not pos:
        return
    shader = gpu.shader.from_builtin('SMOOTH_COLOR')
    batch = batch_for_shader(shader, 'LINES', {"pos": pos, "color": col})
    gpu.state.line_width_set(2.0)
    gpu.state.depth_test_set('LESS_EQUAL')
    batch.draw(shader)
    gpu.state.depth_test_set('NONE')
    gpu.state.line_width_set(1.0)


def _draw_attachment_placeholders():
    """attachments of the selected item only"""
    item = selected_item()
    if item is None:
        return
    # placeholder kind -> world matrices of the points of all slots showing it
    by_kind: dict[str, list] = {}
    depsgraph = None
    for c in _slot_owner_collections(item):
        try:
            c.name
        except ReferenceError:          # removed since the list was made
            continue
        if c.hide_viewport or is_collection_ignored(c):
            continue
        patches = get_patches(c) or ()
        _preview_patches.extend(p for p in patches if p.show_preview)
        props = getattr(c, CollectionProp.ATTACHMENT_SLOTS, None)
        if props is not None and 0 <= props.patches_index < len(patches) and patches[props.patches_index].show_preview:
            _active_patches.append(patches[props.patches_index])
        for slot in get_slots(c) or ():
            if not slot.show_placeholder:
                continue
            if any(s.kind in (*LINE_SOURCES, SOURCE_GENERATED) for s in slot.sources):
                _curve_slots.append(slot)
            kind = get_attachment_placeholder_kind(slot)
            if kind and get_placeholder_object(kind) is not None:   # placeholders exist after "Show Placeholders"
                depsgraph = depsgraph or bpy.context.evaluated_depsgraph_get()
                by_kind.setdefault(kind, []).extend(get_slot_matrices_cached(slot))
    _draw_curve_points()
    _draw_patches()
    if not by_kind:
        return

    shader = gpu.shader.from_builtin('SMOOTH_COLOR')
    gpu.state.depth_test_set('LESS_EQUAL')
    for kind, matrices in by_kind.items():
        obj = get_placeholder_object(kind)
        if obj is None or obj.type != 'MESH' or not matrices:
            continue
        batch = _get_placeholder_batch(obj.data)
        for matrix in matrices:
            gpu.matrix.push()
            gpu.matrix.multiply_matrix(matrix)
            batch.draw(shader)
            gpu.matrix.pop()
    gpu.state.depth_test_set('NONE')


# draw methods
def draw_attachment_entry(layout, item, index):
    row = layout.row(align=True)
    key_row = row.row(align=True)
    key_row.ui_units_x = 6
    key_row.prop(item, "key", text="")
    if item.key in ATTACHMENT_INT_KEYS:
        row.prop(item, "intValue", text="")
    else:
        row.prop(item, "value", text="")

def draw_attachment_option(layout, item, index):
    box = layout.box()
    box.label(text=f"Option {index + 1}")
    item_list(box,
              item,
              "entries",
              draw_item=draw_attachment_entry,
              add=WIDGET_ADD_BUTTON_BOTTOM,
              add_text="Add Key/Value",
              show_move=True,
              inline_buttons=True)

def _draw_warnings(layout, warnings):
    if not warnings:
        return
    warn_box = layout.box()
    warn_box.alert = True   # red
    for warning in warnings:
        warn_box.label(text=warning, icon='ERROR')


def draw_attachments_collection(layout, collection):
    """settings of the _attachments_ storage collection (and of collections inside it)"""
    col = layout.column(align=True)
    col.label(text="Storage for attachment helpers (empties, emitters, curves).", icon='INFO')
    col.label(text="Nothing inside is exported, containers are allowed.")
    owner = get_slot_owner(collection)
    if owner is not None:
        col.label(text=f"Attachments are set up on '{owner.name}' (Attachments panel).")


def _create_button(layout, source, target="TARGET"):
    sub = layout.row(align=True)
    sub.context_pointer_set("tm_slot_source", source)
    sub.operator("view3d.tm_attachment_create_source", text="", icon='ADD').target = target


def _reference_row(layout, source):
    row = layout.row(align=True)
    obj = source.reference
    row.prop(source, "reference", text="Reference", icon=_line_icon(obj))
    if obj is None:
        _create_button(row, source, "REFERENCE")
    elif obj.type == 'MESH':
        row.prop_search(source, "reference_vertex_group", obj, "vertex_groups", text="")


def _draw_world_dir(layout, source):
    row = layout.row(align=True)
    row.label(text="Facing")
    row.prop(source, "world_dir", text="")


def draw_slot_source(layout, source, index):
    # one box per source (the only box level) with a gap below: where a source ends is visible at a glance
    col = layout.box().column()
    layout.separator(factor=1.5)
    row = col.row(align=True)
    kind = row.row(align=True)
    kind.ui_units_x = 6
    kind.prop(source, "kind", text="")
    target = {SOURCE_COLLECTION: "collection", SOURCE_EMPTY: "empty", SOURCE_PARTICLES: "object",
              SOURCE_CURVE: "curve", SOURCE_VERTEX_GROUP: "mesh", SOURCE_GENERATED: "generator"}[source.kind]
    row.prop(source, target, text="")
    if getattr(source, target) is None and source.kind != SOURCE_VERTEX_GROUP:
        _create_button(row, source)

    if source.kind == SOURCE_PARTICLES:
        sub = col.row(align=True)
        sub.prop(source, "particle_system", text="", icon='PARTICLES')
        sub.prop(source, "ignore_rotation", text="", icon='ORIENTATION_GLOBAL', toggle=True)
        obj = source.object
        if obj is not None and obj.type == 'MESH' and not any(is_inside_attachments_collection(c) or is_attachments_collection(c)
                                                             for c in obj.users_collection):
            col.label(text="Emitter outside the _attachments_ collection (not exported)", icon='INFO')

    if source.kind == SOURCE_VERTEX_GROUP and source.mesh is not None:
        sub = col.row(align=True)
        sub.prop_search(source, "vertex_group", source.mesh, "vertex_groups", text="")
        sub.prop(source, "reverse", text="", icon='ARROW_LEFTRIGHT', toggle=True)

    if source.kind in LINE_SOURCES:
        _reference_row(col, source)
        sub = col.row(align=True)
        sub.prop(source, "orientation", text="")
        if source.orientation == ORIENT_TOWARD_REFERENCE:
            sub.prop(source, "tilt_to_reference", text="", icon='ORIENTATION_GIMBAL', toggle=True)
        sub.prop(source, "yaw_offset", text="Yaw")
        if source.orientation == ORIENT_WORLD_DIR:
            _draw_world_dir(col, source)
        col.separator(type='LINE')
        col.label(text="Fill", icon='CURVE_PATH')
        draw_patch_fill(col, source.fill, used_spacings=source_used_spacings(source))
    else:
        sub = col.row(align=True)
        sub.prop(source, "point_orientation", text="")
        if source.point_orientation == ORIENT_TOWARD_REFERENCE:
            sub.prop(source, "tilt_to_reference", text="", icon='ORIENTATION_GIMBAL', toggle=True)
        # a single empty keeping its own rotation is rotated on the empty itself; yaw is for many points at once
        if not (source.kind == SOURCE_EMPTY and source.point_orientation == ORIENT_OWN) or source.yaw_offset:
            sub.prop(source, "yaw_offset", text="Yaw")
        if source.point_orientation == ORIENT_TOWARD_REFERENCE:
            _reference_row(col, source)
        elif source.point_orientation == ORIENT_WORLD_DIR:
            _draw_world_dir(col, source)


def _draw_hints(layout, hints):
    for hint in hints:
        layout.label(text=hint, icon='INFO')


def _draw_slot_detail(layout, slot, index):
    box = layout.column()     # no box: the sources / options inside have theirs
    row = box.row(align=True)
    row.prop(slot, "name", text="")
    row.prop(slot, "layout", text="Layout")
    row.prop(slot, "show_placeholder", text="", icon='HIDE_OFF' if slot.show_placeholder else 'HIDE_ON')
    row.context_pointer_set("tm_slot", slot)
    row.operator("view3d.tm_attachment_select_sources", text="", icon='RESTRICT_SELECT_OFF')

    points = len(get_slot_matrices_cached(slot))
    box.label(text=f"Points: {points}", icon='EMPTY_AXIS')
    _draw_warnings(box, get_slot_warnings(slot))
    _draw_hints(box, get_slot_hints(slot))

    header, body = box.panel("TM_PT_attachment_slot_sources", default_closed=False)
    header.label(text=f"Sources ({len(slot.sources)})", icon='OUTLINER_COLLECTION')
    if body is not None:
        item_list(body,
                  slot,
                  "sources",
                  draw_item=draw_slot_source,
                  add=WIDGET_ADD_BUTTON_BOTTOM,
                  add_text="Add Source",
                  show_move=True, show_clipboard=True,inline_buttons=False)

    box.separator(type='LINE')

    header, body = box.panel("TM_PT_attachment_slot_options", default_closed=False)
    header.label(text=f"Options ({len(slot.options)})", icon='PRESET')
    head = header.row(align=True)
    head.context_pointer_set("tm_attachment", slot)
    from ..widgets.template_picker import draw_template_buttons
    from ...utils import TemplateLibrary as TL
    draw_template_buttons(head, TL.KIND_ATTACHMENT_OPTIONS, text="Template")
    if body is not None:
        item_list(body,
                  slot,
                  "options",
                  draw_item=draw_attachment_option,
                  add=WIDGET_ADD_BUTTON_BOTTOM,
                  add_text="Add Option",
                  show_move=True, show_clipboard=True,
                  copy_on_add=WIDGET_NEW_ENTRY_MODE_LAST)


def draw_attachment_slots(layout, owner):
    """variant and patch attachments of an item / variant collection: two sections on the same level"""
    props = getattr(owner, CollectionProp.ATTACHMENT_SLOTS)
    item = get_item_root(owner, bpy.context.scene)
    if item is not None:
        _draw_warnings(layout, get_item_attachment_warnings(item))

    header, body = layout.panel("TM_PT_attachments_variant", default_closed=False)
    header.label(text=f"Variant Attachments ({len(props.slots)})", icon='EMPTY_AXIS')
    if body is not None:
        row = body.row(align=True)
        row.context_pointer_set("tm_slot_owner", owner)
        row.operator("view3d.tm_load_attachments_preset", text="Insert from Preset...", icon=ICON_IMPORT)
        row.operator("view3d.tm_attachment_particle_placeholder", text="", icon='HIDE_OFF')
        row.operator("view3d.tm_attachment_hide_placeholder", text="", icon='HIDE_ON')
        list_inspector(body, props, "slots", "slots_index",
                       draw_detail=_draw_slot_detail, rows=3,
                       show_move=True, show_clipboard=True,
                       copy_on_add=WIDGET_NEW_ENTRY_MODE_SELECTED)   # + duplicates the selected slot
        if not props.slots:
            body.label(text="Points + options a variant must fit", icon='INFO')

    header, body = layout.panel("TM_PT_attachments_patch", default_closed=not props.patches)
    header.label(text=f"Patch Attachments ({len(props.patches)})", icon='MOD_CURVE')
    if body is not None:
        row = body.row(align=True)
        row.context_pointer_set("tm_slot_owner", owner)
        row.label(text="Outlines")
        row.operator("view3d.tm_patch_show_all", text="", icon='HIDE_OFF').show = True
        row.operator("view3d.tm_patch_show_all", text="", icon='HIDE_ON').show = False
        list_inspector(body, props, "patches", "patches_index",
                       draw_detail=_draw_patch_detail, rows=2,
                       show_move=True, show_clipboard=True,
                       copy_on_add=WIDGET_NEW_ENTRY_MODE_SELECTED)
        if not props.patches:
            body.label(text="Strips between 2 curves or vertex groups, PlacementClass items snap onto them", icon='INFO')


def _line_icon(obj):
    return 'MESH_DATA' if obj is not None and obj.type == 'MESH' else 'MOD_CURVE'


def _draw_profile_curve(layout, entry, index):
    row = layout.row(align=True)
    row.prop(entry, "curve", text="", icon=_line_icon(entry.curve))
    if entry.curve is not None and entry.curve.type == 'MESH':
        row.prop_search(entry, "vertex_group", entry.curve, "vertex_groups", text="")
    if entry.curve is None:
        row.context_pointer_set("tm_patch_profile", entry)
        row.operator("view3d.tm_attachment_create_source", text="", icon='ADD').target = "PROFILE"


def _draw_profile_curves(layout, patch):
    header, body = layout.panel("TM_PT_attachment_patch_profiles", default_closed=not patch.profile_curves)
    header.label(text=f"Profile Curves ({len(patch.profile_curves)})", icon='IPO_ELASTIC')
    if body is not None:
        if not patch.profile_curves:
            body.label(text="None: straight from the inner to the outer edge", icon='INFO')
        item_list(body,
                  patch,
                  "profile_curves",
                  draw_item=_draw_profile_curve,
                  add=WIDGET_ADD_BUTTON_BOTTOM,
                  add_text="Add Profile Curve",
                  inline_buttons=True)      # no move buttons: the export sorts them


def _draw_patch_detail(layout, patch, index):
    box = layout.column()
    row = box.row(align=True)
    row.prop(patch, "name", text="")
    row.prop(patch, "show_preview", text="", icon='HIDE_OFF' if patch.show_preview else 'HIDE_ON')
    row.context_pointer_set("tm_patch", patch)
    row.operator("view3d.tm_attachment_select_sources", text="", icon='RESTRICT_SELECT_OFF')
    box.prop(patch, "group")
    col = box.column(align=True)
    for prop, target, label in (("edge_a", "EDGE_A", "Edge Inner"), ("edge_b", "EDGE_B", "Edge Outer")):
        split = col.split(factor=0.25, align=True)
        split.label(text=label)
        r = split.row(align=True)
        obj = getattr(patch, prop)
        r.prop(patch, prop, text="", icon=_line_icon(obj))
        if obj is not None and obj.type == 'MESH':
            r.prop_search(patch, f"{prop}_vertex_group", obj, "vertex_groups", text="")
        if obj is None:
            sub = r.row(align=True)
            sub.context_pointer_set("tm_patch", patch)
            sub.operator("view3d.tm_attachment_create_source", text="", icon='ADD').target = target
    _draw_profile_curves(box, patch)
    row = box.row(align=True)
    row.context_pointer_set("tm_patch", patch)
    row.prop(patch, "turn_around", toggle=True, icon='ARROW_LEFTRIGHT')
    row.operator("view3d.tm_patch_swap_edges", icon='UV_SYNC_SELECT')
    row.prop(patch, "flip_up", toggle=True, icon='MOD_MIRROR')
    edges = get_patch_edges(patch)
    if edges is not None:
        inner = edges[1 if is_outer_first(patch) else 0]
        length = sum((q - p).length for p, q in zip(inner, inner[1:]))
        box.label(text=f"{len(edges[0])} points per edge, inner edge {length:.2f} m", icon='INFO')
        frame = patch_frame(patch, edges)
        if frame is not None and frame[3].z < 0.0:
            box.label(text="Items are placed upside down (item up points down)", icon='ERROR')
        if patch.show_preview:
            box.label(text="Arrows: white run, blue item up (red: down), yellow front", icon='ORIENTATION_GIMBAL')
    _draw_warnings(box, get_patch_warnings(patch))
    _draw_hints(box, get_patch_hints(patch))
    adv = box.column(align=True)
    adv.prop(patch, "point_spacing")
    adv.prop(patch, "frame_yaw")
