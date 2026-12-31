"""LodZMin values an fx reads while the car stands at the race start, one per camera (variables StartViewA..G of the variable
template "Race Clock for One Place"). They belong to one position of the fx and one race start.

LodZMin = zoom * (metres from the camera to the fx - 1), zoom = tan(field of view / 2) / 2. Camera places measured in game by
another map builder; heights and zooms agree with our own values (FxResearch/findings.md)."""
import math
import re

# metres above the car, metres ahead of it, field of view (degrees)
START_CAMERAS = (
    (3.292, -5.0, 75.0),        # A: camera 1
    (1.995, -3.0, 75.0),        # B: camera 1 alternative
    (2.197, -4.5, 75.0),        # C: camera 2
    (1.499, -3.2, 70.0),        # D: camera 2 alternative
    (1.5, 0.7, 80.0),           # E: camera 3
    (0.935, -0.03, 75.0),       # F: camera 3 alternative
    (1.99, -2.91, 70.0),        # G: camera 2 alternative, the first 1.4 s after a restart
)
VIEW_NAMES = tuple(f"StartView{c}" for c in "ABCDEFG")
_VIEW = re.compile(r"^StartView([A-G])(\d*)$")       # a second set of the template has a number at the end


def start_views(fx, car, yaw: float) -> list:
    """LodZMin per start camera. ``fx`` / ``car``: positions in Trackmania axes (metres, y = up), ``yaw``: direction the car
    looks in radians (0 = +z, pi / 2 = +x)"""
    ahead = (math.sin(yaw), 0.0, math.cos(yaw))
    out = []
    for up, forward, fov in START_CAMERAS:
        camera = (car[0] + ahead[0] * forward, car[1] + up, car[2] + ahead[2] * forward)
        out.append(max(0.0, math.dist(camera, fx) - 1.0) * math.tan(math.radians(fov / 2)) / 2)
    return out


def view_values(names, views) -> dict:
    """{variable name: value} for every StartView variable in ``names``"""
    out = {}
    for name in names:
        m = _VIEW.match(name or "")
        if m:
            out[name] = views["ABCDEFG".index(m[1])]
    return out
