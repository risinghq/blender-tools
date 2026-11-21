# blender-tools

Blender extensions and headless scripts for camera tracking and scene automation

Each tool is a Blender extension with shell commands beside it. They share one
way to run Blender and one way to turn footage into a plate.

Auto Track, the first tool, tracks a video clip on its own and solves the camera
that filmed it. It then reports how good the solve is and gives a verdict of
`good`, `usable` or `failed`. It runs from a shell with Blender in the
background, or from a panel in Blender's Movie Clip Editor. Both run the same
code. It needs Blender 5.3. The report also says how much rolling shutter is in
the solve's error and which focal lengths fit the clip almost as well as the
solved one.

The solved lens leaves Blender as ST-maps that undistort and redistort the
footage in a compositor such as Nuke, and as an undistorted copy of the footage.

After a solve, the tool finds the real surfaces in the footage, such as a table,
and puts a plane on one. It sets the scale in metres from two tracks or two
clicked points a known length apart, and reports the camera's height above the
surface. It then drops rigid-body cubes onto the plane and renders them, with
their shadows, over the footage. It also pins an image or a video to a flat
thing in the footage, such as a phone or monitor screen.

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

The build stamps each extension with version `1.N.0+H`, where N is the number of
commits on the branch and H a hash of the files it packs. A build of changed
files gets a new version, so Blender sees it as an update.

Install the extensions from that repository, or update them:

```sh
bin/install             # this host's Blender
bin/install --windows   # the Windows Blender, from WSL
```

`mise run install-extensions` builds, then runs `bin/install`. The command adds
the repository to Blender once, as `blender-tools`, and then installs each
extension that is missing or at another version. A `blender-tools` repository
whose folder no longer exists is pointed at this `dist/`. One whose folder is
another checkout is refused, and the message names it. The Windows Blender reads
the repository from a copy in its own temp folder,
`%LOCALAPPDATA%\Temp\blender-tools\repository`. An extension with the same id
installed another way, such as an earlier Install from Disk, is removed first.
`--user DIR` installs into a separate Blender user folder.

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

`plate.json` holds:

| Key        | Meaning                                                                                                                                                                                                                                                                             |
| ---------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `source`   | Container, codec, size, rotation, bit depth, frame count and duration. `frame_rate` has the nominal and average rates and the frame durations. `varied_frames` counts the frames whose duration differs from the mean by more than `tolerance_s`. `variable` is true when any does. |
| `colour`   | The source's colour space, transfer, primaries and range.                                                                                                                                                                                                                           |
| `device`   | Make, model and software from the container tags, and whether it is a phone.                                                                                                                                                                                                        |
| `lens`     | Focal length and 35 mm equivalent when the tags give them, the start focal for a solve on `sensor_width_mm`, and the tags they came from.                                                                                                                                           |
| `plate`    | The image pattern, first image, frame count, rate, size, format, Blender colour space, and frames duplicated or dropped to hold the rate.                                                                                                                                           |
| `tags`     | Every container and stream tag.                                                                                                                                                                                                                                                     |
| `warnings` | Plain-language warnings. A phone gets one when nothing rules out digital stabilisation.                                                                                                                                                                                             |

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

## Drop cubes on a surface from a shell

Each command takes the `.blend` that `bin/track` wrote and changes it in place.
It writes a JSON report beside the `.blend`, named after it and the command:
`clip-surface.json`, `clip-scale.json`, `clip-drop.json` or `clip-preview.json`.

```sh
bin/surface out/clip.blend --find --densify
bin/scale out/clip.blend --frame 1 --points 1016,742 1795,812 --preset a4-diagonal
bin/surface out/clip.blend --rect --frame 1 --corners 1016,742 1422,695 1795,812 1339,914 --preset a4
bin/drop out/clip.blend --count 12 --size 0.06
bin/preview out/clip.blend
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
- `bin/drop` drops cubes onto the surface from above the frame and bakes their
  fall. Each cube lands where the camera sees it from the first frame until it
  is down. Running it again replaces the earlier cubes. Without a scale it still
  works, but warns that gravity and sizes are not physical.
- `bin/preview` renders `clip-preview.mp4` at half resolution with 16 samples,
  and `clip-preview.png`, a contact sheet of nine frames of the composite.

A command that cannot run says why, exits with status 2 and leaves the `.blend`
as it was. Each command's `--help` lists its options.

## Drop cubes on a surface in Blender

After Track and Solve, the Auto Track panel has three more sections. A button
that cannot run is greyed out, and its tooltip says why. Each section shows its
last result.

- Surface: Find Surface lists the ranked planes and selects the default one's
  tracks; a plane's button selects its tracks. Set Surface needs 3 or more
  selected tracks and shows the fit as a translucent plane. Densify adds more.
- Scale: pick or type a known length. Set Scale uses 2 selected tracks; Click 2
  Points takes two clicks on the surface, four with Sheet Check. Rectangle mode
  takes the 4 corners of a sheet or card and fits the surface to it as well.
  Corners clicked on more frames fit together.
- Drop: set the count, cube size, drop height and seed, and press Drop Cubes.
  This also sets the scene up to render. Render the animation to get the footage
  with the cubes and their shadows.

## Pin an image to a flat thing

`bin/planar out/clip.blend --frame 30 --corners X,Y X,Y X,Y X,Y --image PATH`
pins a still, a video or a sequence to four corners of a flat thing on one
frame, and tracks it over the clip. The Auto Track panel's Planar section does
the same. [docs/planar.md](docs/planar.md) says how.

## Read the report

`verdict` is `good`, `usable` or `failed`, and `reasons` says in plain words
what lowered it. [docs/reports.md](docs/reports.md) lists the flags and the keys
of every report.

## Test

```sh
mise run check
```

This lints, checks formatting and runs the tests. The tests render their own
clips in Blender, so they need it installed.

[docs/architecture.md](docs/architecture.md) maps the code and says how to add
an addon.
