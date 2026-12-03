"""Pure helpers for fail-closed Cycles device selection."""
import os
import re

_BDF = re.compile(r"[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.0")


def select_device(devices, backend, bdf):
    """Return the unique matching Cycles device, without enabling anything.

    Blender 4.5 Cycles IDs omit the PCI function, so only function 0 is
    provable. Require a complete BDF and exact bus/slot token, not a prefix.
    """
    if backend not in {"OPTIX", "HIP", "CUDA"} or not _BDF.fullmatch(bdf or ""):
        raise ValueError("unsupported backend or unprovable PCI BDF")
    pci = re.compile(r"(?<![0-9a-f:])" + re.escape(bdf[:-2].lower()) + r"(?![0-9a-f:])")
    matches = [d for d in devices if d.type == backend and pci.search(d.id.lower())]
    if len(matches) != 1:
        raise RuntimeError("no unique Cycles device for exact PCI bus and slot")
    return matches[0]


RUNTIME_LIBRARIES = ('libamdhip64', 'libhsa-runtime64', 'libamd_comgr', 'libOpenImageDenoise', 'libcuda.', 'libnvoptix')


def mapped_runtime_libraries(maps='/proc/self/maps'):
    """GPU runtime and OpenImageDenoise libraries mapped into this process (resolved paths)."""
    found = set()
    with open(maps) as handle:
        for line in handle:
            path = line.split(None, 5)[5].strip() if len(line.split(None, 5)) == 6 else ''
            if path.startswith('/') and any(name in os.path.basename(path) for name in RUNTIME_LIBRARIES):
                found.add(path)
    return sorted(found)
