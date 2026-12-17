"""Export the December 17 supervisor briefing as a PDF and slide PNGs."""
import argparse
import csv
from pathlib import Path
import re

from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.image import imread
from matplotlib.patches import Patch

from flakefinder.analysis.layer_profiles import LAYER_COLORS
from flakefinder.analysis.report import pyplot


ROOT = Path(__file__).resolve().parents[2]/"results"
INK = "#162437"
MUTED = "#546475"


def rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def layout(title, note):
    fig = pyplot().figure(figsize=(13.33, 7.5), facecolor="white")
    fig.text(.07, .89, title, size=28, weight="bold", color=INK)
    fig.text(.07, .075, note, size=13, color=MUTED)
    return fig


def picture(fig, path, bounds):
    ax = fig.add_axes(bounds)
    ax.imshow(imread(path))
    ax.set_axis_off()


def legend(fig, layers, *, unknown=True):
    keys = [Patch(color=LAYER_COLORS[layer], label=f"{layer}L") for layer in layers]
    if unknown:
        keys.append(Patch(color="#515760", label="Unknown"))
    fig.legend(handles=keys, loc="lower center", bbox_to_anchor=(.5, .15), ncol=len(keys),
               frameon=False, fontsize=12)


def annotated(base):
    fig = layout("WSe₂ thickness classification", "One chip  ·  20× optical reference  ·  Separate verified 1L field for validation")
    picture(fig, base/"fit/annotated-reference.png", [.07, .23, .86, .59])
    legend(fig, [1, 2, 5])
    return fig


def aperture(source):
    fig = layout("Intermediate apertures retain thin-layer contrast",
                 "Five native frames per stop  ·  Annotated 20× training field  ·  Exposure and focus vary")
    ax = fig.add_axes([.13, .22, .76, .58])
    data = rows(source/"session-aperture.csv")
    for label in [1, 2]:
        stops = {}
        for row in data:
            if int(row["layer"]) == label:
                stops.setdefault(float(row["iris_mm"]), float(row["contrast_rgb_pct"].split(",")[0][1:]))
        ax.plot(*zip(*sorted(stops.items())), "o-", color=LAYER_COLORS[label], lw=2.3, label=f"{label}L")
    ax.axhline(0, color="#a8b7c5", lw=1)
    ax.axvspan(2.4, 3.2, color="#ebf2fa", zorder=-1)
    ax.set(xlabel="Iris (mm)", ylabel="Red contrast relative to local oxide (%)",
           xticks=[1.6, 2.0, 2.4, 2.8, 3.2, 6.0])
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False)
    return fig


def independent(base):
    fig = layout("Oxide recovery trades off against 1L recall",
                 "2.4 mm / 20× / separate field  ·  1,296 labeled 1L pixels and 2,500 labeled oxide pixels")
    picture(fig, base/"holdout-24.png", [.055, .39, .87, .43])
    fig.text(.09, .31, "Frozen December 15 profile", size=14, color=INK, weight="bold")
    fig.text(.09, .25, "95.7% 1L  ·  0.0% oxide", size=17, color=INK)
    fig.text(.55, .31, "Experimental correction shown above", size=14, color=INK, weight="bold")
    fig.text(.55, .25, "32.1% 1L  ·  97.8% oxide", size=17, color=INK)
    legend(fig, [1, 2])
    return fig


def spectral(source, runs):
    note = ("Dec 16 provisional A/B  ·  Oxide mismatch and drift remain under review"
            if not runs else "Dec 16 provisional A/B and supplied Dec 17 runs  ·  Open markers indicate quality review")
    fig = layout("Narrowband contrast by physical filter", note)
    ax = fig.add_axes([.13, .24, .76, .56])
    channels = {460:"B", 500:"G", 560:"G", 580:"R", 620:"R"}
    archived = [r for r in rows(source/"session-spectra.csv")
                if r["physical_nm"] and int(r["physical_nm"]) in channels
                and r["channel"] == channels[int(r["physical_nm"])]]
    provisional = {"A": "#007d82", "B": "#995500"}
    for name, color in provisional.items():
        ax.scatter([int(r["physical_nm"]) for r in archived], [float(r[f"{name}_pct"]) for r in archived],
                   label=f"{name} · provisional", s=65, facecolors="none", edgecolors=color, linewidths=1.7)
    for run in runs:
        by_band = {}
        for row in rows(run/"band-summary.csv"):
            band = re.fullmatch(r"(\d+)nm", row["band"])
            if band and row.get("substrate_rate_dn_per_ms"):
                by_band.setdefault(int(band[1]), []).append(row)
        used = set()
        for wavelength, group in by_band.items():
            row = max(group, key=lambda r: float(r["substrate_rate_dn_per_ms"]))
            for key, value in row.items():
                if not value or not re.fullmatch(r"(A|B|[1-5]L)_pct", key):
                    continue
                name = key.removesuffix("_pct")
                text = f"{name} · Dec 17" + (" provisional" if name in provisional else "")
                color = provisional[name] if name in provisional else LAYER_COLORS[int(name[0])]
                ax.scatter(wavelength, float(value), marker="s", s=58,
                           facecolors=color if row["quality"] == "passes" else "none", edgecolors=color,
                           label=text if text not in used else None)
                used.add(text)
    ax.axhline(0, color="#a8b7c5", lw=1)
    ax.axvline(540, color="#d7e0e9", lw=1)
    ax.set(xlabel="Physical filter (nm)", ylabel="Selected-channel contrast (%)",
           xticks=[460, 500, 540, 560, 580, 620])
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="best", frameon=False, ncol=2 if runs else 1)
    return fig


def map_slide(base, mosaic):
    if mosaic:
        fig = layout("2.4 mm optical layer map", "450 × 450 µm target  ·  Candidate labels require independent confirmation")
    else:
        fig = layout("2.4 mm optical map demonstration",
                     "Archived single field  ·  December 16 mosaic pending  ·  Candidate labels are optical")
    picture(fig, mosaic or base/"single-field-map.png", [.08, .22, .84, .60])
    legend(fig, [1, 2, 5])
    return fig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--mosaic", type=Path)
    parser.add_argument("--spectrum", type=Path, action="append", default=[])
    args = parser.parse_args()
    base = ROOT/"2026-12-17"
    source = ROOT/"2026-12-16"
    args.out.mkdir(parents=True, exist_ok=True)
    figures = [
        ("annotated-reference", annotated(base)), ("aperture-contrast", aperture(source)),
        ("independent-monolayer", independent(base)), ("spectral-contrast", spectral(source, args.spectrum)),
        ("optical-map", map_slide(base, args.mosaic)),
    ]
    with PdfPages(args.out/"WSe2-supervisor-briefing.pdf", metadata={"Title": "WSe2 supervisor briefing, 17 December 2026"}) as pdf:
        for i, (name, fig) in enumerate(figures, 1):
            pdf.savefig(fig)
            fig.savefig(args.out/f"{i:02d}-{name}.png", dpi=180)
            pyplot().close(fig)


if __name__ == "__main__":
    main()
