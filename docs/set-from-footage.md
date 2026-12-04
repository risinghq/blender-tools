# Lay out the room

```sh
bin/surface out/clip.blend --find --densify
bin/scale out/clip.blend --frame 1 --points 1016,742 1795,812 --preset a4-diagonal
bin/surface out/clip.blend --rect --frame 1 --corners 1016,742 1422,695 1795,812 1339,914 --preset a4
bin/proxy out/clip.blend --planes 1 --margin 0.05
bin/holdout out/clip.blend --frame 1 --footprint 1360,585 1520,637 1630,610 --top-frame 116 --top 1470,595
```

The Set from Footage extension does the same in Blender, in the Movie Clip
Editor's Set tab, after Track and Solve. Proxies and holdouts catch shadows,
hide what is behind them and stop what is dropped.

## Surface

`bin/surface --find` ranks up to 5 planes and prints each one's points, RMS,
area and facing. It picks the largest floor, as cubes need ground, or plane N
with `--pick N`; 3 or more track names fit those tracks instead. The surface
becomes Z = 0, with +Z toward the camera. `--densify` adds more points on it.
The report warns when the plane is no plausible floor under a handheld camera.

Tracks often sit on something that rests on the real surface, such as papers on
a table. `--lower F X,Y X,Y` moves the surface down by the depth frame F shows
between a point on the tracked surface's edge and the point straight below it.
`--lower-depth D` moves it down by D in the scene's units. Lower the surface
before the proxies and holdouts, which stand on it.

`--outline F X,Y X,Y X,Y ...` bounds the surface by 3 or more corners clicked on
frame F, such as a table's corners. The surface plane, the proxy floor and the
liquid then end at that edge.

```sh
bin/surface out/clip.blend --lower 1 1210,880 1210,905 --outline 1 120,700 1800,690 1900,1070 60,1075
```

In Blender, Find Surface lists the ranked planes and selects the default one's
tracks; a plane's button selects its tracks. Set Surface needs 3 or more
selected tracks and shows the fit as a translucent plane. Densify adds more.

## Scale

`bin/scale` makes the scene metric from two tracks and their distance, or two
points on a frame, `--frame F --points X,Y X,Y` from the top left, and
`--length` or a [`--preset`](reports.md#scale-report).

`bin/surface --rect` fits the plane's tilt and the scale to the four corners, in
order, of a rectangle on it: `--preset` `a4`, `letter` or `card`, or
`--size W,H` in metres. Repeat `--frame` and `--corners` to add frames. On a
clip with no surface, `--rect` and `--densify` find one first.

In Blender, pick or type a known length. Set Scale uses 2 selected tracks; Click
2 Points takes two clicks on the surface, four with Sheet Check. Rectangle mode
takes the 4 corners of a sheet or card and fits the surface to it as well.
Corners clicked on more frames fit together.

## Walls and floor

`bin/proxy` makes the surface the floor, and the ranked planes `--planes`
numbers walls; `--tracks NAME,NAME,...` fits a wall through 3 or more solved
tracks; `--wall F X,Y X,Y X,Y ...` outlines a wall the ranking missed on frame
F, from the top left, and fits it to the points found inside. Each is cut to its
points' outline grown by `--margin`. `--floor-depth D` adds the room's floor D
below the surface, so what rolls off the edge lands; `--floor F X,Y X,Y`
measures D from a point on the surface's edge on frame F and the floor straight
below it.

In Blender, tick the found planes to keep as walls, or Selected Tracks as a
Wall, and press Set Proxies. Outline Wall takes 4 clicks around a wall the
planes miss, selects the points found on it and sets the proxies. A Room Floor
depth adds the floor below the desk; the button beside it measures the depth
from a click on the surface's edge and one on the floor straight below.

## Holdouts

`bin/holdout` marks a real object: `--footprint` is 3 corners of its footprint
on `--frame` (a rectangle) or 4 (any quad), or with `--shape cylinder` its
centre and a rim point. `--height`, or a point on its near top edge, `--top`, on
`--top-frame`, sets its height.

`--on NAME` stands it on another holdout: a folder on a folder, a paper stack on
both. Its footprint is clicked on that holdout's top, and its height counts from
there. Give each stacked object its own holdout, bottom first, so the CG rests
on the step each one makes.

A point clicked for Smoke, Sand, Liquid or Drape lands on the set: the top of
the holdout under the click, or the surface where no holdout is. A click on a
holdout's side is refused.

In Blender, Add Holdout takes clicks on the object's footprint, then, unless a
height is typed, one on its top edge on another frame. On names the holdout it
stands on.

## Mattes

```sh
bin/matte out/clip.blend --holdout "Holdout 1" --on 1480,620 --off 1700,560
```

A holdout hides the CG behind its whole box. `bin/matte` cuts that to the real
object's outline: SAM 2.1 follows the object through the plate from the frame
its footprint was clicked on, or `--frame`, seeded with the holdout's box there.
`--on` and `--off` add points on and off the object on that frame, from the top
left. The masks go to `clip-matte/NAME/`, one PNG per frame, beside the
`.blend`. The first run downloads the model, 182 MB, to
`~/.cache/blender-tools/models`. The model runs on the CPU, about 5 s a frame on
eight cores. A matted holdout catches no shadows.

In Blender, the mask button on a holdout's row mattes it from its footprint
frame.
