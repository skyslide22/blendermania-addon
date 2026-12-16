"""Light animations: create one for the selected lights from a template (see utils/LightAnimations.py). Applying and
saving templates goes through the shared template picker (ui/widgets/template_picker.py, kind "light_animation")."""
import bpy
from bpy.props import EnumProperty
from bpy.types import Operator

from ..properties.PropertyIdentifiers import LightProp
from ..utils.LightAnimations import new_light_animation, read_template, template_items


class TM_OT_NewLightAnimation(Operator):
    bl_idname = "tm.new_light_animation"
    bl_label = "New Light Animation"
    bl_description = ("Create a light animation in this file from a template and assign it to the selected lights "
                      "(also sets the template's period/timer on them and switches them to Advanced)")
    bl_options = {"REGISTER", "UNDO"}

    template: EnumProperty(name="Template", items=template_items)

    @classmethod
    def poll(cls, context):
        return any(o.type == "LIGHT" and o.data.library is None for o in context.selected_objects)

    def execute(self, context):
        data = read_template(self.template)
        if data is None:
            self.report({"ERROR"}, "template not found")
            return {"CANCELLED"}
        lights = [o for o in context.selected_objects if o.type == "LIGHT" and o.data.library is None]
        mat = new_light_animation(f"{lights[0].name}_Anim", data)
        for obj in lights:
            setattr(obj.data, LightProp.LIGHT_ANIM, mat)
            setattr(obj.data, LightProp.LIGHT_CONFIG_TYPE, "ADVANCED")     # animations are exported in Advanced only
            if "Period" in data:
                setattr(obj.data, LightProp.LIGHT_ANIM_PERIOD, float(data["Period"]))
            if data.get("Timer") in ("RaceTime", "GameTime", "TurboRoulette"):
                setattr(obj.data, LightProp.LIGHT_ANIM_TIMER, data["Timer"])
        return {"FINISHED"}


classes = (
    TM_OT_NewLightAnimation,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
