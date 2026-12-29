# Single-slide offline audit | 29 December 2026

**First workflow:** one selected region on PDMS mounted on glass, with an initial focus and explicit review of failed fields. Use WSe2 and hBN as the first material targets. Keep SiO2 edge fits as controls. Defer multi-chip sequencing.

## Evidence and boundaries

- The catalogue has 540 rows, including 177 stacks, with substrate blank throughout. The sibling lab-data tree through 17 December has 338 stack.json files (299 complete, 35 accepted legacy summaries, four failed). The sets overlap. All 13,275 checked frame path records resolved locally including archive companions. Scene 80 was recorded in 6,132 linked profiles. The rest lack that readback. No PDMS or hBN sample was confirmed from stack specimen/substrate fields or archive names. Check session notes before assigning unknowns.
- Saved acquisition, readback journals, focus scoring, commissioning, bounded follow-up and mosaic review already exist. Keep drivers and attended workflows separate from reusable offline analysis under flakefinder/analysis. The dated reports, scripts and [published evidence](../results/README.md) remain reproducible records. Learning examples and external archive, analysis, lab-data and hardware-reference roots are preserved.
- [WSe2 replay](../results/offline-mosaic-replay/README.md) recovered the known interior but also produced 41 persistent averaged RGB proposals on a cleared field at 8.5 mm. Exposure changed with iris. This inspected field cannot establish unseen recall. [Interior optics](../results/wse2-interior/README.md) still gives incorrect contrast signs after fitting. Keep the dated detector, fitted spectra and optical alternatives experimental.

## Replay findings

Use Python 3.14.2 with the project dependencies. Run `python -m flakefinder doctor` and `python -m pytest -q -rs` from the checkout. The development host lacked pythoncom. The system Python alias failed, so the installed interpreter was invoked directly. Baseline 9e0d788 with the existing local edits had 332 passes, one failure and two skips. The simulated viewer attempted to write the workstation ownership database. Giving that test a temporary database retained the reservation check. Final suite: 345 passes, two Tk skips (Tcl initialization), 41 subtests passed in both runs.

Run `python -m flakefinder.analysis.stack_replay "path/to/stack.json"` and repeat with `--stride 2`. Use the default 1 px grayscale LoG and five-point support. Each phase keeps all repeats at a target and fits measured Z separately by direction. A single ceiling sample triggers conservative review. This flag has no calibrated rejection threshold.

- Under lab-data/2026-12-16 use **/verified-mono*/0*/reference/stack.json (visits 01 and 03). WSe2 chip, 20x, 2.4 mm, 30 ms, gain 200, scene 80, ROI [928,512,1024,1024]. All four full directional sampled maxima were 3134.0 um. All four fits passed with clipping flagged. Of eight alternating subsets, two peaked at a boundary and six lacked support. Both actual 2.4 mm reference-fast returns also lacked support in each direction. The 8.5 mm reference-fast pair differed by 0.5 um in sampled maximum. No independent focus truth or verified pixel scale is assumed here.
- Under lab-data/2026-12-07 use **/cross-averaged*/stack.json and **/cross-fast*/stack.json. Both averaged directions peaked at the boundary. Both fast directions lacked five-point support. Rejected fits cannot supply trusted anchors.
- November 27 cross surface control, first 21 anchors frozen, all 12 new gap sites hidden. Raw heights, no datum adjustment. Absolute errors in um (median / maximum) were 4.544 / 12.093 for last height, 0.129 / 0.197 for global plane and 0.148 / 0.414 for eight nearest anchors. Neither fit fell back. This is a fixed spatial split across historical visits, without drift correction. It cannot establish PDMS warp, an interface choice, a safe focus interval or a skip rate.

```python
import json
from pathlib import Path
import numpy as np
from flakefinder.analysis.surface_replay import replay_visits

source = next(Path("../lab-data/2026-11-27").rglob("cross-surface-fill/surface_summary.json"))
points = json.loads(source.read_bytes())["points"]
assert len(points) == 33 and all(p["site"].startswith("interior_") for p in points[21:])
rows = replay_visits((p["x_mm"], p["y_mm"], p["focus_z_raw_um"], i < 21)
                     for i, p in enumerate(points))
for method in ("last", "global", "local"):
    print(method, np.percentile([abs(r["errors_um"][method]) for r in rows[21:]], [50, 100]))
```

## Remaining work in order

1. Confirm mounting, stage transform and independent interface references for one slide. Replay rejected fields and withheld rows. Record the distance to the nearest trusted anchor and require review for poorly supported extrapolation. Compare the existing robust and triangulated surface controls before adopting local fits.
2. Connect replay to one saved scan. Keep unassessed fields visible. Extract native candidate scoring and overlap merging from tools/lab/offline_mosaic_replay.py with coordinate and area equivalence tests. Separate the material, support, objective and measured camera profile from dated thresholds. Evaluate independent WSe2 locations and labelled hBN against matched blanks.
3. Differentiate the older rows-based journals from fixed-ROI stacks at import. Historical RGB fits and grayscale scoring use different scales and support rules. Preserve those distinctions. Keep the separate trusted-height CSV benchmark as a full-observation baseline. Use explicit reveal masks for skipped visits.
4. Keep plotting imports out of reusable code. NumPy, OpenCV, SciPy, image I/O, plotting and process monitoring have direct callers. Numba is optional. The hardware SDK, operating limits, viewer reconnection and autonomous motion remain outside this offline qualification.
