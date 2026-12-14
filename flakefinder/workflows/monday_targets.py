"""Locate Monday edge, cross and flake targets in existing raster images."""

import argparse
from pathlib import Path

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import find_peaks
from scipy.spatial import cKDTree

from flakefinder.calibration.config import Objective
from flakefinder.calibration.crosses import detect_crosses
from flakefinder.imaging.images import read_image, write_json
from flakefinder.analysis.map_products import mosaic
from flakefinder.calibration.map_recipe import read_recipe
from flakefinder.analysis.report import pyplot
from flakefinder.analysis.monday_products import data, registration


SIDES = ("top", "right", "bottom", "left")


def sample(canvas, xy, origin, pitch):
    grid = (xy-origin)/np.array([pitch,-pitch])
    return cv2.remap(canvas,grid[...,0].astype(np.float32),grid[...,1].astype(np.float32),
                     cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)


def chip_seed(canvas, origin, pitch, inside_xy):
    """Find the connected substrate color around a known interior position."""
    height, width = canvas.shape[:2]
    scale = min(1., 600 / max(height, width))
    preview = cv2.resize(canvas, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA)
    pixel_to_stage = np.array([pitch, -pitch]) / scale
    x, y = np.rint((np.asarray(inside_xy) - origin) / pixel_to_stage).astype(int)
    if not (4 <= x < preview.shape[1] - 4 and 4 <= y < preview.shape[0] - 4):
        raise ValueError("The starting chip interior is outside the covered overview")
    rgb = preview[..., :3].astype(np.float32)
    reference = np.median(rgb[y-4:y+5, x-4:x+5], axis=(0, 1))
    distance = np.linalg.norm(rgb - reference, axis=2)
    mask = ((distance < 19.) & (preview[..., 3] >= 250)).astype(np.uint8)
    kernel = np.ones((5, 5), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    _, labels = cv2.connectedComponents(mask)
    label = labels[y, x]
    if label == 0:
        raise ValueError("Start over an even area of the chip interior for outline detection")
    contours, _ = cv2.findContours((labels == label).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    contour = max(contours, key=cv2.contourArea)
    fitted = cv2.minAreaRect(contour)
    corners = cv2.boxPoints(fitted)
    w, h = fitted[1]
    margin = 4
    xs, ys = np.rint(corners).astype(int).T
    if (min(w, h) < 20 or cv2.contourArea(contour) < .75 * w * h
            or xs.min() < margin or ys.min() < margin
            or xs.max() >= preview.shape[1] - margin or ys.max() >= preview.shape[0] - margin
            or any(np.min(preview[yy-2:yy+3, xx-2:xx+3, 3]) < 250 for xx, yy in zip(xs, ys))):
        raise ValueError("Could not locate a complete rectangular chip inside the overview")
    return origin + corners * pixel_to_stage


def outline(canvas, polygon, origin, pitch, reserves=1):
    """Fit four color transitions inside a corridor about a reviewed seed."""
    polygon = np.asarray(polygon)
    # Order each physical side by proximity to one of four cardinal positions.
    sides = sorted(zip(polygon,np.roll(polygon,-1,axis=0)),
                   key=lambda pair: np.arctan2(*((pair[0]+pair[1])/2-polygon.mean(axis=0))[::-1]))
    assigned = []
    for a,b in sides:
        midpoint = (a+b)/2-polygon.mean(axis=0)
        scale = np.maximum(np.ptp(polygon,axis=0),1e-4)
        side = ("right" if midpoint[0] > 0 else "left") if abs(midpoint[0]/scale[0]) > abs(midpoint[1]/scale[1]) else (
            "bottom" if midpoint[1] > 0 else "top")
        length = np.linalg.norm(b-a)
        tangent = (b-a)/length
        normal = np.array([-tangent[1],tangent[0]])
        radius = min(.70,length*.24)
        offsets = np.linspace(-radius,radius,max(17,int(2*radius/pitch)+1))
        f = np.linspace(.10,.90,29)
        centers = a+f[:,None]*(b-a)
        rgba = sample(canvas,centers[:,None,:]+offsets[None,:,None]*normal,origin,pitch)
        rgb = gaussian_filter1d(rgba[...,:3].astype(float),1.4,axis=1)
        step = max(2,min(5,len(offsets)//10))
        response = np.linalg.norm(rgb[:,2*step:]-rgb[:,:-2*step],axis=2)
        valid = (rgba[:,2*step:,3] >= 250) & (rgba[:,:-2*step,3] >= 250)
        response = np.where(valid,response,0)
        picks = []
        for frac,center,profile in zip(f,centers,response):
            peaks,_ = find_peaks(profile,distance=max(2,step*2))
            if not len(peaks):
                continue
            index = max(peaks,key=lambda k: profile[k]*(1-.35*abs(offsets[k+step])/radius))
            strength = float(profile[index])
            if strength < 8:
                continue
            other = max([profile[k] for k in peaks if abs(k-index)>2*step]+[0.])
            picks.append((frac,float(offsets[index+step]),strength,float(other/strength),center))
        if len(picks) < 7:
            raise ValueError(f"{side}: insufficient supported color boundary. Expand overview coverage or confirm four corners optically.")
        frac,dist = np.array([(r[0],r[1]) for r in picks]).T
        model = np.polyfit(frac,dist,1)
        floor = max(3*pitch,.025)
        for _ in range(4):
            res = abs(dist-np.polyval(model,frac))
            mask = res <= max(floor,2.2*np.median(res))
            if mask.sum()<7:
                raise ValueError(f"{side}: competing transitions across overview")
            model = np.polyfit(frac[mask],dist[mask],1)
        res = abs(dist-np.polyval(model,frac))
        mask = res <= max(floor,2.2*np.median(res))
        if mask.sum()<7 or abs(model[0])>.16*length:
            raise ValueError(f"{side}: boundary must be verified by the operator")
        first,last = a+model[1]*normal,b+sum(model)*normal
        direction = (last-first)/np.linalg.norm(last-first)
        assigned.append((side,first,last,direction,[(r,err) for r,err,ok in zip(picks,res,mask) if ok]))
    if {item[0] for item in assigned} != set(SIDES):
        raise ValueError("Use a rectangular chip seed close to the four visible sides")
    # Polygon intersections follow the seed's cyclic edge order.
    corners = []
    for (_,a,_,u,_),(_,b,_,v,_) in zip(assigned,assigned[1:]+assigned[:1]):
        mat = np.column_stack((u,-v))
        if np.linalg.cond(mat)>5:
            raise ValueError("Adjacent boundary lines do not define stable corners")
        corners.append(a+u*np.linalg.solve(mat,b-a)[0])
    edges, alternatives = [], []
    for side,_,_,tangent,picks in assigned:
        used = []
        for i,center in enumerate((.22,.50,.78),1):
            nearby = sorted((p for p in picks if abs(p[0][0]-center)<.15),
                            key=lambda r:r[0][2]*(1-.6*min(1.,r[0][3]))/(1+8*abs(r[0][0]-center)),reverse=True)
            chosen = []
            for entry in nearby:
                frac = entry[0][0]
                if reserves > 1 and any(abs(frac-previous)<.035 for previous in used):
                    continue
                chosen.append(entry)
                used.append(frac)
                if len(chosen)==reserves+1:
                    break
            for j,((frac,delta,contrast,competition,xy),error) in enumerate(chosen):
                seed = np.asarray(polygon)
                a,b = min(zip(seed,np.roll(seed,-1,axis=0)),key=lambda ab:np.linalg.norm(ab[0]+frac*(ab[1]-ab[0])-xy))
                axis = (b-a)/np.linalg.norm(b-a)
                point = xy+delta*np.array([-axis[1],axis[0]])
                suffix = "" if j==0 else "_alt" if j==1 else f"_alt{j}"
                row = dict(id=f"{side}_{i}"+suffix, side=side, world_xy_mm=point.tolist(),
                           tangent_xy=tangent.tolist(), contrast_dn=contrast, competing_transition=competition,
                           boundary_residual_mm=float(error))
                (alternatives if j else edges).append(row)
    return np.array(corners),edges,alternatives


def crosses(images, positions, matrix, wh, corners, template, count):
    factor = min(1., 640/max(wh))
    kernel = cv2.resize(read_image(template),None,fx=factor,fy=factor,interpolation=cv2.INTER_AREA)
    if min(kernel.shape[:2])<7:
        factor = min(1.,factor*7/min(kernel.shape[:2]))
        kernel = cv2.resize(read_image(template),None,fx=factor,fy=factor,interpolation=cv2.INTER_AREA)
    hits = []
    for path,center in zip(images,positions):
        rgb = read_image(path)
        reduced = cv2.resize(rgb,None,fx=factor,fy=factor,interpolation=cv2.INTER_AREA)
        obj = Objective(5, scales=(.9,1.,1.1),rotation_range_deg=5,rotation_step_deg=5,match_threshold=.63,max_crosses=500)
        for hit in detect_crosses(reduced,obj,template_pixels=kernel):
            pixel = (np.array([hit.x,hit.y])+.5)/factor-.5
            xy = center+matrix@(pixel-(wh-1)/2)/1000
            if cv2.pointPolygonTest(corners.astype(np.float32),tuple(xy),True) >= .035:
                hits.append(dict(world_xy_mm=xy.tolist(),pixel=pixel.tolist(),score=hit.correlation,image=str(path.resolve())))
    unique = []
    for hit in sorted(hits,key=lambda r:r["score"],reverse=True):
        if all(np.linalg.norm(np.subtract(kept["world_xy_mm"],hit["world_xy_mm"])) > .05 for kept in unique):
            unique.append(hit)
    if not unique:
        return []
    xy = np.array([r["world_xy_mm"] for r in unique])
    # Start in the center, then cover the available patterned footprint.
    selected = [int(np.argmin(np.linalg.norm(xy-np.median(xy,axis=0),axis=1)))]
    distance = np.linalg.norm(xy-xy[selected[0]],axis=1)
    while len(selected)<min(count,len(unique)):
        best = int(np.argmax(distance*np.array([r["score"] for r in unique])))
        selected.append(best)
        distance = np.minimum(distance,np.linalg.norm(xy-xy[best],axis=1))
    return [dict(unique[i],id=f"cross_{n:02d}") for n,i in enumerate(selected,1)]


def draw_overview(source, out):
    run,matrix,wh,positions = data(source)
    images = [source/row["images"][0] for row in run["tiles"]]
    ratio = wh/np.maximum(1,wh//max(1,int(np.ceil(max(wh)/420))))
    reduced = [cv2.resize(read_image(path),tuple(np.rint(wh/ratio).astype(int)),interpolation=cv2.INTER_AREA) for path in images]
    centers = np.linalg.solve(matrix, (1000*(positions-positions[0])).T).T/ratio
    shift,links,_ = registration(reduced,centers)
    positions += (shift*ratio)@matrix.T/1000
    fields = [dict(image=path,stage_xy_um=xy*1000,cross_xy_um=xy*1000) for path,xy in zip(images,positions)]
    layout = mosaic(source,out,fields,dict(pixel_to_stage_um=matrix,frame_wh=wh.tolist()),max_side=2200,register_grid=False)
    canvas = cv2.cvtColor(cv2.imread(str(out/"mosaic.png"),cv2.IMREAD_UNCHANGED),cv2.COLOR_BGRA2RGBA)
    return run,matrix,wh,positions,images,layout,canvas,len(links)


def make_candidates(args):
    args.output.mkdir(parents=True,exist_ok=False)
    run,matrix,wh,positions,images,layout,canvas,links = draw_overview(args.overview,args.output)
    plan = run["plan"]
    origin,pitch = np.asarray(layout["top_left_xy_um"])/1000,layout["um_per_preview_pixel"]/1000
    polygon = plan.get("polygon_xy_mm")
    seed = np.asarray(polygon) if polygon is not None else None
    if args.confirm_corners:
        seed = np.array(pick(canvas,origin,pitch,4,"Click four visible chip corners in order"))
    elif seed is None:
        seed = chip_seed(canvas, origin, pitch, plan["start"]["stage_mm"])
    if len(seed)!=4:
        low,high = seed.min(axis=0),seed.max(axis=0)
        seed = np.array([[low[0],low[1]],[high[0],low[1]],[high[0],high[1]],[low[0],high[1]]])
    try:
        corners,edges,alternatives = outline(canvas,seed,origin,pitch,args.edge_reserves)
        boundary_source = "RGB transition fit"
    except ValueError:
        if not args.confirm_corners:
            raise
        corners = seed
        edges,alternatives = [],[]
        boundary_source = "operator-confirmed image corners"
        for i,(a,b) in enumerate(zip(seed,np.roll(seed,-1,axis=0))):
            mid=(a+b)/2-seed.mean(axis=0)
            normalized=mid/np.maximum(np.ptp(seed,axis=0),1e-4)
            side=("right" if mid[0]>0 else "left") if abs(normalized[0])>abs(normalized[1]) else (
                "bottom" if mid[1]>0 else "top")
            tangent=(b-a)/np.linalg.norm(b-a)
            for j,frac in enumerate((.22,.50,.78),1):
                edges.append(dict(id=f"{side}_{j}",side=side,world_xy_mm=(a+frac*(b-a)).tolist(),
                                  tangent_xy=tangent.tolist(),boundary_residual_mm=None))
                for suffix,delta in (("_alt",.065),("_alt2",-.065),("_alt3",.105))[:args.edge_reserves]:
                    alternatives.append(dict(edges[-1],id=f"{side}_{j}{suffix}",
                                             world_xy_mm=(a+(frac+delta)*(b-a)).tolist()))
        if {r["side"] for r in edges}!=set(SIDES):
            raise ValueError("Review the marked order and geometry")
    targets = crosses(images,positions,matrix,wh,corners,args.template,args.count) if args.template else []
    index = cKDTree(positions)
    for row in edges+alternatives:
        _,src = index.query(row["world_xy_mm"])
        row["image"] = str(images[src].resolve())
        pixel = 1000*np.linalg.solve(matrix,np.subtract(row["world_xy_mm"],positions[src]))+(wh-1)/2
        row["pixel"] = pixel.tolist()
    side_lengths = np.linalg.norm(np.roll(corners, -1, axis=0) - corners, axis=1)
    dimensions = ((side_lengths[:2] + side_lengths[2:]) / 2).tolist()
    result = dict(mounting_id=plan["start"]["mounting_id"],rotation=plan["start"].get("stage_rotation_deg"),
                  rotation_units=plan["start"].get("stage_rotation_unit_code"),corners_xy_mm=corners.tolist(),
                  side_lengths_mm=side_lengths.tolist(), opposite_side_means_mm=dimensions,
                  edges=edges,alternatives=alternatives,crosses=targets,registration_links=links,
                  overview=str(args.overview.resolve()),layout=layout,boundary_source=boundary_source)
    write_json(args.output/"targets.json",result)
    target_figure(canvas,origin,pitch,result,args.output)
    print(f"Chip footprint: {dimensions[0]:.3f} by {dimensions[1]:.3f} mm (mean opposite edge lengths).")
    print(f"{len(edges)} edge sites, {len(alternatives)} alternatives, {len(targets)} cross sites. Review targets.png before motion.")


def plot_canvas(canvas,origin,pitch):
    plt = pyplot()
    fig,ax = plt.subplots(figsize=(10,8),layout="constrained")
    x,y = origin
    ax.imshow(canvas,extent=[x,x+canvas.shape[1]*pitch,y-canvas.shape[0]*pitch,y])
    ax.set(xlabel="Reference X (mm)",ylabel="Reference Y (mm)")
    return plt,fig,ax


def target_figure(canvas,origin,pitch,result,output):
    plt,fig,ax = plot_canvas(canvas,origin,pitch)
    p = np.asarray(result["corners_xy_mm"])
    ax.plot(*np.vstack((p,p[0])).T,color="white",label="Detected outline")
    for key,color in (("alternatives","orange"),("edges","cyan"),("crosses","red"),("flakes","yellow")):
        for row in result.get(key,[]):
            x,y = row["world_xy_mm"]
            ax.plot(x,y,"+",color=color)
            ax.annotate(row["id"],(x,y),color=color,fontsize=7)
    fig.savefig(output/"targets.png",dpi=150)
    plt.close(fig)


def pick(canvas,origin,pitch,n,title):
    import matplotlib
    matplotlib.use("TkAgg",force=True)
    import matplotlib.pyplot as plt
    fig,ax = plt.subplots()
    x,y = origin
    ax.imshow(canvas,extent=[x,x+canvas.shape[1]*pitch,y-canvas.shape[0]*pitch,y])
    ax.set_title(title)
    points = fig.ginput(n,timeout=0)
    plt.close(fig)
    if len(points)!=n:
        raise ValueError("The requested marks were not completed")
    return [list(p) for p in points]


def pick_flakes(args):
    args.output.mkdir(parents=True,exist_ok=False)
    run,matrix,wh,pos,images,layout,canvas,_ = draw_overview(args.overview,args.output)
    origin,pitch = np.asarray(layout["top_left_xy_um"])/1000,layout["um_per_preview_pixel"]/1000
    points = pick(canvas,origin,pitch,args.count,"Click promising flake boundaries. Use the same physical regions at higher power.")
    idx = cKDTree(pos)
    targets=[]
    for i,point in enumerate(points,1):
        _,selected = idx.query(point)
        pixel = 1000*np.linalg.solve(matrix,np.subtract(point,pos[selected]))+(wh-1)/2
        targets.append(dict(id=f"flake_{i:02d}",world_xy_mm=point,image=str(images[selected].resolve()),pixel=pixel.tolist()))
    start=run["plan"]["start"]
    result=dict(mounting_id=start["mounting_id"],rotation=start.get("stage_rotation_deg"),
                rotation_units=start.get("stage_rotation_unit_code"),flakes=targets,
                corners_xy_mm=run["plan"]["polygon_xy_mm"],layout=layout)
    write_json(args.output/"targets.json",result)
    target_figure(canvas,origin,pitch,result,args.output)


def pick_region(source,output):
    marks = read_recipe(source/"targets.json")
    layout = marks["layout"]
    img = cv2.imread(str(source/"mosaic.png"),cv2.IMREAD_UNCHANGED)
    canvas = cv2.cvtColor(img,cv2.COLOR_BGRA2RGBA)
    origin = np.asarray(layout["top_left_xy_um"])/1000
    pitch = layout["um_per_preview_pixel"]/1000
    points = np.asarray(pick(canvas,origin,pitch,2,"Click opposite corners of a useful registered subregion"))
    (x0,y0),(x1,y1) = points.min(axis=0),points.max(axis=0)
    if x1<=x0 or y1<=y0:
        raise ValueError("Use a nonempty subregion")
    write_json(output,dict(corners_xy_mm=[[x0,y0],[x1,y0],[x1,y1],[x0,y1]]))


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    for name in ("find","flakes"):
        p=sub.add_parser(name)
        p.add_argument("overview",type=Path)
        p.add_argument("output",type=Path)
        p.add_argument("--count",type=int,default=16 if name=="find" else 4)
    p=sub.choices["find"]
    p.add_argument("--template",type=Path)
    p.add_argument("--confirm-corners",action="store_true")
    p.add_argument("--edge-reserves",type=int,choices=(1,2,3),default=1)
    p=sub.add_parser("region")
    p.add_argument("source",type=Path)
    p.add_argument("output",type=Path)
    args=parser.parse_args(argv)
    if args.command=="region":
        return pick_region(args.source,args.output)
    if not 1<=args.count<=30:
        parser.error("Use 1–30 targets")
    (make_candidates if args.command=="find" else pick_flakes)(args)


if __name__ == "__main__":
    main()
