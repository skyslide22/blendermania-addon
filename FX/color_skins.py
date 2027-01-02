"""Color skins of the map editor for fx (Nadeo's sparklers and items with the option FX Color Skins).

A skin is a zip with a Skin.json in Skins/Stadium/Sparkler; it only holds a hue and a lightness, which the game puts into
LinearHue01 (U14) and HueLightness (U15) of the emitter nodes. No bpy here."""
import colorsys
import re
import zipfile
from pathlib import Path

SPARKLER_SKINS = "Stadium\\Sparkler\\"      # skin folder of Nadeo's sparklers, below Skins
GAME_SKINS = ("[Autumn]", "[Spring]", "[Summer]", "[Winter]", "Aqua", "Blue", "Green", "Lime", "Marine", "Orange", "Pink", "Purple",
              "Red", "White", "Yellow")     # names the game has itself
_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_SKIN_JSON = ('{{\r\n    "ClassId": "ClassicSkin",\r\n\tFxSystem = {{\r\n\t\tEmitterLinearHue01 = {:.3f}\r\n'
              '\t\tEmitterHueLightness = {:.3f}\r\n\t}}\r\n}}')


def hue_to_rgb(hue: float, lightness: float) -> tuple:
    return colorsys.hls_to_rgb(hue, lightness, 1.0)


def rgb_to_hue(rgb, hue: float = 0.0) -> tuple:
    """(hue, lightness); ``hue`` is kept for grey, white and black"""
    h, lightness, saturation = colorsys.rgb_to_hls(*(min(max(c, 0.0), 1.0) for c in rgb))
    return (h if saturation > 0.001 else hue), lightness


def clean_name(name: str) -> str:
    name = name.strip()
    return name[:-4].strip() if name.lower().endswith(".zip") else name


def name_error(name: str) -> str:
    """why ``name`` can't be the name of a skin ('' = fine)"""
    name = clean_name(name)
    if not name:
        return "Enter a name"
    if _INVALID.search(name) or name.endswith("."):
        return "The name has characters that are not allowed in file names"
    if name.lower() in (n.lower() for n in GAME_SKINS):
        return "The game already has a skin with this name"
    return ""


def url_error(url: str) -> str:
    return "" if not url.strip() or re.match(r"https?://\S+$", url.strip()) else "The link must start with http:// or https://"


def skin_path(skins_dir, name: str) -> Path:
    return Path(skins_dir, *SPARKLER_SKINS.strip("\\").split("\\"), clean_name(name) + ".zip")


def link_path(skin: Path) -> Path:
    """file next to the skin with the link other players' games download it from"""
    return skin.with_name(skin.name + ".loc")


def write_skin(skin: Path, hue: float, lightness: float, url: str = "") -> None:
    skin.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(skin, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Skin.json", _SKIN_JSON.format(hue, lightness))
    if url.strip():
        link_path(skin).write_text(url.strip(), encoding="utf-8")
