# Pour sand

```sh
bin/sand out/clip.blend --at 1 1100,900
bin/sand out/clip.blend --object "Bucket" --preset draft
bin/render out/clip.blend --frames 1 48
```

The Sand over Footage extension does the same in Blender, in the Movie Clip
Editor's Sand tab, with Click Pour, Fill Object and Clear Sand. Both bake
granular sand with Newton's implicit MPM solver on a solved clip with a surface.
The surface is the floor; the proxies, holdouts and dropped bodies are
colliders, and a moving one pushes the sand.

- `--at F X,Y` pours a stream from a nozzle over a point clicked on the set
  ([Holdouts](set-from-footage.md#holdouts)) on frame F, from the top left. The
  stream falls and builds a cone where it lands. `--radius` sets the nozzle's
  radius and `--above` its height over that point, in metres. `--speed` is how
  fast the sand leaves the nozzle, in metres per second, and `--seconds` how
  long it pours. The report warns when the clip ends before the pour does.
- `--object NAME` fills that closed mesh with sand and hides it from the render.
- `--voxel` is the solver's cell size; each cell holds 27 particles. 0.005 m is
  the default, and 0.01 m bakes an eighth of the particles to try a pour. A bake
  over 400,000 particles is refused.
- `--friction` is the tangent of the pile's slope: 0.68 piles at about 31
  degrees.
- `--preset draft` sets a voxel of 0.01, and `--preset final` one of 0.005. The
  flags given with it win. The Sand tab lists the same presets in its header.
- The bake goes to `clip-sand/` beside the `.blend`, two PLYs per frame.
  `grains_NNNN.ply` holds the particle positions. `render_NNNN.ply` holds 64
  render grains per particle in the pile's outer shell and in the stream, each
  at a fixed place around its particle, with a fixed `tint` and its particle's
  velocity as `vx`, `vy` and `vz`. A `Sand` object draws the render grains as
  points 0.4 mm across, each its own colour, over a darker smoothed core set a
  little inside the pile. About one grain in twelve is smooth and glints. When
  the plate has a shutter, falling grains blur along their velocity. Frames
  after the pile settles are hard links to the last frame written.
- The extension carries the `warp-lang` and `newton` wheels for its platform.
  The solver runs on the CPU. A draft pour of about 1,400 grains over 60 frames
  bakes in under 10 seconds.
