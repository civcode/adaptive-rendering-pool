import unittest

from arp.render_power_gate import PowerStepRule

A, B = '0000:03:00.0', '0000:07:00.0'


def feed(rule, bdf, start, end, watts, step=.5):
    t = start
    while t <= end + 1e-9:
        rule.add(bdf, t, watts(t) if callable(watts) else watts)
        t += step


class PowerStepRuleTests(unittest.TestCase):
    def rule(self, **kw):
        return PowerStepRule(**{**dict(threshold=.04, window=20., settle=5.), **kw})

    def warm_one(self, r, bdf=A, at=0., watts=180.):
        r.membership_changed(bdf, at, worker='w1', action='spawn')
        r.membership_changed(bdf, at + 2, worker='w1', action='warm')
        feed(r, bdf, at + 2, at + 30, watts)

    def test_first_worker_is_never_gated(self):
        self.assertTrue(self.rule().may_add(A, 0, 0.))

    def test_before_window_needs_settle_plus_window_after_the_last_change(self):
        r = self.rule()
        self.warm_one(r)                                   # warm at 2 s
        self.assertFalse(r.may_add(A, 1, 26.9))            # window must start at >= 7 s
        self.assertTrue(r.may_add(A, 1, 27.))
        self.assertEqual(r.baseline(A, 27.), 180.)

    def step(self, after_watts, before=180.):
        r = self.rule()
        self.warm_one(r, watts=before)
        r.start_trial(A, A + '#2', 'w2', 1, 30.)
        self.assertFalse(r.may_add(A, 2, 30.))             # one trial per GPU at a time
        r.membership_changed(A, 30., worker='w2', action='spawn')
        r.membership_changed(A, 33., worker='w2', action='warm')
        feed(r, A, 30.5, 60., after_watts)
        self.assertEqual(r.update(57.9), [])               # after-window ends at 33 + 5 + 20
        verdicts = r.update(58.)
        self.assertEqual(len(verdicts), 1)
        return r, verdicts[0]

    def test_keep_on_a_clear_rise_and_next_step_may_follow_at_once(self):
        r, v = self.step(256.)
        self.assertEqual(v.action, 'keep')
        self.assertAlmostEqual(v.rise, 256 / 180 - 1)
        self.assertNotIn(A, r.cap)
        self.assertTrue(r.may_add(A, 2, 58.))              # the after-window is the next before-window

    def test_retire_below_threshold_and_cap_the_gpu(self):
        r, v = self.step(180. * 1.03)
        self.assertEqual(v.action, 'retire')
        self.assertEqual(r.cap[A], 1)
        r.membership_changed(A, 59., worker='w2', action='drain')
        r.membership_changed(A, 61., worker='w2', action='exit')
        feed(r, A, 61, 120, 180.)
        self.assertFalse(r.may_add(A, 1, 120.))

    def test_exact_threshold_keeps(self):
        _, v = self.step(180. * 1.04 + 1e-9)
        self.assertEqual(v.action, 'keep')

    def test_median_ignores_single_spikes(self):
        _, v = self.step(lambda t: 395. if int(t * 2) % 9 == 0 else 181.)
        self.assertEqual(v.action, 'retire')
        self.assertAlmostEqual(v.after_w, 181.)

    def test_other_worker_change_during_trial_is_inconclusive_and_caps(self):
        r = self.rule()
        self.warm_one(r)
        r.start_trial(A, A + '#2', 'w2', 1, 30.)
        r.membership_changed(A, 31., worker='w1', action='drain')
        self.assertEqual(r.verdicts[-1].action, 'inconclusive')
        self.assertEqual(r.cap[A], 2)

    def test_too_few_readings_is_inconclusive(self):
        r = self.rule()
        self.warm_one(r)
        r.start_trial(A, A + '#2', 'w2', 1, 30.)
        r.membership_changed(A, 33., worker='w2', action='warm')
        v = r.update(60.)[0]
        self.assertEqual((v.action, v.detail['reason']), ('inconclusive', 'too few power readings'))
        self.assertEqual(r.cap[A], 2)

    def test_gpus_are_independent(self):
        r = self.rule()
        self.warm_one(r, A)
        self.warm_one(r, B)
        r.start_trial(A, A + '#2', 'w2', 1, 30.)
        self.assertTrue(r.may_add(B, 1, 30.))               # a trial on A does not block B
        r.membership_changed(B, 31., worker='x', action='spawn')
        self.assertTrue(r.trial_open(A))

    def test_job_tail_closes_open_trials_without_a_cap(self):
        r = self.rule()
        self.warm_one(r)
        r.start_trial(A, A + '#2', 'w2', 1, 30.)
        v = r.job_tail(31.)
        self.assertEqual(v[0].detail['reason'], 'job tail reached during trial')
        self.assertNotIn(A, r.cap)

    def test_invalid_readings_are_ignored(self):
        r = self.rule()
        for bad in (None, float('nan'), -1., True, '200'):
            r.add(A, 1., bad)
        self.assertNotIn(A, r.samples)

    def test_start_trial_requires_a_clean_baseline(self):
        r = self.rule()
        with self.assertRaises(ValueError):
            r.start_trial(A, A + '#2', 'w2', 1, 0.)

    def test_invalid_configuration(self):
        for kw in (dict(threshold=0), dict(window=0), dict(settle=-1), dict(min_samples=0),
                   dict(threshold=float('nan'))):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.rule(**kw)


if __name__ == '__main__':
    unittest.main()
