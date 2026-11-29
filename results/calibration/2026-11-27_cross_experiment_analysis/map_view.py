"""Check the Friday map against its acquisition records and render a slide figure."""

import argparse
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import colors
from matplotlib.collections import PolyCollection
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import numpy as np
from scipy.spatial import ConvexHull, Delaunay


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def cross_lattice(session, measured_xy):
    """Locate the mosaic's outer cross rows and columns in Tango XY."""
    candidates = read_json(session / "cross-footprint-check/candidates.json")
    selected = candidates["selection"]
    indices = np.array([r["lattice_ij"] for r in selected])
    positions = np.array([measured_xy[r["id"]] for r in selected])
    transform = np.linalg.lstsq(np.column_stack((indices, np.ones(len(indices)))), positions, rcond=None)[0]
    (left, top), (right, bottom) = candidates["extent_ij"]
    corners = np.array([(left, top), (right, top), (right, bottom), (left, bottom)])
    i, j = np.meshgrid(np.arange(left, right + 1), np.arange(top, bottom + 1))
    centers = np.column_stack((i.ravel(), j.ravel(), np.ones(i.size))) @ transform
    return np.column_stack((corners, np.ones(4))) @ transform, centers


def map_data(session):
    folder = session / "cross-surface-fill"
    with (folder / "focus_heights.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    summary = read_json(folder / "surface_summary.json")
    source_names = ["Earlier interior", "Corners and outer rows", "New gap measurements"]
    comparison = next(session.glob("sample_surface_*160825*/sparse_review*/comparison.json"))
    local = read_json(comparison)
    inputs = [{v["id"]: (v["xy_mm"], v["z_um"])
               for v in local["training"] + local["holdouts"]}]
    for run_folder in ("cross-footprint-check", "cross-surface-fill"):
        run = read_json(session / run_folder / "run.json")
        inputs.append({v["id"]: (v["measured_xy_mm"], v["focus_z_um"])
                       for v in run["sites"] if v["id"] in run["order"]})
    xy = np.array([[float(r["x_mm"]), float(r["y_mm"])] for r in rows])
    z = np.array([float(r["mapped_z_um"]) for r in rows])
    groups = np.array([source_names.index(r["source"]) for r in rows])
    raw_z = np.array([float(r["focus_z_raw_um"]) for r in rows])
    offsets = np.array([float(r["datum_offset_um"]) for r in rows])
    raw = [inputs[g][r["site"]] for r, g in zip(rows, groups, strict=True)]
    delta_xy_um = 1000*np.linalg.norm(xy-np.array([v[0] for v in raw]), axis=1)
    delta_z_um = raw_z-np.array([v[1] for v in raw])
    assert len(rows) == summary["qualified_points"] == sum(map(len, inputs)) == 33
    assert len({r["site"] for r in rows}) == len(rows)
    assert np.max(delta_xy_um) < 1e-6 and np.max(abs(delta_z_um)) < 1e-9
    np.testing.assert_allclose(raw_z+offsets, z, atol=1e-10, rtol=0)
    np.testing.assert_allclose([v["mapped_z_um"] for v in summary["points"]], z, atol=1e-10, rtol=0)
    origin = xy.mean(axis=0)
    design = np.column_stack([xy-origin, np.ones(len(xy))])
    fit = np.linalg.lstsq(design, z, rcond=None)[0]
    residual = z-design@fit
    np.testing.assert_allclose(residual, [float(r["plane_residual_um"]) for r in rows],
                               atol=1e-10, rtol=0)
    mesh = Delaunay(xy).simplices
    hull = ConvexHull(xy)
    outline = np.array(read_json(session / "chip-edge-focus/survey-5x/outline.json")["corners_xy_mm"])
    boundaries = ConvexHull(outline).equations
    assert np.all(boundaries[:, :2]@xy.T + boundaries[:, 2, None] < 0)
    return rows, xy, z, groups, raw_z, residual, mesh, hull, outline, fit


def figure(path, data):
    rows, xy, z, groups, _, residual, mesh, hull, outline, _ = data
    plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": "#172638",
                         "axes.labelcolor": "#172638", "axes.titlecolor": "#172638",
                         "xtick.color": "#344861", "ytick.color": "#344861",
                         "pdf.fonttype": 42})
    fig = plt.figure(figsize=(12.8, 7.2), facecolor="#ffffff")
    fig.text(.065, .936, "50× focus height across the cross pattern", fontsize=25, weight="bold")
    fig.text(.065, .889, f"27 November 2026  /  Nikon DS-Fi3  /  {len(rows)} measured crosses",
             fontsize=12, color="#475d73")
    ax = fig.add_axes([.025, .145, .51, .69], projection="3d", computed_zorder=False)
    top = fig.add_axes([.603, .24, .337, .512])
    group_colors = ["#ffbf68", "#ffffff", "#3de0c8"]
    markers = ["s", "D", "o"]
    labels = ["Earlier interior (13)", "Outer crosses (8)", "Gap measurements (12)"]
    surface = ax.plot_trisurf(*xy.T, z, triangles=mesh, cmap="viridis", vmin=616, vmax=637,
                              edgecolor="#dbe7eb", linewidth=.40, alpha=.87, shade=False, zorder=2)
    for i, (color, marker) in enumerate(zip(group_colors, markers, strict=True)):
        mask = groups == i
        ax.scatter(*xy[mask].T, z[mask], marker=marker, c=color, edgecolor="#172638",
                   s=29, linewidth=.55, depthshade=False, zorder=4)
    ax.set(xlabel="Tango X (mm)", ylabel="Tango Y (mm)", zlabel="Focus Z (µm)",
           xlim=(39, 47.8), ylim=(20.8, 29.6), zlim=(614, 639))
    ax.view_init(elev=27, azim=-53)
    ax.set_box_aspect((1, 1, .65), zoom=.91)
    ax.tick_params(labelsize=8, pad=0)
    for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
        axis.pane.set_facecolor("#f6fafc")
        axis.pane.set_edgecolor("#e5ebef")
        axis._axinfo["grid"]["color"] = "#e0e7eb"
    cb = fig.colorbar(surface, cax=fig.add_axes([.17, .158, .23, .017]), orientation="horizontal")
    cb.set_ticks([616, 620, 625, 630, 635, 637])
    cb.set_label("Focus Z (µm)", fontsize=8, labelpad=1)
    cb.ax.tick_params(labelsize=7, length=2)
    fig.text(.075, .80, "Focus height", fontsize=15, weight="bold")
    fig.text(.075, .774, "Linear interpolation inside the measured footprint · Z exaggerated",
             fontsize=9, color="#475d73")
    fig.text(.602, .80, "Departures from the plane", fontsize=15, weight="bold")
    fig.text(.602, .774, "Top view · color shows measured focus minus the fitted plane",
             fontsize=9, color="#475d73")
    top.set(xlabel="Tango X (mm)", ylabel="Tango Y (mm)", aspect="equal",
            xlim=(36.5, 50.5), ylim=(17.6, 31.8))
    outline_loop = np.r_[outline, outline[:1]]
    top.plot(*outline_loop.T, color="#52677d", lw=1.2, ls=(0, (5, 3)))
    top.add_collection(PolyCollection([xy[hull.vertices]], facecolor="#e8f3f5",
                                      edgecolor="#63838b", linewidth=1))
    for i, marker in enumerate(markers):
        mask = groups == i
        dots = top.scatter(*xy[mask].T, c=residual[mask], marker=marker,
                           cmap="RdBu_r", norm=colors.TwoSlopeNorm(0, -.4, .4),
                           s=37, edgecolors="#213449", linewidths=.5, zorder=3)
    cb = fig.colorbar(dots, cax=fig.add_axes([.665, .161, .22, .017]), orientation="horizontal")
    cb.set_label("Residual (µm)", fontsize=8, labelpad=1)
    cb.ax.tick_params(labelsize=7, length=2)
    top.set_axisbelow(True)
    top.grid(color="#e5edf1", linewidth=.7)
    top.tick_params(labelsize=8)
    for spine in top.spines.values():
        spine.set_color("#d4dfe6")
    legend = [Line2D([], [], marker=m, linestyle="", markerfacecolor="white",
                     markeredgecolor="#172638", label=s, markersize=5)
              for m, s in zip(markers, labels, strict=True)]
    legend.extend([Patch(facecolor="#e8f3f5", edgecolor="#63838b", label="Measured footprint"),
                   Line2D([], [], color="#52677d", ls="--", label="5× physical chip outline")])
    fig.legend(handles=legend, loc="lower center", bbox_to_anchor=(.5, .045),
               frameon=False, ncol=5, fontsize=8)
    rms = np.sqrt(np.mean(residual**2))
    fig.text(.5, .037, f"{np.ptp(z):.2f} µm focus span  ·  {rms:.3f} µm plane RMS  ·  "
             f"{hull.volume:.1f} mm² measured footprint",
             ha="center", fontsize=8.5, color="#475d73")
    fig.savefig(path.with_suffix(".pdf"))
    fig.savefig(path.with_suffix(".png"), dpi=200)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path)
    args = parser.parse_args()
    out = Path(__file__).parent
    data = map_data(args.session)
    rows, xy, z, groups, raw_z, residual, mesh, hull, outline, fit = data
    payload = {
        "points": [[r["site"], *p, height, raw, err, int(g)]
                   for r, p, height, raw, err, g in zip(rows, xy, z, raw_z, residual, groups, strict=True)],
        "triangles": mesh.tolist(), "hull": hull.vertices.tolist(), "outline": outline.tolist(),
    }
    html = out / "focus-map-3d.html"
    content = html.read_text(encoding="utf-8")
    start = '<script type="application/json" id="friday-focus-data">'
    a, rest = content.split(start, 1)
    _, b = rest.split("</script>", 1)
    html.write_text(a+start+json.dumps(payload, separators=(",", ":"))+"</script>"+b, encoding="utf-8")
    figure(out / "focus-map-presentation", data)
    print(f"Verified {len(z)} raw records; {len(mesh)} triangles; "
          f"{hull.volume:.3f} mm² cross hull; {ConvexHull(outline).volume:.3f} mm² outline; "
          f"Z span {np.ptp(z):.6f} µm; residual RMS {np.sqrt(np.mean(residual**2)):.6f} µm; "
          f"slope {fit[0]:.6f}, {fit[1]:.6f} µm/mm.")


if __name__ == "__main__":
    main()
