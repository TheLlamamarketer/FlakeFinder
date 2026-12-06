"""Compatibility import for flakefinder.calibration.surface_models."""
import sys
from flakefinder.calibration import surface_models as implementation

sys.modules[__name__] = implementation
