import random
import unittest

from arp.render_power_gate import RoundAdmission

A, B = '0000:03:00.0', '0000:07:00.0'


class Feed:
    """Deterministic synthetic GPU signals: frames at `fps`, power around `watts`."""
    def __init__(self, rule, seed=1):
        self.rule, self.rng = rule, random.Random(seed)

    def run(self, bdf, start, end, fps, watts, power_noise=.0, util=None, util_noise=0.):
        t = start
        while t < end:
            self.rule.add(bdf, t, watts * (1 + self.rng.gauss(0, power_noise)))
            if util is not None:
                self.rule.add_utilization(bdf, t, max(0, min(100, util + self.rng.gauss(0, util_noise))))
            t += .5
        if fps:
            step, t = 1 / fps, start + self.rng.random() / fps
            while t < end:
                self.rule.completion(bdf, t)
                t += step * (1 + self.rng.uniform(-.2, .2))


def rule(**kw):
    return RoundAdmission(**{**dict(threshold=.04, window=20., settle=5.), **kw})


class RoundTests(unittest.TestCase):
    def open_round(self, r, feed, gpus, before):
        """All GPUs warm since 0 s; feed the before-signals and open a round at 30 s."""
        for b in gpus:
            r.membership_changed(b, 0., worker=b + 'w1', action='warm')
            feed.run(b, 0, 30, **before[b])
        self.assertEqual(r.update(24.9, list(gpus), {b: 1 for b in gpus}), [])
        self.assertFalse(r.round_open)                     # needs settle + window after the change
        r.update(30., list(gpus), {b: 1 for b in gpus})
        self.assertTrue(r.round_open)

    def finish(self, r, feed, gpus, after):
        for b in gpus:
            r.started(b, b + '#2', b + 'w2', 30.)
        for b in gpus:
            r.membership_changed(b, 32., worker=b + 'w2', action='warm')
        for b in gpus:
            feed.run(b, 30, 60, **after[b])
        self.assertEqual(r.update(56.9, [], {}), [])        # after-window: 37..57 s
        return {v.bdf: v for v in r.update(57., [], {})}

    def test_first_worker_is_never_gated_and_extra_workers_only_in_an_open_round(self):
        r = rule()
        self.assertTrue(r.may_add(A, 0, 0.))
        self.assertFalse(r.may_add(A, 1, 0.))
        f = Feed(r)
        self.open_round(r, f, (A,), {A: dict(fps=4, watts=200)})
        self.assertTrue(r.may_add(A, 1, 30.))
        self.assertFalse(r.may_add(B, 1, 30.))

    def test_light_scene_precise_fps_decides_over_noisy_power(self):
        r = rule()
        f = Feed(r)
        self.open_round(r, f, (A,), {A: dict(fps=46, watts=236, power_noise=.15)})
        v = self.finish(r, f, (A,), {A: dict(fps=50, watts=243, power_noise=.15)})[A]
        self.assertEqual((v.action, v.signal), ('keep', 'fps'))   # report 0018 HIP03 6->7
        self.assertGreater(v.detail['signals']['power']['sigma'], v.detail['signals']['fps']['sigma'])

    def test_heavy_scene_precise_power_decides_over_coarse_fps(self):
        r = rule()
        f = Feed(r)
        self.open_round(r, f, (A,), {A: dict(fps=4.5, watts=276, power_noise=.02)})
        v = self.finish(r, f, (A,), {A: dict(fps=4.6, watts=281, power_noise=.02)})[A]
        self.assertEqual((v.action, v.signal), ('retire', 'power'))  # report 0018 L 3->4
        self.assertEqual(r.cap[A], 1)

    def test_utilization_counts_only_below_the_limit(self):
        r = rule()
        f = Feed(r)
        self.open_round(r, f, (A, B), {A: dict(fps=0, watts=150, power_noise=.2, util=60),
                                       B: dict(fps=0, watts=150, power_noise=.2, util=95)})
        out = self.finish(r, f, (A, B), {A: dict(fps=0, watts=152, power_noise=.2, util=70),
                                         B: dict(fps=0, watts=152, power_noise=.2, util=99)})
        self.assertEqual((out[A].action, out[A].signal), ('keep', 'utilization'))
        self.assertNotIn('utilization', out[B].detail['signals'])

    def test_identical_gpus_in_one_round_get_the_same_decision(self):
        r = rule()
        f = Feed(r)
        same = dict(fps=40, watts=180, power_noise=.05)
        self.open_round(r, f, (A, B), {A: same, B: same})
        more = dict(fps=44, watts=190, power_noise=.05)
        out = self.finish(r, f, (A, B), {A: more, B: more})
        self.assertEqual(out[A].action, out[B].action)

    def test_total_check_retires_the_round_when_the_pool_does_not_gain(self):
        r = rule()
        f = Feed(r)
        for b in (A, B):
            r.membership_changed(b, 0., worker=b + 'w1', action='warm')
        f.run(A, 0, 30, fps=40, watts=180)
        f.run(B, 0, 30, fps=40, watts=180)
        r.update(30., [A], {A: 1, B: 2})                    # only A grows; B is capped elsewhere
        r.started(A, A + '#2', A + 'w2', 30.)
        r.membership_changed(A, 32., worker=A + 'w2', action='warm')
        f.run(A, 30, 60, fps=48, watts=190)                  # A +8 fps ...
        f.run(B, 30, 60, fps=33, watts=175)                  # ... B -7 fps: the host is the limit
        v = r.update(57., [], {})[0]
        self.assertEqual(v.action, 'retire')
        self.assertEqual(v.detail['reason'], 'total throughput did not rise')
        self.assertTrue(r.stopped)
        self.assertFalse(r.may_add(A, 1, 60.) and r.round_open)
        self.assertEqual(r.update(100., [A, B], {A: 1, B: 2}), [])
        self.assertFalse(r.round_open)

    def test_other_worker_change_voids_the_round_without_caps(self):
        r = rule()
        f = Feed(r)
        self.open_round(r, f, (A, B), {A: dict(fps=4, watts=200), B: dict(fps=4, watts=200)})
        r.started(A, A + '#2', A + 'w2', 30.)
        r.membership_changed(B, 31., worker='other', action='exit')
        self.assertFalse(r.round_open)
        self.assertEqual(r.verdicts[-1].action, 'inconclusive')
        self.assertEqual(r.cap, {})

    def test_gpu_that_cannot_start_sits_the_round_out(self):
        r = rule(start_timeout=10.)
        f = Feed(r)
        self.open_round(r, f, (A, B), {A: dict(fps=4, watts=200), B: dict(fps=4, watts=200)})
        r.started(A, A + '#2', A + 'w2', 31.)
        self.assertTrue(r.may_add(B, 1, 35.))
        r.update(40., [], {})                                # start phase over
        self.assertFalse(r.may_add(B, 1, 40.))
        r.membership_changed(A, 42., worker=A + 'w2', action='warm')
        f.run(A, 30, 70, fps=6, watts=260)
        f.run(B, 30, 70, fps=4, watts=200)
        out = r.update(67., [], {})
        self.assertEqual([v.bdf for v in out], [A])

    def test_job_tail_voids_an_open_round(self):
        r = rule()
        f = Feed(r)
        self.open_round(r, f, (A,), {A: dict(fps=4, watts=200)})
        r.started(A, A + '#2', A + 'w2', 30.)
        out = r.job_tail(31.)
        self.assertEqual(out[0].detail['reason'], 'job tail reached during round')
        self.assertEqual(r.cap, {})

    def test_no_usable_signal_keeps_and_caps(self):
        r = rule()
        r.membership_changed(A, 0., worker='w1', action='warm')
        r.update(30., [A], {A: 1})
        r.started(A, A + '#2', 'w2', 30.)
        r.membership_changed(A, 32., worker='w2', action='warm')
        v = r.update(57., [], {})[0]
        self.assertEqual((v.action, v.detail['reason']), ('inconclusive', 'no usable signal'))
        self.assertEqual(r.cap[A], 2)

    def test_invalid_configuration(self):
        for kw in (dict(threshold=0), dict(window=0), dict(settle=-1), dict(min_samples=0), dict(blocks=1),
                   dict(total_fraction=2), dict(min_util_rise=0)):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                rule(**kw)


if __name__ == '__main__':
    unittest.main()
