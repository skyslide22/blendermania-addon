import bpy
from bpy.props import BoolProperty, CollectionProperty, StringProperty
from bpy.types import Operator, OperatorFileListElement

from ..importer import sources
from ..importer.props import set_report
from ..importer.session import ImportOptions, ImportSession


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

    def invoke(self, context, event):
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
        import os
        names = [f.name for f in self.files if f.name]
        if names and self.directory:
            return [os.path.join(self.directory, n) for n in names]
        return [self.filepath] if self.filepath else []

    def execute(self, context):
        paths = self._paths()
        if not paths:
            self.report({"ERROR"}, "No file selected")
            return {"CANCELLED"}

        props = context.scene.tm_import
        options = ImportOptions(
            use_library_shaders=props.use_library_shaders,
            reuse_materials=props.reuse_materials,
            parent_collection=context.collection if props.import_into_active else None,
            source=sources.SourceOptions(
                config_path=self.config_path if len(paths) == 1 else "",
                output_dir=props.output_dir,
            ),
        )
        from ..utils.MaterialAssetsLibrary import library_batch
        session = ImportSession(options)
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
            self.report({"ERROR"} if not ok else {"WARNING"}, msg)
        else:
            self.report({"WARNING"} if warnings else {"INFO"}, msg + (" (see Import panel)" if warnings else ""))
        return {"FINISHED"} if ok else {"CANCELLED"}


class TM_OT_ImportClearReport(Operator):
    bl_idname = "tm.import_clear_report"
    bl_label = "Clear Import Report"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        context.scene.tm_import.report.clear()
        return {"FINISHED"}


classes = (TM_OT_ImportItemFiles, TM_OT_ImportClearReport)
