"""Render independent 50× focus maps and the 23 November rotation comparison."""

import argparse
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.cm import ScalarMappable
from matplotlib.colors import Normalize, TwoSlopeNorm
import numpy as np


def records(path):
    with path.open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def grid_data(path, *, use_mean, xy_in_mm, stride):
    rows = [r for r in records(path) if r["status"] == "accepted"]
    if xy_in_mm:
        coords = [[float(r["x_mm"]), float(r["y_mm"])] for r in rows]
        heights = [float(r["mean_um"] if use_mean else r["forward_um"]) for r in rows]
    else:
        coords = [[float(r["cross_x_um"])/1000, float(r["cross_y_um"])/1000] for r in rows]
        heights = [(float(r["height_um"])+float(r["reverse_um"]))/2
                   if use_mean else float(r["height_um"]) for r in rows]
    sites = [(int(r["row"]), int(r["column"])) for r in rows]
    xy, z = np.asarray(coords), np.asarray(heights)
    positions = {ij: i for i, ij in enumerate(sites)}
    assert len(positions) == len(z)
    assert set(sites) <= {(i,j) for i in range(9) for j in range(9)}
    faces = []
    for i in range(0,8,stride):
        for j in range(0,8,stride):
            cell = [(i,j),(i,j+stride),(i+stride,j+stride),(i+stride,j)]
            vertices = [positions[p] for p in cell if p in positions]
            if len(vertices) >= 3:
                faces.append(vertices[:3])
            if len(vertices) == 4:
                faces.append([vertices[0],vertices[2],vertices[3]])
    lattice = np.column_stack((sites,np.ones(len(sites))))
    stage_fit = np.linalg.lstsq(lattice,xy,rcond=None)[0]
    missing = [(i,j,1) for i in range(9) for j in range(9) if (i,j) not in positions]
    missing_xy = np.array(missing)@stage_fit if missing else np.empty((0,2))
    plane = np.column_stack((xy-xy.mean(axis=0), np.ones(len(z))))
    coef = np.linalg.lstsq(plane,z,rcond=None)[0]
    return xy,z,np.asarray(faces),missing_xy,coef,z-plane@coef


def map_figure(out, label, description, data, limit):
    xy,z,faces,missing,coef,residual = data
    assert np.all(np.isfinite(z)) and len(faces)>0
    rms = np.sqrt(np.mean(residual**2))
    tilt = np.degrees(np.arctan(np.linalg.norm(coef[:2])/1000))
    hnorm = Normalize(z.min(),z.max())
    rnorm = TwoSlopeNorm(0,-limit,limit)
    fig = plt.figure(figsize=(12.7,7.2),facecolor="white")
    fig.text(.063,.93,f"50× focus grid · {label}",fontsize=25,weight="bold",color="#172638")
    fig.text(.063,.88,description,fontsize=11,color="#475d73")
    fig.text(.071,.801,"Focus height",fontsize=15,weight="bold",color="#172638")
    fig.text(.071,.769,"Measured heights with linear interpolation · Z exaggerated",fontsize=9.5,color="#475d73")
    fig.text(.602,.801,"Departure from the best-fit plane",fontsize=15,weight="bold",color="#172638")
    note = ("Open squares mark grid sites without a height in this run"
            if len(missing) else "Positive values are above the plane")
    fig.text(.602,.769,note,fontsize=9.5,color="#475d73")
    ax = fig.add_axes([.026,.17,.51,.59],projection="3d",computed_zorder=False)
    top = fig.add_axes([.596,.242,.35,.505])
    mesh = ax.plot_trisurf(*xy.T,z,triangles=faces,cmap="viridis",norm=hnorm,
                           edgecolor="#dce9ed",linewidth=.4,shade=False,zorder=2)
    ax.scatter(*xy.T,z,c=z,cmap="viridis",norm=hnorm,s=22,edgecolor="#23364a",
               linewidth=.5,depthshade=False,zorder=4)
    ax.set(xlabel="Tango X (mm)",ylabel="Tango Y (mm)",zlabel="Focus Z (µm)")
    ax.view_init(elev=28,azim=-52)
    ax.set_box_aspect((1,1,.67),zoom=.90)
    ax.tick_params(labelsize=8,pad=0)
    for axis in (ax.xaxis,ax.yaxis,ax.zaxis):
        axis.pane.set_facecolor("#f6fafc")
        axis._axinfo["grid"]["color"]="#e0e7eb"
    top.triplot(*xy.T,faces,color="#dde8ef",lw=.6,zorder=1)
    top.scatter(*missing.T,marker="s",facecolors="none",edgecolors="#9aaaba",s=21,linewidth=.8)
    top.scatter(*xy.T,c=residual,cmap="RdBu_r",norm=rnorm,s=28,edgecolor="#23364a",linewidth=.55,zorder=3)
    top.set(xlabel="Tango X (mm)",ylabel="Tango Y (mm)",aspect="equal")
    top.set_axisbelow(True)
    top.grid(color="#edf1f4",linewidth=.65)
    top.tick_params(labelsize=8)
    for spine in top.spines.values():
        spine.set_color("#d4dfe6")
    height_bar = fig.colorbar(mesh,cax=fig.add_axes([.17,.145,.235,.016]),orientation="horizontal")
    residual_bar = fig.colorbar(ScalarMappable(norm=rnorm,cmap="RdBu_r"),
                               cax=fig.add_axes([.661,.145,.235,.016]),orientation="horizontal")
    for bar,title in ((height_bar,"Focus Z (µm)"),(residual_bar,"Measured − plane (µm)")):
        bar.set_label(title,fontsize=8,labelpad=1)
        bar.ax.tick_params(labelsize=8,length=2)
    fig.text(.5,.047,f"{len(z)}/81 heights  ·  {np.ptp(z):.3f} µm Z span  ·  {rms:.3f} µm plane RMS  ·  "
             f"{max(abs(residual)):.3f} µm largest residual  ·  {tilt:.4f}° fitted tilt",
             ha="center",fontsize=9,color="#475d73")
    fig.savefig(out,dpi=175)
    plt.close(fig)
    print(label,len(z),np.ptp(z),coef[:2],tilt,rms,max(abs(residual)),np.ptp(xy,axis=0))


def rotation_figure(out, rows, origin_shift):
    gradients = np.array([[float(r[k]) for k in ("x_um_per_mm","y_um_per_mm")] for r in rows])
    original, sparse, rotated, counter = gradients
    turn = np.array([[0,-1],[1,0]])
    difference = turn-np.eye(2)
    sample = np.linalg.solve(difference,rotated-counter)
    platforms = [np.linalg.solve(difference,counter-v) for v in (original,sparse)]
    sample_size = np.linalg.norm(sample)
    platform_sizes = np.linalg.norm(platforms,axis=1)
    turn_bearing = np.degrees(np.arccos(np.dot(sparse,rotated) /
                                      (np.linalg.norm(sparse)*np.linalg.norm(rotated))))
    print("rotation row labels:",[r["dataset"] for r in rows])
    print("Conditional sample and platform magnitudes:",sample_size, platform_sizes)
    print("Observed gradient-direction change, sparse baseline to stage turn:",turn_bearing)
    fig,(ax,bar) = plt.subplots(1,2,figsize=(12.5,6.1),gridspec_kw={"width_ratios":[1.05,1]})
    fig.subplots_adjust(left=.09,right=.92,bottom=.25,top=.77,wspace=.38)
    fig.text(.055,.92,"What rotated with the stage?",fontsize=25,weight="bold",color="#172638")
    fig.text(.055,.865,"23 November 2026  /  50× focus-gradient comparison",fontsize=11,color="#475d73")
    colors = ["#50657c","#257e98","#cf673b","#7a549d"]
    names = ["Original 2×2","Original sparse 9×9","Stage turned","Sample counter-turned"]
    for (x,y), color, name in zip(gradients,colors,names,strict=True):
        ax.quiver(0,0,x,y,angles="xy",scale_units="xy",scale=1,color=color,width=.012,label=name,zorder=3)
    ax.axvline(0,c="#b5c5d2",lw=.9)
    ax.axhline(0,c="#b5c5d2",lw=.9)
    ax.set(xlabel="Tango X slope (µm/mm)",ylabel="Tango Y slope (µm/mm)",
           xlim=(-1.75,.27),ylim=(-1.33,.73),aspect="equal")
    ax.set_title("Measured focus-gradient vectors",fontsize=13,pad=12)
    ax.grid(color="#edf1f4",linewidth=.7)
    ax.legend(frameon=False,loc="upper left",bbox_to_anchor=(.0,-.15),ncols=2,fontsize=8)
    names = ["Sample-following","Platform-following"]
    low = [sample_size,min(platform_sizes)]
    high = [sample_size,max(platform_sizes)]
    for k,(lo,hi) in enumerate(zip(low,high,strict=True)):
        bar.hlines(k,lo,hi,color="#536d87",linewidth=3)
        bar.plot([lo,hi],[k,k],"o",c="#536d87",ms=6)
        label = f"{lo:.3f}" if lo==hi else f"{lo:.3f}–{hi:.3f}"
        bar.text(hi+.035,k,label,va="center",fontsize=10,color="#172638")
    bar.set(yticks=[0,1],yticklabels=names,xlim=(0,.98),ylim=(1.5,-.5),
            xlabel="Component magnitude (µm/mm)")
    bar.set_title("Conditional decomposition",fontsize=13,pad=12)
    bar.grid(axis="x",color="#e1e8ed",linewidth=.8)
    bar.tick_params(axis="y",length=0)
    for edge in ("top","left","right"):
        bar.spines[edge].set_visible(False)
    fig.text(.67,.127,"Assumes a 90° turn and unchanged seating.",ha="center",fontsize=9,color="#475d73")
    fig.text(.67,.089,f"The starting cross moved {origin_shift:.2f} mm at counter-rotation.",
             ha="center",fontsize=9,color="#475d73")
    fig.text(.67,.051,"Range shows the two original baselines.",ha="center",fontsize=9,color="#475d73")
    fig.savefig(out,dpi=175)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_root",type=Path)
    args = parser.parse_args()
    d = args.data_root
    out = Path(__file__).resolve().parent
    configs = [
        ("23 November 2026","Sparse 9×9 · every second row and column · increasing-Z fits",
         "2026-11-23/lab_results/sparse_9x9_final_*/products/sites.csv",False,False,2,25),
        ("24 November 2026","Consecutive 9×9 · first pass and resumed visits · mean of both sweep directions",
         "2026-11-24/full_9x9_*/grid_site_summary.csv",True,True,1,70),
        ("25 November 2026","Complete 9×9 · first pass and optical recheck · mean of both sweep directions",
         "2026-11-25/**/grid81_combined_products/sites.csv",True,False,1,81),
    ]
    grids = [grid_data(next(d.glob(p)),use_mean=m,xy_in_mm=mm,stride=s)
             for _,_,p,m,mm,s,_ in configs]
    limit = max(.25,np.ceil(max(np.max(abs(g[-1])) for g in grids)*20)/20)
    for (label,desc,*_,expected),grid in zip(configs,grids,strict=True):
        assert len(grid[1])==expected
        map_figure(out/f"focus-grid-2026-11-{label[:2]}.png",label,desc,grid,limit)
    rotation = next(d.glob("2026-11-23/lab_results/counter_rotated_2x2_*/tilt_comparison.csv"))
    original_turn = next(d.glob("2026-11-23/lab_results/rotated_2x2_*/rotated_plan.json"))
    origins = [json.loads(p.read_text(encoding="utf-8-sig"))["recipe"]["origin_mm"]
               for p in (original_turn, rotation.with_name("rotated_plan.json"))]
    origin_shift = np.linalg.norm(np.subtract(*origins))
    rotation_figure(out/"focus-rotation-2026-11-23.png",records(rotation),origin_shift)


if __name__ == "__main__":
    main()
