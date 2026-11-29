"""Estimate RGB field shading from registered 5× overlaps and rebuild the mosaic."""

import argparse
from pathlib import Path, PureWindowsPath
import json

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


# Render at the approximately quarter-sensor scale of the archived overview.
DECIMATION = 4
TERMS = [(i, n-i) for n in range(1, 5) for i in range(n+1)]


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def basis(x, y):
    return np.column_stack([x**a*y**b for a,b in TERMS])


def load_survey(session):
    survey = session / "chip-edge-focus/survey-5x"
    run = read_json(survey / "run.json")["tiles"]
    reg = read_json(survey / "registered/registration.json")
    calibration = read_json(session / "optics-primary/5x-repeat-review.json")["geometry"]
    xy = np.array([t["actual"]["stage_mm"] for t in run])
    sensor = (xy-xy[0]) @ np.linalg.inv(calibration["pixel_to_stage_um"]).T * 1000
    positions = (sensor + 2*np.asarray(reg["per_tile_correction_sensor_px"])) / DECIMATION
    positions -= positions.min(axis=0)
    tiles = []
    for t in run:
        frames = []
        for name in t["images"]:
            original = cv2.imread(str(survey / "tiles" / PureWindowsPath(name).name),
                                  cv2.IMREAD_UNCHANGED)
            if original is None or original.shape != (2048,2880,3) or original.dtype != np.uint8:
                raise ValueError(f"Unexpected original tile: {name}")
            frames.append(cv2.resize(original.astype(np.float32),
                                    (2880//DECIMATION,2048//DECIMATION), interpolation=cv2.INTER_AREA))
        tiles.append(np.mean(frames,axis=0)[:,:,::-1].copy())
    seams = sorted({tuple(sorted((m["i"],m["j"]))) for m in reg["matches"]})
    original = cv2.imread(str(survey / "registered/mosaic.png"),cv2.IMREAD_COLOR)
    if original is None:
        raise ValueError("The archived registered mosaic is required")
    return tiles,positions,seams,original[:,:,::-1].copy()


def locate_on_reference(tiles,positions,reference):
    """Locate the sensor field on the archived mosaic for shading projection."""
    def detail(rgb):
        g = cv2.cvtColor(rgb.astype(np.float32),cv2.COLOR_RGB2GRAY)
        return g-cv2.GaussianBlur(g,(0,0),5)

    dest = detail(reference)
    choices = []
    margin_x,margin_y = 85,65
    for tile,(x,y) in zip(tiles,positions,strict=True):
        h,w = tile.shape[:2]
        patch = detail(tile)[margin_y:h-margin_y,margin_x:w-margin_x]
        x,y = np.rint([x,y]).astype(int)
        x0,y0 = max(0,x+margin_x-120),max(0,y+margin_y-120)
        x1,y1 = min(dest.shape[1],x+w-margin_x+120),min(dest.shape[0],y+h-margin_y+120)
        c = cv2.matchTemplate(dest[y0:y1,x0:x1],patch,cv2.TM_CCOEFF_NORMED)
        _,score,_,(u,v) = cv2.minMaxLoc(c)
        choices.append((u+x0-margin_x,v+y0-margin_y,score))
    choices = np.array(choices)
    # A smooth mismatch against the preliminary placements identifies ambiguous
    # lattice repeats. Keep the archive matches where they agree with this fit.
    design = np.c_[positions,np.ones(len(positions))]
    good = choices[:,2]>.5
    for _ in range(4):
        affine = np.linalg.lstsq(design[good],choices[good,:2],rcond=None)[0]
        predicted = design@affine
        good = (choices[:,2]>.5)&(np.linalg.norm(choices[:,:2]-predicted,axis=1)<5)
    if np.count_nonzero(good)<40:
        raise ValueError("Too few tiles located on archived registered mosaic")
    return np.where(good[:,None],choices[:,:2],predicted),good,choices[:,2]


def overlap_data(tiles, positions, seams):
    h,w = tiles[0].shape[:2]
    smooth = [cv2.GaussianBlur(t,(0,0),2) for t in tiles]
    quiet = [np.max(cv2.dilate(t,np.ones((9,9),np.uint8))-
                    cv2.erode(t,np.ones((9,9),np.uint8)),axis=2)
             for t in smooth]
    samples = []
    for i,j in seams:
        offset = positions[j]-positions[i]
        x0,y0 = np.ceil(np.maximum(offset,0)+6).astype(int)
        x1,y1 = np.floor(np.minimum(offset,0)+(w,h)-6).astype(int)
        x,y = np.meshgrid(np.arange(x0,x1,8),np.arange(y0,y1,8))
        if not x.size:
            continue
        nx,ny = (x-offset[0]).astype(np.float32),(y-offset[1]).astype(np.float32)
        a = smooth[i][y,x]
        b = cv2.remap(smooth[j],nx,ny,cv2.INTER_LINEAR)
        qb = cv2.remap(quiet[j],nx,ny,cv2.INTER_LINEAR)
        mask = ((quiet[i][y,x]<4) & (qb<4) & np.all((a>65)&(b>65)&(a<180)&(b<180),axis=2))
        if np.count_nonzero(mask)<50:
            continue
        x,y,nx,ny = [p[mask] for p in (x,y,nx,ny)]
        X = basis(2*x/(w-1)-1,2*y/(h-1)-1)-basis(2*nx/(w-1)-1,2*ny/(h-1)-1)
        samples.append((i,j,X,np.log(a[mask]/b[mask])))
    return samples


def fit(samples):
    X = np.concatenate([s[2] for s in samples])
    y = np.concatenate([s[3] for s in samples]).mean(axis=1)
    c = np.linalg.lstsq(X,y,rcond=None)[0]
    for _ in range(6):
        residual = y-X@c
        scale = max(1e-4,1.4826*np.median(np.abs(residual-np.median(residual))))
        weight = np.sqrt(np.minimum(1,1.5*scale/np.maximum(abs(residual),1e-12)))
        c = np.linalg.lstsq(X*weight[:,None],y*weight,rcond=None)[0]
    return c


def validate(samples):
    rows = []
    order = np.random.default_rng(27).permutation(len(samples))
    for test in np.array_split(order,5):
        hold = set(test)
        coef = fit([s for i,s in enumerate(samples) if i not in hold])
        for i in test:
            a,b,x,values = samples[i]
            rows.append({"tiles":[int(a)+1,int(b)+1],"patches":len(values),
                         "before_pct": (100*np.median(abs(np.expm1(values)),axis=0)).tolist(),
                         "after_pct": (100*np.median(abs(np.expm1(values-(x@coef)[:,None])),axis=0)).tolist()})
    return rows


def render(reference, positions, gain):
    h,w = gain.shape
    height,width = reference.shape[:2]
    yy,xx = np.indices((h,w))
    weight = np.minimum.reduce([xx+1,w-xx,yy+1,h-yy, np.full((h,w),90)]).astype(np.float32)/90
    total = np.zeros((height,width),np.float32)
    shading = total.copy()
    for x,y in positions:
        ix,iy = int(np.floor(x)),int(np.floor(y))
        xf,yf = x-ix,y-iy
        transform = np.array([[1,0,xf],[0,1,yf]],np.float32)
        left,top = max(ix,0),max(iy,0)
        right,bottom = min(ix+w+1,width),min(iy+h+1,height)
        area = np.s_[top:bottom,left:right]
        part = np.s_[top-iy:bottom-iy,left-ix:right-ix]
        total[area] += cv2.warpAffine(weight,transform,(w+1,h+1))[part]
        shading[area] += cv2.warpAffine(weight/gain,transform,(w+1,h+1))[part]
    correction = np.divide(total,shading,out=np.ones_like(total),where=shading>1e-6)
    # Use one multiplier and limit it before export wherever an RGB channel
    # would clip. No pixel is moved, warped, or blended with another pixel.
    peak = reference.max(axis=2).astype(np.float32)
    correction = np.minimum(correction,255/np.maximum(peak,1))
    return reference.astype(np.float32)*correction[:,:,None]


def local_rgb_contrast(tiles,gain):
    """Compare red feature cores with the immediately surrounding substrate."""
    changes = []
    iy,ix = np.indices((15,15))-7
    ring = (np.maximum(abs(ix),abs(iy)) >= 4)
    for tile in tiles:
        red = tile[:,:,0]-tile[:,:,1]
        activity = red-cv2.medianBlur(red,5)
        maxima = (activity>10)&(activity==cv2.dilate(activity,np.ones((15,15),np.uint8)))
        for y,x in np.argwhere(maxima[7:-7,7:-7])+7:
            frame = tile[y-7:y+8,x-7:x+8]
            surface = frame[ring]
            base = np.median(surface,axis=0)
            if np.any(base<90) or np.any(base>145) or np.any(np.std(surface,axis=0)>2):
                continue
            corrected = frame*gain[y-7:y+8,x-7:x+8,None]
            before = frame[7,7]/base
            after = corrected[7,7]/np.median(corrected[ring],axis=0)
            changes.append(abs(after-before)*100)
    return {
        "red_feature_count": len(changes),
        "abs_contrast_change_pct_points_median_rgb": np.median(changes,axis=0).tolist() if changes else None,
        "abs_contrast_change_pct_points_p90_rgb": np.percentile(changes,90,axis=0).tolist() if changes else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session",type=Path)
    args = parser.parse_args()
    out = Path(__file__).resolve().parent
    tiles,initial,seams,before = load_survey(args.session)
    positions,located,scores = locate_on_reference(tiles,initial,before)
    samples = overlap_data(tiles,positions,seams)
    print(f"{len(tiles)} tile pairs, {len(samples)} usable seams, {sum(len(s[3]) for s in samples)} patches",flush=True)
    rows = validate(samples)
    coef = fit(samples)
    h,w = tiles[0].shape[:2]
    x,y = np.meshgrid(np.linspace(-1,1,w),np.linspace(-1,1,h))
    gain = np.exp(-(basis(x.ravel(),y.ravel())@coef).reshape(h,w)).astype(np.float32)
    after = render(before,positions,gain)
    saturation = np.count_nonzero(after.max(axis=2)>255.001)
    assert saturation == 0 and after.shape == before.shape
    # Check chromaticity before the final 8-bit quantization.
    np.testing.assert_allclose(after[:,:,0]*before[:,:,1],after[:,:,1]*before[:,:,0],atol=.015,rtol=0)
    np.testing.assert_allclose(after[:,:,2]*before[:,:,1],after[:,:,1]*before[:,:,2],atol=.015,rtol=0)
    contrast = local_rgb_contrast(tiles,gain)
    print("Local feature contrast:",contrast,flush=True)
    for name in ("before_pct","after_pct"):
        vals = np.array([r[name] for r in rows])
        print(name,np.median(vals,axis=0),np.percentile(vals,90,axis=0),flush=True)
    print("gain min/max",gain.min(),gain.max(),flush=True)
    patch_width = 5  # At overview scale, 5 pixels represent 20 sensor pixels.
    stamper = np.ones((2*patch_width+1,2*patch_width+1),np.uint8)
    local_gain_change = float(np.max(cv2.dilate(gain,stamper)/cv2.erode(gain,stamper)-1))*100
    def rgb8(i):
        return np.rint(np.clip(i,0,255)).astype(np.uint8)
    cv2.imwrite(str(out/"mosaic-flatfield.png"),rgb8(after)[:,:,::-1].copy())
    fig,axes = plt.subplots(1,2,figsize=(12,6.8))
    fig.subplots_adjust(left=.025,right=.975,bottom=.065,top=.86,wspace=.045)
    fig.suptitle("5× mosaic · field shading correction",fontsize=21,weight="bold",y=.96)
    for ax,image,label in zip(axes,(before,after),("Archived registered mosaic","Same pixels · luminance correction"),strict=True):
        ax.imshow(rgb8(image))
        ax.set_title(label,fontsize=11)
        ax.axis("off")
    fig.savefig(out/"mosaic-flatfield-comparison.png",dpi=155)
    plt.close(fig)
    stats = {"tile_pairs":len(tiles),"overlap_samples":sum(len(s[3]) for s in samples),
             "usable_seams":len(samples),"comparison":"Five folds holding out whole seams",
             "shared_rgb_gain_min":float(gain.min()),"shared_rgb_gain_max":float(gain.max()),
             "mosaic_geometry":"Original registered raster; only pixel brightness changes",
             "tile_locations_matched_to_reference":int(np.count_nonzero(located)),
             "reference_match_scores":scores.tolist(),
             "archive_shape_px":list(before.shape),
             "local_rgb_contrast":contrast,
             "observed_rgb_change_in_local_gain_pct_max":local_gain_change,
             "before_median_seam_error_pct_rgb":np.median([r["before_pct"] for r in rows],axis=0).tolist(),
             "after_median_seam_error_pct_rgb":np.median([r["after_pct"] for r in rows],axis=0).tolist(),
             "shared_gain_coefficients":coef.tolist(),"basis_exponents":TERMS,"per_seam":rows}
    (out/"mosaic-flatfield-check.json").write_text(json.dumps(stats,indent=2)+"\n",encoding="utf8")


if __name__ == "__main__":
    main()
