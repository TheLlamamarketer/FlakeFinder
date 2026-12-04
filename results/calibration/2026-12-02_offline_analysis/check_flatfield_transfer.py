"""Transfer the quiet-substrate flat field to a registered patch on the blue flake."""
import csv
import json
from pathlib import Path
import sys

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

out = Path(__file__).resolve().parent
archive = Path(sys.argv[1])
sys.path.insert(0, str(Path.cwd()))
from Nikon_test.calibration.images import read_image


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def patches(manifest, report, root, gain):
    # Choose the inside of a visibly blue region and nearby substrate in the first field.
    centers = np.array([[1365, 1085], [1260, 996]])
    positions = np.array(report["registration"]["positions_sensor_px"])
    rows, contact = [], []
    for site, quality, shift in zip(manifest["sites"], report["frame_quality"], positions-positions[0], strict=True):
        locations = np.rint(centers-shift).astype(int)
        pairs = []
        for x, y in locations:
            ys, xs = slice(y-12, y+12), slice(x-12, x+12)
            kept = [root/Path(site["images"][i]).with_suffix(".png") for i in quality["kept"]]
            pairs.append((ys, xs, gain[ys, xs]))
        frames = [read_image(path) for path in kept]
        rgb = [np.mean([frame[ys, xs] for frame in frames], axis=0) for ys, xs, _ in pairs]
        corrected = [patch * field[..., None] for patch, (_, _, field) in zip(rgb, pairs)]
        for label, (flake, background) in (("raw", rgb), ("corrected", corrected)):
            signal = flake.mean(axis=(0, 1))
            substrate = background.mean(axis=(0, 1))
            values = 100 * (signal/substrate - 1)
            raw_ratios = rgb[0][..., [0,2]] / rgb[0][..., 1,None]
            ratios = flake[..., [0,2]] / flake[..., 1,None]
            rows.append(dict(site=site["id"], processing=label, flake_sensor_x=locations[0,0],
                             flake_sensor_y=locations[0,1], flake_brightness_dn=signal.mean(),
                             dark_substrate_brightness_dn=substrate.mean(), contrast_r_pct=values[0],
                             contrast_g_pct=values[1], contrast_b_pct=values[2],
                             flake_r_g=np.median(ratios[...,0]), flake_b_g=np.median(ratios[...,1]),
                             maximum_pixel_ratio_change=np.max(np.abs(ratios-raw_ratios))))
        x, y = locations[0]
        crop = frames[0][y-110:y+45, x-125:x+45].copy()
        for px, py in locations:
            cv2.rectangle(crop, (px-x+113, py-y+98), (px-x+137, py-y+122), (255,255,255), 1)
        contact.append(crop)
    return rows, np.vstack([np.hstack(contact[i:i+5]) for i in range(0,25,5)])


root = archive/"dither20"/"blue-flake"
report = load(archive/"dither20-reviewed"/"flatfield-report.json")
gain = np.load(archive/"dither20-reverse-review"/"full-gain.npy", allow_pickle=False)
rows, contact = patches(load(root/"manifest.json"), report, root, gain)
with (out/"flatfield-flake-transfer.csv").open("w", newline="", encoding="utf-8") as file:
    writer = csv.DictWriter(file, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
cv2.imwrite(str(out/"flatfield-flake-registration.png"), cv2.cvtColor(contact,cv2.COLOR_RGB2BGR))
fig, axes = plt.subplots(2, 1, figsize=(9.5, 6), sharex=True, layout="constrained")
for label, style in (("raw", "--"), ("corrected", "-")):
    subset = [row for row in rows if row["processing"] == label]
    for key, name, color in (("flake_brightness_dn", "Flake", "#234f9a"),
                             ("dark_substrate_brightness_dn", "Substrate", "#876337")):
        values = np.array([row[key] for row in subset])
        axes[0].plot(100*(values/values[0]-1), style, label=f"{name}, {label}", color=color)
        print(label, name, np.ptp(values)/values.mean()*100)
    for channel, color in zip("rgb", ("#bd363c","#128354","#2457af")):
        values = [row[f"contrast_{channel}_pct"] for row in subset]
        axes[1].plot(values, style, color=color, label=f"{channel.upper()}, {label}")
        print(label,channel,np.mean(values),np.std(values),np.ptp(values))
for ax in axes:
    ax.legend(frameon=False, ncol=3, fontsize=8)
    ax.grid(alpha=.22)
axes[0].set_ylabel("Change vs first field (%)")
axes[1].set(xlabel="Dither visit index", ylabel="Flake vs substrate (%)")
fig.suptitle("20× flat-field transfer from quiet substrate to blue flake\n"
             "Same two registered patches across the sensor · float shared gain")
fig.savefig(out/"flatfield-flake-transfer.png", dpi=170)


