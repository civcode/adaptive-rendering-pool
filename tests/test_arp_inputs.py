"""Asset preflight ordering and race tests; no Blender or GPU execution."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from arp.arp_inputs import PREFIX, scanner_output
from arp.render_pool_host import main
from tests.policy_fixture import POLICY_PATH


class AssetDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict('os.environ', {'OMP_PROC_BIND': 'false'}, clear=True))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.scene = self.root/'scene.blend'
        self.scene.write_bytes(b'original')
        self.texture = self.root/'texture.png'
        self.texture.write_bytes(b'original texture')
        self.output = self.root/'render'
        self.argv = ['--scene', str(self.scene), '--output-dir', str(self.output), '--frames', '1',
                     '--blender', sys.executable, '--config', str(POLICY_PATH),
                     '--profile-store', str(self.root/'profiles'), '--dataset-dir', str(self.root/'dataset')]
        self.inventory = dict(scene=str(self.scene), paths=[str(self.texture)], libraries=[],
                              build_hash='probe', blender='4.5.17 LTS')

    def test_scanner_output_must_be_unique_valid_and_match_scene(self):
        valid = PREFIX + json.dumps(self.inventory)
        self.assertEqual(scanner_output('Blender logs\n'+valid, self.scene), self.inventory)
        wrong = dict(self.inventory, scene=str(self.texture))
        relative = dict(self.inventory, paths=['relative.png'])
        unmatched = dict(self.inventory, libraries=[str(self.scene)])
        for malformed in ('', valid+'\n'+valid, PREFIX+'{}', PREFIX+'[null]',
                          *(PREFIX+json.dumps(payload) for payload in (wrong, relative, unmatched))):
            with self.subTest(malformed=malformed), self.assertRaisesRegex(ValueError, 'malformed Blender'):
                scanner_output(malformed, self.scene)

    def test_scanner_failure_never_creates_output_or_runs_pool(self):
        with patch('arp.arp_inputs.inspect_scene', side_effect=ValueError('scanner failed')), \
                patch('arp.render_pool_host.run_pool') as run, \
                patch('arp.render_pool_host.probe_devices') as probe:
            with self.assertRaisesRegex(SystemExit, 'scanner failed'):
                main(self.argv)
            run.assert_not_called()
            probe.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_discovered_dependency_inside_output_is_refused(self):
        self.output.mkdir()
        texture = self.output/'texture.png'
        texture.write_bytes(b'leave intact')
        with patch('arp.arp_inputs.inspect_scene', return_value=dict(self.inventory, paths=[str(texture)])), \
                patch('arp.render_pool_host.run_pool') as run:
            with self.assertRaisesRegex(SystemExit, 'output must not contain source inputs'):
                main(self.argv)
            run.assert_not_called()
        self.assertEqual(texture.read_bytes(), b'leave intact')
        self.assertFalse((self.output/'render-identity.json').exists())

    def test_scene_mutation_during_scan_is_refused_before_workers(self):
        def mutate(*_):
            self.scene.write_bytes(b'changed during inspection')
            return self.inventory
        with patch('arp.arp_inputs.inspect_scene', side_effect=mutate), patch('arp.render_pool_host.run_pool') as run:
            with self.assertRaisesRegex(SystemExit, 'input changed during Blender dependency inspection'):
                main(self.argv)
            run.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_linked_path_change_between_inspections_is_refused(self):
        linked = dict(self.inventory, libraries=[str(self.texture)])
        with patch('arp.arp_inputs.inspect_scene', side_effect=[linked, self.inventory]), \
                patch('arp.render_pool_host.run_pool') as run:
            with self.assertRaisesRegex(SystemExit, 'linked-library dependencies changed'):
                main(self.argv)
            run.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_supplementals_and_discovered_assets_fingerprinted_and_rechecked(self):
        directory = self.root/'extra'
        directory.mkdir()
        sidecar = directory/'notes.txt'
        sidecar.write_text('authoritative sidecar')
        alias = directory/'alias.png'
        alias.symlink_to(self.texture)
        def fake_run(*args, **kwargs):
            (directory/'new.txt').write_text('input membership changed')
            return dict(stop=None)
        with patch('arp.arp_inputs.inspect_scene', return_value=self.inventory), \
                patch('arp.render_pool_host.run_pool', side_effect=fake_run) as run, \
                patch('arp.render_pool_host.LOCK_PATH', self.root/'lock'), \
                patch('arp.render_pool_host.LEGACY_LOCK_PATH', self.root/'legacy-lock'), redirect_stdout(io.StringIO()):
            self.assertEqual(main(self.argv+['--asset', str(directory)]), 1)
            run.assert_called_once()
        manifest = json.loads((self.output/'manifest.json').read_text())
        discovery = manifest['identity']['settings']['asset_discovery']
        self.assertEqual(discovery['discovered'], [str(self.texture)])
        self.assertEqual(discovery['supplemental'], sorted(map(str, (self.texture, sidecar))))
        files = [f['path'] for f in manifest['identity']['files']]
        self.assertEqual(files.count(str(self.texture)), 1)
        self.assertIn(str(sidecar), files)
        self.assertNotIn(str(alias), files)
        self.assertEqual(manifest['schema'], 'arp-3')
        self.assertEqual(manifest['stop'], 'render input changed')
        self.assertTrue((self.output/'INVALIDATED.json').is_file())
        # Run dataset: an incomplete run is still recorded; the scan failed (no Blender), non-fatally.
        self.assertEqual(manifest['run_dataset']['scan_status'], 'error')
        record, = (self.root/'dataset').glob('*.json')
        self.assertFalse(json.loads(record.read_text())['complete'])
