import bpy
import webbrowser

from ..utils.Constants import ICON_INFO
from ..utils.Wiki import WIKI_URL, wiki_url

class OT_UIWikiLink(bpy.types.Operator):
    """export and or convert an item"""
    bl_idname = "view3d.bm_wiki_link"
    bl_description = "Open wiki"
    bl_label = "Open wiki"
    
    wiki_link : bpy.props.StringProperty(name="wiki_link")
    topic     : bpy.props.StringProperty(name="topic", description="wiki topic (utils/WikiPages.py), page of the active workflow")

    def execute(self, context):
        url = wiki_url(self.topic) if self.topic else f"{WIKI_URL}/{self.wiki_link}"
        webbrowser.open(url, new=2)

        return {"FINISHED"}


def add_ui_wiki_icon(ui: bpy.types.UILayout, wiki_link: str = "", topic: str = ""):
    ot = ui.operator(OT_UIWikiLink.bl_idname, text="", icon=ICON_INFO)
    ot.wiki_link = wiki_link
    ot.topic = topic
    return