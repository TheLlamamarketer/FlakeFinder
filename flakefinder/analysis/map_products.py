"""Create map products offline using only the recorded coordinates and focused images."""
import csv
import json
from collections import defaultdict
from functools import lru_cache
import struct
import zlib

import cv2
import numpy as np

from flakefinder.imaging.display_rgb import QUANTIZATION, quantize_rgb
from flakefinder.imaging.images import read_image, write_json
from flakefinder.workflows.recover_scan import plane_for
from flakefinder.analysis.report import pyplot


def mosaic(source, dest, good, cfg, max_side=3072, tile_size=None, *, load_image=None, feather=None, register_grid=True):
    """Render a mosaic, checking local geometry automatically for small grids."""
    matrix = np.asarray(cfg["pixel_to_stage_um"])
    w, h = map(int, cfg["frame_wh"])
    if [w, h] != list(cfg["frame_wh"]) or min(w, h) < 1:
        raise ValueError("Mosaic frame dimensions must be positive integers")
    corners = np.array([[0,0], [w-1,0], [0,h-1], [w-1,h-1]])
    mid = np.array([w-1,h-1])/2
    centers = np.array([s["stage_xy_um"] for s in good])
    if load_image is None:
        def load_image(image):
            return read_image(source/image)
    alignment = None
    if register_grid and 4 <= len(good) <= 16:
        from flakefinder.analysis.small_mosaic import fit_grid
        try:
            matrix, alignment, _ = fit_grid(lambda index: load_image(good[index]["image"]),centers,matrix)
        except ValueError as exc:
            alignment = dict(status="unverified", selected="stage", reason=str(exc))
    if feather is None:
        feather = alignment is not None and alignment["status"] == "validated"
    footprint = (corners-mid) @ matrix.T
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
    coverage = np.ones((h,w), np.uint8)
    if feather:
        iy, ix = np.ogrid[:h,:w]
        weights = (1 + np.minimum(np.minimum(ix,w-1-ix),np.minimum(iy,h-1-iy))).astype(np.float32)
    load = lru_cache(maxsize=12)(load_image) if tile_size else load_image
    for (bx,by), sources in sorted(blocks.items(), key=lambda entry: (entry[0][1],entry[0][0])):
        left,top = bx*block,by*block
        bw,bh = np.minimum(size-[left,top],block)
        canvas = np.zeros((bh,bw,4),np.uint8)
        if feather:
            weights_sum = np.zeros((bh,bw),np.float32)
        else:
            distances = np.full((bh,bw),np.inf,np.float32)
        block_rgb = np.zeros((bh,bw,3),np.float32)
        for site,translation,(x0,y0,x1,y1) in sources:
            x0,y0 = max(left,x0),max(top,y0)
            x1,y1 = min(left+bw,x1),min(top+bh,y1)
            transform = np.column_stack((linear, translation-[x0,y0]))
            rgb = load(site["image"])
            if rgb.dtype not in (np.uint8, np.float32) or list(rgb.shape) != [h,w,3]:
                raise ValueError(f'Image differs from the recorded RGB24 geometry: {site["image"]}')
            tile = cv2.warpAffine(rgb.astype(np.float32,copy=False), transform, (x1-x0,y1-y0), borderMode=cv2.BORDER_REPLICATE)
            mask = cv2.warpAffine(coverage, transform, (x1-x0,y1-y0),
                                  flags=cv2.INTER_NEAREST).astype(bool)
            if feather:
                weight = cv2.warpAffine(weights,transform,(x1-x0,y1-y0)) * mask
                region = (slice(y0-top,y1-top), slice(x0-left,x1-left))
                weights_sum[region] += weight
                block_rgb[region] += weight[...,None]*tile
                continue
            fx, fy = scale@(np.array(site["cross_xy_um"])-origin)
            yy, xx = np.ogrid[y0:y1,x0:x1]
            distance = (xx-fx)**2+(yy-fy)**2
            previous = distances[y0-top:y1-top,x0-left:x1-left]
            use = mask & (distance < previous)
            region = np.s_[y0-top:y1-top,x0-left:x1-left]
            block_rgb[region][use] = tile[use]
            canvas[region][use,3] = 255
            previous[use] = distance[use]
        if feather:
            visible = weights_sum > 0
            np.divide(block_rgb, weights_sum[...,None], out=block_rgb, where=visible[...,None])
            canvas[visible,3] = 255
        canvas[...,:3] = quantize_rgb(block_rgb, origin=(left,top))
        count = np.count_nonzero(canvas[...,3])
        if count:
            fname = "mosaic.png" if tile_size is None else f"tile_r{by}_c{bx}.png"
            ok, encoded = cv2.imencode(".png", cv2.cvtColor(canvas, cv2.COLOR_RGBA2BGRA))
            if not ok:
                raise OSError("Could not encode mosaic")
            (dest/fname).write_bytes(encoded.tobytes())
            files.append(dict(file=fname, left_px=int(left), top_px=int(top)))
            covered += count
    return dict(top_left_xy_um=origin.tolist(), um_per_preview_pixel=pitch, um_per_pixel=pitch,
                width_px=int(size[0]), height_px=int(size[1]), axes="right +X, up +Y",
                covered_fraction=float(covered/(int(size[0])*int(size[1]))), files=files,
                pixel_to_stage_um=matrix.tolist(), registration=alignment,
                display_quantization=QUANTIZATION,
                block_size_px=tile_size, resampling="bilinear, feathered overlap" if feather else "bilinear from nearest field center")


def export_png(directory, layout, output):
    """Pack RGBA blocks into one PNG with at most one block row in memory."""
    w, h = layout["width_px"], layout["height_px"]
    block = layout["block_size_px"]
    if not block or min(w,h) < 1:
        raise ValueError("A native block layout is required")
    rows = defaultdict(list)
    for tile in layout["files"]:
        rows[tile["top_px"]].append(tile)
    if output.exists():
        raise FileExistsError(output)
    temporary = output.with_name(output.name+".partial")
    compressor = zlib.compressobj(3)
    with temporary.open("xb") as stream:
        def chunk(name, data):
            stream.write(struct.pack(">I",len(data)))
            stream.write(name)
            stream.write(data)
            stream.write(struct.pack(">I",zlib.crc32(data,zlib.crc32(name))))

        stream.write(b"\x89PNG\r\n\x1a\n")
        chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,6,0,0,0))
        filtered = np.empty(1+4*w,np.uint8)
        filtered[0] = 1  # PNG Sub filter, reset for each row.
        for top in range(0,h,block):
            stripe = np.zeros((min(block,h-top),w,4),np.uint8)
            for tile in rows[top]:
                left = tile["left_px"]
                pixels = cv2.imdecode(np.fromfile(directory/tile["file"],np.uint8),cv2.IMREAD_UNCHANGED)
                if pixels is None or pixels.shape != (len(stripe),min(block,w-left),4):
                    raise ValueError(f'Native block geometry differs from layout: {tile["file"]}')
                stripe[:,left:left+pixels.shape[1]] = cv2.cvtColor(pixels,cv2.COLOR_BGRA2RGBA)
            for row in stripe:
                flat = row.ravel()
                filtered[1:5] = flat[:4]
                np.subtract(flat[4:],flat[:-4],out=filtered[5:])
                if compressed := compressor.compress(filtered):
                    chunk(b"IDAT",compressed)
        chunk(b"IDAT",compressor.flush())
        chunk(b"IEND",b"")
    temporary.rename(output)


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
