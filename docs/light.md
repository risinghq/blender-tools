# Light the CG like the room

```sh
bin/light out/clip.blend --pair 116 1673,650 1790,715 --penumbra 116 1780,712 1801,718 \
  --reference 1 1150,760 1420,725 1650,800 1350,870 --environment
```

The command takes a `.blend` with a surface, from `bin/surface`, and changes it
in place. Pixels are image pixels from the frame's top left corner. It writes
`clip-light.json` beside the `.blend`: [reports.md](reports.md#light-report)
lists its keys.

## Shadows

`--pair F X,Y X,Y` is a frame, a point on a real object, and the same point of
its shadow on the surface. The object point is where its ray meets a holdout, or
a solved track within 8 px of it above the surface. So add a holdout over the
object first, with `bin/holdout`, or click a tracked corner. The shadow point is
cast onto the surface. Repeat `--pair` for more pairs. The pairs given replace
the ones stored.

One pair gives a sun. Pairs whose rays toward the light agree within 3° give a
sun along their mean. Pairs that do not agree give a point light where their
rays meet, in the least squares sense. `--type sun`, `point` or `area` picks the
kind. An area light faces the middle of the shadows. A point or area light takes
2 pairs or more whose rays meet above the objects. Alone, `--type` fits the
stored pairs again as that kind.

## Softness

`--penumbra F X,Y X,Y` is a frame and the inner and outer edge of one shadow's
soft edge, on the surface. It sizes the light from the pair whose shadow is
nearest. A sun gets the penumbra's width across its rays over its distance from
the object, as an angle. A point or area light gets a diameter: that width times
the light's distance from the object, over the shadow's. Without a penumbra the
light is 10° across, as seen from the middle of the shadows.

## Colour and level

`--reference F X,Y X,Y X,Y ...` is a frame and 3 or more points around a region
of a white or grey surface on the surface plane, such as a sheet of paper. The
command samples the plate inside it on up to 12 frames, spread over the frames
that show all of it clear of the holdouts. It reads them in the colour space
that `plate.json` names, or the clip's own for a clip that is not a plate.

It then renders a CG card of `--albedo` (default 0.8) over the region in Cycles.
It sets the key's colour and strength so that the key alone gives the card
`1 - ambient` of the plate's value. The world's colour gives the rest, the
`--ambient` share (default 0.3). It renders the card once more under both and
reports the difference from the plate. `--ambient 0` puts all of it on the key.

## Environment

`--environment` projects 12 frames spread over the clip onto the surface, the
proxies and the holdouts. It sees them from above the middle of the surface, and
writes a 512 × 256 equirectangular panorama, scene-linear, to
`clip-environment.exr` beside the `.blend`. Directions no frame saw take the
mean of the seen ones. The world shows it, tinted by the reference when there is
one, so it lights and reflects in the CG. The clip must be an image sequence,
such as a plate.

## In Blender

The Auto Track panel's Light section does the same. Pick the type, or Auto.
Click Shadow Pair takes two clicks on the footage, the object point and then its
shadow, and adds the pair to those fitted. The button beside it fits the pairs
again as the type picked. Click Penumbra takes the inner and outer edge. Click
Reference takes 3 or more clicks around the region; press Enter to end. Bake
Environment needs a saved `.blend`. The X button forgets the pairs, the penumbra
and the reference. Esc or a right click cancels a click.

## What stays

The step stores its clicks and the fitted light in the solve's space. It builds
the light again when the surface or the scale changes, and a new solve removes
it. Without the step, the scene has one fixed sun and a grey world. A step that
cannot run says why, exits with status 2, and leaves the `.blend` and the
environment file as they were.
