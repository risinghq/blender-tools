# Architecture

blender-tools holds several Blender addons. Each addon has shell commands that
drive Blender in the background, and a Blender extension with a panel. Both call
the same Python. Everything that is not one addon's own work lives in one shared
package, `blender_tools`.

## Layout

| Path                                                      | What it holds                                                                                                      |
| --------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| [`blender_tools/`](../blender_tools/)                     | The shared package. It is built into a wheel that every extension bundles.                                         |
| [`tracksolve/`](../tracksolve/)                           | Auto Track: tracking, solving, the verdict, the surface, scale and drop steps.                                     |
| [`extensions/track_solve/`](../extensions/track_solve/)   | Auto Track's extension: `__init__.py` with its operators and panel, and `blender_manifest.toml` without a version. |
| [`bin/`](../bin/)                                         | The shell commands. Each is a stub that puts the repository on `sys.path` and calls one `main`.                    |
| [`tools/build.py`](../tools/build.py)                     | Builds every extension and the extension repository into `dist/`.                                                  |
| [`tools/install-blender.sh`](../tools/install-blender.sh) | Downloads the Linux Blender 5.3 into `~/.cache/cap/blender/`.                                                      |
| [`tests/`](../tests/)                                     | pytest tests. `tests/blender/` holds scripts that tests and people run in Blender.                                 |

`blender_tools` modules:

| Module                                     | bpy | Role                                                                                                                               |
| ------------------------------------------ | --- | ---------------------------------------------------------------------------------------------------------------------------------- |
| [`runner`](../blender_tools/runner.py)     | no  | Finds Blender and runs a script or module in it: on this host, in the Windows Blender from WSL, or on a fleet host. `bin/blender`. |
| [`session`](../blender_tools/session.py)   | yes | The Blender side of every run: runs the script, records `run.json`, and quits Blender.                                             |
| [`job`](../blender_tools/job.py)           | no  | One step a shell command hands to Blender, its report, and the refusal rule.                                                       |
| [`report`](../blender_tools/report.py)     | no  | Writes a report JSON.                                                                                                              |
| [`sheet`](../blender_tools/sheet.py)       | yes | Contact sheets of rendered or drawn frames.                                                                                        |
| [`window`](../blender_tools/window.py)     | yes | Finds and fills areas of a window, scrolls a region and takes a screenshot.                                                        |
| [`fixtures`](../blender_tools/fixtures.py) | yes | Renders the synthetic test clips and their truth.                                                                                  |
| [`ingest`](../blender_tools/ingest.py)     | no  | `bin/ingest`: footage to a plate, with ffprobe and ffmpeg.                                                                         |
| [`plate`](../blender_tools/plate.py)       | no  | Reads a plate and what a solve takes from it: rate, first frame, start focal.                                                      |
| [`install`](../blender_tools/install.py)   | no  | `bin/install`: adds the built repository to a Blender and installs or updates its extensions.                                      |

## Running Blender

Every run goes through `blender_tools.runner`. It starts Blender with one
`--python-expr` that puts the code root on `sys.path` and calls
`blender_tools.session.start()`. A JSON spec after `--` names a script file or a
module, its arguments, the output folder and the paths sent with it. The session
runs the script as `__main__`, writes `run.json` in the output folder, and quits
Blender with the script's exit code. In the background Blender quits when the
script returns. With a window, a script can yield waits so the window draws.
Blender quits when the steps end, and after the timeout in any case.

- On this host the output folder is the caller's.
- The Windows Blender gets every path as a `C:\` or `\\wsl.localhost\` path from
  `wslpath -w`.
- A fleet host gets a tarball of the code, the script and the sent paths through
  `cap --host H exec -- sh -c '...'`. It runs Blender in a fresh folder under
  `~/.cache/blender-tools/runs/`, then sends the output folder back as a tarball
  and removes the run folder. It installs Blender there with
  `tools/install-blender.sh` when it is missing.

A shell command such as `bin/track` builds a job, a JSON object with a `command`
and a `report` path. It runs the addon's job module through `runner.run_local`.
The module ends with `blender_tools.job.main(COMMANDS)`. That calls the
command's function and writes the report it returns. Lines that start with
`blender-tools: ` reach the user. Blender's own log is hidden unless Blender
fails.

A step that cannot run calls `job.refuse()` before it changes any file. The
command then exits with status 2. `bin/ingest` and `bin/install` keep the same
rule without Blender.

## Shared code in the extensions

The build turns `blender_tools` into a wheel with `uv build --wheel` and puts it
in each extension's `wheels`. Blender installs the wheel into
`extensions/.local/lib/python3.13/site-packages` of the user folder. The
extension's own packages, such as `tracksolve`, are copied into its folder.

A run that starts Blender with the user's extensions (`bin/blender --user`)
imports the installed wheel's `blender_tools` while Blender starts. The
session's `from blender_tools import session` then gets the installed copy, not
the repository's. Rebuild and reinstall after changing `blender_tools` before
such a run.

## Build and version

`tools/build.py` runs these steps:

1. It reads the version from git: `1.N.0`, where N is
   `git rev-list --count HEAD`. Each commit raises it, so Blender sees each
   build as an update. The manifests in the repository have no `version`.
2. It builds the wheel.
3. For each addon in `ADDONS`, it copies the extension folder, the addon's
   packages and the wheel into a staging folder. It writes `version` and
   `wheels` at the top of the staged manifest. Then it runs
   `blender --command extension build`.
4. It runs `blender --command extension server-generate --html` over the zips.
   That writes `index.json` and `index.html` beside them in `dist/`.

`bin/install` reads the versions from `dist/index.json`. It asks the target
Blender for its repositories and their installed versions. It adds the
repository as module `blender_tools` when that is missing. It removes an
extension of the same id installed from another repository. Then it removes and
installs each extension that is older. It does not use Blender's `update`
command, which syncs every repository, including the online one.

## Add an addon

1. Put the addon's Blender code in a new package at the root, such as
   `newaddon/`. Code another addon could use goes in `blender_tools`, not here.
2. Add `extensions/<id>/` with `__init__.py` (operators, panels, `register`) and
   `blender_manifest.toml` with `id = "<id>"` and no `version` or `wheels`. The
   extension imports its package and `blender_tools` by their top-level names.
3. List it in `ADDONS` in `tools/build.py`: `"<id>": ["newaddon"]`.
4. For shell commands, add `newaddon/command.py`, which builds a job and calls
   `blender_tools.job.run`. Add `newaddon/headless.py`, which ends with
   `blender_tools.job.main(COMMANDS)`. Add a stub in `bin/` like `bin/track`.
   List these modules in the manifest's `paths_exclude_pattern`: they are not
   needed in Blender.
5. Add tests under `tests/`. A test that needs Blender gets it from
   `conftest.blender_binary()`, which skips without one. The rendered clips come
   from the `clips` fixture.

## Plates

`bin/ingest` writes a plate folder: frames named `STEM_######.png` or `.exr` and
`plate.json`. `blender_tools.plate` is the one reader of a plate. Auto Track
takes from it the first frame, the rate as a fraction, the Blender colour space,
and the start focal on the solve's sensor width. A focal from the plate sets
`focal_length_mm.source` to `plate` and adds `focal_check` to the verdict.

## Solving

Blender's camera solve is not repeatable on real footage. The same tracks,
keyframes and start values can end in another minimum, pixels apart, even with
one thread. So the best round of every seed is kept as a copy of the clip made
when it is reached (`MovieClip.copy()`), never solved again. At the end the copy
replaces the clip with `ID.user_remap`, and takes the clip's name. A Python
reference to the clip from before `track_clip` is then stale.

A seed is a start focal with Blender's own keyframe choice or a candidate
keyframe pair. A seed's error before refining does not predict where its rounds
end, so each seed runs its rounds. That costs a full solve per seed, so the
seeds stop at the first clean round: every frame solved, no point at or behind
the camera, under `CLEAN_ERROR` (0.3 px) in
[`tracksolve/solving.py`](../tracksolve/solving.py). Runs of one seed on real
phone footage vary by about 0.1 px around 0.45 px, so a limit near there would
stop on chance. Rendered clips reach about 0.2 px from the first seed.
