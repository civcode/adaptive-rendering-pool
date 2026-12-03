import unittest
from arp.render_capacity import is_hip_oom, memory_bytes, parse_process_memory, capacity_refusal


class CapacityTests(unittest.TestCase):
    def test_explicit_hip_oom_only(self):
        for message in ('HIP error: Out of memory', 'hipErrorOutOfMemory'):
            self.assertTrue(is_hip_oom(RuntimeError(message)))
        for message in ('out of memory', 'HIP illegal address', 'HIP error: Out of memory; GPU reset'):
            self.assertFalse(is_hip_oom(RuntimeError(message)))

    def test_units_and_identity(self):
        self.assertEqual(memory_bytes(123), 123)
        self.assertEqual(memory_bytes({'value': 12, 'unit': 'MiB'}), 12*2**20)
        self.assertIsNone(memory_bytes({'value': 12, 'unit': 'unknown'}))
        listing = [{'gpu': 0, 'bdf': '0000:03:00.0'}, {'gpu': 1, 'bdf': '0000:07:00.0'}]
        data = [{'gpu': 0, 'process_list': [{'process_info': {'pid': 10, 'memory_usage': {'vram_mem': 123}}}]},
                {'gpu': 1, 'process_list': []}]
        self.assertEqual(parse_process_memory(listing, data), {'0000:03:00.0': {10: 123}, '0000:07:00.0': {}})

    def test_refusal_provenance(self):
        owned = dict(worker='w', pid=10, bdf='0000:03:00.0', identity='i', token=1)
        row = dict(owned, kind='hip-oom', detail='HIP error: Out of memory')
        self.assertTrue(capacity_refusal(row, **owned, returncode=1))
        self.assertFalse(capacity_refusal(row, **owned, returncode=-11))
        for key in owned:
            self.assertFalse(capacity_refusal(dict(row, **{key: 'wrong'}), **owned, returncode=1))
        self.assertFalse(capacity_refusal(dict(row, kind='unknown'), **owned, returncode=1))
        self.assertFalse(capacity_refusal(dict(row, detail='unknown GPU error'), **owned, returncode=1))
        reading = dict(bdf=owned['bdf'], unit='MiB', free=400, minimum_requested=512, passes=False)
        row = dict(owned, kind='batch-preflight', detail=reading)
        self.assertTrue(capacity_refusal(row, **owned, returncode=0))
        self.assertFalse(capacity_refusal(dict(row, detail=dict(reading, free=512)), **owned, returncode=0))
        self.assertFalse(capacity_refusal(dict(row, detail=dict(reading, unit='unknown')), **owned, returncode=0))

    def test_optix_refusal_requires_device_evidence(self):
        owned = dict(worker='w', pid=10, bdf='0000:04:00.0', identity='i', token=7, backend='OPTIX')
        row = dict(owned, kind='optix-oom', detail='CUDA_ERROR_OUT_OF_MEMORY')
        self.assertTrue(capacity_refusal(row, **owned, returncode=0))
        for extra in (dict(backend='HIP'), dict(token=0), dict(identity='foreign'),
                      dict(detail='CUDA_ERROR_OUT_OF_MEMORY; NVRM Xid'), dict(detail='host out of memory')):
            self.assertFalse(capacity_refusal(dict(row, **extra), **owned, returncode=0))
        reading = dict(bdf=owned['bdf'], backend='nvidia', unit='MiB', free=511,
                       minimum_requested=512, passes=False)
        self.assertTrue(capacity_refusal(dict(owned, kind='batch-preflight', detail=reading),
                                        **owned, returncode=0))
        self.assertFalse(capacity_refusal(dict(owned, kind='launch-preflight', detail=reading),
                                         **owned, returncode=0))


class CachedProcessSnapshotTests(unittest.TestCase):
    def test_listing_reused_and_failures_drop_the_cache(self):
        import subprocess
        from arp.render_capacity import process_vram_snapshot
        from arp.render_scheduler import AmdListing
        listing = '[{"gpu": 0, "bdf": "0000:03:00.0"}]'
        process = ('[{"gpu": 0, "process_list": [{"process_info": {"pid": 42, '
                   '"memory_usage": {"vram_mem": {"value": 1048576, "unit": "B"}}}}]}]')
        calls, state = [], {'fail': False}

        def run(args, **kwargs):
            calls.append(args[1])
            if state['fail']:
                raise subprocess.TimeoutExpired(args, 3)
            return type('R', (), {'stdout': listing if args[1] == 'list' else process})()
        cache = AmdListing()
        for _ in range(3):
            self.assertEqual(process_vram_snapshot(run, listing=cache), {'0000:03:00.0': {42: 2**20}})
        self.assertEqual((calls.count('list'), calls.count('process')), (1, 3))
        state['fail'] = True
        self.assertIsNone(process_vram_snapshot(run, listing=cache))
        self.assertIsNone(cache.rows)                     # re-list after a failure
        state['fail'] = False
        process_vram_snapshot(run, listing=cache)
        self.assertEqual(calls.count('list'), 2)


class InstalledAmdSmiSchemaTests(unittest.TestCase):
    """Schema captured from the installed AMDSMI Tool 27.1.0 on the workstation."""

    LISTING = [dict(gpu=0, bdf='0000:03:00.0', uuid='e3...', node_id=1, partition_id=0),
               dict(gpu=1, bdf='0000:07:00.0', uuid='2f...', node_id=2, partition_id=0),
               dict(gpu=2, bdf='0000:7e:00.0', uuid='00...', node_id=3, partition_id=0)]

    def data(self):
        def gpu(index, entries):
            return dict(gpu=index, process_list=entries)
        def process(pid, name, vram, gtt):
            return dict(process_info=dict(
                name=name, pid=pid,
                memory_usage=dict(gtt_mem=dict(value=gtt, unit='B'), cpu_mem=dict(value=0, unit='B'),
                                  vram_mem=dict(value=vram, unit='B')),
                mem_usage=dict(value=vram + gtt, unit='B'),
                usage=dict(gfx=dict(value=0, unit='ns'), enc=dict(value=0, unit='ns')),
                sdma_usage=dict(value=0, unit='us'), cu_occupancy='N/A',
                evicted_time=dict(value=1586, unit='ms')))
        return [gpu(0, [process(21046, '/…/external-vision-hip', 1388316000, 8240000),
                        process(21225, '/…/external-compute', 20008836000, 8284000)]),
                gpu(1, [process(21232, '/…/external-cuda', 24911667200, 9000000)]),
                # The iGPU reports a kernel-only process as a bare name, not a record.
                gpu(2, [dict(process_info='amdgpu_cs'), 'legacy-kernel-entry'])]

    def test_installed_schema_parses_and_skips_unattributable_entries(self):
        parsed = parse_process_memory(self.LISTING, self.data())
        self.assertEqual(sorted(parsed), ['0000:03:00.0', '0000:07:00.0', '0000:7e:00.0'])
        self.assertEqual(sorted(parsed['0000:03:00.0']), [21046, 21225])
        self.assertEqual(parsed['0000:03:00.0'][21046], 1388316000)     # explicit B units
        self.assertEqual(parsed['0000:03:00.0'][21225], 20008836000)
        self.assertEqual(parsed['0000:07:00.0'], {21232: 24911667200})
        self.assertEqual(parsed['0000:7e:00.0'], {})                    # present but unattributable

    def test_units_and_ambiguity_stay_strict(self):
        self.assertEqual(memory_bytes(dict(value=2048, unit='MiB')), 2048*2**20)
        self.assertEqual(memory_bytes(dict(value=2048, unit='MB')), 2048*2**20)  # amd-smi labels are binary
        self.assertEqual(memory_bytes(dict(value=2048, unit='petabytes')), None)
        self.assertEqual(memory_bytes(1234), 1234)
        entry = dict(process_info=dict(pid=7, memory_usage={}))
        self.assertEqual(parse_process_memory([dict(gpu=0, bdf='0000:03:00.0')],
                                              [dict(gpu=0, process_list=[entry])]),
                         {'0000:03:00.0': {7: None}})                   # unknown size, not absent
        with self.assertRaises(ValueError):
            parse_process_memory([dict(gpu=0, bdf='0000:03:00.0')],
                                 [dict(gpu=0, process_list=[dict(process_info=dict(pid=0))])])
        with self.assertRaises(ValueError):
            parse_process_memory([dict(gpu=0, bdf='0000:03:00.0')],
                                 [dict(gpu=0, process_list=[dict(process_info=dict(pid='not-a-pid'))])])
