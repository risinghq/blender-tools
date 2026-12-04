# Light the CG like the room

```sh
bin/light out/clip.blend --environment --reference 1 1150,760 1420,725 1650,800 1350,870
bin/light out/clip.blend --pair 116 1673,650 1790,715 --penumbra 116 1780,712 1801,718 \
  --reference 1 1150,760 1420,725 1650,800 1350,870 --environment
```

The command takes a `.blend` with a surface, from `bin/surface`, and changes it
in place. Pixels are image pixels from the frame's top left corner. It writes
`clip-light.json` beside the `.blend`: [reports.md](reports.md#light-report)
lists its keys.

## Modes

The light has two modes. Soft mode lights the CG from the plate's environment,
for a room under soft light with no hard shadow. Shadows mode fits a light to
shadow pairs, for a clip with hard light. Without a shadow pair the light is in
soft mode, and the report says the clip shows no hard shadow to fit. With pairs
it is in shadows mode. `--mode soft` or `--mode shadows` picks one; shadows mode
needs stored pairs.

## Soft light

Soft mode needs the environment: pass `--environment` in the same command or
before. The world shows the environment, and by default nothing else lights the
scene. The surface and the proxies catch the shadow the CG casts under it. So a
cube darkens the surface softly around its base, and its faces darken away from
the room's light.

`--soft-key S` adds a large soft key: a sun 40° across, from the brightest part
of the environment some frame saw, at least 10° above the horizon. It gives a
share S of the reference's light, from 0 up to below 1. The default is 0, no
key. A soft key needs such a bright part.

With a reference, the command sets the level of the environment's unseen
directions, so that a card of `--albedo` renders to the plate's value. The seen
directions keep the plate's level. When the unseen part would come out darker
than it was filled at, both parts scale alike instead. `--ambient` does not
count in soft mode. Without a reference, the environment keeps the plate's
level.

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
of a white or grey surface, such as a sheet of paper, on the surface plane or on
the top of one holdout. The command samples the plate inside it on up to 12
frames, spread over the frames that show all of it clear of the holdouts. It
reads them in the colour space that `plate.json` names, or the clip's own for a
clip that is not a plate.

It then renders a CG card of `--albedo` (default 0.8) over the region in Cycles.
In shadows mode it sets the key's colour and strength so that the key alone
gives the card `1 - ambient` of the plate's value. The world's colour gives the
rest, the `--ambient` share (default 0.3). `--ambient 0` puts all of it on the
key. Soft mode sets the environment's level instead, as above. Lamps and
emitters the scene already has, such as the default `Light`, stay. The command
measures what they give the card and sets its own light for the rest. Such a
lamp lights CG away from the card differently from the plate, so hide it from
the render for the closest match. The command refuses when they alone make the
card as bright as the plate. The command renders the card once more under all
the light and reports the difference from the plate.

`--preset white-paper` sets the albedo to 0.8, and `--preset grey-card` to 0.18,
a photographic grey card. The Light tab lists them in its header.

## Environment

`--environment` projects 12 frames spread over the clip onto the surface, the
proxies and the holdouts. It sees them from above the middle of the surface, and
writes a 512 × 256 equirectangular panorama, scene-linear, to
`clip-environment.exr` beside the `.blend`. Its alpha marks the directions some
frame saw. Directions no frame saw, such as the ceiling and the room behind the
camera, are filled smoothly from the seen ones on the same side of the horizon,
the nearer weighing more. Above the horizon the unseen room is walls and
ceiling; filled from the desk below, it would cast the desk's colour on the CG.
A side with nothing seen is filled from the other. The world shows it, tinted by
the reference when there is one, so it lights and reflects in the CG. The clip
must be an image sequence, such as a plate.

`clip-environment.png` beside it shows the world as it lights the scene, in
sRGB. A magenta line outlines the directions frames saw, and a green cross marks
the brightest part, where a soft key comes from.

## In Blender

The Movie Clip Editor's Light tab does the same. Its first row picks the mode,
Soft or Shadow Pairs.

In Soft mode, Bake Environment comes first. Soft Key sets the soft key's share,
and the button beside it lights the scene in soft mode with that share. Click
Reference takes 3 or more clicks around the region; press Enter to end.

In Shadow Pairs mode, pick the type, or Auto. Click Shadow Pair takes two clicks
on the footage, the object point and then its shadow, and adds the pair to those
fitted. The button beside it fits the pairs again as the type picked. Click
Penumbra takes the inner and outer edge. Click Reference sets the level. Bake
Environment adds the world beside the fitted light, so it needs a pair first.
The button beside it lights the scene in shadows mode from the stored pairs.

Bake Environment needs a saved `.blend`. The X button forgets the pairs, the
penumbra and the reference; a baked environment stays and lights the scene. Esc
or a right click cancels a click.

## What stays

The step stores its clicks and the fitted light in the solve's space. It builds
the light again when the surface or the scale changes, and a new solve removes
it. Without the step, the scene has one fixed sun and a grey world. A step that
cannot run says why, exits with status 2, and leaves the `.blend` and the
environment file as they were.
