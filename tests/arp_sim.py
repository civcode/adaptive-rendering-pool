"""Shared simulated ARP supervisor/worker harness for local lifecycle tests (no GPU, no bpy).

The simulated worker mirrors arp/render_worker.py's observable protocol:
  * it publishes no status until its own launch capacity checks pass;
  * it publishes capacity-refusal.json with the token it was acting on
    (0 for launch preflight, the lease token for batch/render refusals);
  * it publishes one record file per fully rendered frame and never overwrites
    a published frame.
"""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from arp import render_scheduler as rs
from arp.render_elastic import WorkerAdmission
from arp.render_pool import Ledger, atomic_json, digest
from arp.render_pool_host import Worker, run_pool, configured_admission

A, B, N = '0000:03:00.0', '0000:07:00.0', '0000:04:00.0'
AUTO = {A: None, B: None}
FIXED = {A: 3, B: 2}
FLOOR = 512 * 2**20
POLICY = {'devices': [dict(name=b, bdf=b, backend='HIP', vendor='amd', min_free_mib=512)
                      for b in (A, B)]}
DEVICES = {b: (rs.Device.from_config(raw), {'free_mib': 18000, 'unit': 'MiB'})
           for b, raw in zip((A, B), POLICY['devices'])}


def opts(layout=AUTO, threads=12, estimate=0, reserve=FLOOR, **over):
    o = SimpleNamespace(cpu_admission_threshold=80, min_free=512, device_poll=.005, estimate_bytes=estimate,
                        worker_vram_reserve_bytes=reserve, gpu_worker_layout=dict(layout),
                        min_host_free_mib=4096, feedback_seconds=.01, restart_delay=.001,
                        threads_per_worker=threads, batch_frames=3, target_batch_seconds=2.,
                        stop_grace=1., poll=.001, width=8, height=8)
    for key, value in over.items():
        setattr(o, key, value)
    return o


def admission(o, up=0., down=3., cooldown=0., floors=None, layout=None, estimate=None, reserve=None):
    return WorkerAdmission(dict(layout if layout is not None else o.gpu_worker_layout),
                           o.estimate_bytes if estimate is None else estimate,
                           o.worker_vram_reserve_bytes if reserve is None else reserve,
                           dict.fromkeys(layout if layout is not None else o.gpu_worker_layout,
                                         FLOOR if floors is None else floors),
                           up=up, down=down, cooldown=cooldown)


class Sampler:
    cpus = set(range(32))

    def sample(self, pids):
        return dict(host_busy=16., demand={k: 2. for k in pids}, capacity=32, seconds=.5)


class Safety:
    def check(self, devices):
        return None


class SimProcess:
    """One pooled HIP worker. `refuse_at` selects the simulated failure kind."""

    def __init__(self, folder, name, key, bdf, identity, rendered, pid, sim, kind=None, frame=None):
        self.folder, self.name, self.key, self.bdf = folder, name, key, bdf
        self.identity, self.rendered, self.pid, self.sim = identity, rendered, pid, sim
        self.returncode = None
        self.seen = 0
        self.pending = []
        self.threads = 12
        self.signals = []
        self.rendered_here = 0
        self.kind = kind
        self.refuse_frame = frame          # 1-based frame ordinal for render refusals
        self.frames = {}
        self.backend = 'OPTIX' if bdf == N else 'HIP'

    def _reading(self):
        return dict(bdf=self.bdf, unit='MiB',
                    backend='nvidia' if self.backend == 'OPTIX' else 'amd',
                    free=4000, minimum_requested=5500, passes=False)

    def _status(self, state, **extra):
        atomic_json(self.folder/'status.json', dict(worker=self.name, state=state, token=self.seen,
                    max_threads=256, **extra))

    def _refuse(self, kind, detail, token):
        atomic_json(self.folder/'capacity-refusal.json', dict(worker=self.name, pid=self.pid,
                    bdf=self.bdf, identity=self.identity, token=token, kind=kind, backend=self.backend,
                    detail=detail if isinstance(detail, dict) else str(detail)))

    def _read_assignment(self):
        try:
            return json.loads((self.folder/'assignment.json').read_text())
        except (OSError, ValueError):
            return None

    def publish_frames(self):
        """Publish completed frames and the idle status, as the worker does after a batch."""
        for frame in list(self.pending):
            image = self.folder/('frame_%05d.png' % frame)
            Image.new('RGB', (8, 8), (frame % 255, frame % 7, frame % 5)).save(image)
            atomic_json(self.folder/('record-%05d.json' % frame), dict(
                frame_id=frame, path=str(image), identity=self.identity, sha256=digest(image),
                worker=self.name, seconds=.05, device=self.backend.lower(), backend=self.backend,
                token=self.seen, bdf=self.bdf, threads=self.threads))
            self.frames[frame] = image
            self.rendered.append((self.key, frame))
            self.rendered_here += 1
            if self.rendered_here == 1:
                atomic_json(self.folder/'runtime.json', dict(
                    worker=self.name, denoise_device='gpu', denoising_use_gpu=True,
                    mapped_libraries=['/opt/sim/libamdhip64.so.6']))
        self.pending = []

    def poll(self):
        if self.returncode is not None:
            return self.returncode
        if self.kind == 'launch-preflight' and self.seen == 0 and not self.frames:
            # Launch capacity check fails before any status or lease is acknowledged.
            self._refuse('launch-preflight', self._reading(), 0)
            self.returncode = 1
            return self.returncode
        if self.kind == 'optix-configure-oom' and self.seen == 0:
            self._refuse('optix-oom', 'OPTIX_ERROR_MEMORY_ALLOCATION_FAILED', 0)
            self.returncode = 0
            return self.returncode
        if self.seen == 0 and self.kind != 'launch-preflight':
            self._status('idle')            # the real worker writes idle only after launch checks
        request = self._read_assignment()
        if not request or int(request.get('token', 0)) <= self.seen:
            return None
        self.seen = int(request['token'])
        if request.get('action') == 'stop':
            self.returncode = 0
            self._status('stopped', rendered=len(self.frames))
            return self.returncode
        self.pending = list(request.get('frames', []))
        self.threads = request.get('threads', 12)
        if self.kind == 'batch-preflight':
            self._refuse('batch-preflight', self._reading(), self.seen)
            self.returncode = 0
            return self.returncode
        self._status('rendering', frames=self.pending)
        if self.kind == 'hip-oom' and self.rendered_here + 1 >= (self.refuse_frame or 1):
            self._refuse('hip-oom', 'Error: hipErrorOutOfMemory in HIP device ' + self.bdf, self.seen)
            self.returncode = 0
            return self.returncode
        if self.kind == 'optix-oom':
            good = max(0, (self.refuse_frame or 1)-1-self.rendered_here)
            if good < len(self.pending):
                self.pending = self.pending[:good]
                self.publish_frames()
                self._refuse('optix-oom', 'CUDA_ERROR_OUT_OF_MEMORY', self.seen)
                self.returncode = 0
                return self.returncode
        if self.kind == 'unknown-error':
            self.returncode = 1           # uncaught render failure, no refusal record
            return self.returncode
        self.publish_frames()
        self._status('idle', rendered=len(self.frames))
        return None

    # Real background Blender handles SIGINT itself: the render is cancelled and the
    # ARP worker exits 0 after publishing 'interrupted' (1 if the cancel surfaced as an
    # error; 2 from Blender's own handler on a second SIGINT). SIGTERM terminates.
    sigint_returncode = 0

    def send_signal(self, sig):
        self.signals.append(int(sig))
        if int(sig) == 2:
            self._status('interrupted')
            self.returncode = self.sigint_returncode
        else:
            self.returncode = -int(sig)


class Harness:
    def __init__(self, root, identity='arp-identity'):
        self.root = Path(root)
        self.session = self.root/'session'
        self.session.mkdir(parents=True, exist_ok=True)
        self.identity = identity
        self.spawned, self.rendered, self.notes = [], [], []

    def knob(self, key, index):
        """Per-spawn hook: return (refusal kind, frame ordinal) for this simulated worker."""
        return None, None

    def launch(self, o, scene, key, device, threads, identity, session, lock_fd, note):
        name = f'arp-{len(self.spawned)}'
        folder = self.session/('worker-'+name)
        folder.mkdir()
        atomic_json(folder/'assignment.json', dict(action='wait', token=0))
        pid = 40000 + len(self.spawned)
        kind, frame = self.knob(key, len(self.spawned))
        proc = SimProcess(folder, name, key, device.bdf, identity, self.rendered, pid, self, kind, frame)
        self.spawned.append(Worker(key, name, device, folder, proc, (folder/'log').open('wb')))
        return self.spawned[-1]

    def resident_bytes(self, bdf, per_worker=3_000_000_000):
        return sum(per_worker for w in self.spawned
                   if w.device.bdf == bdf and w.process.returncode is None and w.process.frames)

    def processes(self, peaks=None):
        peaks = peaks or {}
        out = {}
        for bdf in (A, B):
            out[bdf] = {w.process.pid: peaks.get(bdf, 3_000_000_000) for w in self.spawned
                        if w.device.bdf == bdf and w.process.returncode is None and w.process.frames}
        return out

    def run(self, o, free, n=120, process_probe=None, policy=None, memory=None, up=0.,
            cooldown=0., down=3., admission_obj=None, device_probe=None, sampler=None, safety=None,
            **extra):
        ledger = Ledger(range(1, n+1))
        c = admission_obj or admission(o, up=up, down=down, cooldown=cooldown)
        probe = process_probe if process_probe is not None else self.processes
        with patch('arp.render_pool_host.configured_admission', return_value=c):
            summary = run_pool(o, policy or POLICY, self.root/'scene.blend', self.identity, ledger,
                               self.session, 0, lambda *v: self.notes.append(v),
                               probe=device_probe or (lambda *args: (DEVICES, {})),
                               launch=self.launch, sampler=sampler or Sampler(), safety=safety or Safety(),
                               memory=memory or (lambda: 65536), vram_probe=free,
                               process_probe=probe, process_poll=.001, **extra)
        return ledger, summary

    def events(self, summary, action=None):
        rows = summary['worker_admission']['events']
        return [e for e in rows if action is None or e['action'] == action]

    def workers_by_bdf(self, bdf):
        return [w for w in self.spawned if w.device.bdf == bdf]
