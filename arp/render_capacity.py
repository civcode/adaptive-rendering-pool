"""Read-only HIP process memory observations and explicit capacity refusal protocol."""
import json
import math
import re
import subprocess
from arp.render_scheduler import normalize_bdf

# Only device-specific OOM indications, not arbitrary RuntimeErrors,
# host allocation failures, generic 'render not finished', or driver resets.
HIP_OOM = re.compile(r'\bhipErrorOutOfMemory\b|\bHIP\s+(?:error\s*:?\s*)?out of memory\b', re.I)
NVIDIA_OOM = re.compile(r'\b(?:CUDA_ERROR_OUT_OF_MEMORY|cudaErrorMemoryAllocation|OPTIX_ERROR_MEMORY_ALLOCATION_FAILED)\b|\b(?:CUDA|OptiX) (?:error\s*:?\s*)?out of (?:device )?memory\b|\bout of memory in cu(?:MemAlloc\w*|ArrayCreate\w*)\b', re.I)
FAULT = re.compile(r'GPU reset|resetting GPU|device lost|device has been lost|GPU fault|GPU hang|illegal (?:memory )?address|uncorrectable|fatal hardware|thermal shutdown|\bXid\b|launch (?:failed|timeout)|fell off the bus', re.I)


def is_hip_oom(error):
    return isinstance(error, RuntimeError) and bool(HIP_OOM.search(str(error))) and not FAULT.search(str(error))


def oom_kind(error, backend):
    if backend == 'HIP' and is_hip_oom(error):
        return 'hip-oom'
    if (backend == 'OPTIX' and isinstance(error, RuntimeError)
            and NVIDIA_OOM.search(str(error)) and not FAULT.search(str(error))):
        return 'optix-oom'
    return None


def memory_bytes(raw):
    # amd-smi process vram_mem is a byte count in the existing measurement
    # format. If the CLI includes units, accept only explicitly known units.
    if type(raw) is int and raw >= 0:
        return raw
    if isinstance(raw, dict):
        unit = raw.get('unit')
        # amd-smi formats bytes with binary steps under KB/MB/GB labels.
        scale = {'B': 1, 'bytes': 1, 'KB': 2**10, 'MB': 2**20, 'GB': 2**30,
                 'KiB': 1024, 'MiB': 2**20, 'GiB': 2**30}.get(unit)
        value = raw.get('value')
        if scale is not None and type(value) is int and value >= 0:
            return value * scale
    return None


def parse_process_memory(listing, data):
    """Return exact BDF -> PID -> bytes (None means unknown size, not absent)."""
    if not isinstance(listing, list) or not isinstance(data, list):
        raise ValueError('unknown AMD process telemetry schema')
    indexes = {}
    for d in listing:
        idx, bdf = str(d['gpu']), normalize_bdf(d['bdf'])
        if idx in indexes or bdf in indexes.values():
            raise ValueError('ambiguous AMD device inventory')
        indexes[idx] = bdf
    result = {}
    for gpu in data:
        bdf = indexes[str(gpu['gpu'])]
        if bdf in result or not isinstance(gpu['process_list'], list):
            raise ValueError('ambiguous AMD process telemetry')
        bucket = result[bdf] = {}
        for entry in gpu['process_list']:
            if isinstance(entry, str):
                continue  # kernel-only entries in the established CLI format
            info = entry.get('process_info') if isinstance(entry, dict) else None
            if not isinstance(info, dict):
                # amd-smi >= 27 also reports kernel-only/unattributable processes as
                # {"process_info": "<name>"}. They have no PID, so they cannot be attributed
                # to a worker; skipping them keeps the owned-process map exact.
                continue
            pid = int(info['pid'])
            if pid <= 0 or pid in bucket:
                raise ValueError('ambiguous AMD process identity')
            bucket[pid] = memory_bytes((info.get('memory_usage') or {}).get('vram_mem'))
    return result


def process_vram_snapshot(run=subprocess.run, listing=None):
    """BDF -> PID -> bytes from `amd-smi process`, or None on any failure.

    With an `AmdListing`, the GPU index listing is reused across calls and
    re-listed once when the process report names an unknown index.
    """
    from arp.render_scheduler import AmdListing
    cache = listing or AmdListing()
    options = dict(capture_output=True, text=True, timeout=3, check=True)
    try:
        processes = json.loads(run(['amd-smi', 'process', '--json'], **options).stdout)
        try:
            return parse_process_memory(cache.get(run, **options), processes)
        except KeyError:
            cache.invalidate()
            return parse_process_memory(cache.get(run, **options), processes)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        cache.invalidate()
        return None


def is_capacity_reading(reading, bdf, backend='HIP'):
    unit = {'HIP': 'MiB', 'OPTIX': 'MiB'}.get(backend)
    if (not unit or not isinstance(reading, dict) or reading.get('bdf') != bdf
            or reading.get('unit') != unit or reading.get('passes') is not False
            or (backend == 'OPTIX' and reading.get('backend') != 'nvidia')):
        return False
    free, minimum = reading.get('free'), reading.get('minimum_requested')
    return (type(free) in (int, float) and type(minimum) in (int, float)
            and math.isfinite(free) and math.isfinite(minimum) and 0 <= free < minimum)


class CapacityUnavailable(RuntimeError):
    def __init__(self, reading):
        super().__init__('GPU preflight declined current free memory')
        self.reading = reading


def capacity_refusal(record, *, worker, pid, bdf, identity, token, returncode, backend='HIP'):
    """A trusted owned worker must explicitly identify a handled capacity failure."""
    return (returncode in (0, 1) and isinstance(record, dict)
            and record.get('worker') == worker and record.get('pid') == pid
            and record.get('bdf') == bdf and record.get('identity') == identity
            and type(record.get('token')) is int and record['token'] == token
            and record.get('backend', 'HIP') == backend
            and (((record.get('kind') == 'launch-preflight' and token == 0)
                  or (record.get('kind') == 'batch-preflight' and token > 0))
                 and is_capacity_reading(record.get('detail'), bdf, backend)
                 or (record.get('kind') in ('hip-oom', 'optix-oom') and isinstance(record.get('detail'), str)
                     and oom_kind(RuntimeError(record['detail']), backend) == record['kind'])))
