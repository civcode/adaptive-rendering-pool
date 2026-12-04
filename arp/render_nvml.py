"""Read-only NVIDIA GPU utilization and power through NVML (libnvidia-ml, installed with the driver).

Same library nvidia-smi uses, called in-process through ctypes, so a reading costs
microseconds instead of a subprocess. Nothing is installed or configured; if the
library or a device handle is unavailable, `available` is False (or `read` returns
None for that GPU) and the caller falls back or fails closed.

`utilization.gpu` is the percent of time over NVML's last sample period (1/6 s to
1 s depending on the product) during which one or more kernels ran.
"""
import ctypes
import re

NVML_SUCCESS = 0
LIBRARY = 'libnvidia-ml.so.1'
BDF = re.compile(r'[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]')


class Utilization(ctypes.Structure):
    _fields_ = [('gpu', ctypes.c_uint), ('memory', ctypes.c_uint)]


class NvmlUtilization:
    def __init__(self, bdfs, loader=ctypes.CDLL):
        self.handles, self.error, self.lib = {}, None, None
        bdfs = sorted(set(bdfs))
        if not bdfs:
            self.error = 'no NVIDIA devices'
            return
        try:
            lib = loader(LIBRARY)
            init = getattr(lib, 'nvmlInit_v2')
            if init() != NVML_SUCCESS:
                raise OSError('nvmlInit_v2 failed')
            self.lib = lib
            for bdf in bdfs:
                if not BDF.fullmatch(bdf):
                    raise ValueError('invalid BDF ' + bdf)
                handle = ctypes.c_void_p()
                code = lib.nvmlDeviceGetHandleByPciBusId_v2(bdf.encode(), ctypes.byref(handle))
                if code != NVML_SUCCESS or not handle.value:
                    raise OSError('no NVML handle for %s (code %s)' % (bdf, code))
                self.handles[bdf] = handle
        except (OSError, AttributeError, ValueError, TypeError) as exc:
            self.error = str(exc)
            self.handles = {}
            self.close()

    @property
    def available(self):
        return bool(self.handles)

    def read(self, bdf):
        """GPU utilization percent for `bdf`, or None if unreadable."""
        handle = self.handles.get(bdf)
        if handle is None:
            return None
        rates = Utilization()
        try:
            code = self.lib.nvmlDeviceGetUtilizationRates(handle, ctypes.byref(rates))
        except (OSError, AttributeError, TypeError):
            return None
        if code != NVML_SUCCESS or not 0 <= rates.gpu <= 100:
            return None
        return float(rates.gpu)

    def read_power(self, bdf):
        """Board power draw in watts for `bdf` (nvmlDeviceGetPowerUsage, milliwatts), or None."""
        handle = self.handles.get(bdf)
        if handle is None:
            return None
        milliwatts = ctypes.c_uint()
        try:
            code = self.lib.nvmlDeviceGetPowerUsage(handle, ctypes.byref(milliwatts))
        except (OSError, AttributeError, TypeError):
            return None
        if code != NVML_SUCCESS:
            return None
        return milliwatts.value / 1000.

    def close(self):
        lib, self.lib, self.handles = self.lib, None, {}
        if lib is not None:
            try:
                lib.nvmlShutdown()
            except (OSError, AttributeError, TypeError):
                pass
