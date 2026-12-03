import unittest
from unittest.mock import patch
from scripts.gpu_preflight import check

class PreflightTests(unittest.TestCase):
    @patch('scripts.gpu_preflight.run',return_value='00000000:04:00.0, 723, 16376\n')
    def test_nvidia_fails_closed_below_threshold(self,run):
        self.assertFalse(check('nvidia','0000:04:00.0',1024)['passes'])
        with self.assertRaises(RuntimeError): check('nvidia','0000:05:00.0',1)
    @patch('scripts.gpu_preflight.run')
    def test_amd_bdf_and_unit(self,run):
        run.side_effect=['[{"gpu": 1, "bdf": "0000:07:00.0"}]','{"gpu_data":[{"gpu":1,"mem_usage":{"free_vram":{"value":2000,"unit":"MB"},"total_vram":{"value":32000,"unit":"MB"}}}]}']
        self.assertTrue(check('amd','0000:07:00.0',1024)['passes'])
    def test_invalid_threshold(self):
        with self.assertRaises(ValueError): check('nvidia','0000:04:00.0',0)
        with self.assertRaises(ValueError): check('bogus','0000:04:00.0',1)
        with self.assertRaises(ValueError): check('nvidia','0000:04:00.1',1)

    @patch('scripts.gpu_preflight.run',return_value='00000000:04:00.0, 99999, 16376\n')
    def test_invalid_memory_fails_closed(self,run):
        with self.assertRaises(RuntimeError): check('nvidia','0000:04:00.0',1)

if __name__=='__main__': unittest.main()
