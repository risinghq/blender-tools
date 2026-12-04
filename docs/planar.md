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
planar track over the clip. The image takes the clip's light: where the plane
falls under its own brightest light, in a shadow or a falloff, the image darkens
by as much. It blurs with the plane's motion over the plate's shutter, the same
one the CG render uses, so an image sequence without blur keeps a sharp image.
The 2D track loses a frame when fewer than 4 features held, or when they crowd
into too small a part of the quad to place its corners within 1.5 px.

When the clip has a solved camera, the flat thing is also placed in 3D, and a
mesh plane with the image sits there. Its corners, seen through the solved
camera, fill every frame the 2D track lost, including frames where the flat
thing is partly or wholly out of view: the frame's edge cuts the image. They
also replace the 2D track's corners on a frame where the two are farther apart
than `agree_limit`, 3 px at 1080 lines. They replace them too where the two are
farther apart than the spread over the other frames allows, when that is more
than `max_corner_noise`. The report marks each frame `tracked` or `solved`. When
the 2D track is that far from the plane on more than half its frames, the plane
fills no frame, and the report says so.

A frame with no corners fails: the group hides the image there, and the report
names those frames. Without a solved camera these are the frames the 2D track
lost. With one, they are the frames the camera is not solved on, or where part
of the quad is behind the camera.

A command that cannot run says why, exits with status 2 and leaves the `.blend`
as it was.

## Options

- `--name NAME` names the plane track and adds `-NAME` to the file names. A
  second run with the same name replaces the first.
- `--out DIR` puts the outputs in DIR. A `.blend` is still changed in place.
- `--set KEY=VALUE` changes a tracking option, as often as needed.
  `bin/planar --help` lists the options and their defaults.

## In Blender

The Movie Clip Editor's Planar tab does the same. Press Pick Corners and click
the four corners on the frame shown, then press Planar Track. The plane track is
in its own tracking object: choose it in the Objects list of the sidebar's Track
tab to see the image in the editor.
