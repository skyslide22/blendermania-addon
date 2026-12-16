"""glTF -> Blender objects inside one collection.

Axes: the glb written by TM_GenericMapping (SharpGltfSceneExporter) is in converter target space; Blender's glTF
importer (+Y up) maps it so that the V2 FBX export maps it back to the same target space. No extra transform here.
"""
from __future__ import annotations

from pathlib import Path

import bpy

from ..utils.Constants import UV_LAYER_NAME_BASEMATERIAL, UV_LAYER_NAME_LIGHTMAP


IMPORT_SCENE = "_Blendermania Import"


def import_gltf(path: Path, collection: bpy.types.Collection) -> list[bpy.types.Object]:
    """imports the glTF into ``collection``, returns the new objects.

    The glTF operator runs in a temporary scene with a temporary collection: its "deselect all", the depsgraph update
    after each operator call and finding the new objects then cost the size of this item, not of the file (a map
    imports hundreds of items into a scene with thousands of objects), the user's selection stays and excluded/hidden
    targets work. The target collection is not linked into the temporary scene (crashes when it is also below an
    excluded collection of the real scene)."""
    context = bpy.context
    if context.object is not None and context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")

    temp = bpy.data.scenes.new(IMPORT_SCENE)
    temp_col = bpy.data.collections.new(IMPORT_SCENE)
    try:
        temp.collection.children.link(temp_col)
        view_layer = temp.view_layers[0]
        view_layer.update()                       # a new scene's layer collections exist only after an update
        view_layer.active_layer_collection = view_layer.layer_collection.children[0]
        with context.temp_override(scene=temp, view_layer=view_layer):
            result = bpy.ops.import_scene.gltf(filepath=str(path))
        if "FINISHED" not in result:
            raise RuntimeError(f"glTF import failed: {path}")
        objects = list(temp_col.all_objects)
    finally:
        bpy.data.scenes.remove(temp)
    try:
        for obj in objects:
            collection.objects.link(obj)
    finally:
        bpy.data.collections.remove(temp_col)
    name_uv_layers(objects)
    return objects


def name_uv_layers(objects) -> None:
    """glTF TEXCOORD_0 = base material UVs, TEXCOORD_1 = lightmap (GbxMeshConverter.ToImportedMesh)"""
    seen = set()
    for obj in objects:
        if obj.type != "MESH" or obj.data in seen:
            continue
        seen.add(obj.data)
        uv_layers = obj.data.uv_layers
        names = (UV_LAYER_NAME_BASEMATERIAL, UV_LAYER_NAME_LIGHTMAP)
        for i, layer in enumerate(list(uv_layers)[: len(names)]):
            layer.name = names[i]
