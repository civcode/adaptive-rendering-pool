"""Run dataset (experiment): one JSON record per ARP run, and an offline SQLite builder.

ARP writes the JSON records; they are the original data. `python -m arp.run_dataset sqlite`
rebuilds a derived SQLite file from them for analysis. See docs/proposals/run_dataset_ml.md.
Collection never fails a job: callers catch and note errors.
"""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import signal
import sqlite3
import subprocess
import tempfile
import time
import uuid

SCHEMA = 'arp-run-1'
DEFAULT_DIR = Path.home()/'.local/state/arp/dataset'
SCAN_PREFIX = 'ARP_SCENE_FEATURES_V1 '
SCAN_TIMEOUT = 300.
PACKAGE = Path(__file__).resolve().parent


def short_hash(text):
    return hashlib.sha256(str(text).encode()).hexdigest()[:16]


# ----- scene feature scan ------------------------------------------------------

def run_feature_scan(blender, scene, read_only_flags, timeout=SCAN_TIMEOUT, script=None,
                     clock=time.monotonic, sleep=time.sleep):
    """Run the read-only feature scan in background Blender; never raises.

    Returns dict(status, seconds, peak_rss_bytes, scan, error). Peak RSS comes from the
    child's own rusage (wait4). On timeout: SIGINT, then SIGTERM to our own child only.
    """
    script = script or PACKAGE/'scan_scene_features.py'
    command = [blender, *read_only_flags, str(scene), '--python-exit-code', '1', '--python', str(script)]
    started = clock()
    result = dict(status='error', seconds=None, peak_rss_bytes=None, scan=None, error=None)
    with tempfile.TemporaryFile('w+', errors='replace') as log:
        try:
            child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                     text=True, start_new_session=True)
        except OSError as exc:
            result['error'] = 'launch failed: %s' % exc
            return result
        status = rusage = None
        stage, stage_at = 0, None
        while True:
            pid, raw, usage = os.wait4(child.pid, os.WNOHANG)
            if pid:
                status, rusage = raw, usage
                child.returncode = os.waitstatus_to_exitcode(raw)
                break
            now = clock()
            if now - started >= timeout and (stage_at is None or now - stage_at >= 10):
                if stage < 2:
                    try:
                        os.kill(child.pid, (signal.SIGINT, signal.SIGTERM)[stage])
                    except ProcessLookupError:
                        pass
                    stage, stage_at = stage + 1, now
            sleep(.2)
        result['seconds'] = clock() - started
        result['peak_rss_bytes'] = rusage.ru_maxrss * 1024 if rusage is not None else None
        log.seek(0)
        text = log.read()
    if stage:
        result.update(status='timeout', error='scene feature scan exceeded %.0f s' % timeout)
        return result
    if child.returncode:
        result['error'] = 'exit %d: %s' % (child.returncode, ' | '.join(text.splitlines()[-6:]))
        result['warnings'] = _warnings(text)
        return result
    rows = [line[len(SCAN_PREFIX):] for line in text.splitlines() if line.startswith(SCAN_PREFIX)]
    try:
        scan, = map(json.loads, rows)
        if not isinstance(scan, dict) or scan.get('schema') != 'arp-scene-features-1':
            raise ValueError('unexpected schema')
    except ValueError as exc:
        result['error'] = 'malformed scan output: %s' % exc
        return result
    result.update(status='ok', scan=scan, warnings=_warnings(text))
    return result


def _warnings(text, limit=20):
    """Blender's own warnings during the scan (e.g. an image it cannot decode)."""
    keys = ('warning', 'error', 'unknown file-format', 'cannot', 'failed')
    rows = [line.strip() for line in text.splitlines()
            if not line.startswith(SCAN_PREFIX) and any(k in line.lower() for k in keys)]
    return rows[:limit]


# ----- context -------------------------------------------------------------------

def _read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def host_context(policy, layout, sysfs=Path('/sys/bus/pci/devices')):
    cpu_model = None
    for line in (_read('/proc/cpuinfo') or '').splitlines():
        if line.startswith('model name'):
            cpu_model = line.split(':', 1)[1].strip()
            break
    ram = None
    for line in (_read('/proc/meminfo') or '').splitlines():
        if line.startswith('MemTotal:'):
            ram = int(line.split()[1]) * 1024
    devices = {d['bdf']: d for d in policy['devices']}
    gpus = {}
    for bdf in sorted(layout):
        d = devices.get(bdf, {})
        total = _read(sysfs/bdf/'mem_info_vram_total')
        gpus[bdf] = dict(vendor=d.get('vendor'), backend=str(d.get('backend', '')).upper(), name=d.get('name'),
                         vram_total_bytes=int(total) if total and total.isdigit() else None)
    nvidia = _read('/proc/driver/nvidia/version')
    return dict(cpu_model=cpu_model, logical_cpus=os.cpu_count(), ram_total_bytes=ram, kernel=platform.release(),
                amdgpu_version=_read('/sys/module/amdgpu/version'),
                nvidia_driver=nvidia.splitlines()[0] if nvidia else None, gpus=gpus)


# ----- record --------------------------------------------------------------------

def _first_frame_seconds(events):
    spawn, out = {}, {}
    for e in events:
        if e.get('action') == 'spawn' and e.get('worker'):
            spawn[e['worker']] = (e['seconds'], e.get('bdf'))
        elif e.get('action') == 'warm' and e.get('worker') in spawn and e['worker'] not in out:
            t, bdf = spawn[e['worker']]
            out[e['worker']] = dict(bdf=bdf, seconds=e['seconds'] - t)
    return out


def scaling_points(verdicts):
    """One row per round verdict: workers before -> after and every signal's values."""
    rows = []
    for v in verdicts or ():
        detail = v.get('detail') or {}
        signals = detail.get('signals') or {}
        row = dict(bdf=v.get('bdf'), workers_before=v.get('workers_before'), action=v.get('action'),
                   signal=v.get('signal'), rise=v.get('rise'), reason=detail.get('reason'))
        for name in ('fps', 'power', 'utilization'):
            s = signals.get(name) or {}
            for field in ('before', 'after', 'rise', 'sigma'):
                row['%s_%s' % (name, field)] = s.get(field)
        rows.append(row)
    return rows


def _relative(value, origin):
    if origin is None or not isinstance(value, (int, float)) or isinstance(value, bool):
        return value
    return value - origin


def _relative_rounds(rounds, origin):
    out = []
    for r in rounds or ():
        r = dict(r)
        r['opened'] = _relative(r.get('opened'), origin)
        out.append(r)
    return out


def _relative_scaling(rows, verdicts, origin):
    for row, v in zip(rows, verdicts or ()):
        detail = v.get('detail') or {}
        for name in ('before_window', 'after_window'):
            window = detail.get(name)
            row[name] = [_relative(t, origin) for t in window] if isinstance(window, list) else None
    return rows


def label_kinds(labels):
    """Per GPU: 'exact' (converged with a steady window), 'lower_bound', or 'none'."""
    out = {}
    for b, n in (labels.get('layout') or {}).items():
        state = (labels.get('states') or {}).get(b)
        fps = (labels.get('fps') or {}).get(b)
        out[b] = ('exact' if state in ('rule', 'ceiling') and fps else
                  'lower_bound' if n else 'none')
    return out


def build_record(*, identity_id, profile_identity_id, job_key, effective, discovery, context, scan_result,
                 summary, complete, profile_state, labels, wall_seconds):
    admission = summary.get('worker_admission') or {}
    gate = admission.get('round_admission') or {}
    events = admission.get('events') or []
    origin = admission.get('monotonic_origin')   # round and probe times become run-relative
    probe = dict(admission.get('probe') or {}) or None
    if probe and isinstance(probe.get('window'), list):
        probe['window'] = [_relative(t, origin) for t in probe['window']]
    labels = dict(labels, kinds=label_kinds(labels))
    return dict(
        schema=SCHEMA, run_id=uuid.uuid4().hex,
        created=datetime.now().astimezone().isoformat(timespec='seconds'),
        identity_id=identity_id, profile_identity_id=profile_identity_id, job_key_hash=short_hash(job_key),
        complete=bool(complete), stop=summary.get('stop'),
        settings={k: effective.get(k) for k in ('width', 'height', 'samples', 'denoise', 'denoise_device',
                                                'persistent_data', 'threads_per_worker', 'fps')},
        frames=len(effective.get('frames') or ()),
        admission=dict(window_seconds=gate.get('window_seconds'), threshold=gate.get('threshold'),
                       settle_seconds=gate.get('settle_seconds'), layout_ceilings=admission.get('layout'),
                       cpu_threshold_percent=admission.get('cpu_admission_threshold_percent'),
                       rounds_enabled=bool(gate.get('enabled'))),
        context=dict(context, blender=discovery.get('blender'), blender_build=discovery.get('build_hash')),
        scene_scan=scan_result,
        profile=dict(lookup=profile_state.get('lookup'), seeded=bool(profile_state.get('seed')),
                     seed=profile_state.get('seed'), reconverge=profile_state.get('reconverge'),
                     reconverge_reason=profile_state.get('reconverge_reason')),
        probe=probe,
        labels=labels,
        scaling=_relative_scaling(scaling_points(gate.get('verdicts')), gate.get('verdicts'), origin),
        rounds=_relative_rounds(gate.get('rounds'), origin),
        first_frame_seconds=_first_frame_seconds(events),
        resources=dict(peak_vram_per_worker_bytes=admission.get('final_required_worker_bytes'),
                       peak_rss_bytes=(admission.get('host_ram') or {}).get('worker_peak_rss_bytes'),
                       steady_worker_cpu_cores=(admission.get('cpu_admission') or {}).get('steady_worker_cpu_cores'),
                       min_free_vram_bytes=admission.get('min_free_vram_bytes'),
                       mean_host_cpu_percent=summary.get('mean_host_cpu_percent')),
        throughput=dict(summary.get('throughput') or {}, wall_seconds=wall_seconds),
        guards=dict(pressure_gpus=admission.get('pressure_gpus'), capacity_refusals=admission.get('capacity_refusals'),
                    cpu_round_deferrals=(admission.get('cpu_admission') or {}).get('round_deferrals'),
                    cpu_headroom_blocked=(admission.get('cpu_admission') or {}).get('headroom_blocked_decisions')),
    )


def write_record(record, folder=None):
    folder = Path(folder) if folder is not None else DEFAULT_DIR
    folder.mkdir(parents=True, exist_ok=True)
    name = '%s-%s.json' % (datetime.now().strftime('%Y%m%dT%H%M%S%f'), record['run_id'][:8])
    tmp = folder/('.' + name + '.tmp')
    tmp.write_text(json.dumps(record, indent=1, sort_keys=True, default=str))
    os.replace(tmp, folder/name)
    return folder/name


# ----- SQLite (derived, offline) ---------------------------------------------------

def _flatten(value, prefix=''):
    out = {}
    if isinstance(value, dict):
        for k, v in value.items():
            out.update(_flatten(v, prefix + str(k) + '__'))
    elif isinstance(value, list):
        out[prefix[:-2]] = json.dumps(value)
    else:
        out[prefix[:-2]] = value
    return out


def _table(db, name, rows):
    columns = []
    for row in rows:
        for k in row:
            if k not in columns:
                columns.append(k)
    if not columns:
        return
    db.execute('CREATE TABLE "%s" (%s)' % (name, ', '.join('"%s"' % c for c in columns)))
    def sqlite_value(value):
        if isinstance(value, (list, dict)):
            return json.dumps(value)
        return int(value) if isinstance(value, bool) else value

    db.executemany('INSERT INTO "%s" VALUES (%s)' % (name, ', '.join('?' * len(columns))),
                   [[sqlite_value(r.get(c)) for c in columns] for r in rows])


def build_sqlite(folder=None, out=None):
    """Rebuild the analysis database from the JSON records. Returns (path, runs, skipped)."""
    folder = Path(folder) if folder is not None else DEFAULT_DIR
    out = Path(out) if out is not None else folder/'dataset.sqlite'
    runs, gpus, scaling, workers, skipped = [], [], [], [], []
    for path in sorted(folder.glob('*.json')):
        try:
            r = json.loads(path.read_text())
            if r.get('schema') != SCHEMA:
                raise ValueError('schema')
        except (OSError, ValueError) as exc:
            skipped.append((str(path), str(exc)))
            continue
        run_id = r['run_id']
        scan = (r.get('scene_scan') or {})
        features = (scan.get('scan') or {}).get('features') or {}
        warnings = scan.get('warnings') or []
        flat = dict(run_id=run_id, file=path.name, created=r.get('created'), complete=r.get('complete'),
                    scan_warnings=len(warnings),
                    job_key_hash=r.get('job_key_hash'), profile_identity_id=r.get('profile_identity_id'),
                    frames=r.get('frames'), scan_status=scan.get('status'), scan_seconds=scan.get('seconds'),
                    scan_peak_rss_bytes=scan.get('peak_rss_bytes'))
        for prefix, part in (('setting', r.get('settings')), ('admission', r.get('admission')),
                             ('profile', r.get('profile')), ('resources', r.get('resources')),
                             ('throughput', r.get('throughput')), ('guards', r.get('guards')),
                             ('f', features)):
            for k, v in _flatten(part or {}).items():
                flat['%s__%s' % (prefix, k)] = v
        context = dict(r.get('context') or {})
        context.pop('gpus', None)
        for k, v in _flatten(context).items():
            flat['context__' + k] = v
        runs.append(flat)
        labels = r.get('labels') or {}
        probe = r.get('probe') or {}
        for bdf, gpu in ((r.get('context') or {}).get('gpus') or {}).items():
            before = (probe.get('before') or {}).get(bdf) or {}
            gpus.append(dict(run_id=run_id, bdf=bdf, vendor=gpu.get('vendor'), name=gpu.get('name'),
                             vram_total_bytes=gpu.get('vram_total_bytes'),
                             final_workers=(labels.get('layout') or {}).get(bdf),
                             state=(labels.get('states') or {}).get(bdf),
                             label_kind=(labels.get('kinds') or {}).get(bdf),
                             ceiling=(labels.get('ceilings') or {}).get(bdf),
                             seed=((r.get('profile') or {}).get('seed') or {}).get(bdf),
                             steady_fps=(labels.get('fps') or {}).get(bdf),
                             peak_vram_per_worker_bytes=((r.get('resources') or {}).get('peak_vram_per_worker_bytes')
                                                         or {}).get(bdf),
                             probe_fps=before.get('fps'), probe_power_w=before.get('power'),
                             probe_util_percent=before.get('util')))
        for row in r.get('scaling') or ():
            scaling.append(dict(run_id=run_id, **row))
        for name, row in (r.get('first_frame_seconds') or {}).items():
            workers.append(dict(run_id=run_id, worker=name, bdf=row.get('bdf'),
                                first_frame_seconds=row.get('seconds')))
    if out.exists():
        out.unlink()
    db = sqlite3.connect(out)
    try:
        for name, rows in (('runs', runs), ('gpus', gpus), ('scaling', scaling), ('workers', workers)):
            _table(db, name, rows)
        db.commit()
    finally:
        db.close()
    return out, len(runs), skipped


def main(argv=None):
    p = argparse.ArgumentParser(prog='python -m arp.run_dataset', description='ARP run dataset tools')
    sub = p.add_subparsers(dest='command', required=True)
    s = sub.add_parser('sqlite', help='rebuild dataset.sqlite from the JSON run records')
    s.add_argument('--dataset-dir', default=str(DEFAULT_DIR))
    s.add_argument('--out', help='database path (default: <dataset-dir>/dataset.sqlite)')
    a = p.parse_args(argv)
    path, count, skipped = build_sqlite(a.dataset_dir, a.out)
    for item in skipped:
        print('skipped', *item)
    print('%s: %d runs' % (path, count))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
