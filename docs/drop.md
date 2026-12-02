# Drop objects onto the set

```sh
bin/drop out/clip.blend --count 12 --size 0.06
bin/preview out/clip.blend
```

The Drop Bodies extension does the same in Blender, in the Movie Clip Editor's
Drop tab: choose Cubes, an Object or a Collection, from this file or another,
and press Drop. It needs a surface from [Set from Footage](set-from-footage.md).
Drop also sets the scene up to render; [render.md](render.md) renders it.

`bin/drop` drops cubes onto the surface from above the frame and bakes their
fall. Each lands where the camera sees it from the first frame until it is down.
`--object` or `--collection` drops copies of that instead, from `--from FILE` or
the `.blend` itself, turned up to `--tilt` and `--spin` degrees and scaled in
`--scale MIN,MAX`. A new drop replaces the last one. Without a scale it warns
that gravity and sizes are not physical.

`--pieces N` breaks each body into N pieces glued together, and the glue breaks
where the landing strains it. The cut faces take the material `Dropped Inside`.
`--strength` sets how hard the glue holds: 1 breaks under the body's own weight,
the default 300 lets a 0.2 m body dropped 1 m break about half its joints, and
2000 holds it whole. Only a closed mesh breaks into pieces.

```sh
bin/drop out/clip.blend --preset shatter --strength 100
```

`--preset NAME` starts from a named set of values, and the flags given with it
win. The Drop tab lists the same presets in its header.

| Preset    | Sets                                                   |
| --------- | ------------------------------------------------------ |
| `dice`    | 5 cubes of 0.016, the common 16 mm die                 |
| `upright` | tilt 0, spin 360, scale 1,1: upright, turned about up  |
| `scatter` | tilt 180, spin 360, scale 0.8,1.25: any angle and size |
| `shatter` | 1 cube of 0.2 in 20 pieces, strength 300               |

`bin/preview` renders `clip-preview.mp4` at half resolution with 16 samples, and
`clip-preview.png`, a contact sheet of nine frames of the composite.
