# blender-tools

Blender extensions and headless scripts for camera tracking and scene automation

Each tool is a Blender extension with shell commands beside it. They share one
way to run Blender and one way to turn footage into a plate.

Auto Track, the first tool, tracks a video clip on its own and solves the camera
that filmed it. It then reports how good the solve is and gives a verdict of
`good`, `usable` or `failed`. It runs from a shell with Blender in the
background, or from a panel in Blender's Movie Clip Editor. Both run the same
code. It needs Blender 5.3.

After a solve, the tool puts a plane on a real surface in the footage, such as a
table, and sets the scene's scale in metres from two tracks a known distance
apart. It reports the camera's height above that surface. It then drops
rigid-body cubes onto the plane and renders them, with their shadows, over the
footage.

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

The build stamps each extension with version `1.N.0`, where N is the number of
commits on the branch. Each new commit gives a higher version, so Blender sees
it as an update. `dist/` holds the extension zips, `index.json` and
`index.html`.

Install the extensions from that repository, or update them:

```sh
bin/install             # this host's Blender
bin/install --windows   # the Windows Blender, from WSL
```

`mise run install-extensions` builds, then runs `bin/install`. The task is not
named `install`, because tools that prepare a checkout run `mise run install`
to install its dependencies. The command adds the repository to
Blender once, as `blender-tools`, and then installs each extension that is
missing or older. An extension already at the built version is left alone. The
Windows Blender reads the repository from a copy in its own temp folder,
`%LOCALAPPDATA%\Temp\blender-tools\repository`. An extension with the same id
installed another way, such as an earlier Install from Disk, is removed first.
`--user DIR` installs into a separate Blender user folder.

Blender can also add the repository itself. Open Edit > Preferences > Get
Extensions > Repositories, add a remote repository with the `file://` URL of
`dist/index.json`, and install from there. Check for Updates then finds each new
build.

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
given, and the verdict says whether the solved focal agrees within 10%. That
tolerance covers a 35 mm equivalent rounded to whole millimetres, about 2%. It
also covers a focal measured on the sensor's 4:3 frame instead of the 16:9
video, 9% apart on the diagonal. And it covers the crop of digital
stabilisation, a few percent. Without a metadata focal the solve starts from 27
mm. It also tries 18 and 40.5 mm, unless a solve has already reached every frame
under 0.3 px with no point behind the camera, and keeps the best. The command
writes four files named after the clip. Without `--out`, they go to a
`clip-track` folder next to the clip.

- `out/clip.blend` holds the tracks and a camera that follows the solved path
  with the clip as its background.
- `out/clip.json` is the report.
- `out/clip.png` is a contact sheet of nine frames spread over the clip, with
  the solved 3D points drawn over the footage. On a good solve each dot stays on
  its feature from frame to frame.
- `out/clip-tracks.png` shows frames one above the other with each solved point
  labelled by its track name. Use it to pick tracks for the commands below.

Change a tracking option with `--set KEY=VALUE`, as often as needed.
`bin/track --help` lists the options and their defaults.

## Track a clip in Blender

Open the clip in the Movie Clip Editor. In the toolbar on the left (press T to
show it), open the Track tab and press Track and Solve in the Auto Track panel.
To track a plate, press Open Plate in the same panel and choose its
`plate.json`. The panel then shows the verdict, its reasons and the main numbers
of the report, with the plate's rate, device and metadata focal for a plate. The
scene gets the same camera as the `.blend` above. Blender does not save the file
for you.

## Drop cubes on a surface from a shell

Each command takes the `.blend` that `bin/track` wrote and changes it in place.
It writes a JSON report beside the `.blend`, named after it and the command:
`clip-surface.json`, `clip-scale.json`, `clip-drop.json` or `clip-preview.json`.

```sh
bin/surface out/clip.blend --find
bin/scale out/clip.blend Track.012 Track.031 0.297
bin/drop out/clip.blend --count 12 --size 0.06
bin/preview out/clip.blend
```

- `bin/surface` fits the surface to 3 or more named tracks, or with `--find` to
  the largest plane among the solved points. The surface becomes Z = 0, with +Z
  toward the camera.
- `bin/scale` makes the scene metric: the two named tracks are the given length
  apart, in metres. Until then every distance is in solve units.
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

- Surface: Find Surface selects the tracks of the largest plane among the solved
  points. Check or change the selection, then press Set Surface, which needs 3
  or more selected tracks. A translucent plane shows the fit in the 3D view.
- Scale: select exactly 2 tracks, enter the real length between them in metres
  and press Set Scale.
- Drop: set the count, cube size, drop height and seed, and press Drop Cubes.
  This also sets the scene up to render. Render the animation to get the footage
  with the cubes and their shadows.

## Read the report

`verdict` is `good`, `usable` or `failed`. `reasons` says in plain words what
lowered it, and `flags` names the same cases for scripts:

- `frames_unsolved`: some frames have no camera.
- `few_tracks`: a frame has fewer than 8 live tracks.
- `little_parallax`: the camera mostly rotates, so depth is unreliable and a
  tripod solve is the honest model. With the default `solver=auto` the tool then
  runs a tripod solve.
- `implausible_depth`: solved points sit at, near or behind the camera.
- `high_error`: the average error is high.
- `focal_disagrees`: the solved focal is more than 10% from the plate's metadata
  focal.
- `no_solve`: the solver found no camera path.

`failed` means fewer than half the frames solved or a large error. The limits
are in [`tracksolve/verdict.py`](tracksolve/verdict.py).

The numbers behind the verdict:

| Key                       | Meaning                                                                                                     |
| ------------------------- | ----------------------------------------------------------------------------------------------------------- |
| `frames`                  | Frames solved, the total, and the unsolved frames.                                                          |
| `error_px`                | Average, median and worst reprojection error of the tracks.                                                 |
| `live_tracks`             | Tracks used on each frame, with the fewest and their frame.                                                 |
| `focal_length_mm`         | The focal length the solve started from and the one it reached. `source` is `default`, `option` or `plate`. |
| `focal_check`             | For a plate with a metadata focal: both focals, their ratio, the tolerance and whether they agree.          |
| `plate`                   | For a plate: its report path, source, rate, device, lens and warnings.                                      |
| `keyframes`               | The two frames the solve started from.                                                                      |
| `parallax_px`             | The most parallax between two of nine frames spread over the clip.                                          |
| `seeds`                   | Each start focal and keyframe pair tried, with its first and best error and focal.                          |
| `rounds` and `best_round` | Each solve round of the winning seed, and the one kept.                                                     |
| `tracks` and `detection`  | Tracks found at each detection, dropped as too short, and used.                                             |

The surface report gives these in its `units`, `metres` or `solve units`:

| Key             | Meaning                                                           |
| --------------- | ----------------------------------------------------------------- |
| `points`        | Tracks used for the fit, and tracks rejected as off the plane.    |
| `residual`      | RMS and worst distance of the used tracks from the plane.         |
| `camera_height` | Camera height above the surface: first, last, lowest and highest. |
| `plane`         | The size and extent of the plane on the surface.                  |

The drop report lists where each cube starts and where it is on the last frame.
`resting` counts the cubes at rest on the surface.

## Test

```sh
mise run check
```

This lints, checks formatting and runs the tests. The tests render their own
clips in Blender, so they need it installed.

[docs/architecture.md](docs/architecture.md) maps the code and says how to add
an addon.
