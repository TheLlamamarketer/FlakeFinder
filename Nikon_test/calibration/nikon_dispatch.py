"""Compatibility import for flakefinder.hardware.nikon_dispatch."""
import sys
from flakefinder.hardware import nikon_dispatch as implementation

sys.modules[__name__] = implementation
