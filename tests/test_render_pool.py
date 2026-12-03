import tempfile
import unittest
from pathlib import Path
from arp.render_pool import Ledger, fingerprint, validate_record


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
