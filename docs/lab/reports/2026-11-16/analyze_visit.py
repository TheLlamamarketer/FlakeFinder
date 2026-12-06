"""Reproduce the offline review of the 16 November 2026 camera visit.

Run from the repository root. Reads original evidence; writes only derived
files in results/calibration/review_2026-11-16. Never opens hardware.
"""

import csv
import hashlib
import json
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import numpy as np
import tifffile


ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "results/calibration"
if (SOURCE / "BENCHMARK_IMAGE_CLEANUP.json").exists():
    raise SystemExit("The original benchmark TIFFs were intentionally pruned after review. "
                     "Use the preserved derived_statistics.json, image_inventory.csv and "
                     "BENCHMARK_IMAGE_CLEANUP.json. This script will not overwrite historical findings from incomplete originals.")
OUT = SOURCE / "review_2026-11-16"
OUT.mkdir(parents=True, exist_ok=True)
VISITS = [SOURCE / "visit_01", SOURCE / "visit_02"]
SUITES = ["camera_tests", "camera_long", "camera_flush"]


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def stats(values):
    a = np.asarray(values, dtype=float)
    return {"n": len(a), "min": float(a.min()), "median": float(np.median(a)),
            "mean": float(a.mean()), "std": float(a.std()),
            "p95": float(np.percentile(a, 95)), "max": float(a.max())}


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


files = [p for visit in VISITS for p in visit.rglob("*") if p.is_file()]
storage = defaultdict(lambda: {"files": 0, "bytes": 0, "tiffs": 0})
for p in files:
    row = storage[p.parent.relative_to(SOURCE).as_posix()]
    row["files"] += 1
    row["bytes"] += p.stat().st_size
    row["tiffs"] += p.suffix.lower() in (".tif", ".tiff")
write_csv(OUT / "storage.csv", [{"directory": k, **v} for k, v in sorted(storage.items())])

phases = {}
rows_by_phase = {}
for p in sorted(SOURCE.joinpath("visit_02").rglob("frames.csv")):
    key = p.parent.relative_to(SOURCE / "visit_02").as_posix()
    with p.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    rows_by_phase[key] = rows
    result = {"recorded_frames": len(rows), "last_logged_elapsed_s": float(rows[-1]["elapsed_s"])}
    summary = p.with_name("summary.json")
    result["summary"] = read_json(summary) if summary.exists() else None
    failure = p.with_name("failure.json")
    result["failure"] = read_json(failure) if failure.exists() else None
    for field in ("get_decode_s", "delivery_interval_s", "processing_s", "write_s",
                  "roi_mean", "roi_std", "roi_tenengrad", "roi_saturated_fraction",
                  "roi_mean_abs_difference_reference", "roi_mean_abs_difference_previous"):
        values = [float(r[field]) for r in rows if r.get(field)]
        if values:
            result[field] = stats(values)
    saved = [float(r["write_s"]) for r in rows if r["saved_path"]]
    result["actual_saved_frames"] = len(saved)
    if saved:
        result["saved_writes_only_s"] = stats(saved)
    rss = np.array([float(r["rss_bytes"]) for r in rows]) / 1e6
    result["rss_MB"] = {"first": float(rss[0]), "last": float(rss[-1]), "peak": float(rss.max())}
    result["exposure_us_values"] = sorted({int(r["exposure_us"]) for r in rows})
    result["gain_values"] = sorted({int(r["gain"]) for r in rows})
    result["exposure_mode_values"] = sorted({int(r["exposure_mode"]) for r in rows})
    result["gap_counts"] = dict(Counter(int(r["gap_frames"]) for r in rows[1:]))
    result["skipped_counter_values"] = sum(int(r["gap_frames"]) for r in rows)
    # Use measured host intervals: no assumption about SDK timestamp units.
    intervals = sum(float(r["delivery_interval_s"]) for r in rows[1:])
    increments = len(rows) - 1 + result["skipped_counter_values"]
    result["counter_increments_per_host_second"] = increments / intervals
    result["fraction_counter_values_not_delivered"] = result["skipped_counter_values"] / increments
    result["sdk_timestamp_units_per_host_second"] = (
        int(rows[-1]["sdk_end_time64"]) - int(rows[0]["sdk_end_time64"])) / intervals
    if "roi_mean" in rows[0]:
        a = np.array([float(r["roi_mean"]) for r in rows])
        peak = int(a.argmax())
        result["brightest_row"] = rows[peak]
        result["first_and_last_rows"] = [rows[0], rows[-1]]
        result["brightness_CV_percent"] = 100 * a.std() / a.mean()
        scores = np.array([float(r["roi_tenengrad"]) for r in rows])
        result["sharpness_CV_percent"] = 100 * scores.std() / scores.mean()
        if result["failure"]:
            result["brightness_before_last_row"] = stats(a[:-1])
    phases[key] = result

image_rows = []
for p in sorted(p for p in files if p.suffix.lower() in (".tif", ".tiff")):
    with tifffile.TiffFile(p) as tif:
        page = tif.pages[0]
        a = page.asarray()
        meta = json.loads(page.description)
        image_rows.append({"path": p.relative_to(SOURCE).as_posix(), "bytes": p.stat().st_size,
                           "shape": str(a.shape), "dtype": str(a.dtype),
                           "pages": len(tif.pages), "compression": int(page.compression),
                           "photometric": int(page.photometric),
                           "frame_number": meta.get("frame_number"),
                           "sdk_end_time64": meta.get("sdk_end_time64"),
                           "exposure_us": meta.get("exposure_us"), "gain": meta.get("gain"),
                           "camera_type": bytes.fromhex(meta["sdk_image_info_hex"])[64],
                           "repeated_copy": meta.get("diagnostic_repeated_copy", False),
                           "pixels_sha256": hashlib.sha256(a.tobytes()).hexdigest()})
write_csv(OUT / "image_inventory.csv", image_rows)
digest_by_path = {r["path"]: r["pixels_sha256"] for r in image_rows}
copy_checks = {}
for suite in SUITES:
    reference = digest_by_path[f"visit_02/{suite}/reference.tif"]
    copy_checks[suite] = all(r["pixels_sha256"] == reference for r in image_rows
                             if r["path"].startswith(f"visit_02/{suite}/disk_"))
meta = read_json(SOURCE / "visit_02/first_frame/frame.json")
raw = (SOURCE / "visit_02/first_frame/frame.bin").read_bytes()
bgr = np.frombuffer(raw, np.uint8, count=meta["image_bytes"]).reshape(meta["height"], meta["width"], 3)
saved = tifffile.imread(SOURCE / "visit_02/first_frame/frame.tif")
raw_check = bool(np.array_equal(bgr[..., ::-1], saved))
raw_info_check = raw[meta["image_bytes"]:meta["image_bytes"] + 256].hex() == meta["sdk_image_info_hex"]

# Representative images are displayed without contrast stretching. The box is
# the 256 x 256 central region used by the recorded stability test.
examples = [SOURCE / "visit_02/first_frame/frame.tif"]
for suite in SUITES:
    examples.append(SOURCE / f"visit_02/{suite}/reference.tif")
    candidates = sorted((SOURCE / f"visit_02/{suite}/stability").glob("*.tif"))
    examples += [candidates[0], candidates[-1]]
fig, axes = plt.subplots(4, 3, figsize=(14, 13))
for ax, p in zip(axes.flat, examples):
    a = tifffile.imread(p)
    ax.imshow(a[::4, ::4], extent=(0, a.shape[1], a.shape[0], 0))
    ax.add_patch(Rectangle((a.shape[1]/2-128, a.shape[0]/2-128), 256, 256,
                           edgecolor="cyan", facecolor="none", linewidth=1))
    ax.set_title(p.relative_to(SOURCE / "visit_02").as_posix(), fontsize=9)
    ax.axis("off")
for ax in list(axes.flat)[len(examples):]:
    ax.axis("off")
fig.suptitle("Recorded camera images (subsampled previews; cyan = stability ROI)")
fig.tight_layout()
fig.savefig(OUT / "image_overview.png", dpi=130)
plt.close(fig)

fig, axes = plt.subplots(2, 2, figsize=(13, 9))
names = ["stream", "save_selected", "save_all", "fresh_latency"]
x = np.arange(len(names))
for j, suite in enumerate(SUITES):
    values = [phases[f"{suite}/{name}"]["summary"]["delivered_fps"] for name in names]
    axes[0, 0].bar(x + (j - 1)*0.25, values, width=0.25, label=suite)
    rows = rows_by_phase[f"{suite}/stability"]
    t = [float(r["elapsed_s"]) for r in rows]
    axes[0, 1].plot(t, [float(r["roi_mean"]) for r in rows], label=suite)
    axes[1, 0].plot(t, [float(r["roi_tenengrad"]) for r in rows], label=suite)
    rows = rows_by_phase[f"{suite}/stream"]
    axes[1, 1].plot([float(r["elapsed_s"]) for r in rows],
                    [float(r["rss_bytes"])/1e6 for r in rows], label=suite)
axes[0, 0].set(xticks=x, xticklabels=names, ylabel="Delivered images/s", title="Saving is synchronous")
axes[0, 1].set(xlabel="Elapsed seconds", ylabel="Mean gray value (0-255)", title="Central ROI brightness")
axes[1, 0].set(xlabel="Elapsed seconds", ylabel="Tenengrad score", title="Central ROI sharpness proxy")
axes[1, 1].set(xlabel="Elapsed seconds", ylabel="Process resident RAM (MB)", title="Streaming memory")
for ax in axes.flat:
    ax.legend(fontsize=8)
    ax.grid(alpha=0.2)
fig.tight_layout()
fig.savefig(OUT / "measurements.png", dpi=150)
plt.close(fig)

extensions = defaultdict(lambda: {"files": 0, "bytes": 0})
for p in files:
    extensions[p.suffix.lower()]["files"] += 1
    extensions[p.suffix.lower()]["bytes"] += p.stat().st_size
evidence = {"source": "visit_01 and visit_02 only; original evidence unchanged",
            "total_bytes": sum(p.stat().st_size for p in files), "extensions": dict(extensions),
            "tiffs_read_successfully": len(image_rows),
            "distinct_pixel_arrays": len({r["pixels_sha256"] for r in image_rows}),
            "raw_BGR_to_saved_RGB_identical": raw_check, "raw_metadata_matches_json": raw_info_check,
            "all_disk_copies_match_reference": copy_checks, "phases": phases}
provenance = {}
for visit in VISITS:
    recorded = read_json(visit / "camera_tests/environment.json")["source_and_default_dll_sha256"]
    comparison = {}
    for name, digest in recorded.items():
        current = (ROOT / "flakefinder" / name).read_bytes()
        if hashlib.sha256(current).hexdigest() == digest:
            comparison[name] = "exact bytes match"
        elif name.endswith(".py") and hashlib.sha256(
                current.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")).hexdigest() == digest:
            comparison[name] = "text matches; laboratory copy used CRLF"
        else:
            comparison[name] = "CONTENT MISMATCH; working source must be recovered"
    provenance[visit.name] = comparison
evidence["source_provenance"] = provenance
(OUT / "derived_statistics.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
print(json.dumps({k: v for k, v in evidence.items() if k not in ("phases", "source_provenance")}, indent=2))
print(f"Derived output: {OUT}")

# A compact review package; no deletion, image recompression or original-data
# modifications. Full TIFFs/raw frames remain in their original visit folders.
selected = [p for p in files if p.suffix.lower() in (".txt", ".json", ".csv", ".md", ".png", ".log")]
selected += [p for p in OUT.iterdir() if p.is_file()]
selected += [Path(__file__), Path(__file__).with_name("RESULTS.md")]
archive_path = SOURCE / "visit_02_review_reports.zip"
inventory = []
with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_STORED) as archive:
    for path in sorted(selected):
        name = path.relative_to(ROOT).as_posix()
        data = path.read_bytes()
        archive.writestr(name, data)
        inventory.append({"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    archive.writestr("BUNDLE_INVENTORY.json", json.dumps({"original_TIFF_and_raw_included": False,
                                                        "files": inventory}, indent=2))
print(f"Review archive: {archive_path} ({archive_path.stat().st_size / 1e6:.2f} MB)")
