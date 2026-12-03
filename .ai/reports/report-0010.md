# Report 0010 — HIP runtime stability: storage-limited

**Status: Complete with observed non-fatal kernel warnings and a harness cleanup error.** After the first job, the Human User explicitly overrode the 20% storage threshold and authorized continuation. A separate approximately 25-minute sequential campaign then completed. No ARP runtime changes, no merge; outputs remain in `out/handoff-0010/` and none were deleted. Details and limits are in the continuation section below.

## Storage decision and setup

At baseline, the `out/` filesystem had **982,240,026,624 bytes total and 134,436,286,464 bytes available** to the user: **13.69% available**, already below the handoff's 20% free-space requirement (196,448,005,325 bytes). The first requested job was run to obtain the specified per-job size estimate; it produced **377,341,674 apparent bytes**. Afterward available space was **134,057,287,680 bytes**, approximately **13.65%**. Any additional retained job would leave less than 20% free, so no further job was started. This is a storage limitation, not a safety-fault stop; the 30-minute hardware budget did not override the explicit storage condition. The 25-minute campaign was paused pending Human User direction; the user subsequently overrode this threshold and authorized continuation. No cleanup was performed.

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

At this initial stopping point only one job had run; the subsequent continuation and cross-job analysis are recorded below.

## Human User-authorized continuation

The Human User explicitly overrode the 20% free-space limit and requested completion of the remaining handoff tasks. The original first job was separated from the continuation by a pause; jobs 2–37 then ran back to back for **1,529.32 s elapsed**, with **1,493.66 s summed external job time**, approximately 25 minutes. Including the first job: **37 complete jobs, 8,880/8,880 validated frames, 185 worker launches and 185 clean exits, 1,535.20 s summed external job time**. No rerun was performed. The authorized 30-minute hardware budget was not exhausted.

All jobs exited 0, each worker reported `denoising_use_gpu=True`, all HIP worker runtime records mapped dedicated HIP `.so.6.4.60404` and HSA `.so.1.15.60404` without HIP `.so.7`, and all OptiX workers retained an unset LD path. OIDN HIP/CUDA module mappings were consistent with report 0009; mapping alone does not prove execution. No capacity refusals, unconfirmed releases, reported telemetry gaps or abnormal worker exits; all 185 recorded PIDs were absent on inspection. No runtime/policy changes or induced memory pressure.

Per-job record: GPU order for peaks and temperatures is HIP03/OptiX04/HIP07; max temperature is the maximum of the AMD edge/junction/memory readings and NVIDIA GPU reading sampled at about 2-second intervals by the continuation harness, not a guaranteed instantaneous maximum. Job 1 had no in-run temperature samples. Before each job 2–37, free VRAM was unchanged at **32,566.86 / 15,930 / 32,566.86 MiB** respectively; job 1's vendor baseline was 32,567 / 15,930 / 32,567 MiB. All 37 rows had 0 capacity refusals, 0 unconfirmed releases and no reported telemetry gaps.
| Job | Exit | Validated | External FPS | Render FPS | Peak workers | CPU gate | Host CPU % | Start host RAM MiB | Max sampled °C |
|---:|---:|:---|---:|---:|:---:|---:|---:|---:|:---:|
| 1 | 0 | 240/240 | 5.778 | 5.9228 | 2/2/1 | 0 | 12.41 | 57229 | not sampled |
| 2 | 0 | 240/240 | 5.763 | 5.9272 | 2/2/1 | 0 | 12.49 | 57194 | 73/62/61 |
| 3 | 0 | 240/240 | 5.764 | 5.9118 | 2/2/1 | 0 | 12.57 | 56687 | 75/64/68 |
| 4 | 0 | 240/240 | 5.792 | 5.9393 | 2/2/1 | 0 | 12.49 | 56755 | 80/59/70 |
| 5 | 0 | 240/240 | 5.788 | 5.9389 | 2/2/1 | 0 | 12.56 | 56773 | 83/60/76 |
| 6 | 0 | 240/240 | 5.820 | 5.9867 | 2/2/1 | 0 | 12.41 | 56803 | 88/59/73 |
| 7 | 0 | 240/240 | 5.737 | 5.8990 | 2/2/1 | 0 | 12.55 | 56828 | 83/58/75 |
| 8 | 0 | 240/240 | 5.818 | 5.9666 | 2/2/1 | 0 | 12.49 | 56859 | 87/56/75 |
| 9 | 0 | 240/240 | 5.763 | 5.9063 | 2/2/1 | 0 | 12.51 | 56779 | 87/63/79 |
| 10 | 0 | 240/240 | 5.794 | 5.9503 | 2/2/1 | 0 | 12.52 | 56678 | 87/60/76 |
| 11 | 0 | 240/240 | 5.820 | 5.9645 | 2/2/1 | 0 | 12.49 | 56705 | 88/60/80 |
| 12 | 0 | 240/240 | 5.822 | 5.9703 | 2/2/1 | 0 | 12.58 | 56735 | 87/63/82 |
| 13 | 0 | 240/240 | 5.765 | 5.9279 | 2/2/1 | 0 | 12.55 | 56756 | 89/59/78 |
| 14 | 0 | 240/240 | 5.766 | 5.9194 | 2/2/1 | 0 | 12.51 | 56533 | 91/63/79 |
| 15 | 0 | 240/240 | 5.765 | 5.9085 | 2/2/1 | 0 | 12.43 | 56754 | 87/58/81 |
| 16 | 0 | 240/240 | 5.794 | 5.9542 | 2/2/1 | 0 | 12.50 | 56890 | 88/64/81 |
| 17 | 0 | 240/240 | 5.738 | 5.8948 | 2/2/1 | 0 | 12.47 | 56669 | 87/59/78 |
| 18 | 0 | 240/240 | 5.792 | 5.9364 | 2/2/1 | 0 | 12.47 | 56630 | 87/61/82 |
| 19 | 0 | 240/240 | 5.765 | 5.9158 | 2/2/1 | 0 | 12.51 | 56889 | 85/63/84 |
| 20 | 0 | 240/240 | 5.791 | 5.9519 | 2/2/1 | 0 | 12.39 | 56719 | 87/59/86 |
| 21 | 0 | 240/240 | 5.737 | 5.9021 | 2/2/1 | 0 | 12.59 | 56695 | 87/60/82 |
| 22 | 0 | 240/240 | 5.792 | 5.9350 | 2/2/1 | 0 | 12.51 | 56824 | 88/62/80 |
| 23 | 0 | 240/240 | 5.793 | 5.9500 | 2/2/1 | 0 | 12.54 | 56773 | 90/58/82 |
| 24 | 0 | 240/240 | 5.792 | 5.9404 | 2/2/1 | 0 | 12.46 | 56787 | 87/57/85 |
| 25 | 0 | 240/240 | 5.791 | 5.9342 | 2/2/1 | 0 | 12.51 | 56622 | 89/58/85 |
| 26 | 0 | 240/240 | 5.766 | 5.9065 | 2/2/1 | 0 | 12.50 | 56895 | 84/60/81 |
| 27 | 0 | 240/240 | 5.793 | 5.9384 | 2/2/1 | 0 | 12.57 | 56623 | 89/58/81 |
| 28 | 0 | 240/240 | 5.822 | 5.9798 | 2/2/1 | 0 | 12.52 | 56803 | 89/63/85 |
| 29 | 0 | 240/240 | 5.763 | 5.9323 | 2/2/1 | 0 | 12.60 | 56652 | 88/62/82 |
| 30 | 0 | 240/240 | 5.792 | 5.9500 | 2/2/1 | 0 | 12.47 | 56694 | 88/62/82 |
| 31 | 0 | 240/240 | 5.766 | 5.9239 | 2/2/1 | 0 | 12.50 | 56702 | 88/59/83 |
| 32 | 0 | 240/240 | 5.764 | 5.9227 | 2/2/1 | 0 | 12.51 | 56877 | 88/59/84 |
| 33 | 0 | 240/240 | 5.822 | 5.9784 | 2/2/1 | 0 | 12.59 | 56594 | 86/57/81 |
| 34 | 0 | 240/240 | 5.822 | 5.9786 | 2/2/1 | 0 | 12.55 | 56790 | 88/61/84 |
| 35 | 0 | 240/240 | 5.792 | 5.9412 | 2/2/1 | 0 | 12.54 | 56685 | 88/60/83 |
| 36 | 0 | 240/240 | 5.763 | 5.9032 | 2/2/1 | 0 | 12.63 | 56804 | 87/62/81 |
| 37 | 0 | 240/240 | 5.819 | 5.9653 | 2/2/1 | 0 | 12.59 | 56643 | 88/60/79 |

### Drift, images and diagnostics

External FPS across all jobs was median **5.791**, range **5.737–5.822**. The first six continuation jobs had median **5.776 FPS** [5.737, 5.820], and the last six median **5.806 FPS** [5.763, 5.822]; ranges overlap and there is no observed sustained slowdown in this single campaign. These repeated jobs are a stability observation, not an alternating-variant benchmark.

Job-start free VRAM was identical across the continuation at the sampling precision shown above. Job-start available host RAM ranged **56,533–57,194 MiB**; the final reading was **58,509,600 kB**, close to the original **58,602,872 kB**. These samples do not show a sustained leak, but cannot rule out small or longer-term leaks. Available disk space finished at **120,414,797,824 bytes** (about **12.26%**), as expected after the user-authorized retention; all outputs were kept.

The highest sampled continuation temperatures were **91°C HIP03 junction**, **64°C OptiX04 GPU**, and **86°C HIP07 junction**. HIP03/07 junction critical thresholds read from sysfs were 110°C, and no monitored critical-temperature alarm was reported; sampled temperatures are not instantaneous maxima. Frame 120 of job 1 versus job 37 had **65.648 dB PSNR**, maximum absolute 8-bit RGB channel difference **1**; near-identical, not bit-identical.

The read-only continuous journal follower captured two non-fatal AMDGPU workqueue warnings: at **20:54:59**, `svm_range_restore_work [amdgpu] hogged CPU for >10000us 131 times`; at **21:11:17**, the same warning reported **259 times**. These are warnings, not the PROJECT fault-stop signals; no system tuning was attempted. The journal also recorded an unrelated firmware-notifier AppArmor denial. No matching kernel GPU reset, Xid, uncorrectable error, thermal shutdown, fatal PCIe or storage I/O error was found. Journal access and sampling are not proof of system health. Worker logs had no HIP/OIDN error or `CANCELLED` matches.

After job 37 finished successfully, the continuation harness exited **1 during observer cleanup**: `SafetyWatch.close()` raised `CancelledError` when an outstanding journal future was cancelled. This happened after the final completed job; per-job records and continuous journal evidence were retained, no further hardware job was launched, and the owned journal observer and GPU processes were absent afterward. The harness cleanup now catches this cancellation and still shuts down/records the observer; a host-only regression test verifies that path. The correction was not re-run on hardware. The full host suite passed **171 tests** (170 existing plus the new harness test).

**Conclusion:** the specified HIP6/driver combination completed this approximately 25-minute, sequential reference workload with repeated worker starts and no observed fatal safety event, crash, output-validation failure or slowdown. The two non-fatal AMDGPU workqueue warnings and cleanup defect are recorded above. This single campaign does not establish general runtime/driver support, indefinite stability, or performance across other scenes and workloads.
