"""Power admission and per-GPU parallel starts through the real supervisor loop.

Each simulated worker needs `frame_seconds` per frame. A GPU's simulated power is a
function of its warm workers, so a GPU whose power stops rising is saturated.
No hardware.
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
                        power_admission=dict(threshold=.04, window=2.5, settle=.5, min_samples=4))
    for k, v in over.items():
        setattr(o, k, v)
    return o


class PowerLifecycleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.spawned = []

    def warm(self, bdf):
        return sum(w.device.bdf == bdf and w.process.returncode is None and w.completed > 0
                   for w in self.spawned)

    def run_pool(self, o, power, frame_seconds=.05, n=1500, process_poll=.02, memory=65536,
                 rss=lambda process: None, gpu_fps=None, sampler=None, required=False):
        session = self.root/'session'
        session.mkdir()
        gpus = {b: TimedGpu((gpu_fps or {}).get(b, 1000.)) for b in LAYOUT}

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

        admission = WorkerAdmission(o.gpu_worker_layout, 0, o.worker_vram_reserve_bytes,
                                    dict.fromkeys(LAYOUT, 512 << 20), up=0., down=3., cooldown=0.,
                                    required=required)
        ledger = Ledger(range(1, n + 1))
        with patch('arp.render_pool_host.amd_busy_percent', side_effect=lambda bdf: None), \
             patch('arp.render_pool_host.amd_power_watts', side_effect=lambda bdf: power[bdf](self.warm(bdf))):
            summary = run_pool(o, POLICY, self.root/'scene.blend', 'identity', ledger, session, 0,
                               lambda *v: None, probe=lambda *a: (DEVICES, {}), launch=launch,
                               sampler=sampler or Sampler(), safety=Safety(), memory=lambda: memory,
                               vram_probe=lambda b: 30 << 30, process_probe=process_probe,
                               process_poll=process_poll, admission=admission, rss_probe=rss)
        self.assertIsNone(summary['stop'])
        self.assertEqual(len(ledger.done), n)
        self.assertFalse(summary['failures'])
        return summary['worker_admission']

    def test_saturated_gpu_retires_its_second_and_scaling_gpu_stops_after_three(self):
        # A: the GPU completes at most 10 fps (one 20 fps worker saturates it). B: at most 45 fps.
        # Power follows the work done (flat on A, +40 W per worker up to three on B).
        power = {A: lambda warm: 100. if warm else 20.,
                 B: lambda warm: 60. + 40. * min(warm, 3)}
        admission = self.run_pool(options(), power, n=1800, gpu_fps={A: 10., B: 45.})
        gate = admission['round_admission']
        self.assertTrue(gate['enabled'])
        self.assertEqual(gate['caps'], {A: 1, B: 3})
        verdicts = {(v['bdf'], v['workers_before']): v for v in gate['verdicts']}
        self.assertEqual(verdicts[A, 1]['action'], 'retire')
        self.assertEqual(verdicts[B, 1]['action'], 'keep')
        self.assertEqual(verdicts[B, 2]['action'], 'keep')
        self.assertEqual(verdicts[B, 3]['action'], 'retire')
        self.assertEqual(admission['peak_workers'], {A: 2, B: 4})
        # Round 1 started both GPUs' second workers together.
        first_round = gate['rounds'][0]
        self.assertEqual(sorted(first_round['candidates']), [A, B])
        retired = [e for e in admission['events'] if e['action'] == 'exit' and e['reason'] == 'resource release']
        self.assertEqual(len(retired), 2)

    def test_identical_gpus_grow_in_the_same_rounds(self):
        power = {b: (lambda warm: 60. + 40. * min(warm, 3)) for b in LAYOUT}
        admission = self.run_pool(options(), power, n=2000, gpu_fps={A: 45., B: 45.})
        spawns = {b: [e['seconds'] for e in admission['events'] if e['action'] == 'spawn' and e['bdf'] == b]
                  for b in LAYOUT}
        # Extra workers on identical GPUs start together and are measured over the same window.
        for a_time, b_time in zip(spawns[A][1:3], spawns[B][1:3]):
            self.assertLess(abs(a_time - b_time), 1.)
        rounds = admission['round_admission']['rounds']
        self.assertEqual(sorted(rounds[0]['candidates']), [A, B])
        self.assertEqual(sorted(rounds[1]['candidates']), [A, B])
        # Run dataset probe: one warm worker per GPU, measured before the first round.
        probe = admission['probe']
        self.assertEqual(sorted(probe['before']), [A, B])
        self.assertTrue(all(probe['before'][b]['fps'] for b in LAYOUT))

    def test_disabled_rule_adds_workers_on_a_saturated_gpu(self):
        power = {b: (lambda warm: 100.) for b in LAYOUT}
        admission = self.run_pool(options(power_admission=None), power, n=300)
        self.assertEqual(admission['round_admission'], dict(enabled=False))
        self.assertGreaterEqual(admission['peak_workers'][A], 2)

    def starts_overlap(self, admission):
        """Whether a worker was spawned while a worker on another GPU was still starting."""
        events = admission['events']
        starting = {}
        for e in events:
            if e['action'] == 'spawn':
                if any(b != e['bdf'] for b in starting.values()):
                    return True
                starting[e['worker']] = e['bdf']
            elif e['action'] in ('warm', 'exit'):
                starting.pop(e['worker'], None)
        return False

    def test_first_workers_start_one_at_a_time_until_host_ram_per_worker_is_known(self):
        power = {b: (lambda warm: 100.) for b in LAYOUT}
        admission = self.run_pool(options(power_admission=None, gpu_worker_layout={A: 3, B: 3}), power,
                                  n=300, frame_seconds=.1, rss=lambda process: 1 << 30)
        events = [e for e in admission['events'] if e['action'] in ('spawn', 'warm')]
        self.assertEqual([(e['action'], e['bdf']) for e in events[:2]], [('spawn', A), ('warm', A)])
        self.assertTrue(self.starts_overlap(admission))       # later starts on different GPUs overlap
        self.assertEqual(admission['host_ram']['worker_peak_rss_bytes'], 1 << 30)

    def test_tight_host_ram_keeps_starts_serial_without_stopping(self):
        power = {b: (lambda warm: 100.) for b in LAYOUT}
        admission = self.run_pool(options(power_admission=None, gpu_worker_layout={A: 3, B: 3}), power,
                                  n=300, frame_seconds=.1, rss=lambda process: 1 << 30,
                                  memory=4096 + 1536)  # room for one worker at peak, not two
        self.assertFalse(self.starts_overlap(admission))
        self.assertEqual(admission['peak_workers'], {A: 3, B: 3})

    def test_exact_layout_starts_workers_in_parallel_across_gpus(self):
        power = {b: (lambda warm: 100.) for b in LAYOUT}
        # First frames take longer than the 0.5 s RSS sampling, so the learned RSS is
        # known before the second wave of starts (as with real scenes).
        admission = self.run_pool(options(power_admission=None, gpu_worker_layout={A: 2, B: 2}), power,
                                  n=60, frame_seconds=.8, rss=lambda process: 1 << 30, required=True)
        self.assertEqual(admission['peak_workers'], {A: 2, B: 2})
        self.assertTrue(admission['full_layout_warmed'])
        self.assertTrue(self.starts_overlap(admission))

    def test_cpu_headroom_keeps_the_next_worker_from_overshooting_the_gate(self):
        test = self

        class LoadedSampler:
            """Each live worker uses 6 of 32 cores on top of a 2-core base."""
            cpus = set(range(32))

            def sample(self, pids):
                live = sum(w.process.returncode is None for w in test.spawned)
                return dict(host_busy=2. + 6. * live, demand={k: 6. for k in pids}, capacity=32, seconds=.5)

        power = {b: (lambda warm: 100.) for b in LAYOUT}
        admission = self.run_pool(options(power_admission=None, gpu_worker_layout={A: 4, B: 4}), power,
                                  n=120, frame_seconds=.8, rss=lambda process: 1 << 30, sampler=LoadedSampler())
        # 3 workers: 20 of 32 cores (62.5%); a 4th would make 26 (81%), above the 80% gate.
        self.assertEqual(sum(admission['peak_workers'].values()), 3)
        self.assertGreater(admission['cpu_admission']['headroom_blocked_decisions'], 0)
        self.assertEqual(admission['cpu_admission']['last_worker_cpu_cores'], 6.)


    def test_startup_cpu_spike_does_not_count_as_worker_demand(self):
        test = self

        class SpikySampler:
            """Workers use 30 cores while loading (before their first frame), then 6."""
            cpus = set(range(32))

            def sample(self, pids):
                live = sum(w.process.returncode is None for w in test.spawned)
                warm = {w.key for w in test.spawned if w.completed > 0}
                return dict(host_busy=2. + 6. * live, capacity=32, seconds=.5,
                            demand={k: (6. if k in warm else 30.) for k in pids})

        power = {b: (lambda warm: 100.) for b in LAYOUT}
        admission = self.run_pool(options(power_admission=None, gpu_worker_layout={A: 4, B: 4}), power,
                                  n=120, frame_seconds=.8, rss=lambda process: 1 << 30, sampler=SpikySampler())
        # Steady demand (6 cores) projects like the test above: three workers, not fewer.
        self.assertEqual(admission['cpu_admission']['last_worker_cpu_cores'], 6.)
        self.assertEqual(sum(admission['peak_workers'].values()), 3)

    def test_capped_gpu_does_not_count_towards_round_cpu_projection(self):
        test = self

        class LoadedSampler:
            """Each live worker uses 5 of 32 cores (15.6%) on top of a 2-core base."""
            cpus = set(range(32))

            def sample(self, pids):
                live = sum(w.process.returncode is None for w in test.spawned)
                return dict(host_busy=2. + 5. * live, demand={k: 5. for k in pids}, capacity=32, seconds=.5)

        # A saturates with one worker and is capped at 1; B keeps scaling.
        power = {A: lambda warm: 100. if warm else 20.,
                 B: lambda warm: 60. + 40. * min(warm, 4)}
        admission = self.run_pool(options(), power, n=1800, gpu_fps={A: 10., B: 60.}, sampler=LoadedSampler())
        gate = admission['round_admission']
        self.assertEqual(gate['caps'].get(A), 1)
        # After A is capped, 3 workers run (53%): a round for B alone projects 69% and opens;
        # counting capped A as well would have projected 84% and kept B at 2.
        self.assertIn([B], [r['candidates'] for r in gate['rounds']])
        self.assertEqual(admission['peak_workers'][B], 3)

    def test_seeded_converged_layout_starts_directly_without_rounds(self):
        # A job profile seeds 3/3 and caps both GPUs at 3 (converged): no rounds, even
        # though power would keep rising, and the seeded starts do not wait for rounds.
        power = {b: (lambda warm: 60. + 40. * min(warm, 4)) for b in LAYOUT}
        admission = self.run_pool(options(gpu_worker_layout={A: 3, B: 3}, worker_seed={A: 3, B: 3}), power,
                                  n=600, frame_seconds=.3, rss=lambda process: 1 << 30, gpu_fps={A: 45., B: 45.})
        self.assertEqual(admission['peak_workers'], {A: 3, B: 3})
        self.assertEqual(admission['round_admission']['rounds'], [])
        self.assertTrue(self.starts_overlap(admission))
        spawns = [e['seconds'] for e in admission['events'] if e['action'] == 'spawn']
        self.assertLess(max(spawns) - min(spawns), 3.)    # far less than settle + window per round
        tail = admission['profile_tail']
        self.assertEqual(tail['layout'], {A: 3, B: 3})
        self.assertEqual(admission['seed'], {A: 3, B: 3})

    def test_seeded_lower_bound_continues_rounds_above_the_seed(self):
        power = {b: (lambda warm: 60. + 40. * min(warm, 4)) for b in LAYOUT}
        admission = self.run_pool(options(worker_seed={A: 2, B: 2}), power, n=2400, frame_seconds=.3,
                                  rss=lambda process: 1 << 30, gpu_fps={A: 60., B: 60.})
        rounds = admission['round_admission']['rounds']
        self.assertTrue(rounds)
        first = {}
        for v in admission['round_admission']['verdicts']:
            first.setdefault(v['bdf'], v['workers_before'])
        self.assertEqual(first, {A: 2, B: 2})                  # rounds start from the seed
        self.assertGreaterEqual(min(admission['peak_workers'].values()), 3)

if __name__ == '__main__':
    unittest.main()
