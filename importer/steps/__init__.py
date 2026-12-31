"""Config sections -> Blendermania properties.

A step is a module with
    SECTIONS: tuple[str, ...]          top-level ItemConfig keys it handles
    def apply(ctx: ItemImportContext)  reads ctx.config, writes the collection / objects / materials

Steps run in STEPS order (materials before meshes: mesh steps may look at ctx.materials). A failing step is
reported and the others still run. Config keys that carry data but are claimed by no step are reported as
"not imported yet", so adding support for a section is: new module here + add it to STEPS.
"""
from __future__ import annotations

import traceback

from . import attachments, item, lights, materials, meshes, moving_groups, particle_fx, patches, placement, trees, variants

STEPS = (
    item,
    placement,
    materials,
    meshes,
    variants,        # before everything that nests inside a variant collection
    moving_groups,
    trees,
    lights,
    particle_fx,
    attachments,
    patches,
)

# metadata that needs no step (or is only meaningful to the converter)
IGNORED_SECTIONS = {"Version", "Type", "Collection", "AuthorName", "Generator", "ConversionOptions", "MovingMeshSharing", "DiscardAttachedCollision"}


def handled_sections() -> set[str]:
    out = set(IGNORED_SECTIONS)
    for step in STEPS:
        out.update(getattr(step, "SECTIONS", ()))
    return out


def run_all(ctx) -> None:
    for step in STEPS:
        try:
            step.apply(ctx)
        except Exception as e:  # keep importing the rest, the user gets a partial item + the error
            traceback.print_exc()
            ctx.warn(f"{step.__name__.rsplit('.', 1)[-1]} step failed: {e}")
    report_unhandled(ctx)


def report_unhandled(ctx) -> None:
    handled = handled_sections()
    for key in ctx.config.data:
        if key not in handled and ctx.config.is_set(key):
            ctx.warn(f"'{key}' is not imported yet")
