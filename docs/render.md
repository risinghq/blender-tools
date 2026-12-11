# Render over the footage

```sh
bin/render out/clip.blend --frames 1 48
```

The command renders the clip at full resolution with 64 samples into
`clip-render/`: one multilayer EXR per frame in `clip-passes/`, holding the
composite and the undistorted CG with its holdout alpha, the caught shadow, AO,
depth and vectors, and the composite as 16-bit PNGs in `clip-comp/`. Render
Animation in Blender writes the same EXRs.

- `--frames FIRST LAST`, `--samples` and `--percentage` narrow it.
- A render replaces only its own frames in those folders, so a stopped render
  resumes with `--frames` from the frame it stopped on.
- `--hosts zeus,poseidon` splits the frames into batches over those fleet hosts
  through `cap`, or a Windows PC named `win:NAME` over ssh, with the smoke or
  liquid cache and the images the file reads sent once to each host. A host that
  fails stops, and the others render its batch. `--batch N` sets the frames in a
  batch.
- Water, glass and chrome see the footage. A ray they bend or reflect onto the
  surface, a proxy or a holdout shows the plate where the camera saw that point.
  A ray that misses them, as through water falling off the table's edge, shows
  the plate the camera saw in its direction. A mirror-smooth surface, as water,
  sees the plate's edge row past the frame's sides and bottom, and a room fading
  in above it: a dim wall with a bank of windows ahead of the camera, fixed in
  the world. Water shows the panes and mullions where it mirrors the room over
  the table. A rough surface sees the scene's world outside the frame.
