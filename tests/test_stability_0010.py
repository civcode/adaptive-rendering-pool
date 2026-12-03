"""Host-only cleanup regression for the handoff 0010 observer."""
from concurrent.futures import CancelledError
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location('stability_0010',
    Path(__file__).resolve().parents[1] / 'experiments/stability/run_0010.py')
harness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(harness)


class StabilityCleanupTest(unittest.TestCase):
    def test_cancelled_safety_future_still_stops_journal_and_records_result(self):
        observer = mock.Mock()
        observer.stdout = []
        watch = mock.Mock()
        watch.check.return_value = None
        watch.close.side_effect = CancelledError()
        watch.found = None
        with tempfile.TemporaryDirectory() as root, \
             mock.patch.object(harness, 'OUT', Path(root)), \
             mock.patch.object(harness, 'TARGET', 0), \
             mock.patch.object(harness.signal, 'signal'), \
             mock.patch.object(harness.subprocess, 'Popen', return_value=observer), \
             mock.patch.object(harness, 'SafetyWatch', return_value=watch):
            harness.main()
            result = json.loads((Path(root)/'continuation-result.json').read_text())
        observer.terminate.assert_called_once()
        observer.wait.assert_called_once()
        self.assertEqual(result['stop_reason'], 'target reached')
        self.assertEqual(result['jobs'], 0)
        self.assertTrue(result['journal_exited'])


if __name__ == '__main__':
    unittest.main()
