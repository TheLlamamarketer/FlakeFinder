"""Build raster mosaics, focus overlays and registered magnification comparisons offline."""

import argparse
import importlib.util
from pathlib import Path, PureWindowsPath

import cv2
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import lsqr
from scipy.spatial import cKDTree

from flakefinder.imaging.images import read_image, write_json, write_png
from flakefinder.analysis.map_products import export_png, mosaic
from flakefinder.calibration.map_recipe import read_recipe
from flakefinder.analysis.report import pyplot
from flakefinder.workflows.monday_focus import ARCHIVE_ANALYSIS
from flakefinder.analysis.overlap_registration import refine_raster
from flakefinder.analysis.small_mosaic import fit_grid


def data(directory):
    run = read_recipe(directory/"run.json")
    plan = run["plan"]
    if not run["tiles"]:
        raise ValueError("No completed tiles to render")
    matrix = np.asarray(plan["pixel_to_stage_um"])
    wh = np.asarray(plan["recipe"]["frame_wh"])
    offset = np.asarray(plan["parcentric_vs_50_um"])/1000
    pos = np.array([np.asarray(row["actual"]["stage_mm"])-offset for row in run["tiles"]])
    return run, matrix, wh, pos


def archived(friday, optics, plane, out):
    archive = friday/"chip-edge-focus/survey-5x"
    run = read_recipe(archive/"run.json")
    lens = read_recipe(optics)["objectives"]["5"]
    focus = read_recipe(plane)
    tiles = []
    for idx, item in enumerate(run["tiles"]):
        paths = sorted((archive/"tiles").glob(f'{item["id"]}_*.png'))
        if len(paths) != 2:
            paths = [archive/"tiles"/PureWindowsPath(p).name for p in item["images"]]
        if len(paths) != 2 or not all(p.is_file() for p in paths):
            raise ValueError(f'Archive is missing the original pair for {item["id"]}')
        tiles.append(dict(item, images=[str(p.resolve()) for p in paths], row=idx//6))
    frame_times = [t["camera"]["received_monotonic_s"] for t in tiles]
    duration = frame_times[-1]-frame_times[0]
    out.mkdir(parents=True,exist_ok=False)
    outline = read_recipe(friday/"chip-edge-focus/manual-outline-and-plane.json")
    plan = dict(recipe=dict(frame_wh=lens["frame_wh"], objective=5), sites=run["plan"], plane=focus,
                start={k:focus[k] for k in ("mounting_id","stage_rotation_deg","stage_rotation_unit_code")},
                polygon_xy_mm=outline["corners_xy_mm"], pixel_to_stage_um=lens["pixel_to_stage_um"],
                parcentric_vs_50_um=lens["parcentric_vs_50_um"])
    write_json(out/"run.json",dict(plan=plan,tiles=tiles,status=run["status"],attempts=[],
               archived_frame_timing=dict(first_to_last_s=duration, median_interval_s=float(np.median(np.diff(frame_times))),
                                          tiles=len(tiles))))


def correspondence(tiles, positions):
    h,w = tiles[0].shape[:2]
    links = []
    seams = []
    for i,j in sorted(cKDTree(positions).query_pairs(np.hypot(w,h))):
        offset = np.rint(positions[j]-positions[i]).astype(int)
        x,y = np.maximum(offset,0)+3
        xx,yy = np.minimum(offset,0)+[w,h]-3
        if min(xx-x, yy-y) < 25:
            continue
        seams.append((i,j))
        dx,dy = offset
        a,b = (tiles[i][y:yy,x:xx], tiles[j][y-dy:yy-dy,x-dx:xx-dx])
        a,b = [cv2.cvtColor(t,cv2.COLOR_RGB2GRAY).astype(np.float32) for t in (a,b)]
        if min(a.std(),b.std()) < 2:
            continue
        a,b = [t-cv2.GaussianBlur(t,(0,0),3) for t in (a,b)]
        window = cv2.createHanningWindow((xx-x,yy-y),cv2.CV_32F)
        shift, peak = cv2.phaseCorrelate(a,b,window)
        if not np.isfinite([*shift,peak]).all() or peak < .35 or np.linalg.norm(shift) > min(30, (xx-x)/4, (yy-y)/4):
            continue
        links.append((i,j,offset-np.asarray(shift)-(positions[j]-positions[i]),float(peak)))
    return links,seams


def solve_registration(links, count):
    # Weak stage priors anchor each disconnected region in the common coordinate system.
    row, col, values, rhs = [], [], [], []
    for k,(i,j,delta,weight) in enumerate(links):
        row.extend([k,k]); col.extend([i,j]); values.extend([-weight,weight]); rhs.append(delta*weight)
    for i in range(count):
        row.append(i+len(links)); col.append(i); values.append(.1); rhs.append(np.zeros(2))
    system = coo_matrix((values,(row,col)),shape=(len(rhs),count)).tocsr()
    return np.array([lsqr(system, target)[0] for target in np.asarray(rhs).T]).T


def registration(tiles, coordinates):
    links,seams = correspondence(tiles,coordinates)
    return solve_registration(links,len(tiles)), links, seams


def registration_evidence(links, shifts, ratio, matrix):
    connected = {index for i,j,_,_ in links for index in (i,j)}
    split = np.random.default_rng(27).permutation(len(links))
    count = len(shifts)
    train = [links[k] for k in split[len(links)//5:]]
    supported = {index for i,j,_,_ in train for index in (i,j)}
    test = [links[k] for k in split[:len(links)//5] if set(links[k][:2]) <= supported]
    correction = np.linalg.norm((shifts*ratio)@matrix.T,axis=1)
    diagnostics = dict(tiles_with_texture_links=len(connected), tiles_without_texture_links=count-len(connected),
                       median_correction_um=float(np.median(correction)), max_correction_um=float(correction.max()),
                       heldout_texture_links=len(test))
    if test:
        fitted = solve_registration(train,count)
        before = np.linalg.norm((np.array([d for _,_,d,_ in test])*ratio)@matrix.T,axis=1)
        after = np.linalg.norm((np.array([d-(fitted[j]-fitted[i]) for i,j,d,_ in test])*ratio)@matrix.T,axis=1)
        diagnostics.update(heldout_stage_median_um=float(np.median(before)),
                           heldout_registered_median_um=float(np.median(after)),
                           heldout_stage_p90_um=float(np.percentile(before,90)),
                           heldout_registered_p90_um=float(np.percentile(after,90)),
                           heldout_stage_max_um=float(before.max()),heldout_registered_max_um=float(after.max()))
    return diagnostics


def shading(tiles, positions, seams):
    spec = importlib.util.spec_from_file_location("friday_flatfield", ARCHIVE_ANALYSIS/"mosaic_flatfield.py")
    algorithm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(algorithm)
    samples = algorithm.overlap_data(tiles, positions, seams)
    if len(samples) < 10:
        return None, dict(status="insufficient quiet overlaps", overlap_pairs=len(samples))
    support = np.concatenate([s[2] for s in samples])
    if np.linalg.matrix_rank(support) != support.shape[1] or np.linalg.cond(support) > 1000:
        return None, dict(status="insufficient spatial diversity", overlap_pairs=len(samples))
    held = algorithm.validate(samples)
    before,after = [float(np.median([r[key] for r in held])) for key in ("before_pct","after_pct")]
    per_channel = {key: np.median([r[key] for r in held],axis=0).tolist()
                   for key in ("before_pct","after_pct")}
    evidence = dict(overlap_pairs=len(samples), heldout_before_pct=before, heldout_after_pct=after,
                    heldout_rgb_median_pct=per_channel)
    if after >= before:
        return None, dict(evidence, status="held-out overlaps did not improve")
    c = algorithm.fit(samples)
    x,y = np.meshgrid(np.linspace(-1,1,tiles[0].shape[1]), np.linspace(-1,1,tiles[0].shape[0]))
    gain = np.exp(-(algorithm.basis(x.ravel(),y.ravel())@c).reshape(x.shape))
    if not np.isfinite(gain).all() or gain.min() < .5 or gain.max() > 2:
        return None, dict(evidence, status="implausible field correction")
    return gain.astype(np.float32), dict(evidence, status="accepted",
                                       gain_min=float(gain.min()),gain_max=float(gain.max()))


def overlay(path, layout, plane, review, output):
    plt = pyplot()
    image = plt.imread(path)
    x,y = np.asarray(layout["top_left_xy_um"])/1000
    d = layout["um_per_preview_pixel"]/1000
    fig,ax = plt.subplots(figsize=(9,7),layout="constrained")
    ax.imshow(image,extent=[x,x+image.shape[1]*d,y-image.shape[0]*d,y])
    model = plane["models"][plane["selected"]]
    ax.scatter(*np.array([r["xy_mm"] for r in model["rows"]]).T,marker="s",ec="white",label="Focus anchors")
    if review and review["validation"]:
        residual = review["metrics"][plane["selected"]]["residual_um"]
        limit = max(.4,max(map(abs,residual)))
        scatter = ax.scatter(*np.array([r["xy_mm"] for r in review["validation"]]).T,c=residual,cmap="coolwarm",
                             vmin=-limit,vmax=limit,ec="black",label="Independent focus")
        fig.colorbar(scatter,ax=ax,label="Measured − predicted Z (µm)")
    ax.set(xlabel="Reference X (mm)",ylabel="Reference Y (mm)")
    ax.legend()
    fig.savefig(output,dpi=150)
    plt.close(fig)


def raster_images(directory, rows, choose_sharper, *, checkpoint=None):
    paths, evidence = [], []
    for row in rows:
        if checkpoint:
            checkpoint("Reviewing saved frame pairs")
        images = row["images"]
        if not choose_sharper or len(images) == 1:
            paths.append(images[0])
            continue
        if len(images) != 2:
            raise ValueError(f'Expected two original frames for {row["id"]}')
        scores = []
        for image in images:
            pixels = read_image(directory/image)
            reduced = cv2.resize(pixels, (960, 684), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(reduced, cv2.COLOR_RGB2GRAY).astype(np.float32)
            lap = cv2.Laplacian(cv2.GaussianBlur(gray, (0, 0), .8), cv2.CV_32F)
            scores.append(float(np.mean(lap**2)))
        picked = 0 if scores[0] > 1.2*scores[1] else 1
        paths.append(images[picked])
        evidence.append(dict(id=row["id"], images=images, scores=scores, selected=picked+1))
    return paths, evidence


def frame_cadence(tiles, attempts):
    intervals = []
    starts = {a["from_tile"] for a in attempts if "from_tile" in a}
    for index,(before,after) in enumerate(zip(tiles,tiles[1:]),start=1):
        if index in starts or not before.get("frames") or not after.get("frames"):
            continue
        t0,t1 = (r["frames"][-1].get("received_monotonic_s") for r in (before,after))
        if t0 is not None and t1 is not None and t1 > t0:
            intervals.append(t1-t0)
    if not intervals:
        return None
    return dict(intervals=len(intervals),mean_s=float(np.mean(intervals)),median_s=float(np.median(intervals)),
                p95_s=float(np.percentile(intervals,95)))


def source_crop(directory, point, size, output, image_root=None):
    """Extract native RGB at a stage position using a single recorded field."""
    manifest = read_recipe(directory/"source-tiles.json")
    size = np.asarray(size)
    if np.any(size < 1) or not np.isfinite(point).all():
        raise ValueError("Supply finite stage XY and positive crop dimensions")
    wh = np.array(manifest["frame_wh"])
    matrix = np.array(manifest["pixel_to_stage_um"])
    centers = np.array([t["registered_center_mm"] for t in manifest["tiles"]])
    camera = np.linalg.solve(matrix,((point-centers)*1000).T).T+(wh-1)/2
    corners = np.rint(camera-(size-1)/2).astype(int)
    margins = np.minimum(corners,wh-corners-size).min(axis=1)
    tile = int(np.argmax(margins))
    if margins[tile] < 0:
        raise ValueError("No one source field covers this crop. Reduce the size or select a different center.")
    x,y = corners[tile]
    w,h = size
    entry = manifest["tiles"][tile]
    root = Path(manifest["image_root"]) if image_root is None else image_root
    image = read_image(root/entry["image"])
    if image.shape != (wh[1],wh[0],3) or image.dtype != np.uint8:
        raise ValueError("Source frame differs from the original RGB24 geometry")
    area = np.s_[y:y+h,x:x+w]
    crop = image[area]
    output.mkdir(parents=True,exist_ok=False)
    write_png(output/"rgb.png",crop)
    if gain := manifest["gain_file"]:
        field = cv2.resize(np.load(directory/gain,allow_pickle=False),tuple(wh),interpolation=cv2.INTER_LINEAR)
        np.save(output/"rgb-flatfield.npy",crop.astype(np.float32)*field[area][...,None],allow_pickle=False)
    write_json(output/"source.json",dict(tile=entry,requested_xy_mm=list(point),source_xywh=list(map(int,(x,y,w,h))),
        pixel_to_stage_um=matrix.tolist(), corrected_file="rgb-flatfield.npy" if gain else None,
        corrected_values="float RGB DN, shared gain, no additional clipping" if gain else None,
        fraction_at_0_rgb=np.mean(crop==0,axis=(0,1)).tolist(),
        fraction_at_255_rgb=np.mean(crop==255,axis=(0,1)).tolist()))


def render(directory, out, validation=None, plane=None, *, choose_sharper=True,
           image_root=None, native_tiles=False, full_png=False, average_verified_pairs=True,
           checkpoint=None):
    run,matrix,wh,pos = data(directory)
    plan = run["plan"]
    source = directory if image_root is None else image_root
    for row in run["tiles"]:
        # Older compactions preserved the TIFF names in their journals.
        row["images"] = [str(Path(name).with_suffix(".png"))
                         if not (source/name).is_file() and (source/Path(name).with_suffix(".png")).is_file()
                         else name for name in row["images"]]
    out.mkdir(parents=True,exist_ok=False)
    cfg = dict(pixel_to_stage_um=matrix,frame_wh=wh.tolist())

    def assemble(dest, xy, images, *, tile_size=None, load=None, feather=False):
        dest.mkdir()
        rows = [dict(image=image,stage_xy_um=p*1000,cross_xy_um=p*1000) for p,image in zip(xy,images)]
        layout = mosaic(source,dest,rows,cfg,tile_size=tile_size,load_image=load,feather=feather,register_grid=False)
        write_json(dest/"layout.json",layout)
        return layout

    originals, frame_selection = raster_images(source, run["tiles"], choose_sharper, checkpoint=checkpoint)
    verified = {image:row["images"] for image,row in zip(originals,run["tiles"],strict=True)
                if average_verified_pairs and row.get("pair_quality",{}).get("stable") is True
                and len(row["images"]) == 2}

    def map_pixels(image):
        if checkpoint:
            checkpoint("Reading saved tiles for mosaic registration")
        if image in verified:
            a,b = (read_image(source/item) for item in verified[image])
            return cv2.addWeighted(a,.5,b,.5,0.)
        return read_image(source/image)

    if frame_selection:
        write_json(out/"pair-selection.json", frame_selection)
    # Keep the alignment solve small even for dense 20x rasters.
    divisor = max(1, int(np.ceil(max(wh)/480)))
    small_wh = np.maximum(1,wh//divisor)
    ratio = wh/small_wh
    tiles = [cv2.resize(map_pixels(image),tuple(small_wh),interpolation=cv2.INTER_AREA) for image in originals]
    coordinates = np.linalg.solve(matrix, (1000*(pos-pos[0])).T).T/ratio
    shifts,links,seams = registration(tiles,coordinates)
    coarse = pos + (shifts*ratio)@matrix.T/1000
    alignment = registration_evidence(links,shifts,ratio,matrix)
    local_result = False
    if plan.get("kind") in (None, "raster") and 4 <= len(originals) <= 16:
        grid = np.asarray([row.get("xy_mm", row["actual"]["stage_mm"]) for row in run["tiles"]])
        if plan.get("grid_axes") == "camera":
            grid = (grid-grid[0]) @ np.linalg.inv(matrix).T
        try:
            matrix, patch_review, _ = fit_grid(lambda index: map_pixels(originals[index]),
                                               pos*1000,matrix,grid=grid)
        except ValueError as exc:
            registered = None
            patch_review = dict(status="unverified small-grid alignment", reason=str(exc))
        else:
            local_result = True
            registered = pos
            cfg["pixel_to_stage_um"] = matrix.tolist()
    elif plan.get("kind") in (None, "raster"):
        registered, patch_review, _ = refine_raster(lambda index: map_pixels(originals[index]),
                                                     pos, matrix, run, prior_centers=coarse)
    else:
        registered, patch_review = None, dict(status="targeted acquisition")
    if registered is None:
        use_coarse = alignment["heldout_texture_links"] > 0 and all(
            alignment[f"heldout_registered_{key}_um"] < alignment[f"heldout_stage_{key}_um"]
            for key in ("median", "p90"))
        registered = coarse if use_coarse else pos
        patch_review["selected"] = "coarse" if use_coarse else "stage"
        print(f"Mosaic placement: {patch_review['selected']} ({patch_review['status']}).", flush=True)
    elif local_result:
        print(f"Mosaic placement checked across {patch_review['corroborated_pairs']} overlaps.", flush=True)
    else:
        error = patch_review["models"][patch_review["selected"]]
        pitch = float(np.linalg.svd(matrix, compute_uv=False).min())
        patch_review["heldout_p90_native_px"] = error["p90_um"] / pitch
        print(f"Mosaic placement: {patch_review['selected']} on {patch_review['locked_test_pairs']} "
              f"held-out overlaps, median {error['median_um']:.2f} um, p90 {error['p90_um']:.2f} um.", flush=True)
        if patch_review["tiles_without_verified_links"] or patch_review["heldout_p90_native_px"] > 4:
            print("Some seams still need visual review; see registration.patch_validation in raster-review.json.",
                  flush=True)
    alignment["patch_validation"] = patch_review
    corrected_coordinates = np.linalg.solve(matrix, (1000*(registered-pos[0])).T).T/ratio
    if checkpoint:
        checkpoint("Rendering registered mosaic")
    layout = assemble(out/"registered",registered,originals,load=map_pixels,feather=local_result)
    gain,flat = shading(tiles,corrected_coordinates,seams)
    write_json(out/"source-tiles.json",dict(image_root=str(source.resolve()), run=str((directory/"run.json").resolve()),
        frame_wh=wh.tolist(), pixel_to_stage_um=matrix.tolist(), stage_rotation_deg=plan["start"]["stage_rotation_deg"],
        reference="50x-equivalent stage coordinates", pixel_origin="center at (frame_wh - 1) / 2",
        registration=patch_review,
        gain_file="flatfield-gain.npy" if gain is not None else None,
        gain_upsampling="OpenCV INTER_LINEAR to frame_wh",
        tiles=[dict(id=row["id"],image=image,originals=row["images"],registered_center_mm=center.tolist(),
                    actual=row["actual"], rendered_from=verified.get(image,[image]),pair_quality=row.get("pair_quality"))
               for row,image,center in zip(run["tiles"],originals,registered,strict=True)]))
    corrected = map_pixels
    if gain is not None:
        np.save(out/"flatfield-gain.npy",gain,allow_pickle=False)
        full_gain = cv2.resize(gain,tuple(wh),interpolation=cv2.INTER_LINEAR)

        def corrected(image):
            src = map_pixels(image)
            peak = np.maximum(np.maximum(src[...,0],src[...,1]),src[...,2])
            multiplier = np.minimum(full_gain,np.float32(255)/np.maximum(1,peak))
            return np.rint(src*multiplier[...,None]).astype(np.uint8)

        assemble(out/"illumination-corrected",registered,originals,load=corrected,feather=local_result)
    focus = read_recipe(plane) if plane else plan["plane"]
    if focus["mounting_id"] != plan["start"]["mounting_id"]:
        raise ValueError("Mosaic and focus overlay must belong to the same mounting")
    overlay(out/"registered/mosaic.png",layout,focus,read_recipe(validation) if validation else None,out/"focus-overlay.png")
    attempts = run["attempts"]
    elapsed = sum(a.get("wall_s",0.) for a in attempts)
    fields = [r["timings_s"] for r in run["tiles"] if "timings_s" in r]
    medians = {key:float(np.median([r[key] for r in fields if key in r]))
               for key in sorted({key for r in fields for key in r})}
    write_json(out/"raster-review.json",dict(objective=plan["recipe"]["objective"], status=run["status"],
        complete_tiles=len(originals),planned_tiles=len(plan["sites"]),wall_s=elapsed,
        tiles_per_minute=60*len(originals)/elapsed if elapsed else None, component_median_s=medians,
        attempts=attempts, within_attempt_pair_cadence=frame_cadence(run["tiles"],attempts),
        archived_frame_timing=run.get("archived_frame_timing"),
        row_transition_tile_s=[r["tile_s"] for prev,r in zip(run["tiles"],run["tiles"][1:]) if "tile_s" in r and prev["row"]!=r["row"]],
        alignment_links=len(links),overlapping_pairs=len(seams), registration=alignment,
        registered_xy_mm=registered.tolist(), flatfield=flat,
        native_mosaic=dict(layout="native/layout.json", flatfield_applied=gain is not None) if native_tiles or full_png else None))
    if native_tiles or full_png:
        native = assemble(out/"native",registered,originals,tile_size=1024,load=corrected,feather=local_result)
        if full_png:
            export_png(out/"native",native,out/"mosaic-full.png")


def nested(runs, point, output):
    plt = pyplot()
    best = {}
    mounting = None
    for folder in runs:
        run,matrix,wh,pos = data(folder)
        current = run["plan"]["start"]["mounting_id"]
        if mounting is not None and mounting != current:
            raise ValueError("Nested images must belong to one chip mounting")
        mounting = current
        coords = np.linalg.solve(matrix,((point-pos)*1000).T).T+(wh-1)/2
        quality = (np.minimum(coords, wh-1-coords)/wh).min(axis=1)
        index = int(np.argmax(quality))
        if quality[index] < 0:
            continue
        row = run["tiles"][index]
        mag = run["plan"]["recipe"]["objective"]
        if mag not in best or quality[index] > best[mag][0]:
            best[mag] = (quality[index],mag,folder/row["images"][0],coords[index],matrix)
    if not best:
        raise ValueError("Point is outside the recorded fields")
    records = [best[mag][1:] for mag in sorted(best)]
    fig,axes = plt.subplots(1,len(records),figsize=(4*len(records),4),squeeze=False,layout="constrained")
    for i,(mag,path,pixel,matrix) in enumerate(records):
        ax = axes[0,i]
        pixels = read_image(path)
        ax.imshow(pixels)
        ax.plot(*pixel,"r+")
        if i+1 < len(records):
            _,next_path,next_pixel,next_matrix = records[i+1]
            h,w = read_image(next_path).shape[:2]
            corners = np.array([[0,0],[w-1,0],[w-1,h-1],[0,h-1],[0,0]])
            projected = np.linalg.solve(matrix, ((corners-next_pixel)@next_matrix.T).T).T+pixel
            ax.plot(*projected.T,color="gold")
            ax.set_xlim(0,pixels.shape[1]); ax.set_ylim(pixels.shape[0],0)
        ax.set_title(f"{mag}× | {path.parent.name}")
        ax.axis("off")
    fig.savefig(output,dpi=165)
    plt.close(fig)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("raster")
    p.add_argument("run",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--validation",type=Path)
    p.add_argument("--plane",type=Path,help="Use the final edge plane as the overlaid focus evidence")
    p.add_argument("--sharper-pair", action=argparse.BooleanOptionalAction, default=True,
                   help="Review both originals and select one for unverified pairs")
    p.add_argument("--image-root", type=Path, help="Image directory when the run manifest and images are stored separately")
    p.add_argument("--native-tiles", action="store_true", help="Also write a native-sampling mosaic in 1024-pixel PNG blocks")
    p.add_argument("--full-png", action="store_true", help="Build native blocks and stream them into one full-resolution PNG")
    p.add_argument("--average-verified-pairs",action=argparse.BooleanOptionalAction,default=True,
                   help="Average pairs accepted by the stationary screen")
    p = sub.add_parser("full-png", help="Export existing native blocks to a single PNG")
    p.add_argument("blocks",type=Path)
    p.add_argument("output",type=Path)
    p = sub.add_parser("source-crop",help="Extract a native, unwarped RGB crop at a stage position")
    p.add_argument("map",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--xy",type=float,nargs=2,required=True,help="Map coordinates in mm")
    p.add_argument("--size",type=int,nargs=2,default=(512,512),help="Width and height in original camera pixels")
    p.add_argument("--image-root",type=Path,help="Relocated original image directory")
    p = sub.add_parser("nested")
    p.add_argument("output",type=Path)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--xy",type=float,nargs=2)
    source.add_argument("--targets",type=Path,help="Draw all marked flake targets in the output folder")
    p.add_argument("runs",type=Path,nargs="+")
    p = sub.add_parser("archive")
    for name in ("friday","optics","plane","output"):
        p.add_argument(name,type=Path)
    args = parser.parse_args(argv)
    if args.command == "raster":
        render(args.run,args.output,args.validation,args.plane,choose_sharper=args.sharper_pair,
               image_root=args.image_root,native_tiles=args.native_tiles,full_png=args.full_png,
               average_verified_pairs=args.average_verified_pairs)
    elif args.command == "full-png":
        export_png(args.blocks,read_recipe(args.blocks/"layout.json"),args.output)
    elif args.command == "source-crop":
        source_crop(args.map,np.asarray(args.xy),args.size,args.output,args.image_root)
    elif args.command == "archive":
        archived(args.friday,args.optics,args.plane,args.output)
    elif args.targets:
        args.output.mkdir(parents=True,exist_ok=False)
        target = read_recipe(args.targets)
        for row in target["flakes"]:
            try:
                nested(args.runs,np.asarray(row["world_xy_mm"]),args.output/(row["id"]+".png"))
            except ValueError as exc:
                if str(exc)!="Point is outside the recorded fields":
                    raise
                print(f'{row["id"]}: {exc}')
    else:
        nested(args.runs,np.asarray(args.xy),args.output)


if __name__ == "__main__":
    main()
