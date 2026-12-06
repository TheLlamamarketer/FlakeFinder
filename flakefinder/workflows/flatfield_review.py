"""Offline sensor-coordinate flat-field calibration from translated RGB images."""

import argparse
import importlib.util
from pathlib import Path

import cv2
import numpy as np

from flakefinder.imaging.images import read_image, write_json
from flakefinder.calibration.map_recipe import read_recipe
from flakefinder.analysis.monday_products import ARCHIVE_ANALYSIS, registration, registration_evidence


TERMS = [(x, degree-x) for degree in range(1, 5) for x in range(degree+1)]


def basis(x, y, model):
    if model == "radial":
        r2 = x*x + y*y
        return np.stack((r2, r2*r2), axis=-1)
    return np.stack([x**a*y**b for a,b in TERMS], axis=-1)


def robust_fit(x, y):
    if len(x) < 10*len(x.T) or np.linalg.matrix_rank(x) < len(x.T) or np.linalg.cond(x) > 1000:
        raise ValueError("Insufficient independent overlap support for the shading model")
    c = np.linalg.lstsq(x, y, rcond=None)[0]
    for _ in range(3):
        error = y-x@c
        scale = np.maximum(1e-4, 1.4826*np.median(abs(error-np.median(error,axis=0)),axis=0))
        weights = np.sqrt(np.minimum(1, 1.5*scale/np.maximum(abs(error),1e-9)))
        c = np.stack([np.linalg.lstsq(x*w[:,None], v*w, rcond=None)[0]
                      for w,v in zip(weights.T,y.T,strict=True)],axis=1)
    return c


def average_frames(paths, dark=None, frame_limit=None):
    if not paths:
        raise ValueError("A planned site needs paths to its original captures")
    total = None
    quality = []
    thumbnails = []
    for path in paths:
        pixels = read_image(path)
        if pixels.ndim != 3 or pixels.shape[2] != 3 or pixels.dtype != np.uint8:
            raise ValueError(f"Expected original RGB24 pixels in {path}")
        thumb = cv2.resize(pixels, (min(960,pixels.shape[1]), min(684,pixels.shape[0])),
                           interpolation=cv2.INTER_AREA)
        mono = cv2.cvtColor(thumb, cv2.COLOR_RGB2GRAY).astype(np.float32)
        detail = mono-cv2.GaussianBlur(mono,(0,0),2)
        thumbnails.append(detail)
        quality.append(float(np.mean(detail*detail)))
    ref = int(np.argmax(quality))
    kept, shift, noise = [], [], []
    possible = []
    previous = None
    for i, path in enumerate(paths):
        dx,dy = (0.,0.)
        if i != ref and quality[ref] > .2:
            (dx,dy),_ = cv2.phaseCorrelate(thumbnails[ref].copy(),thumbnails[i].copy())
        shift.append(float(np.hypot(dx,dy)))
        if quality[ref] > .2 and (quality[i] < .80*quality[ref] or shift[-1] > .35):
            continue
        possible.append(i)
        if frame_limit is not None and len(kept)>=frame_limit:
            continue
        frame = read_image(path).astype(np.float32)
        sample = frame[::8,::8].copy()
        if previous is not None:
            valid = np.all((sample>12)&(sample<238)&(previous>12)&(previous<238),axis=2)
            if np.count_nonzero(valid)>=100:
                noise.append((np.std((sample-previous)[valid],axis=0)/np.sqrt(2)).tolist())
        previous = sample
        if total is None:
            total = frame
        else:
            total += frame
        kept.append(i)
    if frame_limit is not None and len(kept)<frame_limit:
        raise ValueError(f"{paths[0]} has {len(kept)} usable frames; requested {frame_limit}")
    total /= len(kept)
    if dark is not None:
        if dark.shape not in ((3,), total.shape) or not np.isfinite(dark).all():
            raise ValueError("Dark reference must match the RGB image or contain three channel offsets")
        total -= dark
    return total, dict(kept=kept, passed_quality=possible, scores=quality, shift_reduced_px=shift,
                       smear_assessable=quality[ref] > .2,
                       pair_difference_noise_dn=np.median(noise,axis=0).tolist() if noise else None)


def load(path, frame_limit=None):
    spec = read_recipe(path)
    base = path.parent/Path(spec.get("image_root","."))
    dark = np.load(base/spec["dark_npy"],allow_pickle=False) if spec.get("dark_npy") else None
    fields, evidence = [], []
    if len(spec["sites"])<6:
        raise ValueError("Supply at least six recorded fields")
    for site in spec["sites"]:
        image, quality = average_frames([base/name for name in site["images"]],dark,frame_limit)
        fields.append(image)
        evidence.append(dict(site=site["id"],**quality))
    h,w = fields[0].shape[:2]
    if len(fields) < 6 or any(img.shape != (h,w,3) for img in fields):
        raise ValueError("Supply at least six fields of the same sensor geometry")
    matrix = np.asarray(spec["pixel_to_stage_um"],float)
    stage = np.asarray([s["stage_mm"] for s in spec["sites"]],float)
    if matrix.shape != (2,2) or np.linalg.cond(matrix)>100 or not np.isfinite(stage).all():
        raise ValueError("Invalid stage geometry")
    pixels = np.linalg.solve(matrix, ((stage-stage[0])*1000).T).T
    small_wh = (min(w,576),min(h,410))
    ratio = np.array([w,h])/small_wh
    small = [cv2.resize(f,small_wh,interpolation=cv2.INTER_AREA) for f in fields]
    shift,links,seams = registration(small,pixels/ratio)
    connected = {idx for i,j,_,_ in links for idx in (i,j)}
    if len(connected)<6:
        raise ValueError("Insufficient image texture for registration. Use a textured chip or calibration sample")
    geom = registration_evidence(links,shift,ratio,matrix)
    geom.update(positions_sensor_px=(pixels+shift*ratio).tolist(),
                corrections_sensor_px=(shift*ratio).tolist(),
                texture_links=[dict(sites=[i,j], raw_delta_px=(delta*ratio).tolist(),
                    corrected_delta_px=((delta-shift[j]+shift[i])*ratio).tolist(),
                    response=float(response)) for i,j,delta,response in links])
    seams = [s for s in seams if set(s)<=connected]
    legacy_spec = importlib.util.spec_from_file_location("legacy_flatfield", ARCHIVE_ANALYSIS/"mosaic_flatfield.py")
    legacy = importlib.util.module_from_spec(legacy_spec)
    legacy_spec.loader.exec_module(legacy)
    old_samples = legacy.overlap_data(small,pixels/ratio+shift,seams)
    return spec, fields, pixels+shift*ratio, seams, evidence, geom, (legacy,old_samples)


def samples(fields, positions, seams):
    """Sample registered overlaps at native pixel coordinates without resizing the images."""
    h,w = fields[0].shape[:2]
    window = max(6, min(h,w)//36)
    packs = []
    for i,j in seams:
        dx,dy = positions[j]-positions[i]
        x0,y0 = np.ceil(np.maximum([dx,dy],0)+8).astype(int)
        x1,y1 = np.floor(np.minimum([dx,dy],0)+[w,h]-8).astype(int)
        x,y = np.meshgrid(np.arange(x0,x1,window),np.arange(y0,y1,window))
        if not x.size:
            continue
        a = fields[i][y,x]
        bx,by = (x-dx).astype(np.float32),(y-dy).astype(np.float32)
        b = cv2.remap(fields[j],bx,by,cv2.INTER_LINEAR)
        # Exclude dark, clipped or steeply textured pixels from the gain fit.
        local = np.maximum(abs(fields[i][y,x+2]-fields[i][y,x-2]).max(axis=2),
                           abs(fields[i][y+2,x]-fields[i][y-2,x]).max(axis=2))
        keep = np.all((a>12)&(a<238)&(b>12)&(b<238),axis=2) & (local<7)
        if keep.sum()<24:
            continue
        coords = np.column_stack((2*x[keep]/(w-1)-1,2*y[keep]/(h-1)-1,
                                  2*bx[keep]/(w-1)-1,2*by[keep]/(h-1)-1))
        packs.append((i,j,coords,np.log(a[keep]/b[keep])))
    return packs


def design(coords, model):
    ax,ay,bx,by = coords.T
    return basis(ax,ay,model)-basis(bx,by,model)


def reference_residual(coords, rgb, gain):
    h,w = gain.shape
    ax,ay,bx,by = coords.T
    def at(x,y):
        u,v = (x+1)*(w-1)/2,(y+1)*(h-1)/2
        i,j = np.floor(u).astype(int),np.floor(v).astype(int)
        k,l = np.minimum(i+1,w-1),np.minimum(j+1,h-1)
        return ((1-(v-j))*((1-(u-i))*gain[j,i]+(u-i)*gain[j,k])
                +(v-j)*((1-(u-i))*gain[l,i]+(u-i)*gain[l,k]))
    return rgb + np.log(at(ax,ay)/at(bx,by))[:,None]


def metric(packs, model, coef, gain=None):
    rows = []
    zones = {"center":[], "side":[], "corner":[]}
    for i,j,x,y in packs:
        residual = (reference_residual(x,y,gain) if gain is not None
                    else y if coef is None else y-design(x,model)@coef)
        brightness = 100*abs(np.expm1(residual.mean(axis=1)))
        a,b = abs(x[:,:2]),abs(x[:,2:])
        corner = np.all(a>.70,axis=1) | np.all(b>.70,axis=1)
        side = (~corner) & (np.any(a>.70,axis=1) | np.any(b>.70,axis=1))
        center = np.all(a<.50,axis=1) | np.all(b<.50,axis=1)
        for label,valid in zip(zones,(center,side,corner),strict=True):
            if np.any(valid):
                zones[label].append(float(np.median(brightness[valid])))
        rows.append(dict(sites=[i,j], brightness_pct=float(np.median(brightness)),
                         rgb_pct=(100*np.median(abs(np.expm1(residual)),axis=0)).tolist(),
                         chromaticity_pct=(100*np.median(abs(np.expm1(
                             residual[:,[0,2]]-residual[:,[1,1]])),axis=0)).tolist()))
    return dict(pairs=len(rows), median_brightness_pct=float(np.median([r["brightness_pct"] for r in rows])),
                median_rgb_pct=np.median([r["rgb_pct"] for r in rows],axis=0).tolist(),
                median_rg_bg_pct=np.median([r["chromaticity_pct"] for r in rows],axis=0).tolist(),
                brightness_by_sensor_zone={key:dict(pairs=len(values), median_pct=float(np.median(values)))
                                           for key,values in zones.items() if values}) if rows else None


def fit(packs, model):
    x = np.concatenate([design(p[2], model) for p in packs])
    rgb = np.concatenate([p[3] for p in packs])
    return robust_fit(x, rgb if model=="rgb" else rgb.mean(axis=1,keepdims=True))


def native_gain(coef, shape, model):
    h,w = shape
    xs = np.linspace(-1,1,w)
    gain = np.empty((h,w,coef.shape[1]),np.float32)
    for i,y in enumerate(np.linspace(-1,1,h)):
        gain[i] = np.exp(-(basis(xs,np.full(w,y),model)@coef))
    return gain[...,0] if coef.shape[1]==1 else gain


def apply_gain(image, gain, dark=None):
    """Export floating-point relative intensity without clipping or RGB rescaling."""
    pixels = np.asarray(image,dtype=np.float32)
    if gain.shape != pixels.shape[:2] or np.any(~np.isfinite(gain)) or np.min(gain)<=0:
        raise ValueError("Use a positive shared gain with the original sensor dimensions")
    if dark is not None:
        pixels = pixels-dark
    return pixels*gain[...,None]


def evaluate(manifest, output, validation=None, reference=None, frame_limit=None):
    spec,fields,pos,seams,evidence,geom,legacy_data = load(manifest,frame_limit)
    packs = samples(fields,pos,seams)
    if not packs:
        raise ValueError("No qualified native overlap samples")
    h,w = fields[0].shape[:2]
    center_repeats = []
    stage = np.asarray([s["stage_mm"] for s in spec["sites"]])
    for i in range(len(fields)):
        for j in range(i+1,len(fields)):
            if np.linalg.norm(stage[i]-stage[j])<=.0005:
                a,b = (np.median(fields[k][::8,::8],axis=(0,1)) for k in (i,j))
                center_repeats.append(dict(sites=[i,j],difference_rgb_dn=(b-a).tolist()))
    del fields
    independent = None
    if validation is not None:
        other,frames,vpos,vseams,vevidence,vgeom,_ = load(validation)
        if other["objective"] != spec["objective"] or frames[0].shape[:2]!=(h,w):
            raise ValueError("Validation objective and sensor dimensions must match")
        independent = samples(frames,vpos,vseams)
        del frames
        if not independent:
            raise ValueError("Independent run has no qualified overlaps")
    output.mkdir(parents=True,exist_ok=False)
    # Whole field holdouts. Their pairs never enter any fit used to score them.
    hold = set(range(1,len(spec["sites"]),4))
    train = [p for p in packs if not hold.intersection(p[:2])]
    test = [p for p in packs if hold.intersection(p[:2])]
    keys = ("full", "center_3x3") if all("grid_rc" in s for s in spec["sites"]) else ("full",)
    result = dict(objective=spec["objective"], data=spec.get("provenance"), fields=len(spec["sites"]),
                  frame_quality=evidence, frames_per_fit_site=frame_limit, registration=geom, same_position_repeats=center_repeats,
                  holdout_sites=sorted(hold),
                  uncorrected=metric(test,"freeform",None), models={})
    if independent:
        result.update(independent_uncorrected=metric(independent,"freeform",None),
                      validation=dict(provenance=other.get("provenance"),frame_quality=vevidence,
                                      registration=vgeom))
    if reference is not None:
        gain = np.load(reference,allow_pickle=False)
        if gain.shape!=(h,w) or not np.isfinite(gain).all() or gain.min()<=0:
            raise ValueError("Uniform-reference gain must be a positive native-sized scalar map")
        result["uniform_reference"] = dict(holdout=metric(test,None,None,gain),
            independent=metric(independent,None,None,gain) if independent else None)
    for label in keys:
        indices = set(range(len(spec["sites"])))
        if label=="center_3x3":
            center = np.median([s["grid_rc"] for s in spec["sites"]],axis=0)
            indices = {i for i,s in enumerate(spec["sites"])
                       if np.max(abs(np.asarray(s["grid_rc"])-center))<=1}
        full = [p for p in packs if set(p[:2])<=indices]
        training = [p for p in train if set(p[:2])<=indices]
        entries = {}
        for model in ("radial","freeform","rgb"):
            if not training:
                continue
            try:
                c = fit(training,model)
                all_c = fit(full,model)
            except ValueError as exc:
                entries[model] = dict(error=str(exc))
                continue
            gain = native_gain(all_c,(h,w),model)
            entries[model] = dict(holdout=metric(test,model,c),coefficients=all_c.tolist(),
                                  normalization="gain equals 1 at the sensor center",
                                  gain_range=[float(gain.min()),float(gain.max())])
            if independent:
                entries[model]["independent"] = metric(independent,model,all_c)
            if model=="freeform":
                np.save(output/f"{label}-gain.npy",gain,allow_pickle=False)
            del gain
        legacy,old_samples = legacy_data
        old_full = [p for p in old_samples if set(p[:2])<=indices]
        old_train = [p for p in old_full if not hold.intersection(p[:2])]
        if old_train:
            x = np.concatenate([p[2] for p in old_train])
            if np.linalg.matrix_rank(x)==len(TERMS):
                old_c = legacy.fit(old_train)[:,None]
                entry = dict(holdout=metric(test,"freeform",old_c),
                             training_pairs=len(old_train))
                if independent:
                    entry["independent"] = metric(independent,"freeform",legacy.fit(old_full)[:,None])
                entries["legacy"] = entry
        result["models"][label] = entries
    write_json(output/"flatfield-report.json",result)
    return result


def grid_plan(objective, matrix, wh, center, size, fraction):
    matrix, wh, center = np.asarray(matrix,float), np.asarray(wh,int), np.asarray(center,float)
    if (matrix.shape != (2,2) or np.linalg.cond(matrix)>100 or np.any(wh<32)
            or not np.isfinite(center).all() or not 0 < fraction <= .25):
        raise ValueError("Invalid calibrated geometry, center, or dither interval")
    center_index = size//2
    sites = []

    def append(row,col,label):
        delta_px = (np.array((col,row))-center_index)*wh*fraction
        stage = center + matrix@delta_px/1000
        sites.append(dict(id=label,grid_rc=[row,col],stage_mm=stage.tolist(),
                          commanded_sensor_offset_px=delta_px.tolist(),images=[]))

    append(center_index,center_index,"center-before")
    for row in range(size):
        for col in (range(size) if row%2==0 else reversed(range(size))):
            if (row,col)!=(center_index,center_index):
                append(row,col,f"r{row}c{col}")
    append(center_index,center_index,"center-after")
    return dict(objective=objective,pixel_to_stage_um=matrix.tolist(),frame_wh=wh.tolist(),
                grid_size=size,step_fraction=fraction,provenance="offline planned targets; replace with actual readback and original paths",
                sites=sites)


def uniform_gain(frame):
    # A true spatially uniform reference is needed. A bare-looking chip can have gradients.
    h,w = frame.shape[:2]
    supported = np.all((frame>12)&(frame<238),axis=2)
    if supported.mean() < .99:
        raise ValueError("Uniform reference needs usable unsaturated signal across the sensor")
    small = cv2.resize(frame,(min(w,240),min(h,170)),interpolation=cv2.INTER_AREA)
    smooth = cv2.GaussianBlur(small,(0,0),4)
    center = smooth[smooth.shape[0]//2,smooth.shape[1]//2]
    gain = np.exp(np.mean(np.log(center/smooth),axis=2))
    return cv2.resize(gain,(w,h),interpolation=cv2.INTER_CUBIC)


def exposure_response(first, second, exposure_a, exposure_b):
    if first.shape != second.shape or not 0 < exposure_a < exposure_b:
        raise ValueError("Use matching stationary views and increasing exposure")
    first = first.astype(np.float32)
    second = second.astype(np.float32)
    scale = exposure_b/exposure_a
    first_grid = np.array_split(first, 4)
    second_grid = np.array_split(second, 4)
    results = []
    for row,(a,b) in enumerate(zip(first_grid,second_grid,strict=True)):
        for col,(x,y) in enumerate(zip(np.array_split(a,4,axis=1),np.array_split(b,4,axis=1),strict=True)):
            valid = np.all((x>12)&(x<238)&(y>12)&(y<238),axis=2)
            if np.count_nonzero(valid)>=100:
                ratios = y[valid]/(scale*x[valid])
                results.append(dict(row=row,col=col,count=int(valid.sum()),
                                    percentiles_rgb=np.percentile(ratios,[5,50,95],axis=0).tolist()))
    return dict(exposure_ratio=scale,source="recorded RGB values; additive offsets can also change the ratios",regions=results)


def local_contrast(image, signal, background):
    def median(box):
        x,y,w,h = box
        if min(x,y)<0 or min(w,h)<1 or x+w>image.shape[1] or y+h>image.shape[0]:
            raise ValueError("ROI is outside the image")
        return np.median(image[y:y+h,x:x+w],axis=(0,1))
    a,b = median(signal),median(background)
    if np.any(b<=0):
        raise ValueError("Background ROI has insufficient positive signal")
    return ((a-b)/b).tolist()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command",required=True)
    test = sub.add_parser("evaluate")
    test.add_argument("manifest",type=Path)
    test.add_argument("output",type=Path)
    test.add_argument("--validation",type=Path)
    test.add_argument("--uniform-gain",type=Path)
    test.add_argument("--frames-per-fit-site",type=int,choices=(1,3,5))
    grid = sub.add_parser("plan-grid")
    grid.add_argument("optics",type=Path)
    grid.add_argument("objective",type=int,choices=(5,10,20,50,100))
    grid.add_argument("output",type=Path)
    grid.add_argument("--center-mm",nargs=2,type=float,required=True)
    grid.add_argument("--size",type=int,choices=(3,5),default=5)
    grid.add_argument("--step-fraction",type=float,default=.20)
    uniform = sub.add_parser("from-uniform-reference")
    uniform.add_argument("output",type=Path)
    uniform.add_argument("frames",nargs="+",type=Path)
    uniform.add_argument("--dark",type=Path)
    response = sub.add_parser("exposure-response")
    response.add_argument("first",type=Path)
    response.add_argument("second",type=Path)
    response.add_argument("output",type=Path)
    response.add_argument("--ms",nargs=2,type=float,required=True)
    response.add_argument("--dark-first",type=Path)
    response.add_argument("--dark-second",type=Path)
    contrast = sub.add_parser("contrast")
    contrast.add_argument("image",type=Path)
    contrast.add_argument("gain",type=Path)
    contrast.add_argument("output",type=Path)
    contrast.add_argument("--signal",nargs=4,type=int,required=True)
    contrast.add_argument("--background",nargs=4,type=int,required=True)
    apply = sub.add_parser("apply")
    for arg in ("image","gain","output"):
        apply.add_argument(arg,type=Path)
    apply.add_argument("--dark",type=Path)
    args = parser.parse_args()
    if args.command=="evaluate":
        report = evaluate(args.manifest,args.output,args.validation,args.uniform_gain,args.frames_per_fit_site)
        print(f'{report["objective"]}x, {report["fields"]} fields: {args.output/"flatfield-report.json"}')
    elif args.command=="plan-grid":
        lens = read_recipe(args.optics)["objectives"][str(args.objective)]
        write_json(args.output,grid_plan(args.objective,lens["pixel_to_stage_um"],lens["frame_wh"],
                                          args.center_mm,args.size,args.step_fraction))
    elif args.command=="exposure-response":
        frames = [read_image(path).astype(np.float32) for path in (args.first,args.second)]
        for index,path in enumerate((args.dark_first,args.dark_second)):
            if path:
                frames[index] -= np.load(path,allow_pickle=False)
        write_json(args.output,exposure_response(*frames,*args.ms))
    elif args.command=="contrast":
        pixels = read_image(args.image)
        gain = np.load(args.gain,allow_pickle=False)
        corrected = apply_gain(pixels,gain)
        write_json(args.output,dict(raw_rgb=local_contrast(pixels,args.signal,args.background),
                                    corrected_rgb=local_contrast(corrected,args.signal,args.background)))
    else:
        dark = np.load(args.dark,allow_pickle=False) if args.dark else None
        if args.command=="from-uniform-reference":
            frame,_ = average_frames(args.frames,dark)
            corrected = uniform_gain(frame)
        else:
            corrected = apply_gain(read_image(args.image),np.load(args.gain,allow_pickle=False),dark)
        with args.output.open("xb") as dst:
            np.save(dst,corrected,allow_pickle=False)


if __name__=="__main__":
    main()

