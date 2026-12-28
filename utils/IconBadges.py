"""
Own icon badges: a folder with PNGs the converter draws instead of its built-in ones (same file name = replaced).
A physics_<name>.png with a new name is an additional badge, usable in the fixed physics badge slots of a collection.
"""
import os

import bpy

from .Functions import get_global_props

PHYSICS_PREFIX = "physics_"
CUSTOM_BADGE   = "CUSTOM"    # slot value: the badge name is in the slot's name property


def get_badge_folder() -> str | None:
    """absolute path of the badge folder, None = not set or missing (built-in badges)"""
    folder = get_global_props().ST_icon_badgeFolder.strip()
    if not folder:
        return None
    folder = os.path.normpath(bpy.path.abspath(folder))
    return folder if os.path.isdir(folder) else None


def clean_badge_name(name: str) -> str:
    """the name without the parts of its file name: physics_Logo.png -> Logo"""
    name = name.strip()
    if name.lower().endswith(".png"):
        name = name[:-4]
    if name.lower().startswith(PHYSICS_PREFIX):
        name = name[len(PHYSICS_PREFIX):]
    return name


def get_custom_badge_names(builtin: set[str]) -> list[str]:
    """physics badges of the folder which are not replacements of built-in ones"""
    folder = get_badge_folder()
    if folder is None:
        return []
    known = {name.lower() for name in builtin}
    names = {clean_badge_name(f) for f in os.listdir(folder)
             if f.lower().startswith(PHYSICS_PREFIX) and f.lower().endswith(".png")}
    return sorted((n for n in names if n and n.lower() not in known), key=str.lower)


def get_custom_badge_problem(name: str) -> str:
    """why the badge can't be drawn, empty = fine"""
    if not name:
        return "No badge name set"
    folder = get_badge_folder()
    if folder is None:
        return "Set a badge folder in the Icon Badges panel"
    file = f"{PHYSICS_PREFIX}{name}.png"
    return "" if os.path.isfile(os.path.join(folder, file)) else f"{file} is not in the badge folder"
