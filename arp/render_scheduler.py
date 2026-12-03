"""Device identity, vendor memory measurements, eligibility and frame-range parsing."""
import json
import math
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
    min_free_mib: int  # binary MiB for every vendor
    enabled: bool = True
    note: str = ''

    @staticmethod
    def from_config(raw):
        return Device(raw['name'], normalize_bdf(raw['bdf']), raw['backend'], raw['vendor'],
                      int(raw.get('min_free_mib', 512)), bool(raw.get('enabled', True)),
                      raw.get('note', ''))


class AmdListing:
    """Cache of `amd-smi list --json` (GPU index <-> PCI BDF) for one ARP session.

    The listing is static while devices stay bound, so periodic probes reuse it
    instead of starting another amd-smi process. A reading that names an index
    missing from the cached listing re-lists once; `invalidate` forces a re-list.
    Use one instance per probing thread.
    """
    def __init__(self):
        self.rows = None

    def get(self, run, **kwargs):
        if self.rows is None:
            self.rows = json.loads(run(['amd-smi', 'list', '--json'], **kwargs).stdout)
        return self.rows

    def invalidate(self):
        self.rows = None


def amd_measurements(run=subprocess.run, listing=None):
    """AMD devices with vendor-reported PCI identity and free memory."""
    cache = listing or AmdListing()
    options = dict(capture_output=True, text=True, timeout=120)
    metric = json.loads(run(['amd-smi', 'metric', '--mem-usage', '--json'], **options).stdout)
    listing = cache.get(run, **options)
    if {str(g['gpu']) for g in metric.get('gpu_data', [])} - {str(d['gpu']) for d in listing}:
        cache.invalidate()
        listing = cache.get(run, **options)
    free = {}
    for gpu in metric.get('gpu_data', []):
        usage = gpu.get('mem_usage', {})
        entry = usage.get('free_vram', {})
        # amd-smi labels memory 'MB' but computes bytes // 2**20 (binary MiB); see docs/gpu_rendering.md.
        free[gpu['gpu']] = entry.get('value') if entry.get('unit') == 'MB' else None
    out = []
    for device in listing:
        out.append(dict(index=device['gpu'], bdf=normalize_bdf(device['bdf']),
                        name=device.get('market_name') or device.get('name') or 'AMD GPU',
                        free_mib=free.get(device['gpu']), unit='MiB', used_mib=None, total_mib=None))
    return out


def nvidia_measurements(run=subprocess.run):
    text = run(['nvidia-smi', '--query-gpu=index,pci.bus_id,name,memory.total,memory.free',
                '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=120).stdout
    out = []
    for line in text.strip().splitlines():
        index, bus, name, total, free = [x.strip() for x in line.split(',')]
        out.append(dict(index=int(index), bdf=normalize_bdf(bus), name=name, free_mib=int(free), unit='MiB', total_mib=int(total)))
    return out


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
        expected_unit = 'MiB'
        unit = found.get('unit', expected_unit)
        if unit != expected_unit:
            rejected.append((device, 'invalid vendor memory unit')); continue
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value < 0:
            rejected.append((device, 'invalid free memory measurement')); continue
        if value < device.min_free_mib:
            rejected.append((device, 'free memory %d %s is below the %d %s threshold' % (value, unit, device.min_free_mib, unit))); continue
        allowed.append((device, 'eligible: %s backend, %d %s free' %
                        (device.backend, value, unit), found))
    return allowed, rejected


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
