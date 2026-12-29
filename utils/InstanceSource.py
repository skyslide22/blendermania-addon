"""
Opening the source collection of a collection instance: meshes of an item that only exist inside collections it
instances are usually hidden (source collection excluded from the view layer or not in the scene at all), so their uvs
can't be shown or edited from the item.

SourceDialogMixin: operators working on such meshes ask first, open_sources() makes exactly these meshes visible and
remembers what it changed, close_sources() ("Back to <item>") puts it back and selects the instance again.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import bpy
from bpy.app.handlers import persistent

from .FunctionsV2 import get_active_item_collection, get_instanced_collections, is_collection_instance


@dataclass
class OpenedSources:
    """what open_sources changed. Names only: references don't survive an undo"""
    item: str
    instance: str = ""
    sources: list[str] = field(default_factory=list)
    layers: list[tuple[tuple[str, ...], bool, bool]] = field(default_factory=list)   # path, exclude, hide_viewport
    collections: list[str] = field(default_factory=list)          # hide_viewport was on
    objects: list[tuple[str, bool, bool]] = field(default_factory=list)              # name, hide_get, hide_viewport
    linked: list[str] = field(default_factory=list)               # were not in the scene
    workspace: str = ""
    views: list[tuple] = field(default_factory=list)              # 3d views moved to the meshes


_opened: OpenedSources | None = None


def opened() -> OpenedSources | None:
    if _opened is None or bpy.data.collections.get(_opened.item) is None:
        return None
    return _opened


# -----------------------------
# lookups
# -----------------------------
def is_available(obj: bpy.types.Object) -> bool:
    """can be selected and edited in the current view layer"""
    return bpy.context.view_layer.objects.get(obj.name) == obj and obj.visible_get()


def library_of(obj: bpy.types.Object) -> bpy.types.Library | None:
    """library the object or its mesh is linked from (its uvs can only be edited there)"""
    return obj.library or (obj.data.library if obj.data is not None else None)


def _contains(col: bpy.types.Collection, obj: bpy.types.Object) -> bool:
    return any(o == obj for o in col.all_objects)


def source_of(item: bpy.types.Collection, obj: bpy.types.Object) -> tuple[bpy.types.Collection, bpy.types.Object] | None:
    """(instanced collection holding obj, instance in the item it comes from); None for the item's own objects"""
    if _contains(item, obj):
        return None
    for instance in sorted((o for o in item.all_objects if is_collection_instance(o)), key=lambda o: o.name):
        for col in get_instanced_collections([instance]):
            if _contains(col, obj):
                return col, instance
    return None


def instance_count(col: bpy.types.Collection) -> int:
    return sum(1 for o in bpy.data.objects if o.type == "EMPTY" and o.instance_collection == col)


# -----------------------------
# layer collections
# -----------------------------
def _layer_tree(root) -> dict[tuple[str, ...], bpy.types.LayerCollection]:
    """path of collection names -> layer collection, parents first"""
    result = {}

    def walk(layer, path):
        for child in layer.children:
            child_path = path + (child.collection.name_full,)
            result[child_path] = child
            walk(child, child_path)

    walk(root, ())
    return result


def _path_to(tree: dict, obj: bpy.types.Object, prefer: bpy.types.Collection) -> tuple[str, ...] | None:
    """layer collection holding the object, preferably the one below the source collection"""
    holders = {c.name_full for c in obj.users_collection}
    paths = [p for p in tree if p[-1] in holders]
    return min(paths, key=lambda p: (prefer.name_full not in p, len(p)), default=None)


# -----------------------------
# open / close
# -----------------------------
def open_sources(context, item: bpy.types.Collection, objs: list[bpy.types.Object]) -> None:
    """make the meshes visible in the view layer; everything else stays as it is"""
    global _opened
    if opened() is not None:
        _restore(context)
    state = OpenedSources(item=item.name, workspace=context.window.workspace.name if context.window else "")
    root = context.view_layer.layer_collection
    before = {path: (layer.exclude, layer.hide_viewport) for path, layer in _layer_tree(root).items()}

    wanted: set[tuple[str, ...]] = set()
    for obj in objs:
        found = source_of(item, obj)
        if found is None:
            continue
        col, instance = found
        state.instance = state.instance or instance.name
        if col.name not in state.sources:
            state.sources.append(col.name)
        path = _path_to(_layer_tree(root), obj, col)
        if path is None:
            context.scene.collection.children.link(col)
            state.linked.append(col.name)
            path = _path_to(_layer_tree(root), obj, col)
        wanted.update(path[:i] for i in range(1, len(path) + 1))

    for path in sorted(wanted, key=len):
        layer = _layer_tree(root).get(path)
        layer.exclude = False
        layer.hide_viewport = False
        if layer.collection.hide_viewport:
            layer.collection.hide_viewport = False
            state.collections.append(layer.collection.name)
    # including a parent includes its children too: only the needed ones should show up
    for path, layer in _layer_tree(root).items():
        if path in before and path not in wanted and layer.exclude != before[path][0]:
            layer.exclude = before[path][0]
    state.layers = [(path, *before[path]) for path, layer in _layer_tree(root).items()
                    if path in before and (layer.exclude, layer.hide_viewport) != before[path]]

    context.view_layer.update()
    for obj in objs:
        if is_available(obj) or context.view_layer.objects.get(obj.name) != obj:
            continue
        state.objects.append((obj.name, obj.hide_get(), obj.hide_viewport))
        obj.hide_viewport = False
        obj.hide_set(False)
    context.view_layer.update()
    _opened = state


def _restore(context) -> None:
    """visibility as before open_sources (missing data is skipped: renamed, deleted or undone meanwhile)"""
    global _opened
    state, _opened = _opened, None
    if state is None:
        return
    for name, hidden, hide_viewport in state.objects:
        obj = context.view_layer.objects.get(name)
        if obj is not None:
            obj.hide_set(hidden)
            obj.hide_viewport = hide_viewport
    for name in state.collections:
        if (col := bpy.data.collections.get(name)) is not None:
            col.hide_viewport = True
    for name in state.linked:
        col = bpy.data.collections.get(name)
        if col is not None and context.scene.collection.children.get(name) == col:
            context.scene.collection.children.unlink(col)
    tree = _layer_tree(context.view_layer.layer_collection)
    for path, exclude, hide_viewport in state.layers:
        if path in tree:
            tree[path].exclude = exclude
            tree[path].hide_viewport = hide_viewport
    context.view_layer.update()


def close_sources(context) -> None:
    """back to the item: visibility, workspace and 3d views as before, the instance selected"""
    state = opened()
    if state is None:
        return
    if context.mode != "OBJECT" and context.view_layer.objects.active is not None:
        bpy.ops.object.mode_set(mode="OBJECT")
    for obj in list(context.view_layer.objects.selected):
        obj.select_set(False)
    _restore(context)
    instance = context.view_layer.objects.get(state.instance)
    if instance is not None and instance.visible_get():
        instance.select_set(True)
        context.view_layer.objects.active = instance
    _restore_views(state)
    workspace = bpy.data.workspaces.get(state.workspace)
    if workspace is not None and context.window is not None and context.window.workspace != workspace:
        context.window.workspace = workspace


# -----------------------------
# 3d views
# -----------------------------
def frame_selected(context) -> None:
    """move the 3d views to the selection, once a workspace switch of the running operator is done"""
    if bpy.app.background or context.window is None:
        return
    window_key = context.window.as_pointer()

    def frame():
        window = next((w for w in bpy.context.window_manager.windows if w.as_pointer() == window_key), None)
        state = opened()
        if window is None or state is None:
            return None
        for index, area in enumerate(window.screen.areas):
            region = next((r for r in area.regions if r.type == "WINDOW"), None)
            if area.type != "VIEW_3D" or region is None:
                continue
            view = area.spaces.active.region_3d
            key = (window.screen.name, index)
            if key not in {v[0] for v in state.views}:
                state.views.append((key, view.view_location.copy(), view.view_rotation.copy(), view.view_distance,
                                    view.view_perspective))
            with bpy.context.temp_override(window=window, area=area, region=region):
                if bpy.ops.view3d.view_selected.poll():
                    bpy.ops.view3d.view_selected()
        return None

    bpy.app.timers.register(frame, first_interval=0.1)


def _restore_views(state: OpenedSources) -> None:
    for (screen_name, index), location, rotation, distance, perspective in state.views:
        screen = bpy.data.screens.get(screen_name)
        if screen is None or index >= len(screen.areas) or screen.areas[index].type != "VIEW_3D":
            continue
        view = screen.areas[index].spaces.active.region_3d
        view.view_perspective = perspective
        view.view_location, view.view_rotation, view.view_distance = location, rotation, distance


# -----------------------------
# operators
# -----------------------------
class SourceDialogMixin:
    """for operators that need meshes of the active item visible: implement source_meshes(context) -> objects and
    run(context). Hidden meshes of instanced collections are opened after a question, linked ones in their own file."""

    def source_meshes(self, context) -> list[bpy.types.Object]:
        raise NotImplementedError

    def run(self, context) -> set[str]:
        raise NotImplementedError

    def _hidden_sources(self, context) -> tuple[bpy.types.Collection | None, list[bpy.types.Object]]:
        item = get_active_item_collection()
        if item is None:
            return None, []
        objs = dict.fromkeys(o for o in self.source_meshes(context) if o.type == "MESH" and not is_available(o))
        return item, [o for o in objs if source_of(item, o) is not None]

    def invoke(self, context, event):
        item, hidden = self._hidden_sources(context)
        if not hidden:
            return self.run(context)

        library = next((lib for o in hidden if (lib := library_of(o)) is not None), None)
        if library is not None:
            file_name = os.path.basename(bpy.path.abspath(library.filepath))
            self._lines = [f"The meshes are linked from {file_name}.", "Their lightmap can only be edited in that file."]
            return context.window_manager.invoke_props_dialog(self, width=380, title="Linked Collection",
                                                              confirm_text=f"Open {file_name}")
        found = [source_of(item, o) for o in hidden]
        self._lines = []
        for col in dict.fromkeys(col for col, _ in found):
            instance = next(i for c, i in found if c == col)
            count = instance_count(col)
            self._lines.append(f"The meshes are in the hidden collection '{col.name}',")
            self._lines.append(f"used by the collection instance '{instance.name}'.")
            if count > 1:
                self._lines.append(f"Changes apply to all {count} instances of it.")
        self._lines.append(f"'Back to {item.name}' in Lightmap Configuration hides it again.")
        return context.window_manager.invoke_props_dialog(self, width=380, title="Open Source Collection",
                                                          confirm_text="Open")

    def draw(self, context):
        col = self.layout.column(align=True)
        for line in getattr(self, "_lines", ()):
            col.label(text=line)

    def execute(self, context):
        item, hidden = self._hidden_sources(context)
        if not hidden:
            return self.run(context)
        library = next((lib for o in hidden if (lib := library_of(o)) is not None), None)
        if library is not None:
            from .maps.editing import open_blend
            path = os.path.normpath(bpy.path.abspath(library.filepath))
            if not os.path.isfile(path):
                self.report({"ERROR"}, f"File not found: {path}")
                return {"CANCELLED"}
            open_blend(path)
            self.report({"INFO"}, f"Opening {path}")
            return {"FINISHED"}
        if context.mode != "OBJECT" and context.view_layer.objects.active is not None:
            bpy.ops.object.mode_set(mode="OBJECT")
        open_sources(context, item, hidden)
        result = self.run(context)
        if "FINISHED" in result:
            frame_selected(context)
        else:
            close_sources(context)
        return result


class TM_OT_CloseInstanceSource(bpy.types.Operator):
    """Hide the source collection again and select the collection instance of the item"""
    bl_idname = "tm.close_instance_source"
    bl_label = "Back to Item"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        if opened() is None:
            return {"CANCELLED"}
        close_sources(context)
        return {"FINISHED"}


def draw_back_button(layout) -> None:
    state = opened()
    if state is None:
        return
    box = layout.box()
    box.label(text=f"Source of '{state.instance}': {', '.join(state.sources)}", icon="OUTLINER_OB_GROUP_INSTANCE")
    box.operator(TM_OT_CloseInstanceSource.bl_idname, text=f"Back to {state.item}", icon="LOOP_BACK")


@persistent
def _on_load(*_args) -> None:
    global _opened
    _opened = None


def register() -> None:
    if _on_load not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(_on_load)


def unregister() -> None:
    if _on_load in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_on_load)
