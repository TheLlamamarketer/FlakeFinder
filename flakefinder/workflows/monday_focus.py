"""Prepare objective registration and review edge-only focus predictions offline."""

import argparse
import csv
from itertools import combinations, product
from pathlib import Path
import sys

import numpy as np

from flakefinder.imaging.focus import estimate_focus
from flakefinder.workflows.focus_experiment import log_energy
from flakefinder.imaging.log_backends import score
from flakefinder.imaging.images import gray, read_image, write_json
from flakefinder.calibration.map_recipe import read_recipe
from flakefinder.calibration.objective_review import observation
from flakefinder.analysis.report import pyplot
from flakefinder.workflows.chip_edge_focus import SIDES, edge_plane


ARCHIVE_ANALYSIS = Path(__file__).resolve().parents[2]/"results/calibration/2026-11-27_cross_experiment_analysis"
PRIMARY = "log1"


def optics(friday, output):
    calibration = read_recipe(friday/"optics-primary/objectives.json")
    five = read_recipe(friday/"optics-primary/5x-repeat-review.json")["geometry"]
    survey = read_recipe(friday/"chip-edge-focus/survey-5x/run.json")
    stack_path, = (friday/"chip-edge-focus/survey-5x/reference-stacks").glob("*/stack.json")
    curve = read_recipe(stack_path)["focus"]["log_energy"]["forward"]
    if not curve["accepted"] or read_recipe(stack_path)["settings"]["sigma"] != 1:
        raise ValueError("The archived 5x reference must have an accepted upward LoG sigma 1 peak")
    datum = calibration["objectives"]["50"]["center_focus_um"]
    calibration["objectives"]["5"] = dict(five, ready=True, slot=1, frame_wh=[2880,2048],
                                           center_focus_um=curve["z_um"], parfocal_vs_50_um=curve["z_um"]-datum,
                                           source=str(stack_path), archived_survey_offset_um=survey["delta_5x_vs_plane_um"])
    calibration["application"] = "Archived instrument geometry and focus offsets. Verify on the current same-feature poses."
    write_json(output, calibration)


def objective_offsets(calibration, points, output):
    result = read_recipe(calibration)
    observed = [observation(path) for path in points]
    ref = next(p for p in observed if p["objective"] == 50)
    rows = []
    for point in observed:
        if (point["mounting_id"] != ref["mounting_id"] or point["feature_id"] != ref["feature_id"]
                or point["stage_rotation_unit_code"] != ref["stage_rotation_unit_code"]
                or abs(point["stage_rotation_deg"]-ref["stage_rotation_deg"]) > .02):
            raise ValueError("Use one physical transfer fiducial on the same mount and rotation")
        lens = result["objectives"][str(point["objective"])]
        if lens["slot"] != point["slot"] or lens["frame_wh"] != point["frame_wh"]:
            raise ValueError("Observed objective geometry differs from calibration")
        xy_um = 1000*np.subtract(point["stage_mm"], ref["stage_mm"])
        z = point["z_um"]-ref["z_um"]
        rows.append(dict(objective=point["objective"], actual_offset_xy_um=xy_um.tolist(), actual_offset_z_um=z,
                         delta_xy_um=(xy_um-lens["parcentric_vs_50_um"]).tolist(), delta_z_um=z-lens["parfocal_vs_50_um"],
                         profile={key:point["metadata"].get(key) for key in ("exposure_us","gain","color","trigger_mode")},
                         white_balance_rgb=point.get("white_balance_rgb")))
    write_json(output, rows)
    print(rows)


def fit_edge(stack_path):
    stack = read_recipe(stack_path)
    if stack["status"] != "complete":
        raise ValueError("Incomplete stack")
    if stack["settings"]["sigma"] == 1 and stack["focus"]["log_energy"]["forward"]["accepted"]:
        return stack["focus"]["log_energy"]["forward"]["z_um"]
    groups = {}
    for row in stack["frames"]:
        if row["direction"] == "forward":
            groups.setdefault(row["target_um"], []).append(row)
    heights, scores = [], []
    for group in groups.values():
        if len(group) != 2:
            raise ValueError("Edge replay requires the two original crops")
        pair = [gray(read_image(stack_path.parent/row["path"])) for row in group]
        heights.append(np.mean([row["z_um"] for row in group]))
        scores.append(log_energy((pair[0]+pair[1])*.5, 1.))
    fit = estimate_focus(heights, scores, sample_groups=list(groups))
    if not fit["accepted"]:
        raise ValueError(", ".join(fit["flags"]))
    return fit["z_um"]


def fit_plane(args):
    calibration = read_recipe(args.optics)["objectives"]
    if args.points and args.edge_run:
        raise ValueError("Use explicit observations or an edge run")
    paths = args.points or sorted((args.edge_run/"observations").glob("*"))
    records = [observation(p) for p in paths if (p/"observation.json").is_file()]
    if len(records) < 3:
        raise ValueError("Teach at least three noncollinear positions")
    start = records[0]
    rows, automatic, rejected = [], [], []
    for record in records:
        if (record["mounting_id"] != start["mounting_id"] or record["stage_rotation_unit_code"] != start["stage_rotation_unit_code"]
                or abs(record["stage_rotation_deg"]-start["stage_rotation_deg"]) > .02):
            raise ValueError("A focus plane requires observations from one mount and rotation")
        lens = calibration[str(record["objective"])]
        feature = record["feature_id"]
        row = dict(site=feature, side=feature.split("_")[0],
                   xy_mm=np.subtract(record["stage_mm"], np.asarray(lens["parcentric_vs_50_um"])/1000).tolist(),
                   z_um=record["z_um"]-lens["parfocal_vs_50_um"])
        rows.append(row)
        if args.edge_run:
            for series in ("stacks", "stacks-retry"):
                path = args.edge_run/series/feature/"stack.json"
                if not path.is_file():
                    continue
                try:
                    stack = read_recipe(path)
                    if (stack.get("mounting_id") != start["mounting_id"] or stack.get("objective") != 50
                            or not np.allclose(stack["stage_mm"], record["stage_mm"], rtol=0, atol=.0005)
                            or stack["roi_xywh"] != record["stack_roi"]):
                        raise ValueError("Stack differs from taught XY, mounting or edge strip")
                    automatic.append(dict(row, z_um=fit_edge(path), stack=str(path)))
                    break
                except (ValueError, KeyError, OSError) as exc:
                    rejected.append(dict(site=feature, path=str(path), reason=str(exc)))
    write_models(args.output, start, rows, automatic, rejected)


def write_models(output, start, rows, automatic, rejected):
    models = {"manual": dict(rows=rows, plane=edge_plane(rows, []))}
    coverage = {side: sum(row["side"] == side for row in automatic) for side in SIDES}
    if len(automatic) >= 8 and min(coverage.values()) >= 2:
        models[PRIMARY] = dict(rows=automatic, plane=edge_plane(automatic, []))
    selected = PRIMARY if PRIMARY in models else "manual"
    write_json(output, dict(mounting_id=start["mounting_id"], stage_rotation_deg=start["stage_rotation_deg"],
                           stage_rotation_unit_code=start["stage_rotation_unit_code"], selected=selected,
                           plane=models[selected]["plane"], models=models, coverage=coverage, rejected=rejected))
    print(f"Plane {selected}. Upward LoG coverage {coverage}. {len(rejected)} rejected stack attempt(s).")


def prior_plane(friday, output):
    folder = friday/"chip-edge-focus"
    rows = list(csv.DictReader((ARCHIVE_ANALYSIS/"edge_only_focus/edge_fit_inputs.csv").open(encoding="utf-8-sig")))
    start = observation(folder/"observations/top_1")
    def model(name):
        return [dict(site=r["site"], side=r["side"], xy_mm=[float(r["x_mm"]),float(r["y_mm"])], z_um=float(r["z_um"]))
                for r in rows if r["model"] == name]
    write_models(output, start, model("Manual · 12 edges"), model("Upward LoG σ=1 · 12 edges"), [])


def error(plane, xy, z):
    a,b,c = plane["coefficients"]
    return z-((xy-plane["origin_xy_mm"])@np.array([a,b])+c)


def metrics(residual):
    return dict(n=len(residual), bias_um=float(np.mean(residual)), mae_um=float(np.mean(abs(residual))),
                worst_um=float(max(abs(residual))), within_0_4=int(np.count_nonzero(abs(residual) <= .4)))


def width_replay(stacks, *, sides=None, profile_output=None):
    # Use the same edge geometry, profiles and width fits as the Friday replay.
    sys.path.insert(0,str(ARCHIVE_ANALYSIS/"edge_only_focus/direct_width"))
    try:
        from measure import measure_stack
        from compare import width_curves
    finally:
        sys.path.pop(0)
    profiles, fits, rejected = [], [], []
    examples = []
    for path in stacks:
        try:
            rows, arrays, geometry = measure_stack(path,side_override=(sides or {}).get(path))
            estimates, _ = width_curves(rows)
        except (ValueError, OSError, KeyError) as exc:
            rejected.append(dict(stack=str(path), reason=str(exc)))
            continue
        profiles.extend(rows)
        fits.extend(estimates)
        samples = [r for r in rows if r["direction"]=="forward" and r["window_half_px"]==32
                   and r["estimator"]=="20–80%"]
        if samples and profile_output:
            target = min(samples,key=lambda r:abs(r["z_um"]-r["manual_z_um"]))["target_um"]
            examples.append((path,geometry,[(r, arrays[r["profile_key"]]) for r in samples if r["target_um"]==target]))
    if examples:
        from matplotlib.backends.backend_pdf import PdfPages

        plt = pyplot()
        with PdfPages(profile_output) as pdf:
            for path,geo,curves in examples:
                fig,axes = plt.subplots(1,2,figsize=(9,4),layout="constrained")
                for row,(x,raw,normalized) in curves:
                    label = f'{row["channel"]} · {row["accepted_blocks"]} accepted blocks'
                    axes[0].plot(x,raw,label=label)
                    axes[1].plot(x,normalized,label=label)
                axes[0].set(title="Aligned raw edge profile",xlabel="Distance normal to edge (px)",ylabel="Intensity (DN)")
                axes[1].set(title="Normalized uncontaminated blocks",xlabel="Distance normal to edge (px)")
                axes[0].legend(fontsize=7)
                fig.suptitle(f'{geo["site"]} · {geo["series"]} · {geo["angle_deg_from_strip_length"]:.2f}° from strip axis')
                pdf.savefig(fig)
                plt.close(fig)
    return profiles,fits,rejected


def write_csv(path, rows):
    if rows:
        with path.open("x",newline="",encoding="utf-8") as stream:
            writer = csv.DictWriter(stream,fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)


def direction(training, holdout, output):
    if {p.resolve() for p in training} & {p.resolve() for p in holdout}:
        raise ValueError("Supply distinct training and held-out focus stacks")

    def read(paths):
        result = []
        for path in paths:
            stack = read_recipe(path)
            fits = stack["focus"]["log_energy"]
            result.append(dict(path=str(path), site=stack.get("feature_id") or str(path.parent),
                               mount=stack.get("mounting_id"), objective=stack["objective"],
                               sigma=stack["settings"]["sigma"],
                               up=fits["forward"]["z_um"] if fits["forward"]["accepted"] else None,
                               down=fits["reverse"]["z_um"] if fits["reverse"]["accepted"] else None))
        return result

    train,test = read(training),read(holdout)
    if (len({(r["mount"],r["objective"],r["sigma"]) for r in train+test}) != 1
            or {r["site"] for r in train} & {r["site"] for r in test}):
        raise ValueError("Match mount, objective and metric, with different sites in training and holdout")
    deltas = [r["up"]-r["down"] for r in train if r["up"] is not None and r["down"] is not None]
    if not deltas:
        raise ValueError("No accepted training direction pairs")
    offset = float(np.median(deltas))
    repeat = []
    seen = {}
    for row in test:
        if row["up"] is not None:
            first = seen.setdefault(row["site"],row["up"])
            if row["up"] != first or sum(r["site"] == row["site"] for r in test) > 1:
                repeat.append(dict(site=row["site"], repeat_minus_first_up_um=row["up"]-first, path=row["path"]))
        if row["up"] is not None and row["down"] is not None:
            row["reverse_minus_up_um"] = row["down"]-row["up"]
            row["corrected_reverse_minus_up_um"] = row["down"]+offset-row["up"]
    write_json(output,dict(training=train,holdout=test,offset_um=offset,upward_repeatability=repeat,
                           reference="Accepted increasing-Z fit at the same site"))


def screen(picks, plane, output):
    frozen = read_recipe(plane)
    manual = {row["site"]:row for row in frozen["models"]["manual"]["rows"]}
    accepted = {row["site"] for row in frozen["models"].get(PRIMARY,{}).get("rows",[])}
    with picks.open(encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        reference = manual[row["site"]]
        estimate = np.array([float(row["x_mm"]),float(row["y_mm"])])
        row["localization_error_um"] = float(1000*np.linalg.norm(estimate-reference["xy_mm"]))
        row["upward_fit_qualified"] = row["site"] in accepted
        if row["predicted_clean"] not in ("yes","no") or row["verified_clean"] not in ("yes","no"):
            raise ValueError("Use yes/no for predicted_clean and verified_clean")
    confusion = {f"{a}/{b}":sum(r["predicted_clean"] == a and r["verified_clean"] == b for r in rows)
                 for a,b in product(("yes","no"),repeat=2)}
    write_json(output,dict(rows=rows, predicted_clean_vs_verified_clean=confusion))


def extra_models(source, edge_runs, output):
    rows = {row["site"]:row for model in source["models"].values() for row in model["rows"]}
    paths = []
    for edge_run in edge_runs:
        if (edge_run/"run.json").is_file():
            paths.extend(sorted(edge_run.glob("tiles/*/stack/stack.json")))
        else:
            for series in ("stacks","stacks-retry"):
                paths.extend(sorted((edge_run/series).glob("*/stack.json")))
    stacks = [p for p in paths
              if (read_recipe(p).get("feature_id") or p.parent.name) in rows and read_recipe(p)["mounting_id"] == source["mounting_id"]
              and read_recipe(p)["status"] == "complete"]
    profiles,fits,rejected = width_replay(stacks,profile_output=output/"rgb-edge-profiles.pdf")
    write_csv(output/"width-samples.csv",profiles)
    write_csv(output/"width-fits.csv",fits)
    candidates = {}
    for row in fits:
        if row["accepted"] and row["direction"] == "forward":
            key = f'{row["channel"]} {row["estimator"]} ±{row["window_half_px"]} px / {row["model"]}'
            candidates.setdefault(key,{}).setdefault(row["site"],dict(rows[row["site"]],z_um=row["z0_um"]))
    for path in stacks:
        site = read_recipe(path).get("feature_id") or path.parent.name
        groups = {}
        for item in read_recipe(path)["frames"]:
            if item["direction"] == "forward":
                groups.setdefault(item["target_um"],[]).append(item)
        if not groups or any(len(pair) != 2 for pair in groups.values()):
            continue
        scores = {(channel,sigma):[] for channel in ("Gray","R","G","B") for sigma in (1.,2.)}
        heights = []
        for pair in groups.values():
            a,b = [read_image(path.parent/r["path"]) for r in pair]
            merged = (a.astype(np.float32)+b)*.5
            bands = dict(Gray=(gray(a)+gray(b))*.5, R=merged[...,0],G=merged[...,1],B=merged[...,2])
            for (channel,sigma), values in scores.items():
                values.append(score(bands[channel],sigma,"auto"))
            heights.append(np.mean([r["z_um"] for r in pair]))
        for (channel,sigma), values in scores.items():
            found = estimate_focus(heights,values,sample_groups=list(groups))
            if found["accepted"]:
                candidates.setdefault(f"{channel} LoG sigma {sigma:g}",{}).setdefault(site,dict(rows[site],z_um=found["z_um"]))
    coverage = {}
    for key, sites in candidates.items():
        selected = list(sites.values())
        counts = {side:sum(r["side"] == side for r in selected) for side in SIDES}
        coverage[key] = counts
        if min(counts.values()) >= 2:
            source["models"][key] = dict(rows=selected,plane=edge_plane(selected,[]))
    write_json(output/"edge-method-coverage.json",dict(coverage=coverage,rejected=rejected))


def review(args):
    source = read_recipe(args.plane)
    validated = []
    observations = []
    if args.validation:
        run = read_recipe(args.validation/"run.json")
        if run["plan"]["plane"] != source:
            raise ValueError("Validation raster must use this pre-frozen plane")
        observed = {r["id"]:r for r in run["tiles"]}
        for item in run["plan"]["sites"]:
            row = observed.get(item["id"])
            if row is None:
                observations.append(dict(site=item["feature_id"],status="unvisited"))
                continue
            fit = row["focus_check"]
            observations.append(dict(site=row["feature_id"],**fit))
            if row["focus_check"]["status"] == "measured":
                world = np.asarray(row["world_xy_mm"])+np.asarray(fit.get("feature",{}).get("landing_offset_um",[0,0]))/1000
                predicted = args.validation/row["images"][0]
                fitted = predicted.with_name(fit.get("fitted_images", ["fitted_1.png"])[0])
                validated.append(dict(site=row["feature_id"], xy_mm=row["world_xy_mm"], z_um=row["focus_check"]["fitted_um"],
                                      optical_world_xy_mm=world.tolist(), predicted_image=str(predicted),fitted_image=str(fitted),
                                      z_command_um=row["z_um"], retained_sharpness=fit["retained_sharpness"],
                                      measured_minus_command_um=fit["measured_minus_predicted_um"],roi=fit.get("feature",{}).get("pixel")))
    if args.prior:
        with (ARCHIVE_ANALYSIS/"edge_only_focus/cross_predictions.csv").open(encoding="utf-8-sig") as stream:
            for row in csv.DictReader(stream):
                if row["model"] == "Manual · 12 edges":
                    validated.append(dict(site=row["site"], xy_mm=[float(row["x_mm"]),float(row["y_mm"])],
                                          z_um=float(row["raw_cross_z_um"])))
    args.output.mkdir(parents=True, exist_ok=False)
    if args.edge_run:
        extra_models(source,args.edge_run,args.output)
    result = dict(validation=validated, observations=observations,metrics={}, subsets=[])
    if validated:
        xy = np.array([p["xy_mm"] for p in validated])
        z = np.array([p["z_um"] for p in validated])
        for key, model in source["models"].items():
            residual = error(model["plane"],xy,z)
            optical_xy = np.array([p.get("optical_world_xy_mm",p["xy_mm"]) for p in validated])
            result["metrics"][key] = dict(metrics(residual), residual_um=residual.tolist(),
                at_optical_position=metrics(error(model["plane"],optical_xy,z)))
            if args.intercept:
                datum = [i for i,r in enumerate(validated) if r["site"] == args.intercept]
                if len(datum) != 1 or len(residual) < 2:
                    result["metrics"][key]["intercept_corrected"] = dict(status="unavailable",datum=args.intercept,
                        reason="Need the designated accepted cross and separate held-out crosses")
                else:
                    offset = residual[datum[0]]
                    result["metrics"][key]["intercept_corrected"] = dict(metrics(np.delete(residual-offset, datum)),
                                                                          offset_um=float(offset), datum=args.intercept)
            for n in (1,2,3):
                sides = [list(combinations([r for r in model["rows"] if r["side"] == side], n)) for side in SIDES]
                for combination in product(*sides):
                    rows = [dict(r) for side in combination for r in side]
                    result["subsets"].append(dict(method=key, edges=4*n, sites=[r["site"] for r in rows],
                                                    **metrics(error(edge_plane(rows, []),xy,z))))
    write_json(args.output/"validation.json", result)
    chart(source, result, args.output)
    if args.validation and validated:
        physical_comparison(validated,args.output)


def physical_comparison(rows,out):
    from matplotlib.backends.backend_pdf import PdfPages

    plt = pyplot()
    with PdfPages(out/"predicted-vs-refocused.pdf") as pdf:
        for row in rows:
            a,b = [read_image(row[key]) for key in ("predicted_image","fitted_image")]
            center = np.asarray(row["roi"] if row["roi"] else [a.shape[1]//2,a.shape[0]//2])
            x,y = np.rint(np.clip(center-150,[0,0],[max(0,a.shape[1]-300),max(0,a.shape[0]-300)])).astype(int)
            fig,axes = plt.subplots(1,2,figsize=(8,4),layout="constrained")
            for ax,img,label in zip(axes,(a,b),("Predicted plane acquisition","Measured refocus acquisition")):
                ax.imshow(img[y:y+300,x:x+300]); ax.set_title(label); ax.axis("off")
            fig.suptitle(f'{row["site"]} · measured minus commanded {row["measured_minus_command_um"]:+.3f} µm')
            pdf.savefig(fig); plt.close(fig)


def chart(source, result, out):
    plt = pyplot()
    from matplotlib.colors import Normalize
    from matplotlib.cm import ScalarMappable

    fig = plt.figure(figsize=(11,6), layout="constrained")
    fig.get_layout_engine().set(w_pad=.24,h_pad=.08)
    ax = fig.add_subplot(121, projection="3d")
    bx = fig.add_subplot(122, aspect="equal")
    model = source["models"][source["selected"]]
    groups = [(model["rows"],"s","Edge anchors")]
    if result["validation"]:
        groups.append((result["validation"],"o","Independent focus"))
    all_xy = np.array([row["xy_mm"] for rows,_,_ in groups for row in rows])
    all_z = np.array([row["z_um"] for rows,_,_ in groups for row in rows])
    a,b,c = model["plane"]["coefficients"]
    ox,oy = model["plane"]["origin_xy_mm"]
    xx,yy = np.meshgrid(*zip(all_xy.min(axis=0),all_xy.max(axis=0)))
    limit = max(.15,float(np.max(np.abs(error(model["plane"],all_xy,all_z)))))
    color = ScalarMappable(norm=Normalize(-limit,limit),cmap="coolwarm")
    # Keep Z values physical and change only the display aspect.
    plane_z = (xx-ox)*a+(yy-oy)*b+c
    ax.plot_surface(xx,yy,plane_z,color="#83969e",alpha=.32,shade=False,edgecolor="#778b94")
    summary = []
    for rows,marker,label in groups:
        xy = np.array([r["xy_mm"] for r in rows])
        z = np.array([r["z_um"] for r in rows])
        residual = error(model["plane"],xy,z)
        rgb = color.to_rgba(residual)
        for (x,y),height,delta,shade in zip(xy,z,residual,rgb,strict=True):
            ax.plot([x,x],[y,y],[height-delta,height],color=shade,lw=2.1)
        ax.scatter(*xy.T,z,c=rgb,marker=marker,edgecolor="#222222",s=35,depthshade=False)
        bx.scatter(*xy.T,c=rgb,marker=marker,edgecolor="#222222",s=48,label=label)
        e = np.abs(residual)
        summary.append(f"{label} (n={len(e)})   MAE {e.mean():.2f}   RMSE {np.sqrt(np.mean(e**2)):.2f}"
                       f"   Max {e.max():.2f} µm")
    x_span,y_span = np.ptp(all_xy,axis=0)
    z_span = max(.3,float(np.ptp(np.r_[plane_z.ravel(),all_z])))
    exaggeration = 550*max(x_span,y_span,.1)/(1.2*z_span)
    ax.set_box_aspect((max(x_span,.1),max(y_span,.1),1.2*z_span*exaggeration/1000))
    ax.view_init(elev=50,azim=-54)
    ax.set(xlabel="Stage X (mm)",ylabel="Stage Y (mm)",zlabel="Measured Z (µm)",
           title=f"Edge-derived plane · Z displayed {exaggeration:.0f}×")
    bx.set(xlabel="Stage X (mm)",ylabel="Stage Y (mm)",title="Deviation by position")
    bx.legend(loc="upper center",bbox_to_anchor=(.5,-.14),ncol=len(groups),frameon=False)
    fig.colorbar(color,ax=bx,shrink=.72,pad=.03,label="Measured − predicted Z (µm)")
    fig.supxlabel("\n".join(summary),fontsize=10)
    fig.savefig(out/"focus-plane.png",dpi=160)
    fig.savefig(out/"focus-plane.pdf")
    plt.close(fig)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("optics", "prior-plane"):
        p = sub.add_parser(name)
        p.add_argument("friday", type=Path)
        p.add_argument("output", type=Path)
    p = sub.add_parser("transfer")
    p.add_argument("optics", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("points", type=Path, nargs="+")
    p = sub.add_parser("plane")
    p.add_argument("optics", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("points", type=Path, nargs="*")
    p.add_argument("--edge-run", type=Path)
    p = sub.add_parser("review")
    p.add_argument("plane", type=Path)
    p.add_argument("output", type=Path)
    source = p.add_mutually_exclusive_group()
    source.add_argument("--validation", type=Path)
    source.add_argument("--prior", action="store_true")
    p.add_argument("--intercept")
    p.add_argument("--edge-run", type=Path,action="append")
    p = sub.add_parser("widths")
    p.add_argument("output", type=Path)
    p.add_argument("stacks", type=Path, nargs="+")
    p = sub.add_parser("direction")
    p.add_argument("output", type=Path)
    p.add_argument("--training", type=Path, nargs="+", required=True)
    p.add_argument("--holdout", type=Path, nargs="+", required=True)
    p = sub.add_parser("screen")
    for name in ("picks","plane","output"):
        p.add_argument(name,type=Path)
    args = parser.parse_args(argv)
    if args.command in ("optics", "prior-plane"):
        (optics if args.command == "optics" else prior_plane)(args.friday, args.output)
    elif args.command == "transfer":
        objective_offsets(args.optics, args.points, args.output)
    elif args.command == "plane":
        fit_plane(args)
    elif args.command == "widths":
        args.output.mkdir(parents=True,exist_ok=False)
        samples,fits,rejected = width_replay(args.stacks)
        write_csv(args.output/"width-samples.csv",samples)
        write_csv(args.output/"width-fits.csv",fits)
        write_json(args.output/"rejected.json",rejected)
    elif args.command == "direction":
        direction(args.training,args.holdout,args.output)
    elif args.command == "screen":
        screen(args.picks,args.plane,args.output)
    else:
        review(args)


if __name__ == "__main__":
    main()
