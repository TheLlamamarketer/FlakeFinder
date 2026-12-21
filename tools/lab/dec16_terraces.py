"""Replay provisional WSe2 terraces on the December 15 native camera images."""
import argparse
from pathlib import Path

from flakefinder.history import history_path

import cv2
import numpy as np
from matplotlib.patches import Rectangle
from matplotlib.colors import to_rgba
from scipy.ndimage import distance_transform_edt

from flakefinder.analysis.layer_profiles import LAYER_COLORS, masks_from_archive, ref_data
from flakefinder.analysis.report import pyplot
from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics.prepare import write_rows
from flakefinder.workflows.optical_research import read

# Native coordinates on the first 1.2 mm condition. Tags describe locations only.
BOXES = {"right oxide": (2290, 893, 22, 16), "terrace A": (2356, 940, 24, 6),
         "terrace B": (2351, 954, 25, 7)}
WINDOW = (2250, 867, 190, 275)


def patch_box(image, box, origin=(0, 0), shift=(0, 0)):
    x, y, w, h = box
    x, y = x-origin[0]+round(shift[0]), y-origin[1]+round(shift[1])
    if x < 0 or y < 0 or x+w > image.shape[1] or y+h > image.shape[0]:
        raise ValueError("outside retained native frame")
    return image[y:y+h, x:x+w]


def registration_texture(image, origin=(0, 0)):
    roi = patch_box(image, WINDOW, origin)
    # Use the bright flake silhouette to locate the feature across WB and iris changes.
    gray = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY).astype(np.float32)
    dx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
    dy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
    return cv2.magnitude(dx, dy)


def measure(paths, reference, boxes, interiors, origin=(0, 0)):
    h, w = reference.shape
    window = cv2.createHanningWindow((w, h), cv2.CV_32F)
    patches = {label: [] for label in (*boxes,*interiors)}
    shifts, profiles = [], []
    for path in paths:
        image = read_image(path)
        view = registration_texture(image, origin)
        shift, response = cv2.phaseCorrelate(reference.copy(), view, window)
        if response < .25 or not np.isfinite(shift).all() or np.linalg.norm(shift)>12:
            raise ValueError(f"unverified registration: shift={shift}, response={response:.3f}")
        shifts.append([*shift, response])
        for label, box in boxes.items():
            patches[label].append(patch_box(image, box, origin, shift))
        for label,(yy,xx) in interiors.items():
            y = yy-origin[1]+round(shift[1])
            x = xx-origin[0]+round(shift[0])
            if y.min()<0 or x.min()<0 or y.max()>=image.shape[0] or x.max()>=image.shape[1]:
                raise ValueError(f"{label} is outside retained native frame")
            patches[label].append(image[y,x,None,:])
        profiles.append(patch_box(image, (2365, 919, 6, 65), origin, shift).mean(1))
    oxide = np.asarray(patches["right oxide"], dtype=float)
    anchor = oxide.mean((1,2))
    if (anchor<=0).any():
        raise ValueError("nonpositive local oxide reference")
    rows = []
    for label, values in patches.items():
        native = np.asarray(values, dtype=float)
        normalization = anchor if label in BOXES else np.asarray(patches["0L"]).mean((1,2))
        if (normalization<=0).any():
            raise ValueError("nonpositive local oxide reference")
        contrast = 100*(native/normalization[:,None,None]-1)
        spatial = contrast.mean(0).reshape(-1,3)
        temporal = contrast.mean((1,2))
        mean_signal = native.mean((0,1,2))
        noise = (np.diff(native,axis=0).std((1,2)).mean(0)/np.sqrt(2)
                 if len(native)>1 else np.full(3,np.nan))
        rows.append(dict(region=label, frames=len(native), rgb_dn=mean_signal.tolist(),
                         contrast_rgb_pct=temporal.mean(0).tolist(),
                         quantiles_rgb_pct=np.percentile(spatial,[5,50,95],axis=0).tolist(),
                         spatial_covariance_pp2=np.cov(spatial,rowvar=False).tolist(),
                         repeat_sd_pp=temporal.std(0,ddof=1).tolist() if len(native)>1 else None,
                         paired_noise_pct=np.divide(100*noise,mean_signal,out=np.zeros(3),where=mean_signal>0).tolist()
                         if len(native)>1 else None,
                         clipped_rgb_fraction=(native==255).mean((0,1,2)).tolist()))
    return rows, shifts, np.mean(100*(np.asarray(profiles)/anchor[:,None]-1),axis=0)


def wb_response(rows, out):
    results = []
    fig,axes = pyplot().subplots(1,2,figsize=(9,3.8),layout="constrained")
    for channel,ax in zip((0,2),axes,strict=True):
        fixed = 2 if channel==0 else 0
        selected = {}
        for row in rows:
            if ("annotated-chain" in row["source"] and "white-balance_" in row["source"]
                    and row["region"]=="0L" and row["wb_rgb"][fixed]==(195 if channel==0 else 246)
                    and max(row["clipped_rgb_fraction"])==0):
                selected.setdefault(row["wb_rgb"][channel],row)
        codes = sorted(selected)
        if len(codes)<2:
            continue
        means = np.array([selected[code]["rgb_dn"] for code in codes])
        noise = [selected[code]["paired_noise_pct"][channel] for code in codes]
        slopes, intercepts = np.polyfit(codes,means,1)
        residual = means-(np.asarray(codes)[:,None]*slopes+intercepts)
        span_pct = 100*np.ptp(means,axis=0)/means[np.argmin(np.abs(np.asarray(codes)-(246 if channel==0 else 195)))]
        results.append(dict(channel="RGB"[channel],codes=codes,slope_rgb_dn_per_code=slopes.tolist(),
                            intercept_rgb_dn=intercepts.tolist(),fit_rms_rgb_dn=np.sqrt((residual**2).mean(0)).tolist(),
                            signal_span_rgb_pct=span_pct.tolist(),paired_noise_pct=noise))
        ax.plot(codes,means[:,channel],"o-",label="Oxide mean")
        ax.set(xlabel=f"{'RGB'[channel]} white balance code",ylabel="Unsaturated mean (DN)")
        noise_ax = ax.twinx()
        noise_ax.plot(codes,noise,"s--",color="#a84c22")
        noise_ax.set_ylabel("Pair-difference noise / mean (%)",color="#a84c22")
    write_json(out/"wb-response.json",results)
    fig.savefig(out/"wb-response.png",dpi=150)
    pyplot().close(fig)


def historical_intermediate(history, out):
    site = history_path(history, "2026-12-07/flake-0002-183320")
    if not (site/"progress.json").is_file():
        return
    flake_box = (1498,910,24,20)
    oxide_box = (1630,898,24,20)
    results = []
    for row in read(site/"progress.json")["records"]:
        if row.get("objective")!=20 or row["kind"]!="image":
            continue
        image = read_image(site/row["file"])
        flake = patch_box(image,flake_box).mean((0,1))
        oxide = patch_box(image,oxide_box).mean((0,1))
        results.append(dict(source=str((site/row["file"]).relative_to(history)),layer="unverified",
                            iris_mm=row["aperture_mm"],exposure_ms=row["exposure_us"]/1000,gain=row["gain"],
                            flake_box_xywh=flake_box,oxide_box_xywh=oxide_box,
                            contrast_rgb_pct=(100*(flake/oxide-1)).tolist()))
    write_rows(out/"historical-intermediate.csv",results)


def replay(root, out):
    _, records = ref_data(root)
    sample = read_image(records[1.2][1][0])
    reference = registration_texture(sample)
    truth, evidence = masks_from_archive(root, sample.shape[:2])
    boxes = dict(BOXES)
    boxes.update({label: tuple(box) for label,box in evidence["boxes"].items()})
    interiors = {f"{layer}L eroded mask":np.where(distance_transform_edt(truth==layer)>3)
                 for layer in (1,2,5)}
    conditions = []
    for path in sorted((root/"layers").glob("annotated-*/*/samples/frames.json")):
        result = read(path.parent.parent/"result.json")
        frames = read(path)["frames"]
        optics = result["context"]["optics"]
        conditions.append((path, optics["aperture_mm"], result["exposure_us"],
                           frames[0]["metadata"]["recorded_camera_profile"]["white_balance_rgb"],
                           [path.parent/r["path"] for r in frames], (0,0)))
    for path in sorted([*(root/"reviews").glob("*/*/results.json"), *root.glob("exposure_*/results.json")]):
        if not path.parent.name.startswith(("white-balance_", "exposure_")):
            continue
        for setting in read(path)["settings"]:
            iris = None if path.parent.parent==root else 1.2
            conditions.append((path, iris, setting["exposure_us"], setting["white_balance_rgb"],
                               [path.parent/r["image"] for r in setting["frames"]], (0,0)))
    coverage, rows, boundaries, separation = [], [], [], []
    for path, iris, exposure, wb, paths, origin in conditions:
        setup = dict(source=str(path.parent.relative_to(root)), iris_mm=iris, exposure_ms=exposure/1000, wb_rgb=wb)
        try:
            values, shifts, profile = measure(paths, reference, boxes, interiors, origin)
        except (ValueError, OSError) as exc:
            coverage.append(dict(setup, status="unavailable", reason=str(exc)))
            continue
        rows.extend(dict(setup, **values_row) for values_row in values)
        regions = {row["region"]: row for row in values}
        oxide = np.asarray(regions["0L"]["rgb_dn"])
        for lower,upper in (("0L","1L eroded mask"),("1L eroded mask","2L eroded mask")):
            a,b = regions[lower],regions[upper]
            if a["paired_noise_pct"] is None or b["paired_noise_pct"] is None:
                continue
            noise_a = np.asarray(a["paired_noise_pct"])*a["rgb_dn"]/oxide
            noise_b = np.asarray(b["paired_noise_pct"])*b["rgb_dn"]/oxide
            gap = np.subtract(b["contrast_rgb_pct"],a["contrast_rgb_pct"])
            usable = np.maximum(a["clipped_rgb_fraction"],b["clipped_rgb_fraction"])==0
            noise = np.hypot(noise_a,noise_b)/np.sqrt(2)
            separation.append(dict(setup,layer_a=lower,layer_b=upper,gap_rgb_pp=gap.tolist(),
                                   temporal_cnr_rgb=[float(g/no) if good and no>0 else None
                                                     for g,no,good in zip(abs(gap),noise,usable,strict=True)]))
        boundaries.extend(dict(setup, native_y=919+i, rgb_pct=p.tolist()) for i,p in enumerate(profile))
        coverage.append(dict(setup,status="measured",registration_dx_dy_response=shifts))
    for path in sorted(root.glob("**/burst.json")):
        if "annotated" not in str(path.relative_to(root)):
            continue
        roi = read(path).get("roi_xywh") or [0,0,sample.shape[1],sample.shape[0]]
        x,y,w,h = roi
        covered = [label for label,(left,top,width,height) in BOXES.items()
                   if x<=left and y<=top and left+width<=x+w and top+height<=y+h]
        coverage.append(dict(source=str(path.parent.relative_to(root)), roi_xywh=roi,
                             regions_in_retained_crop=covered,status="coverage only"))
    write_rows(out/"terrace-contrasts.csv", rows)
    write_rows(out/"terrace-transect.csv", boundaries)
    write_rows(out/"wb-exposure-separation.csv", separation)
    write_json(out/"terrace-coverage.json",coverage)

    fig, axes = pyplot().subplots(1,3,figsize=(11,4.2),layout="constrained")
    axes[0].imshow(sample[710:1340,1100:2490])
    axes[0].set_title("Native 20× field excerpt")
    for x,y,w,h in ((1150,770,505,500),WINDOW):
        axes[0].add_patch(Rectangle((x-1100,y-710),w,h,fill=False,color="white",linewidth=.7))
    x,y,w,h = 1150,770,505,500
    axes[1].imshow(sample[y:y+h,x:x+w])
    overlay = np.zeros((h,w,4))
    for layer,color in enumerate(LAYER_COLORS):
        if layer:
            overlay[truth[y:y+h,x:x+w]==layer] = to_rgba(color,.7)
    axes[1].imshow(overlay)
    axes[1].set_title("Existing registered annotations")
    x,y,w,h = WINDOW
    axes[2].imshow(sample[y:y+h,x:x+w,0],cmap="gray",vmin=44,vmax=67)
    for label,(left,top,width,height) in BOXES.items():
        axes[2].add_patch(Rectangle((left-x,top-y),width,height,fill=False,color="#76e7ed"))
        axes[2].text(left-x+width+1,top-y+height/2,label,color="#76e7ed",fontsize=8)
    axes[2].set_title("Provisional sites · stretched red")
    for ax in axes:
        ax.set_axis_off()
    fig.savefig(out/"terrace-reference.png",dpi=160)
    pyplot().close(fig)
    wb_response(rows, out)
    historical_intermediate(root.parent, out)
    return rows


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    replay(args.archive,args.output)
