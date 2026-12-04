# blender-tools

Blender extensions that put CG into real footage so it looks shot there. They
solve the camera that filmed a clip, lay out the room it shows in metres, light
the CG as the room was lit, and drop rigid bodies, bake smoke or pin an image
into it. Each extension is a tab in Blender's Movie Clip Editor and installs on
its own. A shell command beside each runs the same code with Blender in the
background.

## Install

On Linux, this script downloads Blender 5.3.0 into `~/.cache/cap/blender/`:

```sh
sh tools/install-blender.sh
```

The commands find Blender there, then at the default Windows install path, then
on `PATH`. Set `BLENDER` to use another binary.

Build every extension and an extension repository into `dist/`, then install the
extensions from it, or update them:

```sh
mise run build
bin/install             # this host's Blender
bin/install --windows   # the Windows Blender, from WSL
```

`bin/install` adds the repository to Blender once, as `blender-tools`, and then
installs each extension that is missing or at another version. `--user DIR`
installs into a separate Blender user folder.

## Example

Track a clip, set a surface and a scale from an A4 sheet on it, drop twelve
cubes and preview them over the footage:

```sh
bin/track clip.mp4 --out out/
bin/surface out/clip.blend --rect --frame 1 --corners 1016,742 1422,695 1795,812 1339,914 --preset a4
bin/drop out/clip.blend --count 12 --size 0.06
bin/preview out/clip.blend
```

## Extensions

Each clip below shows one extension on the same stock clip of documents on a
table. Planar Insert runs on a close-up of a map, because it needs a flat
surface with detail across it.

<table>
<tr>
<td width="50%"><img src="docs/media/track.webp" alt="Auto Track's solved points drawn over the documents"><br>
<b>Auto Track</b> (Track tab) tracks and solves the clip's camera and grades the
solve. <a href="docs/track-solve.md">Manual</a></td>
<td width="50%"><img src="docs/media/set.webp" alt="Set from Footage floor proxy drawn over the table"><br>
<b>Set from Footage</b> (Set tab) sets the surface, the scale, the walls and the
holdouts. <a href="docs/set-from-footage.md">Manual</a></td>
</tr>
<tr>
<td><img src="docs/media/light.webp" alt="Light Match lighting a chrome and a white sphere on the documents"><br>
<b>Light Match</b> (Light tab) lights the scene from the footage or its
shadows. <a href="docs/light.md">Manual</a></td>
<td><img src="docs/media/drop.webp" alt="Drop Bodies cubes landing on the documents"><br>
<b>Drop Bodies</b> (Drop tab) drops cubes or objects onto the set as rigid
bodies. <a href="docs/drop.md">Manual</a></td>
</tr>
<tr>
<td><img src="docs/media/planar.webp" alt="Planar Insert numbered grid pinned to a map as the camera pans"><br>
<b>Planar Insert</b> (Planar tab) pins an image to a flat thing and tracks it.
<a href="docs/planar.md">Manual</a></td>
<td><img src="docs/media/smoke.webp" alt="Smoke over Footage fire burning on the documents"><br>
<b>Smoke over Footage</b> (Smoke tab) bakes smoke or fire on the set.
<a href="docs/smoke.md">Manual</a></td>
</tr>
<tr>
<td><img src="docs/media/sand.webp" alt="Sand over Footage grains settling over the documents"><br>
<b>Sand over Footage</b> (Sand tab) pours or fills granular sand on the set.
<a href="docs/sand.md">Manual</a></td>
<td><img src="docs/media/liquid.webp" alt="Liquid over Footage water poured onto the documents, spreading into a puddle that wets the paper"><br>
<b>Liquid over Footage</b> (Liquid tab) pours or fills water on the set.
<a href="docs/liquid.md">Manual</a></td>
</tr>
</table>

Footage:
[Documents on Table](https://www.pexels.com/video/documents-on-table-8870087/)
by MART PRODUCTION and
[Close-up View Of A Map](https://www.pexels.com/video/close-up-view-of-a-map-3010397/)
by Athena Sandrini, both on Pexels.

The shell also turns footage into a plate ([plate.md](docs/plate.md)), renders
passes over the footage ([render.md](docs/render.md)), and exports the lens as
ST-maps and the camera for a compositor ([lens.md](docs/lens.md)).

[docs/README.md](docs/README.md) is the manual's index.
[docs/development.md](docs/development.md) says how to check a change.
