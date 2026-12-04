# Add smoke or fire

```sh
bin/smoke out/clip.blend --at 100 1100,900
bin/smoke out/clip.blend --object "Cube 01" --kind fire --voxel 0.02
bin/render out/clip.blend --frames 1 48
```

The Smoke over Footage extension does the same in Blender, in the Movie Clip
Editor's Smoke tab, with Click Emitter, Emit from Object and Clear Smoke. Both
bake Mantaflow smoke on a solved clip with a surface. The proxies, holdouts and
dropped bodies stop it.

- `--at F X,Y` emits from a point clicked on the set
  ([Holdouts](set-from-footage.md#holdouts)) on frame F, from the top left,
  `--radius` across; `--object NAME` emits from that mesh as it moves.
- `--kind` is `smoke`, `fire` or `both`. `--density` sets how thick it looks,
  and `--no-noise` skips the detail pass.
- The domain reaches `--around` past the emitter's path and `--above` over it,
  in metres. `--voxel` is the cell size: 0.01 m is the default, and 0.02 m bakes
  about eight times faster to try a setup.
- `--preset draft` sets a voxel of 0.02 and no noise pass, and `--preset final`
  a voxel of 0.01 with it. `--preset fire` sets a flame about 10 cm high on a
  desk: kind fire, radius 0.035, voxel 0.004, around 0.1, above 0.3, density 10
  with the noise pass. The flags given with it win. The Smoke tab lists the same
  presets in its header.
- A flame rises from a base that stays put, as one body whose tip breaks into
  tongues, and burns out within a hand's height. Its core absorbs the light
  behind it, so it keeps its colour over white paper. A glowing sphere over the
  emitter, hidden from the camera, flickers and casts the flame's warm light and
  shadows on the set.
- The bake goes to `clip-smoke/` beside the `.blend`. The report warns when the
  smoke leaves the domain's top where the camera sees it: raise `--above`.
