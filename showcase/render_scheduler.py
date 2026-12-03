"""Resource-aware render scheduling: Strata-aware device eligibility and work units.

Pure logic plus narrow host probes. Process identity comes from configured exact
paths and arguments, never from a guessed process name. The telemetry monitor is
explicitly separated from the inference engine.
"""
import json
import os
import re
import subprocess
from dataclasses import dataclass, field

PRESENT, ABSENT, UNKNOWN = 'present', 'confirmed_absent', 'unknown'
BDF = re.compile(r'^([0-9a-f]{1,8}):([0-9a-f]{2}):([0-9a-f]{2})\.([0-9])$')


def normalize_bdf(value):
    """Accept AMD style 0000:03:00.0 and NVIDIA style 00000000:04:00.0."""
    m = BDF.match(str(value).strip().lower())
    if not m: raise ValueError('not a PCI domain:bus:device.function: %r' % value)
    return '%04x:%s:%s.%s' % (int(m.group(1), 16), m.group(2), m.group(3), m.group(4))


@dataclass
class Device:
    name: str
    bdf: str
    backend: str
    vendor: str
    min_free_mib: int
    enabled: bool = True
    excluded_when: tuple = ()
    note: str = ''

    @staticmethod
    def from_config(raw):
        return Device(raw['name'], normalize_bdf(raw['bdf']), raw['backend'], raw['vendor'],
                      int(raw.get('min_free_mib', 512)), bool(raw.get('enabled', True)),
                      tuple(raw.get('excluded_when', ())), raw.get('note', ''))


@dataclass
class ProcessInfo:
    pid: int
    argv: list
    exe: str | None
    readable: bool = True
    unreadable_reason: str = ''


@dataclass
class Detection:
    state: str
    engine: list = field(default_factory=list)
    monitor: list = field(default_factory=list)
    unresolved: list = field(default_factory=list)
    scanned_processes: int = 0
    evidence: list = field(default_factory=list)

    @property
    def eligible_for_nvidia(self):
        return self.state == ABSENT


def _fnmatch(pattern, path):
    import fnmatch
    return fnmatch.fnmatch(path, pattern)


def classify_processes(processes, identity):
    """Classify processes as engine, telemetry monitor or unrelated, using config identity.

    Script identity is matched against every argv entry and the executable link,
    because an engine is commonly launched as `python <script>` or `venv/bin/python
    serve/server.py --engine strata`.
    """
    servers = identity.get('engine_servers', [])
    executables = identity.get('engine_executables', [])
    markers = identity.get('engine_arg_markers', [])
    monitors = identity.get('telemetry_monitor_paths', [])
    out = Detection(ABSENT)
    for p in processes:
        out.scanned_processes += 1
        if not p.readable:
            out.unresolved.append(p); continue
        candidates = list(p.argv) + ([p.exe] if p.exe else [])
        if any(_fnmatch(pattern, candidate) for pattern in monitors for candidate in candidates):
            out.monitor.append(p); continue
        native = any(_fnmatch(pattern, candidate) for pattern in executables for candidate in candidates)
        server_specs = [s for s in servers if any(_fnmatch(s['path'], candidate) for candidate in candidates)]
        server_ok = any(all(any(token == argument for argument in p.argv) for token in s.get('required_args', ()))
                        for s in server_specs)
        marker = any(marker_text in ' '.join(p.argv) for marker_text in markers)
        if native or server_ok or marker:
            out.engine.append(p)
            out.evidence.append('pid %d engine identity: %s' % (p.pid, ' '.join(p.argv)[:160] or p.exe or 'unreadable name'))
        elif server_specs:
            out.unresolved.append(p)
            out.evidence.append('pid %d matches an engine path but not its engine arguments' % p.pid)
    if out.engine: out.state = PRESENT
    elif out.unresolved: out.state = UNKNOWN
    else: out.state = ABSENT
    return out


def scan_processes(proc_root='/proc'):
    """Read-only /proc scan. Unreadable entries are reported, not assumed absent."""
    out = []
    try:
        entries = sorted(int(x) for x in os.listdir(proc_root) if x.isdigit())
    except OSError as error:
        return [], 'cannot list %s: %s' % (proc_root, error)
    for pid in entries:
        argv, exe, readable, reason = [], None, True, ''
        try:
            with open('%s/%d/cmdline' % (proc_root, pid), 'rb') as handle:
                argv = [x for x in handle.read().split(b'\0') if x]
            argv = [x.decode('utf-8', 'replace') for x in argv]
        except FileNotFoundError:
            # Process exited between directory enumeration and read.
            if not os.path.exists('%s/%d' % (proc_root, pid)):
                continue
            readable = False; reason = 'cmdline vanished'
        except OSError as error:
            readable = False; reason = 'cmdline: %s' % error
        try:
            exe = os.readlink('%s/%d/exe' % (proc_root, pid))
        except OSError as error:
            if not argv: reason += ' exe: %s' % error
        out.append(ProcessInfo(pid, argv, exe, readable, reason))
    return out, ''


def amd_measurements(run=subprocess.run):
    """AMD devices with vendor-reported PCI identity and free memory."""
    listing = json.loads(run(['amd-smi', 'list', '--json'], capture_output=True, text=True, timeout=120).stdout)
    metric = json.loads(run(['amd-smi', 'metric', '--mem-usage', '--json'], capture_output=True, text=True, timeout=120).stdout)
    free = {}
    for gpu in metric.get('gpu_data', []):
        usage = gpu.get('mem_usage', {})
        entry = usage.get('free_vram', {})
        free[gpu['gpu']] = entry.get('value') if entry.get('unit') == 'MB' else None
    out = []
    for device in listing:
        out.append(dict(index=device['gpu'], bdf=normalize_bdf(device['bdf']),
                        name=device.get('market_name') or device.get('name') or 'AMD GPU',
                        free_mib=free.get(device['gpu']), unit='MB', used_mib=None, total_mib=None))
    return out


def nvidia_measurements(run=subprocess.run):
    text = run(['nvidia-smi', '--query-gpu=index,pci.bus_id,name,memory.total,memory.free',
                '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=120).stdout
    out = []
    for line in text.strip().splitlines():
        index, bus, name, total, free = [x.strip() for x in line.split(',')]
        out.append(dict(index=int(index), bdf=normalize_bdf(bus), name=name, free_mib=int(free), unit='MiB', total_mib=int(total)))
    return out


def measure_devices(amd=None, nvidia=None, run=subprocess.run):
    """Vendor-enumerated devices only; a missing NVIDIA device means NVIDIA absent."""
    devices = {'amd': amd if amd is not None else amd_measurements(run)}
    try:
        devices['nvidia'] = nvidia if nvidia is not None else nvidia_measurements(run)
    except Exception as error:
        devices['nvidia'] = []
        devices['nvidia_error'] = str(error)
    return devices


def eligibility(policy, detection, measurements):
    """Decide which configured devices may render, with an explicit reason each."""
    allowed, rejected = [], []
    state = detection.state
    for raw in policy['devices']:
        device = Device.from_config(raw)
        found = next((d for d in measurements.get(device.vendor, []) if d['bdf'] == device.bdf), None)
        if found is None:
            rejected.append((device, 'vendor enumeration does not list PCI %s' % device.bdf)); continue
        if not device.enabled:
            rejected.append((device, 'disabled by policy: %s' % (device.note or 'no note'))); continue
        if state != ABSENT and 'strata_present_or_unknown' in device.excluded_when:
            rejected.append((device, 'Strata is %s and this device is excluded unless Strata is confirmed absent' % state)); continue
        if found.get('free_mib') is None:
            rejected.append((device, 'vendor tool did not report free memory')); continue
        value = found['free_mib']
        unit = found.get('unit', 'MiB')
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not __import__('math').isfinite(value) or value < 0:
            rejected.append((device, 'invalid free memory measurement')); continue
        if value < device.min_free_mib:
            rejected.append((device, 'free memory %d %s is below the %d %s threshold' % (value, unit, device.min_free_mib, unit))); continue
        allowed.append((device, 'eligible: %s backend, %d %s free, Strata %s' %
                        (device.backend, value, unit, state), found))
    return allowed, rejected


def thread_budget(workers, total_logical=30, physical_cores=None, per_worker=None):
    """Explicit per-worker override, otherwise divide the logical thread total."""
    if workers < 1: raise ValueError('at least one worker is required')
    if total_logical < workers: raise ValueError('fewer logical threads than workers')
    if per_worker is not None:
        if per_worker < 1 or per_worker*workers > total_logical:
            raise ValueError('per-worker threads %d do not fit %d workers in %d threads' % (per_worker, workers, total_logical))
        return [per_worker]*workers
    share = total_logical//workers
    if physical_cores and share > physical_cores and workers*physical_cores >= total_logical:
        # Never give one worker more than the physical core count while another starves.
        share = max(1, total_logical//workers)
    return [share]*(workers-1) + [total_logical-share*(workers-1)]


def parse_frames(spec):
    """Canonical scene frame IDs from '1-120,140' style specifications."""
    frames = []
    for part in str(spec).split(','):
        part = part.strip()
        if not part: continue
        if '-' in part:
            a, b = part.split('-', 1)
            frames.extend(range(int(a), int(b)+1))
        else: frames.append(int(part))
    if not frames or min(frames) < 1: raise ValueError('invalid frame specification: %r' % spec)
    return sorted(set(frames))


def split_batches(frames, batch_frames):
    """Contiguous batches that preserve canonical scene frame ordering."""
    frames = sorted(int(f) for f in frames)
    if batch_frames < 1: raise ValueError('batch size must be positive')
    return [frames[i:i+batch_frames] for i in range(0, len(frames), batch_frames)]


def plan_assignments(frames, devices, batch_frames=120, rotation=0):
    """Assign each frame to exactly one device; devices round-robin over batches."""
    if not devices: raise ValueError('no eligible device')
    batches = split_batches(frames, batch_frames)
    assignments = {}
    for i, batch in enumerate(batches):
        device = devices[(i+rotation) % len(devices)]
        assignments.setdefault(device.bdf, []).extend(batch)
    assigned = sorted(f for batch in assignments.values() for f in batch)
    if assigned != sorted(frames): raise AssertionError('work units are not disjoint and complete')
    return assignments


def read_manifest(path):
    return json.loads(open(path).read()) if os.path.exists(path) else None


def completed_frames(manifests):
    done = set()
    for manifest in manifests:
        if not manifest: continue
        for frame in manifest.get('frames', []):
            if frame.get('path') and frame.get('status', 'rendered') == 'rendered' and frame.get('frame_id'):
                done.add(int(frame['frame_id']))
    return done


def pending_frames(frames, manifests):
    done = completed_frames(manifests)
    return [f for f in sorted(set(int(x) for x in frames)) if f not in done]


def verify_manifest(manifest, expected, width, height):
    """Fail on missing, duplicate, zero-byte or wrong-resolution frames before encoding."""
    frames = manifest.get('frames', [])
    ids = [int(f['frame_id']) for f in frames]
    counts = {i: ids.count(i) for i in set(ids)}
    problems = dict(missing=sorted(set(int(x) for x in expected)-set(ids)),
                    duplicates=sorted(i for i, c in counts.items() if c > 1),
                    unexpected=sorted(set(ids)-set(int(x) for x in expected)),
                    zero_or_missing_file=[], wrong_resolution=[], not_decodeable=[])
    for frame in frames:
        path = frame.get('path')
        if not path or not os.path.exists(path) or os.path.getsize(path) == 0:
            problems['zero_or_missing_file'].append(int(frame['frame_id'])); continue
        if not frame.get('decode_ok', True): problems['not_decodeable'].append(int(frame['frame_id']))
        if (int(frame.get('width', 0)), int(frame.get('height', 0))) != (int(width), int(height)):
            problems['wrong_resolution'].append(int(frame['frame_id']))
    problems = {k: sorted(v) for k, v in problems.items()}
    problems['complete'] = not any(problems[k] for k in ('missing', 'duplicates', 'unexpected',
                                                         'zero_or_missing_file', 'wrong_resolution', 'not_decodeable'))
    problems['frames_expected'] = len(set(int(x) for x in expected)); problems['frames_recorded'] = len(ids)
    return problems


def merge_manifests(manifests, scene, device_summary, detection, policy):
    """Combine worker manifests. A stopped run can leave a manifest whose frames were
    re-rendered by a later worker, so a duplicate is resolved by keeping the copy whose
    file actually exists, and the collision is recorded rather than treated as fatal."""
    frames = {}
    duplicates = []
    for manifest in manifests:
        if not manifest: continue
        for frame in manifest.get('frames', []):
            frame = dict(frame); frame.setdefault('worker', manifest.get('worker'))
            frame_id = int(frame['frame_id'])
            kept = frames.get(frame_id)
            if kept is None:
                frames[frame_id] = frame
                continue
            duplicates.append(dict(frame_id=frame_id, kept=kept.get('worker'), candidate=frame.get('worker')))
            if os.path.exists(str(frame.get('path', ''))) and not os.path.exists(str(kept.get('path', ''))):
                frames[frame_id] = frame
    ordered = [frames[k] for k in sorted(frames)]
    return dict(schema='render-batch-1', scene=scene, policy=policy.get('policy_version'),
                strata=dict(state=detection.state, evidence=detection.evidence[:12],
                            engine=[p.pid for p in detection.engine], monitor=[p.pid for p in detection.monitor]),
                devices=device_summary, frames=ordered, duplicate_frames=duplicates,
                seconds_total=sum(f.get('seconds', 0) for f in ordered),
                median_seconds_per_frame=sorted(f.get('seconds', 0) for f in ordered)[len(ordered)//2] if ordered else None)
