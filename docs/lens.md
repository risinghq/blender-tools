# Export the lens and the camera

```sh
bin/lens out/clip.blend --out lens/
bin/export out/clip.blend --out handoff/
```

Both commands take the `.blend` that `bin/track` wrote and leave it unchanged.

## Lens

`bin/lens` reads the lens the solve found: the distortion model, its
coefficients, the focal length and the principal point. Square pixels only.
Without `--out` the files go to a `clip-lens` folder next to the `.blend`.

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

## Camera and layout

`bin/export` writes the solved camera and the layout for a compositor or a game
engine: the surface, the walls, the holdouts and the dropped bodies. Without
`--out` the files go to a `clip-export` folder next to the `.blend`.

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
