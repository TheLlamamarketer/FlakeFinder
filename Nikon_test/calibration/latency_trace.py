"""Compatibility import for flakefinder.trace."""
import sys
from flakefinder import trace as implementation

sys.modules[__name__] = implementation
