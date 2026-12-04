import concurrent.futures
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from arp.render_pool import Ledger
from arp.render_pool_host import RecordCollector


class ManualExecutor:
    """Futures that finish only when the test says so."""
    def __init__(self):
        self.calls = []

    def submit(self, fn, *args):
        future = concurrent.futures.Future()
        self.calls.append((future, fn, args))
        return future

    def run(self, index=None):
        for future, fn, args in (self.calls if index is None else [self.calls[index]]):
            if future.done():
                continue
            try:
                future.set_result(fn(*args))
            except Exception as exc:
                future.set_exception(exc)

    def shutdown(self, wait=True):
        pass


class CollectorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.ledger = Ledger(range(1, 9))
        self.ledger.rates['k'] = 10.
        self.notes, self.stops = [], []
        self.worker = SimpleNamespace(key='k', name='w0', directory=self.dir, lease_token=1, completed=0,
                                      device=SimpleNamespace(backend='hip', bdf='0000:03:00.0'),
                                      request_stop=self.stops.append)
        self.executor = ManualExecutor()
        self.collector = RecordCollector(self.ledger, 'id', SimpleNamespace(width=8, height=8),
                                         lambda *v: self.notes.append(v), executor=self.executor)
        self.batch, threads = self.ledger.claim('k', 6, 1, cap=4)
        self.threads = threads

    def record(self, frame, **over):
        rec = dict(frame_id=frame, worker='w0', sha256='x', path=str(self.dir/('frame_%05d.png' % frame)),
                   backend='HIP', device='hip', bdf='0000:03:00.0', token=1, threads=self.threads, identity='id')
        rec.update(over)
        (self.dir/('record-%05d.json' % frame)).write_text(json.dumps(rec))

    def test_verification_runs_off_the_loop_and_commits_when_done(self):
        self.record(self.batch[0])
        with patch('arp.render_pool_host.validate_record', side_effect=lambda r, *a: dict(r, decode_ok=True)):
            self.assertEqual(self.collector.collect(self.worker), [])      # submitted, not finished
            self.assertEqual(len(self.executor.calls), 1)
            self.assertEqual(self.collector.collect(self.worker), [])      # not resubmitted
            self.assertEqual(len(self.executor.calls), 1)
            self.executor.run()
            self.assertEqual(self.collector.collect(self.worker), [self.batch[0]])
        self.assertIn(self.batch[0], self.ledger.done)
        self.assertEqual(self.worker.completed, 1)

    def test_wait_blocks_until_verifications_finish(self):
        self.record(self.batch[0])
        def verify(r, *a):
            return dict(r, decode_ok=True)
        with patch('arp.render_pool_host.validate_record', side_effect=verify):
            real = RecordCollector(self.ledger, 'id', SimpleNamespace(width=8, height=8), lambda *v: None, threads=2)
            try:
                self.assertEqual(real.collect(self.worker, wait=True), [self.batch[0]])
            finally:
                real.close()

    def test_result_for_a_released_or_reassigned_lease_is_discarded(self):
        self.record(self.batch[0])
        with patch('arp.render_pool_host.validate_record', side_effect=lambda r, *a: dict(r, decode_ok=True)):
            self.collector.collect(self.worker)
            self.ledger.release('k')                                        # e.g. worker stopped
            self.worker.lease_token = 2
            self.executor.run()
            self.assertEqual(self.collector.collect(self.worker), [])
        self.assertNotIn(self.batch[0], self.ledger.done)
        self.assertIn(self.batch[0], self.ledger.pending)

    def test_failed_verification_stops_the_worker(self):
        self.record(self.batch[0])
        with patch('arp.render_pool_host.validate_record', side_effect=ValueError('bad png')):
            self.collector.collect(self.worker)
            self.executor.run()
            self.assertEqual(self.collector.collect(self.worker), [])
        self.assertEqual(self.stops, ['invalid frame'])
        self.assertEqual(self.notes[0][0], 'INVALID_FRAME')

    def test_mismatched_record_is_rejected_before_verification(self):
        self.record(self.batch[0], token=99)
        self.collector.collect(self.worker)
        self.assertEqual(self.executor.calls, [])
        self.assertEqual(self.stops, ['invalid frame'])


if __name__ == '__main__':
    unittest.main()
