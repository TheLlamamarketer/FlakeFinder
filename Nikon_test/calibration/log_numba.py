"""Compatibility import for flakefinder.imaging.log_numba."""
import sys
from flakefinder.imaging import log_numba as implementation

sys.modules[__name__] = implementation
