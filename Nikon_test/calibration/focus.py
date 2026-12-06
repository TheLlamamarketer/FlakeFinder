"""Compatibility import for flakefinder.imaging.focus."""
import sys
from flakefinder.imaging import focus as implementation

sys.modules[__name__] = implementation
