# Report 0014 — Five-second GPU utilization window

**Status: Complete.** One three-GPU run completed with all 3,600 frames validated. The local policy alone changed the utilization window from 10 to 5 s; threshold remained 90%. It reached 3/4/3 workers (HIP03/OptiX04/HIP07), matching the highest counts observed in report 0012's fixed run. This single run is descriptive: it cannot isolate the effect of the shorter window from run-to-run variation or support a benchmark conclusion. No merge.

## Setup and outcome

Transferred `7bd5e9e`. Built and installed a fresh wheel into a local venv; **193 host tests passed**. Copied the reviewed report-0012 policy locally and added only `arp.gpu_admission_window_seconds: 5`; the enabled dedicated devices had 512 MiB `min_free_mib`, and the integrated GPU remained disabled. REF-EXTERIOR-0008 SHA256 matched DATA: `953ae74aec6d8a25291429b51d7aed464cc2eb2bd67ee7423cad360173e744fb`. Frames 1–3600, 1280×720, 16 samples, GPU denoise, 6 threads per worker, `--max-workers-per-gpu 6`, and `--gpu-vram-reserve-mib 512`. Scene animation ends at frame 240, so later frames are static.

The manifest confirms gate enabled, **5 s**, **90%**, NVIDIA source **NVML**, 0.5 s sample intervals, max age 6 s, minimum 3 samples. The first worker on each GPU is exempt from the gate. CPU admission threshold was 80%. Read-only checks before launch showed no other GPU processes. Active process time was **268.003 s**, within the 10-minute budget; minimum sampled free disk **105.17 GB**, above the 50 GB floor. Outputs and the uncommitted policy copy remain under `out/handoff-0014/`; nothing deleted.

| Exit / validated | External FPS | Render FPS | Mean host CPU | Peak workers 03/04/07 | Frames 03/04/07 | Per-GPU render FPS 03/04/07 | Gate blocked episodes 03/04/07 |
|---|---:|---:|---:|---|---|---|---|
| 0 / 3600 | 13.4327 | 13.5029 | 30.46% | 3/4/3 | 1090/1502/1008 | 4.0884 / 5.6337 / 3.7808 | 6 / 3 / 3 |

External FPS is 3600 divided by child-process wall time; per-GPU rates use the common render-phase duration. CPU-gate blocked episodes, capacity refusals, unconfirmed releases, refusal PIDs, failures and restarts were all zero. All ten workers exited 0 for `shutdown`. Independent resource samples had no errors; logged GPU readings had zero invalid values and maximum per-device sample gap 0.705 s.

## Spawn and warm events

Seconds are absolute since pool start. The gate columns are the spawn observation for each extra worker: rolling average %, sample count and seconds since the last worker change; every extra spawn was allowed, fresh and settled, with no reason. `—` denotes the first-worker exemption, not an affirmative gate result.

| GPU / worker | Spawn s | Warm s | Gate average % | Samples | Settled s |
|---|---:|---:|---:|---:|---:|
| HIP03 #1 | 5.389 | 7.643 | — | — | — |
| OptiX04 #1 | 13.396 | 14.937 | — | — | — |
| HIP07 #1 | 20.042 | 22.390 | — | — | — |
| HIP03 #2 | 28.357 | 30.978 | 72.90 | 10 | 20.714 |
| OptiX04 #2 | 36.988 | 38.673 | 63.00 | 10 | 22.051 |
| HIP07 #2 | 43.708 | 46.362 | 77.00 | 9 | 21.317 |
| OptiX04 #3 | 51.977 | 54.081 | 79.11 | 9 | 13.303 |
| HIP03 #3 | 68.158 | 70.962 | 88.89 | 9 | 37.179 |
| HIP07 #3 | 105.641 | 108.680 | 89.38 | 8 | 59.279 |
| OptiX04 #4 | 177.048 | 179.873 | 85.56 | 9 | 122.966 |

No extra worker started above 90% or within 5 s of its last worker change. The 5 s gate is a trailing rule, not a permanent cap: a subsequent dip can admit another worker after an earlier blocked episode.

## Utilization and limiting factors

Raw `gpu-samples.jsonl` mean % (sample count), grouped by live worker count after the most recent membership event was that count's warm event, through the next membership change. These full-count means are not the rolling admission mean.

| GPU | 1 worker | 2 workers | 3 workers | 4 workers |
|---|---|---|---|---|
| HIP03 | 70.97 (38) | 94.18 (67) | 99.12 (328) | — |
| OptiX04 | 50.83 (40) | 90.67 (24) | 98.68 (210) | 99.71 (144) |
| HIP07 | 78.41 (39) | 97.47 (102) | 99.38 (264) | — |

Both AMD devices repeatedly hit the utilization gate and remained at 3, below the ceiling, with warmed-count means near 99%. NVIDIA reached 4 following a 5 s mean of 85.56% despite a 98.68% full three-worker mean. After its fourth worker, its free VRAM was about 1.12 GB in an admission sample with ample pending work, below the 4.445 GB worker-plus-reserve requirement; **VRAM feasibility prevented a fifth**, independent of what a later gate observation might have decided. The ceiling and CPU gate did not bind. Job tail ended all scaling. Blocked-episode totals include settling and other gate-blocked intervals, not only above-threshold intervals.

Effective reserve and floor were **536,870,912 bytes on each GPU**. Final required worker bytes 03/04/07 were **3,806,650,368 / 3,908,042,752 / 3,806,650,368**. Independent sampled minimum free VRAM was **21,785 / 1,047 / 21,785 MiB**; manifest minimum was approximately **21,763 / 1,024 / 21,763 MiB**. These are sampled minima, not instantaneous guarantees. NVIDIA #4 was admitted with 5,032,116,224 bytes free, above its 4,444,913,664-byte required worker plus reserve. No `VRAM_RESERVE_RAISED` was found.

## Timing versus report 0012

Entries are absolute spawn/warm seconds. Report 0012 run 2 had a known gate race on HIP03 #3 and was measured before the fix; report 0012's fixed run and this run used the corrected launch-time recheck. Different launch ordering and random utilization dips also affect timings.

| GPU #worker | 0012 run 1, 10 s | 0012 run 2, 10 s | 0012 fixed, 10 s | 0014, 5 s |
|---|---|---|---|---|
| 03 #2 | 27.68 / 30.31 | 28.52 / 31.14 | 27.61 / 30.22 | 28.36 / 30.98 |
| 03 #3 | 137.62 / 140.42 | 110.24 / 113.13* | 130.35 / 133.28 | 68.16 / 70.96 |
| 04 #2 | 35.70 / 37.66 | 36.53 / 38.47 | 35.85 / 37.82 | 36.99 / 38.67 |
| 04 #3 | 50.90 / 52.81 | 51.75 / 53.91 | 69.74 / 72.00 | 51.98 / 54.08 |
| 04 #4 | — | — | 209.87 / 212.58 | 177.05 / 179.87 |
| 07 #2 | 42.72 / 45.26 | 43.54 / 46.10 | 42.88 / 45.47 | 43.71 / 46.36 |
| 07 #3 | 61.47 / 64.23 | 63.46 / 66.24 | 92.15 / 95.02 | 105.64 / 108.68 |

*Run 2 HIP03 #3 recorded an above-threshold launch and is not clean gate evidence. In this run HIP03 #3 spawned **37.48 s before** HIP07 #3; in 0012 run 1, run 2 and fixed it spawned **76.15, 46.78 and 38.20 s after**, respectively. The 5 s run's HIP03 #3 was earlier and HIP07 #3 later than in each 0012 run, so a uniformly faster ramp is not established. NVIDIA #4 was 32.82 s earlier than in 0012 fixed and did not occur in the two original 0012 runs; here its observation was 85.56%, 9 samples, **122.97 s after #3 warmed**. No GPU exceeded report 0012 fixed's peak count.

## Common-count steady state

For each continuous stretch, frames from `completions.jsonl` with timestamps in the half-open interval were counted per GPU and divided by its duration. Start is the last warm event establishing the indicated common layout. The first interval ends at the next membership change; the second ends at the final pending-frame assignment in timestamped `supervisor.log`, aligned to the manifest spawn clock as in report 0013. Log timestamp precision is 1 ms. This avoids treating startup or tail as steady state; the two stretches occur at different points in one run and are not an alternating comparison.

| Layout 03/04/07 | Interval s | Duration s | Completed 03/04/07 | FPS HIP03 / OptiX04 / HIP07 |
|---|---|---:|---|---|
| 3/3/3 | 108.680–177.048 | 68.368 | 307 / 422 / 304 | 4.4904 / 6.1725 / 4.4465 |
| 3/4/3 | 179.873–265.276 | 85.403 | 381 / 537 / 382 | 4.4612 / 6.2878 / 4.4729 |

## Diagnostics and limits

Worker render logs contained no matched HIP/OptiX/CUDA/OIDN errors or `CANCELLED`; supervisor output contained no `CancelledError`. All HIP worker runtime records mapped HIP 6.4.4; NVIDIA LD paths remained unset. Read-only kernel journal follow produced no stop signal or amdgpu warning, including `svm_range_restore_work`, and no journal access error. Journal silence is not proof of health. GPU-device-holder and NVIDIA compute-process checks after the run found no owned processes. No code or project rule changes were made; no additional hardware runs, stability test, alternating benchmark or GitHub Actions were performed.
