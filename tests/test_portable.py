"""Standalone configuration, discovery, dependency and migration-lock tests."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from arp import arp_cli, render_pool_host as host
from arp.device_discovery import discover_policy
from arp.render_scheduler import eligibility
from tests.policy_fixture import POLICY_PATH


class DiscoveryTests(unittest.TestCase):
    AMD = '[{"gpu": 0, "bdf": "0001:65:00.0", "market_name": "Test HIP"}]'
    NVIDIA = '00000002:af:00.0, Test OptiX\n'

    def runner(self, amd=AMD, nvidia=NVIDIA):
        def run(args, **kwargs):
            self.assertTrue(kwargs['check'])
            self.assertLessEqual(kwargs['timeout'], 10)
            result = amd if args[0] == 'amd-smi' else nvidia
            if isinstance(result, Exception):
                raise result
            return SimpleNamespace(stdout=result)
        return run

    def test_discovery_normalizes_identity_and_never_enables_candidates(self):
        policy, warnings = discover_policy(self.runner())
        self.assertEqual(warnings, [])
        self.assertEqual(policy['policy_version'], 5)
        self.assertEqual([(d['bdf'], d['backend'], d['enabled'], d['min_free_mib'])
                          for d in policy['devices']],
                         [('0001:65:00.0', 'HIP', False, 512), ('0002:af:00.0', 'OPTIX', False, 512)])
        self.assertEqual(policy['arp']['gpu_vram_reserve_bytes'], 1073741824)

    def test_missing_vendor_is_independent(self):
        policy, warnings = discover_policy(self.runner(amd=FileNotFoundError('missing')))
        self.assertEqual([d['vendor'] for d in policy['devices']], ['nvidia'])
        self.assertIn('amd inventory unavailable', warnings[0])

    def test_malformed_snapshot_fails_closed(self):
        for amd in ('{}', '[null]', '[{"bdf":"invalid"}]', '[{"bdf":"0000:01:00.1"}]'):
            with self.subTest(amd=amd):
                policy, warnings = discover_policy(self.runner(amd=amd))
                self.assertEqual([d['vendor'] for d in policy['devices']], ['nvidia'])
                self.assertTrue(warnings)

    def test_duplicate_and_cross_vendor_identity_rejected(self):
        for amd in ('[{"bdf":"0000:01:00.0"},{"bdf":"0000:01:00.0"}]',
                    '[{"bdf":"0002:af:00.0"}]'):
            with self.subTest(amd=amd):
                policy, warnings = discover_policy(self.runner(amd=amd))
                self.assertTrue(warnings)
                self.assertNotIn('amd', [d['vendor'] for d in policy['devices']])
                if 'af:00.0' in amd:
                    self.assertFalse(policy['devices'])

    def test_generated_policy_requires_review_before_admission(self):
        policy, _ = discover_policy(self.runner())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'policy.json'
            args = ['--config', str(path), '--scene', 'scene.blend', '--output-dir', 'new', '--frames', '1-8']
            path.write_text(json.dumps(policy))
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                arp_cli.arguments(args)
            policy['devices'][0]['enabled'] = True
            path.write_text(json.dumps(policy))
            a, _ = arp_cli.arguments(args)
            self.assertEqual(a.gpu_worker_layout, {'0001:65:00.0': 3})

    def test_no_candidates_and_discovery_only_cli(self):
        with patch('arp.device_discovery.discover_policy', return_value=({'devices': []}, ['missing'])), \
                redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr, \
                patch('arp.render_pool_host.prepare_inputs') as inspect:
            self.assertEqual(host.main(['--discover-devices']), 1)
            self.assertEqual(json.loads(stdout.getvalue()), {'devices': []})
            self.assertIn('No uniquely identified', stderr.getvalue())
            inspect.assert_not_called()
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            arp_cli.arguments(['--discover-devices', '--scene', 'x.blend'])

    def test_live_probe_rejects_duplicate_and_wrong_units(self):
        policy, _ = discover_policy(self.runner())
        policy['devices'][0]['enabled'] = True
        row = dict(bdf='0001:65:00.0', free_mib=16000, unit='MiB')  # amd-smi 'MB' is parsed as MiB
        for rows in ([row, row], [dict(row, unit='MB')]):
            with self.subTest(rows=rows):
                allowed, rejected = eligibility(policy, {'amd': rows})
                self.assertFalse(allowed)
                self.assertTrue(rejected)

    def test_default_policy_is_portable_and_per_user_override(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'XDG_CONFIG_HOME': tmp}):
            self.assertEqual(json.loads(arp_cli.default_policy_path().read_text())['devices'], [])
            path = Path(tmp)/'arp/render_policy.json'
            path.parent.mkdir()
            path.write_bytes(POLICY_PATH.read_bytes())
            self.assertEqual(arp_cli.default_policy_path(), path)
            a, _ = arp_cli.arguments(['--scene', 'x.blend', '--output-dir', 'out', '--frames', '1'])
            self.assertEqual(a.worker_vram_reserve_bytes, 768*2**20)

    def test_old_policy_schema_is_rejected(self):
        policy, _ = discover_policy(self.runner())
        policy['policy_version'] = 4
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'policy.json'
            path.write_text(json.dumps(policy))
            with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                arp_cli.arguments(['--config', str(path), '--scene', 'x.blend', '--output-dir', 'out', '--frames', '1'])
            self.assertIn('version 5', err.getvalue())


class RuntimeMigrationTests(unittest.TestCase):
    def test_timeline_is_not_read_or_fingerprinted_and_fps_is_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scene = root/'scene.blend'
            scene.write_bytes(b'fixture')
            timeline = root/'timeline.json'
            timeline.write_text('invalid old sidecar')
            out = root/'out'
            inventory = dict(scene=str(scene), paths=[], libraries=[], blender='4.5.17 LTS', build_hash='probe')
            args = ['--config', str(POLICY_PATH), '--scene', str(scene), '--output-dir', str(out),
                    '--frames', '1', '--blender', sys.executable, '--dry-run']
            with patch('arp.arp_inputs.inspect_scene', return_value=inventory), \
                    patch('arp.render_pool_host.dry_run', return_value=0) as dry:
                for extra, fps in (([], 30), (['--output-fps', '24'], 24)):
                    self.assertEqual(host.main(args + extra), 0)
                    self.assertEqual(dry.call_args.args[2]['fps'], fps)
                from arp.arp_inputs import prepare_inputs
                from arp.render_pool import digest
                _, checked, _ = prepare_inputs(sys.executable, scene, out, (POLICY_PATH,), [], digest(POLICY_PATH))
                self.assertNotIn(str(timeline), [f['path'] for f in checked['files']])
                self.assertFalse(out.exists())

    def test_migration_lock_blocks_old_and_new_pool(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(host, 'LOCK_PATH', Path(tmp)/'new.lock'), \
                patch.object(host, 'LEGACY_LOCK_PATH', Path(tmp)/'old.lock'):
            with host.pool_lock(host.LEGACY_LOCK_PATH):
                with self.assertRaises(RuntimeError), host.pool_locks():
                    pass
            with host.pool_locks() as fds:
                self.assertEqual(len(fds), 2)
                for path in (host.LOCK_PATH, host.LEGACY_LOCK_PATH):
                    with self.assertRaises(RuntimeError), host.pool_lock(path):
                        pass
            with host.pool_locks():
                pass

    def test_both_locks_remain_inherited_by_owned_child(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(host, 'LOCK_PATH', Path(tmp)/'new.lock'), \
                patch.object(host, 'LEGACY_LOCK_PATH', Path(tmp)/'old.lock'):
            with host.pool_locks() as fds:
                child = subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()'],
                                         stdin=subprocess.PIPE, pass_fds=fds)
            try:
                for path in (host.LOCK_PATH, host.LEGACY_LOCK_PATH):
                    with self.assertRaises(RuntimeError), host.pool_lock(path):
                        pass
            finally:
                child.communicate(timeout=10)
            with host.pool_locks():
                pass

    def test_nonzero_pci_domain_preflight(self):
        from arp.gpu_preflight import check
        with patch('arp.gpu_preflight.run', return_value='00000002:af:00.0, 2048, 4096\n'):
            self.assertTrue(check('nvidia', '0002:af:00.0', 512)['passes'])
            with self.assertRaises(RuntimeError):
                check('nvidia', '0001:af:00.0', 512)
