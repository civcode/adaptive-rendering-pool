"""ARP lifecycle validation: worker-side capacity protocol, calibration, recovery, fail-closed paths.

Simulated supervisor/worker integration only (tests/arp_sim.py). Nothing here touches a GPU,
Blender, or live inference memory; the worker protocol is reproduced from scripts/render_worker.py.
"""
import unittest

from showcase.render_capacity import capacity_refusal, is_hip_oom
from showcase.render_elastic import WorkerAdmission
from showcase import render_scheduler as rs

try:                                    # works for `unittest discover -s tests` and for `tests.` imports
    from tests.arp_sim import A, B, AUTO, FLOOR, Harness, Sampler, Safety, admission, opts, DEVICES
except ImportError:
    from arp_sim import A, B, AUTO, FLOOR, Harness, Sampler, Safety, admission, opts, DEVICES


def one_refusal(target_bdf, kind, frame=None, at=2):
    """Return a knob factory refusing one simulated worker on `target_bdf`."""
    seen = {}

    def knob(key, index):
        bdf = key.rpartition('#')[0]
        if bdf == target_bdf:
            seen[bdf] = seen.get(bdf, 0) + 1
            if seen[bdf] == at:
                return kind, frame
        return None, None
    return knob


class RefusalRecoveryTests(unittest.TestCase):
    def setUp(self):
        from pathlib import Path
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.h = Harness(Path(tmp.name))

    def base_free(self, base=18_000_000_000, growth=None):
        def free(bdf):
            grown = (growth or {}).get(bdf, 0)
            return base + grown - self.h.resident_bytes(bdf)
        return free

    def test_launch_capacity_refusal_recovers_and_completes(self):
        o = opts()
        self.h.knob = one_refusal(B, 'launch-preflight')
        ledger, s = self.h.run(o, self.base_free(), n=120)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 120)
        self.assertFalse(ledger.exhausted)
        self.assertFalse(ledger.failures)
        self.assertEqual(s['worker_admission']['capacity_refusals'], 1)
        refusals = self.h.events(s, 'capacity-refusal')
        self.assertEqual(len(refusals), 1)
        self.assertEqual(refusals[0]['detail']['kind'], 'launch-preflight')
        self.assertEqual(refusals[0]['detail']['token'], 0)     # authored before any lease
        self.assertTrue(refusals[0]['free_after_exit_bytes'] >= o.worker_vram_reserve_bytes)
        exit_row = [e for e in self.h.events(s, 'exit') if e['worker'] == refusals[0]['worker']][0]
        self.assertEqual((exit_row['reason'], exit_row['returncode']), ('capacity refusal', 1))
        # Healthy sessions keep rendering; only the refusing process ended early.
        exits = self.h.events(s, 'exit')
        self.assertEqual(len({e['worker'] for e in exits if e['reason'] == 'capacity refusal'}), 1)
        self.assertTrue(all(e['reason'] == 'shutdown' for e in exits if e['reason'] != 'capacity refusal'))
        self.assertEqual(len({f for _, f in self.h.rendered}), len(self.h.rendered))   # no duplicate frame
        self.assertTrue(all(w.process.returncode is not None for w in self.h.spawned))
        self.assertEqual(s['worker_admission']['unconfirmed_releases'], [])
        self.assertTrue(all(v == 0 for v in s['worker_restarts'].values()))  # no restart accounting
        records = list(ledger.done.values())
        self.assertEqual(len(ledger.done), 120)
        self.assertTrue(all(int(r['frame_id']) in ledger.frames for r in records))
        self.assertTrue(all(r['bdf'] in (A, B) and r['device'] == 'hip' for r in records))

    def test_hip_oom_during_first_rendered_frame_is_recoverable(self):
        o = opts()
        self.h.knob = one_refusal(A, 'hip-oom', frame=1)
        ledger, s = self.h.run(o, self.base_free(), n=120)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 120)
        self.assertFalse(ledger.exhausted)
        self.assertFalse(ledger.failures)
        refusal = self.h.events(s, 'capacity-refusal')[0]
        self.assertEqual(refusal['detail']['kind'], 'hip-oom')
        self.assertIn('hipErrorOutOfMemory', refusal['detail']['detail'])
        exit_row = [e for e in self.h.events(s, 'exit') if e['worker'] == refusal['worker']][0]
        self.assertEqual((exit_row['reason'], exit_row['returncode']), ('capacity refusal', 0))
        # The unfinished lease is requeued without charging a frame retry.
        self.assertEqual(ledger.failures, {})
        self.assertEqual(len({f for _, f in self.h.rendered}), len(self.h.rendered))

    def test_hip_oom_after_published_frames_keeps_validated_output(self):
        o = opts(batch_frames=3)
        self.h.knob = one_refusal(A, 'hip-oom', frame=2)
        ledger, s = self.h.run(o, self.base_free(), n=120)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 120)
        self.assertFalse(ledger.exhausted)
        slot = self.h.events(s, 'capacity-refusal')[0]['slot']
        published = [f for k, f in self.h.rendered if k == slot]
        self.assertEqual(len(published), 1)                     # first frame of the batch survived
        self.assertEqual(len({f for _, f in self.h.rendered}), len(self.h.rendered))
        self.assertEqual(len(ledger.exhausted), 0)

    def test_batch_preflight_refusal_recovers(self):
        o = opts()
        self.h.knob = one_refusal(B, 'batch-preflight')
        ledger, s = self.h.run(o, self.base_free(), n=120)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 120)
        refusal = self.h.events(s, 'capacity-refusal')[0]
        self.assertEqual(refusal['detail']['kind'], 'batch-preflight')
        self.assertGreaterEqual(refusal['detail']['token'], 1)  # the lease token it was acting on
        self.assertFalse(ledger.failures)
        self.assertEqual(len({f for _, f in self.h.rendered}), len(self.h.rendered))

    def test_unclassified_worker_error_stops_and_is_not_a_capacity_refusal(self):
        o = opts()
        self.h.knob = one_refusal(A, 'unknown-error')
        ledger, s = self.h.run(o, self.base_free(), n=120)
        self.assertIn('exited before pool completion', s['stop'])
        self.assertEqual(s['worker_admission']['capacity_refusals'], 0)
        self.assertLess(len(ledger.done), 120)

    def test_arbitrary_error_text_is_not_recoverable_capacity(self):
        for text in ('render not finished', 'HIP illegal address', 'std::bad_alloc',
                     'HIP error: Out of memory; GPU reset', 'out of memory', ''):
            self.assertFalse(is_hip_oom(RuntimeError(text)), text)
        for text in ('hipErrorOutOfMemory', 'HIP error: Out of memory'):
            self.assertTrue(is_hip_oom(RuntimeError(text)), text)
        owned = dict(worker='w', pid=7, bdf=A, identity='i', token=2)
        reading = dict(bdf=A, unit='MB', free=100, minimum_requested=512, passes=False)
        good = dict(owned, kind='batch-preflight', detail=reading)
        self.assertTrue(capacity_refusal(good, **owned, returncode=0))
        bad = {
            'unclassified text': dict(owned, kind='hip-oom', detail='render not finished'),
            'segfault exit': good,
            'wrong worker': dict(good, worker='other'),
            'wrong pid': dict(good, pid=8),
            'foreign bdf': dict(good, bdf=B),
            'wrong identity': dict(good, identity='other'),
            'stale lease token': dict(good, token=1),
            'unknown kind': dict(good, kind='gpu-said-maybe'),
            'reading passed': dict(good, detail=dict(reading, passes=True)),
            'reading not below request': dict(good, detail=dict(reading, free=512)),
            'unknown unit': dict(good, detail=dict(reading, unit='GiB')),
            'foreign reading bdf': dict(good, detail=dict(reading, bdf=B)),
            'no detail': dict(good, detail=None),
        }
        for reason, row in bad.items():
            code = -11 if reason == 'segfault exit' else 0
            self.assertFalse(capacity_refusal(row, **owned, returncode=code), reason)

    def test_no_retry_at_unchanged_headroom(self):
        o = opts()
        self.h.knob = one_refusal(B, 'launch-preflight')
        ledger, s = self.h.run(o, self.base_free(), n=120)
        self.assertIsNone(s['stop'])
        # One healthy worker plus the refused attempt, and no further attempt while
        # sampled headroom is unchanged.
        self.assertEqual(len(self.h.workers_by_bdf(B)), 2)
        refusal = self.h.events(s, 'capacity-refusal')[0]
        backoff = s['worker_admission']['retry_after_free_bytes']
        # Retry requires one full reserve above the headroom measured at the failure.
        self.assertEqual(backoff[B], refusal['free_after_exit_bytes'] + FLOOR)
        self.assertTrue(self.h.workers_by_bdf(A))               # the other GPU keeps working
        self.assertEqual(len(ledger.done), 120)

    def test_readmission_requires_release_confirmation_and_increased_headroom(self):
        o = opts()
        self.h.knob = one_refusal(B, 'launch-preflight')
        blocked = {'value': True}

        def probe():
            snapshot = self.h.processes()
            if blocked['value']:
                # Simulate the refused PID still appearing in a vendor process sample.
                for w in self.h.spawned:
                    if w.process.returncode is not None and w.device.bdf == B:
                        snapshot[B][w.process.pid] = 0
            return snapshot

        def free(bdf):
            grown = 4_000_000_000 if bdf == B and not blocked['value'] else 0
            return 18_000_000_000 + grown - self.h.resident_bytes(bdf)

        def detect(_):
            if len(self.h.spawned) >= 4:
                blocked['value'] = False      # release becomes verifiable
            return self.h.engine()

        ledger, s = self.h.run(o, free, n=120, process_probe=probe, detect=detect)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 120)
        # B: healthy worker, refused attempt, then a re-admitted worker in the freed slot.
        slots = [e['slot'] for e in self.h.events(s, 'spawn') if e['bdf'] == B]
        self.assertGreaterEqual(len(slots), 3)
        self.assertEqual(len(self.h.workers_by_bdf(B)), len(slots))
        self.assertEqual(slots[1], slots[2])                    # freed slot number is reused
        self.assertEqual(len(set(slots[:2])), 2)
        self.assertEqual(s['worker_admission']['capacity_refusals'], 1)
        self.assertEqual(s['worker_admission']['unconfirmed_releases'], [])
        self.assertTrue(any(e['action'] == 'capacity-release-confirmed' for e in self.h.events(s)))

    def test_unconfirmed_release_stops_the_trial(self):
        o = opts()
        self.h.knob = one_refusal(B, 'launch-preflight')

        def probe():
            snapshot = self.h.processes()
            for w in self.h.spawned:
                if w.process.returncode is not None and w.device.bdf == B:
                    snapshot[B][w.process.pid] = 0             # PID never disappears
            return snapshot

        ledger, s = self.h.run(o, self.base_free(), n=120, process_probe=probe)
        self.assertIn('capacity-refusal resource release not confirmed', s['stop'])
        self.assertEqual(s['worker_admission']['unconfirmed_releases'], [B])

    def test_multiple_refusals_complete_the_workload(self):
        o = opts()
        state = {'launch': 0, 'oom': 0}

        def knob(key, index):
            bdf = key.rpartition('#')[0]
            if bdf == B and state['launch'] == 0:
                state['launch'] = 1
                return 'launch-preflight', None
            if bdf == A and state['launch'] == 1 and state['oom'] == 0 and len(self.h.spawned) >= 4:
                state['oom'] = 1
                return 'hip-oom', 1
            return None, None
        self.h.knob = knob
        ledger, s = self.h.run(o, self.base_free(), n=120)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 120)
        self.assertEqual(s['worker_admission']['capacity_refusals'], 2)
        self.assertEqual(len(self.h.events(s, 'capacity-refusal')), 2)
        self.assertEqual(len({f for _, f in self.h.rendered}), len(self.h.rendered))
        self.assertFalse(ledger.failures)

    def test_strata_engine_identity_change_does_not_stop_arp(self):
        def detect(_):
            return self.h.engine(900, 902) if len(self.h.spawned) >= 2 else self.h.engine(900, 901)
        ledger, s = self.h.run(opts(), self.base_free(), n=120, detect=detect)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 120)
        self.assertGreaterEqual(len(self.h.spawned), 2)

    def test_absent_strata_arp_is_hip_only(self):
        optix = rs.Device('mock NVIDIA', '0000:04:00.0', 'OPTIX', 'nvidia', 512)
        def probe(policy, state, *args):
            self.assertEqual({d['bdf'] for d in policy['devices']}, {A, B})
            self.assertEqual(state.state, rs.UNKNOWN)
            return dict(DEVICES, **{optix.bdf: (optix, {'free_mib': 30000})}), {}
        ledger, s = self.h.run(opts(threads=6), self.base_free(), n=120,
                               detect=lambda _: rs.Detection(rs.ABSENT), device_probe=probe)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 120)
        self.assertEqual({r['state'] for r in s['strata_history']}, {rs.ABSENT})
        self.assertEqual({w.device.bdf for w in self.h.spawned}, {A, B})

    def test_strata_state_transition_does_not_stop_arp(self):
        def detect(_):
            return rs.Detection(rs.UNKNOWN) if self.h.spawned else rs.Detection(rs.ABSENT)
        ledger, s = self.h.run(opts(), self.base_free(), n=120, detect=detect)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 120)
        self.assertEqual({r['state'] for r in s['strata_history']}, {rs.ABSENT, rs.UNKNOWN})

    def test_unavailable_strata_observer_does_not_stop_arp(self):
        def detect(_):
            raise RuntimeError('optional observer unavailable')
        ledger, s = self.h.run(opts(), self.base_free(), n=120, detect=detect)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 120)
        self.assertEqual({r['state'] for r in s['strata_history']}, {rs.UNKNOWN})

    def test_host_ram_guard_prevents_hip_launch(self):
        o = opts()
        ledger, s = self.h.run(o, self.base_free(), n=120, memory=lambda: 1024)
        self.assertIn('host RAM', s['stop'])
        self.assertFalse(self.h.spawned)

    def test_missing_process_telemetry_prevents_any_elastic_launch(self):
        o = opts()
        ledger, s = self.h.run(o, self.base_free(), n=120, process_probe=lambda: None)
        self.assertIn('per-process AMD telemetry', s['stop'])
        self.assertFalse(self.h.spawned)
        self.assertFalse(ledger.done)

    def test_unmeasured_warmed_worker_blocks_expansion_but_keeps_the_workload(self):
        # Every selected device is readable, but the warmed worker's own PID never appears,
        # so no fresh owned-process observation exists and ARP must not expand.
        o = opts()

        def probe():
            return {bdf: {w.process.pid: 3_000_000_000 for w in self.h.spawned
                          if w.device.bdf == bdf and w.process.returncode is None
                          and not w.process.frames and not w.completed} for bdf in (A, B)}

        ledger, s = self.h.run(o, self.base_free(), n=24, process_probe=probe)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 24)
        self.assertEqual(len(self.h.spawned), 1)                        # no expansion
        self.assertFalse(self.h.events(s, 'memory-estimate'))           # nothing was calibrated
        self.assertEqual(s['worker_admission']['observed_worker_peak_bytes'], {})

    def test_calibration_is_serial_and_learns_larger_peaks(self):
        o = opts()
        state = {'peak_b': 1_200_000_000}

        def probe():
            snapshot = {}
            for bdf in (A, B):
                peak = state['peak_b'] if bdf == B else 3_000_000_000
                snapshot[bdf] = {w.process.pid: peak for w in self.h.spawned
                                 if w.device.bdf == bdf and w.process.returncode is None
                                 and w.process.frames}
            return snapshot

        def grow(_):
            if state['peak_b'] == 1_200_000_000 and len(self.h.spawned) >= 3:
                state['peak_b'] = 5_000_000_000      # a later sample shows a bigger workload demand
            return self.h.engine()

        ledger, s = self.h.run(o, self.base_free(base=24_000_000_000), n=60, process_probe=probe,
                               detect=grow)
        self.assertIsNone(s['stop'])
        self.assertEqual(len(ledger.done), 60)
        learned = s['worker_admission']['observed_worker_peak_bytes']
        self.assertEqual(learned[B], 5_000_000_000)
        required = s['worker_admission']['final_required_worker_bytes']
        self.assertEqual(required[A], (11*5_000_000_000 + 9)//10)
        self.assertEqual(required[B], (11*5_000_000_000 + 9)//10)
        events = self.h.events(s, 'memory-estimate')
        self.assertTrue(events)
        self.assertTrue(any(e['required_bytes'] > e['process_peak_bytes'] for e in events))
        self.assertTrue(all(e['estimated_worker_bytes'] >= 3_300_000_000
                            for e in self.h.events(s, 'spawn')[1:]))
        # Serial first-frame calibration: no second worker before the first validated frame.
        warmed = spawned = 0
        for e in s['worker_admission']['events']:
            if e['action'] == 'spawn':
                self.assertEqual(warmed, spawned if spawned else 0, 'worker started before calibration')
                spawned += 1
            elif e['action'] == 'warm':
                warmed += 1

    def test_no_worker_fits_stops_instead_of_looping(self):
        o = opts(reserve=2_000_000_000)
        ledger, s = self.h.run(o, lambda bdf: 1_000_000_000, n=120)
        self.assertIn('no HIP worker fits', s['stop'])
        self.assertFalse(self.h.spawned)
        self.assertFalse(ledger.done)

    def test_reserve_boundary_and_backoff_are_exact(self):
        c = admission(opts(), estimate=0, reserve=FLOOR)
        c.observe_peak(A, 3_000_000_000)
        self.assertEqual(c.required_bytes(B), 3_300_000_000)     # largest observed demand, both GPUs
        self.assertEqual(c.launch_floor(A), 3_812_000_000)
        self.assertTrue(c.can_warm(A, 3_812_000_000))
        self.assertFalse(c.can_warm(A, 3_811_999_999))
        c.observe_peak(B, 900_000_000)                          # smaller peak never lowers the demand
        self.assertEqual(c.required_bytes(B), 3_300_000_000)
        c.observe_peak(B, 4_000_000_000)                        # a later increase raises it
        self.assertEqual(c.required_bytes(B), 4_400_000_000)
        c.refused(f'{A}#1', now=10., failed_headroom=6_000_000_000)
        self.assertEqual(c.await_release, {A})                  # release not yet verified
        self.assertFalse(c.can_start(A, 12_000_000_000))        # blocked until the PID is gone
        c.confirm_release(A)
        self.assertEqual(c.await_release, set())
        self.assertFalse(c.can_start(A, 6_000_000_000))         # unchanged headroom: no retry
        self.assertFalse(c.can_start(A, 6_511_999_999))
        self.assertTrue(c.can_start(A, 6_512_000_000))          # one reserve above the failure point
        self.assertFalse(c.can_warm(A, 3_811_999_999))          # launch floor still applies

    def test_admission_cadence_override_changes_ramp_without_changing_other_rules(self):
        """The 10 s stable-headroom gate is what paces ARP growth; overriding it is measurable."""
        slow = opts()
        c_slow = admission(slow, up=10., down=3., cooldown=30.)
        ledger_slow, s_slow = self.h.run(slow, self.base_free(), n=24, admission_obj=c_slow)
        self.assertIsNone(s_slow['stop'])
        self.assertEqual(len(ledger_slow.done), 24)
        slow_workers = len(self.h.spawned)

        fast_harness = Harness(self.h.root/'fast')
        fast_harness.knob = lambda key, index: (None, None)
        fast = opts()
        c_fast = admission(fast, up=0., down=3., cooldown=30.)
        ledger_fast, s_fast = fast_harness.run(fast, self.base_free(), n=24, admission_obj=c_fast)
        self.assertIsNone(s_fast['stop'])
        self.assertEqual(len(ledger_fast.done), 24)
        self.assertGreaterEqual(len(fast_harness.spawned), 3)
        self.assertGreater(len(fast_harness.spawned), slow_workers)
        self.assertTrue(fast_harness.events(s_fast, 'warm'))
        self.assertGreater(max(e['seconds'] for e in fast_harness.events(s_fast, 'spawn'))
                           if fast_harness.events(s_fast, 'spawn') else 0, 0)
        # Cadence-only change: mode, layout, reserve, floors and thread grant are identical.
        self.assertEqual((c_slow.layout, c_slow.reserve, c_slow.floors, c_slow.estimate),
                         (c_fast.layout, c_fast.reserve, c_fast.floors, c_fast.estimate))
        self.assertEqual((c_slow.up, c_fast.up), (10., 0.))
        self.assertEqual(s_slow['worker_admission']['capacity_refusals'], 0)
        self.assertEqual(s_fast['worker_admission']['capacity_refusals'], 0)
