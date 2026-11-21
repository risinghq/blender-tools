"""The window proof: helpers for scripts bin/blender runs with --window
that set editors up and save screenshots of what Blender draws."""

import bpy


def window():
    return bpy.context.window_manager.windows[0]


def biggest_area(kind):
    """Turn the biggest area of the window into a kind editor and return
    (window, area, the area's main region)."""
    win = window()
    area = max(win.screen.areas, key=lambda a: a.width * a.height)
    area.type = kind
    return win, area, next(r for r in area.regions if r.type == "WINDOW")


def fill_window(kind):
    """A kind editor over the whole window; returns as biggest_area does."""
    win, area, _ = biggest_area(kind)
    with bpy.context.temp_override(window=win, area=area):
        bpy.ops.screen.screen_full_area()
    return biggest_area(kind)


def scroll_to_end(area, region_type, pages=40):
    """Scroll a region of area, such as the sidebar, to its end. The region
    knows its height only after a redraw has laid it out, so call this a
    step after the panels first draw."""
    region = next(r for r in area.regions if r.type == region_type)
    with bpy.context.temp_override(window=window(), area=area, region=region):
        for _ in range(pages):
            bpy.ops.view2d.scroll_down(page=True)
    area.tag_redraw()


def screenshot(path):
    """Save what the window shows to path, a PNG."""
    with bpy.context.temp_override(window=window()):
        bpy.ops.screen.screenshot(filepath=str(path))
    return path
