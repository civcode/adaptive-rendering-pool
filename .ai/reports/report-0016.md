# Report 0016 — Per-GPU power response to 60-second worker steps

**Status: Complete with qualification.** Both requested runs completed and all frames validated. L reached four workers on all GPUs and held each count for at least 60 s before the tail. S reached the tail too early for the requested 60 s at four: HIP03's fourth worker warmed only 4.49 s before the tail, and OptiX04/HIP07 never started a fourth. This is a workload-tail limit, not a guard failure. Results are descriptive single runs, not a benchmark or a validated admission rule. No merge.

## Setup and outcome

Transferred `2ba6dc7`; a fresh venv and locally built installed wheel passed **196 host tests**. Before rendering, read-only idle checks gave AMD03/07 sysfs power 10/12 W and busy 0/0%; NVIDIA NVML returned 7.924 W and 0% (independent `nvidia-smi` 8.28 W). The reviewed report-0014 policy copy selected all three dedicated GPUs, HIP 6.4.4, six threads per worker, 512 MiB floors; the integrated GPU remained disabled. The reference SHA256 matched DATA (`953ae74aec6d8a25291429b51d7aed464cc2eb2bd67ee7423cad360173e744fb`); the existing synthetic scene matched `201d0143348b6a0ccef91d673ec4fda94cc08d24f4de45f87da006933949b925`. No private scene or policy was committed.

Both runs used GPU denoise, `--max-workers-per-gpu 4 --worker-step-seconds 60 --worker-admission-gpu-threshold-percent 0 --gpu-vram-reserve-mib 512`; hence the GPU utilization gate was off and the step schedule on. L: 1280×720, 16 samples, frames 1–4000. S: 640×360, 8 samples, frames 1–14000. Scene animation ends at frame 240 for L and 24 for S; later frames are static. All guards remained active. Before each run, read-only compute-process and GPU-device-holder checks found no other GPU processes.

| Run | Exit / validated | Process wall s | External FPS | Render FPS | Mean host CPU | Peaks 03/04/07 | CPU gate episodes | Capacity refusals |
|---|---|---:|---:|---:|---:|---|---:|---:|
| L | 0 / 4000 | 311.141 | 12.8559 | 12.9094 | 29.87% | 4/4/4 | 0 | 0 |
| S | 0 / 14000 | 199.083 | 70.3226 | 70.9084 | 20.01% | 4/3/3 | 0 | 0 |

External FPS is validated frames divided by child-process wall time. Both manifests report GPU samples every 0.5 s, NVIDIA source NVML, step schedule 60 s and GPU admission gate disabled. No invalid/missing power or utilization readings were recorded. No failures, unconfirmed releases, refusal PIDs or restarts; all 12 L and 10 S workers exited 0 with reason `shutdown`. Active time **510.22 s** was within 720 s; lowest sampled disk availability exceeded **108 GB**, above the 50 GB floor. No outputs deleted. Raw local evidence and policies remain under `out/handoff-0016/`.

Effective reserve/floor were 536,870,912 bytes on each GPU. Final required worker bytes (03/04/07) were L **3,783,618,560 / 3,908,042,752 / 3,783,618,560**, S **1,684,643,840 / 1,747,976,192 / 1,684,643,840**. S is about 1.57/1.63/1.57 GiB per worker, consistent with the approximate 1.5 GB expectation to within measurement/unit differences. Manifest sampled free VRAM minima MiB were L **18,155 / 1,046 / 18,177**, S **26,158 / 10,925 / 27,752**.

## Spawn / warm times

Each entry is spawn/warm in seconds since pool start; `—` means not spawned before tail. The next spawn on a GPU followed its prior warm by at least 60 s. Additional global serialization, calibration and readiness can extend the interval.

| Run / GPU | #1 | #2 | #3 | #4 |
|---|---|---|---|---|
| L HIP03 | 5.398 / 7.650 | 67.670 / 70.236 | 130.342 / 133.129 | 193.172 / 196.656 |
| L OptiX04 | 21.006 / 22.515 | 84.278 / 86.051 | 146.871 / 149.183 | 210.864 / 213.579 |
| L HIP07 | 13.419 / 15.692 | 75.969 / 78.474 | 138.541 / 141.386 | 202.354 / 205.414 |
| S HIP03 | 5.407 / 6.936 | 67.043 / 68.654 | 128.745 / 130.353 | 190.366 / 192.294 |
| S OptiX04 | 19.978 / 20.664 | 82.146 / 82.834 | 143.888 / 144.711 | — |
| S HIP07 | 12.423 / 13.924 | 74.778 / 76.354 | 136.432 / 138.120 | — |

The job tail, identified by final pending-frame assignment, began at **308.396 s** for L and **196.784 s** for S. Thus S had only 52.07 s at OptiX04 #3, 58.66 s at HIP07 #3, and 4.49 s at HIP03 #4 before tail; the other S stretches exceeded 60 s. L had 60.02–111.74 s per warmed count.

## Per-GPU warmed-count stretches

Each interval starts at that GPU's warm event and ends at its next membership change (normally the next spawn) or job tail, whichever comes first. FPS is that GPU's validated completions divided by the **whole** stretch duration, so it includes initial settling; it is a warmed-count rate, not a claim that the entire stretch was thermally or electrically settled. Power is the sample mean, median, median absolute deviation (MAD, not scaled), and median over the final 30 s. Utilization is sample mean/median. AMD power is hwmon `power1_average`; NVIDIA is NVML board power. These are whole-GPU readings and include existing system activity.

Settling is the first sampled time after warming whose **trailing 10 s power median** stays within ±2% of the last-30 s median for all subsequent eligible rolling medians through that stretch. A rolling window must span at least 9.5 s of samples, so the earliest observable settling is about 10 s. `—` means no such sustained interval was observed, or (for S 03 #4) no 30 s reference existed. This is retrospective and says nothing about behavior after the observed stretch; values near the end have little remaining confirmation time. `*` marks the too-short S 03 #4 rate, which is not a steady-state conclusion.

| Run | GPU | Workers | Duration s | FPS | Power W mean / median / MAD / last30 median | Util % mean / median | Settle s |
|---|---|---:|---:|---:|---|---|---:|
| L | 03 | 1 | 60.02 | 2.682 | 176.02 / 183 / 18 / 182 | 75.25 / 80 | 50.5 |
| L | 03 | 2 | 60.11 | 3.926 | 245.53 / 250 / 15 / 256 | 95.16 / 100 | — |
| L | 03 | 3 | 60.04 | 4.413 | 275.79 / 280 / 7 / 280 | 98.88 / 100 | 26.2 |
| L | 03 | 4 | 111.74 | 4.555 | 285.73 / 288 / 6 / 288 | 99.52 / 100 | 24.2 |
| L | 04 | 1 | 61.76 | 3.902 | 132.92 / 134.88 / 4.92 / 134.62 | 60.65 / 58.5 | — |
| L | 04 | 2 | 60.82 | 5.936 | 179.13 / 179.03 / 3.89 / 177.63 | 88.05 / 98 | 26.8 |
| L | 04 | 3 | 61.68 | 6.258 | 189.86 / 190.61 / 1.43 / 190.60 | 97.94 / 100 | 9.5 |
| L | 04 | 4 | 94.82 | 6.286 | 191.52 / 192.18 / 1.02 / 192.20 | 99.91 / 100 | 10.0 |
| L | 07 | 1 | 60.28 | 2.621 | 176.46 / 182 / 23 / 185.5 | 75.16 / 78 | 59.7 |
| L | 07 | 2 | 60.07 | 3.896 | 248.56 / 255 / 9 / 257 | 97.19 / 100 | 19.0 |
| L | 07 | 3 | 60.97 | 4.363 | 279.08 / 284 / 6 / 284 | 98.55 / 100 | 20.3 |
| L | 07 | 4 | 102.98 | 4.603 | 289.50 / 291 / 4 / 291 | 99.72 / 100 | 10.0 |
| S | 03 | 1 | 60.11 | 15.705 | 92.35 / 94 / 6 / 93 | 32.42 / 34 | 55.3 |
| S | 03 | 2 | 60.09 | 27.076 | 131.60 / 135 / 9 / 130 | 51.56 / 53 | — |
| S | 03 | 3 | 60.01 | 34.709 | 165.13 / 169 / 15 / 164.5 | 63.54 / 65 | — |
| S | 03 | 4* | 4.49 | 41.206* | 203.00 / 204.5 / 9 / — | 76.00 / 76.5 | — |
| S | 04 | 1 | 61.48 | 15.875 | 69.60 / 69.89 / 1.30 / 69.89 | 28.29 / 31 | 52.9 |
| S | 04 | 2 | 61.05 | 26.845 | 109.09 / 110.24 / 4.12 / 107.67 | 38.90 / 35 | — |
| S | 04 | 3 | 52.07 | 34.471 | 123.89 / 123.84 / 1.69 / 123.62 | 55.63 / 55 | 12.6 |
| S | 07 | 1 | 60.85 | 15.184 | 87.67 / 88 / 7 / 88 | 34.34 / 35 | 55.0 |
| S | 07 | 2 | 60.08 | 26.682 | 118.69 / 125.5 / 8.5 / 124.5 | 51.16 / 55 | 55.4 |
| S | 07 | 3 | 58.66 | 33.820 | 157.45 / 158 / 12.5 / 154.5 | 68.41 / 69 | 57.3 |

## Step changes

Δ power is the difference of the two stretches' last-30 s medians; Δ FPS is the difference of their full warmed-count rates; Δ utilization is the difference in mean percentage points. Settling refers to the **new** count. `—` means unavailable/not observed; the S HIP03 3→4 rate is only a 4.49 s tail-adjacent observation.

| Run | GPU | Step | Δ power W | Δ FPS | Δ utilization pp | New settling s |
|---|---|---|---:|---:|---:|---:|
| L | 03 | 1→2 | +74.00 | +1.244 | +19.91 | — |
| L | 03 | 2→3 | +24.00 | +0.487 | +3.72 | 26.2 |
| L | 03 | 3→4 | +8.00 | +0.142 | +0.63 | 24.2 |
| L | 04 | 1→2 | +43.00 | +2.034 | +27.40 | 26.8 |
| L | 04 | 2→3 | +12.97 | +0.322 | +9.90 | 9.5 |
| L | 04 | 3→4 | +1.60 | +0.028 | +1.97 | 10.0 |
| L | 07 | 1→2 | +71.50 | +1.274 | +22.03 | 19.0 |
| L | 07 | 2→3 | +27.00 | +0.467 | +1.36 | 20.3 |
| L | 07 | 3→4 | +7.00 | +0.240 | +1.18 | 10.0 |
| S | 03 | 1→2 | +37.00 | +11.370 | +19.15 | — |
| S | 03 | 2→3 | +34.50 | +7.634 | +11.98 | — |
| S | 03 | 3→4 | — | +6.497* | +12.46* | — |
| S | 04 | 1→2 | +37.78 | +10.971 | +10.62 | — |
| S | 04 | 2→3 | +15.95 | +7.626 | +16.73 | 12.6 |
| S | 07 | 1→2 | +36.50 | +11.498 | +16.82 | 55.4 |
| S | 07 | 2→3 | +30.00 | +7.138 | +17.25 | 57.3 |

L showed smaller incremental power and warmed-count FPS gains at higher counts, especially NVIDIA 3→4; S showed larger gains through 3 with lower utilization, but its fourth-count evidence is inadequate. AMD power samples were visibly noisier than NVIDIA's in these runs: L MAD was 4–23 W on AMD versus about 1–5 W on NVIDIA; S MAD was 6–15 W versus about 1–4 W. The requested strict 2% retrospective criterion often failed or was met near the end, particularly in S; it does not establish a general settle time. These observations should inform a designed, repeated evaluation rather than imply that power alone proves marginal throughput.

## Plots, data and diagnostics

- Plots: `experiments/power_response/run-L.png`, `experiments/power_response/run-S.png`. Triangles mark each GPU's warm events and slot number; the dotted line is job tail.
- Reproducible script: `experiments/power_response/plot.py`; invoke with `--session <local-session-directory> --case L|S`. It reads local session files and outputs the plots and compact numeric CSVs. CSVs: `experiments/power_response/data/run-L.csv` and `run-S.csv`; they contain only seconds, BDF, power, utilization and worker counts, not private paths or raw logs.
- Worker logs had no matched HIP/OptiX/CUDA/OIDN errors or `CANCELLED`; supervisor logs had no `CancelledError`. All HIP runtime records mapped HIP 6.4.4 and NVIDIA LD paths remained unset. Kernel monitoring captured one non-fatal `svm_range_restore_work [amdgpu] hogged CPU` warning (1027 occurrences reported); no named hardware stop signal or journal-access error. No tuning was performed. Journal silence is not proof of health.
- After both runs, NVIDIA compute-process and GPU-device-holder checks found no owned processes. No runtime code, rules or thresholds were changed. No additional runs, stability test, alternating benchmark or GitHub Actions were performed; in particular S was not lengthened to force a fourth plateau.
