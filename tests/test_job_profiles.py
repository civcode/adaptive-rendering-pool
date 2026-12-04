"""Job profiles: keys, store, plan, preflight, records. No hardware."""
from pathlib import Path
import json
import tempfile
from types import SimpleNamespace
import unittest

from arp import job_profiles as jp
from arp.render_pool_host import configured_admission, prepare_profile, write_profile

A, B = '0000:03:00.0', '0000:07:00.0'
GIB, MIB = 1 << 30, 1 << 20
POLICY = {'devices': [dict(name='RX', bdf=b, backend='HIP', vendor='amd', min_free_mib=512) for b in (A, B)]}
EFFECTIVE = dict(width=640, height=360, samples=8, denoise='on', denoise_device='gpu', persistent_data=False,
                 threads_per_worker=6, hip_runtime_library_dir=None)
DISCOVERY = dict(blender='4.5.17', build_hash='abc')


def match(**over):
    return jp.match_key(dict(EFFECTIVE, **over), DISCOVERY, POLICY, {A: 8, B: 8})


def record(layout=None, converged=None, ceilings=None, **over):
    layout = layout or {A: 5, B: 5}
    r = dict(schema=jp.SCHEMA, job_key='key:shot', match_key=match(), identity_id='id1',
             layout=layout, converged=converged or dict.fromkeys(layout, 'rule'),
             ceilings=ceilings or dict.fromkeys(layout, 8),
             per_gpu={b: dict(peak_vram_per_worker_bytes=2 * GIB, fps=50.) for b in layout},
             per_worker=dict(peak_rss_bytes=GIB, cpu_cores=1.5),
             storage=dict(bytes_per_frame=MIB, session_bytes=0))
    r.update(over)
    return r


BASE = dict(cpu_percent=5., capacity=32, ram_available_mib=60000., disk_free_bytes=500 * GIB,
            free_vram_bytes={A: 20 * GIB, B: 20 * GIB})
PARAMS = dict(reserve_bytes={A: 512 * MIB, B: 512 * MIB}, min_host_free_mib=4096, cpu_threshold=80,
              frames=1000, storage_floor_bytes=50 * GIB)


class KeyTests(unittest.TestCase):
    def test_only_explicit_version_markers_are_stripped(self):
        root = Path('/projects/film')
        for name in ('shot_010_v003.blend', 'shot_010-v3.blend', 'shot_010.V12.blend', 'shot_010.blend'):
            self.assertEqual(jp.job_key(root/name), 'path:' + str((root/'shot_010').resolve()), name)
        self.assertNotEqual(jp.job_key(root/'shot_010.blend'), jp.job_key(root/'shot_011.blend'))
        self.assertTrue(jp.job_key(root/'shot_010_003.blend').endswith('shot_010_003'))
        self.assertEqual(jp.job_key(root/'x_v2.blend', explicit='shot'), 'key:shot')

    def test_render_settings_are_part_of_the_match_key(self):
        self.assertEqual(match(), match())
        self.assertNotEqual(match()['glob'], match(samples=16)['glob'])

    def test_profile_identity_ignores_only_output_directory(self):
        first = dict(id='lease1', settings={'output_dir': '/out/one', 'samples': 8},
                     files=[{'path': '/scene.blend', 'sha256': 'abc'}])
        second = dict(id='lease2', settings={'output_dir': '/out/two', 'samples': 8},
                      files=[{'path': '/scene.blend', 'sha256': 'abc'}])
        self.assertEqual(jp.profile_identity(first), jp.profile_identity(second))
        changed = dict(second, files=[{'path': '/scene.blend', 'sha256': 'def'}])
        self.assertNotEqual(jp.profile_identity(first), jp.profile_identity(changed))
        self.assertNotEqual(first['id'], second['id'])


class StoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = jp.ProfileStore(tmp.name, keep=3)

    def test_exact_identity_wins_then_newest_related(self):
        self.store.write(record(identity_id='id1', layout={A: 4, B: 4}))
        self.store.write(record(identity_id='id2', layout={A: 5, B: 5}))
        kind, _, r, _ = self.store.lookup('key:shot', match(), 'id1')
        self.assertEqual((kind, r['layout'][A]), ('exact', 4))
        kind, _, r, _ = self.store.lookup('key:shot', match(), 'id9')
        self.assertEqual((kind, r['layout'][A]), ('related', 5))

    def test_profile_identity_matches_across_output_directories(self):
        self.store.write(record(identity_id='lease1', profile_identity_id='stable'))
        kind, _, _, _ = self.store.lookup('key:shot', match(), 'lease2', profile_identity_id='stable')
        self.assertEqual(kind, 'exact')
        kind, _, _, _ = self.store.lookup('key:shot', match(), 'lease2', profile_identity_id='changed')
        self.assertEqual(kind, 'related')

    def test_other_settings_are_rejected_and_corrupt_files_skipped(self):
        self.store.write(record())
        (self.store.folder('key:shot')/'99999999T999999-x-y.json').write_text('{broken')
        notes = []
        kind, _, _, rejected = self.store.lookup('key:shot', match(samples=16), 'id1', notes)
        self.assertIsNone(kind)
        self.assertEqual(rejected[0]['differs'], ['samples'])
        self.assertEqual(notes[0][0], 'PROFILE_RECORD_SKIPPED')

    def test_old_records_are_pruned(self):
        for i in range(5):
            self.store.write(record(identity_id='id%d' % i))
        self.assertEqual(len(list(self.store.folder('key:shot').glob('*.json'))), 3)


class PlanTests(unittest.TestCase):
    def test_converged_counts_become_ceilings_lower_bounds_keep_growing(self):
        r = record(converged={A: 'rule', B: 'limited'})
        p = jp.plan(r, match(), {A: 8, B: 8})
        self.assertEqual(p['seed'], {A: 5, B: 5})
        self.assertEqual(p['ceiling'], {A: 5, B: 8})

    def test_ceiling_state_is_converged_only_if_the_ceiling_did_not_rise(self):
        r = record(converged={A: 'ceiling', B: 'ceiling'}, ceilings={A: 5, B: 5})
        p = jp.plan(r, match(), {A: 5, B: 8})
        self.assertEqual(p['ceiling'], {A: 5, B: 8})

    def test_changed_gpu_starts_from_one(self):
        r = record()
        r['match_key'] = json.loads(json.dumps(r['match_key']))
        r['match_key']['devices'][B]['name'] = 'other'
        p = jp.plan(r, match(), {A: 8, B: 8})
        self.assertEqual(p['seed'], {A: 5, B: 1})
        self.assertEqual(p['source'][B], 'none')

    def test_user_layout_is_a_lower_bound(self):
        p = jp.plan(record(converged={A: 'user', B: 'user'}), match(), {A: 8, B: 8})
        self.assertEqual(p['ceiling'], {A: 8, B: 8})


class PreflightTests(unittest.TestCase):
    def run_preflight(self, **base):
        r = record()
        return jp.preflight(jp.plan(r, match(), {A: 8, B: 8}), r, dict(BASE, **base), PARAMS)

    def test_recorded_layout_fits(self):
        result = self.run_preflight()
        self.assertTrue(result['fits'])
        self.assertEqual(result['seed'], {A: 5, B: 5})

    def test_vram_shortfall_shrinks_only_that_gpu(self):
        # 3 workers x 2 GiB + 0.5 GiB reserve fit in 7 GiB, 4 do not.
        result = self.run_preflight(free_vram_bytes={A: 7 * GIB, B: 20 * GIB})
        self.assertEqual(result['seed'], {A: 3, B: 5})
        self.assertTrue(result['shrunk'])

    def test_cpu_shortfall_removes_workers_from_the_fullest_gpu(self):
        # 10 workers x 1.5 cores = 46.9 % of 32 cores; at 50 % base only 6 fit (78.1 %).
        result = self.run_preflight(cpu_percent=50.)
        self.assertEqual(sum(result['seed'].values()), 6)
        self.assertEqual(result['seed'], {A: 3, B: 3})
        self.assertTrue(result['fits'])

    def test_storage_shortfall_is_reported_not_shrunk(self):
        result = self.run_preflight(disk_free_bytes=10 * GIB)
        self.assertFalse(result['storage_ok'])
        self.assertEqual(result['seed'], {A: 5, B: 5})

    def test_missing_readings_do_not_block(self):
        result = self.run_preflight(cpu_percent=None, ram_available_mib=None, disk_free_bytes=None)
        self.assertTrue(result['fits'])


class SampleTests(unittest.TestCase):
    def test_base_load_takes_lowest_free_memory_and_cpu_mean_or_latest(self):
        readings = iter([None, 10., 20., 40.])
        free = iter([9, 7, 8])
        clock = iter([0., .5, 1., 1.6])

        class Sampler:
            cpus = set(range(10))

            def sample(self, pids):
                value = next(readings)
                return None if value is None else dict(host_busy=value / 10, capacity=10, seconds=.5)
        base = jp.sample_base_load(Sampler(), lambda: 1000., lambda b: next(free), [A], lambda: 5,
                                   seconds=1.5, sleep=lambda s: None, clock=lambda: next(clock))
        self.assertAlmostEqual(base['cpu_percent'], 40.)        # latest above the mean
        self.assertEqual(base['free_vram_bytes'], {A: 7})
        self.assertEqual(base['disk_free_bytes'], 5)


class RecordTests(unittest.TestCase):
    def summary(self, layout, caps=None, pressure=(), fps=None):
        return dict(profile_tail=dict(layout=layout, fps=fps or {b: 10. * n for b, n in layout.items()},
                                      window=[10., 70.]),
                    round_admission=dict(caps=caps or {}), pressure_gpus=list(pressure),
                    final_required_worker_bytes=dict.fromkeys(layout, 2 * GIB),
                    host_ram=dict(worker_peak_rss_bytes=GIB), cpu_admission=dict(steady_worker_cpu_cores=1.5))

    def test_states_follow_why_each_gpu_stopped(self):
        s = self.summary({A: 3, B: 4}, caps={A: 3})
        states = jp.converged_states(s, None, {A: 8, B: 4}, required=False)
        self.assertEqual(states, {A: 'rule', B: 'ceiling'})
        s = self.summary({A: 3, B: 2}, pressure=[B])
        self.assertEqual(jp.converged_states(s, None, {A: 8, B: 8}, False), {A: 'limited', B: 'limited'})
        self.assertEqual(jp.converged_states(s, None, {A: 8, B: 8}, True), {A: 'user', B: 'user'})

    def test_seeded_converged_gpu_keeps_its_state_unless_drifted(self):
        old = record(layout={A: 5, B: 5})                  # 50 fps per GPU = 10 per worker
        p = jp.plan(old, match(), {A: 8, B: 8})
        s = self.summary({A: 5, B: 5}, fps={A: 52., B: 30.})
        # The configured ceilings remain 8 even though seeded rule caps are 5.
        new = jp.build_record('key:shot', match(), 'id2', s, p, {A: 8, B: 8}, False, old, 25., {}, 'm')
        self.assertEqual(new['converged'], {A: 'rule', B: 'limited'})   # B per-worker fps -40 %
        self.assertTrue(new['drift'][B]['drifted'])
        self.assertEqual(new['per_worker'], dict(peak_rss_bytes=GIB, cpu_cores=1.5))
        shrunk = self.summary({A: 4, B: 5}, fps={A: 40., B: 50.})
        states = jp.converged_states(shrunk, p, {A: 8, B: 8}, False)
        self.assertEqual(states, {A: 'limited', B: 'rule'})


class ShortRunTests(unittest.TestCase):
    def test_short_run_keeps_the_seeded_layout_unless_a_guard_intervened(self):
        old = record(layout={A: 5, B: 5}, converged={A: 'rule', B: 'limited'})
        p = jp.plan(old, match(), {A: 8, B: 8})
        s = RecordTests.summary(None, {A: 5, B: 4}, fps={A: None, B: None})
        s['profile_tail']['window'] = None
        new = jp.build_record('key:shot', match(), 'id2', s, p, {A: 8, B: 8}, False, old, 25., {}, 'm',
                              seed={A: 5, B: 5})
        self.assertEqual(new['layout'], {A: 5, B: 5})
        self.assertEqual(new['converged'], {A: 'rule', B: 'limited'})
        self.assertEqual(new['unreached_seed'], [B])
        self.assertEqual(new['per_gpu'][B]['fps'], 50.)            # carried from the profile used
        self.assertEqual(new['per_gpu'][A]['fps'], 50.)            # no steady window: last known value
        s = RecordTests.summary(None, {A: 5, B: 4}, pressure=[B])
        new = jp.build_record('key:shot', match(), 'id2', s, p, {A: 8, B: 8}, False, old, 25., {}, 'm',
                              seed={A: 5, B: 5})
        self.assertEqual(new['layout'][B], 4)                    # a guard retired it: record what held


class PrepareTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.opts = SimpleNamespace(
            profile='auto', profile_store=str(self.root/'store'), profile_key='shot', reconverge=False,
            min_host_free_mib=4096, cpu_admission_threshold=80, profile_storage_floor_gib=50,
            profile_drift_percent=25., gpu_worker_layout={A: 8, B: 8}, min_free=512, estimate_bytes=0,
            worker_vram_reserve_bytes=512 * MIB, worker_scale_up_seconds=0, worker_scale_down_seconds=3,
            worker_cooldown_seconds=0, require_layout=False)
        self.admission = configured_admission(self.opts, POLICY)

    def prepare(self, **base):
        values = dict(BASE, **base)

        class Sampler:
            cpus = set(range(32))

            def sample(self, pids):
                return dict(host_busy=values['cpu_percent'] * .32, capacity=32, seconds=.5)
        return prepare_profile(self.opts, POLICY, self.root/'shot_v002.blend', self.root/'out', EFFECTIVE,
                               DISCOVERY, 'id2', range(1000), self.admission, sampler=Sampler(),
                               memory=lambda: values['ram_available_mib'],
                               free_vram=lambda b: values['free_vram_bytes'][b],
                               disk_free=lambda: values['disk_free_bytes'], sleep=lambda s: None, seconds=0)

    def test_matching_profile_seeds_and_caps_the_run(self):
        jp.ProfileStore(self.opts.profile_store).write(record(converged={A: 'rule', B: 'limited'}))
        state, admission = self.prepare()
        self.assertEqual(state['lookup'], 'related')
        self.assertEqual(state['seed'], {A: 5, B: 5})
        self.assertEqual(admission.layout, {A: 5, B: 8})
        self.assertFalse(admission.required)

    def test_no_profile_leaves_the_run_unchanged_unless_required(self):
        state, admission = self.prepare()
        self.assertIsNone(state['lookup'])
        self.assertIs(admission, self.admission)
        self.opts.profile = 'require'
        with self.assertRaises(ValueError):
            self.prepare()

    def test_storage_shortfall_stops_before_launch(self):
        jp.ProfileStore(self.opts.profile_store).write(record())
        with self.assertRaisesRegex(ValueError, 'storage'):
            self.prepare(disk_free_bytes=GIB)

    def test_reconverge_ignores_the_layout_and_off_ignores_profiles(self):
        jp.ProfileStore(self.opts.profile_store).write(record())
        self.opts.reconverge = True
        state, admission = self.prepare()
        self.assertEqual(state['lookup'], 'related')
        self.assertIs(admission, self.admission)
        self.opts.profile = 'off'
        self.assertEqual(self.prepare()[0], dict(mode='off'))

    def test_complete_run_writes_a_record_and_incomplete_does_not(self):
        state, _ = self.prepare()
        frame = self.root/'f.png'
        frame.write_bytes(b'x' * 100)
        ledger = SimpleNamespace(done={1: dict(path=str(frame))})
        session = self.root/'session'
        session.mkdir()
        summary = dict(worker_admission=RecordTests.summary(None, {A: 3, B: 2}, caps={A: 3, B: 2}))
        self.assertIsNone(write_profile(self.opts, state, summary, ledger, session, self.root, 'id2', False))
        path = write_profile(self.opts, state, summary, ledger, session, self.root, 'id2', True)
        written = json.loads(Path(path).read_text())
        self.assertEqual(written['layout'], {A: 3, B: 2})
        self.assertEqual(written['converged'], {A: 'rule', B: 'rule'})
        self.assertEqual(written['storage']['bytes_per_frame'], 100)
        state, _ = self.prepare()
        self.assertEqual(state['lookup'], 'exact')


if __name__ == '__main__':
    unittest.main()
