"""Marginal-gain estimator on synthetic completion streams (no hardware)."""
import unittest

from arp.render_gain import MarginalGain

A, B = '0000:03:00.0', '0000:04:00.0'


def stream(gain, start, end, rates):
    """Feed evenly spaced completions: rates = {(bdf, worker): frames per second}."""
    events = []
    for (bdf, worker), rate in rates.items():
        t = start + 1 / rate
        while t <= end:
            events.append((t, bdf, worker))
            t += 1 / rate
    for t, bdf, worker in sorted(events):
        gain.completion(t, bdf, worker)


class MarginalGainTests(unittest.TestCase):
    def trial(self, after_rates, before_rates=None, min_gain=.10):
        g = MarginalGain(min_gain=min_gain, window_frames=8)
        g.membership_changed(0.)                      # all baseline workers warm at t=0
        before_rates = before_rates or {(A, 'a1'): 1., (B, 'b1'): 1.}
        stream(g, 0., 20., before_rates)
        self.assertTrue(g.may_add(A, 1, 20.))
        g.start_trial(A, A + '#2', 'a2', 1, 20.)
        self.assertTrue(g.trial_open)
        self.assertFalse(g.may_add(B, 1, 20.))        # no other launch while a trial is open
        stream(g, 20., 60., after_rates)
        return g, g.update(60.)

    def test_extra_worker_that_doubles_throughput_is_kept(self):
        g, v = self.trial({(A, 'a1'): 1., (A, 'a2'): 1., (B, 'b1'): 1.})
        self.assertEqual((v.action, v.method), ('keep', 'relative'))
        self.assertAlmostEqual(v.gain, 1., delta=.15)
        self.assertNotIn(A, g.cap)

    def test_saturated_gpu_retires_the_extra_worker_and_caps_the_gpu(self):
        g, v = self.trial({(A, 'a1'): .5, (A, 'a2'): .5, (B, 'b1'): 1.})
        self.assertEqual(v.action, 'retire')
        self.assertAlmostEqual(v.gain, 0., delta=.1)
        self.assertEqual(g.cap[A], 1)
        self.assertFalse(g.may_add(A, 1, 100.))       # not retried in this job

    def test_scene_cost_change_cancels_out_with_the_control_gpus(self):
        # After the launch every frame becomes twice as expensive on every GPU.
        # Absolute FPS on A stays flat (looks like 0% gain); relative share doubles.
        g, v = self.trial({(A, 'a1'): .5, (A, 'a2'): .5, (B, 'b1'): .5})
        self.assertEqual(v.action, 'keep')
        self.assertAlmostEqual(v.gain, 1., delta=.15)

    def test_marginal_but_real_gain_below_threshold_is_retired(self):
        g, v = self.trial({(A, 'a1'): .52, (A, 'a2'): .52, (B, 'b1'): 1.})   # +4%
        self.assertEqual(v.action, 'retire')

    def test_membership_change_elsewhere_makes_the_trial_inconclusive(self):
        g = MarginalGain(window_frames=8)
        g.membership_changed(0.)
        stream(g, 0., 20., {(A, 'a1'): 1., (B, 'b1'): 1.})
        g.start_trial(A, A + '#2', 'a2', 1, 20.)
        g.membership_changed(25., worker='b2')
        v = g.verdicts[-1]
        self.assertEqual((v.action, v.detail['reason']), ('inconclusive', 'membership changed during trial'))
        self.assertEqual(g.cap[A], 2)                 # keeps the extra worker, adds no third
        self.assertFalse(g.trial_open)

    def test_noisy_baseline_near_the_threshold_is_inconclusive(self):
        g = MarginalGain(min_gain=.10, window_frames=8)
        g.membership_changed(0.)
        stream(g, 0., 10., {(A, 'a1'): 2., (B, 'b1'): 1.})
        stream(g, 10., 20., {(A, 'a1'): 1., (B, 'b1'): 1.})   # unstable baseline halves
        g.start_trial(A, A + '#2', 'a2', 1, 20.)
        stream(g, 20., 60., {(A, 'a1'): .8, (A, 'a2'): .8, (B, 'b1'): 1.})
        v = g.update(60.)
        self.assertEqual(v.action, 'inconclusive')
        self.assertGreater(v.noise, .05)       # uneven baseline intervals widen the error

    def test_single_gpu_uses_absolute_rate(self):
        g = MarginalGain(window_frames=8)
        g.membership_changed(0.)
        stream(g, 0., 20., {(A, 'a1'): 1.})
        g.start_trial(A, A + '#2', 'a2', 1, 20.)
        stream(g, 20., 60., {(A, 'a1'): 1., (A, 'a2'): 1.})
        v = g.update(60.)
        self.assertEqual((v.action, v.method), ('keep', 'absolute'))

    def test_waits_for_settle_frames_and_enough_data(self):
        g = MarginalGain(window_frames=8, settle_frames=2)
        g.membership_changed(0.)
        stream(g, 0., 20., {(A, 'a1'): 1., (B, 'b1'): 1.})
        g.start_trial(A, A + '#2', 'a2', 1, 20.)
        g.completion(21., A, 'a2')
        self.assertIsNone(g.update(21.5))             # one settle frame only
        g.completion(22., A, 'a2')
        self.assertIsNone(g.update(22.5))             # settled, but window not filled
        self.assertTrue(g.trial_open)

    def test_baseline_needs_frames_on_the_gpu(self):
        g = MarginalGain(window_frames=8)
        g.membership_changed(0.)
        stream(g, 0., 5., {(A, 'a1'): 1., (B, 'b1'): 1.})
        self.assertFalse(g.may_add(A, 1, 5.))         # only 5 frames since the last change
        self.assertTrue(g.may_add(A, 0, 5.))          # first worker on a GPU needs no baseline
        with self.assertRaises(ValueError):
            g.start_trial(A, A + '#2', 'a2', 1, 5.)

    def test_invalid_configuration(self):
        for kwargs in (dict(min_gain=0), dict(window_frames=1), dict(settle_frames=0)):
            with self.subTest(**kwargs), self.assertRaises(ValueError):
                MarginalGain(**kwargs)


if __name__ == '__main__':
    unittest.main()


class TailTests(unittest.TestCase):
    def test_no_trial_without_enough_frames_and_tail_ends_an_open_trial(self):
        g = MarginalGain(window_frames=8, max_window_factor=6)
        g.membership_changed(0.)
        stream(g, 0., 20., {(A, 'a1'): 1., (B, 'b1'): 1.})
        self.assertFalse(g.may_add(A, 1, 20., pending=g.trial_frames() - 1))
        self.assertTrue(g.may_add(A, 1, 20., pending=g.trial_frames()))
        g.start_trial(A, A + '#2', 'a2', 1, 20.)
        g.job_tail(25.)
        self.assertEqual(g.verdicts[-1].detail['reason'], 'job tail reached during trial')
        self.assertEqual(g.cap[A], 2)
        self.assertFalse(g.trial_open)
