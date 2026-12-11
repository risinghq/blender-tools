# Development

```sh
mise run check
```

This lints, checks formatting and runs the tests. The tests render their own
clips in Blender, so they need it installed (see the README's Install).

`mise run fix` formats and applies the safe lint fixes. `mise run build` builds
every extension and the extension repository into `dist/`, and
`mise run install-extensions` builds, then runs `bin/install`. The `build`
workflow builds the same `dist/` on every pull request and push to master and
keeps it as the `extensions` artifact.

`mise run demos` builds a demo of each extension into `dist/demos/`: a zip of a
`.blend` and the footage it opens, set up as far as the extension's first
button. `uv run python tools/demos.py drop smoke` builds only those two, and
`--clips DIR` keeps the rendered footage between runs. The `demos` workflow
builds them on demand (`gh workflow run demos`) and keeps the zips as the
`demos` artifact; pull requests check the builder through `tests/test_demos.py`.
[architecture.md](architecture.md) maps the code and says how to add an addon.
