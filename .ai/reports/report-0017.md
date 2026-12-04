# Report 0017 — Power-step admission and parallel starts

**Status: Complete with qualification — Tier escalation recommended for the decision method.** Both runs completed with all frames validated; the 4% power rule and learned-RSS launch checks behaved as configured in the recorded trials. However, S HIP07 retired its fifth worker after a 3.24% power rise while its measured FPS rose from 39.35 to 42.25 (+7.4%) across the requested 20 s windows. Its post-retirement final-layout rate was 32.52 FPS, while the other GPUs continued scaling. This is a material mismatch warranting method review, not proof of causation: concurrent GPU/CPU activity, sampling and time variation are confounders. No rule, default, reserve or runtime code changes; no merge.

## Setup and outcome

Transferred `71c7c06`. Built and installed a local wheel in a fresh venv; **201 host tests passed**. The report-0016 policy was copied locally, with the obsolete `gpu_admission_window_seconds` entry removed because the utilization gate was removed; otherwise it retained the reviewed dedicated GPU identities, HIP 6.4.4 and 512 MiB device floors. Default power admission was **4%**, **20 s**, **5 s settle**, minimum 10 samples; utilization was diagnostic only. Both runs used all three GPUs, GPU denoise, 6 threads/worker, `--max-workers-per-gpu 6 --gpu-vram-reserve-mib 512`. L used REF-EXTERIOR-0008, 1280×720, 16 samples, frames 1–3600; S used the existing synthetic scene, 640×360, 8 samples, frames 1–20000. SHA256 matched DATA and report 0016: L `953ae74aec6d8a25291429b51d7aed464cc2eb2bd67ee7423cad360173e744fb`, S `201d0143348b6a0ccef91d673ec4fda94cc08d24f4de45f87da006933949b925`. Animation ends at frame 240/24 respectively; subsequent frames are static.

| Run | Exit / validated | Process wall s | External FPS | Render FPS | Mean host CPU | CPU gate episodes | Capacity refusals | Peak 03/04/07 | Final 03/04/07 | Power caps 03/04/07 |
|---|---|---:|---:|---:|---:|---:|---:|---|---|---|
| L | 0 / 3600 | 267.141 | 13.476 | 13.553 | 32.99% | 0 | 0 | 4/4/5 | 3/3/4 | 3/3/4 |
| S | 0 / 20000 | 203.109 | 98.469 | 99.302 | 31.80% | 0 | 0 | 6/6/5 | 6/6/4 | —/—/4 |

External FPS = validated frames / process wall time; render FPS is from the manifest. On S, 03 and 04 reached the ceiling of 6; 07 was power-capped at 4. No CPU admission episode, capacity refusal or RAM shortage prevented a step; no other VRAM limit is indicated. In L the final caps stopped further steps. All four retirement victims exited 0 with reason `resource release` and **empty requeued lists**; they finished/drained their leases, so reassignment of an unfinished lease was not exercised. Remaining L/S 10/16 workers exited 0 for `shutdown`. No failures, unconfirmed releases, refusal PIDs or restarts.

Active process time **470.25 s** was within 720 s. Lowest sampled disk availability **127.46 GB**, above the 50 GB floor. No outputs deleted. Raw local evidence and policies remain under `out/handoff-0017/`.

## Spawn / warm times

Each entry is spawn/warm, in seconds since pool start; `—` means not spawned.

| Run / GPU | #1 | #2 | #3 | #4 | #5 | #6 |
|---|---|---|---|---|---|---|
| L HIP03 | 5.390 / 7.644 | 32.760 / 35.418 | 60.450 / 63.352 | 88.434 / 93.100 | — | — |
| L OptiX04 | 13.520 / 15.044 | 41.708 / 43.535 | 69.283 / 71.517 | 98.909 / 101.530 | — | — |
| L HIP07 | 13.416 / 16.105 | 41.849 / 44.842 | 69.879 / 73.181 | 99.055 / 103.696 | 128.875 / 132.138 | — |
| S HIP03 | 5.338 / 6.877 | 31.898 / 33.504 | 58.621 / 60.256 | 85.349 / 87.081 | 112.262 / 114.131 | 139.366 / 141.322 |
| S OptiX04 | 12.639 / 13.291 | 39.111 / 39.902 | 66.146 / 66.957 | 92.761 / 93.668 | 119.686 / 120.792 | 147.205 / 148.345 |
| S HIP07 | 12.523 / 14.100 | 39.248 / 40.888 | 66.320 / 67.952 | 93.120 / 94.845 | 119.904 / 122.169 | — |

First-worker starts for 03/04/07 were L **5.390/13.520/13.416 s**, S **5.338/12.639/12.523 s**, versus report 0016 L **5.398/21.006/13.419 s**. In L, 04 started 0.103 s after 07, before 07 warmed at 16.105 s; in S the corresponding overlap was 0.115 s, before 07 warmed at 14.100 s. Thus different-GPU starts overlapped, while the first worker remained serialized until a warmed RSS estimate existed.

## Power verdicts and throughput check

Every power-step event is listed. `N` is workers before the trial. `B→A` are the power-window medians in watts, and rise is the recorded relative power increase. Window columns give **start times** for the before and after windows in pool seconds; each is 20 s long. Before-FPS counts that GPU's completions in the 20 s immediately before spawn; after-FPS uses the recorded 20 s after-power window. Window timestamps recorded by the rule use monotonic clock and were aligned to pool seconds using that trial's warm event and 5 s settle; sub-millisecond offsets are rounded. Lag is spawn to verdict. FPS counts are discrete and single-window, not independent benchmark estimates. K = keep, R = retire.

| Run | GPU | N→N+1 | B→A W | Rise % | Action | Before start s | After start s | Lag s | FPS before→after | Δ FPS % |
|---|---|---|---|---:|:---:|---:|---:|---:|---|---:|
| L | 03 | 1→2 | 180.50→244.00 | 35.18 | K | 12.76 | 40.42 | 27.69 | 2.65→3.90 | +47.2 |
| L | 04 | 1→2 | 135.55→177.24 | 30.76 | K | 21.71 | 48.54 | 26.86 | 3.95→5.90 | +49.4 |
| L | 07 | 1→2 | 175.00→251.00 | 43.43 | K | 21.85 | 49.84 | 28.03 | 2.60→4.00 | +53.8 |
| L | 03 | 2→3 | 244.00→275.50 | 12.91 | K | 40.45 | 68.35 | 27.98 | 3.90→4.55 | +16.7 |
| L | 04 | 2→3 | 177.24→189.94 | 7.16 | K | 49.28 | 76.52 | 27.33 | 5.95→6.25 | +5.0 |
| L | 07 | 2→3 | 251.00→273.00 | 8.76 | K | 49.88 | 78.18 | 28.39 | 4.00→4.15 | +3.8 |
| L | 03 | 3→4 | 275.00→280.00 | 1.82 | R | 68.43 | 98.10 | 29.70 | 4.50→4.35 | −3.3 |
| L | 04 | 3→4 | 190.01→191.45 | 0.76 | R | 78.91 | 106.53 | 27.65 | 6.25→6.25 | 0.0 |
| L | 07 | 3→4 | 275.50→287.00 | 4.17 | K | 79.05 | 108.70 | 29.82 | 4.10→4.65 | +13.4 |
| L | 07 | 4→5 | 287.00→287.00 | 0.00 | R | 108.87 | 137.14 | 28.36 | 4.65→4.45 | −4.3 |
| S | 03 | 1→2 | 94.00→132.00 | 40.43 | K | 11.90 | 38.50 | 26.72 | 15.85→26.35 | +66.2 |
| S | 04 | 1→2 | 67.18→105.90 | 57.65 | K | 19.11 | 44.90 | 25.96 | 15.80→26.90 | +70.3 |
| S | 07 | 1→2 | 91.50→128.00 | 39.89 | K | 19.25 | 45.89 | 26.75 | 15.80→26.65 | +68.7 |
| S | 03 | 2→3 | 132.00→161.00 | 21.97 | K | 38.62 | 65.26 | 26.73 | 26.35→34.80 | +32.1 |
| S | 04 | 2→3 | 105.65→124.16 | 17.52 | K | 46.15 | 71.96 | 25.89 | 26.80→34.20 | +27.6 |
| S | 07 | 2→3 | 127.50→152.00 | 19.22 | K | 46.32 | 72.95 | 26.80 | 26.75→34.50 | +29.0 |
| S | 03 | 3→4 | 160.00→199.00 | 24.37 | K | 65.35 | 92.08 | 26.90 | 35.05→39.90 | +13.8 |
| S | 04 | 3→4 | 124.31→137.68 | 10.75 | K | 72.76 | 98.67 | 26.07 | 34.55→39.45 | +14.2 |
| S | 07 | 3→4 | 152.00→183.50 | 20.72 | K | 73.12 | 99.84 | 26.78 | 34.45→39.25 | +13.9 |
| S | 03 | 4→5 | 199.50→216.00 | 8.27 | K | 92.26 | 119.13 | 27.10 | 39.95→43.80 | +9.6 |
| S | 04 | 4→5 | 137.65→145.27 | 5.53 | K | 99.69 | 125.79 | 26.28 | 39.65→42.85 | +8.1 |
| S | 07 | 4→5 | 185.00→191.00 | 3.24 | R | 99.90 | 127.17 | 27.30 | 39.35→42.25 | +7.4 |
| S | 03 | 5→6 | 215.00→237.00 | 10.23 | K | 119.37 | 146.32 | 27.05 | 43.95→48.80 | +11.0 |
| S | 04 | 5→6 | 145.04→158.52 | 9.29 | K | 127.20 | 153.35 | 26.20 | 42.90→47.70 | +11.2 |

All recorded power rises obeyed the specified 4% decision boundary. All keeps corresponded to a positive measured FPS change; three L retirements corresponded to flat/negative measured FPS changes. S HIP07's retirement is the exception described above. L HIP07 3→4 kept at 4.17%, near the threshold; report 0016's long-step L 3→4 last-30 s power changes were +8/+1.6/+7 W on 03/04/07, with warmed-count FPS changes +0.142/+0.028/+0.240. Thus this run's L decisions for 03/04 agree qualitatively with that descriptive evidence, whereas 07 retained a fourth at a borderline 4.17%; the two campaigns use different windows and are not an alternating benchmark.

## Learned RAM and final layout

The learned global `worker_peak_rss_bytes` was L **3,009,089,536** and S **912,977,920**. Per-worker sampled RSS peaks in MiB, by slot #1 onward:

| Run / GPU | #1 | #2 | #3 | #4 | #5 | #6 |
|---|---:|---:|---:|---:|---:|---:|
| L 03 | 2754.0 | 2755.4 | 2736.8 | 2748.4 | — | — |
| L 04 | 2864.3 | 2861.0 | 2869.7 | 2867.9 | — | — |
| L 07 | 2749.7 | 2758.4 | 2743.1 | 2750.8 | 2727.6 | — |
| S 03 | 721.7 | 735.8 | 731.8 | 730.3 | 738.9 | 712.9 |
| S 04 | 858.3 | 858.0 | 855.6 | 870.7 | 858.6 | 861.4 |
| S 07 | 715.2 | 704.6 | 729.2 | 697.6 | 707.1 | — |

Every spawn with a learned RSS satisfied `available ≥ 4096 MiB + peak RSS × (starting workers + 1)` using its recorded values. Each run recorded one `HOST_RAM_WAIT` before the first worker's RSS was known, not a shortage: the candidate was HIP07 #1 while HIP03 #1 was still starting; available memory was L 56,693.6 MiB / S 56,296.7 MiB, with recorded peak RSS zero. Minimum independently sampled host available RAM was **26,817 MiB** L and **49,042 MiB** S. RSS/available-memory values are sampled, not instantaneous guarantees.

Final layout time below is the last warm event for a GPU whose final worker was kept, or the successful exit of the last retired worker; it is not the time when the trial verdict was known. Tail is the final pending-frame assignment (L 264.011 s, S 200.611 s). FPS counts validated completions on that GPU from final-layout time to tail, divided by interval duration; the S 03/04 final trials were still being evaluated during part of these intervals.

| Run | GPU | Final workers | Final-layout s | Tail s | Frames | FPS |
|---|---|---:|---:|---:|---:|---:|
| L | 03 | 3 | 118.758 | 264.011 | 650 | 4.475 |
| L | 04 | 3 | 126.953 | 264.011 | 851 | 6.209 |
| L | 07 | 4 | 157.702 | 264.011 | 489 | 4.600 |
| S | 03 | 6 | 141.322 | 200.611 | 2862 | 48.272 |
| S | 04 | 6 | 148.345 | 200.611 | 2485 | 47.545 |
| S | 07 | 4 | 147.413 | 200.611 | 1730 | 32.520 |

S HIP07's after-trial five-worker window was 42.25 FPS, and its later four-worker final-layout interval was 32.52 FPS. These intervals also differ in what other GPUs are doing; they support investigating the retirement, not a standalone causal measurement.

## Plots and diagnostics

- Plots: `experiments/power_admission/run-L.png` and `run-S.png`. Power verdicts are marked at their event time (`slot:K/R`); lower panel shows utilization. Compact sample CSVs: `experiments/power_admission/data/run-L.csv` and `run-S.csv`. `experiments/power_admission/plot.py --session <local-session-directory> --case L|S` regenerates them. No raw logs or private paths committed.
- Worker logs had no matched HIP/OptiX/CUDA/OIDN errors or `CANCELLED`; supervisor logs had no `CancelledError`. HIP runtime records mapped HIP 6.4.4 and NVIDIA LD paths remained unset. Read-only kernel journal follow produced no amdgpu warning including `svm_range_restore_work`, no NVRM/Xid or other stop signal, and no journal access error; absence of messages is not proof of health.
- Read-only NVIDIA compute-process and GPU-device-holder checks before each run and after completion found no other GPU processes or remaining owned processes. No additional runs, stability test, alternating benchmark or GitHub Actions were performed. The single windows cannot establish optimal counts or causality; **Tier escalation recommended** before treating the 4% rule as a reliable throughput proxy, especially for the S HIP07 4→5 retirement.
