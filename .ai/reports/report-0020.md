# Report 0020 — Fixed-layout host telemetry

**Status: Complete with qualification.** The 45,000-frame measurement completed and all 15 workers exited cleanly. The sampler had two implementation defects; the first attempt was stopped and the second run's RSS was recovered from a sidecar, as detailed below. This is one descriptive run, not a causal or comparative benchmark. No ARP code, thresholds, system settings or main branch changed.

## Result

The supervisor **did not approach one full core**: its 20 s mean rose from 0.580 to 0.652 CPU-s/s between 120–140 and 440–460 s while FPS declined from 128.0 to 112.7 (−12.0%); its busiest thread rose from 0.575 to 0.647. Across the 17 full post-warm, pre-tail bins, supervisor CPU and FPS correlate **−0.980**, and each GPU's FPS follows total FPS closely. This is consistent with increasing supervisor work as the job grows, but it does not demonstrate saturation or establish that the specific ledger operations are the cause. The per-frame supervisor CPU cost rises as throughput falls. A controlled implementation comparison is required to establish causality.

Disk throughput is nearly flat after dirty memory levels off, with correlation −0.101; host iowait is almost zero, I/O PSI avg10 is zero, and writeback is mostly zero at sample instants. These observations do not support simple disk bandwidth or blocking I/O as the dominant explanation; they cannot rule out filesystem metadata/CPU overhead or short writeback bursts between samples. Tctl rose from 80.4 to about 85 °C after warmup, but clock means do not show a sustained monotonic collapse (FPS/clock r=+0.454); thermal throttling was not directly measured, so cannot be ruled out. NVIDIA power tracks the decline strongly; AMD power is much noisier. Time trends are confounded: correlations are descriptive, not independent causal evidence.

## Setup and outcome

Transferred commit `6425537`, installed report-0019 environment and reviewed policy copy, Blender 4.5.17, HIP runtime 6.4.4 for HIP workers, 6 threads per worker. Synthetic 640×360 scene, 8 samples, SHA256 `201d0143348b6a0ccef91d673ec4fda94cc08d24f4de45f87da006933949b925`; frames 1–45000; GPU denoise, 512 MiB reserve, exact 5/5/5 at 03/04/07. Policy disabled the integrated GPU. Output `out/handoff-0020/measurement/render/`, ext4 on partition `nvme1n1p2`, same filesystem as report 0019. Lowest sampled free space across both attempts 125.43 GB, above the 50 GB decimal floor. Local archive includes manifest, raw ARP JSONL and logs; none committed.

| Attempt | Result | Active wall | Frames | Peak 03/04/07 | Notes |
|---|---|---:|---:|---|---|
| Initial | Cooperative SIGINT, exit 1 | 61.0 s | 8 | 3/3/2 | Stopped on discovering sampler scanned output each second, not every 10 s. No render phase at full layout. |
| Measurement | Exit 0, complete | 480.0 s | 45,000 | 5/5/5 | Last worker warm at 104.20 s ARP time; no capacity refusals or unconfirmed releases. Render phase 478.48 s; wall FPS 93.94, render-phase 94.05. |

Total active wall 541 s, within 600 s hardware budget. All 15 measurement workers exited with shutdown / 0. First attempt's eight workers exited cleanly. The sampler sent SIGINT before budget/disk guard was needed. No profiler attached. Run-local evidence: `out/handoff-0020/` (including both attempts and policy copy).

199/199 `unittest` tests passed in the installed environment; local wheel build succeeded (SHA256 `333d387ecd8034e15c0fa5c06b79d6436c773407cb499edb4664686980ada421`). An initial attempt to invoke pytest failed because it is not installed; the project's unittest suite was then run. No host dependency installation.

## Measurement method and limitations

`experiments/host_telemetry/sample.py` samples /proc, sysfs and diskstats read-only. CPU is process-wide user+system time, in CPU-s/s; busiest thread is the largest thread delta in each 1 s interval, then averaged (not necessarily the same thread). Worker CPU sums live Blender descendant deltas; short-lived processes can be missed. Host CPU is percent of aggregate logical CPU time, including nice in the denominator. PSI is the kernel's rolling `some avg10`, not per-bin stall time. Clocks are mean/min across reported per-CPU scaling frequencies; temperature is hwmon `Tctl`. Disk writes use sectors × 512 bytes (decimal MB); write ms/s is the sum of request durations, **not device busy time** and may exceed 1000 with parallel I/O. File count scans all render tree files, including frame records and both worker/output files, every 10 s; bin delta is not a unique-frame count. Completions supply validated FPS. File deltas are from the first/last count observations inside each bin plus the boundary sample, not a separate write counter.

The initial attempt's file-count schedule compared elapsed time with absolute monotonic time, inadvertently scanning every second. It was stopped cooperatively and fixed before the measurement. The measurement itself used an incorrect `/proc/stat` RSS field (start time, not RSS); after discovery at ~40 s a separate read-only sidecar recorded correct RSS. The committed sampler is corrected, and the published CSV replaces the invalid values with sidecar data, leaving pre-sidecar RSS blank. Sidecar alignment is approximate to ~1 s. The sampler starts immediately before launching ARP; ARP telemetry was aligned by an approximately 0.47 s start offset using file creation times, so bin boundaries have sub-second uncertainty. Both committed CSVs contain aggregated values, no raw logs. Output count incurs a directory scan at 10 s intervals, so measurement overhead is not zero.

Plots/data: [`overview.png`](../../experiments/host_telemetry/overview.png), [`samples-1s.csv`](../../experiments/host_telemetry/samples-1s.csv), [`bins-20s.csv`](../../experiments/host_telemetry/bins-20s.csv); scripts are in the same directory. The initial 100 s are exact-layout calibration, not comparable steady-state render. The last bin includes completion/shutdown and is excluded from correlations.

## 20-second bins

Values are means except file count delta. `FPS` columns are total/03/04/07; CPU is supervisor/busiest thread/worker in cores; host is user/system/iowait %, PSI is CPU/I/O avg10 %, clock is mean/min MHz, temperature °C, dirty/writeback MiB, disk decimal MB/s and summed write ms/s, power W in 03/04/07 order. Bins are seconds from sampler start. Full precision and other signals are in the CSV.

| s | FPS total / 03 / 04 / 07 | CPU sup / thread / workers | Host U / S / wait | PSI CPU / IO | MHz mean / min | Tctl | Dirty / WB MiB | Disk MB/s / ms/s | Files Δ | W 03 / 04 / 07 |
|---:|---|---|---|---|---|---:|---|---|---:|---|
| 0 | 0.1 / 0.1 / 0.1 / 0.0 | 0.06 / 0.06 / 0.03 | 1.38 / 0.64 / 0.12 | 0.00 / 0.42 | 1486 / 624 | 52.1 | 4.2 / 0.0 | 0.3 / 16.9 | 24 | 13.5 / 19.0 / 13.2 |
| 20 | 0.1 / 0.1 / 0.1 / 0.1 | 0.05 / 0.04 / 0.05 | 1.46 / 0.61 / 0.03 | 0.00 / 0.32 | 1366 / 624 | 53.6 | 24.9 / 0.0 | 3.6 / 53.0 | 16 | 14.5 / 34.4 / 15.1 |
| 40 | 0.1 / 0.1 / 0.1 / 0.1 | 0.05 / 0.04 / 0.05 | 1.45 / 0.51 / 0.01 | 0.00 / 0.04 | 1354 / 624 | 54.7 | 1.5 / 0.0 | 0.1 / 7.3 | 21 | 14.1 / 35.9 / 15.3 |
| 60 | 0.1 / 0.1 / 0.1 / 0.1 | 0.05 / 0.05 / 0.05 | 1.48 / 0.57 / 0.02 | 0.00 / 0.00 | 1342 / 624 | 55.0 | 1.9 / 0.0 | 0.1 / 21.7 | 21 | 14.7 / 36.5 / 15.8 |
| 80 | 0.1 / 0.1 / 0.1 / 0.1 | 0.05 / 0.05 / 0.06 | 1.62 / 0.65 / 0.01 | 0.00 / 0.00 | 1357 / 624 | 55.1 | 3.2 / 0.0 | 0.3 / 12.9 | 21 | 14.2 / 37.7 / 15.7 |
| 100 | 96.8 / 32.8 / 30.9 / 33.2 | 0.41 / 0.41 / 8.98 | 20.68 / 10.43 / 0.00 | 0.07 / 0.00 | 4098 / 2689 | 70.2 | 154.0 / 0.0 | 0.6 / 13.3 | 3910 | 129.4 / 111.6 / 139.0 |
| 120 | 128.0 / 42.4 / 42.4 / 43.2 | 0.58 / 0.57 / 12.39 | 28.25 / 14.09 / 0.00 | 0.02 / 0.00 | 4878 / 2648 | 80.4 | 346.7 / 0.0 | 36.2 / 14929.4 | 5133 | 185.2 / 144.8 / 197.1 |
| 140 | 127.1 / 42.5 / 42.5 / 42.1 | 0.58 / 0.57 / 12.37 | 28.29 / 13.88 / 0.00 | 0.00 / 0.00 | 4911 / 2882 | 82.7 | 605.0 / 0.0 | 2.4 / 63.6 | 5076 | 190.8 / 143.8 / 195.9 |
| 160 | 125.4 / 41.3 / 41.9 / 42.2 | 0.59 / 0.58 / 12.64 | 28.80 / 14.25 / 0.00 | 0.01 / 0.00 | 4872 / 2567 | 83.7 | 918.4 / 0.0 | 23.6 / 2312.8 | 5016 | 181.4 / 142.2 / 177.7 |
| 180 | 123.9 / 41.3 / 41.4 / 41.2 | 0.59 / 0.59 / 12.19 | 28.08 / 13.61 / 0.00 | 0.38 / 0.00 | 4862 / 3233 | 83.0 | 894.4 / 0.0 | 31.2 / 3655.7 | 4940 | 190.3 / 139.5 / 181.7 |
| 200 | 126.5 / 42.1 / 42.5 / 41.9 | 0.58 / 0.58 / 12.47 | 28.20 / 14.36 / 0.00 | 0.17 / 0.00 | 5034 / 2646 | 84.7 | 896.7 / 0.1 | 30.4 / 3387.5 | 5087 | 186.3 / 145.2 / 186.6 |
| 220 | 126.2 / 41.9 / 41.9 / 42.5 | 0.59 / 0.58 / 12.22 | 27.99 / 13.72 / 0.00 | 0.03 / 0.00 | 5107 / 2741 | 84.3 | 904.1 / 0.0 | 30.8 / 3203.0 | 5029 | 173.2 / 142.6 / 179.1 |
| 240 | 123.7 / 41.0 / 41.0 / 41.6 | 0.60 / 0.60 / 12.32 | 28.27 / 13.84 / 0.00 | 0.09 / 0.00 | 5070 / 3765 | 84.8 | 902.3 / 0.0 | 31.5 / 3737.4 | 4957 | 194.0 / 140.5 / 175.1 |
| 260 | 122.6 / 40.5 / 40.9 / 41.3 | 0.60 / 0.59 / 12.47 | 28.66 / 14.49 / 0.02 | 0.08 / 0.00 | 4745 / 2662 | 85.7 | 894.9 / 0.0 | 30.9 / 2235.8 | 4906 | 182.2 / 139.8 / 186.4 |
| 280 | 122.2 / 41.1 / 40.5 / 40.5 | 0.60 / 0.59 / 12.13 | 27.47 / 14.07 / 0.00 | 0.01 / 0.00 | 4913 / 2437 | 85.8 | 885.1 / 0.0 | 30.8 / 3302.1 | 4900 | 176.5 / 140.3 / 191.9 |
| 300 | 120.8 / 40.6 / 40.1 / 40.1 | 0.60 / 0.60 / 12.29 | 28.28 / 13.80 / 0.00 | 0.00 / 0.00 | 5085 / 2732 | 86.2 | 878.9 / 0.0 | 30.7 / 3283.7 | 4793 | 169.9 / 140.4 / 156.8 |
| 320 | 119.0 / 39.4 / 39.6 / 40.0 | 0.61 / 0.61 / 12.05 | 27.99 / 13.93 / 0.01 | 0.00 / 0.00 | 4695 / 1220 | 86.2 | 863.0 / 0.0 | 29.5 / 2635.4 | 4784 | 162.0 / 139.3 / 185.9 |
| 340 | 118.6 / 39.6 / 39.5 / 39.5 | 0.62 / 0.61 / 11.80 | 27.10 / 13.44 / 0.00 | 0.00 / 0.00 | 4656 / 1532 | 85.8 | 861.1 / 0.0 | 30.1 / 2331.7 | 4742 | 182.1 / 136.8 / 173.4 |
| 360 | 115.9 / 38.8 / 38.6 / 38.5 | 0.62 / 0.62 / 11.83 | 27.23 / 13.44 / 0.00 | 0.00 / 0.00 | 4698 / 1937 | 86.2 | 850.1 / 0.0 | 22.8 / 2832.3 | 4637 | 185.8 / 136.3 / 150.6 |
| 380 | 112.7 / 37.8 / 37.4 / 37.5 | 0.64 / 0.63 / 11.34 | 26.24 / 12.98 / 0.01 | 0.10 / 0.00 | 4788 / 2873 | 85.0 | 856.1 / 0.0 | 28.5 / 2022.2 | 4513 | 159.2 / 133.7 / 169.5 |
| 400 | 114.5 / 39.4 / 37.0 / 38.0 | 0.65 / 0.64 / 11.46 | 26.39 / 13.18 / 0.00 | 0.23 / 0.00 | 4671 / 1989 | 84.7 | 822.9 / 0.0 | 28.8 / 2699.2 | 4588 | 187.4 / 131.7 / 177.4 |
| 420 | 113.2 / 38.4 / 36.6 / 38.2 | 0.64 / 0.64 / 11.59 | 26.74 / 13.22 / 0.01 | 0.17 / 0.00 | 4965 / 2928 | 85.2 | 813.9 / 0.0 | 28.3 / 3240.7 | 4498 | 203.8 / 131.6 / 140.9 |
| 440 | 112.7 / 37.8 / 37.1 / 37.8 | 0.65 / 0.65 / 11.49 | 26.46 / 13.20 / 0.00 | 0.20 / 0.00 | 4875 / 2474 | 85.1 | 817.5 / 0.4 | 28.6 / 3421.5 | 4523 | 141.8 / 133.3 / 156.0 |
| 460 | 99.5 / 33.9 / 31.3 / 34.3 | 0.65 / 0.65 / 10.35 | 24.77 / 12.85 / 0.02 | 0.07 / 0.00 | 4465 / 1628 | 84.9 | 804.9 / 0.0 | 28.3 / 3303.2 | 2211 | 154.7 / 125.0 / 141.9 |

## Correlations with total FPS

Pearson r over 17 complete 20 s bins from 120–460 s. Last warm was ~104.7 s in sampler time; 100–120 is excluded because it contains ramp. The 460–480 s bin contains job tail/shutdown. `undefined` means a constant series. Correlations of file deltas and GPU FPS with total FPS are partly mechanical.

| Signal | r |
|---|---:|
| fps_03 | +0.977 |
| fps_04 | +0.988 |
| fps_07 | +0.987 |
| supervisor_cpu | -0.980 |
| busiest_thread_cpu | -0.979 |
| supervisor_rss_bytes | -0.960 |
| voluntary_cs_s | -0.786 |
| involuntary_cs_s | -0.250 |
| worker_cpu | +0.921 |
| host_user_pct | +0.875 |
| host_system_pct | +0.807 |
| host_iowait_pct | -0.026 |
| host_irq_pct | undefined |
| host_softirq_pct | +0.143 |
| psi_cpu_avg10 | -0.237 |
| psi_io_avg10 | undefined |
| clock_mean_mhz | +0.454 |
| clock_min_mhz | +0.315 |
| temp_c | -0.569 |
| dirty_kib | -0.269 |
| writeback_kib | -0.315 |
| memavailable_kib | +0.830 |
| cached_kib | -0.962 |
| disk_write_mb_s | -0.101 |
| disk_write_ms_s | +0.298 |
| disk_inflight | -0.341 |
| files_delta | +0.996 |
| power_03_w | +0.340 |
| power_04_w | +0.960 |
| power_07_w | +0.724 |

## Diagnostics and outstanding checks

Read-only kernel journal warning-level inspection covered both attempts: no observed amdgpu `svm_range_restore_work`, NVRM/Xid, GPU reset, hardware/thermal, PCIe, filesystem or I/O errors; several audit callback suppression notices mean suppressed messages cannot be characterized from that journal alone. The 15 worker `render-log.txt` files contained no matching HIP/OptiX/OIDN errors or `CANCELLED`. The run manifest has no failures or unconfirmed releases. No owned ARP, Blender worker, sampler or RSS sidecar remained; NVIDIA returned to 15 MiB and 0% utilization.

No profiling, ledger instrumentation, thermal-throttle counter measurement, alternate worker layout, controlled code variant, or repeated comparative benchmark was run; those are outside this diagnostic or budget. No inference about exact functions causing CPU growth is warranted without further controlled work. No GitHub Actions were dispatched and nothing was merged.
