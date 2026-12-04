"""Mixed ARP supervisor/worker protocol tests; no GPU or inference is used."""
import tempfile
import time
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from pathlib import Path

from arp import render_scheduler as rs
from arp.render_elastic import WorkerAdmission
from arp.render_pool_host import arp_layout_policy, SafetyWatch
from tests.arp_sim import A, N, FLOOR, Harness, Safety, opts

NV_FLOOR = 512 * 2**20
POLICY = {'devices': [dict(name='HIP', bdf=A, backend='HIP', vendor='amd'),
                      dict(name='OptiX', bdf=N, backend='OPTIX', vendor='nvidia')]}


class MixedTests(unittest.TestCase):
    def run_mixed(self, kind=None, frame=None, missing=False, only=False, fault=False, release=True, exact=False,
                  busy=None, gate=None, nvml=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        h = Harness(Path(tmp.name))
        layout = {N: 1} if only else {A: 1, N: 1}
        floor = {b: NV_FLOOR if b == N else FLOOR for b in layout}
        c = WorkerAdmission(layout, 0, FLOOR, floor, up=0, cooldown=.01,
                            calibration_groups={b: b for b in layout}, optional_devices={N}, required=exact)
        c.progress_timeout = 1.
        h.knob = lambda key, i: (kind, frame) if key == N+'#1' else (None, None)
        def free(b):
            base = 20_000_000_000 if b == N else 13_000_000_000
            if b == N and not release and any(w.process.returncode is not None for w in h.workers_by_bdf(N)):
                base -= 512_000_000
            return base-h.resident_bytes(b, per_worker=2_000_000_000 if b == N else 3_000_000_000)
        def nv():
            start = time.monotonic()
            if missing is True or (missing == 'active' and h.workers_by_bdf(N)):
                raise OSError('simulated unavailable GPU query')
            live = {w.process.pid: 2_000_000_000 for w in h.workers_by_bdf(N)
                    if w.process.returncode is None and w.process.frames}
            return dict(started=start, finished=time.monotonic(),
                        inventory={N: dict(uuid='fake-stable', free_bytes=free(N))},
                        compute_processes={N: live})
        def probe(policy, minimum, note):
            devices = {d.bdf: (d, {'free_mib': 10000}) for d in map(rs.Device.from_config, policy['devices'])}
            return devices, {b: v for b, v in (busy or {}).items() if b in devices}
        class SimSafety(Safety):
            def check(self, devices):
                return 'simulated NVRM Xid' if fault and h.workers_by_bdf(N) else None
        ledger, s = h.run(opts(layout=layout, gpu_admission=gate), free, n=60, process_probe=h.processes,
                          policy=POLICY, device_probe=probe, nvidia_probe=nv,
                          admission_obj=c, safety=SimSafety(),
                          **({'nvml_factory': nvml} if nvml else {}))
        self.assertTrue(all(w.process.returncode is not None for w in h.spawned))
        self.assertFalse(ledger.leases)
        return h, ledger, s

    def test_scoped_policy_preserves_explicit_gpu_selection(self):
        measurements = {'nvidia': [{'bdf': N, 'free_mib': 10000, 'unit': 'MiB'}]}
        allowed, _ = rs.eligibility(arp_layout_policy(POLICY, {N}), measurements)
        self.assertEqual([d.bdf for d, _, _ in allowed], [N])
        self.assertFalse(rs.eligibility(arp_layout_policy(POLICY, {A}), measurements)[0])

    def test_nvidia_utilization_comes_from_the_probe_and_amd_from_sysfs(self):
        import json
        gate = dict(threshold=90., window=.05)
        unavailable = lambda bdfs: SimpleNamespace(available=False, error='no NVML', close=lambda: None)
        h, ledger, s = self.run_mixed(busy={N: 97.}, gate=gate, nvml=unavailable)
        self.assertIsNone(s['stop'])
        admission = s['worker_admission']
        self.assertTrue(admission['gpu_admission']['enabled'])
        rows = [json.loads(line) for line in Path(admission['gpu_admission']['samples']).read_text().splitlines()]
        self.assertTrue(any(r['bdf'] == N and r['source'] == 'nvidia-smi' and r['percent'] == 97. for r in rows))
        self.assertTrue(any(r['bdf'] == A and r['source'] == 'amdgpu sysfs' for r in rows))
        self.assertEqual(admission['gpu_admission']['nvidia_source'], 'nvidia-smi')

    def test_nvidia_utilization_from_nvml_when_available(self):
        import json
        closed = []
        class Nvml:
            available, error = True, None
            def __init__(self, bdfs):
                self.bdfs = set(bdfs)
            def read(self, bdf):
                return 41. if bdf in self.bdfs else None
            def read_power(self, bdf):
                return 123.5 if bdf in self.bdfs else None
            def close(self):
                closed.append(True)
        h, ledger, s = self.run_mixed(busy={N: 97.}, gate=dict(threshold=90., window=.05), nvml=Nvml)
        self.assertIsNone(s['stop'])
        gate = s['worker_admission']['gpu_admission']
        self.assertEqual((gate['nvidia_source'], gate['nvidia_sample_interval_seconds']), ('nvml', .5))
        rows = [json.loads(line) for line in Path(gate['samples']).read_text().splitlines()]
        nvidia = [r for r in rows if r['bdf'] == N]
        self.assertTrue(nvidia)
        self.assertTrue(all(r['source'] == 'nvml' and r['percent'] == 41. for r in nvidia))  # probe's 97 unused
        self.assertTrue(all(r['power_w'] == 123.5 and 'workers' in r and 'warm_workers' in r for r in nvidia))
        self.assertEqual(closed, [True])

    def test_separate_memory_calibration(self):
        h, ledger, s = self.run_mixed()
        self.assertIsNone(s['stop'])
        self.assertEqual({r['backend'] for r in ledger.done.values()}, {'HIP', 'OPTIX'})
        a = s['worker_admission']
        self.assertEqual(a['final_required_worker_bytes'], {A: 3_000_000_000, N: 2_000_000_000})
        events = h.events(s)
        start = next(e for e in events if e['action']=='spawn' and e['bdf']==A)
        self.assertEqual(start['estimated_worker_bytes'], 0)
        self.assertTrue(any(e['action']=='memory-estimate' and e['bdf']==N and e['seconds']<start['seconds'] for e in events))

    def test_optix_refusals_do_not_interrupt_healthy_peer(self):
        for kind, frame in [('launch-preflight', None), ('batch-preflight', None),
                            ('optix-configure-oom', None), ('optix-oom', 3)]:
            with self.subTest(kind=kind):
                h, ledger, s = self.run_mixed(kind, frame)
                self.assertIsNone(s['stop'])
                self.assertEqual(len(ledger.done), 60)
                self.assertEqual(len({f for _,f in h.rendered}), len(h.rendered))
                self.assertFalse(ledger.failures)
                self.assertEqual(len(h.events(s,'capacity-refusal')), 1)
                self.assertEqual(len(h.events(s,'capacity-release-confirmed')), 1)
                self.assertEqual(len(h.workers_by_bdf(N)), 1)
                if kind == 'optix-oom':
                    exit_row = next(e for e in h.events(s,'exit') if e['bdf']==N)
                    self.assertGreaterEqual(exit_row['completed'], 2)
                    self.assertTrue(exit_row['requeued'])

    def test_unavailable_inactive_optix_does_not_block_hip(self):
        _, ledger, s = self.run_mixed(missing=True)
        self.assertIsNone(s['stop'])
        self.assertEqual({r['bdf'] for r in ledger.done.values()}, {A})
        with patch('arp.render_elastic.TELEMETRY_GRACE_SECONDS', 0.):
            _, _, s = self.run_mixed(missing='active')
        self.assertIn('telemetry unavailable', s['stop'])

    def test_exact_mixed_and_nvidia_only_warm_and_keep_the_layout(self):
        for only in (False, True):
            with self.subTest(only=only):
                h, ledger, s = self.run_mixed(only=only, exact=True)
                self.assertIsNone(s['stop'])
                self.assertTrue(s['worker_admission']['exact_layout_satisfied'])
                self.assertEqual(len(ledger.done), 60)
                self.assertEqual({w.device.bdf for w in h.spawned}, {N} if only else {A, N})

    def test_exact_cannot_silently_render_on_hip_after_optix_refusal(self):
        h, ledger, s = self.run_mixed('optix-configure-oom', exact=True)
        self.assertIn('required layout unsatisfied', s['stop'])
        self.assertFalse(s['worker_admission']['exact_layout_satisfied'])
        self.assertEqual(len(h.events(s, 'capacity-refusal')), 1)
        self.assertLess(len(ledger.done), 60)

    def test_no_fake_release_or_retry_at_unchanged_headroom(self):
        h, ledger, s = self.run_mixed('optix-configure-oom', release=False)
        self.assertEqual(len(ledger.done), 60)
        self.assertIsNone(s['stop'])  # all frames validated; reported, not failed
        self.assertTrue(s['worker_admission']['unconfirmed_refusal_pids'])
        self.assertEqual(s['worker_admission']['unconfirmed_releases'], [N])
        self.assertEqual(len(h.workers_by_bdf(N)), 1)

    def test_exhaustion_unknown_exit_and_xid(self):
        _, _, s = self.run_mixed('optix-configure-oom', only=True)
        self.assertIn('no GPU worker fits', s['stop'])
        _, _, s = self.run_mixed('unknown-error')
        self.assertIn('exited before pool completion', s['stop'])
        self.assertEqual(s['worker_admission']['capacity_refusals'], 0)
        _, _, s = self.run_mixed(fault=True)
        self.assertTrue(s['stop'].startswith('Stopped (safety)'))
        self.assertIsNotNone(SafetyWatch.fault.search('NVRM: Xid (PCI:0000:04:00): 79'))
