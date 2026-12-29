import re
import os
import math
from contextlib import contextmanager, nullcontext
import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector
from ..properties.PropertyIdentifiers import ObjectProp

from .Functions import (
    debug,
    get_global_props,
    get_path_filename,
    is_file_existing,
    radians,
    radian_list,
    fix_slash,
    load_image_into_blender,
    get_addon_assets_path,
    show_report_popup,
)
from .FunctionsV2 import (
    is_obj_visible,
    get_item_collection_objects,
)

def _get_cam_position() -> list:
    """return roation_euler list for the icon_obj"""
    tm_props = get_global_props()
    style    = tm_props.LI_icon_perspective
    if style == "CLASSIC_SE":  return   radian_list(55,  0, 45)
    if style == "CLASSIC_SW":  return   radian_list(55,  0, 135)
    if style == "CLASSIC_NW":  return   radian_list(55,  0, 225)
    if style == "CLASSIC_NE":  return   radian_list(55,  0, 315)
    if style == "TOP":         return   radian_list(0,   0, 0)      
    if style == "LEFT":        return   radian_list(90,  0, -90)
    if style == "RIGHT":       return   radian_list(90,  0, 90)
    if style == "BACK":        return   radian_list(90,  0, 180)
    if style == "FRONT":       return   radian_list(90,  0, 0)
    if style == "BOTTOM":      return   radian_list(180, 0, 0)

def _expand_instances(objects, depth: int = 0):
    """yield (mesh object, world matrix), collection instances are resolved recursively"""
    for obj in objects:
        if obj.type == "EMPTY" and obj.instance_type == "COLLECTION" and obj.instance_collection and depth < 8:
            inst_col = obj.instance_collection
            base = obj.matrix_world @ Matrix.Translation(-inst_col.instance_offset)
            for sub, sub_matrix in _expand_instances(list(inst_col.all_objects), depth + 1):
                # sub_matrix is relative to the instanced collection's own space
                yield sub, base @ sub_matrix
        elif obj.type == "MESH":
            yield obj, obj.matrix_world.copy()

def _icon_copies(objects: list[bpy.types.Object]) -> list[bpy.types.Object]:
    """copies (sharing the mesh data) of everything the icon shows, at their world position"""
    is_single_object = len(objects) == 1 and objects[0].type == "MESH"   # shown even if it is hidden
    copies: list[bpy.types.Object] = []

    for obj, world_matrix in _expand_instances(objects):
        if not is_single_object:
            if not (is_obj_visible(obj) or getattr(obj, ObjectProp.ICON_ONLY, False)):
                continue
            if getattr(obj, ObjectProp.ENABLE_LODS, False):
                lod_indexes = getattr(obj, ObjectProp.LOD_INDEXES, [])
                if not any(item.value == 0 for item in lod_indexes):
                    continue

        dup = obj.copy()
        dup.name = "ICON_COPY"
        dup.animation_data_clear()  # moving group animation would override the transform
        dup.parent = None
        dup.constraints.clear()
        dup.matrix_world = world_matrix
        dup.hide_viewport = False
        dup.hide_render = False
        for mod in dup.modifiers:   # the icon shows what the viewport shows (and the fbx contains)
            mod.show_render = mod.show_viewport
            if hasattr(mod, "render_levels"):
                mod.render_levels = mod.levels
        copies.append(dup)

    return copies


def _world_vertices(scene: bpy.types.Scene) -> np.ndarray:
    """evaluated vertices of everything the scene renders in world space, n x 3 (instances made by geometry nodes too)"""
    chunks = []
    local: dict[int, np.ndarray] = {}    # many instances share one mesh
    for instance in scene.view_layers[0].depsgraph.object_instances:
        obj = instance.object
        if obj.type != "MESH":
            continue
        # to_mesh: with all modifiers (GPU subdivision), an instance's geometry is its object data
        mesh = obj.data if instance.is_instance else obj.to_mesh()
        if mesh is None:
            continue
        key  = mesh.as_pointer() if instance.is_instance else 0
        co   = local.get(key) if key else None
        if co is None:
            co = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
            mesh.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3)
            if key:
                local[key] = co
        if not instance.is_instance:
            obj.to_mesh_clear()
        if len(co):
            matrix = np.array(instance.matrix_world, dtype=np.float64)
            chunks.append(co @ matrix[:3, :3].T + matrix[:3, 3])
    return np.concatenate(chunks) if chunks else np.empty((0, 3))


def _aim_camera(camera: bpy.types.Object, points: np.ndarray) -> None:
    """orthographic camera looking at the center of the points in the chosen perspective, the points fill the padding"""
    rotation = Euler(_get_cam_position()).to_matrix()
    local = points @ np.array(rotation)           # = rotation^T * point: camera space, looking along -Z
    low, high = local.min(axis=0), local.max(axis=0)
    size = high - low
    center = (low + high) / 2
    distance = float(size[2]) / 2 + 1.0           # in front of everything
    location = rotation @ Vector((center[0], center[1], center[2] + distance))
    camera.matrix_world = Matrix.LocRotScale(location, rotation, None)
    padding = max(get_global_props().NU_icon_padding, 1) / 100
    camera.data.ortho_scale = max(float(size[0]), float(size[1]), 0.001) / padding   # square image


# background export workers render one after the other: at the same time each render takes 10x longer (tested)
RENDER_LOCK = nullcontext()

# brightness of the standard world by direction, 1 = straight behind the item (see _darken_behind_item)
BEHIND_ITEM_RAMP = {"From Min": 0.2, "From Max": 0.7, "To Min": 1.0, "To Max": 0.0}

# the icon scene of the running export (icon_batch), None = one scene per icon
_batch_scene: "_IconScene | None" = None


class _IconScene:
    """
    Temporary scene with nothing but the icon's objects, camera and world. A render in the user's scene evaluates that
    whole scene again (4x slower with a few hundred objects), and nothing in it has to be hidden or changed this way.
    """

    def __enter__(self):
        source = bpy.context.scene
        # a copy keeps all render settings (engine, EEVEE, color management); its content is only linked: unlink it
        self.scene = scene = source.copy()
        scene.name = "ICON_SCENE"
        for child in list(scene.collection.children):
            scene.collection.children.unlink(child)
        for obj in list(scene.collection.objects):
            scene.collection.objects.unlink(obj)
        layer = scene.view_layers.new("ICON")    # default settings (no material override, holdouts, ...)
        for other in list(scene.view_layers):
            if other != layer:
                scene.view_layers.remove(other)

        data = bpy.data.cameras.new("ICON_CAMERA")
        data.type = "ORTHO"
        data.show_limits = False
        data.clip_end = 10_000
        self.camera = bpy.data.objects.new("ICON_CAMERA", data)
        scene.collection.objects.link(self.camera)
        scene.camera = self.camera
        try:
            self._render_settings()
        except Exception:
            self.__exit__()
            raise
        return self

    def __exit__(self, *exc):
        data = self.camera.data
        bpy.data.objects.remove(self.camera, do_unlink=True)
        bpy.data.cameras.remove(data)
        bpy.data.scenes.remove(self.scene)
        return False

    def _render_settings(self) -> None:
        tm_props = get_global_props()
        scene, render = self.scene, self.scene.render
        render.image_settings.file_format = "TARGA"
        render.image_settings.color_mode  = "RGBA"
        render.use_single_layer  = False   # means the window's view layer, which is not in this scene
        render.use_sequencer     = False
        render.resolution_x      = 256   # MP & TM icons are always 64px, rendered larger
        render.resolution_y      = 256
        render.resolution_percentage = 100
        render.use_border        = False
        # copied from the user's scene, but would render something else than the camera was aimed at
        render.pixel_aspect_x    = render.pixel_aspect_y = 1
        render.use_simplify      = False   # different subdivision levels for viewport and render
        render.use_compositing   = False
        render.film_transparent  = tm_props.CB_icon_transparentBG
        scene.eevee.taa_render_samples = 16
        scene.eevee.shadow_pool_size = "64"   # allocated for every render, plenty for one item (default 512 MB)
        try:
            if tm_props.ST_icon_viewTransform:   # empty = the scene's color management (as before the icon Style option)
                scene.view_settings.view_transform = tm_props.ST_icon_viewTransform
                scene.view_settings.look = "None"   # looks belong to one transform (e.g. AgX - Punchy)
        except TypeError:
            debug(f"icon: unknown view transform <{tm_props.ST_icon_viewTransform}>, using the scene's")
        scene.world = generate_world_node()

    def render(self, objects: list[bpy.types.Object], filepath: str) -> bool:
        """False: nothing to render"""
        scene    = self.scene
        tm_props = get_global_props()
        copies   = _icon_copies(objects)
        backdrop = None
        try:
            for obj in copies:
                scene.collection.objects.link(obj)
            scene.view_layers[0].update()
            points = _world_vertices(scene)
            if not len(points):
                return False
            _aim_camera(self.camera, points)
            if tm_props.LI_icon_world == "HDRI" and tm_props.LI_icon_background == "WORLD":
                backdrop = _add_hdri_backdrop(self.camera, scene)
            transparent = scene.render.film_transparent
            scene.render.filepath = os.path.join(bpy.app.tempdir, "blendermania_icon.exr") if transparent else filepath
            scene.render.image_settings.file_format = "OPEN_EXR" if transparent else "TARGA"
            scene.render.image_settings.color_mode  = "RGBA"
            with RENDER_LOCK:
                bpy.ops.render.render(write_still=True, scene=scene.name)
            if transparent:
                _save_transparent_icon(scene, scene.render.filepath, filepath)
        finally:
            _remove_hdri_backdrop(backdrop)
            for obj in copies:
                bpy.data.objects.remove(obj, do_unlink=True)
        return True


def _save_transparent_icon(scene: bpy.types.Scene, render_path: str, filepath: str) -> None:
    """
    Materials that add light without covering anything (glowing triggers, special fx) have no alpha: they would be
    invisible in the icon, and white around everything they overlap. Their light gets an alpha that looks as bright over
    a dark background as the render.
    """
    image = bpy.data.images.load(render_path)
    try:
        pixels = np.empty(len(image.pixels), dtype=np.float32)
        image.pixels.foreach_get(pixels)      # linear, premultiplied
        rgba = pixels.reshape(-1, 4)
        alpha = np.clip(rgba[:, 3], 0, 1)
        light = np.clip(rgba[:, :3].max(axis=1), 0, 1)
        glows = light > alpha
        a, l  = alpha[glows], light[glows]
        new   = a + (1 - a) * ((l - a) / (1 - a)) ** (1 / 2.2)   # icons are blended in display space, not linear
        rgba[glows, :3] *= (new / l)[:, None]
        rgba[glows, 3]   = new
        image.pixels.foreach_set(pixels)
        scene.render.image_settings.file_format = "TARGA"
        scene.render.image_settings.color_mode  = "RGBA"
        image.save_render(filepath, scene=scene)      # with the scene's view transform
    finally:
        bpy.data.images.remove(image)
        os.remove(render_path)


@contextmanager
def icon_batch():
    """icons made inside share one icon scene (created with the first icon)"""
    global _batch_scene
    _batch_scene = _IconScene()
    _batch_scene.scene = None
    try:
        yield
    finally:
        batch, _batch_scene = _batch_scene, None
        if batch.scene is not None:
            batch.__exit__()


def generate_collection_icon(coll: bpy.types.Collection, export_path: str = None):
    generate_objects_icon(get_item_collection_objects(coll), coll.name, export_path)


def generate_objects_icon(objects: list[bpy.types.Object], name: str, export_path: str = None):
    """export_path None: test icon, shown in a window"""
    icon_name = get_path_filename(export_path) if export_path is not None else name

    if not get_global_props().CB_icon_overwriteIcons:
        debug(f"icon creation canceled, <{ icon_name }> already exists")
        return

    debug(f"creating icon <{icon_name}>")
    filepath = export_path or os.path.join(bpy.app.tempdir, "blendermania_test_icon.tga")

    if _batch_scene is not None:
        if _batch_scene.scene is None:
            _batch_scene.__enter__()
        rendered = _batch_scene.render(objects, filepath)
    else:
        with _IconScene() as icon_scene:
            rendered = icon_scene.render(objects, filepath)

    if not rendered:
        debug(f"icon creation skipped, nothing to render for <{icon_name}>")
        return
    debug(f"created icon <{icon_name}>")

    if export_path is None:
        _show_test_icon(filepath)


def _show_test_icon(filepath: str) -> None:
    """test icon in its own image editor window (the Render Result only shows renders of the window's scene)"""
    name  = "Blendermania Test Icon"
    image = bpy.data.images.get(name)
    if image is not None:
        bpy.data.images.remove(image)
    image = bpy.data.images.load(filepath)
    image.name = name
    image.pack()   # the file is temporary
    if bpy.app.background:
        return
    bpy.ops.wm.window_new()
    area = bpy.context.window_manager.windows[-1].screen.areas[0]
    area.type = "IMAGE_EDITOR"
    area.spaces.active.image = image


def _add_hdri_backdrop(camera: bpy.types.Object, scene: bpy.types.Scene) -> bpy.types.Object | None:
    """
    The icon camera is orthographic: all its rays have the same direction, so the world shows a single color of the
    HDRI (EEVEE also has no screen coordinates in world shaders). A camera-only plane behind the item shows the
    panorama instead: a 90 x 90 deg part of it in the camera's view direction, at the horizon.
    """
    tm_props = get_global_props()
    world    = bpy.data.worlds.get("tm_icon_world")
    env      = world.node_tree.nodes.get("TM_IMAGE") if world and world.node_tree else None
    if env is None or env.image is None:
        return None

    # sampled direction = view direction turned like the environment (Mapping node rotation)
    view_dir = camera.matrix_world.to_3x3() @ Vector((0, 0, -1))
    view_dir = Matrix.Rotation(tm_props.NU_icon_hdriRotation, 3, "Z") @ view_dir
    u_center = math.atan2(view_dir.y, -view_dir.x) / (2 * math.pi) + 0.5   # Blender's equirectangular mapping

    mesh = bpy.data.meshes.new("ICON_BACKDROP")
    mesh.from_pydata([(-0.5, -0.5, 0), (0.5, -0.5, 0), (0.5, 0.5, 0), (-0.5, 0.5, 0)], [], [(0, 1, 2, 3)])
    uv = mesh.uv_layers.new()
    for loop, co in zip(uv.data, ((0, 0), (1, 0), (1, 1), (0, 1))):
        loop.uv = co

    mat = bpy.data.materials.new("ICON_BACKDROP")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    uvn  = nodes.new("ShaderNodeTexCoord")
    mapn = nodes.new("ShaderNodeMapping")
    img  = nodes.new("ShaderNodeTexImage")
    emit = nodes.new("ShaderNodeEmission")
    out  = nodes.new("ShaderNodeOutputMaterial")
    links.new(uvn.outputs["UV"], mapn.inputs["Vector"])
    links.new(mapn.outputs[0], img.inputs[0])
    links.new(img.outputs[0], emit.inputs[0])
    links.new(emit.outputs[0], out.inputs[0])
    mapn.inputs["Scale"].default_value    = (0.25, 0.5, 1.0)           # 90 deg wide, 90 deg high
    mapn.inputs["Location"].default_value = (u_center - 0.125, 0.25, 0.0)
    img.image     = env.image
    img.extension = "REPEAT"
    emit.inputs["Strength"].default_value = tm_props.NU_icon_hdriStrength
    mesh.materials.append(mat)

    plane = bpy.data.objects.new("ICON_BACKDROP", mesh)
    scene.collection.objects.link(plane)
    plane.parent = camera
    distance = camera.data.clip_end * 0.95
    plane.location = (0, 0, -distance)
    plane.scale = (camera.data.ortho_scale, camera.data.ortho_scale, 1)
    # seen by the camera only: no shadows, reflections or light from it
    for attr in ("visible_shadow", "visible_diffuse", "visible_glossy", "visible_transmission", "visible_volume_scatter"):
        if hasattr(plane, attr):
            setattr(plane, attr, False)
    return plane


def _remove_hdri_backdrop(plane: bpy.types.Object | None) -> None:
    if plane is None:
        return
    mesh, mat = plane.data, plane.data.materials[0] if plane.data.materials else None
    bpy.data.objects.remove(plane, do_unlink=True)
    bpy.data.meshes.remove(mesh)
    if mat is not None:
        bpy.data.materials.remove(mat)


def generate_world_node() -> bpy.types.World:
    """build/update the icon world (assigned to the icon scene only)"""
    tm_props = get_global_props()
    worlds   = bpy.data.worlds
    tm_world = "tm_icon_world"

    if not tm_world in worlds:
        worlds.new( tm_world )
    
    tm_world = worlds[tm_world]
    tm_world.use_nodes = True

    if tm_props.LI_icon_world == "STANDARD":
        tm_world.node_tree.nodes.clear()
        _generate_standartd_world_node(tm_world)
        if tm_props.CB_icon_transparentBG:
            _darken_behind_item(tm_world)
        tm_world.node_tree.nodes["TM_BACKGROUND"].inputs[0].default_value = tm_props.NU_icon_bgColor
    elif tm_props.LI_icon_world == "HDRI":
        _generate_hdri_world_node(tm_world, tm_props.ST_icon_hdri, tm_props.NU_icon_hdriRotation, tm_props.NU_icon_hdriStrength)
    else:
        _generate_trackmania_world_nodes(tm_world, tm_props.LI_icon_world.split('-')[-1].lower())
    if tm_props.LI_icon_world != "STANDARD" and tm_props.LI_icon_background == "COLOR":
        _add_camera_color_background(tm_world, tm_props.NU_icon_bgColor)
    return tm_world


def _darken_behind_item(world: bpy.types.World) -> None:
    """
    The outline of an item reflects what is behind it. The white standard world is meant for a white background,
    without background it shows as a white outline: the world gets dark in the direction the camera looks.
    """
    nodes, links = world.node_tree.nodes, world.node_tree.links
    coords = _get_or_create_node(nodes, "TM_TEXCOORD", "ShaderNodeTexCoord", (-4, 0))
    dot    = _get_or_create_node(nodes, "TM_BEHIND_DOT", "ShaderNodeVectorMath", (-3, 0))
    ramp   = _get_or_create_node(nodes, "TM_BEHIND_RAMP", "ShaderNodeMapRange", (-2, 0))
    dot.operation = "DOT_PRODUCT"
    dot.inputs[1].default_value = Euler(_get_cam_position()).to_matrix() @ Vector((0, 0, -1))
    ramp.interpolation_type = "SMOOTHSTEP"
    for name, value in BEHIND_ITEM_RAMP.items():
        ramp.inputs[name].default_value = value
    links.new(coords.outputs["Generated"], dot.inputs[0])
    links.new(dot.outputs["Value"], ramp.inputs["Value"])
    links.new(ramp.outputs["Result"], nodes["TM_MIX_SHADER"].inputs[1])


def _add_camera_color_background(world: bpy.types.World, color) -> None:
    """camera rays see a solid color, everything else (lighting, reflections) still gets the world"""
    nodes = world.node_tree.nodes
    links = world.node_tree.links
    output = next((n for n in nodes if n.bl_idname == "ShaderNodeOutputWorld" and n.is_active_output), None)         or next((n for n in nodes if n.bl_idname == "ShaderNodeOutputWorld"), None)
    if output is None or not output.inputs[0].links:
        return
    world_socket = output.inputs[0].links[0].from_socket
    path  = _get_or_create_node(nodes, "TM_BG_LIGHTPATH", "ShaderNodeLightPath", (3, -3))
    color_bg = _get_or_create_node(nodes, "TM_BG_COLOR", "ShaderNodeBackground", (4, -3))
    color_bg.inputs["Color"].default_value = color
    color_bg.inputs["Strength"].default_value = 1.0
    mix   = _get_or_create_node(nodes, "TM_BG_MIX", "ShaderNodeMixShader", (5, -2))
    links.new(path.outputs["Is Camera Ray"], mix.inputs[0])
    links.new(world_socket, mix.inputs[1])
    links.new(color_bg.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], output.inputs[0])


def _generate_hdri_world_node(world: bpy.types.World, hdri_name: str, rotation: float, strength: float):
    """world from one of Blender's world studio lights (built-in, user, HDRI extensions)"""
    from ..properties.Functions import get_world_studio_lights
    nodes = world.node_tree.nodes
    links = world.node_tree.links
    for node in list(nodes): nodes.remove(node)

    # lighting/reflections: the HDRI as environment
    coords  = _get_or_create_node(nodes, "TM_TEXCOORD", "ShaderNodeTexCoord", (0, 0))
    mapping = _get_or_create_node(nodes, "TM_HDRI_VM", "ShaderNodeMapping", (1, 0))
    env     = _get_or_create_node(nodes, "TM_IMAGE", "ShaderNodeTexEnvironment", (2, 0))
    bg      = _get_or_create_node(nodes, "TM_BACKGROUND", "ShaderNodeBackground", (3, 0))
    links.new(coords.outputs["Generated"], mapping.inputs["Vector"])
    links.new(mapping.outputs[0], env.inputs[0])
    links.new(env.outputs[0], bg.inputs[0])
    mapping.inputs["Rotation"].default_value = (0, 0, rotation)
    bg.inputs["Strength"].default_value = strength

    output  = _get_or_create_node(nodes, "TM_OUTPUT", "ShaderNodeOutputWorld", (4, 0))
    links.new(bg.outputs[0], output.inputs[0])

    path = get_world_studio_lights().get(hdri_name)
    if path and os.path.isfile(path):
        env.image = bpy.data.images.load(path, check_existing=True)
    else:
        show_report_popup("Icon HDRI not found", (f"<{hdri_name}> is not one of Blender's world HDRIs, rendering without.",))

def _generate_standartd_world_node(world: bpy.types.World):
    white = (1,1,1,1)
    nodes = world.node_tree.nodes
    links = world.node_tree.links

    rgb_node    = "TM_RGB"
    bg_node     = "TM_BACKGROUND"
    output_node = "TM_OUTPUT"
    mix_node    = "TM_MIX_SHADER"
    camera_node = "TM_LIGHT_NODE"
    
    # walrus here? print(a) //ref err ... print(a:=5) //5 ... print(a) //5
    # blender >=2.93 with python 3.9
    reqNodes = [
        rgb_node,
        bg_node,
        output_node,
        mix_node,
        camera_node
    ]

    allFine = True
    
    for required_node in reqNodes:
        if required_node not in nodes:

            allFine = False
            debug("generate world node, atleast one was missing")
            for node in nodes: nodes.remove(node) #clear all

            nodes.new("ShaderNodeRGB" )         .name = rgb_node
            nodes.new("ShaderNodeBackground")   .name = bg_node
            nodes.new("ShaderNodeOutputWorld")  .name = output_node
            nodes.new("ShaderNodeMixShader")    .name = mix_node
            nodes.new("ShaderNodeLightPath")    .name = camera_node
            break

    if allFine: return

    xy = lambda x,y:  ((150*x), -(200*y))
    
    camera_node = nodes[camera_node]
    camera_node.location = xy(0,0)
    
    rgb_node = nodes[rgb_node]
    rgb_node.outputs[0].default_value = white
    rgb_node.location = xy(0,2)
    
    bg_node = nodes[bg_node]
    bg_node.location = xy(0,3) 
    
    mix_node = nodes[mix_node]
    mix_node.location = xy(2,2)
    
    output_node = nodes[output_node]
    output_node.location = xy(4,2)
    
    links.new( camera_node.outputs[0],  mix_node.inputs[0])
    links.new( rgb_node.outputs[0],     mix_node.inputs[1])
    links.new( bg_node.outputs[0],      mix_node.inputs[2])
    links.new( mix_node.outputs[0],     output_node.inputs[0])

def _generate_trackmania_world_nodes(world: bpy.types.World, daytime:str = "day"):
    nodes = world.node_tree.nodes
    links = world.node_tree.links

    for node in nodes: nodes.remove(node)

    # nodes
    texCoords:bpy.types.ShaderNodeTexCoord = _get_or_create_node(nodes, "TM_TEXCOORD", "ShaderNodeTexCoord", (0, 0))

    lightVectorMath:bpy.types.ShaderNodeMapping = _get_or_create_node(nodes, "TM_LIGHT_VM", "ShaderNodeMapping", (1, 0))
    lightVectorMath.vector_type = "POINT"
    
    grad:bpy.types.ShaderNodeTexGradient = _get_or_create_node(nodes, "TM_GRADIENT", "ShaderNodeTexGradient", (2, 0))
    
    ceil:bpy.types.ShaderNodeMath = _get_or_create_node(nodes, "TM_CEILT", "ShaderNodeMath", (3, 0))
    ceil.operation = "CEIL"
    blackBody:bpy.types.ShaderNodeBlackbody = _get_or_create_node(nodes, "TM_BLACK_BODY", "ShaderNodeBlackbody", (3, -1))
    
    mixRGB:bpy.types.ShaderNodeMix = _get_or_create_node(nodes, "TM_MIX_RGB", "ShaderNodeMix", (4, 0))
    mixRGB.data_type = "RGBA"
    mixRGB.inputs["A"].default_value = (0.0,0.0,0.0,1.0)
    
    emmision:bpy.types.ShaderNodeEmission = _get_or_create_node(nodes, "TM_EMMISION", "ShaderNodeEmission", (5, 0))

    hdriVectorMath:bpy.types.ShaderNodeMapping = _get_or_create_node(nodes, "TM_HDRI_VM", "ShaderNodeMapping", (1, 3))
    hdriVectorMath.vector_type = "POINT"

    image:bpy.types.ShaderNodeTexEnvironment = _get_or_create_node(nodes, "TM_IMAGE", "ShaderNodeTexEnvironment", (2, 3))
    
    lightPath:bpy.types.ShaderNodeLightPath = _get_or_create_node(nodes, "TM_LIGHT_PATH", "ShaderNodeLightPath", (6, 0))
    mixShader:bpy.types.ShaderNodeMixShader = _get_or_create_node(nodes, "TM_MIX_SHADER", "ShaderNodeMixShader", (6, 1))
    addShader:bpy.types.ShaderNodeAddShader = _get_or_create_node(nodes, "TM_ADD_SHADER", "ShaderNodeAddShader", (6, 2))
   
    lastMixShader:bpy.types.ShaderNodeMixShader = _get_or_create_node(nodes, "TM_LAST_MIX_SHADER", "ShaderNodeMixShader", (7, 1))

    output:bpy.types.ShaderNodeOutputWorld = _get_or_create_node(nodes, "TM_OUTPUT", "ShaderNodeOutputWorld", (8, 1))

    # links
    links.new(texCoords.outputs[0], lightVectorMath.inputs[0])
    links.new(texCoords.outputs[0], hdriVectorMath.inputs[0])
    
    links.new(lightVectorMath.outputs[0], grad.inputs[0])
    links.new(hdriVectorMath.outputs[0], image.inputs[0])
    
    links.new(grad.outputs[1], ceil.inputs[0])
    
    links.new(ceil.outputs[0], mixRGB.inputs[0])
    links.new(blackBody.outputs[0], mixRGB.inputs["B"])
    
    links.new(mixRGB.outputs["Result"], emmision.inputs[0])
    
    links.new(emmision.outputs[0], addShader.inputs[0])
    links.new(emmision.outputs[0], mixShader.inputs[1])
    links.new(image.outputs[0], addShader.inputs[1])
    links.new(image.outputs[0], mixShader.inputs[2])
    
    links.new(lightPath.outputs[0], lastMixShader.inputs[0])
    links.new(addShader.outputs[0], lastMixShader.inputs[1])
    links.new(mixShader.outputs[0], lastMixShader.inputs[2])
    
    links.new(lastMixShader.outputs[0], output.inputs[0])

    # settings
    hdri_name = "Day.dds"
    if daytime == "night":
        lightVectorMath.inputs[1].default_value = (-0.999, 0, 0)
        lightVectorMath.inputs[2].default_value = (radians(25), 0, radians(135))
        hdriVectorMath.inputs[2].default_value = (0, 0, radians(135))
        blackBody.inputs[0].default_value = 6000
        emmision.inputs[1].default_value = 50
        mixShader.inputs[0].default_value = 0.995
        hdri_name = "Night.dds"
    elif daytime == "sunset":
        lightVectorMath.inputs[1].default_value = (-0.999, 0, 0)
        lightVectorMath.inputs[2].default_value = (radians(-15), 0, radians(260))
        hdriVectorMath.inputs[2].default_value = (0, 0, radians(260))
        blackBody.inputs[0].default_value = 3000
        emmision.inputs[1].default_value = 200
        mixShader.inputs[0].default_value = 0.995
        hdri_name = "Sunset.dds"
    elif daytime == "sunrise":
        lightVectorMath.inputs[1].default_value = (-0.999, 0, 0)
        lightVectorMath.inputs[2].default_value = (radians(15), 0, radians(110))
        hdriVectorMath.inputs[2].default_value = (0, 0, radians(110))
        blackBody.inputs[0].default_value = 4000
        emmision.inputs[1].default_value = 200
        mixShader.inputs[0].default_value = 0.995
        hdri_name = "Sunrise.dds"
    else:
        lightVectorMath.inputs[1].default_value = (-0.997, 0, 0)
        lightVectorMath.inputs[2].default_value = (radians(45), 0, radians(135))
        hdriVectorMath.inputs[2].default_value = (0, 0, radians(135))
        blackBody.inputs[0].default_value = 6000
        emmision.inputs[1].default_value = 200
        mixShader.inputs[0].default_value = 0.8

    success, name = load_image_into_blender(get_addon_assets_path()+"hdri/"+hdri_name)
    print(success, name)
    if success and name in bpy.data.images:
        image.image = bpy.data.images[name]


def _get_or_create_node(nodes: dict[str, bpy.types.Node], name: str, kind: str, location: list[float] = (0,0)) -> bpy.types.Node:
    if name in nodes:
        return nodes[name]

    node = nodes.new(kind)
    node.name = name
    node.location = (location[0]*200, location[1]*200)

    return node

def get_icon_path_from_fbx_path(filepath) -> str:
    icon_path = get_path_filename(filepath)
    icon_path = filepath.replace(icon_path, f"/Icon/{icon_path}")
    icon_path = re.sub("fbx", "tga", icon_path, re.IGNORECASE)
    return fix_slash(icon_path)