# Manual

Read the pages in the order a shot goes through them.

1. [Turn footage into a plate](plate.md)
2. [Track a clip](track-solve.md): Auto Track
3. [Lay out the room](set-from-footage.md): Set from Footage
4. [Light the CG like the room](light.md): Light Match
5. [Drop objects onto the set](drop.md): Drop Bodies
6. [Add smoke or fire](smoke.md): Smoke over Footage
7. [Pour sand](sand.md): Sand over Footage
8. [Pour water](liquid.md): Liquid over Footage
9. [Drop cloth](drape.md): Drape over Footage
10. [Pin an image to a flat thing](planar.md): Planar Insert
11. [Render over the footage](render.md)
12. [Export the lens and the camera](lens.md)
13. [Reports](reports.md): the keys of every JSON report
14. [Architecture](architecture.md): the code map
15. [Development](development.md)

Each `bin/` command after `bin/track` takes the `.blend` that `bin/track` wrote.
A command that changes it does so in place and writes a JSON report beside it,
named after it and the command, such as `clip-surface.json`. A command that
cannot run says why, exits with status 2 and leaves the `.blend` as it was. Each
command's `--help` lists its options.

In Blender, each extension is a tab in the Movie Clip Editor's toolbar. A button
that cannot run is greyed out, and its tooltip says why. Each section shows its
last result.
