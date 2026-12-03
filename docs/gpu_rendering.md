# GPU discovery, preflight and safety

ARP supports Linux, Blender 4.5 LTS and Cycles HIP (AMD) and OptiX (NVIDIA). It selects enabled devices by canonical function-zero PCI BDF and exact backend. Neither GPU discovery nor VRAM measurements are resource reservations. No CPU renderer, separate CUDA backend, fallback, encoding or resume is provided.

## Portable device policy

Run `arp --discover-devices` alone to emit a version 5 JSON policy. It independently queries `amd-smi list --json` and `nvidia-smi --query-gpu=pci.bus_id,name --format=csv,noheader,nounits`, normalizes PCI domains and rejects malformed or ambiguous vendor inventories. Warnings are written to stderr, JSON to stdout; if no candidate can be identified, the exit code is nonzero. Discovery never loads Blender or renders, and does not modify any files.

All discovered devices are initially disabled because vendor enumeration alone cannot distinguish every integrated/shared-memory GPU or prove Cycles compatibility. Review the hardware, exclude integrated/unsupported devices and enable only intended discrete GPUs. Set any higher per-device floor in the reviewed policy. Device addresses are not hardcoded in the distributed default. Set `--config` to the reviewed JSON or use the per-user configuration path; absent a reviewed policy, rendering fails closed.

A live probe checks configured device identity, enablement and measured free VRAM. All policy and CLI memory values are binary MiB. Sources: `amd-smi metric --mem-usage` labels its values "MB" but computes `bytes // 2**20` (binary MiB, rounded down; checked in the AMD SMI CLI source), and `amd-smi process` reports VRAM in bytes; `nvidia-smi` reports MiB; amdgpu sysfs reports bytes. The effective floor is the stricter of the per-device floor and the job reserve, including upward rounding when invoking the worker preflight. The default reserve is 1024 MiB (1,073,741,824 bytes); it is raised when needed so it stays at least 256 MiB above every selected device floor. Worker admission also requires learned or configured per-worker demand, fresh CPU observations and stable headroom. Unknown or invalid measurements never authorize launch.

## Read-only checks

Use `arp --config render-policy.json --scene scene.blend --output-dir out/check --frames 1-12 --dry-run` to inspect a scene and current candidates without rendering or creating output. Dry-run is not proof of successful worker startup. Inspect `nvidia-smi`, `amd-smi metric --mem-usage --temperature`, `amd-smi process --general` and `free -h` as appropriate before GPU work. Do not interrupt unrelated workloads.

For a direct single-device memory snapshot (not a rendering command):

```sh
python -m arp.gpu_preflight --backend nvidia --bdf 0000:01:00.0 --min-free 512
```

Replace the BDF and backend with the actual local device. `--min-free` in this low-level utility is MiB for both vendors, like the public ARP interface. It checks exact PCI identity and valid memory totals and exits nonzero when the requested free-memory threshold is not met. On NVIDIA, worker launch and batch checks also bind the expected GPU UUID and verify the actual Cycles device; see [NVIDIA identity and recovery](nvidia_arp_telemetry.md).

## Boundaries

- ARP preserves the inherited CPU affinity and accounts for external CPU load. It does not impose a CPU core split or stop external processes.
- Active loss of reliable telemetry, true hardware faults and critical memory pressure are handled conservatively. Owned capacity failures have a distinct verified cooperative recovery path; never deliberately induce pressure on unrelated workloads.
- Kernel-journal safety signals are read in a background thread every 5 s, continuing from the previous journal cursor, so a slow `journalctl` never delays frame dispatch. Device temperature alarms are still checked on every supervisor loop. A detected fault is latched and stops the run cooperatively.
- The optional `arp-watchdog` command adds an explicitly selected cooperative runtime deadline. It projects progress from the session's `completions.jsonl`, reports only Blender processes started by its own supervisor, and appends one line per sample to `external-telemetry.jsonl`. Normal ARP has no global runtime deadline. It is not a GPU safety bypass.
- No portability claim beyond the documented Linux and supported Blender/Cycles scope. Native validation is needed on new hardware; no guarantee of interference-free concurrency is made.

References: [Blender 4.5 GPU rendering](https://docs.blender.org/manual/en/4.5/render/cycles/gpu_rendering.html), [AMD SMI CLI](https://rocm.docs.amd.com/projects/amdsmi/en/latest/how-to/amdsmi-cli-tool.html), [NVIDIA SMI](https://docs.nvidia.com/deploy/nvidia-smi/).
