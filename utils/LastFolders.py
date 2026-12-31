"""Folder a file dialog starts in: the one used last (also after a Blender restart), else a folder of the game.

Own file next to settings.json: saveDefaultSettingsJSON only writes the settings it knows."""
from __future__ import annotations

import json
import os

import bpy

from .Constants import PATH_SETTINGS_FOLDER

_FILE = PATH_SETTINGS_FOLDER + "last_folders.json"

IMPORT_ITEM = "import_item"
IMPORT_MAP = "import_map"


def _pak_extract_or_items() -> str:
    from .Functions import get_game_doc_path_items, get_global_props
    pak = bpy.path.abspath(get_global_props().ST_pakExtractPath)
    return pak if os.path.isdir(pak) else get_game_doc_path_items()


def _mods() -> str:
    from .TextureMods import get_mod_folder
    return get_mod_folder()


def _game_folder(name: str) -> str:
    from . import Functions
    folder = {
        "ROOT":       Functions.get_game_doc_path,
        "ITEMS":      Functions.get_game_doc_path_items,
        "WORK_ITEMS": Functions.get_game_doc_path_work_items,
        "MAPS":       Functions.get_game_doc_path_maps,
        "MODS":       _mods,                    # Skins/Stadium/Mod
        "PAK":        _pak_extract_or_items,    # game files
    }[name]()
    return folder if os.path.isdir(folder) else Functions.get_game_doc_path()


def _read() -> dict:
    try:
        with open(_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def start_folder(dialog: str, game_folder: str) -> str:
    """folder with a trailing slash for the filepath of a file dialog, "" = Blender decides.
    dialog: name the last folder is stored under, game_folder: a name in _game_folder"""
    folder = _read().get(dialog) or ""
    if not os.path.isdir(folder):
        try:
            folder = _game_folder(game_folder)
        except Exception:               # game folder not known yet
            return ""
    return os.path.join(folder, "") if os.path.isdir(folder) else ""


def remember_folder(dialog: str, folder: str) -> None:
    if bpy.app.background or not os.path.isdir(folder):
        return
    data = _read()
    if data.get(dialog) == folder:
        return
    data[dialog] = folder
    try:
        with open(_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
    except OSError as e:
        print(f"Blendermania: last used folder not saved: {e}")


class StartFolderMixin:
    """in front of ImportHelper: the dialog starts in start_folder(). Call remember() in execute"""
    start_game_folder = "ITEMS"

    def invoke(self, context, event):
        self.filepath = start_folder(self.bl_idname, self.start_game_folder)
        return super().invoke(context, event)

    def remember(self) -> None:
        remember_folder(self.bl_idname, os.path.dirname(self.filepath))
