# Pour water

```sh
bin/liquid out/clip.blend --at 1 1100,900
bin/liquid out/clip.blend --object "Jug" --preset draft
bin/render out/clip.blend --frames 1 48
```

The Liquid over Footage extension does the same in Blender, in the Movie Clip
Editor's Liquid tab, with Click Pour, Fill Object and Clear Liquid. Both bake
Mantaflow liquid on a solved clip with a surface. The surface plane, the
proxies, holdouts and dropped bodies are colliders. Water that runs past the
surface plane's edge falls, onto the room floor proxy when there is one, and
otherwise out of the domain 0.2 m below the surface. Bound the surface with
`bin/surface --outline` to give a table its edges.

- `--at F X,Y` pours from above a point clicked on the set
  ([Holdouts](set-from-footage.md#holdouts)) on frame F, from the top left.
  `--radius` sets the stream's radius and `--above` how high it starts over that
  point, in metres. It pours down at `--speed` metres a second for `--seconds`
  from the first frame, then stops.
- `--object NAME` fills that closed mesh with water on the first frame and hides
  it from the render. A moving object hands its velocity to the water.
- The domain reaches `--around` past the source's path at the sides, and no more
  than 5 cm past the surface's edges. Its sides are open, so water that reaches
  them drains away as off a table's edge. The report warns when water reaches a
  side that `--around` set, as it should have room to spread there.
- `--voxel` is the cell size: 0.005 m is the default, and 0.01 m bakes about
  eight times faster to try a pour. A pour narrower than a voxel is refused, as
  it would emit nothing.
- `--preset draft` sets a voxel of 0.01, and `--preset final` one of 0.004. The
  flags given with it win. The Liquid tab lists the same presets in its header.
- The bake goes to `clip-liquid/` beside the `.blend`. The water is a glass-like
  mesh that refracts the footage under it. It stores its velocity, so the render
  blurs falling water over the shutter. The report names the last frame that
  holds water.
- Where the water lands, it lies in a puddle 3 mm deep over a wet stain, where
  the set's own colour turns darker and deeper. It grows for `--seconds` from
  the frame the water first lands, to the area that holds the water poured or
  the object's volume. It spreads past the domain's sides. Its edge stops at a
  step or a drop of the set, as water pins at a sharp edge. It runs over only
  when the set inside those edges cannot hold the water, and only then does the
  bake's water falling past the set's edge stay in the render. The report gives
  the puddle's first frame, its radius and area, and whether it spills.
