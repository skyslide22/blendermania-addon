"""Path field whose folder button starts in a Trackmania folder.

Blender's own folder button (subtype FILE_PATH / DIR_PATH) starts in the user folder while the field is empty, so
fields drawn with draw_path_field have no path subtype. Start: the file / folder in the field, else the folder used
last for this field, else its game folder (utils/LastFolders)."""
from __future__ import annotations

import os

import bpy
from bpy.props import BoolProperty, StringProperty
from bpy.types import Operator

from ...utils import LastFolders

_OWNERS = {"Scene": "scenes", "Collection": "collections"}      # ID types with path fields -> bpy.data


def draw_path_field(layout, owner, prop: str, start: str, *, folder: bool = False, glob: str = "",
                    allow_folder: bool = False, relative: bool = False, **prop_args) -> None:
    """start: a name in LastFolders._game_folder; folder: picks a folder; allow_folder: a file or a folder;
    relative: '//' path if Blender's Relative Paths preference is on; prop_args: of layout.prop"""
    row = layout.row(align=True)
    row.prop(owner, prop, **prop_args)
    button = row.row(align=True)
    button.enabled = owner.id_data.library is None
    op = button.operator(TM_OT_BrowseFolder.bl_idname if folder else TM_OT_BrowseFile.bl_idname, text="", icon="FILE_FOLDER")
    op.id_type, op.id_name = owner.id_data.bl_rna.identifier, owner.id_data.name
    op.data_path, op.start, op.relative = owner.path_from_id(prop), start, relative
    if not folder:
        op.filter_glob, op.allow_folder = glob, allow_folder


class _BrowsePath:
    bl_options = {"INTERNAL", "UNDO"}

    # names instead of the owner itself: the dialog stays open while the file can change
    id_type: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    id_name: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    data_path: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    start: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    relative: BoolProperty(options={"HIDDEN", "SKIP_SAVE"})

    def _target(self):
        """(owner, property name), None if it is gone"""
        id_block = getattr(bpy.data, _OWNERS[self.id_type]).get((self.id_name, None))     # None: the local one
        path, _, prop = self.data_path.rpartition(".")
        if id_block is None:
            return None
        return (id_block.path_resolve(path) if path else id_block), prop

    def _start(self) -> str:
        """file / folder in the field, else the start folder"""
        owner, prop = self._target()
        current = bpy.path.abspath(getattr(owner, prop)).rstrip("/\\")
        if os.path.isfile(current):
            return current
        if os.path.isdir(current):
            return os.path.join(current, "")
        if current and os.path.isdir(parent := os.path.dirname(current)):
            return os.path.join(parent, "")
        return LastFolders.start_folder(prop, self.start)

    def _set(self, context, path: str, used_folder: str):
        target = self._target()
        if target is None:
            self.report({"ERROR"}, f"{self.id_name} is not in this file anymore")
            return {"CANCELLED"}
        owner, prop = target
        LastFolders.remember_folder(prop, used_folder)
        if self.relative and bpy.data.filepath and context.preferences.filepaths.use_relative_paths:
            try:
                path = bpy.path.relpath(path)
            except ValueError:          # other drive
                pass
        setattr(owner, prop, path)
        for area in context.screen.areas if context.screen is not None else ():
            area.tag_redraw()
        return {"FINISHED"}


class TM_OT_BrowseFile(_BrowsePath, Operator):
    """Select a file"""
    bl_idname = "tm.browse_file"
    bl_label = "Select"

    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    filter_glob: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    allow_folder: BoolProperty(options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, context, event):
        self.filepath = self._start()
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        path = self.filepath.rstrip("/\\")
        if not (os.path.isfile(path) or self.allow_folder and os.path.isdir(path)):
            self.report({"ERROR"}, "No file selected")
            return {"CANCELLED"}
        return self._set(context, path, os.path.dirname(path))


class TM_OT_BrowseFolder(_BrowsePath, Operator):
    """Select a folder"""
    bl_idname = "tm.browse_folder"
    bl_label = "Select Folder"

    directory: StringProperty(subtype="DIR_PATH", options={"SKIP_SAVE"})     # without filepath: only folders are shown

    def invoke(self, context, event):
        self.directory = self._start()
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        if not os.path.isdir(self.directory):
            self.report({"ERROR"}, "No folder selected")
            return {"CANCELLED"}
        return self._set(context, os.path.join(self.directory, ""), self.directory)


PATH_FIELD_CLASSES = (TM_OT_BrowseFile, TM_OT_BrowseFolder)
