"""Reference surfaces of known albedo. bin/light takes them as --preset with
--reference, and the Light tab lists them in the panel's header. Keyed as the
shell flags are. Plain Python, no bpy."""

REFERENCES = {
    "white-paper": ("White paper", "Printer paper, albedo 0.8", {"albedo": 0.8}),
    "grey-card": ("Grey card", "A photographic grey card, albedo 0.18", {"albedo": 0.18}),
}
