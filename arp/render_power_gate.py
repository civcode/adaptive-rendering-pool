"""Round-based worker admission: grow all GPUs in step, keep workers that add work.

Pure decision logic; the supervisor feeds per-GPU power and utilization readings,
validated frame completions and worker changes, all in CLOCK_MONOTONIC seconds.

Why rounds (report 0018): GPUs share the host CPU. A worker starting on one GPU
loads its scene and depresses the readings of the others, so per-GPU trials at
different times measured identical GPUs under different conditions and ended with
different worker counts. In a round, every GPU still growing starts one worker at
the same time and all are measured over the same window, so identical GPUs see
identical conditions and host contention is part of what is measured.

A round:

1. **Before.** Once nothing has changed on any GPU for `settle + window` seconds,
   the last `window` seconds are every GPU's before-window.
2. **Start.** Each candidate GPU (the supervisor's list: warm workers, below its
   ceiling, VRAM and RAM permitting, not capped) may start one worker. GPUs that
   cannot start within `start_timeout` simply sit this round out.
3. **After.** From `settle` seconds after the last new worker's first frame, a
   `window` of the same length.
4. **Per-GPU decision with the most precise signal.** Three measurements, each with
   an uncertainty from its own window (spread of `blocks` sub-window values):
   the GPU's frame rate (relative rise, `threshold`), its median power (relative
   rise, `threshold`) and its mean utilization (rise in points, `min_util_rise`;
   only while the before-window is below `util_limit`, because a busy GPU cannot
   show more). The signal with the smallest uncertainty relative to its threshold
   decides: keep if its rise reaches the threshold, otherwise retire and cap.
   Light scenes: many frames, so the frame rate is precise. Heavy scenes: few
   frames, steady power (reports 0016-0018).
5. **Total check.** If the pool's total frame rate rose by less than
   `total_fraction` of the kept GPUs' own gains, the others lost what they gained
   (shared host): every worker of the round is retired and all GPUs stop growing.

Any other worker change during a round voids it (workers stay, nothing is capped).
Nothing is carried over from earlier jobs; no rated or maximum values are used.
"""
from collections import deque
from dataclasses import dataclass, field
import math


@dataclass
class RoundVerdict:
    action: str                # 'keep', 'retire' or 'inconclusive'
    bdf: str
    key: str
    worker: str
    workers_before: int
    signal: str | None         # deciding signal: 'fps', 'power' or 'utilization'
    rise: float | None         # of the deciding signal (relative, or points for utilization)
    detail: dict = field(default_factory=dict)


class RoundAdmission:
    def __init__(self, threshold=.04, window=20., settle=5., min_samples=10, history=600.,
                 util_limit=90., min_util_rise=2., blocks=5, start_timeout=20., total_fraction=.5,
                 min_frames=10):
        if (not math.isfinite(threshold) or not 0 < threshold < 10 or not math.isfinite(window) or window <= 0
                or not math.isfinite(settle) or settle < 0 or min_samples < 1 or history < 2 * window + settle
                or not math.isfinite(util_limit) or not 0 <= util_limit <= 100
                or not math.isfinite(min_util_rise) or not 0 < min_util_rise <= 100
                or blocks < 2 or start_timeout <= 0 or not 0 <= total_fraction <= 1 or min_frames < 1):
            raise ValueError('invalid round admission configuration')
        self.threshold, self.window, self.settle = float(threshold), float(window), float(settle)
        self.util_limit, self.min_util_rise = float(util_limit), float(min_util_rise)
        self.min_samples, self.history, self.blocks = int(min_samples), float(history), int(blocks)
        self.start_timeout, self.total_fraction, self.min_frames = float(start_timeout), total_fraction, min_frames
        self.power, self.utilization, self.frames = {}, {}, {}   # bdf -> deque of (time[, value])
        self.since = None          # last worker change on any GPU
        self.cap = {}              # bdf -> maximum workers for the rest of the job
        self.round = None
        self.rounds = []           # summaries of completed or voided rounds
        self.verdicts = []
        self.stopped = False       # total check failed: no GPU grows any more
        self.seed = {}             # bdf -> workers started without a round (job profile)

    # ----- inputs -------------------------------------------------------------

    def _push(self, store, bdf, item, now):
        queue = store.setdefault(bdf, deque())
        queue.append(item)
        while queue and queue[0][0] < now - self.history:
            queue.popleft()

    def add(self, bdf, now, watts):
        if _valid(watts) and watts >= 0:
            self._push(self.power, bdf, (float(now), float(watts)), now)

    def add_utilization(self, bdf, now, percent):
        if _valid(percent) and 0 <= percent <= 100:
            self._push(self.utilization, bdf, (float(now), float(percent)), now)

    def completion(self, bdf, t):
        if _valid(t):
            self._push(self.frames, bdf, (float(t),), t)

    def membership_changed(self, bdf, now, worker=None, action=None):
        r = self.round
        own = r is not None and any(w == worker for _, w, _ in r['workers'].values())
        if own and action == 'spawn':
            pass
        elif own and action == 'warm':
            for b, (key, w, warm) in r['workers'].items():
                if w == worker and warm is None:
                    r['workers'][b] = (key, w, float(now))
        elif r is not None:
            self._void(now, 'worker change during round')
        self.since = float(now)

    def job_tail(self, now):
        """No unassigned frames remain: an open round cannot be measured any more."""
        if self.round is None:
            return []
        return self._void(now, 'job tail reached during round')

    # ----- admission queries --------------------------------------------------

    @property
    def round_open(self):
        return self.round is not None

    def seeding(self, bdf, live_count):
        """Below the GPU's seed (1, or a job profile's layout): start without a round."""
        return live_count < max(1, self.seed.get(bdf, 1))

    def may_add(self, bdf, live_count, now):
        if self.seeding(bdf, live_count):
            return True                # the first (or seeded) workers on a GPU are never gated
        r = self.round
        return (r is not None and r['phase'] == 'starting' and bdf in r['pending']
                and not (bdf in self.cap and live_count >= self.cap[bdf]))

    def started(self, bdf, key, worker, now):
        r = self.round
        if r is None or r['phase'] != 'starting' or bdf not in r['pending']:
            raise ValueError('no open round slot for this GPU')
        r['pending'].discard(bdf)
        r['workers'][bdf] = (key, worker, None)
        if not r['pending']:
            r['phase'] = 'measuring'

    def capped(self, bdf, live_count):
        return self.stopped or (bdf in self.cap and live_count >= self.cap[bdf])

    # ----- evaluation ---------------------------------------------------------

    def update(self, now, candidates, counts):
        """Open, advance or evaluate the round. `candidates`: GPUs that could start a
        worker now; `counts`: live workers per GPU. Returns new verdicts."""
        r = self.round
        if r is None:
            ready = (self.since is not None and now - self.window >= self.since + self.settle)
            growing = {b for b in candidates if not self.capped(b, counts.get(b, 0))}
            if ready and growing and not self.stopped:
                start = now - self.window
                self.round = dict(opened=float(now), phase='starting', pending=set(growing), workers={},
                                  candidates=sorted(growing), counts=dict(counts),
                                  before={b: self._measure(b, start, now) for b in counts if counts[b]},
                                  before_window=[start, float(now)])
            return []
        if r['phase'] == 'starting' and now - r['opened'] >= self.start_timeout:
            r['pending'].clear()
            r['phase'] = 'measuring'
        if r['phase'] != 'measuring':
            return []
        if not r['workers']:
            self.round = None
            self.rounds.append(dict(opened=r['opened'], outcome='no worker could start',
                                    candidates=r['candidates']))
            return []
        warms = [warm for _, _, warm in r['workers'].values()]
        if any(w is None for w in warms):
            return []
        start = max(warms) + self.settle
        end = start + self.window
        if now < end:
            return []
        return self._evaluate(r, start, end)

    # ----- helpers ------------------------------------------------------------

    def _evaluate(self, r, start, end):
        out, kept_gain = [], 0.
        after_all = {b: self._measure(b, start, end) for b in r['before']}
        for bdf, (key, worker, _) in sorted(r['workers'].items()):
            before, after = r['before'].get(bdf), after_all.get(bdf)
            signals = self._signals(before, after)
            detail = dict(before_window=r['before_window'], after_window=[start, end], signals=signals,
                          threshold=self.threshold, min_util_rise=self.min_util_rise, util_limit=self.util_limit)
            if not signals:
                out.append(self._finish(RoundVerdict('inconclusive', bdf, key, worker, r['counts'][bdf], None, None,
                                                     dict(detail, reason='no usable signal')),
                                        cap=r['counts'][bdf] + 1))
                continue
            name, s = min(signals.items(), key=lambda item: item[1]['score'])
            keep = s['rise'] >= s['threshold']
            if keep and before['fps'] is not None and after['fps'] is not None:
                kept_gain += after['fps'] - before['fps']
            out.append(self._finish(RoundVerdict('keep' if keep else 'retire', bdf, key, worker, r['counts'][bdf],
                                                 name, s['rise'], detail),
                                    cap=None if keep else r['counts'][bdf]))
        total_before = sum(m['fps'] or 0 for m in r['before'].values())
        total_after = sum(m['fps'] or 0 for m in after_all.values())
        total = dict(before_fps=total_before, after_fps=total_after, kept_gain_fps=kept_gain,
                     required_fraction=self.total_fraction)
        if kept_gain > 0 and total_after - total_before < self.total_fraction * kept_gain:
            # The kept GPUs gained, but the pool did not: contention elsewhere ate it.
            self.stopped = True
            total['outcome'] = 'total throughput did not rise: round retired, growth stopped'
            for v in out:
                if v.action == 'keep':
                    v.action = 'retire'
                    v.detail['reason'] = 'total throughput did not rise'
                    self.cap[v.bdf] = v.workers_before
        else:
            total['outcome'] = 'ok'
        self.rounds.append(dict(opened=r['opened'], candidates=r['candidates'], total=total,
                                verdicts=[(v.bdf, v.action, v.signal) for v in out]))
        for v in out:
            v.detail['total'] = total
        self.round = None
        return out

    def _signals(self, before, after):
        if before is None or after is None:
            return {}
        signals = {}
        floor = .1
        for name in ('fps', 'power'):
            b, a = before[name], after[name]
            sb, sa = before[name + '_error'], after[name + '_error']
            if b and a is not None and sb is not None and sa is not None:
                rise = a / b - 1
                sigma = (1 + rise) * math.hypot(sb, sa)
                signals[name] = dict(before=b, after=a, rise=rise, sigma=sigma, threshold=self.threshold,
                                     score=max(sigma, floor * self.threshold) / self.threshold)
        b, a = before['util'], after['util']
        if (b is not None and a is not None and b < self.util_limit
                and before['util_error'] is not None and after['util_error'] is not None):
            sigma = math.hypot(before['util_error'], after['util_error'])
            signals['utilization'] = dict(before=b, after=a, rise=a - b, sigma=sigma, threshold=self.min_util_rise,
                                          score=max(sigma, floor * self.min_util_rise) / self.min_util_rise)
        return signals

    def _measure(self, bdf, start, end):
        """Window values and their relative (fps, power) or absolute (util) standard errors."""
        width = (end - start) / self.blocks
        edges = [start + i * width for i in range(self.blocks + 1)]
        frames = [t for (t,) in self.frames.get(bdf, ()) if start < t <= end]
        power = [(t, w) for t, w in self.power.get(bdf, ()) if start < t <= end]
        util = [(t, u) for t, u in self.utilization.get(bdf, ()) if start < t <= end]
        out = dict(fps=None, fps_error=None, power=None, power_error=None, util=None, util_error=None,
                   frames=len(frames), power_samples=len(power), util_samples=len(util))
        if len(frames) >= self.min_frames:
            fps = len(frames) / (end - start)
            per_block = [sum(1 for t in frames if lo < t <= hi) / width for lo, hi in zip(edges, edges[1:])]
            out['fps'], out['fps_error'] = fps, _stderr(per_block) / fps
        if len(power) >= self.min_samples:
            med = _median([w for _, w in power])
            blocks = [_median(v) for v in _split(power, edges) if v]
            if med > 0 and len(blocks) >= 2:
                out['power'], out['power_error'] = med, _stderr(blocks) / med
        if len(util) >= self.min_samples:
            blocks = [sum(v) / len(v) for v in _split(util, edges) if v]
            if len(blocks) >= 2:
                out['util'], out['util_error'] = sum(u for _, u in util) / len(util), _stderr(blocks)
        return out

    def _void(self, now, reason):
        r, self.round = self.round, None
        out = []
        for bdf, (key, worker, _) in sorted(r['workers'].items()):
            out.append(self._finish(RoundVerdict('inconclusive', bdf, key, worker, r['counts'].get(bdf, 0),
                                                 None, None, dict(reason=reason)), cap=None))
        self.rounds.append(dict(opened=r['opened'], candidates=r['candidates'], outcome=reason))
        return out

    def _finish(self, verdict, cap):
        if cap is not None:
            self.cap[verdict.bdf] = min(cap, self.cap.get(verdict.bdf, cap))
        self.verdicts.append(verdict)
        return verdict


def _valid(x):
    return not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(x)


def _median(values):
    values = sorted(values)
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2


def _stderr(values):
    n = len(values)
    mean = sum(values) / n
    return (sum((v - mean) ** 2 for v in values) / (n - 1)) ** .5 / n ** .5


def _split(samples, edges):
    return [[v for t, v in samples if lo < t <= hi] for lo, hi in zip(edges, edges[1:])]
