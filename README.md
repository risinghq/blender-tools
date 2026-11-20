# blender-tools

Blender extension and headless scripts for camera tracking and scene automation

The first tool tracks a video clip on its own and solves the camera that filmed
it. It then reports how good the solve is and gives a verdict of `good`,
`usable` or `failed`. It runs from a shell with Blender in the background, or
from a panel in Blender's Movie Clip Editor. Both run the same code. It needs
Blender 5.3.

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
blender --command extension install-file -r user_default -e dist/track_solve-1.0.0.zip
```

Or open Edit > Preferences > Add-ons in Blender, pick Install from Disk in the
menu at the top right, and choose the zip.

## Track a clip from a shell

```sh
bin/track clip.mp4 --out out/
```

The clip is a video file or the first image of a numbered sequence. The command
writes three files named after the clip. Without `--out`, they go to a
`clip-track` folder next to the clip.

- `out/clip.blend` holds the tracks and a camera that follows the solved path
  with the clip as its background.
- `out/clip.json` is the report.
- `out/clip.png` is a contact sheet of nine frames spread over the clip, with
  the solved 3D points drawn over the footage. On a good solve each dot stays on
  its feature from frame to frame.

Change a tracking option with `--set KEY=VALUE`, as often as needed.
`bin/track --help` lists the options and their defaults.

## Track a clip in Blender

Open the clip in the Movie Clip Editor. In the toolbar on the left (press T to
show it), open the Track tab and press Track and Solve in the Auto Track panel.
The panel then shows the verdict, its reasons and the main numbers of the
report. The scene gets the same camera as the `.blend` above. Blender does not
save the file for you.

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

## Test

```sh
mise run check
```

This lints, checks formatting and runs the tests. The tests render their own
clips in Blender, so they need it installed.
