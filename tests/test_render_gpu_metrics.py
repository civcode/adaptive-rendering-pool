import tempfile
import unittest
from pathlib import Path
from showcase.render_gpu_metrics import sample_bdf


class MetricsTests(unittest.TestCase):
    def test_units_missingness_clocks_and_memory(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); d = root/'0000:03:00.0'; h = d/'hwmon/hwmon0'; h.mkdir(parents=True)
            (h/'power1_average').write_text('13500000\n')
            (h/'power1_label').write_text('PPT\n')
            (d/'gpu_busy_percent').write_text('73\n')
            (d/'mem_busy_percent').write_text('101\n')
            (d/'pp_dpm_sclk').write_text('S: 19Mhz *\n1: 2350Mhz\n')
            (d/'mem_info_vram_total').write_text('1000')
            (d/'mem_info_vram_used').write_text('200')
            r = sample_bdf('0000:03:00.0', root)
            self.assertEqual(r['power_w'], 13.5)
            self.assertEqual(r['power_domain'], 'PPT')
            self.assertEqual(r['gpu_busy_percent'], 73)
            self.assertIsNone(r['mem_busy_percent'])
            self.assertEqual(r['errors']['mem_busy_percent'], 'out-of-range')
            self.assertEqual(r['sclk_mhz'], 19)
            self.assertIsNone(r['mclk_mhz'])
            self.assertEqual(r['free_vram_bytes'], 800)
            self.assertLessEqual(r['sample_started_monotonic'], r['sample_finished_monotonic'])

    def test_ambiguous_power_does_not_guess(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); d = root/'bdf'
            for i in range(2):
                h = d/f'hwmon/hwmon{i}'; h.mkdir(parents=True)
                (h/'power1_average').write_text('1')
            r = sample_bdf('bdf', root)
            self.assertIsNone(r['power_w'])
            self.assertIn('power_w', r['errors'])
            self.assertIsNone(r['free_vram_bytes'])


if __name__ == '__main__':
    unittest.main()
