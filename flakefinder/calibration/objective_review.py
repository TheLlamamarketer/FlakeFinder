"""Measure optical offsets and focus width from Friday's recorded observations."""

from pathlib import Path

import numpy as np

from flakefinder.hardware.camera import processing_codes, white_balance_codes
from flakefinder.imaging.images import read_image
from flakefinder.calibration.map_recipe import finite_array, measured_matrix, read_recipe


MAGNIFICATIONS = (5, 10, 20, 50, 100)
PROFILE_KEYS = ("exposure_mode", "exposure_us", "gain", "mode", "color", "width", "height",
                "trigger_mode", "roi_left", "roi_top")


def profile(record):
    metadata = record["metadata"]
    result = {**{key: metadata[key] for key in PROFILE_KEYS},
              "white_balance_rgb": list(white_balance_codes(metadata)),
              "processing": processing_codes(metadata), "illumination": record["illumination"],
              "gamma": record.get("gamma")}
    if record.get("optics") is not None:
        result["optics"] = record["optics"]
    return result


def verify_profile(metadata, expected, *, optics=None):
    actual = profile(dict(metadata=metadata, illumination=expected["illumination"], gamma=expected.get("gamma"),
                          optics=optics if "optics" in expected else None))
    if actual != expected:
        wrong = [key for key in actual.keys() | expected.keys() if actual.get(key) != expected.get(key)]
        raise RuntimeError(f"Delivered camera profile mismatch: {', '.join(wrong)}")


def width_at_ratio(curve, ratio=.90):
    z = np.asarray(curve["z_positions_um"])
    scores = np.asarray(curve["scores"])
    index = scores.argmax()
    level = ratio*scores[index]
    edges = []
    for indices in (range(index-1, -1, -1), range(index+1, len(z))):
        edge = None
        previous = index
        for i in indices:
            if scores[i] <= level:
                edge = float(np.interp(level, [scores[i], scores[previous]], [z[i], z[previous]]))
                break
            previous = i
        edges.append(edge)
    return dict(lower_um=edges[0], upper_um=edges[1],
                width_um=edges[1]-edges[0] if None not in edges else None)


def observation(path):
    return read_recipe(Path(path)/"observation.json")


def projected_center(point, matrix):
    wh = finite_array(point["frame_wh"], (2,), "frame width and height")
    return np.asarray(point["stage_mm"])+np.asarray(matrix)@(np.asarray(point["pixel"])-(wh-1)/2)/1000


def measured_focus(path, record):
    folder = Path(path)
    stack = read_recipe(folder/"stack.json")
    if (stack["status"] != "complete" or stack["objective"] != record["objective"]
            or stack.get("objective_slot") != record["slot"]
            or abs(stack["initial_z_um"]-record["z_um"]) > .02):
        raise ValueError(f"Stack {folder} does not match its completed objective observation")
    if (stack.get("mounting_id") != record["mounting_id"]
            or stack.get("stage_rotation_unit_code") != record["stage_rotation_unit_code"]
            or abs(stack["stage_rotation_deg"] - record["stage_rotation_deg"]) > .02
            or np.max(abs(np.subtract(stack["stage_mm"], record["stage_mm"]))) > .0005):
        raise ValueError(f"Stack {folder} has a different mounting, XY or R")
    verify_profile(stack["reference_metadata"], profile(record), optics=stack.get("optics"))
    curves = stack["focus"]["log_energy"]
    forward, reverse = [curves[key] for key in ("forward", "reverse")]
    if not (forward["accepted"] and reverse["accepted"]):
        raise ValueError(f"Stack {folder} requires accepted interior peaks in both directions")
    return dict(forward_um=forward["z_um"], reverse_um=reverse["z_um"],
                direction_gap_um=abs(forward["z_um"]-reverse["z_um"]),
                width_90pct=width_at_ratio(forward), forward=forward, reverse=reverse,
                stack=str(folder.resolve()))


def analyze(root, magnifications):
    data = {}
    common = None
    for mag in magnifications:
        base = root/str(mag)
        folders = [base/label for label in ("A0", "AX", "AY", "A1")]
        rows = [observation(folder) for folder in folders]
        start, *_, repeat = rows
        key = (start["mounting_id"], start["feature_id"], start["stage_rotation_deg"],
               start["stage_rotation_unit_code"])
        if common is None:
            common = key
        if key[:2] != common[:2] or abs(key[2]-common[2]) > .02 or key[3] != common[3]:
            raise ValueError("Use the same physical cross, mounting and stationary rotation across objectives")
        expected = profile(start)
        for row in rows:
            if (row["objective"] != mag or row["slot"] != start["slot"]
                    or row["mounting_id"] != key[0] or row["feature_id"] != key[1]
                    or row["stage_rotation_unit_code"] != key[3]
                    or abs(row["stage_rotation_deg"]-key[2]) > .02 or profile(row) != expected):
                raise ValueError(f"{mag}x pixel teaching must share feature, objective, rotation and profile")
        matrix = measured_matrix([r["stage_mm"] for r in rows[:3]], [r["pixel"] for r in rows[:3]])
        wh = finite_array(start["frame_wh"], (2,), "frame width and height")
        if not (np.all(wh > 0) and np.all(wh == wh.astype(int))):
            raise ValueError("Frame dimensions must be positive integers")
        cross_xy = [projected_center(row, matrix) for row in (start, repeat)]
        registered_return_um = float(1000*np.linalg.norm(cross_xy[1]-cross_xy[0]))
        first, second = [measured_focus(base/(label+"_stack"), row)
                         for label, row in zip(("A0", "A1"), (start, repeat))]
        focus_repeat = abs(second["forward_um"]-first["forward_um"])
        direction_limit = max(first["forward"]["z_positions_um"][1]-first["forward"]["z_positions_um"][0],
                              second["forward"]["z_positions_um"][1]-second["forward"]["z_positions_um"][0])
        half_widths = [focus["width_90pct"]["width_um"] for focus in (first, second)]
        full_geometry = np.linalg.norm(matrix, axis=0)
        z_gate = max(direction_limit, .10)
        data[str(mag)] = dict(slot=start["slot"], frame_wh=wh.astype(int).tolist(), profile=expected,
                             pixel_to_stage_um=matrix, scale_um_per_pixel=full_geometry.tolist(),
                             center_stage_mm=np.mean(cross_xy, axis=0).tolist(), xy_return_um=registered_return_um,
                             xy_gate_um=max(1., 3*float(np.max(full_geometry))),
                             center_focus_um=(first["forward_um"]+second["forward_um"])/2,
                             focus_return_um=focus_repeat, z_gate_um=z_gate, focus_width_90pct_um=half_widths,
                             optics_ready=(focus_repeat <= z_gate and max(first["direction_gap_um"],
                                           second["direction_gap_um"]) <= z_gate and None not in half_widths),
                             focus=[first, second], observations=[str(p.resolve()) for p in folders])
    reference = data["50"]
    for row in data.values():
        row["parcentric_vs_50_um"] = (1000*np.subtract(row["center_stage_mm"], reference["center_stage_mm"])).tolist()
        row["parfocal_vs_50_um"] = row["center_focus_um"]-reference["center_focus_um"]
        row["ready"] = row["optics_ready"] and row["xy_return_um"] <= row["xy_gate_um"]
    return dict(mounting_id=common[0], feature_id=common[1], stage_rotation_deg=common[2],
                stage_rotation_unit_code=common[3], objectives=data)


def transfer_review(paths, optics, surface_results):
    records = [observation(path) for path in paths]
    first, other, returned = records
    mag = str(first["objective"])
    lens = optics["objectives"][mag]
    if (first["mounting_id"] != returned["mounting_id"] or first["feature_id"] != returned["feature_id"]
            or other["mounting_id"] == first["mounting_id"]):
        raise ValueError("Supply visits to the same A fiducial around a visit to distinct chip B")
    for point in records:
        if (str(point["objective"]) != mag or point["slot"] != lens["slot"]
                or point["stage_rotation_unit_code"] != first["stage_rotation_unit_code"]
                or abs(point["stage_rotation_deg"]-first["stage_rotation_deg"]) > .02
                or point["frame_wh"] != lens["frame_wh"]):
            raise ValueError("Use the same objective and stationary holder rotation for all three visits")
        verify_profile(point["metadata"], lens["profile"], optics=point.get("optics"))
    centers = [projected_center(record, lens["pixel_to_stage_um"]) for record in records]
    heights = [measured_focus(path.with_name(path.name+"_stack"), record)["forward_um"]
               for path, record in zip(paths, records)]
    result = dict(chips=[record["mounting_id"] for record in records], sources=[str(p.resolve()) for p in paths],
                  center_xy_mm=[p.tolist() for p in centers], fitted_z_um=heights,
                  A_return_xy_um=(1000*(centers[2]-centers[0])).tolist(), A_return_z_um=heights[2]-heights[0],
                  B_minus_mean_A_um=heights[1]-(heights[0]+heights[2])/2)
    if surface_results:
        first_fit, second_fit = [read_recipe(path)["drift_plane"] for path in surface_results]
        slope = lambda model: np.asarray(model["coefficients"][:2])/model["scale_mm"]
        a, b = map(slope, (first_fit, second_fit))
        result.update(plane_sources=[str(p.resolve()) for p in surface_results],
                      A_slope_um_per_mm=a.tolist(), B_slope_um_per_mm=b.tolist(),
                      B_minus_A_slope_um_per_mm=(b-a).tolist())
    return result


def figures(source, dest, result):
    from flakefinder.analysis.evidence_plots import COLORS, manifest, plt, save_figure

    rows = list(result["objectives"].items())
    fig, axes = plt.subplots(len(rows), 3, figsize=(10, 2.25*len(rows)), squeeze=False, layout="constrained")
    sources = [source]
    for (mag, row), (left, middle, right) in zip(rows, axes):
        for k, (obs, ax) in enumerate(zip((row["observations"][0], row["observations"][-1]), (left, middle))):
            path = Path(obs)/"observation.png"
            sources.extend([path, Path(obs)/"observation.json"])
            ax.imshow(read_image(path))
            ax.set_title(f"{mag}× · {'first visit' if k == 0 else 'return'}", fontsize=9)
            ax.axis("off")
        for k, focus in enumerate(row["focus"]):
            sources.append(Path(focus["stack"])/"stack.json")
            for direction, style in (("forward", "-"), ("reverse", "--")):
                curve = focus[direction]
                right.plot(np.subtract(curve["z_positions_um"], row["center_focus_um"]),
                           np.asarray(curve["scores"])/max(curve["scores"]),
                           linestyle=style, marker=".", color=COLORS[k])
        right.axhline(.9, linewidth=.7, color=".6")
        right.set(xlabel="Z relative to mean focus (µm)", ylabel="Normalized LoG")
    paths = save_figure(fig, dest, "objective_registration_and_focus")
    manifest(dest, sources, {"objective_registration_and_focus": paths}, code=(__file__,))
