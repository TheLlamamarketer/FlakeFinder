"""Repair a small stationary-Z grid by validating its pixel-to-stage geometry."""

import argparse
from functools import lru_cache
import hashlib
from pathlib import Path

import numpy as np

from flakefinder.analysis.map_products import mosaic
from flakefinder.analysis.overlap_registration import correspondence, prepare_image, side_neighbors
from flakefinder.calibration.map_recipe import read_recipe
from flakefinder.imaging.images import read_image, write_json


def local_transform(centers_um, nominal, pairs):
    """Fit one shared transform and test it on a left-out overlap at a time."""
    if len(pairs) < 6:
        raise ValueError("Too few corroborated overlaps to recalibrate the grid")
    ij = np.array([(row["i"], row["j"]) for row in pairs])
    if len(np.unique(ij)) != len(centers_um):
        raise ValueError("Every tile needs corroborating overlap evidence")

    stage = centers_um[ij[:,1]] - centers_um[ij[:,0]]
    prior = np.linalg.solve(2*nominal, stage.T).T
    shifts = np.asarray([row["shift"] for row in pairs])
    measured = prior + shifts
    # Match coordinates are at half sampling, while errors reported here are native.
    def fit(mask):
        design = stage[mask]
        if np.linalg.matrix_rank(design) != 2 or np.linalg.cond(design) > 10:
            raise ValueError("The matched baselines do not constrain both stage axes")
        return np.linalg.lstsq(design,measured[mask],rcond=None)[0]

    indices = np.arange(len(pairs))
    validation = np.array([2*np.linalg.norm(p-stage[i]@fit(indices != i))
                           for i,p in enumerate(measured)])
    before = 2*np.linalg.norm(shifts,axis=1)
    if np.median(validation) >= np.median(before) or np.percentile(validation,90) >= np.percentile(before,90):
        raise ValueError("The local transform does not improve held-out alignment")
    matrix = np.linalg.inv(2*fit(indices).T)
    scale = np.linalg.svd(matrix @ np.linalg.inv(nominal),compute_uv=False)
    if not np.all((.85 <= scale) & (scale <= 1.15)) or np.linalg.det(matrix)*np.linalg.det(nominal) <= 0:
        raise ValueError("Image matches require a different orientation or scale; remeasure the stage transform")
    return matrix, dict(
        native_pixel_errors_before=before.tolist(), heldout_native_pixel_errors=validation.tolist(),
        median_before_px=float(np.median(before)), p90_before_px=float(np.percentile(before,90)),
        heldout_median_px=float(np.median(validation)), heldout_p90_px=float(np.percentile(validation,90)),
    )


def fit_grid(load_rgb, centers, nominal, *, grid=None):
    """Match neighboring source fields and qualify a local pixel-to-stage transform."""
    centers, nominal = np.asarray(centers,float), np.asarray(nominal,float)
    if centers.ndim != 2 or centers.shape[1] != 2 or not np.isfinite(centers).all():
        raise ValueError("Supply finite XY readback for every grid tile")
    if nominal.shape != (2,2) or not np.isfinite(nominal).all() or np.linalg.cond(nominal) > 10:
        raise ValueError("Supply a finite, well-conditioned nominal transform")
    positions = np.linalg.solve(2*nominal,(centers-centers[0]).T).T

    @lru_cache(maxsize=len(centers))
    def tile(index):
        return prepare_image(load_rgb(index))

    neighbors = side_neighbors(centers/1000 if grid is None else grid)
    pairs, rejected = correspondence(tile,positions,neighbors,search=145,patch=96)
    matrix, scores = local_transform(centers,nominal,pairs)
    return matrix, dict(status="validated", selected="local_transform", corroborated_pairs=len(pairs),
                        rejected_pairs=rejected, locked_test_pairs=len(pairs),
                        method="leave-one-neighbor-pair-out transform validation",
                        **scores), pairs


def repair(layout_path, calibration_path, output, nominal_scale=1.):
    if output.resolve().is_relative_to(layout_path.parent.resolve()):
        raise ValueError("Store the rebuilt mosaic outside the acquisition folder")
    layout = read_recipe(layout_path)
    sites = layout["sites"]
    if not 4 <= len(sites) <= 16 or not np.isfinite(nominal_scale) or nominal_scale <= 0:
        raise ValueError("Use a saved 4-16 tile grid and a positive nominal calibration scale")
    source = layout_path.parent
    nominal = np.asarray(read_recipe(calibration_path)["pixel_to_stage_um"],float)*nominal_scale
    centers = [site["stage_xy_um"] for site in sites]
    wh = read_image(source/sites[0]["image"]).shape[1::-1]
    matrix, scores, pairs = fit_grid(lambda index: read_image(source/sites[index]["image"]),centers,nominal)
    output.mkdir(parents=True,exist_ok=False)
    record = dict(schema_version=1, purpose="display mosaic with local overlap-validated alignment",
                  tiles=len(sites), corroborated_pairs=len(pairs), rejected_pairs=scores["rejected_pairs"],
                  nominal_matrix_um_per_px=nominal.tolist(), effective_matrix_um_per_px=matrix.tolist(),
                  registration=scores, matches=pairs, sites=sites,
                  original_layout_sha256=hashlib.sha256(layout_path.read_bytes()).hexdigest())
    record["layout"] = mosaic(source,output,sites,dict(pixel_to_stage_um=matrix.tolist(),frame_wh=list(wh)),
                              feather=True, register_grid=False)
    write_json(output/"layout.json",record)
    return record


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command",required=True)
    parser = commands.add_parser("repair")
    for arg in ("layout","calibration","output"):
        parser.add_argument(arg,type=Path)
    parser.add_argument("--nominal-scale",type=float,default=1.,
                        help="Initial scale relative to the calibration, explicitly 0.1 for a 5x-to-50x starting guess")
    args = cli.parse_args(argv)
    result = repair(args.layout,args.calibration,args.output,args.nominal_scale)
    stats = result["registration"]
    print(f"{result['corroborated_pairs']} overlap pairs; median error {stats['median_before_px']:.1f} -> "
          f"{stats['heldout_median_px']:.1f} native px. Results: {args.output.resolve()}")


if __name__ == "__main__":
    main()
