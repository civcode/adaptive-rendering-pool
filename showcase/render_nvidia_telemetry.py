"""Read-only NVIDIA inventory and compute-residency observations.

Call this adapter in a bounded background sampler, not the frame-lease
hot loop. A failed query raises;
it must not be interpreted as a successful empty process list.
"""
import csv
import io
import re
import subprocess
import time

from showcase.render_scheduler import normalize_bdf

MIB = 1 << 20
UUID = re.compile(r'^GPU-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', re.I)


def _rows(text, columns):
    if not isinstance(text, str):
        raise ValueError('NVIDIA query result is not text')
    rows = list(csv.reader(io.StringIO(text), skipinitialspace=True))
    if any(len(row) != columns for row in rows):
        raise ValueError('invalid NVIDIA CSV column count')
    return [[x.strip() for x in row] for row in rows]


def _uuid(value):
    if not UUID.fullmatch(value):
        raise ValueError('invalid or unsupported NVIDIA GPU UUID')
    return value.lower()


def _mib(value, *, free):
    if value in ('N/A', '[Not Supported]', '[Not Found]', '[Unknown Error]'):
        return None
    if not value.isascii() or not value.isdecimal():
        raise ValueError('invalid NVIDIA memory value')
    n = int(value)
    # CLI FB values are rounded; free is bounded down, resident size up.
    return max(0, n-1)*MIB if free else (n+1)*MIB


def parse_inventory(text):
    """Strictly map exact canonical BDF to UUID and conservative free bytes."""
    out = {}
    identities = set()
    for uuid, bdf, free in _rows(text, 3):
        uuid, bdf = _uuid(uuid), normalize_bdf(bdf)
        if not re.fullmatch(r'[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.0', bdf):
            raise ValueError('unsupported NVIDIA PCI identity')
        if bdf in out or uuid in identities:
            raise ValueError('ambiguous NVIDIA PCI/UUID mapping')
        identities.add(uuid)
        out[bdf] = {'uuid': uuid, 'free_bytes': _mib(free, free=True)}
    return out


def parse_compute_processes(text, inventory):
    """BDF -> PID -> conservative bytes or None for unknown size.

    This is only compute-context telemetry, not a graphics-process inventory.
    Empty successful output means no *reported compute contexts*, not that all
    device allocations have disappeared. Unknown UUIDs/duplicates fail closed.
    """
    if not isinstance(inventory, dict):
        raise ValueError('NVIDIA inventory required')
    by_uuid = {}
    for bdf, entry in inventory.items():
        canonical, uuid = normalize_bdf(bdf), _uuid(entry['uuid'])
        if canonical != bdf or uuid in by_uuid:
            raise ValueError('ambiguous NVIDIA inventory')
        by_uuid[uuid] = bdf
    out = {bdf: {} for bdf in inventory}
    for uuid, pid, size in _rows(text, 3):
        uuid = _uuid(uuid)
        if uuid not in by_uuid or not pid.isascii() or not pid.isdecimal() or int(pid) <= 0:
            raise ValueError('unknown NVIDIA process identity')
        bucket = out[by_uuid[uuid]]
        pid = int(pid)
        if pid in bucket:
            raise ValueError('duplicate NVIDIA compute PID')
        bucket[pid] = _mib(size, free=False)
    return out


def query_inventory(run=subprocess.run):
    return parse_inventory(_query('--query-gpu=uuid,pci.bus_id,memory.free', run))


def _query(field, run):
    result = run(['nvidia-smi', field, '--format=csv,noheader,nounits'],
                 capture_output=True, text=True, timeout=3, check=True)
    if result.stderr.strip():
        raise ValueError('NVIDIA query reported a diagnostic on stderr')
    return result.stdout


def snapshot(run=subprocess.run, clock=time.monotonic):
    """Return timed inventory and compute processes, or raise on any failure.

    Two queries are not an atomic snapshot. Callers must bound sample age,
    verify exact identity on each poll, and combine a fresh post-exit absence
    with independently observed device headroom before confirming release.
    """
    started = clock()
    inventory = query_inventory(run)
    processes = parse_compute_processes(_query('--query-compute-apps=gpu_uuid,pid,used_gpu_memory', run), inventory)
    return {'started': started, 'finished': clock(), 'inventory': inventory,
            'compute_processes': processes}
