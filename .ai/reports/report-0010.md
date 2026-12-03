# Report 0010 — HIP runtime stability: storage-limited

**Status: Partial — stopped after the first job because the required free-space threshold was already unmet.** This does **not** establish 25-minute stability. No ARP runtime changes, no merge. Local evidence remains in `out/handoff-0010/`; no outputs were deleted.

## Storage decision and setup

At baseline, the `out/` filesystem had **982,240,026,624 bytes total and 134,436,286,464 bytes available** to the user: **13.69% available**, already below the handoff's 20% free-space requirement (196,448,005,325 bytes). The first requested job was run to obtain the specified per-job size estimate; it produced **377,341,674 apparent bytes**. Afterward available space was **134,057,287,680 bytes**, approximately **13.65%**. Any additional retained job would leave less than 20% free, so no further job was started. This is a storage limitation, not a safety-fault stop; the 30-minute hardware budget did not override the explicit storage condition. A 25-minute campaign is therefore untested and requires Human User remediation or revised instructions; no cleanup was performed.

Validated installed runtime corresponds to transferred branch commit `9e795f1c75baaf7b2592fb1ec1d40818acc0590d`; `arp/` matched report-0009 runtime `5c83716`. Existing report-0009 venv reused; **170 host tests passed** with the installed package imported first (script-based tests can invoke checkout scripts).

Read-only reference scene SHA256 matched `953ae74aec6d8a25291429b51d7aed464cc2eb2bd67ee7423cad360173e744fb`. Inventory contained **370 canonical dependency paths, 331 distinct content hashes**; paths and hashes matched the previously recorded reference inventory. Scene and dependencies were read in place. Effective job: frames 1–240, 1280×720, 16 samples, denoise on, `denoise-device=gpu`, output FPS metadata 30; reviewed HIP6 policy, 1024 MiB reserve, 512 MiB floors, 6 threads/worker, cap 3/device, CPU gate 80%, RAM floor 4096 MiB, scale-up/down/cooldown 5/3/30 s. HIP03, OptiX04 and HIP07 enabled; integrated GPU disabled.

## First job

| Job | Exit | Validated | External FPS | Render FPS | Peak workers HIP03/OptiX04/HIP07 | CPU-gate episodes | Mean host CPU | Capacity refusals / unconfirmed releases |
|---:|---:|:---|---:|---:|:---|---:|---:|:---|
| 1 | 0 | 240/240 | 5.778 | 5.9228 | 2/2/1 | 0 | 12.415% | 0 / 0 |

External wall time **41.54 s**; supervisor render-phase time **40.521 s**. Frames by GPU were **99/97/44**. Five workers launched and all five exited 0; all recorded PIDs were absent on inspection. Total completed: **1 job, 240 frames, 5 worker launches and 5 clean exits, 41.54 s external wall**. No telemetry-gap, unconfirmed-release or capacity-refusal report occurred.

All five `worker_runtime` records had `denoising_use_gpu=True` (a requested/resulting property, not independent proof of execution). HIP03 #1/#2 and HIP07 #1 mapped the dedicated HIP `.so.6.4.60404`, HSA `.so.1.15.60404`, comgr `.so.3.0.60404` and OIDN HIP/CUDA modules with the dedicated LD path. OptiX04 #1/#2 had unchanged/unset LD path, system HIP `.so.7.16.26385-0000000` / HSA `.so.1.21.0` from device enumeration, and the OIDN CUDA module. A mapped OIDN module alone does not prove execution.

## Baselines, observations and limits

| Measurement | Before | After |
|:---|---:|---:|
| HIP03 free VRAM (amd-smi, MiB despite its MB label) | 32,567 | 32,567 |
| OptiX04 free VRAM (nvidia-smi, MiB) | 15,930 | 15,930 |
| HIP07 free VRAM (amd-smi, MiB despite its MB label) | 32,567 | 32,567 |
| Host available RAM (kB from `/proc/meminfo`) | 58,602,872 | 58,196,616 |
| HIP03 edge / hotspot temperature °C | 31 / 31 | 40 / 40 |
| OptiX04 temperature °C | 45 | 40 |
| HIP07 edge / hotspot temperature °C | 28 / 29 | 33 / 34 |

Before readings also serve as the first-job start baseline. Free VRAM returned to the sampled baseline on all three GPUs; the approximately 406,256 kB host available-RAM difference is a single before/after observation, not evidence of a leak. The existing per-job device metrics had **no temperature fields**, so maximum in-run GPU temperatures cannot be reported from them; only the above baseline snapshots are available. The read-only continuous kernel-journal follower recorded no kernel messages during the job, and the post-run check found no matching PROJECT stop signals or HIP/amdgpu warnings; journal visibility is not proof of health. Worker-log searches found no HIP errors, `hipError`, OIDN errors or `CANCELLED`. Device metrics reported no per-device errors.

Only one job ran: **throughput drift, cross-job RAM/VRAM leak trends, repeated worker cycling and first-versus-last-job frame-120 PSNR cannot be assessed**. The first job shows successful operation for this brief reference workload only, not sustained stability of this runtime/driver combination.
