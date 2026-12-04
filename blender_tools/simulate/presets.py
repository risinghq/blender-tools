"""Named drop, smoke, sand, liquid and drape settings, and the defaults of
each. The bin command of each takes a preset as --preset, and its tab lists
them in the panel's header. A preset sets only the values it names, keyed as
the shell flags are. Plain Python, no bpy."""

DROP = {
    "dice": ("Dice", "Five cubes of 16 mm, the common die", {"count": 5, "size": 0.016}),
    "upright": (
        "Upright",
        "Start each body upright, turned only about its up axis",
        {"tilt": 0.0, "spin": 360.0, "scale": (1.0, 1.0)},
    ),
    "scatter": (
        "Scatter",
        "Start each body at any angle, scaled from 0.8 to 1.25",
        {"tilt": 180.0, "spin": 360.0, "scale": (0.8, 1.25)},
    ),
    "shatter": (
        "Shatter",
        "One body of 0.2 in 20 glued pieces that break apart on landing",
        {"count": 1, "size": 0.2, "pieces": 20, "strength": 300.0},
    ),
}

SMOKE = {
    "draft": (
        "Draft",
        "Cells of 0.02 and no noise pass: about eight times faster, to try a setup",
        {"voxel": 0.02, "noise": False},
    ),
    "final": ("Final", "Cells of 0.01 and the noise pass", {"voxel": 0.01, "noise": True}),
    "fire": (
        "Fire",
        "A flame a hand high from a small source: cells of 0.004 in a tight domain",
        {
            "kind": "fire",
            "radius": 0.035,
            "voxel": 0.004,
            "around": 0.1,
            "above": 0.3,
            "density": 10.0,
            "noise": True,
        },
    ),
}

SAND = {
    "draft": (
        "Draft",
        "Cells of 0.01: an eighth of the grains, to try a pour",
        {"voxel": 0.01},
    ),
    "final": ("Final", "Cells of 0.005", {"voxel": 0.005}),
}

LIQUID = {
    "draft": (
        "Draft",
        "Cells of 0.01: about eight times faster, to try a pour",
        {"voxel": 0.01},
    ),
    "final": ("Final", "Cells of 0.004", {"voxel": 0.004}),
}

DRAPE = {
    "draft": (
        "Draft",
        "Cells of 0.02: a quarter of the vertices, to try a drape",
        {"cell": 0.02},
    ),
    "final": ("Final", "Cells of 0.01", {"cell": 0.01}),
}

# Each step's settings where no flag, preset or panel field sets them.
SMOKE_DEFAULTS = {
    "kind": "smoke",
    "radius": 0.05,
    "voxel": 0.01,
    "around": 0.2,
    "above": 0.6,
    "density": 20.0,
    "noise": True,
}
# A thin, slow stream from low over the pile builds a cone; a wide nozzle
# or a fast fall spreads a flat mound.
SAND_DEFAULTS = {
    "radius": 0.006,
    "above": 0.08,
    "speed": 0.5,
    "seconds": 4.0,
    "voxel": 0.005,
    "friction": 0.68,
}
# A glass knocked over: about 0.5 l in a stream 2 cm across. A puddle of
# water stands about 5 mm deep, so a voxel over 5 mm loses it.
LIQUID_DEFAULTS = {
    "radius": 0.01,
    "above": 0.2,
    "speed": 1.0,
    "seconds": 1.5,
    "voxel": 0.005,
    "around": 0.3,
}
DRAPE_DEFAULTS = {
    "size": 0.6,
    "above": 0.3,
    "cell": 0.01,
    "bend": 0.0,
    "friction": 0.5,
}
