import unittest

from arp.render_gpu_gate import GpuUtilizationGate, StepSchedule

A, B = '0000:03:00.0', '0000:07:00.0'


def fed(gate, bdf, start, end, value, step=.5):
    t = start
    while t <= end + 1e-9:
        gate.add(bdf, t, value)
        t += step


class GpuUtilizationGateTests(unittest.TestCase):
    def test_threshold_is_inclusive(self):
        for value, allowed in ((90., True), (90.1, False), (40., True), (100., False)):
            with self.subTest(value=value):
                g = GpuUtilizationGate(90., 10.)
                g.membership_changed(A, 0.)
                fed(g, A, .5, 10., value)
                self.assertEqual(g.observation(A, 10.)['allowed'], allowed)

    def test_mean_over_trailing_window(self):
        g = GpuUtilizationGate(90., 10.)
        g.membership_changed(A, 0.)
        fed(g, A, .5, 10., 100.)
        fed(g, A, 10.5, 20., 80.)
        o = g.observation(A, 20.)
        self.assertAlmostEqual(o['average_percent'], 80.)   # only the last 10 s count
        self.assertTrue(o['allowed'])
        g.add(A, 20.5, 100.)
        self.assertGreater(g.observation(A, 20.5)['average_percent'], 80.)

    def test_settles_for_a_full_window_after_a_worker_change(self):
        g = GpuUtilizationGate(90., 10.)
        g.membership_changed(A, 0.)
        fed(g, A, .5, 10., 50.)
        self.assertTrue(g.observation(A, 10.)['allowed'])
        g.membership_changed(A, 10.)                        # e.g. a new worker warmed
        fed(g, A, 10.5, 19.5, 50.)
        o = g.observation(A, 19.5)
        self.assertFalse(o['allowed'])
        self.assertEqual(o['reason'], 'settling after worker change')
        g.add(A, 20., 50.)
        self.assertTrue(g.observation(A, 20.)['allowed'])

    def test_samples_before_the_change_never_count(self):
        g = GpuUtilizationGate(90., 10.)
        g.membership_changed(A, 0.)
        fed(g, A, .5, 10., 20.)
        g.membership_changed(A, 10.)
        fed(g, A, 10.5, 20., 95.)
        self.assertAlmostEqual(g.observation(A, 20.)['average_percent'], 95.)
        self.assertFalse(g.observation(A, 20.)['allowed'])

    def test_a_change_on_one_gpu_does_not_reset_another(self):
        g = GpuUtilizationGate(90., 10.)
        for bdf in (A, B):
            g.membership_changed(bdf, 0.)
            fed(g, bdf, .5, 10., 50.)
        g.membership_changed(A, 10.)
        self.assertFalse(g.observation(A, 10.)['allowed'])
        self.assertTrue(g.observation(B, 10.)['allowed'])

    def test_fails_closed_on_missing_stale_or_invalid_telemetry(self):
        g = GpuUtilizationGate(90., 10., max_age=6.)
        self.assertEqual(g.observation(A, 5.)['reason'], 'stale or missing telemetry')
        g.membership_changed(A, 0.)
        fed(g, A, .5, 10., 50.)
        self.assertFalse(g.observation(A, 16.5)['allowed'])  # newest sample 6.5 s old
        for bad in (None, float('nan'), -1., 101., True, '50'):
            with self.subTest(bad=bad):
                g2 = GpuUtilizationGate(90., 10.)
                g2.membership_changed(A, 0.)
                fed(g2, A, .5, 9.5, 50.)
                g2.add(A, 10., bad)
                self.assertFalse(g2.observation(A, 10.)['fresh'])
        g.invalidate(A)
        self.assertFalse(g.observation(A, 10.)['allowed'])

    def test_needs_minimum_samples(self):
        g = GpuUtilizationGate(90., 10., min_samples=3)
        g.membership_changed(A, 0.)
        g.add(A, 9., 10.)
        g.add(A, 10., 10.)
        self.assertFalse(g.observation(A, 10.)['settled'])
        g.add(A, 10.5, 10.)
        self.assertTrue(g.observation(A, 10.5)['allowed'])

    def test_blocked_episodes_are_counted_per_transition(self):
        g = GpuUtilizationGate(90., 10.)
        g.membership_changed(A, 0.)
        fed(g, A, .5, 10., 95.)
        for t in (10., 10.1, 10.2):
            self.assertFalse(g.allows(A, t))
        self.assertEqual(g.blocked_episodes, {A: 1})

    def test_invalid_configuration(self):
        for kwargs in (dict(threshold=0), dict(threshold=101), dict(window=0), dict(max_age=0),
                       dict(min_samples=0), dict(window=float('inf'))):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                GpuUtilizationGate(**kwargs)


class StepScheduleTests(unittest.TestCase):
    def test_waits_the_interval_after_each_change_per_gpu(self):
        s = StepSchedule(60)
        self.assertFalse(s.allows(A, 1000.))           # no change seen yet
        s.membership_changed(A, 10.)
        s.membership_changed(B, 40.)
        self.assertFalse(s.allows(A, 69.9))
        self.assertTrue(s.allows(A, 70.))
        self.assertFalse(s.allows(B, 70.))
        s.membership_changed(A, 75.)                   # next worker warmed
        self.assertFalse(s.allows(A, 134.))
        self.assertTrue(s.allows(A, 135.))

    def test_invalid(self):
        for v in (0, -1, float('nan'), float('inf')):
            with self.subTest(v=v), self.assertRaises(ValueError):
                StepSchedule(v)


if __name__ == '__main__':
    unittest.main()
