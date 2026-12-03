"""Marginal-gain admission: keep an extra worker on a GPU only if it adds throughput.

Pure decision logic; no hardware, subprocess or file access. The supervisor feeds
validated frame completions (worker-side finish times) and membership changes,
all in CLOCK_MONOTONIC seconds, the clock admission decisions use.

Method, per trial (an extra worker on a GPU that already has warm workers):

* **Rates from finish times, not counts.** For each worker, the intervals between
  its consecutive finishes (batch gaps included) give its rate, 1 / mean interval.
  A GPU's rate is the sum of its workers' rates. Frame counts in short windows are
  dominated by discretisation; intervals between exact finish times are not.
* **Relative throughput.** ARP hands frames out in ascending order to whichever
  worker is idle, so all GPUs render neighbouring frames at the same time and
  scene-cost changes hit them alike. The trial GPU is measured relative to the
  other GPUs: r = rate(trial GPU) / rate(other GPUs), so frame cost cancels.
  Without other active GPUs it falls back to the trial GPU's absolute rate.
* **Noise from the data itself.** Each worker's rate has a relative standard error
  of sd(intervals) / sqrt(count) / mean interval. Errors are combined per GPU, for
  the ratio and for the gain, so the uncertainty reflects this job's actual
  frame-to-frame variation and does not depend on batch phase.
* **Clean windows.** Baseline: from the last membership change anywhere up to the
  trial launch. After-window: from the trial worker's settle frames onwards. Any
  other membership change, or the job tail, ends the trial as inconclusive.
* **Sequential decision.** gain = r_after / r_before - 1 with uncertainty s.
  Keep if gain - 2s >= min_gain; retire if gain + 2s < min_gain. Otherwise keep
  measuring until the after-window reaches `max_window_factor` times the minimum
  frames, then decide 'inconclusive' (keep the worker, add no further workers on
  that GPU). Retire and inconclusive cap the GPU at its current useful count.

No constants are learned from earlier runs; `min_gain` and the window sizes are
explicit policy settings.
"""
from dataclasses import dataclass, field


@dataclass
class Trial:
    bdf: str
    key: str
    worker: str
    launched: float
    baseline: tuple            # (start, end)
    before_count: int          # workers on the GPU before the trial
    settled_at: float | None = None
    settle_seen: int = 0


@dataclass
class Verdict:
    action: str                # 'keep', 'retire' or 'inconclusive'
    bdf: str
    key: str
    worker: str
    method: str                # 'relative', 'absolute' or 'none'
    gain: float | None
    noise: float | None        # one standard error of the gain
    detail: dict = field(default_factory=dict)


class MarginalGain:
    def __init__(self, min_gain=.10, window_frames=8, settle_frames=2, max_window_factor=6,
                 min_worker_frames=3):
        if (not 0 < min_gain < 10 or window_frames < 2 or settle_frames < 1 or max_window_factor < 1
                or min_worker_frames < 3):
            raise ValueError('invalid marginal-gain configuration')
        self.min_gain, self.window_frames, self.settle_frames = min_gain, window_frames, settle_frames
        self.max_window_factor, self.min_worker_frames = max_window_factor, min_worker_frames
        self.completions = []      # (time, bdf, worker)
        self.stable_since = None   # time of the last membership change
        self.trial = None
        self.cap = {}              # bdf -> maximum useful workers for this job
        self.verdicts = []

    # ----- inputs -------------------------------------------------------------

    def completion(self, t, bdf, worker):
        self.completions.append((float(t), bdf, worker))
        if self.trial and worker == self.trial.worker and self.trial.settled_at is None:
            self.trial.settle_seen += 1
            if self.trial.settle_seen >= self.settle_frames:
                self.trial.settled_at = float(t)

    def membership_changed(self, now, worker=None):
        """A worker started, warmed, stopped or exited (not the trial worker's own launch)."""
        if self.trial is not None:
            reason = ('trial worker left before verdict' if worker == self.trial.worker
                      else 'membership changed during trial')
            self._finish(Verdict('inconclusive', self.trial.bdf, self.trial.key, self.trial.worker,
                                 'none', None, None, dict(reason=reason)))
        self.stable_since = float(now)

    def job_tail(self, now):
        """No unassigned frames remain: workers start to idle, rates stop being comparable."""
        if self.trial is not None:
            self._finish(Verdict('inconclusive', self.trial.bdf, self.trial.key, self.trial.worker,
                                 'none', None, None, dict(reason='job tail reached during trial')))

    # ----- admission queries --------------------------------------------------

    @property
    def trial_open(self):
        return self.trial is not None

    def trial_frames(self):
        """Unassigned frames a trial needs so that it can finish before the job tail."""
        return 2 * self.max_window_factor * self.window_frames

    def may_add(self, bdf, live_count, now, pending=None):
        """Whether another worker may be launched on `bdf` now."""
        if self.trial is not None:
            return False
        if bdf in self.cap and live_count >= self.cap[bdf]:
            return False
        if live_count == 0:
            return True
        if pending is not None and pending < self.trial_frames():
            return False   # too few frames left to measure the extra worker
        return self._baseline(bdf, now) is not None

    def start_trial(self, bdf, key, worker, before_count, now):
        baseline = self._baseline(bdf, now)
        if baseline is None or before_count < 1:
            raise ValueError('trial needs warm workers and a clean baseline')
        self.trial = Trial(bdf, key, worker, float(now), baseline, before_count)

    # ----- evaluation ---------------------------------------------------------

    def update(self, now):
        """Return a Verdict once the open trial is conclusive (or exhausted), else None."""
        t = self.trial
        if t is None or t.settled_at is None:
            return None
        after = (t.settled_at, float(now))
        before = self._measure(t.bdf, *t.baseline)
        current = self._measure(t.bdf, *after)
        if before is None or current is None:
            return self._exhausted(t, after)
        relative = before['ratio'] is not None and current['ratio'] is not None
        key = 'ratio' if relative else 'gpu'
        gain = current[key] / before[key] - 1
        sigma = (1 + gain) * (before[key + '_error'] ** 2 + current[key + '_error'] ** 2) ** .5
        method = 'relative' if relative else 'absolute'
        detail = dict(baseline=dict(start=t.baseline[0], end=t.baseline[1], **self._summary(before)),
                      after=dict(start=after[0], end=after[1], **self._summary(current)),
                      workers_before=t.before_count, min_gain=self.min_gain)
        if gain - 2 * sigma >= self.min_gain:
            return self._finish(Verdict('keep', t.bdf, t.key, t.worker, method, gain, sigma, detail))
        if gain + 2 * sigma < self.min_gain:
            return self._finish(Verdict('retire', t.bdf, t.key, t.worker, method, gain, sigma, detail))
        return self._exhausted(t, after, gain, detail, sigma, method)

    # ----- helpers ------------------------------------------------------------

    def _exhausted(self, t, after, gain=None, detail=None, sigma=None, method='none'):
        """Keep measuring, unless the after-window is already at its maximum."""
        frames = sum(1 for time_, b, _ in self.completions if after[0] < time_ <= after[1] and b == t.bdf)
        if frames < self.max_window_factor * self.window_frames:
            return None
        detail = dict(detail or {}, reason='not conclusive within the maximum window')
        return self._finish(Verdict('inconclusive', t.bdf, t.key, t.worker, method, gain, sigma, detail))

    def _finish(self, verdict):
        t = self.trial
        self.trial = None
        if verdict.action == 'retire':
            self.cap[verdict.bdf] = t.before_count
        elif verdict.action == 'inconclusive':
            self.cap[verdict.bdf] = t.before_count + 1
        self.verdicts.append(verdict)
        return verdict

    def _worker_rates(self, start, end):
        """worker -> (bdf, frames, rate, relative standard error) within the window."""
        times = {}
        for time_, bdf, worker in self.completions:
            if start < time_ <= end:
                times.setdefault((worker, bdf), []).append(time_)
        rates = {}
        for (worker, bdf), ts in times.items():
            ts.sort()
            intervals = [b - a for a, b in zip(ts, ts[1:])]
            if len(ts) < self.min_worker_frames or sum(intervals) <= 0:
                rates[worker] = (bdf, len(ts), None, None)
                continue
            mean = sum(intervals) / len(intervals)
            var = sum((x - mean) ** 2 for x in intervals) / (len(intervals) - 1)
            rates[worker] = (bdf, len(ts), 1 / mean, (var / len(intervals)) ** .5 / mean)
        return rates

    @staticmethod
    def _combine(parts):
        """Sum of rates and its relative standard error from (rate, relative error) parts."""
        total = sum(r for r, _ in parts)
        if not total:
            return None, None
        return total, sum((r * e) ** 2 for r, e in parts) ** .5 / total

    def _measure(self, bdf, start, end):
        """Rates and relative errors for the trial GPU and the other GPUs, or None."""
        rates = self._worker_rates(start, end)
        mine = [(r, e) for b, n, r, e in rates.values() if b == bdf]
        others = [(r, e) for b, n, r, e in rates.values() if b != bdf]
        frames_gpu = sum(n for b, n, r, e in rates.values() if b == bdf)
        frames_others = sum(n for b, n, r, e in rates.values() if b != bdf)
        # Every worker active in the window must be measurable, or a share would be missing.
        if not mine or frames_gpu < self.window_frames or any(r is None for r, _ in mine):
            return None
        gpu, gpu_error = self._combine(mine)
        other, other_error = None, None
        if others and frames_others >= self.window_frames and all(r is not None for r, _ in others):
            other, other_error = self._combine(others)
        return dict(gpu=gpu, gpu_error=gpu_error, others=other, frames_gpu=frames_gpu,
                    frames_others=frames_others, ratio=gpu / other if other else None,
                    ratio_error=(gpu_error ** 2 + other_error ** 2) ** .5 if other else None)

    @staticmethod
    def _summary(m):
        return dict(frames_gpu=m['frames_gpu'], frames_others=m['frames_others'], rate_gpu=m['gpu'],
                    rate_others=m['others'])

    def _baseline(self, bdf, now):
        if self.stable_since is None:
            return None
        start, end = self.stable_since, float(now)
        return (start, end) if self._measure(bdf, start, end) is not None else None
