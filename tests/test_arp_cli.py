"""Strict ARP CLI contract; no native GPU required."""
import contextlib
import io
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests.policy_fixture import arguments, POLICY_PATH

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT/'scripts/adaptive-rendering-pool.py'
BASE = ['--scene', 'scene.blend', '--output-dir', 'unused', '--frames', '1-240']
BDFS = ['0000:03:00.0', '0000:04:00.0', '0000:07:00.0']


class StrictArpCliTests(unittest.TestCase):
    def reject(self, args, message=None):
        with contextlib.redirect_stderr(io.StringIO()) as stderr, self.assertRaises(SystemExit) as exc:
            arguments(args)
        self.assertEqual(exc.exception.code, 2)
        if message:
            self.assertIn(message, stderr.getvalue())

    def test_default_and_overrides(self):
        a, _ = arguments(BASE)
        self.assertEqual(a.gpu_worker_layout, dict.fromkeys(BDFS, 3))
        self.assertEqual((a.threads_per_worker, a.admission.total_limit, a.cpu_admission_threshold,
                          a.worker_scale_up_seconds), (6, 9, 80, 5))
        self.assertEqual(a.persistent_data, 'on')
        # The fixture policy's 512 MiB is used as is (no automatic raise).
        self.assertEqual(a.worker_vram_reserve_bytes, 512*2**20)
        self.assertEqual(a.requested_reserve_bytes, 512*2**20)
        self.assertEqual((a.samples, a.width, a.height, a.fps), (2, 1280, 720, None))
        b, _ = arguments(BASE + ['--max-workers-per-gpu', 'uncapped', '--threads-per-worker', '4',
                                  '--worker-admission-cpu-threshold-percent', '75',
                                  '--worker-scale-up-delay-seconds', '2', '--output-fps', '24'])
        self.assertEqual(b.gpu_worker_layout, dict.fromkeys(BDFS, None))
        self.assertEqual((b.admission.total_limit, b.threads_per_worker, b.cpu_admission_threshold,
                          b.worker_scale_up_seconds, b.fps), (None, 4, 75, 2, 24))

    def test_job_profile_options(self):
        a, _ = arguments(BASE)
        self.assertEqual((a.profile, a.profile_key, a.profile_store, a.reconverge), ('auto', None, None, False))
        self.assertEqual((a.profile_drift_percent, a.profile_storage_floor_gib), (25., 50.))
        b, _ = arguments(BASE + ['--profile', 'require', '--profile-key', 'shot_010', '--profile-store', '/tmp/p',
                                 '--reconverge'])
        self.assertEqual((b.profile, b.profile_key, b.profile_store, b.reconverge),
                         ('require', 'shot_010', '/tmp/p', True))
        self.assertEqual((a.dataset, a.dataset_dir, a.dataset_scene_scan, a.profile_reconverge_every),
                         ('on', None, True, 5))
        c, _ = arguments(BASE + ['--dataset', 'off', '--dataset-dir', '/tmp/d'])
        self.assertEqual((c.dataset, c.dataset_dir), ('off', '/tmp/d'))
        self.reject(BASE + ['--dataset', 'maybe'])
        self.reject(BASE + ['--profile', 'sometimes'])
        self.reject(BASE + ['--profile-key', ' '], 'profile-key')

    def test_power_admission_threshold(self):
        a, _ = arguments(BASE)
        self.assertEqual(a.power_admission, dict(threshold=.04, window=20., settle=5., util_limit=90., min_util_rise=2.))
        b, _ = arguments(BASE + ['--worker-admission-power-threshold-percent', '6'])
        self.assertAlmostEqual(b.power_admission['threshold'], .06)
        c, _ = arguments(BASE + ['--worker-admission-power-threshold-percent', '0'])
        self.assertIsNone(c.power_admission)
        for bad in ('-1', '100.5', 'nan'):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                arguments(BASE + ['--worker-admission-power-threshold-percent', bad])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'policy.json'
            for window, settle, ok in ((30, 2, True), (4, 5, False), (121, 5, False), (20, 61, False)):
                policy = json.loads(POLICY_PATH.read_text())
                policy['arp'].update(power_admission_threshold_percent=5, power_admission_window_seconds=window,
                                     power_admission_settle_seconds=settle)
                path.write_text(json.dumps(policy))
                with self.subTest(window=window, settle=settle):
                    if ok:
                        d, _ = arguments(BASE + ['--config', str(path)])
                        self.assertEqual(d.power_admission, dict(threshold=.05, window=30., settle=2., util_limit=90.,
                                                              min_util_rise=2.))
                    else:
                        with self.assertRaises(SystemExit):
                            arguments(BASE + ['--config', str(path)])

    def test_job_configuration_and_cli_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/'job.json'
            data = dict(schema_version=1, scene='scene.blend', output_dir='unused',
                        frames='1-240', asset=['textures'], samples=16,
                        worker_vram_estimate_mib=2048.5, gpu_vram_reserve_mib=512,
                        gpu_worker_limits=f'{BDFS[1]}=2')
            path.write_text(json.dumps(data))
            a, _ = arguments(['--job-config', str(path)])
            self.assertEqual((a.scene, a.out, a.asset),
                             (str(root/'scene.blend'), str(root/'unused'), [str(root/'textures')]))
            self.assertEqual((a.samples, a.estimate_bytes, a.worker_vram_reserve_bytes),
                             (16, int(2048.5*2**20), 512*2**20))
            self.assertEqual(a.gpu_worker_layout, {BDFS[1]: 2})
            b, _ = arguments(['--job-config', str(path), '--samples', '8',
                              '--asset', 'other', '--max-workers-per-gpu', '3',
                              '--worker-vram-estimate-mib', '0', '--output-dir', 'other-out'])
            self.assertEqual((b.samples, b.estimate_bytes, b.asset, b.out),
                             (8, 0, ['other'], 'other-out'))
            self.assertEqual(b.gpu_worker_layout, dict.fromkeys(BDFS, 3))
            self.assertFalse(b.require_layout)
            for key, value in [('schema_version', 2), ('samples', True),
                               ('worker_vram_estimate_mib', '2048'), ('asset', 'textures'),
                               ('worker_vram_estimate_bytes', 0), ('unknown', 1),
                               ('min_host_available_ram_mib', 512),
                               ('gpu_worker_counts', f'{BDFS[0]}=1')]:
                path.write_text(json.dumps(dict(data, **{key: value})))
                self.reject(['--job-config', str(path)])
            path.write_text('{"scene":"one","scene":"two"}')
            self.reject(['--job-config', str(path)], 'duplicate job configuration key')
            path.write_text('{"samples":NaN}')
            self.reject(['--job-config', str(path)], 'nonfinite')
            path.write_text('{}')
            self.reject(['--job-config', str(path)], 'required')
            a, _ = arguments(['--job-config', str(path)] + BASE)
            self.assertEqual(a.frames, '1-240')

    def test_job_overridden_invalid_layout_and_huge_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'job.json'
            for data in ({'gpu_worker_limits': 'bad'}, {'max_workers_per_gpu': 0},
                         {'worker_vram_estimate_mib': 10**100}, {'samples': None}):
                path.write_text(json.dumps(data))
                self.reject(['--job-config', str(path)] + BASE + ['--max-workers-per-gpu', '3'])
            path.write_text('{"worker_vram_estimate_mib":0.000000000000000000000001}')
            self.assertEqual(arguments(['--job-config', str(path)] + BASE)[0].estimate_bytes, 1)

    def test_worker_estimate_mib(self):
        for value, expected in [('0', 0), ('512', 512*2**20),
                                ('0.0000001', 1), ('2048.5', int(2048.5*2**20))]:
            a, _ = arguments(BASE + ['--worker-vram-estimate-mib', value])
            self.assertEqual(a.estimate_bytes, expected)
        for value in ('-1', 'nan', 'inf'):
            self.reject(BASE + ['--worker-vram-estimate-mib', value])
        self.reject(BASE + ['--worker-vram-estimate-bytes', '123'])

    def test_reserve_default_when_omitted_from_policy_and_job(self):
        policy = json.loads((POLICY_PATH).read_text())
        del policy['arp']['gpu_vram_reserve_bytes']
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp)/'policy.json'
            config.write_text(json.dumps(policy))
            job = Path(tmp)/'job.json'
            job.write_text('{}')
            for extra, reserve in (([], 512*2**20), (['--job-config', str(job)], 512*2**20),
                                   (['--gpu-vram-reserve-mib', '512'], 512*2**20)):
                a, _ = arguments(BASE + ['--config', str(config)] + extra)
                self.assertEqual(a.worker_vram_reserve_bytes, reserve)

    def test_explicit_layout_is_still_arp(self):
        a, _ = arguments(BASE + ['--gpu-worker-limits', '0000:04:00.0=2', '--gpu-vram-reserve-mib', '600'])
        self.assertEqual(a.gpu_worker_layout, {BDFS[1]: 2})
        self.assertEqual((a.admission.total_limit, a.threads_per_worker,
                          a.worker_vram_reserve_bytes), (2, 6, 600*2**20))
        with self.assertRaises(SystemExit):
            arguments(BASE + ['--gpu-vram-reserve-mib', '488.28125'])  # below 512 MiB
        for invalid in ('-600', 'nan', 'inf'):
            self.reject(BASE + ['--gpu-vram-reserve-mib', invalid])

    def test_no_fallback_or_abbreviation(self):
        legacy = '--approve-dedicated --assets-complete --cpu-target --persistent-data --out --policy --fps ' \
                 '--gpu-worker-layout --require-layout --min-free --estimate-bytes --gpu-vram-reserve-bytes ' \
                 '--worker-vram-reserve-bytes --worker-vram-estimate-bytes --worker-scale-down-seconds --worker-cooldown-seconds ' \
                 '--min-host-free-mib --batch-frames --target-batch-seconds --poll --device-poll ' \
                 '--feedback-seconds --restart-delay --frame-retries --stop-grace --workers --cpu --no-cpu ' \
                 '--allow-cpu --cpu-only --resume --encode --render-pool --lock-path --worker-restarts ' \
                 '--thread-mode --gpu-worker-mode --threads-per-work'
        for flag in legacy.split():
            with self.subTest(flag=flag):
                self.reject(BASE + [flag], 'unrecognized arguments: ' + flag)
        for index in range(0, 6, 2):
            self.reject(BASE[:index]+BASE[index+2:])
        for extra in (['--threads-per-worker', '0'], ['--max-workers-per-gpu', 'auto'],
                      ['--gpu-worker-limits', f'{BDFS[0]}=auto'], ['--gpu-worker-limits', '0000:7e:00.0=1'],
                      ['--min-host-available-ram-mib', '2048'], ['--output-fps', 'inf']):
            self.reject(BASE+extra)

    def test_empty_device_policy_fails_closed(self):
        policy = json.loads((POLICY_PATH).read_text())
        for dev in policy['devices']:
            dev['enabled'] = False
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'policy.json'
            path.write_text(json.dumps(policy))
            self.reject(BASE + ['--config', str(path)])

    def test_config_advanced_defaults_and_overrides(self):
        a, _ = arguments(BASE)
        self.assertEqual((a.batch_frames, a.target_batch_seconds, a.poll, a.device_poll,
                          a.feedback_seconds, a.restart_delay, a.stop_grace), (4, 2, .1, 2, 2, 2, 150))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'config.json'
            policy = json.loads((POLICY_PATH).read_text())
            policy['scheduling'].update(max_frames_per_batch=5, slot_relaunch_delay_seconds=1.5,
                                        supervisor_poll_interval_seconds=.2, device_poll_interval_seconds=1)
            policy['render'].update(samples=8, denoise='on')
            policy['arp'].update(gpu_vram_reserve_bytes=600000000, gpu_recovery_cooldown_seconds=.5)
            policy['devices'][1]['min_free_mib'] = 768
            path.write_text(json.dumps(policy))
            a, _ = arguments(BASE + ['--config', str(path), '--samples', '9'])
        self.assertEqual((a.batch_frames, a.restart_delay, a.poll, a.device_poll), (5, 1.5, .2, 1))
        self.assertEqual((a.samples, a.denoise, a.worker_vram_reserve_bytes, a.worker_cooldown_seconds),
                         (9, 'on', 600000000, .5))  # used as configured
        self.assertEqual(a.admission.floors[BDFS[2]], 768*2**20)
        self.assertEqual(a.admission.reserve_for(BDFS[2]), 768*2**20)  # device's larger value

    def test_rejects_bad_config_types_ranges_and_obsolete_keys(self):
        base_policy = (POLICY_PATH).read_text()
        bad = (((), 'thread_budget', {}), ((), 'policy_version', 5.0),
               (('arp',), 'cpu_target', 90), (('arp',), 'gpu_vram_reserve_bytes', 0),
               (('arp',), 'cpu_admission_threshold_percent', True), (('arp',), 'gpu_recovery_cooldown_seconds', 301),
               (('render',), 'samples', 0), (('render',), 'min_free_mib', 1024),
               (('scheduling',), 'frame_retries', 2), (('scheduling',), 'max_frames_per_batch', False),
               (('scheduling',), 'supervisor_poll_interval_seconds', 1.01),
               (('scheduling',), 'device_poll_interval_seconds', 2.01),
               (('scheduling',), 'slot_relaunch_delay_seconds', -1),
               (('scheduling',), 'cooperative_stop_grace_seconds', float('nan')),
               (('devices', 0), 'min_free_mib', 511), (('devices', 0), 'enabled', 'false'),
               (('devices', 1), 'bdf', BDFS[0]))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'config.json'
            for parent, key, value in bad:
                with self.subTest(key=key, value=value):
                    policy = json.loads(base_policy)
                    section = policy
                    for item in parent:
                        section = section[item]
                    section[key] = value
                    path.write_text(json.dumps(policy))
                    self.reject(BASE + ['--config', str(path), '--samples', '9'])

    def test_exact_finite_unique_supported_layout_and_frame_count(self):
        counts = ['--gpu-worker-counts', f'{BDFS[1]}=2']
        a, _ = arguments(BASE + counts)
        self.assertTrue(a.admission.required)
        self.assertEqual(a.admission.layout, {BDFS[1]: 2})
        for extra in (['--max-workers-per-gpu', '3'] + counts,
                      ['--gpu-worker-limits', f'{BDFS[1]}=1'] + counts,
                      ['--gpu-worker-limits', f'{BDFS[1]}=1', '--max-workers-per-gpu', '3'],
                      ['--gpu-worker-counts', f'{BDFS[1]}=uncapped'],
                      ['--gpu-worker-counts', f'{BDFS[1]}=1,{BDFS[1]}=2'],
                      ['--gpu-worker-counts', f'{BDFS[0]}=1'] + counts,
                      ['--gpu-worker-counts', '0000:01:00.0=1'],
                      ['--gpu-worker-counts', f'{BDFS[1]}=0'], counts + ['--frames', '1']):
            with self.subTest(extra=extra):
                self.reject(BASE + extra)

    def test_dry_run_no_candidate_and_missing_asset_precedes_probe(self):
        from arp.render_pool_host import main
        with tempfile.TemporaryDirectory() as tmp:
            scene = Path(tmp)/'scene.blend'
            scene.touch()
            out = Path(tmp)/'out'
            argv = BASE + ['--scene', str(scene), '--output-dir', str(out), '--blender', sys.executable, '--config', str(POLICY_PATH), '--dry-run']
            inventory = dict(scene=str(scene), paths=[], libraries=[], blender='4.5.17 LTS', build_hash='probe')
            with patch('arp.arp_inputs.inspect_scene', return_value=inventory) as scanner, \
                    patch('arp.render_pool_host.probe_devices', return_value=({}, {})) as probe, \
                    patch('arp.render_pool_host.query_inventory', return_value={}), \
                    contextlib.redirect_stdout(io.StringIO()) as stdout:
                with self.assertRaisesRegex(SystemExit, 'missing or invalid input'):
                    main(argv + ['--asset', str(scene.with_name('missing'))])
                scanner.assert_not_called()
                probe.assert_not_called()
                self.assertEqual(main(argv), 1)
                scanner.assert_called_once()
            result = json.loads(stdout.getvalue())
            self.assertFalse(result['gpu_available'])
            self.assertEqual(result['unavailable_gpus'], BDFS)
            self.assertEqual(result['render_pool'], 'arp')
            self.assertFalse(out.exists())

    def test_job_mutation_and_output_overlap_precede_inspection(self):
        from arp.arp_inputs import prepare_inputs
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scene, policy, job = root/'scene.blend', root/'policy', root/'job.json'
            for path in (scene, policy, job):
                path.write_text('original')
            digest = hashlib.sha256(policy.read_bytes()).hexdigest()
            expected = (job, str(job.resolve()), hashlib.sha256(job.read_bytes()).hexdigest())
            job.write_text('changed')
            with patch('arp.arp_inputs.inspect_scene') as scanner:
                with self.assertRaisesRegex(ValueError, 'job configuration changed'):
                    prepare_inputs(sys.executable, scene, root/'out', (policy, job), [], digest, expected)
                scanner.assert_not_called()
                with self.assertRaises(ValueError):
                    prepare_inputs(sys.executable, scene, root, (policy, job), [], digest, expected)
                scanner.assert_not_called()

    def test_help_aliases_without_scene_or_gpu(self):
        outputs = []
        for flag in ('-h', '--help'):
            result = subprocess.run([sys.executable, str(SCRIPT), flag],
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            outputs.append(result.stdout)
            for item in ('examples', '--threads-per-worker', '--gpu-vram-reserve-mib',
                         '--gpu-worker-counts', 'No silent fallback'):
                self.assertIn(item, result.stdout)
            self.assertNotIn('--assets-complete', result.stdout)
        self.assertEqual(*outputs)
        examples = [shlex.split(line)[1:] for line in outputs[0].splitlines()
                    if line.strip().startswith('arp ')]
        self.assertEqual(len(examples), 6)
        for example in examples:
            self.assertTrue(arguments(example)[0].frame_ids)
