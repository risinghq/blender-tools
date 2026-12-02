# Track a clip

```sh
bin/track clip.mp4 --out out/
```

The command tracks the clip, solves the camera that filmed it, and grades the
solve `good`, `usable` or `failed`. The report also says how much rolling
shutter is in the solve's error and which focal lengths fit the clip almost as
well as the solved one.

The Auto Track extension does the same in Blender. Open the clip in the Movie
Clip Editor. In the toolbar on the left (press T to show it), open the Track tab
and press Track and Solve. To track a plate, press Open Plate and choose its
`plate.json`.

The clip is a video file, the first image of a numbered sequence, or a plate
folder or its `plate.json` ([plate.md](plate.md)). The outputs of a plate are
named after its folder. A plate sets the scene's frame rate and the clip's
colour space. When its metadata gives a focal length, the solve starts from it
unless `--set focal_length=` is given, and the verdict says whether the solved
focal agrees within 10%. Without a metadata focal the solve starts from 27 mm.
It also tries 18 and 40.5 mm, unless a solve has already reached every frame
under 0.3 px with no point behind the camera. Each start runs twice, and the
solve two starts agree on is kept, so a second run of the same clip keeps the
same solve.

## Outputs

The command writes four files named after the clip. Without `--out`, they go to
a `clip-track` folder next to the clip.

- `out/clip.blend` holds the tracks and a camera that follows the solved path
  with the clip as its background.
- `out/clip.json` is the report: [reports.md](reports.md) lists its keys.
- `out/clip.png` is a contact sheet of nine frames spread over the clip, with
  the solved 3D points drawn over the footage. On a good solve each dot stays on
  its feature from frame to frame.
- `out/clip-tracks.png` shows frames one above the other with each solved point
  labelled by its track name. Use it to pick tracks for the set commands.

In Blender the panel shows the verdict, its reasons and the main numbers of the
report, with the rolling shutter readout and the focal range, and the plate's
rate, device and metadata focal for a plate. The scene gets the same camera as
the `.blend` above. Blender does not save the file for you. On a solved clip,
Track and Solve asks first. A new solve replaces the tracks and camera, and
clears the surface, scale, proxies, holdouts, light, drop, smoke, sand, liquid
and cloth built on them. An object you filled with sand or liquid shows in the
render again and loses its flow.

## Options

After the solve, the command solves the clip 13 more times with the focal fixed,
from 0.625 to 1.6 times the solved focal, to find the focals the clip cannot
tell apart. `--set focal_samples=0` skips this, and another count changes it.

Change a tracking option with `--set KEY=VALUE`, as often as needed.
`bin/track --help` lists the options and their defaults.
