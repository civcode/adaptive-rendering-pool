"""GPU-only ARP supervisor; no Blender imports on the host.

Linux read-only telemetry, complete-frame leases and cooperative shutdown.
"""
from collections import Counter, deque
from copy import copy
import concurrent.futures
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
from functools import partial
from datetime import datetime, timezone
import fcntl
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid

from arp import render_scheduler as rs
from arp.arp_inputs import BLENDER_READ_ONLY, inspect_scene, prepare_inputs
from arp.render_elastic import WorkerAdmission, SlotState, hip_free_bytes
from arp.render_gpu_gate import StepSchedule
from arp.render_power_gate import RoundAdmission
from arp.render_nvml import NvmlUtilization
from arp.render_nvidia_telemetry import MIB, query_inventory, snapshot as nvidia_snapshot
from arp.render_capacity import process_vram_snapshot, capacity_refusal
from arp.render_cpu_gate import CpuAdmissionGate
from arp.render_gpu_metrics import sample_devices
from arp.render_pool import (
    CpuSampler, Ledger, atomic_json, validate_record,
)

PACKAGE = Path(__file__).resolve().parent


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


@contextmanager
def pool_lock(path):
    """The lock is inherited by children so a surviving worker blocks another pool."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError('another render pool owns the per-user lock') from exc
        yield handle.fileno()
        # Do not explicitly unlock while any child may still hold the shared fd.


def bounded_run(args, **kwargs):
    kwargs['timeout'] = min(3, kwargs.get('timeout', 3))
    kwargs['check'] = True
    return subprocess.run(args, **kwargs)


def probe_devices(policy, minimum, note, amd_listing=None):
    """Fresh vendor inventory; failures exclude affected devices, never guess.

    Free memory is always queried fresh; only the static AMD index listing may
    come from `amd_listing` (see render_scheduler.AmdListing).
    """
    measured = {}
    enabled_vendors = {d['vendor'] for d in policy['devices'] if d.get('enabled', True)}
    probes = (('amd', lambda run: rs.amd_measurements(run, listing=amd_listing)),
              ('nvidia', rs.nvidia_measurements))
    for vendor, probe in probes:
        if vendor not in enabled_vendors:
            continue
        try:
            measured[vendor] = probe(bounded_run)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            if amd_listing is not None and vendor == 'amd':
                amd_listing.invalidate()
            note('PROBE_UNAVAILABLE', vendor, str(exc))
            measured[vendor] = []
    allowed, _ = rs.eligibility(policy, measured)
    allowed = {d.bdf: (d, m) for d, _, m in allowed
               if m['free_mib'] >= max(minimum, d.min_free_mib)}
    busy = {}
    for key, (d, _) in allowed.items():
        if d.vendor == 'amd':
            try:
                value = float((Path('/sys/bus/pci/devices') / key / 'gpu_busy_percent').read_text())
                if 0 <= value <= 100:
                    busy[key] = value
            except (OSError, ValueError):
                pass
    if any(d.vendor == 'nvidia' for d, _ in allowed.values()):
        try:
            result = bounded_run(['nvidia-smi', '--query-gpu=pci.bus_id,utilization.gpu',
                                  '--format=csv,noheader,nounits'], capture_output=True, text=True)
            for line in result.stdout.splitlines():
                bus, value = line.split(',')
                key = rs.normalize_bdf(bus)
                value = float(value)
                if key in allowed and 0 <= value <= 100:
                    busy[key] = value
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return allowed, busy


def arp_device(device):
    return device.enabled and (device.vendor, device.backend.upper()) in {('amd', 'HIP'), ('nvidia', 'OPTIX')}


def arp_layout_policy(policy, layout):
    """Scope live inventory to configured, supported, selected devices."""
    return dict(policy, devices=[dict(d) for d in policy['devices']
                                  if rs.normalize_bdf(d['bdf']) in layout and arp_device(rs.Device.from_config(d))])


def host_free_mib():
    for line in Path('/proc/meminfo').read_text().splitlines():
        if line.startswith('MemAvailable:'):
            return int(line.split()[1]) / 1024
    raise RuntimeError('cannot determine available host RAM')


class SafetyWatch:
    """Best-effort read-only detection of explicit project safety-stop signals.

    Missing journal access is reported, not interpreted as proof of health.
    The kernel journal is read in a background thread, so a slow `journalctl`
    never stalls frame dispatch; each read continues from the previous cursor
    instead of re-reading the whole session. A detected fault is latched.
    """
    fault = re.compile(
        r'(?:amdgpu|NVRM|GPU|VRAM|GFX|PCIe).{0,180}'
        r'(?:GPU reset|resetting GPU|thermal shutdown|critical temperature|'
        r'uncorrectable (?:memory|ECC|hardware)|fatal hardware error)'
        r'|NVRM:.*\bXid\b|(?:I/O error|Buffer I/O error|blk_update_request: I/O error)', re.I)
    CURSOR = '-- cursor: '

    def __init__(self, note, run=None, interval=5., timeout=10.):
        self.started = int(time.time())
        self.note = note
        self.run = run or (lambda args: subprocess.run(args, capture_output=True, text=True,
                                                       timeout=timeout))
        self.interval = interval
        self.last = -1e9
        self.warned = False
        self.cursor = None
        self.found = None
        self.future = None
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='render-safety-journal')

    def _read_journal(self):
        args = ['journalctl', '-k', '--no-pager', '-o', 'cat', '--show-cursor']
        args += ['--after-cursor', self.cursor] if self.cursor else ['--since', '@%d' % self.started]
        result = self.run(args)
        if result.stderr.strip() and 'permission' in result.stderr.lower():
            raise RuntimeError(result.stderr.strip())
        if result.returncode and result.stderr.strip():
            # For example an unusable cursor: re-read from the session start next time.
            self.cursor = None
            raise RuntimeError('journalctl exit %d: %s' % (result.returncode, result.stderr.strip()))
        cursor, hit = None, None
        for line in result.stdout.splitlines():
            if line.startswith(self.CURSOR):
                cursor = line[len(self.CURSOR):].strip()
            elif hit is None and self.fault.search(line):
                hit = line
        return hit, cursor

    def _collect(self):
        if self.future is None or not self.future.done():
            return
        if self.future.cancelled():
            # A queued read cancelled by close(): nothing was read, nothing to report.
            self.future = None
            return
        try:
            hit, cursor = self.future.result()
            if cursor:
                self.cursor = cursor
            if hit and self.found is None:
                self.found = hit
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            if not self.warned:
                self.note('SAFETY_MONITOR_LIMIT', str(exc))
                self.warned = True
        self.future = None

    def check(self, devices):
        for d in devices:
            if d is None:
                continue
            root = Path('/sys/bus/pci/devices') / d.bdf / 'hwmon'
            for alarm in root.glob('hwmon*/temp*_crit_alarm'):
                try:
                    if alarm.read_text().strip() == '1':
                        return 'critical temperature alarm: ' + str(alarm)
                except OSError:
                    pass
        self._collect()
        if self.found:
            return self.found
        now = time.monotonic()
        if self.future is None and now - self.last >= self.interval:
            self.last = now
            self.future = self.executor.submit(self._read_journal)
        return None

    def close(self):
        """Wait for an in-flight journal read (bounded by its timeout) and stop the thread."""
        self.executor.shutdown(wait=True, cancel_futures=True)
        self._collect()


@dataclass
class Worker:
    key: str
    name: str
    device: object
    directory: Path
    process: object
    log: object
    token: int = 0
    lease_token: int = 0
    stop_at: float | None = None
    stop_stage: int = 0
    reason: str = ''
    completed: int = 0
    warm_at: float | None = None  # monotonic time of the first committed frame
    cached_status: dict | None = None

    @property
    def assignment(self):
        return self.directory / 'assignment.json'

    @property
    def status(self):
        """Worker status, read at most once per supervisor loop (see refresh_status)."""
        if self.cached_status is None:
            self.cached_status = read_json(self.directory / 'status.json', {}) or {}
        return self.cached_status

    def refresh_status(self):
        self.cached_status = None

    def request_stop(self, reason):
        if self.stop_at is None:
            self.token += 1
            atomic_json(self.assignment, dict(action='stop', token=self.token))
            self.stop_at = time.monotonic()
            self.reason = reason

    def advance_stop(self, grace):
        """Escalate only our own explicitly stopping process, never SIGKILL."""
        if self.stop_at is None or self.process.poll() is not None:
            return
        elapsed = time.monotonic() - self.stop_at
        if self.stop_stage == 0 and elapsed >= grace:
            try:
                self.process.send_signal(signal.SIGINT)
            except ProcessLookupError:
                return
            self.stop_stage = 1
        elif self.stop_stage == 1 and elapsed >= grace + 60:
            try:
                self.process.send_signal(signal.SIGTERM)
            except ProcessLookupError:
                return
            self.stop_stage = 2
        elif self.stop_stage == 2 and elapsed >= grace + 120:
            raise RuntimeError('worker did not exit cooperatively: ' + self.name)


def cooperative_exit(worker, returncode):
    """Whether an exit is an orderly end of an owned worker.

    Blender in background mode installs its own SIGINT handler: the first SIGINT
    cancels the running render, the worker publishes 'interrupted' and Blender
    exits 1 (observed natively in report 0003); a second SIGINT makes Blender
    exit with status 2. Nonzero statuses count only after this supervisor
    signalled the worker, which it does only after publishing a stop request.
    """
    if returncode == 0:
        return True
    return worker.stop_stage > 0 and returncode in (1, 2, -signal.SIGINT, -signal.SIGTERM)


VERIFY_THREADS = 4           # frame verification threads (PNG decode and SHA256)


def loop_timing_summary(rows, path):
    """Supervisor loop work per iteration (ms), overall and per third of the run.

    `rows` holds (second, iterations, mean_ms, max_ms) per second since the pool started.
    A mean that grows from the first to the last third means per-poll work grows with
    the job, which delays dispatch (report 0020).
    """
    if not rows:
        return dict(path=None)
    def part(chunk):
        iterations = sum(r[1] for r in chunk)
        return dict(seconds=[chunk[0][0], chunk[-1][0]], iterations=iterations,
                    busy_mean_ms=round(sum(r[1] * r[2] for r in chunk) / iterations, 3),
                    busy_max_ms=round(max(r[3] for r in chunk), 3))
    third = max(1, len(rows) // 3)
    parts = [rows[:third], rows[third:2 * third], rows[2 * third:]]
    return dict(path=str(path) if path.exists() else None, overall=part(rows),
                thirds=[part(c) for c in parts if c])


def amd_busy_percent(bdf):
    """amdgpu whole-GPU busy percent from sysfs, or None if unreadable or out of range."""
    try:
        value = float((Path('/sys/bus/pci/devices') / bdf / 'gpu_busy_percent').read_text())
    except (OSError, ValueError):
        return None
    return value if 0 <= value <= 100 else None


_AMD_POWER = {}


def amd_power_watts(bdf):
    """amdgpu average board power (hwmon power1_average, else power1_input) in watts, or None."""
    path = _AMD_POWER.get(bdf)
    if path is None:
        base = Path('/sys/bus/pci/devices') / bdf / 'hwmon'
        try:
            candidates = sorted(base.glob('hwmon*/power1_average')) or sorted(base.glob('hwmon*/power1_input'))
        except OSError:
            candidates = []
        if not candidates:
            return None
        path = _AMD_POWER[bdf] = candidates[0]
    try:
        value = int(path.read_text()) / 1e6
    except (OSError, ValueError):
        return None
    return value if 0 <= value < 10000 else None


def process_rss_bytes(process):
    """Resident set size of a real worker subprocess (/proc/<pid>/status VmRSS), or None."""
    if not isinstance(process, subprocess.Popen) or process.returncode is not None:
        return None
    try:
        for line in Path('/proc', str(process.pid), 'status').read_text().splitlines():
            if line.startswith('VmRSS:'):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def configured_admission(opts, policy):
    layout = opts.gpu_worker_layout
    floors, groups, nvidia = {}, {}, set()
    configured = [rs.Device.from_config(d) for d in policy['devices']]
    for bdf in layout:
        matches = [d for d in configured if d.bdf == bdf]
        if len(matches) != 1:
            raise ValueError('worker layout requires a unique exact GPU BDF: ' + bdf)
        d = matches[0]
        if not arp_device(d):
            raise ValueError('ARP requires an enabled supported HIP or OptiX device: ' + bdf)
        if d.vendor == 'nvidia':
            nvidia.add(bdf)
        floors[bdf] = max(d.min_free_mib, opts.min_free) * MIB
        groups[bdf] = d.backend.upper() + ':' + (d.name if d.vendor == 'amd' else bdf)
    return WorkerAdmission(layout, opts.estimate_bytes,
                           opts.worker_vram_reserve_bytes, floors,
                           calibration_groups=groups, optional_devices=nvidia,
                           up=opts.worker_scale_up_seconds, down=opts.worker_scale_down_seconds,
                           cooldown=opts.worker_cooldown_seconds,
                           required=getattr(opts, 'require_layout', False))


def admission_record(opts, admission):
    return dict(mode='elastic', layout=admission.layout, required=admission.required,
                exact_progress_timeout_seconds=admission.progress_timeout if admission.required else None,
                estimate_bytes=admission.estimate, reserve_bytes=admission.reserve,
                requested_reserve_bytes=getattr(opts, 'requested_reserve_bytes', admission.reserve),
                telemetry_grace_seconds=admission.telemetry_grace,
                floor_bytes=admission.floors, scale_up_seconds=admission.up,
                scale_down_seconds=admission.down, cooldown_seconds=admission.cooldown,
                poll_seconds=opts.poll, device_poll_seconds=opts.device_poll,
                stop_grace_seconds=opts.stop_grace,
                cpu_admission_threshold_percent=opts.cpu_admission_threshold,
                power_admission_config=getattr(opts, 'power_admission', None))


def worker_command(opts, scene, device, threads, identity, directory, name):
    unit = MIB
    effective = max(opts.worker_vram_reserve_bytes, max(device.min_free_mib, opts.min_free)*unit)
    cmd = [opts.blender, *BLENDER_READ_ONLY, str(scene), '--python-exit-code', '1',
           '--python', str(PACKAGE/'render_worker.py'), '--',
           '--device', device.backend.lower(), '--threads', str(threads),
           '--samples', str(opts.samples), '--width', str(opts.width), '--height', str(opts.height),
           '--denoise', opts.denoise, '--denoise-device', getattr(opts, 'denoise_device', 'scene'),
           '--persistent-data', opts.persistent_data,
           '--output', str(directory), '--worker', name,
           '--identity', identity, '--parent-pid', str(os.getpid()),
           '--assignment', str(directory/'assignment.json'),
           '--status', str(directory/'status.json'),
           '--poll-seconds', str(min(.2, opts.poll)),
           '--bdf', device.bdf,
           '--min-free', str((effective + unit-1)//unit),
           '--launch-min-free', str((opts.estimate_bytes + effective + unit-1)//unit),
           '--preflight-per-batch', '--elastic-admission']
    if device.vendor == 'nvidia':
        cmd += ['--gpu-uuid', opts.gpu_uuid]
    return cmd


def worker_env(opts, device, base=None):
    """Environment of one worker: unchanged, except that HIP workers get the configured
    HIP runtime directory first on LD_LIBRARY_PATH. The supervisor, NVIDIA workers and
    every other process keep their environment."""
    env = dict(os.environ if base is None else base)
    directory = getattr(opts, 'hip_runtime_library_dir', None)
    if directory and device.backend.upper() == 'HIP':
        old = env.get('LD_LIBRARY_PATH')
        env['LD_LIBRARY_PATH'] = directory + (':' + old if old else '')
    return env


def spawn(opts, scene, key, device, threads, identity, session, lock_fd, note):
    name = key.replace(':', '').replace('.', '').replace('#', '-slot') + '-' + uuid.uuid4().hex[:12]
    directory = session / ('worker-' + name)
    directory.mkdir()
    atomic_json(directory/'assignment.json', dict(action='wait', token=0))
    cmd = worker_command(opts, scene, device, max(1, threads), identity, directory, name)
    log = (directory/'render-log.txt').open('wb')
    try:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=worker_env(opts, device),
                                pass_fds=lock_fd if isinstance(lock_fd, tuple) else (lock_fd,), start_new_session=True)
    except BaseException:
        log.close()
        raise
    note('SPAWN', key, 'pid', proc.pid, 'initial threads', threads)
    return Worker(key, name, device, directory, proc, log)


def _check_record(worker, ledger, frame, record):
    """Cheap lease/identity checks on the main thread before the image is verified."""
    if (int(record['frame_id']) != frame or record.get('worker') != worker.name
            or not record.get('sha256')
            or Path(record['path']).resolve() != (worker.directory/('frame_%05d.png' % frame)).resolve()):
        raise ValueError('record does not match worker/frame lease')
    if (record.get('backend') != worker.device.backend.upper()
            or record.get('device') != worker.device.backend.lower()
            or record.get('bdf') != worker.device.bdf or record.get('token') != worker.lease_token
            or record.get('threads') != ledger.grants[worker.key]):
        raise ValueError('record does not match assigned GPU/backend/token/thread grant')


RECORD_ERRORS = (OSError, ValueError, KeyError, TypeError, RuntimeError, SyntaxError)


class RecordCollector:
    """Commit validated frames; image verification (PNG decode and SHA256) runs on a
    thread pool so the supervisor loop is not held up by it (report 0021: about
    118 ms of loop work per iteration at 135 fps, most of it verification).

    Only records of the worker's current lease and lease token commit, and only on the
    main thread. `collect(worker, wait=True)` waits for that worker's verifications,
    for boundaries where no further records may arrive (idle acknowledgement, exit).
    """
    def __init__(self, ledger, identity, opts, note, threads=4, executor=None):
        self.ledger, self.identity, self.opts, self.note = ledger, identity, opts, note
        self.threads = threads
        self.executor = executor or ThreadPoolExecutor(max_workers=threads, thread_name_prefix='render-verify')
        self.inflight = {}         # worker key -> {frame: (future, lease token)}

    def futures(self):
        return [f for frames in self.inflight.values() for f, _ in frames.values()]

    def pending(self, worker):
        return len(self.inflight.get(worker.key, ()))

    def collect(self, worker, wait=False):
        """Submit new records of the worker's lease and commit finished verifications.
        Returns the frames committed by this call."""
        ledger, inflight = self.ledger, self.inflight.setdefault(worker.key, {})
        for frame in sorted(ledger.leases.get(worker.key, ())):
            if frame in inflight:
                continue
            record = read_json(worker.directory / ('record-%05d.json' % frame))
            if record is None:
                continue
            try:
                _check_record(worker, ledger, frame, record)
            except RECORD_ERRORS as exc:
                self.note('INVALID_FRAME', worker.key, frame, str(exc))
                worker.request_stop('invalid frame')
                continue
            inflight[frame] = (self.executor.submit(validate_record, record, worker.directory, self.identity,
                                                    self.opts.width, self.opts.height), worker.lease_token)
        committed = []
        for frame, (future, token) in sorted(inflight.items()):
            if not wait and not future.done():
                continue
            del inflight[frame]
            try:
                record = future.result()
            except RECORD_ERRORS as exc:
                self.note('INVALID_FRAME', worker.key, frame, str(exc))
                worker.request_stop('invalid frame')
                continue
            # A lease released or reassigned meanwhile (stop, exit) no longer accepts it.
            if token != worker.lease_token or frame not in ledger.leases.get(worker.key, ()):
                continue
            ledger.complete(worker.key, record)
            if not worker.completed:
                worker.warm_at = time.monotonic()
            worker.completed += 1
            committed.append(frame)
        return committed

    def close(self):
        self.executor.shutdown(wait=True)


def collect(worker, ledger, identity, opts, note):
    """Synchronous collection (compatibility): verify and commit the worker's records."""
    collector = RecordCollector(ledger, identity, opts, note, threads=1)
    try:
        return collector.collect(worker, wait=True)
    finally:
        collector.close()


def weighted_observation(window, keys):
    """Use only samples that cover the current membership, weighted by duration."""
    usable = [x for x in window if set(keys) <= x['demand'].keys()]
    if not usable:
        return None
    total = sum(x['seconds'] for x in usable)
    demand = {k: sum(x['seconds']*x['demand'][k] for x in usable)/total for k in keys}
    peaks = {k: max(x['demand'][k] for x in usable) for k in keys}
    host = sum(x['seconds']*x['host_busy'] for x in usable)/total
    return demand, host, peaks


def throughput_summary(completions, events, render_seconds):
    """Throughput of one pool session from validated completions and admission events.

    `completions` holds (seconds, bdf, backend) per validated frame and `events` the
    admission event rows; times are seconds since the pool started. Rates count only
    validated frames. Wall-clock figures are added by the caller.
    """
    def rate(frames, seconds):
        return round(frames / seconds, 4) if frames and seconds and seconds > 0 else None

    spawns = {}
    for row in events:
        if row.get('action') == 'spawn':
            spawns.setdefault(row['bdf'], row['seconds'])
    first_launch = min(spawns.values(), default=None)
    times = sorted(t for t, _, _ in completions)
    first_frame = times[0] if times else None
    devices, backends = {}, {}
    for t, bdf, backend in completions:
        d = devices.setdefault(bdf, dict(backend=backend, frames=0, first_frame_seconds=t, last_frame_seconds=t))
        d['frames'] += 1
        d['first_frame_seconds'] = min(d['first_frame_seconds'], t)
        d['last_frame_seconds'] = max(d['last_frame_seconds'], t)
        backends[backend] = backends.get(backend, 0) + 1
    for bdf, d in devices.items():
        launch = spawns.get(bdf)
        active = d['last_frame_seconds'] - launch if launch is not None else None
        d.update(first_launch_seconds=launch, active_seconds=active,
                 fps_render_phase=rate(d['frames'], render_seconds), fps_active=rate(d['frames'], active),
                 launch_to_first_frame_seconds=(d['first_frame_seconds'] - launch
                                                if launch is not None else None))
    return dict(
        validated_frames=len(completions), render_phase_seconds=render_seconds,
        fps_render_phase=rate(len(completions), render_seconds),
        first_launch_seconds=first_launch, first_frame_seconds=first_frame,
        launch_to_first_frame_seconds=(first_frame - first_launch
                                       if first_frame is not None and first_launch is not None else None),
        # Frames after the first one, over the span from first to last validated frame.
        fps_after_first_frame=rate(len(times) - 1, times[-1] - times[0]) if len(times) > 1 else None,
        devices=dict(sorted(devices.items())),
        backends={b: dict(frames=n, fps_render_phase=rate(n, render_seconds)) for b, n in sorted(backends.items())})


def run_pool(opts, policy, scene, identity, ledger, session, lock_fd, note,
             probe=probe_devices, launch=spawn, sampler=None, safety=None, memory=host_free_mib,
             ppid_probe=None, vram_probe=None, process_probe=None, process_poll=1., nvidia_probe=nvidia_snapshot,
             admission=None, nvml_factory=NvmlUtilization, rss_probe=None):
    """Injectable probes and workers for local lifecycle tests, no hardware required."""
    sampler = sampler or CpuSampler()
    safety = safety or SafetyWatch(note)
    ppid_probe = ppid_probe or os.getppid
    vram_probe = vram_probe or hip_free_bytes
    admission = admission or configured_admission(opts, policy)
    if probe is probe_devices:
        probe = partial(probe_devices, amd_listing=rs.AmdListing())
    process_probe = process_probe or partial(process_vram_snapshot, listing=rs.AmdListing())
    nv = admission.optional_devices
    nv_executor = ThreadPoolExecutor(max_workers=1) if nv else None
    nv_future, nv_data, nv_last, nv_sampled = None, None, -1e9, not nv
    nv_uuids = {}
    capacity = len(sampler.cpus)
    logical_cpus = os.cpu_count() or capacity
    note('CPU_CAPACITY', dict(allowed_cpus=capacity, logical_cpus=logical_cpus,
                              restricted=capacity < logical_cpus))
    cap = opts.threads_per_worker
    window = deque(maxlen=12)
    cpu_headroom_blocked = 0       # launches withheld because the projected CPU would exceed the gate
    cpu_headroom_noted = None  # candidate set of the last logged round deferral
    cpu_round_deferrals = 0
    last_worker_cpu = None
    last_steady_cpu = None

    def worker_cpu_cores():
        """(cores, steady) for the largest mean CPU of any warm worker, or (None, False).

        Measured from the workers' own /proc CPU time, like the host CPU gate; used to
        project the load of workers about to start (elastic jobs only). Steady readings
        begin after a worker's first committed frame: scene loading and the first render
        are a start-up spike, not the per-worker demand. Without steady readings, all
        readings of warm workers are used (start-up included, so the estimate errs high).
        """
        warm = {k: w.warm_at for k, w in workers.items() if w.completed > 0 and w.stop_at is None}
        steady, every = {}, {}
        for reading in window:
            t, span = reading.get('_t'), reading.get('seconds')
            for k, cores in (reading.get('demand') or {}).items():
                if k not in warm or not isinstance(cores, (int, float)) or isinstance(cores, bool):
                    continue
                every.setdefault(k, []).append(cores)
                if (warm[k] is not None and isinstance(t, (int, float)) and isinstance(span, (int, float))
                        and t - span >= warm[k]):
                    steady.setdefault(k, []).append(cores)
        for totals, is_steady in ((steady, True), (every, False)):
            means = [sum(v) / len(v) for v in totals.values() if len(v) >= 2]
            if means:
                return max(means), is_steady
        return None, False

    def steady_cpu_by_worker():
        """Mean steady CPU cores per warm worker slot (run dataset probe)."""
        warm = {k: w.warm_at for k, w in workers.items() if w.completed > 0 and w.warm_at is not None}
        totals = {}
        for reading in window:
            t, span = reading.get('_t'), reading.get('seconds')
            if not isinstance(t, (int, float)) or not isinstance(span, (int, float)):
                continue
            for k, cores in (reading.get('demand') or {}).items():
                if k in warm and t - span >= warm[k] and isinstance(cores, (int, float)):
                    totals.setdefault(k, []).append(cores)
        return {k: sum(v) / len(v) for k, v in totals.items() if v}

    def projected_cpu(gate, new_workers):
        """Host CPU percent if `new_workers` more workers (plus those still starting) run."""
        nonlocal last_worker_cpu
        nonlocal last_steady_cpu
        per_worker, steady = worker_cpu_cores()
        if steady:
            last_steady_cpu = per_worker
        elif last_steady_cpu is not None:
            # No warm worker has steady readings right now (e.g. all just started):
            # the last steady estimate of this job beats one that includes start-up.
            per_worker = last_steady_cpu
        if per_worker is not None:
            last_worker_cpu = per_worker
        if per_worker is None or gate['average_percent'] is None:
            return None, per_worker
        # The gate's 3 s average lags behind recent starts; never project from below
        # the latest valid sample.
        base = max(gate['average_percent'], cpu_raw if isinstance(cpu_raw, (int, float)) else 0.)
        starting_now = sum(w.completed == 0 and w.stop_at is None for w in workers.values())
        return base + 100. * per_worker * (starting_now + new_workers) / capacity, per_worker
    last_sample = 0.
    workers = {}
    restarts = Counter()
    last_launch = {}
    own_ppid = ppid_probe()
    started = time.monotonic()
    started_utc = datetime.now(timezone.utc).isoformat()
    initial_done = len(ledger.done)
    collector = RecordCollector(ledger, identity, opts, note, threads=VERIFY_THREADS)
    progress = False
    completed_by_gpu = {}
    for row in ledger.done.values():
        completed_by_gpu[row.get('bdf')] = completed_by_gpu.get(row.get('bdf'), 0) + 1
    # Supervisor loop timing: work per iteration (excluding the poll sleep), per second.
    loop_timing_path = session/'loop-timing.jsonl'
    loop_second, loop_busy = None, []
    loop_summary = []          # (second, iterations, mean_ms, max_ms)
    last_feedback = 0.
    last_devices = 0.
    allowed, gpu_busy = {}, {}
    stop = None
    probe_future = None
    have_snapshot = False
    snapshot_time = 0.
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='render-device-probe')
    memory_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='render-memory-probe')
    memory_future = None
    memory_targets = {}
    last_memory_probe = -1e9
    memory_snapshot_ready = False
    last_memory_sample = -1e9
    measured_workers = set()
    launch_headroom = {}
    startup_delta = {}
    process_peaks = {}
    refused_pids = {}
    capacity_refusals = 0
    telemetry_path = session/'telemetry.jsonl'
    cpu_integral = cpu_seconds = 0.
    gpu_samples = {}
    admission_events = []
    min_free_bytes = {}
    peak_workers = {}
    full_layout_reached = False
    exact_deadline = started + admission.progress_timeout
    last_admission_sample = -1e9
    admission_path = session/'admission-telemetry.jsonl'
    cpu_gate = CpuAdmissionGate(capacity, opts.cpu_admission_threshold)
    cpu_gate_episodes = cpu_gate_samples = 0
    cpu_gate_blocked = False
    last_cpu_gate_log = -1e9
    metrics_path = session/'metrics.jsonl'
    cpu_samples_path = session/'cpu-samples.jsonl'
    completions_path = session/'completions.jsonl'
    completion_times = []
    worker_runtime = {}
    power_config = getattr(opts, 'power_admission', None)
    power_gate = (RoundAdmission(power_config['threshold'], power_config['window'], power_config['settle'],
                                 min_samples=power_config.get('min_samples', 10),
                                 util_limit=power_config.get('util_limit', 90.),
                                 min_util_rise=power_config.get('min_util_rise', 2.),
                                 start_timeout=power_config.get('start_timeout', 20.),
                                 total_fraction=power_config.get('total_fraction', .5))
                  if power_config and not admission.required else None)
    seed = dict(getattr(opts, 'worker_seed', None) or {})
    if power_gate is not None:
        power_gate.seed = seed
    admission.power_gate = power_gate
    pressure_gpus = set()          # GPUs where a resource guard retired or interrupted a worker
    last_membership_change = None
    profile_tail = None
    dataset_probe = None           # one warm worker per GPU before the first round (run dataset)
    rss_probe = rss_probe or process_rss_bytes
    worker_rss_peak = {}           # worker name -> peak RSS bytes this job
    ram_peak_bytes = 0             # largest peak RSS of any warmed worker this job
    ram_wait_noted = False
    amd_layout = [b for b in admission.layout if b not in admission.optional_devices]
    gpu_samples_path = session/'gpu-samples.jsonl'
    # NVIDIA utilization through NVML at the AMD cadence; nvidia-smi from the
    # device probe (every device poll) only if NVML is unavailable.
    step_seconds = getattr(opts, 'worker_step_seconds', None)
    step_gate = StepSchedule(step_seconds) if step_seconds and not admission.required else None
    admission.step_gate = step_gate
    # Per-GPU utilization and power are sampled every 0.5 s for every job (diagnostics);
    # only the utilization gate, if enabled, uses them for decisions.
    nvml = nvml_factory(admission.optional_devices) if admission.optional_devices else None
    if nvml is not None and not nvml.available:
        note('NVML_UNAVAILABLE', nvml.error,
             'no NVIDIA utilization/power samples; power admission adds no extra NVIDIA workers')
    use_nvml = nvml is not None and nvml.available
    metrics_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='render-metrics')
    metrics_future = None
    metrics_context = None
    last_metrics = -1e9
    cpu_raw = None

    def write_metrics(future, context):
        try:
            data = future.result()
            for row in data.values():
                row['sample_started_seconds'] = row.pop('sample_started_monotonic') - started
                row['sample_finished_seconds'] = row.pop('sample_finished_monotonic') - started
            record = dict(context, devices=data, collected_seconds=time.monotonic()-started)
        except Exception as exc:
            record = dict(context, devices={}, collected_seconds=time.monotonic()-started,
                          error=type(exc).__name__)
        with metrics_path.open('a') as f:
            f.write(json.dumps(record, sort_keys=True, allow_nan=False)+'\n')

    def event(action, worker=None, **extra):
        nonlocal last_membership_change
        row = dict(seconds=time.monotonic()-started, action=action, **extra)
        if worker is not None:
            row.update(slot=worker.key, worker=worker.name, bdf=worker.device.bdf,
                       pid=worker.process.pid, backend=worker.device.backend.upper())
        admission_events.append(row)
        note('WORKER_ADMISSION', row)
        if worker is not None and action in ('spawn', 'warm', 'drain', 'interrupt', 'exit'):
            last_membership_change = time.monotonic() - started
            # Readings from before this change describe another worker count.
            if step_gate is not None:
                step_gate.membership_changed(worker.device.bdf, time.monotonic())
            if power_gate is not None:
                power_gate.membership_changed(worker.device.bdf, time.monotonic(),
                                              worker=worker.name, action=action)

    def tail_snapshot():
        """Layout and steady per-GPU fps when the last frame is handed out (job profiles)."""
        now = time.monotonic() - started
        layout = {b: sum(w.device.bdf == b and w.stop_at is None for w in workers.values())
                  for b in admission.layout}
        settle = power_gate.settle if power_gate is not None else 5.
        begin = max(now - 60., (last_membership_change or 0.) + settle)
        window = [begin, now] if now - begin >= 5. else None
        fps = {}
        for b in admission.layout:
            if window is None:
                fps[b] = None
                continue
            done = sum(1 for t, bdf, _ in completion_times if bdf == b and begin <= t <= now)
            fps[b] = done / (now - begin)
        return dict(seconds=now, layout=layout, fps=fps, window=window)

    def record_gpu_sample(bdf, at, percent, source, power_w=None):
        # Every raw utilization (and power) sample, with the GPU's live and warm worker
        # counts, so admission filters and power responses can be replayed offline.
        live = [w for w in workers.values() if w.device.bdf == bdf and w.process.returncode is None]
        with gpu_samples_path.open('a') as f:
            f.write(json.dumps(dict(seconds=at-started, bdf=bdf, percent=percent, source=source,
                                    power_w=power_w, workers=len(live),
                                    warm_workers=sum(w.completed > 0 for w in live)),
                               sort_keys=True)+'\n')

    def nv_entry(bdf):
        if nv_data is None or not 0 <= time.monotonic()-nv_data['started'] <= 5:
            return None
        entry = nv_data['inventory'].get(bdf)
        return entry if entry and entry['uuid'] == nv_uuids.get(bdf) else None

    def read_free(bdf):
        if bdf in nv:
            entry = nv_entry(bdf)
            value = entry['free_bytes'] if entry else None
        else:
            value = vram_probe(bdf)
        if type(value) is int and value >= 0:
            min_free_bytes[bdf] = min(value, min_free_bytes.get(bdf, value))
            for w in workers.values():
                if w.device.bdf == bdf and not w.completed and w.name in launch_headroom:
                    startup_delta[w.name] = max(startup_delta.get(w.name, 0),
                                                launch_headroom[w.name] - value)
        return value

    def confirm_refused(snapshot, sample_started):
        if not isinstance(snapshot, dict):
            return
        for (bdf, pid), (exited_at, restore) in list(refused_pids.items()):
            bucket = snapshot.get(bdf)
            if sample_started >= exited_at and isinstance(bucket, dict) and pid not in bucket:
                free = read_free(bdf)
                if type(free) is int and free >= max(admission.reserve_for(bdf), restore):
                    del refused_pids[bdf, pid]
                    if not any(b == bdf for b, _ in refused_pids):
                        admission.confirm_release(bdf)
                    event('capacity-release-confirmed', bdf=bdf, pid=pid, free_bytes=free)

    def collect_owned(worker, wait=False):
        nonlocal exact_deadline, progress
        was_warmed = worker.completed > 0
        new = collector.collect(worker, wait=wait)
        if new:
            progress = True
            seconds = time.monotonic()-started
            with completions_path.open('a') as f:
                for frame in new:
                    row = ledger.done[frame]
                    completed_by_gpu[row['bdf']] = completed_by_gpu.get(row['bdf'], 0) + 1
                    completion_times.append((seconds, row['bdf'], worker.device.backend.upper()))
                    if power_gate is not None:
                        finished = row.get('finished_monotonic')
                        power_gate.completion(row['bdf'], finished if isinstance(finished, (int, float))
                                              and not isinstance(finished, bool)
                                              and started <= finished <= time.monotonic() + 1e-3
                                              else time.monotonic())
                    f.write(json.dumps(dict(seconds=seconds, frame_id=frame,
                        bdf=row['bdf'], backend=worker.device.backend.upper(), worker=worker.name, duration_seconds=row.get('seconds'),
                        threads=row['threads']), sort_keys=True, allow_nan=False)+'\n')
        if not was_warmed and worker.completed:
            exact_deadline = time.monotonic() + admission.progress_timeout
            event('warm', worker, completed=worker.completed)

    def record_runtime(worker):
        # Written by the worker after its first frame: requested and effective denoise
        # settings, and the HIP/HSA/OIDN libraries actually mapped into the process.
        runtime = read_json(worker.directory/'runtime.json')
        if isinstance(runtime, dict):
            worker_runtime[worker.name] = dict(runtime, bdf=worker.device.bdf,
                                               backend=worker.device.backend.upper())

    def slot_states():
        states = {}
        for key, worker in workers.items():
            status = worker.status
            idle = (key not in ledger.leases and status.get('state') == 'idle'
                    and status.get('token') == worker.token)
            states[key] = SlotState(worker.completed > 0, idle, worker.stop_at is not None)
        return states

    def retire_worker(key, urgent=False):
        worker = workers[key]
        if worker.stop_at is None:
            event('drain', worker, urgent=urgent)
            reason = ('startup capacity withdrawal'
                      if not urgent and not worker.completed else 'resource release')
            worker.request_stop(reason)
        if urgent and worker.stop_stage == 0:
            # Skip the normal frame-boundary grace period only for critical
            # memory pressure or unavailable telemetry. Still never SIGKILL.
            event('interrupt', worker)
            worker.stop_at = min(worker.stop_at, time.monotonic() - opts.stop_grace)
            worker.advance_stop(opts.stop_grace)

    scope = arp_layout_policy(policy, admission.layout)

    def background_probe():
        notices = []
        devices, busy = probe(scope, opts.min_free, lambda *v: notices.append(v))
        return devices, busy, notices, time.monotonic()

    signals_received = 0

    def stop_signal(sig, _):
        # First SIGINT/SIGTERM: cooperative drain at frame boundaries. A second
        # one skips the grace and sends the interrupt now (still no SIGKILL);
        # Blender exits once its in-flight GPU work returns (report 0004).
        nonlocal stop, signals_received
        signals_received += 1
        stop = stop or 'signal %d' % sig

    old_signals = {sig: signal.signal(sig, stop_signal) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        while ledger.pending_count or ledger.leases:
            now = time.monotonic()
            loop_started = now
            progress = False
            for w in workers.values():
                w.refresh_status()
            # If the process that launched this supervisor disappeared, do not keep rendering as an orphan.
            if ppid_probe() != own_ppid:
                stop = 'supervisor parent exited (pid %d -> %d); releasing workers' % (own_ppid, ppid_probe())
                note('STOP', stop)
                break
            if nv_executor:
                if nv_future is not None and nv_future.done():
                    try:
                        nv_data = nv_future.result()
                        for bdf, entry in nv_data['inventory'].items():
                            if bdf in nv:
                                nv_uuids.setdefault(bdf, entry['uuid'])
                        confirm_refused({b: bucket for b, bucket in nv_data['compute_processes'].items()
                                         if b in nv and nv_entry(b)}, nv_data['started'])
                    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                        note('VRAM_OPTIX_PROBE_FAILED', str(exc))
                        nv_data = None
                    nv_sampled = True
                    nv_future = None
                if nv_future is None and now-nv_last >= process_poll:
                    nv_future = nv_executor.submit(nvidia_probe)
                    nv_last = now
            for key, worker in list(workers.items()):
                collect_owned(worker)
                rc = worker.process.poll()
                if rc is not None:
                    # A final record may have been atomically published just before exit.
                    collect_owned(worker, wait=True)
                    refusal_record = None
                    if worker.reason == 'startup capacity withdrawal' and rc == 0 and worker.stop_stage == 0:
                        refusal_record = dict(kind='supervisor-pre-first-frame',
                                              detail='fresh capacity check declined first frame')
                    elif worker.stop_at is None:
                        record = read_json(worker.directory/'capacity-refusal.json')
                        if capacity_refusal(record, worker=worker.name, pid=worker.process.pid,
                                            bdf=worker.device.bdf, identity=identity,
                                            token=worker.token, returncode=rc,
                                            backend=worker.device.backend.upper()):
                            refusal_record = record
                    refused = refusal_record is not None
                    if refused:
                        free = read_free(worker.device.bdf)
                        # Do not reinterpret a critical pressure event or an
                        # unavailable fresh reading as an ordinary refusal.
                        if type(free) is not int or free < admission.reserve_for(worker.device.bdf):
                            refused = False
                        else:
                            capacity_refusals += 1
                            pressure_gpus.add(worker.device.bdf)
                            worker.reason = 'capacity refusal'
                            admission.refused(key, time.monotonic(),
                                              max(free, launch_headroom.get(worker.name, free)))
                            restore = launch_headroom.get(worker.name, free) if worker.device.bdf in nv else 0
                            refused_pids[worker.device.bdf, worker.process.pid] = (time.monotonic(), restore)
                            event('capacity-refusal', worker, detail=refusal_record,
                                  free_after_exit_bytes=free)
                    failed = worker.reason not in ('resource release', 'shutdown', 'capacity refusal')
                    remaining = ledger.release(key, failed=failed)
                    event('exit', worker, returncode=rc, reason=worker.reason,
                          completed=worker.completed, requeued=remaining)
                    admission.released(key, time.monotonic())
                    ledger.rates.pop(key, None)
                    expected_exit = cooperative_exit(worker, rc)
                    if admission.required and (not full_layout_reached or ledger.pending_count):
                        stop = stop or ('required worker lost: ' + key + ' (' + (worker.reason or str(rc)) + ')')
                    if not refused and (failed or not expected_exit):
                        restarts[key] += 1
                        stop = stop or 'GPU worker exited before pool completion: ' + key
                    note('EXIT', key, rc, worker.reason, 'requeued', remaining)
                    record_runtime(worker)
                    worker.log.close()
                    measured_workers.discard(worker.name)
                    launch_headroom.pop(worker.name, None)
                    startup_delta.pop(worker.name, None)
                    process_peaks.pop(worker.name, None)
                    del workers[key]
                    continue
                worker.advance_stop(opts.stop_grace)
                status = worker.status
                if status.get('max_threads') and cap > status['max_threads']:
                    stop = stop or 'thread grant exceeds Blender limit on ' + key
                if (key in ledger.leases and worker.stop_at is None and
                        status.get('state') == 'idle' and status.get('token') == worker.token):
                    # An idle acknowledgement means no more records will arrive.
                    collect_owned(worker, wait=True)
                    if ledger.leases.get(key):
                        worker.request_stop('invalid frame')
                    else:
                        ledger.release(key)
                        restarts[key] = 0
            if profile_tail is None and not ledger.pending_count:
                profile_tail = tail_snapshot()
            if power_gate is not None:
                if not ledger.pending_count:
                    for v in power_gate.job_tail(time.monotonic()):
                        event('round-verdict', None, verdict=v.action, gpu=v.bdf, slot=v.key,
                              trial_worker=v.worker, workers_before=v.workers_before, **v.detail)
                live_by_gpu = {b: [w for w in workers.values() if w.device.bdf == b and w.stop_at is None]
                               for b in admission.layout}
                counts = {b: len(v) for b, v in live_by_gpu.items()}
                candidates = []
                if not power_gate.round_open and ledger.pending_count:
                    for b, ws in live_by_gpu.items():
                        keys = [w.key for w in ws]
                        # A capped GPU cannot join a round, so it must not count
                        # towards the round's CPU projection either.
                        if (ws and all(w.completed > 0 for w in ws) and b in allowed
                                and not power_gate.capped(b, len(ws))
                                and admission.next_slot(b, keys) is not None
                                and admission.can_start(b, read_free(b))):
                            candidates.append(b)
                    if candidates:
                        # A round adds one worker to every candidate at once: open it only if
                        # the host CPU has room for all of them, so identical GPUs stay equal.
                        gate_now = cpu_gate.observation(time.monotonic())
                        projection, per_worker = projected_cpu(gate_now, len(candidates))
                        if gate_now['blocked'] or (projection is not None
                                                   and projection >= cpu_gate.threshold):
                            if cpu_headroom_noted != candidates:
                                cpu_round_deferrals += 1
                                note('CPU_ROUND_DEFERRED', dict(candidates=candidates, cpu_gate=gate_now,
                                                                projected_percent=projection,
                                                                worker_cpu_cores=per_worker))
                                cpu_headroom_noted = list(candidates)
                            candidates = []
                        else:
                            cpu_headroom_noted = None
                was_open = power_gate.round_open
                verdicts = power_gate.update(time.monotonic(), candidates, counts)
                if power_gate.round_open and not was_open:
                    r = power_gate.round
                    if dataset_probe is None and r['counts'] and all(n == 1 for n in r['counts'].values() if n):
                        dataset_probe = dict(seconds=time.monotonic()-started, window=r['before_window'],
                                     before={b: dict(m) for b, m in r['before'].items()},
                                     worker_cpu_cores=steady_cpu_by_worker(),
                                     worker_peak_rss_bytes=dict(worker_rss_peak),
                                     worker_vram_peak_bytes=dict(admission.observed_peaks))
                    event('round-open', None, candidates=r['candidates'], workers=r['counts'],
                          before_window=r['before_window'],
                          before={b: {k: m[k] for k in ('fps', 'power', 'util')} for b, m in r['before'].items()})
                for v in verdicts:
                    trial_worker = workers.get(v.key)
                    event('round-verdict', None, verdict=v.action, gpu=v.bdf, slot=v.key, trial_worker=v.worker,
                          workers_before=v.workers_before, signal=v.signal, rise=v.rise, **v.detail)
                    if (v.action == 'retire' and trial_worker is not None
                            and trial_worker.name == v.worker and trial_worker.stop_at is None):
                        retire_worker(v.key)
            if (not full_layout_reached
                    and admission.full_layout_warmed(slot_states())):
                full_layout_reached = True
                event('full-layout-warmed')
            # Vendor CLI probes are deliberately off the dispatch path; a slow
            # inventory query must not stall workers' next frame assignment.
            if probe_future is not None and probe_future.done():
                try:
                    allowed, gpu_busy, notices, snapshot_time = probe_future.result()
                    for notice in notices:
                        note(*notice)
                    for key, value in gpu_busy.items():
                        total, count = gpu_samples.get(key, (0., 0))
                        gpu_samples[key] = (total+value, count+1)
                    if not use_nvml:
                        received = time.monotonic()
                        for key in admission.optional_devices:
                            record_gpu_sample(key, received, gpu_busy.get(key), 'nvidia-smi')
                except Exception as exc:
                    allowed, gpu_busy = {}, {}
                    snapshot_time = now
                    note('PROBE_FAILED', str(exc))
                have_snapshot = True
                probe_future = None
            if probe_future is None and now - last_devices >= opts.device_poll:
                probe_future = executor.submit(background_probe)
                last_devices = now
            if have_snapshot and now - snapshot_time > max(12., opts.device_poll*3):
                allowed, gpu_busy = {}, {}
            allowed = {k: v for k, v in allowed.items() if k in admission.layout and arp_device(v[0])}
            # Read-only vendor process telemetry is kept off the dispatch path.
            if memory_future is not None and memory_future.done():
                try:
                    sample_started, snapshot = memory_future.result()
                except Exception as exc:
                    snapshot, sample_started = None, 0.
                    note('VRAM_PROCESS_PROBE_FAILED', str(exc))
                memory_future = None
                memory_snapshot_ready = (isinstance(snapshot, dict)
                    and time.monotonic()-sample_started <= 5 and all(
                        b in snapshot and isinstance(snapshot[b], dict) for b in admission.layout.keys()-nv))
                measured_workers.clear()
                if memory_snapshot_ready:
                    last_memory_sample = sample_started
                    for key, (name, pid, bdf, warmed) in memory_targets.items():
                        w = workers.get(key)
                        if w is None or w.name != name or w.process.pid != pid:
                            continue
                        used = snapshot.get(bdf, {}).get(pid)
                        if type(used) is int and used > 0:
                            process_peaks[name] = max(used, process_peaks.get(name, 0))
                            if warmed:
                                old = admission.required_bytes(bdf)
                                admission.observe_peak(bdf, max(process_peaks[name], startup_delta.get(name, 0)))
                                measured_workers.add(name)
                                if admission.required_bytes(bdf) != old:
                                    event('memory-estimate', w, process_bytes=used,
                                          process_peak_bytes=process_peaks[name],
                                          startup_device_delta_bytes=startup_delta.get(name, 0),
                                          required_bytes=admission.required_bytes(bdf))
                    confirm_refused(snapshot, sample_started)
                elif not workers:
                    stop = stop or 'elastic VRAM calibration requires readable fresh per-process AMD telemetry'
            if memory_future is None and now-last_memory_probe >= process_poll:
                memory_targets = {k: (w.name, w.process.pid, w.device.bdf, bool(w.completed))
                                  for k, w in workers.items()}
                def sample_process_memory():
                    sample_started = time.monotonic()
                    return sample_started, (process_probe() if admission.layout.keys()-nv else {})
                memory_future = memory_executor.submit(sample_process_memory)
                last_memory_probe = now
            for w in workers.values():
                if w.device.bdf not in nv:
                    continue
                measured_workers.discard(w.name)
                if not nv_entry(w.device.bdf) or nv_data['started'] < last_launch[w.key]:
                    continue
                used = nv_data['compute_processes'].get(w.device.bdf, {}).get(w.process.pid)
                if type(used) is int and used > 0:
                    process_peaks[w.name] = max(process_peaks.get(w.name, 0), used)
                    if w.completed:
                        old = admission.required_bytes(w.device.bdf)
                        admission.observe_peak(w.device.bdf, max(process_peaks[w.name], startup_delta.get(w.name, 0)))
                        measured_workers.add(w.name)
                        if old != admission.required_bytes(w.device.bdf):
                            event('memory-estimate', w, process_bytes=used, process_peak_bytes=process_peaks[w.name],
                                  startup_device_delta_bytes=startup_delta.get(w.name, 0),
                                  required_bytes=admission.required_bytes(w.device.bdf))
            fault = safety.check([rs.Device.from_config(d) for d in scope['devices']])
            if fault:
                stop = 'Stopped (safety): ' + fault
            if admission.required and not full_layout_reached and time.monotonic() >= exact_deadline:
                stop = stop or 'timed out waiting for the next required worker to warm'
            if stop:
                note('STOP', stop)
                break

            if len(ledger.done) == len(ledger.frames):
                break
            free_host = memory()
            if metrics_future is not None and metrics_future.done():
                write_metrics(metrics_future, metrics_context)
                metrics_future = None
            if metrics_future is None and now-last_metrics >= 1.:
                counts = {b: dict(live=0, warmed=0, stopping=0, completed=0) for b in admission.layout}
                for w in workers.values():
                    counts[w.device.bdf]['live'] += 1
                    counts[w.device.bdf]['warmed'] += int(w.completed > 0)
                    counts[w.device.bdf]['stopping'] += int(w.stop_at is not None)
                for b, n in completed_by_gpu.items():
                    if b in counts:
                        counts[b]['completed'] = n
                metrics_context = dict(seconds=now-started, start_utc=started_utc,
                    host_cpu_raw_percent=cpu_raw, cpu_gate=cpu_gate.observation(now),
                    host_available_mib=free_host, completed=len(ledger.done),
                    pending=ledger.pending_count, devices_state=counts,
                    required_worker_bytes={b: admission.required_bytes(b) for b in admission.layout})
                metrics_future = (metrics_executor.submit(sample_devices, tuple(admission.layout), nv) if nv
                                  else metrics_executor.submit(sample_devices, tuple(admission.layout)))
                last_metrics = now
            if free_host < opts.min_host_free_mib:
                stop = 'host RAM guard: %.0f MiB available; %.0f required' % (free_host, opts.min_host_free_mib)
                note('STOP', stop)
                break
            desired = {}
            if have_snapshot and nv_sampled:
                free_bytes = {b: read_free(b) for b in admission.layout}
                sample_now = time.monotonic()
                live = slot_states()
                scale_ready = (memory_snapshot_ready and sample_now-last_memory_sample <= 5
                               and all(w.name in measured_workers for w in workers.values() if w.completed))
                decision = admission.decide(sample_now, free_bytes, set(allowed), live,
                                            ledger.pending_count, scale_ready=scale_ready)
                if (sample_now - last_admission_sample >= 1 or decision.start or
                        decision.retire or decision.interrupt or decision.stop):
                    with admission_path.open('a') as telemetry:
                        telemetry.write(json.dumps(dict(seconds=sample_now-started,
                            free_vram_bytes=free_bytes, live={k: vars(v) for k, v in live.items()},
                            eligible=sorted(set(allowed) & admission.layout.keys()),
                            pending_frames=ledger.pending_count, decision=vars(decision),
                            cpu_gate=dict(cpu_gate.observation(sample_now),
                                          feasible_candidate=decision.start is not None),
                            required_worker_bytes={b: admission.required_bytes(b) for b in admission.layout},
                            process_memory_ready=memory_snapshot_ready),
                            sort_keys=True)+'\n')
                    last_admission_sample = sample_now
                for key in (*decision.interrupt, *decision.retire):
                    if key in workers:
                        pressure_gpus.add(workers[key].device.bdf)
                for key in decision.interrupt:
                    retire_worker(key, urgent=True)
                for key in decision.retire:
                    retire_worker(key)
                if decision.stop:
                    stop = decision.stop
                elif admission.required and (not full_layout_reached or ledger.pending_count):
                    if decision.retire or decision.interrupt:
                        stop = 'required worker cannot safely stay resident'
                    elif any(b not in allowed for b in admission.layout):
                        stop = 'required device unavailable in live inventory'
                if stop:
                    note('STOP', stop)
                    break
                desired = {key: w.device for key, w in workers.items() if w.stop_at is None}
                if decision.start is not None:
                    desired[decision.start] = allowed[admission.slot_device(decision.start)][0]
            # Sample host load and actual process CPU time, not configured thread counts.
            if now - last_sample >= .5:
                try:
                    reading = sampler.sample({k: w.process.pid for k, w in workers.items()})
                except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
                    reading = None
                    note('CPU_SAMPLE_UNAVAILABLE', str(exc))
                sample_time = time.monotonic()
                cpu_gate.add(sample_time, reading)
                cpu_raw = 100. * reading['host_busy'] / capacity if cpu_gate.valid else None
                # Every raw sample, so CPU window/statistic choices can be replayed offline.
                with cpu_samples_path.open('a') as f:
                    f.write(json.dumps(dict(
                        seconds=sample_time-started, valid=cpu_gate.valid,
                        interval_seconds=reading.get('seconds') if isinstance(reading, dict) else None,
                        host_busy_cores=reading.get('host_busy') if isinstance(reading, dict) else None,
                        host_percent=cpu_raw, capacity=capacity,
                        worker_busy_cores=reading.get('demand') if isinstance(reading, dict) else None),
                        sort_keys=True)+'\n')
                if reading and cpu_gate.valid:
                    if isinstance(reading.get('demand'), dict):
                        window.append(dict(reading, _t=sample_time))
                    cpu_integral += reading['host_busy']/capacity * reading['seconds']
                    cpu_seconds += reading['seconds']
                if cpu_gate_blocked and not cpu_gate.observation(time.monotonic())['blocked']:
                    note('CPU_ADMISSION_RESUMED', cpu_gate.observation(time.monotonic()))
                    cpu_gate_blocked = False
                for bdf in amd_layout:
                    busy_time, busy, power = time.monotonic(), amd_busy_percent(bdf), amd_power_watts(bdf)
                    if power_gate is not None:
                        power_gate.add(bdf, busy_time, power)
                        power_gate.add_utilization(bdf, busy_time, busy)
                    record_gpu_sample(bdf, busy_time, busy, 'amdgpu sysfs', power)
                if use_nvml:
                    for bdf in sorted(admission.optional_devices):
                        busy_time, busy, power = time.monotonic(), nvml.read(bdf), nvml.read_power(bdf)
                        if power_gate is not None:
                            power_gate.add(bdf, busy_time, power)
                            power_gate.add_utilization(bdf, busy_time, busy)
                        record_gpu_sample(bdf, busy_time, busy, 'nvml', power)
                # Host RAM per worker, learned this job like VRAM: parallel starts on
                # different GPUs must fit available RAM with every starting worker at peak.
                for w in workers.values():
                    rss = rss_probe(w.process)
                    if type(rss) is int and rss > 0:
                        worker_rss_peak[w.name] = max(rss, worker_rss_peak.get(w.name, 0))
                        if w.completed > 0:
                            ram_peak_bytes = max(ram_peak_bytes, worker_rss_peak[w.name])
                last_sample = now
            if now - last_feedback >= opts.feedback_seconds:
                observation = weighted_observation(window, desired)
                if observation:
                    demand, host, peaks = observation
                    # Host and per-worker CPU demand are diagnostic. Only the
                    # total-host admission gate controls CPU-based launches.
                    fps = (len(ledger.done)-initial_done)/max(.001, now-started)
                    note('FEEDBACK', dict(cpu_percent=round(100*host/capacity, 1),
                                          cpu_capacity=capacity, admission_threshold_percent=cpu_gate.threshold,
                                          worker_busy_cores=demand,
                                          whole_gpu_percent=gpu_busy, threads_per_worker=cap,
                                          completed=len(ledger.done), session_fps=round(fps, 3)))
                    with telemetry_path.open('a') as telemetry:
                        telemetry.write(json.dumps(dict(seconds=now-started,
                            host_cpu_percent=100*host/capacity, cpu_capacity=capacity,
                            worker_busy_cores=demand,
                            peak_worker_busy_cores=peaks, whole_gpu_percent=gpu_busy,
                            current_threads=ledger.grants,
                            completed=len(ledger.done),
                            session_fps=fps, free_host_mib=free_host,
                            free_vram={k: dict(value=m['free_mib'], unit=m.get('unit'))
                                       for k, (_, m) in allowed.items()}), sort_keys=True)+'\n')
                    last_feedback = now

            if ledger.pending_count and have_snapshot and free_host >= opts.min_host_free_mib:
                for key, device in desired.items():
                    if key in workers or now-last_launch.get(key, -1e9) < opts.restart_delay:
                        continue
                    # Fresh capacity check, independent of the cached inventory.
                    free_before_launch = read_free(device.bdf)
                    if not admission.can_start(device.bdf, free_before_launch):
                        admission.good.pop(device.bdf, None)
                        continue
                    # Host RAM is shared by all GPUs: the new worker and every worker still
                    # starting must fit at the largest peak RSS seen this job. Until one
                    # warmed worker's RSS is known, at most one worker starts at a time.
                    starting = sum(w.completed == 0 and w.stop_at is None for w in workers.values())
                    available = memory()
                    need_mib = opts.min_host_free_mib + ram_peak_bytes * (starting + 1) / MIB
                    if (starting and not ram_peak_bytes) or available < need_mib:
                        if not ram_wait_noted:
                            note('HOST_RAM_WAIT', dict(candidate=key, available_mib=available,
                                                       required_mib=need_mib, starting_workers=starting,
                                                       worker_peak_rss_bytes=ram_peak_bytes))
                            ram_wait_noted = True
                        continue
                    ram_wait_noted = False
                    # Last check immediately before spawn; resource/safety decisions above
                    # continue to take precedence and existing workers retain leases.
                    check_time = time.monotonic()
                    gate = cpu_gate.observation(check_time)
                    if gate['blocked']:
                        if not cpu_gate_blocked:
                            cpu_gate_episodes += 1
                            cpu_gate_blocked = True
                            note('CPU_ADMISSION_BLOCKED', gate)
                        if check_time-last_cpu_gate_log >= .5:
                            cpu_gate_samples += 1
                            with admission_path.open('a') as telemetry:
                                telemetry.write(json.dumps(dict(seconds=check_time-started,
                                    cpu_gate=gate, candidate=key, action='cpu-blocked'),
                                    sort_keys=True)+'\n')
                            last_cpu_gate_log = check_time
                        continue
                    if cpu_gate_blocked:
                        note('CPU_ADMISSION_RESUMED', gate)
                        cpu_gate_blocked = False
                    projection, per_worker = projected_cpu(gate, 1)
                    if (not admission.required and projection is not None
                            and projection >= cpu_gate.threshold):
                        # Room now, but not once this worker (and those still starting) run.
                        if check_time-last_cpu_gate_log >= .5:
                            cpu_headroom_blocked += 1
                            with admission_path.open('a') as telemetry:
                                telemetry.write(json.dumps(dict(seconds=check_time-started,
                                    cpu_gate=gate, projected_percent=projection, worker_cpu_cores=per_worker,
                                    candidate=key, action='cpu-headroom-blocked'), sort_keys=True)+'\n')
                            last_cpu_gate_log = check_time
                        continue
                    sharing = sum(w.device.bdf == device.bdf and w.stop_at is None
                                  for k, w in workers.items() if k != key)
                    # Recheck the round at the actual spawn boundary.
                    if (power_gate is not None and sharing
                            and not power_gate.may_add(device.bdf, sharing, check_time)):
                        continue
                    last_launch[key] = now
                    try:
                        launch_opts = copy(opts)
                        launch_opts.estimate_bytes = admission.required_bytes(device.bdf)
                        if device.bdf in nv:
                            launch_opts.gpu_uuid = nv_uuids[device.bdf]
                        workers[key] = launch(launch_opts, scene, key, device, cap, identity, session, lock_fd, note)
                        launch_headroom[workers[key].name] = free_before_launch
                        if power_gate is not None and not power_gate.seeding(device.bdf, sharing):
                            power_gate.started(device.bdf, key, workers[key].name, check_time)
                        event('spawn', workers[key], threads=cap,
                              estimated_worker_bytes=launch_opts.estimate_bytes,
                              free_before_launch_bytes=free_before_launch,
                              cpu_gate=gate, cpu_gate_seconds=check_time-started,
                              cpu_projected_percent=projection, worker_cpu_cores=per_worker,
                              starting_workers=starting,
                              host_available_mib=available, worker_peak_rss_bytes=ram_peak_bytes,
                              eligible_since_seconds=(decision.eligible_since-started
                                  if decision.eligible_since is not None else None),
                              decision_seconds=decision.decision_time-started)
                        count = sum(w.device.bdf == device.bdf for w in workers.values())
                        peak_workers[device.bdf] = max(count, peak_workers.get(device.bdf, 0))
                    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                        restarts[key] += 1
                        note('LAUNCH_FAILED', key, str(exc))
                        stop = 'GPU worker launch failed: ' + key
                        break
                    # Refresh host RAM between launches; do not assume scene copies fit.
                    if memory() < opts.min_host_free_mib:
                        break

            if stop:
                note('STOP', stop)
                break
            for key, worker in workers.items():
                # Never hand a lease to a process that has already exited: an
                # unacknowledged batch would also advance the token used to
                # authenticate that worker's capacity-refusal record.
                if (worker.stop_at is not None or key in ledger.leases or key not in desired
                        or worker.process.poll() is not None):
                    continue
                status = worker.status
                if status.get('state') != 'idle' or status.get('token') != worker.token:
                    continue
                batch_cap = opts.batch_frames
                if not admission.dispatch_allowed(key, slot_states()):
                    continue
                free = read_free(worker.device.bdf)
                if type(free) is not int or free < admission.reserve_for(worker.device.bdf):
                    # Reconsider the pressure decision on the next loop;
                    # do not dispatch against this fresh failed reading.
                    continue
                if not worker.completed:
                    # Initial residency is not yet demonstrated; budget the
                    # full estimated first-render allocation again.
                    if not admission.can_warm(worker.device.bdf, free):
                        continue
                    batch_cap = 1
                batch, threads = ledger.claim(key, cap, len(workers), batch_cap, opts.target_batch_seconds)
                if not batch:
                    continue
                worker.token += 1
                worker.lease_token = worker.token
                atomic_json(worker.assignment, dict(action='batch', token=worker.token, frames=batch, threads=threads))
                note('ASSIGN', key, 'frames', batch, 'threads', threads)
                progress = True

            if stop:
                note('STOP', stop)
                break
            busy, second = time.monotonic() - loop_started, int(loop_started - started)
            if loop_second is not None and second != loop_second and loop_busy:
                row = (loop_second, len(loop_busy), 1000 * sum(loop_busy) / len(loop_busy), 1000 * max(loop_busy))
                loop_summary.append(row)
                with loop_timing_path.open('a') as f:
                    f.write(json.dumps(dict(second=row[0], iterations=row[1], busy_mean_ms=round(row[2], 3),
                                            busy_max_ms=round(row[3], 3)), sort_keys=True) + '\n')
                loop_busy = []
            loop_second = second
            loop_busy.append(busy)
            if not progress:
                # Nothing happened: wait for the poll interval, or less if a verification finishes.
                pending = collector.futures()
                if pending:
                    concurrent.futures.wait(pending, timeout=opts.poll, return_when=concurrent.futures.FIRST_COMPLETED)
                else:
                    time.sleep(opts.poll)
    finally:
        if nvml is not None:
            nvml.close()
        try:
            cleanup_errors = []
            for worker in workers.values():
                try:
                    worker.request_stop('shutdown')
                    if stop and stop.startswith('Stopped (safety)'):
                        retire_worker(worker.key, urgent=True)
                except Exception as exc:
                    cleanup_errors.append(str(exc))
                    # Parent-exit detection remains a fallback; still attempt cooperative signals.
                    worker.stop_at = time.monotonic() - opts.stop_grace
            while workers:
                fault = safety.check([w.device for w in workers.values()])
                if fault:
                    stop = 'Stopped (safety): ' + fault
                for key, worker in list(workers.items()):
                    try:
                        collect_owned(worker)
                        rc = worker.process.poll()
                        if rc is None:
                            bdf = worker.device.bdf
                            free = read_free(bdf)
                            if signals_received > 1 and worker.stop_stage == 0:
                                note('URGENT_STOP', key, 'second stop signal received')
                            if ((stop and stop.startswith('Stopped (safety)')) or signals_received > 1
                                    or type(free) is not int
                                    or free < admission.reserve_for(bdf) // 2):
                                retire_worker(key, urgent=True)
                                if type(free) is not int:
                                    stop = stop or 'GPU memory telemetry lost during cleanup'
                            worker.advance_stop(opts.stop_grace)
                            continue
                        collect_owned(worker, wait=True)
                        ledger.release(key)
                        record_runtime(worker)
                        event('exit', worker, returncode=rc,
                              reason=worker.reason, completed=worker.completed)
                        if not cooperative_exit(worker, rc):
                            stop = stop or 'GPU worker exited abnormally during cleanup: ' + key
                    except Exception as exc:
                        cleanup_errors.append('%s pid %d: %s' % (key, worker.process.pid, exc))
                    worker.log.close()
                    del workers[key]
                if workers:
                    time.sleep(min(opts.poll, .5))
            if cleanup_errors:
                note('CLEANUP_BLOCKER', cleanup_errors)
                raise RuntimeError('cooperative cleanup incomplete: ' + '; '.join(cleanup_errors))
        finally:
            executor.shutdown(wait=True, cancel_futures=True)
            if hasattr(safety, 'close'):
                safety.close()
            if nv_executor:
                nv_executor.shutdown(wait=True, cancel_futures=True)
            if memory_executor is not None:
                memory_executor.shutdown(wait=True, cancel_futures=True)
            if metrics_executor is not None:
                metrics_executor.shutdown(wait=True, cancel_futures=False)
                if metrics_future is not None:
                    write_metrics(metrics_future, metrics_context)
            for sig, old in old_signals.items():
                signal.signal(sig, old)
    if refused_pids:
        # Final read-only release check even if the last healthy worker
        # completed before the periodic sample could confirm disappearance.
        sample_started = time.monotonic()
        try:
            if any(b not in nv for b, _ in refused_pids):
                confirm_refused(process_probe(), sample_started)
            if any(b in nv for b, _ in refused_pids):
                nv_data = nvidia_probe()
                confirm_refused({b: bucket for b, bucket in nv_data['compute_processes'].items()
                                 if b in nv and nv_entry(b)}, nv_data['started'])
        except Exception as exc:
            note('VRAM_FINAL_RELEASE_PROBE_FAILED', str(exc))
        if refused_pids:
            # Diagnostic only once every frame is validated: the refused process is
            # gone from our side, and another workload may hold the freed memory.
            note('CAPACITY_RELEASE_UNCONFIRMED', sorted('%s pid %d' % key for key in refused_pids))
            if len(ledger.done) != len(ledger.frames):
                stop = stop or 'capacity-refusal resource release not confirmed'
    exact_satisfied = None
    if admission.required:
        exact_satisfied = full_layout_reached and not stop and len(ledger.done) == len(ledger.frames)
        if not exact_satisfied:
            if not (stop and stop.startswith('Stopped (safety)')):
                stop = 'required layout unsatisfied: ' + (stop or 'incomplete frames')
            event('exact-layout-unsatisfied', reason=stop)
    collector.close()
    elapsed = time.monotonic()-started
    if loop_busy and loop_second is not None:
        loop_summary.append((loop_second, len(loop_busy), 1000 * sum(loop_busy) / len(loop_busy),
                             1000 * max(loop_busy)))
    return dict(stop=stop, elapsed_seconds=elapsed,
                supervisor_loop=dict(loop_timing_summary(loop_summary, loop_timing_path),
                                     verify_threads=collector.threads, poll_seconds=opts.poll),
                throughput=throughput_summary(completion_times, admission_events, elapsed),
                worker_runtime=worker_runtime,
                completed=len(ledger.done), exhausted=sorted(ledger.exhausted),
                failures=dict(ledger.failures), worker_restarts=dict(restarts),
                cpu_capacity=capacity, logical_cpus=logical_cpus,
                cpu_affinity=sorted(sampler.cpus), thread_mode='fixed',
                mean_host_cpu_percent=(100*cpu_integral/cpu_seconds if cpu_seconds else None),
                mean_whole_gpu_percent={k: v[0]/v[1] for k, v in gpu_samples.items()},
                telemetry=str(telemetry_path) if telemetry_path.exists() else None,
                worker_admission=dict(**admission_record(opts, admission),
                    full_layout_warmed=full_layout_reached, exact_layout_satisfied=exact_satisfied,
                    peak_workers=peak_workers,
                    min_free_vram_bytes=min_free_bytes, events=admission_events,
                    cpu_admission=dict(window_seconds=cpu_gate.window,
                           max_age_seconds=cpu_gate.max_age, sample_interval_seconds=.5,
                           threshold_percent=cpu_gate.threshold, blocked_episodes=cpu_gate_episodes,
                           sampled_blocked_decisions=cpu_gate_samples,
                           headroom_blocked_decisions=cpu_headroom_blocked,
                           round_deferrals=cpu_round_deferrals,
                           last_worker_cpu_cores=last_worker_cpu,
                           steady_worker_cpu_cores=last_steady_cpu),
                    seed=seed, profile_tail=profile_tail, pressure_gpus=sorted(pressure_gpus), probe=dataset_probe,
                    monotonic_origin=started,
                    telemetry=str(admission_path) if admission_path.exists() else None,
                    metrics=str(metrics_path) if metrics_path.exists() else None,
                    cpu_samples=str(cpu_samples_path) if cpu_samples_path.exists() else None,
                    completions=str(completions_path) if completions_path.exists() else None,
                    start_utc=started_utc, observed_worker_peak_bytes=admission.observed_peaks,
                    final_required_worker_bytes={b: admission.required_bytes(b) for b in admission.layout},
                    capacity_refusals=capacity_refusals, retry_after_free_bytes=admission.retry_after,
                    unconfirmed_refusal_pids=sorted('%s pid %d' % key for key in refused_pids),
                    gpu_samples=dict(path=str(gpu_samples_path) if gpu_samples_path.exists() else None,
                                     interval_seconds=.5, nvidia_source=('nvml' if use_nvml else None),
                                     fields='seconds, bdf, percent, power_w, workers, warm_workers, source'),
                    step_schedule=(dict(enabled=True, seconds=step_gate.seconds) if step_gate is not None
                                   else dict(enabled=False)),
                    round_admission=(dict(enabled=True, threshold=power_gate.threshold,
                                          util_limit_percent=power_gate.util_limit,
                                          min_util_rise_points=power_gate.min_util_rise,
                                          window_seconds=power_gate.window, settle_seconds=power_gate.settle,
                                          min_samples=power_gate.min_samples, blocks=power_gate.blocks,
                                          start_timeout_seconds=power_gate.start_timeout,
                                          total_fraction=power_gate.total_fraction,
                                          caps=dict(power_gate.cap), growth_stopped=power_gate.stopped,
                                          rounds=power_gate.rounds,
                                          verdicts=[dict(vars(v)) for v in power_gate.verdicts])
                                     if power_gate is not None else dict(enabled=False)),
                    host_ram=dict(worker_peak_rss_bytes=ram_peak_bytes,
                                  per_worker_peak_rss_bytes=dict(worker_rss_peak)),
                    unconfirmed_releases=sorted(admission.await_release)))


def nearest_disk_free(path):
    path = Path(path)
    while not path.exists() and path != path.parent:
        path = path.parent
    return shutil.disk_usage(path).free


def default_free_vram(policy):
    vendors = {d['bdf']: d.get('vendor') for d in policy['devices']}

    def free(bdf):
        if vendors.get(bdf) == 'nvidia':
            entry = query_inventory().get(bdf)
            return entry.get('free_bytes') if isinstance(entry, dict) else None
        return hip_free_bytes(bdf)
    return free


def prepare_profile(opts, policy, scene, out, effective, discovery, identity_id, frames, admission,
                    sampler=None, memory=host_free_mib, free_vram=None, disk_free=None,
                    sleep=time.sleep, seconds=None, profile_identity_id=None):
    """Look up a job profile and plan this run's seed and ceilings.

    Returns (state, admission): `state` goes into the manifest as `job_profile` and
    feeds the record written after the run; `admission` carries the per-GPU ceilings.
    Raises ValueError when the run must not start (storage, or `require` without profile).
    """
    from arp import job_profiles as jp
    mode = getattr(opts, 'profile', 'off')
    if mode == 'off':
        return dict(mode='off'), admission
    store = jp.ProfileStore(getattr(opts, 'profile_store', None))
    key = jp.job_key(scene, getattr(opts, 'profile_key', None))
    match = jp.match_key(effective, discovery, policy, admission.layout)
    ceilings = dict(admission.layout)
    notes = []
    kind, path, record, rejected = store.lookup(key, match, identity_id, notes, profile_identity_id)
    state = dict(mode=mode, store=str(store.root), job_key=key, match_key=match, lookup=kind,
                 profile_identity_id=profile_identity_id,
                 record=str(path) if path else None, rejected=rejected, ceilings=ceilings,
                 reconverge=bool(getattr(opts, 'reconverge', False)), required=admission.required,
                 notes=notes, plan=None, preflight=None)
    if mode == 'require' and record is None:
        raise ValueError('no usable job profile for ' + key + ' (--profile require)')
    if state['reconverge']:
        state['reconverge_reason'] = 'requested'
    elif record is not None and not admission.required:
        # Every Nth run of a job converges from scratch, so the run dataset gets
        # independent labels (and the profile follows slow changes).
        every = getattr(opts, 'profile_reconverge_every', 0) or 0
        streak = jp.seeded_streak(store, key, match, notes)
        state['seeded_streak'] = streak
        if every and streak >= every - 1:
            state['reconverge'], state['reconverge_reason'] = True, 'every %d runs' % every
    if record is None or admission.required or state['reconverge']:
        state['record_data'] = None
        return state, admission
    plan = jp.plan(record, match, ceilings)
    base = jp.sample_base_load(sampler or CpuSampler(), memory, free_vram or default_free_vram(policy),
                               sorted(admission.layout),
                               disk_free or (lambda: nearest_disk_free(out)),
                               seconds=jp.PREFLIGHT_SECONDS if seconds is None else seconds, sleep=sleep)
    params = dict(reserve_bytes={b: admission.reserve_for(b) for b in admission.layout},
                  min_host_free_mib=opts.min_host_free_mib, cpu_threshold=opts.cpu_admission_threshold,
                  frames=len(frames), storage_floor_bytes=int(opts.profile_storage_floor_gib * (1 << 30)))
    check = jp.preflight(plan, record, base, params)
    state.update(plan=plan, preflight=dict(check, base=base), record_data=record)
    if not check['storage_ok']:
        row = next(r for r in check['checks'] if r['resource'] == 'storage')
        raise ValueError('not enough free storage for this job (profile estimate): free %d bytes, need %d'
                         % (row['free_bytes'], row['required_bytes']))
    seed = check['seed']
    ceiling = {b: (plan['ceiling'][b] if plan['ceiling'][b] is None else max(plan['ceiling'][b], seed[b]))
               for b in seed}
    state['seed'], state['ceiling'] = seed, ceiling
    planned = copy(opts)
    planned.gpu_worker_layout = ceiling
    planned.require_layout = False
    return state, configured_admission(planned, policy)


def write_profile(opts, state, summary, ledger, session, out, identity_id, complete):
    """After a complete run: write this run's profile record. Returns its path or None."""
    from arp import job_profiles as jp
    if state.get('mode', 'off') == 'off' or not complete:
        return None
    sizes = []
    for record in ledger.done.values():
        try:
            sizes.append(os.path.getsize(record['path']))
        except (OSError, KeyError, TypeError):
            pass
    session_bytes = 0
    for root, _, files in os.walk(session):
        for name in files:
            try:
                session_bytes += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    storage = dict(bytes_per_frame=(sum(sizes) / len(sizes) if sizes else None), session_bytes=session_bytes)
    admission_summary = summary.get('worker_admission') or {}
    record = jp.build_record(state['job_key'], state['match_key'], identity_id, admission_summary,
                             state.get('plan'), state['ceilings'], state['required'],
                             state.get('record_data'), opts.profile_drift_percent, storage,
                             str(out/'manifest.json'), seed=state.get('seed'))
    if state.get('profile_identity_id') is not None:
        record['profile_identity_id'] = state['profile_identity_id']
    record['seeded'] = bool(state.get('seed'))
    path = jp.ProfileStore(state['store']).write(record)
    state['written'] = str(path)
    state['written_layout'], state['written_states'] = record['layout'], record['converged']
    state['drift'] = record['drift']
    return path


LOCK_PATH = Path.home()/'.cache/arp/render-pool.lock'
# Migration guard: the old embedded supervisor owns this same lock. Keep both
# inherited by workers until consumers have migrated; never allow parallel pools.
LEGACY_LOCK_PATH = Path.home()/'.cache/visual-odometry-showcase/render-pool.lock'


@contextmanager
def pool_locks():
    with ExitStack() as stack:
        fds = tuple(stack.enter_context(pool_lock(p)) for p in (LOCK_PATH, LEGACY_LOCK_PATH))
        yield fds


SOURCE_FILES = (
    '__init__.py', '__main__.py', 'entrypoint.py', 'arp_cli.py',
    'scan_arp_dependencies.py', 'arp_inputs.py', 'render_worker.py', 'gpu_preflight.py',
    'render_devices.py', 'render_scheduler.py', 'render_pool.py', 'render_pool_host.py',
    'render_elastic.py', 'render_capacity.py', 'render_nvidia_telemetry.py',
    'render_cpu_gate.py', 'render_gpu_metrics.py', 'device_discovery.py',
)


def dry_run(opts, policy, effective, asset_seconds):
    admission = opts.admission
    scope = arp_layout_policy(policy, admission.layout)
    allowed, _ = probe_devices(scope, opts.min_free,
                               lambda *v: print(*v, file=sys.stderr))
    inventory = {}
    if admission.optional_devices:
        try:
            inventory = query_inventory()
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            print('OPTIX_INVENTORY_UNAVAILABLE', exc, file=sys.stderr)
    candidates = []
    for b in sorted(allowed.keys() & admission.layout.keys()):
        free = inventory.get(b, {}).get('free_bytes') if b in admission.optional_devices else hip_free_bytes(b)
        if admission.can_start(b, free):
            candidates.append(b)
    unavailable = sorted(admission.layout.keys() - set(candidates))
    print(json.dumps(dict(**effective, asset_inspection_seconds=asset_seconds,
                         gpu_candidates=candidates,
                         unavailable_gpus=unavailable, gpu_available=bool(candidates),
                         cpu_capacity=len(os.sched_getaffinity(0)), logical_cpus=os.cpu_count()), indent=2))
    return int(not candidates or (admission.required and bool(unavailable)))


def main(argv=None):
    main_started = time.monotonic()
    from arp.arp_cli import arguments
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ['--discover-devices']:
        from arp.device_discovery import main as discover
        return discover()
    opts, policy = arguments(args)
    scene, out = Path(opts.scene).resolve(), Path(opts.out).resolve()
    if not scene.is_file():
        raise SystemExit('scene file missing: ' + str(scene))
    if not opts.dry_run and (os.environ.get('OMP_PROC_BIND') != 'false' or any(
            key in os.environ for key in ('OMP_PLACES', 'GOMP_CPU_AFFINITY', 'KMP_AFFINITY', 'KMP_HW_SUBSET'))):
        raise SystemExit('use the ARP entry point with its launch-local OpenMP bootstrap')
    initial_cpus = os.sched_getaffinity(0)
    blender = shutil.which(opts.blender)
    if not blender:
        raise SystemExit('Blender executable not found')
    opts.blender = str(Path(blender).resolve(strict=True))
    job_config = Path(opts.job_config) if getattr(opts, 'job_config', None) is not None else None
    from arp.arp_cli import runtime_library_files
    fixed = (Path(opts.policy).absolute(), Path(opts.blender), *(PACKAGE/p for p in SOURCE_FILES),
             *runtime_library_files(getattr(opts, 'hip_runtime_library_dir', None)),
             *((job_config,) if job_config is not None else ()))
    def require_fresh_output():
        if out.resolve() != out or (out.exists() and (not out.is_dir() or any(out.iterdir()))):
            raise ValueError('use a new empty output directory (ARP does not resume)')
    try:
        expected_job = ((job_config, opts.job_config_resolved, opts.job_config_digest)
                        if job_config is not None else None)
        inputs, checked, asset_seconds = prepare_inputs(opts.blender, scene, out, fixed, opts.asset,
                                                        opts.config_digest, expected_job)
        require_fresh_output()
        discovery = inputs.discovery()
    except (OSError, ValueError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from exc
    frames, admission = opts.frame_ids, opts.admission
    fps = opts.fps if opts.fps is not None else 30
    if type(fps) not in (int, float) or not math.isfinite(fps) or fps <= 0:
        raise SystemExit('invalid output fps')
    effective = dict(render_pool='arp', cpu=False,
                     frames=frames, scene=str(scene), output_dir=str(out),
                     policy_path=str(Path(opts.policy).resolve()), policy_sha256=opts.config_digest,
                     job_config=(dict(path=opts.job_config_resolved, sha256=opts.job_config_digest)
                                 if job_config is not None else None),
                     blender_path=opts.blender, thread_mode='fixed', threads_per_worker=opts.threads_per_worker,
                     workers=admission.total_limit, worker_admission=admission_record(opts, admission),
                     min_host_free_mib=opts.min_host_free_mib, min_free=opts.min_free,
                     batch_frames=opts.batch_frames, target_batch_seconds=opts.target_batch_seconds,
                     feedback_seconds=opts.feedback_seconds, restart_delay=opts.restart_delay,
                     asset_discovery=dict(mode=discovery['mode'], blender=discovery['blender'],
                         build_hash=discovery['build_hash'], discovered_files=len(discovery['discovered']),
                         supplemental_files=len(discovery['supplemental']), linked_libraries=len(discovery['libraries'])),
                     width=opts.width, height=opts.height,
                     samples=opts.samples, denoise=opts.denoise, denoise_device=opts.denoise_device,
                     hip_runtime_library_dir=opts.hip_runtime_library_dir,
                     persistent_data=opts.persistent_data, fps=fps)
    if opts.dry_run:
        return dry_run(opts, policy, effective, asset_seconds)
    # Fail before launching any render workers if PNG decoding support is absent.
    from PIL import Image  # noqa: F401
    if os.sched_getaffinity(0) != initial_cpus:
        raise SystemExit('unexpected CPU affinity change during Pillow initialization; inspect launch environment')
    settings = dict(effective, frames=frames, blender=discovery['blender'], blender_path=opts.blender,
                    asset_discovery=discovery,
                    thread_policy=dict(mode='fixed', cpu=False, workers=admission.total_limit,
                                       gpu_threads=opts.threads_per_worker))
    with pool_locks() as lock_fd:
        try:
            require_fresh_output()
            identity = inputs.snapshot(settings)
            if identity['files'] != checked['files'] or inputs.discovery() != discovery:
                raise ValueError('render inputs changed before dispatch')
            # After the identity (which records the requested layout): a job profile may
            # seed the run with an earlier layout and set per-GPU ceilings.
            from arp.job_profiles import profile_identity
            profile_identity_id = profile_identity(identity)
            # Run dataset (experiment): read-only scene feature scan before any worker
            # and before the profile preflight, so neither disturbs the other.
            dataset_on = getattr(opts, 'dataset', 'off') == 'on'
            if dataset_on and getattr(opts, 'dataset_scene_scan', False):
                from arp.run_dataset import run_feature_scan
                scan_result = run_feature_scan(opts.blender, scene, BLENDER_READ_ONLY)
            else:
                scan_result = dict(status='disabled')
            profile_state, admission = prepare_profile(opts, policy, scene, out, effective, discovery,
                                                       identity['id'], frames, admission,
                                                       profile_identity_id=profile_identity_id)
            require_fresh_output()
        except (OSError, ValueError, RuntimeError) as exc:
            raise SystemExit(str(exc)) from exc
        opts.worker_seed = profile_state.get('seed')
        out.mkdir(parents=True, exist_ok=True)
        if any(out.iterdir()):
            raise SystemExit('use a new empty output directory (ARP does not resume)')
        atomic_json(out/'render-identity.json', identity)
        session = out/('session-' + uuid.uuid4().hex)
        session.mkdir()
        with (session/'supervisor.log').open('a') as log:
            log_started = time.monotonic()

            def note(*values):
                line = ' '.join(map(str, values))
                print(line, flush=True)  # stdout format unchanged for existing consumers
                # The archived log carries monotonic seconds since session start.
                log.write('[%10.3f] %s\n' % (time.monotonic() - log_started, line))
                log.flush()
            note('EFFECTIVE_ARP', json.dumps(effective, sort_keys=True))
            note('ASSET_INSPECTION_SECONDS', round(asset_seconds, 6))
            for item in profile_state.get('notes', ()):
                note(*item)
            if dataset_on:
                note('SCENE_FEATURE_SCAN', dict(status=scan_result.get('status'), seconds=scan_result.get('seconds'),
                                                peak_rss_bytes=scan_result.get('peak_rss_bytes'),
                                                error=scan_result.get('error')))
            if profile_state['mode'] != 'off':
                note('PROFILE_MATCH', dict(job_key=profile_state['job_key'], lookup=profile_state['lookup'],
                                           record=profile_state['record'], rejected=profile_state['rejected']))
                if profile_state.get('preflight') is not None:
                    pre = profile_state['preflight']
                    note('PROFILE_PREFLIGHT', dict(fits=pre['fits'], planned=pre['planned'], seed=pre['seed'],
                                                   checks=pre['checks']))
                if profile_state.get('seed'):
                    note('PROFILE_SEEDED', dict(seed=profile_state['seed'], ceiling=profile_state['ceiling'],
                                                source=profile_state['plan']['source']))
            ledger = Ledger(frames, retries=0)  # Unknown worker failures stop; capacity refusals requeue separately.
            if os.sched_getaffinity(0) != initial_cpus:
                raise SystemExit('unexpected CPU affinity change before worker launch; inspect launch environment')
            pool_started = time.monotonic()
            summary = run_pool(opts, policy, scene, identity['id'], ledger, session, lock_fd, note,
                               admission=admission)
            try:
                # For links, also re-resolve Blender's indirect library paths;
                # those may be rebased relative to the main blend at load time.
                same_links = (not discovery['libraries'] or
                              (summary.get('stop') or '').startswith('Stopped (safety)') or
                              inspect_scene(opts.blender, scene) == inputs.inventory)
                unchanged = same_links and inputs.snapshot(settings) == identity and inputs.discovery() == discovery
            except (OSError, ValueError, RuntimeError):
                unchanged = False
            if not unchanged:
                atomic_json(out/'INVALIDATED.json', dict(reason='input changed during rendering'))
                if not (summary['stop'] or '').startswith('Stopped (safety)'):
                    summary['stop'] = 'render input changed'
            complete = set(ledger.done) == set(frames) and not summary['stop']
            # Wall clock from supervisor start (after interpreter start-up) to the manifest:
            # input inspection and hashing, pool, and the post-run input re-check.
            wall = time.monotonic() - main_started
            summary.setdefault('throughput', {}).update(
                wall_seconds=wall, startup_seconds=pool_started - main_started,
                finalize_seconds=(wall - (pool_started - main_started) - summary['elapsed_seconds']
                                  if 'elapsed_seconds' in summary else None),
                fps_wall=round(len(ledger.done) / wall, 4) if ledger.done and wall > 0 else None)
            try:
                profile_path = write_profile(opts, profile_state, summary, ledger, session, out,
                                             identity['id'], complete)
                if profile_path is not None:
                    note('PROFILE_WRITTEN', dict(path=str(profile_path), layout=profile_state['written_layout'],
                                                 converged=profile_state['written_states'],
                                                 drift=profile_state['drift']))
            except (OSError, ValueError, TypeError, KeyError) as exc:
                profile_state['write_error'] = str(exc)
                note('PROFILE_WRITE_FAILED', str(exc))
            run_dataset = None
            if dataset_on:
                try:
                    from arp import job_profiles as jp, run_dataset as rd
                    adm = summary.get('worker_admission') or {}
                    tail = adm.get('profile_tail') or {}
                    requested = profile_state.get('ceilings') or dict(admission.layout)
                    labels = dict(layout=tail.get('layout'), fps=tail.get('fps'), window=tail.get('window'),
                                  ceilings=dict(admission.layout), requested_ceilings=requested,
                                  states=jp.converged_states(adm, profile_state.get('plan'), requested,
                                                             admission.required))
                    record = rd.build_record(
                        identity_id=identity['id'], profile_identity_id=profile_identity_id,
                        job_key=profile_state.get('job_key') or jp.job_key(scene, getattr(opts, 'profile_key', None)),
                        effective=effective, discovery=discovery,
                        context=rd.host_context(policy, admission.layout), scan_result=scan_result,
                        summary=summary, complete=complete, profile_state=profile_state, labels=labels,
                        wall_seconds=time.monotonic() - main_started)
                    path = rd.write_record(record, getattr(opts, 'dataset_dir', None))
                    run_dataset = dict(path=str(path), scan_status=scan_result.get('status'),
                                       scan_seconds=scan_result.get('seconds'))
                    note('DATASET_WRITTEN', run_dataset)
                except (OSError, ValueError, TypeError, KeyError) as exc:
                    run_dataset = dict(error=str(exc))
                    note('DATASET_WRITE_FAILED', str(exc))
            job_profile = {k: v for k, v in profile_state.items() if k != 'record_data'}
            manifest = dict(schema='arp-3', identity=identity, frames=[ledger.done[k] for k in sorted(ledger.done)],
                            frames_expected=len(frames), complete=complete, asset_inspection_seconds=asset_seconds,
                            job_profile=job_profile, run_dataset=run_dataset, **summary)
            atomic_json(session/'manifest.json', manifest)
            atomic_json(out/'manifest.json', manifest)
            note('COMPLETE' if complete else 'INCOMPLETE', summary)
            return 0 if complete else 1
