"""Tests for device eligibility and frame-range parsing; no GPU tools required."""
import json
import unittest
from pathlib import Path

from arp import render_scheduler as rs

POLICY = {
    'policy_version': 1,
    'devices': [
        dict(name='R9700 0', bdf='0000:03:00.0', backend='HIP', vendor='amd', min_free_mib=4096),
        dict(name='R9700 1', bdf='0000:07:00.0', backend='HIP', vendor='amd', min_free_mib=4096),
        dict(name='RTX 4070 Ti SUPER', bdf='0000:04:00.0', backend='OPTIX', vendor='nvidia',
             min_free_mib=4096),
        dict(name='Radeon 890M', bdf='0000:7e:00.0', backend='HIP', vendor='amd', min_free_mib=1024,
             enabled=False, note='shared with the desktop session'),
    ],
}
MEASURED = dict(amd=[dict(index=0, bdf='0000:03:00.0', name='R9700 0', free_mib=11469),
                    dict(index=1, bdf='0000:07:00.0', name='R9700 1', free_mib=7687),
                    dict(index=2, bdf='0000:7e:00.0', name='890M', free_mib=1531)],
                nvidia=[dict(index=0, bdf='0000:04:00.0', name='RTX', free_mib=856, total_mib=16376)])


class EligibilityTests(unittest.TestCase):
    def decide(self, measured=MEASURED):
        return rs.eligibility(POLICY, measured)

    def test_live_memory_not_external_process_identity_controls_eligibility(self):
        allowed, rejected = self.decide()
        self.assertEqual(sorted(d.bdf for d, _, _ in allowed), ['0000:03:00.0', '0000:07:00.0'])
        reason = dict((d.bdf, r) for d, r in rejected)['0000:04:00.0']
        self.assertIn('below', reason)

    def test_optix_allowed_when_memory_passes(self):
        measured = dict(amd=MEASURED['amd'], nvidia=[dict(index=0, bdf='0000:04:00.0', name='RTX', free_mib=12000, total_mib=16376)])
        allowed, rejected = self.decide(measured)
        self.assertEqual(sorted(d.bdf for d, _, _ in allowed), ['0000:03:00.0', '0000:04:00.0', '0000:07:00.0'])
        self.assertIn('eligible', dict((d.bdf, reason) for d, reason, _ in allowed)['0000:04:00.0'])

    def test_low_free_memory_rejects_a_device(self):
        measured = dict(amd=[dict(index=0, bdf='0000:03:00.0', name='R9700 0', free_mib=900),
                             dict(index=1, bdf='0000:07:00.0', name='R9700 1', free_mib=7687)], nvidia=[])
        allowed, rejected = self.decide(measured)
        self.assertEqual([d.bdf for d, _, _ in allowed], ['0000:07:00.0'])
        self.assertIn('below the 4096 MiB threshold', dict((d.bdf, r) for d, r in rejected)['0000:03:00.0'])

    def test_repository_policy_uses_512_threshold_for_enabled_devices(self):
        config = json.loads((Path(__file__).resolve().parent / 'fixtures' / 'render_policy.json').read_text())
        self.assertNotIn('min_free_mib', config['render'])  # Floors are per-device in config v5.
        enabled = [d for d in config['devices'] if d['enabled']]
        self.assertEqual(len(enabled), 3)
        self.assertTrue(all(d['min_free_mib'] == 512 for d in enabled))
        self.assertEqual(rs.Device.from_config(dict(name='test', bdf='0000:03:00.0',
                                                    backend='HIP', vendor='amd')).min_free_mib, 512)
        measured = dict(amd=[dict(bdf='0000:03:00.0', free_mib=511),
                             dict(bdf='0000:07:00.0', free_mib=512)],
                        nvidia=[dict(bdf='0000:04:00.0', free_mib=512)])
        allowed, rejected = rs.eligibility(config, measured)
        self.assertEqual({d.bdf for d, _, _ in allowed}, {'0000:07:00.0', '0000:04:00.0'})
        self.assertIn('below the 512 MiB threshold', dict((d.bdf, r) for d, r in rejected)['0000:03:00.0'])

    def test_vendor_enumeration_and_policy_disable_are_explicit(self):
        measured = dict(amd=[d for d in MEASURED['amd'] if d['bdf'] != '0000:03:00.0'], nvidia=MEASURED['nvidia'])
        allowed, rejected = self.decide(measured)
        reasons = dict((d.bdf, r) for d, r in rejected)
        self.assertIn('vendor enumeration does not list PCI 0000:03:00.0', reasons['0000:03:00.0'])
        self.assertIn('disabled by policy', reasons['0000:7e:00.0'])

    def test_nvidia_eight_digit_domain_is_normalized(self):
        measured = dict(amd=MEASURED['amd'], nvidia=[dict(index=0, bdf=rs.normalize_bdf('00000000:04:00.0'), name='RTX', free_mib=9000)])
        allowed, _ = self.decide(measured)
        self.assertIn('0000:04:00.0', [d.bdf for d, _, _ in allowed])
        with self.assertRaises(ValueError):
            rs.normalize_bdf('not-a-bdf')


class FrameTests(unittest.TestCase):
    @staticmethod
    def amd_smi(listings, metric):
        """Fake amd-smi: `list` pops the next listing; counts calls per subcommand."""
        calls = []

        def run(args, **kwargs):
            calls.append(args[1])
            out = listings.pop(0) if args[1] == 'list' else metric
            return type('R', (), {'stdout': out})()
        return run, calls

    def test_amd_smi_mb_label_is_parsed_as_mib(self):
        listing = '[{"gpu": 0, "bdf": "0000:03:00.0", "market_name": "R9700"}]'
        metric = '{"gpu_data": [{"gpu": 0, "mem_usage": {"free_vram": {"value": 30000, "unit": "MB"}}}]}'
        run, _ = self.amd_smi([listing], metric)
        row, = rs.amd_measurements(run)
        self.assertEqual((row['free_mib'], row['unit']), (30000, 'MiB'))

    def test_amd_listing_is_cached_and_relisted_for_unknown_indexes(self):
        one = '[{"gpu": 0, "bdf": "0000:03:00.0"}]'
        two = '[{"gpu": 0, "bdf": "0000:03:00.0"}, {"gpu": 1, "bdf": "0000:07:00.0"}]'
        gpu = '{"gpu": %d, "mem_usage": {"free_vram": {"value": 100, "unit": "MB"}}}'
        cache = rs.AmdListing()
        run, calls = self.amd_smi([one], '{"gpu_data": [%s]}' % (gpu % 0))
        for _ in range(3):
            self.assertEqual(len(rs.amd_measurements(run, listing=cache)), 1)
        self.assertEqual(calls.count('list'), 1)          # listed once, metric every time
        self.assertEqual(calls.count('metric'), 3)
        run, calls = self.amd_smi([two], '{"gpu_data": [%s, %s]}' % (gpu % 0, gpu % 1))
        rows = rs.amd_measurements(run, listing=cache)    # unknown index 1: re-list once
        self.assertEqual([r['bdf'] for r in rows], ['0000:03:00.0', '0000:07:00.0'])
        self.assertEqual(calls.count('list'), 1)

    def test_frame_range_parsing(self):
        self.assertEqual(rs.parse_frames('1-3,7,5-6'), [1, 2, 3, 5, 6, 7])
        with self.assertRaises(ValueError):
            rs.parse_frames('0-3')


if __name__ == '__main__':
    unittest.main()
