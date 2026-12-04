"""Compare the same operator-labelled flake patches at 20x, 50x and 100x."""
import csv
import json
from pathlib import Path
import sys

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.patches import Rectangle
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path.cwd()))
from Nikon_test.calibration.camera import processing_codes, white_balance_codes
from Nikon_test.calibration.images import read_image


BASE_CROP = np.s_[760:1230, 1190:1690]
PATCHES = {"A": ((170, 326), "monolayer"), "B": ((199, 354), "bilayer"),
           "C": ((274, 256), "monolayer")}
TRAIN = [(55,110), (285,140), (85,380), (380,354), (420,305), (475,180),
         (130,208), (232,196), (345,312), (430,252), (76,295), (125,368)]
CHECK = [(190,165), (328,371), (445,300), (60,250), (275,75)]
LIMIT = 12


def highpass(rgb):
    green = rgb[..., 1].astype(np.float32)
    return cv2.GaussianBlur(green, (0,0), 1.) - cv2.GaussianBlur(green, (0,0), 7.)


def register(reference, target, initial):
    """Refine the image-derived starting affine on a shared high-pass green crop."""
    initial = np.asarray(initial, dtype=np.float32)
    scale = np.linalg.norm(initial[:,0])
    target = cv2.GaussianBlur(target, (0,0), max(.7, scale*.37))
    warped = cv2.warpAffine(target, initial, (500,470), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR)
    x, y = 60, 45
    fit = np.s_[y:375,x:450]
    cc, delta = cv2.findTransformECC(
        highpass(reference)[fit].copy(), highpass(warped)[fit].copy(), np.eye(2,3,dtype=np.float32),
        cv2.MOTION_AFFINE, (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 100, 1e-6), None, 5)
    delta[:,2] += [x,y] - delta[:,:2] @ [x,y]
    matrix = initial @ np.vstack([delta,[0,0,1]])
    if cc < .75 or abs(np.linalg.norm(matrix[:,0])/scale - 1) > .05:
        raise ValueError(f"Image registration failed its correlation or scale check: {cc:g}")
    return matrix, float(cc)


def settings(path):
    with Image.open(path) as image:
        if "Description" in image.info:
            meta = json.loads(image.info["Description"])
        else:
            tags = json.loads(image.info["TIFF_metadata"])["tags"]
            desc = next(tag["value"] for tag in tags if tag["code"] == 270)
            if desc.startswith(r'{\"'):
                desc = desc.replace(r'\"', '"')
            meta = json.loads(desc)
    return dict(exposure_ms=meta["exposure_us"]/1000, gain=meta["gain"],
                wb=list(white_balance_codes(meta)), scene=processing_codes(meta)["scene"],
                frameshape=[meta["height"],meta["width"]],
                snapshot_objective=meta.get("viewer_snapshot",{}).get(
                    "stage_at_snapshot_request",{}).get("objective_magnification"))


def point(matrix, xy):
    return matrix[:,:2] @ xy + matrix[:,2]


def box(image, xy, half):
    x,y = np.rint(xy).astype(int)
    patch = image[y-half:y+half,x-half:x+half]
    if patch.shape[:2] != (2*half,2*half):
        raise ValueError(f"Patch is outside frame: {x}, {y}")
    return patch


def background_design(x, y, degree):
    shape = np.broadcast_shapes(np.shape(x), np.shape(y))
    terms = [np.ones(shape), x, y]
    if degree == 2:
        terms += [x*x, x*y, y*y]
    return np.stack(np.broadcast_arrays(*terms),axis=-1)


def measure(frames, matrix):
    """Compute contrast with a smooth per-channel fit to bare substrate medians."""
    scale = np.linalg.norm(matrix[:,0])
    half = int(round(8*scale))
    targets = {label: (point(matrix,xy), layer) for label,(xy,layer) in PATCHES.items()}
    checks = {f"S{i+1}": (point(matrix,xy),"bare substrate check") for i,xy in enumerate(CHECK)}
    training = [point(matrix,xy) for xy in TRAIN]
    average = np.mean(frames, axis=0)
    centers = np.array(training)
    origin = centers.mean(axis=0)
    normalized = (centers-origin)/(250*scale)
    samples = np.array([np.median(box(average,xy,half),axis=(0,1)) for xy in training])
    errors = []
    for degree in (1,2):
        design = background_design(*normalized.T,degree)
        # Diagonal of the regression projection gives leave-one-out residuals.
        fit = np.linalg.pinv(design)
        residual = samples-design @ (fit@samples)
        leverage = np.einsum("ni,in->n",design,fit)
        errors.append(np.median(np.abs(residual/(1-leverage[:,None])/samples)))
    degree = 2 if errors[1] < .85*errors[0] else 1
    design = background_design(*normalized.T,degree)
    model, *_ = np.linalg.lstsq(design,samples,rcond=None)
    yy,xx = np.ogrid[:average.shape[0],:average.shape[1]]
    x,y = (xx-origin[0])/(250*scale),(yy-origin[1])/(250*scale)
    coefficients = model.astype(np.float32)
    substrate = (coefficients[0] + x[...,None]*coefficients[1] + y[...,None]*coefficients[2])
    if degree == 2:
        substrate += (x*x)[...,None]*coefficients[3] + (x*y)[...,None]*coefficients[4] + (y*y)[...,None]*coefficients[5]
    substrate = np.maximum(1,substrate).astype(np.float32)
    contrast = 100*(average/substrate-1)
    records = []
    for label,(xy,layer) in (targets | checks).items():
        local_base = box(substrate,xy,half)
        values = np.array([(100*(box(frame,xy,half)/local_base-1)).mean(axis=(0,1)) for frame in frames])
        per_pixel_sd = np.std(np.stack([box(frame,xy,half) for frame in frames]),axis=0,ddof=1) if len(frames)>1 else None
        for i,ch in enumerate("RGB"):
            records.append(dict(region=label, operator_layer=layer, x_native=xy[0],y_native=xy[1],side_px=half*2,
                                channel=ch, substrate_dn=local_base[...,i].mean(), contrast_pct=values[:,i].mean(),
                                roi_frame_sd_pp=values[:,i].std(ddof=1) if len(frames)>1 else None,
                                single_pixel_temporal_sd_pp=(100*per_pixel_sd[...,i]/local_base[...,i]).mean()
                                if per_pixel_sd is not None else None))
    return contrast, records, targets, checks, training, half, degree


def show(output, label, title, raw, matrix, measured, radius):
    contrast, _, targets, checks, training, half, _ = measured
    h,w = raw.shape[:2]
    corners = np.array([point(matrix,xy) for xy in ((30,40),(490,40),(30,435),(490,435))])
    x0,y0 = np.maximum(0,np.floor(corners.min(axis=0)).astype(int))
    x1,y1 = np.minimum([w,h],np.ceil(corners.max(axis=0)).astype(int))
    # Keep every named substrate patch visible in the plotted crop.
    pts = np.array([*training,*(xy for xy,_ in checks.values())])
    x0,y0 = np.maximum(0,np.minimum([x0,y0],(pts.min(axis=0)-2*half).astype(int)))
    x1,y1 = np.minimum([w,h],np.maximum([x1,y1],(pts.max(axis=0)+2*half).astype(int)))
    crop = np.s_[y0:y1,x0:x1]
    sigma = max(1.2,np.linalg.norm(matrix[:,0])*.65)
    # Detect thin luminance ridges and apply only a small native-pixel safety margin.
    local = contrast[crop]
    flat = cv2.GaussianBlur(contrast,(0,0),sigma)
    floor = np.maximum(2.,np.percentile(np.concatenate([
        np.abs(box(flat,xy,half)).reshape(-1,3) for xy,_ in checks.values()]),99,axis=0))
    candidate = (np.abs(flat[crop]) > floor).any(axis=2).astype(np.uint8)
    open_size = 3 + 2*(radius-1)
    candidate = cv2.morphologyEx(candidate,cv2.MORPH_OPEN,np.ones((open_size,open_size),np.uint8))
    edge_luma = cv2.GaussianBlur(cv2.cvtColor(contrast,cv2.COLOR_RGB2GRAY),(0,0),max(1.6,sigma))
    edge_input = np.uint8(np.clip(128+edge_luma*5,0,255))
    gx = cv2.Sobel(edge_input,cv2.CV_32F,1,0)
    gy = cv2.Sobel(edge_input,cv2.CV_32F,0,1)
    strength = cv2.magnitude(gx,gy)
    bare_gradients = np.concatenate([box(strength,xy,half).ravel() for xy,_ in checks.values()])
    high = max(60,2.5*np.percentile(bare_gradients,99.5))
    edge_lines = cv2.Canny(edge_input[crop].copy(),high/2,high,L2gradient=True)
    band = cv2.dilate(edge_lines,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(radius*2+1,)*2)) > 0
    kept = candidate.astype(bool) & ~band
    cv2.imwrite(str(output/f"{label}-candidate-mask.png"),kept.astype(np.uint8)*255)
    fig,axes = plt.subplots(2,4,figsize=(14,7.8),layout="constrained")
    original = axes[0,0]
    original.imshow(raw[crop]/255)
    for name,(xy,layer) in targets.items():
        x,y = xy-[x0,y0]
        original.add_patch(Rectangle((x-half,y-half),2*half,2*half,fill=False,ec="white",lw=1))
        original.text(x+half+4,y-half,name+(" · 2L" if layer=="bilayer" else " · 1L"),color="white",fontsize=8)
    for points,color in [(training,"#b2eef0"),([xy for xy,_ in checks.values()],"#f7cf80")]:
        for xy in points:
            x,y = xy-[x0,y0]
            original.add_patch(Rectangle((x-half,y-half),2*half,2*half,fill=False,ec=color,lw=.8,ls="--"))
    original.set_title("RGB · cyan substrate fit, gold check")
    for idx,(ch,color) in enumerate(zip("RGB",("#ff3333","#39d746","#517aff"))):
        axis = axes[0,idx+1]
        cmap = LinearSegmentedColormap.from_list(ch,["#ecdaba","#26262a",color])
        im = axis.imshow(local[...,idx],cmap=cmap,vmin=-LIMIT,vmax=LIMIT,interpolation="nearest")
        axis.set_title(f"{ch} · signed contrast")
        fig.colorbar(im,ax=axis,orientation="horizontal",shrink=.75,ticks=[-12,0,12],label="Contrast (%)")
    axes[1,0].imshow(np.clip(local/LIMIT,0,1))
    axes[1,0].set_title("Brighter per channel")
    axes[1,1].imshow(np.clip(-local/LIMIT,0,1))
    axes[1,1].set_title("Darker per channel")
    axes[1,2].imshow(kept,cmap="gray",vmin=0,vmax=1)
    axes[1,2].set_title("Contrast candidate mask")
    axes[1,3].imshow(band,cmap="gray",vmin=0,vmax=1)
    axes[1,3].set_title(f"Edge veto · ±{radius} native px")
    for axis in axes.flat:
        axis.set_xticks([])
        axis.set_yticks([])
    fig.suptitle(title)
    fig.savefig(output/f"{label}-rgb-contrast.png",dpi=150)
    plt.close(fig)
    return dict(crop_xyxy=[int(x0),int(y0),int(x1),int(y1)],mask_floor_pct=floor.tolist(),
                edge_veto_radius_px=radius,edge_veto_percent=float(band.mean()*100))


def main(day):
    raw = day/"flake-session-20261202"
    output = Path(__file__).resolve().parent/"contrast-by-objective"
    output.mkdir(exist_ok=True)
    first = sorted((raw/"dither20/blue-flake").glob("01-*.png"))
    second = sorted((raw/"dither20/blue-flake").glob("26-*.png"))
    gain = np.load(raw/"dither20-reverse-review/full-gain.npy",allow_pickle=False)[BASE_CROP]
    template = read_image(first[0])[BASE_CROP]
    original = [read_image(path)[BASE_CROP].astype(np.float32) for path in first]
    end = [read_image(path)[BASE_CROP].astype(np.float32) for path in second]
    shift,_ = cv2.phaseCorrelate(highpass(np.mean(original,axis=0)),highpass(np.mean(end,axis=0)),
                                  cv2.createHanningWindow((500,470),cv2.CV_32F))
    affine = np.float32([[1,0,-shift[0]],[0,1,-shift[1]]])
    visits = [a*gain[...,None] for a in original]
    visits += [cv2.warpAffine(a*gain[...,None],affine,(500,470),borderMode=cv2.BORDER_REPLICATE) for a in end]
    groups = [
        ("20x",20,[*first,*second],None,1),
        ("50x",50,[day/"snapshot_0001.png"],[[2.488,-.001,464],[-.003,2.488,565]],2),
        ("100x",100,[day/"snapshot_00001.png"],[[5.019,.004,53],[-.001,5.019,71]],3),
        ("50x-balanced-burst",50,sorted((raw/"unfiltered-50x-balanced").glob("rgb_*.png")),
         [[2.488,-.001,470],[-.003,2.488,565]],None),
        ("50x-wb100-burst",50,sorted((raw/"unfiltered-50x").glob("rgb_*.png")),
         [[2.486,-.002,470],[-.0036,2.487,565]],None),
        ("100x-wb100-burst",100,sorted((raw/"unfiltered-100x").glob("rgb_*.png")),
         [[5.019,.004,47],[-.001,5.019,65]],None),
    ]
    records, sources = [], []
    for label,mag,paths,initial,radius in groups:
        meta = settings(paths[0])
        if mag==20:
            frames, matrix, corr = visits,np.eye(2,3),None
            raw_mean = np.mean(original,axis=0)
        else:
            frames = [read_image(path).astype(np.float32) for path in paths]
            raw_mean = np.mean(frames,axis=0)
            matrix,corr = register(template,raw_mean,initial)
            if meta["snapshot_objective"] is not None:
                assert meta["snapshot_objective"] == mag
        measured = measure(frames,matrix)
        source = dict(dataset=label, objective=mag, frames=len(paths), profile=meta, correlation=corr,
                      canonical_to_image=matrix.tolist(), source_frame_paths=[str(path) for path in paths],
                      correction="20x common dither flat field" if mag==20 else None,
                      substrate_model={1:"local plane",2:"local quadratic"}[measured[-1]],
                      frame_origin_native_px=[1190,760] if mag==20 else [0,0])
        if radius is not None:
            title = f"{mag}× · same flake locations · R/G/B contrast versus nearby bare SiO₂\n"
            title += ("Two visits × five frames, common flat field" if mag==20 else
                      "Original snapshot, WB "+"/".join(map(str,meta["wb"]))+" · local substrate fit")
            source.update(show(output,label,title,raw_mean,matrix,measured,radius))
        sources.append(source)
        for row in measured[1]:
            row = dict(dataset=label, frames=len(paths), **row)
            if mag==20:
                row["x_native"] += 1190
                row["y_native"] += 760
            records.append(row)
        print(label,meta,"registration",corr,"edge area",source.get("edge_veto_percent"),source["substrate_model"])
        for name in PATCHES:
            print(name, [(r["channel"],round(float(r["contrast_pct"]),2),round(float(r["substrate_dn"]),1))
                         for r in measured[1] if r["region"]==name])
        print("max absolute substrate check",max(abs(float(r["contrast_pct"])) for r in measured[1] if r["region"].startswith("S")))
    with (output/"matched-rgb-contrast.csv").open("w",newline="",encoding="utf-8") as file:
        writer=csv.DictWriter(file,fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)
    (output/"sources-and-registration.json").write_text(json.dumps(sources,indent=2),encoding="utf-8")


if __name__ == "__main__":
    cv2.setNumThreads(3)
    main(Path(sys.argv[1]))


