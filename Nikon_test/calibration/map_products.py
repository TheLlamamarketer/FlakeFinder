"""Create map products offline using only the recorded coordinates and focused images."""
import csv
import json
from collections import defaultdict

import cv2
import numpy as np

from .images import read_image, write_json
from .recover_scan import plane_for
from .report import pyplot


def mosaic(source, dest, good, cfg, max_side=3072, tile_size=None):
    """Stage registered RGB mosaic, retaining pixels nearest their own focus site in overlaps."""
    matrix = np.asarray(cfg["pixel_to_stage_um"])
    w, h = map(int, cfg["frame_wh"])
    if [w, h] != list(cfg["frame_wh"]) or min(w, h) < 1:
        raise ValueError("Mosaic frame dimensions must be positive integers")
    corners = np.array([[0,0], [w-1,0], [0,h-1], [w-1,h-1]])
    mid = np.array([w-1,h-1])/2
    footprint = (corners-mid) @ matrix.T
    centers = np.array([s["stage_xy_um"] for s in good])
    low = centers.min(axis=0)+footprint.min(axis=0)
    high = centers.max(axis=0)+footprint.max(axis=0)
    pitch = np.linalg.svd(matrix, compute_uv=False).min()
    if tile_size is None:
        pitch = max(pitch, max(high-low)/(max_side-2))
    size = np.ceil((high-low)/pitch).astype(int)+1
    # PNG origin at top left, stage X right and stage Y up.
    origin = np.array([low[0], high[1]])
    scale = np.diag([1,-1])/pitch
    linear = scale@matrix
    block = tile_size or int(max(size))
    blocks = defaultdict(list)
    for site in good:
        center = np.array(site["stage_xy_um"])
        translation = scale@(center-origin)-linear@mid
        boundary = corners@linear.T + translation
        x0, y0 = np.maximum(0, np.floor(boundary.min(axis=0)).astype(int))
        x1, y1 = np.minimum(size, np.ceil(boundary.max(axis=0)).astype(int)+1)
        for by in range(y0//block, (y1-1)//block+1):
            for bx in range(x0//block, (x1-1)//block+1):
                blocks[bx,by].append((site,translation,(x0,y0,x1,y1)))
    covered = 0
    files = []
    for (bx,by), sources in blocks.items():
        left,top = bx*block,by*block
        bw,bh = np.minimum(size-[left,top],block)
        canvas = np.zeros((bh,bw,4),np.uint8)
        distances = np.full((bh,bw),np.inf,np.float32)
        for site,translation,(x0,y0,x1,y1) in sources:
            x0,y0 = max(left,x0),max(top,y0)
            x1,y1 = min(left+bw,x1),min(top+bh,y1)
            transform = np.column_stack((linear, translation-[x0,y0]))
            rgb = read_image(source/site["image"])
            if rgb.dtype != np.uint8 or list(rgb.shape) != [h,w,3]:
                raise ValueError(f'Image differs from the recorded RGB24 geometry: {site["image"]}')
            tile = cv2.warpAffine(rgb, transform, (x1-x0,y1-y0), borderMode=cv2.BORDER_REPLICATE)
            mask = cv2.warpAffine(np.ones((h,w), np.uint8), transform, (x1-x0,y1-y0),
                                  flags=cv2.INTER_NEAREST).astype(bool)
            fx, fy = scale@(np.array(site["cross_xy_um"])-origin)
            yy, xx = np.ogrid[y0:y1,x0:x1]
            distance = (xx-fx)**2+(yy-fy)**2
            previous = distances[y0-top:y1-top,x0-left:x1-left]
            use = mask & (distance < previous)
            patch = canvas[y0-top:y1-top,x0-left:x1-left]
            patch[use,:3] = tile[use]
            patch[use,3] = 255
            previous[use] = distance[use]
        count = np.count_nonzero(canvas[...,3])
        if count:
            fname = "mosaic.png" if tile_size is None else f"tile_r{by}_c{bx}.png"
            ok, encoded = cv2.imencode(".png", cv2.cvtColor(canvas, cv2.COLOR_RGBA2BGRA))
            if not ok:
                raise OSError("Could not encode mosaic")
            (dest/fname).write_bytes(encoded.tobytes())
            files.append(dict(file=fname, left_px=int(left), top_px=int(top)))
            covered += count
    return dict(top_left_xy_um=origin.tolist(), um_per_preview_pixel=pitch,
                width_px=int(size[0]), height_px=int(size[1]), axes="right +X, up +Y",
                covered_fraction=float(covered/(int(size[0])*int(size[1]))), files=files)


def render(source, run, dest):
    dest.mkdir(parents=True, exist_ok=False)
    cfg = run["recipe"]
    good = [s for s in run["sites"] if s["status"] == "accepted"]
    # Return visits are repeatability observations, not independent plane points.
    unique = [s for s in good if not s["id"].endswith("_return")]
    plane = plane_for(unique)
    residuals = dict(zip(plane.get("site_ids", []), plane.get("residuals_um", [])))
    fields = ("id row column status reason planned_x_um planned_y_um stage_x_um stage_y_um "
              "cross_x_um cross_y_um seed_z_um seed_source prediction_error_um height_um error_um reverse_um direction_gap_um "
              "direction_gap_exceeds_step image_z_um correlation verification_ratio residual_um elapsed_s image "
              "coarse_sample_max_um forward_sample_max_um reverse_sample_max_um").split()
    records = {s["id"]:s for s in run["sites"]}
    with (dest/"sites.csv").open("x", newline="", encoding="utf8") as sites_file:
        writer = csv.DictWriter(sites_file, fields, extrasaction="ignore")
        writer.writeheader()
        for planned in run["plan"]:
            s = records.get(planned["id"], {**planned, "status":"unvisited"})
            x, y = s.get("cross_xy_um", (None,None))
            sx, sy = s.get("stage_xy_um", (None,None))
            coarse = s.get("coarse_shifted",s.get("coarse",{}))
            writer.writerow(dict(s, planned_x_um=s["x_um"], planned_y_um=s["y_um"],
                                 stage_x_um=sx, stage_y_um=sy, cross_x_um=x, cross_y_um=y,
                                 reverse_um=s.get("reverse",{}).get("z_um"), residual_um=residuals.get(s["id"]),
                                 coarse_sample_max_um=coarse.get("sampled_z_um"),
                                 forward_sample_max_um=s.get("forward",{}).get("sampled_z_um"),
                                 reverse_sample_max_um=s.get("reverse",{}).get("sampled_z_um")))
    stats = defaultdict(list)
    score_fields = "site phase target_um z_um frame_number frame_numbers log_energy track shift_px".split()
    with ((source/"events.jsonl").open(encoding="utf8") as journal,
          (dest/"focus_scores.csv").open("x", newline="", encoding="utf8") as score_file):
        scores = csv.DictWriter(score_file, score_fields, extrasaction="ignore")
        scores.writeheader()
        for line in journal:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                # A native crash can truncate the final journal record.
                if not line.endswith("\n"):
                    break
                raise
            if event["kind"] == "score":
                scores.writerow(event)
            if "seconds" in event:
                key = event["kind"]
                if key == "frame":
                    if event.get("capture") == "continuous_first_in_range":
                        key = "continuous_frame_wait"
                    elif event.get("shared_readback"):
                        key = event["capture"] + "_frame_wait"
                    elif event.get("capture") in ("first_after_in_range", "first_after_settle"):
                        key = event["capture"] + "_readback"
                    else:
                        key = "fresh_frame_readback" if event["fresh"] else "repeat_frame_readback"
                stats[key].append(event["seconds"])
    stats["site"] = [s["elapsed_s"] for s in run["sites"] if "elapsed_s" in s]
    stats["accepted_site"] = [s["elapsed_s"] for s in good if "elapsed_s" in s]
    summary = dict(objective=cfg["objective"], run_status=run["status"], accepted=len(good),
                   planned=len(run["plan"]), plane=plane,
                   timing_s={k:dict(n=len(v), median=float(np.median(v)), p95=float(np.percentile(v,95)))
                             for k,v in stats.items() if v})
    if run["pilot"]:
        summary["return_check"] = dict(status="missing_accepted_visit")
    if run["pilot"] and len(run["sites"]) == 3 and len(good) == 3:
        first, _, last = good
        dz = last["height_um"]-first["height_um"]
        xy_gap = float(np.linalg.norm(np.subtract(last["cross_xy_um"], first["cross_xy_um"])))
        summary["return_check"] = dict(status="measured", delta_forward_z_um=dz,
            xy_separation_um=xy_gap,
            within_one_fine_step=abs(dz) <= cfg["fine_step_um"])
    if unique:
        summary["mosaic"] = mosaic(source, dest, unique, cfg)
    plt = pyplot()
    fig = plt.figure(figsize=(13,5))
    ax, space = fig.add_subplot(121), fig.add_subplot(122, projection="3d")
    for site in run["plan"]:
        if records.get(site["id"], {}).get("status") != "accepted":
            ax.plot(site["x_um"],site["y_um"], "x", color=".5")
    if good:
        points = np.array([s["cross_xy_um"] for s in good])
        x, y = points.T
        z = np.array([s["height_um"] for s in good])
        err = np.array([s["error_um"] for s in good])
        dots = ax.scatter(x,y,c=z)
        fig.colorbar(dots, ax=ax, label="Forward focus Z (µm)")
        space.scatter(x,y,z,c=z)
        for px, py, pz, e in zip(x,y,z,err):
            space.plot([px,px],[py,py],[pz-e,pz+e], color="0.3")
        if plane["status"] == "fit":
            a,b,c = plane["coefficients"]
            x0,y0 = plane["origin_xy"]
            xx,yy = np.meshgrid([x.min(),x.max()],[y.min(),y.max()])
            space.plot_surface(xx,yy,a*(xx-x0)+b*(yy-y0)+c,alpha=.2,color="steelblue")
    ax.set(xlabel="Stage X (µm)", ylabel="Stage Y (µm)", title="Cross positions · × = no accepted height")
    ax.set_aspect("equal", adjustable="datalim")
    space.set(xlabel="Stage X (µm)",ylabel="Stage Y (µm)",zlabel="Focus Z (µm)",
              title="Measured heights and estimated errors")
    source_name = run.get("initial_camera",{}).get("source","")
    fig.suptitle(f'{source_name} · {cfg["objective"]}× · {len(good)} accepted visits / {len(run["plan"])} planned')
    fig.tight_layout()
    fig.savefig(dest/"heights.png", dpi=150)
    plt.close(fig)
    write_json(dest/"summary.json",summary)
    return summary
