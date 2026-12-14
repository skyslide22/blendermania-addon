"""
UV Editor overlay of texture atlases: the cell grid of the active object's atlas, with the texture / frame number in
each cell and the cell the preview shows right now filled in.

Sources (active object, its active material first):
  Custom material flip-book  TIAdd TransSubTexture animation (UvAnimPreview): Frames X x Frames Y, frames counted row
                             by row from the bottom left cell; current frame while the Preview panel's UV Anims is on.
  Moving texture             the moving group (with a moving texture) the object belongs to (MovingTexturePreview):
                             SubTexturesPerLine x SubTexturesPerColumn, TopToBottom; current TextureID while the Moving
                             Parts preview is on.
The mesh UVs cover the whole atlas in both cases (the shader shrinks them to one cell), so the grid is drawn over UV
0..1. "Show Atlas Image" puts the atlas texture into the editor.

Cell view (Atlas panel / header toggle): what the game shows. The UV editor can't stretch part of an image over 0..1
and add-on drawing comes after the UVs (it would hide them), so the cell is copied into its own image (CELL_TAG, one
per atlas, its pixels rewritten when the cell changes) and a timer puts the cell the preview shows (or the picked one) into the UV
editors that show the atlas. Blender keeps a zoom / pan per image: the swap carries the editor's view over (same UV
point in the middle, same size of the UV square). Leaving the view (or loading a file) puts the atlas back and removes
the cell images.
"""
import math

import blf
import bpy
import gpu
import numpy as np
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, IntProperty
from bpy.types import Operator, Panel
from gpu_extras.batch import batch_for_shader

from ..properties.PropertyIdentifiers import CollectionProp
from ..ui import Colors
from ..ui.Colors import rgba
from . import MovingTexturePreview as MT

OVERLAY_PROP = "tm_uv_atlas_overlay"       # WindowManager props
VIEW_PROP = "tm_uv_atlas_view"             # 'ATLAS' | 'CELL'
CELL_PROP = "tm_uv_atlas_pick_cell"             # cell shown in cell view while FIXED_PROP is on
FIXED_PROP = "tm_uv_atlas_cell_fixed"      # off: cell view follows the preview
CELL_TAG = "tm_atlas_cell"                 # image prop of generated cell images: "<atlas>|<grid>"
SOURCE_TAG = "tm_atlas_source"             # image prop of generated cell images: name of the atlas image
INDEX_TAG = "tm_atlas_cell_index"          # image prop of generated cell images: the cell its pixels show

_handle = [None]


# ---------- source ----------
class AtlasInfo:
    """grid, cell numbering and current cell of one atlas"""

    def __init__(self, label, per_line, per_column, count, cell_of, current, used, image, note="", rest=0):
        self.label = label
        self.per_line, self.per_column, self.count = per_line, per_column, count
        self.cell_of = cell_of          # index -> (column, row), row 0 = bottom
        self.current = current          # index shown right now, None if no preview runs
        self.used = used                # indices the animation plays (None = all)
        self.image = image
        self.note = note
        self.rest = rest                # index shown at time 0 (cell view without a running preview)


def _moving_group_of(ob):
    """nearest moving group with a moving texture whose own objects contain ob"""
    best = None
    for col in bpy.data.collections:
        if MT.has_moving_texture(col) and ob in MT._own_objects(col):
            if best is None or col in best.children_recursive:
                best = col
    return best


def _flipbook_anim(mat):
    props = getattr(mat, "tm_asset_properties", None) if mat is not None else None
    if props is None or getattr(props, "asset_type", "") != "CUSTOMMATERIAL":
        return None, None
    from ..properties.AssetProperties import UV_ANIM_MODELS
    from .UvAnimPreview import active_anims
    cm = props.custom_material
    if cm.model not in UV_ANIM_MODELS:
        return cm, None
    return cm, next((a for a in active_anims(cm.uv_anims) if a.anim_type == "TransSubTexture"), None)


def _flipbook_info(mat, cm, anim):
    from .UvAnimPreview import _frames, preview_time_s
    fx, fy, count = _frames(anim)
    scene = bpy.context.scene
    current = None
    if getattr(scene, "tm_preview_uv_anims", False):
        phase = (preview_time_s(scene) / max(anim.period, 1e-6)) % 1.0
        current = min(int(math.floor(phase * count)), count - 1)
    nt = mat.node_tree
    tex = nt.nodes.get("GBX_CM_Glow") if nt is not None else None
    image = tex.image if tex is not None and tex.type == "TEX_IMAGE" else None
    note = "" if current is not None else "Turn on UV Anims in the Preview panel to see the current frame"
    return AtlasInfo(f"Flip-book of {mat.name}", fx, fy, count, lambda i: (i % fx, (i // fx) % fy),
                     current, None, image, note)


def _moving_texture_info(ob, col, mat):
    per_line, per_column, count = MT.grid(col)
    top = getattr(col, CollectionProp.KINEMATIC_MOVING_TEXTURE_TOP_TO_BOTTOM)

    def cell_of(i):
        row = (i // per_line) % per_column
        return i % per_line, (per_column - 1 - row if top else row)

    anims = MT._anims(col)
    active = MT.active_anim(col)
    current_id = max(anims[active[0]][1], 0) if active is not None else None
    current = current_id if current_id is not None and current_id < count else None
    used = {max(tex, 0) for _d, tex in anims if max(tex, 0) < count}     # ids past the grid: blank in game
    image, note = None, ""
    target = mat if mat is not None and MT.takes_moving_texture(mat) else None
    if target is None:
        target = next((s.material for s in ob.material_slots if s.material is not None and MT.takes_moving_texture(s.material)), None)
        if target is None:
            note = "No material of this object takes the flipbook animation (only DispIn shaders)"
    if target is not None:
        tex = MT.slot4_texture(target.node_tree)
        image = tex.image if tex is not None else None
    if not note and current_id is not None and current is None:
        note = f"Texture Id {current_id} is outside the atlas: blank in game"
    if not note and current is None:
        note = "Turn on the Moving Parts preview to see the current texture"
    rest = min(max(MT.texture_id_at(anims, 0.0), 0), count - 1)     # cell view only (past the grid = blank in game)
    return AtlasInfo(f"Flipbook texture of {col.name}", per_line, per_column, count, cell_of, current, used, image, note,
                     rest)


def _active_mesh(context):
    ob = getattr(context, "active_object", None) or getattr(context, "object", None)
    if ob is None and getattr(context, "view_layer", None) is not None:     # timers have no active_object
        ob = context.view_layer.objects.active
    return ob if ob is not None and ob.type == "MESH" else None


def current_material(ob):
    """material of the active face in edit mode, else the active material slot's"""
    if ob.mode == "EDIT":
        import bmesh
        try:
            face = bmesh.from_edit_mesh(ob.data).faces.active
        except Exception:
            face = None
        if face is not None and face.material_index < len(ob.material_slots):
            mat = ob.material_slots[face.material_index].material
            if mat is not None:
                return mat
    return ob.active_material


def atlas_info(context=None):
    """AtlasInfo of the active object, None if it has no atlas animation"""
    context = context or bpy.context
    ob = _active_mesh(context)
    if ob is None:
        return None
    mat = current_material(ob)
    cm, anim = _flipbook_anim(mat)
    if anim is not None:
        return _flipbook_info(mat, cm, anim)
    col = _moving_group_of(ob)
    if col is not None:
        return _moving_texture_info(ob, col, mat)
    return None


# ---------- drawing ----------
def _draw():
    context = bpy.context
    wm = context.window_manager
    if not getattr(wm, OVERLAY_PROP, False):
        return
    space, region = context.space_data, context.region
    if space is None or space.type != "IMAGE_EDITOR" or region is None:
        return
    try:
        info = atlas_info(context)
    except Exception as err:          # never break the editor's drawing
        print("Blendermania atlas overlay:", err)
        return
    if info is None:
        return
    if space.image is not None and space.image.get(CELL_TAG):
        _draw_cell_frame(context, region, space.image)
        return
    v2r = region.view2d.view_to_region
    fx, fy = info.per_line, info.per_column

    def px(u, v):
        return v2r(u, v, clip=False)

    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    gpu.state.blend_set("ALPHA")

    def rect(i):
        c, r = info.cell_of(i)
        (x0, y0), (x1, y1) = px(c / fx, r / fy), px((c + 1) / fx, (r + 1) / fy)
        return x0, y0, x1, y1

    def fill(x0, y0, x1, y1, color):
        batch = batch_for_shader(shader, "TRIS", {"pos": [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]},
                                 indices=[(0, 1, 2), (0, 2, 3)])
        shader.uniform_float("color", color)
        batch.draw(shader)

    def lines(coords, color, width):
        gpu.state.line_width_set(width)
        shader.uniform_float("color", color)
        batch_for_shader(shader, "LINES", {"pos": coords}).draw(shader)

    # cells the atlas has but the animation can't reach (beyond the texture / frame count)
    for i in range(info.count, fx * fy):
        fill(*rect(i), rgba(Colors.ATLAS_UNREACHABLE))
    grid = []
    for c in range(fx + 1):
        grid += [px(c / fx, 0.0), px(c / fx, 1.0)]
    for r in range(fy + 1):
        grid += [px(0.0, r / fy), px(1.0, r / fy)]
    lines(grid, rgba(Colors.ATLAS_GRID), 1.0)
    if info.current is not None:
        x0, y0, x1, y1 = rect(info.current)
        fill(x0, y0, x1, y1, rgba(Colors.ATLAS_CURRENT_FILL))
        lines([(x0, y0), (x1, y0), (x1, y0), (x1, y1), (x1, y1), (x0, y1), (x0, y1), (x0, y0)],
              rgba(Colors.ATLAS_CURRENT_OUTLINE), 2.5)
    gpu.state.line_width_set(1.0)
    gpu.state.blend_set("NONE")

    # numbers (skipped when the cells are too small to read them)
    x0, y0, x1, y1 = rect(0)
    if min(abs(x1 - x0), abs(y1 - y0)) < 18:
        return
    font = 0
    blf.size(font, 11 * context.preferences.system.ui_scale)
    for i in range(min(info.count, fx * fy)):
        x0, y0, _x1, _y1 = rect(i)
        if i == info.current:
            blf.color(font, *rgba(Colors.ATLAS_LABEL_CURRENT))
        elif info.used is None or i in info.used:
            blf.color(font, *rgba(Colors.ATLAS_LABEL))
        else:
            blf.color(font, *rgba(Colors.ATLAS_LABEL_UNUSED))
        blf.position(font, x0 + 4, y0 + 4, 0)
        blf.draw(font, str(i))


def _draw_cell_frame(context, region, img):
    """cell view: frame around UV 0..1 and which cell it is"""
    v2r = region.view2d.view_to_region
    (x0, y0), (x1, y1) = v2r(0.0, 0.0, clip=False), v2r(1.0, 1.0, clip=False)
    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    gpu.state.blend_set("ALPHA")
    gpu.state.line_width_set(2.0)
    shader.uniform_float("color", rgba(Colors.CELL_VIEW_FRAME))
    batch_for_shader(shader, "LINES", {"pos": [(x0, y0), (x1, y0), (x1, y0), (x1, y1), (x1, y1), (x0, y1),
                                               (x0, y1), (x0, y0)]}).draw(shader)
    gpu.state.line_width_set(1.0)
    gpu.state.blend_set("NONE")
    font = 0
    blf.size(font, 12 * context.preferences.system.ui_scale)
    blf.color(font, *rgba(Colors.CELL_VIEW_LABEL))
    blf.position(font, x0 + 4, y1 + 6, 0)
    blf.draw(font, f"Cell {img.get(INDEX_TAG, '?')} (game view)")


# ---------- cell view ----------
_pixels: dict[int, tuple] = {}      # atlas image pointer -> (width, height, pixels H x W x 4)


def shown_cell(info) -> int:
    """cell the cell view shows: the fixed one of the panel, else the preview's current one, else the one at time 0"""
    wm = bpy.context.window_manager
    if getattr(wm, FIXED_PROP, False):
        return min(max(getattr(wm, CELL_PROP, 0), 0), info.count - 1)
    return info.current if info.current is not None else info.rest


def _atlas_pixels(img):
    w, h = img.size
    if w == 0 or h == 0:
        return None
    cached = _pixels.get(img.as_pointer())
    if cached is not None and cached[:2] == (w, h):
        return cached[2]
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    arr = buf.reshape(h, w, 4)
    _pixels[img.as_pointer()] = (w, h, arr)
    return arr


_cells: dict[tuple, np.ndarray] = {}   # (atlas pointer, grid, index) -> pixels of the cell


def _cell_pixels(info, idx: int, cw: int, ch: int):
    key = (info.image.as_pointer(), info.per_line, info.per_column, idx)
    cell = _cells.get(key)
    if cell is None:
        arr = _atlas_pixels(info.image)
        if arr is None:
            return None
        c, r = info.cell_of(idx)
        cell = np.ascontiguousarray(arr[r * ch:(r + 1) * ch, c * cw:(c + 1) * cw]).ravel()  # rows bottom up, like V
        _cells[key] = cell
    return cell


def cell_image(info, idx: int):
    """the cell view image of info's atlas showing cell idx; None if the atlas pixels can't be read.
    One image per atlas whose pixels are rewritten when the cell changes: swapping images would bring back each
    image's own zoom / pan for a moment (Blender keeps one per image), a visible jump on every cell change."""
    atlas = info.image
    w, h = atlas.size
    cw, ch = w // max(info.per_line, 1), h // max(info.per_column, 1)
    if cw <= 0 or ch <= 0:
        return None
    key = f"{atlas.name}|{info.per_line}x{info.per_column}"
    img = next((i for i in bpy.data.images if i.get(CELL_TAG) == key), None)
    if img is not None and (not img.has_data or tuple(img.size) != (cw, ch) or img.is_float != atlas.is_float):
        bpy.data.images.remove(img)
        img = None
    if img is None:
        img = bpy.data.images.new(f"{atlas.name} [cell view]", cw, ch, alpha=True, float_buffer=atlas.is_float)
        try:
            img.colorspace_settings.name = atlas.colorspace_settings.name
        except TypeError:
            pass
        img.alpha_mode = atlas.alpha_mode
        img[CELL_TAG] = key
        img[SOURCE_TAG] = atlas.name
        img[INDEX_TAG] = -1
    if img.get(INDEX_TAG) != idx:
        cell = _cell_pixels(info, idx, cw, ch)
        if cell is None:
            return None
        img.pixels.foreach_set(cell)
        img.update()
        img[INDEX_TAG] = idx
        _redraw_uv_editors()
    return img


def _redraw_uv_editors():
    for _win, area in _uv_editors():
        area.tag_redraw()


def _uv_editors():
    """(window, area) of the UV editors"""
    wm = bpy.context.window_manager
    for win in wm.windows if wm else ():
        for area in win.screen.areas:
            if area.type == "IMAGE_EDITOR" and area.spaces[0].mode == "UV":
                yield win, area


_pending_view: dict[int, tuple] = {}     # area pointer -> (image, zoom, view center) to apply after the swap


def _set_image_keep_view(win, area, img) -> None:
    """put img into the editor keeping the view it had: Blender remembers a zoom / pan per image and brings it back
    when the editor redraws with the new image, so every cell (and the atlas) would come back with its own. The view
    is put back on the next tick (_apply_pending_views): same UV point in the middle, same on-screen size of the
    UV square."""
    space = area.spaces[0]
    region = next((r for r in area.regions if r.type == "WINDOW"), None)
    old = space.image
    if region is not None and old is not None and img is not None and old.size[0] > 0 and img.size[0] > 0:
        key = area.as_pointer()
        pending = _pending_view.get(key)
        if pending is not None and pending[0] == old:      # still waiting for the last swap: keep its view
            zoom, center = pending[1] * old.size[0] / img.size[0], pending[2]
        else:
            zoom = space.zoom[0] * old.size[0] / img.size[0]
            center = _region_center(region)
        _pending_view[key] = (img, zoom, center)
    space.image = img


def _region_center(region):
    return tuple(region.view2d.region_to_view(region.width / 2, region.height / 2))


def _apply_pending_views() -> None:
    """tick after a swap: zoom and pan from the centered image; the tick after that (redrawn) pans by what is still
    off, so nothing drifts over many swaps (centering / pan rounding is half a pixel off)"""
    done = []
    for win, area in _uv_editors():
        key = area.as_pointer()
        pending = _pending_view.get(key)
        space = area.spaces[0]
        if pending is None or space.image != pending[0]:
            continue
        region = next((r for r in area.regions if r.type == "WINDOW"), None)
        img, zoom, center = pending[:3]
        corrected = len(pending) > 3
        w, h = img.size
        try:
            with bpy.context.temp_override(window=win, area=area, region=region):
                if not corrected:
                    bpy.ops.image.view_all(fit_view=False)            # pan 0: image centered
                    bpy.ops.image.view_zoom_ratio(ratio=zoom)
                    # offset in image pixels (the operator's description says image units, it isn't)
                    bpy.ops.image.view_pan(offset=((center[0] - 0.5) * w, (center[1] - 0.5) * h))
                    _pending_view[key] = (img, zoom, center, "correct")
                    continue
                now = _region_center(region)
                dx, dy = (center[0] - now[0]) * w, (center[1] - now[1]) * h
                if abs(dx) > 0.01 or abs(dy) > 0.01:
                    bpy.ops.image.view_pan(offset=(dx, dy))
        except Exception as err:
            print("Blendermania atlas cell view (view):", err)
        done.append(key)
    for key in list(_pending_view):
        if key in done or _pending_view[key][0] != _space_image_of(key):
            _pending_view.pop(key, None)


def _space_image_of(area_key):
    for _win, area in _uv_editors():
        if area.as_pointer() == area_key:
            return area.spaces[0].image
    return None


def _is_cell(img) -> bool:
    return img is not None and bool(img.get(CELL_TAG))


def _cell_tick():
    """cell view: the UV editors showing the atlas (or one of its cells) show the cell the game shows right now"""
    wm = bpy.context.window_manager
    if _pending_view:
        _apply_pending_views()          # views of the editors swapped on the last tick (Blender restored theirs)
    if wm is None or getattr(wm, VIEW_PROP, "ATLAS") != "CELL":
        return None
    try:
        info = atlas_info(bpy.context)
        target = cell_image(info, shown_cell(info)) if info is not None and info.image is not None else None
    except Exception as err:
        print("Blendermania atlas cell view:", err)
        info = target = None
    for win, area in _uv_editors():
        space = area.spaces[0]
        if target is not None:
            if space.image != target and (space.image is None or space.image == info.image or _is_cell(space.image)):
                _set_image_keep_view(win, area, target)
        elif _is_cell(space.image):          # no atlas any more (other object selected): back to the atlas
            _set_image_keep_view(win, area, bpy.data.images.get(space.image.get(SOURCE_TAG, "")))
    return 1 / 30


def _start_cell_view():
    if not bpy.app.timers.is_registered(_cell_tick):
        bpy.app.timers.register(_cell_tick, first_interval=0.0)


def _end_cell_view():
    """editors showing a cell get its atlas back (view applied by one last tick); the cell images go"""
    if bpy.app.timers.is_registered(_cell_tick):
        bpy.app.timers.unregister(_cell_tick)
    for win, area in _uv_editors():
        space = area.spaces[0]
        if _is_cell(space.image):
            _set_image_keep_view(win, area, bpy.data.images.get(space.image.get(SOURCE_TAG, "")))
    remove_cell_images()
    if _pending_view:
        bpy.app.timers.register(_finish_views, first_interval=1 / 30)


def _finish_views():
    """after leaving cell view: the atlas gets the view back (two ticks, see _apply_pending_views)"""
    _apply_pending_views()
    return 1 / 30 if _pending_view else None


def remove_cell_images():
    for img in [i for i in bpy.data.images if _is_cell(i)]:
        bpy.data.images.remove(img)
    _pixels.clear()
    _cells.clear()


def _u_view(self, context):
    if getattr(self, VIEW_PROP) == "CELL":
        _start_cell_view()
    else:
        _end_cell_view()


def _u_cell(self, context):
    if getattr(self, VIEW_PROP) == "CELL":
        _start_cell_view()


@persistent
def _on_load_post(_dummy=None):
    """generated cell images lose their pixels in the file: made again from the atlas when needed"""
    remove_cell_images()
    wm = bpy.context.window_manager
    if wm is not None and getattr(wm, VIEW_PROP, "ATLAS") == "CELL":
        _start_cell_view()


# ---------- material image ----------
def _image_of(node):
    return node.image if node is not None and node.type == "TEX_IMAGE" and node.image is not None else None


def _upstream_image(socket, depth=0):
    """first image texture feeding socket (through any nodes in between)"""
    if socket is None or not socket.is_linked or depth > 8:
        return None
    node = socket.links[0].from_node
    if _image_of(node):
        return node.image
    for inp in node.inputs:
        img = _upstream_image(inp, depth + 1)
        if img is not None:
            return img
    return None


def color_image(mat):
    """the material's color texture: _D of library / addon materials, Color of custom materials, else what feeds the
    shader's Base Color, else the first image"""
    nt = mat.node_tree if mat is not None else None
    if nt is None:
        return None
    for name in ("tex_D", "GBX_CM_Color"):
        img = _image_of(nt.nodes.get(name))
        if img is not None:
            return img
    for node in nt.nodes:
        if node.type == "BSDF_PRINCIPLED":
            img = _upstream_image(node.inputs.get("Base Color"))
            if img is not None:
                return img
    return next((n.image for n in nt.nodes if _image_of(n)), None)


def material_image(context):
    """(image, what) to show in the UV Editor for the selected mesh's current material: the animated atlas (moving
    texture: _I, flip-book: glow texture) if it has one, else its color texture"""
    ob = _active_mesh(context)
    if ob is None:
        return None, ""
    mat = current_material(ob)
    info = atlas_info(context)
    nt = mat.node_tree if mat is not None else None
    if info is not None and info.image is not None and nt is not None \
            and any(n.type == "TEX_IMAGE" and n.image == info.image for n in nt.nodes):   # this material's atlas
        return info.image, "animated atlas"
    img = color_image(mat)
    return (img, "color") if img is not None else (None, "")


# ---------- UI ----------
class TM_OT_ShowMaterialImage(Operator):
    bl_idname = "tm.show_material_image"
    bl_label = "Material Image"
    bl_description = ("Show the texture of the selected mesh's material in this editor (active face's material in "
                      "Edit Mode): the animated atlas (_I of a moving group flipbook, TIAdd flip-book texture) if it has one, "
                      "else the color texture")
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return getattr(context.space_data, "type", "") == "IMAGE_EDITOR" and _active_mesh(context) is not None

    def execute(self, context):
        img, what = material_image(context)
        if img is None:
            self.report({"WARNING"}, "No texture found on the selected mesh's material")
            return {"CANCELLED"}
        context.space_data.image = img
        self.report({"INFO"}, f"{img.name} ({what})")
        return {"FINISHED"}


def draw_header_button(layout, context):
    if getattr(context.space_data, "mode", "") == "UV":     # UV Editor (ui_type is on the area, not the space)
        row = layout.row(align=True)
        row.operator(TM_OT_ShowMaterialImage.bl_idname, text="", icon="MATERIAL")
        if atlas_info(context) is not None:
            row.prop(context.window_manager, VIEW_PROP, text="", expand=True, icon_only=True)


# The header draws its image browser (template_ID) right after the static draw_xform_template: wrapping that puts the
# button directly left of the image browser (append/prepend can only reach the ends of the header).
_orig_xform_template = [None]


def _xform_template_with_button(layout, context):
    _orig_xform_template[0](layout, context)
    try:
        draw_header_button(layout, context)
        from .UvLayerTools import draw_header_warning      # meshes in Edit Mode on different uv layers
        draw_header_warning(layout, context)
    except Exception as err:          # never break the editor header
        print("Blendermania UV header button:", err)


def _hook_header():
    header = bpy.types.IMAGE_HT_header
    orig = getattr(header, "draw_xform_template", None)
    if orig is None or _orig_xform_template[0] is not None:
        return
    _orig_xform_template[0] = orig
    header.draw_xform_template = staticmethod(_xform_template_with_button)


def _unhook_header():
    if _orig_xform_template[0] is not None:
        bpy.types.IMAGE_HT_header.draw_xform_template = staticmethod(_orig_xform_template[0])
        _orig_xform_template[0] = None


class TM_OT_ShowAtlasImage(Operator):
    bl_idname = "tm.show_atlas_image"
    bl_label = "Show Atlas Image"
    bl_description = "Show the atlas texture of the active object (moving group flipbook or TIAdd flip-book) in this editor"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return getattr(context.space_data, "type", "") == "IMAGE_EDITOR"

    def execute(self, context):
        info = atlas_info(context)
        if info is None or info.image is None:
            self.report({"WARNING"}, "No atlas image found for the active object")
            return {"CANCELLED"}
        context.space_data.image = info.image
        return {"FINISHED"}


class TM_PT_UvAtlas(Panel):
    bl_label = "Atlas"
    bl_idname = "TM_PT_UvAtlas"
    bl_space_type = "IMAGE_EDITOR"
    bl_region_type = "UI"
    bl_category = "Blendermania"

    def draw_header(self, context):
        self.layout.prop(context.window_manager, OVERLAY_PROP, text="")

    def draw(self, context):
        layout = self.layout
        info = atlas_info(context)
        if info is None:
            layout.label(text="Active object has no atlas animation", icon="INFO")
            layout.label(text="(moving group flipbook or TIAdd flip-book)")
            return
        col = layout.column(align=True)
        col.label(text=info.label, icon="UV")
        col.label(text=f"{info.per_line} x {info.per_column} cells, {info.count} used")
        if info.current is not None:
            col.label(text=f"Current: {info.current}", icon="PLAY")
        if info.note:
            col.label(text=info.note, icon="INFO")
        wm = context.window_manager
        layout.row().prop(wm, VIEW_PROP, expand=True)
        if getattr(wm, VIEW_PROP) == "CELL":
            fixed = getattr(wm, FIXED_PROP)
            row = layout.row(align=True)
            row.prop(wm, FIXED_PROP, text="Pick Cell", toggle=True, icon="PINNED" if fixed else "UNPINNED")
            sub = row.row(align=True)
            sub.enabled = fixed
            sub.prop(wm, CELL_PROP, text="")
            if not fixed:
                layout.label(text=f"Following the preview: cell {shown_cell(info)}", icon="PLAY")
            if info.image is None:
                layout.label(text="No atlas image to cut the cell from", icon="ERROR")
        row = layout.row()
        row.enabled = info.image is not None
        row.operator(TM_OT_ShowAtlasImage.bl_idname, icon="IMAGE_DATA")


classes = (TM_OT_ShowAtlasImage, TM_OT_ShowMaterialImage, TM_PT_UvAtlas)


def register():
    bpy.types.WindowManager.tm_uv_atlas_overlay = BoolProperty(
        name="Atlas Overlay", default=True,
        description="Draw the atlas grid of the active object's flipbook texture animation (moving group or TIAdd) in the UV Editor")
    bpy.types.WindowManager.tm_uv_atlas_view = EnumProperty(
        name="Atlas View",
        items=(("ATLAS", "Atlas", "The whole atlas, with its cell grid", "MESH_GRID", 0),
               ("CELL", "Cell", "What the game shows: the current cell stretched over the UV space (the UVs cover "
                                "the whole atlas, the game shrinks them to one cell)", "IMAGE_PLANE", 1)),
        default="ATLAS", update=_u_view)
    bpy.types.WindowManager.tm_uv_atlas_pick_cell = IntProperty(
        name="Cell", default=0, min=0, update=_u_cell, description="Cell shown in cell view")
    bpy.types.WindowManager.tm_uv_atlas_cell_fixed = BoolProperty(
        name="Pick Cell", default=False, update=_u_cell,
        description="Show a cell of your choice. Off: the cell the preview shows right now (time 0 while it is off)")
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    for cls in classes:
        bpy.utils.register_class(cls)
    _hook_header()
    if _handle[0] is None:
        _handle[0] = bpy.types.SpaceImageEditor.draw_handler_add(_draw, (), "WINDOW", "POST_PIXEL")


def unregister():
    try:
        _end_cell_view()
    except Exception as err:
        print("Blendermania atlas cell view:", err)
    _pending_view.clear()               # no timers left behind
    if bpy.app.timers.is_registered(_finish_views):
        bpy.app.timers.unregister(_finish_views)
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    if _handle[0] is not None:
        bpy.types.SpaceImageEditor.draw_handler_remove(_handle[0], "WINDOW")
        _handle[0] = None
    _unhook_header()
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.WindowManager.tm_uv_atlas_overlay
    del bpy.types.WindowManager.tm_uv_atlas_view
    del bpy.types.WindowManager.tm_uv_atlas_pick_cell
    del bpy.types.WindowManager.tm_uv_atlas_cell_fixed
