"""Read-only per-BDF AMDGPU measurements, intended for a background sampler.

The kernel amdgpu thermal documentation defines power1_average in microwatts
as average SoC power, and GPU/memory busy as SMU activity percentages. DPM
clock files report the current active level in MHz, not necessarily a measured
instantaneous clock. No output is used for control.
"""
from pathlib import Path
import math
import re
import subprocess
import time

from showcase.render_nvidia_telemetry import _query, _rows, parse_inventory


def _number(path, scale=1, minimum=0, maximum=None):
    try:
        value = int(path.read_text().strip()) * scale
        if value < minimum or (maximum is not None and value > maximum):
            return None, 'out-of-range'
        return value, None
    except (OSError, ValueError):
        return None, 'unavailable-or-invalid'


def _clock(path):
    try:
        lines = [line for line in path.read_text().splitlines() if '*' in line]
        if len(lines) != 1:
            return None, 'missing-or-ambiguous-active-level'
        match = re.search(r'\b(\d+(?:\.\d+)?)\s*mhz\b', lines[0], re.I)
        if not match:
            return None, 'invalid-active-level'
        return float(match.group(1)), None
    except OSError:
        return None, 'unavailable'


def sample_bdf(bdf, root=Path('/sys/bus/pci/devices')):
    device = Path(root) / bdf
    start = time.monotonic()
    sensors = list((device/'hwmon').glob('hwmon*/power1_average'))
    errors = {}
    result = {'bdf': bdf, 'power_source': 'amdgpu hwmon power1_average',
              'power_domain': None}
    if len(sensors) == 1:
        result['power_w'], err = _number(sensors[0], 1e-6)
        try:
            result['power_domain'] = sensors[0].with_name('power1_label').read_text().strip() or None
        except OSError:
            pass
    else:
        result['power_w'], err = None, 'missing-or-ambiguous-sensor'
    if err:
        errors['power_w'] = err
    for key, name in [('gpu_busy_percent', 'gpu_busy_percent'), ('mem_busy_percent', 'mem_busy_percent')]:
        result[key], err = _number(device/name, maximum=100)
        if err:
            errors[key] = err
    for key, name in [('sclk_mhz', 'pp_dpm_sclk'), ('mclk_mhz', 'pp_dpm_mclk')]:
        result[key], err = _clock(device/name)
        if err:
            errors[key] = err
    total, e1 = _number(device/'mem_info_vram_total')
    used, e2 = _number(device/'mem_info_vram_used')
    if e1 or e2 or used > total:
        result['free_vram_bytes'] = None
        errors['free_vram_bytes'] = 'unavailable-or-invalid'
    else:
        result['free_vram_bytes'] = total-used
    result['errors'] = errors
    result['sample_started_monotonic'] = start
    result['sample_finished_monotonic'] = time.monotonic()
    return result


def sample_nvidia(bdfs, run=subprocess.run):
    start = time.monotonic()
    keys = ('gpu_busy_percent', 'mem_busy_percent', 'power_w', 'sclk_mhz', 'mclk_mhz')
    values = {}
    try:
        text = _query('--query-gpu=uuid,pci.bus_id,memory.free,utilization.gpu,utilization.memory,power.draw,clocks.gr,clocks.mem', run)
        rows = _rows(text, 8)
        inventory = parse_inventory('\n'.join(','.join(row[:3]) for row in rows))
        values = {b: (entry['free_bytes'], *row[3:]) for (b, entry), row in zip(inventory.items(), rows)}
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    end = time.monotonic()
    output = {}
    for b in bdfs:
        row = dict(bdf=b, power_source='nvidia-smi power.draw', power_domain='NVIDIA board',
                   sample_started_monotonic=start, sample_finished_monotonic=end, errors={})
        data = values.get(b, (None,)*6)
        row['free_vram_bytes'] = data[0]
        if data[0] is None:
            row['errors']['free_vram_bytes'] = 'unavailable-or-invalid'
        for k, s in zip(keys, data[1:]):
            try:
                value = float(s)
                if not math.isfinite(value) or value < 0 or (k.endswith('_percent') and value > 100):
                    raise ValueError('invalid metric')
                row[k] = value
            except (TypeError, ValueError):
                row[k] = None
                row['errors'][k] = 'unavailable-or-invalid'
        output[b] = row
    return output


def sample_devices(bdfs, nvidia=()):
    result = {b: sample_bdf(b) for b in sorted(set(bdfs)-set(nvidia))}
    if nvidia:
        result.update(sample_nvidia(sorted(nvidia)))
    return result
