"""Shared brightness-matched manual exposure references from BOLOTIN18."""

from flakefinder.hardware.camera import white_balance_codes


OBJECTIVE_MATCH_US = {5: 39600, 10: 39300, 20: 12500, 50: 58600}


def matched_objective_exposure(source, target, metadata):
    required = dict(exposure_mode=2, gain=200, color=1, trigger_mode=0, width=2880, height=2048)
    if (source not in OBJECTIVE_MATCH_US or target not in OBJECTIVE_MATCH_US
            or any(metadata.get(key) != value for key, value in required.items())):
        return None
    try:
        if white_balance_codes(metadata) != (322, 100, 79):
            return None
        scale = metadata["exposure_us"] / OBJECTIVE_MATCH_US[source]
    except (KeyError, TypeError, ValueError):
        return None
    if .7 <= scale <= 1.4:
        return round(scale * OBJECTIVE_MATCH_US[target] / 100) * 100
    return None


def exposure_predictions(source, metadata):
    """Report delivered exposure at the active objective and matched predictions."""
    return {str(target): matched_objective_exposure(source,target,metadata) for target in OBJECTIVE_MATCH_US}
