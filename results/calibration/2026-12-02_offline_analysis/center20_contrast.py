"""Preliminary RGB contrast on two stationary 20x center visits."""
import csv
from pathlib import Path
import sys

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.patches import Rectangle
import numpy as np

OUT = Path(__file__).resolve().parent
ARCHIVE = Path(sys.argv[1])
sys.path.insert(0, str(Path.cwd()))
from Nikon_test.calibration.images import read_image

CROP = np.s_[760:1230, 1190:1690]
# Coordinates in the native crop. Keep patches inside terraces and away from bright rims.
TERRACES = {"A": (170, 326), "B": (199, 354), "C": (274, 256)}
BACKGROUND = [(55,110), (190,165), (285,140), (328,371), (85,380), (445,300),
              (420,412), (60,250), (175,415), (275,75), (475,180)]
TRAIN = BACKGROUND[::2]
TEST = BACKGROUND[1::2]
CHANNELS = ("R", "G", "B")
LIMIT = 12


def roi(array, center, half=8):
    x, y = center
    return array[..., y-half:y+half, x-half:x+half, :] if array.ndim == 4 else array[y-half:y+half, x-half:x+half]


def load_visit(number):
    root = ARCHIVE/"dither20/blue-flake"
    return np.stack([read_image(root/f"{number:02d}-{index}.png")[CROP].astype(np.float32)
                     for index in range(1,6)])


def local_contrast(frames, gain):
    """Fit a spatial plane to local substrate patch medians in each channel."""
    corrected = frames * gain[None, ..., None]
    average = corrected.mean(axis=0)
    design = np.array([[x,y,1] for x,y in TRAIN])
    rgb = np.array([np.median(roi(average,p), axis=(0,1)) for p in TRAIN])
    coeff, *_ = np.linalg.lstsq(design, rgb, rcond=None)
    yy, xx = np.indices(average.shape[:2])
    substrate = xx[...,None]*coeff[0] + yy[...,None]*coeff[1] + coeff[2]
    return (100*(corrected/substrate-1)).astype(np.float32)


def rgb_display(contrast, sign):
    return np.clip(sign*contrast/LIMIT, 0, 1)


def main():
    before, after = load_visit(1), load_visit(26)
    gain = np.load(ARCHIVE/"dither20-reverse-review/full-gain.npy", allow_pickle=False)[CROP]
    gray = [cv2.cvtColor(a.mean(axis=0), cv2.COLOR_RGB2GRAY) for a in (before,after)]
    h,w = gray[0].shape
    window = cv2.createHanningWindow((w,h), cv2.CV_32F)
    dxdy, response = cv2.phaseCorrelate(*gray, window)
    transform = np.float32([[1,0,-dxdy[0]], [0,1,-dxdy[1]]])
    a = local_contrast(before, gain)
    b = np.array([cv2.warpAffine(frame, transform, (w,h), borderMode=cv2.BORDER_REPLICATE)
                  for frame in local_contrast(after,gain)])
    avg_a, avg_b = a.mean(axis=0), b.mean(axis=0)
    combined = (avg_a+avg_b)/2
    rows = []
    for label, p in [*TERRACES.items(), *((f"substrate-{i+1}",p) for i,p in enumerate(TEST))]:
        for ci, ch in enumerate(CHANNELS):
            x = roi(a,p)[...,ci]
            y = roi(b,p)[...,ci]
            frames_a, frames_b = x.mean(axis=(1,2)), y.mean(axis=(1,2))
            rows.append(dict(region=label, center_x_native=1190+p[0], center_y_native=760+p[1],
                             channel=ch, before_pct=frames_a.mean(), after_pct=frames_b.mean(),
                             mean_pct=(frames_a.mean()+frames_b.mean())/2,
                             visit_difference_pp=frames_b.mean()-frames_a.mean(),
                             within_visit_frame_roi_sd_pp=float(np.sqrt((frames_a.var(ddof=1)+frames_b.var(ddof=1))/2)),
                             first_visit_per_pixel_temporal_sd_pp=float(x.std(axis=0,ddof=1).mean())))
    with (OUT/"center20-rgb-contrast.csv").open("w", newline="", encoding="utf-8") as file:
        writer=csv.DictWriter(file,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    smoothed = [cv2.GaussianBlur(avg,(0,0),2) for avg in (avg_a,avg_b)]
    background_abs = np.concatenate([np.abs(roi(avg,p)).reshape(-1,3) for avg in smoothed for p in TEST])
    cutoff = np.maximum(2, np.percentile(background_abs, 99, axis=0))
    agreement = ((np.abs(smoothed[0]) > cutoff) & (np.abs(smoothed[1]) > cutoff) &
                 (np.sign(smoothed[0]) == np.sign(smoothed[1])))
    mask = agreement.any(axis=2).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5,5),np.uint8))
    # Strong edge pixels and crop boundaries are unreliable for material contrast.
    clean = cv2.GaussianBlur(combined,(0,0),1.2)
    gx = np.abs(cv2.Sobel(clean,cv2.CV_32F,1,0,ksize=3,scale=1/8)).max(axis=2)
    gy = np.abs(cv2.Sobel(clean,cv2.CV_32F,0,1,ksize=3,scale=1/8)).max(axis=2)
    edges = cv2.dilate((np.maximum(gx,gy)>1.3).astype(np.uint8),np.ones((7,7),np.uint8)).astype(bool)
    mask[edges] = 0
    mask[:12] = mask[-12:] = 0
    mask[:,:12] = mask[:,-12:] = 0
    cv2.imwrite(str(OUT/"center20-candidate-mask.png"),255*mask)
    np.save(OUT/"center20-contrast-percent.npy",combined,allow_pickle=False)

    fig, grid = plt.subplots(2,4,figsize=(14,7.9),layout="constrained")
    ax=grid[0,0]
    ax.imshow(np.clip(before.mean(axis=0)/255,0,1))
    for label,(x,y) in TERRACES.items():
        ax.add_patch(Rectangle((x-8,y-8),16,16,fill=False,edgecolor="white",lw=1))
        ax.text(x+10,y-9,label,color="white",fontsize=9)
    for x,y in BACKGROUND:
        ax.add_patch(Rectangle((x-8,y-8),16,16,fill=False,edgecolor="#a5e0e0",lw=.8,ls="--"))
    ax.set_title("Original RGB · measurement patches")
    for ci,(letter,color) in enumerate(zip(CHANNELS,("#ff3030","#35de43","#5578ff"))):
        ax=grid[0,ci+1]
        cmap=LinearSegmentedColormap.from_list(letter,["#ecdaba","#26262a",color])
        im=ax.imshow(combined[...,ci],vmin=-LIMIT,vmax=LIMIT,cmap=cmap)
        fig.colorbar(im,ax=ax,orientation="horizontal",shrink=.75,ticks=[-12,0,12],label="Contrast (%)")
        ax.set_title(f"{letter} · signed contrast")
    grid[1,0].imshow(rgb_display(combined,1))
    grid[1,0].set_title("Brighter than local substrate")
    grid[1,1].imshow(rgb_display(combined,-1))
    grid[1,1].set_title("Darker than local substrate")
    grid[1,2].imshow(mask,cmap="gray",vmin=0,vmax=1)
    grid[1,2].set_title("Repeatable contrast mask")
    grid[1,3].imshow(edges,cmap="gray",vmin=0,vmax=1)
    grid[1,3].set_title("Strong edges excluded from mask")
    for ax in grid.flat:
        ax.set_xticks([])
        ax.set_yticks([])
    fig.suptitle("20× blue-flake center · RGB contrast relative to nearby substrate\n"
                 "Two visits, five frames each · common flat field · display clipped at ±12%")
    fig.savefig(OUT/"center20-rgb-contrast.png",dpi=155)
    print("Center revisit displacement (pixels), correlation response:", dxdy, response)
    print("Mask thresholds (percentage points):",cutoff)
    for row in rows:
        print(row["region"], row["channel"], *(round(float(row[k]),3) for k in (
            "mean_pct","visit_difference_pp","within_visit_frame_roi_sd_pp","first_visit_per_pixel_temporal_sd_pp")))


if __name__ == "__main__":
    main()
