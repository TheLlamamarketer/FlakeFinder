# Quick checks before mounting the sample

> **Historical record.** For current commands and the latest measurements, see the [operating procedure](../operation.md) and [scientific evidence](../scientific_evidence.md).

Run these individually from the repository root. Start with the bare stage and the established Nikon startup sequence. Close other camera consumers before opening the direct SDK viewer.

| Check | What to run | What it tells you |
| --- | --- | --- |
| Python and dependencies | `python -m flakefinder.diagnostics doctor` | Which interpreter and dependencies the session sees. This works away from the microscope. |
| Camera and XYZ | `python -m flakefinder.diagnostics view --xyz --output-root 'C:\src\flakefinder'` | A current image, delivered FPS and live stage readbacks. A missing axis is reported separately from the picture. |
| Local save | Press **S** in the viewer. | One original TIFF, a write time and a local path. Use this when checking a new drive or output location. |
| Camera startup | `python -m flakefinder.diagnostics view --xyz --stability-seconds 15 --output-root 'C:\src\flakefinder'` | Time to first frame and an estimate of when brightness, sharpness and frame delivery settle. Use a fixed textured area for this check. A uniform or shiny bare field can give a poor sharpness signal. |
| Known stage response | With the live XYZ display open, use the established operator control for one approved small move. | Check that the intended readback changes and the preview responds. Use viewer jogs only after their first use is approved and the bounds are verified. |

Start and close each viewer session before opening another. A useful pass on bare metal is a live image, readable coordinates, a saved local frame and an expected response to an approved move. Focus height measurements start once the cross sample is mounted. [Viewer commands and output details](VIEWER_LAB.md)

## Cross-height check with the sample mounted

1. Pick two crosses on the same chip. Use one objective, the same illumination and exposure, and the same Gaussian sigma. Keep the Z reference unchanged. Note the cross IDs and displayed XY values. Use the first cross as the reference. Repeating it at the end gives a drift check.
2. Center useful edges for each cross and capture a small forward/reverse stack. Choose clear start and end heights and a step, or center a small sweep around the current focus. Preserve each run folder and visually check that its crop contains the intended cross. [Focus-stack command](FOCUS_STACK_WALKTHROUGH.md)
3. Compare the saved runs with the command below. Replace the paths with the actual run folders, or supply their `stack.json` files. One site is enough to check its own peak agreement. Add more `--site` pairs to compare heights.

```powershell
python -m flakefinder.diagnostics cross-height --site A 'C:\path\to\first_stack' --site B 'C:\path\to\second_stack'
```

The table shows both fitted heights, their difference, and the mean height when both fits pass and agree within one sampled spacing. `Relative to reference` is the signed difference from the first cross. It uses the instrument's Z coordinate convention. Boundary or flat peaks, direction disagreement, incomplete runs, or mixed objective/sigma settings are flagged. Inspect the curves and crops before widening a sweep or interpreting a flagged run. With `--output` and a new folder path, the checker writes `SUMMARY.md` and `cross_heights.json` for the lab notes.

The checker runs on saved data at home or in the lab. The relative focus height can include chip tilt, optical differences and drift. Keep the setup and Z origin consistent between captures, and report sweep agreement alongside the result.
