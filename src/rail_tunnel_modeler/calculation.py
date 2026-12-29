"""Cooperative checkpoints and a single successful generation of swept geometry."""

from contextvars import ContextVar
from concurrent.futures import CancelledError
from contextlib import contextmanager


_current = ContextVar("calculation", default=None)


@contextmanager
def calculation(cache, progress, cancelled):
    pending = {}
    token = _current.set((cache, pending, progress, cancelled))
    try:
        yield
        checkpoint()
        if cache is not None:
            cache.clear()
            cache.update(pending)
    finally:
        _current.reset(token)


def checkpoint(percent=None, message=None):
    state = _current.get()
    if state is None:
        return
    _, _, progress, cancelled = state
    if cancelled and cancelled():
        raise CancelledError()
    if progress and percent is not None:
        progress(percent, message)


def swept_geometry(name, frame, keyframes, origin, vertical, build):
    state = _current.get()
    if state is None or state[0] is None:
        return build()
    previous, pending, _, _ = state
    # Compare actual sampled geometry, not filenames or timestamps. Never reuse
    # alignment objects, station equations, clearance checks or report data.
    key = (vertical, origin.tobytes(), tuple(a.tobytes() for a in frame),
           tuple((k.station, k.datum_y, k.inner.wkb, k.outer.wkb) for k in keyframes))
    entry = previous.get(name)
    if entry is None or entry[0] != key:
        entry = key, build()
    pending[name] = entry
    return entry[1]
