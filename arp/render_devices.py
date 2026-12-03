"""Pure helpers for fail-closed Cycles device selection."""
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
