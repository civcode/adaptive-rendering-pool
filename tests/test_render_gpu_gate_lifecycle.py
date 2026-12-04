"""GPU utilization admission through the real supervisor loop with simulated GPUs.

Each simulated worker needs `frame_seconds` per frame. The simulated amdgpu
utilization of a GPU is min(100, live workers x per-worker share), so a GPU whose
share is 100% is saturated by one worker. No hardware.
"""
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from arp import render_scheduler as rs
from arp.render_elastic import WorkerAdmission
from arp.render_pool import Ledger, atomic_json, digest
from arp.render_pool_host import Worker, run_pool

A, B = '0000:03:00.0', '0000:07:00.0'
LAYOUT = {A: 6, B: 6}
POLICY = {'devices': [dict(name=b, bdf=b, backend='HIP', vendor='amd', min_free_mib=512) for b in LAYOUT]}
DEVICES = {b: (rs.Device.from_config(raw), {'free_mib': 30000, 'unit': 'MiB'})
           for b, raw in zip(LAYOUT, POLICY['devices'])}


class Sampler:
    cpus = set(range(32))

    def sample(self, pids):
        return dict(host_busy=4., demand={k: 1. for k in pids}, capacity=32, seconds=.5)


class Safety:
    def check(self, devices):
        return None


class TimedGpu:
    def __init__(self, fps):
        self.spacing = 1 / fps
        self.next_free = 0.


class TimedProcess:
    def __init__(self, path, name, bdf, gpu, frame_seconds, identity, pid):
        self.path, self.name, self.bdf, self.gpu = path, name, bdf, gpu
        self.frame_seconds, self.identity, self.pid = frame_seconds, identity, pid
        self.returncode, self.seen, self.pending, self.threads = None, 0, [], 6
        self.current = None        # (frame, finish time)
        self.signals = []

    def _status(self, state):
        atomic_json(self.path/'status.json', dict(state=state, token=self.seen, max_threads=256))

    def poll(self):
        if self.returncode is not None:
            return self.returncode
        now = time.monotonic()
        req = json.loads((self.path/'assignment.json').read_text())
        if req['action'] == 'stop' and self.current is None:
            self.returncode = 0
            return 0
        if req['action'] == 'batch' and req['token'] > self.seen:
            self.seen, self.pending, self.threads = req['token'], list(req['frames']), req['threads']
            self._status('rendering')
        if self.current is None and self.pending and req['action'] != 'stop':
            frame = self.pending.pop(0)
            finish = max(now + self.frame_seconds, self.gpu.next_free + self.gpu.spacing)
            self.gpu.next_free = finish
            self.current = (frame, finish)
        if self.current is not None and now >= self.current[1]:
            frame, finish = self.current
            self.current = None
            image = self.path/('frame_%05d.png' % frame)
            Image.new('RGB', (8, 8), (frame % 255, 0, 0)).save(image)
            atomic_json(self.path/('record-%05d.json' % frame), dict(
                frame_id=frame, path=str(image), identity=self.identity, sha256=digest(image),
                worker=self.name, seconds=self.frame_seconds, device='hip', backend='HIP', bdf=self.bdf,
                threads=self.threads, token=self.seen, finished_monotonic=finish))
            if not self.pending:
                self._status('idle')
        return None

    def send_signal(self, sig):
        self.signals.append(sig)
        self.returncode = -int(sig)


def options(**over):
    o = SimpleNamespace(cpu_admission_threshold=80, min_free=512, device_poll=.005, estimate_bytes=0,
                        worker_vram_reserve_bytes=1 << 30, gpu_worker_layout=LAYOUT, require_layout=False,
                        min_host_free_mib=4096, feedback_seconds=.05, restart_delay=.001,
                        threads_per_worker=6, batch_frames=4, target_batch_seconds=.4, stop_grace=1.,
                        poll=.001, width=8, height=8, worker_scale_up_seconds=0.,
                        worker_scale_down_seconds=3., worker_cooldown_seconds=0.,
                        gpu_admission=dict(threshold=90., window=1.5))
    for k, v in over.items():
        setattr(o, k, v)
    return o


class GpuGateLifecycleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.spawned = []

    def live(self, bdf):
        return sum(w.device.bdf == bdf and w.process.returncode is None for w in self.spawned)

    def run_pool(self, o, share, frame_seconds=.05, n=500, process_poll=.02):
        session = self.root/'session'
        session.mkdir()
        gpus = {b: TimedGpu(1000.) for b in LAYOUT}

        def launch(opts, scene, key, device, threads, identity, session, lock_fd, note):
            name = f'w{len(self.spawned)}'
            folder = session/('worker-'+name)
            folder.mkdir()
            atomic_json(folder/'assignment.json', dict(action='wait', token=0))
            atomic_json(folder/'status.json', dict(state='idle', token=0, max_threads=256))
            proc = TimedProcess(folder, name, device.bdf, gpus[device.bdf], frame_seconds, identity,
                                40000 + len(self.spawned))
            w = Worker(key, name, device, folder, proc, (folder/'log').open('wb'))
            self.spawned.append(w)
            return w

        def process_probe():
            return {b: {w.process.pid: 1 << 30 for w in self.spawned
                        if w.device.bdf == b and w.process.returncode is None} for b in LAYOUT}

        admission = WorkerAdmission(o.gpu_worker_layout, 0, o.worker_vram_reserve_bytes, dict.fromkeys(LAYOUT, 512 << 20),
                                    up=0., down=3., cooldown=0.)
        ledger = Ledger(range(1, n + 1))
        with patch('arp.render_pool_host.amd_busy_percent',
                   side_effect=lambda bdf: min(100., self.live(bdf) * share[bdf])), \
             patch('arp.render_pool_host.amd_power_watts',
                   side_effect=lambda bdf: 20. + 50. * self.live(bdf)):
            summary = run_pool(o, POLICY, self.root/'scene.blend', 'identity', ledger, session, 0,
                               lambda *v: None, probe=lambda *a: (DEVICES, {}), launch=launch,
                               sampler=Sampler(), safety=Safety(), memory=lambda: 65536,
                               vram_probe=lambda b: 30 << 30, process_probe=process_probe,
                               process_poll=process_poll, admission=admission)
        self.assertIsNone(summary['stop'])
        self.assertEqual(len(ledger.done), n)
        self.assertFalse(summary['failures'])
        return summary['worker_admission']

    def test_saturated_gpu_stays_at_one_worker_and_unsaturated_gpu_grows_until_saturated(self):
        # A: one worker already shows 100%. B: 40% per worker, so 1 -> 40%, 2 -> 80%
        # (still <= 90%, another worker may start), 3 -> 100% (no further worker).
        admission = self.run_pool(options(), {A: 100., B: 40.})
        self.assertEqual(admission['peak_workers'][A], 1)
        self.assertEqual(admission['peak_workers'][B], 3)
        gate = admission['gpu_admission']
        self.assertTrue(gate['enabled'])
        self.assertGreaterEqual(gate['blocked_episodes'].get(A, 0), 1)
        spawns = [e for e in admission['events'] if e['action'] == 'spawn']
        for e in spawns[2:]:          # every extra worker was admitted by a settled, fresh reading
            self.assertTrue(e['gpu_gate']['allowed'], e)
            self.assertLessEqual(e['gpu_gate']['average_percent'], 90.)

    def test_gate_is_rechecked_after_decision_before_spawn(self):
        # Simulate a decision made on an earlier permissive sample while the
        # launch-time observation has since become saturated or unavailable.
        from arp.render_gpu_gate import GpuUtilizationGate
        original = GpuUtilizationGate.observation

        def blocked(gate, bdf, now):
            return {**original(gate, bdf, now), 'allowed': False}

        with patch.object(GpuUtilizationGate, 'allows', return_value=True), \
             patch.object(GpuUtilizationGate, 'observation', blocked):
            admission = self.run_pool(options(), {A: 40., B: 40.}, n=150)
        self.assertEqual(admission['peak_workers'], {A: 1, B: 1})

    def test_disabled_gate_adds_workers_on_a_saturated_gpu(self):
        admission = self.run_pool(options(gpu_admission=None), {A: 100., B: 40.}, n=150)
        self.assertEqual(admission['gpu_admission'], dict(enabled=False))
        self.assertGreaterEqual(admission['peak_workers'][A], 2)

    def test_missing_utilization_blocks_extra_workers_only(self):
        admission = self.run_pool(options(), {A: float('nan'), B: float('nan')}, n=150)
        self.assertEqual(admission['peak_workers'], {A: 1, B: 1})

    def test_step_schedule_adds_a_worker_per_interval_up_to_the_ceiling_and_logs_power(self):
        import json
        o = options(gpu_admission=None, worker_step_seconds=.4, gpu_worker_layout={A: 3, B: 3})
        admission = self.run_pool(o, {A: 100., B: 100.}, n=500)
        self.assertEqual(admission['peak_workers'], {A: 3, B: 3})
        self.assertEqual(admission['step_schedule'], dict(enabled=True, seconds=.4))
        events = admission['events']
        for bdf in (A, B):
            warms = [e['seconds'] for e in events if e['action'] == 'warm' and e['bdf'] == bdf]
            spawns = [e['seconds'] for e in events if e['action'] == 'spawn' and e['bdf'] == bdf]
            for previous_warm, spawn in zip(warms, spawns[1:]):
                self.assertGreaterEqual(spawn - previous_warm, .4 - 1e-6)
        rows = [json.loads(line) for line in Path(admission['gpu_samples']['path']).read_text().splitlines()]
        self.assertTrue(rows)
        self.assertTrue(all(r['power_w'] == 20. + 50. * r['workers'] for r in rows))
        self.assertEqual(max(r['warm_workers'] for r in rows if r['bdf'] == A), 3)


if __name__ == '__main__':
    unittest.main()
