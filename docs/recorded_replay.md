# Offline microscope replay

Run from the checkout with the local history alongside it. These examples use recorded data on Hematite. Point the commands at the corresponding journal if your archive root differs.

```powershell
$layer = "../lab-data/2026-12-16/Layers and aperture/layers/verified-mono-20261216-124602/01-aperture-2.4-cbb49e64"
python -m flakefinder replay "$layer/reference/stack.json" --focus
python -m flakefinder replay "$layer/samples/frames.json" --frame 0
python -m flakefinder replay "$layer/high-snr/frames.jsonl" --verify
python -m flakefinder replay "../lab-data/2026-12-04/Studies/Linear and darkfield qualification/final-raster-20x/background-png/run.json" --verify
python -m flakefinder replay "../lab-data/2026-11-30/Studies/cross-A/stack-speed50-stationary/stack.json" --verify
python -m flakefinder replay "../lab-data/2026-12-07/Studies/flake-0002-183225/50x-BF/focus/stack.json" --frame 0
```

## Archive checks

- December 16 at 20×, 2.4 mm. All 68 saved ROIs decoded. The existing LoG analysis found the same sampled maximum at 3134.0 µm in both directions. Both sweeps flagged clipping review. The separate five full frames and 55 burst entries decoded. The burst ledger alone lacks position readbacks.
- December 4 at 20×. All 12 planned sites had tiles, each with two readable frames. The event journal contains 41 events including centering. The first commanded XY was (50.0695136, 26.0406143) mm and its recorded position was (50.0695, 26.0406) mm.
- November 30 at 50×. All 46 saved ROIs decoded. The journal reports access denied while writing the manifest. December 7 at 50× stopped before motion when streaming was unavailable. Frame 0 is unavailable. Both failed acquisitions return a nonzero command status.

## Reusing the measurements

```python
from flakefinder.replay import Recording
from flakefinder.imaging.focus import score

run = Recording("stack.json")
for capture in run.replay():
    frame = capture.exposure
    if capture.unavailable:
        print(frame.index, capture.unavailable)
        continue
    print(frame.index, frame.z_um, frame.timing, score(capture.pixels))
```

Use --list with --xy-mm X Y, --z-um Z, --tile ID or --objective 20 for exact matches. Use --frame N to disambiguate visits. Indices count journal entries from zero, including unsaved entries. Use --verify to decode matching files. The default summary reads metadata only. --focus runs the existing whole-stack analysis on compatible fixed-ROI manifests.

Recording.capture(index, **pose) reads one saved image. Recording.select returns every matching exposure. The original journal, tile plan, per-entry record, camera metadata and optional run events are available through document, recipe, Exposure.record, Exposure.metadata and events. Tile timing and pose apply to the group. Retain the original frame number and timing fields when aligning them with events. No wall-clock delays are introduced.

Replay exposes stored RGB or grayscale arrays to the same image analysis functions used during acquisition. A saved ROI covers only its original crop. Use actual tile readbacks for stage matching and the plan for coverage. Rejected frames with event records alone have no replayable pixels. Historical raster files require a tile journal for stage queries. A stitched overview alone cannot recover the source exposures.

