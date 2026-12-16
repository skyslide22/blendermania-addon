import re
import os
import math
from contextlib import contextmanager
import bpy
from mathutils import Matrix, Vector
from ..properties.PropertyIdentifiers import ObjectProp

from .BlenderObjects import apply_modifiers
from .Functions import (
    debug,
    deselect_all_objects,
    get_global_props,
    get_path_filename,
    is_file_existing,
    is_obj_visible_by_name,
    radians,
    radian_list,
    set_active_object,
    fix_slash,
    load_image_into_blender,
    get_addon_assets_path,
    show_report_popup,
)
from .FunctionsV2 import (
    is_obj_visible,
    get_item_collection_objects,
)
from .Constants import (
    SPECIAL_NAME_PREFIX_ICON_ONLY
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

def _make_joined_object(objects: list[bpy.types.Object]) -> bpy.types.Object:
    if bpy.context.object and bpy.context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")

    deselect_all_objects()

    scene_coll = bpy.context.scene.collection
    duplicates: list[bpy.types.Object] = []

    for obj, world_matrix in _expand_instances(objects):
        if not (is_obj_visible(obj) or getattr(obj, ObjectProp.ICON_ONLY, False)):
            continue
        if getattr(obj, ObjectProp.ENABLE_LODS, False):
            lod_indexes = getattr(obj, ObjectProp.LOD_INDEXES, [])
            if not any(item.value == 0 for item in lod_indexes):
                continue

        dup = obj.copy()
        dup.data = obj.data.copy()
        dup.animation_data_clear()  # moving group animation would override the transform
        dup.parent = None
        dup.constraints.clear()
        scene_coll.objects.link(dup)
        dup.matrix_world = world_matrix
        dup.hide_viewport = False
        dup.hide_set(False)
        duplicates.append(dup)

    if not duplicates:
        debug("icon: no visible mesh objects found to join, skipping")
        return None

    bpy.context.view_layer.update()

    for dup in duplicates:
        deselect_all_objects()
        bpy.context.view_layer.objects.active = dup
        dup.select_set(True)
        try:
            apply_modifiers(dup)
        except RuntimeError as e:
            debug(f"icon: could not apply modifiers on <{dup.name}>: {e}")

    deselect_all_objects()
    for dup in duplicates:
        dup.select_set(True)
    bpy.context.view_layer.objects.active = duplicates[0]

    if len(duplicates) > 1:
        bpy.ops.object.join()
    bpy.ops.object.origin_set(type='ORIGIN_GEOMETRY', center='BOUNDS')
    joined_obj = bpy.context.view_layer.objects.active

    joined_obj.name = "JOINED_OBJECT_FOR_ICON"
    joined_obj.hide_render = False

    bpy.ops.object.transform_apply(location=False, scale=True, rotation=True)

    return joined_obj

def _make_empty_object(location: list[float]) -> bpy.types.Object:
    empty = bpy.data.objects.new("EMPTY_ANCHOR_FOR_ICON", None)  # Create new empty object
    empty.empty_display_type = 'CUBE'
    empty.location = location.copy()

    bpy.context.scene.collection.objects.link(empty)

    return empty





def _add_icon_view_layer_and_set_active() -> bpy.types.ViewLayer:
    ICON_VW_NAME = "ICON_VIEW_LAYER"
    icon_view_layer = bpy.context.scene.view_layers.get(ICON_VW_NAME, None)

    if not icon_view_layer:
        bpy.ops.scene.view_layer_add(type="NEW")
        icon_view_layer = bpy.context.window.view_layer
        icon_view_layer.name = ICON_VW_NAME

    bpy.context.window.view_layer = icon_view_layer
    for vl_col in  bpy.context.scene.view_layers[ICON_VW_NAME].layer_collection.children:
        vl_col.exclude = True

    return icon_view_layer




def _add_camera(empty: bpy.types.Object) -> bpy.types.Camera:

    bpy.ops.object.camera_add(
        location=(0, 0, 0), 
        rotation=(0, 0, 0))

    icon_cam = bpy.context.object
    icon_cam.name = "ICON_CAMERA"

    icon_cam.data.type        = "ORTHO"
    icon_cam.data.show_limits = False
    icon_cam.data.clip_end    = 10_000
    bpy.context.scene.camera  = icon_cam

    icon_cam.parent = empty

    return icon_cam




def generate_collection_icon(coll: bpy.types.Collection, export_path: str = None):
    generate_objects_icon(get_item_collection_objects(coll), coll.name, export_path)




def generate_objects_icon(objects: list[bpy.types.Object], name: str, export_path: str = None):
    tm_props           = get_global_props()
    overwrite_icon     = tm_props.CB_icon_overwriteIcons
    icon_name          = get_path_filename(export_path) if export_path is not None else name
    icon_size          = tm_props.NU_icon_padding / 100
    current_view_layer = bpy.context.window.view_layer
    current_selection  = bpy.context.selected_objects.copy()
    user_camera        = bpy.context.scene.camera   # replaced by the icon camera, restored at the end

    if not overwrite_icon:
        debug(f"icon creation canceled, <{ icon_name }> already exists")
        return
    
    
    debug(f"creating icon <{icon_name}>")

    is_single_object = len(objects) == 1 and objects[0].type == "MESH"

    joined_obj = _make_joined_object(objects) if not is_single_object else objects[0]
    
    if joined_obj is None:
        debug(f"icon creation skipped, nothing to render for <{icon_name}>")
        return

    joined_obj.hide_render = False

    vl = _add_icon_view_layer_and_set_active()

    # objects in root collection "Scene Collection" need to stay linked/relinked after icon creation
    # other objects/collections can be unlinked
    root_coll_objs = []

    for obj in objects:
        try:
            vl.active_layer_collection.collection.objects.link(obj)
        except RuntimeError as e:
            root_coll_objs.append(obj)

    # HIDE ALL BUT JOINED
    for obj in bpy.context.scene.collection.objects:
        if obj.name != joined_obj.name:
            obj.hide_render = True

    # EMPTY
    empty = _make_empty_object(joined_obj.location.copy())

    # CAM------------------
    camera = _add_camera(empty)

    style = _get_cam_position()
    empty.rotation_euler = style

    deselect_all_objects()

    try:
        joined_obj.select_set(True)
        bpy.context.scene.camera = camera
        bpy.ops.view3d.camera_to_view_selected()
        camera.data.ortho_scale = camera.data.ortho_scale/icon_size
        deselect_all_objects()
        
    except Exception as e:
        show_report_popup("ERROR, no icon generated: Icon camera is None, please make bugreport and provide your blendfile.")
        print(e)


    
    # RENDER----------------------
    # icon settings only while rendering, the scene's own render settings and world are restored afterwards
    with _icon_render_settings(export_path):
        tm_props = get_global_props()
        backdrop = None
        if tm_props.LI_icon_world == "HDRI" and tm_props.LI_icon_background == "WORLD":
            backdrop = _add_hdri_backdrop(camera)
        try:
            bpy.ops.render.render(write_still=export_path is not None)
        finally:
            _remove_hdri_backdrop(backdrop)


    # CLEAN UP -----------------
    # CLEAN UP -----------------
    # CLEAN UP -----------------
    # CLEAN UP -----------------
    
    # remove icon dummy if it was generated from a collection
    # single item with _item_ prefix needs to stay
    if not is_single_object:
        bpy.data.objects.remove(joined_obj, do_unlink=True)

    for obj in objects:
        coll = vl.active_layer_collection.collection
        coll.objects.unlink(obj)
    
    for obj in root_coll_objs:
        coll = vl.active_layer_collection.collection
        try: # object could have been removed
            coll.objects.link(obj)
        except ReferenceError:
            pass # ReferenceError: StructRNA of type Object has been removed


    
    bpy.context.window.view_layer = current_view_layer
    
    bpy.data.objects.remove(camera, do_unlink=True)
    bpy.data.objects.remove(empty, do_unlink=True)
    try:
        bpy.context.scene.camera = user_camera
    except ReferenceError:
        pass   # removed meanwhile
    for obj in current_selection:
        print(obj)
        try: set_active_object(obj)
        except: pass

    debug(f"created icon <{icon_name}>")

    # show render window (test render button clicked)
    if export_path is None:
        bpy.ops.render.view_show("INVOKE_DEFAULT")



@contextmanager
def _icon_render_settings(export_path: str | None):
    """apply the icon render settings (world, transparency, size, format, ...) and restore the scene's afterwards"""
    tm_props = get_global_props()
    scene    = bpy.context.scene
    render   = scene.render
    saved = {
        "world":              scene.world,
        "film_transparent":   render.film_transparent,
        "file_format":        render.image_settings.file_format,
        "color_mode":         render.image_settings.color_mode,
        "filepath":           render.filepath,
        "use_single_layer":   render.use_single_layer,
        "resolution_x":       render.resolution_x,
        "resolution_y":       render.resolution_y,
        "resolution_percentage": render.resolution_percentage,
        "taa_render_samples": scene.eevee.taa_render_samples,
        "view_transform":     scene.view_settings.view_transform,
        "look":               scene.view_settings.look,
    }
    try:
        render.image_settings.file_format = "TARGA"
        render.image_settings.color_mode  = "RGBA"
        render.filepath          = export_path if export_path is not None else ""
        render.use_single_layer  = True
        render.resolution_x      = 256   # MP & TM icons are always 64px, rendered larger
        render.resolution_y      = 256
        render.resolution_percentage = 100
        render.film_transparent  = tm_props.CB_icon_transparentBG
        scene.eevee.taa_render_samples = 16
        try:
            if tm_props.ST_icon_viewTransform:   # empty = the scene's color management (as before the icon Style option)
                scene.view_settings.view_transform = tm_props.ST_icon_viewTransform
                scene.view_settings.look = "None"   # looks belong to one transform (e.g. AgX - Punchy)
        except TypeError:
            debug(f"icon: unknown view transform <{tm_props.ST_icon_viewTransform}>, using the scene's")
        scene.world = generate_world_node()
        yield
    finally:
        scene.world                       = saved["world"]
        render.film_transparent           = saved["film_transparent"]
        render.image_settings.file_format = saved["file_format"]
        try: render.image_settings.color_mode = saved["color_mode"]
        except TypeError: pass   # mode not available for the restored format
        render.filepath                   = saved["filepath"]
        render.use_single_layer           = saved["use_single_layer"]
        render.resolution_x               = saved["resolution_x"]
        render.resolution_y               = saved["resolution_y"]
        render.resolution_percentage      = saved["resolution_percentage"]
        scene.eevee.taa_render_samples    = saved["taa_render_samples"]
        scene.view_settings.view_transform = saved["view_transform"]
        try: scene.view_settings.look = saved["look"]
        except TypeError: pass


def _add_hdri_backdrop(camera: bpy.types.Object) -> bpy.types.Object | None:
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

    bpy.context.view_layer.update()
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
    bpy.context.scene.collection.objects.link(plane)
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
    """build/update the icon world (not assigned to the scene, see _icon_render_settings)"""
    tm_props = get_global_props()
    worlds   = bpy.data.worlds
    tm_world = "tm_icon_world"

    if not tm_world in worlds:
        worlds.new( tm_world )
    
    tm_world = worlds[tm_world]
    tm_world.use_nodes = True

    if tm_props.LI_icon_world == "STANDARD":
        _generate_standartd_world_node(tm_world)
        tm_world.node_tree.nodes["TM_BACKGROUND"].inputs[0].default_value = tm_props.NU_icon_bgColor
    elif tm_props.LI_icon_world == "HDRI":
        _generate_hdri_world_node(tm_world, tm_props.ST_icon_hdri, tm_props.NU_icon_hdriRotation, tm_props.NU_icon_hdriStrength)
    else:
        _generate_trackmania_world_nodes(tm_world, tm_props.LI_icon_world.split('-')[-1].lower())
    if tm_props.LI_icon_world != "STANDARD" and tm_props.LI_icon_background == "COLOR":
        _add_camera_color_background(tm_world, tm_props.NU_icon_bgColor)
    return tm_world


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