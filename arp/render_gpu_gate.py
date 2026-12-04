"""Per-GPU utilization admission for extra ARP workers.

An extra worker may start on a GPU only while that GPU's filtered utilization is
at or below the threshold (default 90%). The first worker on a GPU is not gated.

Filter, per GPU:

* Samples are the vendor's whole-GPU busy percentage (amdgpu sysfs
  `gpu_busy_percent`, `nvidia-smi utilization.gpu`), with their monotonic times.
* The value is the mean of the samples in a trailing window (default 10 s).
* Only samples taken since the GPU's last membership change count (a worker on
  that GPU warmed, began to drain, was interrupted or exited), so the value
  describes the current worker count, not a mix with an earlier one.
* Fail closed: a GPU is admissible only once the samples since that change span
  the whole window, there are at least `min_samples` of them, and the newest is
  no older than `max_age`. A missing or malformed reading invalidates freshness.

Membership changes on one GPU do not reset the others. Nothing is carried over
from earlier jobs; the threshold and window are explicit settings.
"""
from collections import deque
import math


class GpuUtilizationGate:
    def __init__(self, threshold=90., window=10., max_age=6., min_samples=3):
        if (not 0 < threshold <= 100 or not math.isfinite(window) or window <= 0
                or not math.isfinite(max_age) or max_age <= 0 or min_samples < 1):
            raise ValueError('invalid GPU utilization gate configuration')
        self.threshold, self.window, self.max_age, self.min_samples = threshold, window, max_age, min_samples
        self.samples = {}      # bdf -> deque[(time, percent)]
        self.since = {}        # bdf -> time of the last membership change
        self.last = {}         # bdf -> time of the last valid sample
        self.valid = {}        # bdf -> whether the latest reading was valid
        self.blocked_episodes = {}
        self._blocked = {}

    def add(self, bdf, now, percent):
        """Record one reading; anything but a finite 0..100 value invalidates freshness."""
        if (isinstance(percent, bool) or not isinstance(percent, (int, float))
                or not math.isfinite(percent) or not 0 <= percent <= 100):
            self.valid[bdf] = False
            return
        queue = self.samples.setdefault(bdf, deque())
        queue.append((float(now), float(percent)))
        self.last[bdf], self.valid[bdf] = float(now), True
        cutoff = now - self.window
        while queue and queue[0][0] <= cutoff:
            queue.popleft()

    def invalidate(self, bdf):
        self.valid[bdf] = False

    def membership_changed(self, bdf, now):
        """A worker on `bdf` warmed, began to drain, was interrupted or exited."""
        self.since[bdf] = float(now)

    def observation(self, bdf, now):
        since = self.since.get(bdf)
        start = now - self.window
        values = [v for t, v in self.samples.get(bdf, ())
                  if t > start and t <= now and (since is None or t > since)]
        last = self.last.get(bdf)
        age = None if last is None else max(0., now - last)
        fresh = bool(self.valid.get(bdf)) and age is not None and age <= self.max_age
        settled = since is not None and now - since >= self.window and len(values) >= self.min_samples
        average = sum(values) / len(values) if values else None
        allowed = fresh and settled and average is not None and average <= self.threshold
        reason = (None if allowed else 'stale or missing telemetry' if not fresh
                  else 'settling after worker change' if not settled
                  else 'utilization above threshold')
        return dict(average_percent=average, samples=len(values), sample_age_seconds=age,
                    settled_seconds=None if since is None else now - since,
                    threshold_percent=self.threshold, window_seconds=self.window,
                    fresh=fresh, settled=settled, allowed=allowed, reason=reason)

    def allows(self, bdf, now):
        """Whether another worker may start on `bdf`; counts blocked episodes per GPU."""
        allowed = self.observation(bdf, now)['allowed']
        if not allowed and not self._blocked.get(bdf):
            self.blocked_episodes[bdf] = self.blocked_episodes.get(bdf, 0) + 1
        self._blocked[bdf] = not allowed
        return allowed


class StepSchedule:
    """Experimental fixed cadence: another worker on a GPU only `seconds` after that
    GPU's last worker change (normally the previous worker's first validated frame).

    For measurements of how a GPU responds to each added worker; not an adaptive rule.
    The first worker on a GPU is not gated.
    """
    def __init__(self, seconds):
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError('invalid worker step interval')
        self.seconds = float(seconds)
        self.since = {}

    def membership_changed(self, bdf, now):
        self.since[bdf] = float(now)

    def allows(self, bdf, now):
        since = self.since.get(bdf)
        return since is not None and now - since >= self.seconds
