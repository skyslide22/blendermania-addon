"""Rows of the export results (Standard and Legacy export panel)."""


def draw_exported_item_name(layout, item) -> None:
    """name of a converted item, a click selects its collection and shows it in the Outliner"""
    row = layout.row()
    row.alignment = "LEFT"
    row.operator("view3d.tm_show_exported_item", text=item.name, emboss=False).collection_name = item.name_raw
