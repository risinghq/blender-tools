# Drop cloth

```sh
bin/drape out/clip.blend --at 1 1100,900
bin/drape out/clip.blend --object "Box" --preset draft
bin/render out/clip.blend --frames 1 48
```

The Drape over Footage extension does the same in Blender, in the Movie Clip
Editor's Drape tab, with Click Drop, Drape Object and Clear Drape. Both drop a
square sheet of cloth on a solved clip with a surface and bake it with Blender's
Geometry Nodes cloth. The surface, the proxies, the holdouts and the dropped
bodies are colliders.

- `--at F X,Y` drops the sheet from `--above` over a point clicked on the set
  ([Holdouts](set-from-footage.md#holdouts)) on frame F, from the top left.
- `--object NAME` drops it from `--above` over that mesh's top on the first
  frame. The mesh becomes a collider, and the cloth rests on it.
- `--size` is the sheet's side and `--cell` its cell size, in metres. 0.01 m is
  the default cell, and 0.02 m has a quarter of the vertices to try a drape.
- `--bend` from 0 to 1 lets the cloth fold more, and `--friction` holds it on
  what it lands on.
- `--preset draft` sets a cell of 0.02, and `--preset final` one of 0.01. The
  flags given with it win. The Drape tab lists the same presets in its header.
- The bake is packed into the `.blend`, so a render host needs no cache folder.
- The report warns when the cloth fell through the surface, which a smaller cell
  fixes, or still moves on the last frame, which a lower drop fixes.
