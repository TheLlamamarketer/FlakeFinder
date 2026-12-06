"""Choose one bounded follow-up from the existing focus-fit diagnostics."""

import math


def plan(journal, bounds, step, *, refine=False):
    """Use recorded targets for planning and measured positions for diagnosis."""
    lo, hi = bounds
    if not all(map(math.isfinite,(lo, hi, step))) or lo >= hi or step <= 0:
        raise ValueError("Recovery requires finite approved bounds and a positive step")
    if journal.get("status") != "complete":
        return {"action": "stop", "reason": "acquisition_incomplete"}
    curve = journal["focus"][journal.get("selected_focus_curve", "log_energy")]
    peaks = [curve[direction] for direction in ("forward", "reverse")]
    rejected = [peak for peak in peaks if not peak["accepted"]]
    flags = sorted({flag for peak in rejected for flag in peak["flags"]})
    targets = sorted({float(row["target_um"]) for row in journal["frames"]})
    if len(targets) < 5 or not all(math.isfinite(z) for z in targets):
        return {"action": "stop", "reason": "insufficient_sampled_targets", "flags": flags}
    first, last = targets[0], targets[-1]
    eps = 1e-8
    if first < lo-eps or last > hi+eps:
        return {"action": "stop", "reason": "original_stack_outside_envelope", "flags": flags}

    if rejected:
        if flags != ["peak_at_stack_boundary"]:
            return {"action": "stop", "reason": "focus_rejected", "flags": flags}
        sides = set()
        for peak in rejected:
            heights = peak["z_positions_um"]
            if peak["sampled_z_um"] == heights[0]:
                sides.add("lower")
            elif peak["sampled_z_um"] == heights[-1]:
                sides.add("upper")
        if len(sides) != 1:
            return {"action": "stop", "reason": "ambiguous_boundary_direction", "flags": flags}
        side = sides.pop()
        # At most three new original-step positions and at most 41 total.
        available = (first-lo) if side == "lower" else (hi-last)
        count = min(3, 41-len(targets), math.floor((available+eps)/step))
        if count <= 0:
            return {"action": "stop", "reason": "extension_budget_or_envelope_exhausted", "flags": flags}
        proposed = (first-count*step, last) if side == "lower" else (first, last+count*step)
        action = "extend"
    elif refine:
        # Keep the second grid on the Nikon command lattice (0.05 um).
        from flakefinder.calibration.config import NIKON_Z_UNITS_PER_UM
        fine = step/2
        if not math.isclose(fine*NIKON_Z_UNITS_PER_UM, round(fine*NIKON_Z_UNITS_PER_UM), abs_tol=eps):
            return {"action": "stop", "reason": "refinement_step_not_representable"}
        minimum = min(peak["z_um"] for peak in peaks)
        maximum = max(peak["z_um"] for peak in peaks)
        start = math.floor((minimum-first)/fine)-2
        end = math.ceil((maximum-first)/fine)+2
        proposed = first+start*fine, first+end*fine
        if proposed[0] < first-eps or proposed[1] > last+eps or end-start > 40:
            return {"action": "stop", "reason": "refinement_budget_or_envelope_exhausted"}
        step = fine
        action = "refine"
    else:
        return {"action": "stop", "reason": "focus_accepted"}

    # Snap roundoff to the independently cleared endpoints.
    start, end = max(lo, proposed[0]), min(hi, proposed[1])
    return {"action": action, "start_z_um": start, "end_z_um": end,
            "step_um": step, "heights": round((end-start)/step)+1, "flags": flags}
