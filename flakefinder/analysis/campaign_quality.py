"""Read-only daily campaign triage from acquisition journals and native frames."""
from collections import Counter
import json
from shutil import disk_usage

import numpy as np

from flakefinder.analysis.report import pyplot
from flakefinder.hardware.camera import processing_codes, valid_manual_exposure, white_balance_codes
from flakefinder.imaging.images import read_image, write_json
from flakefinder.optics.prepare import write_rows


WINTER_PRIORITY = {
    "layers": ("annotated-20x","independent-20x"),
    "diffraction": ("annotated-defocus-20x","independent-defocus-50x"),
    "mosaics": ("discovery-wide","discovery-small","reference-50x-subsection"),
    "spectra": ("original-gold-cross","annotated-wse2"),
    "surface": ("cross-chip",),
}
FRAME_BYTES = 2880*2048*3


def read(path):
    return json.loads(path.read_bytes())


def inspect_frames(folder, frames, *, key="path", expected_exposure=None, threshold=None):
    """Check every recorded frame. Read lossless historical replacements when needed."""
    issues, clipped, protected_clipping, signature = [], [], [], set()
    for entry in frames:
        native = folder/entry[key]
        try:
            if not native.exists() and native.suffix.lower() in (".tif",".tiff"):
                native = native.with_suffix(".png")
            rgb = read_image(native)
            fraction = entry.get("ceiling_rgb_fraction",entry.get("ceiling_fraction",entry.get("clip")))
            if fraction is None:
                fraction = (rgb==255).mean(axis=(0,1))
            clipped.append(float(np.max(fraction)))
            if "protected_ceiling_rgb_fraction" in entry:
                protected_clipping.append(float(np.max(entry["protected_ceiling_rgb_fraction"])))
        except (OSError,ValueError) as exc:
            issues.append(f"{entry[key]}: {exc}")
        metadata = entry.get("metadata",{})
        if metadata:
            profile = (None,None)
            if metadata.get("sdk_image_info_hex"):
                try:
                    profile = (tuple(sorted(processing_codes(metadata).items())),tuple(white_balance_codes(metadata)))
                except (KeyError,ValueError,TypeError):
                    issues.append(f"{entry[key]}: camera processing metadata is unreadable")
            signature.add((*[metadata.get(k) for k in ("gain","mode","color","width","height")],*profile))
            if expected_exposure is not None and metadata.get("exposure_us",expected_exposure)!=expected_exposure:
                issues.append(f"{entry[key]}: exposure differs from the condition journal")
    if len(signature)>1:
        issues.append("Delivered camera metadata changed within the condition")
    maximum = max(clipped,default=None)
    protected_max = max(protected_clipping,default=None)
    if threshold is not None and maximum is not None and (protected_max if protected_max is not None else maximum)>threshold:
        effective = protected_max if protected_max is not None else maximum
        issues.append(f"Measurement ROI clipping {effective:.2%} exceeds {threshold:.2%}")
    return dict(frames_expected=len(frames),frames_readable=len(clipped),max_clipped_fraction=maximum,
                max_protected_clipped_fraction=protected_max),issues


def qualification(bracket):
    key = bracket.get("selected_focus_curve","log_energy")
    fit = bracket.get("focus",{}).get(key,{})
    return (bracket.get("status")=="complete" and
            all(fit.get(direction,{}).get("accepted",False) for direction in ("forward","reverse")) and
            fit.get("direction_difference_um",float("inf"))<=.20)


def burst_review(path):
    burst = read(path)
    frames = [json.loads(line) for line in (path.parent/"frames.jsonl").read_text(encoding="utf-8").splitlines()]
    saved = [r for r in frames if r["status"]=="saved"]
    stats, issues = inspect_frames(path.parent,saved,
        expected_exposure=saved[0].get("metadata",{}).get("exposure_us") if saved else None,
        threshold=.002 if burst.get("context",{}).get("exposure_roi") else None)
    if len(saved)!=burst["saved"] or len(set(r["path"] for r in saved))!=len(saved):
        issues.append("Retained-frame journal and saved count differ")
    if burst.get("failed",0) or burst.get("dropped",0):
        issues.append("Burst records failed or rejected frames")
    if not saved:
        issues.append("No retained frames")
    elapsed = np.array([r["elapsed_s"] for r in saved])
    means = [r.get("mean_rgb_dn") for r in saved]
    if len(saved)>1 and elapsed[-1]>elapsed[0] and all(v is not None for v in means):
        stats["drift_rgb_dn_per_min"] = np.polyfit((elapsed-elapsed[0])/60,means,1)[0].tolist()
    stats.update({k:burst.get(k) for k in ("received","saved","accepted_fps","saved_fps","capture_s","duration_s",
                                          "rate_cap_fps","maximum_pending","backlog_wait_s","missing_camera_ids","status")})
    return stats,issues


def daily(campaign, output, *, expected=None):
    output.mkdir(parents=True,exist_ok=True)
    records, seen, moc, returns = [],set(),{},[]
    remaining = 0

    def add(block,site,condition,status,issues=(),**evidence):
        records.append(dict(block=block,site=site,condition=condition,status=status,issues=list(issues),**evidence))
        seen.add((block,site))

    def invalid(block,site,condition,exc):
        add(block,site,condition,"invalid",[f"Cannot read evidence: {exc}"])

    for path in sorted(campaign.glob("*/*/manifest.json")):
        block,site = path.relative_to(campaign).parts[:2]
        try:
            manifest = read(path)
        except (OSError,ValueError) as exc:
            invalid(block,site,"manifest",exc)
            continue
        plan = manifest.get("plan",[])
        config = manifest.get("configuration",{})
        aperture_steps = {name for name,_,_ in plan} if config.get("burst_all") else (
            {plan[0][0],max(plan,key=lambda step:step[1] if isinstance(step[1],(int,float)) else 0)[0]} if plan else set())
        by_aperture = {}
        if block == "surface-verify" and (path.parent/"surface-verification.json").is_file():
            try:
                verification = read(path.parent/"surface-verification.json")
                if verification["status"]!="qualified":
                    add(block,site,"surface qualification","invalid",
                        [f"Surface verification: {verification['status']}"],verification=verification)
            except (OSError,ValueError,TypeError,KeyError) as exc:
                invalid(block,site,"surface qualification",exc)
        for name,aperture,_ in plan:
            step = manifest.get("steps",{}).get(name,{})
            if step.get("status")!="complete":
                remaining += FRAME_BYTES*(5 if block=="layers" else 60)
                if block=="layers" and name in aperture_steps and config.get("burst_seconds"):
                    raw = config.get("burst_roi")
                    frame_bytes = 3*raw[2]*raw[3] if raw else FRAME_BYTES
                    rate = config.get("burst_fps",2.) or 30.
                    frames = config["burst_seconds"]*rate
                    remaining += int(frame_bytes*frames/max(1,config.get("burst_save_every",1)))
                add(block,site,name,"partial" if step else "missing",
                    [step.get("error","Condition still needs acquisition")],aperture_mm=aperture)
                continue
            try:
                result = read(path.parent/step["attempt"]/"result.json")
                context = result["context"]
                actual = context.get("optics",{}).get("aperture_mm")
                product = path.parent/result["product_path"]
                stack = (product/"stack.json").is_file()
                journal = read(product/("stack.json" if stack else "frames.json"))
                stats,issues = inspect_frames(product,journal["frames"],expected_exposure=result.get("exposure_us"),
                                               threshold=.002 if block=="layers" else None)
                if stack:
                    native_rows = [dict(frame,path=frame["full_frame_path"]) for frame in journal["frames"]
                                   if frame.get("full_frame_path") and frame["full_frame_path"]!=frame["path"]]
                    if native_rows:
                        native, native_issues = inspect_frames(product,native_rows,expected_exposure=result.get("exposure_us"))
                        stats["full_native_readable"] = native["frames_readable"]
                        issues.extend(native_issues)
                expected_count = journal.get("frame_count",5 if block=="layers" else None)
                if not journal["frames"] or (expected_count is not None and expected_count!=len(journal["frames"])):
                    issues.append("Science-frame count differs from the condition plan")
                if result.get("status")!="complete" or journal.get("status")!="complete":
                    issues.append("Product journal is incomplete")
                if aperture is not None and aperture!="max" and (actual is None or not np.isclose(aperture,actual)):
                    issues.append("Measured aperture differs from the plan")
                reference_path = path.parent/result["reference_path"]/"stack.json"
                bracket = read(reference_path)
                focus_ok = qualification(bracket)
                _, reference_issues = inspect_frames(reference_path.parent,bracket.get("frames",[]))
                issues.extend(reference_issues)
                if not focus_ok:
                    issues.append("Reference bracket failed the independent focus criteria")
                if result.get("burst_path"):
                    bp = path.parent/result["burst_path"]
                    metrics, burst_issues = burst_review(bp if bp.suffix==".json" else bp/"burst.json")
                    stats["burst"] = metrics
                    issues.extend(burst_issues)
                add(block,site,name,"invalid" if issues else "completed",issues,**stats,aperture_mm=actual,
                    focus_ok=focus_ok,focus_um=result["reference_focus_um"],exposure_us=result.get("exposure_us"),
                    specimen=config.get("specimen"),mounting_id=context.get("mounting_id") or config.get("mounting_id"))
                by_aperture.setdefault(actual,[]).append((name,result,journal,issues))
            except (OSError,ValueError,TypeError,KeyError) as exc:
                invalid(block,site,name,exc)
        if block in ("layers","aperture-cross"):
            for aperture, pair in by_aperture.items():
                if len(pair)<2 or aperture is None:
                    continue
                a,b = pair[0],pair[-1]
                fa,fb = a[1]["reference_focus_um"],b[1]["reference_focus_um"]
                report = dict(site=site,aperture_mm=aperture,z_delta_um=fb-fa,exposure_ratio=b[1]["exposure_us"]/a[1]["exposure_us"])
                if not a[3] and not b[3] and a[1]["camera_signature"]==b[1]["camera_signature"] and report["exposure_ratio"]==1:
                    def frame_mean(item):
                        path0 = path.parent/item[1]["product_path"]/item[2]["frames"][0]["path"]
                        return read_image(path0 if path0.is_file() else path0.with_suffix(".png")).mean((0,1))
                    if a[2]["frames"] and b[2]["frames"]:
                        try:
                            report["first_frame_rgb_delta_dn"] = (frame_mean(b)-frame_mean(a)).tolist()
                        except (OSError,ValueError) as exc:
                            report["comparison_issue"] = str(exc)
                returns.append(report)
    for path in sorted(campaign.glob("high-snr_*/burst.json")):
        try:
            info,issues = burst_review(path)
            status = info.pop("status")
            add("burst",path.parent.name,"retention","invalid" if issues else "completed" if status=="complete" else "partial",
                issues,**info)
        except (OSError,ValueError,TypeError,KeyError) as exc:
            invalid("burst",path.parent.name,"retention",exc)
    for path in sorted(campaign.glob("filter_reflectance_*/run.json")):
        try:
            run = read(path)
            specimen = run.get("specimen") or path.parent.name
            wavelengths = run.get("configuration",{}).get("wavelengths",run.get("requested_wavelengths_nm",[]))
            bands = {b["label"]:b for b in run.get("bands",[])}
            for name in sorted(set(bands) | {f"{w}nm" for w in wavelengths} | {"unfiltered-start","unfiltered-end"}):
                band = bands.get(name)
                valid = band and band["status"]=="complete" and any(c.get("quality")=="passes" for c in band.get("channels",[]))
                issues, native, planned_frames = [],0,0
                if band and not valid:
                    issues.append("No qualified detector channel")
                if band and band.get("attempt"):
                    base = path.parent/band["attempt"]
                    captures = sorted(base.glob("*/capture.json"))
                    if valid and not captures:
                        issues.append("Complete band has no native capture journals")
                    for capture in captures:
                        group = read(capture)
                        stats, errors = inspect_frames(base,group["frames"],key="file",
                                                       expected_exposure=group.get("exposure_us"))
                        issues.extend(errors)
                        native += stats["frames_readable"]
                        planned_frames += stats["frames_expected"]
                add("spectra",specimen,name,"completed" if valid and not issues else "invalid" if band else "missing",
                    issues,frames_readable=native,frames_expected=planned_frames,mounting_id=run.get("mounting_id"))
        except (OSError,ValueError,TypeError,KeyError) as exc:
            invalid("spectra",path.parent.name,"bands",exc)
    for path in sorted(campaign.glob("mosaics/*/run.json")):
        try:
            run = read(path)
            moc[path.parent.name] = (path,run)
        except (OSError,ValueError,TypeError,KeyError) as exc:
            invalid("mosaics",path.parent.name,"route",exc)
    for site,(path,run) in moc.items():
        try:
            target = run["plan"]
            count = len(run["tiles"])
            stats,issues = inspect_frames(path.parent,[{"path":p} for tile in run["tiles"] for p in tile["images"]])
            overlap = run["configuration"].get("matched_site")
            if overlap:
                original = moc.get(overlap,(None,{}))[1].get("plan")
                if not original or any(target.get(k)!=original.get(k) for k in ("sites","pixel_to_stage_um","recipe","overlap")):
                    issues.append("Matched mosaic route differs from its reference")
                else:
                    other = moc[overlap][1]["tiles"]
                    offsets = [1000*np.linalg.norm(np.subtract(a["actual"]["stage_mm"],b["actual"]["stage_mm"]))
                               for a,b in zip(run["tiles"],other)]
                    stats["matched_center_max_delta_um"] = float(max(offsets)) if offsets else None
            left = len(target["sites"])-count
            remaining += max(0,left)*2*FRAME_BYTES
            status = "completed" if run["status"]=="complete" and left==0 else "partial"
            add("mosaics",site,"route","invalid" if issues else status,issues,tiles=count,planned_tiles=len(target["sites"]),**stats)
        except (OSError,ValueError,TypeError,KeyError) as exc:
            invalid("mosaics",site,"route",exc)
    for path in sorted(campaign.glob("mounts/*/*/interior-grid-*/holdouts.json")):
        try:
            grid = read(path)
            models = grid["models"]
            count = min((m["independent_sites"] for m in models),default=0)
            scope = read(path.parent/"frozen-models.json")
            goal = grid["requested_sites"]
            add("surface",path.parents[2].name,path.parent.name,"completed" if count>=goal else "partial",
                ["Additional independent crosses are needed"] if count<goal else [],independent_sites=count,
                planned_sites=goal,hull_area_fraction=scope.get("hull_area_fraction"))
        except (OSError,ValueError,TypeError,KeyError) as exc:
            invalid("surface",path.parent.name,"holdouts",exc)
    if expected is not None:
        for block,sites in expected.items():
            for site in sites:
                if (block,site) not in seen:
                    add(block,site,"experiment","missing",["No run journal"])
    disk_root = next(p for p in (campaign,*campaign.parents) if p.exists())
    counts = dict(Counter(r["status"] for r in records))
    actions = [r for r in records if r["status"]!="completed"]
    actions.sort(key=lambda r:(r["block"]!="layers" or "20x" not in r["site"],r["block"],r["site"]))
    review = dict(counts=counts,conditions=records,aperture_returns=returns,reacquire=actions,
                  free_bytes=disk_usage(disk_root).free,known_remaining_raw_bytes=remaining,
                  storage_note="Raw-size estimate for recorded plans; unplanned runs and TIFF compression excluded")
    write_json(output/"daily-review.json",review)
    write_rows(output/"conditions.csv",records)
    write_rows(output/"reacquire.csv",actions)
    write_rows(output/"aperture-returns.csv",returns)
    lines = ["# Daily campaign review","",f"Counts {counts}",
             f"Free space {review['free_bytes']/1e9:.2f} GB. Recorded plans have about {remaining/1e9:.2f} GB of raw data remaining.",
             "", "## Next laboratory session",""]
    for r in actions:
        detail = ". ".join(r["issues"][:3])
        extra = len(r["issues"])-3
        if extra>0:
            detail += f". See reacquire.csv for {extra} more findings"
        lines.append(f"- {r['site']} / {r['condition']} ({r['status']}). {detail}")
    if not actions:
        lines.append("All listed conditions are complete.")
    (output/"README.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    if counts:
        fig,ax = pyplot().subplots(figsize=(6,3),layout="constrained")
        ax.bar(counts.keys(),counts.values())
        ax.set(ylabel="Conditions",title="Campaign quality review")
        fig.savefig(output/"condition-status.png",dpi=130)
        pyplot().close(fig)
    if returns:
        fig,ax = pyplot().subplots(figsize=(7,3.8),layout="constrained")
        for item in returns:
            ax.scatter(item["aperture_mm"],item["z_delta_um"],label=item["site"])
        ax.axhline(0,color="gray",linewidth=1)
        ax.set(xlabel="Return aperture (mm)",ylabel="Return minus initial focus (µm)")
        ax.legend()
        fig.savefig(output/"aperture-returns.png",dpi=130)
        pyplot().close(fig)
    return review


def plot_surface(output, result):
    if not result["models"]:
        return
    fig,axes = pyplot().subplots(1,len(result["models"]),figsize=(3.6*len(result["models"]),3.8),
                                 squeeze=False,layout="constrained")
    errors = [abs(r[k]) for r in result["rows"] for k in ("error_um","drift_corrected_error_um") if r[k] is not None]
    scale = max(errors,default=1.) or 1.
    for ax,name in zip(axes[0],result["models"]):
        rows = [r for r in result["rows"] if r["model"]==name]
        rows = [(r["xy_mm"],r["error_um"] if r["error_um"] is not None else r["drift_corrected_error_um"])
                for r in rows if r["error_um"] is not None or r["drift_corrected_error_um"] is not None]
        if rows:
            xy,error = zip(*rows)
            marks = ax.scatter(*np.asarray(xy).T,c=error,cmap="coolwarm",vmin=-scale,vmax=scale)
            fig.colorbar(marks,ax=ax,label="Prediction minus measurement (µm)")
        ax.set(title=name.replace("_"," "),xlabel="X (mm)",ylabel="Y (mm)",aspect="equal")
    fig.savefig(output,dpi=130)
    pyplot().close(fig)


def matched_dark_plan(campaign, sites):
    """Make copyable stationary dark commands from actual delivered light frames."""
    rows, skipped = [], []
    sources = [*campaign.glob("layers/*/*/high-snr/burst.json"),*campaign.glob("high-snr_*/burst.json")]
    for path in sorted(sources):
        site = path.parents[2].name if path.parent.name=="high-snr" else path.parent.name
        if site not in sites:
            continue
        source = path.parent.relative_to(campaign).as_posix()
        try:
            burst = read(path)
            if burst.get("status") != "complete":
                continue
            if burst.get("context",{}).get("dark_reference"):
                continue
            with (path.parent/"frames.jsonl").open(encoding="utf-8") as journal:
                delivered = next(row["metadata"] for line in journal for row in [json.loads(line)]
                                 if row.get("status") == "saved")
            context = burst["context"]
            optics = context["optics"]
            aperture = float(optics["aperture_mm"])
            exposure = int(delivered["exposure_us"])
            objective = int(context["objective"])
            wb = white_balance_codes(delivered)
            processing = processing_codes(delivered)
            if (not np.isfinite(aperture) or aperture <= 0 or not valid_manual_exposure(exposure)
                    or optics.get("observation_mode") != 1 or processing["scene"] != 80
                    or delivered.get("exposure_mode") != 2 or delivered.get("trigger_mode") != 0
                    or delivered.get("color") != 1):
                raise ValueError("Light burst needs a supported manual Linear RGB24 brightfield profile")
            gain = int(delivered["gain"])
            specimen = context.get("specimen") or site
            illumination = f"BF iris {aperture:g} mm; shutter closed; matched light {source}"
            # Quote a literal for copying into PowerShell, including paths with spaces.
            quoted_specimen = "'" + specimen.replace("'","''") + "'"
            quoted_illumination = "'" + illumination.replace("'","''") + "'"
            command = (f".\\ff.cmd camera-series high-snr --objective {objective} --specimen {quoted_specimen} "
                       f"--duration 30 --dark-reference --fps 2 --expect-ms {exposure/1000:g} "
                       f"--expect-aperture-mm {aperture:g} "
                       f"--expect-gain {gain} --expect-wb {' '.join(map(str,wb))} "
                       f"--illumination {quoted_illumination} --output-root $CampaignData")
            if burst.get("roi_xywh") is not None:
                command += " --native-roi " + " ".join(map(str,burst["roi_xywh"]))
        except (OSError,ValueError,TypeError,KeyError,StopIteration) as exc:
            skipped.append(dict(source=source,reason=str(exc) or "No saved light frame"))
            continue
        rows.append(dict(site=site,source=source,specimen=specimen,mounting_id=context.get("mounting_label"),
                         objective=objective,aperture_mm=aperture,exposure_ms=exposure/1000,gain=gain,wb_rgb=wb,
                         frame_wh=[delivered.get("width"),delivered.get("height")],
                         sensor_origin=[delivered.get("roi_left"),delivered.get("roi_top")],
                         native_roi=burst.get("roi_xywh"),optics=optics,processing=processing,command=command))
    return dict(rows=rows,unmatched_sites=sorted(set(sites)-{row["site"] for row in rows}),skipped=skipped)


def run_review(args,campaign,output):
    from flakefinder.calibration.surface_models import grid_review, historical_review
    from flakefinder.analysis.flake_benchmark import benchmark, focus_requirements

    if args.daily_review:
        expected = read(args.expected_conditions) if args.expected_conditions else (
            WINTER_PRIORITY if args.campaign=="winter-2026" else None)
        daily(campaign,output,expected=expected)
        return
    output.mkdir(parents=True,exist_ok=True)
    profile_recipe = getattr(args,"display_contrast",None) or getattr(args,"wb_review",None)
    if profile_recipe:
        from flakefinder.analysis.wse2_profiles import compare_wb, prepare_displays
        review = prepare_displays if args.display_contrast else compare_wb
        review(read(profile_recipe),profile_recipe.parent,output)
    elif getattr(args,"dark_plan",None):
        plan = matched_dark_plan(campaign,args.dark_plan)
        write_json(output/"matched-darks.json",plan)
        write_rows(output/"matched-darks.csv",plan["rows"])
        for row in plan["rows"]:
            print(f"{row['site']} | {row['objective']}x | iris {row['aperture_mm']:g} mm | {row['exposure_ms']:g} ms")
            print(row["command"])
        for site in plan["unmatched_sites"]:
            print(f"{site}: no completed light burst with a usable delivered profile")
        for row in plan["skipped"]:
            print(f"{row['source']}: {row['reason']}")
    elif args.benchmark:
        spec = read(args.benchmark)
        rows = benchmark(spec,args.benchmark.parent)
        write_json(output/"benchmark.json",dict(cases=rows,focus_requirements=focus_requirements(rows,spec)))
        write_rows(output/"benchmark.csv",[dict(**{k:v for k,v in r.items() if k not in ("score","interior","separation")},
            **{k:v for k,v in (r["score"] or {}).items() if k not in ("objects","layer_confusion_pixels")}) for r in rows])
        write_rows(output/"objects.csv",[dict(case=r["id"],**o) for r in rows for o in (r["score"] or {}).get("objects",[])])
    elif args.historical_surfaces:
        report = historical_review(args.historical_surfaces)
        write_json(output/"historical-surfaces.json",report)
        write_rows(output/"historical-surface-residuals.csv",report["rows"])
        plot_surface(output/"historical-surface-residuals.png",report)
    else:
        results = [grid_review(p) for p in args.surface_grid]
        for i,report in enumerate(results,1):
            write_rows(output/f"route-{i}-perimeter.csv",report["perimeter_validation"]["rows"])
            write_rows(output/f"route-{i}-complexity.csv",report["spatial_holdouts"]["rows"])
            plot_surface(output/f"route-{i}-perimeter.png",report["perimeter_validation"])
            plot_surface(output/f"route-{i}-complexity.png",report["spatial_holdouts"])
        shared = []
        for i,a in enumerate(results):
            for j,b in enumerate(results[i+1:],i+1):
                if a["mounting_id"]!=b["mounting_id"]:
                    continue
                points_a = [*a["interior_training"],*a["independent_holdouts"]]
                points_b = [*b["interior_training"],*b["independent_holdouts"]]
                for point in points_a:
                    candidates = [p for p in points_b if np.linalg.norm(np.subtract(point["xy_mm"],p["xy_mm"]))<=.002]
                    if len(candidates)==1:
                        shared.append(dict(route_a=i+1,route_b=j+1,xy_mm=point["xy_mm"],
                            difference_um=candidates[0]["z_um"]-point["z_um"]))
        write_json(output/"surface-grids.json",dict(routes=results,shared_sites=shared))
        write_rows(output/"shared-sites.csv",shared)
