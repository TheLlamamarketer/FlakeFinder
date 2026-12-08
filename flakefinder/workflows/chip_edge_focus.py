"""Teach physical chip edges and compare edge focus with independent interior crosses."""
import argparse
import json
from pathlib import Path

import numpy as np
import tifffile

from flakefinder.imaging.images import read_image, write_json
from flakefinder.calibration.map_recipe import read_recipe
from flakefinder.calibration.objective_review import measured_focus, observation, verify_profile
from flakefinder.analysis.report import pyplot

SIDES = ("top", "right", "bottom", "left")
PREVIEW_ROI = (928, 768, 1024, 512)
EDGE_ROIS = {
    side: (1344, 640, 192, 768) if side in ('left', 'right') else (1056, 928, 768, 192)
    for side in SIDES
}


def teach(args):
    optics = read_recipe(args.optics)
    expected = optics["objectives"]["50"]
    records = []
    for path in args.snapshots:
        if path.suffix.lower() == ".png":
            from PIL import Image

            with Image.open(path) as image:
                description = image.info.get("Description")
            if not description:
                raise ValueError(f"{path.name} has no Nikon snapshot metadata")
        else:
            with tifffile.TiffFile(path) as image:
                description = image.pages[0].description
        meta = json.loads(description)
        context = meta.pop("viewer_snapshot")
        pose = context.get("stage_at_snapshot_request")
        if (context.get("paused") or not pose or not pose.get("xy_native") or pose.get("z_um") is None
                or pose.get("objective_slot") != expected["slot"]
                or pose.get("objective_magnification") != 50
                or pose.get("rotary_dim_code") != optics["stage_rotation_unit_code"]
                or abs(pose["rotation_native"] - optics["stage_rotation_deg"]) > .02
                or abs(pose["sampled_monotonic_s"] - meta["received_monotonic_s"]) >= 2):
            raise ValueError(f"{path.name} needs live 50x image and fresh XYZ/R on the calibrated mount")
        verify_profile(meta, expected["profile"], optics=pose.get("optics"))
        records.append(dict(stage_mm=pose["xy_native"], z_um=pose["z_um"],
                            stage_rotation_deg=pose["rotation_native"],
                            stage_rotation_unit_code=pose["rotary_dim_code"],
                            mounting_id=optics["mounting_id"], objective=50, slot=expected["slot"],
                            illumination=expected["profile"]["illumination"], gamma=expected["profile"]["gamma"],
                            metadata=meta, frame_wh=expected["frame_wh"], utc=context["saved_at"],
                            source_snapshot=str(path.resolve()), stack_roi=list(EDGE_ROIS[args.side])))
        if pose.get("optics") is not None:
            records[-1]["optics"] = pose["optics"]
    xy_um = 1000*np.array([r["stage_mm"] for r in records])
    separation = min(np.linalg.norm(xy_um[j]-xy_um[i]) for i,j in ((0,1),(0,2),(1,2)))
    if separation < 1:
        raise ValueError(f"Closest snapshots are {separation:.1f} um apart. Use three distinct edge locations.")
    plt = pyplot()
    fig, axs = plt.subplots(1, 3, figsize=(11, 4), layout="constrained")
    x,y,w,h = PREVIEW_ROI
    for index, (row, source, ax) in enumerate(zip(records,args.snapshots,axs), 1):
        label = f"{args.side}_{index}"
        path = args.output/"observations"/label
        path.mkdir(parents=True, exist_ok=False)
        write_json(path/"observation.json", dict(row, feature_id=label))
        pixels = read_image(source)
        ax.imshow(pixels[y:y+h,x:x+w])
        ax.set_title(f"{label} | Z {row['z_um']:.2f} µm")
        ax.axis("off")
        print(label, row["stage_mm"], row["z_um"], flush=True)
    figure = args.output/f"{args.side}_teaching.png"
    fig.savefig(figure, dpi=140)
    plt.close(fig)
    print(f"Minimum separation {separation:.1f} um; inspect {figure}")


def edge_plane(edge_rows, interior_rows):
    xy = np.array([row["xy_mm"] for row in edge_rows])
    z = np.array([row["z_um"] for row in edge_rows])
    center = xy.mean(axis=0)
    design = np.column_stack((xy-center, np.ones(len(xy))))
    coefficients, _, rank, _ = np.linalg.lstsq(design, z, rcond=None)
    if rank != 3:
        raise ValueError("Edge observations do not span a plane")
    for row in edge_rows + interior_rows:
        predicted = np.dot(coefficients[:2], np.array(row["xy_mm"])-center)+coefficients[2]
        row.update(predicted_um=float(predicted), residual_um=float(row["z_um"]-predicted))
    return dict(origin_xy_mm=center.tolist(), coefficients=coefficients.tolist())


def review(args):
    measured, rejected = [], []
    for path in sorted((args.run/"observations").glob("*/observation.json")):
        row = observation(path.parent)
        label = row["feature_id"]
        attempts = []
        for stack_dir in ("stacks", "stacks-retry"):
            stack = args.run/stack_dir/label
            if not (stack/"stack.json").is_file():
                continue
            try:
                stack_record = read_recipe(stack/"stack.json")
                if stack_record["roi_xywh"] != row["stack_roi"]:
                    raise ValueError("Use the recorded narrow edge ROI")
                focus = measured_focus(stack, row)
                if focus["direction_gap_um"] > .20 or focus["width_90pct"]["width_um"] is None:
                    raise ValueError("Require a bracketed width and direction gap <= 0.20 um")
            except (OSError, ValueError, KeyError) as exc:
                attempts.append(dict(path=str(stack), reason=str(exc)))
            else:
                break
        else:
            rejected.append(dict(site=label, manual_z_um=row["z_um"], attempts=attempts))
            continue
        fitted = (focus["forward_um"]+focus["reverse_um"])/2
        measured.append(dict(site=label, side=label.split("_")[0], xy_mm=row["stage_mm"],
                             manual_z_um=row["z_um"], z_um=fitted, manual_minus_fit_um=row["z_um"]-fitted,
                             direction_gap_um=focus["direction_gap_um"], width_90pct_um=focus["width_90pct"]["width_um"],
                             stack=str(stack), rejected_attempts=attempts))
    surface = read_recipe(args.interior)
    mounting = read_recipe(Path(surface["source"])/"run.json")["plan"]["mounting_id"]
    if any(observation(path.parent)["mounting_id"] != mounting
           for path in (args.run/"observations").glob("*/observation.json")):
        raise ValueError("Edge and interior data must belong to the same mounting")
    crosses = [dict(site=r["id"], xy_mm=r["xy_mm"], z_um=r["z_um"])
               for r in surface["training"]+surface["holdouts"]]
    coverage = {side:sum(row["side"]==side for row in measured) for side in SIDES}
    result = dict(edges=measured,rejected=rejected,interior=crosses,coverage=coverage,status="insufficient_edge_coverage")
    if all(coverage.values()) and len(measured) >= 4:
        result["status"] = "compared"
        result["plane"] = edge_plane(measured, crosses)
        errors = [r["residual_um"] for r in crosses]
        result["interior_mae_um"] = float(np.mean(np.abs(errors)))
        result["interior_worst_abs_um"] = float(np.max(np.abs(errors)))
        result["interior_within_0_4um"] = int(np.count_nonzero(np.abs(errors) <= .4))
        result["target_edge_coverage_met"] = all(n >= 2 for n in coverage.values())
        plt = pyplot()
        fig, ax = plt.subplots(figsize=(7,5), layout="constrained")
        for rows, marker, label in ((measured,"s","Edge sites"),(crosses,"o","Interior crosses")):
            xy = np.array([r["xy_mm"] for r in rows])
            scatter = ax.scatter(xy[:,0],xy[:,1],c=[r["residual_um"] for r in rows],marker=marker,
                                 vmin=-max(.4,max(map(abs,errors))),vmax=max(.4,max(map(abs,errors))),
                                 cmap="coolwarm",label=label)
        ax.set(xlabel="Tango X (mm)",ylabel="Tango Y (mm)",aspect="equal")
        ax.legend()
        fig.colorbar(scatter,ax=ax,label="Measured minus edge-plane Z (µm)")
        fig.savefig(args.run/"edge_plane_residuals.png",dpi=150)
        plt.close(fig)
    write_json(args.run/"edge_plane.json",result)
    print(result["status"], coverage, "rejected", len(rejected), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    t = sub.add_parser("teach")
    t.add_argument("side", choices=SIDES)
    t.add_argument("optics", type=Path)
    t.add_argument("output", type=Path)
    t.add_argument("snapshots", nargs=3, type=Path)
    r = sub.add_parser("review")
    r.add_argument("run", type=Path)
    r.add_argument("interior", type=Path)
    args = parser.parse_args()
    (teach if args.command == "teach" else review)(args)


if __name__ == "__main__":
    main()

