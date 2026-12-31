from pathlib import Path

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ImportHelper

from ..utils.AssetLibraryFunctions import (
    DEFAULT_REL_BITMAP_DIR,
    GBX_EXT,
    active_asset,
    all_assets,
    assign_image,
    blend_dir,
    collect_export_data,
    gbx_rel_path,
    get_preview_object,
    import_image_file,
    is_reference_record,
    remove_asset_data,
    resolve_abs,
    spawn_preview_plane,
    sync_all_catalogs,
    sync_preview,
)
from ..utils.LastFolders import StartFolderMixin
from ..properties.AssetProperties import ASSET_TYPES
from ..utils.AssetLibraryImporter import make_jobs, convert_assets_steps, convert_assets_steps_batched, apply_results, last_errors
from ..ui.widgets.progress import ProgressTaskMixin
from ..properties.PropertyIdentifiers import AssetProp


def _default_bitmap_path(name):
    return f"{DEFAULT_REL_BITMAP_DIR}/{name}{GBX_EXT['BITMAP']}"


class TM_OT_CreateMaterialAsset(Operator):
    bl_idname = "tm.create_material_asset"
    bl_label = "Create Asset"
    bl_description = "Create a material for this asset type and spawn a preview plane"
    bl_options = {"REGISTER", "UNDO"}

    asset_name: StringProperty(name="Name", default="NewAsset")
    asset_type: EnumProperty(name="Type", items=ASSET_TYPES, default="BITMAP")
    mark_as_asset: BoolProperty(name="Mark as Blender Asset", default=True)

    def execute(self, context):
        mat = bpy.data.materials.new(self.asset_name)

        props = mat.tm_asset_properties
        props.is_asset = True
        props.asset_type = self.asset_type
        if self.asset_type == "TEXTURESET":
            props.texture_set.veget_material_kind = "BARK"   # explicit: unset ones are migrated by the old rule
        sync_preview(mat)       # after the type is set, so the preview matches it
        if self.asset_type == "LIGHTANIM":
            from ..utils.LightAnimations import apply_template, read_template
            apply_template(mat, read_template("BUILTIN|Blink") or {"Interpolation": "CONSTANT", "Stops": [[0, "ffffff"], [0.5, "000000"]]})

        # type-dependent defaults -----------------------------------------
        if self.asset_type == "BITMAP":
            setattr(props, AssetProp.RELATIVE_PATH, _default_bitmap_path(mat.name))
        # IMAGE: no stored path. The dds location comes from the image record
        # (props.image.tm_image_asset.rel_path); an empty relative_path means "derived".
        # ---------------------------------------------------------------

        if self.mark_as_asset:
            mat.asset_mark()
            mat.asset_generate_preview()

        spawn_preview_plane(context, mat)

        context.scene.tm_active_material = mat
        self.report({"INFO"}, f"Created {self.asset_type} asset '{mat.name}'")
        return {"FINISHED"}


class TM_OT_RenameMaterialAsset(Operator):
    bl_idname = "tm.rename_material_asset"
    bl_label = "Rename Asset"
    bl_options = {"REGISTER", "UNDO"}

    new_name: StringProperty(name="Name")

    @classmethod
    def poll(cls, context):
        mat = active_asset(context)
        return mat is not None and mat.library is None

    def invoke(self, context, event):
        self.new_name = active_asset(context).name
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        mat = active_asset(context)
        props = mat.tm_asset_properties
        old = mat.name
        obj = get_preview_object(mat)

        mat.name = self.new_name
        new = mat.name  # may differ if the name was taken

        # keep the default target path in sync, but don't touch custom paths
        if props.asset_type == "BITMAP" and props.relative_path == _default_bitmap_path(old):
            props.relative_path = _default_bitmap_path(new)

        # the image record is NOT renamed: it is shared and identified by its hash

        if obj:
            obj["gbx_preview_for"] = new
            obj.name = f"Preview_{new}"
            if obj.data:
                obj.data.name = f"{new}_mesh"
        return {"FINISHED"}


class TM_OT_RemoveMaterialAsset(Operator):
    bl_idname = "tm.remove_material_asset"
    bl_label = "Remove Asset"
    bl_options = {"REGISTER", "UNDO"}

    delete_files: BoolProperty(
        name="Also delete files",
        description="Delete this asset's gbx next to the .blend, and image files in the "
                    "store that no other asset uses anymore",
        default=False,
    )

    @classmethod
    def poll(cls, context):
        mat = active_asset(context)
        return mat is not None and mat.library is None   # linked data can't be removed

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)   # confirm + option

    def execute(self, context):
        mat = active_asset(context)
        name = mat.name

        # resolve the gbx path BEFORE the material is gone
        gbx_file = None
        if self.delete_files and bpy.data.filepath:
            try:
                gbx_file = blend_dir(mat) / gbx_rel_path(mat)
            except (RuntimeError, ValueError):
                gbx_file = None

        context.scene.tm_active_material = None
        purged = remove_asset_data(mat, delete_files=self.delete_files)

        if gbx_file is not None and gbx_file.is_file():
            gbx_file.unlink()

        self.report({"INFO"}, f"Removed asset '{name}' ({purged} unused image(s) purged)")
        return {"FINISHED"}


class TM_OT_ImportImage(Operator, StartFolderMixin, ImportHelper):
    bl_idname = "tm.import_image"
    bl_options = {"UNDO"}
    bl_label = "Import Image"
    bl_description = ("Pick a .dds file for the active asset. It is copied into the library "
                      "store once (identical files are reused) and assigned")

    filename_ext = ".dds"
    filter_glob: StringProperty(default="*.dds", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        mat = active_asset(context)
        return mat is not None and mat.library is None

    def execute(self, context):
        self.remember()
        mat = active_asset(context)
        props = mat.tm_asset_properties
        props.exported_path = ""
        try:
            img, created = import_image_file(self.filepath, copy=context.scene.tm_asset_copy_images)
        except (RuntimeError, FileNotFoundError, OSError) as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}

        if props.asset_type == "BITMAP" and props.image_asset is not None:
            props.image_asset = None    # an imported image replaces the Image asset reference
        props.image = img           # update callback re-syncs the preview
        assign_image(mat, img)      # explicit, in case the value did not change

        if mat.asset_data:
            mat.asset_generate_preview()

        rel = img.tm_image_asset.rel_path
        if img.source == "GENERATED":
            self.report({"WARNING"}, f"Imported {rel}, but Blender could not load a preview of it")
        else:
            how = "Referenced" if is_reference_record(img) else "Imported"
            self.report({"INFO"}, f"{how if created else 'Reused existing'}: {rel}")
        props.exported_path = str(blend_dir() / rel)
        return {"FINISHED"}


def _active_sound_asset(context):
    mat = active_asset(context)
    if mat is None or mat.library is not None or mat.tm_asset_properties.asset_type != "SOUND":
        return None
    return mat


class TM_OT_ImportAudio(Operator, StartFolderMixin, ImportHelper):
    bl_idname = "tm.import_audio"
    bl_options = {"UNDO"}
    bl_label = "Import Audio"
    bl_description = ("Pick an audio file for the active sound asset. A 16-bit mono 44.1 kHz .wav is stored as it is "
                      "(edit it later in place), anything else (mp3, ogg, flac, stereo...) is converted to one")

    filter_glob: StringProperty(default="*.wav;*.ogg;*.mp3;*.flac;*.aif;*.aiff;*.m4a", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return _active_sound_asset(context) is not None

    def execute(self, context):
        self.remember()
        from ..utils.SoundAssets import import_audio_file
        mat = _active_sound_asset(context)
        props = mat.tm_asset_properties
        try:
            snd, created, converted = import_audio_file(self.filepath)
        except Exception as e:
            self.report({"ERROR"}, f"Could not import audio: {e}")
            return {"CANCELLED"}
        props.sound.audio = snd
        props.sound.game_sound = ""
        props.exported_path = ""
        rel = snd.tm_sound_asset.rel_path
        if converted:
            self.report({"INFO"}, f"Converted to a game-ready wav: {rel}")
        else:
            self.report({"INFO"}, f"{'Stored' if created else 'Reused existing'}: {rel}")
        return {"FINISHED"}


class TM_OT_AddSoundVariation(Operator, StartFolderMixin, ImportHelper):
    bl_idname = "tm.add_sound_variation"
    bl_options = {"UNDO"}
    bl_label = "Add Variation"
    bl_description = ("Add more audio files to the active sound asset: the game plays one of them each time "
                      "(written as multi sound). Stored / converted like Import Audio")

    filter_glob: StringProperty(default="*.wav;*.ogg;*.mp3;*.flac;*.aif;*.aiff;*.m4a", options={"HIDDEN"})
    files: bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement, options={"HIDDEN", "SKIP_SAVE"})
    directory: StringProperty(subtype="DIR_PATH", options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        mat = _active_sound_asset(context)
        return mat is not None and not mat.tm_asset_properties.sound.game_sound

    def execute(self, context):
        self.remember()
        from ..utils.SoundAssets import import_audio_file
        mat = _active_sound_asset(context)
        s = mat.tm_asset_properties.sound
        paths = [str(Path(self.directory) / f.name) for f in self.files if f.name] or [self.filepath]
        added = 0
        for path in paths:
            try:
                snd, _created, _converted = import_audio_file(path)
            except Exception as e:
                self.report({"ERROR"}, f"Could not import {Path(path).name}: {e}")
                continue
            if snd == s.audio or any(v.audio == snd for v in s.variations):
                continue
            s.variations.add().audio = snd
            added += 1
        mat.tm_asset_properties.exported_path = ""
        self.report({"INFO"}, f"{added} variation(s) added")
        return {"FINISHED"} if added else {"CANCELLED"}


class TM_OT_RemoveSoundVariation(Operator):
    bl_idname = "tm.remove_sound_variation"
    bl_options = {"UNDO"}
    bl_label = "Remove Variation"
    bl_description = "Remove this audio file from the sound asset (the file stays in the library)"

    index: bpy.props.IntProperty(default=-1, options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return _active_sound_asset(context) is not None

    def execute(self, context):
        s = _active_sound_asset(context).tm_asset_properties.sound
        if not 0 <= self.index < len(s.variations):
            return {"CANCELLED"}
        s.variations.remove(self.index)
        return {"FINISHED"}


class TM_OT_ImportGameSound(Operator, StartFolderMixin, ImportHelper):
    bl_idname = "tm.import_game_sound"
    bl_options = {"UNDO"}
    bl_label = "Add Game Sound"
    bl_description = ("Pick a game .Sound.Gbx (e.g. from a pak extract). It is copied into the library with the audio "
                      "files it references and used as it is (its own volume / distance settings)")

    start_game_folder = "PAK"
    filter_glob: StringProperty(default="*.Sound.Gbx;*.sound.gbx", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return _active_sound_asset(context) is not None

    def execute(self, context):
        self.remember()
        from ..utils.SoundAssets import import_game_sound
        mat = _active_sound_asset(context)
        props = mat.tm_asset_properties
        try:
            rel, missing = import_game_sound(self.filepath)
        except Exception as e:
            self.report({"ERROR"}, f"Could not copy the game sound: {e}")
            return {"CANCELLED"}
        props.sound.game_sound = rel
        props.sound.audio = None
        props.exported_path = ""
        if missing:
            self.report({"WARNING"}, f"Copied {rel}, but these files were not found next to it: {', '.join(missing)}")
        else:
            self.report({"INFO"}, f"Copied {rel}")
        return {"FINISHED"}


class TM_OT_PlaySoundAsset(Operator):
    bl_idname = "tm.play_sound_asset"
    bl_label = "Play"
    bl_description = "Play / stop the active sound asset (volume and pitch applied, not positional)"

    @classmethod
    def poll(cls, context):
        mat = active_asset(context)
        return mat is not None and mat.tm_asset_properties.asset_type == "SOUND"

    def execute(self, context):
        from ..utils import SoundAssets
        mat = active_asset(context)
        key = ("asset", mat.name_full)
        if SoundAssets.is_playing(key):
            SoundAssets.stop(key)
            return {"FINISHED"}
        if not SoundAssets.play_asset(key, mat, intensity=1.0):
            self.report({"WARNING"}, "Nothing to play (no audio, or Blender can't read it)")
            return {"CANCELLED"}
        _redraw_while_playing(key)
        return {"FINISHED"}


def _redraw_while_playing(key) -> None:
    """keeps the Play / Stop button current: redraws the sidebars until the sound has ended"""
    def tick():
        from ..utils import SoundAssets
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
        return 0.25 if SoundAssets.is_playing(key) else None
    bpy.app.timers.register(tick, first_interval=0.25)


class TM_OT_ExportAssetLibrary(ProgressTaskMixin, Operator):
    bl_idname = "tm.export_asset_library"
    bl_label = "Export Asset Library"
    bl_description = "Validate images, then run the exporter for the selected assets"

    task_title = "Exporting assets"
    task_cancellable = False   # dotnet processes can't be aborted safely

    only_active: BoolProperty(name="Only Active", default=False, options={"HIDDEN"})

    def task_prepare(self, context):
        last_errors.clear()
        if not bpy.data.filepath:
            self.report({"ERROR"}, "Save the .blend first (paths are relative to it)")
            return False

        base_dir = blend_dir()
        assets = [active_asset(context)] if self.only_active else all_assets()
        assets = [a for a in assets if a is not None and a.library is None]  # linked assets belong to their library (e.g. internal game assets)
        assets = [a for a in assets if a is not None]
        if not assets:
            self.report({"WARNING"}, "No assets to export")
            return False

        # validate images / output paths before anything runs
        # (verify=False skips re-hashing every dds; set True to detect external edits)
        problems = collect_export_data(assets, {}, verify=False)["problems"]
        if problems:
            last_errors.extend(("validation", p) for p in problems)
            self.report({"ERROR"}, f"{len(problems)} problem(s) found, nothing exported")
            return False

        # NOTE: make_jobs / convert_assets_steps (AssetLibraryImporter) must read the
        # image from props.image via resolve_image_file(), not from a source path.
        self._jobs = make_jobs(assets, base_dir)   # snapshot bpy data now
        return True

    def task_steps(self, context):
        jobs = yield from convert_assets_steps_batched(self._jobs)
        apply_results(jobs)

        for job in jobs:
            if job.convert_has_failed:
                last_errors.append((job.name, job.message))

        if last_errors:
            self.set_result("ERROR", f"{len(last_errors)} of {len(jobs)} asset(s) failed to export")
        else:
            self.set_result("INFO", f"Exported {len(jobs)} asset(s)")

    def task_finished(self, context):
        from ..utils.InternalGameAssets import INTERNAL_ASSETS_BLEND
        if Path(bpy.data.filepath).name != INTERNAL_ASSETS_BLEND:   # keeps its per-environment catalogs
            sync_all_catalogs(blend_dir())
        # exported paths / image records changed: save, so items linking this library see them
        if bpy.data.filepath:
            try:
                bpy.ops.wm.save_mainfile()
            except RuntimeError as e:
                print(f"Blendermania: saving after the asset export failed: {e}")

class TM_OT_CopyAssetErrors(Operator):
    bl_idname = "tm.copy_asset_errors"
    bl_label = "Copy Errors"
    bl_description = "Copy the last asset export errors to the clipboard"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        return bool(last_errors)

    def execute(self, context):
        context.window_manager.clipboard = "\n\n".join(f"[{n}]\n{m}" for n, m in last_errors)
        self.report({"INFO"}, "Errors copied to clipboard")
        return {"FINISHED"}


class TM_OT_OpenLibraryFolder(Operator):
    bl_idname = "tm.open_library_folder"
    bl_label = "Open Library Folder"
    bl_description = "Open the folder of the .blend that holds the active asset (or the current .blend)"

    def execute(self, context):
        try:
            folder = blend_dir(active_asset(context))   # linked assets resolve to their library .blend
        except RuntimeError:
            self.report({"ERROR"}, "Save the .blend first")
            return {"CANCELLED"}

        if not folder.is_dir():
            self.report({"ERROR"}, f"Folder does not exist: {folder}")
            return {"CANCELLED"}

        bpy.ops.wm.path_open(filepath=str(folder))
        return {"FINISHED"}


INTERNAL_ASSETS_TASK_KEY = "tm.internal_assets_job"


class _InternalAssetsJob(ProgressTaskMixin):
    """runs one job of utils/InternalGameAssets in its thread and polls it: input stays free, the Cancel button stops it"""
    task_key = INTERNAL_ASSETS_TASK_KEY
    task_cancellable = False
    task_block_input = False
    task_wait_cursor = False
    task_timer_interval = 0.25
    task_status_hold = 10.0

    _job = None
    _sync = False

    @classmethod
    def poll(cls, context):
        from ..utils.InternalGameAssets import is_build_running
        return super().poll(context) and not is_build_running()

    def execute(self, context):
        if context.window is not None and not bpy.app.background:
            return ProgressTaskMixin.invoke(self, context, None)
        self._sync = True
        return ProgressTaskMixin.execute(self, context)

    def start_job(self, context):
        raise NotImplementedError

    def task_prepare(self, context):
        try:
            self._job = self.start_job(context)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return False
        return True

    def task_steps(self, context):
        import time
        state = self._job
        while not state.done:
            with state.lock:
                progress, status = state.progress, state.status
            yield progress, status or "Starting..."
            if self._sync:
                time.sleep(0.2)
        if state.error:
            self.set_result("WARNING" if state.error == "Cancelled" else "ERROR", f"{self.task_title}: {state.error}")
            return
        from ..utils.InternalGameAssets import finish_build
        self.set_result("INFO", finish_build(state))
        _update_check_results.pop("default", None)

    def cancel(self, context):
        from ..utils.InternalGameAssets import cancel_build
        cancel_build()
        super().cancel(context)


class TM_OT_BuildInternalAssets(_InternalAssetsJob, Operator):
    bl_idname = "tm.build_internal_assets"
    bl_label = "Build Internal Game Assets"
    bl_description = ("Build the internal game asset library (all game bitmaps, images and tree texture sets) from the pak extract "
                      "into Items/_Blendermania/Assets/InternalGameAssets and register it as asset library 'TM2020 Internal Game Assets'")
    task_title = "Building internal game assets"

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event, title="Build internal game assets?",
                                                     message="Takes about 3 minutes and ~4.5 GB in Items/_Blendermania/Assets/InternalGameAssets",
                                                     confirm_text="Build")

    def start_job(self, context):
        from ..utils.InternalGameAssets import start_build
        return start_build(context.scene.tm_props.ST_pakExtractPath)


class TM_OT_InstallInternalAssets(_InternalAssetsJob, Operator):
    bl_idname = "tm.install_internal_assets"
    bl_label = "Install Internal Game Assets"
    bl_description = "Download the newest internal game assets release and install it into Items/_Blendermania/Assets/InternalGameAssets"
    task_title = "Installing internal game assets"

    def invoke(self, context, event):
        mode, latest = internal_assets_install_mode()
        title, confirm = {"INSTALL": ("Install internal game assets?", "Install"),
                          "UPDATE": (f"Update internal game assets to {latest}?", "Update"),
                          "REINSTALL": ("Download internal game assets again?", "Download Again")}[mode]
        return context.window_manager.invoke_confirm(self, event, title=title,
                                                     message="Downloads ~2.7 GB (~4.5 GB installed) and replaces the installed internal game assets",
                                                     confirm_text=confirm)

    def start_job(self, context):
        from ..utils.InternalGameAssets import start_release_install
        return start_release_install()


class TM_OT_PackageInternalAssets(_InternalAssetsJob, Operator):
    bl_idname = "tm.package_internal_assets"
    bl_label = "Package Internal Game Assets for Release"
    bl_description = ("Write the built internal game assets as release files (zip + release.json) into a folder, "
                      "to upload them to the release repository")
    task_title = "Packaging internal game assets"

    directory: StringProperty(name="Output Folder", subtype="DIR_PATH")
    version: StringProperty(name="Version", default="1.0.0", description="Release version, the tag is internal-game-assets-v<version>")

    def invoke(self, context, event):
        from ..utils.InternalGameAssets import get_internal_assets_info
        info = get_internal_assets_info() or {}
        if info.get("version") and not info["version"].startswith("local-"):
            self.version = info["version"]
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, context):
        self.layout.prop(self, "directory")
        self.layout.prop(self, "version")
        self.layout.label(text=f"Creates <folder>/internal-game-assets-v{self.version}/ (upload all files of it)")

    def start_job(self, context):
        from ..utils.InternalGameAssets import start_package
        return start_package(self.directory, self.version)


class TM_OT_CancelInternalAssets(Operator):
    bl_idname = "tm.cancel_internal_assets"
    bl_label = "Cancel"
    bl_description = "Stop the running internal game assets job"

    def execute(self, context):
        from ..utils.InternalGameAssets import cancel_build
        cancel_build()
        return {"FINISHED"}


# results of TM_OT_CheckAssetUpdates for the panels: {"material": {...} | {"error": str}, "default": ...}
_update_check_results = {}


def get_update_check_result(key):
    return _update_check_results.get(key)


_auto_checked = set()      # keys checked in the background this session (once each)


def request_update_check(key):
    """background check of one library, once per session (panel draw: no network on the main thread).
    Only with Blender's Allow Online Access on; the refresh button still checks again any time."""
    if key in _auto_checked or key in _update_check_results or not getattr(bpy.app, "online_access", False):
        return
    _auto_checked.add(key)
    from ..utils import InternalGameAssets
    if key == "default" and InternalGameAssets.is_release_repository_configured():
        check = InternalGameAssets.check_for_update
    else:
        return
    done = []

    def run():
        try:
            result = check()
        except Exception as e:  # offline, rate limit
            result = {"error": str(e) or type(e).__name__}
        _update_check_results.setdefault(key, result)    # a manual check meanwhile wins
        done.append(True)

    def poll():     # main thread: redraw once the thread is done
        if not done:
            return 0.5
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                area.tag_redraw()
        return None

    import threading
    threading.Thread(target=run, daemon=True).start()
    bpy.app.timers.register(poll, first_interval=0.5)


def internal_assets_install_mode():
    """("INSTALL" | "UPDATE" | "REINSTALL", latest version or None) for the install button: not installed -> install,
    a newer release known -> update, else (up to date, or not checked yet / check failed) -> download again"""
    from ..utils.InternalGameAssets import get_internal_assets_info
    if not get_internal_assets_info():
        return "INSTALL", None
    result = get_update_check_result("default") or {}
    if result.get("update"):
        return "UPDATE", result.get("latest")
    return "REINSTALL", result.get("latest")


class TM_OT_CheckAssetUpdates(Operator):
    bl_idname = "tm.check_asset_updates"
    bl_label = "Check for Updates"
    bl_description = "Compare the installed asset libraries with their newest GitHub releases"

    library: EnumProperty(items=[("ALL", "All", ""), ("online", "Material library (online)", ""), ("materiallib", "MaterialLib.txt", ""),
                                 ("default", "Internal game assets", "")],
                          default="ALL", options={"SKIP_SAVE"})

    def execute(self, context):
        from ..utils import MaterialAssetsLibrary, InternalGameAssets
        checks = {"online": MaterialAssetsLibrary.check_online_update,
                  "materiallib": MaterialAssetsLibrary.check_materiallib_update,
                  "default": InternalGameAssets.check_for_update}
        for key, check in checks.items():
            if self.library not in ("ALL", key):
                continue
            try:
                _update_check_results[key] = check()
            except Exception as e:  # offline, rate limit, no repository configured
                _update_check_results[key] = {"error": str(e) or type(e).__name__}
        for area in context.screen.areas if context.screen else []:
            area.tag_redraw()
        return {"FINISHED"}


def draw_update_check(layout, key, prefix=""):
    """one status line under a library: newer version available / up to date / error.
    prefix names what the file check is about when that isn't the selected file (e.g. "Online version: ")"""
    result = get_update_check_result(key)
    if result is None:
        return
    if "error" in result:
        layout.label(text=f"Update check failed: {result['error']}", icon="ERROR")
    elif result.get("file"):       # a single file compared by checksum, no version numbers
        if result.get("update"):
            text = "newer version available" if result.get("installed") else "not downloaded yet"
            layout.label(text=prefix + text if prefix else text.capitalize(), icon="IMPORT")
        else:
            layout.label(text=prefix + "up to date" if prefix else "Up to date",
                         icon="INFO" if prefix else "CHECKMARK")
    elif result.get("update"):
        layout.label(text=f"Update available: {result['latest']} (installed {result.get('installed') or '-'})", icon="IMPORT")
    elif result.get("latest"):
        layout.label(text=f"Up to date ({result['latest']})", icon="CHECKMARK")
    else:
        layout.label(text="No release found", icon="INFO")


from ..ui.widgets.asset_picker import TM_OT_PickAsset, TM_OT_AssignSelectedAsset, TM_OT_ClearAssetField


class TM_OT_MaterialLinkFromAsset(Operator):
    bl_idname = "tm.material_link_from_asset"
    bl_label = "Use Selected Asset"
    bl_description = ("Set Environment and Link from the material selected in the Asset Browser "
                      "(TM2020 Material Library or a Blendermania linked material; click it there first)")
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    def execute(self, context):
        from ..ui.widgets.asset_picker import _selected_browser_assets
        from ..utils.MaterialAssetsLibrary import materiallib_entry_for_asset
        from ..utils.materialLib import (get_materiallibrary_material_names, is_experimental_material,
                                         sync_link_search_collection, GROUP_SUPPORTED, GROUP_EXPERIMENTAL)
        from ..utils.Functions import get_global_props, redraw_all_panels

        assets = [a for a in _selected_browser_assets(context) if a.id_type == "MATERIAL"]
        if not assets:
            self.report({"WARNING"}, "Select a material in an Asset Browser first")
            return {"CANCELLED"}
        asset = assets[0]
        found = None
        local = asset.local_id          # a material of this file: its own link settings
        if local is not None and getattr(local, "isLibraryMaterial", False) and getattr(local, "link", ""):
            found = (getattr(local, "libraryEnvironment", "") or "Stadium", local.link)
        if found is None:
            found = materiallib_entry_for_asset(asset.name)
        if found is None:
            self.report({"ERROR"}, f"'{asset.name}' has no game material in the MaterialLib.txt")
            return {"CANCELLED"}
        collection, link = found

        tm_props = get_global_props()
        current = str(tm_props.LI_materialCollectionLibrary)
        if link not in get_materiallibrary_material_names(current):     # keep the selection if it holds the link
            target = GROUP_EXPERIMENTAL if is_experimental_material(link) else GROUP_SUPPORTED
            if link not in get_materiallibrary_material_names(target):
                target = collection
            tm_props.LI_materialCollectionLibrary = target              # its update selects the first link
        tm_props.LI_materialLinkLibrary = link
        sync_link_search_collection(str(tm_props.LI_materialCollectionLibrary))
        if len(assets) > 1:
            self.report({"WARNING"}, f"{len(assets)} materials selected, using '{asset.name}'")
        else:
            self.report({"INFO"}, f"Link: {link}")
        redraw_all_panels()
        return {"FINISHED"}


class TM_OT_UpdateOnlineMaterialLibrary(Operator):
    bl_idname = "tm.update_online_material_library"
    bl_label = "Update Online Library"
    bl_description = "Blender 5.3+: install the newest version of the online material library extension"

    def execute(self, context):
        from ..utils import MaterialAssetsLibrary as MAL
        try:
            message = MAL.update_online_library()
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        _update_check_results.pop("online", None)
        self.report({"INFO"}, message)
        return {"FINISHED"}


class TM_OT_AddOnlineMaterialLibrary(Operator):
    bl_idname = "tm.add_online_material_library"
    bl_label = "Add Online Library"
    bl_description = ("Blender 5.3+: add BigthirstyTM's extension repository and install the TM2020 materials library "
                      "(changes the preferences like Get Extensions). Materials are downloaded by Blender when used")

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title="Add online material library?",
            message="Adds the extension repository bigthirstytm.github.io to your preferences and installs the library")

    def execute(self, context):
        from ..utils import MaterialAssetsLibrary as MAL
        try:
            message = MAL.link_online_library()
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            from ..utils.Constants import MATERIAL_ONLINE_LIB_SITE
            bpy.ops.wm.url_open(url=MATERIAL_ONLINE_LIB_SITE)
            return {"CANCELLED"}
        self.report({"INFO"}, message)
        return {"FINISHED"}


class TM_OT_BigthirstyExtra(Operator):
    bl_idname = "tm.bigthirsty_extra"
    bl_label = "Optional BigthirstyTM Extension"
    bl_options = {"INTERNAL"}

    key: bpy.props.StringProperty()
    action: bpy.props.EnumProperty(items=(("INSTALL", "Install", ""), ("REMOVE", "Remove", ""),
                                          ("ENABLE", "Enable", "")))

    @classmethod
    def description(cls, context, props):
        from ..utils.MaterialAssetsLibrary import get_extra
        extra = get_extra(props.key) or {}
        name = extra.get("name", props.key)
        if props.action == "INSTALL":
            return (f"Install BigthirstyTM's {name} add-on (Blender 5.3+, {extra.get('size', '')}). Adds its "
                    "extension repository to your preferences; Blender downloads it in the background")
        if props.action == "REMOVE":
            return f"Uninstall {name} (like Preferences > Add-ons)"
        return f"Enable the installed {name} add-on"

    def invoke(self, context, event):
        from ..utils.MaterialAssetsLibrary import get_extra
        extra = get_extra(self.key)
        if extra is None:
            return {"CANCELLED"}
        if self.action == "INSTALL":
            return context.window_manager.invoke_confirm(
                self, event, title=f"Install {extra['name']}?", confirm_text="Install", icon="INFO",
                message=f"{extra['size']}. Adds the repository bigthirstytm.github.io ({extra['name']}).")
        if self.action == "REMOVE":
            return context.window_manager.invoke_confirm(
                self, event, title=f"Uninstall {extra['name']}?", confirm_text="Uninstall", icon="WARNING")
        return self.execute(context)

    def execute(self, context):
        from ..utils import MaterialAssetsLibrary as MAL
        extra = MAL.get_extra(self.key)
        if extra is None:
            return {"CANCELLED"}
        try:
            if self.action == "INSTALL":
                MAL.install_extra(extra)
                self.report({"INFO"}, f"{extra['name']}: download started (progress in the status bar)")
            elif self.action == "REMOVE":
                MAL.uninstall_extra(extra)
                self.report({"INFO"}, f"{extra['name']} uninstalled")
            else:
                _, repo = MAL._repo_by_url(extra["repo_url"])
                if repo is None:
                    return {"CANCELLED"}
                bpy.ops.preferences.addon_enable(module=f"bl_ext.{repo.module}.{extra['pkg_id']}")
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        return {"FINISHED"}


class TM_OT_AskOnlineMaterialLibrary(Operator):
    """Blender 5.3+: asked on startup while no material library is installed
    (MaterialAssetsLibrary.ask_online_library_once), until Don't ask again is ticked"""
    bl_idname = "tm.ask_online_material_library"
    bl_label = "Blendermania: Material Library"
    bl_options = {"INTERNAL"}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=450, confirm_text="Add Library",
                                                          cancel_default=False)

    def draw(self, context):
        col = self.layout.column(align=True)
        col.label(text="No material library installed. Add BigthirstyTM's TM2020 library?", icon="URL")
        col.separator()
        col.label(text="Recommended: the game's materials and shaders in the Asset Browser,")
        col.label(text="ready for export, with previews (also flipbook texture animations).")
        col.label(text="Only the small listing is added now, materials are downloaded when used.")
        col.label(text="Adds the extension repository bigthirstytm.github.io to your preferences.")
        if not getattr(bpy.app, "online_access", False):
            col.separator()
            row = col.row()
            row.alert = True
            row.label(text="Needs Allow Online Access (Preferences > System).", icon="ERROR")
        col.separator()
        col.label(text="Later: Asset Library tab > Add Online Library", icon="INFO")
        from ..ui.widgets.panels import get_prefs
        try:
            col.prop(get_prefs(context), "online_material_library_dont_ask")
        except (KeyError, AttributeError):
            pass

    def execute(self, context):
        if not getattr(bpy.app, "online_access", False):
            from ..utils.MaterialAssetsLibrary import ask_again_when_online
            bpy.ops.extensions.userpref_allow_online_popup("INVOKE_DEFAULT")
            # the question comes back once online access is on
            ask_again_when_online()
            return {"CANCELLED"}
        return bpy.ops.tm.add_online_material_library("EXEC_DEFAULT")


class TM_OT_DownloadOnlineMaterialLib(Operator):
    bl_idname = "tm.download_online_materiallib"
    bl_label = "Download MaterialLib.txt"
    bl_description = ("Download the MaterialLib.txt of the online material library (needed by the export) and use it "
                      "as Material Lib")

    def execute(self, context):
        from ..utils import MaterialAssetsLibrary as MAL
        try:
            path = MAL.download_online_materiallib()
        except Exception as e:
            self.report({"ERROR"}, f"MaterialLib.txt download failed: {e}")
            return {"CANCELLED"}
        _update_check_results.pop("materiallib", None)
        self.report({"INFO"}, f"MaterialLib.txt saved and selected: {path}")
        return {"FINISHED"}

classes = (
    TM_OT_PickAsset,
    TM_OT_AssignSelectedAsset,
    TM_OT_ClearAssetField,
    TM_OT_AddOnlineMaterialLibrary,
    TM_OT_UpdateOnlineMaterialLibrary,
    TM_OT_MaterialLinkFromAsset,
    TM_OT_AskOnlineMaterialLibrary,
    TM_OT_BigthirstyExtra,
    TM_OT_DownloadOnlineMaterialLib,
    TM_OT_BuildInternalAssets,
    TM_OT_InstallInternalAssets,
    TM_OT_PackageInternalAssets,
    TM_OT_CancelInternalAssets,
    TM_OT_CheckAssetUpdates,
    TM_OT_CreateMaterialAsset,
    TM_OT_RenameMaterialAsset,
    TM_OT_RemoveMaterialAsset,
    TM_OT_ImportImage,
    TM_OT_ImportAudio,
    TM_OT_AddSoundVariation,
    TM_OT_RemoveSoundVariation,
    TM_OT_ImportGameSound,
    TM_OT_PlaySoundAsset,
    TM_OT_ExportAssetLibrary,
    TM_OT_CopyAssetErrors,
    TM_OT_OpenLibraryFolder,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)