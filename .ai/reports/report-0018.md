# Report 0018 — Combined utilization/power admission, ceiling 8

**Status: Complete with qualification — Tier escalation recommended for the admission method.** Both runs completed with all frames validated. All recorded decisions followed the configured combined rule. In S, however, HIP03's seventh and OptiX04's sixth workers were retired despite measured before-to-after FPS increases of 8.1% and 4.2%, respectively. Two L retirements also had small positive measured changes. These single windows do not prove causation or repeatability, but the disagreement warrants review before treating this rule as an optimal throughput selector. No merge.

## Setup and outcome

Transferred `8fe3120`; built and installed a local wheel in a fresh venv; **206 host tests passed**. Copied the reviewed report-0017 policy and **removed `max_workers_per_gpu`**, allowing the new default 8 to apply; both manifests confirm 8/8/8. Dedicated GPU identities, HIP 6.4.4 and 512 MiB device floors were retained. All GPUs, GPU denoise, six threads/worker, `--gpu-vram-reserve-mib 512`, other admission settings at defaults. Manifests confirm 90% utilization boundary, +2 percentage points utilization, +4% power, 20 s windows, 5 s settle and minimum 10 samples. The unchanged RAM rule and resource guards remained active.

L used REF-EXTERIOR-0008, 1280×720, 16 samples, frames 1–3600; S used the existing synthetic scene, 640×360, 8 samples, frames 1–40000. SHA256 matched DATA and report 0017: L `953ae74aec6d8a25291429b51d7aed464cc2eb2bd67ee7423cad360173e744fb`, S `201d0143348b6a0ccef91d673ec4fda94cc08d24f4de45f87da006933949b925`. Animation ends at frame 240/24 respectively; subsequent frames are static.

| Run | Exit / validated | Process wall s | External FPS | Render FPS | Mean host CPU | CPU gate episodes / times | Capacity refusals | Peak 03/04/07 | Final 03/04/07 | Power caps 03/04/07 |
|---|---|---:|---:|---:|---:|---|---:|---|---|---|
| L | 0 / 3600 | 264.139 | 13.629 | 13.693 | 32.92% | 0 / none | 0 | 4/4/5 | 3/3/4 | 3/3/4 |
| S | 0 / 40000 | 369.208 | 108.340 | 108.732 | 40.72% | 0 / none | 0 | 7/6/8 | 6/5/8 | 6/5/— |

External FPS = validated frames / process wall time; render FPS is from the manifest. L stopped scaling through the rule caps on all GPUs. S stopped on rule caps at 03=6 and 04=5; HIP07 reached the **ceiling 8**. No CPU-gate episode, VRAM/RAM guard, capacity refusal or job tail stopped an otherwise eligible step in these runs; S's final verdicts were made before tail. No failures, unconfirmed releases, refusal PIDs or restarts. All five retirement victims exited 0 with reason `resource release`; remaining 10/19 L/S workers exited 0 for `shutdown`. L HIP03's retirement requeued no frames; L OptiX04 and HIP07 requeued one frame each, and both were subsequently validated by another worker. Both S retirements requeued none.

Active process time **633.35 s** was within 720 s. Lowest sampled disk availability **122.53 GB**, above the 50 GB floor. No outputs deleted. Raw local evidence and policies remain under `out/handoff-0018/`.

## Spawn / warm times

Each entry is spawn/warm, in seconds since pool start; `—` means not spawned.

| Run / GPU | #1 | #2 | #3 | #4 | #5 | #6 | #7 | #8 |
|---|---|---|---|---|---|---|---|---|
| L 03 | 5.40 / 7.65 | 32.75 / 35.44 | 60.45 / 63.24 | 88.27 / 91.23 | — | — | — | — |
| L 04 | 13.53 / 15.05 | 41.09 / 43.07 | 68.91 / 71.18 | 96.62 / 99.45 | — | — | — | — |
| L 07 | 13.42 / 16.00 | 41.22 / 44.21 | 69.21 / 72.57 | 97.67 / 100.99 | 126.12 / 129.52 | — | — | — |
| S 03 | 5.39 / 6.87 | 31.94 / 33.50 | 58.56 / 60.24 | 85.31 / 87.01 | 112.14 / 114.00 | 139.17 / 141.13 | 166.45 / 168.65 | — |
| S 04 | 12.81 / 13.49 | 39.62 / 40.31 | 65.61 / 66.40 | 92.74 / 93.71 | 120.08 / 121.15 | 147.28 / 148.57 | — | — |
| S 07 | 12.69 / 14.20 | 39.75 / 41.47 | 72.20 / 74.10 | 99.56 / 101.39 | 126.60 / 128.44 | 154.00 / 156.11 | 181.35 / 183.61 | 208.69 / 210.73 |

## Every combined-rule verdict and throughput check

`N` is workers before trial; U/P means the event's utilization/power basis. Utilization is the logged before/after window mean; power is before/after median watts, with relative power rise. FPS counts each GPU's validated completions in its **recorded before and after windows**, each 20 s, divided by 20; Δ is relative FPS change. Rule window timestamps use monotonic clock and were aligned to pool seconds using that trial's warm event and 5 s settle, with sub-millisecond offsets rounded. These are single, discrete windows with other GPUs scaling concurrently, not independent benchmark estimates. K = keep, R = retire.

| Run | GPU | N→N+1 | Basis | Util before→after % | Power before→after W | Power rise % | Action | FPS before→after | Δ FPS % |
|---|---|---|:---:|---|---|---:|:---:|---|---:|
| L | 03 | 1→2 | U | 76.71→94.25 | 186.00→249.00 | 33.87 | K | 2.65→4.05 | +52.8 |
| L | 04 | 1→2 | U | 55.25→93.46 | 135.64→178.81 | 31.82 | K | 3.85→5.95 | +54.5 |
| L | 07 | 1→2 | U | 78.94→94.17 | 185.00→248.00 | 34.05 | K | 2.60→4.00 | +53.8 |
| L | 03 | 2→3 | P | 94.25→99.82 | 249.00→276.50 | 11.04 | K | 4.05→4.50 | +11.1 |
| L | 04 | 2→3 | P | 93.60→99.67 | 178.81→190.53 | 6.55 | K | 5.90→6.25 | +5.9 |
| L | 07 | 2→3 | P | 94.17→99.44 | 248.00→273.50 | 10.28 | K | 4.00→4.45 | +11.3 |
| L | 03 | 3→4 | P | 99.82→100.00 | 276.50→282.00 | 1.99 | R | 4.55→4.60 | +1.1 |
| L | 04 | 3→4 | P | 99.68→100.00 | 190.51→191.03 | 0.27 | R | 6.20→6.30 | +1.6 |
| L | 07 | 3→4 | P | 99.44→99.40 | 273.50→287.00 | 4.94 | K | 4.45→4.60 | +3.4 |
| L | 07 | 4→5 | P | 99.68→100.00 | 287.00→290.00 | 1.05 | R | 4.60→4.50 | −2.2 |
| S | 03 | 1→2 | U | 30.16→44.27 | 93.00→122.00 | 31.18 | K | 15.20→26.20 | +72.4 |
| S | 04 | 1→2 | U | 26.29→44.19 | 67.46→104.21 | 54.47 | K | 15.20→25.80 | +69.7 |
| S | 07 | 1→2 | U | 33.89→48.44 | 90.00→121.50 | 35.00 | K | 14.80→25.45 | +72.0 |
| S | 03 | 2→3 | U | 44.27→61.73 | 122.00→156.00 | 27.87 | K | 26.25→33.20 | +26.5 |
| S | 04 | 2→3 | U | 44.09→58.14 | 103.86→122.42 | 17.87 | K | 25.70→33.05 | +28.6 |
| S | 07 | 2→3 | U | 52.88→60.69 | 126.00→153.00 | 21.43 | K | 24.85→31.80 | +28.0 |
| S | 03 | 3→4 | U | 61.73→68.34 | 156.00→177.00 | 13.46 | K | 33.35→39.15 | +17.4 |
| S | 04 | 3→4 | U | 56.08→67.00 | 121.93→136.71 | 12.12 | K | 32.70→38.95 | +19.1 |
| S | 07 | 3→4 | U | 59.97→74.32 | 152.00→171.00 | 12.50 | K | 32.00→37.30 | +16.6 |
| S | 03 | 4→5 | U | 67.21→74.27 | 177.00→207.50 | 17.23 | K | 39.40→43.30 | +9.9 |
| S | 04 | 4→5 | U | 64.31→73.90 | 136.71→145.22 | 6.22 | K | 38.90→42.10 | +8.2 |
| S | 07 | 4→5 | U | 73.97→80.45 | 169.00→190.00 | 12.43 | K | 37.15→41.00 | +10.4 |
| S | 03 | 5→6 | U | 74.27→83.44 | 207.50→236.00 | 13.73 | K | 43.60→46.05 | +5.6 |
| S | 04 | 5→6 | U | 70.94→69.89 | 145.37→149.53 | 2.86 | R | 42.55→44.35 | +4.2 |
| S | 07 | 5→6 | U | 80.38→82.89 | 186.00→200.00 | 7.53 | K | 41.20→44.00 | +6.8 |
| S | 03 | 6→7 | U | 85.47→73.00 | 236.00→243.00 | 2.97 | R | 46.30→50.05 | +8.1 |
| S | 07 | 6→7 | U | 82.89→85.43 | 200.00→232.00 | 16.00 | K | 43.90→50.35 | +14.7 |
| S | 07 | 7→8 | U | 85.43→93.21 | 232.00→252.50 | 8.84 | K | 50.85→53.40 | +5.0 |

All keeps had positive measured FPS changes. **Every disagreement**, interpreting a retirement against any positive window-FPS change, was L 03 3→4 (+1.1%), L 04 3→4 (+1.6%), S 04 5→6 (+4.2%), and S 03 6→7 (+8.1%). The two small L differences could easily be measurement variation; even the larger S difference requires repeated controlled runs. S HIP07 4→5 was kept (utilization +6.48 points, power +12.43%), unlike report 0017's power-only retirement; this shows the combined rule can avoid that particular observed mismatch, not that it always will.

L ended at **3/3/4, 13.693 render FPS**, compared with report 0017's **3/3/4, 13.553 FPS**. S ended at **6/5/8, 108.732 FPS**, compared with report 0017's **6/6/4, 99.302 FPS**. S job lengths differ (40,000 versus 20,000 frames), and these are single descriptive runs, so neither comparison is a benchmark or causal claim.

## Final layout, RAM and VRAM

Final layout time is the last warm event for a GPU whose final worker was kept, or successful exit of its last retired worker; it is not necessarily the time its verdict was known. Tail is the final pending-frame assignment (L **261.574 s**, S **367.064 s**). FPS counts validated completions on that GPU from final-layout time to tail divided by interval duration; some final trials were still in progress at the interval start. HIP03 and HIP07 are reported side by side below.

| Run | GPU | Final workers | Final-layout s | Tail s | Frames | FPS |
|---|---|---:|---:|---:|---:|---:|
| L | 03 | 3 | 116.791 | 261.574 | 650 | 4.489 |
| L | 04 | 3 | 124.880 | 261.574 | 854 | 6.248 |
| L | 07 | 4 | 155.318 | 261.574 | 492 | 4.630 |
| S | 03 | 6 | 194.069 | 367.064 | 6728 | 38.891 |
| S | 04 | 5 | 174.354 | 367.064 | 6324 | 32.816 |
| S | 07 | 8 | 210.730 | 367.064 | 7932 | 50.738 |

Learned `worker_peak_rss_bytes`: L **3,012,980,736**, S **917,598,208**. All 12 L / 20 S spawns with learned RSS satisfied their recorded `available ≥ 4096 MiB + peak RSS × (starting workers + 1)` check. Each run recorded one `HOST_RAM_WAIT` before the first worker's RSS was known, not a memory shortage: HIP07 #1 waited while HIP03 #1 was starting; available was L **56,644.1 MiB**, S **56,421.1 MiB** and the recorded peak was zero. Minimum independently sampled available host RAM was L **26,569 MiB**, S **47,994 MiB**.

The effective job reserve and each device floor were **536,870,912 bytes**. Final required worker bytes (03/04/07): L **3,783,667,712 / 3,908,042,752 / 3,783,667,712**; S **1,680,515,072 / 1,747,976,192 / 1,680,515,072**. Manifest minimum sampled free VRAM MiB: L **18,177/1,046/14,547**; S **21,344/5,930/19,737**. Values are sampled, not instantaneous guarantees.

## Plots and diagnostics

- Plots: `experiments/power_admission_0018/run-L.png` and `run-S.png`; labels mark verdict and basis (`K/R` and `U/P`). Compact CSVs: `experiments/power_admission_0018/data/run-L.csv` and `run-S.csv`. `experiments/power_admission_0018/plot.py --session <local-session-directory> --case L|S` regenerates them. No raw logs or private paths committed.
- Worker logs had no matched HIP/OptiX/CUDA/OIDN errors or `CANCELLED`; supervisor logs had no `CancelledError`. HIP runtime records mapped HIP 6.4.4 and NVIDIA LD paths remained unset. Read-only kernel journal follow produced no amdgpu warning including `svm_range_restore_work`, no NVRM/Xid or other stop signal, and no journal access error. It recorded unrelated AppArmor denials for a Samba service; no system changes were made. Journal silence is not proof of health.
- Read-only NVIDIA compute-process and GPU-device-holder checks before each run and after completion found no other GPU processes or remaining owned processes. No runtime code, rules or thresholds were changed. No additional runs, stability test, alternating benchmark or GitHub Actions were performed. **Tier escalation recommended** for the measured positive-FPS retirements and possible alternative decision evidence; this single campaign cannot establish optimal counts or causality.
