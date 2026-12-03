import subprocess
import unittest
from types import SimpleNamespace

from showcase.render_nvidia_telemetry import MIB, parse_inventory, parse_compute_processes, snapshot
from showcase.render_gpu_metrics import sample_nvidia

U = 'GPU-cb389444-95ad-af1a-cc1d-32978ef51f63'
B = '0000:04:00.0'


class NvidiaTelemetryTests(unittest.TestCase):
    def test_inventory_and_process_units_and_empty(self):
        inv = parse_inventory(f'{U}, 00000000:04:00.0, 15930\n')
        self.assertEqual(inv[B]['free_bytes'], 15929*MIB)
        self.assertEqual(parse_compute_processes('', inv), {B: {}})
        self.assertEqual(parse_compute_processes(f'{U}, 44, 5\n', inv), {B: {44: 6*MIB}})
        self.assertEqual(parse_compute_processes(f'{U}, 44, N/A\n', inv), {B: {44: None}})
        self.assertIsNone(parse_inventory(f'{U}, 0000:04:00.0, N/A\n')[B]['free_bytes'])
        self.assertEqual(parse_inventory(f'{U}, 0000:04:00.0, 0\n')[B]['free_bytes'], 0)

    def test_reject_ambiguous_and_invalid(self):
        row = f'{U}, 0000:04:00.0, 100\n'
        for text in (row+row, f'{U}, 0000:04:00.1, 100\n',
                     f'{U}, 10000:04:00.0, 100\n', f'{U}, 0000:04:00.0, nonsense\n',
                     'unknown, 0000:04:00.0, 5\n'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_inventory(text)
        inv = parse_inventory(row)
        for text in (f'{U}, 1, 1\n{U}, 1, 1\n', f'{U}, 0, 1\n',
                     f'{U}, 1, invalid\n', 'GPU-11111111-1111-1111-1111-111111111111, 1, 2\n'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_compute_processes(text, inv)

    def test_failure_is_not_empty_and_sample_has_time_bounds(self):
        def fail(*args, **kwargs):
            raise subprocess.CalledProcessError(1, args[0])
        with self.assertRaises(subprocess.CalledProcessError):
            snapshot(run=fail)
        calls = []
        def run(args, **kwargs):
            self.assertTrue(kwargs['check'])
            self.assertEqual(kwargs['timeout'], 3)
            calls.append(args)
            return SimpleNamespace(stdout=(f'{U}, 0000:04:00.0, 100\n' if len(calls)==1 else ''), stderr='')
        times = iter((1., 2.))
        sample = snapshot(run=run, clock=lambda: next(times))
        self.assertEqual((sample['started'], sample['finished']), (1., 2.))
        self.assertEqual(sample['compute_processes'], {B: {}})

    def test_device_metrics_keep_unknown_fields_and_distinct_power_domain(self):
        def run(*args, **kwargs):
            return SimpleNamespace(stdout=f'{U}, 00000000:04:00.0, 100, 25, N/A, 19.5, 400, 450\n', stderr='')
        row = sample_nvidia([B], run)[B]
        self.assertEqual(row['free_vram_bytes'], 99*MIB)
        self.assertEqual(row['power_w'], 19.5)
        self.assertEqual(row['power_domain'], 'NVIDIA board')
        self.assertEqual(row['errors'], {'mem_busy_percent': 'unavailable-or-invalid'})
        self.assertGreaterEqual(row['sample_finished_monotonic'], row['sample_started_monotonic'])


if __name__ == '__main__':
    unittest.main()
