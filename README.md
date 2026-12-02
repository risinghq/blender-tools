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

| Extension           | Tab    | What it does                                             | Manual                                          |
| ------------------- | ------ | -------------------------------------------------------- | ----------------------------------------------- |
| Auto Track          | Track  | Tracks and solves the clip's camera and grades the solve | [track-solve.md](docs/track-solve.md)           |
| Set from Footage    | Set    | Sets the surface, the scale, the walls and the holdouts  | [set-from-footage.md](docs/set-from-footage.md) |
| Light Match         | Light  | Lights the scene from the footage or its shadows         | [light.md](docs/light.md)                       |
| Drop Bodies         | Drop   | Drops cubes or objects onto the set as rigid bodies      | [drop.md](docs/drop.md)                         |
| Planar Insert       | Planar | Pins an image to a flat thing and tracks it              | [planar.md](docs/planar.md)                     |
| Smoke over Footage  | Smoke  | Bakes smoke or fire on the set                           | [smoke.md](docs/smoke.md)                       |
| Sand over Footage   | Sand   | Pours or fills granular sand on the set                  | [sand.md](docs/sand.md)                         |
| Liquid over Footage | Liquid | Pours or fills water on the set                          | [liquid.md](docs/liquid.md)                     |

The shell also turns footage into a plate ([plate.md](docs/plate.md)), renders
passes over the footage ([render.md](docs/render.md)), and exports the lens as
ST-maps and the camera for a compositor ([lens.md](docs/lens.md)).

[docs/README.md](docs/README.md) is the manual's index.
[docs/development.md](docs/development.md) says how to check a change.
