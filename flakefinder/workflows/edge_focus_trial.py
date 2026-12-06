"""Prepare and review a supervised 50x SiO2 chip-edge autofocus trial."""
import argparse
from collections import defaultdict
from pathlib import Path
import re

import numpy as np

from flakefinder.imaging.images import write_json
from flakefinder.calibration.map_recipe import read_recipe
from flakefinder.workflows.chip_edge_focus import edge_plane


HOLDOUT_LIMIT_UM = .40
TRAIN_LOO_LIMIT_UM = .60
PILOT_REPEAT_LIMIT_UM = .20


def slot_id(name):
    return re.sub(r"_alt\d*$","",name)


def is_holdout(slot):
    return slot.endswith("_2")


def prepare(source, output):
    targets = read_recipe(source)
    slots = [item["id"] for item in targets["edges"]]
    sides = {item["side"] for item in targets["edges"]}
    if len(sides)!=4 or len(slots)!=12 or len(set(slots))!=12:
        raise ValueError("Review three distinct physical edge positions on each of four sides in the 5x map")
    for side in sides:
        if sum(item["side"]==side for item in targets["edges"])!=3 or sum(
                item["side"]==side and is_holdout(item["id"]) for item in targets["edges"])!=1:
            raise ValueError("A trial needs three sites per side, with the _2 position reserved for validation")
    center = np.mean(np.asarray(targets["corners_xy_mm"],dtype=float),axis=0).tolist()
    for item in targets["edges"]+targets["alternatives"]:
        if slot_id(item["id"]) not in slots or "tangent_xy" not in item:
            raise ValueError("A reserved edge candidate must belong to a reviewed site with known orientation")
        item["chip_interior_xy_mm"] = center
    fit = [item for item in targets["edges"] if not is_holdout(item["id"])]
    pair = max(((a,b) for i,a in enumerate(fit) for b in fit[i+1:] if a["side"]!=b["side"]),
               key=lambda ab: np.linalg.norm(np.subtract(ab[0]["world_xy_mm"],ab[1]["world_xy_mm"])))
    targets["pilot_ids"] = [item["id"] for item in pair]
    write_json(output, targets)


def seed_at_edge(plane_path, start_path, optics_path, output):
    plane = read_recipe(plane_path)
    start = read_recipe(start_path/"observation.json")
    lens = read_recipe(optics_path)["objectives"]["50"]
    keys = ("mounting_id","stage_rotation_deg","stage_rotation_unit_code")
    if (plane[keys[0]]!=start[keys[0]] or plane[keys[2]]!=start[keys[2]] or
            abs(plane[keys[1]]-start[keys[1]])>.02 or start["objective"]!=50):
        raise ValueError("First focus a visible 50x edge on the same mounting as the overview and provisional plane")
    a,b,_ = plane["plane"]["coefficients"]
    origin = np.subtract(start["stage_mm"],np.asarray(lens["parcentric_vs_50_um"])/1000)
    z = start["z_um"]-lens["parfocal_vs_50_um"]
    write_json(output,dict({key:start[key] for key in keys},selected="provisional_edge_anchor",
                           plane=dict(origin_xy_mm=origin.tolist(),coefficients=[a,b,z])))


def observations(targets, runs):
    attempts = defaultdict(list)
    allowed = {item["id"]:item for item in targets["edges"]+targets["alternatives"]}
    for directory in runs:
        record = read_recipe(directory/"run.json")
        plan = record["plan"]
        start = plan["start"]
        if (start["mounting_id"]!=targets["mounting_id"] or start["stage_rotation_unit_code"]!=targets["rotation_units"]
                or abs(start["stage_rotation_deg"]-targets["rotation"])>.02 or plan["recipe"]["objective"]!=50):
            raise ValueError(f"{directory} is from a different mount, rotation or objective")
        wh = np.asarray(plan["recipe"]["frame_wh"])
        matrix = np.asarray(plan["pixel_to_stage_um"])
        for tile in record["tiles"]:
            name = tile["feature_id"]
            slot = slot_id(name)
            candidate = allowed.get(name)
            if candidate is None:
                raise ValueError(f"{name} is absent from the frozen target list")
            check = tile["focus_check"]
            feature = check.get("feature",{})
            xy = np.subtract(tile["actual"]["stage_mm"],np.asarray(plan["parcentric_vs_50_um"])/1000)
            if "pixel" in feature:
                xy += matrix@(np.asarray(feature["pixel"])-(wh-1)/2)/1000
            attempts[slot].append(dict(site=name,slot=slot,side=candidate["side"],
                                       role="holdout" if is_holdout(slot) else "fit",
                                       status=check["status"],flags=check.get("flags",[]),
                                       z_um=check.get("fitted_um"),xy_mm=xy.tolist(),
                                       direction=check.get("direction"),feature=feature,
                                       diagnostic_replace=tile.get("candidate",{}).get("diagnostic_replace",False),
                                       stack=tile.get("stack_dir"),run=directory.name,
                                       half_um=plan["focus_half_um"]))
    return attempts


def measured(attempts):
    return [dict(row) for row in attempts if row["status"]=="measured"]


def accepted_pilot(attempts):
    for row in measured(attempts):
        direction = row["direction"]
        if (direction and direction.get("repeat_up_accepted") and direction["repeat_up"] is not None
                and abs(direction["first_up"]-direction["repeat_up"])<=PILOT_REPEAT_LIMIT_UM):
            return row
    return None


def review(target_file, output, runs):
    targets = read_recipe(target_file)
    attempts = observations(targets,runs)
    slots = [item["id"] for item in targets["edges"]]
    active = {slot: measured(history)[0] for slot,history in attempts.items() if measured(history)}
    pilots = {slot:accepted_pilot(attempts.get(slot,[])) for slot in targets["pilot_ids"]}
    pilot_missing = [slot for slot,row in pilots.items() if row is None]
    for slot,row in pilots.items():
        if row is None:
            active.pop(slot,None)
        else:
            active[slot] = row
    holdouts = [row for slot in slots if is_holdout(slot) for row in measured(attempts.get(slot,[]))]
    fit_slots = [slot for slot in slots if not is_holdout(slot)]
    diagnostic = []
    if all(slot in active for slot in fit_slots):
        for slot in fit_slots:
            replacements = [row for row in measured(attempts[slot]) if row["diagnostic_replace"]]
            if not replacements:
                continue
            original = active[slot]
            others = [dict(active[name]) for name in fit_slots if name!=slot]
            edge_plane(others,[original,*replacements])
            best = min(replacements,key=lambda row:abs(row["residual_um"]))
            if (abs(best["residual_um"])<=TRAIN_LOO_LIMIT_UM
                    and abs(best["residual_um"])+.2<abs(original["residual_um"])):
                active[slot] = best
                diagnostic.append(dict(slot=slot,removed=original,selected=best))
    fit = [active[slot] for slot in fit_slots if slot in active]
    plane = None
    loo = {}
    if len(fit)==len(fit_slots):
        plane = edge_plane(fit,holdouts)
        for row in fit:
            omitted = dict(row)
            edge_plane([dict(other) for other in fit if other is not row],[omitted])
            loo[row["slot"]] = omitted["residual_um"]
    worst = max(loo,key=lambda slot:abs(loo[slot])) if loo else None
    unqualified_fit = worst if worst and abs(loo[worst])>TRAIN_LOO_LIMIT_UM else None
    holdout_disagreements = [row for row in holdouts if abs(row.get("residual_um",0))>HOLDOUT_LIMIT_UM]
    required = pilot_missing if pilot_missing else [slot for slot in slots if slot not in active]
    if not required and unqualified_fit:
        required = [unqualified_fit]
    if not required and holdout_disagreements:
        required = list(dict.fromkeys(row["slot"] for row in holdout_disagreements))
    candidates = []
    for slot in required:
        history = attempts.get(slot,[])
        starting = next(item for item in targets["edges"] if item["id"]==slot)
        if not history:
            candidates.append(dict(starting))
            continue
        last = history[-1]
        expansion = {"peak_at_stack_boundary","insufficient_five_point_support"} & set(last["flags"])
        if last["site"]==slot and expansion and last["half_um"] < 4 and len(history)==1:
            candidates.append(dict(starting))
            continue
        used = {row["site"] for row in history}
        reserve = next((item for item in targets["alternatives"]
                        if slot_id(item["id"])==slot and item["id"] not in used),None)
        if reserve is not None:
            candidates.append(dict(reserve,diagnostic_replace=slot==unqualified_fit))
    qualified = (not pilot_missing and plane is not None and not unqualified_fit and not holdout_disagreements
                 and all(slot in active for slot in slots))
    output.mkdir(parents=True,exist_ok=False)
    result = dict(status="qualified" if qualified else "review_needed",
                  pilot_missing=pilot_missing,accepted_slots=len(active),fit=fit,holdouts=holdouts,
                  fit_leave_one_out_um=loo,fit_outlier=unqualified_fit,
                  holdout_disagreements=holdout_disagreements,attempts=attempts,diagnostic_replacements=diagnostic,
                  followup_ids=[item["id"] for item in candidates],
                  holdout_limit_um=HOLDOUT_LIMIT_UM,fit_leave_one_out_limit_um=TRAIN_LOO_LIMIT_UM)
    write_json(output/"edge-review.json",result)
    write_json(output/"followups.json",dict(targets,alternatives=candidates))
    if qualified:
        write_json(output/"edge-plane.json",dict(mounting_id=targets["mounting_id"],
                   stage_rotation_deg=targets["rotation"],stage_rotation_unit_code=targets["rotation_units"],
                   selected="upper_edge_holdout_validated",plane=plane,
                   models={"upper_edge_holdout_validated":dict(plane=plane,rows=fit)},validation=holdouts))
    print(result["status"],f'{len(active)}/12 accepted slots',
          f'pilot needs {pilot_missing}',f'follow-up {result["followup_ids"]}',
          f'holdout disagreements {[r["site"] for r in holdout_disagreements]}',flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="command",required=True)
    for name in ("prepare","review"):
        mode = modes.add_parser(name)
        mode.add_argument("targets",type=Path)
        mode.add_argument("output",type=Path)
        if name=="review":
            mode.add_argument("runs",type=Path,nargs="+")
    mode = modes.add_parser("anchor")
    for name in ("plane","start","optics","output"):
        mode.add_argument(name,type=Path)
    args = parser.parse_args(argv)
    if args.command=="prepare":
        prepare(args.targets,args.output)
    elif args.command=="review":
        review(args.targets,args.output,args.runs)
    else:
        seed_at_edge(args.plane,args.start,args.optics,args.output)


if __name__=="__main__":
    main()
