"""
UV Editor sidebar (Blendermania tab) "UV Layers": the BaseMaterial / LightMap layers of the selected meshes.

- Mismatch check: with several meshes in Edit Mode the UV editor shows each mesh's *active* layer, so editing the
  LightMap of one and the BaseMaterial of another goes unnoticed. The panel and the UV editor header warn when the
  active layer names differ, with a button that gives all of them the active object's layer.
- Switch: make BaseMaterial / LightMap the active layer of all selected meshes.
- Create: add the missing BaseMaterial / LightMap layers to all selected meshes (same rules as the export).
"""
import bpy
from bpy.props import StringProperty
from bpy.types import Operator, Panel

from .Constants import UV_LAYER_NAME_BASEMATERIAL, UV_LAYER_NAME_LIGHTMAP


def target_objects(context) -> list[bpy.types.Object]:
    """meshes the UV editor works on: the ones in Edit Mode, else the selected ones; one per mesh data"""
    objs = list(getattr(context, "objects_in_mode_unique_data", None) or []) if context.mode == "EDIT_MESH" else []
    if not objs:
        objs = [o for o in (getattr(context, "selected_objects", None) or []) if o.type == "MESH"]
        active = getattr(context, "active_object", None)
        if active is not None and active.type == "MESH" and active.select_get() and active in objs:
            objs.remove(active)
            objs.insert(0, active)
    seen, out = set(), []
    for o in objs:
        if o.type == "MESH" and o.data is not None and o.data.as_pointer() not in seen:
            seen.add(o.data.as_pointer())
            out.append(o)
    return out


def active_layer_name(obj) -> str:
    layer = obj.data.uv_layers.active
    return layer.name if layer is not None else ""


def layer_groups(objs) -> dict[str, list]:
    """{active uv layer name ("" = none): [objects]}"""
    groups: dict[str, list] = {}
    for o in objs:
        groups.setdefault(active_layer_name(o), []).append(o)
    return groups


def mismatch(context):
    """(groups, reference layer name) when the meshes in Edit Mode don't edit the same uv layer, else None"""
    if context.mode != "EDIT_MESH":
        return None
    objs = target_objects(context)
    if len(objs) < 2:
        return None
    groups = layer_groups(objs)
    if len(groups) < 2:
        return None
    active = getattr(context, "active_object", None)
    ref = active_layer_name(active) if active is not None and active.type == "MESH" else ""
    if not ref:
        ref = max(groups, key=lambda k: (k != "", len(groups[k])))
    return groups, ref


def _redraw(context):
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type in {"IMAGE_EDITOR", "VIEW_3D", "PROPERTIES"}:
                area.tag_redraw()


def needs_layers(obj) -> tuple[bool, bool]:
    """(needs BaseMaterial, needs LightMap) with the export's naming rules (utils/ItemsExportV2._fix_uv_layers_name)"""
    names = [uv.name for uv in obj.data.uv_layers]
    has_bm = any(n == UV_LAYER_NAME_BASEMATERIAL or n.lower().startswith(("base", "bm", "uvmap")) for n in names)
    has_lm = any(n == UV_LAYER_NAME_LIGHTMAP or n.lower().startswith(("light", "lm")) for n in names)
    if not has_lm and _skip_lightmap(obj, len(names) + (0 if has_bm else 1)):
        has_lm = True
    return not has_bm, not has_lm


def _skip_lightmap(obj, layer_count: int) -> bool:
    """tree meshes: maps are positional, leaf cards get no lightmap and an added map must not push data maps away"""
    from .FunctionsV2 import get_object_tree_model
    from ..properties.AssetProperties import is_leaf_mesh
    return get_object_tree_model(obj) is not None and (is_leaf_mesh(obj) or layer_count > 1)


def ensure_base_and_lightmap(obj) -> list[str]:
    """rename short names (base/bm/UVMap -> BaseMaterial, light/lm -> LightMap) and add the missing layers;
    returns the names of the added layers. Works in Edit Mode too."""
    uvs = obj.data.uv_layers
    has_bm = has_lm = False
    for uv in uvs:
        low = uv.name.lower()
        if uv.name != UV_LAYER_NAME_BASEMATERIAL and low.startswith(("base", "bm")) and not has_bm:
            uv.name = UV_LAYER_NAME_BASEMATERIAL
        elif uv.name != UV_LAYER_NAME_LIGHTMAP and low.startswith(("light", "lm")) and not has_lm:
            uv.name = UV_LAYER_NAME_LIGHTMAP
        if uv.name == UV_LAYER_NAME_BASEMATERIAL:
            has_bm = True
        elif uv.name == UV_LAYER_NAME_LIGHTMAP:
            has_lm = True
        if uv.name.startswith("UVMap") and not has_bm:
            uv.name = UV_LAYER_NAME_BASEMATERIAL
            has_bm = True
    added = []
    if not has_bm:
        uvs.new(name=UV_LAYER_NAME_BASEMATERIAL, do_init=True)
        added.append(UV_LAYER_NAME_BASEMATERIAL)
    if not has_lm and not _skip_lightmap(obj, len(uvs)):
        uvs.new(name=UV_LAYER_NAME_LIGHTMAP, do_init=True)
        added.append(UV_LAYER_NAME_LIGHTMAP)
    return added


def _editable(obj) -> bool:
    return obj.library is None and obj.data.library is None


# ---------- operators ----------
class TM_OT_UvSetActiveLayer(Operator):
    bl_idname = "tm.uv_set_active_layer"
    bl_label = "Switch UV Layer"
    bl_description = ("Make this the active UV layer of all selected meshes (all meshes in Edit Mode), so the UV "
                      "editor shows and edits the same layer for each of them")
    bl_options = {"REGISTER", "UNDO"}

    layer: StringProperty(name="Layer", default=UV_LAYER_NAME_BASEMATERIAL)

    @classmethod
    def poll(cls, context):
        return bool(target_objects(context))

    def execute(self, context):
        switched, missing = 0, []
        for o in target_objects(context):
            layer = o.data.uv_layers.get(self.layer)
            if layer is None:
                missing.append(o.name)
                continue
            if o.data.uv_layers.active != layer:
                o.data.uv_layers.active = layer
                switched += 1
        _redraw(context)
        if missing:
            self.report({"WARNING"}, f"No '{self.layer}' layer on {len(missing)} mesh(es): {', '.join(missing[:5])}"
                                     + (" ..." if len(missing) > 5 else "") + ". Use 'Add BaseMaterial + LightMap'")
        else:
            self.report({"INFO"}, f"'{self.layer}' active on all meshes ({switched} switched)")
        return {"FINISHED"}


class TM_OT_UvCreateLayers(Operator):
    bl_idname = "tm.uv_create_layers"
    bl_label = "Add BaseMaterial + LightMap"
    bl_description = ("Add the missing BaseMaterial and LightMap UV layers to all selected meshes and rename short "
                      "names (base/bm/UVMap, light/lm), like the export does. Leaf cards of trees get no LightMap")
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return any(_editable(o) for o in target_objects(context))

    def execute(self, context):
        changed, skipped = 0, 0
        for o in target_objects(context):
            if not _editable(o):
                skipped += 1
                continue
            before = [uv.name for uv in o.data.uv_layers]
            ensure_base_and_lightmap(o)
            if [uv.name for uv in o.data.uv_layers] != before:
                changed += 1
        _redraw(context)
        msg = f"UV layers added/renamed on {changed} mesh(es)"
        if skipped:
            msg += f", {skipped} linked mesh(es) skipped"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


# ---------- UI ----------
def draw_header_warning(layout, context) -> None:
    """UV editor header: alert button while the meshes in Edit Mode edit different uv layers"""
    found = mismatch(context)
    if found is None:
        return
    _groups, ref = found
    row = layout.row(align=True)
    row.alert = True
    op = row.operator(TM_OT_UvSetActiveLayer.bl_idname, text="UV layers differ", icon="ERROR")
    op.layer = ref


class TM_PT_UvLayers(Panel):
    bl_label = "UV Layers"
    bl_idname = "TM_PT_UvLayers"
    bl_space_type = "IMAGE_EDITOR"
    bl_region_type = "UI"
    bl_category = "Blendermania"

    def draw(self, context):
        layout = self.layout
        objs = target_objects(context)
        if not objs:
            layout.label(text="Select mesh objects", icon="INFO")
            return

        found = mismatch(context)
        if found is not None:
            groups, _ref = found
            box = layout.box()
            col = box.column(align=True)
            col.alert = True
            col.label(text="Meshes edit different UV layers!", icon="ERROR")
            for name, members in sorted(groups.items(), key=lambda kv: -len(kv[1])):
                names = ", ".join(o.name for o in members[:3]) + (f" +{len(members) - 3}" if len(members) > 3 else "")
                col.label(text=f"{name or '(no layer)'}: {names}", icon="GROUP_UVS")

        groups = layer_groups(objs)
        col = layout.column(align=True)
        col.label(text=f"Active layer ({len(objs)} mesh{'es' if len(objs) != 1 else ''}):")
        row = col.row(align=True)
        for name, icon in ((UV_LAYER_NAME_BASEMATERIAL, "MATERIAL"), (UV_LAYER_NAME_LIGHTMAP, "LIGHT_SUN")):
            all_on = len(groups) == 1 and name in groups
            row.operator(TM_OT_UvSetActiveLayer.bl_idname, text=name, icon=icon, depress=all_on).layer = name

        need_bm = need_lm = 0
        for o in objs:
            bm, lm = needs_layers(o)
            need_bm += bm
            need_lm += lm
        col = layout.column(align=True)
        if need_bm or need_lm:
            parts = ([f"{need_bm} without BaseMaterial"] if need_bm else []) + \
                    ([f"{need_lm} without LightMap"] if need_lm else [])
            col.label(text=", ".join(parts), icon="INFO")
        col.operator(TM_OT_UvCreateLayers.bl_idname, icon="ADD")


classes = (TM_OT_UvSetActiveLayer, TM_OT_UvCreateLayers, TM_PT_UvLayers)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
