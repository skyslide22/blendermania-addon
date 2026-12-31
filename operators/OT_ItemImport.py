import os
import re
import textwrap
from pathlib import Path

import bpy
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, StringProperty
from bpy.types import Operator, OperatorFileListElement

from ..importer import library_restore, sources
from ..importer.props import set_report
from ..importer.session import ImportOptions, ImportSession
from ..utils import AssetLibraries as AL
from ..utils.LastFolders import IMPORT_ITEM, remember_folder, start_folder


class TM_OT_ImportItemFiles(Operator):
    """Import items from .glb/.gltf + ItemConfig .json or from *.Item.Gbx (several files at once)"""
    bl_idname = "tm.import_item_files"
    bl_label = "Import Item"
    bl_options = {"REGISTER", "UNDO"}

    filepath: StringProperty(subtype="FILE_PATH", options={"SKIP_SAVE"})
    directory: StringProperty(subtype="DIR_PATH", options={"SKIP_SAVE"})
    files: CollectionProperty(type=OperatorFileListElement, options={"HIDDEN", "SKIP_SAVE"})
    filter_glob: StringProperty(default=sources.file_browser_filter(), options={"HIDDEN"})
    config_path: StringProperty(
        name="Config", subtype="FILE_PATH", options={"SKIP_SAVE"},
        description="ItemConfig .json for a single glTF. Empty: <name>.json next to the glTF")
    ask: BoolProperty(options={"HIDDEN", "SKIP_SAVE"})      # started from the ui: may open the asset library dialog

    def invoke(self, context, event):
        self.ask = True
        if not self.filepath:
            self.filepath = start_folder(IMPORT_ITEM, "ITEMS")
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def draw(self, context):
        layout = self.layout
        props = context.scene.tm_import
        layout.label(text="Supported: " + ", ".join(k.label for k in sources.SOURCE_KINDS))
        layout.prop(self, "config_path")
        layout.prop(props, "reuse_materials")
        layout.prop(props, "use_library_shaders")
        layout.prop(props, "import_into_active")
        layout.prop(props, "output_dir")

    def _paths(self) -> list[str]:
        names = [f.name for f in self.files if f.name]
        if names and self.directory:
            return [os.path.join(self.directory, n) for n in names]
        return [self.filepath] if self.filepath and not os.path.isdir(self.filepath) else []

    def execute(self, context):
        paths = self._paths()
        if not paths:
            self.report({"ERROR"}, "No file selected")
            return {"CANCELLED"}

        remember_folder(IMPORT_ITEM, os.path.dirname(paths[0]))
        props = context.scene.tm_import
        options = ImportOptions(
            use_library_shaders=props.use_library_shaders,
            reuse_materials=props.reuse_materials,
            source=sources.SourceOptions(
                config_path=self.config_path if len(paths) == 1 else "",
                output_dir=props.output_dir,
            ),
        )
        session = ImportSession(options)
        if self.ask and AL.assets_root() is not None:
            missing = library_restore.find_missing(session, _convert_all(context, session, paths))
            if missing:
                _pending.update(session=session, paths=paths, missing=missing)
                bpy.app.timers.register(_open_library_dialog, first_interval=0.01)   # the file browser is still closing
                return {"CANCELLED"}        # nothing done yet, no undo step
        return _import(self, context, session, paths)


def _convert_all(context, session, paths) -> list:
    """bundles of the files; a file that can't be converted is left out, the import reports it"""
    bundles = []
    wm = context.window_manager
    wm.progress_begin(0, len(paths))
    try:
        for i, path in enumerate(paths):
            try:
                bundles.append(session.bundle_of(path))
            except sources.SourceError:
                pass
            wm.progress_update(i + 1)
    finally:
        wm.progress_end()
    return bundles


def _import(op, context, session, paths) -> set:
    from ..utils.MaterialAssetsLibrary import library_batch
    if context.scene.tm_import.import_into_active:
        session.options.parent_collection = context.collection
    wm = context.window_manager
    wm.progress_begin(0, len(paths))
    try:
        with library_batch():          # library materials appended once for all files
            for i, path in enumerate(paths):
                session.import_file(path)
                wm.progress_update(i + 1)
    finally:
        wm.progress_end()

    results = session.results
    set_report(context.scene, results)
    ok = [r for r in results if r.ok]
    failed = [r for r in results if not r.ok]
    warnings = sum(len(r.warnings) for r in results)
    for r in results:
        for w in r.warnings:
            print(f"[Blendermania import] {r.source.name}: {w}")
        if r.error:
            print(f"[Blendermania import] ERROR {r.error}")

    if ok:
        bpy.ops.object.select_all(action="DESELECT")
        for r in ok:
            for obj in r.collection.all_objects:
                obj.select_set(True)

    msg = f"Imported {len(ok)} item(s)"
    if warnings:
        msg += f", {warnings} warning(s)"
    if failed:
        msg += f", {len(failed)} failed: " + "; ".join(r.error.splitlines()[0] for r in failed)
        op.report({"ERROR"} if not ok else {"WARNING"}, msg)
    else:
        op.report({"WARNING"} if warnings else {"INFO"}, msg + (" (see Import panel)" if warnings else ""))
    return {"FINISHED"} if ok else {"CANCELLED"}


# --------------------------------------------------------------------------------------------------------------------
# own materials / textures / sounds of the items: which asset library do they go to?
# --------------------------------------------------------------------------------------------------------------------
_pending: dict = {}             # the import that waits for the dialog: session, paths, missing (+ error, name of the last try)
_library_items: list = []       # keeps the enum strings alive


def _open_library_dialog():
    context = bpy.context
    window = context.window or context.window_manager.windows[0]
    with context.temp_override(window=window):
        bpy.ops.tm.import_item_assets("INVOKE_DEFAULT")


def _other_libraries() -> list[Path]:
    """.blend files of the asset libraries, without the open file"""
    blends = [Path(lib["path"]) / blend for lib in AL.scan_libraries() for blend in lib["blends"]]
    return [b for b in blends if not bpy.data.filepath or AL._norm(b) != AL._norm(bpy.data.filepath)]


def _get_library_items(_self, _context):
    _library_items[:] = [(str(b), b.stem if b.stem == b.parent.name else f"{b.parent.name} / {b.stem}", str(b))
                         for b in _other_libraries()] or [("NONE", "No asset library yet", "")]
    return _library_items


def _default_library_name(paths) -> str:
    """item name, for several items the name of their folder"""
    first = Path(paths[0])
    name = first.name.split(".")[0]
    if len(paths) > 1 and first.parent.name.lower() != "items":
        name = first.parent.name
    return re.sub(r"[^A-Za-z0-9 _\-.]", "_", name).lstrip(" _-.") or "Imported"


class TM_OT_ImportItemAssets(Operator):
    """Choose where the materials, textures and sounds of the items are created, then import the items"""
    bl_idname = "tm.import_item_assets"
    bl_label = "Import Item Assets"
    bl_options = {"INTERNAL", "UNDO"}

    target: EnumProperty(name="Create Assets In", options={"SKIP_SAVE"}, items=(
        ("NEW", "New Library", "Create an asset library for them"),
        ("EXISTING", "Existing Library", "Add them to an asset library. Textures and materials it already has are used "
                                         "again. The library should not be open in another Blender"),
        ("FILE", "This File", "Create them in the open .blend file"),
    ))
    library: EnumProperty(name="Library", items=_get_library_items, options={"SKIP_SAVE"})
    name: StringProperty(name="Name", options={"SKIP_SAVE"})
    location: EnumProperty(name="Location", items=(
        ("PROJECT", "Project", "Items/<project>/_Assets: shared with the project"),
        ("COMMON", "Common", "Items/_Blendermania/Assets: for all your files, not part of a project"),
    ), default="PROJECT", options={"SKIP_SAVE"})

    @property
    def in_project(self) -> bool:
        return self.location == "PROJECT" and AL.project_assets_root() is not None

    def invoke(self, context, event):
        if not _pending:
            return {"CANCELLED"}
        AL.scan_libraries(force=True)
        self.name = _pending.get("name") or _default_library_name(_pending["paths"])
        libraries = {str(b): b for b in _other_libraries()}
        last = context.scene.tm_import.asset_library
        known = last if last in libraries else next((p for p, b in libraries.items() if b.stem.lower() == self.name.lower()), "")
        if AL.is_declared():
            self.target = "FILE"            # the open file is an asset library itself
        elif known:
            self.target, self.library = "EXISTING", known
        return context.window_manager.invoke_props_dialog(self, width=400, title="Import Item Assets", confirm_text="Import")

    def cancel(self, context):
        _pending.clear()

    def draw(self, context):
        layout = self.layout
        missing = _pending.get("missing", [])
        textures = {name: exists for item in missing for name, exists in item.textures().items()}
        counts = ((sum(len(i.materials) for i in missing), "material"), (len(textures), "texture"),
                  (sum(len(i.sounds) for i in missing), "sound"))
        text = ", ".join(f"{n} {what}{'s' if n != 1 else ''}" for n, what in counts if n)
        layout.label(text=f"The import has its own assets: {text}", icon="ASSET_MANAGER")
        lost = [name for name, exists in textures.items() if not exists]
        if lost:
            more = f" and {len(lost) - 3} more" if len(lost) > 3 else ""
            layout.label(text=f"Texture files not found: {', '.join(lost[:3])}{more}", icon="ERROR")

        error = _pending.get("error")
        if error and not (self.target == "NEW" and AL.validate_new_name(self.name) == error):    # shown below the name
            col = layout.column(align=True)
            col.alert = True
            for i, line in enumerate(textwrap.wrap(error, 60)):
                col.label(text=line, icon="ERROR" if i == 0 else "BLANK1")

        layout.row().prop(self, "target", expand=True)
        if self.target == "NEW":
            layout.prop(self, "name")
            if AL.project_assets_root() is not None:
                layout.row().prop(self, "location", expand=True)
            error = AL.validate_new_name(self.name)
            row = layout.row()
            row.alert = bool(error)
            row.label(text=error or "/".join(AL.new_library_blend_path(self.name, self.in_project).parts[-5:]),
                      icon="ERROR" if error else "FILE_BLEND")
        elif self.target == "EXISTING":
            layout.prop(self, "library")
        elif not bpy.data.filepath:
            layout.label(text="Textures need a saved .blend, they stay empty", icon="ERROR")

    def execute(self, context):
        if not _pending:
            self.report({"ERROR"}, "Import the item again")
            return {"CANCELLED"}
        pending = dict(_pending)
        _pending.clear()
        session, paths = pending["session"], pending["paths"]
        if self.target != "FILE":
            wm = context.window_manager
            wm.progress_begin(0, 1)
            try:
                blend = self._library_blend()
                library_restore.restore(session, pending["missing"], blend)
            except (RuntimeError, OSError) as e:
                # ask again, the converted items are still there
                self.report({"WARNING"}, f"Nothing imported. {e}")
                _pending.update(pending, error=str(e), name=self.name)
                bpy.app.timers.register(_open_library_dialog, first_interval=0.01)
                return {"CANCELLED"}
            finally:
                wm.progress_end()
            context.scene.tm_import.asset_library = str(blend)
        else:
            library_restore.restore_bitmaps_here(session, pending["missing"])
        return _import(self, context, session, paths)

    def _library_blend(self) -> Path:
        if self.target == "EXISTING":
            if not os.path.isfile(self.library):
                raise RuntimeError("No asset library selected")
            return Path(self.library)
        if error := AL.validate_new_name(self.name):
            raise RuntimeError(error)
        blend, _library = AL.create_library(self.name, self.in_project)
        return blend


class TM_OT_ImportClearReport(Operator):
    bl_idname = "tm.import_clear_report"
    bl_label = "Clear Import Report"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        context.scene.tm_import.report.clear()
        return {"FINISHED"}


classes = (TM_OT_ImportItemFiles, TM_OT_ImportItemAssets, TM_OT_ImportClearReport)
