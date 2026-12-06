"""Compatibility import for flakefinder.imaging.images."""
import sys
from flakefinder.imaging import images as implementation

sys.modules[__name__] = implementation
