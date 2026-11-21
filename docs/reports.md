# Reports

Each command writes a JSON report. This page lists what each one holds.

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
- `no_solve`: the solver found no camera path.

`failed` means fewer than half the frames solved or a large error. The limits
are in [`tracksolve/verdict.py`](../tracksolve/verdict.py).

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
| `seeds`                   | Each start focal and keyframe pair tried, with its first and best error and focal.                                                                                                                                      |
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

## Surface and drop reports

The surface report gives these in its `units`, `metres` or `solve units`:

| Key             | Meaning                                                           |
| --------------- | ----------------------------------------------------------------- |
| `points`        | Tracks used for the fit, and tracks rejected as off the plane.    |
| `residual`      | RMS and worst distance of the used tracks from the plane.         |
| `camera_height` | Camera height above the surface: first, last, lowest and highest. |
| `plane`         | The size and extent of the plane on the surface.                  |

The drop report lists where each cube starts and where it is on the last frame.
`resting` counts the cubes at rest on the surface.
