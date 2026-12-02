"""Named drop, smoke, sand, liquid and drape settings. The bin command of each
takes them as --preset, and its tab lists them in the panel's header. A preset
sets only the values it names, keyed as the shell flags are. Plain Python, no
bpy."""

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
}

SAND = {
    "draft": (
        "Draft",
        "Cells of 0.04: an eighth of the grains, to try a pour",
        {"voxel": 0.04},
    ),
    "final": ("Final", "Cells of 0.02", {"voxel": 0.02}),
}

LIQUID = {
    "draft": (
        "Draft",
        "Cells of 0.02: about eight times faster, to try a pour",
        {"voxel": 0.02},
    ),
    "final": ("Final", "Cells of 0.01", {"voxel": 0.01}),
}

DRAPE = {
    "draft": (
        "Draft",
        "Cells of 0.02: a quarter of the vertices, to try a drape",
        {"cell": 0.02},
    ),
    "final": ("Final", "Cells of 0.01", {"cell": 0.01}),
}
