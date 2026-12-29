"""
Sound assets (asset type SOUND): like Bitmap, with audio instead of an image.

- The audio file is the source: stored once in the library (``Sound/Audio``, next to the library .blend inside Items) and
  recorded on a ``bpy.types.Sound`` (``snd.tm_sound_asset``). Replacing it later changes the sound in game without
  re-exporting the item (the item references the .Sound.Gbx, the .Sound.Gbx references the audio).
- The addon writes the ``.Sound.Gbx`` wrapper (dotnet ``convert-asset``, AssetType Sound) with the asset's settings.
- Game ready = 16-bit PCM .wav, 44.1 kHz, mono (what the game's own sounds use, tested in items). Anything else is
  converted by Blender's ``aud`` when imported; the converted .wav is then a generated file.
- Game sounds: a game .Sound.Gbx (pak extract) is copied with its referenced files and used as it is
  (``props.sound.game_sound``), no wrapper written.

In game (FxResearch rounds 15-18): fx SoundEmitter nodes (EffectNode Type 5) play it, U17 = 1 = once per rising
condition.
"""
import os
import re
import shutil
import wave
from pathlib import Path

import bpy

from .AssetLibraryFunctions import blend_dir, sha256_file, _relative_inside

DEFAULT_REL_SOUND_DIR = "Sound"              # written .Sound.Gbx files
DEFAULT_REL_AUDIO_DIR = "Sound/Audio"        # audio store
DEFAULT_REL_GAME_SOUND_DIR = "Sound/Game"    # copied game sounds (mirrored with their refs)
AUDIO_EXTENSIONS = (".wav", ".ogg", ".mp3", ".flac", ".aif", ".aiff", ".m4a")
GAME_RATE = 44100

MODES = [
    ("Spatialised", "3D", "Positional: comes from the fx, louder near it (game default for car sounds)"),
    ("Direct_w__attenuation", "2D, distance", "Not positional, but quieter with distance"),
    ("Direct", "2D", "Same volume everywhere (like UI sounds)"),
]


# --------------------------------------------------------------------------
# Audio format
# --------------------------------------------------------------------------

def audio_format(path) -> tuple | None:
    """(channels, bits, rate) of a PCM .wav, None for anything else or unreadable files"""
    if Path(path).suffix.lower() != ".wav":
        return None
    try:
        with wave.open(str(path), "rb") as w:
            return w.getnchannels(), w.getsampwidth() * 8, w.getframerate()
    except (wave.Error, EOFError, OSError):
        return None


def is_game_ready(path) -> bool:
    return audio_format(path) == (1, 16, GAME_RATE)


def stereo_files(mat) -> list[Path]:
    """audio files of a 3D sound asset that have more than one channel: the game plays them SILENT (tested in game,
    FxSound8 S1). [] for 2D sounds (Mode Direct: stereo works)."""
    s = mat.tm_asset_properties.sound
    if not s.game_sound and s.mode == "Direct":
        return []
    out = []
    for f in all_audio_files(mat):
        fmt = audio_format(f) if f is not None and f.is_file() else None
        if fmt is not None and fmt[0] > 1:
            out.append(f)
    return out


def describe_format(path) -> str:
    fmt = audio_format(path)
    if fmt is None:
        return Path(path).suffix.lstrip(".").upper() or "?"
    ch, bits, rate = fmt
    return f"WAV {bits}-bit {rate / 1000:g} kHz {'mono' if ch == 1 else f'{ch} channels'}"


def audio_length(path) -> float:
    """seconds (0 if unknown)"""
    try:
        import aud
        s = aud.Sound(str(path))
        rate = s.specs[0] or GAME_RATE
        return s.length / rate
    except Exception:
        return 0.0


def convert_to_game_wav(src, dst) -> None:
    """any audio Blender can read -> 16-bit mono 44.1 kHz .wav"""
    import aud
    s = aud.Sound(str(src))
    if s.specs[0] != GAME_RATE:
        s = s.resample(GAME_RATE, True)
    if s.specs[1] != 1:
        s = s.rechannel(1)
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    s.write(str(dst), rate=GAME_RATE, channels=1, format=aud.FORMAT_S16, container=aud.CONTAINER_WAV)


# --------------------------------------------------------------------------
# Audio store (records on bpy.types.Sound as snd.tm_sound_asset)
# --------------------------------------------------------------------------

def local_sound_records():
    return [s for s in bpy.data.sounds if s.library is None and s.tm_sound_asset.is_managed]


def resolve_sound_file(snd) -> Path:
    return blend_dir(snd) / snd.tm_sound_asset.rel_path


def sound_poll(self, snd):
    return snd.tm_sound_asset.is_managed


def _safe(name: str) -> str:
    return re.sub(r"[^\w.\-]", "_", name)


def _store_file(root: Path, name: str, sha: str) -> Path:
    store = root / DEFAULT_REL_AUDIO_DIR
    store.mkdir(parents=True, exist_ok=True)
    cand = store / _safe(name)
    if cand.exists() and sha256_file(cand) != sha:
        cand = store / f"{cand.stem}_{sha[:8]}{cand.suffix}"
    return cand


def _make_record(dst: Path, rel: str, sha: str, source_sha: str, original_name: str, converted: bool):
    snd = bpy.data.sounds.load(str(dst), check_existing=True)
    snd.filepath = "//" + rel
    snd.use_fake_user = True
    rec = snd.tm_sound_asset
    rec.is_managed = True
    rec.sha256 = sha
    rec.source_sha256 = source_sha
    rec.rel_path = rel
    rec.original_name = original_name
    rec.converted = converted
    return snd


def import_audio_file(filepath):
    """Register an audio file in the store, return (sound record, created_new, converted).
    Game-ready .wav inside the library: used in place. Other game-ready .wav: copied into the store.
    Anything else: converted into the store."""
    src = Path(filepath)
    if not src.is_file():
        raise FileNotFoundError(src)
    root = blend_dir()
    source_sha = sha256_file(src)
    for snd in local_sound_records():
        rec = snd.tm_sound_asset
        if source_sha in (rec.source_sha256, rec.sha256) and resolve_sound_file(snd).is_file():
            return snd, False, rec.converted

    if is_game_ready(src):
        rel = _relative_inside(root, src)
        if rel is None:
            dst = _store_file(root, src.name, source_sha)
            if not dst.exists():
                shutil.copy2(src, dst)
            rel = dst.relative_to(root).as_posix()
        else:
            dst = src
        return _make_record(dst, rel, source_sha, source_sha, src.name, False), True, False

    dst = _store_file(root, src.stem + ".wav", source_sha)
    convert_to_game_wav(src, dst)
    rel = dst.relative_to(root).as_posix()
    return _make_record(dst, rel, sha256_file(dst), source_sha, src.name, True), True, True


def purge_unused_sounds(delete_files=False) -> int:
    used = set()
    for m in bpy.data.materials:
        if m.tm_asset_properties.is_asset and m.tm_asset_properties.asset_type == "SOUND":
            s = m.tm_asset_properties.sound
            used.add(s.audio)
            used.update(v.audio for v in s.variations)
    removed = 0
    for snd in local_sound_records():
        if snd in used:
            continue
        if delete_files and bpy.data.filepath:
            f = resolve_sound_file(snd)
            if f.is_file() and _relative_inside(blend_dir() / DEFAULT_REL_AUDIO_DIR, f):   # only files of the store
                f.unlink()
        bpy.data.sounds.remove(snd)
        removed += 1
    return removed


# --------------------------------------------------------------------------
# Game sounds: copy a .Sound.Gbx with the files it references
# --------------------------------------------------------------------------

_REF_NAME = re.compile(rb"[\w.\-]+\.(?:wav|ogg|gbx)", re.I)


def _find_ref(name: str, start: Path, levels: int = 2) -> Path | None:
    """a file a .Sound.Gbx references by name: its folder first, then up to ``levels`` parents"""
    d = start
    for _ in range(levels + 1):
        for dirpath, _dirs, files in os.walk(d):
            for f in files:
                if f.lower() == name.lower():
                    return Path(dirpath) / f
        d = d.parent
    return None


def import_game_sound(filepath) -> tuple[str, list[str]]:
    """Copy a game .Sound.Gbx and its referenced files (wav / ogg / FuncKeys...) into the library, keeping their
    relative folders. Returns (library-relative path of the copied .Sound.Gbx, missing reference names)."""
    src = Path(filepath)
    if not src.is_file():
        raise FileNotFoundError(src)
    root = blend_dir()
    base = src.parent.parent.parent                 # refs may point up to 2 folders above the .Sound.Gbx
    dest_root = root / DEFAULT_REL_GAME_SOUND_DIR
    dst = dest_root / src.relative_to(base)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    missing = []
    for name, f in _references(src):
        if f is None:
            missing.append(name)
            continue
        try:
            out = dest_root / f.relative_to(base)
        except ValueError:
            missing.append(f"{name} (outside {base})")
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        if not out.exists() or out.stat().st_size != f.stat().st_size:
            shutil.copy2(f, out)
    return dst.relative_to(root).as_posix(), missing


def game_sound_file(game_sound: str, mat=None) -> Path:
    """the .Sound.Gbx of a used-as-is sound: relative to the library of ``mat`` (copied game sound) or absolute
    (imported item)"""
    p = Path(game_sound)
    return p if p.is_absolute() else blend_dir(mat) / p


def game_sound_audio(game_sound: str, mat=None) -> list[Path]:
    """audio files a used-as-is .Sound.Gbx references (for the preview / Play button)"""
    gbx = game_sound_file(game_sound, mat)
    if not gbx.is_file():
        return []
    return [f for name, f in _references(gbx) if f is not None and name.lower().endswith((".wav", ".ogg"))]


def _references(gbx: Path) -> list[tuple[str, Path | None]]:
    """(file name, existing file or None) of every file a .Sound.Gbx references: the reference table (exact relative
    paths), else names found in the file (searched in its folder and 2 parents)"""
    from .EmbedSize import read_gbx_references
    exact = read_gbx_references(str(gbx))
    if exact:
        return [(Path(p).name, Path(p) if os.path.isfile(p) else _find_ref(Path(p).name, gbx.parent)) for p in exact]
    names = sorted({n.decode() for n in _REF_NAME.findall(gbx.read_bytes())} - {gbx.name})
    return [(n, _find_ref(n, gbx.parent)) for n in names if n.lower() != gbx.name.lower()]


# --------------------------------------------------------------------------
# Asset helpers
# --------------------------------------------------------------------------

def sound_gbx_rel_path(mat, safe_name: str) -> str:
    """library-relative .Sound.Gbx of a sound asset: the copied game file, else the written wrapper"""
    s = mat.tm_asset_properties.sound
    if s.game_sound:
        return s.game_sound
    return f"{DEFAULT_REL_SOUND_DIR}/{safe_name}.Sound.Gbx"


def sound_source_file(mat) -> Path | None:
    """file the asset plays: its audio record, or the first audio of a game sound"""
    s = mat.tm_asset_properties.sound
    if s.game_sound:
        files = game_sound_audio(s.game_sound, mat)
        return files[0] if files else None
    if s.audio is None:
        return None
    return resolve_sound_file(s.audio)


def variation_files(mat) -> list[Path]:
    """audio files of the asset's variations (own audio only), missing ones included"""
    s = mat.tm_asset_properties.sound
    if s.game_sound:
        return []
    return [resolve_sound_file(v.audio) for v in s.variations if v.audio is not None]


def all_audio_files(mat) -> list[Path]:
    """every file the asset can play: the main audio first, then the variations / the game sound's files"""
    s = mat.tm_asset_properties.sound
    if s.game_sound:
        return game_sound_audio(s.game_sound, mat)
    main = sound_source_file(mat)
    return ([main] if main is not None else []) + variation_files(mat)


def sound_to_config(mat, audio_file: str) -> dict:
    """SoundConfig payload of blendermania-dotnet (Converters/SoundConverter.cs). Variations or random pitch /
    volume make it a multi sound (CPlugSoundMulti)."""
    s = mat.tm_asset_properties.sound
    cfg = {
        "AudioFile": audio_file,
        "Mode": s.mode,
        "Volume": 10.0 ** (s.volume_db / 20.0),
        "Pitch": s.pitch,
        "IsLooping": s.looping,
        "RefDistance": s.ref_distance,
        "MaxDistance": s.max_distance if s.use_max_distance else -1.0,
        "RolloffFactor": s.rolloff,
        "EnableDoppler": s.doppler,
        "FadePlayDuration": s.fade_in,
        "FadeStopDuration": s.fade_out,
    }
    extra = [str(f) for f in variation_files(mat)]
    if extra or s.pitch_variance > 0 or s.volume_variance > 0:
        cfg.update(AdditionalAudioFiles=extra, InputMapping=s.pick if extra else "Direct",
                   PitchVariance=s.pitch_variance, VolumeVariance=s.volume_variance, AvoidDuplicates=s.avoid_repeats)
    return cfg


def pick_audio(mat, intensity: float = -1.0, last: Path | None = None) -> Path | None:
    """file the game would play now (preview / Play button): By Intensity with U22 <= 0 = the first file, else
    random (avoid repeats like the game; game sounds with several files: random too)"""
    import random
    files = [f for f in all_audio_files(mat) if f is not None and f.is_file()]
    if not files:
        return None
    s = mat.tm_asset_properties.sound
    if len(files) == 1:
        return files[0]
    if not s.game_sound and s.pick == "Scale" and intensity <= 0.0:
        return files[0]
    choices = [f for f in files if f != last] if s.avoid_repeats and len(files) > 1 else files
    return random.choice(choices)


# --------------------------------------------------------------------------
# Playback (asset panel Play button, fx preview)
# --------------------------------------------------------------------------

_device = [None]
_handles: dict = {}        # key -> aud.Handle
_factories: dict = {}      # path -> (mtime, aud.Sound) (buffered, cheap to restart)


def _aud_device():
    if _device[0] is None:
        import aud
        _device[0] = aud.Device()
    return _device[0]


def _factory(path):
    import aud
    path = str(path)
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    hit = _factories.get(path)
    if hit is None or hit[0] != mtime:
        try:
            hit = (mtime, aud.Sound(path).cache())
        except Exception:
            return None
        _factories[path] = hit
    return hit[1]


def play(key, path, volume_db=0.0, pitch=1.0, loop=False, fade_in=0.0) -> bool:
    """(re)start ``path`` under ``key``; False if it can't be played"""
    stop(key)
    try:
        fac = _factory(path)
        if fac is None:
            return False
        if fade_in > 0.0:
            fac = fac.fadein(0.0, fade_in)
        h = _aud_device().play(fac)
    except Exception as e:
        print(f"Blendermania: can't play {path}: {e}")
        return False
    h.volume = 10.0 ** (volume_db / 20.0)
    h.pitch = pitch
    h.loop_count = -1 if loop else 0
    _handles[key] = h
    return True


_last_pick: dict = {}


def play_asset(key, mat, volume_factor=1.0, pitch_factor=1.0, intensity=-1.0) -> bool:
    """play a SOUND asset like the game: a variation picked, the asset's volume / pitch / random variation /
    fade-in applied (copied game sounds: as they are). ``volume_factor`` / ``pitch_factor`` / ``intensity``: the
    fx node's U19 / 4, U21, U22."""
    import math
    import random
    if volume_factor <= 0.0:
        return False
    try:
        src = pick_audio(mat, intensity, _last_pick.get(key))
    except RuntimeError:
        return False
    if src is None:
        return False
    _last_pick[key] = src
    s = mat.tm_asset_properties.sound
    if s.game_sound:
        volume, pitch, fade = 0.0, 1.0, 0.0
    else:
        volume, pitch, fade = s.volume_db, s.pitch, s.fade_in
        if s.volume_variance > 0.0:
            volume += 20.0 * math.log10(max(0.05, 1.0 + random.uniform(-s.volume_variance, s.volume_variance)))
        if s.pitch_variance > 0.0:
            pitch *= 1.0 + random.uniform(-s.pitch_variance, s.pitch_variance)
    return play(key, src, volume + 20.0 * math.log10(volume_factor), pitch * max(pitch_factor, 0.01),
                loop=False, fade_in=fade)


def is_playing(key) -> bool:
    h = _handles.get(key)
    if h is None:
        return False
    try:
        import aud
        return h.status == aud.STATUS_PLAYING
    except Exception:
        return False


def stop(key, fade=0.0) -> None:
    """stop the sound of ``key``; ``fade`` > 0: fade out over that many seconds (the game's FadeStop)"""
    h = _handles.pop(key, None)
    if h is None:
        return
    if fade > 0.0:
        try:
            _fade_out(h, fade)
            return
        except Exception:
            pass
    try:
        h.stop()
    except Exception:
        pass


def _fade_out(h, seconds: float) -> None:
    import time
    start, volume = time.monotonic(), h.volume

    def tick():
        k = (time.monotonic() - start) / seconds
        try:
            if k >= 1.0:
                h.stop()
                return None
            h.volume = volume * (1.0 - k)
        except Exception:
            return None
        return 0.03
    bpy.app.timers.register(tick, first_interval=0.0)


def stop_all(prefix=None) -> None:
    for key in [k for k in _handles if prefix is None or (isinstance(k, tuple) and k[0] == prefix)]:
        stop(key)
