"""Measure perimeter anchors, fit a frozen plane, and score independent crosses at its Z."""

import argparse
import csv
from pathlib import Path

import numpy as np

from flakefinder.imaging.images import read_image, write_json
from flakefinder.storage.local_output import local_run_path
from flakefinder.calibration.map_recipe import check_xy, prepare, read_recipe, snapped_z, window
from flakefinder.workflows.recover_scan import collect
from flakefinder.workflows.recover_map import devices


ANCHORS = "00 04 08 38 68 88 84 80 60 30".split()
EDGES = ("top", "right", "bottom", "left")
GRID_KEYS = ("grid_id", "objective", "origin_mm", "row_neighbor_mm", "column_neighbor_mm",
             "rows", "columns")
MAX_ERROR_UM = .30


def cell_id(cell):
    if len(cell) != 2 or any(n not in "012345678" for n in cell):
        raise ValueError(f"Invalid 9x9 cell {cell!r}. Use two digits, row then column.")
    return f"r00{cell[0]}_c00{cell[1]}"


def identity(cfg):
    if not cfg.get("grid_id") or any(cfg[key] != 9 for key in ("rows", "columns")) or cfg.get("stride", 1) != 1:
        raise ValueError("Use a taught, named 9x9 recipe with stride 1")
    return {key: cfg[key] for key in GRID_KEYS}


def grid_matches(cfg, run):
    if identity(cfg) != identity(run["recipe"]):
        raise ValueError("Run and recipe identify different grids or objectives")


def grid_points(cfg, paths):
    rows = {}
    for path in paths:
        run = read_recipe(path)
        grid_matches(cfg, run)
        for row in run["sites"]:
            rows[row["id"]] = (row, str(path.resolve()))
    points, missing = [], []
    for cell in ANCHORS:
        row, source = rows.get(cell_id(cell), ({}, None))
        if row.get("status") != "accepted":
            missing.append(cell)
            continue
        points.append(dict(point=cell, xy_mm=(np.asarray(row["cross_xy_um"])/1000).tolist(),
                           forward_um=row["height_um"], reverse_um=row["reverse"]["z_um"], source=source))
    return points, missing


def edge_points(path, cfg):
    points, observed = [], set()
    with path.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            edge = row["edge"].strip()
            point = row["point"].strip()
            key = edge, point
            if edge not in EDGES or point not in ("1", "2", "3") or key in observed:
                raise ValueError(f"Expected one row per edge and point 1, 2 or 3. Read {key}.")
            observed.add(key)
            vals = [row[k].strip() for k in ("x_mm", "y_mm", "forward_um", "reverse_um")]
            if not all(vals):
                continue
            x, y, forward, reverse = map(float, vals)
            check_xy([x, y], cfg)
            for z in (forward, reverse):
                snapped_z(z, cfg["z_bounds_um"])
            if not row["source"].strip():
                raise ValueError(f"Record the stack folder for {edge}/{point}")
            points.append(dict(point=f"{edge}_{point}", xy_mm=[x, y], forward_um=forward,
                               reverse_um=reverse, source=row["source"].strip()))
    expected = {f"{edge}_{i}" for edge in EDGES for i in range(1, 4)}
    return points, sorted(expected-{row["point"] for row in points})


def fit(points, missing, cfg, model):
    result = dict(model=model, grid=identity(cfg), points=points, missing=missing)
    if len(points) < 4:
        return dict(result, status="incomplete")
    xy = np.array([p["xy_mm"] for p in points])
    if any(np.linalg.norm(p-xy[:i], axis=1).min() < .001 for i, p in enumerate(xy) if i):
        raise ValueError("Anchor XY coordinates must identify distinct locations")
    z = np.array([p["forward_um"] for p in points])
    reverse = np.array([p["reverse_um"] for p in points])
    if not np.isfinite([z, reverse]).all():
        raise ValueError("Anchor heights must be finite")
    origin = xy.mean(axis=0)
    design = np.column_stack((xy-origin, np.ones(len(xy))))
    coeff, _, rank, _ = np.linalg.lstsq(design, z, rcond=None)
    if rank != 3:
        raise ValueError("The anchors must span both XY directions")
    residual = z-design@coeff
    for i, point in enumerate(points):
        keep = np.arange(len(points)) != i
        loo, _, rank, _ = np.linalg.lstsq(design[keep], z[keep], rcond=None)
        error = float(z[i]-design[i]@loo) if rank == 3 else None
        gap = float(abs(z[i]-reverse[i]))
        point.update(residual_um=float(residual[i]), held_out_error_um=error, direction_gap_um=gap,
                     review=error is None or abs(error) > MAX_ERROR_UM or gap > cfg["fine_step_um"])
    status = "incomplete" if missing else "review" if any(p["review"] for p in points) else "ready"
    return dict(result, status=status, origin_xy_mm=origin.tolist(), coefficients=coeff.tolist(),
                rms_um=float(np.sqrt(np.mean(residual**2))), held_out_limit_um=MAX_ERROR_UM,
                direction_gap_limit_um=cfg["fine_step_um"])


def reference_sites(run):
    result = {}
    for row in run["sites"]:
        if row["status"] != "accepted" or not row.get("forward", {}).get("scores"):
            continue
        score = row.get("verification_ratio", 0)*max(row["forward"]["scores"])
        if score > 0:
            result[row["id"]] = dict(score=score, height_um=row["height_um"],
                                     cross_xy_um=row["cross_xy_um"])
    return result


def route(args, cfg):
    identity(cfg)
    check_xy(args.start[:2], cfg)
    snapped_z(args.start[2], cfg["z_bounds_um"])
    obj, sites, radius = prepare(cfg, args.recipe.parent)
    selected = args.cells or (ANCHORS if args.anchors else None)
    if selected:
        ids = [cell_id(cell) for cell in selected]
        if len(ids) != len(set(ids)):
            raise ValueError("List each cell only once")
        by_id = {site["id"]: site for site in sites}
        sites = [by_id[site_id] for site_id in ids]
    reference = read_recipe(args.reference) if args.reference else None
    if reference is not None:
        grid_matches(cfg, reference)
    camera = reference["initial_camera"] if reference is not None else None
    if args.fit:
        plane = read_recipe(args.fit)
        if plane["grid"] != identity(cfg):
            raise ValueError("The plane was fitted for a different grid or objective")
        if plane["status"] != "ready" and not (plane["status"] == "review" and args.allow_flagged_fit):
            raise ValueError("Revisit the missing or flagged anchors before using the plane")
        if reference is None or cfg.get("sigma_px", 1.) != reference.get("sigma_px", 1.):
            raise ValueError("Supply a same-grid autofocus reference with the same LoG sigma")
        saved_template = args.reference.parent/reference["template"]
        if not np.array_equal(read_image(obj.template), read_image(saved_template)):
            raise ValueError("Plane scoring needs the same cross template as the autofocus reference")
        refs = reference_sites(reference)
        training = {cell_id(p["point"]) for p in plane["points"]} if plane["model"] == "grid" else set()
        if selected and any(site["id"] in training for site in sites):
            raise ValueError("Choose holdout cells outside the grid anchor list")
        sites = [site for site in sites if site["id"] not in training]
        a, b, z0 = plane["coefficients"]
        for site in sites:
            xy = np.array([site["x_um"], site["y_um"]])/1000
            z = float(np.dot([a, b], xy-plane["origin_xy_mm"])+z0)
            site.update(predicted_z_um=z, fixed_z_um=snapped_z(z, cfg["z_bounds_um"]),
                        reference=refs.get(site["id"]))
        if not any(site["reference"] for site in sites):
            raise ValueError("No holdout has a matching autofocus reference score")
    elif reference is not None:
        refs = reference_sites(reference)
        for site in sites:
            if site["id"] in refs:
                site["seed_z_um"] = refs[site["id"]]["height_um"]
                window(site["seed_z_um"], cfg["coarse_half_um"], cfg["coarse_step_um"], cfg["z_bounds_um"])
    return obj, sites, radius, camera


def save_scores(out, run):
    fields = ("id", "status", "reason", "seed_z_um", "height_um", "direction_gap_um",
              "predicted_z_um", "fixed_z_um", "image_z_um", "score", "score_ratio",
              "actual_minus_reference_um", "image")
    with (out/"sites.csv").open("x", newline="", encoding="utf8") as stream:
        writer = csv.DictWriter(stream, fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(run["sites"])
    ratios = [s["score_ratio"] for s in run["sites"] if "score_ratio" in s]
    write_json(out/"summary.json", dict(status=run["status"], planned=len(run["plan"]),
               accepted=sum(s["status"] == "accepted" for s in run["sites"]),
               measured=sum(s["status"] == "measured" for s in run["sites"]),
               matched_scores=len(ratios), score_at_least_90pct=sum(r >= .90 for r in ratios),
               median_score_ratio=float(np.median(ratios)) if ratios else None))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "run", "fit-grid", "fit-edges"):
        mode = sub.add_parser(name)
        mode.add_argument("recipe", type=Path)
        if name != "plan":
            mode.add_argument("--output-root", type=Path, required=True)
        if name in ("plan", "run"):
            mode.add_argument("--start", type=float, nargs=3, required=True, metavar=("X_MM", "Y_MM", "Z_UM"))
            subset = mode.add_mutually_exclusive_group()
            subset.add_argument("--cells", nargs="+")
            subset.add_argument("--anchors", action="store_true")
            mode.add_argument("--fit", type=Path)
            mode.add_argument("--allow-flagged-fit", action="store_true")
            mode.add_argument("--reference", type=Path, help="Focus-map run.json from this mounting")
            if name == "run":
                mode.add_argument("--review", action="store_true", required=True)
        elif name == "fit-grid":
            mode.add_argument("runs", type=Path, nargs="+")
        else:
            mode.add_argument("anchors_csv", type=Path)
    args = parser.parse_args()
    cfg = read_recipe(args.recipe)
    if args.command.startswith("fit-"):
        points, missing = (grid_points(cfg, args.runs) if args.command == "fit-grid"
                           else edge_points(args.anchors_csv, cfg))
        result = fit(points, missing, cfg, args.command[4:])
        out = local_run_path(args.command, args.output_root)
        out.mkdir(parents=True)
        write_json(out/"plane.json", result)
        print(out.resolve()/"plane.json")
        print("Fit:", result["status"], "RMS um:", result.get("rms_um"),
              "missing:", missing, "review:", [p["point"] for p in points if p.get("review")])
        return
    obj, sites, radius, reference_camera = route(args, cfg)
    print(f'{cfg["objective"]}x on {cfg["host"]}, start {args.start}; XY {cfg["xy_bounds_mm"]}; Z {cfg["z_bounds_um"]}')
    previous_y = args.start[1]
    for site in sites:
        x, y = site["x_um"]/1000, site["y_um"]/1000
        target = site.get("fixed_z_um", site.get("seed_z_um", "autofocus"))
        print(f'{site["id"]}: via ({x:.6f}, {previous_y:.6f}) to ({x:.6f}, {y:.6f}) mm; Z {target}')
        previous_y = y
    if args.command == "plan":
        return
    print("Each XY transition occurs at the preceding site's Z. Review the transit and full Z limits.")
    if input("Confirm controller, exclusive control and clearance for this route. Type YES: ") != "YES":
        parser.error("Motion approval was not given")
    out = local_run_path("plane_trial", args.output_root)
    out.mkdir(parents=True)
    print(out.resolve(), flush=True)
    write_json(out/"trial.json", dict(recipe=str(args.recipe.resolve()), reviewed_start=args.start,
               reference=str(args.reference.resolve()) if args.reference else None,
               frozen_fit=str(args.fit.resolve()) if args.fit else None,
               accepted_flagged_fit=args.allow_flagged_fit, route=sites))
    try:
        with devices(cfg, None, True, True) as (camera, xy, z, verify, slot):
            run = collect(cfg, obj, sites, radius, out, camera, xy, z, verify, slot, preview=camera,
                          reference_camera=reference_camera, reviewed_start=args.start)
    finally:
        if (out/"run.json").exists():
            save_scores(out, read_recipe(out/"run.json"))
    if run["status"] != "complete":
        raise SystemExit("Run stopped. Partial measurements are in the printed folder.")


if __name__ == "__main__":
    main()
