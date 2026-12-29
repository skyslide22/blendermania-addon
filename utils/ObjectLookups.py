"""Fast "collections of an object" / "object in the view layer" for loops over many objects.

``obj.users_collection`` scans all collections in Python (3 ms with 7000 collections) and ``view_layer.objects.get(name)``
all objects of the view layer: asked once per object, a loop gets quadratic. Inside ``object_lookups()`` the answers come
from one map instead. The map does not notice when objects or collections are linked / unlinked / created / renamed /
removed: code that does this inside it (the item export keeps one map for the whole run) calls ``changed()`` after."""
from contextlib import ContextDecorator

import bpy

from . import UiCache

_LIVE_LOOKUPS = 4       # the first lookups stay scans: building a map costs as much as a few of them
_state = {"depth": 0, "asked": 0, "users": None, "parents": None, "view_layers": {}}


class object_lookups(ContextDecorator):
    """``with object_lookups():`` or ``@object_lookups()``; nested uses share the outermost map"""
    def __enter__(self):
        if _state["depth"] == 0:
            _state.update(asked=0, users=None, parents=None, view_layers={})
        _state["depth"] += 1
        return self

    def __exit__(self, *exc):
        _state["depth"] -= 1
        if _state["depth"] == 0:
            _state.update(users=None, parents=None, view_layers={})
        return False


def changed() -> None:
    """objects or collections were linked / created / renamed / removed: the next question looks again"""
    _state.update(asked=0, users=None, parents=None, view_layers={})


def _build_users() -> dict:
    users = {}
    for col in (*bpy.data.collections, *(s.collection for s in bpy.data.scenes)):    # order of users_collection
        for obj in col.objects:
            users.setdefault(obj.as_pointer(), []).append(col)
    return {pointer: tuple(cols) for pointer, cols in users.items()}


def collections_of(obj) -> tuple:
    """``obj.users_collection``, same order"""
    if _state["depth"] == 0:
        return UiCache.collections_of(obj)
    if _state["users"] is None:
        _state["asked"] += 1
        if _state["asked"] <= _LIVE_LOOKUPS:
            return UiCache.collections_of(obj)
        _state["users"] = _build_users()
    return _state["users"].get(obj.as_pointer(), ())


def parent_names() -> dict | None:
    """collection name -> names of all its parents in bpy.data.collections order, None outside object_lookups()"""
    if _state["depth"] == 0:
        return None
    if _state["parents"] is None:
        parents = _state["parents"] = {}
        for col in bpy.data.collections:
            for child in col.children:
                parents.setdefault(child.name, []).append(col.name)
    return _state["parents"]


def in_view_layer(obj, view_layer) -> bool:
    """``view_layer.objects.get(obj.name) == obj``"""
    if _state["depth"] == 0:
        return view_layer.objects.get(obj.name) == obj
    key = view_layer.as_pointer()
    first = _state["view_layers"].get(key)
    if first is None:
        first = _state["view_layers"][key] = {}
        for o in view_layer.objects:
            first.setdefault(o.name, o)      # a linked object can have the same name: get() finds the first
    return first.get(obj.name) == obj
