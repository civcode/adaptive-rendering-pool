"""Adaptive CPU grants, frame leases and immutable render artifacts.

No bpy or hardware dependency; the supervisor injects observations.
"""
import hashlib
import json
import math
import os
import time
from pathlib import Path


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def atomic_json(path, value):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, sort_keys=True, indent=1) + '\n')
    os.replace(tmp, path)


def fingerprint(scene, settings, assets):
    """Explicit, immutable inputs. External dependency discovery is caller-owned."""
    paths = sorted({str(Path(p).resolve()) for p in [scene, *assets]})
    payload = dict(settings=settings, files=[dict(path=p, sha256=digest(p)) for p in paths])
    payload['id'] = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return payload


def capacity_floor(device, estimate_bytes, minimum):
    """User threshold is separate from the measured scene-size estimate."""
    return max(device.min_free_mib, minimum,
               math.ceil(estimate_bytes / (10**6 if device.vendor == 'amd' else 2**20)))


class Ledger:
    """Single-claim frame leases; only validated completions become authoritative."""
    def __init__(self, frames, completed=None, retries=2):
        self.frames = set(frames)
        self.done = dict(completed or {})
        if not self.frames or not self.done.keys() <= self.frames or retries < 0:
            raise ValueError('invalid ledger')
        self.leases = {}
        self.grants = {}
        self.rates = {}
        self.failures = {}
        self.exhausted = set()
        self.retries = retries

    @property
    def pending(self):
        leased = set().union(*self.leases.values()) if self.leases else set()
        return sorted(self.frames - self.done.keys() - leased - self.exhausted)

    def claim(self, worker, desired, active, cap=4, target_seconds=2.0):
        """Grant threads and a bounded batch. Existing grants are never revoked mid-frame."""
        if worker in self.leases:
            raise ValueError('worker already has a lease')
        pending = self.pending
        if not pending:
            return [], 0
        # Thread limits are not reservations of logical CPUs. No aggregate cap.
        threads = int(desired)
        if threads < 1:
            return [], 0
        rate = self.rates.get(worker)
        count = min(cap, max(1, int(target_seconds * rate)) if rate else 1,
                    max(1, math.ceil(len(pending) / max(1, active * 2))))
        batch = pending[:count]
        self.leases[worker] = set(batch)
        self.grants[worker] = threads
        return batch, threads

    def complete(self, worker, record):
        frame = int(record['frame_id'])
        if frame not in self.leases.get(worker, set()) or frame in self.done:
            raise ValueError('completion without unique active lease')
        self.leases[worker].remove(frame)
        self.done[frame] = record
        seconds = float(record.get('seconds', 0))
        if seconds > 0:
            rate = 1 / seconds
            self.rates[worker] = .7 * self.rates.get(worker, rate) + .3 * rate

    def release(self, worker, failed=False):
        remaining = self.leases.pop(worker, set())
        self.grants.pop(worker, None)
        if failed:
            for frame in remaining:
                self.failures[frame] = self.failures.get(frame, 0) + 1
                if self.failures[frame] > self.retries:
                    self.exhausted.add(frame)
        return sorted(remaining)


class AdaptiveBudget:
    """Feedback controller targeting measured CPU utilization, not thread totals.

    Per-worker cap is bounded by Blender's reported property maximum and an
    optional explicit override, not the sum of all worker thread limits. Actual CPU demand includes external load.
    Cap changes apply to future frame leases. The CPU renderer may be held idle
    under pressure. No OS/system configuration changes.
    """
    def __init__(self, capacity, target=.90, max_worker_threads=None, headroom=1.5):
        if capacity < 1 or not 0 < target <= 1:
            raise ValueError('invalid CPU capacity or target')
        self.capacity = capacity
        self.target = target
        self.maximum = max_worker_threads if max_worker_threads is not None else (2**31 - 1)
        if self.maximum < 1:
            raise ValueError('invalid per-worker guard')
        self.headroom = headroom
        self.caps = {}
        self.limits = {}
        self.reason = 'initial probe; actual load not yet measured'

    def limit(self, key):
        return min(self.maximum, self.limits.get(key, self.maximum))

    def register_limit(self, key, hard_max):
        if int(hard_max) < 1:
            raise ValueError('invalid Blender thread limit')
        self.limits[key] = int(hard_max)
        if key in self.caps:
            self.caps[key] = min(self.caps[key], self.limit(key))

    def initialize(self, keys):
        keys = sorted(keys)
        seed = max(1, min(self.maximum, math.ceil(self.capacity / max(1, len(keys)))))
        # Preserve learned caps on membership changes.
        self.caps = {k: min(self.limit(k), self.caps.get(k, seed)) for k in keys}
        return dict(self.caps)

    def update(self, demand, host_busy, host_capacity, gpu_busy=None, peaks=None):
        keys = list(self.caps)
        if not keys:
            return {}
        if any(k not in demand for k in keys):
            self.reason = 'insufficient worker observations; keep grants'
            return dict(self.caps)
        if any(not math.isfinite(float(demand[k])) or demand[k] < 0 for k in keys):
            raise ValueError('invalid CPU demand')
        if not (math.isfinite(host_busy) and 0 <= host_busy <= host_capacity and host_capacity > 0):
            raise ValueError('invalid host CPU observation')
        utilization = host_busy / host_capacity
        external = max(0., host_busy - sum(demand.values()))
        low, high = self.target - .03, min(1., self.target + .03)
        caps = dict(self.caps)
        for k in keys:
            if k == 'cpu':
                continue
            old = max(1, caps[k])
            peak = max(demand[k], (peaks or {}).get(k, demand[k]))
            need = max(1, math.ceil(peak + self.headroom))
            busy = (gpu_busy or {}).get(k)
            # If host processing saturates the cap while the GPU has headroom,
            # probe more host concurrency. Avoid taking capacity from inference.
            if peak >= .8 * old and (busy is None or busy < 90) and (
                    utilization < high or caps.get('cpu', 0) > 1):
                need = max(need, old + 2)
            elif utilization > high and peak < .65 * old:
                need = min(need, old - 1)
            caps[k] = min(self.limit(k), max(1, old + max(-2, min(2, need - old))))
        if 'cpu' in caps:
            old = caps['cpu']
            if external >= self.target * host_capacity:
                caps['cpu'] = 0
            elif utilization > high:
                # The CPU-only worker is the elastic load. Let GPU hosts run.
                caps['cpu'] = max(0, old - max(1, math.ceil((utilization - self.target) * host_capacity)))
            elif utilization < low:
                caps['cpu'] = min(self.limit('cpu'), old + max(1, min(4, math.ceil((self.target - utilization) * host_capacity))))
            elif old == 0 and external < (self.target - .05) * host_capacity:
                caps['cpu'] = 1
        self.caps = caps
        self.reason = 'host %.1f%% / target %.1f%%; external %.2f busy cores' % (
            100 * utilization, 100 * self.target, external)
        return dict(caps)


class CpuSampler:
    """Linux /proc sampling; no privileged changes or process signals."""
    def __init__(self, cpus=None):
        self.cpus = set(cpus if cpus is not None else os.sched_getaffinity(0))
        self.hz = os.sysconf('SC_CLK_TCK')
        self.previous = None

    def sample(self, pids):
        totals = [0, 0]
        for line in Path('/proc/stat').read_text().splitlines():
            fields = line.split()
            if not fields or not fields[0].startswith('cpu') or not fields[0][3:].isdigit():
                continue
            if int(fields[0][3:]) not in self.cpus:
                continue
            v = list(map(int, fields[1:9]))
            totals[0] += sum(v)
            totals[1] += v[3] + v[4]
        process = {}
        for key, pid in pids.items():
            try:
                fields = Path('/proc/%d/stat' % pid).read_text().rsplit(')', 1)[1].split()
                process[key] = (pid, int(fields[11]) + int(fields[12]))
            except (OSError, ValueError, IndexError):
                continue
        now = time.monotonic()
        old = self.previous
        self.previous = (now, totals, process)
        if old is None:
            return None
        dt = now - old[0]
        ticks = totals[0] - old[1][0]
        if dt <= 0 or ticks <= 0:
            return None
        host = len(self.cpus) * (1 - (totals[1] - old[1][1]) / ticks)
        demand = {k: max(0., (v[1] - old[2][k][1]) / self.hz / dt)
                  for k, v in process.items() if k in old[2] and old[2][k][0] == v[0]}
        return dict(host_busy=max(0., min(len(self.cpus), host)), demand=demand,
                    capacity=len(self.cpus), seconds=dt)


def png_verify(path, width, height, expected_sha=None):
    """Fully decode PNG via Pillow in the host environment; fail closed."""
    from PIL import Image
    path = Path(path)
    with Image.open(path) as im:
        if im.format != 'PNG' or im.size != (width, height):
            raise ValueError('wrong image format or dimensions: %s' % path)
        im.verify()
    with Image.open(path) as im:
        im.load()
    value = digest(path)
    if expected_sha is not None and value != expected_sha:
        raise ValueError('image checksum mismatch: %s' % path)
    return value


def validate_record(record, root, identity, width, height):
    if record.get('identity') != identity:
        raise ValueError('incompatible frame identity')
    path = Path(record['path']).resolve()
    if not path.is_relative_to(Path(root).resolve()):
        raise ValueError('frame outside run directory')
    frame = int(record['frame_id'])
    if path.name != 'frame_%05d.png' % frame:
        raise ValueError('frame name does not match canonical ID')
    sha = png_verify(path, width, height, record.get('sha256'))
    return dict(record, path=str(path), sha256=sha, width=width, height=height, decode_ok=True)
