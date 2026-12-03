"""CPU inhibit integration on simulated workers; no devices or Blender."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from tests.arp_sim import A, Harness, Safety, Sampler, SimProcess, opts
except ImportError:
    from arp_sim import A, Harness, Safety, Sampler, SimProcess, opts


class SequenceSampler(Sampler):
    def __init__(self, values):
        self.values = values
        self.calls = 0

    def sample(self, pids):
        v = self.values[min(self.calls, len(self.values)-1)]
        self.calls += 1
        return None if v is None else dict(host_busy=v*32/100, demand={k: 16. for k in pids},
                                            capacity=32, seconds=.01 if self.calls == 1 and v == 0 else .5)


class CpuGateLifecycle(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.h = Harness(Path(self.temp.name))

    def test_missing_and_threshold_inhibit_start_then_resume(self):
        sampler = SequenceSampler([None, 90, 0])
        ledger, result = self.h.run(opts(), lambda _: 18_000_000_000, n=20, sampler=sampler)
        self.assertIsNone(result['stop'])
        self.assertEqual(len(ledger.done), 20)
        self.assertGreaterEqual(sampler.calls, 3)
        self.assertGreaterEqual(result['worker_admission']['cpu_admission']['blocked_episodes'], 1)
        events = [v[0] for v in self.h.notes]
        self.assertIn('CPU_ADMISSION_BLOCKED', events)
        self.assertIn('CPU_ADMISSION_RESUMED', events)
        self.assertLess(events.index('CPU_ADMISSION_RESUMED'), events.index('WORKER_ADMISSION'))

    def test_safety_stop_is_not_masked_by_empty_pool_cpu_inhibit(self):
        start = time.monotonic()
        class Fault(Safety):
            def check(self, devices):
                return 'simulated GPU fault' if time.monotonic()-start > .2 else None
        ledger, result = self.h.run(opts(), lambda _: 18_000_000_000, n=20,
                                    sampler=SequenceSampler([None]), safety=Fault())
        self.assertTrue(result['stop'].startswith('Stopped (safety)'))
        self.assertFalse(ledger.done)
        self.assertFalse(self.h.spawned)

    def test_external_cpu_saturation_does_not_stop_existing_worker(self):
        class ExternalSampler(Sampler):
            def sample(self, pids):
                # External load takes over only once a worker exists. Make the
                # first saturated sample outweigh the short idle observation.
                return dict(host_busy=32. if pids else 0., demand={k: .1 for k in pids},
                            capacity=32, seconds=.5 if pids else .01)
        sampler = ExternalSampler()
        original = SimProcess.publish_frames
        def slow(proc):
            time.sleep(.7 if not proc.frames else .003)
            original(proc)
        with patch.object(SimProcess, 'publish_frames', slow):
            ledger, result = self.h.run(opts(layout={A: 4}), lambda _: 18_000_000_000,
                                        n=300, sampler=sampler, up=.2)
        self.assertIsNone(result['stop'])
        self.assertEqual(len(ledger.done), 300)
        self.assertEqual(len(self.h.spawned), 1)
        self.assertGreaterEqual(result['worker_admission']['cpu_admission']['blocked_episodes'], 1)
        self.assertTrue(all(w.process.returncode is not None for w in self.h.spawned))

    def test_existing_worker_continues_under_high_host_load(self):
        sampler = SequenceSampler([0, 100, 100, 100, 100])
        original = SimProcess.publish_frames
        def slow(proc):
            time.sleep(.7 if not proc.frames else .002)
            original(proc)
        with patch.object(SimProcess, 'publish_frames', slow):
            ledger, result = self.h.run(opts(layout={A: 4}), lambda _: 18_000_000_000,
                                        n=300, sampler=sampler)
        self.assertIsNone(result['stop'])
        self.assertEqual(len(ledger.done), 300)
        self.assertGreaterEqual(result['worker_admission']['cpu_admission']['blocked_episodes'], 1)
        self.assertTrue(any(v[0] == 'CPU_ADMISSION_BLOCKED' for v in self.h.notes))
        self.assertTrue(all(w.process.returncode is not None for w in self.h.spawned))


if __name__ == '__main__':
    unittest.main()
