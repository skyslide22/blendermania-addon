import bpy
from bpy.props import *

class ConvertingItemsProperties(bpy.types.PropertyGroup):
    """trackmania properties generated for pivots (item xml)"""
    name              : StringProperty(name="ITEM NAME ... ", default="ITEM NAME ... ")
    name_raw          : StringProperty(name="COL NAME ... ",  default="COL NAME ... ")
    icon              : StringProperty(name="Icon name",      default="TIME")
    failed            : BoolProperty(name="Convert failed?",  default=False)
    converted         : BoolProperty(name="Item converted?",  default=False)
    convert_duration  : IntProperty(name="Convert duration",  default=0, min=0, max=10000)
    embed_size        : FloatProperty(name="Embed size",      default=0)
    # referenced files (Texture.Gbx, images, ...) embedded with the item, "kB|path" lines (shared files count once per map)
    embed_refs_size   : FloatProperty(name="Referenced files size", default=0)
    embed_refs        : StringProperty(name="Referenced files", default="")
    # far asset references (AssetFolderLinks): folder links used / created, references the game won't load
    ref_notes         : StringProperty(name="Folder links", default="")
    ref_warnings      : StringProperty(name="Far references", default="")