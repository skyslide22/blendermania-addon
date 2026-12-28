"""Lookups shared by all panels while the UI draws, and lists kept until something changes (``Kept``).

Blender has no fast "parent of a collection" / "collections of an object": both are scans over all collections in
Python (3 / 2 ms with 3000 collections) and the panels ask hundreds of times per redraw (0.5 - 1 s per sidebar redraw
in a big file). Drawing code can not change data, so inside ``drawing()`` the answers come from one map that is kept
until collections change. Operators, handlers and the export never see it: they change data and need live answers.

``Kept`` is for code that runs on every preview frame: a frame must cost what is visible, never what is in the file.
Blender reports every change that matters here to depsgraph_update_post (tested in 5.3: visibility toggles, and
collection links / renames even inside excluded collections), so nothing is looked up again while nothing changed."""
import functools
import time

import bpy
from bpy.app.handlers import persistent

_MAX_AGE = 10.0         # s, upper limit for changes no handler reports
_depth = [0]
_SAME_REDRAW = 0.002    # s, panels of one redraw follow each other: the data blocks are counted once (a slow walk)
_store = {"key": None, "born": 0.0, "left": 0.0, "memo": {}}


class drawing:
    """``with drawing():`` around code that only reads (panel draw / poll, viewport overlays)"""
    def __enter__(self):
        if _depth[0] == 0:
            now = time.perf_counter()
            if _store["key"] is None or now - _store["left"] > _SAME_REDRAW:
                key = (len(bpy.data.collections), len(bpy.data.objects))
                if key != _store["key"] or now - _store["born"] > _MAX_AGE:
                    _store.update(key=key, born=now, memo={})
        _depth[0] += 1
        return self

    def __exit__(self, *exc):
        _depth[0] -= 1
        if _depth[0] == 0:
            _store["left"] = time.perf_counter()
        return False


_stamps = {"any": 0, "collections": 0}     # counted up by the handlers below


class Kept:
    """one value, built again only after a change: at once when collections changed, other changes (moved objects,
    edited settings, visibility) at most every ``throttle`` seconds (0 = at once)"""
    def __init__(self, throttle: float = 0.0):
        self.throttle = throttle
        self.clear()

    def clear(self) -> None:
        self._key, self._any, self._collections, self._born, self._value = None, -1, -1, 0.0, None

    def get(self, key, build):
        now = time.monotonic()
        if self._key == key and self._collections == _stamps["collections"] \
                and (self._any == _stamps["any"] or now - self._born <= self.throttle):
            return self._value
        self._any, self._collections = _stamps["any"], _stamps["collections"]
        self._value = build()
        self._key, self._born = key, now
        return self._value


def active() -> bool:
    return _depth[0] > 0


def clear() -> None:
    _store["key"] = None
    _store["memo"] = {}


def memo(key, build):
    """``build()``, remembered under ``key`` while the UI draws; just called otherwise"""
    if not active():
        return build()
    m = _store["memo"]
    if key not in m:
        m[key] = build()
    return m[key]


def _build_parents(scene) -> dict:
    parents = {}
    for c in list(scene.collection.children_recursive) + list(bpy.data.collections):   # order of get_parent_collection
        for child in c.children:
            parents.setdefault(child.as_pointer(), c)
    return parents


def parent_of(col, scene):
    """parent of ``col`` as get_parent_collection finds it; only valid while ``active()``"""
    return memo(("parents", scene.as_pointer()), lambda: _build_parents(scene)).get(col.as_pointer())


def collections_of(obj) -> tuple:
    """``obj.users_collection`` (a scan over all collections)"""
    return memo(("users", obj.as_pointer()), lambda: obj.users_collection)


@persistent
def _on_depsgraph(scene=None, depsgraph=None):
    _stamps["any"] += 1
    if depsgraph is None or depsgraph.id_type_updated("COLLECTION"):
        _stamps["collections"] += 1
        clear()


@persistent
def _on_frame(*_args):
    _stamps["any"] += 1          # animated visibility / transforms


@persistent
def _on_reload(*_args):
    _stamps["any"] += 1
    _stamps["collections"] += 1
    clear()


_HANDLERS = (("depsgraph_update_post", _on_depsgraph), ("frame_change_post", _on_frame), ("load_pre", _on_reload), ("load_post", _on_reload),
             ("undo_pre", _on_reload), ("undo_post", _on_reload), ("redo_pre", _on_reload), ("redo_post", _on_reload))

# ---- panels: every callback of the addon's panels / menus runs inside drawing() (lists are drawn by a panel)
_CALLBACKS = ("poll", "draw", "draw_header", "draw_header_preset")     # all (self or cls, context)


def _wrapped(fn):
    @functools.wraps(fn)
    def run(self, context):          # Blender checks the number of arguments at registration
        with drawing():
            return fn(self, context)
    run._ui_cached = True
    return run


def _subclasses(cls):
    for c in cls.__subclasses__():
        yield c
        yield from _subclasses(c)


def wrap_panels(package: str) -> None:
    """call BEFORE the classes are registered: Blender keeps the callbacks it found at registration, replacing them
    later crashes it (access violation in bpy_class_call)"""
    for base in (bpy.types.Panel, bpy.types.Menu):
        for cls in set(_subclasses(base)):
            if not cls.__module__.startswith(package + ".") or getattr(cls, "is_registered", False):
                continue
            for name in _CALLBACKS:
                owner = next((c for c in cls.__mro__ if name in c.__dict__), None)
                if owner is None or not (owner.__module__ or "").startswith(package + "."):
                    continue                        # Blender's own default
                raw = owner.__dict__[name]
                fn = raw.__func__ if isinstance(raw, (classmethod, staticmethod)) else raw
                if getattr(fn, "_ui_cached", False) or getattr(getattr(fn, "__code__", None), "co_argcount", 0) != 2:
                    continue
                new = _wrapped(fn)
                setattr(owner, name, type(raw)(new) if fn is not raw else new)


def register(package: str) -> None:
    for name, fn in _HANDLERS:
        hs = getattr(bpy.app.handlers, name)
        if fn not in hs:
            hs.append(fn)
    wrap_panels(package)


def unregister() -> None:
    for name, fn in _HANDLERS:
        hs = getattr(bpy.app.handlers, name)
        if fn in hs:
            hs.remove(fn)
    clear()
