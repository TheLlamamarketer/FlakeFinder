"""In-process observations from instrument adapters, including acquisition threads."""
from contextlib import contextmanager

_frame = None
_readback = None


@contextmanager
def observe(frame_sink, readback_sink):
    global _frame, _readback
    previous = _frame, _readback
    _frame, _readback = frame_sink, readback_sink
    try:
        yield
    finally:
        _frame, _readback = previous


def frame_received(frame):
    if _frame is not None:
        _frame(frame)


def observed(name, value):
    if _readback is not None:
        _readback(name, value)
