"""State shared by the import steps while one item is imported."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import bpy

from .config import ItemConfigData, base_name

if TYPE_CHECKING:
    from .session import ImportSession


@dataclass
class ItemImportContext:
    session: "ImportSession"
    config: ItemConfigData
    collection: bpy.types.Collection
    objects: list[bpy.types.Object]
    # config material name -> material that replaces the glTF placeholder (filled by the materials step)
    materials: dict[str, bpy.types.Material] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)      # informational, shown in the report
    # variant name -> its Variant collection (filled by the variants step)
    variant_collections: dict[str, bpy.types.Collection] = field(default_factory=dict)

    def __post_init__(self):
        # config name -> object (glTF node names are the config mesh names, Blender may have added .001)
        self.objects_by_name: dict[str, bpy.types.Object] = {}
        for obj in self.objects:
            self.objects_by_name.setdefault(base_name(obj.name), obj)
        # config name -> placeholder material the glTF importer created
        self.placeholder_materials: dict[str, bpy.types.Material] = {}
        for obj in self.objects:
            for slot in getattr(obj, "material_slots", ()):
                if slot.material is not None:
                    self.placeholder_materials.setdefault(base_name(slot.material.name), slot.material)

    @property
    def options(self):
        return self.session.options

    def info(self, message: str) -> None:
        if message not in self.notes:
            self.notes.append(message)

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)
