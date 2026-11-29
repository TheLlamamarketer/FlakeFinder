"""Render the edge-only focus prediction and its measured optical checks."""

import matplotlib.pyplot as plt
from matplotlib.colors import Normalize, TwoSlopeNorm
from matplotlib.lines import Line2D
from matplotlib.cm import ScalarMappable
import numpy as np
import plotly.graph_objects as go

INK = "#17283b"
MUTED = "#425b71"
GRID = "#dfe8ee"
HEIGHT = Normalize(608, 646)
ERROR = TwoSlopeNorm(0, -.35, .35)
MODEL_COLORS = ("#14786d", "#8856a7", "#a05216")


def loop(xy):
    return np.vstack((xy, xy[0]))


def chip_mesh(outline, predict):
    a, b, c, d = outline
    u, v = np.meshgrid(np.linspace(0, 1, 36), np.linspace(0, 1, 36))
    xy = ((1-u)*(1-v))[..., None]*a + (u*(1-v))[..., None]*b
    xy += (u*v)[..., None]*c + ((1-u)*v)[..., None]*d
    return xy[..., 0], xy[..., 1], predict(xy.reshape(-1, 2)).reshape(u.shape)


def style():
    plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": INK,
                         "axes.labelcolor": INK, "axes.titlecolor": INK,
                         "xtick.color": MUTED, "ytick.color": MUTED, "font.size": 10})


def coverage_figure(out, targets, xy, outline, cross_corners, edges, edge_xy, predict, scores):
    style()
    z = np.array([s["raw_cross_z_um"] for s in targets])
    cross_boundary = loop(cross_corners)
    xyz_plane = chip_mesh(outline, predict)
    chip_loop = loop(outline)
    fig = plt.figure(figsize=(15.5, 8), facecolor="white")
    fig.text(.058, .936, "Can the chip edges predict 50× focus?", fontsize=27, weight="bold")
    fig.text(.058, .891, "SiO₂ chip  /  27 November 2026  /  single mounting, 33 independent cross checks",
             fontsize=12, color=MUTED)

    ax = fig.add_axes([.009, .178, .468, .625], projection="3d", computed_zorder=False)
    ax.plot_surface(*xyz_plane, cmap="viridis", norm=HEIGHT, linewidth=0, shade=False,
                    antialiased=False, alpha=.72, zorder=1)
    ax.plot(*chip_loop.T, predict(chip_loop), color=INK, lw=.95, alpha=.9, zorder=2)
    ax.plot(*cross_boundary.T, predict(cross_boundary), color="white", lw=1.7, ls=(0, (4, 3)), zorder=3)
    ax.scatter(*xy.T, z, s=23, c="white", edgecolors=INK, linewidths=.55, depthshade=False, zorder=5)
    ax.scatter(*edge_xy.T, [s["z_um"] for s in edges], marker="D", s=49,
               c="#ffc75a", edgecolors=INK, linewidths=.85, depthshade=False, zorder=6)
    ax.set(xlabel="Tango X (mm)", ylabel="Tango Y (mm)", zlabel="Focus Z (µm)",
           xlim=(36.5, 50.5), ylim=(17.5, 32), zlim=(606, 647),
           xticks=[38, 42, 46, 50], yticks=[18, 22, 26, 30], zticks=[610, 620, 630, 640])
    ax.view_init(elev=17, azim=-39)
    ax.set_proj_type("ortho")
    ax.set_box_aspect((1, 1, .87), zoom=.87)
    ax.tick_params(pad=0, labelsize=9)
    for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
        axis.pane.set_facecolor("#f4f8fb")
        axis.pane.set_edgecolor(GRID)
        axis._axinfo["grid"]["color"] = GRID
    fig.text(.058, .827, "Plane from 12 upward LoG σ=1 edge fits", fontsize=15, weight="bold")
    fig.text(.058, .800, "Offline replay of saved 50× stacks  ·  Z exaggerated", fontsize=9, color=MUTED)
    colorbar = fig.colorbar(ScalarMappable(norm=HEIGHT, cmap="viridis"),
                            cax=fig.add_axes([.114, .182, .235, .018]), orientation="horizontal")
    colorbar.set_label("Predicted focus Z (µm)", labelpad=3)
    colorbar.set_ticks([610, 620, 630, 640])
    fig.legend(handles=[
        Line2D([], [], marker="D", color="none", markerfacecolor="#ffc75a", markeredgecolor=INK,
               markersize=6, label="Physical edge focus used in fit"),
        Line2D([], [], color=MUTED, ls=(0, (4, 3)), label="Outer cross rows and columns"),
        Line2D([], [], marker="o", color="none", markerfacecolor="white", markeredgecolor=INK,
               markersize=6, label="Cross focus measured for validation"),
    ], frameon=False, ncols=1, loc="lower left", bbox_to_anchor=(.075, .037), fontsize=9)

    fig.text(.493, .827, "Errors at the same 33 cross sites", fontsize=15, weight="bold")
    fig.text(.493, .800, "Measured Z − predicted Z in µm  ·  gray shows the full patterned area",
             fontsize=9, color=MUTED)
    top = fig.add_axes([.53, .300, .38, .47])
    top.set(xlabel="Tango X (mm)", ylabel="Tango Y (mm)", aspect="equal",
            xlim=(36.5, 50.5), ylim=(17.5, 32), xticks=[38, 42, 46, 50], yticks=[18, 22, 26, 30])
    top.plot(*chip_loop.T, color=MUTED, lw=1.1, ls=(0, (4, 3)))
    top.fill(*cross_boundary.T, color="#eff4f7", ec="#637a8b", lw=1)
    top.grid(c=GRID, lw=.6, zorder=0)
    top.scatter(*edge_xy.T, marker="D", c="#ffc75a", s=31, ec=INK, lw=.55, zorder=3)
    residual = z - predict(xy)
    largest = np.argmax(abs(residual))
    points = top.scatter(*xy.T, c=residual, norm=ERROR, cmap="RdBu_r", s=45,
                         edgecolors=INK, lw=.5, zorder=4)
    top.scatter(*xy[largest], facecolors="none", edgecolors=INK, s=96, lw=.8, zorder=5)
    for spine in top.spines.values():
        spine.set_color("#b7c6d1")
    fig.text(.72, .230, f"{scores['median_abs']:.3f} µm median absolute error", ha="center", weight="bold", fontsize=11)
    fig.text(.72, .204, f"{scores['max_abs']:.3f} µm worst  ·  {scores['within_0_4']}/33 within ±0.40 µm",
             ha="center", fontsize=10, color=MUTED)
    cb = fig.colorbar(points, cax=fig.add_axes([.588, .149, .263, .018]), orientation="horizontal")
    cb.set_ticks([-.35, -.2, 0, .2, .35])
    cb.set_label("Measured cross Z − edge-plane Z (µm)", labelpad=3)
    fig.text(.494, .071, "The plane across the blank band is an unvalidated 50× prediction.",
             fontsize=10, color=MUTED)
    fig.savefig(out / "edge-only-focus-3d.png", dpi=175)
    plt.close(fig)


def optical_figure(out, curves, model_order):
    style()
    fig, axs = plt.subplots(2, 3, figsize=(13.3, 7.3), width_ratios=(2.1, 1, 1), facecolor="white")
    fig.subplots_adjust(left=.087, right=.963, top=.794, bottom=.15, wspace=.25, hspace=.54)
    fig.text(.085, .94, "What the edge prediction looked like at 50×", fontsize=24, weight="bold")
    fig.text(.085, .895, "Worst Z error and lowest image-score ratio from the 20 predicted-focus checks",
             fontsize=11, color=MUTED)
    worst_z = max(curves, key=lambda k: abs(curves[k][3]["scored_minus_local_peak_um"]))
    worst_log = min(curves, key=lambda k: curves[k][3]["actual_edge_to_refocused_log_ratio"])
    for axes, name in zip(axs, (worst_z, worst_log), strict=True):
        line, left, right = axes
        z, score, images, row = curves[name]
        local_z = row["local_peak_um"]
        line.plot(z-local_z, 100*score, ".-", lw=1.4, ms=4, color=INK)
        line.axvline(0, color="#677b8c", ls=":", lw=1, label="Local fitted peak")
        for model, color in zip(model_order, MODEL_COLORS, strict=True):
            pred = row["scored_edge_z_um"] if model == model_order[0] else row[f"{model} / Z from plane (um)"]
            line.axvline(pred-local_z, lw=1.6, ls="--", color=color, label=model)
        title = name.replace("_", " ").capitalize()
        line.set(xlabel="Z relative to local peak (µm)", ylabel="% of sampled peak LoG",
                 title=f"{title}   ·   {100*row['actual_edge_to_refocused_log_ratio']:.1f}% retained")
        line.set_ylim((max(0, 100*min(score)-7), 104))
        line.grid(axis="y", color=GRID, lw=.7)
        for ax, image, label, image_z in zip(
            (left, right), images, ("At manual edge Z", "Locally refocused"),
            (row["scored_edge_z_um"], row["local_focused_capture_z_um"]), strict=True,
        ):
            ax.imshow(image[136:376, 136:376], interpolation="nearest")
            ax.set_title(f"{label}\n{image_z:.2f} µm", fontsize=10)
            ax.set_axis_off()
    handles, labels = axs[0][0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower left", bbox_to_anchor=(.082, .032), ncols=4, frameon=False, fontsize=9)
    fig.savefig(out / "edge-only-focus-image-checks.png", dpi=165)
    plt.close(fig)


def interactive_figure(out, targets, xy, outline, cross_geometry, edges, edge_xy, predict):
    z = np.array([s["raw_cross_z_um"] for s in targets])
    cross_corners, cross_centers = cross_geometry
    cross_boundary = loop(cross_corners)
    chip = loop(outline)
    fig = go.Figure()
    gx, gy, gz = chip_mesh(outline, predict)
    fig.add_trace(go.Surface(x=gx, y=gy, z=gz, name="Upward LoG σ=1 replay", colorscale="Viridis",
                             cmin=HEIGHT.vmin, cmax=HEIGHT.vmax, opacity=.75,
                             colorbar=dict(title="Predicted Z (µm)", x=1.02, len=.45, y=.73),
                             hovertemplate="Tango X %{x:.3f} mm<br>Tango Y %{y:.3f} mm<br>Plane Z %{z:.3f} µm<extra></extra>"))
    for trace_name, line_xy, color, dash in (("Physical chip outline", chip, INK, "solid"),
                                             ("Outer cross rows and columns", cross_boundary, "white", "dash")):
        fig.add_trace(go.Scatter3d(x=line_xy[:, 0], y=line_xy[:, 1], z=predict(line_xy),
                                 mode="lines", name=trace_name, hoverinfo="skip",
                                 line=dict(color=color, width=5, dash=dash)))
    fig.add_trace(go.Scatter3d(x=edge_xy[:, 0], y=edge_xy[:, 1], z=[p["z_um"] for p in edges],
                             text=[p["site"] for p in edges], mode="markers", name="Physical edge fit input",
                             marker=dict(size=5, symbol="diamond", color="#ffc75a",
                                                          line=dict(color=INK, width=1)),
                             hovertemplate="%{text}<br>Measured edge Z %{z:.3f} µm<extra></extra>"))
    expected = predict(xy)
    custom = np.column_stack((expected, z - expected))
    fig.add_trace(go.Scatter3d(x=xy[:, 0], y=xy[:, 1], z=z, mode="markers", name="Independent cross check",
                             text=[f"{p['site']} · {p['group']}" for p in targets], customdata=custom,
                             marker=dict(size=5, color=z-expected, colorscale="RdBu", reversescale=True,
                                         cmin=ERROR.vmin, cmax=ERROR.vmax, showscale=True,
                                         colorbar=dict(title="Cross error (µm)", x=1.02, len=.45, y=.25),
                                         line=dict(color=INK, width=1)),
                             hovertemplate="%{text}<br>Measured Z %{z:.3f} µm<br>Predicted Z %{customdata[0]:.3f} µm"
                                           "<br>Measured − predicted %{customdata[1]:+.3f} µm<extra></extra>"))
    fig.add_trace(go.Scatter3d(x=cross_centers[:, 0], y=cross_centers[:, 1], z=predict(cross_centers),
                             mode="markers", name="Nominal cross grid (XY only)", hoverinfo="skip",
                             visible="legendonly",
                             marker=dict(size=1.45, color="#edf4fb", opacity=.66)))
    exaggerated = dict(x=1, y=1, z=.87)
    true_scale = dict(x=1, y=14.5/14, z=.041/14)
    tilt_camera = dict(eye=dict(x=1.45, y=-1.19, z=.58), projection=dict(type="orthographic"))
    top_camera = dict(eye=dict(x=0, y=0, z=2.1), up=dict(x=0, y=1, z=0),
                      projection=dict(type="orthographic"))
    fig.update_layout(
        title=dict(text="50× focus from 12 chip edges · upward LoG σ=1 replay<br>"
                        "<sup>27 November 2026 · 33 independent cross checks · hover for measured Z and error</sup>", x=.04),
        scene=dict(xaxis=dict(title="Tango X (mm)", range=[36.5, 50.5]),
                   yaxis=dict(title="Tango Y (mm)", range=[17.5, 32]),
                   zaxis=dict(title="Focus Z (µm)", range=[606, 647]),
                   aspectmode="manual", aspectratio=exaggerated,
                   camera=tilt_camera),
        updatemenus=[dict(type="buttons", direction="right", x=.045, y=1, xanchor="left", buttons=[
                         dict(label="Z exaggerated", method="relayout", args=[{"scene.aspectratio": exaggerated}]),
                         dict(label="True vertical scale", method="relayout", args=[{"scene.aspectratio": true_scale}]),
                     ]), dict(type="buttons", direction="right", x=.045, y=.94, xanchor="left", buttons=[
                         dict(label="Tilt view", method="relayout", args=[{"scene.camera": tilt_camera}]),
                         dict(label="Top view", method="relayout", args=[{"scene.camera": top_camera}]),
                     ])],
        legend=dict(orientation="h", y=0, yanchor="bottom", x=.04, xanchor="left"),
        margin=dict(l=5, r=135, t=105, b=30), height=800, uirevision="friday-edge-focus",
        font=dict(family="Arial, sans-serif", color=INK), template="plotly_white",
    )
    fig.write_html(out / "edge-only-focus-3d.html", include_plotlyjs=True, div_id="edge-only-focus-3d",
                   config={"displaylogo": False, "scrollZoom": True}, auto_open=False)
