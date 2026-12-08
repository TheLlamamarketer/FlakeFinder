"""Prepare a mounting-bound initialization plan from a completed overview."""

import hashlib
import json
from functools import lru_cache

import numpy as np
from scipy.spatial import ConvexHull

from flakefinder.imaging.images import read_image, write_json
from flakefinder.calibration.chip_edges import assess_edge


def plan(db, mount, overview, output, *, template=None, reserves=1):
    """Reuse the existing outline detector and keep candidate coordinates advisory."""
    from flakefinder.workflows.monday_targets import main as edge_candidates

    registered = db.execute("SELECT x_mm,y_mm FROM mounts WHERE id=?", (mount,)).fetchone()
    if registered is None:
        raise ValueError("Register the approximate mounting pose before planning initialization")
    original = (overview/"run.json").read_bytes()
    source = json.loads(original)
    if source["plan"]["start"]["mounting_id"] != mount or source["status"] != "complete":
        raise ValueError("Supply a completed overview from this mounting")
    if len(source["tiles"]) != len(source["plan"]["sites"]):
        raise ValueError("Incomplete overview; inspect the original raster before reusing it")
    arguments = ["find", str(overview), str(output), "--edge-reserves", str(reserves)]
    if template:
        arguments += ["--template", str(template)]
    edge_candidates(arguments)
    candidates = json.loads((output/"targets.json").read_bytes())
    corners = np.asarray(candidates["corners_xy_mm"], float)
    hull = ConvexHull(corners)
    inside = bool(np.all(hull.equations[:, :2] @ np.asarray(tuple(registered)) + hull.equations[:, 2] <= 0))
    parent = {row["id"]: dict(candidate=row["id"], side=row["side"], reserves=[])
              for row in candidates["edges"]}
    for reserve in candidates["alternatives"]:
        primary, separator, _ = reserve["id"].partition("_alt")
        if not separator or primary not in parent:
            raise ValueError("An overview reserve has no corresponding primary candidate")
        parent[primary]["reserves"].append(reserve["id"])

    @lru_cache(maxsize=3)
    def image(path):
        return read_image(path)

    matrix = np.asarray(source["plan"]["pixel_to_stage_um"])
    by_id = {row["id"]:row for row in candidates["edges"]+candidates["alternatives"]}
    for slot in parent.values():
        reviewed = []
        for candidate in [slot["candidate"], *slot["reserves"]]:
            row = by_id[candidate]
            tangent = np.asarray(row["tangent_xy"])
            outward = np.array([-tangent[1],tangent[0]])
            if outward @ (np.asarray(row["world_xy_mm"])-corners.mean(axis=0)) < 0:
                outward *= -1
            evidence = assess_edge(image(row["image"]),row["pixel"],matrix,tangent,outward)
            if evidence["status"] == "supported":
                offset_px = np.asarray(evidence["pixel"]) - row["pixel"]
                evidence["refined_xy_mm"] = (np.asarray(row["world_xy_mm"]) + matrix @ offset_px / 1000).tolist()
            reviewed.append(dict(id=candidate, image=row["image"], seed_xy_mm=row["world_xy_mm"], **evidence))
        ranked = sorted(reviewed,key=lambda row:row.get("score",-1),reverse=True)
        slot.update(candidate=ranked[0]["id"],reserves=[row["id"] for row in ranked[1:]],image_evidence=ranked)
    result = dict(schema_version=2, mounting_id=mount,
                  status="candidate_review" if inside else "registered_pose_review",
                  approximate_xy_mm=list(registered), approximate_xy_inside_outline=inside,
                  overview=str(overview.resolve()), overview_journal_sha256=hashlib.sha256(original).hexdigest(),
                  targets="targets.json", candidate_slots=list(parent.values()),
                  interior_candidates=[row["id"] for row in candidates["crosses"]],
                  motion_authorized=False)
    write_json(output/"initialization-plan.json", result)
    return result
