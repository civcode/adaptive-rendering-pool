"""Utilization/power admission: keep an extra worker on a GPU only if it does more work.

Pure decision logic; the supervisor feeds per-GPU power readings (watts) and worker
changes, all in CLOCK_MONOTONIC seconds.

Method, per GPU and independent of the other GPUs (report 0016):

* **Before.** The median power over the last `window` seconds with N warm workers.
  It is available once that whole window lies at least `settle` seconds after the
  GPU's last worker change.
* **After.** A new worker starts. From `settle` seconds after its first validated
  frame, the median power over `window` seconds.
* **Decision.** While the GPU's mean utilization in the before-window is below
  `util_limit` (default 90%), it visibly has room: the new worker stays unless
  neither utilization (by at least `min_util_rise` points) nor power (by at least
  `threshold`) rose, which would mean the bottleneck is elsewhere. At or above the
  limit, utilization cannot show more work, and power decides alone: keep if
  after / before - 1 is at least `threshold`, otherwise retire. A retired worker
  caps the GPU for the rest of the job. The after-window is also the next step's
  before-window, so the next worker may start as soon as a worker is kept
  (report 0017: utilization near 100% on the large scene, 35-85% on the small one,
  where AMD power is too noisy for small steps).
* **Fail closed.** Too few readings in a window, or any other worker change on that
  GPU during a trial, ends the trial as inconclusive: the worker stays, no further
  worker is added on that GPU.

Medians, not means: single readings can be far off (report 0015). No rated or
maximum power is used, and nothing is carried over from earlier jobs.
"""
from collections import deque
from dataclasses import dataclass, field
import math


@dataclass
class PowerTrial:
    key: str
    worker: str
    before_count: int
    before_w: float
    spawned: float
    before_util: float | None = None
    warm_at: float | None = None


@dataclass
class PowerVerdict:
    action: str                # 'keep', 'retire' or 'inconclusive'
    bdf: str
    key: str
    worker: str
    rise: float | None
    before_w: float | None
    after_w: float | None
    workers_before: int
    detail: dict = field(default_factory=dict)
    basis: str = 'power'           # 'utilization' (GPU had visible room) or 'power'
    before_util: float | None = None
    after_util: float | None = None


class PowerStepRule:
    def __init__(self, threshold=.04, window=20., settle=5., min_samples=10, history=300.,
                 util_limit=90., min_util_rise=2.):
        if (not math.isfinite(threshold) or not 0 < threshold < 10 or not math.isfinite(window) or window <= 0
                or not math.isfinite(settle) or settle < 0 or min_samples < 1 or history < window + settle
                or not math.isfinite(util_limit) or not 0 <= util_limit <= 100
                or not math.isfinite(min_util_rise) or not 0 <= min_util_rise <= 100):
            raise ValueError('invalid power admission configuration')
        self.threshold, self.window, self.settle = float(threshold), float(window), float(settle)
        self.util_limit, self.min_util_rise = float(util_limit), float(min_util_rise)
        self.utilization = {}      # bdf -> deque[(time, percent)]
        self.min_samples, self.history = int(min_samples), float(history)
        self.samples = {}          # bdf -> deque[(time, watts)]
        self.since = {}            # bdf -> time of the last worker change on that GPU
        self.trials = {}           # bdf -> PowerTrial
        self.cap = {}              # bdf -> maximum workers for the rest of the job
        self.verdicts = []

    # ----- inputs -------------------------------------------------------------

    def add(self, bdf, now, watts):
        if (isinstance(watts, bool) or not isinstance(watts, (int, float))
                or not math.isfinite(watts) or watts < 0):
            return
        queue = self.samples.setdefault(bdf, deque())
        queue.append((float(now), float(watts)))
        while queue and queue[0][0] < now - self.history:
            queue.popleft()

    def add_utilization(self, bdf, now, percent):
        if (isinstance(percent, bool) or not isinstance(percent, (int, float))
                or not math.isfinite(percent) or not 0 <= percent <= 100):
            return
        queue = self.utilization.setdefault(bdf, deque())
        queue.append((float(now), float(percent)))
        while queue and queue[0][0] < now - self.history:
            queue.popleft()

    def membership_changed(self, bdf, now, worker=None, action=None):
        """A worker on `bdf` was spawned, warmed, began to drain, was interrupted or exited."""
        trial = self.trials.get(bdf)
        if trial is not None and worker == trial.worker and action in ('spawn', 'warm'):
            if action == 'warm' and trial.warm_at is None:
                trial.warm_at = float(now)
        elif trial is not None:
            own = worker == trial.worker
            self._finish(bdf, PowerVerdict(
                'inconclusive', bdf, trial.key, trial.worker, None, trial.before_w, None, trial.before_count,
                dict(reason='trial worker left before verdict' if own else 'other worker change during trial')),
                cap=trial.before_count + (0 if own else 1))
        self.since[bdf] = float(now)

    def job_tail(self, now):
        """No unassigned frames remain: open trials cannot be measured any more."""
        return [self._finish(bdf, PowerVerdict('inconclusive', bdf, trial.key, trial.worker, None, trial.before_w,
                                               None, trial.before_count,
                                               dict(reason='job tail reached during trial')), cap=None)
                for bdf, trial in list(self.trials.items())]

    # ----- admission queries --------------------------------------------------

    def trial_open(self, bdf):
        return bdf in self.trials

    def baseline(self, bdf, now):
        """Median power over the last window if it is clean (after settle), else None."""
        since = self.since.get(bdf)
        start = now - self.window
        if since is None or start < since + self.settle:
            return None
        return self._median(bdf, start, now)

    def may_add(self, bdf, live_count, now):
        if bdf in self.trials:
            return False
        if bdf in self.cap and live_count >= self.cap[bdf]:
            return False
        if live_count == 0:
            return True
        return self.baseline(bdf, now) is not None

    def start_trial(self, bdf, key, worker, before_count, now):
        before = self.baseline(bdf, now)
        if before is None or before <= 0 or before_count < 1 or bdf in self.trials:
            raise ValueError('power trial needs a clean before-window on a GPU with warm workers')
        self.trials[bdf] = PowerTrial(key, worker, before_count, before, float(now),
                                      self._mean_utilization(bdf, now - self.window, now))

    # ----- evaluation ---------------------------------------------------------

    def update(self, now):
        """Return the verdicts of trials whose after-window is complete."""
        out = []
        for bdf, trial in list(self.trials.items()):
            if trial.warm_at is None:
                continue
            start = trial.warm_at + self.settle
            end = start + self.window
            if now < end:
                continue
            after = self._median(bdf, start, end)
            after_util = self._mean_utilization(bdf, start, end)
            detail = dict(before_window=[trial.spawned - self.window, trial.spawned], after_window=[start, end],
                          threshold=self.threshold, window_seconds=self.window, settle_seconds=self.settle,
                          util_limit=self.util_limit, min_util_rise=self.min_util_rise)
            rise = after / trial.before_w - 1 if after is not None else None
            util_rise = (after_util - trial.before_util
                         if after_util is not None and trial.before_util is not None else None)
            room = trial.before_util is not None and trial.before_util < self.util_limit
            if room and (rise is not None or util_rise is not None):
                # Visible room: keep unless neither utilization nor power rose.
                neither = ((util_rise is None or util_rise < self.min_util_rise)
                           and (rise is None or rise < self.threshold))
                action, basis = ('retire' if neither else 'keep'), 'utilization'
            elif rise is not None:
                action, basis = ('keep' if rise >= self.threshold else 'retire'), 'power'
            else:
                verdict = PowerVerdict('inconclusive', bdf, trial.key, trial.worker, None, trial.before_w, None,
                                       trial.before_count, dict(detail, reason='too few power readings'),
                                       'power', trial.before_util, after_util)
                out.append(self._finish(bdf, verdict, cap=trial.before_count + 1))
                continue
            verdict = PowerVerdict(action, bdf, trial.key, trial.worker, rise, trial.before_w, after,
                                   trial.before_count, detail, basis, trial.before_util, after_util)
            out.append(self._finish(bdf, verdict, cap=None if action == 'keep' else trial.before_count))
        return out

    # ----- helpers ------------------------------------------------------------

    def _median(self, bdf, start, end):
        values = sorted(w for t, w in self.samples.get(bdf, ()) if start < t <= end)
        if len(values) < self.min_samples:
            return None
        mid = len(values) // 2
        return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2

    def _mean_utilization(self, bdf, start, end):
        values = [u for t, u in self.utilization.get(bdf, ()) if start < t <= end]
        return sum(values) / len(values) if len(values) >= self.min_samples else None

    def _finish(self, bdf, verdict, cap):
        self.trials.pop(bdf, None)
        if cap is not None:
            self.cap[bdf] = min(cap, self.cap.get(bdf, cap))
        self.verdicts.append(verdict)
        return verdict
