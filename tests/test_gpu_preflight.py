import unittest
from unittest.mock import patch
from arp.gpu_preflight import check

class PreflightTests(unittest.TestCase):
    @patch('arp.gpu_preflight.run',return_value='00000000:04:00.0, 723, 16376\n')
    def test_nvidia_fails_closed_below_threshold(self,run):
        self.assertFalse(check('nvidia','0000:04:00.0',1024)['passes'])
        with self.assertRaises(RuntimeError): check('nvidia','0000:05:00.0',1)
    @patch('arp.gpu_preflight.run')
    def test_amd_bdf_and_unit(self,run):
        run.side_effect=['[{"gpu": 1, "bdf": "0000:07:00.0"}]','{"gpu_data":[{"gpu":1,"mem_usage":{"free_vram":{"value":2000,"unit":"MB"},"total_vram":{"value":32000,"unit":"MB"}}}]}']
        result = check('amd','0000:07:00.0',1024)
        self.assertTrue(result['passes'])
        # amd-smi's 'MB' is bytes // 2**20, so ARP reports and compares MiB.
        self.assertEqual((result['free'], result['unit']), (2000, 'MiB'))
    def test_invalid_threshold(self):
        with self.assertRaises(ValueError): check('nvidia','0000:04:00.0',0)
        with self.assertRaises(ValueError): check('bogus','0000:04:00.0',1)
        with self.assertRaises(ValueError): check('nvidia','0000:04:00.1',1)

    @patch('arp.gpu_preflight.run',return_value='00000000:04:00.0, 99999, 16376\n')
    def test_invalid_memory_fails_closed(self,run):
        with self.assertRaises(RuntimeError): check('nvidia','0000:04:00.0',1)

if __name__=='__main__': unittest.main()
