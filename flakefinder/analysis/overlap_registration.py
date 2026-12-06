"""Refine source-field geometry from corroborating local image matches."""
import argparse
from functools import lru_cache
import hashlib
import itertools
from pathlib import Path

import numpy as np
import cv2
from scipy.optimize import least_squares
from scipy.sparse import coo_matrix

from flakefinder.imaging.images import read_image, write_json
from flakefinder.calibration.map_recipe import read_recipe


def prepare_image(rgb):
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    size = (gray.shape[1] // 2, gray.shape[0] // 2)
    gray = cv2.resize(gray, size, interpolation=cv2.INTER_AREA).astype(np.float32)
    return cv2.GaussianBlur(gray, (0, 0), 1.) - cv2.GaussianBlur(gray, (0, 0), 10.)


def saved_field(raw, tile):
    paths = [raw / name for name in tile["rendered_from"]]
    frames = [read_image(path if path.is_file() else path.with_suffix(".png")) for path in paths]
    if len(frames) not in (1, 2):
        raise ValueError(f"{tile['id']} needs one verified frame or a verified pair")
    return frames[0] if len(frames) == 1 else cv2.addWeighted(frames[0], .5, frames[1], .5, 0)


def patch_match(a, b, offset, search=95, patch=124):
    """Match distinct overlap patches and reject ambiguous correlations."""
    h, w = a.shape
    expected = np.rint(offset).astype(int)
    extent = np.array([w, h])
    lo = np.maximum(0, expected) + search
    hi = np.minimum(extent, extent + expected) - search - patch
    if np.any(hi < lo):
        return []
    y_count = 2 if hi[1] - lo[1] < patch * 2 else 4
    x_count = 2 if hi[0] - lo[0] < patch * 2 else 4
    xs = np.unique(np.linspace(lo[0], hi[0], x_count).astype(int))
    ys = np.unique(np.linspace(lo[1], hi[1], y_count).astype(int))
    accepted = []
    for x, y in itertools.product(xs, ys):
        u, v = np.array([x, y]) - expected
        target = a[y:y+patch, x:x+patch]
        if target.std() < .52:
            continue
        area = b[v-search:v+patch+search, u-search:u+patch+search]
        if area.shape != (patch+2*search,) * 2:
            continue
        score = cv2.matchTemplate(area, target, cv2.TM_CCOEFF_NORMED)
        _, peak, _, (px, py) = cv2.minMaxLoc(score)
        if peak < .46 or min(px, py) < 2 or max(px, py) > 2*search-2:
            continue
        score[max(0, py-6):py+7, max(0, px-6):px+7] = -1
        if peak - float(score.max()) < .05:
            continue
        match = np.array([px, py]) - search
        accepted.append((x, y, (expected - match - offset).tolist(), float(peak)))
    return accepted


def side_neighbors(grid_xy):
    # Group by commanded physical row. The 20x run scanned two column
    # blocks separately, so a physical row has two acquisition-row IDs.
    by_row = {}
    for index, (x, y) in enumerate(np.round(grid_xy, 5)):
        columns = by_row.setdefault(y, {})
        if x in columns:
            raise ValueError("Repeated commanded XY in raster")
        columns[x] = index
    grid_rows = [by_row[y] for y in sorted(by_row)]
    neighbors = []
    for columns in grid_rows:
        ordered = [columns[x] for x in sorted(columns)]
        neighbors.extend(zip(ordered[:-1], ordered[1:]))
    for lower, upper in zip(grid_rows[:-1], grid_rows[1:]):
        neighbors.extend((lower[x], upper[x]) for x in sorted(lower.keys() & upper.keys()))
    return sorted(tuple(sorted(pair)) for pair in neighbors)


def correspondence(image_at, positions, neighbors, *, search, patch):
    links=[]
    rejected=0
    for i,j in neighbors:
        delta=positions[j]-positions[i]
        first, second = image_at(i), image_at(j)
        extent = np.array(first.shape[::-1])
        available = int(np.min(extent - np.abs(np.rint(delta))))
        # A tighter overlap needs a smaller search window. Preserve room
        # for the whole template so the correlation cannot sample past a tile.
        pair_search = min(search, (available - patch) // 2)
        records = patch_match(first, second, delta, search=pair_search, patch=patch) if pair_search >= 12 else []
        if len(records)<2:
            rejected+=1
            continue
        values=np.array([row[2] for row in records])
        spread=np.linalg.norm(values[:,None]-values[None,:],axis=2)
        consensus=np.argmax((spread<=3).sum(axis=1))
        keep=spread[consensus]<=3
        if keep.sum()<2 or keep.sum()*2 < len(records):
            rejected+=1
            continue
        corroborated=[r for r,k in zip(records,keep) if k]
        width=np.ptp(np.array([r[:2] for r in corroborated]),axis=0).max()
        if width<45:
            rejected+=1
            continue
        links.append(dict(i=i,j=j,shift=np.median(values[keep],axis=0).tolist(),
                          patches=[dict(x=r[0].item(),y=r[1].item(),delta=r[2],score=r[3]) for r in corroborated],
                          confidence=float(np.median([r[3] for r in corroborated]))))
    return links,rejected


def arrays(links):
    i,j=np.array([(r["i"],r["j"]) for r in links]).T
    target=np.array([r["shift"] for r in links])
    w=np.sqrt(np.array([r["confidence"]*min(len(r["patches"]),6) for r in links]))
    return i,j,target,w


def solve(links, positions, rows, mode):
    if mode=="stage":
        return np.zeros_like(positions)
    i,j,y,w=arrays(links)
    q=(positions-positions.mean(axis=0))/1000
    if mode!="affine":
        q=np.column_stack([q,rows%2])
    design=q[j]-q[i]
    coefs=np.stack([least_squares(lambda x:(design@x-y[:,c])*w,np.zeros(q.shape[1]),
                                   loss="soft_l1",f_scale=2.).x for c in range(2)],axis=1)
    fit=q@coefs
    if mode=="affine" or mode=="affine_serpentine":
        return fit
    # Regularized per-field residual gated by repeatability on held-out
    # overlap pairs. A weakly supported field stays near the scan model.
    count=len(rows)
    n=len(links)
    M=coo_matrix((np.r_[-w,w,np.full(count,1.3)],
                  (np.r_[np.arange(n),np.arange(n),np.arange(count)+n],
                   np.r_[i,j,np.arange(count)])),shape=(n+count,count)).tocsr()
    residual=y-(fit[j]-fit[i])
    for c in range(2):
        rhs=np.r_[residual[:,c]*w,np.zeros(count)]
        fit[:,c]+=least_squares(lambda x:M@x-rhs,np.zeros(count),jac=lambda x:M.copy(),
                                 loss="soft_l1",f_scale=2.).x
    return fit


def residual_um(links, correction, matrix):
    i,j,target,_=arrays(links)
    return np.linalg.norm((target-(correction[j]-correction[i]))@(2*matrix).T,axis=1)


def refine_raster(load_rgb, measured, matrix, run, *, prior_centers=None, prior_label="coarse"):
    """Choose tile centers only if finer matches support the change."""
    plan = run["plan"]
    objective = plan["recipe"]["objective"]
    tile_rows = run["tiles"]
    status = dict(objective=objective, status="insufficient overlap evidence", locked_test_pairs=0)
    if len(tile_rows) < 10 or any("xy_mm" not in row or "row" not in row for row in tile_rows):
        return None, status, {}
    rows = np.asarray([row["row"] for row in tile_rows])
    grid_xy = np.asarray([row["xy_mm"] for row in tile_rows])
    inverse = np.linalg.inv(2 * matrix)
    positions = (1000 * (measured - measured[0])) @ inverse.T
    if plan.get("grid_axes") == "camera":
        grid_xy = (grid_xy - grid_xy[0]) @ np.linalg.inv(matrix).T
    try:
        neighbors = side_neighbors(grid_xy)
    except ValueError:
        return None, dict(status, reason="Repeated raster coordinates"), {}
    if len(neighbors) < 18:
        return None, dict(status, candidate_pairs=len(neighbors)), {}

    @lru_cache(maxsize=48)
    def image_at(index):
        return prepare_image(load_rgb(index))

    search, patch = (95, 124) if objective >= 50 and plan.get("overlap", 0) >= .24 else (65, 99)
    pairs, rejected = correspondence(image_at, positions, neighbors, search=search, patch=patch)
    image_at.cache_clear()
    supported = {r[k] for r in pairs for k in ("i","j")}
    status.update(verified_pairs=len(pairs), rejected_pairs=rejected, tiles_with_verified_links=len(supported))
    if len(pairs) < 18:
        return None, status, {}

    modes=("stage","affine","affine_serpentine","regularized_field")
    # Keep one fixed split untouched while selecting a model on repeated
    # internal splits of the remaining overlap pairs.
    rng=np.random.default_rng(411)
    order=rng.permutation(len(pairs))
    test=[pairs[k] for k in order[:len(order)//4]]
    training=[pairs[k] for k in order[len(order)//4:]]
    stats={m:[] for m in modes}
    for _ in range(5):
        seq=rng.permutation(len(training))
        validation=[training[k] for k in seq[:len(seq)//4]]
        fit=[training[k] for k in seq[len(seq)//4:]]
        for mode in modes:
            residual=residual_um(validation,solve(fit,positions,rows,mode),matrix)
            stats[mode].append(float(np.median(residual)))
    chosen=min(modes,key=lambda m:np.median(stats[m]))
    holdouts={}
    for mode in modes:
        residual=residual_um(test,solve(training,positions,rows,mode),matrix)
        holdouts[mode]=dict(median_um=float(np.median(residual)),p90_um=float(np.percentile(residual,90)),
                            worst_um=float(max(residual)),internal_median_um=float(np.median(stats[mode])))
    baseline = "stage"
    previous = measured
    if prior_centers is not None:
        previous = np.asarray(prior_centers)
        correction = (1000 * (previous - measured)) @ inverse.T
        residual = residual_um(test, correction, matrix)
        holdouts[prior_label] = dict(median_um=float(np.median(residual)),
                                     p90_um=float(np.percentile(residual, 90)), worst_um=float(max(residual)))
        if all(holdouts[prior_label][key] < holdouts["stage"][key] for key in ("median_um", "p90_um")):
            baseline = prior_label
        else:
            previous = measured
    prior, selected = holdouts[baseline], holdouts[chosen]
    if selected["median_um"] >= prior["median_um"] or selected["p90_um"] >= prior["p90_um"]:
        chosen = baseline
    if chosen == baseline:
        centers = previous
    else:
        corrected = solve(pairs, positions, rows, chosen)
        centers = measured + corrected @ (2 * matrix).T / 1000
    i,j,shifts,_=arrays(pairs)
    measured_steps=(positions[j]-positions[i])@(2*matrix).T
    matched_steps=measured_steps+shifts@(2*matrix).T
    axis_steps={}
    horizontal = np.isclose(grid_xy[i,1], grid_xy[j,1], atol=1e-5, rtol=0)
    for name,axis,mask in (("x",0,horizontal),("y",1,~horizontal)):
        if np.any(mask):
            axis_steps[name]=dict(pairs=int(mask.sum()),
                                  median_stage_step_um=float(np.median(np.abs(measured_steps[mask,axis]))),
                                  median_matched_step_um=float(np.median(np.abs(matched_steps[mask,axis]))))
    result=dict(status, status="validated", baseline=baseline, selected=chosen,training_pairs=len(training),
                locked_test_pairs=len(test), models=holdouts, tiles_without_verified_links=len(rows)-len(supported),
                axis_steps=axis_steps,
                median_correction_um=float(np.median(np.linalg.norm((centers-measured)*1000,axis=1))),
                method="translation consensus across independent high-pass template patches at half sampling")
    return centers, result, dict(training=training, locked_holdout=test)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("raw", "source_tiles", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    mapping = read_recipe(args.source_tiles)
    run_path = args.raw / "run.json"
    run = read_recipe(run_path)
    tiles = mapping["tiles"]
    by_id = {row["id"]: row for row in run["tiles"]}
    run["tiles"] = [by_id[tile["id"]] for tile in tiles]
    matrix = np.asarray(mapping["pixel_to_stage_um"])
    measured = (np.asarray([tile["actual"]["stage_mm"] for tile in tiles])
                - np.asarray(run["plan"]["parcentric_vs_50_um"]) / 1000)
    prior = None
    if run["plan"]["recipe"]["objective"] != 50:
        prior = [tile["registered_center_mm"] for tile in tiles]
    cv2.setNumThreads(3)
    centers, result, matches = refine_raster(lambda index: saved_field(args.raw, tiles[index]), measured,
                                             matrix, run, prior_centers=prior, prior_label="previous_export")
    if centers is None:
        raise ValueError(f"Insufficient independent overlaps to validate mosaic alignment: {result}")
    result.update(source_run_sha256=hashlib.sha256(run_path.read_bytes()).hexdigest(),
                  source_ids=[tile["id"] for tile in tiles], registered_centers_mm=centers.tolist())
    args.output.mkdir(parents=True,exist_ok=False)
    write_json(args.output/"registration.json",result)
    write_json(args.output/"overlaps.json",matches)
    print(result["selected"], result["models"], flush=True)


if __name__=="__main__":
    main()
