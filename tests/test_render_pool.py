import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from showcase.render_pool import AdaptiveBudget, Ledger, capacity_floor, fingerprint, validate_record


class BudgetTests(unittest.TestCase):
    def test_one_core_capacity_starves_the_cpu_worker(self):
        """A launcher that hands the supervisor one CPU makes the CPU renderer permanently ineligible."""
        b = AdaptiveBudget(1, .90)
        b.initialize(['cpu', 'hip0'])
        self.assertEqual(b.caps['cpu'], 1)
        for _ in range(3):
            caps = b.update({'cpu': .4, 'hip0': .5}, 1.0, 1)
        self.assertEqual(caps['cpu'], 0)
        self.assertGreaterEqual(caps['hip0'], 1)

    def test_idle_gpu_grants_flow_to_cpu(self):
        b = AdaptiveBudget(30)
        b.initialize(['cpu', 'hip0', 'hip1'])
        for _ in range(5):
            caps = b.update({'cpu': 10, 'hip0': 1.1, 'hip1': 2.0}, 14, 32)
        self.assertGreater(caps['cpu'], 15)
        self.assertGreater(sum(caps.values()), 0)
        self.assertGreaterEqual(caps['hip1'], 3)

    def test_external_pressure_and_host_bound_gpu(self):
        b = AdaptiveBudget(30)
        b.initialize(['cpu', 'hip0', 'hip1', 'optix'])
        caps = b.update({'cpu': 6, 'hip0': 7, 'hip1': 2, 'optix': 2}, 30, 32, {'hip0': 20})
        self.assertLess(caps['cpu'], 8)
        self.assertGreater(caps['hip0'], caps['hip1'])
        self.assertEqual(set(caps), {'cpu', 'hip0', 'hip1', 'optix'})

    def test_missing_observation_keeps_previous_grants(self):
        b = AdaptiveBudget(30)
        original = b.initialize(['cpu', 'hip0'])
        self.assertEqual(b.update({'cpu': 8}, 12, 32), original)

    def test_total_limits_can_exceed_logical_cpu_count(self):
        b = AdaptiveBudget(32)
        b.initialize(['cpu', 'hip0', 'hip1'])
        for _ in range(10):
            caps = b.update({'cpu': 4, 'hip0': 3, 'hip1': 3}, 12, 32)
        self.assertGreater(sum(caps.values()), 32)

    def test_external_pressure_can_pause_cpu(self):
        b = AdaptiveBudget(32)
        b.initialize(['cpu', 'hip0'])
        caps = b.update({'cpu': 0, 'hip0': .1}, 30, 32)
        self.assertEqual(caps['cpu'], 0)
        self.assertGreaterEqual(caps['hip0'], 1)

    def test_capacity_estimate_separate_from_threshold(self):
        d = SimpleNamespace(vendor='amd', min_free_mib=512)
        self.assertEqual(capacity_floor(d, 2500000000, 512), 2500)
        d.vendor = 'nvidia'
        self.assertEqual(capacity_floor(d, 2500000000, 512), 2385)
        self.assertEqual(capacity_floor(d, 0, 512), 512)


class LeaseTests(unittest.TestCase):
    def test_disjoint_grants_recovery_and_retry_limit(self):
        q = Ledger(range(1, 21), retries=1)
        a, t = q.claim('hip0', 20, 3)
        b, u = q.claim('cpu', 20, 3)
        c, v = q.claim('hip1', 20, 3)
        self.assertEqual(t + u + v, 60)
        self.assertEqual(len(set(a + b + c)), len(a + b + c))
        q.complete('hip0', {'frame_id': a[0], 'seconds': .2})
        self.assertEqual(q.release('hip0'), [])
        self.assertEqual(q.release('cpu', True), b)
        self.assertIn(b[0], q.pending)
        d, _ = q.claim('cpu', 6, 2)
        self.assertEqual(d, b)
        q.release('cpu', True)
        self.assertIn(b[0], q.exhausted)
        self.assertNotIn(b[0], q.pending)

    def test_transition_release_does_not_count_as_failure(self):
        q = Ledger(range(1, 10), retries=0)
        a, _ = q.claim('optix', 10, 1)
        q.release('optix')
        self.assertEqual(q.pending, list(range(1, 10)))
        self.assertFalse(q.exhausted)

    def test_fast_workers_get_more_frames(self):
        q = Ledger(range(1, 101))
        a, _ = q.claim('fast', 5, 2)
        q.complete('fast', {'frame_id': a[0], 'seconds': .1})
        q.release('fast')
        b, _ = q.claim('fast', 5, 2)
        c, _ = q.claim('slow', 5, 2)
        self.assertGreater(len(b), len(c))
        with self.assertRaises(ValueError):
            q.complete('slow', {'frame_id': b[0]})


class ArtifactTests(unittest.TestCase):
    def test_identity_change_and_corrupt_png(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scene = root/'scene.blend'
            scene.write_bytes(b'a')
            a = fingerprint(scene, {'samples': 2}, [])
            scene.write_bytes(b'b')
            self.assertNotEqual(a['id'], fingerprint(scene, {'samples': 2}, [])['id'])
            path = root/'frame_00001.png'
            Image.new('RGB', (8, 8)).save(path)
            rec = validate_record(dict(frame_id=1, identity=a['id'], path=str(path)), root, a['id'], 8, 8)
            self.assertTrue(rec['decode_ok'])
            with self.assertRaises(ValueError):
                validate_record(rec, root, 'wrong', 8, 8)
            path.write_bytes(path.read_bytes()[:33])
            with self.assertRaises(Exception):
                validate_record(rec, root, a['id'], 8, 8)


if __name__ == '__main__':
    unittest.main()
