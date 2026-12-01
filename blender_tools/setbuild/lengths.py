"""Known lengths to scale by. Plain Python, no bpy."""

SHEETS = {"a4": (0.297, 0.210), "letter": (0.2794, 0.2159)}

RECTANGLES = {
    "a4": ("A4 sheet", *SHEETS["a4"]),
    "letter": ("US letter sheet", *SHEETS["letter"]),
    "card": ("Bank card", 0.0856, 0.05398),
}

PRESETS = {
    "a4-long": ("A4 long side", SHEETS["a4"][0], "a4"),
    "a4-short": ("A4 short side", SHEETS["a4"][1], "a4"),
    "a4-diagonal": ("A4 diagonal", 0.3637, "a4"),
    "letter-long": ("US letter long side", SHEETS["letter"][0], "letter"),
    "letter-short": ("US letter short side", SHEETS["letter"][1], "letter"),
    "card-long": ("Bank card long side", 0.0856, None),
}


def preset_length(preset):
    if preset not in PRESETS:
        raise ValueError(f"no preset named {preset!r}: use one of {', '.join(PRESETS)}")
    return PRESETS[preset][1]
