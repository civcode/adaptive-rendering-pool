"""Host-only tests for the optional ARP deadline watchdog (no Blender, no GPU)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from arp import render_pool_watchdog as wd

# Stand-in for the ARP supervisor: publishes completions, then exits 0.
FAKE_POOL = r'''
import json, sys, time
from pathlib import Path
out = Path(sys.argv[sys.argv.index('--output-dir') + 1])
session = out / 'session-test'
session.mkdir(parents=True)
for frame in (1, 2, 3):
    with (session / 'completions.jsonl').open('a') as f:
        f.write(json.dumps(dict(frame_id=frame)) + '\n')
    time.sleep(0.05)
(out / 'manifest.json').write_text(json.dumps(dict(complete=True, frames=[1, 2, 3])))
'''


class WatchdogLaunchTests(unittest.TestCase):
    def test_launches_owned_child_and_reads_live_progress(self):
        real_popen = subprocess.Popen

        def fake_popen(cmd, **kwargs):
            self.assertNotIn('cwd', kwargs)  # relative CLI paths must resolve from the caller's cwd
            self.assertEqual(cmd[2:6], ['--output-dir', cmd[3], '--frames', '1-3'])
            return real_popen([sys.executable, '-c', FAKE_POOL, *cmd[2:]], **kwargs)

        with tempfile.TemporaryDirectory() as root:
            out = Path(root) / 'run' / 'out'
            with patch.object(wd.subprocess, 'Popen', fake_popen), \
                    patch.object(wd, 'gpu_state', return_value=({}, {})):
                code = wd.main(['--output-dir', str(out), '--frames', '1-3', '--sample-interval', '0.05',
                                '--stop-at', '600', '--', '--scene', 'x.blend'])
            self.assertEqual(code, 0)
            record = json.loads((out.parent / 'supervisor-record.json').read_text())
            self.assertEqual(record['exit_code'], 0)
            self.assertEqual(record['remaining_blender_processes'], [])
            rows = [json.loads(x) for x in (out.parent / 'external-telemetry.jsonl').read_text().splitlines()]
            self.assertEqual(len(rows), record['samples'])
            self.assertTrue(all(r['pool_expected'] == 3 for r in rows))
            self.assertEqual(rows[-1]['pool_completed'], 3)

    def test_completed_frames_counts_session_completions(self):
        with tempfile.TemporaryDirectory() as root:
            out = Path(root)
            self.assertEqual(wd.completed_frames(out), 0)
            (out / 'session-a').mkdir()
            (out / 'session-a' / 'completions.jsonl').write_text('{"frame_id": 1}\n{"frame_id": 2}\n\n')
            self.assertEqual(wd.completed_frames(out), 2)


class WatchdogTelemetryTests(unittest.TestCase):
    def test_gpu_state_uses_canonical_bdf_and_bytes_for_both_vendors(self):
        with tempfile.TemporaryDirectory() as root:
            amd = Path(root) / '0000:03:00.0'
            amd.mkdir()
            (amd / 'gpu_busy_percent').write_text('42\n')
            (amd / 'mem_info_vram_total').write_text('1000\n')
            (amd / 'mem_info_vram_used').write_text('400\n')
            nvidia = '00000000:04:00.0, 17, 1024, 3072\n'
            busy, free = wd.gpu_state(root=root, run=lambda *a, **k: nvidia)
        self.assertEqual(busy, {'0000:03:00.0': 42.0, '0000:04:00.0': 17.0})
        self.assertEqual(free, {'0000:03:00.0': 600, '0000:04:00.0': 2048 * 2**20})

    def test_process_scan_is_limited_to_owned_descendants(self):
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(5)'])
        try:
            self.assertIn(child.pid, wd.descendants(os.getpid()))
            self.assertNotIn(os.getpid(), wd.descendants(os.getpid()))
            # Not a Blender process, so nothing is reported or tracked.
            tracked = {}
            self.assertEqual(wd.blender_processes(os.getpid(), tracked), [])
            self.assertEqual(tracked, {})
        finally:
            child.terminate()
            child.wait()


if __name__ == '__main__':
    unittest.main()
