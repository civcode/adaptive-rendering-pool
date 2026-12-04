import random
import unittest
from pathlib import Path

from arp.render_pool import Ledger
from arp.render_pool_host import loop_timing_summary


def reference_pending(ledger):
    leased = set().union(*ledger.leases.values()) if ledger.leases else set()
    return sorted(ledger.frames - ledger.done.keys() - leased - ledger.exhausted)


class IncrementalLedgerTests(unittest.TestCase):
    def test_matches_the_reference_under_random_operations(self):
        rng = random.Random(7)
        ledger = Ledger(range(1, 401), completed={5: dict(frame_id=5)}, retries=1)
        workers = ['a', 'b', 'c', 'd']
        for _ in range(3000):
            w = rng.choice(workers)
            if w not in ledger.leases:
                batch, _ = ledger.claim(w, 6, len(workers), cap=4)
                if batch:
                    self.assertEqual(batch, sorted(batch))
            elif ledger.leases[w] and rng.random() < .7:
                frame = rng.choice(sorted(ledger.leases[w]))
                ledger.complete(w, dict(frame_id=frame, seconds=.5))
            else:
                ledger.release(w, failed=rng.random() < .3)
            self.assertEqual(ledger.pending, reference_pending(ledger))
            self.assertEqual(ledger.pending_count, len(reference_pending(ledger)))
        self.assertTrue(ledger.done)

    def test_claims_take_the_lowest_open_frames_and_released_frames_come_back(self):
        ledger = Ledger(range(1, 11))
        ledger.rates.update(a=10., b=10.)                # known rates allow full batches
        self.assertEqual(ledger.claim('a', 6, 1, cap=3)[0], [1, 2, 3])
        self.assertEqual(ledger.claim('b', 6, 1, cap=3)[0], [4, 5, 6])
        ledger.complete('a', dict(frame_id=1, seconds=1))
        self.assertEqual(ledger.release('a'), [2, 3])
        self.assertEqual(ledger.pending, [2, 3, 7, 8, 9, 10])
        self.assertEqual(ledger.claim('a', 6, 2, cap=2)[0], [2, 3])

    def test_exhausted_and_done_frames_are_never_reopened(self):
        ledger = Ledger([1, 2, 3, 4], retries=0)
        ledger.rates['a'] = 10.
        self.assertEqual(ledger.claim('a', 6, 1, cap=2)[0], [1, 2])
        ledger.complete('a', dict(frame_id=1, seconds=1))
        ledger.release('a', failed=True)               # frame 2 exceeds zero retries
        self.assertEqual(ledger.exhausted, {2})
        self.assertEqual((ledger.pending, ledger.pending_count), ([3, 4], 2))


class LoopTimingSummaryTests(unittest.TestCase):
    def test_thirds_show_growing_work(self):
        rows = [(s, 10, 1. + s / 10, 5. + s) for s in range(30)]
        summary = loop_timing_summary(rows, Path('/nonexistent'))
        self.assertIsNone(summary['path'])
        thirds = summary['thirds']
        self.assertEqual(len(thirds), 3)
        self.assertLess(thirds[0]['busy_mean_ms'], thirds[2]['busy_mean_ms'])
        self.assertEqual(summary['overall']['iterations'], 300)
        self.assertEqual(summary['overall']['busy_max_ms'], 34.)

    def test_empty(self):
        self.assertEqual(loop_timing_summary([], Path('/nonexistent')), dict(path=None))


if __name__ == '__main__':
    unittest.main()
