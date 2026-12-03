"""Fail-closed, time-weighted whole-host CPU admission observation for ARP."""
from collections import deque
import math


class CpuAdmissionGate:
    """Use measured sample intervals intersecting a trailing window, not worker grants.

    Samples describe the interval ending at `now`. A missing or malformed sample
    immediately invalidates freshness. No extrapolation across sampling gaps.
    """
    def __init__(self, capacity, threshold, window=3., max_age=1.5):
        if capacity < 1 or not 0 < threshold <= 100 or window <= 0 or max_age <= 0:
            raise ValueError('invalid CPU gate configuration')
        self.capacity, self.threshold, self.window, self.max_age = capacity, threshold, window, max_age
        self.samples = deque()
        self.last = None
        self.valid = False

    def add(self, now, reading):
        self.valid = False
        try:
            if not isinstance(reading, dict):
                return
            dt, busy = reading['seconds'], reading['host_busy']
            if (isinstance(dt, bool) or isinstance(busy, bool) or
                    not isinstance(dt, (int, float)) or not isinstance(busy, (int, float)) or
                    not math.isfinite(dt) or not math.isfinite(busy) or
                    dt <= 0 or dt > self.max_age or not 0 <= busy <= self.capacity or
                    reading.get('capacity') != self.capacity):
                return
            start = now - dt
            if self.last is not None:
                start = max(start, self.last)  # prevent overlapping observations from double-counting
            if start >= now:
                return
            self.samples.append((start, now, 100. * busy / self.capacity))
            self.last, self.valid = now, True
        except (KeyError, TypeError, ValueError, OverflowError):
            return

    def observation(self, now):
        cutoff = now - self.window
        while self.samples and self.samples[0][1] <= cutoff:
            self.samples.popleft()
        age = None if self.last is None else max(0., now - self.last)
        fresh = self.valid and age is not None and age <= self.max_age
        weighted = [(end - max(start, cutoff), value) for start, end, value in self.samples
                    if end > cutoff and end <= now]
        duration = sum(w for w, _ in weighted)
        average = sum(w * v for w, v in weighted) / duration if duration > 0 else None
        return dict(average_percent=average, sample_age_seconds=age, threshold_percent=self.threshold,
                    fresh=fresh, blocked=not fresh or average is None or average >= self.threshold)
