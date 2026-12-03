"""Host-only tests of experiment selection and analysis."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('batch_analysis', Path(__file__).resolve().parents[1]/'experiments/batch_scheduling/analysis.py')
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)


class BatchExperimentTests(unittest.TestCase):
    def test_frame_lists(self):
        self.assertEqual(a.frames('W1'), list(range(1, 241)))
        x = a.frames('W2')
        self.assertEqual((len(x), len(set(x)), x[0], x[-1]), (160, 160, 1, 240))
        self.assertEqual(x, sorted(x))

    def test_policy_changes_only_two_fields(self):
        p = {'scheduling': {'max_frames_per_batch': 4, 'target_batch_seconds': 2, 'other': 3}, 'devices': [{'enabled': True}]}
        x, y = a.policies(p)
        self.assertEqual((x['scheduling']['max_frames_per_batch'], y['scheduling']['max_frames_per_batch']), (4, 16))
        self.assertEqual((x['scheduling']['target_batch_seconds'], y['scheduling']['target_batch_seconds']), (2, 8))
        self.assertEqual(p, x)
        self.assertEqual(x['devices'], y['devices'])
        with self.assertRaises(AssertionError):
            a.policies({'scheduling': {'max_frames_per_batch': 8, 'target_batch_seconds': 2}})

    def test_batch_parsing_and_statistics(self):
        s = 'ASSIGN gpu#1 frames [1] threads 6\nASSIGN gpu#1 frames [2, 3, 4] threads 6\nASSIGN gpu#2 frames [5] threads 6\n'
        b = a.assignments(s)
        stats = a.batch_stats(b, 5)
        self.assertEqual(stats['histogram'], {1: 2, 3: 1})
        self.assertEqual(stats['initial'], [1, 1])
        self.assertEqual(stats['later_histogram'], {3: 1})
        self.assertEqual(stats['per_100'], 60)
        with self.assertRaises(ValueError):
            a.batch_stats([], 5)

    def test_budget_and_invalid_records(self):
        self.assertTrue(a.can_start(220, 130, 90))
        self.assertFalse(a.can_start(219, 130, 90))
        rec = [dict(workload='W1', variant='A', valid=True, fps=2), dict(workload='W1', variant='B', valid=False, fps=100), dict(workload='W1', variant='B', valid=True, fps=3)]
        s = a.summarize(rec)['W1']
        self.assertEqual(s['B']['n'], 1)
        self.assertEqual(s['change_percent'], 50)
        self.assertEqual(a.ORDER, 'ABBAAB')


if __name__ == '__main__':
    unittest.main()
