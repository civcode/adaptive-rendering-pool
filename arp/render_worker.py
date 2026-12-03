"""Persistent ARP GPU worker: renders leased scene frames on one exact HIP or OptiX device.

Launched only by the ARP supervisor (`arp/render_pool_host.py`), never directly. It
polls an assignment file, renders each leased batch with an explicit thread grant,
publishes one record per validated frame and stops cooperatively, so a device can be
released between batches instead of being killed mid-frame.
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
from arp.render_devices import mapped_runtime_libraries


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
    if a.device == 'optix':
        entry = query_inventory().get(a.bdf)
        if not entry or entry['uuid'] != a.gpu_uuid or entry['free_bytes'] is None:
            raise RuntimeError('exact OptiX GPU identity or memory telemetry unavailable')
        free = entry['free_bytes'] // MIB
        return dict(backend='nvidia', bdf=a.bdf, free=free, unit='MiB',
                    minimum_requested=minimum, passes=free >= minimum, source='nvidia-smi')
    return check('amd', a.bdf, minimum)


def configure(a, s):
    """A preflighted single GPU chosen by exact PCI BDF."""
    s.render.engine = 'CYCLES'; s.cycles.device = 'CPU'; s.cycles.samples = a.samples
    s.render.threads_mode = 'FIXED'; s.render.threads = a.threads
    if a.denoise != 'scene': s.cycles.use_denoising = (a.denoise == 'on')
    if a.denoise_device != 'scene': s.cycles.denoising_use_gpu = (a.denoise_device == 'gpu')
    from arp.render_devices import select_device

    def preflight():
        result = preflight_gpu(a, a.min_free)
        if not result['passes']:
            if is_capacity_reading(result, a.bdf, a.device.upper()):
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
    p.add_argument('--device', choices=['hip', 'optix'], required=True)
    p.add_argument('--bdf', required=True); p.add_argument('--min-free', type=int, required=True)
    p.add_argument('--threads', type=int, required=True); p.add_argument('--samples', type=int, required=True)
    p.add_argument('--width', type=int, required=True); p.add_argument('--height', type=int, required=True)
    p.add_argument('--denoise', choices=['scene', 'on', 'off'], default='scene')
    p.add_argument('--denoise-device', choices=['scene', 'gpu', 'cpu'], default='scene')
    p.add_argument('--output', required=True)
    p.add_argument('--assignment', required=True); p.add_argument('--status', required=True)
    p.add_argument('--worker', required=True)
    p.add_argument('--poll-seconds', type=float, default=.2)
    p.add_argument('--identity', required=True)
    p.add_argument('--parent-pid', type=int, required=True)
    p.add_argument('--persistent-data', choices=['scene', 'on', 'off'], default='scene')
    p.add_argument('--launch-min-free', type=int, required=True)
    p.add_argument('--gpu-uuid')
    # Kept for the supervisor's command line; both are mandatory for a pooled worker.
    p.add_argument('--elastic-admission', action='store_true')
    p.add_argument('--preflight-per-batch', action='store_true', help='re-check free memory before every batch')
    a = p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    if min(a.threads, a.samples, a.width, a.height) <= 0: raise ValueError('invalid render settings')
    if (not a.elastic_admission or not a.preflight_per_batch or not a.identity
            or os.getppid() != a.parent_pid or a.launch_min_free < a.min_free
            or (a.device == 'optix' and not a.gpu_uuid)):
        raise ValueError('a pooled GPU worker must be owned and preflighted by the ARP supervisor')
    if a.min_free <= 0 or not re.fullmatch(r'[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.0', a.bdf):
        raise ValueError('GPU worker requires an exact function-0 PCI BDF and positive --min-free')
    out = Path(a.output).resolve(); out.mkdir(parents=True, exist_ok=True)

    def refuse(kind, detail, token=0):
        write_json(out/'capacity-refusal.json', dict(worker=a.worker, pid=os.getpid(),
                   bdf=a.bdf, identity=a.identity, token=token, kind=kind, backend=a.device.upper(),
                   detail=detail if isinstance(detail, dict) else str(detail)))
        print('CAPACITY_REFUSAL', kind, detail, flush=True)
        return True
    s = bpy.context.scene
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
                    backend=gpu['backend'], threads=a.threads, samples=a.samples,
                    resolution=[a.width, a.height], denoising=s.cycles.use_denoising,
                    adaptive_sampling=s.cycles.use_adaptive_sampling, preflight=gpu['preflight'],
                    identity=a.identity, persistent_data=s.render.use_persistent_data)
    # Written once: per-frame record files are authoritative and the supervisor
    # never reads this file, so it is not rewritten after every frame.
    manifest_path = out/'worker-manifest.json'
    recorded = {}
    if manifest_path.exists():
        raise RuntimeError('pooled worker output directory must be unique')
    write_json(manifest_path, manifest)
    print('WORKER_START', {k: manifest[k] for k in ('worker', 'device', 'bdf', 'backend', 'threads', 'samples', 'resolution')}, flush=True)

    assignment, status = Path(a.assignment), Path(a.status)

    def parent_gone():
        return os.getppid() != a.parent_pid

    def stop_requested():
        if parent_gone(): return True
        try: return json.loads(assignment.read_text()).get('action') == 'stop'
        except (OSError, ValueError): return False

    def interrupted(frame, token, detail):
        """Blender's background SIGINT handler cancels the running render ({'CANCELLED'})
        instead of terminating Python. Discard the unpublished frame and end the worker.
        Natively (report 0003, Blender 4.5.17 HIP) the process then exits with status 1."""
        # The supervisor always publishes a stop request before it signals a worker,
        # so a cancelled render with a pending stop is cooperative.
        if not stop_requested():
            return False
        write_json(status, dict(worker=a.worker, state='interrupted', token=token, frame=frame,
                                            detail=str(detail)[:500], rendered=len(recorded)))
        print('WORKER_INTERRUPTED', frame, flush=True)
        return True

    def batch_preflight():
        """Fresh free-memory check before every batch (HIP sysfs, else vendor tool)."""
        if a.device == 'optix':
            return preflight_gpu(a, a.min_free)
        root = Path('/sys/bus/pci/devices') / a.bdf
        try:
            total = int((root/'mem_info_vram_total').read_text())
            used = int((root/'mem_info_vram_used').read_text())
            if (root/'vendor').read_text().strip() != '0x1002' or not 0 <= used <= total or total <= 0:
                raise ValueError('invalid device memory')
        except (OSError, ValueError):
            return preflight_gpu(a, a.min_free)
        free = (total-used)/MIB
        return dict(bdf=a.bdf, free=free, unit='MiB', passes=free >= a.min_free,
                    minimum_requested=a.min_free, source='amdgpu sysfs')

    def render(frame, token=0):
        """True after a published frame; False when the worker must exit (refusal or interrupt)."""
        s.frame_set(frame)
        path = out/('frame_%05d.png' % frame)
        temporary = out/('.frame_%05d.partial.png' % frame)
        if path.exists(): raise RuntimeError('refusing to overwrite a published frame')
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
        os.replace(temporary, path)
        finished = time.monotonic()  # CLOCK_MONOTONIC, comparable with the supervisor
        seconds = finished-start
        if not path.exists() or path.stat().st_size == 0: raise RuntimeError('frame %d produced no image' % frame)
        size = png_size(path)
        if size != (a.width, a.height): raise RuntimeError('frame %d resolution %s' % (frame, size))
        recorded[frame] = dict(frame_id=frame, status='rendered', path=str(path), seconds=round(seconds, 3),
                               width=size[0], height=size[1], decode_ok=True, device=a.device, threads=s.render.threads,
                               identity=a.identity, sha256=digest(path), worker=a.worker, bdf=a.bdf,
                               backend=gpu['backend'], token=token, finished_monotonic=finished)
        write_json(out/('record-%05d.json' % frame), recorded[frame])
        if len(recorded) == 1:
            # After the first frame every lazily loaded device module (OIDN, HIP, CUDA) is mapped.
            write_json(out/'runtime.json', dict(
                worker=a.worker, denoise=a.denoise, denoise_device=a.denoise_device,
                denoiser=s.cycles.denoiser, use_denoising=s.cycles.use_denoising,
                denoising_use_gpu=s.cycles.denoising_use_gpu,
                ld_library_path=os.environ.get('LD_LIBRARY_PATH'),
                mapped_libraries=mapped_runtime_libraries()))
        print('WORKER_FRAME', frame, 'seconds', round(seconds, 3), flush=True)
        return True

    seen = 0
    write_json(status, dict(worker=a.worker, state='idle', token=0, max_threads=max_threads))
    while True:
        if parent_gone(): return
        request = None
        if assignment.exists():
            try: request = json.loads(assignment.read_text())
            except json.JSONDecodeError: pass
        if not request or int(request.get('token', 0)) <= seen:
            time.sleep(a.poll_seconds)
            continue
        seen = int(request['token'])
        if request.get('action') == 'stop':
            write_json(status, dict(worker=a.worker, state='stopped', token=seen, rendered=len(recorded)))
            return
        manifest['preflight'] = batch_preflight()
        if not manifest['preflight']['passes']:
            if (is_capacity_reading(manifest['preflight'], a.bdf, a.device.upper())
                    and refuse('batch-preflight', manifest['preflight'], seen)):
                return
            raise RuntimeError('live batch memory preflight failed')
        set_threads(request.get('threads', a.threads))
        write_json(status, dict(worker=a.worker, state='rendering', token=seen, frames=request.get('frames', []), max_threads=max_threads))
        for frame in parse_frames(','.join(str(f) for f in request.get('frames', []))):
            if stop_requested():
                write_json(status, dict(worker=a.worker, state='stopped', token=seen, rendered=len(recorded)))
                return
            if not render(frame, seen):
                return
        write_json(status, dict(worker=a.worker, state='idle', token=seen, rendered=len(recorded), max_threads=max_threads))

if __name__ == '__main__':
    main()
