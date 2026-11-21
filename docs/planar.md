# Pin an image to a flat thing

```sh
bin/planar out/clip.blend --frame 30 --corners 204,105 411,109 415,242 211,268 --image screen.png
```

Give the four corners of the flat thing on one frame, in image pixels from the
top left corner, in order around it. The image's top left corner goes on the
first. The source is the `.blend` that `bin/track` wrote, or a clip as
`bin/track` takes it. `--image` takes a still, a video, the first image of a
sequence or a folder of one; without it a numbered grid is pinned.

The command tracks the features inside the corners over the whole clip. It
stores the path as a plane track, so Blender's Plane Track Deform node works
with it. A `.blend` is changed in place, and the outputs go beside it. A clip
gets a `clip-planar` folder beside it, with `clip-planar.blend` in it.

- `clip-planar.json` is the report: [reports.md](reports.md#planar-report) lists
  its keys.
- `clip-planar.png` is a contact sheet of nine frames with the image in place.
- `clip-planar.mp4` is the clip with the image in place, at half resolution.

The `.blend` gets a node group, `Planar inserts`, that lays the image of each
planar track over the clip. A frame fails the track when fewer than 4 features
held, or when they crowd into too small a part of the quad to place its corners
within 1.5 px. The group hides the image there, and the report names those
frames. When the clip has a solved camera, a mesh plane with the image also sits
where the flat thing is in 3D.

A command that cannot run says why, exits with status 2 and leaves the `.blend`
as it was.

## Options

- `--name NAME` names the plane track and adds `-NAME` to the file names. A
  second run with the same name replaces the first.
- `--out DIR` puts the outputs in DIR. A `.blend` is still changed in place.
- `--set KEY=VALUE` changes a tracking option, as often as needed.
  `bin/planar --help` lists the options and their defaults.

## In Blender

The Auto Track panel's Planar section does the same. Press Pick Corners and
click the four corners on the frame shown, then press Planar Track. The plane
track is in its own tracking object: choose it in the Objects list of the
sidebar's Track tab to see the image in the editor.
