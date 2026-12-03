"""Marginal-gain admission through the real supervisor loop with time-based simulated GPUs.

Each simulated worker needs `frame_seconds` per frame; each simulated GPU completes
at most `gpu_fps` frames per second in total. A GPU already saturated by one worker
gains nothing from a second; an unsaturated GPU roughly doubles. No hardware.
"""
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest

from PIL import Image

from arp import render_scheduler as rs
from arp.render_elastic import WorkerAdmission
from arp.render_pool import Ledger, atomic_json, digest
from arp.render_pool_host import Worker, run_pool

A, B = '0000:03:00.0', '0000:07:00.0'
LAYOUT = {A: 3, B: 3}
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
                        marginal_gain=dict(min_gain=.10, window_frames=8))
    for k, v in over.items():
        setattr(o, k, v)
    return o


class MarginalGainLifecycleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.spawned = []

    def run_pool(self, o, gpu_fps, frame_seconds=.05, n=500, process_poll=.02):
        session = self.root/'session'
        session.mkdir()
        gpus = {b: TimedGpu(fps) for b, fps in gpu_fps.items()}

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

        admission = WorkerAdmission(LAYOUT, 0, o.worker_vram_reserve_bytes, dict.fromkeys(LAYOUT, 512 << 20),
                                    up=0., down=3., cooldown=0.)
        ledger = Ledger(range(1, n + 1))
        summary = run_pool(o, POLICY, self.root/'scene.blend', 'identity', ledger, session, 0,
                           lambda *v: None, probe=lambda *a: (DEVICES, {}), launch=launch,
                           sampler=Sampler(), safety=Safety(), memory=lambda: 65536,
                           vram_probe=lambda b: 30 << 30, process_probe=process_probe,
                           process_poll=process_poll, admission=admission)
        self.assertIsNone(summary['stop'])
        self.assertEqual(len(ledger.done), n)
        return summary['worker_admission']['marginal_gain'], summary

    def test_saturated_gpu_keeps_one_worker_and_scaling_gpu_keeps_the_second(self):
        # Workers need 50 ms per frame and idle briefly between batches, so one worker
        # reaches somewhat under 20 fps (realistic rates keep supervisor overhead small).
        # A: the GPU itself caps at 8 fps, so one worker saturates it. B: the GPU allows
        # 200 fps, so a second worker adds about as much as the first.
        result, summary = self.run_pool(options(), {A: 8., B: 200.})
        second = {v['bdf']: v for v in result['verdicts'] if v['detail'].get('workers_before') == 1}
        self.assertEqual(second[A]['action'], 'retire')
        self.assertEqual(second[B]['action'], 'keep')
        self.assertEqual(result['caps'].get(A), 1)
        self.assertLess(second[A]['gain'], .1)
        self.assertGreater(second[B]['gain'], .5)
        retired = [e for e in summary['worker_admission']['events']
                   if e['action'] == 'exit' and e['bdf'] == A and e['reason'] == 'resource release']
        self.assertEqual(len(retired), 1)
        self.assertFalse(summary['failures'])

    def test_kept_trial_does_not_contaminate_the_next_baseline(self):
        result, _ = self.run_pool(options(), {A: 200., B: 200.})
        measured = [v for v in result['verdicts']
                    if v['detail'].get('after') and v['detail'].get('baseline')]
        kept_pairs = [(prev, current) for prev, current in zip(measured, measured[1:])
                      if prev['action'] in ('keep', 'inconclusive')]
        self.assertTrue(kept_pairs, 'need consecutive measured trials after a retained worker')
        for previous, current in kept_pairs:
            self.assertGreaterEqual(current['detail']['baseline']['start'],
                                    previous['detail']['after']['end'])

    def test_disabled_rule_adds_workers_without_trials(self):
        result, summary = self.run_pool(options(marginal_gain=None), {A: 8., B: 200.}, n=150)
        self.assertEqual(result, dict(enabled=False))
        self.assertGreaterEqual(summary['worker_admission']['peak_workers'][A], 2)


if __name__ == '__main__':
    unittest.main()
