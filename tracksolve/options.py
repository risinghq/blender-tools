"""Tracking options. Pixel sizes are for 1080 lines and scale to the clip."""

DEFAULTS = {
    "detect_every": 8,
    "detect_threshold": 0.2,
    "min_distance": 60,
    "margin": 24,
    "pattern_size": 25,
    "search_size": 161,
    "correlation_min": 0.8,
    "motion_model": "Loc",
    "pattern_match": "KEYFRAME",
    "sensor_width": 36.0,
    "focal_length": 27.0,
    "refine_focal": True,
    "refine_k1": True,
    "solver": "auto",
    "min_track_length": 12,
    "clean_floor": 1.0,
    "solve_rounds": 12,
    "focal_samples": 13,
}

CHOICES = {"solver": ("auto", "free", "tripod")}

SCALED = {"min_distance": 8, "margin": 8, "pattern_size": 11, "search_size": 41}


def parse(key, text):
    """Convert text to the type of the default for key."""
    if key not in DEFAULTS:
        raise ValueError(f"unknown option {key!r}")
    kind = type(DEFAULTS[key])
    if kind is bool:
        if text.lower() not in ("1", "0", "true", "false", "yes", "no"):
            raise ValueError(f"{key} takes true or false, not {text!r}")
        return text.lower() in ("1", "true", "yes")
    value = kind(text)
    if key in CHOICES and value not in CHOICES[key]:
        raise ValueError(f"{key} is one of {', '.join(CHOICES[key])}, not {text!r}")
    return value


def resolve(options, height):
    """Defaults updated with options, pixel sizes scaled to height."""
    unknown = sorted(set(options or {}) - set(DEFAULTS))
    if unknown:
        raise ValueError(f"unknown options: {', '.join(unknown)}")
    merged = {**DEFAULTS, **(options or {})}
    for key, smallest in SCALED.items():
        if key not in (options or {}):
            merged[key] = max(smallest, round(merged[key] * height / 1080))
    return merged
