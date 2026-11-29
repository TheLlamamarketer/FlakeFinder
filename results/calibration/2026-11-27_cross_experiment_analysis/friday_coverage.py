"""Plot Friday's cross focus surface with supplementary focus and edge observations."""

import argparse
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.cm import ScalarMappable
from matplotlib.colors import Normalize, TwoSlopeNorm
from matplotlib.lines import Line2D
import numpy as np

from map_view import cross_lattice, map_data, read_json


def coverage(session, output):
    rows, xy, z, _, _, _, triangles, hull, outline, fit = map_data(session)
    origin = xy.mean(axis=0)
    corner_xy, _ = cross_lattice(session, {r["site"]: point for r, point in zip(rows, xy, strict=True)})

    first, recovered = sorted(session.glob("sample_surface_*/run.json"))
    comparison = read_json(next(recovered.parent.glob("sparse_review*/comparison.json")))
    ref_rows = comparison["references"]
    center = np.median([[*r["xy_mm"], r["z_um"]] for r in ref_rows], axis=0)
    # The five center visits and the thirteen mapped interior crosses were
    # acquired in the same run and use the same correction.
    center[2] += float(rows[0]["datum_offset_um"])
    revisits = read_json(session / "revisit-7x7/run.json")["sites"]
    revisit_xy = np.array([r["cross_xy_um"] for r in revisits])/1000
    revisit_z = np.array([r["height_um"] for r in revisits])
    supplement_xy = np.vstack((center[:2], revisit_xy))
    supplement_z = np.r_[center[2], revisit_z]

    with (output / "physical_edge_fits.csv").open(newline="", encoding="utf-8") as f:
        replay = list(csv.DictReader(f))
    edge_field = "forward_gray LoG 1_z_um"
    edge_by_site = {}
    for row in replay:
        if row[edge_field]:
            edge_by_site.setdefault(row["site"], row)
    assert len(edge_by_site) == 12
    edge_xy = np.array([[float(r["x_mm"]), float(r["y_mm"])] for r in edge_by_site.values()])
    edge_z = np.array([float(r[edge_field]) for r in edge_by_site.values()])
    manual = read_json(session / "chip-edge-focus/manual-outline-and-plane.json")["edge_sites"]
    manual_xyz = np.array([r["pose_xyz"] for r in manual])
    strict = read_json(session / "chip-edge-focus/edge_plane.json")["edges"]
    strict_names = {r["site"] for r in strict}

    # Check successful sites and repeat positions against the inferred corner XY.
    repeat_runs = [read_json(session / p / "run.json")
                   for p in ("cross-map-repeat", "cross-footprint-check", "cross-surface-fill")]
    repeat_xy = [r["measured_xy_mm"] for v in repeat_runs for r in v["sites"]
                 if "measured_xy_mm" in r]
    recorded_xy = np.vstack((xy, supplement_xy, repeat_xy))
    distance = np.linalg.norm(corner_xy[:, None, :] - recorded_xy[None, :, :], axis=2)
    nearest = distance.min(axis=1)
    assert np.all(nearest > .1)
    assert len(read_json(first)["visits"]) == 18

    def prediction(positions):
        return (positions-origin)@fit[:2] + fit[2]

    def rms(values):
        return np.sqrt(np.mean(np.square(values)))

    edge_residual = edge_z-prediction(edge_xy)
    manual_residual = manual_xyz[:, 2]-prediction(manual_xyz[:, :2])
    strict_xy = np.array([r["xy_mm"] for r in strict])
    strict_z = np.array([r["z_um"] for r in strict])
    strict_residual = strict_z-prediction(strict_xy)
    print("Nearest verified 50× cross to each lattice corner (µm):", np.round(nearest*1000, 1))
    print("Additional point distances to primary mapped crosses (µm):",
          np.round(1000*np.linalg.norm(supplement_xy[:, None]-xy[None, :], axis=2).min(axis=1), 1))
    print("Supplementary differences from cross plane (µm):", np.round(supplement_z-prediction(supplement_xy), 3))
    for name, values in (("manual", manual_residual), ("strict", strict_residual), ("replay", edge_residual)):
        print(f"{name} edge difference from extrapolated cross plane: n={len(values)}, "
              f"RMS={rms(values):.3f} µm, max absolute={max(abs(values)):.3f} µm")

    fig = plt.figure(figsize=(13.4, 7.7), facecolor="white")
    fig.text(.055,.929,"Friday 50× focus coverage",fontsize=27,weight="bold",color="#172638")
    fig.text(.055,.880,"27 November 2026  /  36 distinct cross sites  /  12 physical edge sites",
             fontsize=12,color="#475d73")
    fig.text(.065,.803,"Focus heights",fontsize=15,weight="bold",color="#172638")
    fig.text(.065,.769,"Mesh interpolates the original 33 crosses · Z exaggerated",fontsize=10,color="#475d73")
    fig.text(.611,.803,"Departure from the cross plane",fontsize=15,weight="bold",color="#172638")
    fig.text(.611,.769,"Positive values are above the plane · open squares have no Z",fontsize=10,color="#475d73")
    ax = fig.add_axes([.027,.17,.52,.58],projection="3d",computed_zorder=False)
    top = fig.add_axes([.605,.218,.33,.536])
    heights = np.r_[z,supplement_z,edge_z]
    hnorm = Normalize(np.floor(heights.min()),np.ceil(heights.max()))
    rnorm = TwoSlopeNorm(0,-.8,.8)
    surf = ax.plot_trisurf(*xy.T,z,triangles=triangles,cmap="viridis",norm=hnorm,
                           edgecolor="#dce9ed",linewidth=.42,shade=False,alpha=.89,zorder=2)
    ax.set(xlabel="Tango X (mm)",ylabel="Tango Y (mm)",zlabel="Focus Z (µm)",
           xlim=(36.7,50.2),ylim=(17.7,31.8),zlim=(607,646))
    ax.view_init(27,-51)
    ax.set_box_aspect((13.5,14.1,7.7),zoom=.91)
    ax.tick_params(labelsize=8,pad=0)
    for axis in (ax.xaxis,ax.yaxis,ax.zaxis):
        axis.pane.set_facecolor("#f6fafc")
        axis._axinfo["grid"]["color"]="#e0e7eb"

    outline_loop = np.r_[outline,outline[:1]]
    top.plot(*outline_loop.T,c="#52677d",lw=1.3,ls="--")
    top.fill(*xy[hull.vertices].T,facecolor="#e2f1f4",edgecolor="#578492",lw=1)
    for positions, values, marker, size in (
        (xy,z,"o",28), (supplement_xy,supplement_z,"^",52), (edge_xy,edge_z,"D",43),
    ):
        ax.scatter(*positions.T,values,c=values,cmap="viridis",norm=hnorm,marker=marker,
                   edgecolors="#24364a",linewidths=.65,s=size,depthshade=False,zorder=4)
        top.scatter(*positions.T,c=values-prediction(positions),cmap="RdBu_r",norm=rnorm,
                    marker=marker,edgecolors="#24364a",linewidths=.65,s=size,zorder=5)
    for pos, value in zip(edge_xy,edge_residual,strict=True):
        if abs(value) >= .4:
            inset = pos[0] > origin[0]+4
            top.annotate(f"{value:+.2f}",pos,xytext=(-9 if inset else 7,-10),
                         textcoords="offset points",ha="right" if inset else "left",
                         fontsize=8,color="#253a50",zorder=6)
    top.scatter(*corner_xy.T,facecolors="none",edgecolors="#b13b32",linewidths=1.5,marker="s",s=65,zorder=5)
    top.set(xlabel="Tango X (mm)",ylabel="Tango Y (mm)",xlim=(36.6,50.4),ylim=(17.7,31.9),aspect="equal")
    top.set_axisbelow(True)
    top.grid(color="#e5edf1",linewidth=.7)
    top.tick_params(labelsize=8)
    for spine in top.spines.values():
        spine.set_color("#d4dfe6")
    height_bar = fig.colorbar(surf,cax=fig.add_axes([.186,.151,.235,.014]),orientation="horizontal")
    residual_bar = fig.colorbar(ScalarMappable(norm=rnorm,cmap="RdBu_r"),
                               cax=fig.add_axes([.654,.151,.235,.014]),orientation="horizontal",
                               ticks=[-.8,-.4,0,.4,.8])
    for bar, label in ((height_bar,"Focus Z (µm)"), (residual_bar,"Measured − plane (µm)")):
        bar.set_label(label,fontsize=8,labelpad=1)
        bar.ax.tick_params(labelsize=8,length=2)
    legend = [
        Line2D([],[],marker="o",linestyle="",color="#536678",label="33 mapped crosses"),
        Line2D([],[],marker="^",linestyle="",color="#536678",label="3 supplementary crosses"),
        Line2D([],[],marker="D",linestyle="",color="#536678",label="12 edge stack replays"),
        Line2D([],[],marker="s",linestyle="",color="#b13b32",markerfacecolor="none",label="Unmeasured lattice corners"),
        Line2D([],[],linestyle="--",color="#52677d",label="5× physical chip outline"),
    ]
    fig.legend(handles=legend,loc="lower center",bbox_to_anchor=(.5,.078),frameon=False,ncol=5,fontsize=8.7)
    fig.text(.5,.055,"Supplementary revisit and edge heights retain their run Z datum. Edge heights use increasing-Z gray LoG σ=1.",
             ha="center",fontsize=9,color="#475d73")
    fig.text(.5,.029,"The cross plane is extrapolated at the physical edges. The mesh stops at the sampled cross boundary.",
             ha="center",fontsize=9,color="#475d73")
    fig.savefig(output / "friday-focus-coverage.png",dpi=190)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session",type=Path)
    args = parser.parse_args()
    coverage(args.session,Path(__file__).resolve().parent)


if __name__ == "__main__":
    main()
