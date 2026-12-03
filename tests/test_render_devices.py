import unittest
from types import SimpleNamespace
from showcase.render_devices import select_device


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
