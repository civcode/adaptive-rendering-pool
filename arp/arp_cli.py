"""Dedicated Adaptive Rendering Pool CLI (standard-library argparse)."""
import argparse
from decimal import Decimal, InvalidOperation, localcontext
import hashlib
import json
import math
import os
from pathlib import Path
import sys

PACKAGE = Path(__file__).resolve().parent


def default_policy_path():
    xdg = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')
    if not xdg.is_absolute():
        xdg = Path.home()/'.config'
    local = xdg/'arp/render_policy.json'
    return local if local.is_file() else PACKAGE/'default_policy.json'

EXAMPLES = """examples (after reviewing a local device policy):
  # Automatic GPU-only ARP with native dependency discovery:
  arp --scene scene.blend --output-dir out/render --frames 1-240

  # Inspect effective settings and current candidates without rendering:
  arp --scene scene.blend --output-dir out/check --frames 1-240 --dry-run

  # Four threads per worker:
  arp --scene scene.blend --output-dir out/render4 --frames 1-240 --threads-per-worker 4

  # NVIDIA only, at most two workers, explicit asset directory:
  arp --scene scene.blend --output-dir out/optix --frames 1-48 --asset textures --gpu-worker-limits 0000:04:00.0=2

  # Remove the numerical per-GPU ceiling (all safety gates still apply):
  arp --scene scene.blend --output-dir out/uncapped --frames 1-240 --max-workers-per-gpu uncapped

  # Require one warmed worker per GPU before normal dispatch:
  arp --blender /path/to/blender --scene scene.blend --output-dir out/exact --frames 1-48 --gpu-worker-counts 0000:03:00.0=1,0000:04:00.0=1,0000:07:00.0=1

Device limits are ceilings; exact counts require all slots to warm and fail
incomplete if they cannot safely be achieved or maintained before normal drain.
A numerical ceiling never overrides resource guards. The CPU admission gate
blocks additional launches only; high CPU load alone never stops a running job.
Use a fresh output directory. No CPU rendering, legacy fallback, resume or
encoding. Persistent Data is always on. Advanced scheduler settings live in
the application JSON configuration. Optional --job-config accepts a JSON job
file; explicit CLI arguments override its values. Blender inspects supported static asset references
before dispatch; --asset supplements the inventory. See docs/arp_assets.md.
"""


def finite_float(value):
    result = float(value)
    if not math.isfinite(result):
        raise argparse.ArgumentTypeError('must be finite')
    return result


def mib_to_bytes(value):
    try:
        mib = Decimal(value)
        if mib.is_finite() and 0 <= mib < 2**43:
            with localcontext() as ctx:
                ctx.prec = max(28, len(mib.as_tuple().digits) + 10)
                return math.ceil(mib * 2**20)
    except InvalidOperation:
        pass
    raise argparse.ArgumentTypeError('must be a finite nonnegative MiB quantity')


class SingleConstraint(argparse.Action):
    """Reject repeated layout constraints rather than silently taking the last."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) is not None:
            parser.error(f'{option_string} may be specified only once')
        setattr(namespace, self.dest, values)


def build_parser():
    p = argparse.ArgumentParser(
        prog='arp',
        description='GPU-only adaptive rendering on supported HIP and OptiX devices. '
                    'No silent fallback to CPU or another scheduler.',
        epilog=EXAMPLES, formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False)
    p.add_argument('--discover-devices', action='store_true', help='emit a candidate policy to stdout; all devices disabled pending review (use alone)')
    job = p.add_argument_group('job inputs (required after merging CLI and job JSON)')
    job.add_argument('--job-config', help='JSON job configuration; explicit CLI options override job values')
    job.add_argument('--scene', help='input Blender .blend file (read-only)')
    job.add_argument('--output-dir', dest='out', help='fresh, empty output directory')
    job.add_argument('--frames', help='canonical frame IDs or ranges, e.g. 1-240 or 1,41,122')
    render = p.add_argument_group('render settings')
    render.add_argument('--asset', action='append',
                        help='supplement discovered dependencies with a file or directory; repeatable')
    render.add_argument('--config', dest='policy', default=str(default_policy_path()),
                        help='ARP policy JSON (default: per-user config or packaged empty template)')
    render.add_argument('--blender', help='Blender executable (default: blender on PATH)')
    render.add_argument('--width', type=int, help='output width in pixels (config default 1280)')
    render.add_argument('--height', type=int, help='output height in pixels (config default 720)')
    render.add_argument('--samples', type=int, help='Cycles samples (config default 2)')
    render.add_argument('--denoise', choices=['scene', 'on', 'off'], help='denoising setting (config default scene)')
    render.add_argument('--denoise-device', choices=['scene', 'gpu', 'cpu'],
                        help='OpenImageDenoise device: gpu requests the render GPU, cpu forces the CPU, '
                             'scene keeps the .blend setting (config default scene); Blender may still fall '
                             'back to the CPU, see the manifest worker_runtime')
    render.add_argument('--output-fps', dest='fps', type=finite_float,
                        help='frame rate metadata, not rendering speed (default: 30)')
    pool = p.add_argument_group('device and worker constraints')
    layout = pool.add_mutually_exclusive_group()
    layout.add_argument('--max-workers-per-gpu', metavar='N|uncapped', action=SingleConstraint,
                        help='uniform ceiling on each configured GPU (config default 8); uncapped removes numeric ceiling')
    layout.add_argument('--gpu-worker-limits', metavar='BDF=N|uncapped,...', action=SingleConstraint,
                        help='select GPUs and per-device ceilings, e.g. 0000:04:00.0=2')
    layout.add_argument('--gpu-worker-counts', metavar='BDF=N,...', action=SingleConstraint,
                        help='require exact positive counts; each slot must warm within 300 seconds plus scale-up delay')
    pool.add_argument('--threads-per-worker', type=int, help='stable CPU thread grant per GPU worker (config default 6)')
    safety = p.add_argument_group('admission and resource guards')
    safety.add_argument('--worker-admission-cpu-threshold-percent', dest='cpu_admission_threshold',
                        type=finite_float, help='inhibit new launches at or above rolling host CPU percent (config default 80); not a CPU cap or stop threshold')
    safety.add_argument('--worker-admission-power-threshold-percent', dest='power_admission_threshold',
                        type=finite_float,
                        help='keep an extra worker on a GPU only if that GPU\'s median power rises by at least this '
                             'percent (config default 4; 0 disables). The first worker on a GPU is not gated')
    safety.add_argument('--worker-step-seconds', dest='worker_step_seconds', type=finite_float,
                        help='experiments: add another worker on a GPU only this many seconds after its last '
                             'worker change (usually the previous worker\'s first frame); all guards still apply')
    safety.add_argument('--worker-scale-up-delay-seconds', dest='worker_scale_up_seconds',
                        type=finite_float, help='seconds of stable headroom before launch (config default 5)')
    safety.add_argument('--worker-scale-down-delay-seconds', dest='worker_scale_down_seconds',
                        type=finite_float, help='seconds of moderate VRAM pressure before cooperative retirement (config default 3)')
    safety.add_argument('--gpu-recovery-cooldown-seconds', dest='worker_cooldown_seconds',
                        type=finite_float, help='per-GPU cooldown after release (config default 30); refusal release/headroom checks remain')
    safety.add_argument('--gpu-vram-reserve-mib', dest='worker_vram_reserve_bytes', type=mib_to_bytes,
                        help='free VRAM reserve per GPU in MiB, at least 512 (config default 512); a larger device '
                             'min_free_mib applies to that GPU. Launch needs worker peak + reserve; below the reserve '
                             'one worker retires at a frame boundary, below half of it workers are interrupted')
    safety.add_argument('--worker-vram-estimate-mib', dest='estimate_bytes', type=mib_to_bytes,
                        help='optional per-worker VRAM lower-bound estimate in MiB (fractional allowed; config default 0, learn from usage)')
    safety.add_argument('--min-host-available-ram-mib', dest='min_host_free_mib', type=int,
                        help='minimum host available RAM in MiB (minimum/config default 4096)')
    profile = p.add_argument_group('job profiles (reuse the layout of earlier runs of the same job)')
    profile.add_argument('--profile', choices=['auto', 'off', 'require'],
                         help='auto (default): use a matching profile if one fits; off: ignore and write none; '
                              'require: stop if no usable profile exists')
    profile.add_argument('--profile-key', help='explicit job name for profiles (default: scene folder and file '
                                               'name without a trailing _vN/-vN/.vN version marker)')
    profile.add_argument('--profile-store', help='profile folder (default ~/.local/state/arp/profiles)')
    profile.add_argument('--reconverge', action='store_true',
                         help='ignore the stored layout for this run (still write a new profile)')
    dataset = p.add_argument_group('run dataset (experiment: local record of every run)')
    dataset.add_argument('--dataset', choices=['on', 'off'],
                         help='on (default): write a run record and scan scene features; off: neither')
    dataset.add_argument('--dataset-dir', help='run record folder (default ~/.local/state/arp/dataset)')
    p.add_argument('--dry-run', action='store_true',
                   help='inspect dependencies and live GPU candidates without rendering or creating output')
    return p


# Job keys mirror public CLI options with underscores. Application policy and
# invocation controls (--config, --job-config, --dry-run, --help) remain CLI-only.
JOB_STRINGS = {'scene', 'output_dir', 'frames', 'blender', 'denoise', 'denoise_device',
               'gpu_worker_limits', 'gpu_worker_counts', 'profile', 'profile_key', 'profile_store',
               'dataset', 'dataset_dir'}
JOB_INTEGERS = {'width', 'height', 'samples', 'threads_per_worker', 'min_host_available_ram_mib'}
JOB_NUMBERS = {'output_fps', 'worker_admission_cpu_threshold_percent', 'worker_admission_power_threshold_percent',
               'worker_scale_up_delay_seconds', 'worker_scale_down_delay_seconds',
               'gpu_recovery_cooldown_seconds', 'gpu_vram_reserve_mib', 'worker_vram_estimate_mib'}
LAYOUT_DESTS = ('max_workers_per_gpu', 'gpu_worker_limits', 'gpu_worker_counts')


def unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate job configuration key: {key}')
        result[key] = value
    return result


def invalid_json_constant(value):
    raise ValueError(f'nonfinite job configuration number: {value}')


def job_arguments(path, parser):
    """Translate typed JSON into the same argparse actions used for the CLI."""
    raw = path.read_bytes()
    data = json.loads(raw, parse_float=Decimal, object_pairs_hook=unique_json_object,
                      parse_constant=invalid_json_constant)
    if not isinstance(data, dict):
        raise ValueError('job configuration must be a JSON object')
    check_keys(data, JOB_STRINGS | JOB_INTEGERS | JOB_NUMBERS |
               {'schema_version', 'asset', 'max_workers_per_gpu'}, 'job')
    version = data.pop('schema_version', 1)
    if type(version) is not int or version != 1:
        raise ValueError('unsupported job configuration schema_version (expected 1)')

    def checked_string(key, value):
        if not isinstance(value, str) or not value.strip() or '\x00' in value:
            raise ValueError(f'{key} must be a nonempty string without NUL')
        return value

    def job_path(value):
        return str((path.parent / value).absolute())

    tokens = []
    for key, value in data.items():
        flag = '--' + key.replace('_', '-')
        if key == 'asset':
            if not isinstance(value, list):
                raise ValueError('asset must be an array of paths')
            tokens.extend(flag + '=' + job_path(checked_string(key, item)) for item in value)
            continue
        if key in JOB_STRINGS:
            value = checked_string(key, value)
            if key in ('scene', 'output_dir', 'profile_store', 'dataset_dir') or (key == 'blender' and '/' in value):
                value = job_path(value)
        elif key in JOB_INTEGERS:
            if type(value) is not int:
                raise ValueError(f'{key} must be an integer')
        elif key in JOB_NUMBERS:
            if type(value) not in (int, Decimal):
                raise ValueError(f'{key} must be a number')
        elif key == 'max_workers_per_gpu':
            if type(value) is not int and value != 'uncapped':
                raise ValueError(f'{key} must be a positive integer or uncapped')
        tokens.append(flag + '=' + str(value))
    job = parser.parse_args(tokens)
    # Validate syntax even when a higher-priority CLI constraint replaces it.
    from arp.render_elastic import parse_layout
    for name in ('gpu_worker_limits', 'gpu_worker_counts'):
        value = getattr(job, name)
        if value is not None:
            entries = []
            for item in value.split(','):
                bdf, sep, count = item.partition('=')
                if not sep or (name == 'gpu_worker_counts' and count == 'uncapped'):
                    raise ValueError('invalid GPU worker constraint')
                entries.append(bdf + '=' + positive_ceiling(count, name))
            parse_layout(','.join(entries))
    if job.max_workers_per_gpu is not None:
        positive_ceiling(job.max_workers_per_gpu, 'max_workers_per_gpu')
    return job, hashlib.sha256(raw).hexdigest()


def arguments(argv=None):
    p = build_parser()
    a = p.parse_args(argv)
    if a.discover_devices:
        p.error('--discover-devices must be used alone')
    try:
        if a.job_config is not None:
            path = Path(a.job_config).absolute()
            job, a.job_config_digest = job_arguments(path, p)
            a.job_config = str(path)
            a.job_config_resolved = str(path.resolve(strict=True))
            # A CLI constraint replaces the job's entire mutually exclusive group.
            cli_layout = any(getattr(a, key) is not None for key in LAYOUT_DESTS)
            for key, value in vars(job).items():
                if key in ('policy', 'dry_run', 'job_config', 'discover_devices') or (cli_layout and key in LAYOUT_DESTS):
                    continue
                if getattr(a, key) is None:
                    setattr(a, key, value)
        else:
            a.job_config_digest = None
            a.job_config_resolved = None
        a.asset = a.asset if a.asset is not None else []
        a.blender = a.blender if a.blender is not None else 'blender'
        missing = [flag for flag, value in (('--scene', a.scene), ('--output-dir', a.out),
                                            ('--frames', a.frames)) if value is None]
        if missing:
            p.error('the following arguments are required (CLI or job configuration): ' + ', '.join(missing))
        return resolve(a)
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        p.error(str(exc))


# One VRAM value per GPU: the reserve (or the device's larger min_free_mib).
# Launch: worker peak + reserve free. Below the reserve: one worker retires at
# a frame boundary after the scale-down delay. Below half of it: interrupt.
DEFAULT_RESERVE_BYTES = 512 * 2**20
MIN_RESERVE_BYTES = 512 * 2**20


def hip_runtime_library_dir(value):
    """Optional workstation setting: a HIP runtime directory for HIP render workers only.

    The directory is prepended to LD_LIBRARY_PATH of HIP workers and nothing else, so
    Cycles and OpenImageDenoise in those workers load one consistent HIP runtime (for
    example a dormant side-by-side ROCm 6.x runtime). It must contain the unversioned
    `libamdhip64.so` link that Cycles loads, resolving to a real file.
    """
    if value is None:
        return None
    if not isinstance(value, str) or not value or '\x00' in value or ':' in value:
        raise ValueError('arp.hip_runtime_library_dir must be one absolute directory path')
    path = Path(value)
    if not path.is_absolute() or not path.is_dir():
        raise ValueError('arp.hip_runtime_library_dir must be an existing absolute directory')
    runtime = path / 'libamdhip64.so'
    if not runtime.exists() or not runtime.resolve().is_file():
        raise ValueError('arp.hip_runtime_library_dir must contain libamdhip64.so resolving to a file')
    return str(path)


def runtime_library_files(directory):
    """Resolved HIP/HSA runtime files under a configured directory, for input fingerprints."""
    if directory is None:
        return ()
    files = {(Path(directory) / name).resolve() for name in ('libamdhip64.so', 'libhsa-runtime64.so.1')
             if (Path(directory) / name).exists()}
    return tuple(sorted(files))


def check_keys(section, allowed, label):
    unknown = set(section) - set(allowed)
    if unknown:
        raise ValueError(f'unknown or obsolete {label} config keys: ' + ', '.join(sorted(unknown)))


def positive_ceiling(value, label):
    if type(value) is int and value > 0:
        return str(value)
    if value == 'uncapped':
        return 'auto'  # Internal admission representation only.
    if isinstance(value, str) and value.isascii() and value.isdecimal() and int(value) > 0:
        return value
    raise ValueError(f'{label} must be a positive integer or uncapped')


def resolve(a):
    from arp.render_elastic import BDF_PATTERN, parse_layout
    from arp.render_scheduler import Device, parse_frames
    from arp.render_pool_host import arp_device, configured_admission

    config_bytes = Path(a.policy).read_bytes()
    a.config_digest = hashlib.sha256(config_bytes).hexdigest()
    policy = json.loads(config_bytes)
    if (not isinstance(policy, dict) or not isinstance(policy.get('devices'), list)
            or any(not isinstance(d, dict) for d in policy['devices'])
            or any(not isinstance(policy.get(k, {}), dict) for k in ('arp', 'render', 'scheduling'))):
        raise ValueError('invalid ARP config: expected a device list and settings objects')
    version = policy.get('policy_version', 5)
    if type(version) is not int or version != 5:
        raise ValueError('unsupported ARP configuration version; use arp --discover-devices to create a version 5 policy')
    check_keys(policy, {'policy_version', 'note', 'devices', 'arp', 'render', 'scheduling'}, 'top-level')
    arp, render, scheduling = (policy.get(k, {}) for k in ('arp', 'render', 'scheduling'))
    check_keys(render, {'width', 'height', 'samples', 'denoise', 'denoise_device'}, 'render')
    check_keys(arp, {'threads_per_worker', 'max_workers_per_gpu', 'cpu_admission_threshold_percent', 'note',
                     'worker_scale_up_delay_seconds', 'worker_scale_down_delay_seconds', 'gpu_recovery_cooldown_seconds',
                     'gpu_vram_reserve_bytes', 'worker_vram_estimate_bytes', 'min_host_available_ram_mib',
                     'hip_runtime_library_dir', 'power_admission_threshold_percent', 'power_admission_window_seconds',
                     'power_admission_settle_seconds', 'power_admission_utilization_percent',
                     'power_admission_min_utilization_rise_points', 'profile_drift_percent',
                     'profile_storage_floor_gib', 'profile_reconverge_every', 'dataset_scene_scan'}, 'arp')
    a.hip_runtime_library_dir = hip_runtime_library_dir(arp.get('hip_runtime_library_dir'))
    seen = set()
    for raw in policy['devices']:
        check_keys(raw, {'name', 'bdf', 'backend', 'vendor', 'min_free_mib', 'enabled', 'note'}, 'device')
        if not all(isinstance(raw.get(k), str) and raw[k] for k in ('name', 'bdf', 'backend', 'vendor')):
            raise ValueError('device requires name, canonical BDF, backend and vendor strings')
        bdf = raw['bdf']
        if not BDF_PATTERN.fullmatch(bdf) or bdf in seen:
            raise ValueError('duplicate or invalid canonical device BDF: ' + bdf)
        seen.add(bdf)
        if type(raw.get('enabled', True)) is not bool:
            raise ValueError('devices[].enabled must be boolean')
        if (raw['vendor'], raw['backend'].upper()) not in {('amd', 'HIP'), ('nvidia', 'OPTIX')}:
            raise ValueError('unsupported ARP vendor/backend for ' + bdf)
        floor = raw.get('min_free_mib', 512)
        if type(floor) is not int or floor < 512:
            raise ValueError('devices[].min_free_mib must be an integer >= 512 (MiB)')
    configured_ceiling = arp.get('max_workers_per_gpu', 8)
    if type(configured_ceiling) is not int and configured_ceiling != 'uncapped':
        raise ValueError('arp.max_workers_per_gpu must be a positive integer or uncapped')
    configured_ceiling = positive_ceiling(configured_ceiling, 'arp.max_workers_per_gpu')
    a.require_layout = a.gpu_worker_counts is not None
    explicit = a.gpu_worker_counts if a.require_layout else a.gpu_worker_limits
    if explicit is None:
        ceiling = (configured_ceiling if a.max_workers_per_gpu is None else
                   positive_ceiling(a.max_workers_per_gpu, 'max-workers-per-gpu'))
        devices = sorted(d.bdf for d in map(Device.from_config, policy['devices']) if arp_device(d))
        if not devices:
            raise ValueError('ARP requires at least one configured enabled HIP or OptiX device; run arp --discover-devices and review the policy')
        internal_layout = ','.join(b + '=' + ceiling for b in devices)
    else:
        entries = []
        for item in explicit.split(','):
            bdf, sep, value = item.partition('=')
            if not sep or (a.require_layout and value == 'uncapped'):
                raise ValueError('expected BDF=positive-integer counts or BDF=N|uncapped limits')
            entries.append(bdf + '=' + positive_ceiling(value, 'GPU worker constraint'))
        internal_layout = ','.join(entries)
    a.gpu_worker_layout = parse_layout(internal_layout)
    a.frame_ids = parse_frames(a.frames)
    if a.require_layout and len(a.frame_ids) < sum(a.gpu_worker_layout.values()):
        raise ValueError('exact worker counts need at least one frame per worker')

    a.persistent_data = 'on'
    a.min_free = 512  # Mandatory lower bound; individual device floors may be higher.
    defaults = dict(width=render.get('width', 1280), height=render.get('height', 720),
                    samples=render.get('samples', 2), denoise=render.get('denoise', 'scene'),
                    denoise_device=render.get('denoise_device', 'scene'),
                    min_host_free_mib=arp.get('min_host_available_ram_mib', 4096),
                    worker_vram_reserve_bytes=arp.get('gpu_vram_reserve_bytes', DEFAULT_RESERVE_BYTES),
                    estimate_bytes=arp.get('worker_vram_estimate_bytes', 0),
                    threads_per_worker=arp.get('threads_per_worker', 6),
                    cpu_admission_threshold=arp.get('cpu_admission_threshold_percent', 80),
                    power_admission_threshold=arp.get('power_admission_threshold_percent', 4),
                    worker_scale_up_seconds=arp.get('worker_scale_up_delay_seconds', 5.),
                    worker_scale_down_seconds=arp.get('worker_scale_down_delay_seconds', 3.),
                    worker_cooldown_seconds=arp.get('gpu_recovery_cooldown_seconds', 30.))
    for key, value in defaults.items():
        if getattr(a, key) is None:
            setattr(a, key, value)
    internal = {
        'max_frames_per_batch': ('batch_frames', 4),
        'target_batch_seconds': ('target_batch_seconds', 2.),
        'supervisor_poll_interval_seconds': ('poll', .02),
        'device_poll_interval_seconds': ('device_poll', 2.),
        'feedback_interval_seconds': ('feedback_seconds', 2.),
        'slot_relaunch_delay_seconds': ('restart_delay', 2.),
        'cooperative_stop_grace_seconds': ('stop_grace', 150.),
    }
    check_keys(scheduling, internal, 'scheduling')
    for key, (attr, default) in internal.items():
        setattr(a, attr, scheduling.get(key, default))
    for key, minimum in dict(width=1, height=1, samples=1, threads_per_worker=1, batch_frames=1,
                             min_host_free_mib=4096, worker_vram_reserve_bytes=MIN_RESERVE_BYTES,
                             estimate_bytes=0).items():
        for value in (getattr(a, key), defaults.get(key, getattr(a, key))):
            if type(value) is not int or value < minimum:
                if key == 'worker_vram_reserve_bytes':
                    raise ValueError('gpu-vram-reserve must be at least 512 MiB')
                raise ValueError(key.replace('_', '-') + f' must be an integer >= {minimum}')
    if any(v not in ('scene', 'on', 'off') for v in (a.denoise, defaults['denoise'])):
        raise ValueError('denoise must be scene, on or off')
    if any(v not in ('scene', 'gpu', 'cpu') for v in (a.denoise_device, defaults['denoise_device'])):
        raise ValueError('denoise-device must be scene, gpu or cpu')
    window = arp.get('power_admission_window_seconds', 20)
    settle = arp.get('power_admission_settle_seconds', 5)
    util_limit = arp.get('power_admission_utilization_percent', 90)
    util_rise = arp.get('power_admission_min_utilization_rise_points', 2)
    for name, value in (('power_admission_utilization_percent', util_limit),
                        ('power_admission_min_utilization_rise_points', util_rise)):
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 100:
            raise ValueError(f'arp.{name} must be within 0..100')
    for value in (a.power_admission_threshold, defaults['power_admission_threshold']):
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 100:
            raise ValueError('power admission threshold must be within 0..100 percent (0 disables)')
    if type(window) not in (int, float) or not math.isfinite(window) or not 5 <= window <= 120:
        raise ValueError('arp.power_admission_window_seconds must be within 5..120')
    if type(settle) not in (int, float) or not math.isfinite(settle) or not 0 <= settle <= 60:
        raise ValueError('arp.power_admission_settle_seconds must be within 0..60')
    a.power_admission = (dict(threshold=a.power_admission_threshold / 100, window=float(window),
                              settle=float(settle), util_limit=float(util_limit),
                              min_util_rise=float(util_rise))
                         if a.power_admission_threshold > 0 else None)
    for key, low, high, inclusive in (
            ('cpu_admission_threshold', 0, 100, False),
            ('poll', 0, 1, False), ('device_poll', 0, 2, False),
            ('feedback_seconds', 0, None, False), ('target_batch_seconds', 0, None, False),
            ('stop_grace', 0, None, False), ('restart_delay', 0, None, True),
            ('worker_scale_up_seconds', 0, 300, True),
            ('worker_scale_down_seconds', 0, 300, True),
            ('worker_cooldown_seconds', 0, 300, True)):
        for value in (getattr(a, key), defaults.get(key, getattr(a, key))):
            if (type(value) not in (int, float) or not math.isfinite(value)
                    or value < low or (not inclusive and value == low)
                    or (high is not None and value > high)):
                raise ValueError(key.replace('_', '-') + ' outside supported finite range')
    if a.worker_step_seconds is not None and not 0 < a.worker_step_seconds <= 3600:
        raise ValueError('worker-step-seconds must be within 0..3600 seconds')
    if a.fps is not None and a.fps <= 0:
        raise ValueError('output-fps must be positive')
    a.profile = a.profile if a.profile is not None else 'auto'
    if a.profile not in ('auto', 'off', 'require'):
        raise ValueError('profile must be auto, off or require')
    if a.profile_key is not None and (not a.profile_key.strip() or '\x00' in a.profile_key):
        raise ValueError('profile-key must be a nonempty string')
    drift = arp.get('profile_drift_percent', 25)
    floor = arp.get('profile_storage_floor_gib', 50)
    if type(drift) not in (int, float) or not math.isfinite(drift) or not 0 < drift <= 100:
        raise ValueError('arp.profile_drift_percent must be within 0..100')
    if type(floor) not in (int, float) or not math.isfinite(floor) or floor < 0:
        raise ValueError('arp.profile_storage_floor_gib must be a finite number >= 0')
    a.profile_drift_percent, a.profile_storage_floor_gib = float(drift), float(floor)
    every = arp.get('profile_reconverge_every', 5)
    if type(every) is not int or every < 0:
        raise ValueError('arp.profile_reconverge_every must be an integer >= 0 (0 disables)')
    a.profile_reconverge_every = every
    a.dataset = a.dataset if a.dataset is not None else 'on'
    if a.dataset not in ('on', 'off'):
        raise ValueError('dataset must be on or off')
    scan = arp.get('dataset_scene_scan', True)
    if type(scan) is not bool:
        raise ValueError('arp.dataset_scene_scan must be true or false')
    a.dataset_scene_scan = scan
    a.requested_reserve_bytes = a.worker_vram_reserve_bytes
    a.admission = configured_admission(a, policy)
    return a, policy
