"""glTF -> Blender objects inside one collection.

Axes: the glb written by TM_GenericMapping (SharpGltfSceneExporter) is in converter target space; Blender's glTF
importer (+Y up) maps it so that the V2 FBX export maps it back to the same target space. No extra transform here.
"""
from __future__ import annotations

from pathlib import Path

import bpy

from ..utils.Constants import UV_LAYER_NAME_BASEMATERIAL, UV_LAYER_NAME_LIGHTMAP


def _find_layer_collection(layer_collection, collection):
    if layer_collection.collection == collection:
        return layer_collection
    for child in layer_collection.children:
        found = _find_layer_collection(child, collection)
        if found is not None:
            return found
    return None


def import_gltf(path: Path, collection: bpy.types.Collection) -> list[bpy.types.Object]:
    """imports the glTF into ``collection`` (must be linked into the scene), returns the new objects"""
    context = bpy.context
    if context.object is not None and context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")

    view_layer = context.view_layer
    layer_collection = _find_layer_collection(view_layer.layer_collection, collection)
    previous = view_layer.active_layer_collection
    if layer_collection is not None:
        view_layer.active_layer_collection = layer_collection

    before = set(bpy.data.objects)
    try:
        result = bpy.ops.import_scene.gltf(filepath=str(path))
    finally:
        view_layer.active_layer_collection = previous
    if "FINISHED" not in result:
        raise RuntimeError(f"glTF import failed: {path}")

    objects = [o for o in bpy.data.objects if o not in before]
    for obj in objects:
        if collection not in obj.users_collection:
            collection.objects.link(obj)
        for other in list(obj.users_collection):
            if other != collection:
                other.objects.unlink(obj)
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
