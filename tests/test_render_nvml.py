import ctypes
import unittest

from arp.render_nvml import NvmlUtilization

N = '0000:04:00.0'


class FakeNvml:
    """Stands in for libnvidia-ml: same call shapes, values set through byref."""
    def __init__(self, init=0, handles=None, util=None):
        self.init_code, self.handles, self.util = init, handles or {N: 7}, dict(util or {N: 63})
        self.shutdowns = 0

    def __call__(self, name):
        if name != 'libnvidia-ml.so.1':
            raise OSError('wrong library ' + name)
        return self

    def nvmlInit_v2(self):
        return self.init_code

    def nvmlDeviceGetHandleByPciBusId_v2(self, bus, handle):
        value = self.handles.get(bus.decode())
        if value is None:
            return 6  # NVML_ERROR_NOT_FOUND
        handle._obj.value = value
        return 0

    def nvmlDeviceGetUtilizationRates(self, handle, rates):
        bdf = next(b for b, v in self.handles.items() if v == handle.value)
        value = self.util.get(bdf)
        if value is None:
            return 999
        rates._obj.gpu = value
        return 0

    def nvmlDeviceGetPowerUsage(self, handle, milliwatts):
        milliwatts._obj.value = 187456
        return 0

    def nvmlShutdown(self):
        self.shutdowns += 1
        return 0


class NvmlTests(unittest.TestCase):
    def test_reads_utilization_by_exact_bdf(self):
        lib = FakeNvml()
        nvml = NvmlUtilization({N}, loader=lib)
        self.assertTrue(nvml.available)
        self.assertEqual(nvml.read(N), 63.)
        self.assertIsNone(nvml.read('0000:05:00.0'))
        self.assertAlmostEqual(nvml.read_power(N), 187.456)
        nvml.close()
        self.assertEqual(lib.shutdowns, 1)
        self.assertFalse(nvml.available)
        self.assertIsNone(nvml.read(N))

    def test_failed_reading_is_none(self):
        lib = FakeNvml(util={N: None})
        self.assertIsNone(NvmlUtilization({N}, loader=lib).read(N))

    def test_unavailable_library_init_or_device(self):
        def missing(name):
            raise OSError('libnvidia-ml.so.1: cannot open shared object file')
        for loader in (missing, FakeNvml(init=1), FakeNvml(handles={'0000:09:00.0': 3})):
            with self.subTest(loader=loader):
                nvml = NvmlUtilization({N}, loader=loader)
                self.assertFalse(nvml.available)
                self.assertTrue(nvml.error)
                self.assertIsNone(nvml.read(N))
        lib = FakeNvml(handles={'0000:09:00.0': 3})
        NvmlUtilization({N}, loader=lib)
        self.assertEqual(lib.shutdowns, 1)   # initialised, then shut down again

    def test_no_devices_does_not_load_the_library(self):
        def loader(name):
            raise AssertionError('must not load')
        self.assertFalse(NvmlUtilization(set(), loader=loader).available)

    def test_rejects_malformed_bdf(self):
        self.assertFalse(NvmlUtilization({'04:00.0'}, loader=FakeNvml()).available)


if __name__ == '__main__':
    unittest.main()
