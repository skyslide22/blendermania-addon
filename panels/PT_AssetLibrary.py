import textwrap

import bpy
from bpy.types import Panel
from ..ui.drawers.bitmap import draw_bitmap
from ..properties.AssetProperties import ASSET_TYPES
from ..operators.OT_AssetLibrary import TM_OT_CreateMaterialAsset, TM_OT_ExportAssetLibrary, TM_OT_RemoveMaterialAsset, TM_OT_RenameMaterialAsset, TM_OT_ImportImage, TM_OT_CopyAssetErrors, TM_OT_OpenLibraryFolder

from ..utils.AssetLibraryFunctions import active_asset, all_assets, asset_image, is_reference_record, gbx_rel_path
from ..utils.AssetLibraryImporter import last_errors
from ..ui.widgets.progress import draw_task_status, get_state, is_running
from ..ui.widgets.asset_picker import draw_asset_field
from ..ui.drawers.custom_material import draw_custom_material, draw_texture_set


def _wrapped_labels(layout, text, width=48):
    for line in text.splitlines() or [""]:
        for chunk in textwrap.wrap(line, width) or [""]:
            layout.label(text=chunk)


def draw_errors(layout, context):
    """Per-asset error list of the last export; hidden once the result is cleared or a run is active."""
    state = get_state(TM_OT_ExportAssetLibrary.bl_idname)
    if state.running or not state.message or not last_errors:
        return

    box = layout.box()
    row = box.row()
    row.label(text="Errors", icon="ERROR")
    row.operator(TM_OT_CopyAssetErrors.bl_idname, text="", icon="COPYDOWN")
    for name, message in last_errors:
        col = box.column(align=True)
        col.label(text=name, icon="MATERIAL")
        _wrapped_labels(col, message)

class GBXPanelBase:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "TM Asset"

    @classmethod
    def poll(cls, context):
        # the whole tab only exists in files declared as asset library (Blendermania > Asset Library)
        from ..utils.AssetLibraries import is_declared
        return is_declared()



class TM_PT_AssetLibrary_Main(GBXPanelBase, Panel):
    bl_idname = "TM_PT_AssetLibrary_Main"
    bl_label = "TM Assets Library"

    def draw_header_preset(self, context):
        from .LibraryInstallUI import draw_info_button
        draw_info_button(self.layout, "TM Assets Library", (
            "Create and export your own Bitmap / Image / Texture Set assets",
            "",
            "IMPORTANT: assets are referenced by items via their exported files,",
            "-> the .blend with your assets must be saved INSIDE the Trackmania Items folder",
            "----> e.g. Items/_Blendermania/Assets/MyAssets/MyAssets.blend",
            "-> export them (Export > Export All) before exporting items that use them",
            "-> link (don't append) them into your item .blend files via the Asset Browser",
            "-> maps using such items need EmbedItems (github.com/AchimBunke/EmbedItems),",
            "----> the editor embeds only the item, not the textures it uses",
            "",
            "Internal Game Assets: game textures + custom materials ready to link (no embedding in custom materials),",
            "-> installed in Blendermania > Asset Library",
            "",
            "This tab is shown because the file is declared as asset library",
            "-> Blendermania > Asset Library > This File",
        ))

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        layout.operator(TM_OT_OpenLibraryFolder.bl_idname, icon="FILE_FOLDER")

        box = layout.box()
        box.label(text="Settings")
        box.prop(scene, "tm_asset_copy_images")


class TM_PT_AssetLibrary_Create(GBXPanelBase, Panel):
    """own assets of this .blend: create, pick the active one, remove"""
    bl_idname = "TM_PT_AssetLibrary_Create"
    bl_label = "Create Asset"

    def draw_header(self, context):
        self.layout.label(icon="ADD")

    def draw(self, context):
        from .LibraryInstallUI import draw_custom_assets_location_warning
        layout = self.layout
        scene = context.scene

        draw_custom_assets_location_warning(layout)

        col = layout.column(align=True)
        col.prop(scene, "tm_new_asset_name", text="Name")
        # operator props are editable via the redo panel; expose type quickly:
        grid = col.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        grid.scale_y = 1.3
        for ident, label, _ in ASSET_TYPES:
            o = grid.operator(TM_OT_CreateMaterialAsset.bl_idname, text=label)
            o.asset_type = ident
            o.asset_name = scene.tm_new_asset_name

        layout.separator()
        row = layout.row(align=True)
        row.prop(scene, "tm_active_material", text="Active")
        row.operator(TM_OT_RemoveMaterialAsset.bl_idname, text="", icon="TRASH")


def draw_common(layout, mat):
    props = mat.tm_asset_properties
   

    row = layout.row(align=True)
    row.label(text=mat.name, icon="MATERIAL")
    row.operator(TM_OT_RenameMaterialAsset.bl_idname, text="", icon="GREASEPENCIL")

    if mat.library:
        layout.label(text="Linked (read-only)", icon="LINKED")
    col = layout.column()
    col.enabled = mat.library is None
    if props.asset_type == "BITMAP":
        from ..ui.widgets.asset_picker import draw_asset_field
        draw_asset_field(col, props, "image_asset", "IMAGE", text="Image Asset", icon="IMAGE_DATA")
    row = col.row(align=True)
    row.enabled = False
    img = asset_image(props)
    if props.asset_type == "BITMAP" and props.image_asset is not None:
        if img is None:
            row.label(text=f"'{props.image_asset.name}' has no image", icon="ERROR")
        else:
            row.label(text=f"{img.name} (from Image asset)", icon="LINKED")
    elif img:
        if is_reference_record(img):  # shared original (e.g. internal game assets), not a copy in this library
            row.label(text=f"{img.name} (shared, not copied)", icon="LINKED")
        else:
            row.label(text=img.name, icon="IMAGE_DATA")
    else:
        row.label(text="No image assigned", icon="ERROR")

    col.operator(TM_OT_ImportImage.bl_idname, icon="IMPORT")
    draw_target(col, mat)
    #col.prop(props, "game_path")


def asset_target(mat) -> str:
    """library-relative file the asset stands for: the written gbx (bitmap) or the image file (image)"""
    props = mat.tm_asset_properties
    if props.asset_type == "IMAGE":
        img = props.image
        if img is None:
            return ""
        rel = img.tm_image_asset.rel_path
        return rel or bpy.path.abspath(img.filepath, library=img.library)
    try:
        return gbx_rel_path(mat)
    except ValueError as e:
        return str(e)


def draw_target(layout, mat) -> None:
    """read-only for now (renaming the asset updates a derived bitmap target)"""
    row = layout.row(align=True)
    split = row.split(factor=0.25, align=True)
    split.label(text="Target")
    target = asset_target(mat)
    sub = split.row(align=True)
    sub.enabled = False
    sub.label(text=target or "-", icon="FILE")
    if mat.tm_asset_properties.exported_path:
        row.label(text="", icon="CHECKMARK")

class AssetLibrary_TypePanel(GBXPanelBase):
    asset_type = None
    
    @classmethod
    def poll(cls, context):
        if not super().poll(context):
            return False
        mat = active_asset(context)
        return mat is not None and mat.tm_asset_properties.asset_type == cls.asset_type

    def draw(self, context):
        mat = active_asset(context)
        draw_common(self.layout, mat)
        self.draw_type(self.layout, mat.tm_asset_properties)

    def draw_type(self, layout, props):
        pass



class TM_PT_AssetLibrary_Bitmap(AssetLibrary_TypePanel, Panel):
    bl_idname = "TM_PT_AssetLibrary_Bitmap"
    bl_label = "Bitmap"
    asset_type = "BITMAP"

    def draw_type(self, layout, props):
        from ..utils.AssetEditStaging import edit_target, draw_update_button
        mat = props.id_data
        layout.label(text="Bitmap Settings")
        col = layout.column()
        col.enabled = mat.library is None
        draw_bitmap(col, edit_target(mat, "BITMAP"))
        draw_update_button(layout, mat, "BITMAP")

            

class TM_PT_AssetLibrary_Image(AssetLibrary_TypePanel, Panel):
    bl_idname = "TM_PT_AssetLibrary_Image"
    bl_label = "Image"
    asset_type = "IMAGE"

    def draw_type(self, layout, props):
        layout.label(text="Image Settings")
        from ..utils.ItemConfigBuilder import image_game_path
        mat = props.id_data
        if props.game_path or mat.library is None:
            layout.prop(props, "game_path")
        derived = image_game_path(mat)
        if derived and not props.game_path:
            row = layout.row()
            row.enabled = False
            row.label(text=f"Game path: {derived}", icon="WORLD")
        if derived:
            layout.label(text="Custom materials use the game texture (not shipped)", icon="INFO")



def _draw_container_header(layout, mat):
    """name + rename of a container asset (texture set / custom material); returns the editable column"""
    row = layout.row(align=True)
    row.label(text=mat.name, icon="MATERIAL")
    row.operator(TM_OT_RenameMaterialAsset.bl_idname, text="", icon="GREASEPENCIL")
    if mat.library:
        layout.label(text="Linked (read-only)", icon="LINKED")
    col = layout.column()
    col.enabled = mat.library is None
    return col


class TM_PT_AssetLibrary_TextureSet(AssetLibrary_TypePanel, Panel):
    bl_idname = "TM_PT_AssetLibrary_TextureSet"
    bl_label = "TextureSet"
    asset_type = "TEXTURESET"

    def draw(self, context):
        from ..utils.AssetEditStaging import edit_target, draw_update_button
        mat = active_asset(context)
        draw_texture_set(_draw_container_header(self.layout, mat), edit_target(mat, "TEXTURESET"))
        draw_update_button(self.layout, mat, "TEXTURESET")


class TM_PT_AssetLibrary_CustomMaterial(AssetLibrary_TypePanel, Panel):
    bl_idname = "TM_PT_AssetLibrary_CustomMaterial"
    bl_label = "Custom Material"
    asset_type = "CUSTOMMATERIAL"

    def draw(self, context):
        from ..utils.AssetEditStaging import edit_target, draw_update_button
        mat = active_asset(context)
        draw_custom_material(_draw_container_header(self.layout, mat), edit_target(mat, "CUSTOMMATERIAL"))
        draw_update_button(self.layout, mat, "CUSTOMMATERIAL")


class TM_PT_AssetLibrary_LightAnimation(AssetLibrary_TypePanel, Panel):
    bl_idname = "TM_PT_AssetLibrary_LightAnimation"
    bl_label = "Light Animation"
    asset_type = "LIGHTANIM"

    def draw(self, context):
        from ..utils.LightAnimations import get_ramp_node, strip_rel_path
        mat = active_asset(context)
        col = _draw_container_header(self.layout, mat)
        node = get_ramp_node(mat)
        if node is None:
            col.label(text="No color ramp", icon="ERROR")
        else:
            col.label(text="One loop, left to right (the light's period sets its length)", icon="TIME")
            col.template_color_ramp(node, "color_ramp", expand=True)
        # baked by every item export that uses it
        row = self.layout.row(align=True)
        split = row.split(factor=0.25, align=True)
        split.label(text="Target")
        sub = split.row(align=True)
        sub.enabled = False
        try:
            sub.label(text=strip_rel_path(mat), icon="FILE")
        except ValueError as e:
            sub.label(text=str(e), icon="ERROR")


class TM_PT_AssetLibrary_Sound(AssetLibrary_TypePanel, Panel):
    bl_idname = "TM_PT_AssetLibrary_Sound"
    bl_label = "Sound"
    asset_type = "SOUND"

    def draw(self, context):
        from ..operators.OT_AssetLibrary import TM_OT_ImportAudio, TM_OT_ImportGameSound, TM_OT_PlaySoundAsset
        from ..utils import SoundAssets
        mat = active_asset(context)
        props = mat.tm_asset_properties
        s = props.sound
        col = _draw_container_header(self.layout, mat)

        # source
        box = col.box()
        src = None
        try:
            src = SoundAssets.sound_source_file(mat)
        except RuntimeError as e:
            box.label(text=str(e), icon="ERROR")
        if s.game_sound:
            from pathlib import Path
            box.label(text=f"Sound file: {Path(s.game_sound).name}", icon="WORLD")
            sub = box.column(align=True)
            sub.enabled = False
            sub.label(text=str(Path(s.game_sound).parent).replace("\\", "/"))
            files = SoundAssets.game_sound_audio(s.game_sound, mat)
            if len(files) > 1:
                sub.label(text=f"{len(files)} audio files, one per play (Play: the 1st)")
            elif not files:
                box.label(text="Its audio files are missing", icon="ERROR")
            box.label(text="Used as it is (its own volume and distance)", icon="INFO")
        elif s.audio is not None:
            rec = s.audio.tm_sound_asset
            box.label(text=rec.rel_path, icon="SOUND")
            row = box.row()
            row.enabled = False
            fmt = SoundAssets.describe_format(src) if src is not None and src.is_file() else "file missing"
            length = SoundAssets.audio_length(src) if src is not None and src.is_file() else 0.0
            row.label(text=f"{fmt}, {length:.2f} s" + (f" (converted from {rec.original_name})" if rec.converted else ""))
            if src is not None and src.is_file() and not SoundAssets.is_game_ready(src):
                box.label(text="Not game-ready: import it again to convert", icon="ERROR")
        else:
            box.label(text="No audio assigned", icon="ERROR")
        stereo = SoundAssets.stereo_files(mat)
        if stereo:
            warn = box.column(align=True)
            warn.alert = True
            warn.label(text=f"{stereo[0].name} is stereo: silent as 3D sound", icon="ERROR")
            warn.label(text="Import it again (converts to mono) or use Mode 2D")
        row = box.row(align=True)
        row.operator(TM_OT_ImportAudio.bl_idname, icon="IMPORT")
        row.operator(TM_OT_ImportGameSound.bl_idname, icon="WORLD")
        playing = SoundAssets.is_playing(("asset", mat.name_full))
        box.operator(TM_OT_PlaySoundAsset.bl_idname, text="Stop" if playing else "Play",
                     icon="PAUSE" if playing else "PLAY")

        # variations (more audio files -> multi sound)
        if not s.game_sound:
            vbox = col.box()
            head = vbox.row()
            head.label(text=f"Variations ({len(s.variations)})" if s.variations else "Variations", icon="MOD_NOISE")
            head.operator("tm.add_sound_variation", text="", icon="ADD")
            for i, v in enumerate(s.variations):
                row = vbox.row(align=True)
                f = SoundAssets.resolve_sound_file(v.audio) if v.audio is not None else None
                ok = f is not None and f.is_file()
                row.label(text=v.audio.tm_sound_asset.rel_path if v.audio else "(missing)",
                          icon="SOUND" if ok else "ERROR")
                row.operator("tm.remove_sound_variation", text="", icon="X").index = i
            if s.variations:
                sub = vbox.column()
                sub.use_property_split = True
                sub.use_property_decorate = False
                sub.prop(s, "pick")
                sub.prop(s, "avoid_repeats")
            sub = vbox.column(align=True)
            sub.use_property_split = True
            sub.use_property_decorate = False
            sub.prop(s, "pitch_variance")
            sub.prop(s, "volume_variance")

        # settings (written into the .Sound.Gbx)
        if not s.game_sound:
            sub = col.column()
            sub.use_property_split = True
            sub.use_property_decorate = False
            sub.prop(s, "mode")
            sub.prop(s, "volume_db", text="Volume (dB)")
            sub.prop(s, "pitch")
            sub.prop(s, "looping")
            fades = sub.column(align=True)
            fades.prop(s, "fade_in")
            fades.prop(s, "fade_out")
            if s.mode != "Direct":
                sub.prop(s, "ref_distance")
                row = sub.row(heading="Max Distance")
                row.prop(s, "use_max_distance", text="")
                r = row.row()
                r.active = s.use_max_distance
                r.prop(s, "max_distance", text="")
                sub.prop(s, "rolloff")
                sub.prop(s, "doppler")
        draw_target(self.layout, mat)


class TM_PT_AssetLibraryExport(GBXPanelBase, Panel):
    bl_idname = "TM_PT_AssetLibraryExport"
    bl_label = "Export"

    def draw(self, context):
        from .LibraryInstallUI import draw_custom_assets_location_warning
        layout = self.layout
        draw_custom_assets_location_warning(layout)
        layout.label(text=f"{len(all_assets())} asset(s) in this file")

        op = layout.operator(TM_OT_ExportAssetLibrary.bl_idname, text="Export Active", icon="EXPORT")
        op.only_active = True
        op = layout.operator(TM_OT_ExportAssetLibrary.bl_idname, text="Export All", icon="EXPORT")
        op.only_active = False

        draw_task_status(layout, TM_OT_ExportAssetLibrary.bl_idname)
        draw_errors(layout, context)





classes = (
    TM_PT_AssetLibrary_Main,
    TM_PT_AssetLibrary_Create,
    TM_PT_AssetLibrary_Bitmap,
    TM_PT_AssetLibrary_Image,
    TM_PT_AssetLibrary_TextureSet,
    TM_PT_AssetLibrary_CustomMaterial,
    TM_PT_AssetLibrary_LightAnimation,
    TM_PT_AssetLibrary_Sound,
    TM_PT_AssetLibraryExport,
)

def register():
    for cls in classes:
        bpy.utils.register_class(cls)

def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)