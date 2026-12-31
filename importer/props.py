"""Import panel settings (Scene.tm_import) and the report of the last import (shown in the panel)."""
from __future__ import annotations

import bpy
from bpy.props import BoolProperty, CollectionProperty, IntProperty, PointerProperty, StringProperty


class TM_ImportReportLine(bpy.types.PropertyGroup):
    text: StringProperty()
    level: StringProperty(default="INFO")   # INFO | WARNING | ERROR


class TM_ImportProperties(bpy.types.PropertyGroup):
    use_library_shaders: BoolProperty(
        name="Use Library Shaders", default=True,
        description="Link materials copy the shader of the TM2020 Material Assets Library (if installed), "
                    "like the material panel does")
    reuse_materials: BoolProperty(
        name="Reconnect Materials", default=True,
        description="Use materials of this file (local or linked) that export identically (link, color, ids, "
                    "textures) instead of creating new ones")
    import_into_active: BoolProperty(
        name="Into Active Collection", default=False,
        description="Create the item collections inside the active collection instead of the scene collection")
    output_dir: StringProperty(
        name="Converted Files", default="",
        description="Where Item.Gbx files are converted to .glb + .json. Empty: temporary folder of this session")
    asset_library: StringProperty(options={"HIDDEN"})       # .blend the last import put its assets into
    show_report: BoolProperty(name="Show Report", default=True)
    report: CollectionProperty(type=TM_ImportReportLine)
    report_index: IntProperty()


classes = (TM_ImportReportLine, TM_ImportProperties)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.tm_import = PointerProperty(type=TM_ImportProperties)


def unregister():
    del bpy.types.Scene.tm_import
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


def set_report(scene, results) -> None:
    report = scene.tm_import.report
    report.clear()
    for res in results:
        line = report.add()
        if res.error:
            line.text, line.level = res.error, "ERROR"
            continue
        line.text = f"{res.collection.name}" + (" (already imported)" if res.reused else "")
        line.level = "INFO"
        for n in res.notes:
            sub = report.add()
            sub.text, sub.level = n, "NOTE"
        for w in res.warnings:
            sub = report.add()
            sub.text, sub.level = w, "WARNING"
