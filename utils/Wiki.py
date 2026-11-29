"""Wiki links, workflow names (Standard / Legacy) and converter names.

Internal keys stay "extended" (Standard, Achioto Gbx Converter) and "classic" (Legacy, Legacy Nadeo Importer).

Names, game support and page names come from the generated WikiPages.py
(WikiTools/build_wiki.py, outside this repo), so renaming a workflow or a wiki page
never needs code changes here.
"""
from .WikiPages import WIKI_URL, WIKI_TOPICS, WORKFLOW_NAMES, WORKFLOW_CONVERTERS, WORKFLOW_SUPPORT, WORKFLOW_RELEASE_STATE

CLASSIC = "classic"
EXTENDED = "extended"

NAME_CLASSIC = WORKFLOW_NAMES[CLASSIC]
NAME_EXTENDED = WORKFLOW_NAMES[EXTENDED]
CONVERTER_CLASSIC = WORKFLOW_CONVERTERS[CLASSIC]      # "Legacy Nadeo Importer"
CONVERTER_EXTENDED = WORKFLOW_CONVERTERS[EXTENDED]    # "Achioto Gbx Converter"


def is_extended_active() -> bool:
    from .Functions import get_global_props
    try:
        return bool(get_global_props().CB_blendermaniaV2)
    except Exception:
        return False


def wiki_url(topic: str = "", extended: bool = None, anchor: str = "") -> str:
    """URL of the wiki page for a topic (see WIKI_TOPICS) in the given or active workflow.

    Falls back to the other workflow's page, then to Home. The anchor is only used when
    the page of the requested workflow exists (anchors differ between pages).
    """
    if extended is None:
        extended = is_extended_active()
    pages = WIKI_TOPICS.get(topic, {})
    page = pages.get(EXTENDED if extended else CLASSIC)
    if page is None:
        page = next(iter(pages.values()), "Home")
        anchor = ""
    return f"{WIKI_URL}/{page}" + (f"#{anchor}" if anchor else "")


def support_status(workflow: str, game: str) -> str:
    """recommended | works | untested | unsupported (game: "tm2020" / "maniaplanet")"""
    return WORKFLOW_SUPPORT.get(workflow, {}).get(game, "unsupported")


def workflow_label(workflow: str) -> str:
    state = WORKFLOW_RELEASE_STATE.get(workflow, "")
    return f"{WORKFLOW_NAMES[workflow]} ({state})" if state else WORKFLOW_NAMES[workflow]
