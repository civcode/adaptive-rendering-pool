"""CLI launch regression: no hard CPU reservation, disable inherited binding."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tests.policy_fixture import POLICY_PATH

ROOT = Path(__file__).resolve().parents[1]


class LaunchEnvironmentTests(unittest.TestCase):
    def test_real_supervisor_bootstrap_without_rendering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scene = root / 'scene.blend'
            scene.write_bytes(b'not loaded')
            out = root / 'output'
            record = root / 'launch.json'
            blender = root / 'fake-blender'
            # The native dependency inspector deliberately fails before any worker/output.
            blender.write_text('#!' + sys.executable + '\n'
                               'import json, os, sys\n'
                               'from pathlib import Path\n'
                               'Path(' + repr(str(record)) + ').write_text(json.dumps({'
                               '"bind": os.environ.get("OMP_PROC_BIND"), '
                               '"places": os.environ.get("OMP_PLACES"), '
                               '"gomp": os.environ.get("GOMP_CPU_AFFINITY"), '
                               '"kmp": os.environ.get("KMP_AFFINITY"), '
                               '"subset": os.environ.get("KMP_HW_SUBSET"), '
                               '"cpus": sorted(os.sched_getaffinity(0)), '
                               '"args": sys.argv[1:]}))\n'
                               'sys.exit(1)\n')
            blender.chmod(0o755)
            env = dict(os.environ, OMP_PLACES='threads', OMP_PROC_BIND='spread',
                       GOMP_CPU_AFFINITY='0', KMP_AFFINITY='compact', KMP_HW_SUBSET='1c')
            result = subprocess.run(
                [sys.executable, str(ROOT / 'scripts/adaptive-rendering-pool.py'), '--scene', str(scene),
                 '--frames', '1', '--output-dir', str(out), '--blender', str(blender), '--config', str(POLICY_PATH)],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=15)
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(record.is_file(), result.stderr)
            actual = json.loads(record.read_text())
            self.assertEqual(actual, dict(bind='false', places=None, gomp=None, kmp=None,
                                          subset=None, cpus=sorted(os.sched_getaffinity(0)),
                                          args=['--background', '--factory-startup', '--disable-autoexec', str(scene),
                                                '--python-exit-code', '1', '--python',
                                                str(ROOT/'arp/scan_arp_dependencies.py')]))
            self.assertFalse(out.exists())


if __name__ == '__main__':
    unittest.main()
