"""Tracking options. Pixel sizes are for 1080 lines and scale to the clip.

DEFAULTS are the camera track's, PLANAR_DEFAULTS the planar track's. Each
has its SCALED sizes with their smallest values.
"""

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

CHOICES = {
    "solver": ("auto", "free", "tripod"),
    "pattern_match": ("KEYFRAME", "PREV_FRAME"),
}

SCALED = {"min_distance": 8, "margin": 8, "pattern_size": 11, "search_size": 41}

PLANAR_DEFAULTS = {
    "pattern_size": 31,
    "search_size": 121,
    "motion_model": "Affine",
    "pattern_match": "KEYFRAME",
    "correlation_min": 0.75,
    "detect_threshold": 0.001,
    "detect_every": 10,
    "spacing": 0.08,
    "min_spacing": 6,
    "fit_threshold": 1.5,
    "drift_limit": 0.5,
    "target_features": 40,
    "max_corner_noise": 1.5,
    "min_parallax_deg": 1.0,
    "agree_limit": 3.0,
}

PLANAR_SCALED = {
    "pattern_size": 11,
    "search_size": 41,
    "fit_threshold": 1.0,
    "drift_limit": 0.25,
    "max_corner_noise": 0.5,
    "agree_limit": 1.0,
}


def parse(key, text, defaults=DEFAULTS):
    """Convert text to the type of the default for key."""
    if key not in defaults:
        raise ValueError(f"unknown option {key!r}")
    kind = type(defaults[key])
    if kind is bool:
        if text.lower() not in ("1", "0", "true", "false", "yes", "no"):
            raise ValueError(f"{key} takes true or false, not {text!r}")
        return text.lower() in ("1", "true", "yes")
    value = kind(text)
    if key in CHOICES and value not in CHOICES[key]:
        raise ValueError(f"{key} is one of {', '.join(CHOICES[key])}, not {text!r}")
    return value


def parse_pairs(pairs, defaults=DEFAULTS):
    """{key: value} from KEY=VALUE texts, each value of its default's type."""
    out = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            raise ValueError(f"--set takes KEY=VALUE, not {pair!r}")
        out[key] = parse(key, value, defaults)
    return out


def resolve(options, height, defaults=DEFAULTS, scaled=SCALED):
    """defaults updated with options, the scaled sizes not in options
    scaled to height."""
    unknown = sorted(set(options or {}) - set(defaults))
    if unknown:
        raise ValueError(f"unknown options: {', '.join(unknown)}")
    merged = {**defaults, **(options or {})}
    for key, smallest in scaled.items():
        if key not in (options or {}):
            value = merged[key] * height / 1080
            value = round(value) if isinstance(merged[key], int) else round(value, 3)
            merged[key] = max(smallest, value)
    return merged
