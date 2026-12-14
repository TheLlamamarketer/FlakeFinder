"""Monday-specific acquisition handoffs and analysis of completed runs."""

import argparse
from pathlib import Path

import cv2
import numpy as np

from flakefinder.workflows.focus_experiment import log_energy
from flakefinder.calibration.config import Objective
from flakefinder.calibration.crosses import detect_crosses
from flakefinder.imaging.images import read_image, write_json
from flakefinder.imaging.log_backends import score
from flakefinder.calibration.map_recipe import read_recipe
from flakefinder.calibration.objective_review import observation
from flakefinder.analysis.report import pyplot
from flakefinder.workflows.chip_edge_focus import edge_plane
from flakefinder.workflows.color_test import describe
from flakefinder.workflows.monday_focus import chart, metrics, width_replay, write_csv
from flakefinder.workflows.monday_targets import SIDES, pick
from flakefinder.analysis import rgb_focus


def xy_for(row, plan):
    return np.subtract(row["actual"]["stage_mm"], np.asarray(plan["parcentric_vs_50_um"])/1000)


def stack_paths(directory):
    run = read_recipe(directory/"run.json")
    return [(r,directory/r["stack_dir"]/"stack.json") for r in run["tiles"] if r.get("stack_dir")]


def arrange_stack(path):
    stack = read_recipe(path)
    rows = [r for r in stack["frames"] if r["direction"]=="forward" and r["repeat"]==0]
    rows.sort(key=lambda r:r["z_um"])
    return stack,rows,[read_image(path.parent/r["path"]) for r in rows]


def visual_height(path, title):
    import matplotlib
    matplotlib.use("TkAgg",force=True)
    import matplotlib.pyplot as plt

    _,rows,images = arrange_stack(path)
    fig,axes = plt.subplots((len(images)+4)//5,5,squeeze=False,figsize=(12,7),layout="constrained")
    for ax in axes.flat:
        ax.axis("off")
    for i,(ax,img) in enumerate(zip(axes.flat,images),1):
        ax.imshow(img)
        ax.set_title(str(i))
    fig.suptitle(f"{title} · choose the apparent upper-surface boundary without the automatic fit")
    plt.show(block=False)
    plt.pause(.10)
    try:
        value = input(f"{title}: image number, or Enter to pass: ").strip()
        if not value:
            return None
        index = int(value)-1
        if not 0<=index<len(rows):
            raise ValueError("Select one of the displayed images")
        return rows[index]["z_um"]
    finally:
        plt.close(fig)


def edge_run(result_dirs, targets, output, manual, manual_points):
    selected = read_recipe(targets)
    attempted, automatic, measured_by_eye = {},{},{}
    identity = selected["mounting_id"],selected["rotation"],selected["rotation_units"]
    for directory in result_dirs:
        run = read_recipe(directory/"run.json")
        plan = run["plan"]
        start = plan["start"]
        key = tuple(start[k] for k in ("mounting_id","stage_rotation_deg","stage_rotation_unit_code"))
        if key[0]!=selected["mounting_id"] or key[2]!=selected["rotation_units"] or abs(key[1]-selected["rotation"])>.02:
            raise ValueError("Target list and edges must be from the same mounting and rotary pose")
        identity = key
        for row in run["tiles"]:
            name = row["feature_id"]
            candidate = row["candidate"]
            check = row["focus_check"]
            xy = np.asarray(row["world_xy_mm"])
            if pixel := check.get("feature",{}).get("pixel"):
                wh = np.asarray(plan["recipe"]["frame_wh"])
                xy += np.asarray(plan["pixel_to_stage_um"])@(np.asarray(pixel)-(wh-1)/2)/1000
            base = dict(site=name,side=candidate["side"],xy_mm=xy.tolist(),stack=row.get("stack_dir"))
            entry = dict(base,status=check["status"],flags=check.get("flags",[]),
                         predicted_z_um=row["z_um"],source=str(directory.resolve()))
            attempted.setdefault(name,[]).append(entry)
            if check["status"]=="measured":
                automatic[name] = dict(base,z_um=check["fitted_um"])
            if manual and row.get("stack_dir") and name not in measured_by_eye:
                z = visual_height(directory/row["stack_dir"]/"stack.json",name)
                if z is not None:
                    measured_by_eye[name] = dict(base,z_um=z,source="blind visual stack choice")
    if manual_points:
        for path in sorted(manual_points.glob("*/observation.json")):
            point = observation(path.parent)
            name = point["feature_id"]
            if (point["objective"] != 50 or point["mounting_id"]!=identity[0]
                    or point["stage_rotation_unit_code"]!=identity[2] or abs(point["stage_rotation_deg"]-identity[1])>.02):
                raise ValueError("Manual focus observations must match the edge acquisition mount and objective")
            measured_by_eye[name] = dict(site=name,side=name.split("_")[0],xy_mm=point["stage_mm"],z_um=point["z_um"],
                                        source="operator focus at microscope")
    models = {}
    all_residuals = {}
    excluded = set()
    for logical in selected["edges"]:
        primary = logical["id"]
        alt = primary+"_alt"
        if alt in automatic and primary in automatic:
            compare = [dict(r) for key,r in automatic.items() if key not in (primary,alt)]
            choices = [dict(automatic[key]) for key in (primary,alt)]
            try:
                edge_plane(compare,choices)
                excluded.add(max(choices,key=lambda r:abs(r["residual_um"]))["site"])
            except ValueError:
                excluded.add(alt)
    active = {key:r for key,r in automatic.items() if key not in excluded}
    for name,points in (("log1",active),("manual",measured_by_eye)):
        rows = list(points.values())
        sides = {side:sum(r["side"]==side for r in rows) for side in SIDES}
        if min(sides.values()) >= 1:
            surface = edge_plane(rows,[])
            residuals = np.asarray([r["residual_um"] for r in rows])
            side_bias = {side:float(np.mean([r["residual_um"] for r in rows if r["side"]==side])) for side in SIDES}
            # Leave each edge out so a high-leverage site cannot hide its own discrepancy.
            leave_one = {}
            for r in rows:
                keep = [dict(p) for p in rows if p["site"] != r["site"]]
                omitted = dict(r)
                try:
                    edge_plane(keep,[omitted])
                except ValueError:
                    continue
                leave_one[r["site"]] = omitted["residual_um"]
            all_residuals[name] = dict(metrics(residuals),side_bias_um=side_bias,leave_one_out_um=leave_one,
                                       coverage=sides,slopes_um_per_mm=surface["coefficients"][:2])
            models[name] = dict(plane=surface,rows=rows)
    bad = {key for key,entries in attempted.items() if entries[-1]["status"]!= "measured"}
    residual = all_residuals.get("log1",{})
    bad |= {site for site,error in residual.get("leave_one_out_um",{}).items() if abs(error)>.6}
    bad |= {r["site"] for r in models.get("log1",{}).get("rows",[]) if abs(r["residual_um"])>.4}
    unresolved = {name for name in bad if name not in excluded and not (
        name+"_alt" in active or (name.endswith("_alt") and name.removesuffix("_alt") in active))}
    thin = {side for side in SIDES if sum(r["side"]==side for r in active.values())<2}
    biased = {side for side,value in residual.get("side_bias_um",{}).items() if abs(value)>.25}
    followups = [r for r in selected["alternatives"] if r["id"] not in attempted
                 and (r["id"].removesuffix("_alt") in bad or r["side"] in thin or r["side"] in biased)]
    output.mkdir(parents=True,exist_ok=False)
    write_json(output/"edge-review.json",dict(attempts=attempted,models=all_residuals,unresolved=sorted(unresolved),
                                              replaced_by_matched_alternative=sorted(excluded),
                                              thin_sides=sorted(thin),biased_sides=sorted(biased),
                                              followup_ids=[x["id"] for x in followups]))
    write_json(output/"followups.json",dict(selected,alternatives=followups))
    if not models:
        print("No plane has all four sides. Use the reviewed alternatives or teach visible manual edges.")
        return
    good = "log1" in models and not thin and not unresolved and not biased
    method = "log1" if good else "manual" if "manual" in models else None
    if method is None:
        print("Automatic plane needs targeted remeasurement or an independent manual fallback. See edge-review.json.")
        return
    source = dict(mounting_id=identity[0],stage_rotation_deg=identity[1],stage_rotation_unit_code=identity[2],
                  selected=method,plane=models[method]["plane"],models=models,rejected=sorted(bad),
                  recipe="Frozen upward grayscale LoG sigma 1, two original RGB frames per height")
    write_json(output/"edge-plane.json",source)
    chart(source,dict(validation=[]),output)


def direction(run_path, output):
    run = read_recipe(run_path/"run.json")
    rows = []
    for row in run["tiles"]:
        fit = row["focus_check"]
        z = fit.get("direction")
        if z and all(v is not None for v in z.values()):
            rows.append(dict(row=row["row"], site=row["feature_id"], xy=row["world_xy_mm"], **z,
                             repeat_minus_first_up_um=z["repeat_up"]-z["first_up"],
                             down_minus_up_um=z["down"]-z["repeat_up"],
                             ordinary_from_z_um=row.get("ordinary_from_z_um"),commanded_z_um=row["z_um"],
                             ordinary_ratio=fit.get("ordinary_retained_sharpness"),
                             increasing_ratio=fit.get("retained_sharpness")))
    train,test = ([r for r in rows if r["row"]%2==i] for i in (0,1))
    if len(train)<2 or len(test)<2:
        raise ValueError("Require at least two accepted training and two independent validation sites")
    correction = float(-np.median([r["down_minus_up_um"] for r in train]))
    for row in test:
        row["corrected_down_minus_up_um"] = row["down_minus_up_um"]+correction
    write_json(output,dict(training=train,validation=test,correction_um=correction,
                          calibration_reference="Independent increasing-Z sweep",
                          cause="Unassigned",
                          physical_comparison="Ordinary and increasing-approach captures at the same commanded Z"))
    plt=pyplot()
    fig,axes=plt.subplots(1,2,figsize=(9,4),layout="constrained")
    x=np.arange(len(test))
    axes[0].scatter(x,[r["down_minus_up_um"] for r in test],label="Uncorrected reverse")
    axes[0].scatter(x,[r["corrected_down_minus_up_um"] for r in test],label="Training offset applied")
    axes[0].axhline(0,color="gray",linewidth=.8)
    axes[0].set(xticks=x,xticklabels=[r["site"] for r in test],ylabel="Estimate minus upward fit (µm)")
    axes[0].legend(fontsize=7)
    good=[r for r in test if r["ordinary_ratio"] is not None and r["increasing_ratio"] is not None]
    if good:
        axes[1].scatter([r["ordinary_ratio"] for r in good],[r["increasing_ratio"] for r in good])
        lim=axes[1].get_xlim()
        axes[1].plot(lim,lim,color="gray",lw=.8)
    axes[1].set(xlabel="Ordinary arrival retained LoG",ylabel="Upward arrival retained LoG")
    fig.savefig(output.with_suffix(".pdf"))
    plt.close(fig)


def fiducial(source,optics,output):
    point = observation(source)
    lens = read_recipe(optics)["objectives"][str(point["objective"])]
    if "pixel" not in point:
        raise ValueError("Use the reviewed source fiducial with a measured pixel position")
    xy = np.asarray(point["stage_mm"])-np.asarray(lens["parcentric_vs_50_um"])/1000
    xy += np.asarray(lens["pixel_to_stage_um"])@(np.asarray(point["pixel"])-(np.asarray(point["frame_wh"])-1)/2)/1000
    write_json(output,dict(mounting_id=point["mounting_id"],rotation=point["stage_rotation_deg"],
                          rotation_units=point["stage_rotation_unit_code"],
                          fiducials=[dict(id=point["feature_id"],world_xy_mm=xy.tolist())]))


def view_pick(image,n,title):
    return np.asarray(pick(image,np.array([0.,0.]),1.,n,title))*[1,-1]


def region(image,center,radius):
    x,y = np.rint(center).astype(int)
    rx,ry = np.maximum(2,np.ceil(radius).astype(int))
    if x-rx<0 or y-ry<0 or x+rx>=image.shape[1] or y+ry>=image.shape[0]:
        raise ValueError("Marked region is outside the observed image")
    return [int(x-rx),int(y-ry),int(2*rx+1),int(2*ry+1)]


def transfer(root,optics,output):
    """Review the raw stationary switch poses and pairs after bounded compensation."""
    lens = read_recipe(optics)["objectives"]
    ref = observation(root/"reference")
    matrix = np.asarray(lens["50"]["pixel_to_stage_um"])
    reference_image = read_image(root/"reference/observation.png")
    neutral, = view_pick(reference_image,1,"Click an adjacent marked bare-substrate spot at 50×")
    bare_xy = np.asarray(ref["stage_mm"])+matrix@(neutral-(np.asarray(ref["frame_wh"])-1)/2)/1000
    feature_xy=np.asarray(read_recipe(root/"fiducial.json")["fiducials"][0]["world_xy_mm"])
    rows=[]
    for path in sorted(root.glob("pass-*/*/raw/observation.json")):
        point = observation(path.parent)
        mag = str(point["objective"])
        calibration = lens[mag]
        if (point["mounting_id"]!=ref["mounting_id"] or point["stage_rotation_unit_code"]!=ref["stage_rotation_unit_code"]
                or abs(point["stage_rotation_deg"]-ref["stage_rotation_deg"])>.02):
            raise ValueError("Objective switching review requires a fixed mounting and rotation")
        row = dict(pass_id=path.parents[2].name,objective=int(mag),raw_xyz=[*point["stage_mm"],point["z_um"]],
                   raw_xy_minus_reference_um=(1000*np.subtract(point["stage_mm"],ref["stage_mm"])).tolist(),
                   nominal_xy_correction_um=calibration["parcentric_vs_50_um"],
                   raw_focus_prediction_error_um=point["z_um"]-ref["z_um"]-calibration["parfocal_vs_50_um"],
                   illumination=point["illumination"],gain=point["metadata"]["gain"],
                   exposure_us=point["metadata"]["exposure_us"],white_balance=point["white_balance_rgb"],
                   matched_exposures_us=point.get("matched_exposures_us"))
        if "requested_exposure_us" in point:
            row.update(requested_exposure_us=point["requested_exposure_us"],
                       exposure_error_us=row["exposure_us"]-point["requested_exposure_us"],
                       exposure_source=point["exposure_source"])
        folder = path.parent.parent/"compensated"
        if (folder/"run.json").is_file():
            run=read_recipe(folder/"run.json")
            if template := run["plan"].get("template"):
                raw_image=read_image(path.parent/"observation.png")
                match=np.asarray(calibration["pixel_to_stage_um"])
                expected_stage=feature_xy+np.asarray(calibration["parcentric_vs_50_um"])/1000
                center=(np.asarray(point["frame_wh"])-1)/2
                expected_pixel=center+1000*np.linalg.solve(match,expected_stage-point["stage_mm"])
                kernel=read_image(template["path"])
                radius=max(40,max(kernel.shape[:2]))
                low=np.maximum(0,np.floor(expected_pixel-radius)).astype(int)
                high=np.minimum(np.asarray(point["frame_wh"]),np.ceil(expected_pixel+radius)).astype(int)
                data=raw_image[low[1]:high[1],low[0]:high[0]]
                if np.all(high-low>=np.array(kernel.shape[:2][::-1])):
                    model=Objective(int(mag),scales=(1.,),rotation_range_deg=5,rotation_step_deg=5,match_threshold=.62)
                    hits=detect_crosses(data,model,template_pixels=kernel)
                    near=[(np.array([h.x,h.y])+low,h.correlation) for h in hits
                          if np.linalg.norm(np.array([h.x,h.y])+low-expected_pixel) < radius*.60]
                    if len(near)==1:
                        pix,score=near[0]
                        row["raw_optical_residual_um"]=(match@(pix-expected_pixel)).tolist()
                        row["raw_optical_error_um"]=float(np.linalg.norm(row["raw_optical_residual_um"]))
                        row["raw_feature_from_field_center_um"]=(match@(pix-center)).tolist()
                        row["raw_cross_score"]=score
                if "raw_cross_score" not in row:
                    row["raw_optical_rejection"]="Unresolved feature before focus or coordinate compensation"
            for tile in run["tiles"]:
                fit=tile["focus_check"]
                row["compensated_focus"]=fit
                if fit["status"]=="measured":
                    row["raw_readback_minus_independent_focus_um"]=point["z_um"]-fit["fitted_um"]
                xy=xy_for(tile,run["plan"])
                M=np.asarray(calibration["pixel_to_stage_um"])
                # Remove the measured feature landing offset when estimating the nearby common patch.
                feature_offset=np.asarray(fit.get("feature",{}).get("landing_offset_um",[0,0]))/1000
                if "landing_offset_um" in fit.get("feature",{}):
                    row["landing_xy_error_um"]=fit["feature"]["landing_offset_um"]
                    row["landing_error_um"]=float(np.linalg.norm(row["landing_xy_error_um"]))
                    if mag=="50":
                        row["within_4_um_reference"]=row["landing_error_um"]<=4.
                pixel=(np.asarray(point["frame_wh"])-1)/2+1000*np.linalg.solve(M,bare_xy-xy+feature_offset)
                photos=[folder/p for p in tile["images"]]
                row["predicted_photos"]=[str(p) for p in photos]
                try:
                    image=read_image(photos[0]); box=region(image,pixel,6/np.linalg.norm(M,axis=0))
                    x,y,w,h=box
                    stats=[describe(read_image(p)[y:y+h,x:x+w]) for p in photos]
                    row["neutral_rgb"]=np.mean([s["mean_rgb"] for s in stats],axis=0).tolist()
                    row["neutral_ceiling_fraction"]=np.max([s["ceiling_fraction"] for s in stats],axis=0).tolist()
                    row["patch_xy_mm"]=bare_xy.tolist()
                except ValueError as exc:
                    row["brightness_rejection"]=str(exc)
        rows.append(row)
    if not rows:
        raise ValueError("No raw switch observations under pass-*/MAG/raw")
    for row in rows:
        reference=next((r for r in rows if r["pass_id"]=="pass-01" and r["objective"]==row["objective"]),None)
        if reference:
            row["exposure_ratio_to_pass_01"]=row["exposure_us"]/reference["exposure_us"]
        baseline=next((r for r in rows if r["pass_id"]==row["pass_id"] and r["objective"]==50 and "neutral_rgb" in r),None)
        if baseline and "neutral_rgb" in row:
            a,b=np.asarray(row["neutral_rgb"]),np.asarray(baseline["neutral_rgb"])
            row["neutral_channel_delta_dn"]=(a-b).tolist()
            row["luminance_delta_fraction"]=float((a-b)@[.299,.587,.114]/(b@[.299,.587,.114])) if b.any() else None
    output.mkdir(parents=True,exist_ok=False)
    write_json(output/"transfer.json",rows)
    fields=("pass_id","objective","raw_optical_residual_um","raw_optical_error_um","landing_xy_error_um","landing_error_um",
            "within_4_um_reference","raw_readback_minus_independent_focus_um","requested_exposure_us",
            "exposure_us","exposure_error_us","exposure_ratio_to_pass_01","neutral_rgb","neutral_ceiling_fraction")
    write_csv(output/"switch-errors.csv",[{key:row.get(key) for key in fields} for row in rows])
    _transfer_figure(output,rows)


def _transfer_figure(output,rows):
    plt=pyplot()
    fig,axes=plt.subplots(1,2,figsize=(10,4),layout="constrained")
    for row in rows:
        if (features:=row.get("compensated_focus",{}).get("feature")) and "landing_offset_um" in features:
            pos=features["landing_offset_um"]
            axes[0].scatter(*pos,label=f'{row["objective"]}×')
        if "neutral_rgb" in row:
            axes[1].plot(["R","G","B"],row["neutral_rgb"],"o-",label=f'{row["objective"]}× {row["pass_id"]}')
    axes[0].set(xlabel="Compensated X residual (µm)",ylabel="Compensated Y residual (µm)",aspect="equal")
    axes[1].set(ylabel="Common bare patch intensity (DN)")
    if axes[1].lines:
        axes[1].legend(fontsize=6)
    fig.savefig(output/"objective-transfer.pdf")
    plt.close(fig)


def flakes(run,output):
    paths=stack_paths(run)
    if not paths:
        raise ValueError("No preserved flake stacks")
    output.mkdir(parents=True,exist_ok=False)
    rows,marks,sides=[],[],{}
    for tile,path in paths:
        stack,sampled,images=arrange_stack(path)
        predicted=tile["z_um"]
        index=int(np.argmin(abs(np.array([r["z_um"] for r in sampled])-predicted)))
        image=images[index]
        a,b=view_pick(image,2,f'{tile["feature_id"]}: click the flake interior and adjacent bare substrate')
        fg,bg=[region(image,p,[4,4]) for p in (a,b)]
        axis=b-a
        sides[path]="left" if abs(axis[0])>abs(axis[1]) else "top"
        marks.append(dict(site=tile["feature_id"],flake=fg,substrate=bg,edge_strip=sides[path],sample=sampled[index]["path"]))
        for item in stack["frames"]:
            pixels=read_image(path.parent/item["path"])
            evidence=describe(pixels,fg,bg)
            salience={channel:score(pixels[...,i],1.,"auto") for i,channel in enumerate("RGB")}
            rows.append(dict(site=tile["feature_id"],z_um=item["z_um"],direction=item["direction"],repeat=item["repeat"],
                             grayscale_log=item["log_energy"],channel_log=salience,**evidence))
    write_json(output/"marks.json",marks)
    write_csv(output/"contrast-and-cnr.csv",rows)
    samples,fits,rejected=width_replay([p for _,p in paths],sides=sides,profile_output=output/"flake-edge-profiles.pdf")
    write_csv(output/"width-samples.csv",samples)
    write_csv(output/"width-fits.csv",fits)
    write_json(output/"width-rejections.json",rejected)
    rgb_focus.main(["--stack",*[str(p) for _,p in paths],"--output",str(output/"rgb-focus")])
    plt=pyplot()
    fig,axes=plt.subplots(len(paths),2,squeeze=False,figsize=(9,2.8*len(paths)),layout="constrained")
    for (tile,_),ax in zip(paths,axes):
        data=[r for r in rows if r["site"]==tile["feature_id"] and r["repeat"]==0]
        for col,label in enumerate(("contrast_rgb","pooled_roi_cnr_rgb")):
            for k,c in enumerate(("red","green","blue")):
                ax[col].plot([r["z_um"] for r in data],[r[label][k] for r in data],color=c)
            ax[col].set(xlabel="Measured Z (µm)",ylabel=label.replace("_rgb",""),title=tile["feature_id"])
    fig.savefig(output/"contrast-and-cnr.pdf")
    plt.close(fig)


def throughput(root,output):
    rows = []
    for path in sorted(root.rglob("run.json")):
        run = read_recipe(path)
        if "approval" not in run or not run.get("tiles"):
            continue
        times = [x for x in run["attempts"] if x.get("tiles") and x.get("active_s")]
        if not times:
            continue
        tiles = run["tiles"]
        data = dict(run=str(path.parent.relative_to(root)), objective=run["plan"]["recipe"]["objective"],
                    tiles=len(tiles),active_s=sum(x["active_s"] for x in times),wall_s=sum(x["wall_s"] for x in times),
                    setup_s=sum(x.get("setup_s",0.) for x in times),shutdown_s=sum(x.get("finalize_s",0.) for x in times),
                    p95_tile_s=float(np.percentile([x["tile_s"] for x in tiles],95)),
                    row_transition_median_s=None)
        moves = [b["tile_s"] for a,b in zip(tiles,tiles[1:]) if a["row"]!=b["row"]]
        if moves:
            data["row_transition_median_s"]=float(np.median(moves))
        data.update({key+"_median_s":float(np.median([t["timings_s"][key] for t in tiles])) for key in ("xy","z","frames","storage")})
        data["mean_cycle_s"]=data["active_s"]/len(tiles)
        rows.append(data)
    output.mkdir(parents=True,exist_ok=False)
    write_csv(output/"throughput.csv",rows)
    if rows:
        plt=pyplot()
        fig,ax=plt.subplots(figsize=(9,4),layout="constrained")
        ax.bar([f'{r["objective"]}× {r["run"]}' for r in rows],[r["mean_cycle_s"] for r in rows])
        ax.axhline(1,color="gray",ls="--",label="Performance objective")
        ax.set(ylabel="Measured seconds per committed tile")
        ax.tick_params(axis="x",labelrotation=55)
        ax.legend()
        fig.savefig(output/"throughput.pdf")
        plt.close(fig)


def speed(baseline,variant,output):
    a,b=[read_recipe(d/"run.json") for d in (baseline,variant)]
    if (b["plan"].get("speed_baseline")!=a["approval"] or a["plan"]["profile"]!=b["plan"]["profile"]
            or min(len(a["tiles"]),len(b["tiles"]))<12 or not a.get("pilot") or not b.get("pilot")):
        raise ValueError("Use the matching baseline and variant pilots on the reviewed fields")
    n=min(a["pilot"]["tiles"],b["pilot"]["tiles"])
    if n!=a["pilot"]["tiles"] or n!=b["pilot"]["tiles"]:
        raise ValueError("Use equal pilot prefixes")
    rows=[]
    for left,right in zip(a["tiles"][:n],b["tiles"][:n],strict=True):
        if left["xy_mm"]!=right["xy_mm"] or left["z_um"]!=right["z_um"]:
            raise ValueError("Speed comparison changed tile positions")
        samples=[]
        for tile,folder in ((left,baseline),(right,variant)):
            frames=[read_image(folder/p) for p in tile["images"]]
            h,w=frames[0].shape[:2]
            r=min(h,w,480)//2
            patches=[p[h//2-r:h//2+r,w//2-r:w//2+r] for p in frames]
            if len(patches) == 1 and tile.get("averaging", {}).get("status") == "averaged":
                combined = patches[0]
            elif len(patches) == 2:
                combined = cv2.addWeighted(patches[0], .5, patches[1], .5, 0)
            else:
                raise ValueError(f'Tile {tile["id"]} lacks an original pair or a saved pair mean')
            stats=describe(combined)
            energy=log_energy(combined,1.)
            samples.append((energy,stats))
        old,new=samples
        rows.append(dict(id=left["id"], baseline_s=left["tile_s"], variant_s=right["tile_s"],
                         variant_to_baseline_log=new[0]/old[0] if old[0]>.03 else None,
                         rgb_delta_dn=np.subtract(new[1]["mean_rgb"],old[1]["mean_rgb"]).tolist(),
                         delta_clipping=np.subtract(new[1]["ceiling_fraction"],old[1]["ceiling_fraction"]).tolist()))
    quality=[r["variant_to_baseline_log"] for r in rows if r["variant_to_baseline_log"] is not None]
    slope=b["pilot"]["mean_cycle_s"]/a["pilot"]["mean_cycle_s"]
    print(f"Matched pilot ratio {slope:.3f}. Textured pairs {len(quality)}/{len(rows)}.")
    write_json(output,dict(objective=a["plan"]["recipe"]["objective"],profile=a["plan"]["profile"],
        guard=b["plan"].get("capture_guard","standard"), png_compression=b["plan"].get("png_compression",3),
        speed_ratio=slope,measured_seconds_per_tile=dict(baseline=a["pilot"]["mean_cycle_s"],
        variant=b["pilot"]["mean_cycle_s"]),eligible_for_operator_review=bool(slope<=.95 and len(quality)>=4
        and min(quality)>=.90 and max(abs(c) for r in rows for c in r["rgb_delta_dn"])<=5
        and max(c for r in rows for c in r["delta_clipping"])<=.01),
        fields=rows,notes="Use the paired images to confirm no motion blur or registration failure. Low-texture fields lack a useful LoG comparison."))


def registration(targets, output):
    chips=[]
    for path in targets:
        target=read_recipe(path)
        corners=np.asarray(target["corners_xy_mm"])
        u,v=corners[1]-corners[0],corners[3]-corners[0]
        mat=np.column_stack((u/np.linalg.norm(u),v/np.linalg.norm(v)))
        residual=[r["boundary_residual_mm"] for r in target["edges"] if r["boundary_residual_mm"] is not None]
        chips.append(dict(mounting_id=target["mounting_id"],native_rotation=target["rotation"],
                          rotation_units=target["rotation_units"],origin_at_50_mm=corners[0].tolist(),
                          stage_mm_per_chip_mm=mat.tolist(), corners_xy_mm=corners.tolist(),
                          boundary_rms_um=float(1000*np.sqrt(np.mean(np.square(residual)))) if residual else None))
    write_json(output,chips)


def handoff(root,output):
    first,other,returned = [observation(root/name) for name in ("A-first","B","A-return")]
    if (first["mounting_id"]!=returned["mounting_id"] or other["mounting_id"]==first["mounting_id"]
            or first["feature_id"]!=returned["feature_id"] or {r["objective"] for r in (first,other,returned)}!={50}
            or first["stage_rotation_unit_code"]!=returned["stage_rotation_unit_code"]):
        raise ValueError("Use two independently identified 50x mounts and the same optically verified A return feature")
    write_json(output,dict(start=first,second_mount=other,return_pose=returned,
                          return_xy_delta_um=(1000*np.subtract(returned["stage_mm"],first["stage_mm"])).tolist(),
                          return_z_delta_um=returned["z_um"]-first["z_um"],
                          return_rotation_delta=returned["stage_rotation_deg"]-first["stage_rotation_deg"]))


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="cmd",required=True)
    for cmd,names in (("edges",("targets","output")),("direction",("run","output")),
                      ("fiducial",("source","optics","output")),("throughput",("root","output")),
                      ("registration",("output",)),("handoff",("root","output")),
                      ("transfer",("root","optics","output")),("flakes",("run","output")),
                      ("speed",("baseline","variant","output"))):
        p=sub.add_parser(cmd)
        for name in names:
            p.add_argument(name,type=Path)
    p=sub.choices["edges"]
    p.add_argument("runs",type=Path,nargs="*")
    p.add_argument("--visual",action="store_true")
    p.add_argument("--manual-points",type=Path)
    sub.choices["registration"].add_argument("targets",type=Path,nargs="+")
    args=parser.parse_args(argv)
    if args.cmd=="edges":
        edge_run(args.runs,args.targets,args.output,args.visual,args.manual_points)
    elif args.cmd=="direction":
        direction(args.run,args.output)
    elif args.cmd=="fiducial":
        fiducial(args.source,args.optics,args.output)
    elif args.cmd=="throughput":
        throughput(args.root,args.output)
    elif args.cmd=="transfer":
        transfer(args.root,args.optics,args.output)
    elif args.cmd=="flakes":
        flakes(args.run,args.output)
    elif args.cmd=="speed":
        speed(args.baseline,args.variant,args.output)
    elif args.cmd=="handoff":
        handoff(args.root,args.output)
    else:
        registration(args.targets,args.output)


if __name__=="__main__":
    main()
