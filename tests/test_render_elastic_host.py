"""Simulated supervisor integration for multi-worker HIP layouts (no GPU)."""
import json
import os
from pathlib import Path
import signal
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from PIL import Image

from arp import render_scheduler as rs
from arp.render_elastic import WorkerAdmission
from arp.render_pool import Ledger, atomic_json, digest
from tests.policy_fixture import arguments, POLICY_PATH
from arp.render_pool_host import Worker, run_pool, configured_admission, worker_command

A, B = '0000:03:00.0', '0000:07:00.0'
LAYOUT = {A: 3, B: 2}
POLICY = {'devices': [dict(name=b, bdf=b, backend='HIP', vendor='amd', min_free_mib=512)
                      for b in LAYOUT]}
DEVICES = {b: (rs.Device.from_config(raw), {'free_mib': 18000, 'unit': 'MiB'})
           for b, raw in zip(LAYOUT, POLICY['devices'])}


def opts(mode='exact'):
    return SimpleNamespace(cpu_admission_threshold=80, min_free=512, device_poll=.005,
        estimate_bytes=3500000000, worker_vram_reserve_bytes=2000000000,
        gpu_worker_layout=LAYOUT, require_layout=mode == 'exact',
        min_host_free_mib=4096, feedback_seconds=.01,
        restart_delay=.001, threads_per_worker=12,
        batch_frames=3, target_batch_seconds=2., stop_grace=1., poll=.001,
        worker_scale_up_seconds=0., worker_scale_down_seconds=3., worker_cooldown_seconds=30.,
        width=8, height=8)


class Sampler:
    cpus = set(range(32))

    def sample(self, pids):
        return dict(host_busy=16., demand={k: 2. for k in pids}, capacity=32, seconds=.5)


class Safety:
    def check(self, devices):
        return None


class SimProcess:
    def __init__(self, path, name, key, bdf, identity, rendered, pid):
        self.path, self.name, self.key, self.bdf = path, name, key, bdf
        self.identity, self.rendered, self.pid = identity, rendered, pid
        self.returncode = None
        self.seen = 0
        self.pending = []
        self.threads = 12
        self.ignore_stop = False
        self.signals = []

    def poll(self):
        if self.returncode is not None:
            return self.returncode
        req = json.loads((self.path/'assignment.json').read_text())
        if req['action'] == 'stop':
            if not self.ignore_stop:
                self.returncode = 0
            return self.returncode
        if req['token'] > self.seen:
            self.seen = req['token']
            self.pending = list(req['frames'])
            self.threads = req['threads']
            atomic_json(self.path/'status.json', dict(state='rendering', token=self.seen, max_threads=256))
            return None
        if self.pending:
            frame = self.pending.pop(0)
            image = self.path/('frame_%05d.png' % frame)
            Image.new('RGB', (8, 8), (frame % 255, 0, 0)).save(image)
            atomic_json(self.path/('record-%05d.json' % frame), dict(
                frame_id=frame, path=str(image), identity=self.identity, sha256=digest(image),
                worker=self.name, seconds=.05, device='hip', backend='HIP', bdf=self.bdf, threads=self.threads, token=self.seen))
            self.rendered.append((self.key, frame))
            if not self.pending:
                atomic_json(self.path/'status.json', dict(state='idle', token=self.seen, max_threads=256))
        return None

    sigint_returncode = 0  # see arp_sim.SimProcess: Blender cancels the render on SIGINT

    def send_signal(self, sig):
        self.signals.append(sig)
        self.returncode = self.sigint_returncode if int(sig) == 2 else -int(sig)


class LayoutLifecycleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.session = self.root/'session'
        self.session.mkdir()
        self.spawned, self.rendered, self.notes = [], [], []

    def launch(self, o, scene, key, device, threads, identity, session, lock_fd, note):
        name = f'mock-{len(self.spawned)}'
        folder = session/('worker-'+name)
        folder.mkdir()
        atomic_json(folder/'assignment.json', dict(action='wait', token=0))
        atomic_json(folder/'status.json', dict(state='idle', token=0, max_threads=256))
        proc = SimProcess(folder, name, key, device.bdf, identity, self.rendered, 30000+len(self.spawned))
        w = Worker(key, name, device, folder, proc, (folder/'log').open('wb'))
        self.spawned.append(w)
        return w

    def free(self, bdf, base=18000000000):
        rendered = {k for k, _ in self.rendered}
        residents = [w for w in self.spawned if w.device.bdf == bdf and
                     w.key in rendered and w.process.returncode is None]
        return base - len(residents)*3000000000

    def run_layout(self, o, free, n=120, process_probe=None, sampler=None, safety=None, ppid_probe=None, memory=lambda: 65536):
        ledger = Ledger(range(1, n+1))
        if process_probe is None:
            def process_probe():
                return {b: {w.process.pid: 3000000000 for w in self.spawned
                            if w.device.bdf == b and w.process.returncode is None} for b in LAYOUT}
        summary = run_pool(o, POLICY, self.root/'scene.blend', 'identity', ledger,
            self.session, 0, lambda *v: self.notes.append(v),
            probe=lambda *args: (DEVICES, {}), launch=self.launch, sampler=sampler or Sampler(),
            safety=safety or Safety(), memory=memory, vram_probe=free, ppid_probe=ppid_probe,
            process_probe=process_probe, process_poll=.001)
        self.assertTrue(all(w.process.returncode is not None for w in self.spawned))
        self.assertFalse(ledger.leases)
        rows = [json.loads(x) for x in (self.session/'completions.jsonl').read_text().splitlines()] \
            if (self.session/'completions.jsonl').exists() else []
        t = summary['throughput']
        self.assertEqual(t['validated_frames'], len(ledger.done))
        self.assertEqual(t['validated_frames'], len(rows))
        self.assertEqual(sum(d['frames'] for d in t['devices'].values()), len(ledger.done))
        return ledger, summary

    def test_exact_five_workers_and_warm_acknowledgements(self):
        o = opts()
        ledger, s = self.run_layout(o, self.free, n=48)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 48)
        self.assertEqual(len({f for _, f in self.rendered}), len(self.rendered))
        self.assertTrue(s['worker_admission']['exact_layout_satisfied'])
        self.assertEqual(s['worker_admission']['peak_workers'], LAYOUT)
        barrier = next(i for i, row in enumerate(self.notes)
                       if row[0] == 'WORKER_ADMISSION' and row[1]['action'] == 'full-layout-warmed')
        warm_leases = [row for row in self.notes[:barrier] if row[0] == 'ASSIGN']
        self.assertEqual(len(warm_leases), 5)
        self.assertEqual(len({row[1] for row in warm_leases}), 5)
        self.assertTrue(all(len(row[3]) == 1 for row in warm_leases))
        events = s['worker_admission']['events']
        # Each spawn follows the previous first validated frame; the final
        # warm acknowledgement may arrive in the same poll as an idle status.
        warmed = spawned = 0
        for e in events:
            if e['action'] == 'spawn':
                self.assertEqual(warmed, spawned)
                spawned += 1
            elif e['action'] == 'warm':
                warmed += 1
        self.assertEqual(warmed, 5)

    def test_exact_capacity_shortfall_times_out_without_shrinking(self):
        o = opts()
        c = configured_admission(o, POLICY)
        c.progress_timeout = 1.
        with patch('arp.render_pool_host.configured_admission', return_value=c):
            ledger, s = self.run_layout(o, lambda b: self.free(b, 9000000000 if b == A else 18000000000))
        self.assertIn('required layout unsatisfied: timed out', s['stop'])
        self.assertLess(len(ledger.done), 120)
        self.assertFalse(s['worker_admission']['full_layout_warmed'])
        self.assertTrue(self.spawned)

    def test_unknown_telemetry_aborts_before_more_launches(self):
        with patch('arp.render_elastic.TELEMETRY_GRACE_SECONDS', 0.):
            ledger, s = self.run_layout(opts(), lambda b: None if self.spawned and b == B else self.free(b))
        self.assertIn('telemetry unavailable', s['stop'])
        self.assertEqual(len(self.spawned), 1)
        self.assertLess(len(ledger.done), 120)

    def test_exact_calibration_can_consume_entire_tail(self):
        ledger, s = self.run_layout(opts(), self.free, n=5)
        self.assertIsNone(s['stop'])
        self.assertTrue(s['worker_admission']['exact_layout_satisfied'])
        self.assertEqual(len(ledger.done), 5)
        self.assertEqual(len(self.spawned), 5)

    def test_exact_cpu_inhibit_is_bounded_and_does_not_spawn(self):
        class Busy(Sampler):
            def sample(self, pids):
                return dict(host_busy=28., demand={}, capacity=32, seconds=.5)

        o = opts()
        o.cpu_admission_threshold = 80
        c = configured_admission(o, POLICY)
        c.progress_timeout = 1.
        with patch('arp.render_pool_host.configured_admission', return_value=c):
            ledger, s = self.run_layout(o, self.free, sampler=Busy())
        self.assertIn('required layout unsatisfied: timed out', s['stop'])
        self.assertGreater(s['worker_admission']['cpu_admission']['blocked_episodes'], 0)
        self.assertFalse(ledger.done or self.spawned)

    def test_required_pool_stops_if_critical_pressure_forces_early_retirement(self):
        def free(bdf):
            full = any(row[0] == 'WORKER_ADMISSION' and row[1]['action'] == 'full-layout-warmed'
                       for row in self.notes)
            if full and bdf == A:
                return 400000000
            return self.free(bdf)

        ledger, s = self.run_layout(opts(), free)
        self.assertTrue(s['worker_admission']['full_layout_warmed'])
        self.assertFalse(s['worker_admission']['exact_layout_satisfied'])
        self.assertIn('required layout unsatisfied', s['stop'])
        self.assertLess(len(ledger.done), 120)

    def test_parent_exit_releases_owned_arp_workers(self):
        def parent():
            return 10 if not self.spawned else 1

        _, s = self.run_layout(opts('elastic'), self.free, ppid_probe=parent)
        self.assertTrue(self.spawned)
        self.assertIn('supervisor parent exited', s['stop'])

    def test_stable_grant_does_not_fake_a_global_thread_cap(self):
        class Restricted(Sampler):
            cpus = {0}

            def sample(self, pids):
                return dict(host_busy=.5, demand={k: .25 for k in pids}, capacity=1, seconds=.5)

        ledger, s = self.run_layout(opts(), self.free, n=5, sampler=Restricted())
        self.assertTrue(s['worker_admission']['exact_layout_satisfied'])
        self.assertEqual(s['cpu_affinity'], [0])
        self.assertEqual({row['threads'] for row in ledger.done.values()}, {12})

    def test_elastic_confirmed_startup_refusal_keeps_healthy_workers(self):
        o = opts('elastic')
        c = WorkerAdmission(LAYOUT, o.estimate_bytes, o.worker_vram_reserve_bytes,
                            dict.fromkeys(LAYOUT, 512000000), up=0, cooldown=0)
        launch = self.launch
        def refuse_third(*args):
            w = launch(*args)
            if len(self.spawned) == 3:
                atomic_json(w.directory/'capacity-refusal.json', dict(
                    worker=w.name, pid=w.process.pid, bdf=w.device.bdf, identity='identity',
                    token=0, kind='launch-preflight', detail=dict(
                        bdf=w.device.bdf, free=4000, minimum_requested=5500, unit='MiB', passes=False)))
                w.process.returncode = 1
            return w
        self.launch = refuse_third
        def processes():
            return {b: {w.process.pid: 3000000000 for w in self.spawned
                        if w.device.bdf == b and w.process.returncode is None} for b in LAYOUT}
        with patch('arp.render_pool_host.configured_admission', return_value=c):
            ledger, s = self.run_layout(o, self.free, n=120, process_probe=processes)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 120)
        self.assertFalse(ledger.failures)
        self.assertEqual(s['worker_admission']['capacity_refusals'], 1)
        self.assertTrue(any(e['action'] == 'capacity-refusal' for e in s['worker_admission']['events']))
        self.assertEqual(len([w for w in self.spawned if w.process.returncode == 1]), 1)

    def test_supervisor_first_frame_withdrawal_has_capacity_backoff(self):
        o = opts('elastic')
        c = WorkerAdmission(LAYOUT, o.estimate_bytes, o.worker_vram_reserve_bytes,
                            dict.fromkeys(LAYOUT, 512000000), up=0, cooldown=0)
        def free(bdf):
            if len(self.spawned) >= 3:
                w = self.spawned[2]
                if w.device.bdf == bdf and w.process.returncode is None and not w.completed:
                    return 4000000000
            return self.free(bdf)
        with patch('arp.render_pool_host.configured_admission', return_value=c):
            ledger, s = self.run_layout(o, free, n=120)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 120)
        self.assertFalse(ledger.failures)
        events = [e for e in s['worker_admission']['events'] if e['action'] == 'capacity-refusal']
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['detail']['kind'], 'supervisor-pre-first-frame')
        self.assertEqual(s['worker_admission']['unconfirmed_releases'], [])

    def test_elastic_auto_learns_and_expands_without_fixed_worker_caps(self):
        o = opts('elastic')
        o.estimate_bytes = 0
        o.worker_vram_reserve_bytes = 512000000
        o.gpu_worker_layout = {A: None, B: None}
        c = WorkerAdmission(o.gpu_worker_layout, 0, o.worker_vram_reserve_bytes,
                            dict.fromkeys(LAYOUT, 512000000), up=0, cooldown=0)
        with patch('arp.render_pool_host.configured_admission', return_value=c):
            ledger, s = self.run_layout(o, self.free, n=240)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 240)
        observed = s['worker_admission']
        self.assertGreater(observed['peak_workers'][A], 3)
        self.assertGreater(observed['peak_workers'][B], 2)
        self.assertTrue(observed['observed_worker_peak_bytes'])
        self.assertGreaterEqual(observed['final_required_worker_bytes'][A], 3000000000)
        for event in observed['events']:
            if event['action'] == 'spawn':
                self.assertFalse(event['cpu_gate']['blocked'])
                self.assertGreaterEqual(event['decision_seconds'], event['eligible_since_seconds'])
                self.assertGreaterEqual(event['cpu_gate_seconds'], event['decision_seconds'])

    def test_elastic_unclassified_crash_is_not_recoverable(self):
        o = opts('elastic')
        c = WorkerAdmission(LAYOUT, o.estimate_bytes, o.worker_vram_reserve_bytes,
                            dict.fromkeys(LAYOUT, 512000000), up=0, cooldown=0)
        launch = self.launch
        def crash(*args):
            w = launch(*args)
            if len(self.spawned) == 2:
                w.process.returncode = -11
            return w
        self.launch = crash
        with patch('arp.render_pool_host.configured_admission', return_value=c):
            ledger, s = self.run_layout(o, self.free, n=120)
        self.assertIn('exited before pool completion', s['stop'])
        self.assertLess(len(ledger.done), 120)
        self.assertEqual(s['worker_admission']['capacity_refusals'], 0)

    def test_elastic_retirement_releases_unfinished_leases(self):
        o = opts('elastic')
        c = WorkerAdmission(LAYOUT, o.estimate_bytes, o.worker_vram_reserve_bytes,
                            dict.fromkeys(LAYOUT, 512000000), up=0, down=0, cooldown=1000.)
        triggered = False

        def free(bdf):
            nonlocal triggered
            a = [w for w in self.spawned if w.device.bdf == A]
            # Once all five workers have rendered and all three HIP0
            # processes hold unfinished batches, simulate moderate pressure.
            if (not triggered and len(self.spawned) == 5 and len(a) == 3 and
                    all(w.process.pending for w in a) and
                    len({k for k, _ in self.rendered}) == 5):
                triggered = True
            if triggered and bdf == A:
                return 2500000000 if any(w.process.returncode is not None for w in a) else 1500000000
            return self.free(bdf)

        with patch('arp.render_pool_host.configured_admission', return_value=c):
            ledger, s = self.run_layout(o, free, n=240)
        self.assertTrue(triggered)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 240)
        self.assertEqual(len({f for _, f in self.rendered}), len(self.rendered))
        exits = [e for e in s['worker_admission']['events'] if e['action'] == 'exit' and e['reason'] == 'resource release']
        self.assertEqual(len(exits), 1)
        self.assertEqual(exits[0]['bdf'], A)
        self.assertTrue(exits[0]['requeued'])
        self.assertFalse(ledger.failures)
        self.assertFalse(any(w.process.signals for w in self.spawned))

    def test_second_stop_signal_interrupts_without_waiting_for_grace(self):
        o = opts('elastic')
        o.stop_grace = 300.  # without escalation the test would wait minutes
        sent = []

        def free(bdf):
            if not sent and len(self.rendered) >= 5:
                for w in self.spawned:
                    w.process.ignore_stop = True  # stuck mid-frame
                os.kill(os.getpid(), signal.SIGINT)
                os.kill(os.getpid(), signal.SIGINT)
                sent.append(True)
            return self.free(bdf)

        started = time.monotonic()
        ledger, s = self.run_layout(o, free)
        self.assertLess(time.monotonic() - started, 60)
        self.assertEqual(s['stop'], 'signal %d' % signal.SIGINT)
        self.assertTrue(any(row[0] == 'URGENT_STOP' for row in self.notes))
        live = [w for w in self.spawned if w.process.signals]
        self.assertTrue(live and all(w.process.signals == [signal.SIGINT] for w in live))
        self.assertLess(len(ledger.done), 120)

    def test_brief_telemetry_gap_keeps_running_workers(self):
        gap = {'calls': 0}

        def free(bdf):
            # Once both GPUs render, A's reading disappears for a short burst.
            if bdf == A and len({k for k, _ in self.rendered}) >= 2 and gap['calls'] < 30:
                gap['calls'] += 1
                return None
            return self.free(bdf)

        ledger, s = self.run_layout(opts(), free)
        self.assertEqual(gap['calls'], 30)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 120)
        self.assertFalse(any(w.process.signals for w in self.spawned))

    def test_critical_pressure_interrupt_accepts_blender_exit_statuses(self):
        # 0: worker caught the cancelled render; 1: cancel surfaced as an error;
        # 2: Blender's own handler. All follow our stop request and SIGINT.
        for code in (0, 1, 2):
            with self.subTest(returncode=code), patch.object(SimProcess, 'sigint_returncode', code):
                self.spawned, self.rendered, self.notes = [], [], []
                self.session = self.root/('session-rc%d' % code)
                self.session.mkdir()
                self.test_critical_pressure_interrupts_only_affected_owned_workers()

    def test_critical_pressure_interrupts_only_affected_owned_workers(self):
        o = opts('elastic')
        c = WorkerAdmission(LAYOUT, o.estimate_bytes, o.worker_vram_reserve_bytes,
                            dict.fromkeys(LAYOUT, 512000000), up=0, down=0, cooldown=1000.)
        triggered = False

        def free(bdf):
            nonlocal triggered
            a = [w for w in self.spawned if w.device.bdf == A]
            if not triggered and len(self.spawned) == 5 and len({k for k, _ in self.rendered}) == 5:
                triggered = True
                for w in a:
                    w.process.ignore_stop = True
            if triggered and bdf == A:
                return 2500000000 if all(w.process.returncode is not None for w in a) else 400000000
            return self.free(bdf)

        with patch('arp.render_pool_host.configured_admission', return_value=c):
            ledger, s = self.run_layout(o, free, n=240)
        self.assertTrue(triggered)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 240)
        self.assertEqual(len({f for _, f in self.rendered}), len(self.rendered))
        self.assertEqual([w.device.bdf for w in self.spawned if w.process.signals], [A]*3)
        self.assertTrue(all(w.process.signals == [signal.SIGINT] for w in self.spawned if w.device.bdf == A))
        self.assertFalse(ledger.failures)


class LayoutCliTests(unittest.TestCase):
    def argv(self):
        return ['--scene', 'x.blend', '--output-dir', 'x', '--frames', '1-48',
                '--gpu-worker-counts', f'{A}=3,{B}=2', '--threads-per-worker', '12',
                '--worker-vram-estimate-mib', '3337.860107421875',
                '--gpu-vram-reserve-mib', '1907.3486328125', '--min-host-available-ram-mib', '4096']

    def test_opt_in_and_worker_vendor_launch_floor(self):
        o, policy = arguments(self.argv())
        self.assertEqual(o.admission.total_limit, 5)
        device = configured_admission(o, policy)
        self.assertEqual(device.launch_floor(A), 5500000000)
        cmd = worker_command(o, 'x.blend', DEVICES[A][0], 12, 'id', Path('x'), 'w')
        # Worker thresholds are whole MiB, rounded up (5.5e9 B and 2e9 B).
        self.assertEqual(cmd[cmd.index('--launch-min-free')+1], '5246')
        self.assertEqual(cmd[cmd.index('--min-free')+1], '1908')

    def test_reserve_is_the_single_vram_setting(self):
        argv = self.argv()
        index = argv.index('--gpu-vram-reserve-mib')
        del argv[index:index+2]
        with self.assertRaises(SystemExit):
            arguments(argv+['--gpu-vram-reserve-mib', '488.28125'])  # below the 512 MiB minimum
        for extra, reserve, launch, floor in (
                ([], 512 * 2**20, '3850', '512'),  # fixture policy: 512 MiB, used as is
                (['--gpu-vram-reserve-mib', '512'], 512 * 2**20, '3850', '512'),
                (['--gpu-vram-reserve-mib', '1024'], 2**30, '4362', '1024')):
            with self.subTest(extra=extra):
                o, policy = arguments(argv+extra)
                self.assertEqual(o.worker_vram_reserve_bytes, reserve)
                self.assertLessEqual(o.requested_reserve_bytes, reserve)
                self.assertEqual(configured_admission(o, policy).launch_floor(A), 3500000000 + reserve)
                cmd = worker_command(o, 'x.blend', DEVICES[A][0], 12, 'id', Path('x'), 'w')
                self.assertEqual(cmd[cmd.index('--launch-min-free')+1], launch)
                self.assertEqual(cmd[cmd.index('--min-free')+1], floor)
        _, policy = arguments(argv)
        for raw in policy['devices']:
            if raw['bdf'] == A:
                raw['min_free_mib'] = 1024
        with tempfile.TemporaryDirectory() as tmp:
            custom = Path(tmp)/'config.json'
            custom.write_text(json.dumps(policy))
            o, policy = arguments(argv+['--config', str(custom)])
        # A device's larger min_free_mib is that GPU's reserve; the global value is unchanged.
        self.assertEqual(o.worker_vram_reserve_bytes, 512 * 2**20)
        admission = configured_admission(o, policy)
        self.assertEqual(admission.reserve_for(A), 2**30)
        self.assertEqual(admission.launch_floor(A), 3500000000 + 2**30)

    def test_auto_layout_no_aggregate_ceiling_and_policy_still_enforced(self):
        argv = self.argv()
        i = argv.index('--gpu-worker-counts')
        argv[i:i+2] = ['--gpu-worker-limits', f'{A}=uncapped,{B}=uncapped']
        o, policy = arguments(argv)
        self.assertIsNone(o.admission.total_limit)
        self.assertEqual(o.gpu_worker_layout, {A: None, B: None})
        self.assertIsNone(configured_admission(o, policy).total_limit)
        i = argv.index('--worker-vram-estimate-mib')
        del argv[i:i+2]
        o, policy = arguments(argv)
        self.assertEqual(o.estimate_bytes, 0)
        self.assertEqual(configured_admission(o, policy).launch_floor(A), o.worker_vram_reserve_bytes)
        for extra in (['--workers', '5'], ['--gpu-worker-mode', 'fixed'],
                      ['--gpu-worker-limits', '0000:7e:00.0=uncapped']):
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                arguments(argv+extra)
        explicit = self.argv()
        explicit[explicit.index('--gpu-worker-counts')+1] = f'{A}=4,{B}=3'
        exact, _ = arguments(explicit)
        self.assertEqual(exact.admission.total_limit, 7)

    def test_refuses_unsafe_or_conflicting_options(self):
        for extra in (['--workers', '3'], ['--cpu'], ['--allow-cpu'], ['--min-free', '511'],
                      ['--gpu-vram-reserve-mib', '-1'], ['--worker-vram-estimate-mib', '-1'],
                      ['--resume'], ['--encode'], ['--frames', '1-4'], ['--poll', '10']):
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                arguments(self.argv()+extra)


if __name__ == '__main__':
    unittest.main()
