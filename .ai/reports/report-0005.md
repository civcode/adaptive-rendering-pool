# Report 0005 — Phase C, MiB and native comparison

**Status: Complete. Recommendation: ready for scoped integration review on `fix/phase-c`; no merge performed.** Runtime validated: `56b01b0f2f38cf5429c8b8773234511c85e2826d`; comparison baseline phase-b `e04f20d115f2136cb699759bbd9efc9852fe9973`. Evidence is in ignored `out/handoff-0005/`. No ARP runtime changes were made.

## Build and configuration

Fresh venvs with system-site dependencies, locally built wheels: phase-b SHA256 `be5a1df5aab82407f47fd1ca0ddf11f48863f71b1e07fa23340df6c086f9fd43`, phase-c `38e0b5ae10931548711de6ba0913c38325309d52ae4c0d89ab96cac11662a57a`. Installed phase-c package imported before checkout tests were added to the test path; **165 tests passed** (164 original plus one harness regression; explicitly script-based tests still invoke checkout scripts). The comparison harness was corrected before the native campaign to stop launching further runs after a nonzero supervisor exit, so an abnormal or safety stop cannot be followed by another run. Analysis now preserves a failed record even if its manifest is absent. Regression test added. No runtime or guard changes.

One copied report-0004 scene and reviewed policy for all comparison runs: scene SHA256 `201d0143348b6a0ccef91d673ec4fda94cc08d24f4de45f87da006933949b925`; texture `dd8c6d628dd3ecdd90f5871d1480a1404e896be429aa5442568183eef569212b`. Frames **1–1200** per Human User override, 640×360, 8 samples, denoise on, output FPS metadata 30; the scene animation ends at frame 24. HIP03, OptiX04 and HIP07 enabled, integrated GPU disabled. Elastic admission, 3-worker cap/device, 6 threads/worker, CPU gate 80%, RAM floor 4096 MiB, scale-up/down/cooldown 5/3/30 s, zero initial worker estimate, batches 4 frames/2 s, persistent data on. Phase-c dry run showed all floors **536,870,912 bytes**, requested/effective reserve **1,073,741,824 bytes**; every comparison run used this reserve. Blender 4.5.17 LTS, 32 eligible logical CPUs.

## AMD memory-unit check

`amd-smi version`: tool 27.1.0+7da43026, library 27.1.0, ROCm 10.1.0. Read-only metric sample immediately followed by sysfs:

| GPU | amd-smi total / used / free, labeled MB | sysfs total / used bytes | sysfs total / used / free, floored MiB |
|:---|:---|:---|:---|
| HIP03 | 32624 / 57 / 32567 | 34208743424 / 59912192 | 32624 / 57 / 32566 |
| HIP07 | 32624 / 57 / 32567 | 34208743424 / 59912192 | 32624 / 57 / 32566 |

Totals and used agree; free differs by 1 MiB, consistent with subtraction/rounding and separate reads. These observations support the MiB interpretation, not a decimal-MB interpretation. During the subsequent HIP denoising follow-up, a warm Blender worker appeared in `amd-smi process --json`; `memory_usage.vram_mem` was an object `{value, unit}` with an integer value and unit **`B`**. The first capture at process spawn was too early to see a GPU process; the warm-worker capture supplies the requested format.

## Phase-b versus phase-c

Fresh outputs in order **b,c,c,b,b,c**; all runs exit 0, complete `arp-3`, 1200/1200 rendered and decoded. External FPS uses process-creation-to-exit wall time. Render FPS and launch-to-first-frame use the same harness/completion records for both variants. GPU order below is HIP03/OptiX04/HIP07; all reserve values were 1024 MiB. “Warm s” means the timestamp of the last warm event among workers actually launched, not the time to warm all nine configured slots; the latter was not achieved. No third worker launched in any run.

| Run | Variant | Exit | External FPS | Render FPS | Launch-to-first s | Frames per GPU | Peak workers | Mean host CPU % | Gate episodes | Third? | Warm s |
|---:|:---|---:|---:|---:|---:|:---|:---|---:|---:|:---|---:|
| 1 | b | 0 | 6.7680 | 6.7883 | 1.6192 | 432/403/365 | 2/2/2 | 78.0147 | 1 | no | 46.30 |
| 2 | c | 0 | 6.8448 | 6.8648 | 1.6217 | 432/399/369 | 2/2/2 | 76.9387 | 1 | no | 46.11 |
| 3 | c | 0 | 6.8413 | 6.8612 | 1.6198 | 433/401/366 | 2/2/2 | 76.6542 | 1 | no | 45.94 |
| 4 | b | 0 | 6.7704 | 6.7898 | 1.6214 | 434/401/365 | 2/2/2 | 77.6960 | 2 | no | 51.49 |
| 5 | b | 0 | 6.7387 | 6.7579 | 1.6211 | 453/420/327 | 2/2/2 | 75.9662 | 7 | no | 87.58 |
| 6 | c | 0 | 6.8514 | 6.8712 | 1.6207 | 433/398/369 | 2/2/2 | 77.2944 | 1 | no | 44.97 |

Median [min, max], n=3 each:

| Variant | External FPS | Render FPS | Launch-to-first s | Mean host CPU % | Last launched worker warm s | Gate episodes |
|:---|:---|:---|:---|:---|:---|:---|
| b | 6.7680 [6.7387, 6.7704] | 6.7883 [6.7579, 6.7898] | 1.6211 [1.6192, 1.6214] | 77.6960 [75.9662, 78.0147] | 51.49 [46.30, 87.58] | 2 [1, 7] |
| c | 6.8448 [6.8413, 6.8514] | 6.8648 [6.8612, 6.8712] | 1.6207 [1.6198, 1.6217] | 76.9387 [76.6542, 77.2944] | 45.94 [44.97, 46.11] | 1 [1, 1] |

Per-GPU frame medians [min, max], HIP03/OptiX04/HIP07: b **434 [432,453] / 403 [401,420] / 365 [327,365]**; c **433 [432,433] / 399 [398,401] / 369 [366,369]**. Peak workers were median [min,max] **2 [2,2]** for every GPU and both variants.

Phase-c external wall median was approximately **1.13% higher** on this workload; its observed FPS range is above phase-b's range and the median difference exceeds each run-to-run range. This is a limited as-shipped observation, not proof of cause or general improvement; phase-c includes the MiB change as well as overhead changes. Mean host CPU ranges overlap, so **no measurable host CPU difference** is established. Last-worker warm time likewise has overlapping observed ranges. The comparison used approximately 1,059 s within the user-raised 25-minute active-hardware budget.

## Safety and output integrity

Kernel journal access was readable. No `SAFETY_MONITOR_LIMIT` appeared in the phase-c comparison logs; no matching kernel fault signals appeared in the read-only post-run check, which is not proof of safety. No naturally reported capacity refusals, telemetry gaps or unconfirmed refusal releases. All recorded comparison-worker PIDs were absent on inspection.

In phase-c run 2, all six `worker-manifest.json` files existed, contained no `frames` list, and had modification times earlier than their first record; source has one write at startup. Timestamps alone cannot prove write count. The 1,200 unique per-frame records were exactly equal to the corresponding final manifest entries, and all report successful decode validation. No memory pressure, telemetry loss or refusal was induced.

## Human User follow-up — denoising device investigation

Additional 5-minute hardware budget authorized; no scene, policy or worker changes. Background Blender 4.5.17 opened the copied synthetic scene with factory startup and autoexec disabled: `scene.cycles.denoiser='OPENIMAGEDENOISE'`, `denoising_use_gpu=False`, `use_denoising=True`, `bpy.app.version=(4,5,17)`. ARP worker sets only `use_denoising` for the requested on/off override; it does not select the denoising device.

Four fresh phase-c runs, 120 frames, 640×360, 8 samples, one specified GPU and one worker, all complete with exit 0. Busy-core medians and maxima use valid `cpu-samples.jsonl` samples strictly after the first validated frame and only samples containing that worker; host CPU is manifest mean. Sample counts are included because the fast off runs have few 0.5-second samples.

| Backend | Denoise | Render FPS | Worker busy cores median / max | Samples | Mean host CPU % | Worker log denoiser/device |
|:---|:---|---:|:---|---:|---:|:---|
| HIP03 | off | 9.3291 | 1.062 / 1.226 | 11 | 3.272 | No denoiser or device mentioned |
| HIP03 | on | 2.4039 | 5.097 / 5.475 | 84 | 14.556 | “Loading denoising kernels”; no denoiser name or device |
| OptiX04 | off | 9.8751 | 0.930 / 0.966 | 11 | 2.271 | No denoiser or device mentioned |
| OptiX04 | on | 2.4459 | 5.100 / 5.494 | 83 | 14.031 | “Loading denoising kernels”; no denoiser name or device |

**Conclusion:** for both HIP03 and OptiX04, the saved OpenImageDenoise configuration requests CPU denoising (`denoising_use_gpu=False`); the sharp rise from about one to five worker busy cores and large FPS drop with denoising enabled are consistent with CPU denoising on both backends. These are single descriptive runs, and CPU utilization is indirect evidence rather than a device-level trace; the logs do not independently identify the denoising device. The four runs consumed about 126 s of the additional budget; all workers exited and their PIDs were absent. No further hardware checks omitted for budget.
