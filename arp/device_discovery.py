"""Read-only vendor enumeration, never an authorization to render.

Inventory alone cannot prove dedicated VRAM, Cycles compatibility or live
availability. Generate disabled candidates for operator review; the normal
supervisor and worker still perform all existing safety and identity checks.
"""
import csv
import io
import json
from pathlib import Path
import subprocess
import sys

from arp.render_elastic import BDF_PATTERN
from arp.render_scheduler import normalize_bdf


def _command(run, args):
    return run(args, check=True, capture_output=True, text=True, timeout=10).stdout


def _amd(run):
    rows = json.loads(_command(run, ['amd-smi', 'list', '--json']))
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('expected AMD GPU list')
    return [(row['bdf'], row.get('market_name') or row.get('name') or 'AMD GPU') for row in rows]


def _nvidia(run):
    rows = csv.reader(io.StringIO(_command(run, ['nvidia-smi', '--query-gpu=pci.bus_id,name',
                                                '--format=csv,noheader,nounits'])))
    return [(bus.strip(), name.strip()) for bus, name in rows]


def discover_policy(run=subprocess.run):
    """Return a versioned policy and diagnostics, without changing any files."""
    policy = json.loads(Path(__file__).with_name('default_policy.json').read_text())
    devices = {}
    ambiguous = set()
    diagnostics = []
    for vendor, backend, probe in (('amd', 'HIP', _amd), ('nvidia', 'OPTIX', _nvidia)):
        try:
            entries = probe(run)
            seen = set()
            for raw_bdf, name in entries:
                bdf = normalize_bdf(raw_bdf)
                if not BDF_PATTERN.fullmatch(bdf) or not isinstance(name, str) or not name.strip():
                    raise ValueError('invalid PCI identity or device name')
                if bdf in seen:
                    raise ValueError('duplicate PCI identity')
                seen.add(bdf)
            # Accept a vendor snapshot only after validating the whole response.
            for raw_bdf, name in entries:
                bdf = normalize_bdf(raw_bdf)
                if bdf in devices:
                    ambiguous.add(bdf)
                    diagnostics.append(f'Conflicting vendor identities at {bdf}; excluded')
                    continue
                devices[bdf] = dict(name=name, bdf=bdf, vendor=vendor, backend=backend,
                                    min_free_mib=512, enabled=False,
                                    note='Review dedicated memory and Cycles backend support before enabling. '
                                         'min_free_mib is decimal MB for AMD, MiB for NVIDIA.')
        except (OSError, ValueError, TypeError, KeyError, csv.Error, subprocess.SubprocessError) as exc:
            diagnostics.append(f'{vendor} inventory unavailable: {exc}')
    policy['devices'] = [devices[bdf] for bdf in sorted(devices.keys() - ambiguous)]
    return policy, diagnostics


def main():
    policy, diagnostics = discover_policy()
    for message in diagnostics:
        print(message, file=sys.stderr)
    if not policy['devices']:
        print('No uniquely identified GPU candidates; check vendor tools and drivers.', file=sys.stderr)
    print(json.dumps(policy, indent=2))
    return int(not policy['devices'])
