# Report 0021 — Controlled rerun after supervisor bookkeeping fix

**Status: Complete.** One fresh run of the fixed version and report 0020's one earlier run are descriptive observations, **not a benchmark or proof of causation**. Under the requested fixed layout the large slowdown was substantially reduced: using each run's first and last complete post-warm, pre-tail bins, 0020 fell from 128.00 FPS (120–140 s) to 112.70 (440–460 s), −11.95%; 0021 fell from 137.85 (120–140 s) to 135.65 (400–420 s), −1.60%. On the common 120–420 s interval the respective declines were −10.59% and −1.60%. This is consistent with the bookkeeping fix removing much of the growing overhead, but this single unalternated pair cannot isolate the cause or exclude other time-dependent effects.

Supervisor CPU/frame rose from 4.53 to 5.65 ms in the common 0020 interval but was 3.96 to 4.06 ms in 0021. In 0021, loop busy mean stayed roughly 116.5–121.0 ms across 20 s bins after warmup. These are elapsed loop-work times, **not CPU time**; they exclude the explicit poll sleep but may include waiting inside the iteration. Worker CPU increased slightly while FPS drifted down (r = −0.739); Tctl rose (r = −0.847), host system % rose (r = −0.846), mean clock correlated +0.614. CPU usage itself was essentially flat (FPS r = −0.051), as was loop busy mean (r = +0.069). These are correlations over only 15 time-ordered bins and are not causal; no thermal-throttle counter or causal experiment was performed.

## Setup and outcome

Transferred `0fb35df`, built and installed a fresh venv. 204 tests passed (handoff anticipated 201); wheel SHA256 `060e61972719a79a87e131f9a72684a7b6c4027708c25cb9607214a38e0778ff`. Report 0019's policy copy was reused unchanged locally; Blender 4.5.17, HIP runtime 6.4.4 for HIP workers, six threads, Pillow 13.0.0, matplotlib 3.11.2 and NumPy 2.5.5 match report 0020's installed environment. Dedicated 03/04/07 GPUs only; integrated GPU disabled. Synthetic scene SHA256 `201d0143348b6a0ccef91d673ec4fda94cc08d24f4de45f87da006933949b925`; 640×360, 8 samples, frames 1–45000, denoise on/GPU, 512 MiB reserve, exact 5/5/5. No policy, threshold, ARP code, driver or system changes.

| Run | Result | Sampler wall s | Validated | Peak 03/04/07 | Render FPS | Wall FPS |
|---|---|---:|---:|---|---:|---:|
| 0020 measurement | Exit 0 | 480.0 | 45,000 | 5/5/5 | 94.05 | 93.94 |
| 0021 | Exit 0 | 433.0 | 45,000 | 5/5/5 | 104.26 | 104.13 |

0021 full layout warmed at 101.14 s ARP time; no capacity refusals, failure, unconfirmed release or stop. All 15 workers exited shutdown/0. Active hardware time 433 s of 600 s budget. Output `out/handoff-0021/measurement/render/`, same ext4 filesystem and partition `nvme1n1p2` as 0020. Minimum sampled free space 119.02 GB, above the 50 GB decimal floor. Local archive contains policy, manifest, raw logs and JSONL; no raw logs or private paths committed.

## Method

The corrected committed `experiments/host_telemetry/sample.py` was launched before ARP, collected until ARP exited and scanned output every 10 s. RSS was correctly recorded in this run. Definitions, overhead and limitations follow report 0020: supervisor/worker CPU are CPU-s/s, busiest thread is per-second maximum then bin average; context switches are `/proc/<pid>/status` leader counters. Clock mean/min are over reported CPUs; Tctl is hwmon. PSI is `some avg10`; disk write MB/s uses 512-byte sectors and decimal MB; disk write ms/s is summed request duration, **not device busy time**, and can exceed 1000. File deltas include records, worker and output files rather than unique frames; FPS counts validated completions. Clock/sensor/host/disk figures include other host activity.

Sampler time zero precedes ARP telemetry by approximately 0.508 s, estimated from creation timestamps; bin boundaries therefore have sub-second alignment uncertainty. Loop mean is iteration-weighted across JSONL seconds, max is maximum recorded iteration, and iterations/s is iteration count divided by bin duration. The final in-progress loop-second is in the manifest summary but not necessarily written to JSONL. The 420–433 s bin is partial and includes job tail/shutdown; exclude it from steady comparison. FPS, CPU/frame and RSS comparisons are matched by sampler elapsed time, not by equal frame count; initial 100–120 s includes calibration and was excluded. The 0020 RSS was sidecar-recovered from about 40 s, with roughly 1 s alignment uncertainty as documented in report 0020.

Artifacts: [`comparison.png`](../../experiments/host_telemetry_0021/comparison.png), [`overview.png`](../../experiments/host_telemetry_0021/overview.png), [`samples-1s.csv`](../../experiments/host_telemetry_0021/samples-1s.csv), [`bins-20s.csv`](../../experiments/host_telemetry_0021/bins-20s.csv), [`comparison-20s.csv`](../../experiments/host_telemetry_0021/comparison-20s.csv), and [`analyze.py`](../../experiments/host_telemetry_0021/analyze.py). Baseline has no loop timing, so the comparison plot displays only 0021's loop curve.

## 20-second bins, 0021

Means unless otherwise stated. FPS is total/03/04/07; CPU supervisor/busiest thread/workers in cores; host user/system/iowait and PSI CPU/I/O are %; clock mean/min MHz; temperature °C; dirty/writeback MiB; disk MB/s and summed write ms/s; files are count delta; power is W 03/04/07. Loop is mean/max ms and iterations/s. The last row is a partial bin.

| s | FPS total / 03 / 04 / 07 | CPU sup / thread / workers | Host U / S / wait | PSI CPU / IO | MHz mean / min | Tctl | Dirty / WB MiB | Disk MB/s / ms/s | Files Δ | W 03 / 04 / 07 | Loop mean / max / iter/s |
|---:|---|---|---|---|---|---:|---|---|---:|---|---|
| 0 | 0.1 / 0.1 / 0.1 / 0.0 | 0.03 / 0.03 / 0.05 | 1.41 / 0.49 / 0.01 | 0.00 / 0.00 | 1058 / 624 | 53.7 | 2.0 / 0.0 | 0.1 / 8.7 | 27 | 13.3 / 19.9 / 13.1 | 1.23 / 12.66 / 9.85 |
| 20 | 0.1 / 0.1 / 0.1 / 0.1 | 0.02 / 0.01 / 0.05 | 1.41 / 0.46 / 0.01 | 0.00 / 0.00 | 1646 / 624 | 55.0 | 2.6 / 0.0 | 0.1 / 11.2 | 19 | 14.6 / 39.1 / 16.0 | 1.33 / 12.55 / 9.85 |
| 40 | 0.1 / 0.1 / 0.1 / 0.1 | 0.02 / 0.01 / 0.06 | 1.46 / 0.48 / 0.01 | 0.00 / 0.00 | 926 / 624 | 55.1 | 1.7 / 0.0 | 0.1 / 11.4 | 21 | 14.2 / 39.2 / 15.6 | 1.45 / 12.38 / 9.85 |
| 60 | 0.1 / 0.1 / 0.1 / 0.1 | 0.02 / 0.01 / 0.08 | 1.46 / 0.49 / 0.01 | 0.00 / 0.00 | 1222 / 624 | 55.2 | 1.7 / 0.0 | 0.1 / 21.0 | 21 | 14.8 / 40.9 / 15.4 | 1.44 / 5.56 / 9.85 |
| 80 | 0.1 / 0.1 / 0.1 / 0.1 | 0.02 / 0.01 / 0.06 | 1.44 / 0.49 / 0.01 | 0.00 / 0.00 | 1621 / 743 | 54.8 | 1.9 / 0.0 | 0.1 / 10.9 | 19 | 14.3 / 40.5 / 15.7 | 1.56 / 5.96 / 9.80 |
| 100 | 124.0 / 41.5 / 40.7 / 41.9 | 0.46 / 0.46 / 11.61 | 26.40 / 13.21 / 0.00 | 0.13 / 0.00 | 4395 / 1630 | 75.8 | 240.8 / 0.0 | 0.7 / 11.6 | 5013 | 191.5 / 137.7 / 187.4 | 99.22 / 193.29 / 5.05 |
| 120 | 137.8 / 45.6 / 46.6 / 45.6 | 0.55 / 0.54 / 12.68 | 28.85 / 14.32 / 0.00 | 0.05 / 0.00 | 5125 / 2946 | 82.8 | 372.6 / 0.0 | 38.0 / 7115.6 | 5519 | 205.6 / 153.5 / 202.9 | 119.70 / 159.33 / 4.55 |
| 140 | 138.1 / 46.4 / 45.8 / 45.9 | 0.54 / 0.54 / 13.10 | 29.70 / 14.74 / 0.01 | 0.05 / 0.00 | 5151 / 3989 | 84.3 | 746.6 / 0.0 | 2.8 / 77.8 | 5526 | 199.6 / 153.2 / 193.7 | 117.39 / 166.69 / 4.60 |
| 160 | 137.7 / 45.5 / 45.6 / 46.5 | 0.54 / 0.54 / 13.05 | 29.63 / 14.72 / 0.00 | 0.04 / 0.00 | 5079 / 3731 | 85.6 | 989.1 / 0.0 | 33.4 / 2420.4 | 5477 | 192.0 / 149.9 / 204.0 | 118.18 / 172.41 / 4.55 |
| 180 | 136.8 / 45.6 / 45.8 / 45.4 | 0.55 / 0.54 / 13.00 | 29.40 / 14.82 / 0.00 | 0.07 / 0.00 | 5077 / 3907 | 86.5 | 985.5 / 0.0 | 34.1 / 4491.7 | 5507 | 215.4 / 149.6 / 200.8 | 118.42 / 190.98 / 4.60 |
| 200 | 137.2 / 45.9 / 45.1 / 46.1 | 0.54 / 0.54 / 13.24 | 29.96 / 15.02 / 0.00 | 0.02 / 0.00 | 5066 / 3391 | 87.4 | 984.9 / 0.1 | 34.0 / 4155.4 | 5469 | 211.8 / 150.2 / 204.6 | 118.60 / 153.14 / 4.55 |
| 220 | 137.0 / 45.8 / 45.2 / 46.0 | 0.55 / 0.54 / 13.09 | 29.65 / 14.87 / 0.00 | 0.07 / 0.00 | 4955 / 2801 | 87.5 | 986.7 / 0.0 | 33.1 / 3452.1 | 5478 | 208.9 / 148.4 / 211.1 | 118.28 / 150.69 / 4.60 |
| 240 | 137.2 / 46.0 / 45.2 / 46.0 | 0.55 / 0.54 / 13.14 | 29.48 / 15.10 / 0.00 | 0.07 / 0.00 | 5132 / 3655 | 87.5 | 981.6 / 0.0 | 34.2 / 3586.0 | 5481 | 219.0 / 149.7 / 201.2 | 119.03 / 163.38 / 4.55 |
| 260 | 135.3 / 44.7 / 45.2 / 45.4 | 0.54 / 0.54 / 13.41 | 30.16 / 15.39 / 0.00 | 0.20 / 0.00 | 4953 / 2706 | 88.3 | 990.5 / 0.0 | 34.1 / 5327.1 | 5411 | 217.2 / 150.4 / 194.9 | 116.53 / 175.03 / 4.65 |
| 280 | 135.7 / 45.8 / 45.2 / 44.7 | 0.55 / 0.54 / 13.29 | 29.86 / 15.28 / 0.00 | 0.24 / 0.00 | 5033 / 3681 | 88.5 | 972.1 / 0.0 | 25.3 / 3511.0 | 5436 | 216.8 / 148.9 / 207.4 | 118.69 / 180.67 / 4.55 |
| 300 | 136.4 / 44.5 / 46.2 / 45.8 | 0.54 / 0.54 / 13.43 | 30.05 / 15.54 / 0.00 | 0.22 / 0.00 | 4951 / 3128 | 88.4 | 984.8 / 0.0 | 33.7 / 3650.1 | 5450 | 206.4 / 151.4 / 205.2 | 117.65 / 178.45 / 4.60 |
| 320 | 136.2 / 45.6 / 45.5 / 45.0 | 0.54 / 0.54 / 13.35 | 29.82 / 15.47 / 0.00 | 0.12 / 0.00 | 4877 / 3467 | 88.6 | 975.9 / 0.0 | 35.0 / 6648.8 | 5466 | 214.0 / 150.2 / 202.1 | 118.09 / 172.86 / 4.60 |
| 340 | 135.9 / 45.4 / 45.5 / 45.1 | 0.55 / 0.54 / 13.07 | 29.27 / 15.24 / 0.00 | 0.12 / 0.00 | 5043 / 3536 | 88.7 | 988.0 / 0.0 | 34.1 / 4221.0 | 5427 | 223.8 / 149.9 / 201.7 | 119.57 / 168.04 / 4.55 |
| 360 | 136.3 / 44.7 / 46.0 / 45.7 | 0.55 / 0.54 / 13.18 | 29.33 / 15.46 / 0.00 | 0.09 / 0.00 | 5126 / 3849 | 88.7 | 974.7 / 0.0 | 33.9 / 4274.0 | 5463 | 223.8 / 149.3 / 211.1 | 121.00 / 186.45 / 4.50 |
| 380 | 134.9 / 44.7 / 44.2 / 46.0 | 0.54 / 0.54 / 13.45 | 29.98 / 15.63 / 0.00 | 0.14 / 0.00 | 5005 / 2912 | 89.3 | 984.5 / 0.0 | 33.7 / 4532.1 | 5386 | 210.7 / 147.9 / 205.2 | 117.31 / 171.57 / 4.60 |
| 400 | 135.7 / 45.1 / 45.2 / 45.3 | 0.55 / 0.55 / 13.53 | 30.21 / 15.69 / 0.00 | 0.26 / 0.00 | 4943 / 2996 | 90.0 | 970.5 / 0.0 | 34.3 / 6355.6 | 5448 | 208.5 / 150.3 / 201.6 | 120.83 / 173.74 / 4.55 |
| 420 | 118.5 / 39.0 / 39.8 / 39.7 | 0.52 / 0.51 / 12.44 | 28.23 / 15.32 / 0.01 | 0.23 / 0.00 | 4960 / 3280 | 89.4 | 983.1 / 0.0 | 26.2 / 4703.8 | 2704 | 184.5 / 149.4 / 189.9 | 120.39 / 164.34 / 3.46 |

## Bin-by-bin comparison

Same sampler-time bins, restricted to full post-warm, pre-tail bins common to both runs. Pairs are 0020 / 0021. RSS is MiB, CPU/frame is (mean CPU-s/s ÷ validated FPS) × 1000; different worker warm times and different cumulative frame counts remain potential confounders.

| s | FPS old / new | Supervisor CPU old / new | CPU ms/frame old / new | Worker CPU old / new | Supervisor RSS MiB old / new |
|---:|---|---|---|---|---|
| 120 | 128.00 / 137.85 | 0.580 / 0.546 | 4.531 / 3.961 | 12.39 / 12.68 | 53.7 / 56.9 |
| 140 | 127.10 / 138.05 | 0.579 / 0.542 | 4.556 / 3.926 | 12.37 / 13.10 | 60.3 / 64.4 |
| 160 | 125.40 / 137.65 | 0.587 / 0.542 | 4.681 / 3.938 | 12.64 / 13.05 | 66.1 / 70.3 |
| 180 | 123.90 / 136.80 | 0.594 / 0.546 | 4.794 / 3.991 | 12.19 / 13.00 | 72.9 / 76.8 |
| 200 | 126.50 / 137.15 | 0.585 / 0.543 | 4.625 / 3.959 | 12.47 / 13.24 | 80.2 / 83.3 |
| 220 | 126.25 / 137.00 | 0.587 / 0.545 | 4.649 / 3.978 | 12.22 / 13.09 | 86.0 / 90.8 |
| 240 | 123.65 / 137.25 | 0.600 / 0.545 | 4.852 / 3.971 | 12.32 / 13.14 | 92.6 / 97.1 |
| 260 | 122.60 / 135.30 | 0.600 / 0.541 | 4.894 / 3.998 | 12.47 / 13.41 | 98.1 / 104.4 |
| 280 | 122.20 / 135.70 | 0.599 / 0.545 | 4.902 / 4.016 | 12.13 / 13.29 | 104.3 / 111.4 |
| 300 | 120.85 / 136.45 | 0.605 / 0.544 | 5.006 / 3.987 | 12.29 / 13.43 | 110.1 / 117.8 |
| 320 | 119.00 / 136.15 | 0.612 / 0.542 | 5.143 / 3.981 | 12.05 / 13.35 | 115.3 / 124.1 |
| 340 | 118.60 / 135.95 | 0.618 / 0.547 | 5.211 / 4.024 | 11.80 / 13.07 | 121.1 / 130.3 |
| 360 | 115.90 / 136.35 | 0.623 / 0.549 | 5.375 / 4.026 | 11.83 / 13.18 | 126.8 / 136.6 |
| 380 | 112.65 / 134.90 | 0.637 / 0.541 | 5.655 / 4.010 | 11.34 / 13.45 | 133.1 / 146.3 |
| 400 | 114.45 / 135.65 | 0.647 / 0.551 | 5.653 / 4.062 | 11.46 / 13.53 | 139.0 / 153.2 |

On these 15 common bins, Pearson r(FPS, supervisor CPU) = −0.976 / −0.051 and r(FPS, elapsed time) = −0.950 / −0.838 for 0020 / 0021. For 0020's full 17 post-warm bins, the corresponding values are −0.980 and −0.965. A strong 0021 time correlation reflects a much smaller absolute drift and is not on its own evidence of the same magnitude of problem.

## Manifest supervisor_loop

Seconds are inclusive ARP loop-second indexes from the manifest, iteration-weighted; the first third includes the mostly idle serial calibration phase.

| Interval | Iterations | Busy mean ms | Busy maximum ms |
|---|---:|---:|---:|
| Overall 0–430 | 2508 | 71.737 | 193.288 |
| First 0–142 | 1189 | 20.054 | 193.288 |
| Second 143–285 | 656 | 118.056 | 190.977 |
| Third 286–430 | 663 | 118.593 | 186.449 |

## Diagnostics and limits

Read-only kernel journal warning-level inspection over the run returned no entries: no observed amdgpu `svm_range_restore_work`, NVRM/Xid, GPU reset, hardware/thermal, PCIe, filesystem or I/O errors. The 15 worker render logs contained no matching HIP/OptiX/OIDN errors or `CANCELLED`. The manifest reports no failures and no unconfirmed releases; no owned ARP, Blender worker or sampler remained. NVIDIA returned to 15 MiB and 0% utilization.

No profiler, instrumentation of individual operations, thermal-throttle counters, alternating repeat trials or additional hardware cases were run. No GitHub Actions were dispatched and there was no merge to main.
