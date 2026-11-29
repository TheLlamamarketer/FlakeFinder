"""Render the channel-resolved profiles, width curves and plane comparison."""

import numpy as np
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.lines import Line2D
from scipy.special import ndtr

from compare import ROOT, physical
from measure import CHANNELS, ESTIMATORS, PRIMARY
from analyze import plt


COLORS = {"forward": "#245b95", "reverse": "#ac502f"}
INK = "#182d40"


def panels(series, site, channel, fit_lookup, groups, profiles, axes):
    profile_panel, *curve_panels = axes
    for j, method in enumerate(ESTIMATORS):
        ax = curve_panels[j]
        for direction, color in COLORS.items():
            head = series, site, channel, PRIMARY, method, direction
            rows = groups[head]
            width = np.array([r["width_px"] for r in rows])
            z = np.array([r["z_um"]-r["manual_z_um"] for r in rows])
            ax.plot(z, width, ".", color=color, ms=3.5)
            row = rows[0]
            for model, style in (("Physical", "-"), ("Local quadratic", "--")):
                fit = fit_lookup[(*head, model)]
                if fit["accepted"]:
                    xp = np.linspace(fit["fit_min_z_um"], fit["fit_max_z_um"], 100)
                    if model == "Physical":
                        y = physical(xp, fit["b0_px"], fit["k_px2_per_um2"], fit["z0_um"])
                    else:
                        y = fit["b0_px"] + fit["quadratic_per_um2"]*(xp-fit["z0_um"])**2
                    ax.plot(xp-row["manual_z_um"], y, style, color=color, lw=1.15)
            if j == 0 and direction == "forward":
                sample = [rows[0], min(rows, key=lambda r: abs(r["z_um"]-r["manual_z_um"])), rows[-1]]
                for sample_row, hue in zip(sample, ("#a43754", "#202b39", "#3c846f"), strict=True):
                    x, dn, _ = profiles[sample_row["profile_key"]]
                    profile_panel.plot(x, dn, color=hue, lw=1.05)
                seed = sample[1]
                if np.isfinite(seed["width_px"]):
                    x, raw, normalized = profiles[seed["profile_key"]]
                    p = seed["parameters"]
                    scaled = p[0] + p[1]*x + p[2]*ndtr((x-p[3])/p[4])
                    conversion = np.polyfit(normalized, raw, 1)
                    profile_panel.plot(x, np.polyval(conversion, scaled), "--", lw=.9, color="#747d88")
        ax.set_xlim(z[0]-.08, z[-1]+.08)
        if not ax.has_data() or not any(np.any(np.isfinite(l.get_ydata())) for l in ax.lines):
            ax.text(.5, .5, "Insufficient usable widths", transform=ax.transAxes, ha="center", va="center",
                    fontsize=7, color="#5f6c7a")
            ax.set_yticks([])
        ax.grid(lw=.45, alpha=.35)
    profile_panel.grid(lw=.45, alpha=.35)
    profile_panel.set_ylabel(f"{channel}\nIntensity (DN)", fontsize=8)


def evidence_pdf(root, rows, fits, groups):
    lookup = {tuple(r[k] for k in ("series", "site", "channel", "window_half_px", "estimator", "direction", "model")): r
              for r in fits}
    stacks = list(dict.fromkeys((r["series"], r["site"]) for r in rows))
    with np.load(root / "aligned_edge_profiles.npz") as profiles, PdfPages(root / "edge-profiles-and-blur-curves.pdf") as pdf:
        for series, site in stacks:
            fig, axes = plt.subplots(4, 4, figsize=(13.4, 8.8))
            fig.subplots_adjust(left=.073, right=.977, top=.87, bottom=.115, hspace=.39, wspace=.34)
            label = "First stack" if series == "stacks" else "Wider recheck"
            fig.suptitle(f"{site.replace('_',' ').title()}  /  {label}", x=.074, ha="left", fontsize=21, weight="bold", color=INK)
            fig.text(.075, .905, "Primary profile window ±22 px  ·  Steps measured in the original Nikon RGB pairs", fontsize=10, color=INK)
            for idx, channel in enumerate(CHANNELS):
                panels(series, site, channel, lookup, groups, profiles, axes[idx])
            for ax, title in zip(axes[0], ("Aligned edge profiles", "Error-function width", "Gaussian derivative width", "Interpolated 20–80% width"), strict=True):
                ax.set_title(title, loc="left", fontsize=9, weight="bold")
            for ax in axes.flat:
                ax.tick_params(labelsize=7)
            axes[-1, 0].set_xlabel("Perpendicular distance (px)", fontsize=8)
            for ax in axes[-1, 1:]:
                ax.set_xlabel("Z relative to manual setting (µm)", fontsize=8)
            for ax in axes[:, 1]:
                ax.set_ylabel("Width (px)", fontsize=8)
            legend = [Line2D([], [], color="#a43754", label="Low Z profile"),
                      Line2D([], [], color="#202b39", label="Manual Z profile"),
                      Line2D([], [], color="#3c846f", label="High Z profile"),
                      Line2D([], [], color="#747d88", ls="--", label="Erf at manual Z")]
            legend += [Line2D([], [], color=c, marker=".", ls="none", label=d.title()) for d, c in COLORS.items()]
            legend += [Line2D([], [], color=INK, label="Physical"),
                       Line2D([], [], color=INK, ls="--", label="Local quadratic")]
            fig.legend(handles=legend, frameon=False, loc="lower center", bbox_to_anchor=(.5, .02), ncols=8, fontsize=8)
            pdf.savefig(fig)
            if (series, site) == ("stacks-retry", "bottom_2"):
                fig.savefig(root / "wider-recheck-example.png", dpi=150)
            plt.close(fig)


def overview(root, payload):
    primary_window = [r for r in payload["plane_results"] if r["window_half_px"] == PRIMARY and r["direction"] == "forward"]
    fig, (ax, bars) = plt.subplots(1, 2, figsize=(13.2, 6.3), gridspec_kw={"width_ratios": (1.08, 1)}, layout="constrained")
    fig.suptitle("Direct edge width and 50× focus transfer", fontsize=21, fontweight="bold", color=INK)
    width = .19
    colors = ("#447aa9", "#57a28b", "#d58d57", "#926c99")
    labels = [f"{m}\n{model}" for model in ("Physical", "Quadratic") for m in ESTIMATORS]
    for i, (chan, color) in enumerate(zip(CHANNELS, colors, strict=True)):
        channel = [r for r in primary_window if r["channel"] == chan]
        for index, key in enumerate([(m, model) for model in ("Physical", "Local quadratic") for m in ESTIMATORS]):
            row = next(r for r in channel if (r["estimator"], r["model"]) == key)
            ax.bar(index+(i-1.5)*width, row["fit_sites"], width, color=color, label=chan if index == 0 else None)
    ax.set(xticks=np.arange(6), xticklabels=labels, ylim=(0, 13), ylabel="Qualified physical edge sites",
           title="Increasing Z at the ±22 px profile window")
    ax.set_yticks(range(0, 13, 2))
    ax.axhline(12, ls="--", lw=1, color="#7f8b98")
    ax.legend(frameon=False, ncols=4, loc="upper left", fontsize=8)
    ax.tick_params(labelsize=8)

    scored = [r for r in primary_window if "metrics" in r and r["model"] == "Physical"]
    scored.sort(key=lambda r: (-r["fit_sites"], CHANNELS.index(r["channel"]), ESTIMATORS.index(r["estimator"])))
    qualified = [r for r in payload["plane_results"] if r["window_half_px"] == PRIMARY and r["fit_sites"] == 12]
    shown = qualified + scored[:3]
    items = [(f"{r['channel']} {r['estimator']} · {'up' if r['direction'] == 'forward' else 'down'}"
              f"\n{r['model']} ({r['fit_sites']} sites)", r["metrics"]["All 33"]) for r in shown]
    items.extend((name.split(" · ")[0], v["metrics"]["All 33"]) for name, v in payload["baselines"].items())
    pos = np.arange(len(items))
    bars.barh(pos+.16, [s["rmse"] for _, s in items], .3, color="#406f9b", label="RMS error")
    bars.barh(pos-.16, [s["residual_rms_after_mean_offset_um"] for _, s in items], .3,
              color="#7ebda9", label="RMS after mean offset removal")
    bars.set(yticks=pos, yticklabels=[name for name, _ in items], xlabel="Z error (µm)",
             title="Plane errors on the same 33 crosses")
    bars.invert_yaxis()
    bars.legend(frameon=False, loc="lower right", fontsize=8)
    bars.grid(axis="x", lw=.5, alpha=.3)
    fig.savefig(root / "direct-edge-width-summary.png", dpi=170)
    plt.close(fig)


def render(rows, fits, groups, payload):
    evidence_pdf(ROOT, rows, fits, groups)
    overview(ROOT, payload)
