"""Compatibility import for flakefinder.hardware.camera."""
import sys
from flakefinder.hardware import camera as implementation

sys.modules[__name__] = implementation
