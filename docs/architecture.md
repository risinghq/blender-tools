# Architecture

blender-tools holds several Blender addons. Each addon has shell commands that
drive Blender in the background, and a Blender extension with a panel. Both call
the same Python. All code lives under one package, `blender_tools`: the shared
code in `blender_tools.core`, one package per tool beside it, and the shell
commands in `blender_tools.cli`.

## Layout

| Path                                                              | What it holds                                                                                                                                                 |
| ----------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [`blender_tools/core/`](../blender_tools/core/)                   | The shared code. Every extension gets its own copy.                                                                                                           |
| [`blender_tools/autotrack/`](../blender_tools/autotrack/)         | The camera solve, its verdict, rolling shutter and the export.                                                                                                |
| [`blender_tools/setbuild/`](../blender_tools/setbuild/)           | The surface, densify, the scale, and the floor, proxies and holdouts.                                                                                         |
| [`blender_tools/lightmatch/`](../blender_tools/lightmatch/)       | The key light and environment matched to the footage.                                                                                                         |
| [`blender_tools/simulate/`](../blender_tools/simulate/)           | Rigid body drops, Mantaflow smoke, fire and liquid, Newton MPM sand and Geometry Nodes cloth on the set.                                                      |
| [`blender_tools/planar/`](../blender_tools/planar/)               | The planar track of 4 corners and the image pinned to it.                                                                                                     |
| [`blender_tools/platecomp/`](../blender_tools/platecomp/)         | The render over the plate, with the plate's grain and shutter.                                                                                                |
| [`blender_tools/cli/`](../blender_tools/cli/)                     | The shell commands and the headless Blender side they run. No extension ships it.                                                                             |
| [`extensions/track_solve/`](../extensions/track_solve/)           | Auto Track: the Track tab's Auto Track panel. Each extension holds `__init__.py` with its operators and panel, and `blender_manifest.toml` without a version. |
| [`extensions/set_from_footage/`](../extensions/set_from_footage/) | Set from Footage: the Set tab, with the surface, scale and layout.                                                                                            |
| [`extensions/light_match/`](../extensions/light_match/)           | Light Match: the Light tab.                                                                                                                                   |
| [`extensions/drop/`](../extensions/drop/)                         | Drop Bodies: the Drop tab.                                                                                                                                    |
| [`extensions/planar_insert/`](../extensions/planar_insert/)       | Planar Insert: the Planar tab.                                                                                                                                |
| [`extensions/smoke/`](../extensions/smoke/)                       | Smoke over Footage: the Smoke tab.                                                                                                                            |
| [`extensions/sand/`](../extensions/sand/)                         | Sand over Footage: the Sand tab.                                                                                                                              |
| [`extensions/liquid/`](../extensions/liquid/)                     | Liquid over Footage: the Liquid tab.                                                                                                                          |
| [`extensions/drape/`](../extensions/drape/)                       | Drape over Footage: the Drape tab.                                                                                                                            |
| [`bin/`](../bin/)                                                 | The shell commands. Each is a stub that puts the repository on `sys.path` and calls one `main`.                                                               |
| [`tools/build.py`](../tools/build.py)                             | Builds every extension and the extension repository into `dist/`.                                                                                             |
| [`tools/demos.py`](../tools/demos.py)                             | Builds a demo `.blend` and its footage for each extension into `dist/demos/`, with `tools/open_clip.py` for the clips it leaves untracked.                    |
| [`tools/install-blender.sh`](../tools/install-blender.sh)         | Downloads the Linux Blender 5.3 into `~/.cache/cap/blender/`.                                                                                                 |
| [`tools/install-blender.ps1`](../tools/install-blender.ps1)       | Downloads the portable Windows Blender 5.3 into `%LOCALAPPDATA%\blender-tools\blender\` on a Windows PC run over ssh.                                         |
| [`tests/`](../tests/)                                             | pytest tests. `tests/blender/` holds scripts that tests and people run in Blender.                                                                            |

`blender_tools.core` modules:

| Module                                            | bpy | Role                                                                                                                                                                             |
| ------------------------------------------------- | --- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [`runner`](../blender_tools/core/runner.py)       | no  | Finds Blender and runs a script or module in it: on this host, in the Windows Blender from WSL, on a fleet host, or on a Windows PC over ssh. `bin/blender`.                     |
| [`farm`](../blender_tools/core/farm.py)           | no  | Splits frames into batches and runs them over fleet hosts, each taking the next batch when it finishes one; a failed batch goes back to the hosts still working.                 |
| [`relocate`](../blender_tools/core/relocate.py)   | yes | Lists the files a `.blend` reads from outside itself, and points them at copies sent to another host.                                                                            |
| [`session`](../blender_tools/core/session.py)     | yes | The Blender side of every run: runs the script, records `run.json`, and quits Blender.                                                                                           |
| [`job`](../blender_tools/core/job.py)             | no  | One step a shell command hands to Blender, its report, and the refusal rule.                                                                                                     |
| [`report`](../blender_tools/core/report.py)       | no  | Writes a report JSON.                                                                                                                                                            |
| [`lines`](../blender_tools/core/lines.py)         | no  | The unit, number and frame-range pieces of each tool's summary lines.                                                                                                            |
| [`sheet`](../blender_tools/core/sheet.py)         | yes | Contact sheets of rendered or drawn frames, the clip through a compositor group as images, and H.264 previews.                                                                   |
| [`grid`](../blender_tools/core/grid.py)           | yes | A numbered grid image, packed into the file: the default insert. Its numbers show which way is up.                                                                               |
| [`window`](../blender_tools/core/window.py)       | yes | Finds and fills areas of a window, scrolls a region and takes a screenshot.                                                                                                      |
| [`fixtures`](../blender_tools/core/fixtures.py)   | yes | Renders the synthetic test clips and their truth: the solve set, the shutter set, the planar set's screen corners, the lit set, and the room set.                                |
| [`lens`](../blender_tools/core/lens.py)           | no  | Blender's four distortion models as libmv applies them, projection through them, the overscan canvas and the ST-maps.                                                            |
| [`lens_maps`](../blender_tools/core/lens_maps.py) | yes | Reads a clip's lens, writes its ST-maps as float EXR and undistorts its image sequence. `bin/lens`.                                                                              |
| [`ingest`](../blender_tools/core/ingest.py)       | no  | `bin/ingest`: footage to a plate, with ffprobe and ffmpeg.                                                                                                                       |
| [`plate`](../blender_tools/core/plate.py)         | no  | Reads a plate and what a solve takes from it: rate, first frame, start focal.                                                                                                    |
| [`footage`](../blender_tools/core/footage.py)     | yes | Reads a plate's frames as scene-linear arrays from their colour space, turns scene-linear to sRGB, and writes float panoramas as EXR with an alpha.                              |
| [`panorama`](../blender_tools/core/panorama.py)   | no  | Equirectangular panoramas as Blender's Environment Texture reads them: each pixel's direction and solid angle, the fill of unseen directions, irradiance, and the brightest cap. |
| [`install`](../blender_tools/core/install.py)     | no  | `bin/install`: adds the built repository to a Blender and installs or updates its extensions.                                                                                    |
| [`scene`](../blender_tools/core/scene.py)         | yes | The scene, tracking settings, the solved camera, and the keys the steps store.                                                                                                   |
| [`panel`](../blender_tools/core/panel.py)         | yes | What every extension's panel shares: the open clip, poll refusals, running a step, presets, result rows and boxes, and clicked corners drawn over the footage.                   |
| [`editor`](../blender_tools/core/editor.py)       | yes | The Movie Clip Editor context and every `bpy.ops` call the tracker makes.                                                                                                        |
| [`tracks`](../blender_tools/core/tracks.py)       | no  | Feature detection, tracking, and the set of tracks the solver may use.                                                                                                           |
| [`options`](../blender_tools/core/options.py)     | no  | Tracking options for the camera and the planar track. Pixel sizes are for 1080 lines and scale to the clip.                                                                      |
| [`plane`](../blender_tools/core/plane.py)         | no  | Planes through solved points and the frame a surface puts the scene in.                                                                                                          |
| [`rays`](../blender_tools/core/rays.py)           | no  | Rays through a solved camera, where they meet a plane, and the point the cameras' rays agree on.                                                                                 |
| [`geometry`](../blender_tools/core/geometry.py)   | no  | Homography residuals and implausible solved points.                                                                                                                              |

## Running Blender

Every run goes through `blender_tools.core.runner`. It starts Blender with one
`--python-expr` that puts the code root on `sys.path` and calls
`blender_tools.core.session.start()`. A JSON spec after `--`, base64-encoded
because cmd.exe on a Windows PC cannot quote JSON, names a script file or a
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
  `tools/install-blender.sh` when it is missing. `runner.Remote` keeps one run
  folder open for several runs, so `bin/render --hosts` sends a host the
  `.blend` and its smoke cache and images once and renders batch after batch.
  Each run gets `relocate`, the file's external paths from
  `blender_tools.core.relocate`, and the session points them at the sent copies
  before the script runs.
- A Windows PC, named `win:NAME`, runs the same steps over
  `ssh NAME '<cmd.exe line>'` with the `tar.exe` Windows ships. Its run folders
  are under `%LOCALAPPDATA%\blender-tools\runs\`, and it installs Blender with
  `tools/install-blender.ps1`. `bin/blender --host-blend PATH` opens a `.blend`
  already on that host instead of sending it.

A shell command such as `bin/track` builds a job, a JSON object with a `command`
and a `report` path. It runs the addon's job module through `runner.run_local`.
The module ends with `job.main(COMMANDS)`. That calls the command's function and
writes the report it returns. Lines that start with `blender-tools: ` reach the
user. Blender's own log is hidden unless Blender fails.

A step that cannot run calls `job.refuse()` before it changes any file. The
command then exits with status 2. `bin/ingest` and `bin/install` keep the same
rule without Blender.

## Shared code in the extensions

The build copies `blender_tools/core` and the addon's packages, such as
`autotrack`, into the extension's folder as sub-packages. Code under
`blender_tools` imports its siblings relatively (`from ..core import job`), so
the same imports work in the repository and inside an installed extension, where
the package is `bl_ext.<repository>.<id>`.

Each extension carries its own copy for two reasons. The Blender Extensions
platform does not allow one extension to depend on another. And Blender installs
every extension's wheels into one shared
`extensions/.local/lib/python3.13/site-packages`, keeping only the newest
version of each wheel name, so a shared wheel would let one extension run code
built for another. Vendored copies live under each extension's own module name
and never meet the repository's `blender_tools` on `sys.path`.

### Steps across extensions

Vendored copies share no Python state, so one extension never calls another.
Steps meet only in Blender data: the scene keys each step stores, the
`tracksolve_role` tag on each object a step makes, and one handler.
[`core/contract`](../blender_tools/core/contract.py) names each step's keys and
roles, so any extension can clear a later step without importing it. A step that
touches an object of the user's also names the modifiers it adds, Fluid or
`Drape Collider`, and the mark it leaves on an object it hid from the render.
Clearing frees a removed fluid domain's cache and the rigid body bake.

- A new solve clears every step after it (`contract.AFTER_SOLVE`), the
  simulations included.
- A new surface, scale or layout clears the drop (`contract.DROP`).
- A step that changes the set calls `contract.set_changed`, which bumps the
  scene's `tracksolve_set` revision. Light Match registers a
  `depsgraph_update_post` handler that rebuilds a stored light whose recorded
  revision differs. It records the revision before it rebuilds, so a failing
  rebuild does not loop.

Each extension works alone. Without Light Match, no light is stored, and the
render uses the fixed sun and grey world from
[`core/lighting`](../blender_tools/core/lighting.py).

## Build and version

`tools/build.py` runs these steps:

1. It builds the version `1.N.0+H`. N is `git rev-list --count HEAD`, so each
   commit raises it and Blender sees the build as an update. H is the first 10
   hex digits of a SHA-256 over the path and bytes of every file the build
   reads: each addon's extension folder and packages. A build of changed files
   without a commit gets another H, so `bin/install` replaces it. The manifests
   in the repository have no `version`.
2. For each addon in `ADDONS`, it copies the extension folder and the addon's
   packages from `blender_tools/`, `core` among them, into a staging folder. It
   writes `version` at the top of the staged manifest. Then it runs
   `blender --command extension build`. An addon in `WHEELS` also gets the
   wheels `uv.lock` pins for its packages, downloaded once into
   `~/.cache/blender-tools/wheels`, checked against the lock's SHA-256 and named
   in the manifest. Blender builds one zip per platform for it.
   `--platform linux-x64`, repeatable, limits the build to those platforms; the
   tests build only `linux-x64`.
3. It runs `blender --command extension server-generate --html` over the zips.
   That writes `index.json` and `index.html` beside them in `dist/`.

`bin/install` reads the versions from `dist/index.json`. It asks the target
Blender for its repositories and their installed versions. It adds the
repository as module `blender_tools` when that is missing. When a repository
`blender_tools` reads another `file://` path, it points that repository at this
`dist` if the path is gone, and refuses, naming the path, if the path is there:
that is another checkout. It removes an extension of the same id installed from
another repository. Then it removes and installs each extension whose installed
version differs from the built one. The Windows Blender reads the repository
from a copy under its own temp folder,
`%LOCALAPPDATA%\Temp\blender-tools\repository`. It does not use Blender's
`update` command, which syncs every repository, including the online one.

The tests give every Blender they start its own user folder through
`BLENDER_USER_RESOURCES` (the `blender_user` fixture in
[`tests/conftest.py`](../tests/conftest.py)), so no test reads or changes the
user's preferences or extensions.

## Add an addon

1. Put the addon's Blender code in a new package, such as
   `blender_tools/newaddon/`. It imports shared code as
   `from ..core import ...`. Code another addon could use goes in
   `blender_tools/core`, not here.
2. Add `extensions/<id>/` with `__init__.py` (operators, panels, `register`) and
   `blender_manifest.toml` with `id = "<id>"` and no `version`. The extension
   imports its packages relatively: `from .core import ...`,
   `from .newaddon import ...`.
3. List it in `ADDONS` in `tools/build.py`: `"<id>": ["core", "newaddon"]`.
4. For shell commands, add a module in `blender_tools/cli/` that builds a job
   and calls `job.run` with the module `blender_tools.cli.headless`, and add the
   command's function to `COMMANDS` in `cli/headless.py`. Add a stub in `bin/`
   like `bin/track`. No extension ships `cli`.
5. Add tests under `tests/`. A test that needs Blender gets it from
   `conftest.blender_binary()`, which skips without one. The rendered clips come
   from the `clips` fixture, the shaking clips from `shutter_clips`, the screen
   clips from `planar_clips`, the ground clip's path under a known sun and point
   light from `lit_clips`, the room clip from `room_clip`, and the solved ground
   and motion clips from `ground` and `motion`. `planar` keeps the screen in
   view, and `planar_pan` turns away from it and back. `planar_clip` is
   `planar`. A test of a step after the solve that must give the same numbers on
   every run gives its clip the solve of the truth's cameras with
   `tests/blender/truth_solve.py`: the camera solve is not repeatable (see
   Solving).

   The rendered clips are cached in `~/.cache/blender-tools/fixtures/` under a
   hash of `fixtures.py`, `panorama.py` and the Blender binary, so they render
   again only when one of those changes. The suite runs in parallel, one test
   file per worker. `ground` and `motion` track once per run in a folder every
   worker shares, so a test copies their `.blend` with `copy()` under a name no
   other test uses, and never saves over it. A decision is tested at its module
   with numpy inputs; a test that starts Blender proves a flow's wiring, once
   per flow.

## Plates

`bin/ingest` writes a plate folder: frames named `STEM_######.png` or `.exr` and
`plate.json`. `blender_tools.core.plate` is the one reader of a plate. Auto
Track takes from it the first frame, the rate as a fraction, the Blender colour
space, and the start focal on the solve's sensor width. A focal from the plate
sets `focal_length_mm.source` to `plate` and adds `focal_check` to the verdict.

## Solving

Blender's camera solve is not repeatable on real footage. The same tracks,
keyframes and start values can end in another minimum, pixels apart, even with
one thread. So the best round of every seed is kept as a copy of the clip made
when it is reached (`MovieClip.copy()`), never solved again. At the end the copy
replaces the clip with `ID.user_remap`, and takes the clip's name. A Python
reference to the clip from before `track_clip` is then stale.

A seed is a start focal with Blender's own keyframe choice or a candidate
keyframe pair. A seed's error before refining does not predict where its rounds
end, so each seed runs its rounds. Each seed runs twice: from its focal, and
from a focal `START_NUDGE` (1%) longer when the focal is refined. Each run of
rounds is a start.

The rounds of one start mute and exclude tracks by thresholds, so a difference
of 1e-5 in one solve can send them to other tracks and another end. Such a
difference comes from Ceres ordering parameters by memory address, which changes
from run to run. An end two starts reach with the same tracks excluded is one
the solve reaches again on the next run. So the kept round is the best one that
two starts reach with the same excluded tracks. When no two agree, it is the
best of all, and the report flags `unrepeatable`. The starts stop when the kept
round is clean: every frame solved, no point at or behind the camera, under
`CLEAN_ERROR` (0.3 px) in
[`autotrack/solving.py`](../blender_tools/autotrack/solving.py). Runs on real
phone footage end near 0.45 px, so a limit near there would stop on chance.
Rendered clips reach about 0.2 px from the first seed.

## After the solve

Two checks read the kept solve before the verdict.

[`autotrack/shutter.py`](../blender_tools/autotrack/shutter.py) estimates
rolling shutter without solving again. A sensor that reads its rows over s
frames puts a point that moves v pixels a frame s · r · v pixels from its global
shutter place, where r is the row from -0.5 at the top to 0.5 at the bottom. The
solve has already moved its cameras, points and lens to absorb what it can of
that shift. So the module takes the skew r · v of every marker, removes its
least squares fit by every camera, point and lens term of the solve, to first
order, and fits the residual against what is left. The points are eliminated
through their 3 × 3 blocks, as in bundle adjustment, so the system has the size
of the cameras. Moving, turning or scaling the whole solve changes no
projection, so that system has 7 directions it cannot fix. It is solved through
its symmetric eigendecomposition, without those 7 smallest eigenvalues. numpy's
`lstsq` gets the small singular values of some of these systems wrong, keeps one
of the 7, and finds no readout on a clip that has one. The velocity is a five
point difference of the solved cameras' projections. The readout is the one
global s, clamped to 0 to 1 frame, and the drop is measured on the mean marker
distance, the solve's average error.

[`solving.focal_curve`](../blender_tools/autotrack/solving.py) solves the clip
again with the focal fixed at `focal_samples` values, with the kept tracks and
keyframes. Each solve starts the distortion at zero and refines it when
`refine_k1` is on. A copy of the clip made before the first of these solves then
replaces the clip, as the best round does. `verdict.focal_range` reads the
curve.

Both results are the solve's, so they go through `assess` with the rest of the
numbers in [`autotrack/verdict.py`](../blender_tools/autotrack/verdict.py).

## Lens maps

`bin/lens` reads the solved clip's tracking camera into a
[`Lens`](../blender_tools/core/lens.py), which applies the model in pixels with
Blender's conventions: x right and y up from the bottom left corner. Distortion
is the model's closed form. Undistortion is a vectorised Newton solve, except
for the Nuke model, whose closed form runs the other way. The canvas pad is the
furthest the undistorted border reaches past the frame, rounded up, the same on
opposite sides.

The maps sample at pixel centres. The undistort map holds, for each canvas
pixel, the distorted source position; the redistort map, for each source pixel,
the undistorted canvas position. `lens.sample` reads an image through a map with
bilinear filtering, as Nuke's STMap node does, and `lens.round_trip` measures
the pair. [`lens_maps`](../blender_tools/core/lens_maps.py) writes the EXRs
through Blender's own image writer in the `Non-Color` colour space, so the
stored values are the map's, and undistorts each frame with the same `sample`.

## Export

`bin/export` writes the lens maps, then
[`autotrack/export.py`](../blender_tools/autotrack/export.py) writes the
hand-off. No exporter reads Blender's Camera Solver constraint, so a temporary
camera takes a key of the solved camera's place on every frame, its Euler angles
kept continuous between keys. Its data is the canvas camera: the solved focal,
the sensor widened by the canvas's factor, and the principal point's offset from
the footage's centre as a shift, in canvas widths and of opposite sign. Alembic
and USD take the vertical aperture from the scene's render aspect, so the scene
has the canvas size while they write. The FBX exporter thins baked keys unless
told not to, which bends a handheld path by pixels between the keys it keeps.

## Planar tracking

`bin/planar` ([`planar_command`](../blender_tools/cli/planar_command.py)) and
the panel's Planar Track button both call `planar.planar_track` and then
`insert.compositor`. One path through it:

1. [`planar`](../blender_tools/planar/planar.py) makes a tracking object of its
   own, so the camera solve never sees the plane's features. It detects features
   inside the quad, inset by half a pattern, and Blender tracks them forward and
   back from the given frame.
2. The marker positions, with the lens distortion taken out by
   [`Lens`](../blender_tools/core/lens.py), go to
   [`quad.track_plane`](../blender_tools/planar/quad.py). It is plain numpy. It
   places each feature on the plane and fits one homography per frame from the
   plane to the frame, with RANSAC and a least squares refit. Features that miss
   on more than 40% of their frames are rejected. No frame's fit is chained to
   the frame before it. A frame with fewer than 4 features that agree gets no
   homography and fails. A homography fits any 4 features, and features crowded
   into one corner of the quad fit one that is far off at the other corners. So
   each frame's fit also gets a corner noise in pixels. It is the corner's
   standard deviation per pixel of feature noise, from the linearised least
   squares fit, times the features' noise. That noise is the larger of the
   frame's own and the median over frames that leave at least 16 equations free,
   so a frame whose few features agree by chance is still judged by the clip's
   noise. A frame over `max_corner_noise`, or whose homography folds the quad or
   puts part of it behind the camera, gets no homography either. No feature is
   placed through it, so its error cannot spread to later frames.
3. Every 10 frames out from the given one, where fewer than 40 features hold,
   new features are detected inside the carried quad and tracked on outward. The
   fit then runs again.
4. Markers the fit did not use are muted. Blender's own plane track is made from
   the same tracks. Its solver fits each frame to the frame before, so its error
   adds up along the clip. Its path is kept only when it stays within
   `drift_limit` of the fit on every frame; otherwise the fit's path is used.
5. With a solved camera, the features are triangulated and a plane is fitted to
   them with `plane.fit_surface`. Each corner is where its rays meet that plane,
   the median over the tracked frames.
   [`quad3d.refine`](../blender_tools/planar/quad3d.py) then tilts and moves the
   plane and moves the corners on it, by least squares, until they land through
   the solved cameras on the path's corners. The cameras stay as the solve put
   them. A frame farther than the median and 3 robust deviations of the others
   is left out of the fit and disagrees, when that is more than
   `max_corner_noise`: the 2D track's own corners may be off by that much. A
   frame farther than `agree_limit` disagrees too, but stays in the fit.
   Refitted to fewer frames, the plane can turn away from the rest, and each
   refit would leave out more.
6. `quad3d.projected` puts the plane's corners on every solved frame, through
   the camera and the clip's lens distortion. A corner far out of the frame has
   no place under the distortion model, which folds far points back into the
   frame. So when a corner is out of the frame, the corners are those of the
   homography whose affine fit from undistorted to distorted pixels holds over
   the part of the quad in view. Plane Track Deform then draws that part in
   place, and the frame's edge cuts the rest.
7. A frame keeps the path's corners unless it disagrees; then, and on frames the
   path lost, it takes the plane's. When more than half the path's frames
   disagree, the plane fills no frame. The corners are written into the plane
   track's markers, and markers on frames with no corners are muted. A mesh with
   the insert on an emission material goes on the plane, parented like the
   camera.

[`insert`](../blender_tools/planar/insert.py) loads the image and builds the
`Planar inserts` compositor group: the clip at render size, then a Plane Track
Deform, a Scale to the render size and an Alpha Over for each stored planar
track. Plane Track Deform draws at the clip's full size, so without the Scale a
render below 100% would draw the insert too large and away from its place. The
Alpha Over factor is keyed to 0 on that track's failed frames: a muted plane
marker does not stop Plane Track Deform from drawing. The scene keeps a summary
of each planar track under `tracksolve_planar`, which the panel shows and the
group is rebuilt from. [`sheet.clip_render`](../blender_tools/core/sheet.py)
runs the compositor on the CPU. In Blender 5.3 the GPU compositor leaves most of
the first frame of this group black: the first frame of the preview video, and
the first frame of a test render.

## Surface and scale

The surface, scale and drop steps keep what they measured as JSON in scene
properties named `tracksolve_*`, and rebuild the scene from them. A refused step
raises `ValueError` and leaves them as they were.

1. Solved points are the tracks' bundles plus the points Densify placed,
   `tracksolve_points`, in the solve's space. Densify's tracks have no bundle: a
   bundle is read-only, and only a camera solve sets it, which would move the
   cameras.
2. Find Surface ([`plane.ranked_planes`](../blender_tools/core/plane.py))
   samples planes through random triples of points with a fixed seed, so a run
   is repeatable. Its inlier distance is 1% of the median distance from the
   cameras' mean position to the points. Each plane keeps the largest patch of
   its inliers with no gap over 100 inlier distances, so a far wall that shares
   the plane does not join it. A plane with a camera on or behind it, or with a
   point seen through its outline from a camera, is not a surface. The facing
   compares the plane's normal with the cameras' mean up axis. The ranked list
   goes to `tracksolve_found`.
3. Set Surface fits the plane to the chosen tracks and writes
   `tracksolve_surface`: the rigid matrix from the solve's space to the
   surface's, with Z = 0 on the plane, and the outline of its points.
4. Densify ([`densify.py`](../blender_tools/setbuild/densify.py)) projects the
   outline into every 4th solved frame and detects features inside it. It tracks
   them, then triangulates each through the fixed solved cameras with
   [`rays`](../blender_tools/core/rays.py), which projects and undistorts
   through the clip's [`Lens`](../blender_tools/core/lens.py). A point is kept
   when its reprojection error is at most 1 px or 3 times the solve's average
   error, whichever is larger, and it lies within the fit's RMS of the plane.
   The rest are deleted, and Set Surface runs again on the old and new tracks.
   Densify's counts go into `tracksolve_surface` under `densify`, so the panel
   shows them until the surface is set again. If that Set Surface refuses, for
   example because a clicked scale cannot be cast onto the new plane, Densify
   deletes the tracks it added and restores the points, the surface, the
   selection and the frame. A refused Densify changes nothing.

   An outlined wall uses the same steps on one frame. The solved points that
   frame's camera sees inside the outline and the features detected there,
   tracked and placed, are fitted as one plane with the robust surface fit. The
   placed features on it are kept as Densify points, and the names of all points
   on it become a wall's tracks for Set Proxies. Fewer than `MIN_PLANE_POINTS`
   points refuse, and the added tracks are deleted.

5. Scale stores `tracksolve_scale`: a factor from solve units to metres. Two
   tracks give it from their bundles. Two clicked points give it from the rays
   through them cast onto the surface plane, so a clicked scale is measured
   again whenever the surface changes.
6. A rectangle fit ([`rectangle.py`](../blender_tools/setbuild/rectangle.py))
   fits the plane and the scale together to the 4 clicked corners of a rectangle
   of known sides, on one solved frame or more. The unknowns are the rectangle's
   centre and rotation in the solve's space and the log of solve units per
   metre. Levenberg-Marquardt fits them to the corners' pixels through the
   solved cameras and the clip's lens, and to the set surface's points, which
   must lie on the rectangle's plane. One view fixes the rectangle's size
   against its distance, but not its distance in solve units; the points fix
   that. They also hold the tilt: hand clicks a few pixels off turn one view's
   plane by degrees, and on the operator's desk that lifted the plane 2 to 3 cm
   off the desk. A point's offset counts as the pixels it moves in the first
   camera's view, under a Cauchy loss of 10 px, so a point on a mouse or a
   speaker barely pulls. The first frame's corners fit first, both ways round:
   the first side as the width, then as the height. The other frames' corners
   are then turned to start at the corner nearest that fit's first corner, and
   all frames fit together. The surface keeps its points, and its residual is
   measured against the new plane. The scale is stored with the clicks, so Set
   Surface, Find Surface and Densify fit the rectangle again from their plane.
7. The floor check in
   [`surface.floor_check`](../blender_tools/setbuild/surface.py) runs on every
   surface report. A plane fitted across the desk and the things on it still
   fits its own points, so the check looks at the scene around it: every camera
   above the plane, a camera held near level against it, and few solved points
   over its outline well below it.
8. The scene camera's parent, Scene Origin, gets the surface matrix times the
   scale. The camera keeps following the solve under it. Then
   [`layout.rebuild`](../blender_tools/setbuild/layout.py) builds the floor, the
   walls and the holdouts again from what their steps stored.

[`lengths`](../blender_tools/setbuild/lengths.py) holds the presets and sheet
sizes. It is plain Python, so `bin/scale` lists the presets without numpy.
[`simulate/presets`](../blender_tools/simulate/presets.py) and
[`lightmatch/references`](../blender_tools/lightmatch/references.py) hold the
drop, smoke and reference-surface presets the same way. A preset's keys are the
shell flags: [`shell`](../blender_tools/cli/shell.py) sets them as the parser's
defaults, so a flag given beside `--preset` wins, and
[`panel.PresetOperator`](../blender_tools/core/panel.py) sets the matching scene
properties from a panel's header menu.

## Proxies, holdouts and drop

[`layout`](../blender_tools/setbuild/layout.py) builds the meshes that stand in
for the real room. Each is a Cycles shadow catcher: it catches the shadows of
what is dropped and hides from the camera what is behind it, so the footage
shows there. A drop makes each one a passive rigid body. The Set tab's Layout
section, `bin/proxy` and `bin/holdout` all call it.

1. The floor is the surface plane. With a proxy set it is the convex hull of the
   surface's points grown by the margin; without one, the rectangle around them.
2. Set Proxies stores `tracksolve_proxies`: the margin in solve units and, for
   each wall, its ranked plane's number or the tracks the user named, with those
   tracks. A wall is the plane through its tracks' solved points, its normal
   toward the cameras. When the plane is upright enough, its outline reaches
   down to the surface. [`footprint`](../blender_tools/setbuild/footprint.py)
   grows the outline by the margin and is plain numpy.
3. The room floor is a square plane below the surface, so a body that falls off
   the edge lands. Set Proxies stores its depth in solve units, typed or from
   two clicks on one frame: a point on the surface's edge, cast onto the
   surface, and the floor straight below it. The depth is where the ray through
   the floor click passes under the edge point. The square reaches `FLOOR_SPAN`
   times the larger of the surface's width and the depth past the surface on
   each side.
4. Add Holdout stores each holdout in `tracksolve_holdouts`, in the solve's
   space. The footprint clicks on one frame are cast onto the surface through
   the clip's [`Lens`](../blender_tools/core/lens.py). Three corners are
   completed as a rectangle; four give any convex quad. A cylinder takes its
   centre and a rim point, or three rim points. A click on the near top edge on
   another frame gives the height: the height at which the ray through it enters
   the side of the upright shape over the footprint. A rectangle collides as a
   box, a quad as its convex hull, and a cylinder as a cylinder.
   [`matte`](../blender_tools/setbuild/matte.py) projects a holdout's box onto
   one frame and gives it, with any clicks, to
   [`segment`](../blender_tools/core/segment.py), SAM 2.1 Tiny on onnxruntime,
   which tracks the object forward and back through the plate. Each mask is
   undistorted into render space and written as a PNG named by scene frame. The
   holdout's material reads the sequence in window coordinates: a camera ray
   shows Holdout where the mask is set and Transparent elsewhere, so the CG
   behind shows around the object. Cycles hides everything behind a shadow
   catcher, so a matted holdout is no shadow catcher.
5. `rebuild` makes every one of these again in the scene's space whenever the
   surface or the scale changes, and the proxy report with it. Set Proxies and
   Add Holdout remove an earlier drop, whose bake no longer fits the room.

[`drop`](../blender_tools/simulate/drop.py) drops cubes, or copies of an object
or of a collection's objects. They come from the open file or are appended from
another `.blend`, and the appended blocks are removed after use. Each source
becomes one mesh with its rotation and scale applied, centred on its bounding
box. It takes a convex hull shape when it fills 90% of its hull, and the mesh
shape otherwise. [`placement`](../blender_tools/simulate/placement.py) is plain
numpy. It gives each body a rotation within the tilt and spin ranges and a scale
in the scale range, all from the seed. Landing points sit two body sizes inside
the surface's outline, so a body that tumbles on landing stays on the surface.
Every camera sees them, through the clip's `Lens`, from the first frame until
the bodies can be down, so a body near the frame's edge lands where the footage
shows it. `Lens.shown` counts a point as seen when it is in front of the camera
and the distortion does not fold it back into the frame from past the lens's
edge. Each body starts at the drop height, or higher until the first frame does
not show it. The surface, the walls and the holdouts are the passive colliders
of the bake.

With pieces above 1, [`fracture`](../blender_tools/simulate/fracture.py) cuts
each body's mesh into Voronoi cells around seeds placed inside it, with bmesh
bisections, and fills each cut with a face of the inside material. Two cells
that share a cut face are joined by a breakable fixed constraint, collected in
`Dropped Glue`. Its threshold is the strength times the weight impulse of one
substep, shared out by the joint's face area, so the threshold grows with the
body's mass. Each piece's mass is its volume times 2400 kg/m3, about stone's.

## Smoke

[`smoke`](../blender_tools/simulate/smoke.py) bakes Mantaflow smoke, fire or
both from a point clicked on the surface or from a mesh, such as a dropped body.
It builds on the surface, scale, layout and render setup. The Smoke over Footage
extension keeps its settings in `Scene.tracksolve_smoke`, apart from Auto
Track's.

1. A click is cast onto the surface and becomes a short cylinder of the
   emitter's radius, hidden from the render. An object emits from its surface,
   and a moving one hands its velocity to the smoke.
2. The domain is a box around the emitter's path over the clip: its floor on the
   surface, `around` past the path at the sides and `above` over its top. Its
   longest side divided by the voxel size is the resolution, refused above 512.
   Only its floor collides, so smoke leaves the other sides as in open air.
3. The walls, holdouts and dropped bodies become colliders. The bake writes
   OpenVDB to `BLEND-smoke/` beside the `.blend`, with noise at twice the
   resolution unless turned off, and runs in that folder: Mantaflow's noise
   writes a 24 MB tile to the working directory.
4. The volume is a Principled Volume; fire adds blackbody emission. Cycles gets
   as many volume bounces as bounces, so thick grey smoke scatters light as real
   smoke does instead of rendering sooty.
5. The report reads the last frame's density for the plume's top and the domain
   sides it reaches, and warns when smoke leaves the top on frames that show it.
   A new bake or Clear Smoke removes the last one, its modifiers and its cache.

## Liquid

[`liquid`](../blender_tools/simulate/liquid.py) bakes Mantaflow liquid from a
pour over a point clicked on the surface or from a mesh it fills. It shares the
domain, the colliders, the bake and the clearing with smoke through
[`fluid`](../blender_tools/simulate/fluid.py), and the click on the footage with
every single-click step through
[`panel.ClickPoint`](../blender_tools/core/panel.py). The Liquid over Footage
extension keeps its settings in `Scene.tracksolve_liquid`.

1. A click is cast onto the surface and becomes a short cylinder at `above` over
   it, hidden from the render. It is an inflow that pours down at `speed`; its
   `use_inflow` is keyframed off after `seconds`. An object instead becomes a
   geometry flow, water on the first frame, and hides from the render.
2. The domain is the smoke's box with `SPLASH` over the source's top. Its sides
   and top are open, so water that reaches them drains out.
3. The domain's mesh is the liquid's surface, with a Principled BSDF of full
   transmission at water's IOR. The render sets Cycles' transparent glass, so
   the plate shows through the water instead of the empty world.
4. The report scans back from the last frame to the last one that holds liquid.
   An empty domain evaluates to its own 8-vertex box, so that box counts as no
   liquid. Mantaflow drops a sheet thinner than a voxel, so a spread pour
   disappears and the report warns with the frame it was last seen on.

## Drape

[`drape`](../blender_tools/simulate/drape.py) drops a square sheet over a point
clicked on the surface or over a mesh, and bakes it with the "Cloth Dynamics
(Experimental)" and "Collider" node groups Blender ships in its dynamics assets.
The Drape over Footage extension keeps its settings in `Scene.tracksolve_drape`.

1. The asset file links a few of its nested groups from Blender's other asset
   files. Drape makes them local, because a linked group cannot carry the role
   tag, and tags every group the append added.
2. A plane at the surface's height reaches twice the sheet's size around it,
   hidden from the render, as the floor. The floor, the proxies, the holdouts,
   the dropped bodies and the draped mesh get a `Drape Collider` modifier and go
   in the collection the cloth reads its effectors from.
3. The sheet is a grid of `cell`-sized squares at `above` over the point or the
   mesh's top on the first frame. Its simulation bake is packed into the
   `.blend`.
4. The report reads the last two frames for the cloth's top, low, spread and
   fastest vertex. Clear Drape and a new solve remove the cloth, the floor, the
   groups and the collider modifiers, and leave the set's objects in place.

## Light

[`light`](../blender_tools/lightmatch/light.py) makes the key light and the
world. `bin/light` and the Light tab call it. A stored light follows the surface
and the scale through the set revision (see
[Steps across extensions](#steps-across-extensions)): `apply_light` records the
revision it was built on, and a `depsgraph_update_post` handler rebuilds the
light when the revision moves. The render setup keeps a stored light and adds
the fixed sun and grey world only when none is stored. A new solve removes the
light with the rest of the setup.

1. A shadow pair's object point is where the ray through its pixel meets a
   holdout, from a BVH tree of the holdouts, or a solved track within 8 px above
   the surface. Its shadow point is the ray's meet with the surface. Both are
   stored in the solve's space, under `tracksolve_light`.
2. [`shadows`](../blender_tools/lightmatch/shadows.py) is plain numpy. Each pair
   gives a ray from the shadow through the object. A sun is the normalised sum
   of the rays. A point light is the point nearest every ray in the least
   squares sense. It is valid when it lies above every object and ahead of each
   along its ray. The pairs pick a point light when it is valid and some ray is
   more than 3° from the sun's. A penumbra's width across the light's rays gives
   the sun's angle over the object's distance, or a light's diameter scaled by
   the light's distance from the object over the shadow's.
3. A reference reads the plate through
   [`footage.Frames`](../blender_tools/core/footage.py), in the colour space
   `plate.json` names. An 8-bit sRGB frame goes through a table of Blender's own
   sRGB to scene-linear conversion; a float frame Blender converts as it loads
   it. The colour is sampled with `lens.sample` inside the clicked region, drawn
   in by 15%, on frames that show all of it clear of the holdouts. A diffuse
   card of the albedo lies on the region. Cycles renders it with the dropped
   objects hidden, through a render border around it, to a temporary EXR: once
   with no key and a black world, which leaves the scene's own lamps and
   emitters, once under the key, made white, and a black world, and once under
   the world alone when the ambient share is above 0. A render is linear in each
   light's colour and strength, so the key's and the world's follow from the
   plate's colour less the scene's own light, and the other renders less it. A
   last render, under all of them, reports what is left.
4. The environment casts a ray from above the middle of the surface through each
   pixel of the panorama onto the surface, the proxies and the holdouts, or onto
   a far dome. It projects each hit into frames spread over the clip, through
   the clip's `Lens`, and averages the frames that see it unblocked.
   `panorama.fill` paints the directions none sees from the seen ones with a
   pull-push pyramid, so the nearer weigh more, and the EXR's alpha keeps which
   were seen. `panorama.brightest` finds the seen 40° cap, 10° or more above the
   horizon, with the highest mean luminance: the soft key's direction. The
   world's Environment Texture turns the scene's directions to the panorama's
   with the surface's rotation at the bake.
5. In soft mode the world is the environment, and a Mix node on the EXR's alpha
   gives its seen and its unseen directions a tint each. The Environment Texture
   has no alpha output, so an Image Texture reads the alpha at the same
   equirectangular coordinates. The surface and the proxies are shadow catchers,
   so they catch the occlusion of CG under that world: the contact shadow. A
   reference renders the card under the scene's own light alone, then under the
   seen part, the unseen part and the soft key, each alone with the scene's own
   light. A render is linear in each, so the tints and the key's strength follow
   from the plate's colour, all less the scene's own light. The seen tint stays
   1, the plate's own level, while the unseen tint that makes up the rest is 1
   or more; else both take one tint.
6. A step writes its panorama to a staged file beside the `.blend`. `light_step`
   moves it to `clip-environment.exr` when the step finishes and deletes it when
   the step refuses, so a refused step leaves the old file. It then writes
   `clip-environment.png`, the world with its tints in sRGB. A refused fit
   restores what was stored before and builds that light again.
