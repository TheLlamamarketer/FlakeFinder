# Cross-grid focus calibration prototype

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

For the 27 November session, follow the [Friday lab plan](FRIDAY_LAB_PLAN.md). The [3D focus mapping walkthrough](RECOVER_MAP.md) covers mapping commands and artifact formats.

Current hardware workflows are `flakefinder.workflows.run_focus_stack`, `flakefinder.workflows.friday stack` and `flakefinder.workflows.recover_map scan`. The `flakefinder.diagnostics stack`, `focus` and `run` examples below reproduce the historical stationary protocol and require `--legacy-stationary` as well as motion approval.

For an offline microscope visit, start with [LAB_WALKTHROUGH.md](LAB_WALKTHROUGH.md).
Use `python flakefinder/workflows/run_followup.py` for targeted diagnostics: detailed Nikon Z
connection comparisons, independent XY, camera error/recovery tests and local
storage comparisons with bounded image retention. `manual-stack` obtains small
real focus datasets even if COM remains unavailable. The old `lab-tests` suite
is retained for explicit regression work and discards successful bulk TIFFs by
default. `bundle` includes JSONL error logs and deployed-source archives.

Run from the repository root with `python -m flakefinder.diagnostics ...`.
This is a command-line application with separate acquisition, motion, detection,
focus, geometry and reporting modules. Importing it does not connect to hardware.
The existing `probing.py`, Nikon control wrappers and other analysis work are
preserved. The implementation uses the current probe's reviewed ctypes layouts;
do not replace them with the incomplete `KsCamExample/SDK/Cam.py` definitions.

**Hardware status:** device enumeration, opening and frame-buffer querying were
previously verified on the physical DS-Fi3. On 16 November, RGB24 image retrieval,
pixel-exact TIFF saving and about 16.4 delivered frames/s were demonstrated. An
intermittent SDK -10 remains open. The direct single-site stack completed on the
microscope. Use the [focus-stack walkthrough](FOCUS_STACK_WALKTHROUGH.md) for that
workflow, including explicit endpoints. The 25 November 50× grid accepted 81/81
crosses. A ten-anchor plane transferred to 71/71 independent local holdouts at
≥90% autofocus LoG. Sample-wide and objective-transfer coverage are being
qualified separately. Offline
tests use explicitly artificial fixtures and test doubles. No production command
substitutes a test image or Nikon simulator for a physical camera.

The intended progression is: save one real frame, test sustained acquisition,
verify controller units/readback, collect a small debug stack, then attempt
single-site focus and finally a small grid. This document contains future lab
commands; developing the application did not execute any motion commands.

## Installation and first camera image

Use 64-bit Windows Python 3.10 or newer on the microscope PC. Dependencies are
CPU-based. `pywin32` is needed for Z, and `pyserial` for XY; camera-only tests do
not import these two packages. No drivers are installed or updated by this app.

```powershell
python -m pip install -r docs/lab/requirements-calibration.txt
python -m flakefinder.diagnostics --help
python -m flakefinder.diagnostics doctor
python flakefinder/hardware/probing.py
python flakefinder/hardware/probing.py --open
python -m flakefinder capture --output results/calibration/first_frame --raw
```

Close NIS-Elements before direct camera access. Every output run directory must
be new: existing measurements are never overwritten. Keep the TIFF, binary SDK
buffer, JSON metadata and console output from the first capture. Check a known
asymmetric scene for top/bottom orientation and recognizable colors. Full-frame
RGB24 should be 2880 x 2048; a configured ROI can be smaller. Inspect the image
itself before considering camera acquisition verified.

`capture` saves `frame.tif` uncompressed and `frame.json`; `--raw` also saves the
whole original SDK frame buffer as `frame.bin`. Original bit depth and dimensions
are retained. RGB24 and RGB48 use BGR-to-RGB channel reordering based on the C++
sample; Mono16 and Y16 preserve unsigned 16-bit words. No white balance, gamma,
normalization, sharpening, resizing, or vertical flip is added. YUV444 and Raw16
are explicitly refused by this calibration decoder; use the existing probe to
preserve those formats for investigation. RGB48 export is offline tested but
also needs confirmation against a real camera frame.

The callback wakes the consumer; `CAM_GetImage(..., true, ...)` retrieves the
newest available frame. Three driver buffers and one reusable application buffer
are allocated. Every decoded frame is checked for Fi3 image type,
metadata, pixel layout and exact queried buffer size. Image serial 0 was observed
on hardware: serial equality is no longer required, and both serials are logged.
Transfer errors and bus
resets abort the run. Callback objects remain pinned until successful camera
close. Failed starts also attempt STOP, and cleanup attempts camera and device
list closure even if an earlier cleanup step fails.

Timeouts bound event waits and polling loops. Python cannot interrupt a hung
native SDK or COM call; test disconnect handling at the lab. Never assume that
an exception means a physically disconnected controller has stopped moving.

## Camera throughput and disk tests

Historical benchmark commands below are not part of the next-visit checklist.
They can retain substantial data when `--save-every` is used; use the bounded
follow-up suite in LAB_WALKTHROUGH.md for tomorrow instead.

```powershell
python -m flakefinder.diagnostics benchmark --frames 150 --output results/calibration/stream_only
python -m flakefinder.diagnostics benchmark --frames 150 --save-every 1 --output results/calibration/stream_tiffs
python -m flakefinder.diagnostics benchmark --frames 150 --save-every 15 --output results/calibration/stream_selected
```

Compare `benchmark.json` across these runs: delivered FPS, p50/p95 retrieval and
decode time, per-frame write times, and skipped camera frame numbers. They measure
Python delivery throughput, not an advertised sensor rate. The 16-bit frame
number wraps; gaps are counted modulo 65536 and unexpected reversals fail.

2880 x 2048 x 3 = 17,694,720 pixel bytes/frame, about 16.88 MiB. At 15 frames/s
that is **265.4 MB/s (253.1 MiB/s)** and approximately 15.9 GB per minute, before
TIFF overhead. The previously reported SDK buffer, 17,703,360 bytes, is larger
because it includes an information line. The header does not document the units
of `uiFrameInterval`; its observed value 133 is recorded without converting it
to FPS. The exposure and rolling-shutter-delay fields are documented in us.

The i5-9500/32 GB lab machine can use this bounded-memory design, but achievable
FPS depends on camera mode, exposure, USB and storage and must be measured there.
Template detection is relatively expensive and is run on reference/centering
images. Focus scoring then uses small cross ROIs. TIFF writes are synchronous
and optional; this prototype intentionally avoids an accumulating writer queue.
Stepped Z acquisition is slower than free-running streaming because it waits for
movement, stability and fresh exposures. A measured 15 fps camera stream does
not imply 15 independent settled focus heights per second.

## Objective profiles and measured quantities

### Numerical aperture recorded in the cross images

The original NIS-Elements TIFFs recorded the objective name and NA in Nikon
private metadata. The PNG conversion preserved those tags as Base64 in
`cross_png_conversion.json` (`cross_png_conversion.json`, [archive manifest](../inventory/archive.csv)). Decode the
private data as UTF-16LE at the matching byte offset to recover the objective
name and the `Numerical Aperture:` field.

| Magnification | Objective recorded by NIS-Elements | NA | Representative source TIFF |
| --- | --- | ---: | --- |
| 5× | TU Plan Fluor EPI 5x | 0.15 | `cross_5x00.tif` |
| 10× | TU Plan Fluor EPI 10x | 0.30 | `cross_10x00.tif` |
| 20× | TU Plan EPI ELWD 20x | 0.40 | `cross_20x01.tif` |
| 50× | TU Plan EPI ELWD 50x | 0.60 | `cross_50x02.tif` |
| 100× | TU Plan Fluor BD 100x | 0.90 | `cross_100x1.tif` |

NIS-exported images can carry stored calibration. Inspect existing files without
changing any profile:

```powershell
python -m flakefinder.diagnostics inspect-image data/wse2/images/reference.tif data/wse2/images/survey_04.tif --output results/calibration/metadata_candidates.json
```

This reads the private NIS TIFF tag 65326, used as um/pixel in the repository's
existing analysis, and readable XML identifying camera/software. It does not
treat generic TIFF DPI as microscope calibration or assume every private tag can
be decoded. Run it on TIFFs exported by the **lab's DS-Fi3/NIS configuration at
each objective**, retaining original metadata. Native TIFFs saved by this new
SDK application have no NIS scale tag because that information has not yet been
supplied to the application.

There are already values in `data/wse2/sample.json` and the original TIFFs:
the 100x reference records approximately 0.02933985 um/pixel. Its readable metadata
identifies **Nikon DS-Ri2, NIS-Elements D 4.60.00**, with 4908 x 3264 image pixels.
It is therefore not evidence of calibration for the target DS-Fi3. The manifest
also explicitly flags `survey_04.tif` at 20x as having stale stored calibration.
These are useful examples of where Nikon metadata can be found, but are not
copied into the DS-Fi3 profiles. A Nikon calibration table/export from the lab
would be preferable if it identifies the objective, camera adapter and image
mode. The repository contains no verified DS-Fi3 per-objective calibration table
or verified safe travel envelope.

```powershell
python -m flakefinder.diagnostics init-config flakefinder/configs/my_microscope.json
```

`configs/calibration.example.json` contains the same blank profiles. Use a separate
profile for **5x, 10x, 20x, 50x and 100x**. Select the objective manually before a
run and pass `--objective`; this prototype never changes the nosepiece or verifies
its position. Do not reuse another objective's pixel scale or Z range.

| Setting | What to enter |
| --- | --- |
| `template` | Path relative to the configuration file to a centered crop of one clean cross, with background margin and no letters; retain native sampling. |
| `cross_length_px` | Alternatively, measured cross extent in pixels for an analytical matching kernel. This creates a kernel, never an acquired image. |
| `arm_fraction` | Width/length for the analytical cross, initially 0.22; tune on real images. |
| `um_per_pixel` | Independently measured image scale; null leaves XY results in pixels. |
| `pixel_to_stage_um` | Measured 2x2 matrix converting a feature's pixel offset from center to the stage displacement that centers it. Includes sign, reflection and rotation. Required for multi-site centering. |
| `rotation_range_deg`, `rotation_step_deg`, `scales` | Small template search bank around the reference crop. A recorded crop already contains its own rotation. |
| `match_threshold` | Correlation threshold, initially 0.65. Inspect overlays before accepting it. |
| `tracking_radius_px`, `tracking_threshold` | Allowed drift relative to the original reference, not accumulated drift. Reaching the search boundary invalidates that measurement. |
| `metric` | `tenengrad`, `laplacian`, or `brenner`. |
| `coarse_half_range_um`, `coarse_step_um` | Verified local Z search about the approximate starting focus. |
| `fine_half_range_um`, `fine_step_um` | Smaller Z search about the coarse estimate. Both ranges need at least five distinct positions. |

The approximate 30 um cross extent and 200 um center spacing are not used as
metrology constants. Magnification alone does not determine pixel scale: camera
coupling and image mode matter. A single cross at 100x can provide a height, but
cannot establish grid pitch or a focus plane; move to multiple known sites.

To measure the centering matrix, observe the same cross before and after two
small, independent, known stage displacements. Let columns of `P` be the observed
pixel displacements and columns of `S` be stage displacements in um. Then the
centering matrix is `-S @ inverse(P)`. Use more observations and least squares
where possible; verify on a third move. The negative sign matters: a feature
currently displaced by `p` needs an image change of `-p`. Square-grid angle alone
does not determine stage handedness or pixel scale.

## Cross detection and saved-stack analysis (no hardware)

```powershell
python -m flakefinder.diagnostics detect results/calibration/first_frame/frame.tif --config flakefinder/configs/my_microscope.json --objective 20 --output results/calibration/detection_20x
python -m flakefinder.diagnostics analyze results/calibration/debug_20x/stack.json --config flakefinder/configs/my_microscope.json --objective 20 --output results/calibration/analysis_20x
```

`detect` writes an overlay and JSON centers. It searches rotations/scales by
normalized correlation and suppresses duplicate detections. Full cross ROIs are
required; partial edge markers are omitted. Dirty crosses can survive if enough
shape remains; sufficiently damaged/missing crosses are skipped. Numbers and
letters are not read. Detection is not guaranteed to reject every dirt pattern;
inspect overlays and choose a representative clean template for each objective.

The square lattice fit estimates image-plane rotation modulo 90 degrees, local
grid coordinates, pixel pitch, residuals and missing cells within the observed
bounding rectangle. Local IDs are not absolute chip IDs. Missing detections,
occlusion and absent fabricated markers cannot be distinguished automatically.
Two-dimensional grid fitting needs at least four consistent centers; a single
row is insufficient. It is a diagnostic estimate, not a stage motion command.

For images collected separately, supply one original grayscale or RGB TIFF per
frame and a JSON manifest; Z must be **measured physical position in um**, not
slice number or an assumed motor increment:

```json
{
  "objective": 20,
  "z_units": "um",
  "status": "complete",
  "frames": [
    {"path": "frame_000.tif", "z_um": 100.0},
    {"path": "frame_001.tif", "z_um": 100.5}
  ]
}
```

This two-entry example describes the format only; use at least five unique Z
positions spanning focus, preferably with repeated frames at every position.
Paths are relative to the manifest. Multipage TIFFs, changing dimensions/bit
depth, nonstandard TIFF orientation and missing files are refused. External
stacks are not automatically certified as constant-exposure acquisitions.

Analysis makes two sequential passes through the files: select the strongest
reference, detect crosses, then track and score their ROIs across Z. It writes:

- `analysis.json`: every score, tracking offset, estimate, flag and plane residual.
- `heights.csv`, `focus_samples.csv`: numeric tables for independent analysis.
- `detections.png`, `focus_report.png`: centers, curves, height scatter and plane residuals.
- `cross_NNNN_best.tif`: original best sampled ROI for each detected cross,
  including flagged ones for inspection; acceptance is recorded in the table.

ROIs follow limited lateral drift. Significant scale change/focus breathing,
rotation during a stack or larger motion needs a new reference or a later
registration implementation. The original TIFF pixels are never resampled.

## Z and XY readback tests

```powershell
python -m flakefinder.diagnostics motion-status --config flakefinder/configs/my_microscope.json --objective 20
python -m flakefinder.diagnostics motion-status --config flakefinder/configs/my_microscope.json --objective 20 --xy
```

These commands connect to the controllers and **only read** properties/positions.
They do not send movement, zeroing, homing, speed or limit-setting commands.

The installed Nikon COM server is opened through IDispatch. Use
`motion.z_backend="direct"` for the normal path or `"active"` for an explicitly
active session. Legacy backend names still resolve to the direct path. For the
verified BOLOTIN18 drive, the scalar `Position` getter returns µm when `Unit`
confirms µm. The working command is `MoveRelative` with 20 integer counts per µm.
Both focus adapters read and check current Z, then convert the requested delta
from current readback to command counts. Older config files keep the key
`z_units_per_um` for the relative command scale. Position is recorded directly
in µm. `lab-check --only z` collects controller diagnostics.

Record `Unit`, `ValuePerUnit`, raw `Position`, and software/hardware limits. The
20-count scale describes the instrument readback agreement on BOLOTIN18.
The mounting and route still need physical clearance. An expired sample between
settled moves can trigger a read-only getter. An unexpected position or
uncertain motion stops the run.

For Tango, the existing wrapper describes mm. Confirm that your controller is
indeed configured that way before setting `xy_units_per_um` to 0.001. The new
adapter uses its `?pos` and `moa x y` commands with bounded serial timeouts and
position polling. Confirm parsing and axis signs on your controller. COM7 and
9600 baud come from the existing wrapper and can be changed in the configuration.

Set `z_min_um`, `z_max_um`, and (for XY) `xy_limits_um` to verified limits safe for
the mounted objective, chip and route. The app does not establish collision
clearance. `z_tolerance_um` must be at least half a native unit and less than half
the smallest scan step. Arrival must remain within tolerance for `settle_s`.
`backlash_um`, if characterized, makes each scan and final approach start below
the target before moving toward increasing Z. It is zero until measured. This
does not prove backlash is eliminated. All requested and quantized targets,
including backlash and possible fine-search extents, must stay in bounds.

## First physical stack

After camera and readback tests pass, set a manually chosen approximate focus
and run a **small, known-safe** absolute Z range. Replace the example values:

```powershell
python -m flakefinder.diagnostics stack --config flakefinder/configs/my_microscope.json --objective 20 --z-start 100 --z-stop 104 --z-step 0.5 --repeats 3 --allow-motion --legacy-stationary --output results/calibration/debug_20x
```

This command physically moves Z. Every frame is saved uncompressed with requested
Z, actual readback, repeat number and camera metadata. The manifest is updated
after every saved image, so an interrupted run retains its evidence. It ends at
the last requested height; it does not automatically return after success or
failure. A failure marks the stack incomplete and attempts `AbortZ`; no further
return move is issued. Interrupted stacks are not silently treated as complete.

Use manual exposure, gain, white balance and image processing settings, with
trigger OFF. The application does not change camera settings: it verifies manual
exposure and rejects relevant metadata changes during a measurement. If the SDK
does not retain settings after NIS closes, investigate that with the single-frame
probe first; this prototype deliberately avoids the unsafe feature binding.

Acquisition remains streaming while Z moves. After settling, the app waits two
exposure periods plus rolling-shutter delay, then requires three new distinct
frames and uses the third. This is deliberately conservative but is not a
hardware trigger synchronization guarantee. Verify the flush on a real moving
edge, increase settling if needed, and measure whether longer pipeline delay is
present. The final readback is checked again after each exposure. Do not label
frames by movement request time alone.

## Coarse/fine focus and multiple sites

Set the four per-objective Z range/step values only after inspecting the first
stack. Start close enough to focus that a cross is identifiable in the reference.

```powershell
python -m flakefinder.diagnostics focus --config flakefinder/configs/my_microscope.json --objective 20 --repeats 3 --save-stack --allow-motion --legacy-stationary --output results/calibration/focus_20x_01
```

`focus` operates at the current XY position. It measures every detected cross in
the field, but refines the one nearest the image center. A central candidate
must lie within a quarter of the shorter image dimension. At low magnification,
other crosses may focus at different heights; their coarse results remain
available even if the central fine stack does not cover their peaks.

The coarse result must be accepted before a fine scan is attempted. The app
returns to the fine estimate, captures repeated verification frames and compares
their median sharpness to the measured fine peak. The current acceptance ratio
is 0.8; this is an explicit prototype threshold requiring validation. A successful
run saves `site/focused.tif`, plus a reference, best cross crops, tables, plots and
`site/site.json`. The full focused TIFF is a real new exposure at its recorded
height, not a fusion of different Z planes. Verification failure saves
`verification_failed.tif` and rejects that site. End position is recorded.

Omit `--save-stack` after commissioning to discard intermediate full frames;
per-cross curves, best ROI crops, reference and final full image are retained.
Whole stacks are not kept in RAM. Repeat single-site runs without changing the
scene to measure return-to-focus repeatability:

```powershell
python -m flakefinder.diagnostics repeatability results/calibration/focus_20x_01/site/site.json results/calibration/focus_20x_02/site/site.json --output results/calibration/repeatability_20x.json
```

Only pass measurements of the same physical cross. Results are grouped by
objective, reporting count, mean, sample standard deviation and range. One
measurement has no estimated repeatability. This command assumes the supplied
measurements have the same physical identity; it cannot verify that from local IDs.

For a grid, teach an origin and two measured stage vectors, or write an explicit
plan. The following is a **format example with invented coordinates**, not a
recommended physical route:

```powershell
python -m flakefinder.diagnostics plan --origin 1000 2000 --column-vector 199 8 --row-vector -8 199 --rows 3 --columns 3 --z-seed 102 --output flakefinder/configs/my_plan.json
```

Plan generation is offline and does not move hardware. Inspect every resulting
coordinate and replace the example values with taught measurements. A plan can
also contain independently specified `x_um`, `y_um`, `z_seed_um` and safe unique
`id` values per site. For substantial tilt, provide an approximate Z seed at each
site; this prototype does not extrapolate a partially measured plane into motion.

After verifying the matrix, limits, plan and camera acquisition:

```powershell
python -m flakefinder.diagnostics run --config flakefinder/configs/my_microscope.json --objective 20 --plan flakefinder/configs/my_plan.json --repeats 3 --save-stack --allow-motion --legacy-stationary --output results/calibration/grid_20x_01
```

The run validates the full plan, visits taught positions, centers the nearest
plausible cross using at most four image-based corrections, focuses, and records
actual stage readback. Missing/damaged markers and failed centering are recorded
and skipped. Camera, settings, position or limit errors abort the run. Centering
uses the measured matrix, so an in-plane chip rotation can be handled without
assuming that stage X aligns with grid columns. The measured grid vectors also
include that rotation. A wrong matrix can move in the wrong direction; verify it
on tiny displacements before enabling an automated route.

There is no verified Tango abort command in this repository. On an XY timeout
the app stops issuing commands; use the controller's physical stop if it is still
moving. It does not invent a serial abort command, home the stage, or reset its
origin. The Nikon Z abort is available and used on acquisition failures.

Results include `run.json`, `sites.csv`, per-site folders and `height_map.png`.
Run each objective separately with manual objective changes, appropriate profiles
and compatible taught coordinates. Full-image stitching, all-in-focus mosaics,
OCR grid labels and automatic objective changes are intentionally not implemented.
The height map is a plot of measurements, not a photomosaic.

## What the heights and errors mean

Tenengrad is mean squared Sobel gradient, Laplacian is Laplacian variance, and
Brenner measures two-pixel intensity differences. New scores can be registered
with `focus.register_metric(name, callable)` in a Python runner. They receive the
original RGB/gray ROI and must return a finite nonnegative scalar. Detection,
scoring, peak estimation, motion and reporting can be replaced independently.

Repeated samples at each requested Z are aggregated by median, using their median
actual readback for the fit. Small readback jitter does not become fictitious
extra Z sampling; per-group readback spread is retained. External stacks without
requested positions group repeated identical measured Z values. A local quadratic
fit around the discrete peak estimates the vertex; output includes the best
**sampled** Z and the adjacent sampled bracket. Flat curves, insufficient unique
heights, boundary peaks, competing peaks, unstable fits, excessive tracking loss
and saturation at the peak reject a cross. Rejected results remain in the files.

`sigma_um` is a **heuristic random-error estimate**, using local-fit residuals and
repeat-score variance with a floor of local Z step / sqrt(12). It is not a
calibrated confidence interval, absolute accuracy, optical axial resolution or
depth of field. The floor reflects unresolved sampling; model error may be much
larger. Measure repeated stacks, approach-direction effects, settling, pixel
scale uncertainty, controller calibration and drift before making a precision
claim. Compare the score methods on the same saved stacks.

At least four noncollinear accepted heights are required for a plane. Robust
fitting excludes large residuals from the fitted plane but retains **all**
residuals, inlier membership, inlier/all-point RMS, maximum residual and coefficient
uncertainty. The plane is `z=a*(x-x0)+b*(y-y0)+c`; XY is pixels without measured
scale, image-axis um with a scale, or stage um for a multi-site run. Absolute
physical tilt is not reported from uncalibrated pixels. A good plane is a result
to test, not a constraint imposed on every height.

Off-axis cross measurements mix substrate tilt and optical field curvature.
Compare them with the same crosses centered in separate fields to distinguish
those effects. Residuals can also reflect dirt, damaged metal, aberrations, thermal
drift, hysteresis or a curved sample. Optical best focus on a gold marker is not
necessarily the true topographic height of the surrounding oxide, and it does
not establish flake thickness. Per-objective focus offsets should be compared at
the same cross and stage coordinate.

## Offline regression suite and lab test record

```powershell
python -m unittest discover -s flakefinder/tests -t . -v
python -m unittest discover -s tests -v
```

The new suite lives under `flakefinder/tests`. It covers SDK lifecycle failures,
frame corruption, 8/16-bit lossless storage, simulation refusal, rotated/missing/
damaged crosses, drift, ambiguous focus, grid/plane fitting, controller units,
motion gates/limits/timeouts, interrupted stacks, coarse/fine/verification and
report generation. Test fixtures are confined to that test package.

Use this sequence for physical validation, preserving output folders for each:

| Test | Evidence to inspect before the next test |
| --- | --- |
| Device listing and open/close | Physical DS-Fi3 selected; no simulator; clean close. |
| Single TIFF + raw buffer | Real image, exact dimensions/bit depth, colors/orientation, metadata identity. |
| 150-frame stream, no writes | Delivered FPS, unique/increasing frame numbers, no transfer errors. |
| Same stream saving every frame | Disk throughput and whether skipping increases. |
| Read-only Z and XY status | Native units, consistent signs/readback, mounted status and usable properties. |
| Small known-safe Z stack | Correct readback spacing, sharpness maximum inside range, no moving-edge contamination. |
| Repeated frames at fixed Z | Noise, illumination/exposure stability, vibration and saturation. |
| Forward and repeated stacks | Focus repeatability; manually compare approach-direction effects with a separate controlled experiment. |
| Small measured XY corrections | Correct matrix sign, scale and centering convergence. |
| Small grid including a damaged/missing site | Correct skips, reasonable centered heights and plane residuals. |
| Repeat for each objective | Own template, pixel calibration, Z range/step, uncertainty and measured throughput. |

The RGB24 camera-capture milestone has been demonstrated on hardware. The calibration milestone additionally needs a real
Z-stack, repeatable centered cross estimates and a measured multi-site residual map.
