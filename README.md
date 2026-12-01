# blender-tools

Blender extensions and headless scripts for camera tracking and scene automation

Each tool is a Blender extension with shell commands beside it. They share one
way to run Blender and one way to turn footage into a plate.

Auto Track, the first tool, tracks a video clip on its own and solves the camera
that filmed it. It then reports how good the solve is and gives a verdict of
`good`, `usable` or `failed`. It runs from a shell with Blender in the
background, or from a panel in Blender's Movie Clip Editor. Both run the same
code. The report also says how much rolling shutter is in the solve's error and
which focal lengths fit the clip almost as well as the solved one.

The solved lens leaves Blender as ST-maps that undistort and redistort the
footage in a compositor such as Nuke, and as an undistorted copy of the footage.

After a solve, the tool finds the real surfaces in the footage, such as a table,
and puts a plane on one. It sets the scale in metres from two tracks or two
clicked points a known length apart, and reports the camera's height above the
surface. It stands planes and boxes in for the real floor, walls and objects,
then drops cubes or any objects among them as rigid bodies and renders them over
the footage: real objects hide them and catch their shadows. It lights them as
the room was lit: from the room the footage shows, or from hard shadows, at the
level of a white sheet clicked on the footage. It bakes smoke or fire rising
from a clicked point or a falling object, flowing around the real objects. It
also pins an image or a video to a flat thing in the footage, such as a phone or
monitor screen.

## Install

On Linux, this script downloads Blender 5.3.0 into `~/.cache/cap/blender/`:

```sh
sh tools/install-blender.sh
```

The commands find Blender there, then at the default Windows install path, then
on `PATH`. Set `BLENDER` to use another binary.

Build every extension and an extension repository into `dist/`:

```sh
mise run build
```

Install the extensions from that repository, or update them:

```sh
bin/install             # this host's Blender
bin/install --windows   # the Windows Blender, from WSL
```

`mise run install-extensions` builds, then runs `bin/install`. The command adds
the repository to Blender once, as `blender-tools`, and then installs each
extension that is missing or at another version. `--user DIR` installs into a
separate Blender user folder.

Each extension is a tab in the Movie Clip Editor's toolbar:

| Extension          | Tab    | What it does                                             |
| ------------------ | ------ | -------------------------------------------------------- |
| Auto Track         | Track  | Tracks and solves the clip's camera and grades the solve |
| Set from Footage   | Set    | Sets the surface, the scale, the walls and the holdouts  |
| Light Match        | Light  | Lights the scene from the footage or its shadows         |
| Drop Bodies        | Drop   | Drops cubes or objects onto the set as rigid bodies      |
| Planar Insert      | Planar | Pins an image to a flat thing and tracks it              |
| Smoke over Footage | Smoke  | Bakes smoke or fire on the set                           |

## Turn footage into a plate

```sh
bin/ingest clip.mp4 --out plate/
```

A plate is a folder that holds a constant-rate numbered image sequence and
`plate.json`, a report of what the footage says about itself. Without `--out`
the plate goes to a `clip-plate` folder next to the footage. The folder must be
new or empty, or hold an earlier plate: otherwise the command exits with status
2 and changes nothing.

- The frames are PNG, or EXR in linear Rec.709 when the source has more than 8
  bits per channel. Rotation metadata is applied, so a phone held upright gives
  upright frames.
- The output rate is the source's own, or `--rate`. When a source's frame
  durations vary, frames are repeated or dropped to hold that rate.
- ffmpeg and ffprobe must be on `PATH`.

`plate.json` describes the source, its colour, the device and lens, and the
plate; [docs/reports.md](docs/reports.md#plate-report) lists its keys.

## Track a clip from a shell

```sh
bin/track clip.mp4 --out out/
```

The clip is a video file, the first image of a numbered sequence, or a plate
folder or its `plate.json`. The outputs of a plate are named after its folder. A
plate sets the scene's frame rate and the clip's colour space. When its metadata
gives a focal length, the solve starts from it unless `--set focal_length=` is
given, and the verdict says whether the solved focal agrees within 10%. Without
a metadata focal the solve starts from 27 mm. It also tries 18 and 40.5 mm,
unless a solve has already reached every frame under 0.3 px with no point behind
the camera. Each start runs twice, and the solve two starts agree on is kept, so
a second run of the same clip keeps the same solve. The command writes four
files named after the clip. Without `--out`, they go to a `clip-track` folder
next to the clip.

- `out/clip.blend` holds the tracks and a camera that follows the solved path
  with the clip as its background.
- `out/clip.json` is the report.
- `out/clip.png` is a contact sheet of nine frames spread over the clip, with
  the solved 3D points drawn over the footage. On a good solve each dot stays on
  its feature from frame to frame.
- `out/clip-tracks.png` shows frames one above the other with each solved point
  labelled by its track name. Use it to pick tracks for the commands below.

After the solve, the command solves the clip 13 more times with the focal fixed,
from 0.625 to 1.6 times the solved focal, to find the focals the clip cannot
tell apart. `--set focal_samples=0` skips this, and another count changes it.

Change a tracking option with `--set KEY=VALUE`, as often as needed.
`bin/track --help` lists the options and their defaults.

## Track a clip in Blender

Open the clip in the Movie Clip Editor. In the toolbar on the left (press T to
show it), open the Track tab and press Track and Solve in the Auto Track panel.
To track a plate, press Open Plate in the same panel and choose its
`plate.json`. The panel then shows the verdict, its reasons and the main numbers
of the report, with the rolling shutter readout and the focal range, and the
plate's rate, device and metadata focal for a plate. The scene gets the same
camera as the `.blend` above. Blender does not save the file for you. On a
solved clip, Track and Solve asks first, as a new solve replaces the camera,
surface, scale and cubes.

## Export the lens

```sh
bin/lens out/clip.blend --out lens/
```

The command takes the `.blend` that `bin/track` wrote and reads the lens its
solve found: the distortion model, its coefficients, the focal length and the
principal point. Square pixels only. Without `--out` the files go to a
`clip-lens` folder next to the `.blend`. The `.blend` is not changed.

- `lens/clip-undistort.exr` is the ST-map that undistorts the footage.
- `lens/clip-redistort.exr` is the ST-map that distorts an undistorted image
  back onto the footage.
- `lens/clip-undistorted/` holds every frame of the clip undistorted, with the
  same names and format.
- `lens/clip-lens.json` is the report.

The undistorted frames are larger than the footage, so that no pixel of it is
lost. The canvas grows by the same number of pixels on the left and right, and
on the top and bottom, so its centre stays the footage's centre. A CG render
that matches it multiplies the resolution and the sensor width by the report's
`factor`. The canvas outside the footage is transparent.

The ST-maps are 32-bit float EXR in the convention Nuke's STMap node reads: red
is x and green is y, from 0 to 1, from the bottom left corner. Each pixel holds
where to read the input image. The undistort map has the canvas's size, and the
redistort map the footage's.

The clip must be an image sequence, such as a plate from `bin/ingest`. For a
video file the command exits with status 2.

## Hand off the camera and the layout

```sh
bin/export out/clip.blend --out handoff/
```

The command writes the solved camera and the layout for a compositor or a game
engine: the surface, the walls, the holdouts and the dropped bodies. Without
`--out` the files go to a `clip-export` folder next to the `.blend`. The
`.blend` is not changed.

- `handoff/clip.fbx`, `handoff/clip.abc` and `handoff/clip.usdc` hold the same
  camera and objects.
- `handoff/clip-undistort.exr`, `handoff/clip-redistort.exr` and
  `handoff/clip-undistorted/` are what `bin/lens` writes.
- `handoff/clip-export.json` is the report.

The camera sees the undistorted canvas, not the footage. Its resolution is the
canvas's, its sensor is widened to match, and its shift holds the principal
point. A render through it lines up with the undistorted frames. Redistort the
render with `clip-redistort.exr` to lay it over the footage. The camera has a
key on every frame. Y is up in the Alembic and USD files, and FBX states its
axes in the file.

The files keep the clip's frame rate, such as a phone's 30.2 fps. Blender's own
FBX importer reads such a rate as a whole number, so the camera drifts off its
frames over the clip. Bring the camera back into Blender from the Alembic or USD
file.

## Lay out the room and drop objects from a shell

Each command takes the `.blend` that `bin/track` wrote and changes it in place.
It writes a JSON report beside the `.blend`, named after it and the command,
such as `clip-surface.json` or `clip-drop.json`.

```sh
bin/surface out/clip.blend --find --densify
bin/scale out/clip.blend --frame 1 --points 1016,742 1795,812 --preset a4-diagonal
bin/surface out/clip.blend --rect --frame 1 --corners 1016,742 1422,695 1795,812 1339,914 --preset a4
bin/proxy out/clip.blend --planes 1 --margin 0.05
bin/holdout out/clip.blend --frame 1 --footprint 1360,585 1520,637 1630,610 --top-frame 116 --top 1470,595
bin/drop out/clip.blend --count 12 --size 0.06
bin/preview out/clip.blend
bin/render out/clip.blend --frames 1 48
```

- `bin/surface --find` ranks up to 5 planes and prints each one's points, RMS,
  area and facing. It picks the largest floor, as cubes need ground, or plane N
  with `--pick N`; 3 or more track names fit those tracks instead. The surface
  becomes Z = 0, with +Z toward the camera. `--densify` adds more points on it.
  The report warns when the plane is no plausible floor under a handheld camera.
- `bin/scale` makes the scene metric from two tracks and their distance, or two
  points on a frame, `--frame F --points X,Y X,Y` from the top left, and
  `--length` or a [`--preset`](docs/reports.md#scale-report).
- `bin/surface --rect` fits the plane's tilt and the scale to the four corners,
  in order, of a rectangle on it: `--preset` `a4`, `letter` or `card`, or
  `--size W,H` in metres. Repeat `--frame` and `--corners` to add frames. On a
  clip with no surface, `--rect` and `--densify` find one first.
- `bin/proxy` makes the surface the floor, and the ranked planes `--planes`
  numbers walls; `--tracks NAME,NAME,...` fits a wall through 3 or more solved
  tracks; `--wall F X,Y X,Y X,Y ...` outlines a wall the ranking missed on frame
  F, from the top left, and fits it to the points found inside. Each is cut to
  its points' outline grown by `--margin`. `--floor-depth D` adds the room's
  floor D below the surface, so what rolls off the edge lands;
  `--floor F X,Y X,Y` measures D from a point on the surface's edge on frame F
  and the floor straight below it.
- `bin/holdout` marks a real object: `--footprint` is 3 corners of its footprint
  on `--frame` (a rectangle) or 4 (any quad), or with `--shape cylinder` its
  centre and a rim point. `--height`, or a point on its near top edge, `--top`,
  on `--top-frame`, sets its height.
- Proxies and holdouts catch shadows, hide what is behind them and stop what is
  dropped.
- `bin/drop` drops cubes onto the surface from above the frame and bakes their
  fall. Each lands where the camera sees it from the first frame until it is
  down. `--object` or `--collection` drops copies of that instead, from
  `--from FILE` or the `.blend` itself, turned up to `--tilt` and `--spin`
  degrees and scaled in `--scale MIN,MAX`. A new drop replaces the last one.
  Without a scale it warns that gravity and sizes are not physical.
- `bin/preview` renders `clip-preview.mp4` at half resolution with 16 samples,
  and `clip-preview.png`, a contact sheet of nine frames of the composite.
- `bin/render` renders the clip at full resolution with 64 samples into
  `clip-render/`: one multilayer EXR per frame in `clip-passes/`, holding the
  composite and the undistorted CG with its holdout alpha, the caught shadow,
  AO, depth and vectors, and the composite as 16-bit PNGs in `clip-comp/`.
  `--frames FIRST LAST`, `--samples` and `--percentage` narrow it. A render
  replaces only its own frames in those folders, so a stopped render resumes
  with `--frames` from the frame it stopped on. Render Animation in Blender
  writes the same EXRs. `--hosts zeus,poseidon` splits the frames into batches
  over those fleet hosts through `cap`, with the smoke cache and the images the
  file reads sent once to each host. A host that fails stops, and the others
  render its batch. `--batch N` sets the frames in a batch.

A command that cannot run says why, exits with status 2 and leaves the `.blend`
as it was. Each command's `--help` lists its options.

## Lay out the room and drop objects in Blender

After Track and Solve, the Set tab lays out the room and the Drop tab drops
objects into it. Each tab is its own extension. A button that cannot run is
greyed out, and its tooltip says why. Each section shows its last result.

- Surface: Find Surface lists the ranked planes and selects the default one's
  tracks; a plane's button selects its tracks. Set Surface needs 3 or more
  selected tracks and shows the fit as a translucent plane. Densify adds more.
- Scale: pick or type a known length. Set Scale uses 2 selected tracks; Click 2
  Points takes two clicks on the surface, four with Sheet Check. Rectangle mode
  takes the 4 corners of a sheet or card and fits the surface to it as well.
  Corners clicked on more frames fit together.
- Layout: tick the found planes to keep as walls, or Selected Tracks as a Wall,
  and press Set Proxies. Outline Wall takes 4 clicks around a wall the planes
  miss, selects the points found on it and sets the proxies. A Room Floor depth
  adds the floor below the desk; the button beside it measures the depth from a
  click on the surface's edge and one on the floor straight below. Add Holdout
  takes clicks on the object's footprint, then, unless a height is typed, one on
  its top edge on another frame.
- Drop tab: choose Cubes, an Object or a Collection, from this file or another,
  and press Drop. This also sets the scene up to render. Render the animation to
  get the footage with the objects and their shadows.

## Light the CG like the room

`bin/light` and the Light tab light the CG as the room was lit.
[docs/light.md](docs/light.md) says how.

## Add smoke or fire

The Smoke over Footage extension, and `bin/smoke`, bake Mantaflow smoke on a
solved clip with a surface. The proxies, holdouts and dropped bodies stop it.

```sh
bin/smoke out/clip.blend --at 100 1100,900
bin/smoke out/clip.blend --object "Cube 01" --kind fire --voxel 0.02
bin/render out/clip.blend --frames 1 48
```

- `--at F X,Y` emits from a point clicked on the surface on frame F, from the
  top left, `--radius` across; `--object NAME` emits from that mesh as it moves.
- `--kind` is `smoke`, `fire` or `both`. `--density` sets how thick it looks,
  and `--no-noise` skips the detail pass.
- The domain reaches `--around` past the emitter's path and `--above` over it,
  in metres. `--voxel` is the cell size: 0.01 m is the default, and 0.02 m bakes
  about eight times faster to try a setup.
- The bake goes to `clip-smoke/` beside the `.blend`. The report warns when the
  smoke leaves the domain's top where the camera sees it: raise `--above`.
- In Blender, the Movie Clip Editor's Smoke tab has the same settings, Click
  Emitter, Emit from Object and Clear Smoke.

## Pin an image to a flat thing

`bin/planar out/clip.blend --frame 30 --corners X,Y X,Y X,Y X,Y --image PATH`
pins a still, a video or a sequence to four corners of a flat thing on one
frame, and tracks it over the clip. The Planar tab does the same.
[docs/planar.md](docs/planar.md) says how.

## Test

```sh
mise run check
```

This lints, checks formatting and runs the tests. The tests render their own
clips in Blender, so they need it installed.

[docs/reports.md](docs/reports.md) lists the flags and the keys of every report.
[docs/architecture.md](docs/architecture.md) maps the code and says how to add
an addon.
