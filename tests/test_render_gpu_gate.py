import unittest

from arp.render_gpu_gate import StepSchedule

A, B = '0000:03:00.0', '0000:07:00.0'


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
