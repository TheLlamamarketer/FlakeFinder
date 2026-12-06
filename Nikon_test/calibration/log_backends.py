"""Compatibility import for flakefinder.imaging.log_backends."""
import sys
from flakefinder.imaging import log_backends as implementation

sys.modules[__name__] = implementation
