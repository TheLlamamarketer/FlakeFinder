"""Build raster mosaics, focus overlays and registered magnification comparisons offline."""

import argparse
import importlib.util
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import lsqr
from scipy.spatial import cKDTree

from ..calibration.images import read_image, write_json, write_png
from ..calibration.map_products import mosaic
from ..calibration.map_recipe import read_recipe
from ..calibration.report import pyplot
from ..monday_focus import ARCHIVE_ANALYSIS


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


def registration(tiles, coordinates):
    links,seams = correspondence(tiles,coordinates)
    count = len(tiles)
    # Weak stage priors anchor each disconnected region in the common coordinate system.
    row, col, values, rhs = [], [], [], []
    for k,(i,j,delta,weight) in enumerate(links):
        row.extend([k,k]); col.extend([i,j]); values.extend([-weight,weight]); rhs.append(delta*weight)
    for i in range(count):
        row.append(i+len(links)); col.append(i); values.append(.1); rhs.append(np.zeros(2))
    system = coo_matrix((values,(row,col)),shape=(len(rhs),count)).tocsr()
    corrections = np.array([lsqr(system, target)[0] for target in np.asarray(rhs).T]).T
    return corrections, links, seams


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
    evidence = dict(overlap_pairs=len(samples), heldout_before_pct=before, heldout_after_pct=after)
    if after >= before:
        return None, dict(evidence, status="held-out overlaps did not improve")
    c = algorithm.fit(samples)
    x,y = np.meshgrid(np.linspace(-1,1,tiles[0].shape[1]), np.linspace(-1,1,tiles[0].shape[0]))
    gain = np.exp(-(algorithm.basis(x.ravel(),y.ravel())@c).reshape(x.shape))
    if not np.isfinite(gain).all() or gain.min() < .5 or gain.max() > 2:
        return None, dict(evidence, status="implausible field correction")
    return gain.astype(np.float32), dict(evidence, status="accepted")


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


def raster_images(directory, rows, choose_sharper):
    paths, evidence = [], []
    for row in rows:
        images = row["images"]
        if not choose_sharper:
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


def render(directory, out, validation=None, plane=None, *, choose_sharper=False):
    run,matrix,wh,pos = data(directory)
    plan = run["plan"]
    out.mkdir(parents=True,exist_ok=False)
    cfg = dict(pixel_to_stage_um=matrix,frame_wh=wh.tolist())

    def assemble(dest, source, xy, images):
        dest.mkdir()
        rows = [dict(image=image,stage_xy_um=p*1000,cross_xy_um=p*1000) for p,image in zip(xy,images)]
        layout = mosaic(source,dest,rows,cfg)
        write_json(dest/"layout.json",layout)
        return layout

    originals, frame_selection = raster_images(directory, run["tiles"], choose_sharper)
    if frame_selection:
        write_json(out/"pair-selection.json", frame_selection)
    assemble(out/"original",directory,pos,originals)
    # Keep the alignment solve small even for dense 20x rasters.
    divisor = max(1, int(np.ceil(max(wh)/480)))
    small_wh = np.maximum(1,wh//divisor)
    ratio = wh/small_wh
    tiles = [cv2.resize(read_image(directory/image),tuple(small_wh),interpolation=cv2.INTER_AREA) for image in originals]
    coordinates = np.linalg.solve(matrix, (1000*(pos-pos[0])).T).T/ratio
    shifts,links,seams = registration(tiles,coordinates)
    registered = pos + (shifts*ratio)@matrix.T/1000
    layout = assemble(out/"registered",directory,registered,originals)
    gain,flat = shading(tiles,coordinates+shifts,seams)
    if gain is not None:
        full_gain = cv2.resize(gain,tuple(wh),interpolation=cv2.INTER_LINEAR)
        with TemporaryDirectory(dir=out) as scratch:
            scratch = Path(scratch)
            corrected = []
            for index,image in enumerate(originals):
                src = read_image(directory/image)
                name = f"{index:05d}.png"
                write_png(scratch/name,np.clip(np.rint(src*full_gain[...,None]),0,255).astype(np.uint8))
                corrected.append(name)
            assemble(out/"illumination-corrected",scratch,registered,corrected)
    focus = read_recipe(plane) if plane else plan["plane"]
    if focus["mounting_id"] != plan["start"]["mounting_id"]:
        raise ValueError("Mosaic and focus overlay must belong to the same mounting")
    overlay(out/"registered/mosaic.png",layout,focus,read_recipe(validation) if validation else None,out/"focus-overlay.png")
    attempts = run["attempts"]
    elapsed = sum(a.get("wall_s",0.) for a in attempts)
    fields = [r["timings_s"] for r in run["tiles"] if "timings_s" in r]
    medians = {key:float(np.median([r[key] for r in fields])) for key in fields[0]} if fields else {}
    write_json(out/"raster-review.json",dict(objective=plan["recipe"]["objective"], status=run["status"],
        complete_tiles=len(originals),planned_tiles=len(plan["sites"]),wall_s=elapsed,
        tiles_per_minute=60*len(originals)/elapsed if elapsed else None, component_median_s=medians,
        attempts=attempts, archived_frame_timing=run.get("archived_frame_timing"),
        row_transition_tile_s=[r["tile_s"] for prev,r in zip(run["tiles"],run["tiles"][1:]) if "tile_s" in r and prev["row"]!=r["row"]],
        alignment_links=len(links),overlapping_pairs=len(seams), registered_xy_mm=registered.tolist(), flatfield=flat))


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
    p.add_argument("--sharper-pair", action="store_true", help="Review both originals and select the sharper frame per tile")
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
        render(args.run,args.output,args.validation,args.plane,choose_sharper=args.sharper_pair)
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
