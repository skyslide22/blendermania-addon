import bpy
from bpy.props import *
from .PropertyIdentifiers import LightProp

SIMPLE_OR_ADVANCED_ITEMS = [
    ('SIMPLE',  "Simple",  "Simple Light"),
    ('ADVANCED', "Advanced", "Advanced Light"),
]

# game timers for light animations (CPlugLight.AnimTimerName), behaviour tested in game; other names act like GameTime
LIGHT_ANIM_TIMER_ITEMS = [
    ("RaceTime", "Race Time", "Starts with the race: holds during the countdown, restarts on respawn"),
    ("GameTime", "Game Time", "Always runs, also in the map editor; never resets"),
    ("TurboRoulette", "Turbo Roulette", "Restarts on respawn"),
]


def _on_anim_period_changed(light, _context):
    # "random period per copy" picks between period and max: max can't be smaller
    period = getattr(light, LightProp.LIGHT_ANIM_PERIOD)
    if getattr(light, LightProp.LIGHT_ANIM_PERIOD_MAX) < period:
        setattr(light, LightProp.LIGHT_ANIM_PERIOD_MAX, period)


def register_light_properties():
        setattr(bpy.types.Light, 
                LightProp.LIGHT_EMITTING_RADIUS, 
                FloatProperty(name="Area Emitting Radius", description="", default=0.0, step=100))

        setattr(bpy.types.Light, 
                LightProp.LIGHT_EMITTING_LENGTH, 
                FloatProperty(name="Area Emitting Length", description="", default=0.0, step=100))

        setattr(bpy.types.Light, 
                LightProp.LIGHT_NIGHT_ONLY, 
                BoolProperty(name="Night Only", description="", default=False))


        setattr(bpy.types.Light, 
                LightProp.LIGHT_CONFIG_TYPE, 
                EnumProperty(name="Enable Advanced", description="", items=SIMPLE_OR_ADVANCED_ITEMS, default='SIMPLE'))
        
        setattr(bpy.types.Light, 
                LightProp.LIGHT_INVERTED, 
                BoolProperty(name="Inverted", description="", default=False))
        setattr(bpy.types.Light, 
                LightProp.LIGHT_ENABLED, 
                BoolProperty(name="Enabled", description="", default=True))
        setattr(bpy.types.Light, 
                LightProp.LIGHT_ENABLE_SPECULAR, 
                BoolProperty(name="Enable Specular", description="", default=True))
        setattr(bpy.types.Light, 
                LightProp.LIGHT_ATTENUATION_TENSION, 
                FloatProperty(name="Attenuation Tension", description="How fast the light fades with distance (tested in game): near 0 = about the same brightness over the whole radius, 0.3 = default, 0.6 = light only close to the light, 1 = so steep that almost nothing is lit", default=0.3, precision=3,))
        setattr(bpy.types.Light, 
                LightProp.LIGHT_ATTENUATION_DERIVATIVE_AT_ZERO, 
                FloatProperty(name="Attenuation Derivative At Zero", description="Steepness of the fall-off right at the light (how fast it starts to get darker)", default=-1.5, precision=3, step=1))
        setattr(bpy.types.Light, 
                LightProp.LIGHT_ATTENUATION_HDR_RADIUS_COEFF, 
                FloatProperty(name="Attenuation HDR Radius Coeff", description="HDR part of the fall-off radius (effect not clear yet)", default=0.015625, step=0.001, precision=6))

        setattr(bpy.types.Light,
                LightProp.LIGHT_SPOT_COUNT,
                IntProperty(name="Spot Count", min=1, max=4, default=1,
                            description="Spot only: splits the cone into this many spots side by side, spread by the "
                                        "emitting radius (0 = all on top of each other, too large = cut off by the cone)"))
        from ..utils.AssetLibraryFunctions import poll_asset
        setattr(bpy.types.Light,
                LightProp.LIGHT_ANIM,
                PointerProperty(type=bpy.types.Material, name="Animation", poll=poll_asset("LIGHTANIM"),
                                description="Light animation (color ramp): the game multiplies the light with it, "
                                            "left to right over one period"))
        setattr(bpy.types.Light,
                LightProp.LIGHT_ANIM_TIMER,
                EnumProperty(name="Timer", items=LIGHT_ANIM_TIMER_ITEMS, default="RaceTime",
                             description="Game clock that drives the light animation"))
        setattr(bpy.types.Light,
                LightProp.LIGHT_ANIM_PERIOD,
                FloatProperty(name="Period", min=0.01, default=1.0, subtype="TIME_ABSOLUTE", unit="TIME_ABSOLUTE",
                              description="Seconds for one loop of the animation", update=_on_anim_period_changed))
        setattr(bpy.types.Light,
                LightProp.LIGHT_ANIM_RANDOM,
                BoolProperty(name="Random Period per Copy", default=False,
                             description="Every placed copy of the item picks its own period between Period and Max, "
                                         "so copies don't blink in sync"))
        setattr(bpy.types.Light,
                LightProp.LIGHT_ANIM_PERIOD_MAX,
                FloatProperty(name="Max Period", min=0.01, default=1.0, subtype="TIME_ABSOLUTE", unit="TIME_ABSOLUTE",
                              description="Longest period a copy can pick", update=_on_anim_period_changed))


def unregister_light_properties():
    for prop in LightProp:
        if hasattr(bpy.types.Light, prop):
            delattr(bpy.types.Light, prop)