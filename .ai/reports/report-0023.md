# Report 0023 — Parallel exact starts and projected CPU headroom

**Status: Complete with qualification — Tier escalation recommended for admission-method review.** F, S and L completed and all frames validated. Exact starts overlapped across GPUs. Elastic launches with a recorded projection were below 80%; the projected check deferred growth on S and briefly during L startup. On L, identical AMD GPUs ended at 2 and 3 workers and HIP03's third worker was retired on +3.70% power despite a +7.14% FPS change (relative FPS σ 4.89%). On S, HIP03 kept its fifth while HIP07 retired its fifth. These are noisy single 10 s windows, not proof of an incorrect decision, but merit method review; no admission change was made.

This is one unalternated run of each configuration against report 0022, **not a benchmark**. S render FPS was 152.59 vs 154.34 (−1.1%) and L 14.07 vs 14.16 (−0.6%), with different final layouts. The data do not establish whether CPU headroom costs throughput. F's parallel ramp reduced full-layout warm time from about 100.44 to 41.80 s; common steady throughput was 176.27 vs 177.72 FPS. Exact jobs are exempt from the projected-CPU guard; projections reported during their calibration are observations, not proof that this guard was enforced.

## Setup and outcome

Transferred `84a07c0`, fresh venv and locally built wheel SHA256 `fdd58f15680a0e165fbdc4151d6d73012bdbcd80bdcc1bbba9e8d9f188cfedae`. **211 tests passed.** Reused report 0022's local policy copy unchanged: exact poll 0.02 s, 10 s admission windows, ceiling 8, 80% CPU gate, four verification threads; six worker threads, GPU denoise and 512 MiB reserve. Dedicated GPUs 03/04/07 only; integrated GPU disabled. Blender 4.5.17 and HIP 6.4.4 runtime for HIP workers. Synthetic SHA256 `201d0143348b6a0ccef91d673ec4fda94cc08d24f4de45f87da006933949b925`; REF-EXTERIOR-0008 SHA256 `953ae74aec6d8a25291429b51d7aed464cc2eb2bd67ee7423cad360173e744fb`. F/S synthetic 640×360, 8 samples; L 1280×720, 16 samples. Outputs under `out/handoff-0023/run-{F,S,L}/render/`, ext4 partition `nvme1n1p2`; local archive retains manifests, JSONL and logs, none committed raw.

| Run | Layout / frames | Result | Active wall s | Render FPS (0022) | Peak 03/04/07 | Min free GB |
|---|---|---|---:|---|---|---:|
| F | fixed 5/5/5, 1–45000 | 45000/45000, exit 0 | 299 | 151.57 (126.81) | 5/5/5 | 127.53 |
| S | rounds, 1–40000 | 40000/40000, exit 0 | 264 | 152.59 (154.34) | 5/5/5 | 118.18 |
| L | rounds, 1–3600 | 3600/3600, exit 0 | 257 | 14.07 (14.16) | 3/3/4 | 112.31 |

Combined active wall **820 s of 900 s**. Disk guard (50 GB decimal) and budget stop did not trigger. F, S and L used the committed read-only 1 Hz host sampler; unlike 0022 S/L, these runs incurred its 10 s output-tree scans, a further comparison confounder. No system, policy or ARP source changes. All worker exits were 0; no unconfirmed releases or capacity refusals.

## F: exact-layout start timeline

Times are seconds since ARP start, spawn / first validated warm frame. All slots render normal batches only after full layout warms at 41.80 s. 0022 F warmed at 100.44 s. After the first learned-RSS worker, starts on separate GPUs overlapped: for example 04#1, 07#1 and 03#2 spawned at 12.237, 12.257 and 12.279 s, respectively, before those workers warmed. Each GPU still has at most one starting worker. `HOST_RAM_WAIT` at 5.354 s recorded one worker starting and no learned peak RSS; available 56964.84 MiB, required 4096 MiB. This was the intended initial wait, not a RAM exhaustion.

| GPU | #1 spawn / warm | #2 | #3 | #4 | #5 |
|---|---|---|---|---|---|
| 03 | 5.33 / 6.68 | 12.28 / 13.60 | 19.33 / 20.65 | 26.40 / 27.71 | 33.47 / 34.76 |
| 04 | 12.24 / 12.82 | 19.29 / 19.81 | 26.36 / 26.89 | 33.43 / 33.96 | 40.48 / 40.99 |
| 07 | 12.26 / 13.60 | 19.31 / 20.63 | 26.38 / 27.71 | 33.45 / 34.76 | 40.51 / 41.80 |

Common 120–280 s, after both F layouts warmed and before either tail; FPS from validated completions, host CPU from ARP's per-sample readings and Tctl/PSI from the host sampler. Tctl is not used by the guard. 0022 / 0023: FPS **177.72 / 176.27**, CPU **74.49% / 74.62%**, Tctl **94.17 / 95.98 °C**, CPU PSI avg10 **5.10% / 5.23%**. The first run's sampler alignment was ~0.508 s and this run's ~0.539 s; boundaries have sub-second uncertainty. F's 0023 maximum sampled Tctl was 96.625 °C. These temperatures were recorded, not used as control inputs; no thermal alarm was observed.

## CPU guard and recorded deferrals

`cpu_admission` below is the complete manifest section apart from field names abbreviated in the header. Each run has window 3 s, max age 1.5 s, sample interval 0.5 s and threshold 80%. Blocked episodes/sampled blocked are the ordinary CPU gate; headroom blocked is launch-level; deferrals count logged round-defer episodes, not every denied poll. Last worker estimate is whatever was last measured, not a steady-state average (F's workers were idle during calibration).

| Run | blocked episodes | sampled blocked | headroom blocked decisions | round deferrals | last worker CPU cores |
|---|---:|---:|---:|---:|---:|
| F | 0 | 0 | 0 | 0 | 0.071660 |
| S | 0 | 0 | 0 | 1 | 1.663754 |
| L | 0 | 0 | 0 | 2 | 1.230759 |

All `CPU_ROUND_DEFERRED` notes, as logged (seconds from supervisor log; candidate BDF suffixes shown):

| Run / s | candidates | gate 3 s average % | sample age s | projected % | largest warm-worker cores |
|---|---|---:|---:|---:|---:|
| S / 96.158 | 03,04,07 | 73.465 | 0.143 | 88.376 | 1.590 |
| L / 14.626 | 03,04 | 15.604 | 0.245 | 106.947 | 6.742 |
| L / 15.450 | 03,04 | 24.067 | 0.042 | 82.637 | 3.962 |

S's deferral was logged immediately after round 4, while two fifth workers were being retired; 04 and 07 were capped at 4. 03 remained uncapped at 5 and no further round opened before the tail; the logged headroom defer is evidence of a block, but it does not by itself establish the cause of every subsequent wait. No per-launch headroom-blocked decisions were logged. L's two early deferrals occurred during first-worker startup (warm-worker estimate temporarily 6.74 then 3.96 cores); all later rounds opened and were settled by the admission rule. Thus the CPU check **did reject round-opening attempts during L startup**, contrary to the expectation of no headroom deferrals on the heavy scene; because the admission baseline was also forming, these notes alone do not quantify any delay. It did not leave an uncapped GPU waiting at the end.

Of the recorded launch projections, none was ≥80% (maximum F 3.506%, S 79.674%, L 37.536%). Each run's first launch had no projection because no warm-worker estimate existed; it cannot be verified against a nonexistent number. Exact F is explicitly exempt from projected headroom. Sampled host CPU peaks were F 77.52%, S 77.30%, L 79.13%; no raw ARP CPU sample reached 80%, but sampling cannot guarantee no transient exceeded it.

## Round openings: CPU and projection

The true round-open projection is **not logged**. Table values marked proxy reconstruct it from the first associated spawn's recorded one-worker projection plus the recorded worker estimate for each additional candidate, assuming no intervening samples or starting-state changes. Gate average is at that first spawn; latest host sample is the last valid `cpu-samples.jsonl` reading before opening. Therefore these are not exact round-open observations; recorded per-launch values are in `*-launches.csv`. A projection can differ slightly across actual spawns as time advances.

| Run / round | open s | latest host % | gate avg % | worker cores | projected all candidates % (proxy) |
|---|---:|---:|---:|---:|---:|
| S / 1 | 28.71 | 19.11 | 18.51 | 1.777 | 35.77 |
| S / 2 | 45.26 | 37.65 | 35.47 | 1.767 | 54.22 |
| S / 3 | 62.03 | 52.60 | 50.20 | 1.725 | 68.78 |
| S / 4 | 78.98 | 63.50 | 64.02 | 1.670 | 79.67 |
| L / 1 | 30.76 | 16.03 | 14.23 | 1.269 | 27.93 |
| L / 2 | 48.98 | 27.71 | 25.78 | 1.259 | 39.51 |
| L / 3 | 82.94 | 30.68 | 29.06 | 1.234 | 34.53 |

## S and L round verdicts

One row per GPU verdict. FPS, power and utilization show before→after and reported σ of change: FPS/power σ are relative fractions; utilization σ is percentage points. `—` means signal ineligible or unavailable. Decision rise is relative % for FPS/power or points for utilization. Pool values are before→after FPS and total-check outcome. Open→verdict is shared by candidates within a round.

### S

| Round / open s | GPU | Duration s | FPS before→after (σ) | W before→after (σ) | Util before→after (σ) | Decision / rise | Pool before→after / outcome |
|---|---|---:|---|---|---|---|---|
| 1 / 28.71 | 03 | 16.55 | 23.30→39.40 (0.0440) | 112.50→179.00 (0.0528) | 47.25→71.95 (1.9133) | keep / utilization +24.70 pt | 70.10→121.20 / ok |
| 1 / 28.71 | 04 | 16.55 | 23.90→43.30 (0.0201) | 102.28→145.53 (0.0119) | 36.50→69.21 (4.4811) | keep / power +42.28% | 70.10→121.20 / ok |
| 1 / 28.71 | 07 | 16.55 | 22.90→38.50 (0.0207) | 109.00→171.00 (0.0353) | 52.30→76.84 (3.1605) | keep / fps +68.12% | 70.10→121.20 / ok |
| 2 / 45.26 | 03 | 16.76 | 39.40→51.90 (0.0360) | 179.00→250.00 (0.0597) | 71.95→89.53 (2.8101) | keep / fps +31.73% | 121.20→153.20 / ok |
| 2 / 45.26 | 04 | 16.76 | 43.30→51.00 (0.0123) | 145.53→164.57 (0.0146) | 69.21→82.79 (6.5789) | keep / fps +17.78% | 121.20→153.20 / ok |
| 2 / 45.26 | 07 | 16.76 | 38.50→50.30 (0.0193) | 171.00→235.00 (0.0468) | 76.84→88.05 (5.6460) | keep / fps +30.65% | 121.20→153.20 / ok |
| 3 / 62.03 | 03 | 16.95 | 51.90→58.50 (0.0219) | 249.50→285.50 (0.0489) | 89.25→95.25 (2.4925) | keep / fps +12.72% | 153.30→170.90 / ok |
| 3 / 62.03 | 04 | 16.95 | 51.00→54.80 (0.0150) | 164.67→174.07 (0.0142) | 83.55→95.45 (5.8448) | keep / power +5.71% | 153.30→170.90 / ok |
| 3 / 62.03 | 07 | 16.95 | 50.40→57.60 (0.0182) | 235.50→281.00 (0.0420) | 88.45→97.15 (5.6695) | keep / fps +14.29% | 153.30→170.90 / ok |
| 4 / 78.98 | 03 | 17.17 | 58.30→60.90 (0.0271) | 285.50→295.50 (0.0400) | — | keep / fps +4.46% | 170.70→176.30 / ok |
| 4 / 78.98 | 04 | 17.17 | 54.80→56.60 (0.0107) | 174.07→180.28 (0.0068) | — | retire / power +3.57% | 170.70→176.30 / ok |
| 4 / 78.98 | 07 | 17.17 | 57.60→58.80 (0.0153) | 281.00→285.00 (0.0204) | — | retire / fps +2.08% | 170.70→176.30 / ok |

### L

| Round / open s | GPU | Duration s | FPS before→after (σ) | W before→after (σ) | Util before→after (σ) | Decision / rise | Pool before→after / outcome |
|---|---|---:|---|---|---|---|---|
| 1 / 30.76 | 03 | 18.22 | 2.70→4.20 (0.0839) | 199.00→270.00 (0.0383) | 81.80→100.00 (3.0056) | keep / power +35.68% | 9.60→14.90 / ok |
| 1 / 30.76 | 04 | 18.22 | 4.20→6.60 (0.0516) | 145.65→197.33 (0.0083) | 73.10→98.26 (5.4751) | keep / power +35.48% | 9.60→14.90 / ok |
| 1 / 30.76 | 07 | 18.22 | 2.70→4.10 (0.0782) | 192.50→255.00 (0.0281) | 80.35→100.00 (2.8147) | keep / power +32.47% | 9.60→14.90 / ok |
| 2 / 48.98 | 03 | 18.46 | 4.20→4.50 (0.0489) | 270.00→280.00 (0.0139) | — | retire / power +3.70% | 14.90→15.40 / ok |
| 2 / 48.98 | 04 | 18.46 | 6.60→6.30 (0.0336) | 197.33→191.50 (0.0033) | — | retire / power -2.95% | 14.90→15.40 / ok |
| 2 / 48.98 | 07 | 18.46 | 4.10→4.60 (0.0367) | 255.00→284.00 (0.0112) | — | keep / power +11.37% | 14.90→15.40 / ok |
| 3 / 82.94 | 07 | 18.01 | 4.60→4.70 (0.0597) | 286.00→289.50 (0.0082) | — | retire / power +1.22% | 15.60→15.30 / ok |

S ended **5/4/4**: 04 and 07 retired their fifth on per-GPU rule caps; 03 kept its fifth and remained uncapped when the job reached its tail, with the CPU-round deferral above. L ended **2/2/3**: 03 and 04 retired their third, 07 retired its fourth; each was capped by the per-GPU rule. No VRAM or RAM capacity refusal or ceiling stopped either job. S positive-FPS retirements: 04 fifth +3.28% and 07 fifth +2.08%; L positive-FPS retirements: 03 third +7.14%, 07 fourth +2.17%. All were below the selected signal's threshold, except the FPS change for L 03 was above 4%; the deciding power signal was below threshold. No kept verdict had a negative FPS change.

S's render FPS 152.59 vs 0022 S 154.34, host CPU manifest mean 58.82% vs 63.20%; L 14.07 vs 14.16, CPU 28.01% vs 31.27%. Full-run 0023 sampler means: S CPU PSI avg10 **2.19%**, Tctl **92.38 °C**; L **0.17%**, **84.45 °C**. Report 0022 S/L did not collect PSI/Tctl, so direct comparison is unavailable. These whole-run means include warmup and job tail and are not matched-layout steady comparisons.

## Artifacts and diagnostics

`experiments/parallel_exact_cpu/` contains `F-cpu.png`, `S-cpu.png`, `L-cpu.png` with the 80% line and recorded spawn/defer projections; sanitized CPU, launch, round, deferral, GPU and FPS CSVs; and `S-rounds.png` / `L-rounds.png`. Scripts reproduce the data from the local archive; round plots reuse `experiments/background_verification/analyze_rounds.py`. No raw logs or private scene paths are committed. `HOST_RAM_WAIT` was also observed at initial single-worker learning for S and L, each with more than 56 GiB available; no RAM exhaustion.

Read-only kernel journal had one non-fatal `svm_range_restore_work [amdgpu]` CPU-hog warning during L, the previously observed class; no matching Xid, reset, critical thermal alarm, hardware, PCIe, filesystem or I/O error was observed. F/S/L worker render logs had no matching HIP/OptiX/OIDN error, `CANCELLED` or `INVALID_FRAME`; supervisor logs had no `INVALID_FRAME`, `CancelledError` or executor error. Manifests report complete and no unconfirmed releases. No owned ARP, Blender worker or sampler remained; NVIDIA returned to 15 MiB and 0% utilization. Journal silence beyond the warning is not proof of health.

No profiler, alternating repeat benchmark, thermal throttle counters, additional workloads or GitHub Actions were run. No merge to main.
