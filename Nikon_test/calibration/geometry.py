"""Compatibility import for flakefinder.calibration.geometry."""
import sys
from flakefinder.calibration import geometry as implementation

sys.modules[__name__] = implementation
