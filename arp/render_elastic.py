"""ARP admission decisions; no hardware or subprocess dependency."""
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
import re


# Counts are independent of device identity. The host checks exact BDFs
# against enabled HIP and OptiX devices in the configured eligibility policy.
DEFAULT_SCALE_UP_SECONDS = 5.
# A single slow or failed vendor probe blocks launches at once, but running
# workers are interrupted and the job stopped only after this long without
# usable telemetry or eligibility for a device that matters.
TELEMETRY_GRACE_SECONDS = 10.
BDF_PATTERN = re.compile(r'[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.0')


def parse_layout(value):
    layout = {}
    for item in value.split(','):
        bdf, sep, count = item.partition('=')
        if not sep or not BDF_PATTERN.fullmatch(bdf) or bdf in layout:
            raise ValueError('expected unique exact GPU BDF=count or BDF=auto entries')
        if count == 'auto':
            layout[bdf] = None
        elif count.isascii() and count.isdecimal() and int(count) > 0:
            layout[bdf] = int(count)
        else:
            raise ValueError('worker count must be a positive integer or auto')
    if not layout:
        raise ValueError('empty worker layout')
    return dict(sorted(layout.items()))


def hip_free_bytes(bdf, root=Path('/sys/bus/pci/devices')):
    """Fresh exact-device byte reading; never substitute an estimate on failure."""
    try:
        device = root / bdf
        if (device / 'vendor').read_text().strip() != '0x1002':
            return None
        total = int((device / 'mem_info_vram_total').read_text())
        used = int((device / 'mem_info_vram_used').read_text())
        if total > 0 and 0 <= used <= total:
            return total - used
    except (OSError, ValueError):
        pass
    return None


@dataclass(frozen=True)
class SlotState:
    warmed: bool
    idle: bool
    stopping: bool = False


@dataclass(frozen=True)
class Decision:
    start: str | None = None
    retire: tuple = ()
    interrupt: tuple = ()
    stop: str | None = None
    eligible_since: float | None = None
    decision_time: float | None = None


class WorkerAdmission:
    """Pure decisions using fresh *free* bytes, not total or process allocations.

    At most one startup globally until its first validated frame; the pending
    allocation is effectively serialized, never counted twice. Caller owns
    process lifecycle and must recheck immediately before spawn. No promise of
    protection against uncoordinated concurrent inference allocation spikes.
    """
    def __init__(self, layout, estimate, reserve, floors, up=DEFAULT_SCALE_UP_SECONDS, down=3., cooldown=30.,
                 calibration_groups=None, optional_devices=(), *, required=False):
        if (not layout or any(not isinstance(b, str) or not BDF_PATTERN.fullmatch(b) or
                              (n is not None and (type(n) is not int or n < 1))
                              for b, n in layout.items()) or
                type(estimate) is not int or estimate < 0 or
                type(reserve) is not int or reserve <= 0 or set(floors) != set(layout) or
                any(type(v) is not int or v <= 0 for v in floors.values()) or
                (calibration_groups is not None and
                 (not isinstance(calibration_groups, dict) or set(calibration_groups) != set(layout) or
                  any(not isinstance(v, str) or not v for v in calibration_groups.values()))) or
                not all(isfinite(x) and x >= 0 for x in (up, down, cooldown))):
            raise ValueError('invalid ARP admission configuration')
        self.layout = dict(layout)
        self.estimate, self.reserve, self.floors = estimate, reserve, dict(floors)
        self.up, self.down, self.cooldown = up, down, cooldown
        self.total_limit = (sum(layout.values()) if all(n is not None for n in layout.values())
                            else None)
        if required and self.total_limit is None:
            raise ValueError('required layout must use finite per-GPU counts')
        self.required = required
        self.progress_timeout = 300. + up
        self.good, self.bad, self.until = {}, {}, {}
        self.last = None
        self.optional_devices = frozenset(optional_devices)
        if not self.optional_devices <= self.layout.keys():
            raise ValueError('invalid optional device set')
        self.observed_peaks = {}
        # Mixed callers must group only demonstrably equivalent devices.
        self.calibration_groups = (dict(calibration_groups) if calibration_groups is not None
                                   else dict.fromkeys(layout, 'same-backend'))
        self.retry_after = {}
        self.await_release = set()
        self.telemetry_grace = TELEMETRY_GRACE_SECONDS
        # Optional render_power_gate.RoundAdmission: extra workers start in synchronized
        # rounds and stay only if they add measurable work.
        self.power_gate = None
        # Optional render_gpu_gate.StepSchedule (experiments): fixed per-GPU cadence.
        self.step_gate = None
        self.lost_since = {'telemetry': {}, 'eligibility': {}}

    def _outage(self, kind, devices, now):
        """Track continuous loss per device; True once any loss exceeds the grace."""
        since = self.lost_since[kind]
        for b in list(since):
            if b not in devices:
                del since[b]
        for b in devices:
            since.setdefault(b, now)
        return any(now - since[b] >= self.telemetry_grace for b in devices)

    def observe_peak(self, bdf, used):
        if bdf in self.layout and type(used) is int and used > 0:
            self.observed_peaks[bdf] = max(used, self.observed_peaks.get(bdf, 0))

    def required_bytes(self, bdf):
        # A hint is optional in elastic mode. Relearn for each fresh job;
        # share peaks only within an explicitly equivalent calibration group.
        group = self.calibration_groups[bdf]
        peak = max((value for device, value in self.observed_peaks.items()
                    if self.calibration_groups[device] == group), default=0)
        # The measured peak itself: the explicit reserve is the only safety margin.
        return max(self.estimate, peak)

    def reserve_for(self, bdf):
        """Free VRAM to keep on `bdf`: the global reserve or the device's own, if larger.

        One value governs a GPU: launches need the worker's peak plus this reserve,
        free VRAM below it retires one worker gently, below half of it workers are
        interrupted immediately.
        """
        return max(self.reserve, self.floors[bdf])

    def launch_floor(self, bdf):
        return self.required_bytes(bdf) + self.reserve_for(bdf)

    def can_warm(self, bdf, free):
        return type(free) is int and free >= self.launch_floor(bdf) and (
            self.required_bytes(bdf) > 0 or free > self.reserve_for(bdf))

    def can_start(self, bdf, free):
        return (bdf not in self.await_release and self.can_warm(bdf, free)
                and free >= self.retry_after.get(bdf, 0))

    def refused(self, key, now, failed_headroom):
        bdf = self.slot_device(key)
        self.released(key, now)
        self.await_release.add(bdf)
        # A failed attempt is not a new successful peak measurement. Require
        # materially increased headroom before retrying instead of cycling
        # through worker IDs at the same capacity.
        self.retry_after[bdf] = max(self.retry_after.get(bdf, 0),
                                    failed_headroom + self.reserve_for(bdf))

    def confirm_release(self, bdf):
        self.await_release.discard(bdf)

    def slot_device(self, key):
        """Validate an on-demand slot without preallocating a slot table."""
        bdf, sep, index = key.rpartition('#')
        if (not sep or bdf not in self.layout or not index.isascii() or
                not index.isdecimal() or int(index) < 1 or str(int(index)) != index):
            raise ValueError('unknown live worker slot')
        ceiling = self.layout[bdf]
        if ceiling is not None and int(index) > ceiling:
            raise ValueError('worker slot exceeds requested ceiling')
        return bdf

    def next_slot(self, bdf, keys):
        ceiling = self.layout[bdf]
        if ceiling is not None and len(keys) >= ceiling:
            return None
        occupied = set(keys)
        return next(f'{bdf}#{i}' for i in range(1, len(keys)+2)
                    if f'{bdf}#{i}' not in occupied)

    def full_layout_warmed(self, live):
        return (self.total_limit is not None and len(live) == self.total_limit and
                all(s.warmed and not s.stopping for s in live.values()))

    def released(self, key, now):
        bdf = self.slot_device(key)
        self.until[bdf] = now + self.cooldown
        self.good.pop(bdf, None)

    def decide(self, now, free, eligible, live, pending, scale_ready=True):
        if self.last is not None and (now < self.last or now - self.last > 5):
            self.good.clear()  # a sampling gap cannot prove stable headroom
        self.last = now
        by_device = {b: [] for b in self.layout}
        for key in live:
            by_device[self.slot_device(key)].append(key)
        # Missing or malformed telemetry is not capacity: it blocks launches at
        # once, and beyond the grace interrupts owned workers and stops the job.
        unavailable = {b for b in self.layout if type(free.get(b)) is not int or free[b] < 0}
        lost = {b for b in unavailable if b not in self.optional_devices or by_device[b]}
        if self._outage('telemetry', lost, now):
            return Decision(interrupt=tuple(live), stop='GPU memory telemetry unavailable')
        eligible = set(eligible) - unavailable
        free = {**free, **dict.fromkeys(unavailable, 0)}
        critical = tuple(k for b, keys in by_device.items() if b not in lost
                         if free[b] < self.reserve_for(b) // 2
                         for k in keys)
        if critical:
            for k in critical:
                b = self.slot_device(k)
                self.until[b] = now + self.cooldown
                self.good.pop(b, None)
            return Decision(interrupt=critical)
        ineligible = {b for b in self.layout if b not in unavailable and b not in eligible
                      and free[b] >= self.floors[b] and (b not in self.optional_devices or by_device[b])}
        if self._outage('eligibility', ineligible, now):
            return Decision(interrupt=tuple(live), stop='GPU vendor eligibility unavailable')
        retire = []
        for b, keys in by_device.items():
            if b in lost:
                self.good.pop(b, None)
                continue
            # The first render may allocate the entire scene. Before its first
            # lease, retain the full estimate; never credit unverified startup
            # allocations or changes in another workload's memory usage.
            waiting = [k for k in keys if not live[k].warmed and live[k].idle and not live[k].stopping]
            if waiting and not self.can_warm(b, free[b]):
                self.good.pop(b, None)
                self.until[b] = now + self.cooldown
                return Decision(retire=tuple(waiting))
            if free[b] < self.reserve_for(b):
                self.good.pop(b, None)
                self.bad.setdefault(b, now)
                if now - self.bad[b] >= self.down and keys and not any(live[k].stopping for k in keys):
                    # Idle first, then not-yet-warmed, then highest slot number.
                    victim = min(keys, key=lambda k: (not live[k].idle, live[k].warmed, -int(k.rsplit('#', 1)[1])))
                    retire.append(victim)
                    self.until[b] = now + self.cooldown
                    self.bad[b] = now
            else:
                self.bad.pop(b, None)
            if b in eligible and self.can_start(b, free[b]) and now >= self.until.get(b, 0):
                self.good.setdefault(b, now)
            else:
                self.good.pop(b, None)
        if retire:
            return Decision(retire=tuple(retire))
        if lost or ineligible:
            self.good.clear()
            return Decision()
        # Per GPU: a GPU below its reserve, or with a worker still starting or stopping,
        # gets no new worker; other GPUs are unaffected (VRAM is per GPU). Exact
        # layouts keep the global one-start-at-a-time ramp.
        blocked = {b for b, keys in by_device.items()
                   if keys and (free[b] < self.reserve_for(b)
                                or any(not live[k].warmed or live[k].stopping for k in keys))}
        if self.required and blocked:
            self.good.clear()
            return Decision()
        for b in blocked:
            self.good.pop(b, None)
        if not pending:
            return Decision()
        if not scale_ready:
            self.good.clear()
            return Decision()
        missing = {b: self.next_slot(b, keys) for b, keys in by_device.items()}
        missing = {b: k for b, k in missing.items() if k is not None}
        if not missing:
            return Decision()
        feasible = [b for b in missing if b in eligible and b not in blocked and self.can_start(b, free[b])]
        if not feasible and not live:
            return Decision(stop=('no GPU worker fits with required VRAM reserve' if self.optional_devices
                                  else 'no HIP worker fits with required VRAM reserve'))
        if self.power_gate is not None and not self.required:
            # The first worker on a GPU is not gated; another one only after a clean
            # power before-window, outside an open trial and below the GPU's cap.
            feasible = [b for b in feasible if self.power_gate.may_add(b, len(by_device[b]), now)]
        if self.step_gate is not None and not self.required:
            feasible = [b for b in feasible if not by_device[b] or self.step_gate.allows(b, now)]
        # Avoid starting another persistent process for only a few tail frames,
        # unless an explicit exact constraint still needs startup frames.
        if not self.required and live and pending < 2 * (len(live) + 1):
            return Decision()
        feasible = [b for b in feasible if b in self.good and now - self.good[b] >= self.up]
        if not feasible:
            return Decision()
        # For an uncalibrated job, probe the device with the most free VRAM.
        if not self.required_bytes(feasible[0]):
            bdf = min(feasible, key=lambda b: (-free[b], b))
        else:
            bdf = min(feasible, key=lambda b: (len(by_device[b]), b))
        key = missing[bdf]
        # Reset stability on that GPU after a launch; other GPUs keep theirs.
        eligible_since = self.good.get(bdf)
        self.good.pop(bdf, None)
        return Decision(start=key, eligible_since=eligible_since, decision_time=now)

    def dispatch_allowed(self, key, live):
        """Exact constraints ramp serially with one counted warmup frame per slot."""
        return not self.required or not live[key].warmed or self.full_layout_warmed(live)
