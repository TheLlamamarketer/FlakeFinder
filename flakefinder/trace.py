"""Opt-in host-clock tracing. Buffer events in memory until acquisition ends."""

from contextlib import contextmanager
from contextvars import ContextVar
from threading import get_ident
from time import perf_counter_ns


active_trace = ContextVar("acquisition_trace", default=None)


class Trace:
    def __init__(self):
        self.events = []

    @contextmanager
    def activate(self):
        token = active_trace.set(self)
        try:
            yield self
        finally:
            active_trace.reset(token)

    def record(self, name, start_ns, end_ns, **fields):
        self.events.append(dict(name=name, start_ns=start_ns, end_ns=end_ns,
                                thread=get_ident(), **fields))

    def mark(self, name, *, at_ns=None, **fields):
        timestamp = perf_counter_ns() if at_ns is None else at_ns
        self.record(name, timestamp, timestamp, **fields)


@contextmanager
def span(name, **fields):
    trace = active_trace.get()
    if trace is None:
        yield fields
        return
    start = perf_counter_ns()
    try:
        yield fields
    except BaseException as exc:
        fields["error"] = type(exc).__name__
        raise
    finally:
        trace.record(name, start, perf_counter_ns(), **fields)
