# Report 0011 — Marginal-gain admission, ceilings 3 and 6

**Status: Complete with qualification — Tier escalation recommended for estimator review.** Both requested A/B/C/D campaigns completed; a clean-baseline lifecycle defect was corrected and re-observed on A/B/C with ceiling 6. The native data show correct trial serialization and one clean retirement before the fix, but noisy and sometimes absolute verdicts; they do not establish that the estimator reliably selects the optimal worker count. No merge. Raw evidence, policies and rendered frames remain under `out/handoff-0011/`.

## Setup and correction

Transferred runtime `31e028b6f1e3b28f96bfe3f9f50afa72c29c000f`; local wheel SHA256 `37bb764f3ddc5ea1f6d4b2a1cd4ac986b3ca28e5b47161b0fe60d6f8ba1caf35`, **185 host tests passed**. Reference scene SHA256 matched `953ae74aec6d8a25291429b51d7aed464cc2eb2bd67ee7423cad360173e744fb`; synthetic copy SHA256 `201d0143348b6a0ccef91d673ec4fda94cc08d24f4de45f87da006933949b925`. Policy copied from report 0009: HIP6 runtime for HIP workers, HIP03/OptiX04/HIP07, integrated GPU disabled, 1024 MiB reserve, 512 MiB floors, 6 CPU threads/worker, CPU gate 80%, RAM floor 4096 MiB, 5/3/30 s scale delays. Every case used 3,600 frames, denoise on/GPU requested; A/D reference at 1280×720 and 16 samples, B/C synthetic at 640×360 and 8 samples, output FPS metadata 30. A/B gain default 10%, window 8; C/D gain disabled. Reference animation ends at 240 and synthetic at 24, so later frames are static.

**Lifecycle defect found in original native data:** after a trial worker was kept or retained as inconclusive, its warm event was intentionally ignored during the trial, but the supervisor did not reset the baseline start after the verdict. Later baselines included completions from before one or more retained workers joined, contrary to the specified clean-window method. For example, 3A's first three second-worker baselines all start at 22.41 s despite a kept worker at 34.08 s. The original 3/6 campaign verdicts below are recorded faithfully but must not be interpreted as clean-baseline evidence.

Corrected `arp/render_pool_host.py` to mark a membership change after a keep/inconclusive verdict; retirement still resets through its existing drain event. This preserves the decision method, 10% threshold, window and all guards/defaults. Added a real-supervisor lifecycle regression asserting later baselines start after the preceding retained trial. The rebuilt installed wheel SHA256 `d497072d10622e9cf7ec97ee4c2a9e2242c4732dc0f60a14aa89c54c31ef3000`; **186 tests passed**. Fixed6 A/B/C were repeated within the remaining second-campaign budget; fixed6 D was omitted because less than the measured reference-run time remained. D6 had already completed with gain off, and the fix only applies when gain is enabled. No other ARP code changes.

The Human User explicitly lifted the 20% storage limit and set a 50 GB floor for both campaigns. A later request to delete rendered frames was not executed because the project storage rules require retained outputs not be deleted; available space stayed above the floor. No system/driver/affinity changes or deliberately induced pressure.

## Per-run outcomes and per-GPU comparison

All listed runs exit **0**, complete `arp-3`, **3,600/3,600** validated frames, CPU-gate blocked episodes **0**, no capacity refusals, telemetry gaps, unconfirmed releases or frame failures. HIP03/OptiX04/HIP07 ordering. Rates are per-GPU render-phase FPS; global external FPS is process creation through exit. These are single descriptive observations, not a benchmark. “Caps” are the rule's final caps; `—` means none recorded, not zero workers. All workers exited 0 with reason `shutdown`, except the single 6A trial worker noted below.

| Campaign/run | Gain | External FPS | Render FPS | Peaks | Per-GPU frames | Per-GPU FPS | Mean host CPU % | Final rule caps |
|:---|:---:|---:|---:|:---|:---|:---|---:|:---|
| 3A | on | 13.5497 | 13.6165 | 3/3/3 | 1094/1486/1020 | 4.1379/5.6206/3.8580 | 29.932 | 04=3 |
| 3B | on | 54.9181 | 55.8269 | 3/3/3 | 1470/1220/910 | 22.7960/18.9191/14.1118 | 15.921 | 03=3, 07=3 |
| 3C | off | 54.9186 | 55.6161 | 3/3/3 | 1479/1215/906 | 22.8489/18.7704/13.9967 | 16.165 | — |
| 3D | off | 13.5750 | 13.6306 | 3/3/3 | 1089/1488/1023 | 4.1233/5.6340/3.8734 | 30.003 | — |
| 6A | on | 13.5243 | 13.5908 | 3/3/4 | 1095/1485/1020 | 4.1339/5.6062/3.8507 | 29.979 | 03=3, 07=3 |
| 6B | on | 54.9417 | 55.5315 | 3/3/3 | 1465/1220/915 | 22.5982/18.8190/14.1143 | 16.026 | 03=3, 07=3 |
| 6C | off | 54.9491 | 55.7963 | 3/3/3 | 1463/1222/915 | 22.6750/18.9398/14.1816 | 16.062 | — |
| 6D | off | 13.3921 | 13.4449 | 6/3/6 | 1089/1491/1020 | 4.0671/5.5684/3.8094 | 41.820 | — |
| fixed6A | on | 13.4970 | 13.5649 | 3/3/3 | 1093/1488/1019 | 4.1184/5.6068/3.8396 | 29.608 | 03=3, 04=3, 07=3 |
| fixed6B | on | 54.9302 | 55.7834 | 3/3/3 | 1480/1215/905 | 22.9332/18.8269/14.0233 | 15.996 | 03=3, 04=3, 07=3 |
| fixed6C | off | 55.3550 | 55.9067 | 3/3/3 | 1473/1227/900 | 22.8752/19.0549/13.9767 | 16.039 | — |

The original ceiling-3 A/D and B/C pairs reached the same peaks; they do not isolate whether keeps paid off. Original ceiling-6 6A retired HIP07 #4 and capped it at 3; 6D instead reached 6 HIP07 workers and delivered 3.8094 versus 6A's 3.8507 HIP07 render FPS. This is descriptively consistent with no added throughput at six, **not** a benchmark and the 6A verdict had a contaminated baseline. HIP03 reached 6 in 6D versus 3 in fixed6A, with 4.0671 versus 4.1184 FPS; fixed6A's cap was **inconclusive**, not proof that extra workers lacked gain. OptiX stayed at three even in 6D, so the comparison does not establish a rule-imposed limit there. B/C peaked at three regardless of ceiling or rule, because the short light workload drained before further scaling; they cannot validate the pay-off of higher counts. Each run's startup/drain contributes to per-GPU rates.

## Every marginal-gain verdict

`3`, `6`, and `fixed6` identify original ceiling-3, original ceiling-6, and corrected ceiling-6. Times are approximate seconds from supervisor render-phase start; baseline and after counts are trial-GPU / all-other-GPU completed frames. Gain and noise are percentages, noise is one standard error (decision uses ±2SE). `—` means unavailable; tail verdicts had no measured window. “Before” for tail verdicts is inferred from the trial slot. Original 3/6 baseline windows after retained trials may be contaminated as described above.
| Campaign/run | GPU#worker | Before | Verdict | Method | Gain ± 1SE (%) | Baseline GPU/other frames; start→end s | After GPU/other frames; start→end s | Trial spawn→verdict s | Reason |
|:---|:---|---:|:---|:---|:---|:---|:---|:---|:---|
| 3A | 03:00.0#2 | 1 | keep | relative | 42.7 ± 16.0 | 16/38; 22.41→28.32 | 9/17; 31.39→34.08 | 28.32→34.08 | — |
| 3A | 04:00.0#2 | 1 | keep | relative | 61.1 ± 12.2 | 57/83; 22.41→37.02 | 8/10; 39.03→40.47 | 37.02→40.47 | — |
| 3A | 07:00.0#2 | 1 | keep | relative | 63.0 ± 18.7 | 55/165; 22.41→43.77 | 8/20; 46.91→49.04 | 43.77→49.04 | — |
| 3A | 03:00.0#3 | 2 | keep | relative | 25.6 ± 7.6 | 104/223; 22.41→51.78 | 17/36; 55.30→58.97 | 51.78→58.97 | — |
| 3A | 04:00.0#3 | 2 | inconclusive | relative | 13.0 ± 5.3 | 190/256; 22.41→60.34 | 48/67; 62.87→70.83 | 60.34→70.83 | not conclusive within the maximum window |
| 3A | 07:00.0#3 | 2 | keep | relative | 28.5 ± 8.1 | 156/441; 22.41→70.83 | 20/50; 74.52→79.00 | 70.83→79.00 | — |
| 3B | 03:00.0#2 | 1 | keep | relative | 82.2 ± 36.1 | 99/193; 20.21→26.19 | 44/46; 27.81→29.30 | 26.19→29.30 | — |
| 3B | 04:00.0#2 | 1 | keep | absolute | 207.2 ± 50.8 | 216/512; 20.21→33.83 | 9/11; 34.71→35.00 | 33.83→35.00 | — |
| 3B | 07:00.0#2 | 1 | keep | relative | 83.8 ± 36.5 | 296/852; 20.21→39.90 | 39/77; 41.60→43.01 | 39.90→43.01 | — |
| 3B | 03:00.0#3 | 2 | inconclusive | relative | 49.0 ± 27.0 | 689/1083; 20.21→47.65 | 53/73; 49.54→50.92 | 47.65→50.92 | not conclusive within the maximum window |
| 3B | 04:00.0#3 | 2 | keep | relative | 54.3 ± 19.1 | 783/1616; 20.21→54.74 | 12/21; 55.75→56.12 | 54.74→56.12 | — |
| 3B | 07:00.0#3 | 2 | inconclusive | none | — | — | — | 61.13→63.96 | job tail reached during trial |
| 6A | 03:00.0#2 | 1 | keep | relative | 52.1 ± 17.7 | 15/35; 22.32→28.16 | 8/16; 31.09→33.46 | 28.16→33.46 | — |
| 6A | 04:00.0#2 | 1 | keep | relative | 46.3 ± 16.4 | 55/84; 22.32→36.95 | 9/10; 39.28→40.79 | 36.95→40.79 | — |
| 6A | 07:00.0#2 | 1 | keep | relative | 61.8 ± 17.4 | 55/167; 22.32→43.93 | 8/22; 47.11→49.33 | 43.93→49.33 | — |
| 6A | 03:00.0#3 | 2 | inconclusive | relative | 13.9 ± 4.6 | 112/234; 22.32→52.92 | 49/112; 56.34→67.29 | 52.92→67.29 | not conclusive within the maximum window |
| 6A | 04:00.0#3 | 2 | keep | relative | 23.7 ± 6.8 | 232/321; 22.32→67.29 | 30/39; 70.09→74.91 | 67.29→74.91 | — |
| 6A | 07:00.0#3 | 2 | keep | relative | 33.3 ± 11.4 | 175/487; 22.32→74.91 | 17/40; 78.40→82.31 | 74.91→82.31 | — |
| 6A | 07:00.0#4 | 3 | retire | relative | 0.4 ± 4.6 | 207/573; 22.32→82.92 | 33/76; 86.99→94.03 | 82.92→94.03 | — |
| 6B | 03:00.0#2 | 1 | keep | relative | 143.7 ± 65.9 | 89/181; 20.24→25.96 | 32/28; 27.60→28.74 | 25.96→28.74 | — |
| 6B | 04:00.0#2 | 1 | keep | relative | 151.1 ± 68.5 | 197/496; 20.24→33.68 | 22/29; 34.58→35.29 | 33.67→35.29 | — |
| 6B | 07:00.0#2 | 1 | keep | relative | 134.7 ± 60.5 | 289/832; 20.24→39.79 | 21/42; 41.48→42.29 | 39.79→42.29 | — |
| 6B | 03:00.0#3 | 2 | inconclusive | relative | 40.7 ± 25.8 | 671/1073; 20.24→47.66 | 52/72; 49.50→50.92 | 47.66→50.92 | not conclusive within the maximum window |
| 6B | 04:00.0#3 | 2 | keep | relative | 98.0 ± 32.2 | 778/1600; 20.24→54.89 | 11/21; 55.75→56.12 | 54.89→56.12 | — |
| 6B | 07:00.0#3 | 2 | inconclusive | none | — | — | — | 61.17→64.31 | job tail reached during trial |
| fixed6A | 03:00.0#2 | 1 | keep | relative | 58.0 ± 16.7 | 14/37; 22.44→28.19 | 8/14; 31.31→33.46 | 28.19→33.46 | — |
| fixed6A | 04:00.0#2 | 1 | keep | relative | 85.5 ± 25.0 | 14/21; 33.46→36.90 | 8/10; 39.29→40.80 | 36.90→40.80 | — |
| fixed6A | 07:00.0#2 | 1 | keep | relative | 61.8 ± 22.2 | 8/31; 40.80→44.01 | 8/21; 47.22→49.47 | 44.01→49.47 | — |
| fixed6A | 03:00.0#3 | 2 | inconclusive | relative | 14.8 ± 10.6 | 10/23; 49.47→51.91 | 48/110; 55.64→66.83 | 51.91→66.83 | not conclusive within the maximum window |
| fixed6A | 04:00.0#3 | 2 | inconclusive | absolute | 4.7 ± 16.3 | 8/11; 66.83→68.28 | 48/66; 71.32→79.02 | 68.28→79.02 | not conclusive within the maximum window |
| fixed6A | 07:00.0#3 | 2 | inconclusive | absolute | 13.7 ± 15.4 | 8/20; 79.02→80.89 | 49/115; 84.41→95.38 | 80.89→95.38 | not conclusive within the maximum window |
| fixed6B | 03:00.0#2 | 1 | keep | relative | 85.0 ± 35.8 | 99/185; 20.23→26.19 | 50/50; 27.86→29.47 | 26.19→29.47 | — |
| fixed6B | 04:00.0#2 | 1 | keep | relative | 135.8 ± 59.9 | 65/192; 29.47→33.73 | 8/12; 34.64→34.92 | 33.73→34.92 | — |
| fixed6B | 07:00.0#2 | 1 | keep | relative | 128.3 ± 56.8 | 68/278; 34.92→39.81 | 29/52; 41.61→42.60 | 39.81→42.60 | — |
| fixed6B | 03:00.0#3 | 2 | inconclusive | relative | 62.0 ± 33.8 | 133/280; 42.60→47.75 | 50/67; 49.54→50.86 | 47.75→50.86 | not conclusive within the maximum window |
| fixed6B | 04:00.0#3 | 2 | inconclusive | relative | 47.3 ± 31.8 | 109/267; 50.86→55.01 | 52/82; 55.88→57.22 | 55.01→57.22 | not conclusive within the maximum window |
| fixed6B | 07:00.0#3 | 2 | inconclusive | none | — | — | — | 61.39→64.02 | job tail reached during trial |

## Decision and safety assessment

- **Timing/serialization:** all recorded verdicts followed the corresponding trial spawn; event inspection found no other spawn strictly between trial spawn and verdict in any of the six gain-enabled runs. In 6A, HIP07 #4 was spawned at 82.92 s, received `retire` at 94.03 s, drained immediately and exited **0** at 94.60 s with reason `resource release`. Its `requeued` list was empty, so this run verifies clean retirement but does **not** exercise reassignment of an unfinished lease. All remaining exits in all runs were **0 / shutdown**. No failures or lost frames.
- **Methods/windows:** 31 verdicts used relative, 3 used absolute and 3 tail verdicts had no method/data. Frame-record inspection showed all three GPUs had completions in every measured baseline and after window; absolute fallback occurred because the other-worker interval measurements were insufficient, not because the GPUs were absent. Fixed6 later baselines all began after the previous measured retained verdict. The fixed lifecycle behavior is validated, but the original runs' contaminated baselines preclude relying on their numerical verdicts as clean estimates.
- **Noise:** 32 of 34 measured verdicts had one standard error greater than 25% of the absolute estimated gain; many intervals therefore straddle the threshold. In fixed6A all three third-worker trials were inconclusive and capped at 3; fixed6B's third-worker trials were two maximum-window inconclusives and one tail inconclusive. The limited comparisons do not prove that the retained third workers paid off individually. **Tier escalation recommended:** review the estimator and confidence behavior for short, batched native frame intervals and evaluate with a designed, repeated comparison before treating caps as optimal. No decision-method, threshold or default change was made.
- **Budget:** original ceiling-3 campaign used **661.99 s**. The separately authorized ceiling-6 campaign used **666.04 s**; corrected confirmation used **397.30 s** of that campaign's remaining budget, total **1,063.34 s < 1,200 s**. Corrected D was not started because a conservative measured-duration check predicted it would exceed the remaining budget. The user's requested unmodified ceiling-6 A/B/C/D had already completed.
- **Resource monitoring:** in the ceiling-6 gain-off reference run D, minimum sampled host available RAM was **21.688 GB**, and minimum sampled free VRAM HIP03/OptiX04/HIP07 was **11.538/5.010/11.538 GB**. Across the ceiling-6 and fixed confirmation runs, the lowest sampled disk availability was **100.134 GB**, above the **50 GB** floor; no resource samples failed. The observed minima are sampled, not instantaneous. No pressure was induced and existing admission guards were retained.
- **Diagnostics:** all recorded HIP workers mapped the dedicated HIP 6.4.4 runtime and all NVIDIA workers retained unchanged LD paths; all recorded worker PIDs were absent on inspection. No worker HIP/OIDN error or `CANCELLED`, no `CancelledError` at shutdown, and no PROJECT fault-stop signal appeared. During the original ceiling-6 campaign the read-only journal captured one non-fatal warning at **22:04:01**: `svm_range_restore_work [amdgpu] hogged CPU for >10000us 515 times`. No system tuning was attempted. Journal monitoring is not proof of health.

Conclusion: the integration now respects the specified baseline lifecycle and serializes trials, and the original run demonstrated a cooperative retirement. With the corrected baseline, the available native results mostly capped third workers as inconclusive rather than demonstrating a confident rule-derived optimum. The observed relative-noise levels and workload-tail limitations warrant the above review; do not infer general performance or stability from these single runs.
