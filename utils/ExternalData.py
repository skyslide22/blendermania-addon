"""External files of a shared .blend (linked asset libraries, textures) on another machine.

Paths saved in a .blend belong to the machine that saved it: relative only if on the same drive, otherwise
absolute (e.g. Documents/Trackmania linked to another drive). On load, missing files are relinked to this
machine's install when possible:
    - anything inside the sender's Trackmania/Items      -> same path inside this machine's Items
    - TM2020_InternalGameAssets.blend (or the old TM2020_DefaultAssets.blend)                       -> this machine's installed internal game assets
    - TM2020 Material Assets Library textures            -> this machine's installed edition/version
    - addon shader textures (_BlenderAssets)             -> by file name in the texture roots
    - other game textures (.dds)                          -> by file name in the installed internal game assets
      (not for images only used by link materials the Material Library can replace: the Materials panel's
      repair gives those the library shader, MaterialAssetsLibrary.replaceable_materials)
    - images of a missing library file                    -> local images of the file found as above; the library
      entry is removed once nothing of it is used
Only missing files are touched. Whatever stays missing is reported in a popup.
"""

import os
import re
from pathlib import Path

import bpy
from bpy.app.handlers import persistent
from bpy.types import Operator

_last_result: dict = {}


def _norm(path: str) -> str:
    return path.replace("\\", "/")


def _exists(path) -> bool:
    try:
        p = str(path)
        if os.name == "nt" and len(p) >= 240 and not p.startswith("\\\\?\\"):
            p = "\\\\?\\" + os.path.abspath(p)
        return os.path.exists(p)
    except (OSError, ValueError):
        return False


def _local_items() -> str | None:
    try:
        from .Functions import get_game_doc_path_items
        path = get_game_doc_path_items()
    except Exception:
        return None
    return _norm(path).rstrip("/") if path and os.path.isdir(path) else None


def rebase_on_local_items(path: str) -> str | None:
    """existing file at the same place inside this machine's Items folder (tries every '/Items/' of the path), also
    in the other folder layout (old Items/_BlenderAssets, Items/_Shared <-> Items/_Blendermania, utils/Folders.py)"""
    items = _local_items()
    if not items:
        return None
    from .Folders import layout_alternatives
    norm = _norm(path)
    for m in re.finditer(r"/items/", norm, flags=re.IGNORECASE):
        rel = norm[m.end():]
        for candidate in [items + "/" + rel] + [items + "/" + alt for alt in layout_alternatives(rel)]:
            if _exists(candidate):
                return candidate
    return None


def _rebase_material_library(path: str) -> str | None:
    """texture of another edition/version of the material library -> installed one"""
    m = re.search(r"/MaterialAssetsLibrary/[^/]+/[^/]+/(.+)$", _norm(path), flags=re.IGNORECASE)
    if m is None:
        return None
    try:
        from .MaterialAssetsLibrary import get_installed_library_path
        lib = get_installed_library_path()
    except Exception:
        lib = None
    if lib is None:
        return None
    candidate = _norm(str(lib)).rstrip("/") + "/" + m.group(1)
    return candidate if _exists(candidate) else None


_texture_index: dict | None = None


def _addon_texture(filename: str) -> str | None:
    """addon shader texture by file name (texture roots: addon textures, material library textures)"""
    global _texture_index
    if _texture_index is None:
        _texture_index = {}
        try:
            from .Materials import get_texture_roots
            roots = get_texture_roots()
        except Exception:
            roots = []
        for root in roots:
            try:
                for env in os.scandir(root):
                    if env.is_dir():
                        for f in os.scandir(env.path):
                            _texture_index.setdefault(f.name.lower(), _norm(f.path))
            except OSError:
                pass
    return _texture_index.get(filename.lower())


_internal_index: dict | None = None


def _internal_asset_texture(filename: str) -> str | None:
    """game texture (.dds) by file name in the installed internal game assets (Stadium/Media/Texture/Image, ...)"""
    global _internal_index
    if not filename.lower().endswith(".dds"):
        return None
    if _internal_index is None:
        _internal_index = {}
        blend = _internal_assets_blend()
        if blend:
            for root, dirs, files in os.walk(os.path.dirname(blend)):
                dirs.sort()
                for f in files:
                    if f.lower().endswith(".dds"):
                        _internal_index.setdefault(f.lower(), _norm(os.path.join(root, f)))
    return _internal_index.get(filename.lower())


def _internal_assets_blend() -> str | None:
    try:
        from .InternalGameAssets import get_built_internal_assets, INTERNAL_ASSETS_BLEND
        root = get_built_internal_assets()
    except Exception:
        return None
    return _norm(str(root / INTERNAL_ASSETS_BLEND)) if root else None


def _abspath(id_block, path: str) -> str:
    return _norm(bpy.path.abspath(path, library=getattr(id_block, "library", None)))


def _find_library(lib) -> str | None:
    old = _abspath(lib, lib.filepath)
    from .InternalGameAssets import is_internal_assets_blend_name
    if is_internal_assets_blend_name(old):
        found = _internal_assets_blend()
        if found:
            return found
    if re.search(r"/_BlenderAssets/[^/]+_assets\.blend$", old, flags=re.IGNORECASE):
        # addon asset library from before it got its own folder (AssetLibraries.ADDON_ASSETS_LIB_FOLDER)
        from .AssetLibraries import addon_assets_library_root
        root = addon_assets_library_root()
        candidate = _norm(str(root / os.path.basename(old))) if root else None
        if candidate and _exists(candidate):
            return candidate
    return rebase_on_local_items(old)


def _find_image(img, game_textures: bool = True) -> str | None:
    old = _abspath(img, img.filepath)
    found = _rebase_material_library(old) or rebase_on_local_items(old)
    if found is None and re.search(r"/(_BlenderAssets|_Blendermania|MaterialAssetsLibrary)/", old, flags=re.IGNORECASE):
        found = _addon_texture(os.path.basename(old))
    if found is None and game_textures:
        found = _internal_asset_texture(os.path.basename(old))
    return found


def _localize_library_images(lib) -> int:
    """images of a missing library file used outside it -> local images of the file found on this PC
    (e.g. a leftover image of the old addon asset library). Returns the count."""
    count = 0
    images = [i for i in bpy.data.images if i.library == lib]
    users = bpy.data.user_map(subset=images)
    for img in images:
        if not any(u.library != lib for u in users.get(img, ())):
            continue
        # a missing library keeps only placeholders: no file path, the image name is the file name
        found = _find_image(img) if img.filepath else None
        if not found:
            name = re.sub(r"^TM (COLOR|DATA) ", "", re.sub(r"\.\d{3,}$", "", img.name))
            found = _addon_texture(name) or _internal_asset_texture(name)
        if not found:
            continue
        try:
            new = bpy.data.images.load(found, check_existing=True)
        except RuntimeError:
            continue
        try:
            new.colorspace_settings.name = img.colorspace_settings.name
            new.alpha_mode = img.alpha_mode
        except (TypeError, AttributeError):
            pass
        img.user_remap(new)
        count += 1
    return count


def _library_unused(lib) -> bool:
    ids = [i for coll in (bpy.data.materials, bpy.data.images, bpy.data.node_groups, bpy.data.textures,
                          bpy.data.objects, bpy.data.collections, bpy.data.meshes)
           for i in coll if i.library == lib]
    users = bpy.data.user_map(subset=ids)
    return not any(u.library != lib for i in ids for u in users.get(i, ()))


def _is_file_image(img) -> bool:
    return (img.source in {"FILE", "SEQUENCE", "TILED"} and not img.packed_file and img.library is None
            and bool(img.filepath))


def check_external_data(relink: bool = True) -> dict:
    """relink missing libraries/images where this machine has them, return what was relinked/still missing"""
    global _texture_index, _internal_index
    _texture_index = None
    _internal_index = None
    result = {"relinked_libraries": [], "relinked_images": [], "missing_libraries": [], "missing_images": [],
              "replaceable_materials": 0}

    for name in [lib.name for lib in bpy.data.libraries]:   # reload() replaces the Library struct: go by name
        lib = bpy.data.libraries.get(name)
        if lib is None or _exists(_abspath(lib, lib.filepath)):
            continue
        found = _find_library(lib) if relink else None
        if found:
            lib.filepath = found
            try:
                lib.reload()
            except RuntimeError:
                pass
            result["relinked_libraries"].append(name)
            continue
        if relink and _localize_library_images(lib):
            result["relinked_images"].append(name)
        if relink and _library_unused(lib):
            bpy.data.libraries.remove(lib)
            result["relinked_libraries"].append(name)
        else:
            result["missing_libraries"].append(name)

    try:
        from . import MaterialAssetsLibrary as MAL
        keep = MAL.images_only_used_by_replaceable() if relink else set()
    except Exception:
        MAL, keep = None, set()

    for img in bpy.data.images:
        if not _is_file_image(img) or _exists(_abspath(img, img.filepath)):
            continue
        found = _find_image(img, game_textures=img not in keep) if relink else None
        if found:
            img.filepath = found
            try:
                img.reload()
            except RuntimeError:
                pass
            result["relinked_images"].append(img.name)
        else:
            result["missing_images"].append((img.name, _abspath(img, img.filepath)))

    if MAL is not None:
        try:
            result["replaceable_materials"] = len(MAL.replaceable_materials())
        except Exception:
            pass
    _last_result.clear()
    _last_result.update(result)
    try:
        from .MaterialAssetsLibrary import invalidate_missing_library_state
        invalidate_missing_library_state()   # Material panel's "missing library file" box
    except Exception:
        pass
    return result


def _hints(result: dict) -> list:
    """what to install; only for things that are not installed on this PC at all"""
    from .InternalGameAssets import is_internal_assets_blend_name
    hints = []
    if any(is_internal_assets_blend_name(n) for n in result["missing_libraries"]) and not _internal_assets_blend():
        hints.append("Internal Game Assets: install them in Blendermania > Asset Library")
    paths = [p.lower() for _, p in result["missing_images"]]
    if any("/materialassetslibrary/" in p for p in paths):
        try:
            from .MaterialAssetsLibrary import get_installed_library_path
            installed = get_installed_library_path() is not None
        except Exception:
            installed = False
        if not installed:
            hints.append("Material Library textures: install it in Blendermania > Asset Library")
    items = _local_items()
    from .Functions import get_game_doc_path_items_assets_textures
    try:
        textures_installed = bool(items) and os.path.isdir(get_game_doc_path_items_assets_textures())
    except Exception:
        textures_installed = False
    if (any("/_blenderassets/textures/" in p or "/_blendermania/assets/defaulttextures/" in p for p in paths)
            and not textures_installed):
        hints.append("Addon textures: Texture Mods > Install & Update")
    return hints


def is_actionable(result: dict) -> bool:
    """worth a popup on load: relinked something, a library is missing, or something can be installed.
    Textures missing everywhere (e.g. a few files no library has) are only listed by the manual check."""
    return bool(result["relinked_libraries"] or result["relinked_images"] or result["missing_libraries"]
                or result.get("replaceable_materials") or _hints(result))


def show_result_popup(result: dict, always: bool = False) -> None:
    missing = result["missing_libraries"] or result["missing_images"]
    relinked = result["relinked_libraries"] or result["relinked_images"]
    if bpy.app.background or not (missing or relinked or always or result.get("replaceable_materials")):
        return

    def draw(self, context):
        lay = self.layout
        if relinked:
            lay.label(text=f"Relinked to this PC: {len(result['relinked_libraries'])} libraries, "
                           f"{len(result['relinked_images'])} images (save the file to keep it)", icon="LINKED")
        replaceable = result.get("replaceable_materials", 0)
        if replaceable:
            lay.label(text=f"{replaceable} material(s) with missing textures can use the Material Library",
                      icon="MATERIAL")
            lay.operator("view3d.tm_repair_library_materials", text="Replace with Material Library",
                         icon="FILE_REFRESH")
        if not missing:
            lay.label(text="All external files found", icon="CHECKMARK")
            return
        for name in result["missing_libraries"][:8]:
            lay.label(text=f"Library missing: {name}", icon="LIBRARY_DATA_BROKEN")
        imgs = result["missing_images"]
        for name, _path in imgs[:8]:
            lay.label(text=f"Image missing: {name}", icon="IMAGE_DATA")
        if len(imgs) > 8:
            lay.label(text=f"... and {len(imgs) - 8} more images")
        for hint in _hints(result):
            lay.label(text=hint, icon="INFO")
        lay.label(text="Assets from missing libraries are skipped on export.", icon="ERROR")
        lay.label(text="Other files: File > External Data > Find Missing Files")
        lay.operator(TM_OT_CheckExternalData.bl_idname, text="Check again", icon="FILE_REFRESH")

    title = "Missing external files" if missing else "External files relinked"
    bpy.context.window_manager.popup_menu(draw, title=title, icon="ERROR" if missing else "INFO")


class TM_OT_CheckExternalData(Operator):
    bl_idname = "tm.check_external_data"
    bl_label = "Check Missing Files"
    bl_description = ("Relink missing asset libraries and textures of this .blend to this PC's Trackmania "
                      "install (Items folder, material library, internal game assets) and list what is still missing")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        result = check_external_data()
        show_result_popup(result, always=True)
        return {"FINISHED"}


@persistent
def _on_load_post(_dummy=None):
    if not bpy.data.filepath:
        return
    try:
        # the library entry may be missing (preferences not saved): on startup this runs before the addon's
        # deferred re-register timer
        from .InternalGameAssets import ensure_registered
        ensure_registered()
    except Exception as e:
        print(f"Blendermania: re-registering the internal game assets failed: {e}")
    try:
        result = check_external_data()
    except Exception as e:  # never break file loading
        print(f"Blendermania: external data check failed: {e}")
        return
    if result["missing_images"]:
        print(f"Blendermania: {len(result['missing_images'])} missing image(s): "
              + ", ".join(n for n, _ in result["missing_images"][:20]))
    if is_actionable(result):
        bpy.app.timers.register(lambda: show_result_popup(result), first_interval=1.0)


def register():
    bpy.utils.register_class(TM_OT_CheckExternalData)
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)


def unregister():
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    bpy.utils.unregister_class(TM_OT_CheckExternalData)
