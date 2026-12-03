"""Resource-aware device eligibility and frame work units."""
import json
import os
import re
import subprocess
from dataclasses import dataclass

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
    note: str = ''

    @staticmethod
    def from_config(raw):
        return Device(raw['name'], normalize_bdf(raw['bdf']), raw['backend'], raw['vendor'],
                      int(raw.get('min_free_mib', 512)), bool(raw.get('enabled', True)),
                      raw.get('note', ''))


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


def eligibility(policy, measurements):
    """Decide which configured devices may render, with an explicit reason each."""
    allowed, rejected = [], []
    for raw in policy['devices']:
        device = Device.from_config(raw)
        matches = [d for d in measurements.get(device.vendor, []) if d['bdf'] == device.bdf]
        if len(matches) > 1:
            rejected.append((device, 'vendor enumeration did not identify PCI uniquely')); continue
        found = matches[0] if matches else None
        if found is None:
            rejected.append((device, 'vendor enumeration does not list PCI %s' % device.bdf)); continue
        if not device.enabled:
            rejected.append((device, 'disabled by policy: %s' % (device.note or 'no note'))); continue
        if found.get('free_mib') is None:
            rejected.append((device, 'vendor tool did not report free memory')); continue
        value = found['free_mib']
        expected_unit = 'MB' if device.vendor == 'amd' else 'MiB'
        unit = found.get('unit', expected_unit)
        if unit != expected_unit:
            rejected.append((device, 'invalid vendor memory unit')); continue
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not __import__('math').isfinite(value) or value < 0:
            rejected.append((device, 'invalid free memory measurement')); continue
        if value < device.min_free_mib:
            rejected.append((device, 'free memory %d %s is below the %d %s threshold' % (value, unit, device.min_free_mib, unit))); continue
        allowed.append((device, 'eligible: %s backend, %d %s free' %
                        (device.backend, value, unit), found))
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


def merge_manifests(manifests, scene, device_summary, policy):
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
                devices=device_summary, frames=ordered, duplicate_frames=duplicates,
                seconds_total=sum(f.get('seconds', 0) for f in ordered),
                median_seconds_per_frame=sorted(f.get('seconds', 0) for f in ordered)[len(ordered)//2] if ordered else None)
