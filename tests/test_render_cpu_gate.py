import unittest
from showcase.render_cpu_gate import CpuAdmissionGate


def sample(percent, seconds=.5):
    return dict(host_busy=percent * 32 / 100, seconds=seconds, capacity=32, demand={})


class CpuGateTests(unittest.TestCase):
    def test_startup_threshold_and_resume(self):
        g = CpuAdmissionGate(32, 90)
        self.assertTrue(g.observation(0)['blocked'])
        g.add(.5, sample(89))
        self.assertFalse(g.observation(.5)['blocked'])
        g.add(4, sample(90))
        self.assertTrue(g.observation(4)['blocked'])
        g.add(7.5, sample(91))
        self.assertTrue(g.observation(7.5)['blocked'])
        g.add(11, sample(20))
        self.assertFalse(g.observation(11)['blocked'])

    def test_eighty_percent_threshold(self):
        g = CpuAdmissionGate(32, 80)
        for now, percent, blocked in ((.5, 79, False), (4, 80, True),
                                      (7.5, 81, True), (11, 79, False)):
            with self.subTest(percent=percent):
                g.add(now, sample(percent))
                observation = g.observation(now)
                self.assertEqual(observation['threshold_percent'], 80)
                self.assertEqual(observation['blocked'], blocked)

    def test_time_weighting_window_and_age(self):
        g = CpuAdmissionGate(32, 90)
        g.add(1, sample(100, 1))
        g.add(2, sample(0, 1))
        self.assertEqual(g.observation(2)['average_percent'], 50)
        self.assertFalse(g.observation(2)['blocked'])
        self.assertTrue(g.observation(3.6)['blocked'])
        self.assertFalse(g.observation(3.6)['fresh'])
        g.add(4, sample(80, 1))
        self.assertAlmostEqual(g.observation(4)['average_percent'], 40)

    def test_missing_and_malformed_never_count_as_zero(self):
        for bad in (None, {}, sample(float('nan')), sample(-1), sample(101),
                    sample(0, 0), sample(0, 2), dict(host_busy=0, seconds=.5, capacity=31),
                    dict(host_busy=True, seconds=.5, capacity=32)):
            with self.subTest(bad=bad):
                g = CpuAdmissionGate(32, 90)
                g.add(.5, sample(10))
                g.add(1, bad)
                self.assertTrue(g.observation(1)['blocked'])
                self.assertFalse(g.observation(1)['fresh'])
                g.add(1.5, sample(10))
                self.assertFalse(g.observation(1.5)['blocked'])

    def test_overlap_does_not_double_count(self):
        g = CpuAdmissionGate(32, 90)
        g.add(1, sample(100, 1))
        g.add(1.5, sample(0, 1))
        self.assertAlmostEqual(g.observation(1.5)['average_percent'], 200/3)


if __name__ == '__main__':
    unittest.main()
