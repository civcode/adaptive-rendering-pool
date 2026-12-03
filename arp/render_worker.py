"""Render canonical scene frames on one device with an explicit thread budget.

One-shot mode renders an explicit frame list. Persistent mode polls an assignment
file written by Adaptive Rendering Pool and stops cooperatively, so a device can be
released between batches instead of being killed mid-frame.

Example: blender -b scene.blend --python-exit-code 1 --python arp/render_worker.py
  -- --frames 1-120 --device hip --bdf 0000:03:00.0 --min-free 512 --threads 15
  --approve-dedicated --output out/direct-worker
"""
import argparse, json, os, re, struct, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import bpy
from arp.render_scheduler import parse_frames
from arp.render_pool import digest
from arp.render_capacity import CapacityUnavailable, is_capacity_reading, oom_kind
from arp.render_nvidia_telemetry import MIB, query_inventory


def png_size(path):
    with open(path, 'rb') as handle:
        head = handle.read(33)
    if head[:8] != b'\x89PNG\r\n\x1a\n' or head[12:16] != b'IHDR': return None
    width, height = struct.unpack('>II', head[16:24])
    return width, height


def write_json(path, payload):
    tmp = str(path)+'.tmp'
    with open(tmp, 'w') as handle: json.dump(payload, handle, indent=1, sort_keys=True)
    os.replace(tmp, path)


def preflight_gpu(a, minimum):
    from arp.gpu_preflight import check
    if a.device == 'optix' and a.elastic_admission:
        entry = query_inventory().get(a.bdf)
        if not entry or entry['uuid'] != a.gpu_uuid or entry['free_bytes'] is None:
            raise RuntimeError('exact OptiX GPU identity or memory telemetry unavailable')
        free = entry['free_bytes'] // MIB
        return dict(backend='nvidia', bdf=a.bdf, free=free, unit='MiB',
                    minimum_requested=minimum, passes=free >= minimum, source='nvidia-smi')
    return check('nvidia' if a.device in ('optix', 'cuda') else 'amd', a.bdf, minimum)


def configure(a, s):
    """CPU, or a preflighted single GPU chosen by exact PCI BDF."""
    s.render.engine = 'CYCLES'; s.cycles.device = 'CPU'; s.cycles.samples = a.samples
    s.render.threads_mode = 'FIXED'; s.render.threads = a.threads
    if a.denoise != 'scene': s.cycles.use_denoising = (a.denoise == 'on')
    if a.device == 'cpu': return None
    from arp.render_devices import select_device

    def preflight():
        result = preflight_gpu(a, a.min_free)
        if not result['passes']:
            if a.elastic_admission and is_capacity_reading(result, a.bdf, a.device.upper()):
                raise CapacityUnavailable(result)
            raise RuntimeError('preflight failed for %s: %s free %s' % (a.bdf, result['free'], result['unit']))
        return result
    preflight()
    prefs = bpy.context.preferences.addons['cycles'].preferences
    prefs.compute_device_type = a.device.upper(); prefs.refresh_devices()
    selected = select_device(prefs.devices, a.device.upper(), a.bdf)
    for device in prefs.devices: device.use = (device == selected)
    enabled = [d for d in prefs.devices if d.use]
    if len(enabled) != 1 or enabled[0] != selected: raise RuntimeError('Cycles device isolation failed')
    s.cycles.device = 'GPU'
    return dict(preflight=preflight(), device=selected.id, backend=selected.type)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--device', choices=['cpu', 'hip', 'cuda', 'optix'], default='cpu')
    p.add_argument('--bdf'); p.add_argument('--min-free', type=int)
    p.add_argument('--approve-dedicated', action='store_true', help='explicit authorization for this render only')
    p.add_argument('--threads', type=int, default=8); p.add_argument('--samples', type=int, default=2)
    p.add_argument('--width', type=int, default=1280); p.add_argument('--height', type=int, default=720)
    p.add_argument('--denoise', choices=['scene', 'on', 'off'], default='scene')
    p.add_argument('--frames', default=''); p.add_argument('--output', required=True)
    p.add_argument('--assignment'); p.add_argument('--status'); p.add_argument('--worker', default='worker')
    p.add_argument('--poll-seconds', type=float, default=1.0); p.add_argument('--idle-timeout', type=float, default=0.0)
    p.add_argument('--identity', default='')
    p.add_argument('--parent-pid', type=int)
    p.add_argument('--nice', type=int, default=0)
    p.add_argument('--persistent-data', choices=['scene', 'on', 'off'], default='scene')
    p.add_argument('--launch-min-free', type=int)
    p.add_argument('--elastic-admission', action='store_true')
    p.add_argument('--gpu-uuid')
    p.add_argument('--preflight-per-batch', action='store_true', help='re-check free memory before every batch')
    a = p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    if min(a.threads, a.samples, a.width, a.height) <= 0: raise ValueError('invalid render settings')
    if a.elastic_admission and (a.device not in ('hip', 'optix') or not a.identity
                                or not a.assignment or not a.status or not a.parent_pid
                                or os.getppid() != a.parent_pid or not a.preflight_per_batch
                                or a.launch_min_free is None or a.launch_min_free < (a.min_free or 0)
                                or (a.device == 'optix' and not a.gpu_uuid)):
        raise ValueError('elastic admission requires an owned, preflighted pooled GPU worker')
    if a.device != 'cpu':
        if not (a.elastic_admission or a.approve_dedicated):
            raise ValueError('direct GPU worker requires --approve-dedicated')
        if not a.min_free or a.min_free <= 0 or not re.fullmatch(
                r'[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.0', a.bdf or ''):
            raise ValueError('GPU worker requires an exact function-0 PCI BDF and positive --min-free')
    out = Path(a.output).resolve(); out.mkdir(parents=True, exist_ok=True)
    if a.nice:
        if a.nice < 0: raise ValueError('only positive nice adjustments permitted')
        os.nice(a.nice)
    def refuse(kind, detail, token=0):
        if not a.elastic_admission:
            return False
        write_json(out/'capacity-refusal.json', dict(worker=a.worker, pid=os.getpid(),
                   bdf=a.bdf, identity=a.identity, token=token, kind=kind, backend=a.device.upper(),
                   detail=detail if isinstance(detail, dict) else str(detail)))
        print('CAPACITY_REFUSAL', kind, detail, flush=True)
        return True
    s = bpy.context.scene
    if a.device != 'cpu' and a.launch_min_free is not None:
        reading = preflight_gpu(a, max(a.min_free, a.launch_min_free))
        if not reading['passes']:
            if is_capacity_reading(reading, a.bdf, a.device.upper()) and refuse('launch-preflight', reading):
                return
            raise RuntimeError('scene-specific launch capacity check failed')
    try:
        gpu = configure(a, s)
    except CapacityUnavailable as exc:
        if refuse('launch-preflight', exc.reading):
            return
        raise
    except RuntimeError as exc:
        kind = oom_kind(exc, a.device.upper())
        if kind and refuse(kind, exc):
            return
        raise
    if a.persistent_data != 'scene':
        s.render.use_persistent_data = a.persistent_data == 'on'
    max_threads = int(s.render.bl_rna.properties['threads'].hard_max)
    def set_threads(n):
        if not 1 <= int(n) <= max_threads:
            raise ValueError('thread grant outside Blender property range')
        s.render.threads_mode = 'FIXED'
        s.render.threads = int(n)
    set_threads(a.threads)
    s.render.resolution_x = a.width; s.render.resolution_y = a.height; s.render.resolution_percentage = 100
    s.render.image_settings.file_format = 'PNG'
    manifest = dict(worker=a.worker, scene=str(Path(bpy.data.filepath).resolve()), device=a.device, bdf=a.bdf,
                    backend=(gpu or {}).get('backend'), threads=a.threads, samples=a.samples,
                    resolution=[a.width, a.height], denoising=s.cycles.use_denoising,
                    adaptive_sampling=s.cycles.use_adaptive_sampling, frames=[], preflight=(gpu or {}).get('preflight'),
                    identity=a.identity, persistent_data=s.render.use_persistent_data)
    manifest_path = out/'worker-manifest.json'
    # A resumed worker must not discard records written in an earlier session: resume
    # accounting and the merged manifest depend on every rendered frame staying recorded.
    recorded = {}
    if manifest_path.exists() and a.identity:
        raise RuntimeError('pooled worker output directory must be unique')
    if manifest_path.exists():
        try: prior = json.loads(manifest_path.read_text())
        except (OSError, ValueError): prior = None
        if prior and prior.get('worker') == a.worker and prior.get('scene') == manifest['scene'] \
                and prior.get('resolution') == [a.width, a.height] \
                and prior.get('samples') == a.samples and prior.get('denoising') == s.cycles.use_denoising:
            recorded = {int(f['frame_id']): dict(f) for f in prior.get('frames', []) if f.get('path')}
            manifest['resumed_records'] = len(recorded)
    manifest['frames'] = [recorded[k] for k in sorted(recorded)]
    write_json(manifest_path, manifest)
    print('WORKER_START', {k: manifest[k] for k in ('worker', 'device', 'bdf', 'backend', 'threads', 'samples', 'resolution')}, flush=True)

    # Set in assignment mode. The supervisor always publishes a stop request before
    # it signals a worker, so a cancelled render with a pending stop is cooperative.
    stop_pending = [lambda: False]

    def interrupted(frame, token, detail):
        """Blender's background SIGINT handler cancels the running render ({'CANCELLED'})
        instead of terminating Python. Discard the unpublished frame and end the worker.
        Natively (report 0003, Blender 4.5.17 HIP) the process then exits with status 1."""
        if not stop_pending[0]():
            return False
        if a.status:
            write_json(Path(a.status), dict(worker=a.worker, state='interrupted', token=token, frame=frame,
                                            detail=str(detail)[:500], rendered=len(manifest['frames'])))
        print('WORKER_INTERRUPTED', frame, flush=True)
        return True

    def render(frame, token=0):
        """True after a published frame; False when the worker must exit (refusal or interrupt)."""
        s.frame_set(frame)
        path = out/('frame_%05d.png' % frame)
        temporary = out/('.frame_%05d.partial.png' % frame) if a.identity else path
        if a.identity and path.exists(): raise RuntimeError('refusing to overwrite a published frame')
        start = time.monotonic(); s.render.filepath = str(temporary)
        try:
            result = bpy.ops.render.render(write_still=True)
        except RuntimeError as exc:
            kind = oom_kind(exc, a.device.upper())
            if kind and refuse(kind, exc, token):
                return False
            if interrupted(frame, token, exc):
                return False
            raise
        if 'FINISHED' not in result:
            if interrupted(frame, token, result):
                return False
            raise RuntimeError('render not finished')
        if a.identity: os.replace(temporary, path)
        seconds = time.monotonic()-start
        if not path.exists() or path.stat().st_size == 0: raise RuntimeError('frame %d produced no image' % frame)
        size = png_size(path)
        if size != (a.width, a.height): raise RuntimeError('frame %d resolution %s' % (frame, size))
        recorded[frame] = dict(frame_id=frame, status='rendered', path=str(path), seconds=round(seconds, 3),
                               width=size[0], height=size[1], decode_ok=True, device=a.device, threads=s.render.threads,
                               identity=a.identity, sha256=digest(path), worker=a.worker, bdf=a.bdf,
                               backend=(gpu or {}).get('backend'), token=token)
        if a.identity: write_json(out/('record-%05d.json' % frame), recorded[frame])
        manifest['frames'] = [recorded[k] for k in sorted(recorded)]
        write_json(manifest_path, manifest)
        print('WORKER_FRAME', frame, 'seconds', round(seconds, 3), flush=True)
        return True

    if a.assignment:
        assignment = Path(a.assignment); status = Path(a.status or (out/'worker-status.json'))
        seen = 0; idle_since = time.monotonic()
        def parent_gone(): return a.parent_pid is not None and os.getppid() != a.parent_pid
        def stop_requested():
            if parent_gone(): return True
            try: return json.loads(assignment.read_text()).get('action') == 'stop'
            except (OSError, ValueError): return False
        stop_pending[0] = stop_requested
        write_json(status, dict(worker=a.worker, state='idle', token=0, max_threads=max_threads))
        while True:
            if parent_gone(): return
            request = None
            if assignment.exists():
                try: request = json.loads(assignment.read_text())
                except json.JSONDecodeError: pass
            if request and int(request.get('token', 0)) > seen:
                seen = int(request['token'])
                if request.get('action') == 'stop':
                    write_json(status, dict(worker=a.worker, state='stopped', token=seen, rendered=len(manifest['frames']))); return
                if gpu and a.preflight_per_batch:
                    from arp.gpu_preflight import check
                    if a.device == 'hip':
                        root = Path('/sys/bus/pci/devices') / a.bdf
                        try:
                            total = int((root/'mem_info_vram_total').read_text())
                            used = int((root/'mem_info_vram_used').read_text())
                            if (root/'vendor').read_text().strip() != '0x1002' or not 0 <= used <= total or total <= 0:
                                raise ValueError('invalid device memory')
                            free = (total-used)/10**6
                            manifest['preflight'] = dict(bdf=a.bdf, free=free, unit='MB',
                                                         passes=free >= a.min_free, minimum_requested=a.min_free,
                                                         source='amdgpu sysfs')
                        except (OSError, ValueError):
                            manifest['preflight'] = check('amd', a.bdf, a.min_free)
                    else:
                        manifest['preflight'] = preflight_gpu(a, a.min_free)
                    if not manifest['preflight']['passes']:
                        if (is_capacity_reading(manifest['preflight'], a.bdf, a.device.upper())
                                and refuse('batch-preflight', manifest['preflight'], seen)):
                            return
                        raise RuntimeError('live batch memory preflight failed')
                set_threads(request.get('threads', a.threads))
                write_json(status, dict(worker=a.worker, state='rendering', token=seen, frames=request.get('frames', []), max_threads=max_threads))
                for frame in parse_frames(','.join(str(f) for f in request.get('frames', []))):
                    if stop_requested():
                        write_json(status, dict(worker=a.worker, state='stopped', token=seen, rendered=len(manifest['frames'])))
                        return
                    if not render(frame, seen):
                        return
                write_json(status, dict(worker=a.worker, state='idle', token=seen, rendered=len(manifest['frames']), max_threads=max_threads))
                idle_since = time.monotonic()
            else:
                if a.idle_timeout and time.monotonic()-idle_since > a.idle_timeout:
                    write_json(status, dict(worker=a.worker, state='idle-timeout', token=seen, rendered=len(manifest['frames']))); return
                time.sleep(a.poll_seconds)
    for frame in parse_frames(a.frames): render(frame)
    write_json(out/'worker-status.json', dict(worker=a.worker, state='stopped', rendered=len(manifest['frames'])))


if __name__ == '__main__':
    main()
