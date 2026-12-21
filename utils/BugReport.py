"""Bug reports: one zip with what is needed to reproduce a problem (Settings panel > bug icon).

Always included (names and paths hidden): versions, system, converter build, settings without values that point
at the user, the Blendermania log, Blender crash logs and the converter messages of the last convert.
Opt-in: the files of converted items (fbx, config json, icon, generated Item.Gbx, referenced textures),
a copy of the .blend file, and unhidden names/paths.

The zip is the input of the repro tool (BlendermaniaQA/bugrepro): item files are stored in a Trackmania user
folder tree ("game/Work/Items/...", "game/Items/...") and every path inside the bundle is written with the tokens
<GAME> (that folder), <BUNDLE> (zip root) or <EXTERNAL> (files outside the game folder, under "external/").
"""
import glob
import hashlib
import json
import os
import platform
import re
import subprocess
import tempfile
import time
import zipfile
from datetime import datetime, timezone

import bpy

from . import Log
from .Constants import PATH_DEFAULT_SETTINGS_JSON, SETTINGS_AUTHOR_NAME

BUNDLE_FORMAT    = 1
LAST_CONVERT     = Log.LOG_DIR + "last_convert.json"
TOKEN_GAME       = "<GAME>"
TOKEN_BUNDLE     = "<BUNDLE>"
TOKEN_EXTERNAL   = "<EXTERNAL>"
MAX_CRASH_LOGS   = 2
CRASH_LOG_DAYS   = 14
OPTIMIZATION_PREFER_NADEO = 1          # CustomImporter.convert_item_gbx always converts with this


def _slash(p: str) -> str:
    return (p or "").replace("\\", "/")


# --------------------------------------------------------------------------------------------------------------------
# last convert (written by CustomImporter after every batch convert)
# --------------------------------------------------------------------------------------------------------------------
def save_last_convert(results) -> None:
    items = []
    for r in results:
        items.append({
            "name":         r.name_raw or "",
            "failed":       bool(r.convert_has_failed),
            "fbx":          _slash(getattr(r, "fbx_filepath", "")),
            "gbx":          _slash(getattr(r, "gbx_filepath", "")),
            "icon":         _slash(getattr(r, "icon_path", "")),
            "material_lib": _slash(getattr(r, "material_lib_path", "")),
            "target":       getattr(r, "target_type", "") or "Prefab",
            "message":      str(r.item_error_message or "")[:50000],
        })
    os.makedirs(Log.LOG_DIR, exist_ok=True)
    with open(LAST_CONVERT, "w", encoding="utf-8") as f:
        json.dump({"time": datetime.now().isoformat(timespec="seconds"), "items": items}, f, ensure_ascii=False, indent=1)


def load_last_convert() -> dict:
    try:
        with open(LAST_CONVERT, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"time": "", "items": []}


# --------------------------------------------------------------------------------------------------------------------
# hiding private data
# --------------------------------------------------------------------------------------------------------------------
def _game_dirs() -> list[str]:
    from .Functions import get_game_doc_path_or_empty
    root = get_game_doc_path_or_empty()
    if not root:
        return []
    dirs = [_slash(os.path.abspath(root)).rstrip("/")]
    real = _slash(os.path.realpath(root)).rstrip("/")
    if real.lower() != dirs[0].lower():
        dirs.append(real)         # Documents/Trackmania can be a link to another drive
    return dirs


def _author_names() -> list[str]:
    names = []
    try:
        from .Functions import get_global_props
        names.append(get_global_props().ST_author)
    except Exception:
        pass
    try:
        with open(PATH_DEFAULT_SETTINGS_JSON, encoding="utf-8") as f:
            names.append(json.load(f).get(SETTINGS_AUTHOR_NAME, ""))
    except (OSError, ValueError, AttributeError):
        pass
    return [n.strip() for n in names if n and len(n.strip()) >= 3]


def _user_folders() -> list[tuple[str, str]]:
    """(folder, token): game install folders, the .blend folder, the pak extract folder, the material lib folder"""
    found = []
    try:
        with open(PATH_DEFAULT_SETTINGS_JSON, encoding="utf-8") as f:
            settings = json.load(f)
    except (OSError, ValueError):
        settings = {}
    try:
        from .Functions import get_global_props
        props = get_global_props()
        for key, prop in (("nadeo_ini_path_tm_prop", "ST_nadeoIniFile_TM"), ("nadeo_ini_path_mp_prop", "ST_nadeoIniFile_MP"),
                          ("materiallib_path_prop", "ST_materialLibPath")):
            settings[key] = getattr(props, prop, "")
    except Exception:
        pass
    for key, value in settings.items():
        if not isinstance(value, str) or not value or not os.path.isabs(value):
            continue
        if key.startswith("nadeo_ini"):
            found.append((os.path.dirname(value), "<GAME_INSTALL>"))
        elif key.startswith("materiallib"):
            found.append((os.path.dirname(value), "<MATERIALLIB_DIR>"))
        elif key == "pak_extract_path":
            found.append((value, "<PAK_EXTRACT>"))
    if bpy.data.filepath:
        found.append((os.path.dirname(bpy.data.filepath), "<BLEND_DIR>"))
    out = []
    for folder, token in found:
        for f in {_slash(folder), _slash(os.path.realpath(folder))}:
            f = re.sub(r"/+", "/", f).rstrip("/")
            if len(f) > 3:                                   # never a bare drive
                out.append((f, token))
    return out


class Redactor:
    """replaces the user's folders, Windows user/PC name and author name in text"""

    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self._paths: list[tuple[re.Pattern, str]] = []
        self._words: list[tuple[re.Pattern, str]] = []
        self._bytes: list[re.Pattern] = []
        if not enabled:
            return
        paths = [(d, TOKEN_GAME) for d in _game_dirs()]
        home = os.path.expanduser("~")
        for h in {_slash(home), _slash(os.path.realpath(home))}:
            paths.append((h.rstrip("/"), "<HOME>"))
        for env in ("ONEDRIVE", "APPDATA", "LOCALAPPDATA", "TEMP"):   # may live outside the home folder
            v = os.environ.get(env)
            if v and os.path.isabs(v):
                paths.append((_slash(v).rstrip("/"), f"<{env}>"))
        # other folders the user chose (their names can contain anything)
        for folder, token in _user_folders():
            paths.append((folder, token))
        paths.sort(key=lambda p: len(p[0]), reverse=True)              # longest (most specific) first
        for path, token in paths:
            if len(path) < 4:
                continue
            parts = [re.escape(x) for x in path.split("/") if x]
            sep = r"[/\\]+"                                              # / or \ (also doubled / json-escaped)
            pattern = sep.join(parts) + r"(?![^/\\\s\"'<>|:;,)\]])"
            self._paths.append((re.compile(pattern, re.IGNORECASE), token))

        words = [(n, "<AUTHOR>") for n in _author_names()]
        for env, token in (("USERNAME", "<USER>"), ("COMPUTERNAME", "<PC>"), ("USERDOMAIN", "<PC>")):
            v = os.environ.get(env, "")
            if len(v) >= 3:
                words.append((v, token))
        try:
            words.append((os.getlogin(), "<USER>"))
        except OSError:
            pass
        seen = set()
        for word, token in sorted(words, key=lambda w: len(w[0]), reverse=True):
            if len(word) < 3 or word.lower() in seen:
                continue
            seen.add(word.lower())
            self._words.append((re.compile(r"(?<![A-Za-z0-9])" + re.escape(word) + r"(?![A-Za-z0-9])", re.IGNORECASE), token))
            for enc in ("utf-8", "utf-16-le"):              # binary files: fbx (utf-8), Gbx/Windows strings (utf-16)
                try:
                    raw = word.encode(enc)
                except UnicodeEncodeError:
                    continue
                self._bytes.append(re.compile(re.escape(raw), re.IGNORECASE))

    def text(self, s: str) -> str:
        if not self.enabled or not s:
            return s
        for pattern, token in self._paths:
            s = pattern.sub(token, s)
        for pattern, token in self._words:
            s = pattern.sub(token, s)
        return s

    def binary(self, data: bytes) -> bytes:
        """same-length masking (user/PC/author name -> xxxx): keeps length-prefixed strings and offsets valid"""
        if not self.enabled:
            return data
        for pattern in self._bytes:
            data = pattern.sub(lambda m: b"x" * len(m.group(0)), data)
        return data

    def data(self, value):
        """json-like data: strings redacted, dict keys too"""
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {self.text(str(k)): self.data(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.data(v) for v in value]
        return value


# --------------------------------------------------------------------------------------------------------------------
# report.json
# --------------------------------------------------------------------------------------------------------------------
def _sha256(path: str) -> str:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return ""


def _converter_info() -> dict:
    from .Functions import get_blendermania_dotnet_path
    exe = str(get_blendermania_dotnet_path() or "")
    info = {"build": "debug" if "/debug/" in _slash(exe) else "release" if exe else "missing",
            "override": bool(os.environ.get("BLENDERMANIA_DOTNET_OVERRIDE_PATH")),
            "sha256": _sha256(exe) if exe else ""}
    if exe and os.path.isfile(exe):
        try:
            p = subprocess.run([exe, "version"], capture_output=True, timeout=30,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            out = p.stdout.decode("utf-8", "replace").strip()
            info.update(json.loads(out) if p.returncode == 0 and out.startswith("{") else {"version": "unknown (old build)"})
        except Exception as e:
            info["version"] = f"unknown ({e})"
    return info


def _settings_summary() -> dict:
    """settings.json without its personal values: paths only as "set"/"missing", templates counted"""
    try:
        with open(PATH_DEFAULT_SETTINGS_JSON, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {"settings.json": "not found"}
    out = {}
    for key, value in data.items():
        if key == SETTINGS_AUTHOR_NAME:
            out[key] = "<set>" if value else ""
        elif isinstance(value, list):
            out[key] = f"<{len(value)} entries>"
        elif isinstance(value, str) and ("/" in value or "\\" in value):
            out[key] = "<path, exists>" if os.path.exists(value) else "<path, missing>"
        else:
            out[key] = value
    return out


def _tm_props() -> dict:
    from .Functions import get_global_props
    props = get_global_props()
    out = {}
    for prop in props.bl_rna.properties:
        name = prop.identifier
        if name == "rna_type" or "author" in name.lower():
            continue
        try:
            value = getattr(props, name)
        except Exception as e:
            value = f"<unreadable: {e}>"
        if prop.type == "POINTER":
            value = getattr(value, "name", str(value))
        elif prop.type == "COLLECTION":
            value = f"<{len(value)} entries>"
        elif hasattr(value, "__len__") and not isinstance(value, str):
            value = list(value)
        out[name] = value if isinstance(value, (int, float, bool, str, list)) or value is None else str(value)
    return out


def _system_info() -> dict:
    info = {"os": platform.platform(), "python": platform.python_version(),
            "blender": bpy.app.version_string, "blender_build": bpy.app.build_hash.decode("ascii", "replace")
            if isinstance(bpy.app.build_hash, bytes) else str(bpy.app.build_hash)}
    try:
        import gpu
        info["gpu"] = f"{gpu.platform.vendor_get()} | {gpu.platform.renderer_get()} | {gpu.platform.version_get()}"
        info["gpu_backend"] = gpu.platform.backend_type_get()
    except Exception:
        pass
    try:
        info["addons"] = sorted(bpy.context.preferences.addons.keys())
    except Exception:
        pass
    return info


def _addon_info() -> dict:
    from .Functions import AddonUpdate, is_blendermania_dotnet_installed
    from .Wiki import is_extended_active
    from .. import bl_info
    info = {"version": list(bl_info["version"]), "label": AddonUpdate.addon_version_label,
            "workflow": "Standard (V2)" if is_extended_active() else "Legacy (V1)",
            "git_checkout": os.path.isdir(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".git"))}
    try:
        from .Functions import get_global_props
        info["game"] = get_global_props().LI_gameType
    except Exception:
        pass
    info["converter_installed"] = is_blendermania_dotnet_installed()
    return info


# --------------------------------------------------------------------------------------------------------------------
# item files
# --------------------------------------------------------------------------------------------------------------------
class _Files:
    """maps the user's files to bundle paths (game tree or external/) and adds them once"""

    def __init__(self, zf: zipfile.ZipFile):
        self.zf = zf
        self.added: dict[str, str] = {}        # abs path (lower) -> token path
        self.missing: list[str] = []
        self.game_dirs = [d.lower() + "/" for d in _game_dirs()]

    def token_path(self, path: str) -> str:
        p = _slash(os.path.abspath(path))
        candidates = [p, _slash(os.path.realpath(path))]
        for c in candidates:
            for d in self.game_dirs:
                if c.lower().startswith(d):
                    return f"{TOKEN_GAME}/{c[len(d):]}"
        digest = hashlib.sha1(p.lower().encode("utf-8")).hexdigest()[:8]
        return f"{TOKEN_EXTERNAL}/{digest}_{os.path.basename(p)}"

    MASKED = (".fbx", ".gbx", ".txt", ".json", ".xml")      # files that can hold paths / names (not images)

    def write_file(self, path: str, arcname: str, redactor: "Redactor") -> None:
        if redactor.enabled and path.lower().endswith(self.MASKED):
            with open(path, "rb") as f:
                self.zf.writestr(arcname, redactor.binary(f.read()))
        else:
            self.zf.write(path, arcname)

    @staticmethod
    def arcname(token_path: str) -> str:
        return token_path.replace(TOKEN_GAME, "game", 1).replace(TOKEN_EXTERNAL, "external", 1)

    def add(self, path: str, redactor: Redactor) -> str:
        """returns the token path ("" for no path); a missing file is listed, not an error"""
        if not path:
            return ""
        key = _slash(os.path.abspath(path)).lower()
        if key in self.added:
            return self.added[key]
        token = self.token_path(path)
        if os.path.isfile(path):
            self.write_file(path, self.arcname(token), redactor)
        else:
            self.missing.append(redactor.text(token))
        self.added[key] = token
        return token


def _find_case_insensitive(path: str) -> str:
    """the converter writes *.Item.gbx, Blendermania renames it to *.Item.Gbx"""
    if os.path.isfile(path):
        return path
    folder, name = os.path.split(path)
    try:
        for entry in os.listdir(folder):
            if entry.lower() == name.lower():
                return os.path.join(folder, entry)
    except OSError:
        pass
    return path


def _add_item(zf, files: _Files, entry: dict, redactor: Redactor, keep_author: bool) -> dict:
    from .Dotnet import ConvertFbxToGbxPayload, ItemModel
    fbx = entry.get("fbx", "")
    cfg = fbx[:-4] + ".json" if fbx.lower().endswith(".fbx") else ""
    out = {"name": entry.get("name", ""), "failed": entry.get("failed", False),
           "message": redactor.text(entry.get("message", "")), "target": 0, "optimization": OPTIMIZATION_PREFER_NADEO}
    try:
        out["target"] = ConvertFbxToGbxPayload._TARGET_TO_INT[ItemModel(entry.get("target") or "Prefab")]
    except (KeyError, ValueError):
        pass

    out["fbx"] = files.add(fbx, redactor)
    out["icon"] = files.add(entry.get("icon", ""), redactor) if entry.get("icon") else ""
    gbx = entry.get("gbx", "")
    out["output"] = files.token_path(gbx) if gbx else ""                    # where the converter writes
    gbx = _find_case_insensitive(gbx) if gbx else ""
    if gbx and os.path.isfile(gbx):                                          # the user's result, for comparing
        tok = files.token_path(gbx)
        files.write_file(gbx, "user_output/" + _Files.arcname(tok), redactor)
        out["user_output"] = "user_output/" + _Files.arcname(tok)

    # config json: asset paths point into the bundle, author removed
    out["config"] = ""
    if cfg and os.path.isfile(cfg):
        with open(cfg, encoding="utf-8") as f:
            config = json.load(f)
        if not keep_author and config.get("AuthorName"):
            config["AuthorName"] = ""
        for asset in config.get("Assets") or []:
            path = asset.get("Path") or ""
            if asset.get("Type") == "GameTexture" or not os.path.isabs(path):
                continue                                                     # inside the game packs: no file
            asset["Path"] = files.add(path, redactor)
        badges = config.get("IconBadges")
        if isinstance(badges, dict) and badges.get("Directory"):
            folder = badges["Directory"]
            for png in glob.glob(os.path.join(folder, "*.png")):
                files.add(png, redactor)
            badges["Directory"] = files.token_path(folder)
        token = files.token_path(cfg)
        # same masking as the fbx: object/mesh names in both must still match
        zf.writestr(_Files.arcname(token), redactor.binary(json.dumps(config, ensure_ascii=False, indent=4).encode("utf-8")))
        files.added[_slash(os.path.abspath(cfg)).lower()] = token
        out["config"] = token
    elif cfg:
        files.missing.append(redactor.text(files.token_path(cfg)))
    return out


# --------------------------------------------------------------------------------------------------------------------
# build
# --------------------------------------------------------------------------------------------------------------------
def crash_logs() -> list[str]:
    """Blender's own crash logs (%TEMP%/<blend name>.crash.txt) of the last days, newest first"""
    found = glob.glob(os.path.join(tempfile.gettempdir(), "*.crash.txt"))
    recent = [p for p in found if time.time() - os.path.getmtime(p) < CRASH_LOG_DAYS * 86400]
    return sorted(recent, key=os.path.getmtime, reverse=True)[:MAX_CRASH_LOGS]


def build(zip_path: str, description: str = "", items: str = "NONE", include_blend: bool = False,
          hide_private: bool = True) -> dict:
    """items: NONE | FAILED | ALL (of the last convert). Returns a summary of what went in."""
    redactor = Redactor(enabled=hide_private)
    last = load_last_convert()
    summary = {"items": 0, "files": 0, "missing": [], "blend": False, "crash_logs": 0}

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        report = {
            "format": BUNDLE_FORMAT,
            "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "private_data_hidden": hide_private,
            "description": redactor.text(description),
            "addon": _addon_info(),
            "converter": _converter_info(),
            "system": _system_info(),
            "settings": _settings_summary(),
        }
        try:
            report["tm_props"] = redactor.data(_tm_props())
        except Exception as e:
            report["tm_props"] = f"<failed: {e}>"
        try:
            from .Functions import nadeo_ini_settings
            report["nadeo_ini"] = redactor.data(dict(nadeo_ini_settings))
        except Exception:
            pass
        report["blend_file"] = redactor.text(_slash(bpy.data.filepath)) or "<unsaved>"
        report["last_convert"] = {"time": last.get("time", ""),
                                  "items": [{"name": i.get("name"), "failed": i.get("failed"),
                                             "message": redactor.text(i.get("message", ""))}
                                            for i in last.get("items", [])]}

        # logs
        for src, arc in ((Log.LOG_FILE, "logs/blendermania.log"), (Log.LOG_FILE_OLD, "logs/blendermania.previous.log")):
            try:
                with open(src, encoding="utf-8", errors="replace") as f:
                    zf.writestr(arc, redactor.text(f.read()))
            except OSError:
                pass
        for i, path in enumerate(crash_logs()):
            with open(path, encoding="utf-8", errors="replace") as f:
                zf.writestr(f"logs/blender_crash_{i}.txt", redactor.text(f.read()))
            summary["crash_logs"] += 1

        # item files (opt-in)
        report["items"] = []
        if items in {"FAILED", "ALL"}:
            files = _Files(zf)
            for entry in last.get("items", []):
                if items == "FAILED" and not entry.get("failed"):
                    continue
                report["items"].append(_add_item(zf, files, entry, redactor, keep_author=not hide_private))
            libs = {e.get("material_lib") for e in last.get("items", []) if e.get("material_lib")}
            for n, lib in enumerate(sorted(libs)):
                if os.path.isfile(lib):
                    arc = "MaterialLib.txt" if n == 0 else f"MaterialLib_{n}.txt"
                    zf.write(lib, arc)
                    for it in report["items"]:
                        src = next((e for e in last["items"] if e.get("name") == it["name"]), {})
                        if src.get("material_lib") == lib:
                            it["material_lib"] = f"{TOKEN_BUNDLE}/{arc}"
            summary["items"] = len(report["items"])
            summary["files"] = len(files.added)
            summary["missing"] = files.missing
            report["missing_files"] = files.missing

        # .blend copy (opt-in): written from memory, no save handlers run
        if include_blend:
            fd, tmp = tempfile.mkstemp(suffix=".blend")
            os.close(fd)
            try:
                bpy.data.libraries.write(tmp, set(bpy.data.scenes), fake_user=True, compress=True)
                name = os.path.basename(bpy.data.filepath) or "unsaved.blend"
                zf.write(tmp, "blend/" + (name if not hide_private else redactor.text(name)))
                summary["blend"] = True
            finally:
                try:
                    os.remove(tmp)
                except OSError:
                    pass

        zf.writestr("report.json", json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return summary


def default_zip_path() -> str:
    """Items/_Blendermania/BugReports, or Blender's user folder when the game folder is unknown (never the Desktop)"""
    from .Folders import bug_reports_dir
    folder = None
    try:
        folder = bug_reports_dir()
    except Exception:
        pass
    if folder is None:
        folder = os.path.join(bpy.utils.resource_path("USER"), "blendermania_bug_reports")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(str(folder), f"Blendermania-BugReport-{datetime.now():%Y%m%d-%H%M%S}.zip")
