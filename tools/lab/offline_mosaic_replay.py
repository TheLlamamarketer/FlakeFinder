"""Replay experimental region discovery on archived bursts, mosaics and revisits."""

import argparse
import csv
from dataclasses import asdict, replace
from functools import lru_cache
from itertools import product
from pathlib import Path
import platform
from time import perf_counter

import cv2
import numpy as np

from flakefinder.analysis.overlap_registration import correspondence, prepare_image, side_neighbors
from flakefinder.analysis.report import pyplot
from flakefinder.detection.compare_views import register_views
from flakefinder.detection.region_layer_map import model_scores
from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics.prepare import write_rows
from tools.lab.dec17_review import burst, conditions, metadata_check, normalize, signature
from tools.lab.offline_color_ablation import REFIT, ROOT
from tools.lab.dec21_broadband_50x import load
from tools.lab.mosaic_regions import Settings, fuse, intersection, prepare, propose


FIXED = Settings()
SIGNALS = ("red", "red–green", "joint RGB", "RGB directions")
POLICIES = {**{s:replace(FIXED, signal=s) for s in SIGNALS},
            "red–green 5.5%": replace(FIXED, signal="red–green", threshold=.055),
            "RGB directions 7%": replace(FIXED, threshold=.07),
            "RGB directions 7% + halo gate": replace(FIXED, threshold=.07, bright_halo_um=1.5)}
STEP = 4
MANUAL = Path("results/offline-mosaic-replay/review-points.csv")


def small_gain(profile, shape, step):
    model = np.asarray(profile["sensor_model"], np.float32)
    if model.ndim == 0:
        return None
    h, w = shape[:2]
    x, y = np.meshgrid(2*(np.arange(w//step)*step+(step-1)/2)/(w-1)-1,
                       2*(np.arange(h//step)*step+(step-1)/2)/(h-1)-1)
    values = np.stack((np.ones_like(x), x, y, x*x, x*y, y*y), axis=-1).astype(np.float32)
    return model[0]/(values@model)


def pitch(matrix):
    return float(np.sqrt(abs(np.linalg.det(matrix))))


def local_prepare(image, pixel_pitch, step=STEP, profile=None):
    gain = small_gain(profile, image.shape, step) if profile is not None else None
    return prepare(image, pixel_pitch, step, gain=gain)


def score_truth(regions, target):
    if target is None:
        return {}
    hits = []
    for region in regions:
        x, y, r, b = region.bbox
        shared = np.count_nonzero(region.mask & target[y:b, x:r])
        hits.append((shared/target.sum(), shared/max(1, region.mask.sum()), region))
    best = max(hits, key=lambda a: a[0], default=(0., 0., None))
    return dict(known_interior_detected=bool(best[0] >= .25), known_interior_coverage=float(best[0]),
                known_interior_fraction_of_proposal=float(best[1]))


def registered_burst(files):
    """Stream native images into an aligned average; retain the registration evidence."""
    reference = read_image(files[0])
    ref = prepare_image(reference)
    window = cv2.createHanningWindow(ref.shape[::-1], cv2.CV_32F)
    accum = reference.astype(np.float32)
    clipped = cv2.inRange(reference,(8.,8.,8.),(253.,253.,253.))==0
    samples = [(0,reference)]
    shots = set(np.linspace(0, len(files)-1, min(len(files), 5), dtype=int).tolist())
    proof = [dict(index=0, response=1., shift_px=[0., 0.], accepted=True)]
    h, w = ref.shape
    for i, path in enumerate(files[1:], 1):
        image = read_image(path)
        if i in shots:
            samples.append((i,image))
        (x, y), response = cv2.phaseCorrelate(ref.copy(), prepare_image(image), window)
        shift = np.array([x, y])*2
        passed = np.isfinite(shift).all() and response >= .16 and np.linalg.norm(shift) <= 8
        proof.append(dict(index=i, response=float(response), shift_px=shift.tolist(), accepted=bool(passed)))
        if passed:
            warp = np.float32([[1, 0, -shift[0]], [0, 1, -shift[1]]])
            accum += cv2.warpAffine(image.astype(np.float32), warp, (2*w, 2*h),
                                    flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            invalid = cv2.inRange(image,(8.,8.,8.),(253.,253.,253.))==0
            clipped |= cv2.warpAffine(invalid.astype(np.float32), warp, (2*w, 2*h),
                                       flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)>0
    accum /= sum(r["accepted"] for r in proof)
    accum[clipped] = 0
    return reference, samples, accum, proof


def translate(reference, image):
    first, second = prepare_image(reference), prepare_image(image)
    offset, score = cv2.phaseCorrelate(first, second, cv2.createHanningWindow(first.shape[::-1], cv2.CV_32F))
    shift = 2*np.asarray(offset)
    if score < .16 or not np.isfinite(shift).all() or np.linalg.norm(shift)>60:
        raise ValueError(f"Unqualified registration: {shift}, response {score:.2f}")
    return shift, float(score)


def bursts(history, out, matrix, timings):
    day = history/"2026-12-16"
    original = day/"Layers and aperture/layers/verified-mono-20261216-124602"
    truth = np.load(day/"Reviews/reviews/offline-20261216-131122/independent-mask.npy", allow_pickle=False) == 1
    records = []
    for name, ctx, meta, files in conditions(original):
        frames = load(files[0].parent/"frames.json")["frames"]
        if any(signature(f["metadata"])!=signature(meta) or f["metadata"]["exposure_us"]!=meta["exposure_us"]
               for f in frames):
            raise ValueError(f"{name} contains mixed camera settings")
        records.append((name,ctx,meta,files,False))
    for prefix in ("130720", "130755"):
        folder, = (day/"Calibration").glob(f"high-snr_20261216_{prefix}*")
        ctx, meta, files = burst(folder)
        records.append((folder.name, ctx, meta, files, True))
    profiles = load(REFIT)["profiles"]
    pt = pitch(matrix)
    rows, sensitivity, registrations, selected, stability = [], [], {}, {}, []
    reference = None
    candidates = {}
    for name, ctx, meta, files, blank in records:
        iris = ctx["optics"]["aperture_mm"]
        if meta["recorded_camera_profile"]["processing"]["scene"] != 80 or ctx["objective"] != 20:
            raise ValueError(f"{name} requires archived 20× Linear frames")
        camera = {"exposure_us": meta["exposure_us"], "wb": meta["recorded_camera_profile"]["white_balance_rgb"]}
        begin = perf_counter()
        first, samples, avg, proof = registered_burst(files)
        elapsed = perf_counter()-begin
        registrations[name] = dict(frames=proof, archive_elapsed_s=elapsed, **camera)
        if reference is None:
            reference = first
        if blank:
            target = None
        else:
            offset, response = translate(reference, first)
            registrations[name].update(relative_to_first_visit_px=offset.tolist(), phase_response=response)
            h, w = truth.shape
            mapped = cv2.warpAffine(truth.astype(np.uint8),
                                    np.float32([[1, 0, offset[0]], [0, 1, offset[1]]]), (w, h))
            target = cv2.resize(mapped.astype(np.float32), (w//STEP, h//STEP), interpolation=cv2.INTER_AREA) > .5
        profile = profiles.get(str(iris))
        local = {}
        for variant, sample, index in [("native", image, k) for k,image in samples] + [("average", avg, -1)]:
            start = perf_counter()
            prepared = local_prepare(sample, pt, profile=profile)
            prep_ms = 1000*(perf_counter()-start)
            for signal in SIGNALS:
                start = perf_counter()
                regions = propose(prepared, pt*STEP, replace(FIXED, signal=signal))
                proposal_ms = 1000*(perf_counter()-start)
                area = float(prepared[2].sum()*(pt*STEP)**2/1e6)
                rows.append(dict(field=name, iris_mm=iris, input=variant, sample_index=index, signal=signal,
                                 aperture_profile="20× Linear", blank=blank, proposals=len(regions), valid_mm2=area,
                                 proposal_density_per_mm2=len(regions)/area, **score_truth(regions,target)))
                timings.append(dict(dataset="burst", field=name, input=variant, signal=signal,
                                    step=STEP, prep_ms=prep_ms, proposal_ms=proposal_ms))
                local[signal,index] = regions
                if variant == "average" and not blank:
                    candidates[name, signal] = regions
            if variant == "average":
                selected[name] = (sample, target, iris, blank)
            if variant == "average" or index == 0:
                for signal, threshold, morph, size_factor in product(SIGNALS, (.025,.04,.055,.07),
                                                                     (0.,.9,1.8), (.6,1.,1.6)):
                    option = Settings(signal, threshold, morph, 5*size_factor, 5*size_factor**2)
                    regions = propose(prepared, pt*STEP, option)
                    sensitivity.append(dict(field=name, iris_mm=iris, input=variant, blank=blank,
                                            **asdict(option), proposals=len(regions), **score_truth(regions,target)))
        for signal in SIGNALS:
            averaged = local[signal,-1]
            sightings = np.zeros(len(averaged), int)
            for index, _ in samples:
                offset = -np.asarray(proof[index]["shift_px"])/STEP
                if not proof[index]["accepted"]:
                    continue
                native = local[signal,index]
                matches = np.zeros((len(averaged),len(native)), bool)
                for i,j in product(range(len(averaged)),range(len(native))):
                    shared = intersection(averaged[i],native[j],offset)
                    matches[i,j] = shared>=3 and shared >= .25*min(averaged[i].mask.sum(),native[j].mask.sum())
                sightings += matches.any(axis=1)
                stability.append(dict(field=name,iris_mm=iris,blank=blank,signal=signal,
                                      native_frame=index,native_regions=len(native),average_regions=len(averaged),
                                      matching_native=int(matches.any(axis=0).sum()),
                                      matching_average=int(matches.any(axis=1).sum())))
            stability.append(dict(field=name,iris_mm=iris,blank=blank,signal=signal,average_regions=len(averaged),
                                  averaged_regions_seen_in_half_of_native_sample=int((sightings>=np.ceil(len(samples)/2)).sum()),
                                  averaged_regions_seen_in_any_native_sample=int((sightings>0).sum())))
        for step in (1, 2):
            start = perf_counter()
            prepared = local_prepare(first, pt, step, profile=profile)
            prep_ms = 1000*(perf_counter()-start)
            start = perf_counter()
            regions = propose(prepared, pt*step, FIXED)
            proposal_ms = 1000*(perf_counter()-start)
            telemetry = dict()
            if target is not None:
                h,w = prepared[2].shape
                tile_target = cv2.resize(mapped.astype(np.float32), (w,h), interpolation=cv2.INTER_AREA) > .5
                telemetry = score_truth(regions, tile_target)
            timings.append(dict(dataset="burst", field=name, input="native", signal=FIXED.signal, step=step,
                                prep_ms=prep_ms, proposal_ms=proposal_ms, proposals=len(regions),
                                **telemetry))
    write_rows(out/"frame-comparison.csv", rows)
    write_rows(out/"frame-stability.csv", stability)
    write_rows(out/"threshold-sensitivity.csv", sensitivity)
    write_json(out/"burst-registration.json", registrations)
    return selected, candidates, registrations


def calibrated_links(images, stage, planned, matrix, step=STEP):
    """Use corroborated image patches and a translation graph anchored by stage readback."""
    xy = np.linalg.solve(2*matrix, (stage-stage[0]).T).T
    neighbors = side_neighbors(planned)

    @lru_cache(maxsize=12)
    def proxy(i):
        return prepare_image(images[i])

    evidence, rejected = correspondence(proxy, xy, neighbors, search=95, patch=90)
    design = np.eye(len(xy))*.12
    values = np.zeros_like(xy)
    if evidence:
        i, j = np.asarray([(r["i"], r["j"]) for r in evidence]).T
        edges = np.eye(len(xy))[j]-np.eye(len(xy))[i]
        shifts = np.asarray([r["shift"] for r in evidence])
        correction = np.linalg.lstsq(np.vstack([design, edges]), np.vstack([values, shifts]), rcond=None)[0]
        residual = np.linalg.norm(edges@correction-shifts, axis=1)*2
        cuts = np.arange(len(edges))
        for k, (r, error) in enumerate(zip(evidence, residual, strict=True)):
            r["graph_residual_native_px"] = float(error)
            keep = cuts!=k
            held = np.linalg.lstsq(np.vstack([design, edges[keep]]),
                                   np.vstack([values, shifts[keep]]), rcond=None)[0]
            r["leave_one_link_out_native_px"] = float(2*np.linalg.norm(edges[k]@held-shifts[k]))
        xy += correction
    links = [(r["i"], r["j"], (xy[r["j"]]-xy[r["i"]])*2/step)
             for r in evidence if r["graph_residual_native_px"] <= 4]
    return xy*2/step, links, dict(candidates=len(neighbors), rejected_patches=rejected,
                                  accepted_pairs=[list(link[:2]) for link in links], evidence=evidence)


def raster(folder, chosen=None):
    run = load(folder/"run.json")
    start = run["plan"]["start"]
    tiles = run["tiles"]
    if chosen is not None:
        tiles = [tile for tile in tiles if tile["id"] in chosen]
    stage = [[1000*v for v in tile["actual"]["stage_mm"]] for tile in tiles]
    images = [read_image(folder/tile["images"][0]) for tile in tiles]
    planned = np.asarray([tile["world_xy_mm"] for tile in tiles])
    if run["plan"].get("grid_axes") == "camera":
        planned = np.linalg.solve(np.asarray(run["plan"]["pixel_to_stage_um"]), (planned-planned[0]).T).T
    return dict(images=images, stage=np.asarray(stage), planned=planned,
                ids=[tile["id"] for tile in tiles], scene=start["processing"]["scene"],
                files=[tile["images"] for tile in tiles])


def datasets(history, matrices):
    dec4 = history/"2026-12-04/Studies/Linear and darkfield qualification/final-raster-20x/background-png"
    dec7 = history/"2026-12-07/Studies/flake-0002-183320"
    layout = load(dec7/"50x-mosaic/layout.json")["sites"]
    focus = load(dec7/"50x-BF/focus/stack.json")["frames"]
    if any(frame["metadata"]["recorded_camera_profile"]["processing"]["scene"]!=80 for frame in focus):
        raise ValueError("Dec07 50× mosaic session lacks a matching Linear focus journal")
    stage = np.array([r["stage_xy_um"] for r in layout])
    legacy = history/"2026-12-02/Studies/Chip A imaging campaign"
    return {
        "Dec04 20x Linear raster": raster(dec4) | dict(folder=dec4, matrix=matrices["20"]),
        "Dec07 50x target mosaic": dict(images=[read_image(dec7/"50x-mosaic"/r["image"]) for r in layout],
            ids=[r["image"] for r in layout], stage=stage, planned=stage/1000, scene=80,
            matrix=matrices["50"], folder=dec7/"50x-mosaic", files=[[r["image"]] for r in layout]),
        "Dec02 20x legacy overlap": raster(legacy/"mosaic20", {
            f"tile_{i:05}" for i in (98,99,150,151,162,163,229,230,231,251,252,253)
        }) | dict(folder=legacy/"mosaic20", matrix=matrices["20"]),
    }


def tile_rows(dataset, proposals, fused, signal, pt, matrix, origin):
    for i, (region, keys) in enumerate(fused):
        x,y,r,b = region.bbox
        half = (np.array(dataset["images"][0].shape[1::-1])-1)/2
        center = (region.center+.5)*STEP-.5
        stage = dataset["stage"][0] + matrix@(center-half-origin*STEP)
        yield dict(id=i+1, signal=signal, source_tiles=[dataset["ids"][j] for j,_ in keys],
                   source_regions=[k+1 for _,k in keys], edge_only=region.edge,
                   clipped_sightings=sum(proposals[j][k].edge for j,k in keys),
                   x=x,y=y,right=r,bottom=b,stage_x_um=float(stage[0]),stage_y_um=float(stage[1]),
                   area_um2=float(region.mask.sum()*pt**2),extent_um=max(r-x,b-y)*pt,
                   color_pct=(100*region.color).tolist(), strength_pct=100*region.strength,
                   texture_pct=100*region.texture)


def mosaic(history, out, matrices, timings):
    summary, positions, diagnostics, gallery = [], [], {}, {}
    for name, dataset in datasets(history, matrices).items():
        pt = pitch(dataset["matrix"])
        images = dataset["images"]
        begin = perf_counter()
        origins, links, proof = calibrated_links(images, dataset["stage"], dataset["planned"], dataset["matrix"])
        diagnostics[name] = proof | dict(registration_ms=1000*(perf_counter()-begin))
        all_regions = {signal:[] for signal in POLICIES}
        valid = []
        for i, image in enumerate(images):
            start = perf_counter()
            try:
                prepared = local_prepare(image, pt)
            except ValueError as exc:
                valid.append(None)
                for items in all_regions.values():
                    items.append([])
                diagnostics[name].setdefault("unqualified_tiles", {})[dataset["ids"][i]] = str(exc)
                continue
            prep_ms = 1000*(perf_counter()-start)
            valid.append(prepared[2])
            for signal, items in all_regions.items():
                start = perf_counter()
                items.append(propose(prepared, pt*STEP, POLICIES[signal]))
                timings.append(dict(dataset=name, field=dataset["ids"][i], input="native", signal=signal, step=STEP,
                                    prep_ms=prep_ms, proposal_ms=1000*(perf_counter()-start)))
        pixels = np.rint(origins).astype(int)
        lo = pixels.min(axis=0)
        hi = pixels.max(axis=0)+np.array(images[0].shape[1::-1])//STEP
        union = np.zeros(tuple((hi-lo)[::-1]), bool)
        for bounds, mask in zip(pixels-lo, valid, strict=True):
            if mask is not None:
                x,y = bounds
                h,w = mask.shape
                union[y:y+h,x:x+w] |= mask
        area = union.sum()*(pt*STEP)**2/1e6
        for signal, items in all_regions.items():
            spec = POLICIES[signal]
            start = perf_counter()
            qualified = fuse(items, origins, links, pt*STEP, spec)
            merge_ms = 1000*(perf_counter()-start)
            rows = list(tile_rows(dataset, items, qualified, signal, pt*STEP, dataset["matrix"], origins[0]))
            rows.sort(key=lambda r:r["strength_pct"]/max(1.5,r["texture_pct"]), reverse=True)
            rows = [r | dict(priority_rank=rank) for rank,r in enumerate(rows,1)]
            if signal in (FIXED.signal, "red", "red–green 5.5%", "RGB directions 7%"):
                positions.extend(r | {"dataset":name} for r in rows)
            solo = fuse(items, origins, [], pt*STEP, spec)
            complete = sum(not r.edge for r,_ in solo)
            rescued = sum(all(items[i][j].edge for i,j in keys) and len(keys)>1 for _,keys in qualified)
            summary.append(dict(dataset=name, scene=dataset["scene"], tiles=len(images), signal=signal,
                                valid_union_mm2=area, raw_sightings=sum(map(len,items)), single_tile_full=complete,
                                qualified_regions=len(qualified), multi_tile=sum(len(k)>1 for _,k in qualified),
                                only_edge_in_all_views=rescued, edge_only_retained=sum(r.edge for r,_ in qualified),
                                proposed_revisits=len(qualified), unique_candidates_per_mm2=len(qualified)/area,
                                qualified_overlaps=len(links), merge_ms=merge_ms))
            if signal == FIXED.signal:
                gallery[name] = (dataset, origins, all_regions, qualified, rows)
    write_rows(out/"mosaic-summary.csv", summary)
    write_rows(out/"mosaic-candidates.csv", positions)
    write_json(out/"mosaic-registration.json", diagnostics)
    return gallery


def mask_at(regions, shape):
    output = np.zeros(shape, np.uint8)
    for region in regions:
        x,y,r,b = region.bbox
        output[y:b,x:r] |= region.mask
    return output


def seam_trial(selected, out, p):
    """Split a real labelled image at deliberate seams, retaining real photometry."""
    frame, target, _, _ = next(iter(selected.values()))
    prepared = local_prepare(frame, p, profile=load(REFIT)["profiles"]["2.4"])
    central = int(np.median(np.where(target)[1]))
    height, width = target.shape
    pt = p*STEP
    rows = []
    for requested in (0., 4., 8., 16., 32.):
        half = round(requested/(2*pt))
        cuts = (slice(0, central+half), slice(central-half, width))
        origins = np.array([[0,0],[central-half,0]])
        parts = [propose(tuple(a[:, split] for a in prepared), pt, FIXED) for split in cuts]
        counts = dict()
        for mode, links in (("discard clipped", []), ("keep separate", []),
                            ("fuse known overlap", [(0,1,origins[1])] if half else [])):
            candidates = [[r for r in part if not r.edge] for part in parts] if mode=="discard clipped" else parts
            result = fuse(candidates, origins, links, pt, FIXED)
            picked = [r for r,_ in result]
            counts[mode] = score_truth(picked, target)
            located = sum(np.any(r.mask & target[r.y:r.bbox[3], r.x:r.bbox[2]]) for r in picked)
            rows.append(dict(requested_overlap_um=requested, actual_overlap_um=2*half*pt, mode=mode,
                             proposals=len(picked), target_sightings=located, **counts[mode]))
    write_rows(out/"seam-recovery.csv", rows)
    return rows


def project(a, transform, target_shape):
    """Project a region mask from its sampled pixels into another sampled image."""
    local = np.asarray(transform, dtype=float).copy()
    local[:,2] = local[:,:2]@np.array([a.x,a.y])+local[:,2]
    return cv2.warpAffine(a.mask.astype(np.uint8), local, target_shape[::-1], flags=cv2.INTER_NEAREST)>0


def match_region(region, choices, to_reference, reference_shape, revisit_shape):
    # Pixel centers, including the half-block offset introduced by area sampling.
    transform = np.asarray(to_reference, dtype=float).copy()
    center = (STEP-1)/2
    transform[:,2] = (transform[:,2]+transform[:,:2]@np.full(2,center)-center)/STEP
    reference = mask_at([region], reference_shape)>0
    footprint = cv2.warpAffine(np.ones(revisit_shape,np.uint8),transform,reference_shape[::-1])>0
    common = int(np.count_nonzero(reference&footprint))
    if common < .3*region.mask.sum():
        return "outside revisit", None, None
    candidates = []
    for i, candidate in enumerate(choices):
        projected = project(candidate, transform, reference_shape)
        shared = int(np.count_nonzero(projected&reference))
        union = int(projected.sum())+common-shared
        if shared:
            candidates.append((shared/union,i))
    score, i = max(candidates, default=(0.,None))
    return ("associated", i, score) if score>=.25 else ("covered without match", None, score)


def candidate_priority(region):
    return region.strength/max(.015, region.texture)


def review_gallery(gallery, out):
    """Score pinned inspection locations, and plot native crops with their detected support."""
    manifest = list(csv.DictReader(MANUAL.open(encoding="utf-8")))
    plt = pyplot()
    fig, axes = plt.subplots(2,5,figsize=(14,6),layout="constrained")
    rows = []
    for label, (r, ax) in enumerate(zip(manifest,axes.flat,strict=True),1):
        dataset, _, methods, _, _ = gallery[r["dataset"]]
        i = dataset["ids"].index(r["tile"])
        image = dataset["images"][i]
        x,y = int(r["native_x"]), int(r["native_y"])
        radius = float(r["radius_px"])
        xm,ym = (np.array([x,y])-(STEP-1)/2)/STEP
        h,w = image.shape[:2]
        for signal, candidates in methods.items():
            hits = []
            for k,region in enumerate(candidates[i],1):
                a,b,c,d = region.bbox
                if a>xm+radius/STEP or c<xm-radius/STEP or b>ym+radius/STEP or d<ym-radius/STEP:
                    continue
                ys,xs = np.where(region.mask)
                distance = float(np.sqrt(np.min((xs+a-xm)**2+(ys+b-ym)**2))*STEP)
                if distance <= radius:
                    hits.append((distance,k,region))
            found = min(hits,key=lambda hit:hit[0]) if hits else None
            rows.append(r | dict(review_id=label, signal=signal, detected=found is not None,
                                 native_distance_px=found[0] if found else None,
                                 local_region_id=found[1] if found else None))
        a,b,c,d = max(0,x-72),max(0,y-72),min(w,x+73),min(h,y+73)
        ax.imshow(image[b:d,a:c],extent=(a,c,d,b))
        for signal, color in (("red","#e16838"),(FIXED.signal,"#23ecce")):
            for region in methods[signal][i]:
                u,v,right,bottom = region.bbox
                if right*STEP<=a or u*STEP>=c or bottom*STEP<=b or v*STEP>=d:
                    continue
                ax.contour((np.arange(region.mask.shape[1])+u+.5)*STEP-.5,
                           (np.arange(region.mask.shape[0])+v+.5)*STEP-.5,
                           region.mask,levels=[.5],colors=color,linewidths=.65)
        ax.add_patch(plt.Circle((x,y),radius,fill=False,color="white",linewidth=.65))
        ax.set(xlim=(a,c),ylim=(d,b),title=f"{label} · {r['assessment']}",xticks=[],yticks=[])
    fig.suptitle("Inspected mosaic sites · red only (orange) · RGB directions (cyan)")
    fig.savefig(out/"mosaic-review.png",dpi=150)
    plt.close(fig)
    write_rows(out/"review-evaluation.csv",rows)


def calibrated_classification(image, regions):
    profile = load(REFIT)["profiles"]["2.4"]
    _, colors, good, _, _ = normalize(image, profile)
    class_ids = sorted(profile["models"], key=int)
    models = [(np.asarray(profile["models"][k][0]), np.asarray(profile["models"][k][1]), profile["models"][k][2])
              for k in class_ids]
    down = cv2.resize(colors, (colors.shape[1]//STEP, colors.shape[0]//STEP), interpolation=cv2.INTER_AREA)
    down_good = cv2.resize(good.astype(np.float32), down.shape[1::-1], interpolation=cv2.INTER_AREA) == 1
    results = []
    for r in regions:
        x,y,right,bottom = r.bbox
        pixels = down[y:bottom,x:right][r.mask & down_good[y:bottom,x:right]]
        if len(pixels) < 3:
            results.append((None,None))
            continue
        distances = model_scores(np.median(pixels,axis=0)[None],models)[0]
        best = int(distances.argmin())
        results.append((class_ids[best] if distances[best]<=1 else None,float(distances[best])))
    return results


def revisit_workflow(history, out, selected, candidates, registrations, matrices):
    runs = []
    first, wide, repeat = tuple(name for name,v in selected.items() if not v[3])
    profiles = load(REFIT)["profiles"]
    original = history/"2026-12-16/Layers and aperture/layers/verified-mono-20261216-124602"
    for field, ctx, meta, _ in conditions(original):
        if field in (first, repeat):
            metadata_check(ctx, meta, profiles["2.4"])
    views = {}
    for name in (wide, first, repeat):
        image, target, iris, _ = selected[name]
        views[name] = dict(image=image, target=target, iris=iris, objective=20, regions=candidates[name,FIXED.signal],
                           shape=target.shape, pitch=pitch(matrices["20"]),
                           exposure_us=registrations[name]["exposure_us"])
    for name in (first, repeat):
        start = perf_counter()
        views[name]["classes"] = calibrated_classification(views[name]["image"],views[name]["regions"])
        views[name]["classification_ms"] = 1000*(perf_counter()-start)
    wide_shift = np.asarray(registrations[wide]["relative_to_first_visit_px"])
    for name in (first, repeat):
        shift = wide_shift-np.asarray(registrations[name]["relative_to_first_visit_px"])
        runs.append(("20× wide iris challenge", wide, name, np.column_stack((np.eye(2),shift)), {}))

    root = history/"2026-12-07/Studies/flake-0002-183320"
    journal = load(root/"progress.json")["records"]
    names = []
    for objective, iris in ((20,2.4), (20,1.6), (50,1.6), (100,1.6)):
        record, = (r for r in journal if r["kind"]=="image" and r["objective"]==objective and
                   r["mode"]==1 and r["aperture_mm"]==iris)
        focus = load(root/f"{objective}x-BF/focus/stack.json")
        if any(f["metadata"]["recorded_camera_profile"]["processing"]["scene"]!=80 for f in focus["frames"]):
            raise ValueError(f"{objective}× sequence requires Linear evidence")
        image = read_image(root/record["file"])
        name = f"Dec07 {objective}x {iris:g} mm"
        detail = {}
        if names:
            old = views[names[-1]]
            start = perf_counter()
            detail = register_views(image,old["image"],np.full(image.shape[:2],255,np.uint8),{},exclude_bottom=0)
            expected = old["objective"]/objective
            if (not detail or detail["inliers"]<20 or detail["inlier_rmse_target_px"]>1.5 or
                    abs(detail["pixel_scale_relative_to_reference"]/expected-1)>.05):
                raise ValueError(f"Unqualified registration to {name}: {detail}")
            detail["inlier_reference_coverage"] = float(detail["inlier_reference_coverage"])
            detail["registration_ms"] = 1000*(perf_counter()-start)
            runs.append(("Dec07 objective chain", names[-1], name, np.asarray(detail["matrix_reference_to_target"]),detail))
        pt = pitch(matrices[str(objective)]) if str(objective) in matrices else old["pitch"]*detail["pixel_scale_relative_to_reference"]
        prepared = local_prepare(image,pt)
        regions = propose(prepared,pt*STEP,FIXED)
        views[name] = dict(image=image, target=None, iris=iris, objective=objective, regions=regions,
                           shape=prepared[2].shape, pitch=pt, exposure_us=record["exposure_us"])
        names.append(name)
    pointer = np.asarray(next(r["pixel"] for r in journal if r["kind"]=="registration" and r["objective"]==20))
    aimed = [(float(np.linalg.norm((r.center+.5)*STEP-.5-pointer)), i) for i,r in enumerate(views[names[0]]["regions"])]
    initial = min(aimed,default=(float("inf"),None))
    followed = {names[0]:initial[1]} if initial[0]*views[names[0]]["pitch"]<=8 else {}
    rows, proofs = [], {}
    for group, source, target, transform, proof in runs:
        a,b = views[source],views[target]
        proofs[source+" → "+target] = dict(matrix_revisit_to_discovery=transform.tolist(), detail=proof,
                                           discovery_exposure_ms=a["exposure_us"]/1000,
                                           revisit_exposure_ms=b["exposure_us"]/1000,
                                           conditional_classification_ms=b.get("classification_ms"))
        ordered = sorted(enumerate(a["regions"]),key=lambda x:candidate_priority(x[1]), reverse=True)
        for rank, (i, region) in enumerate(ordered,1):
            identified = (score_truth([region],a["target"]).get("known_interior_detected", False)
                          if a["target"] is not None else followed.get(source)==i)
            status, hit, similarity = match_region(region,b["regions"],transform,a["shape"],b["shape"])
            if identified and hit is not None and group=="Dec07 objective chain":
                followed[target] = hit
            model_label, loss = b["classes"][hit] if hit is not None and "classes" in b else (None,None)
            rows.append(dict(group=group, discovery=source, revisit=target, discovery_id=i+1,
                             known_or_logged_target=identified, rank=rank, priority=candidate_priority(region),
                             discovery_x=float((region.center[0]+.5)*STEP-.5),
                             discovery_y=float((region.center[1]+.5)*STEP-.5), disposition=status,
                             revisit_id=hit+1 if hit is not None else None, mask_iou=similarity,
                             layer_model_label=model_label, calibrated_model_score=loss))
    write_rows(out/"revisit-queue.csv",rows)
    budget = []
    for group, source, target, _, _ in runs:
        population = [r for r in rows if r["discovery"]==source and r["revisit"]==target]
        for limit in (1,3,5,10,None):
            batch = population[:limit]
            budget.append(dict(group=group, discovery=source, revisit=target, max_candidates=limit,
                               scheduled=len(batch), represented_in_saved_revisit=sum(r["disposition"]!="outside revisit" for r in batch),
                               associated=sum(r["disposition"]=="associated" for r in batch),
                               known_target_associated=any(r["known_or_logged_target"] and r["disposition"]=="associated" for r in batch),
                               revisit_exposure_sum_ms=len(batch)*views[target]["exposure_us"]/1000))
    write_rows(out/"revisit-budget.csv", budget)
    write_json(out/"revisit-registration.json",proofs)
    return rows, views, followed


def figures(out, selected, gallery, seam, views, followed):
    plt = pyplot()
    rows = list(csv.DictReader((out/"frame-comparison.csv").open(encoding="utf-8")))
    fig,ax = plt.subplots(1,2,figsize=(11,4.2),layout="constrained")
    for i,signal in enumerate(SIGNALS):
        for j,(name,(_,_,iris,blank)) in enumerate(selected.items()):
            values = [r for r in rows if r["signal"]==signal and r["field"]==name]
            native = [int(r["proposals"]) for r in values if r["input"]=="native"]
            avg, = [int(r["proposals"]) for r in values if r["input"]=="average"]
            x = j+(i-1.5)*.17
            ax[0].plot([x,x],[min(native),max(native)],color=f"C{i}",alpha=.7)
            ax[0].scatter(x,np.median(native),color=f"C{i}",label=signal if j==0 else None)
            ax[0].scatter(x,avg,color=f"C{i}",marker="x")
    ax[0].set(yscale="symlog",ylabel="Region proposals per field",title="Single frames (median and range) · average (×)",
              xticks=range(5),xticklabels=["2.4 first","8.5","2.4 return","2.4 oxide","8.5 oxide"])
    ax[0].legend(frameon=False,fontsize=8)
    for mode in ("discard clipped","keep separate","fuse known overlap"):
        points = [r for r in seam if r["mode"]==mode]
        ax[1].plot([r["actual_overlap_um"] for r in points],[100*r["known_interior_coverage"] for r in points],
                   marker="o",label=mode)
    ax[1].set(xlabel="Deliberate tile overlap (µm)",ylabel="Known flake interior covered (%)",
              title="One real verified flake split at its center",ylim=(-3,105))
    ax[1].legend(frameon=False,fontsize=8)
    fig.savefig(out/"native-and-seam.png",dpi=150)
    plt.close(fig)

    values = list(csv.DictReader((out/"threshold-sensitivity.csv").open(encoding="utf-8")))
    fig,axes = plt.subplots(1,2,figsize=(10,4),layout="constrained")
    for iris, ax in zip((2.4,8.5),axes,strict=True):
        for i,signal in enumerate(SIGNALS):
            filtered = [r for r in values if r["signal"]==signal and float(r["iris_mm"])==iris and
                        r["input"]=="native" and float(r["morph_um"])==FIXED.morph_um and
                        float(r["minimum_extent_um"])==FIXED.minimum_extent_um]
            for blank, style in ((True,":"),(False,"-")):
                options = [r for r in filtered if (r["blank"]=="True")==blank]
                levels = sorted({float(r["threshold"]) for r in options})
                y = [np.median([int(r["proposals"]) for r in options if float(r["threshold"])==t]) for t in levels]
                ax.plot(np.asarray(levels)*100,y,style,color=f"C{i}",marker="o",markersize=3,
                        label=signal if not blank else None)
        ax.set(title=f"20× · {iris:g} mm",xlabel="Core contrast threshold (%)",ylabel="Proposals per native field",
               yscale="symlog")
        ax.legend(frameon=False,fontsize=8)
    fig.suptitle("Proposal threshold sensitivity · verified-flake fields (solid), cleared fields (dotted)")
    fig.savefig(out/"threshold-sensitivity.png",dpi=150)
    plt.close(fig)

    name = "Dec07 50x target mosaic"
    dataset, origins, _, qualified, _ = gallery[name]
    fig,ax = plt.subplots(figsize=(8,6),layout="constrained")
    wh = np.array(dataset["images"][0].shape[1::-1])//STEP
    for image,(x,y) in zip(dataset["images"],origins,strict=True):
        ax.imshow(cv2.resize(image,(wh[0],wh[1]),interpolation=cv2.INTER_AREA),extent=(x,x+wh[0],y+wh[1],y))
    for k,(region,keys) in enumerate(qualified,1):
        x,y,r,b = region.bbox
        color = "#20edc1" if len(keys)>1 else "#fdb536"
        if len(keys)>1 or region.strength>.075:
            ax.add_patch(plt.Rectangle((x,y),r-x,b-y,fill=False,color=color,linewidth=.7))
            ax.text(x,y,str(k),color=color,fontsize=7)
    ax.set(title="50× archived tiles · multi-view regions (cyan), strong single views (gold)",xticks=[],yticks=[])
    ax.set(xlim=(origins[:,0].min(),origins[:,0].max()+wh[0]),
           ylim=(origins[:,1].max()+wh[1],origins[:,1].min()))
    fig.savefig(out/"mosaic-region-map.png",dpi=150)
    plt.close(fig)

    if not followed:
        return
    fig,axes = plt.subplots(1,len(followed),figsize=(12,3.8),layout="constrained",squeeze=False)
    for name, ax in zip(followed,axes.flat,strict=True):
        v = views[name]
        image = cv2.resize(v["image"], v["shape"][::-1],interpolation=cv2.INTER_AREA)
        region = v["regions"][followed[name]]
        x,y,r,b = region.bbox
        margin = max(12, int(max(r-x,b-y)*.4))
        lo,hi = max(0,y-margin), min(image.shape[0],b+margin)
        left,right = max(0,x-margin), min(image.shape[1],r+margin)
        ax.imshow(image[lo:hi,left:right])
        outline = np.zeros((hi-lo,right-left),np.uint8)
        outline[y-lo:b-lo,x-left:r-left] = region.mask
        ax.contour(outline,levels=[.5],colors="#22dca9",linewidths=.8)
        ax.set(title=f"{v['objective']}× · {v['iris']:g} mm",xticks=[],yticks=[])
    fig.suptitle("Archived revisit chain · target geometry, layer unresolved")
    fig.savefig(out/"revisit-chain.png",dpi=150)
    plt.close(fig)


def run(history, out):
    out.mkdir(parents=True, exist_ok=True)
    cv2.setNumThreads(2)
    matrices = {key:np.asarray(record["pixel_to_stage_um"])
                for key, record in load(ROOT/"objective-matrices.json")["objectives"].items()}
    timings = []
    selected, candidates, registrations = bursts(history, out, matrices["20"], timings)
    gallery = mosaic(history, out, matrices, timings)
    review_gallery(gallery,out)
    seam = seam_trial(selected,out,pitch(matrices["20"]))
    _, views, followed = revisit_workflow(history,out,selected,candidates,registrations,matrices)
    figures(out,selected,gallery,seam,views,followed)
    write_rows(out/"timings.csv", timings)
    write_json(out/"configuration.json", dict(settings=asdict(FIXED), analysis_downsample=STEP,
               mosaic_policies={name:asdict(spec) for name,spec in POLICIES.items()},
               processor=platform.processor(), platform=platform.platform(), opencv=cv2.__version__,
               opencv_threads=cv2.getNumThreads(), matrices_um_per_native_px={k:v.tolist() for k,v in matrices.items()}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("history", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.history, args.output)
