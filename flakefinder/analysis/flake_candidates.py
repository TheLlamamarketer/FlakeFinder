"""Replay same-specimen WSe2 candidate detection on original microscope fields."""
import argparse
import csv
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from scipy.spatial import cKDTree

from flakefinder.imaging.images import read_image, write_json
from flakefinder.analysis.report import pyplot

BIN_RANGE = (-16, 16)
BINS = 32
SAMPLE_STEP = 4
CLASSES = ("substrate", "1L-like", "2L-like")
METHODS = ("pixel_rgb_distance", "pixel_covariance", "region_first")


def csv_write(path, rows):
    if rows:
        with path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
            writer.writeheader()
            writer.writerows(rows)


def source_frame(root, name):
    return read_image(root / Path(name).with_suffix(".png"))


def fit_substrate(image, valid, anchor):
    """Fit a smooth field to robust medians of substrate-colored pixels in local blocks."""
    h, w = valid.shape
    sample = image[::8, ::8]
    keep = valid[::8, ::8].astype(bool)
    # A generous brightness range and a tighter color-shape gate exclude the
    # gold holder, thick material, bright debris and camera-floor pixels.
    scale = sample.mean(axis=2) / float(np.mean(anchor))
    error = np.linalg.norm(sample - scale[..., None]*anchor, axis=2)
    keep &= (scale > .65) & (scale < 1.45) & (error < 12)
    rows, values, support = [], [], []
    y_groups = np.array_split(np.arange(len(sample)), 8)
    x_groups = np.array_split(np.arange(sample.shape[1]), 10)
    for iy in y_groups:
        for ix in x_groups:
            local = keep[np.ix_(iy, ix)]
            if local.sum() < 30:
                continue
            v = sample[np.ix_(iy, ix)][local]
            y, x = np.indices(local.shape)
            rows.append([1., (ix[0]+np.median(x[local]))*16/(w-1)-1,
                         (iy[0]+np.median(y[local]))*16/(h-1)-1])
            values.append(np.median(v, axis=0))
            support.append(int(local.sum()))
    if len(rows) < 6:
        return None, dict(blocks=len(rows), fraction=float(keep.mean()))
    rows, values = np.asarray(rows), np.asarray(values)
    good = np.ones(len(rows), dtype=bool)
    residual = None
    for _ in range(3):
        model = np.linalg.lstsq(rows[good], values[good], rcond=None)[0]
        if np.linalg.matrix_rank(rows[good]) < 3:
            return None, dict(blocks=int(good.sum()), fraction=float(keep.mean()))
        residual = np.linalg.norm(rows@model-values, axis=1)
        retained = residual <= max(2.5, 2.8*np.median(residual[good]))
        if retained.sum()<6:
            break
        good = retained
    y,x = np.ogrid[-1:1:complex(h),-1:1:complex(w)]
    model = model.astype(np.float32)
    bg = (model[0]+x.astype(np.float32)[...,None]*model[1]+y.astype(np.float32)[...,None]*model[2])
    return np.clip(bg, 10, None), dict(blocks=int(good.sum()), fraction=float(keep.mean()),
            fit_median_residual_dn=float(np.median(residual[good])),coefficients=model.tolist())


def valid_pixels(image, polygon, matrix, center):
    h,w = image.shape[:2]
    allowed = np.zeros((h,w),np.uint8)
    if polygon is None:
        allowed[:] = 1
    else:
        px = np.linalg.solve(matrix, 1000*(polygon-center).T).T+(np.array([w,h])-1)/2
        cv2.fillPoly(allowed,[np.rint(px).astype(np.int32)],1)
    allowed[(image.max(axis=2)>=254) | (image.min(axis=2)<=7)] = 0
    return allowed


def distances(values, centers, inverse=None):
    delta = values[...,None,:]-centers
    if inverse is None:
        return np.sum(delta**2,axis=-1)
    return np.einsum("...ki,kij,...kj->...k",delta,inverse,delta,optimize=True)


def classify(values, keep, centers, inverse):
    d2 = distances(values,centers,inverse)
    labels = d2.argmin(axis=-1).astype(np.uint8)
    limit = 11.35 if inverse is not None else 3.3**2
    best = d2.min(axis=-1)
    labels[(best>limit)&(labels>0)] = 3
    labels[(labels==0)&(np.linalg.norm(values,axis=2)>4)] = 3
    labels[~keep] = 4
    return labels


def component_rows(labels, values, valid, centers, inverse, tile, matrix, center, path, mode):
    result = []
    step = SAMPLE_STEP
    pixel_area = float(abs(np.linalg.det(matrix)))
    minimum_area = 20 if pixel_area > .02 else 5
    minimum_count = int(np.ceil(minimum_area/(step*step*pixel_area)))
    specs = (1,2,3) if mode != "region_first" else (1,)
    for group in specs:
        mask = np.uint8(labels==group)
        mask = cv2.morphologyEx(mask,cv2.MORPH_OPEN,np.ones((3,3),np.uint8))
        _, comp, stats, xy = cv2.connectedComponentsWithStats(mask,8)
        for i in np.flatnonzero(stats[1:,cv2.CC_STAT_AREA]>=minimum_count)+1:
            x,y,w,h,n = (int(k) for k in stats[i])
            local = (comp[y:y+h,x:x+w]==i)
            patch = values[y:y+h,x:x+w][local]
            color = np.mean(patch,axis=0)
            d = distances(color,centers,inverse if mode!="pixel_rgb_distance" else None)
            category = group
            if mode=="region_first":
                category = int(np.argmin(d))
                if not category or d[category]>11.35:
                    category = 3
            # Keep large and irregular outliers in the audit, with an explicit
            # rejection flag instead of silently turning them into a layer.
            status = "candidate" if category<3 else "unknown"
            if n>values.shape[0]*values.shape[1]*.10 or n/(w*h)<.18:
                status = "rejected"
            native = (xy[i]+.5)*step-.5
            stage = center + matrix@(native-(np.array([valid.shape[1],valid.shape[0]])-1)/2)/1000
            area = n*step*step*pixel_area
            result.append(dict(tile=tile,method=mode,label=CLASSES[category] if category<3 else "unknown",
               status=status,x_mm=float(stage[0]),y_mm=float(stage[1]),native_x=float(native[0]),
               native_y=float(native[1]),area_um2=area,contrast_r_pct=float(color[0]),contrast_g_pct=float(color[1]),
               contrast_b_pct=float(color[2]),distance2=float(d[category]) if category<3 else float(min(d)),
               x0=x*step,y0=y*step,width=w*step,height=h*step,source=path,bitmap=local))
    return result


def detect(image, gain, polygon, matrix, center, anchor, centers, inverse, tile, path):
    valid = valid_pixels(image,polygon,matrix,center)
    corrected = image.astype(np.float32)
    if gain is not None:
        corrected *= gain[...,None]
    bg, evidence = fit_substrate(corrected,valid,anchor)
    if bg is None:
        return [], None, evidence, None
    cv2.divide(corrected,bg,corrected,scale=100)
    corrected -= 100
    hist = cv2.calcHist([corrected],[0,1,2],valid,[BINS]*3,list(BIN_RANGE)*3)
    h,w = valid.shape
    reduced = cv2.resize(corrected,(w//SAMPLE_STEP,h//SAMPLE_STEP),interpolation=cv2.INTER_AREA)
    usable = cv2.resize(valid.astype(np.float32),(reduced.shape[1],reduced.shape[0]),interpolation=cv2.INTER_AREA)>.95
    out = []
    for mode,cov in zip(METHODS[:2],(None,inverse)):
        labels = classify(reduced,usable,centers,cov)
        out.extend(component_rows(labels,reduced,valid,centers,inverse,tile,matrix,center,path,mode))
    # Segment the substrate deviation before looking at layer agreement.
    mask = (np.linalg.norm(reduced,axis=2)>3.2)&usable
    out.extend(component_rows(mask,reduced,valid,centers,inverse,tile,matrix,center,path,"region_first"))
    evidence.update(valid_pixels=int(valid.sum()),inside_histogram=int(hist.sum()))
    return out, hist, evidence, corrected


def calibrate(archive, mag, gain):
    if mag==20:
        root=archive/"dither20/blue-flake"
        paths=sorted(root.glob("01-*.png"))
        refs=[(1360,1086),(1389,1114),(1464,1016)]
        bare=[(1245,870),(1475,900),(1275,1140),(1570,1114),(1610,1065),(1665,940),
              (1380,925),(1518,1131),(1635,1060),(1250,1010),(1465,835)]
        half=8
        centers=np.float32([[0,0,0],[-7.31,4.50,4.31],[-.67,8.88,1.88]])
    else:
        paths=sorted((archive/"unfiltered-50x-balanced").glob("rgb_*.png"))
        refs=[(892,1376),(964,1445),(1151,1201)]
        bare=[(607,838),(1178,912),(681,1510),(1414,1445),(1514,1324),(1652,1012),
              (942,975),(1286,1487),(1576,1312),(620,1187),(1154,750)]
        half=20
        centers=np.float32([[0,0,0],[-8.61,5.43,2.97],[-2.23,8.98,1.27]])
    average=np.mean([read_image(p).astype(np.float32) for p in paths],axis=0)
    if gain is not None:
        average*=gain[...,None]
    def patches(points):
        return [average[y-half:y+half,x-half:x+half] for x,y in points]
    anchor=np.median([np.median(p,axis=(0,1)) for p in patches(bare[::2])],axis=0)
    # Learn within-patch color dispersion on this same flake, regularized
    # against optimistic covariance from neighboring pixels.
    groups=[patches(bare[::2]),patches([refs[0],refs[2]]),patches([refs[1]])]
    inv=[]
    for group in groups:
        residual=np.concatenate([(100*(p-np.median(p,axis=(0,1)))/anchor).reshape(-1,3) for p in group])
        cov=np.cov(residual.T)*.70+np.eye(3)*.65
        inv.append(np.linalg.inv(cov))
    return average,anchor,centers,np.array(inv,dtype=np.float32),refs,bare[1::2],half,paths


def density(output, native, chip, centers):
    plt=pyplot()
    fig,axes=plt.subplots(2,3,figsize=(11,6.8),layout="constrained")
    for idx,(data,label) in enumerate(((native,"Known flake field"),(chip,"Scan fields"))):
        for j,(a,b,drop) in enumerate(((0,1,2),(0,2,1),(1,2,0))):
            ax=axes[idx,j]
            arr=data.sum(axis=drop)
            img=ax.imshow(np.log10(1+arr.T),origin="lower",extent=(*BIN_RANGE,*BIN_RANGE),cmap="magma")
            for color,name,pt in zip(("white","cyan","#70ff6b"),CLASSES,centers):
                ax.scatter(pt[a],pt[b],s=22,facecolors="none",edgecolors=color,label=name)
            ax.set(xlabel=f'{"RGB"[a]} contrast (%)',ylabel=f'{"RGB"[b]} contrast (%)',title=label)
            fig.colorbar(img,ax=ax,label="log10(1 + pixels)")
            if idx==0 and j==0: ax.legend(fontsize=7)
    fig.savefig(output/"contrast-density.png",dpi=145)
    plt.close(fig)


def deduplicate(rows):
    groups={}
    for i,r in enumerate(rows):
        if r["method"]=="pixel_covariance" and r["status"]=="candidate":
            groups.setdefault(r["label"],[]).append(i)
    for group in groups.values():
        xy=np.array([[rows[i]["x_mm"],rows[i]["y_mm"]] for i in group])
        neighbors=cKDTree(xy).query_ball_tree(cKDTree(xy),.035)
        order=sorted(range(len(group)),key=lambda i:(rows[group[i]]["distance2"],-rows[group[i]]["area_um2"]))
        assigned=set()
        for i in order:
            if i in assigned: continue
            row=rows[group[i]]
            for j in neighbors[i]:
                other=rows[group[j]]
                if (j==i or j in assigned or other["tile"]==row["tile"]
                    or not .42<other["area_um2"]/row["area_um2"]<2.4):
                    continue
                distance=np.linalg.norm(xy[i]-xy[j])*1000
                # Registration residual can be as large as a small flake.
                # Merge close, similar-looking candidates only across fields.
                if (distance<max(5,min(22,.6*np.sqrt(row["area_um2"])))
                        and np.linalg.norm([row[f"contrast_{c}_pct"]-other[f"contrast_{c}_pct"] for c in "rgb"])<2.5):
                    other["duplicate_of"]=row["candidate_id"]
                    assigned.add(j)


def gallery(output, rows, preview, layout):
    plt=pyplot()
    selected=[r for r in rows if r["method"]=="pixel_covariance" and r["status"]=="candidate" and "duplicate_of" not in r]
    fig,ax=plt.subplots(figsize=(8,8),layout="constrained")
    with Image.open(preview) as plotted:
        ax.imshow(np.asarray(plotted.convert("RGB")))
    x0,y0=layout["top_left_xy_um"]
    pitch=layout["um_per_pixel"]
    for label,color in (("1L-like","#26e3f3"),("2L-like","#78f77a")):
        subset=[r for r in selected if r["label"]==label]
        ax.scatter([(r["x_mm"]*1000-x0)/pitch for r in subset],[(y0-r["y_mm"]*1000)/pitch for r in subset],
                   s=3,c=color,alpha=.6,label=f"{label}, {len(subset)}")
    ax.legend(loc="upper right"); ax.axis("off")
    fig.savefig(output/"candidate-map.png",dpi=150);plt.close(fig)
    samples=[]
    for label in CLASSES[1:]:
        subset=sorted((r for r in selected if r["label"]==label),key=lambda r:(r["distance2"],-r["area_um2"]))
        samples+=subset[:8]
    samples+=sorted((r for r in rows if r["method"]=="pixel_covariance" and r["status"]=="unknown"),
                    key=lambda r:min(abs(r["area_um2"]-120),5000))[:4]
    samples+=[r for r in rows if r["method"]=="pixel_covariance" and r["status"]=="rejected"][:2]
    if not samples: return
    from matplotlib.backends.backend_pdf import PdfPages
    with PdfPages(output/"candidate-gallery.pdf") as pdf:
        for offset in range(0,len(samples),6):
            fig,axes=plt.subplots(3,4,figsize=(12,9),layout="constrained")
            for ax in axes.flat: ax.axis("off")
            for i,r in enumerate(samples[offset:offset+6]):
                im=read_image(r["source"])
                x,y,w,h=[r[k] for k in ("x0","y0","width","height")]
                crop=im[y:y+h,x:x+w]
                axes.flat[2*i].imshow(crop)
                axes.flat[2*i+1].imshow(r["bitmap"],cmap="gray",vmin=0,vmax=1)
                rgb=[r[f"contrast_{c}_pct"] for c in "rgb"]
                axes.flat[2*i].set_title(f'{r["candidate_id"]} · {r["label"]} · {r["status"]}',fontsize=9)
                axes.flat[2*i+1].set_title(f'{r["area_um2"]:.1f} µm² · {np.round(rgb,1)}%\\n'
                    f'{r["x_mm"]:.4f}, {r["y_mm"]:.4f} mm',fontsize=8)
            pdf.savefig(fig);plt.close(fig)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("analysis",type=Path)
    parser.add_argument("objective",type=int,choices=(20,50))
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    mag=args.objective
    args.output.mkdir(parents=True,exist_ok=False)
    archive=args.archive
    root=archive/f"mosaic{mag}"
    review=(archive if mag==20 else args.analysis)/f"mosaic{mag}-review"
    mapping=json.loads((review/"source-tiles.json").read_text(encoding="utf-8"))
    matrix=np.asarray(mapping["pixel_to_stage_um"])
    gain=np.load(archive/"dither20-reviewed/full-gain.npy",mmap_mode="r") if mag==20 else None
    original,anchor,centers,inverse,refs,checks,half,paths=calibrate(archive,mag,gain)
    known,h0,background,kcontrast=detect(original,None,None,matrix,
        np.array([42.8109,25.6821]),anchor,centers,inverse,"known",str(paths[0]))
    validation=[]
    if kcontrast is not None:
        for idx,(x,y) in enumerate([*refs,*checks]):
            val=np.median(kcontrast[y-half:y+half,x-half:x+half],axis=(0,1))
            predictions=[int(np.argmin(distances(val,centers,z))) for z in (None,inverse)]
            validation.append(dict(role=("1L","2L","1L")[idx] if idx<3 else "bare_substrate",
                x_px=x,y_px=y,rgb_contrast_pct=val.tolist(),distance=CLASSES[predictions[0]],
                covariance=CLASSES[predictions[1]]))
        plt=pyplot()
        fig,axes=plt.subplots(1,3,figsize=(11,4),layout="constrained")
        x0=min(x for x,y in refs)-100; x1=max(x for x,y in refs)+100
        y0=min(y for x,y in refs)-120; y1=max(y for x,y in refs)+100
        axes[0].imshow(np.clip(original[y0:y1,x0:x1]/255,0,1))
        mini=kcontrast[y0:y1,x0:x1]
        labels=classify(mini,np.ones(mini.shape[:2],bool),centers,inverse)
        axes[1].imshow(labels,cmap="viridis",vmin=0,vmax=4)
        axes[2].imshow(np.linalg.norm(mini,axis=-1),vmin=0,vmax=12,cmap="magma")
        for ax,title in zip(axes,("Known flake RGB","Covariance classes","Contrast magnitude (%)")):
            ax.axis("off");ax.set_title(title)
        fig.savefig(args.output/"known-field.png",dpi=145);plt.close(fig)
    del original,kcontrast
    polygon=np.asarray(json.loads((archive/"outline-provisional.json").read_text())["corners_xy_mm"])
    rows, audit, chip = [], [], np.zeros((BINS,)*3,np.float64)
    cv2.setNumThreads(3)
    for i,item in enumerate(mapping["tiles"],1):
        p=root/Path(item["image"]).with_suffix(".png")
        center=np.array(item["registered_center_mm"] if mag==20 else item["actual"]["stage_mm"])
        try:
            records,h,e,native=detect(read_image(p),gain,polygon,matrix,center,anchor,centers,inverse,item["id"],str(p))
        except (ValueError,RuntimeError,cv2.error) as error:
            records,h,e,native=[],None,dict(error=str(error)),None
        if h is not None:
            rows.extend(records);chip+=h
        audit.append(dict(tile=item["id"],position_mm=center.tolist(),status="analyzed" if h is not None else "insufficient_support",**e))
        del native
        if i%50==0: print(mag,i,len(rows),flush=True)
    for i,r in enumerate(rows,1):r["candidate_id"]=f"{mag}x-{i:06d}"
    deduplicate(rows)
    np.savez_compressed(args.output/"density-histograms.npz",known=h0,scan=chip,edges=np.linspace(*BIN_RANGE,BINS+1))
    density(args.output,h0,chip,centers)
    if mag==20:
        preview=archive/"mosaic20-dither-corrected/mosaic.png"
        layout=archive/"mosaic20-dither-corrected/layout.json"
    else:
        preview=review/"original/mosaic.png"
        layout=review/"original/layout.json"
    csv_write(args.output/"candidates.csv",[{k:v for k,v in r.items() if k!="bitmap"} for r in rows])
    csv_write(args.output/"field-audit.csv",audit)
    counts={}
    for name in METHODS:
        subset=[r for r in rows if r["method"]==name]
        counts[name]={status:sum(r["status"]==status for r in subset) for status in ("candidate","unknown","rejected")}
    write_json(args.output/"analysis.json",dict(objective=mag, fields=len(audit),
        analyzed=sum(r["status"]=="analyzed" for r in audit), valid_pixels=sum(r.get("valid_pixels",0) for r in audit),
        pixels_in_histogram=int(chip.sum()), candidate_counts=counts, duplicate_count=sum("duplicate_of" in r for r in rows),
        matrix_um_per_px=matrix.tolist(), calibration_paths=[str(p) for p in paths],centers_pct=centers.tolist(),
        inverse_covariance=inverse.tolist(), substrate_anchor_dn=anchor.tolist(), known_field_fit=background,
        known_field_count=len(known), known_field_validation=validation, segmentation_step_native_px=SAMPLE_STEP,
        source_corrections="validated shared 20x floating-point gain" if gain is not None else "local substrate model only"))
    gallery(args.output,rows,preview,json.loads(layout.read_text()))
    print(counts,flush=True)


if __name__=="__main__":
    main()
