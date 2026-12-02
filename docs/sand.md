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

- `--at F X,Y` pours a column from above a point clicked on the surface on frame
  F, from the top left. `--radius` sets its radius, `--height` how tall it is
  and `--above` how high its bottom starts over the surface, in metres.
- `--object NAME` fills that closed mesh with sand and hides it from the render.
- `--voxel` is the solver's cell size; each cell holds 27 grains. 0.02 m is the
  default, and 0.04 m bakes an eighth of the grains to try a pour. A bake over
  400,000 grains is refused.
- `--friction` is the tangent of the pile's slope: 0.68 piles at about 34
  degrees.
- `--preset draft` sets a voxel of 0.04, and `--preset final` one of 0.02. The
  flags given with it win. The Sand tab lists the same presets in its header.
- The bake goes to `clip-sand/` beside the `.blend`, one PLY of grain positions
  per frame, and a `Sand` object reads them back as points.
- The extension carries the `warp-lang` and `newton` wheels for its platform.
  The solver runs on the CPU. A draft pour of about 1,400 grains over 60 frames
  bakes in under 10 seconds.
