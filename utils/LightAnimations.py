"""
Light animations (asset type LIGHTANIM): a material whose node tree holds one Color Ramp. Left -> right is one loop;
the game multiplies the light (color x power) with the ramp's colour. The same node tree is the preview
(UV x -> ramp -> emission), so the preview plane and the asset thumbnail show the strip.

The game reads an image strip (CPlugLight.ImageAnim). Rules found in game tests (FxResearch/LightCapabilities.md):
power-of-two width, only the bottom row counts, no alpha, one period = 512 px of an RGB image (2048 px of a gray one),
TGA or PNG. The export bakes every used animation to `<asset root>/LightAnims/<name>.tga` (512 x 8, 24 bit), so the
light's period is exactly the loop time in seconds.
"""
from __future__ import annotations

import os
import re
import struct
from pathlib import Path

import bpy

from .Folders import LIGHT_ANIMS, gbx_assets_sub

RAMP_NODE = "TM_LightAnimRamp"
DEFAULT_REL_DIR = "LightAnims"
STRIP_WIDTH = 512           # RGB: one period covers 512 px
STRIP_HEIGHT = 8

# presets are light animation templates (utils/TemplateLibrary.py, kind "light_animation"): built-in ones in
# assets/templates/light_animation/<Name>.json, own ones saved per machine. Data:
#   {"Interpolation": "CONSTANT" | "LINEAR" | "EASE" | ..., "Stops": [[position 0..1, "RRGGBB"], ...],
#    "Period": seconds (optional), "Timer": "RaceTime" | "GameTime" | "TurboRoulette" (optional)}
# Colours are the bytes the bake writes (ramp value x 255, no gamma), like the light colour in the item config.
TEMPLATE_KIND = "light_animation"
_template_items: list = []      # Blender keeps no reference to dynamic enum strings


def template_items(_self=None, _context=None):
    """enum items (id, label, description) of all light animation templates: built-in, then own"""
    from .TemplateLibrary import SOURCE_LABELS, file_entries
    _template_items[:] = [(e.id, e.label, f"{SOURCE_LABELS[e.source]} template") for e in file_entries(TEMPLATE_KIND)]
    if not _template_items:
        _template_items.append(("NONE", "No templates", ""))
    return _template_items


def read_template(entry_id: str) -> dict | None:
    from .TemplateLibrary import find_entry, read
    entry = find_entry(TEMPLATE_KIND, entry_id)
    return read(entry) if entry is not None else None


def _hex_to_rgba(text: str) -> tuple:
    text = text.strip().lstrip("#")
    return (*(int(text[i:i + 2], 16) / 255 for i in (0, 2, 4)), 1.0)


def _rgba_to_hex(rgba) -> str:
    return "".join(f"{max(0, min(255, int(round(c * 255)))):02x}" for c in rgba[:3])


def is_light_animation(mat) -> bool:
    props = getattr(mat, "tm_asset_properties", None)
    return props is not None and props.is_asset and props.asset_type == "LIGHTANIM"


def get_ramp_node(mat):
    nt = getattr(mat, "node_tree", None)
    return nt.nodes.get(RAMP_NODE) if nt is not None else None


def get_ramp(mat):
    node = get_ramp_node(mat)
    return node.color_ramp if node is not None else None


# --------------------------------------------------------------------------
# node tree (data + preview)
# --------------------------------------------------------------------------

def sync_lightanim_preview(mat) -> None:
    """UV x -> Color Ramp -> Emission. Idempotent: an existing ramp node (the animation data) is kept."""
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    ramp = nt.nodes.get(RAMP_NODE)
    keep = {RAMP_NODE}
    for node in list(nt.nodes):
        if node.name not in keep:
            nt.nodes.remove(node)
    if ramp is None:
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.name = ramp.label = RAMP_NODE
    ramp.location = (0, 0)

    coords = nt.nodes.new("ShaderNodeTexCoord")
    coords.location = (-500, 0)
    split = nt.nodes.new("ShaderNodeSeparateXYZ")
    split.location = (-280, 0)
    emission = nt.nodes.new("ShaderNodeEmission")
    emission.location = (300, 0)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (500, 0)
    nt.links.new(coords.outputs["UV"], split.inputs[0])
    nt.links.new(split.outputs["X"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], emission.inputs["Color"])
    nt.links.new(emission.outputs["Emission"], out.inputs["Surface"])
    mat.diffuse_color = (1.0, 1.0, 0.6, 1.0)     # solid view: a light-ish swatch


def set_ramp(mat, interpolation: str, stops) -> None:
    """replaces the ramp's stops: [(position 0..1, rgba), ...] (Blender keeps at most 32)"""
    if get_ramp_node(mat) is None:
        sync_lightanim_preview(mat)
    ramp = get_ramp(mat)
    ramp.interpolation = interpolation
    elements = ramp.elements
    while len(elements) > 1:
        elements.remove(elements[-1])
    elements[0].position = stops[0][0]
    elements[0].color = stops[0][1]
    for position, color in stops[1:32]:
        e = elements.new(position)
        e.color = color


def apply_template(mat, data: dict) -> None:
    """ramp from template data (only the ramp: timer/period belong to the lights)"""
    stops = [(float(p), _hex_to_rgba(c)) for p, c in data.get("Stops") or [(0.0, "ffffff")]]
    set_ramp(mat, data.get("Interpolation", "LINEAR"), sorted(stops, key=lambda s: s[0]))


def template_from(mat, light=None) -> dict:
    """template data of a light animation (+ the light's period/timer as suggestion for new lights)"""
    ramp = get_ramp(mat)
    data = {"Interpolation": ramp.interpolation,
            "Stops": [[round(e.position, 4), _rgba_to_hex(e.color)] for e in ramp.elements]}
    if light is not None:
        from ..properties.PropertyIdentifiers import LightProp
        data["Period"] = round(getattr(light, LightProp.LIGHT_ANIM_PERIOD), 4)
        data["Timer"] = getattr(light, LightProp.LIGHT_ANIM_TIMER)
    return data


def new_light_animation(name: str, template: dict | None = None):
    """local (not marked) light animation, the one-off case: lives in this blend; no template = steady white"""
    mat = bpy.data.materials.new(name)
    props = mat.tm_asset_properties
    props.is_asset = True
    props.asset_type = "LIGHTANIM"
    sync_lightanim_preview(mat)
    apply_template(mat, template or {"Interpolation": "CONSTANT", "Stops": [[0.0, "ffffff"]]})
    return mat


# --------------------------------------------------------------------------
# bake: ramp -> strip on disk
# --------------------------------------------------------------------------

def strip_pixels(mat) -> list[tuple[int, int, int]]:
    """512 RGB samples of one loop, 0..255 (the export writes colors as int(c * 255) like the light color)"""
    ramp = get_ramp(mat)
    if ramp is None:
        raise ValueError(f"light animation '{mat.name}' has no color ramp")

    def byte(v):
        return max(0, min(255, int(round(v * 255))))

    out = []
    for i in range(STRIP_WIDTH):
        r, g, b, _a = ramp.evaluate(i / STRIP_WIDTH)
        out.append((byte(r), byte(g), byte(b)))
    return out


def tga_bytes(pixels) -> bytes:
    """uncompressed 24 bit TGA, every row the same (the game reads the bottom row)"""
    header = bytes([0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0]) + struct.pack("<HHBB", len(pixels), STRIP_HEIGHT, 24, 0)
    row = b"".join(bytes((b, g, r)) for r, g, b in pixels)      # TGA stores BGR
    return header + row * STRIP_HEIGHT


def strip_rel_path(mat) -> str:
    """library-relative strip file (relative_path wins, else LightAnims/<name>.tga)"""
    rel = mat.tm_asset_properties.relative_path.strip().replace("\\", "/").lstrip("/")
    if not rel:
        rel = f"{DEFAULT_REL_DIR}/{re.sub(r'[^\w.\-]', '_', mat.name)}.tga"
    if ".." in Path(rel).parts:
        raise ValueError(f"light animation '{mat.name}': path must not contain '..': {rel}")
    return rel


def strip_path(mat) -> Path:
    from .AssetLibraryFunctions import blend_dir
    return blend_dir(mat) / strip_rel_path(mat)


SHARED_DIR = "_Blendermania/GbxAssets/LightAnims"     # relative to Items (Folders.ROOT/GBX_ASSETS/LIGHT_ANIMS)


def shared_strip_dir(items: Path, blend_path: str) -> Path:
    """one folder per .blend outside Items: Items/_Blendermania/GbxAssets/LightAnims/<blend name>_<path hash>
    (the hash keeps two files with the same name apart)"""
    import hashlib
    real = os.path.normcase(os.path.realpath(blend_path))
    key = hashlib.sha1(real.encode("utf-8")).hexdigest()[:10]
    return items / SHARED_DIR / f"{re.sub(r'[^\w.\-]', '_', Path(blend_path).stem)}_{key}"


def bake_strip(mat, item_dir: str | Path | None = None) -> Path:
    """writes the strip if its content changed; returns the real path. Raises ValueError / RuntimeError with a
    message for the user (outside the game's Items folder, no ramp).
    Where it goes (every item that uses the animation references this one file):
    - local animation in a .blend with a project: Items/<project>/_Gbx/LightAnims/<blend>/ (asset libraries excluded:
      their animations stay in the library folder, items of other files use them from there)
    - .blend inside Items: next to the .blend holding the animation (library animations: the library folder)
    - local animation in a saved .blend outside Items: Items/_Blendermania/GbxAssets/LightAnims/<blend>_<hash>/
    - unsaved .blend: next to the exported item (item_dir)"""
    from .AssetLibraryFunctions import _game_items_dir, _relative_inside
    from .AssetLibraries import is_declared
    from .Projects import active_project
    items = _game_items_dir()
    try:
        path = strip_path(mat)                           # RuntimeError if the blend isn't saved
    except RuntimeError:
        path = None
    outside = path is None or (items is not None and _relative_inside(items, path) is None)
    if mat.library is None and bpy.data.filepath and active_project() and not is_declared():
        blend = re.sub(r"[^\w.\-]", "_", Path(bpy.data.filepath).stem)
        if (root := gbx_assets_sub(LIGHT_ANIMS)) is not None:
            path, outside = root / blend / Path(strip_rel_path(mat)).name, False
    if outside and mat.library is None and items is not None:
        if bpy.data.filepath:
            path = shared_strip_dir(items, bpy.data.filepath) / Path(strip_rel_path(mat)).name
            outside = False
        elif item_dir:
            path = Path(item_dir) / strip_rel_path(mat)
            outside = _relative_inside(items, path) is None
    if path is None:
        raise RuntimeError(f"light animation '{mat.name}': save the .blend first")
    if outside:
        where = "its library .blend" if mat.library is not None else ("the item" if item_dir else "its .blend")
        raise ValueError(f"light animation '{mat.name}': {where} must be inside the Trackmania Items folder "
                         f"(the game only finds the image there): {path}")
    data = tga_bytes(strip_pixels(mat))
    try:
        if path.is_file() and path.read_bytes() == data:
            return Path(os.path.realpath(path))
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return Path(os.path.realpath(path))


# --------------------------------------------------------------------------
# import: strip on disk -> ramp
# --------------------------------------------------------------------------

def read_strip(filepath: str) -> tuple[list[tuple[float, float, float]], bool]:
    """bottom row of a TGA / PNG as 0..1 RGB + whether the file is grayscale (gray covers 2048 px per period)"""
    with open(filepath, "rb") as f:
        head = f.read(32)
    if head[:4] == b"\x89PNG":
        gray = head[25] in (0, 4)
    else:
        gray = head[2] in (3, 11) or head[16] == 8
    img = bpy.data.images.load(filepath, check_existing=False)
    try:
        w = img.size[0]
        px = img.pixels[:w * 4]                          # row 0 = bottom row in Blender
        return [tuple(px[i * 4:i * 4 + 3]) for i in range(w)], gray
    finally:
        bpy.data.images.remove(img)


def pixels_per_period(gray: bool) -> int:
    return 2048 if gray else STRIP_WIDTH


def ramp_stops_from_row(row) -> tuple[str, list]:
    """runs of equal colours -> CONSTANT stops (up to 32); anything smoother -> 32 LINEAR samples"""
    w = len(row)
    runs = [0] + [i for i in range(1, w) if max(abs(a - b) for a, b in zip(row[i], row[i - 1])) > 1 / 255]
    if len(runs) <= 32:
        return "CONSTANT", [(i / w, (*row[i], 1.0)) for i in runs]
    n = 32
    return "LINEAR", [(k / (n - 1), (*row[min(w - 1, round(k * (w - 1) / (n - 1)))], 1.0)) for k in range(n)]


def light_animation_from_strip(filepath: str, name: str | None = None):
    """new local light animation from an image strip; returns (material, loop scale): the light's period times
    the scale is the real loop time (a strip that isn't 512 px RGB loops faster or slower than its period)"""
    row, gray = read_strip(filepath)
    interpolation, stops = ramp_stops_from_row(row)
    mat = new_light_animation(name or Path(filepath).stem)
    set_ramp(mat, interpolation, stops)
    return mat, len(row) / pixels_per_period(gray)
