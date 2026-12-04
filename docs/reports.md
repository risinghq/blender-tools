# Reports

Each command writes a JSON report. This page lists what each one holds.

## Plate report

`bin/ingest` writes `plate.json`:

| Key        | Meaning                                                                                                                                                                                                                                                                             |
| ---------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `source`   | Container, codec, size, rotation, bit depth, frame count and duration. `frame_rate` has the nominal and average rates and the frame durations. `varied_frames` counts the frames whose duration differs from the mean by more than `tolerance_s`. `variable` is true when any does. |
| `colour`   | The source's colour space, transfer, primaries and range.                                                                                                                                                                                                                           |
| `device`   | Make, model and software from the container tags, and whether it is a phone.                                                                                                                                                                                                        |
| `lens`     | Focal length and 35 mm equivalent when the tags give them, the start focal for a solve on `sensor_width_mm`, and the tags they came from.                                                                                                                                           |
| `plate`    | The image pattern, first image, frame count, rate, size, format, Blender colour space, and frames duplicated or dropped to hold the rate.                                                                                                                                           |
| `tags`     | Every container and stream tag.                                                                                                                                                                                                                                                     |
| `warnings` | Plain-language warnings. A phone gets one when nothing rules out digital stabilisation.                                                                                                                                                                                             |

## Track report

`verdict` is `good`, `usable` or `failed`. `reasons` says in plain words what
lowered it, and `flags` names the same cases for scripts:

- `frames_unsolved`: some frames have no camera.
- `few_tracks`: a frame has fewer than 8 live tracks.
- `little_parallax`: the camera mostly rotates, so depth is unreliable and a
  tripod solve is the honest model. With the default `solver=auto` the tool then
  runs a tripod solve.
- `implausible_depth`: solved points sit at, near or behind the camera.
- `high_error`: the average error is high.
- `focal_disagrees`: the solved focal is more than 10% from the plate's metadata
  focal.
- `rolling_shutter`: modelling a sensor that reads its rows from top to bottom
  lowers the average error by more than a third. The solve takes each frame as
  taken at one instant, so the rolling shutter is the cause of the error.
- `focal_unconstrained`: a focal at an end of the fixed focal solves fits within
  10% of the best error, so the clip does not pin the focal on that side.
- `unrepeatable`: no two solve starts ended with the same tracks excluded, so
  another run may keep another solve.
- `no_solve`: the solver found no camera path.

`failed` means fewer than half the frames solved or a large error. The limits
are in [`autotrack/verdict.py`](../blender_tools/autotrack/verdict.py).

The numbers behind the verdict:

| Key                       | Meaning                                                                                                                                                                                                                 |
| ------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `frames`                  | Frames solved, the total, and the unsolved frames.                                                                                                                                                                      |
| `error_px`                | Average, median and worst reprojection error of the tracks.                                                                                                                                                             |
| `live_tracks`             | Tracks used on each frame, with the fewest and their frame.                                                                                                                                                             |
| `focal_length_mm`         | The focal length the solve started from and the one it reached. `source` is `default`, `option` or `plate`.                                                                                                             |
| `focal_check`             | For a plate with a metadata focal: both focals, their ratio, the tolerance and whether they agree.                                                                                                                      |
| `plate`                   | For a plate: its report path, source, rate, device, lens and warnings.                                                                                                                                                  |
| `distortion`              | The distortion model and the coefficients the solve refined: `k1`, `k2` and `k3`.                                                                                                                                       |
| `rolling_shutter`         | The readout time in frames and ms that best explains the error, the average error without and with it modelled, the fraction it drops by, and the readout each frame alone gives. 0 when no readout explains any error. |
| `focal_curve`             | The fixed focal solves as `[focal mm, error px, frames solved]`, the best, and the range of focals within 10% of its error, with `open` true at an end the range reaches.                                               |
| `keyframes`               | The two frames the solve started from.                                                                                                                                                                                  |
| `parallax_px`             | The most parallax between two of nine frames spread over the clip.                                                                                                                                                      |
| `seeds`                   | Each start focal and keyframe pair tried, with its first and best error and focal. `same_tracks_as` is the index of the first start that ended with the same tracks excluded, or `null`.                                |
| `agreeing_starts`         | How many starts ended on the kept solve's excluded tracks. Under 2 is flagged `unrepeatable`.                                                                                                                           |
| `rounds` and `best_round` | Each solve round of the winning seed, and the one kept.                                                                                                                                                                 |
| `tracks` and `detection`  | Tracks found at each detection, dropped as too short, and used.                                                                                                                                                         |

## Lens report

`bin/lens` writes `clip-lens.json`:

| Key             | Meaning                                                                                                                              |
| --------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| `lens`          | The model, its coefficients, the focal length in pixels and in mm on `sensor_width_mm`, the principal point in pixels and the size.  |
| `overscan`      | The canvas size, the pad in pixels on each side, the `factor` from footage to canvas, and the canvas's sensor width in mm.           |
| `maps`          | The two ST-map paths and their convention.                                                                                           |
| `plate`         | The folder of undistorted frames, the frame count and the first frame.                                                               |
| `round_trip_px` | RMS and worst distance, over a grid of pixels 8 apart, from each pixel to where the redistort map returns it from the undistort map. |

## Export report

`bin/export` writes `clip-export.json`: the lens report's keys, and `scene`:

| Key       | Meaning                                                                                                                      |
| --------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `camera`  | The exported camera's `name`, `focal_mm` on `sensor_width_mm`, the `shift` that holds the principal point, and `resolution`. |
| `frames`  | The first and last frame keyed.                                                                                              |
| `fps`     | The clip's frame rate, which every file keeps.                                                                               |
| `objects` | The surface, walls, holdouts and dropped bodies written with the camera.                                                     |
| `up`      | The up axis of the Alembic and USD files.                                                                                    |
| `files`   | The `fbx`, `abc` and `usd` paths.                                                                                            |

## Surface report

It gives these in its `units`, `metres` or `solve units`:

| Key               | Meaning                                                                                                                              |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| `points`          | Tracks used for the fit, and tracks rejected as off the plane.                                                                       |
| `residual`        | RMS and worst distance of the used tracks from the plane.                                                                            |
| `camera_height`   | Camera height above the surface: first, last, lowest and highest.                                                                    |
| `plane`           | The size and extent of the plane on the surface.                                                                                     |
| `ranked`          | With `--find`: each plane's tracks, points, RMS, area, facing, tilt and roll, the `default` and the `pick`, both from 0.             |
| `densify`         | With `--densify`: features detected, too short, not placed, off the plane, and added, with the RMS and point count before and after. |
| `floor_check`     | Whether the plane is a plausible floor under a handheld camera. See below.                                                           |
| `known_rectangle` | After a rectangle fit: what the scale report's `known_rectangle` holds, with `tilt_change_deg`, the angle the fit turned the plane.  |
| `scale`           | With `--rect`: the scale report.                                                                                                     |

`floor_check` holds `band`, a distance 0.3 times the median camera height;
`points_over`, the solved points over the plane's outline; `points_below` and
`points_above`, those more than `band` below and above the plane; and
`tilt_deg`, the angle between the plane's normal and the cameras' mean up axis,
and `roll_deg`, the plane's mean roll against the cameras' right axes. `flags`
names each failed check and `warnings` says it in a sentence:

- `camera_below`: the camera is at or below the plane on some frame.
- `rolled`: `roll_deg` is over 10 degrees, where a handheld camera stays near
  level.
- `cuts_through`: at least 3 of the points over the outline, and 5% of them, sit
  more than `band` below the plane, where a floor has nothing.

## Scale report

The scale report from clicked points has empty `tracks`. It gives the `frame`,
the `pixels` and `corners` from the frame's bottom left, as Blender's markers
are, the `preset` and `length_m`. With corners, `sheet_check` gives each side
and the long and short sides' errors as fractions.

The presets and their lengths in metres:

| Preset         | Length | What                 |
| -------------- | ------ | -------------------- |
| `a4-long`      | 0.297  | A4 long side         |
| `a4-short`     | 0.210  | A4 short side        |
| `a4-diagonal`  | 0.3637 | A4 diagonal          |
| `letter-long`  | 0.2794 | US letter long side  |
| `letter-short` | 0.2159 | US letter short side |
| `card-long`    | 0.0856 | bank card long side  |

The scale report from a rectangle fit (`bin/surface --rect`, or Click 4 Corners
in the panel) has empty `tracks` and `length_m` the rectangle's first side. Its
`known_rectangle` gives the `preset`, `size_m`, the `clicks` on each frame from
the frame's bottom left, and `reprojection_px`, the RMS distance from the
clicked corners to the fitted rectangle's. Its `frames` gives, for each frame,
the clicked corners cast onto the fitted plane: `sides_m`, `side_errors` of the
two pairs of opposite sides against `size_m` as fractions, `angles_deg` and
`worst_angle_error_deg`.

The rectangle presets, `--preset` of `bin/surface --rect`, in metres:

| Preset   | Sides            | What            |
| -------- | ---------------- | --------------- |
| `a4`     | 0.297 x 0.210    | A4 sheet        |
| `letter` | 0.2794 x 0.2159  | US letter sheet |
| `card`   | 0.0856 x 0.05398 | bank card       |

## Proxy report

`bin/proxy` writes `clip-proxy.json`, in its `units`, `metres` or `solve units`:

| Key          | Meaning                                                                                                                                                                                                                                                                                                         |
| ------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `kept`       | True when the scene has a proxy set.                                                                                                                                                                                                                                                                            |
| `margin`     | How far each outline is grown.                                                                                                                                                                                                                                                                                  |
| `floor`      | The surface plane: its `object`, `area` and `outline` on the surface.                                                                                                                                                                                                                                           |
| `room_floor` | The room's floor below the surface, or null: its `object`, `depth` below the surface, and `from`, `typed` or `clicks`, with the clicks' `frame` and `pixels` from the bottom left.                                                                                                                              |
| `outlined`   | Present with `--wall`: each outline's `frame`; `existing`, the solved points seen inside; `detected`, `short`, `unplaced` and `added` new features; `off_plane`, points off the fitted wall; `tracks`, the points on it; `reprojection_limit_px`; and `rms`, the fit's residual in solve units.                 |
| `planes`     | Each wall: `plane`, the ranked plane's number, or `set`, the number of the `--tracks` list; `facing`, `floor`, `wall` or `ceiling`; its `object`; `size` as width and height; `centre`; `normal`, unit, toward the cameras; `outline`, the polygon's corners; and `points`, the solved tracks it was fitted to. |

## Holdout report

`bin/holdout` writes `clip-holdout.json` for the holdout it added, in its
`units`:

| Key                | Meaning                                                                                                                          |
| ------------------ | -------------------------------------------------------------------------------------------------------------------------------- |
| `name`             | The holdout's name, which is also its object's.                                                                                  |
| `shape` and `kind` | `box` or `cylinder`; `kind` is `rectangle` for 3 clicked corners, `quad` for 4, or `cylinder`.                                   |
| `frame`, `clicks`  | The frame the footprint was clicked on, and how many clicks.                                                                     |
| `centre`           | The middle of the shape.                                                                                                         |
| `dimensions`       | The object's size along its own axes.                                                                                            |
| `height`           | Its height. `height_from` is `typed` or `top click`; `top` is the top click's `frame` and `pixel`, from the frame's bottom left. |
| `corners`          | A box's 4 footprint corners on the surface.                                                                                      |
| `radius`           | A cylinder's radius.                                                                                                             |
| `collision_shape`  | The rigid-body shape: `BOX`, `CONVEX_HULL` or `CYLINDER`.                                                                        |
| `matted`           | True when the holdout has a matte from `bin/matte`.                                                                              |

## Matte report

`bin/matte` writes `clip-matte.json`:

| Key        | Meaning                                                                                             |
| ---------- | --------------------------------------------------------------------------------------------------- |
| `name`     | The holdout matted.                                                                                 |
| `frames`   | The first and last frame with a mask.                                                               |
| `folder`   | The masks' folder, relative to the `.blend`: one PNG per frame, named by scene frame.               |
| `seed`     | The frame the object was marked on.                                                                 |
| `box`      | The holdout's box on that frame, its top-left and bottom-right corners in pixels from the top left. |
| `clicks`   | How many `--on` and `--off` points were given.                                                      |
| `coverage` | The share of the seed frame the mask covers.                                                        |
| `lost`     | The frames whose mask is empty.                                                                     |

## Light report

`bin/light` writes `clip-light.json`, in its `units`. Positions are in the
scene, with the surface at Z = 0; pixels are from the frame's top left. In soft
mode, and before a light is fitted, `fitted` is false and the report holds no
fitted light's keys.

| Key                  | Meaning                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| -------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `mode`               | `soft` or `shadows`. `mode_from` says why: `chosen`, `shadow pairs`, or that there is no shadow pair because the clip shows no hard shadow to fit.                                                                                                                                                                                                                                                                                                                                                                                                    |
| `soft`               | In soft mode: `key_share`, the soft key's share of the reference's light; `seen` and `fill`, the tints on the environment's seen and unseen directions; `from`, `reference` or `plate`. With a soft key, `key` holds its `direction`, `elevation_deg`, `azimuth_deg`, `angle_deg` across, `colour`, `strength` and `strength_unit`.                                                                                                                                                                                                                   |
| `kind`               | `sun`, `point` or `area`. `chosen` is true when `--type` picked it; `spread_deg` is the largest angle between a pair's ray and the pairs' mean ray.                                                                                                                                                                                                                                                                                                                                                                                                   |
| `direction`          | A sun's unit direction toward the light, with `elevation_deg` above the surface and `azimuth_deg` from +X toward +Y.                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `position`           | A point or area light's position, with `distance`, `elevation_deg` and `azimuth_deg` from the middle of the shadows. An area light's `aim` is the point it faces.                                                                                                                                                                                                                                                                                                                                                                                     |
| `pairs`              | Each pair: its `frame`, `object_pixel` and `shadow_pixel`; `on`, the holdout or track the object point is on; `object` and `shadow` in the scene; and its residual: `residual_deg` between its ray and the light's, `residual` from its shadow to the light's, and `residual_px` on the frame.                                                                                                                                                                                                                                                        |
| `size`               | A sun's `angle_deg` or a light's `diameter`. `from` is `penumbra` or `default`; `penumbra` holds its `frame`, `pixels`, the `pair` it sized and its `width` on the surface.                                                                                                                                                                                                                                                                                                                                                                           |
| `colour`, `strength` | The key light's colour, largest channel 1, and its strength in `strength_unit`, `W/m2` for a sun or `W` for a point or area light.                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `world`              | The world's colour, or the tint on the environment.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `reference`          | The clicked `frame`, `pixels`, `albedo` and `ambient`; the `colour_space` read and `colour_space_from`, `plate.json` or `clip`; the `frames` sampled and their `frame_spread`; the `points` sampled and their `height` over the surface; `sampled`, the plate's mean scene-linear colour; `other`, what the scene's own lamps and emitters give the card; `rendered`, the CG card's; and their `difference` and `difference_pct`.                                                                                                                     |
| `environment`        | The EXR's `path` and `size`, the `frames` projected, `seen_pct` of directions some frame saw, the `centre` it is seen from, and its `mean` colour. `preview` is the PNG of the world as it lights the scene. `irradiance` holds the light its `seen` and its filled directions, `fill`, put on an upward face, unshaded. `brightest` is where a soft key comes from: of the 40° caps at least 10° above the horizon and at least half seen, the brightest one's `elevation_deg`, `azimuth_deg` and mean `colour`. It is absent when no cap qualifies. |

## Drop report

`bin/drop` writes `clip-drop.json`, in its `units`. `warning` says when the
scene has no scale. `count`, `size`, `height`, `seed`, `tilt`, `spin`, `scale`,
`pieces` and `strength` are the options it ran with, and `frames` the first and
last frame of the bake. `resting` counts the bodies, or the pieces, at rest on
the last frame: still, and not sunk through the surface.

| Key         | Meaning                                                                                                                                                                                                                                                                               |
| ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `source`    | What was dropped: `kind` `cubes`, `object` or `collection`, its `name`, the file it came `from` or `null`, and `prototypes`, each source object's `name`, `collision_shape` and `size`.                                                                                               |
| `colliders` | The surface, walls and holdouts the bodies fell among, each with its `collision_shape`.                                                                                                                                                                                               |
| `cubes`     | Each body or piece: its `name`, `prototype`, `scale`, `collision_shape`, `start` and `rotation` (a quaternion) on the first frame, `rest`, where it is on the last frame, `lowest`, its lowest point's height, whether it is `resting`, and the `body` it belongs to, counted from 1. |
| `glue`      | With `pieces` above 1, the glue `joints` between touching pieces and how many are `broken` on the last frame. `null` otherwise.                                                                                                                                                       |

## Smoke report

`bin/smoke` writes `clip-smoke.json`, in its `units`. `warning` says when the
scene has no scale, when the domain holds no smoke on the last frame, or when
smoke leaves the domain's top on frames that show it. `kind` (`smoke`, `fire` or
`both`) and `density`, the volume material's, are the options it ran with,
`frames` the first and last frame of the bake and `bake_seconds` its time.

| Key           | Meaning                                                                                                                                                                                        |
| ------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `emitter`     | The emitter's `name`, whether it was `clicked` or is an object, whether it `moves`, and the `low` and `high` corners of its path over the clip.                                                |
| `domain`      | Its `centre` and `size`, the `resolution` in voxels along its longest side, the `voxel` size, whether `noise` adds detail, and the `cache` folder, relative to the `.blend`.                   |
| `colliders`   | The walls, holdouts and dropped bodies the smoke flows around. The domain's floor is the surface.                                                                                              |
| `plume`       | On the last frame: the `top` of the smoke, and the domain sides it `reaches` of `top`, `left`, `right`, `front` and `back`. Smoke that reaches a side leaves the domain; `null` with no smoke. |
| `flame_peak`  | The flame grid's highest value over 12 frames across the bake. The flame's colour ramp reads the grid divided by it, so a small fire burns as bright as a large one. `null` for `smoke`.       |
| `top_in_view` | How many frames' cameras see the domain's top above the emitter, where smoke leaving it would show a flat cut.                                                                                 |

## Sand report

`bin/sand` writes `clip-sand.json`, in its `units`. `warning` says when the
scene has no scale or when grains fell through the surface. `voxel` and
`friction` are the options it ran with, `substeps` the solver steps per frame,
`frames` the first and last frame of the bake and `bake_seconds` its time.

| Key             | Meaning                                                                                                |
| --------------- | ------------------------------------------------------------------------------------------------------ |
| `source`        | The filled object's `name`, or `clicked` for a pour, and whether it was `clicked`.                     |
| `grains`        | How many grains the bake carries.                                                                      |
| `colliders`     | The walls, holdouts and dropped bodies the sand meets. The surface is the floor.                       |
| `cache`         | The folder of the per-frame PLY files, relative to the `.blend`.                                       |
| `low`, `top`    | On the last frame, the lowest and highest grain's height above the surface.                            |
| `resting`       | How many grains are at rest on the last frame, slower than 0.05 units a second.                        |
| `below_surface` | How many grains are more than one voxel under the surface on the last frame. Above 0 adds the warning. |

## Liquid report

`bin/liquid` writes `clip-liquid.json`, in its `units`. `warning` says when the
scene has no scale, when no frame holds liquid, when the liquid is gone before
the last frame, when it reaches a side of the domain, or when it sank under the
surface. `frames` is the first and last frame of the bake and `bake_seconds` its
time.

| Key         | Meaning                                                                                                                                                                                                    |
| ----------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `source`    | The pour's or the filled object's `name`, whether it was `clicked`, and whether it `moves`.                                                                                                                |
| `domain`    | Its `centre` and `size`, the `resolution` in voxels along its longest side, the `voxel` size and the `cache` folder, relative to the `.blend`.                                                             |
| `colliders` | The walls, holdouts and dropped bodies the liquid meets. The domain's floor is the surface.                                                                                                                |
| `liquid`    | On the last frame that holds liquid, its `frame`, the `top` and `low` heights, its `spread` in x and y, and the domain sides it `reaches` of `top`, `left`, `right`, `front` and `back`; `null` with none. |

## Drape report

`bin/drape` writes `clip-drape.json`, in its `units`. `warning` says when the
scene has no scale, when the cloth fell more than a cell under the surface, or
when a vertex still moves faster than 0.05 units a second on the last frame.
`frames` is the first and last frame of the bake and `bake_seconds` its time.

| Key         | Meaning                                                                                                     |
| ----------- | ----------------------------------------------------------------------------------------------------------- |
| `source`    | The object's `name`, or "a clicked point", and whether it was `clicked`.                                    |
| `cloth`     | The sheet's `size`, its `cell`, its count of `vertices` and the `centre` it starts from.                    |
| `colliders` | The proxies, holdouts, dropped bodies and the draped object the cloth meets, besides the surface.           |
| `rest`      | On the last `frame`, the cloth's `top` and `low` heights, its `spread` in x and y, and its fastest `speed`. |

## Render report

`bin/render` writes `clip-render.json` in its output folder. `frames` is the
first and last frame rendered, `samples` the Cycles samples and `resolution` the
frame size in pixels. `passes` and `comp` give each frame folder's `folder` and
the `count` of this render's frames in it.

A render with `--hosts` adds `hosts`: for each host the `batches` it rendered as
`[first, last]` pairs, its `seconds` of work, and `failed`, the error that
stopped it, or `null`. This host measures `grain` and `shutter` before the
batches start, so every host renders with the same values.

`grain` is the plate's grain the composite gives the CG, or `null` for a movie
clip. It is measured on the plate's sRGB code values over 255, where an image is
flat: the residual from a 2-pixel gaussian blur has a `spread` (its standard
deviation) and a `lag` (its correlation with the next pixel), each the median
over the `frames` read. `size` is the Blur node size whose blurred white noise
has the nearest lag, and `amplitude` the noise amplitude that matches the
spread. `footage` is the SHA-256 of the plate's first frame; the grain is
measured again when it changes, not when the plate moves. The `CG` pass stays
clean.

`shutter` is the fraction of a frame the plate's shutter is open, which sets the
render's motion blur. A phone writes no exposure time into its video, so the
shutter is read from the frames. On each moving frame in `frames`, the markers'
median motion gives the blur's direction and speed, and the nearest still frame
is blurred along that direction until its gradients along and across it compare
as the moving frame's do. The blur length over the speed is that frame's
shutter; `shutter` is the median and `quartiles` the 25th and 75th percentiles.
`measured` is false, and `shutter` Blender's default 0.5, for a movie clip or a
clip with no moving or no still frame. A shutter of 0 turns motion blur off.
`footage` is as for `grain`.

Each EXR in `passes` is multipart, one part per layer, with colour in half float
and `Depth` and `Vector` in full float. `Composite` is the CG over the plate as
the compositor lays it, with the plate's lens distortion. The rest are the CG's
own passes, undistorted, as a comp redistorts them with the
[lens maps](#lens-report): `CG`, whose alpha is the holdout matte,
`Shadow Catcher`, the factor the plate is multiplied by where CG shadows it,
`AO`, `Depth` in scene units, and `Vector`, the motion to the previous and the
next frame in pixels. The 16-bit PNGs in `comp` are the composite.

## Planar report

`bin/planar` writes `clip-planar.json`. Pixels are image pixels from the top
left corner. The 2D track loses a frame when fewer than 4 features held, or when
the features that held are too few or too crowded to place the corners within
`corner_noise_px.limit`. With a solved camera, `plane_3d` gives corners on the
frames the 2D track lost, and on the frames it disagrees with (see
[planar.md](planar.md)). Positions in `plane_3d` are in the scene's world space.

When the 3D plane fills frames, `verdict` is:

- `good` when every frame has corners, and the 2D track is within
  `plane_3d.reprojection_px.limit` of the plane on every frame and within 1 px
  RMS over them.
- `usable` when every solved frame has corners, but some unsolved frames have
  none, or the 2D track is farther from the plane than that.
- `failed` when a solved frame has no corners.

Without a solved camera, or when the 2D track is farther than the limit from the
plane on more than half its frames, the plane fills no frame. `verdict` is then
`good`, or `failed` when the 2D track lost a frame.

`reasons` names the frames behind the verdict and why.

| Key                | Meaning                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| ------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `name`             | The plane track's name. `clip` is the clip's path, size and first and last frame, and `blend` the `.blend` written.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `reference_frame`  | The frame the corners were given on, and `corners_given` the corners.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `frames`           | The `total`; `tracked`, the frames whose corners are the 2D track's; `solved`, the frames whose corners come from the 3D plane; and `failed`, the frames with no corners. `few_features` lists the frames the 2D track lost because fewer than 4 features held, and `uncertain` those it lost because the features could not place the corners. `no_camera` and `behind_camera` list the failed frames with no solved camera, or with part of the quad behind it. `by_frame` gives `tracked`, `solved` or `null` for each frame.                                                                                                                                                                                                                                                                                                                                       |
| `corners`          | The 4 corners on each frame, in the order given. `null` on a failed frame. A corner may be out of the frame.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `features`         | Features detected, the ones `rejected` because they did not move with the plane, and `used` on each frame, with the fewest and their frame.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `fit_error_px`     | On each frame, the RMS distance of the used features from where the frame's homography puts them. With the worst, its frame and the RMS over the clip.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `corner_noise_px`  | On each frame, how far the corners may be off from tracking noise alone: grows when the features crowd into one part of the quad. With the worst, its frame and the RMS. `limit` is the most a tracked frame may have, and `feature_noise` the features' noise along each axis over the clip.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `drift_px`         | On each frame, the largest distance from a corner to where the features seen on the reference frame alone put it. It grows when the features found later drift. With the worst, its frame and the RMS. `unmeasured` lists the tracked frames where fewer than 8 of those features held.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `solver`           | `fit` or `blender`: which path the plane track keeps. `solver_reason` says why.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `blender_drift_px` | On each frame, the largest distance from a corner of Blender's own plane solver to the fit. Blender's path is kept only when this stays within `limit` on every frame.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `undistorted`      | True when the features were fitted with the clip's lens distortion taken out.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `insert`           | The image pinned: `kind` (`grid`, `still`, `video` or `sequence`), its path, frames and size.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `plane_3d`         | With a solved camera: the mesh plane's `object`, `units`, unit `normal` toward the camera, `centre`, `size` as width and height, `corners`, and the `points` used and off the plane. `reprojection_px` is the largest distance on each frame the 2D track holds from a corner of the plane, seen through the solved camera, to the 2D track's, with the worst, its frame and their RMS; `corner_rms` is the RMS over every corner. `limit` is the distance over which a frame disagrees, never more than `agree_limit`, and `disagree` lists those frames. `reprojection_before_px` is the same for the plane before it and its corners were refined to the 2D track, and `refined_on` counts the frames they were refined on. `behind_camera` lists the solved frames where part of the quad is behind the camera. Otherwise `placed` is false and `reason` says why. |
| `options`          | The tracking options, with pixel sizes scaled to the clip's height.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `contact_sheet`    | The contact sheet's path and the frames it shows. `video` is the preview's path.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `seconds`          | Seconds the tracking and the 3D placement took, without the preview.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
