import tempfile
import unittest
from pathlib import Path
from arp.render_elastic import WorkerAdmission, SlotState, parse_layout, hip_free_bytes

A, B = '0000:03:00.0', '0000:07:00.0'
LAYOUT = {A: 3, B: 2}
A1, A2, A3, B1, B2 = [f'{b}#{i}' for b, n in LAYOUT.items() for i in range(1, n+1)]
WARM = SlotState(True, True)
STARTING = SlotState(False, False)
DRAIN = SlotState(True, False, True)


class AdmissionTests(unittest.TestCase):
    def controller(self):
        return WorkerAdmission({A: 3, B: 2}, 3500, 2000, {A: 512, B: 512}, up=10.)

    def test_layout(self):
        self.assertEqual(parse_layout(f'{B}=2,{A}=3'), LAYOUT)
        self.assertEqual(parse_layout(f'{A}=7,{B}=auto'), {A: 7, B: None})
        # Device eligibility is independently enforced by configured_admission.
        for raw in ('', 'invalid=1', f'{A}=1,{A}=2', f'{A}=0', f'{A}=-1', f'{A}=AUTO'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_layout(raw)

    def test_backend_calibration_groups_and_vendor_floor(self):
        n = '0000:04:00.0'
        layout = {A: 3, B: 3, n: 3}
        floor = {A: 512000000, B: 512000000, n: 536870912}
        groups = {A: 'hip-equivalent', B: 'hip-equivalent', n: 'optix'}
        c = WorkerAdmission(layout, 0, 512000000, floor,
                            calibration_groups=groups)
        self.assertEqual(c.launch_floor(n), 536870912)
        self.assertFalse(c.can_start(n, 536870912))
        self.assertTrue(c.can_start(n, 536870913))
        c.observe_peak(A, 1000000000)
        self.assertEqual(c.required_bytes(B), 1000000000)
        self.assertEqual(c.required_bytes(n), 0)
        c.observe_peak(n, 2000000001)
        self.assertEqual(c.required_bytes(n), 2000000001)
        self.assertEqual(c.launch_floor(n), 2536870913)
        self.assertEqual(c.required_bytes(A), 1000000000)
        c.observe_peak(n, 1)
        self.assertEqual(c.required_bytes(n), 2000000001)
        with self.assertRaises(ValueError):
            WorkerAdmission(layout, 0, 512000000, floor,
                            calibration_groups={A: 'hip'})

    def test_default_five_second_scale_up_after_warmup(self):
        c = WorkerAdmission(LAYOUT, 3500, 512, {A: 512, B: 512})
        self.assertEqual(c.up, 5.)
        free = {A: 9000, B: 8000}
        self.assertIsNone(c.decide(0, free, free, {}, 120).start)
        self.assertIsNone(c.decide(4.99, free, free, {}, 120).start)
        self.assertEqual(c.decide(5, free, free, {}, 120).start, A1)
        # Per GPU: B's headroom has been stable since 0, so it does not wait for A1.
        self.assertEqual(c.decide(6, free, free, {A1: STARTING}, 119).start, B1)
        self.assertIsNone(c.decide(7, free, free, {A1: STARTING, B1: STARTING}, 118).start)
        free[A] = 5500
        # A's dwell restarts once its starting worker has warmed (it was blocked meanwhile).
        self.assertIsNone(c.decide(8, free, free, {A1: WARM, B1: STARTING}, 118).start)
        self.assertIsNone(c.decide(12.99, free, free, {A1: WARM, B1: STARTING}, 118).start)
        self.assertEqual(c.decide(13, free, free, {A1: WARM, B1: STARTING}, 118).start, '0000:03:00.0#2')

    def test_exact_layout_starts_in_parallel_across_gpus(self):
        c = WorkerAdmission({A: 2, B: 1}, 3500, 512, {A: 512, B: 512}, required=True)
        free = {A: 9000, B: 8000}
        self.assertIsNone(c.decide(0, free, free, {}, 120).start)
        self.assertEqual(c.decide(5, free, free, {}, 120).start, A1)
        # B does not wait for A1's first frame; A's second slot does.
        self.assertEqual(c.decide(6, free, free, {A1: STARTING}, 119).start, B1)
        self.assertIsNone(c.decide(7, free, free, {A1: STARTING, B1: STARTING}, 118).start)

    def test_serial_warmup_and_fresh_headroom(self):
        c = self.controller()
        free = {A: 9000, B: 8000}
        self.assertIsNone(c.decide(0, free, free, {}, 120).start)
        self.assertIsNone(c.decide(5, free, free, {}, 120).start)
        self.assertEqual(c.decide(10, free, free, {}, 120).start, A1)
        self.assertIsNone(c.decide(30, free, free, {A1: STARTING}, 119).start)
        # Existing A1 residency is already included; B starts next, not A2.
        self.assertIsNone(c.decide(31, {A: 5500, B: 8000}, free, {A1: WARM}, 119).start)
        self.assertIsNone(c.decide(36, {A: 5500, B: 8000}, free, {A1: WARM}, 119).start)
        self.assertEqual(c.decide(41, {A: 5500, B: 8000}, free, {A1: WARM}, 119).start, B1)
        self.assertIsNone(c.decide(60, free, free, {A1: WARM, B1: STARTING}, 118).start)
        self.assertIsNone(c.decide(61, {A: 5500, B: 4500}, free, {A1: WARM, B1: WARM}, 118).start)
        self.assertIsNone(c.decide(66, {A: 5500, B: 4500}, free, {A1: WARM, B1: WARM}, 118).start)
        self.assertEqual(c.decide(71, {A: 5500, B: 4500}, free, {A1: WARM, B1: WARM}, 118).start, A2)


    def test_pressure_hysteresis_and_cooldown(self):
        c = self.controller()
        free = {A: 1500, B: 4000}
        live = {A1: SlotState(True, False), A2: WARM, B1: WARM}
        self.assertEqual(c.decide(0, free, free, live, 80).retire, ())
        self.assertEqual(c.decide(3, free, free, live, 80).retire, (A2,))
        self.assertEqual(c.decide(7, free, free, {**live, A2: DRAIN}, 80).retire, ())
        high = {A: 9000, B: 4000}
        live.pop(A2)
        c.released(A2, 8)
        self.assertIsNone(c.decide(20, high, high, live, 80).start)
        self.assertIsNone(c.decide(38, high, high, live, 80).start)
        self.assertIsNone(c.decide(43, high, high, live, 80).start)
        self.assertEqual(c.decide(48, high, high, live, 80).start, A2)

    def test_critical_and_unknown(self):
        c = self.controller()
        live = {A1: WARM, A2: DRAIN, B1: WARM}
        self.assertEqual(c.decide(0, {A: 511, B: 9000}, {B}, live, 80).interrupt, (A1, A2))
        # A transient telemetry gap blocks launches but keeps running workers.
        d = c.decide(1, {A: None, B: 9000}, {B}, live, 80)
        self.assertEqual((d.stop, d.interrupt, d.start), (None, (), None))
        self.assertIsNone(c.decide(10.9, {A: None, B: 9000}, {B}, live, 80).stop)
        # Sustained beyond the grace: interrupt every owned worker and stop.
        d = c.decide(11, {A: None, B: 9000}, {B}, live, 80)
        self.assertIsNotNone(d.stop)
        self.assertEqual(set(d.interrupt), set(live))
        # Eligibility loss with readable memory follows the same grace.
        d = c.decide(12, {A: 9000, B: 9000}, {B}, live, 80)
        self.assertEqual((d.stop, d.interrupt, d.start), (None, (), None))
        self.assertIsNotNone(c.decide(22, {A: 9000, B: 9000}, {B}, live, 80).stop)

    def test_recovered_telemetry_resets_the_grace(self):
        c = self.controller()
        live = {A1: WARM, B1: WARM}
        self.assertIsNone(c.decide(0, {A: None, B: 9000}, {B}, live, 80).stop)
        self.assertIsNone(c.decide(9, {A: 9000, B: 9000}, {A, B}, live, 80).stop)
        self.assertIsNone(c.decide(10, {A: None, B: 9000}, {B}, live, 80).stop)
        self.assertIsNone(c.decide(19, {A: None, B: 9000}, {B}, live, 80).stop)
        self.assertIsNotNone(c.decide(20, {A: None, B: 9000}, {B}, live, 80).stop)

    def test_no_tail_churn_and_no_capacity(self):
        c = self.controller()
        high = {A: 9000, B: 9000}
        self.assertIsNone(c.decide(0, high, high, {A1: WARM}, 2).start)
        self.assertIsNone(c.decide(50, high, high, {A1: WARM}, 2).start)
        self.assertIsNotNone(c.decide(51, {A: 5499, B: 5499}, high, {}, 10).stop)
        self.assertTrue(c.can_start(A, 5500))
        self.assertFalse(c.can_start(A, 5499))
        self.assertFalse(c.can_start(A, True))

    def test_first_frame_capacity_and_sampling_gap(self):
        free = {A: 5499, B: 9000}
        live = {A1: SlotState(False, True)}
        c = self.controller()
        self.assertEqual(c.decide(0, free, free, live, 80).retire, (A1,))
        c = self.controller()
        high = {A: 9000, B: 9000}
        self.assertIsNone(c.decide(0, high, high, {}, 80).start)
        self.assertIsNone(c.decide(60, high, high, {}, 80).start)


    def test_512_mb_reserve_admits_five_workers_at_observed_headroom(self):
        c = WorkerAdmission({A: 3, B: 2}, 3500000000, 512000000,
                            {A: 512000000, B: 512000000}, up=0, required=True)
        free = {A: 12027428864, B: 8049909760}
        live = {}
        for expected in (A1, B1, A2, B2, A3):
            d = c.decide(len(live), free, {A, B}, live, 120)
            self.assertIsNone(d.stop)
            self.assertEqual(d.start, expected)
            live[expected] = WARM
            free[c.slot_device(expected)] -= 3440000000
        self.assertTrue(all(v >= 512000000 for v in free.values()))
        self.assertTrue(c.dispatch_allowed(A1, live))
        self.assertTrue(c.can_start(A, 4012000000))
        self.assertFalse(c.can_start(A, 4011999999))

    def test_below_half_the_reserve_is_immediately_critical(self):
        c = WorkerAdmission({A: 3, B: 2}, 3500000000, 512000000,
                            {A: 512000000, B: 512000000})
        live = {A1: WARM, B1: WARM}
        d = c.decide(0, {A: 511999999, B: 9000000000}, {A, B}, live, 80)
        self.assertFalse(d.interrupt)          # below the reserve: gentle retirement only
        d = c.decide(1, {A: 256000000, B: 9000000000}, {B}, live, 80)
        self.assertFalse(d.interrupt)
        d = c.decide(2, {A: 255999999, B: 9000000000}, {B}, live, 80)
        self.assertEqual(d.interrupt, (A1,))
        self.assertIsNone(d.stop)

    def test_unlimited_elastic_uses_live_vram_not_old_worker_caps(self):
        c = WorkerAdmission({A: None, B: None}, 3500, 512,
                            {A: 512, B: 512}, up=0)
        free = {A: 30000, B: 18000}
        live = {}
        while True:
            d = c.decide(len(live), free, {A, B}, live, 200)
            self.assertIsNone(d.stop)
            if d.start is None:
                break
            self.assertNotIn(d.start, live)
            b = c.slot_device(d.start)
            self.assertGreaterEqual(free[b], 4012)
            free[b] -= 3500
            live[d.start] = WARM
        self.assertEqual(sum(k.startswith(A+'#') for k in live), 8)
        self.assertEqual(sum(k.startswith(B+'#') for k in live), 4)
        self.assertIsNone(c.total_limit)
        self.assertFalse(c.full_layout_warmed(live))
        self.assertIsNone(c.decide(20, free, {A, B}, live, 1).start)
        free[B] += 3500
        self.assertEqual(c.decide(21, free, {A, B}, live, 200).start, f'{B}#5')

    def test_optional_ceiling_and_invalid_exact_auto(self):
        c = WorkerAdmission({A: 1, B: None}, 3500, 512,
                            {A: 512, B: 512}, up=0)
        live = {A1: WARM, B1: WARM, B2: WARM}
        self.assertEqual(c.decide(0, {A: 30000, B: 30000}, {A, B}, live, 80).start, f'{B}#3')
        with self.assertRaises(ValueError):
            c.slot_device(A2)
        with self.assertRaises(ValueError):
            WorkerAdmission({A: None}, 3500, 512, {A: 512}, required=True)
        # Required counts above the old limits remain exact.
        c = WorkerAdmission({A: 4, B: 3}, 3500, 512,
                            {A: 512, B: 512}, required=True)
        self.assertEqual(c.total_limit, 7)
        self.assertEqual(c.slot_device(f'{A}#4'), A)

    def test_scene_specific_estimate_and_capacity_backoff(self):
        for peak in (700, 3440, 9000):
            c = WorkerAdmission({A: None, B: None}, 0, 512,
                                {A: 512, B: 512}, up=0, cooldown=30)
            self.assertEqual(c.required_bytes(A), 0)
            self.assertIsNone(c.decide(0, {A: 12000, B: 8000}, {A, B}, {}, 80,
                                       scale_ready=False).start)
            self.assertEqual(c.decide(1, {A: 12000, B: 8000}, {A, B}, {}, 80).start, A1)
            c.observe_peak(A, peak)
            self.assertGreaterEqual(c.required_bytes(A), peak)
            self.assertEqual(c.required_bytes(A), c.required_bytes(B))
            c.refused(A2, 2, 12000)
            self.assertFalse(c.can_start(A, 30000))
            c.confirm_release(A)
            self.assertFalse(c.can_start(A, 12511))
            self.assertTrue(c.can_start(A, 12512))
            c.observe_peak(A, peak//2)
            self.assertGreaterEqual(c.required_bytes(A), peak)
        with self.assertRaises(ValueError):
            WorkerAdmission({A: 1}, -1, 512, {A: 512})

    def test_sysfs_exact_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); dev = root / A; dev.mkdir()
            for name, val in [('vendor', '0x1002'), ('mem_info_vram_total', '32000000000'), ('mem_info_vram_used', '23000000000')]:
                (dev / name).write_text(val)
            self.assertEqual(hip_free_bytes(A, root), 9000000000)
            (dev / 'mem_info_vram_used').write_text('33000000000')
            self.assertIsNone(hip_free_bytes(A, root))
            self.assertIsNone(hip_free_bytes(B, root))


if __name__ == '__main__':
    unittest.main()
