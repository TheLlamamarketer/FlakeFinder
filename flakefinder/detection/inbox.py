"""Bounded handoff for a raster producer, including averaged frames."""
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from .discovery import regions


class FieldQueue:
    """Submit stable RGB buffers. The caller retains the future until it is consumed."""
    def __init__(self,capacity=2,detector=regions):
        if capacity<1:
            raise ValueError('Capacity must be positive')
        self.pool=ThreadPoolExecutor(1)
        self.capacity=BoundedSemaphore(capacity)
        self.detector=detector
        self.pending=[]
        self.limit=capacity

    def submit(self,field,pixels,profile,matrix,metadata,gain=None,timeout=None):
        if len(self.pending)>=self.limit:
            raise TimeoutError(f"Drain completed analyses before submitting field {field}")
        if not self.capacity.acquire(timeout=timeout):
            raise TimeoutError(f"Analysis full. Retain field {field} for replay")
        try:
            calibrated=profile.compatible(metadata)
            future=self.pool.submit(self.detector,pixels,profile,matrix,calibrated,
                                    gain if calibrated else None)
        except Exception:
            self.capacity.release()
            raise
        future.add_done_callback(lambda _: self.capacity.release())
        self.pending.append((field,future))
        return future

    def drain(self):
        for key,future in self.pending[:]:
            if future.done():
                self.pending.remove((key,future))
                yield key,future.result()

    def close(self):
        self.pool.shutdown()
        return list(self.drain())
