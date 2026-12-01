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
keeps it as the `extensions` artifact. [architecture.md](architecture.md) maps
the code and says how to add an addon.
