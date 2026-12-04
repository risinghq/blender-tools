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
- The bake goes to `clip-sand/` beside the `.blend`, one PLY of particle
  positions per frame. A `Sand` object reads them back and wraps them in one
  smoothed surface. Its material draws grains 0.7 mm across, each with its own
  tint and bump, so the pile renders as fine sand.
- The extension carries the `warp-lang` and `newton` wheels for its platform.
  The solver runs on the CPU. A draft pour of about 1,400 grains over 60 frames
  bakes in under 10 seconds.
