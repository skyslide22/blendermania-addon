"""Item import: ItemConfig (.json) + scene (.glb/.gltf) -> Blendermania item collection.

The reverse of the V2 export. TM_GenericMapping's GbxFbxConverter turns an *.Item.Gbx into the same two files
(blendermania-dotnet ``convert-gbx-to-gltf``), so every input ends up as a glTF + config pair.

Pipeline (``session.ImportSession.import_file``):

1. ``sources``   path -> ``ImportBundle`` (glb + config). One resolver per file kind, picked by file name.
                 Add a kind (e.g. a zipped item) = one ``@register_source`` function.
2. ``scene``     glTF -> objects in a new item collection, glTF names mapped back to config names.
3. ``steps``     config sections -> Blendermania properties, one module per section, run in ``STEPS`` order.
                 Every step declares the config sections it handles (``SECTIONS``); sections that are set in a
                 config but handled by no step are reported as "not imported yet" automatically.
                 Add a feature (lights, moving groups, variants, ...) = a new step module + one line in
                 ``steps/__init__.py``.

Multi import / maps: an ``ImportSession`` caches imported items by source file and materials by their
config identity, so importing many files (or a map that places the same item many times) creates each item
and material once. A map importer would resolve its items through ``ImportSession.import_file`` and place
collection instances of ``ImportResult.collection`` (see ``session.ImportSession.instance``).
"""
from __future__ import annotations

_registered = False


def register():
    global _registered
    if _registered:
        return
    from . import props
    props.register()
    _registered = True


def unregister():
    global _registered
    if not _registered:
        return
    from . import props
    props.unregister()
    _registered = False
