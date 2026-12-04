"""Run dataset: feature-scan runner, run record, SQLite builder, every-Nth reconverge. No hardware."""
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import unittest

from arp import job_profiles as jp
from arp import run_dataset as rd
from tests.test_job_profiles import A, B, GIB, PrepareTests, match, record


def fake_blender(root, body):
    path = root/'blender'
    path.write_text('#!/bin/sh\n' + body + '\n')
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


SCAN = dict(schema='arp-scene-features-1', blender='4.5.17', errors={}, group_seconds={},
            features=dict(images=dict(count=2, decoded_bytes=8 * 2**20),
                          geometry=dict(unique_triangles=1000, objects_by_type={'MESH': 3}),
                          frame_evaluation=dict(max_seconds=.01, frames=[1, 2, 3])))


class ScanRunnerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_valid_output_is_parsed_with_duration_and_peak_rss(self):
        line = rd.SCAN_PREFIX + json.dumps(SCAN)
        blender = fake_blender(self.root, "echo 'Blender log'\necho '%s'" % line)
        result = rd.run_feature_scan(blender, self.root/'s.blend', ['--background'])
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['scan']['features']['images']['count'], 2)
        self.assertGreater(result['peak_rss_bytes'], 0)
        self.assertIsNotNone(result['seconds'])

    def test_blender_warnings_are_kept(self):
        line = rd.SCAN_PREFIX + json.dumps(SCAN)
        blender = fake_blender(self.root, "echo 'Error: Cannot read image, unknown file-format'\necho '%s'" % line)
        result = rd.run_feature_scan(blender, 's.blend', [])
        self.assertEqual(result['warnings'], ['Error: Cannot read image, unknown file-format'])

    def test_failure_and_malformed_output_are_reported_not_raised(self):
        result = rd.run_feature_scan(fake_blender(self.root, 'echo boom; exit 3'), 's.blend', [])
        self.assertEqual(result['status'], 'error')
        self.assertIn('exit 3', result['error'])
        result = rd.run_feature_scan(fake_blender(self.root, "echo '%s{'" % rd.SCAN_PREFIX), 's.blend', [])
        self.assertIn('malformed', result['error'])
        result = rd.run_feature_scan(str(self.root/'missing'), 's.blend', [])
        self.assertIn('launch failed', result['error'])

    def test_timeout_interrupts_own_child(self):
        result = rd.run_feature_scan(fake_blender(self.root, 'exec sleep 30'), 's.blend', [], timeout=.3)
        self.assertEqual(result['status'], 'timeout')
        self.assertLess(result['seconds'], 10)


def summary():
    signals = dict(fps=dict(before=20., after=38., rise=.9, sigma=.02),
                   power=dict(before=100., after=170., rise=.7, sigma=.03))
    verdicts = [dict(action='keep', bdf=A, key=A + '#2', worker='w2', workers_before=1, signal='fps', rise=.9,
                     detail=dict(signals=signals)),
                dict(action='retire', bdf=B, key=B + '#2', worker='w3', workers_before=1, signal='power',
                     rise=.01, detail=dict(signals=signals))]
    events = [dict(action='spawn', worker='w0', bdf=A, seconds=1.), dict(action='warm', worker='w0', bdf=A, seconds=2.5)]
    return dict(stop=None, mean_host_cpu_percent=40., throughput=dict(render_fps=50.),
                worker_admission=dict(
                    layout={A: 8, B: 8}, events=events, final_required_worker_bytes={A: 2 * GIB, B: 2 * GIB},
                    host_ram=dict(worker_peak_rss_bytes=GIB), cpu_admission=dict(steady_worker_cpu_cores=1.5),
                    probe=dict(before={A: dict(fps=20., power=100., util=55.), B: dict(fps=21., power=90., util=50.)}),
                    profile_tail=dict(layout={A: 2, B: 1}, fps={A: 38., B: 21.}, window=[10., 70.]),
                    round_admission=dict(enabled=True, window_seconds=20., threshold=.04, caps={B: 1},
                                         verdicts=verdicts, rounds=[dict(opened=30.)])))


class RecordTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def make(self, complete=True):
        s = summary()
        adm = s['worker_admission']
        labels = dict(layout=adm['profile_tail']['layout'], fps=adm['profile_tail']['fps'],
                      ceilings={A: 8, B: 8}, states=jp.converged_states(adm, None, {A: 8, B: 8}, False))
        context = dict(cpu_model='cpu', gpus={A: dict(vendor='amd', name='RX', vram_total_bytes=16 * GIB),
                                              B: dict(vendor='amd', name='RX', vram_total_bytes=16 * GIB)})
        return rd.build_record(identity_id='id', profile_identity_id='pid', job_key='path:/x/shot',
                               effective=dict(width=640, height=360, samples=8, frames=list(range(100))),
                               discovery=dict(blender='4.5.17', build_hash='abc'), context=context,
                               scan_result=dict(status='ok', seconds=2., peak_rss_bytes=GIB, scan=SCAN),
                               summary=s, complete=complete, profile_state=dict(lookup=None),
                               labels=labels, wall_seconds=100.)

    def test_record_holds_labels_scaling_and_no_paths(self):
        r = self.make()
        self.assertEqual(r['labels']['states'], {A: 'limited', B: 'rule'})
        self.assertEqual(r['scaling'][0]['fps_after'], 38.)
        self.assertEqual(r['first_frame_seconds'], {'w0': dict(bdf=A, seconds=1.5)})
        self.assertEqual(r['frames'], 100)
        self.assertNotIn('/x/shot', json.dumps(r))      # the job key is hashed

    def test_times_are_run_relative_and_label_kinds_set(self):
        s = summary()
        adm = s['worker_admission']
        adm['monotonic_origin'] = 1000.
        adm['probe']['window'] = [1010., 1030.]
        adm['round_admission']['rounds'] = [dict(opened=1030.)]
        adm['round_admission']['verdicts'][0]['detail'].update(before_window=[1010., 1030.],
                                                               after_window=[1040., 1060.])
        labels = dict(layout={A: 2, B: 1}, fps={A: 38., B: None}, states={A: 'limited', B: 'rule'})
        r = rd.build_record(identity_id='i', profile_identity_id='p', job_key='k', effective={}, discovery={},
                            context={}, scan_result={}, summary=s, complete=True, profile_state={}, labels=labels,
                            wall_seconds=1.)
        self.assertEqual(r['probe']['window'], [10., 30.])
        self.assertEqual(r['rounds'][0]['opened'], 30.)
        self.assertEqual(r['scaling'][0]['after_window'], [40., 60.])
        self.assertEqual(r['labels']['kinds'], {A: 'lower_bound', B: 'lower_bound'})   # B: no steady fps

    def test_sqlite_is_rebuilt_from_records(self):
        folder = self.root/'dataset'
        record = self.make()
        record['scaling'][0].update(before_window=[10., 30.], after_window=[40., 60.])
        rd.write_record(record, folder)
        rd.write_record(self.make(complete=False), folder)
        (folder/'broken.json').write_text('{')
        path, count, skipped = rd.build_sqlite(folder)
        self.assertEqual((count, len(skipped)), (2, 1))
        db = sqlite3.connect(path)
        try:
            self.assertEqual(db.execute('select count(*) from runs where complete = 1').fetchone()[0], 1)
            self.assertEqual(db.execute('select f__images__decoded_bytes from runs limit 1').fetchone()[0], 8 * 2**20)
            rows = db.execute('select g.bdf, final_workers, state, probe_fps from gpus g join runs r '
                              'using (run_id) where r.complete = 1 order by g.bdf').fetchall()
            self.assertEqual(rows, [(A, 2, 'limited', 20.), (B, 1, 'rule', 21.)])
            self.assertEqual(db.execute('select count(*) from scaling').fetchone()[0], 4)
            windows = db.execute('select before_window, after_window from scaling '
                                 'where before_window is not null').fetchone()
            self.assertEqual([json.loads(w) for w in windows], [[10., 30.], [40., 60.]])
        finally:
            db.close()
        rd.build_sqlite(folder)       # rebuilding replaces the derived file
        self.assertEqual(rd.main(['sqlite', '--dataset-dir', str(folder)]), 0)


class ReconvergeTests(PrepareTests):
    def write(self, seeded, n):
        store = jp.ProfileStore(self.opts.profile_store)
        for _ in range(n):
            store.write(dict(record(converged={A: 'rule', B: 'rule'}), seeded=seeded))

    def test_every_fifth_run_converges_from_scratch(self):
        self.opts.profile_reconverge_every = 5
        self.write(False, 1)
        self.write(True, 3)
        state, admission = self.prepare()
        self.assertEqual(state['seed'], {A: 5, B: 5})        # 3 seeded runs so far: seed again
        self.write(True, 1)
        state, admission = self.prepare()
        self.assertEqual(state['reconverge_reason'], 'every 5 runs')
        self.assertIs(admission, self.admission)
        self.assertIsNone(state.get('seed'))

    def test_zero_disables_and_seeded_flag_is_written(self):
        self.opts.profile_reconverge_every = 0
        self.write(True, 6)
        state, _ = self.prepare()
        self.assertEqual(state['seed'], {A: 5, B: 5})


if __name__ == '__main__':
    unittest.main()
