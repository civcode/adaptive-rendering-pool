"""ARP CLI resolution, cadence and per-user lock tests."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import time
import unittest

from tests.policy_fixture import arguments, POLICY_PATH
from arp.render_pool_host import admission_record, configured_admission, pool_lock

ROOT = Path(__file__).resolve().parents[1]
A, B, RTX = '0000:03:00.0', '0000:07:00.0', '0000:04:00.0'


class LockTests(unittest.TestCase):
    def test_lock_excludes_second_supervisor(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'pool.lock'
            with pool_lock(path):
                with self.assertRaises(RuntimeError):
                    with pool_lock(path):
                        pass
            with pool_lock(path):
                pass


class DefaultsTests(unittest.TestCase):
    def test_default_arp_on_fresh_job(self):
        argv = ['--scene', 'x.blend', '--frames', '1-8', '--output-dir', 'x']
        a, policy = arguments(argv)
        c = configured_admission(a, policy)
        self.assertEqual(admission_record(a, c)['mode'], 'elastic')
        self.assertEqual(c.layout, {A: 3, B: 3, RTX: 3})
        self.assertEqual(a.admission.total_limit, 9)
        self.assertEqual(a.cpu_admission_threshold, 80)
        self.assertEqual(admission_record(a, c)['cpu_admission_threshold_percent'], 80)
        self.assertEqual((c.estimate, c.reserve, c.up, c.down, c.cooldown),
                         (0, 768*2**20, 5., 3., 30.))
        self.assertEqual((a.threads_per_worker, a.persistent_data),
                         (6, 'on'))
        self.assertEqual(a.min_host_free_mib, 4096)


    def test_arp_cpu_launch_threshold_is_independent_and_no_stop_target(self):
        argv = ['--scene', 'x.blend', '--frames', '1-240', '--output-dir', 'x']
        for extra, expected in (([], 80), (['--worker-admission-cpu-threshold-percent', '85'], 85)):
            with self.subTest(extra=extra):
                a, policy = arguments(argv+extra)
                self.assertFalse(hasattr(a, 'cpu_target'))
                self.assertEqual(admission_record(a, configured_admission(a, policy))
                                 ['cpu_admission_threshold_percent'], expected)
        for value in ('0', '-1', '101', 'nan', 'inf'):
            with self.subTest(value=value), self.assertRaises(SystemExit):
                arguments(argv+['--worker-admission-cpu-threshold-percent', value])
        with self.assertRaises(SystemExit):
            arguments(argv+['--cpu-target', '90'])
        policy = json.loads((POLICY_PATH).read_text())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'policy.json'
            for value, expected in ((None, 80), (85, 85)):
                if value is None:
                    policy['arp'].pop('cpu_admission_threshold_percent', None)
                else:
                    policy['arp']['cpu_admission_threshold_percent'] = value
                path.write_text(json.dumps(policy))
                a, _ = arguments(argv+['--config', str(path)])
                self.assertEqual(a.cpu_admission_threshold, expected)

    def test_auto_arp_worker_ceiling_and_grant_cli_overrides(self):
        argv = ['--scene', 'x.blend', '--frames', '1-240', '--output-dir', 'x']
        for value, expected in (('2', 2), ('4', 4), ('uncapped', None)):
            for grant in (4, 6, 8):
                with self.subTest(value=value, grant=grant):
                    a, policy = arguments(argv+['--max-workers-per-gpu', value,
                                                '--threads-per-worker', str(grant)])
                    c = configured_admission(a, policy)
                    self.assertEqual(c.layout, {A: expected, B: expected, RTX: expected})
                    self.assertEqual(admission_record(a, c)['mode'], 'elastic')
                    self.assertEqual(a.admission.total_limit, None if expected is None else 3*expected)
                    self.assertEqual(a.threads_per_worker, grant)
        a, policy = arguments(argv+['--threads-per-worker', '4'])
        self.assertEqual(configured_admission(a, policy).layout, {A: 3, B: 3, RTX: 3})
        self.assertEqual(a.threads_per_worker, 4)
        for flag, values in (('--max-workers-per-gpu', ('0', '-1', '1.5', 'none')),
                             ('--threads-per-worker', ('0', '-1', '1.5'))):
            for value in values:
                with self.subTest(flag=flag, value=value), self.assertRaises(SystemExit):
                    arguments(argv+[flag, value])
        for extra in (['--render-pool', 'legacy'], ['--cpu'], ['--workers', '1'],
                      ['--gpu-worker-limits', A+'=uncapped,'+B+'=uncapped']):
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                arguments(argv+['--max-workers-per-gpu', '4']+extra)
        with self.assertRaises(SystemExit):
            arguments(argv[:-1]+['--max-workers-per-gpu', '4'])
    def test_auto_arp_worker_ceiling_policy_override_and_fallback(self):
        argv = ['--scene', 'x.blend', '--frames', '1-240', '--output-dir', 'x']
        policy = json.loads((POLICY_PATH).read_text())
        with tempfile.TemporaryDirectory() as tmp:
            policy_path = Path(tmp)/'policy.json'
            for value, expected in ((None, 3), (2, 2), ('uncapped', None)):
                with self.subTest(value=value):
                    if value is None:
                        policy['arp'].pop('max_workers_per_gpu', None)
                    else:
                        policy['arp']['max_workers_per_gpu'] = value
                    policy['arp']['threads_per_worker'] = 8
                    policy_path.write_text(json.dumps(policy))
                    a, p = arguments(argv+['--config', str(policy_path)])
                    self.assertEqual(configured_admission(a, p).layout,
                                     {A: expected, B: expected, RTX: expected})
                    self.assertEqual(a.threads_per_worker, 8)
                    a, p = arguments(argv+['--config', str(policy_path),
                                          '--max-workers-per-gpu', '4',
                                          '--threads-per-worker', '4'])
                    self.assertEqual(configured_admission(a, p).layout, {A: 4, B: 4, RTX: 4})
                    self.assertEqual(a.threads_per_worker, 4)
            for value in (0, -1, True, 2.5, None, '3'):
                with self.subTest(invalid=value), self.assertRaises(SystemExit):
                    policy['arp']['max_workers_per_gpu'] = value
                    policy_path.write_text(json.dumps(policy))
                    arguments(argv+['--config', str(policy_path)])

    def test_explicit_elastic_layout_overrides_default_worker_ceiling(self):
        argv = ['--scene', 'x.blend', '--frames', '1-240', '--output-dir', 'x', '--threads-per-worker', '6',
                '--min-host-available-ram-mib', '4096']
        for layout, expected in ((A+'=4,'+B+'=2', {A: 4, B: 2}),
                                 (A+'=uncapped,'+B+'=uncapped', {A: None, B: None})):
            a, policy = arguments(argv+['--gpu-worker-limits', layout])
            self.assertEqual(configured_admission(a, policy).layout, expected)

    def test_auto_arp_policy_override_and_missing_grant_fallback(self):
        argv = ['--scene', 'x.blend', '--frames', '1-8', '--output-dir', 'x']
        policy = json.loads((POLICY_PATH).read_text())
        with tempfile.TemporaryDirectory() as tmp:
            policy_path = Path(tmp)/'policy.json'
            for grant, expected in ((None, 6), (12, 12)):
                if grant is None:
                    policy['arp'].pop('threads_per_worker', None)
                else:
                    policy['arp']['threads_per_worker'] = grant
                policy_path.write_text(json.dumps(policy))
                a, _ = arguments(argv+['--config', str(policy_path)])
                self.assertEqual(a.threads_per_worker, expected)

    def test_legacy_and_explicit_controls_not_reinterpreted(self):
        argv = ['--scene', 'x.blend', '--frames', '1-8', '--output-dir', 'x']
        # Retired controls must not change engine selection.
        for extra in (['--render-pool', 'legacy'], ['--cpu'], ['--cpu-only'],
                      ['--workers', '1'], ['--resume'], ['--encode'],
                      ['--thread-mode', 'adaptive'], ['--persistent-data', 'off'],
                      ['--no-cpu', '--thread-mode', 'fixed', '--threads-per-worker', '8']):
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                arguments(argv+extra)
        for incomplete in (argv[:-1], argv[:-2]):
            with self.assertRaises(SystemExit):
                arguments(incomplete)

    def test_auto_arp_keeps_explicit_safety_controls(self):
        argv = ['--scene', 'x.blend', '--frames', '1-8', '--output-dir', 'x']
        a, policy = arguments(argv+['--worker-scale-up-delay-seconds', '2'])
        self.assertEqual(configured_admission(a, policy).up, 2.)
        a, policy = arguments(argv+['--worker-scale-up-delay-seconds', '0'])
        self.assertEqual(configured_admission(a, policy).up, 0.)
        for extra in (['--min-free', '511'], ['--min-host-available-ram-mib', '2048']):
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                arguments(argv+extra)



class ElasticAdmissionCadenceTests(unittest.TestCase):
    """Delivered elastic cadence stays default; the CLI override reaches the admission policy."""

    LAYOUT = ['--scene', 'x.blend', '--frames', '1-120', '--output-dir', 'x',
              '--min-host-available-ram-mib', '4096', '--threads-per-worker', '12',
              '--gpu-vram-reserve-mib', '488.28125',
              '--gpu-worker-limits', '0000:03:00.0=uncapped,0000:07:00.0=uncapped']
    POLICY = {'devices': [dict(name='gpu0', bdf='0000:03:00.0', backend='HIP', vendor='amd',
                               min_free_mib=512, enabled=True),
                          dict(name='gpu1', bdf='0000:07:00.0', backend='HIP', vendor='amd',
                               min_free_mib=512, enabled=True)]}

    def admission(self, opts):
        return configured_admission(opts, self.POLICY)

    def test_defaults_are_the_delivered_cadence(self):
        from arp.render_pool_host import admission_record
        a, policy = arguments(self.LAYOUT)
        self.assertEqual((a.worker_scale_up_seconds, a.worker_scale_down_seconds,
                          a.worker_cooldown_seconds), (5., 3., 30.))
        c = self.admission(a)
        self.assertEqual((c.up, c.down, c.cooldown), (5., 3., 30.))
        record = admission_record(a, c)
        self.assertEqual((record['scale_up_seconds'], record['scale_down_seconds'],
                          record['cooldown_seconds']), (5., 3., 30.))

    def test_overrides_reach_the_admission_policy_and_manifest_record(self):
        from arp.render_pool_host import admission_record
        a, _ = arguments(self.LAYOUT + ['--worker-scale-up-delay-seconds', '2', '--worker-scale-down-delay-seconds',
                                        '1.5', '--gpu-recovery-cooldown-seconds', '4'])
        c = self.admission(a)
        self.assertEqual((c.up, c.down, c.cooldown), (2., 1.5, 4.))
        self.assertEqual(admission_record(a, c)['scale_up_seconds'], 2.)
        # The override changes cadence only: mode, layout, reserve and floors are unchanged.
        self.assertEqual(c.layout[A], None)
        self.assertEqual(c.reserve, (512 + 256)*2**20)

    def test_zero_scale_up_is_accepted_and_still_serialised_by_calibration(self):
        a, _ = arguments(self.LAYOUT + ['--worker-scale-up-delay-seconds', '0'])
        c = self.admission(a)
        self.assertEqual(c.up, 0.)


    def test_invalid_cadence_values_are_rejected(self):
        for extra in (['--worker-scale-up-delay-seconds', '-1'], ['--worker-scale-up-delay-seconds', 'nan'],
                      ['--worker-scale-up-delay-seconds', 'inf'], ['--worker-scale-down-delay-seconds', '-0.5'],
                      ['--worker-scale-down-delay-seconds', '301'], ['--gpu-recovery-cooldown-seconds', 'nan'],
                      ['--gpu-recovery-cooldown-seconds', '-1']):
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                arguments(self.LAYOUT + extra)


class ThroughputSummaryTests(unittest.TestCase):
    def test_rates_ramp_and_per_device_breakdown(self):
        from arp.render_pool_host import throughput_summary
        A, N = '0000:03:00.0', '0000:04:00.0'
        events = [dict(action='spawn', seconds=1., bdf=A), dict(action='warm', seconds=4., bdf=A),
                  dict(action='spawn', seconds=6., bdf=N), dict(action='spawn', seconds=8., bdf=A)]
        completions = [(4., A, 'HIP'), (5., A, 'HIP'), (9., N, 'OPTIX'), (10., A, 'HIP'), (11., N, 'OPTIX')]
        t = throughput_summary(completions, events, 10.)
        self.assertEqual((t['validated_frames'], t['fps_render_phase']), (5, .5))
        self.assertEqual((t['first_launch_seconds'], t['first_frame_seconds'], t['launch_to_first_frame_seconds']),
                         (1., 4., 3.))
        self.assertEqual(t['fps_after_first_frame'], round(4 / 7, 4))
        self.assertEqual(t['backends'], {'HIP': dict(frames=3, fps_render_phase=.3),
                                         'OPTIX': dict(frames=2, fps_render_phase=.2)})
        nv = t['devices'][N]
        self.assertEqual((nv['frames'], nv['first_launch_seconds'], nv['launch_to_first_frame_seconds'],
                          nv['active_seconds'], nv['fps_active']), (2, 6., 3., 5., .4))
        self.assertEqual(t['devices'][A]['first_launch_seconds'], 1.)

    def test_no_frames(self):
        from arp.render_pool_host import throughput_summary
        t = throughput_summary([], [], 3.)
        self.assertEqual((t['validated_frames'], t['fps_render_phase'], t['launch_to_first_frame_seconds'],
                          t['devices']), (0, None, None, {}))


class SafetyWatchTests(unittest.TestCase):
    def watch(self, outputs):
        from types import SimpleNamespace as NS
        from arp.render_pool_host import SafetyWatch
        calls, notes = [], []

        def run(args):
            calls.append(args)
            out = outputs.pop(0)
            return out if isinstance(out, NS) else NS(stdout=out, stderr='', returncode=0)
        return SafetyWatch(lambda *v: notes.append(v), run=run, interval=0.), calls, notes

    def drain(self, watch):
        for _ in range(200):
            watch._collect()
            if watch.future is None:
                return
            time.sleep(.005)

    def test_reads_in_background_from_the_last_cursor_and_latches_faults(self):
        watch, calls, _ = self.watch(['ok\n-- cursor: s=1\n', '-- cursor: s=2\n',
                                      'amdgpu 0000:03:00.0: GPU reset begin!\n-- cursor: s=3\n'])
        try:
            self.assertIsNone(watch.check([]))      # submits the first read; never blocks
            self.drain(watch)
            self.assertIn('--since', calls[0])
            self.assertEqual(watch.cursor, 's=1')
            self.assertIsNone(watch.check([]))
            self.drain(watch)
            self.assertEqual(calls[1][calls[1].index('--after-cursor') + 1], 's=1')
            self.assertIsNone(watch.check([]))
            self.drain(watch)
            fault = watch.check([])
            self.assertIn('GPU reset', fault)
            self.assertEqual(watch.check([]), fault)  # latched
        finally:
            watch.close()

    def test_unreadable_journal_is_reported_once_and_cursor_reset(self):
        from types import SimpleNamespace as NS
        bad = NS(stdout='', stderr='Failed to seek to cursor', returncode=1)
        watch, calls, notes = self.watch(['-- cursor: s=9\n', bad, bad])
        try:
            for _ in range(3):
                watch.check([])
                self.drain(watch)
            self.assertIsNone(watch.cursor)
            self.assertEqual(len(notes), 1)
        finally:
            watch.close()


class DenoiseAndRuntimeOptionTests(unittest.TestCase):
    def test_denoise_device_from_cli_job_and_policy(self):
        from tests.policy_fixture import arguments
        base = ['--scene', 'x.blend', '--output-dir', 'x', '--frames', '1-8']
        self.assertEqual(arguments(base)[0].denoise_device, 'scene')
        self.assertEqual(arguments(base + ['--denoise-device', 'gpu'])[0].denoise_device, 'gpu')
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)/'job.json'
            job.write_text(json.dumps(dict(denoise_device='cpu')))
            self.assertEqual(arguments(base + ['--job-config', str(job)])[0].denoise_device, 'cpu')
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            arguments(base + ['--denoise-device', 'optix'])

    def test_hip_runtime_directory_validation(self):
        from arp.arp_cli import hip_runtime_library_dir, runtime_library_files
        self.assertIsNone(hip_runtime_library_dir(None))
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp)
            for bad in ('relative/lib', str(lib) + ':/other', str(lib)):
                with self.assertRaises(ValueError):
                    hip_runtime_library_dir(bad)        # last one: no libamdhip64.so yet
            (lib/'libamdhip64.so.6.4.60404').write_bytes(b'x')
            (lib/'libamdhip64.so.6').symlink_to('libamdhip64.so.6.4.60404')
            (lib/'libamdhip64.so').symlink_to('libamdhip64.so.6')
            (lib/'libhsa-runtime64.so.1.15').write_bytes(b'y')
            (lib/'libhsa-runtime64.so.1').symlink_to('libhsa-runtime64.so.1.15')
            self.assertEqual(hip_runtime_library_dir(str(lib)), str(lib))
            self.assertEqual([p.name for p in runtime_library_files(str(lib))],
                             ['libamdhip64.so.6.4.60404', 'libhsa-runtime64.so.1.15'])

    def test_worker_environment_only_changes_hip_workers(self):
        from types import SimpleNamespace as NS
        from arp.render_pool_host import worker_env, worker_command
        from arp.render_scheduler import Device
        hip = Device('R9700', '0000:03:00.0', 'HIP', 'amd', 512)
        optix = Device('RTX', '0000:04:00.0', 'OPTIX', 'nvidia', 512)
        base = {'PATH': '/usr/bin', 'LD_LIBRARY_PATH': '/existing'}
        none = NS(hip_runtime_library_dir=None)
        self.assertEqual(worker_env(none, hip, base), base)
        configured = NS(hip_runtime_library_dir='/opt/arp-hip/lib')
        self.assertEqual(worker_env(configured, hip, base)['LD_LIBRARY_PATH'], '/opt/arp-hip/lib:/existing')
        self.assertEqual(worker_env(configured, hip, {'PATH': '/usr/bin'})['LD_LIBRARY_PATH'], '/opt/arp-hip/lib')
        self.assertEqual(worker_env(configured, optix, base), base)
        self.assertEqual(base['LD_LIBRARY_PATH'], '/existing')  # caller's mapping untouched
        opts = NS(blender='blender', samples=2, width=8, height=8, denoise='on', denoise_device='gpu',
                  persistent_data='on', poll=.1, worker_vram_reserve_bytes=2**30, min_free=512,
                  estimate_bytes=0)
        cmd = worker_command(opts, 'x.blend', hip, 6, 'id', Path('w'), 'w')
        self.assertEqual(cmd[cmd.index('--denoise-device') + 1], 'gpu')


class SafetyWatchCloseTests(unittest.TestCase):
    def test_close_with_a_cancelled_queued_read_does_not_raise(self):
        from concurrent.futures import Future
        from arp.render_pool_host import SafetyWatch
        watch = SafetyWatch(lambda *v: None, run=lambda args: None)
        cancelled = Future()
        cancelled.cancel()
        watch.future = cancelled                    # report 0010: queued read cancelled at shutdown
        watch.close()                               # must not raise CancelledError
        self.assertIsNone(watch.future)
