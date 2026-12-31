"""ImportSession: imports files into item collections, caches what was imported for reuse.

One session = one user action (single file, several files, later a map). Within a session the same source file
is imported once and the same material content is created once.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import bpy
from mathutils import Matrix

from . import assets, scene, sources, steps
from .config import ItemConfigData
from .context import ItemImportContext


@dataclass
class ImportOptions:
    use_library_shaders: bool = True                  # Link materials copy the TM2020 Material Assets Library shader
    reuse_materials: bool = True                      # reconnect to identical materials already in the file
    parent_collection: bpy.types.Collection | None = None   # where item collections go (None = scene collection)
    source: sources.SourceOptions = field(default_factory=sources.SourceOptions)


@dataclass
class ImportResult:
    source: Path
    collection: bpy.types.Collection | None = None
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    error: str = ""
    reused: bool = False

    @property
    def ok(self) -> bool:
        return not self.error and self.collection is not None


class ImportSession:
    def __init__(self, options: ImportOptions | None = None):
        self.options = options or ImportOptions()
        self.items: dict[str, ImportResult] = {}               # normalized source path -> result
        self.material_cache: dict = {}                          # (material identity, collision) -> material
        self.existing_materials: list | None = None            # (material, identity) of the file, for reconnecting
        self.located_files: dict[Path, str] = {}                # see assets.locate_missing_files
        self.bundles: dict[str, sources.ImportBundle] = {}      # files converted before the import (see bundle_of)
        # filled by library_restore, which also adds the materials it links to material_cache
        self.restored_sounds: dict[str, bpy.types.Material] = {}        # asset key -> Sound asset
        self.restore_warnings: dict[str, list[str]] = {}                # normalized source path -> warnings
        self.restore_notes: dict[str, str] = {}
        self.results: list[ImportResult] = []                   # in import order (incl. failures)

    @staticmethod
    def _key(path: str | Path) -> str:
        return os.path.normcase(os.path.realpath(str(path)))

    def bundle_of(self, path: str | Path) -> sources.ImportBundle:
        key = self._key(path)
        if key not in self.bundles:
            self.bundles[key] = sources.resolve(path, self.options.source)
        return self.bundles[key]

    def import_file(self, path: str | Path) -> ImportResult:
        key = self._key(path)
        cached = self.items.get(key)
        if cached is not None and cached.collection is not None and cached.collection.name in bpy.data.collections:
            return ImportResult(Path(path), cached.collection, reused=True)

        from ..utils.MaterialAssetsLibrary import library_batch
        try:
            bundle = self.bundle_of(path)
            with library_batch():                     # each library material appended once (also across the files
                result = self.import_bundle(bundle)   # of an outer batch: multi import, map real meshes)
        except sources.SourceError as e:
            result = ImportResult(Path(path), error=str(e))
        except Exception as e:
            import traceback
            traceback.print_exc()
            result = ImportResult(Path(path), error=f"{Path(path).name}: {e}")
        if result.ok:
            self.items[key] = result
        self.results.append(result)
        return result

    def import_bundle(self, bundle: sources.ImportBundle) -> ImportResult:
        config = ItemConfigData.load(bundle.config) if bundle.config else ItemConfigData({}, None)
        inner_name = config.get("Name")
        file_name = re.sub(r"\.item\.gbx$", "", bundle.source.name, flags=re.IGNORECASE)
        if file_name != bundle.source.name:
            name = file_name            # Item.Gbx: the name in the file is often an older one (renamed / copied items)
        else:
            name = inner_name or bundle.source.name.split(".")[0]
        near = assets.locate_missing_files(config.assets, bundle.source.absolute(), self.located_files)

        collection = bpy.data.collections.new(name)
        parent = self.options.parent_collection or bpy.context.scene.collection
        parent.children.link(collection)

        objects = scene.import_gltf(bundle.scene, collection)
        ctx = ItemImportContext(self, config, collection, objects)
        ctx.warnings.extend(bundle.warnings)
        if inner_name and inner_name != name:
            ctx.info(f"name inside the file: {inner_name}")
        if near:
            ctx.info(f"textures found near the item file: {', '.join(near)}")
        key = self._key(bundle.source)
        ctx.warnings.extend(self.restore_warnings.get(key, []))
        if key in self.restore_notes:
            ctx.info(self.restore_notes[key])
        if bundle.config:
            steps.run_all(ctx)
        return ImportResult(bundle.source, collection, ctx.warnings, ctx.notes)

    # -----------------------------
    # reuse (multi import / maps)
    # -----------------------------
    def instance(self, result: ImportResult, parent: bpy.types.Collection, matrix: Matrix | None = None,
                 name: str = "") -> bpy.types.Object:
        """collection instance of an imported item (what a map importer places per item occurrence)"""
        empty = bpy.data.objects.new(name or result.collection.name, None)
        empty.instance_type = "COLLECTION"
        empty.instance_collection = result.collection
        if matrix is not None:
            empty.matrix_world = matrix
        parent.objects.link(empty)
        return empty
