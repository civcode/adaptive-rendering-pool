"""Job profiles: reuse the worker layout an earlier run of the same job converged to.

A profile record is written after every complete run. The next run of the same job
(job key) with the same render settings and GPUs (match key) starts the recorded
layout directly if the system has room for it now (preflight), and keeps all live
guards. See docs/proposals/job_profiles.md.

Pure functions and a small file store; the supervisor supplies measurements.
"""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import time
import uuid

SCHEMA = 'arp-profile-1'
KEEP_RECORDS = 20
PREFLIGHT_SECONDS = 10.
DEFAULT_STORE = Path.home()/'.local/state/arp/profiles'
DRIFT_PERCENT = 25.
STORAGE_FLOOR_GIB = 50.
MIB = 1 << 20
# One trailing explicit version marker: _v3, -v003, .V12 (never a plain number).
VERSION_MARKER = re.compile(r'[_.-][vV][0-9]+$')
# States of a GPU's recorded count. Converged counts are reused as the ceiling;
# lower bounds are a starting point and rounds continue above them.
CONVERGED = {'rule', 'ceiling'}
STATES = CONVERGED | {'limited', 'user'}


def job_key(scene, explicit=None):
    """Which storyboard this is: an explicit name, or folder + file name without version."""
    if explicit is not None:
        return 'key:' + explicit
    scene = Path(scene).resolve()
    stem = VERSION_MARKER.sub('', scene.stem) or scene.stem
    return 'path:' + str(scene.parent/stem)


def profile_identity(identity):
    """Fingerprint the same inputs/settings across fresh output directories.

    This is only for profile classification. The full render identity, including
    output_dir, remains authoritative for leases, validation and input guards.
    """
    settings = dict(identity['settings'])
    settings.pop('output_dir', None)
    payload = dict(settings=settings, files=identity['files'])
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def match_key(effective, discovery, policy, layout):
    """Everything that changes per-worker cost so much that an old layout means little.

    `global` must be equal; `devices` is compared per GPU (a GPU that differs or is
    missing drops only its own entry).
    """
    configured = {d['bdf']: d for d in policy['devices']}
    return dict(
        glob=dict(width=effective.get('width'), height=effective.get('height'),
                  samples=effective.get('samples'), denoise=effective.get('denoise'),
                  denoise_device=effective.get('denoise_device'),
                  persistent_data=effective.get('persistent_data'),
                  threads_per_worker=effective.get('threads_per_worker'),
                  blender=discovery.get('blender'), blender_build=discovery.get('build_hash'),
                  hip_runtime_library_dir=effective.get('hip_runtime_library_dir')),
        devices={b: dict(vendor=configured[b].get('vendor'), backend=str(configured[b].get('backend')).upper(),
                         name=configured[b].get('name'))
                 for b in sorted(layout) if b in configured})


class ProfileStore:
    """Append-only JSON records per job key; newest first; corrupt files are skipped."""

    def __init__(self, root=None, keep=KEEP_RECORDS):
        self.root = Path(root) if root is not None else DEFAULT_STORE
        self.keep = keep

    def folder(self, key):
        return self.root/hashlib.sha256(key.encode()).hexdigest()[:16]

    def records(self, key, notes=None):
        folder = self.folder(key)
        try:
            names = sorted((p for p in folder.glob('*.json') if p.is_file()), reverse=True)
        except OSError as exc:
            if notes is not None:
                notes.append(('PROFILE_STORE_UNREADABLE', str(exc)))
            return []
        out = []
        for path in names:
            try:
                record = json.loads(path.read_text())
                if not isinstance(record, dict) or record.get('schema') != SCHEMA:
                    raise ValueError('unsupported schema')
                if record.get('job_key') != key:
                    raise ValueError('job key mismatch')
                out.append((path, record))
            except (OSError, ValueError) as exc:
                if notes is not None:
                    notes.append(('PROFILE_RECORD_SKIPPED', str(path), str(exc)))
        return out

    def lookup(self, key, match, identity_id, notes=None, profile_identity_id=None):
        """(kind, path, record, rejected): kind 'exact', 'related' or None."""
        usable, rejected = [], []
        for path, record in self.records(key, notes):
            if record.get('match_key', {}).get('glob') != match['glob']:
                rejected.append(dict(path=str(path), differs=sorted(
                    k for k in match['glob']
                    if record.get('match_key', {}).get('glob', {}).get(k) != match['glob'][k])))
                continue
            usable.append((path, record))
        for path, record in usable:
            if (record.get('identity_id') == identity_id or
                    (profile_identity_id is not None and
                     record.get('profile_identity_id') == profile_identity_id)):
                return 'exact', path, record, rejected
        if usable:
            return ('related', *usable[0], rejected)
        return None, None, None, rejected

    def write(self, record):
        folder = self.folder(record['job_key'])
        folder.mkdir(parents=True, exist_ok=True)
        name = '%s-%s-%s.json' % (datetime.now().strftime('%Y%m%dT%H%M%S%f'), uuid.uuid4().hex[:8],
                                  str(record.get('identity_id', ''))[:12])
        path = folder/name
        tmp = folder/('.' + name + '.tmp')
        tmp.write_text(json.dumps(record, indent=2, sort_keys=True, allow_nan=False))
        os.replace(tmp, path)
        for old in sorted(folder.glob('*.json'), reverse=True)[self.keep:]:
            try:
                old.unlink()
            except OSError:
                pass
        return path


def seeded_streak(store, key, match, notes=None):
    """How many of the newest matching records were seeded runs (stops at the first unseeded)."""
    streak = 0
    for _, record in store.records(key, notes):
        if record.get('match_key', {}).get('glob') != match['glob']:
            continue
        if not record.get('seeded'):
            break
        streak += 1
    return streak


def usable_devices(record, match):
    """GPUs whose recorded descriptor matches today's."""
    old = record.get('match_key', {}).get('devices', {})
    return {b for b, d in match['devices'].items() if old.get(b) == d and b in record.get('layout', {})}


def plan(record, match, ceilings):
    """Seed (workers to start in parallel) and ceiling per GPU from a record.

    `ceilings`: today's per-GPU policy ceiling (None = uncapped). Converged counts
    become the ceiling; lower bounds keep today's ceiling so rounds continue.
    """
    devices = usable_devices(record, match) if record is not None else set()
    seed, ceiling, source = {}, {}, {}
    for b, limit in ceilings.items():
        n = record['layout'].get(b) if b in devices else None
        if type(n) is not int or n < 1:
            seed[b], ceiling[b], source[b] = 1, limit, 'none'
            continue
        state = record.get('converged', {}).get(b)
        old_limit = record.get('ceilings', {}).get(b)
        converged = state == 'rule' or (state == 'ceiling' and limit is not None
                                        and old_limit is not None and limit <= old_limit)
        if limit is not None:
            n = min(n, limit)
        seed[b] = n
        ceiling[b] = n if converged else limit
        source[b] = 'converged' if converged else 'lower-bound'
    return dict(seed=seed, ceiling=ceiling, source=source,
                prior_state={b: record.get('converged', {}).get(b) for b in devices} if record else {})


def _checks(seed, record, base, params):
    per_gpu = record.get('per_gpu', {})
    per_worker = record.get('per_worker', {})
    rows = []
    for b, n in sorted(seed.items()):
        vram = per_gpu.get(b, {}).get('peak_vram_per_worker_bytes')
        free = base['free_vram_bytes'].get(b)
        if b not in per_gpu or vram is None:
            rows.append(dict(resource='vram', gpu=b, ok=True, detail='no recorded peak'))
            continue
        need = n * vram + params['reserve_bytes'][b]
        rows.append(dict(resource='vram', gpu=b, ok=type(free) is int and free >= need,
                         workers=n, free_bytes=free, required_bytes=need))
    total = sum(seed.values())
    rss = per_worker.get('peak_rss_bytes')
    if rss is None or base.get('ram_available_mib') is None:
        rows.append(dict(resource='ram', ok=True, detail='no recorded peak or reading'))
    else:
        need = params['min_host_free_mib'] + total * rss / MIB
        rows.append(dict(resource='ram', ok=base['ram_available_mib'] >= need, workers=total,
                         available_mib=base['ram_available_mib'], required_mib=need))
    cores = per_worker.get('cpu_cores')
    if cores is None or base.get('cpu_percent') is None:
        rows.append(dict(resource='cpu', ok=True, detail='no recorded demand or reading'))
    else:
        projected = base['cpu_percent'] + 100. * total * cores / base['capacity']
        rows.append(dict(resource='cpu', ok=projected < params['cpu_threshold'], workers=total,
                         base_percent=base['cpu_percent'], projected_percent=projected,
                         threshold_percent=params['cpu_threshold']))
    per_frame = record.get('storage', {}).get('bytes_per_frame')
    if per_frame is None or base.get('disk_free_bytes') is None:
        rows.append(dict(resource='storage', ok=True, detail='no recorded size or reading'))
    else:
        need = params['frames'] * per_frame + params['storage_floor_bytes']
        rows.append(dict(resource='storage', ok=base['disk_free_bytes'] >= need,
                         free_bytes=base['disk_free_bytes'], required_bytes=need))
    return rows


def preflight(plan_, record, base, params):
    """Largest seed (at most the planned one) that fits today's base load.

    Returns dict(seed, fits, storage_ok, checks, shrunk). VRAM shortfalls shrink only
    their GPU; RAM and CPU remove one worker at a time from the GPU with the most
    workers (ties: lowest recorded per-worker fps). Storage cannot be fixed by fewer
    workers. Exact-layout bookkeeping is the caller's.
    """
    seed = dict(plan_['seed'])
    planned = dict(seed)
    fps = {b: (record.get('per_gpu', {}).get(b, {}).get('fps') or 0.) / max(1, record['layout'].get(b, 1))
           for b in seed}

    def ok(rows, kind, gpu=None):
        return all(r['ok'] for r in rows if r['resource'] == kind and (gpu is None or r.get('gpu') == gpu))

    rows = _checks(seed, record, base, params)
    storage_ok = ok(rows, 'storage')
    for b in seed:
        while seed[b] > 1 and not ok(rows, 'vram', b):
            seed[b] -= 1
            rows = _checks(seed, record, base, params)
    while not (ok(rows, 'ram') and ok(rows, 'cpu')) and any(n > 1 for n in seed.values()):
        b = max((b for b in seed if seed[b] > 1), key=lambda b: (seed[b], -fps[b], b))
        seed[b] -= 1
        rows = _checks(seed, record, base, params)
    fits = all(r['ok'] for r in rows)
    return dict(seed=seed, planned=planned, fits=fits, storage_ok=storage_ok,
                shrunk=seed != planned, checks=rows)


def sample_base_load(sampler, memory, free_vram, devices, disk_free, seconds=PREFLIGHT_SECONDS,
                     interval=.5, sleep=time.sleep, clock=time.monotonic):
    """Host CPU (mean and latest), lowest available RAM, lowest free VRAM per GPU, disk free."""
    cpu, ram, vram = [], [], {b: [] for b in devices}
    end = clock() + seconds
    sampler.sample({})
    while True:
        sleep(interval)
        reading = sampler.sample({})
        if isinstance(reading, dict) and reading.get('capacity'):
            cpu.append(100. * reading['host_busy'] / reading['capacity'])
        try:
            ram.append(float(memory()))
        except (OSError, ValueError, RuntimeError):
            pass
        for b in devices:
            try:
                value = free_vram(b)
            except (OSError, ValueError, RuntimeError):
                value = None
            if type(value) is int and value >= 0:
                vram[b].append(value)
        if clock() >= end:
            break
    try:
        disk = disk_free()
    except OSError:
        disk = None
    return dict(cpu_percent=(max(sum(cpu) / len(cpu), cpu[-1]) if cpu else None),
                cpu_mean_percent=(sum(cpu) / len(cpu) if cpu else None),
                cpu_latest_percent=(cpu[-1] if cpu else None), capacity=len(sampler.cpus),
                ram_available_mib=min(ram) if ram else None,
                free_vram_bytes={b: (min(v) if v else None) for b, v in vram.items()},
                disk_free_bytes=disk, seconds=seconds, samples=len(cpu))


def converged_states(admission_summary, plan_, ceilings, required):
    """Per GPU: why its tail count is what it is."""
    tail = admission_summary.get('profile_tail') or {}
    layout = tail.get('layout') or {}
    caps = (admission_summary.get('round_admission') or {}).get('caps') or {}
    pressure = set(admission_summary.get('pressure_gpus') or ())
    states = {}
    for b, n in layout.items():
        limit = ceilings.get(b)
        if required:
            states[b] = 'user'
        elif caps.get(b) == n:
            states[b] = 'rule'
        elif b in pressure:
            states[b] = 'limited'
        elif ((plan_ or {}).get('source', {}).get(b) == 'converged' and
              (plan_ or {}).get('ceiling', {}).get(b) == n and
              (plan_ or {}).get('prior_state', {}).get(b) in CONVERGED):
            # The configured ceiling can exceed a profile's converged cap.
            # Preserve the prior verdict only when the tail still reaches it.
            states[b] = plan_['prior_state'][b]
        elif limit is not None and n >= limit:
            states[b] = 'ceiling'
        else:
            states[b] = 'limited'
    return states


def drift(record, admission_summary, limit_percent):
    """Per-worker fps change per GPU against the record (None if unknown)."""
    if record is None:
        return {}
    tail = admission_summary.get('profile_tail') or {}
    out = {}
    for b, fps in (tail.get('fps') or {}).items():
        old = record.get('per_gpu', {}).get(b, {}).get('fps')
        n_old, n_new = record.get('layout', {}).get(b), (tail.get('layout') or {}).get(b)
        if not fps or not old or not n_old or not n_new:
            out[b] = dict(change_percent=None, drifted=False)
            continue
        change = 100. * ((fps / n_new) / (old / n_old) - 1)
        out[b] = dict(change_percent=change, drifted=abs(change) > limit_percent)
    return out


def build_record(key, match, identity_id, admission_summary, plan_, ceilings, required, record_used,
                 drift_percent, storage, source_run, seed=None):
    tail = admission_summary.get('profile_tail') or {}
    layout = dict(tail.get('layout') or {})
    states = converged_states(admission_summary, plan_, ceilings, required)
    changes = drift(record_used, admission_summary, drift_percent)
    for b, d in changes.items():
        if d['drifted'] and states.get(b) in CONVERGED:
            states[b] = 'limited'      # the optimum may have moved: probe again next time
    peaks = admission_summary.get('final_required_worker_bytes') or {}
    rss = (admission_summary.get('host_ram') or {}).get('worker_peak_rss_bytes') or None
    cores = (admission_summary.get('cpu_admission') or {}).get('steady_worker_cpu_cores')
    fps = dict(tail.get('fps') or {})
    # A short run can hand out its last frame before every seeded worker started. That
    # does not disprove the seeded layout: keep it (and the profile's fps for it) unless
    # a guard intervened or the round rule capped the GPU below it.
    caps = (admission_summary.get('round_admission') or {}).get('caps') or {}
    pressure = set(admission_summary.get('pressure_gpus') or ())
    old_gpu = (record_used or {}).get('per_gpu', {})
    unreached = []
    for b, n in list(layout.items()):
        want = (seed or {}).get(b)
        if want and n < want and b not in pressure and caps.get(b) != n:
            layout[b] = want
            unreached.append(b)
            prior = (plan_ or {}).get('prior_state', {}).get(b)
            from_profile = (plan_ or {}).get('source', {}).get(b) == 'converged'
            drifted = changes.get(b, {}).get('drifted')
            states[b] = prior if from_profile and prior in CONVERGED and not drifted else 'limited'
            fps[b] = old_gpu.get(b, {}).get('fps')
        elif fps.get(b) is None and b in old_gpu and old_gpu[b].get('fps') and record_used.get('layout', {}).get(b) == n:
            fps[b] = old_gpu[b]['fps']   # no steady window this run: keep the last known value
    return dict(schema=SCHEMA, job_key=key, match_key=match, identity_id=identity_id,
                created=datetime.now().astimezone().isoformat(timespec='seconds'), source_run=source_run,
                layout=layout, converged=states, ceilings={b: ceilings.get(b) for b in layout},
                per_gpu={b: dict(peak_vram_per_worker_bytes=peaks.get(b) or None, fps=fps.get(b))
                         for b in layout},
                per_worker=dict(peak_rss_bytes=rss, cpu_cores=cores),
                storage=storage, steady_window=tail.get('window'), drift=changes, unreached_seed=unreached)
