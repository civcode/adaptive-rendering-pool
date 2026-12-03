"""Host-only tests of the throughput comparison harness (no Blender, no GPU)."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

spec = importlib.util.spec_from_file_location(
    'throughput_compare', Path(__file__).resolve().parents[1]/'experiments/throughput/compare.py')
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)
A, N = '0000:03:00.0', '0000:04:00.0'


def fake_run(out, complete=True, with_throughput=False, frames=4):
    """A run directory as written by main (no throughput section) or by this branch."""
    session = Path(out)/'session-x'
    session.mkdir(parents=True)
    rows = [dict(seconds=2. + i, bdf=A if i % 2 else N, backend='HIP' if i % 2 else 'OPTIX', frame_id=i + 1)
            for i in range(frames)]
    (session/'completions.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows))
    manifest = dict(complete=complete, frames=[dict(frame_id=r['frame_id']) for r in rows],
                    frames_expected=frames, elapsed_seconds=10.,
                    worker_admission=dict(events=[dict(action='spawn', seconds=1., bdf=N),
                                                  dict(action='spawn', seconds=1.5, bdf=A)],
                                          peak_workers={A: 1, N: 1}, reserve_bytes=2**30))
    if with_throughput:
        manifest['throughput'] = dict(fps_wall=.3)
    (Path(out)/'manifest.json').write_text(json.dumps(manifest))


class ThroughputHarnessTests(unittest.TestCase):
    def test_measure_works_without_a_manifest_throughput_section(self):
        with tempfile.TemporaryDirectory() as root:
            fake_run(Path(root)/'run')
            m = c.measure(Path(root)/'run', wall_seconds=8.)
        self.assertEqual((m['frames'], m['fps_external_wall'], m['fps_render_phase']), (4, .5, .4))
        self.assertEqual(m['launch_to_first_frame_seconds'], 1.)
        self.assertEqual(m['frames_by_gpu'], {A: 2, N: 2})
        self.assertIsNone(m['manifest_throughput'])

    def test_analysis_excludes_invalid_runs_and_summarizes_per_variant(self):
        with tempfile.TemporaryDirectory() as root:
            archive = Path(root)
            for name, complete, wall in (('01-main', True, 8.), ('02-branch', True, 4.), ('03-branch', False, 4.)):
                fake_run(archive/name, complete=complete, with_throughput=name.endswith('branch'))
            (archive/'runs.json').write_text(json.dumps([
                dict(index=1, variant='main', wall_seconds=8., exit_code=0, output='01-main'),
                dict(index=2, variant='branch', wall_seconds=4., exit_code=0, output='02-branch'),
                dict(index=3, variant='branch', wall_seconds=4., exit_code=1, output='03-branch'),
                dict(index=4, variant='main', skipped='budget')]))
            result = c.analyze_archive(archive)
        self.assertEqual([r['valid'] for r in result['runs']], [True, True, False, False])
        self.assertEqual(result['summary']['main']['fps_external_wall'], dict(n=1, median=.5, min=.5, max=.5))
        self.assertEqual(result['summary']['branch']['fps_external_wall']['median'], 1.)

    def test_stops_after_failed_run_even_without_manifest(self):
        with tempfile.TemporaryDirectory() as root:
            archive = Path(root) / 'comparison'
            args = mock.Mock(archive=str(archive), variant=['a=arp-a', 'b=arp-b'],
                             order='a,b', budget=100, policy='policy', job='job')
            child = mock.Mock()
            child.wait.return_value = 1
            with mock.patch.object(c.subprocess, 'Popen', return_value=child) as popen:
                c.run(args)
            self.assertEqual(popen.call_count, 1)
            records = json.loads((archive / 'runs.json').read_text())
            self.assertEqual(len(records), 1)
            analysis = json.loads((archive / 'analysis.json').read_text())
            self.assertFalse(analysis['runs'][0]['valid'])
            self.assertEqual(analysis['runs'][0]['analysis_error'], 'FileNotFoundError')

    def test_budget_and_child_environment(self):
        self.assertTrue(c.can_start(0., 100., []))
        self.assertTrue(c.can_start(50., 100., [40.]))
        self.assertFalse(c.can_start(60., 100., [40.]))
        env = c.child_env()
        self.assertEqual(env['OMP_PROC_BIND'], 'false')
        self.assertFalse(set(c.BINDING) & env.keys())


if __name__ == '__main__':
    unittest.main()
