# Pour water

```sh
bin/liquid out/clip.blend --at 1 1100,900
bin/liquid out/clip.blend --object "Jug" --preset draft
bin/render out/clip.blend --frames 1 48
```

The Liquid over Footage extension does the same in Blender, in the Movie Clip
Editor's Liquid tab, with Click Pour, Fill Object and Clear Liquid. Both bake
Mantaflow liquid on a solved clip with a surface. The surface is the floor; the
proxies, holdouts and dropped bodies are colliders.

- `--at F X,Y` pours from above a point clicked on the surface on frame F, from
  the top left. `--radius` sets the stream's radius and `--above` how high it
  starts over the surface, in metres. It pours down at `--speed` metres a second
  for `--seconds` from the first frame, then stops.
- `--object NAME` fills that closed mesh with water on the first frame and hides
  it from the render. A moving object hands its velocity to the water.
- The domain reaches `--around` past the source's path at the sides. Its sides
  are open, so water that reaches them drains away as off a table's edge.
- `--voxel` is the cell size: 0.01 m is the default, and 0.02 m bakes about
  eight times faster to try a pour.
- `--preset draft` sets a voxel of 0.02, and `--preset final` one of 0.01. The
  flags given with it win. The Liquid tab lists the same presets in its header.
- The bake goes to `clip-liquid/` beside the `.blend`. The water is a glass-like
  mesh, and the render shows the footage through it.
- Water that spreads thinner than a voxel leaves the simulation, so a short pour
  is gone once it has spread out. The report names the last frame that holds
  water; pour for longer or lower the voxel to keep a puddle.
