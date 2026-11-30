import threading
import time


# Enforces a minimum spacing between calls (requests/minute); used by PolygonProvider.
class RateLimiter:
    # Computes the minimum interval from the per-minute quota.
    def __init__(self, per_minute: int, clock=time.monotonic, sleep=time.sleep):
        self._interval = 60.0 / max(per_minute, 1)
        self._clock, self._sleep = clock, sleep
        self._next = 0.0
        self._lock = threading.Lock()

    # Blocks until the next request slot is available.
    def wait(self) -> None:
        with self._lock:
            now = self._clock()
            delay = max(self._next - now, 0.0)
            self._next = max(now, self._next) + self._interval
        if delay:
            self._sleep(delay)
