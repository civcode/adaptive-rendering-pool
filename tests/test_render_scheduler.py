"""Tests for Strata-aware render scheduling, device eligibility and manifests.

No live GPU tools or processes are required: process snapshots and vendor
measurements are injected.
"""
import json
import tempfile
import unittest
from pathlib import Path

from showcase import render_scheduler as rs

POLICY = {
    'policy_version': 1,
    'devices': [
        dict(name='R9700 0', bdf='0000:03:00.0', backend='HIP', vendor='amd', min_free_mib=4096),
        dict(name='R9700 1', bdf='0000:07:00.0', backend='HIP', vendor='amd', min_free_mib=4096),
        dict(name='RTX 4070 Ti SUPER', bdf='0000:04:00.0', backend='OPTIX', vendor='nvidia',
             min_free_mib=4096, excluded_when=['strata_present_or_unknown']),
        dict(name='Radeon 890M', bdf='0000:7e:00.0', backend='HIP', vendor='amd', min_free_mib=1024,
             enabled=False, note='shared with the desktop session'),
    ],
    'strata_identity': {
        'engine_servers': [dict(path='/opt/Strata/serve/server.py', required_args=['--engine'])],
        'engine_executables': ['/opt/Strata/build-*/strata', '/opt/Strata/build-*/bin/strata-*'],
        'engine_arg_markers': ['--engine strata'],
        'telemetry_monitor_paths': ['/opt/Strata-lab/tools/gfxhub_capture.py', '/opt/strata-monitor/build/strata-monitor'],
    },
    'thread_budget': dict(total_logical_threads=30, physical_cores=16),
}
MEASURED = dict(amd=[dict(index=0, bdf='0000:03:00.0', name='R9700 0', free_mib=11469),
                    dict(index=1, bdf='0000:07:00.0', name='R9700 1', free_mib=7687),
                    dict(index=2, bdf='0000:7e:00.0', name='890M', free_mib=1531)],
                nvidia=[dict(index=0, bdf='0000:04:00.0', name='RTX', free_mib=856, total_mib=16376)])


def proc(pid, argv, exe=None, readable=True):
    return rs.ProcessInfo(pid, argv, exe, readable)


class IdentityTests(unittest.TestCase):
    def classify(self, processes):
        return rs.classify_processes(processes, POLICY['strata_identity'])

    def test_engine_server_with_engine_argument_is_present(self):
        out = self.classify([proc(101, ['/opt/Strata/.venv/bin/python', '/opt/Strata/serve/server.py',
                                        '--engine', 'strata', '--port', '8081'])])
        self.assertEqual(out.state, rs.PRESENT)
        self.assertEqual([p.pid for p in out.engine], [101])

    def test_native_engine_build_process_is_present(self):
        out = self.classify([proc(202, ['/opt/Strata/build-0093-hip/strata', '--serve']),
                             proc(203, ['/opt/Strata/build-0093-cuda/strata', '--serve'])])
        self.assertEqual(out.state, rs.PRESENT)
        self.assertEqual(sorted(p.pid for p in out.engine), [202, 203])

    def test_telemetry_monitor_is_not_the_engine(self):
        out = self.classify([proc(301, ['/usr/bin/python3', '/opt/Strata-lab/tools/gfxhub_capture.py', '--interval', '1']),
                             proc(302, ['/opt/strata-monitor/build/strata-monitor'])])
        self.assertEqual(out.state, rs.CONFIRMED if hasattr(rs, 'CONFIRMED') else rs.ABSENT)
        self.assertEqual(out.engine, [])
        self.assertEqual(sorted(p.pid for p in out.monitor), [301, 302])

    def test_server_path_without_engine_argument_is_ambiguous_not_absent(self):
        out = self.classify([proc(401, ['/usr/bin/python3', '/opt/Strata/serve/server.py', '--port', '8081'])])
        self.assertEqual(out.state, rs.UNKNOWN)
        self.assertTrue(any('not its engine arguments' in e for e in out.evidence))

    def test_unreadable_process_cannot_prove_absence(self):
        out = self.classify([proc(501, [], None, readable=False)])
        self.assertEqual(out.state, rs.UNKNOWN)
        self.assertEqual([p.pid for p in out.unresolved], [501])

    def test_no_matching_identity_is_a_confirmed_absence(self):
        out = self.classify([proc(601, ['/usr/bin/blender', '-b']), proc(602, ['/usr/bin/bash'])])
        self.assertEqual(out.state, rs.ABSENT)
        self.assertEqual(out.unresolved, [])


class EligibilityTests(unittest.TestCase):
    def decide(self, processes, measured=MEASURED):
        detection = rs.classify_processes(processes, POLICY['strata_identity'])
        return rs.eligibility(POLICY, detection, measured)

    def test_strata_present_excludes_nvidia_but_keeps_both_hip_devices(self):
        allowed, rejected = self.decide([proc(1, ['/opt/Strata/build-x/strata'])])
        self.assertEqual(sorted(d.bdf for d, _, _ in allowed), ['0000:03:00.0', '0000:07:00.0'])
        reason = dict((d.bdf, r) for d, r in rejected)['0000:04:00.0']
        self.assertIn('excluded unless Strata is confirmed absent', reason)

    def test_strata_unknown_also_excludes_nvidia(self):
        allowed, _ = self.decide([proc(1, [], None, readable=False)])
        self.assertEqual([d.bdf for d, _, _ in allowed], ['0000:03:00.0', '0000:07:00.0'])

    def test_confirmed_absence_allows_optix_when_memory_passes(self):
        measured = dict(amd=MEASURED['amd'], nvidia=[dict(index=0, bdf='0000:04:00.0', name='RTX', free_mib=12000, total_mib=16376)])
        allowed, rejected = self.decide([], measured)
        self.assertEqual(sorted(d.bdf for d, _, _ in allowed), ['0000:03:00.0', '0000:04:00.0', '0000:07:00.0'])
        self.assertIn('eligible', dict((d.bdf, reason) for d, reason, _ in allowed)['0000:04:00.0'])

    def test_low_free_memory_rejects_a_device(self):
        measured = dict(amd=[dict(index=0, bdf='0000:03:00.0', name='R9700 0', free_mib=900),
                             dict(index=1, bdf='0000:07:00.0', name='R9700 1', free_mib=7687)], nvidia=[])
        allowed, rejected = self.decide([], measured)
        self.assertEqual([d.bdf for d, _, _ in allowed], ['0000:07:00.0'])
        self.assertIn('below the 4096 MiB threshold', dict((d.bdf, r) for d, r in rejected)['0000:03:00.0'])

    def test_repository_policy_uses_512_threshold_for_enabled_devices(self):
        config = json.loads((Path(__file__).resolve().parents[1] / 'config' / 'render_policy.json').read_text())
        self.assertNotIn('min_free_mib', config['render'])  # Floors are per-device in config v4.
        enabled = [d for d in config['devices'] if d['enabled']]
        self.assertEqual(len(enabled), 3)
        self.assertTrue(all(d['min_free_mib'] == 512 for d in enabled))
        self.assertEqual(rs.Device.from_config(dict(name='test', bdf='0000:03:00.0',
                                                    backend='HIP', vendor='amd')).min_free_mib, 512)
        measured = dict(amd=[dict(bdf='0000:03:00.0', free_mib=511),
                             dict(bdf='0000:07:00.0', free_mib=512)],
                        nvidia=[dict(bdf='0000:04:00.0', free_mib=512)])
        allowed, rejected = rs.eligibility(config, rs.Detection(rs.ABSENT), measured)
        self.assertEqual({d.bdf for d, _, _ in allowed}, {'0000:07:00.0', '0000:04:00.0'})
        self.assertIn('below the 512 MiB threshold', dict((d.bdf, r) for d, r in rejected)['0000:03:00.0'])
        for state in (rs.PRESENT, rs.UNKNOWN):
            allowed, _ = rs.eligibility(config, rs.Detection(state), measured)
            self.assertEqual({d.bdf for d, _, _ in allowed}, {'0000:07:00.0', '0000:04:00.0'})

    def test_vendor_enumeration_and_policy_disable_are_explicit(self):
        measured = dict(amd=[d for d in MEASURED['amd'] if d['bdf'] != '0000:03:00.0'], nvidia=MEASURED['nvidia'])
        allowed, rejected = self.decide([], measured)
        reasons = dict((d.bdf, r) for d, r in rejected)
        self.assertIn('vendor enumeration does not list PCI 0000:03:00.0', reasons['0000:03:00.0'])
        self.assertIn('disabled by policy', reasons['0000:7e:00.0'])

    def test_nvidia_eight_digit_domain_is_normalized(self):
        measured = dict(amd=MEASURED['amd'], nvidia=[dict(index=0, bdf=rs.normalize_bdf('00000000:04:00.0'), name='RTX', free_mib=9000)])
        allowed, _ = self.decide([], measured)
        self.assertIn('0000:04:00.0', [d.bdf for d, _, _ in allowed])
        with self.assertRaises(ValueError):
            rs.normalize_bdf('not-a-bdf')


class BudgetTests(unittest.TestCase):
    def test_totals_split_across_workers(self):
        self.assertEqual(rs.thread_budget(1, 30, 16), [30])
        self.assertEqual(rs.thread_budget(2, 30, 16), [15, 15])
        self.assertEqual(rs.thread_budget(3, 30, 16), [10, 10, 10])
        self.assertEqual(sum(rs.thread_budget(4, 30, 16)), 30)

    def test_manual_override_is_honoured(self):
        self.assertEqual(rs.thread_budget(1, 30, 16, 16), [16])
        self.assertEqual(rs.thread_budget(2, 30, 16, 15), [15, 15])
        with self.assertRaises(ValueError):
            rs.thread_budget(2, 30, 16, 20)
        with self.assertRaises(ValueError):
            rs.thread_budget(0, 30, 16)


class WorkUnitTestTests(unittest.TestCase):
    def test_assignments_are_disjoint_and_complete(self):
        devices = [rs.Device.from_config(POLICY['devices'][0]), rs.Device.from_config(POLICY['devices'][1])]
        frames = list(range(1, 1142))
        plan = rs.plan_assignments(frames, devices, 120)
        self.assertEqual(sorted(f for batch in plan.values() for f in batch), frames)
        self.assertEqual(len({f for batch in plan.values() for f in batch}), len(frames))
        self.assertEqual(len(plan), 2)
        self.assertEqual(sorted(len(batch) for batch in plan.values()), [541, 600])

    def test_single_device_takes_everything(self):
        plan = rs.plan_assignments([1, 2, 3, 4], [rs.Device.from_config(POLICY['devices'][1])], 2)
        self.assertEqual(plan, {'0000:07:00.0': [1, 2, 3, 4]})
        with self.assertRaises(ValueError):
            rs.plan_assignments([1], [], 10)


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def manifest(self, frames, worker='w0'):
        return dict(worker=worker, frames=frames)

    def frame(self, fid, width=1280, height=720, size=10):
        path = self.dir/('frame_%05d.png' % fid)
        path.write_bytes(b'\x89PNG' + b'0'*size)
        return dict(frame_id=fid, path=str(path), width=width, height=height, decode_ok=True, seconds=1.0)

    def test_detects_missing_duplicate_and_wrong_resolution(self):
        manifest = self.manifest([self.frame(1), self.frame(2), self.frame(2), self.frame(3, width=960)])
        problems = rs.verify_manifest(manifest, [1, 2, 3, 4, 5], 1280, 720)
        self.assertEqual(problems['missing'], [4, 5])
        self.assertEqual(problems['duplicates'], [2])
        self.assertEqual(problems['wrong_resolution'], [3])
        self.assertFalse(problems['complete'])

    def test_zero_byte_and_undecodable_frames_are_reported(self):
        good = self.frame(1)
        bad_path = self.dir/'frame_bad.png'; bad_path.write_bytes(b'')
        manifest = self.manifest([good, dict(frame_id=2, path=str(bad_path), width=1280, height=720, decode_ok=True),
                                  dict(frame_id=3, path=str(self.frame(3)['path']), width=1280, height=720, decode_ok=False)])
        problems = rs.verify_manifest(manifest, [1, 2, 3], 1280, 720)
        self.assertEqual(problems['zero_or_missing_file'], [2])
        self.assertEqual(problems['not_decodeable'], [3])
        self.assertFalse(problems['complete'])

    def test_resume_only_counts_rendered_frames(self):
        manifest = self.manifest([self.frame(1), self.frame(2)])
        self.assertEqual(rs.pending_frames([1, 2, 3], [manifest]), [3])
        self.assertEqual(rs.completed_frames([None, manifest]), {1, 2})

    def test_merge_resolves_two_workers_claiming_one_frame(self):
        # A run stopped mid-batch leaves a manifest whose frame a later worker re-rendered,
        # so a collision is recorded and one copy kept rather than aborting the merge.
        a = self.manifest([self.frame(1)], 'w0'); b = self.manifest([self.frame(1)], 'w1')
        detection = rs.Detection(rs.ABSENT)
        merged = rs.merge_manifests([a, b], 'scene.blend', [], detection, POLICY)
        self.assertEqual(len(merged['frames']), 1)
        self.assertEqual([d['frame_id'] for d in merged['duplicate_frames']], [1])
        self.assertEqual(merged['duplicate_frames'][0]['kept'], 'w0')
        self.assertEqual(merged['duplicate_frames'][0]['candidate'], 'w1')

    def test_merge_keeps_the_copy_whose_file_exists(self):
        here = dict(self.frame(4)); here['path'] = __file__
        gone = dict(self.frame(4)); gone['path'] = str(Path('/definitely/not/here.png'))
        merged = rs.merge_manifests([self.manifest([gone], 'old'), self.manifest([here], 'new')],
                                    'scene.blend', [], rs.Detection(rs.ABSENT), POLICY)
        self.assertEqual(merged['frames'][0]['worker'], 'new')

    def test_merge_orders_by_canonical_frame_id(self):
        a = self.manifest([self.frame(3), self.frame(1)], 'w0'); b = self.manifest([self.frame(2)], 'w1')
        merged = rs.merge_manifests([a, b], 'scene.blend', [], rs.Detection(rs.PRESENT), POLICY)
        self.assertEqual([f['frame_id'] for f in merged['frames']], [1, 2, 3])
        self.assertEqual(merged['strata']['state'], 'present')

    def test_frame_range_parsing(self):
        self.assertEqual(rs.parse_frames('1-3,7,5-6'), [1, 2, 3, 5, 6, 7])
        with self.assertRaises(ValueError):
            rs.parse_frames('0-3')


if __name__ == '__main__':
    unittest.main()
