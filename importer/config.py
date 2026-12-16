"""Reading an ItemConfig json (written by TM_GenericMapping, field names = C# JsonPropertyName).

Plain dicts on purpose: the converter is still growing, unknown fields must not break the import and the
dataclasses in ItemsExportV2Models are made for writing (defaults that mean "not set" there are real values here).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..utils.ItemsExportV2Models import MeshFlags

# Blender appends .001 on name clashes. Converter names never contain dots (GbxFbxContext.UniqueName).
_BLENDER_SUFFIX = re.compile(r"\.\d{3,}$")


def base_name(name: str) -> str:
    return _BLENDER_SUFFIX.sub("", name)


class ItemConfigData:
    def __init__(self, data: dict, path: Path | None = None):
        self.data = data
        self.path = path
        self.materials = {m.get("Name", ""): m for m in self.list("Materials")}
        self.meshes = {m.get("Name", ""): m for m in self.list("Meshes")}
        self.assets = {a.get("Id", ""): a for a in self.list("Assets")}

    @classmethod
    def load(cls, path: str | Path) -> "ItemConfigData":
        path = Path(path)
        with open(path, encoding="utf-8-sig") as f:
            return cls(json.load(f), path)

    def get(self, key: str, default=None):
        value = self.data.get(key)
        return default if value is None else value

    def list(self, key: str) -> list:
        value = self.data.get(key)
        return value if isinstance(value, list) else []

    def is_set(self, key: str) -> bool:
        """section carries data (empty lists, null and the defaults the C# side always writes don't count)"""
        value = self.data.get(key)
        if value is None:
            return False
        if isinstance(value, (list, dict, str)):
            return len(value) > 0
        if key == "Scale":
            return abs(float(value) - 1.0) > 1e-6
        if isinstance(value, bool):
            return value
        return True

    @property
    def name(self) -> str:
        return self.get("Name", "") or (self.path.name.split(".")[0] if self.path else "Item")


def parse_mesh_flags(value) -> MeshFlags:
    """MeshFlags as int or as JsonStringEnumConverter text ("None", "Invisible, NonCollidable")"""
    if value is None:
        return MeshFlags.None_
    if isinstance(value, int):
        return MeshFlags(value)
    flags = MeshFlags.None_
    for part in str(value).split(","):
        part = part.strip()
        if not part or part == "None":
            continue
        try:
            flags |= MeshFlags[part]
        except KeyError:
            if part.isdigit():
                flags |= MeshFlags(int(part))
    return flags


def parse_color(value) -> tuple[float, float, float] | None:
    """config color ("RRGGBB" / "#RRGGBB", sRGB) -> sRGB floats"""
    if not value or not isinstance(value, str):
        return None
    text = value.strip().lstrip("#")
    if len(text) < 6:
        return None
    try:
        return tuple(int(text[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    except ValueError:
        return None


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def parse_vec3(value) -> tuple[float, float, float] | None:
    """Vec3 as written by the C# Vec3Converter ("x y z"), or {X,Y,Z} / [x,y,z].

    Vectors are taken over unchanged: the config uses the same space as Blendermania's export writes
    (the converter's FixConfigAxes does the axis change). Change it here if that ever differs."""
    if value is None:
        return None
    try:
        if isinstance(value, str):
            parts = [float(p) for p in value.replace(",", " ").split()]
        elif isinstance(value, dict):
            parts = [float(value.get(k, 0.0)) for k in ("X", "Y", "Z")]
        else:
            parts = [float(p) for p in value]
    except (TypeError, ValueError):
        return None
    return tuple(parts[:3]) if len(parts) >= 3 else None
