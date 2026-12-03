import unittest
from types import SimpleNamespace
from arp.render_devices import select_device


class SelectionTests(unittest.TestCase):
    def test_exact_pci_and_backend(self):
        devices = [SimpleNamespace(type='HIP', id='HIP_AMD_0000:03:00'),
                   SimpleNamespace(type='HIP', id='HIP_AMD_0000:07:00'),
                   SimpleNamespace(type='CPU', id='CPU')]
        self.assertIs(select_device(devices, 'HIP', '0000:07:00.0'), devices[1])
        with self.assertRaises(RuntimeError): select_device(devices, 'OPTIX', '0000:07:00.0')
        with self.assertRaises(ValueError): select_device(devices, 'HIP', '0000:07:00.1')
        with self.assertRaises(ValueError): select_device(devices, 'BAD', '0000:07:00.0')
        with self.assertRaises(RuntimeError): select_device(devices + [devices[1]], 'HIP', '0000:07:00.0')
        with self.assertRaises(RuntimeError): select_device([SimpleNamespace(type='HIP', id='X0000:07:000')], 'HIP', '0000:07:00.0')


class MappedRuntimeLibraryTests(unittest.TestCase):
    def test_reports_gpu_runtime_and_oidn_modules_once(self):
        import tempfile
        from arp.render_devices import mapped_runtime_libraries
        lines = [
            '7f00-7f01 r--p 00000000 08:01 1 /opt/arp-hip-6.4.4/opt/rocm-6.4.4/lib/libamdhip64.so.6.4.60404',
            '7f01-7f02 r-xp 00001000 08:01 1 /opt/arp-hip-6.4.4/opt/rocm-6.4.4/lib/libamdhip64.so.6.4.60404',
            '7f02-7f03 r-xp 00000000 08:01 2 /opt/blender/lib/libOpenImageDenoise_device_hip.so.2.3.3',
            '7f03-7f04 r-xp 00000000 08:01 3 /usr/lib/x86_64-linux-gnu/libc.so.6',
            '7f04-7f05 rw-p 00000000 00:00 0 ',
            '7f05-7f06 rw-p 00000000 00:00 0 [heap]',
        ]
        with tempfile.NamedTemporaryFile('w', suffix='maps') as f:
            f.write('\n'.join(lines) + '\n')
            f.flush()
            self.assertEqual(mapped_runtime_libraries(f.name), [
                '/opt/arp-hip-6.4.4/opt/rocm-6.4.4/lib/libamdhip64.so.6.4.60404',
                '/opt/blender/lib/libOpenImageDenoise_device_hip.so.2.3.3'])
