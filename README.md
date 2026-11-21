# blender-tools

Blender extension and headless scripts for camera tracking and scene automation

The first tool tracks a video clip on its own and solves the camera that filmed
it. It then reports how good the solve is and gives a verdict of `good`,
`usable` or `failed`. It runs from a shell with Blender in the background, or
from a panel in Blender's Movie Clip Editor. Both run the same code. It needs
Blender 5.3.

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

`bin/track` finds Blender there, then at the default Windows install path, then
on `PATH`. Set `BLENDER` to use another binary.

Build the extension and install it into Blender:

```sh
mise run build
blender --command extension install-file -r user_default -e dist/track_solve-1.1.0.zip
```

Or open Edit > Preferences > Add-ons in Blender, pick Install from Disk in the
menu at the top right, and choose the zip.

## Track a clip from a shell

```sh
bin/track clip.mp4 --out out/
```

The clip is a video file or the first image of a numbered sequence. The command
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
The panel then shows the verdict, its reasons and the main numbers of the
report. The scene gets the same camera as the `.blend` above. Blender does not
save the file for you.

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
- `no_solve`: the solver found no camera path.

`failed` means fewer than half the frames solved or a large error. The limits
are in [`tracksolve/verdict.py`](tracksolve/verdict.py).

The numbers behind the verdict:

| Key                       | Meaning                                                            |
| ------------------------- | ------------------------------------------------------------------ |
| `frames`                  | Frames solved, the total, and the unsolved frames.                 |
| `error_px`                | Average, median and worst reprojection error of the tracks.        |
| `live_tracks`             | Tracks used on each frame, with the fewest and their frame.        |
| `focal_length_mm`         | The focal length the solve started from and the one it reached.    |
| `keyframes`               | The two frames the solve started from.                             |
| `parallax_px`             | The most parallax between two of nine frames spread over the clip. |
| `rounds` and `best_round` | Each solve round, and the one kept.                                |
| `tracks` and `detection`  | Tracks found at each detection, dropped as too short, and used.    |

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
