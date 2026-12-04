# Report 0022 — Background verification and 10 s admission windows

**Status: Complete.** F, S and L completed; all requested frames validated. All results are single descriptive runs, not benchmarks or causal proof. No ARP code, validity rules, defaults or admission method were changed in this handoff. No merge to main.

## Assessment

At fixed 5/5/5, F's 120–340 s steady interval averaged **177.31 FPS**, versus **136.85 FPS** in 0021 (+29.6%); render-phase FPS was 126.81 versus 104.26. Per-worker inter-batch gaps were markedly shorter (tables below). Iteration-weighted loop elapsed work averaged 4.04 versus 118.23 ms and iterations rose 145.83 versus 4.58/s. These loops are not identical units of CPU work: adaptive sleep changes which passes occur and the new verifier runs asynchronously. Supervisor process CPU rose from 0.544 to 1.090 core-s/s (3.97 to 6.15 CPU ms/frame); worker CPU rose from 13.16 to 21.87 cores. Thus higher throughput came with substantially higher CPU use, not less total CPU per frame. GPU utilization and power increased for all three devices.

F's Tctl averaged 94.77 °C in that interval versus 86.85 °C in 0021 (F instantaneous sampled peak 96.5 °C); CPU PSI avg10 rose from 0.10% to 5.23%. Sampled critical temperature alarm bits were zero while running; no kernel thermal fault was observed. This is a material resource/thermal observation, not proof of throttling or a hardware fault; no throttle counters were measured.

10 s rounds finished in ~16.6–17.3 s (S) and ~19.0–19.3 s (L), compared with ~27 s and ~29 s in report 0019's 20 s windows. S ended 5/5/5 (0019: 5/6/5), L 3/2/3 (0019: 3/3/3); HIP03 and HIP07 matched in both. S's 04 sixth worker was retired although its measured FPS change was +1.24%, below the 4% threshold. All other retirements had negative measured FPS changes and all keeps had positive changes. These single windows do not establish an incorrect decision; the near-threshold NVIDIA result merits caution, not a change to the configured method.

## Setup and outcome

Transferred `e434a5b`; fresh venv and locally built wheel SHA256 `5215cb9e2aa6387e76a8350279fcf64fad6bb6005ba47a5d5f4341c4c5cb0b4a`. **209 tests passed**. Blender 4.5.17, HIP runtime 6.4.4 for HIP workers, six threads, GPU denoise and 512 MiB VRAM reserve. The 0021 reviewed policy was copied locally: `scheduling.supervisor_poll_interval_seconds=0.1` was removed; `max_workers_per_gpu` and `power_admission_window_seconds` were absent. Effective defaults: 0.02 s poll, 10 s power admission window, 5 s settle, ceiling 8; verifier four threads. Integrated GPU disabled. Synthetic SHA256 `201d0143348b6a0ccef91d673ec4fda94cc08d24f4de45f87da006933949b925`; REF-EXTERIOR-0008 SHA256 `953ae74aec6d8a25291429b51d7aed464cc2eb2bd67ee7423cad360173e744fb`. Outputs were fresh under `out/handoff-0022/run-{F,S,L}/render/`, on ext4 `nvme1n1p2`, same filesystem as prior runs.

| Run | Layout / frames / scene | Result | Active wall s | Render FPS | Prior render FPS | Peak workers 03/04/07 | Lowest free GB |
|---|---|---|---:|---:|---:|---|---:|
| F | fixed 5/5/5; S scene 1–45000 | 45000/45000, exit 0 | 357.0 | 126.810 | 0021: 104.260 | 5/5/5 | 108.25 |
| S | rounds; S scene 1–40000 | 40000/40000, exit 0 | 261.06 | 154.342 | 0019: 106.575 | 6/6/6 | 98.90 |
| L | rounds; L scene 1–3600 | 3600/3600, exit 0 | 256.05 | 14.159 | 0019: 13.545 | 4/3/4 | 93.03 |

F used 640×360/8 samples, S same; L 1280×720/16 samples. Combined active wall **874.11 s of 900 s**. 50 GB decimal disk guard and cooperative hardware-budget stop were not triggered. F used the committed host sampler; S/L used a read-only 1 Hz disk guard, not the output-tree sampler. All 15 F workers, 18 S workers and 11 L workers exited 0 (including three resource releases each in S and L); no unconfirmed releases or capacity refusals. Manifest, completions, GPU samples, loop data and logs remain in the local archive.

## Run F comparison with 0021

Common full steady interval 120–340 s after both runs warmed and before F's tail; sampler/ARP clocks aligned by approximately 0.508 s from file creation timestamps. CPU is process-wide including verifier threads. GPU power/utilization are arithmetic means of the sampled device readings; FPS is validated completions divided by 220 s. CPU/frame is CPU-s/s divided by FPS × 1000. Loop maximum is the highest recorded iteration in the interval; mean is iteration-weighted. Render-phase values include initial calibration and tail.

| Signal | 0021 | 0022 F |
|---|---:|---:|
| Render FPS total | 104.260 | 126.810 |
| Render FPS 03 / 04 / 07 | 34.679 / 34.723 / 34.858 | 44.065 / 40.289 / 42.456 |
| Steady FPS total | 136.85 | 177.31 |
| Steady FPS 03 / 04 / 07 | 45.58 / 45.60 / 45.67 | 61.53 / 56.40 / 59.39 |
| Supervisor CPU cores / ms per frame | 0.544 / 3.97 | 1.090 / 6.15 |
| Worker CPU cores | 13.16 | 21.87 |
| GPU utilization % 03 / 04 / 07 | 77.43 / 78.01 / 82.43 | 97.71 / 97.50 / 98.48 |
| GPU power W 03 / 04 / 07 | 209.73 / 150.51 / 203.08 | 290.50 / 177.93 / 277.90 |
| Loop busy mean / maximum ms | 118.23 / 190.98 | 4.04 / 47.28 |
| Loop iterations/s | 4.58 | 145.83 |

F's full layout warmed at 100.44 s ARP time. Output-tree file count scans once per 10 s can perturb results; GPU telemetry is sampled, not total energy. `loop-timing.jsonl` captures time excluding explicit poll sleep, including other waits. 0021 used 0.1 s polling, synchronous verification and the bookkeeping fix; F used the new defaults. Multiple changes and unalternated runs prevent attributing each difference separately.

### F: 20-second bins

Values are means except loop maximum and file deltas. FPS = total/03/04/07; CPU = supervisor/busiest thread/workers in core-s/s; host = user/system/iowait %; PSI CPU/IO is `some avg10` %; clocks mean/min MHz; Tctl °C; dirty/writeback MiB; disk decimal MB/s and summed request write ms/s (can exceed 1000 with parallel I/O, **not device busy time**); file count delta includes records and worker/output files, not unique frames; power is W 03/04/07; loop is mean/max ms and iterations/s. The last row is partial and includes shutdown.

| s | FPS total / 03 / 04 / 07 | CPU sup / thread / workers | Host U / S / wait | PSI CPU / IO | MHz mean / min | Tctl | Dirty / WB MiB | Disk MB/s / ms/s | Files Δ | W 03 / 04 / 07 | Loop mean / max / iter/s |
|---:|---|---|---|---|---|---:|---|---|---:|---|---|
| 0 | 0.1 / 0.1 / 0.1 / 0.0 | 0.05 / 0.05 / 0.11 | 1.43 / 0.67 / 0.01 | 0.00 / 0.00 | 1150 / 624 | 54.8 | 1.6 / 0.0 | 0.1 / 12.1 | 25 | 13.7 / 21.6 / 13.2 | 0.65 / 9.11 / 48.20 |
| 20 | 0.1 / 0.1 / 0.1 / 0.1 | 0.04 / 0.04 / 0.09 | 1.55 / 0.52 / 0.01 | 0.00 / 0.00 | 1477 / 624 | 56.6 | 2.3 / 0.0 | 0.1 / 7.2 | 23 | 14.5 / 41.1 / 15.6 | 0.78 / 11.14 / 47.95 |
| 40 | 0.1 / 0.1 / 0.1 / 0.1 | 0.04 / 0.04 / 0.08 | 1.51 / 0.52 / 0.01 | 0.00 / 0.00 | 1603 / 624 | 56.5 | 1.7 / 0.0 | 0.1 / 6.2 | 19 | 14.5 / 40.9 / 15.9 | 0.85 / 4.97 / 47.80 |
| 60 | 0.1 / 0.1 / 0.1 / 0.1 | 0.05 / 0.04 / 0.10 | 1.55 / 0.54 / 0.01 | 0.00 / 0.00 | 1215 / 624 | 56.9 | 2.4 / 0.0 | 0.1 / 7.8 | 21 | 14.4 / 40.1 / 15.8 | 0.93 / 12.37 / 47.50 |
| 80 | 0.1 / 0.1 / 0.1 / 0.1 | 0.05 / 0.05 / 0.13 | 1.66 / 0.54 / 0.01 | 0.00 / 0.00 | 1375 / 624 | 56.8 | 2.8 / 0.0 | 0.1 / 6.5 | 21 | 14.7 / 41.5 / 15.6 | 1.03 / 12.35 / 47.35 |
| 100 | 168.1 / 59.0 / 52.5 / 56.5 | 0.97 / 0.23 / 19.59 | 46.26 / 20.72 / 0.01 | 2.28 / 0.00 | 4969 / 4572 | 81.8 | 335.4 / 0.0 | 0.8 / 14.2 | 6748 | 271.2 / 165.8 / 248.8 | 3.70 / 39.27 / 152.40 |
| 120 | 179.8 / 62.8 / 56.7 / 60.4 | 1.09 / 0.25 / 21.80 | 51.26 / 22.98 / 0.00 | 4.57 / 0.00 | 5053 / 4913 | 89.8 | 529.2 / 0.1 | 39.4 / 7981.4 | 7192 | 287.4 / 180.7 / 275.4 | 3.92 / 37.05 / 149.25 |
| 140 | 178.1 / 61.9 / 56.5 / 59.6 | 1.08 / 0.25 / 21.79 | 51.30 / 22.93 / 0.00 | 5.00 / 0.00 | 5072 / 4700 | 92.3 | 1125.5 / 0.1 | 15.4 / 6438.5 | 7125 | 283.6 / 178.6 / 276.4 | 3.91 / 47.28 / 148.40 |
| 160 | 177.7 / 61.5 / 56.1 / 60.0 | 1.09 / 0.25 / 21.76 | 51.20 / 23.01 / 0.00 | 5.07 / 0.00 | 5079 / 4842 | 93.6 | 1286.9 / 0.0 | 43.5 / 14408.0 | 7097 | 289.9 / 177.5 / 282.4 | 4.00 / 46.22 / 146.00 |
| 180 | 177.3 / 61.5 / 56.2 / 59.6 | 1.08 / 0.25 / 21.86 | 51.35 / 23.19 / 0.00 | 5.05 / 0.00 | 5062 / 4679 | 94.6 | 1262.0 / 0.2 | 43.7 / 11109.9 | 7096 | 292.8 / 177.0 / 280.1 | 3.99 / 37.08 / 147.85 |
| 200 | 177.2 / 60.8 / 56.6 / 59.8 | 1.09 / 0.25 / 21.82 | 51.27 / 23.16 / 0.00 | 5.17 / 0.00 | 5075 / 4733 | 95.2 | 1281.8 / 0.0 | 44.1 / 9600.0 | 7090 | 282.6 / 177.9 / 283.2 | 3.88 / 37.35 / 149.55 |
| 220 | 178.1 / 62.0 / 56.4 / 59.6 | 1.09 / 0.25 / 21.87 | 51.33 / 23.32 / 0.00 | 5.21 / 0.00 | 5039 / 4904 | 95.8 | 1267.3 / 0.1 | 42.8 / 9105.1 | 7119 | 296.1 / 177.5 / 278.8 | 4.09 / 37.35 / 143.55 |
| 240 | 176.7 / 61.5 / 56.4 / 58.9 | 1.09 / 0.25 / 21.89 | 51.30 / 23.35 / 0.00 | 5.42 / 0.00 | 5026 / 4893 | 96.0 | 1283.0 / 0.0 | 44.4 / 13532.6 | 7073 | 292.0 / 177.4 / 276.6 | 4.14 / 40.36 / 143.75 |
| 260 | 177.1 / 61.9 / 56.2 / 59.0 | 1.09 / 0.25 / 21.94 | 51.35 / 23.42 / 0.00 | 5.35 / 0.00 | 5047 / 4912 | 96.2 | 1268.8 / 0.0 | 43.7 / 20146.5 | 7077 | 296.4 / 177.4 / 276.1 | 4.15 / 36.13 / 143.75 |
| 280 | 177.2 / 61.3 / 56.6 / 59.3 | 1.10 / 0.26 / 21.98 | 51.41 / 23.66 / 0.00 | 5.44 / 0.00 | 5036 / 4850 | 96.3 | 1284.4 / 0.1 | 33.1 / 18936.2 | 7088 | 289.7 / 178.2 / 279.0 | 4.07 / 37.07 / 147.05 |
| 300 | 175.4 / 60.6 / 56.1 / 58.6 | 1.09 / 0.25 / 21.89 | 51.18 / 23.52 / 0.00 | 5.57 / 0.00 | 5022 / 4671 | 96.4 | 1262.6 / 0.0 | 43.9 / 17315.6 | 7016 | 292.8 / 177.0 / 273.4 | 4.04 / 31.87 / 145.15 |
| 320 | 176.1 / 61.2 / 56.5 / 58.5 | 1.09 / 0.25 / 21.94 | 51.16 / 23.69 / 0.00 | 5.70 / 0.00 | 5021 / 4893 | 96.4 | 1255.0 / 0.2 | 45.1 / 10194.1 | 7044 | 291.0 / 178.2 / 276.6 | 4.29 / 46.15 / 139.85 |
| 340 | 153.8 / 53.8 / 49.1 / 50.9 | 1.05 / 0.27 / 19.89 | 47.71 / 22.28 / 0.00 | 5.62 / 0.00 | 4767 / 4393 | 96.2 | 1269.4 / 0.3 | 38.1 / 7461.5 | 3522 | 292.5 / 176.8 / 276.8 | 4.16 / 36.65 / 117.35 |

### Per-worker inter-batch idle gaps

For each worker, group rendered frame records by lease token; gap = next batch's earliest `(finished_monotonic − seconds)` minus preceding batch's latest `finished_monotonic`. The first calibration-to-render gap per worker is excluded; additionally exclude gaps >10 s and negative gaps below −10 ms (none beyond the one calibration gap per worker here). Negative values within duration rounding tolerance are clamped to zero. `seconds` is rounded to milliseconds; records indicate render completion, not supervisor commit. Means and nearest-rank 95th percentiles are milliseconds, over all remaining batches, not only the common 120–340 s interval. Slot IDs are matched by GPU and slot, not process identity.

| GPU / slot | 0021 mean / p95 ms (n) | 0022 F mean / p95 ms (n) |
|---|---|---|
| 000003000-slot1 | 255.3 / 401.8 (710) | 32.4 / 44.6 (781) |
| 000003000-slot2 | 249.8 / 302.8 (733) | 31.1 / 43.4 (779) |
| 000003000-slot3 | 239.4 / 302.4 (747) | 30.4 / 43.2 (783) |
| 000003000-slot4 | 225.5 / 302.3 (764) | 29.6 / 43.6 (787) |
| 000003000-slot5 | 202.8 / 302.2 (792) | 29.2 / 43.5 (785) |
| 000004000-slot1 | 279.9 / 414.7 (692) | 47.5 / 66.1 (710) |
| 000004000-slot2 | 265.6 / 319.2 (715) | 47.1 / 64.7 (719) |
| 000004000-slot3 | 250.4 / 317.6 (740) | 46.7 / 64.7 (715) |
| 000004000-slot4 | 227.9 / 316.8 (777) | 46.1 / 63.9 (715) |
| 000004000-slot5 | 198.8 / 315.7 (827) | 46.2 / 63.7 (720) |
| 000007000-slot1 | 249.0 / 302.9 (715) | 31.2 / 43.5 (747) |
| 000007000-slot2 | 232.6 / 302.5 (734) | 31.0 / 61.6 (752) |
| 000007000-slot3 | 223.6 / 302.3 (747) | 29.7 / 43.7 (754) |
| 000007000-slot4 | 210.7 / 302.5 (765) | 29.1 / 43.5 (762) |
| 000007000-slot5 | 187.0 / 301.8 (805) | 29.2 / 43.1 (756) |

## S and L: synchronized admission rounds

Each row is a GPU verdict; open time is relative to ARP start, duration is open-to-verdict. FPS, power and utilization show before→after and the reported σ of change in parentheses: FPS/power σ are relative fractions; utilization σ is percentage points. `—` means the signal was ineligible/unavailable (utilization ineligible above its configured limit). Deciding rise is % for FPS/power or points for utilization. Pool total is before→after FPS and outcome. S final 5/5/5, all stopped by per-GPU rule caps; last retirement exit 113.78 s. L final 3/2/3, all stopped by per-GPU rule caps; last retirement exit 105.00 s. No total-throughput override was recorded. For report 0019, S was 5/6/5 and growth ended ~229 s; L was 3/3/3 and growth ended ~128 s. Different round layouts and window sizes confound FPS comparisons.

### Run S

| Round / open s | GPU | Duration s | FPS before→after (σ) | W before→after (σ) | Util before→after (σ) | Decision / rise | Pool before→after / outcome |
|---|---|---:|---|---|---|---|---|
| 1 / 28.67 | 03 | 16.63 | 23.00→39.70 (0.0319) | 115.00→186.00 (0.0326) | 46.75→75.05 (2.7432) | keep / fps +72.61% | 69.80→122.00 / ok |
| 1 / 28.67 | 04 | 16.63 | 23.90→43.40 (0.0128) | 103.77→144.90 (0.0062) | 43.90→66.74 (4.1623) | keep / power +39.64% | 69.80→122.00 / ok |
| 1 / 28.67 | 07 | 16.63 | 22.90→38.90 (0.0269) | 106.50→169.00 (0.0277) | 46.65→74.37 (3.0008) | keep / fps +69.87% | 69.80→122.00 / ok |
| 2 / 45.31 | 03 | 16.75 | 39.60→52.40 (0.0288) | 185.50→259.00 (0.0693) | 74.70→89.84 (4.1715) | keep / fps +32.32% | 121.80→154.70 / ok |
| 2 / 45.31 | 04 | 16.75 | 43.40→50.90 (0.0108) | 145.01→164.47 (0.0045) | 67.70→82.95 (4.6164) | keep / power +13.43% | 121.80→154.70 / ok |
| 2 / 45.31 | 07 | 16.75 | 38.80→51.40 (0.0221) | 168.50→236.00 (0.0263) | 74.05→89.58 (2.3659) | keep / fps +32.47% | 121.80→154.70 / ok |
| 3 / 62.07 | 03 | 16.91 | 52.40→57.50 (0.0231) | 259.00→283.00 (0.0473) | 89.84→93.90 (3.4333) | keep / fps +9.73% | 155.00→167.50 / ok |
| 3 / 62.07 | 04 | 16.91 | 51.10→53.80 (0.0094) | 164.47→172.42 (0.0042) | 82.95→93.80 (4.0495) | keep / power +4.83% | 155.00→167.50 / ok |
| 3 / 62.07 | 07 | 16.91 | 51.50→56.20 (0.0187) | 236.00→263.00 (0.0195) | 89.58→94.55 (1.7131) | keep / fps +9.13% | 155.00→167.50 / ok |
| 4 / 78.99 | 03 | 17.16 | 57.40→61.30 (0.0157) | 283.00→296.00 (0.0136) | — | keep / power +4.59% | 168.00→178.70 / ok |
| 4 / 78.99 | 04 | 17.16 | 54.10→56.60 (0.0079) | 172.42→179.74 (0.0033) | — | keep / power +4.25% | 168.00→178.70 / ok |
| 4 / 78.99 | 07 | 17.16 | 56.50→60.80 (0.0179) | 263.00→290.00 (0.0193) | — | keep / fps +7.61% | 168.00→178.70 / ok |
| 5 / 96.16 | 03 | 17.35 | 61.50→60.20 (0.0112) | 296.00→293.50 (0.0088) | — | retire / power -0.84% | 178.80→176.60 / ok |
| 5 / 96.16 | 04 | 17.35 | 56.50→57.20 (0.0087) | 179.74→181.58 (0.0020) | — | retire / power +1.02% | 178.80→176.60 / ok |
| 5 / 96.16 | 07 | 17.35 | 60.80→59.20 (0.0099) | 290.00→284.00 (0.0118) | — | retire / fps -2.63% | 178.80→176.60 / ok |

### Run L

| Round / open s | GPU | Duration s | FPS before→after (σ) | W before→after (σ) | Util before→after (σ) | Decision / rise | Pool before→after / outcome |
|---|---|---:|---|---|---|---|---|
| 1 / 30.80 | 03 | 18.92 | 2.70→4.00 (0.1217) | 197.00→248.50 (0.0396) | 83.80→93.75 (2.9041) | keep / power +26.14% | 9.60→14.80 / ok |
| 1 / 30.80 | 04 | 18.92 | 4.20→6.60 (0.0516) | 144.29→196.16 (0.0095) | 55.80→97.55 (9.2093) | keep / power +35.95% | 9.60→14.80 / ok |
| 1 / 30.80 | 07 | 18.92 | 2.70→4.20 (0.1023) | 182.50→261.00 (0.0790) | 79.30→96.45 (4.5961) | keep / power +43.01% | 9.60→14.80 / ok |
| 2 / 49.74 | 03 | 19.34 | 4.00→4.50 (0.0445) | 248.50→284.00 (0.0325) | — | keep / power +14.29% | 14.70→15.30 / ok |
| 2 / 49.74 | 04 | 19.34 | 6.60→6.20 (0.0234) | 196.16→191.23 (0.0055) | — | retire / power -2.51% | 14.70→15.30 / ok |
| 2 / 49.74 | 07 | 19.34 | 4.10→4.60 (0.0686) | 261.00→281.00 (0.0228) | — | keep / power +7.66% | 14.70→15.30 / ok |
| 3 / 84.76 | 03 | 18.98 | 4.60→4.50 (0.0716) | 288.00→287.00 (0.0081) | — | retire / power -0.35% | 15.80→15.40 / ok |
| 3 / 84.76 | 07 | 18.98 | 4.60→4.40 (0.0457) | 287.00→283.00 (0.0139) | — | retire / power -1.39% | 15.80→15.40 / ok |

**Measured FPS sign versus decisions:** S round 5 GPU 04 retired at +1.24% FPS (power +1.02%, both below 4%); no other retirements had a positive FPS change and no keeps had a negative FPS change. L had no such sign disagreement. A positive measured change below threshold is not necessarily a method error; values are noisy 10 s windows.

## Supervisor loop summaries

Manifest iteration-weighted elapsed work per iteration, excluding explicit poll sleep. Seconds are inclusive ARP loop-second indexes. Each first third includes much of the ramp, especially exact-layout F. All three record `verify_threads=4`, `poll_seconds=0.02`.

| Run | Overall iterations / mean / max ms | First third seconds: iterations / mean / max | Second third | Third third |
|---|---|---|---|---|
| F | 41928 / 3.663 / 47.277 | 0–117: 7527 / 1.876 / 39.272 | 118–235: 17421 / 3.962 / 47.277 | 236–354: 16980 / 4.149 / 46.151 |
| S | 36312 / 3.697 / 62.056 | 0–85: 12245 / 2.235 / 38.387 | 86–171: 12028 / 4.472 / 50.905 | 172–258: 12039 / 4.410 / 62.056 |
| L | 14973 / 2.692 / 75.621 | 0–83: 4794 / 2.242 / 49.046 | 84–167: 5043 / 2.940 / 75.621 | 168–253: 5136 / 2.870 / 67.143 |

## Artifacts and diagnostics

Plots and compact CSVs: `experiments/background_verification/fixed/` (F vs 0021 plot, 20 s comparison including per-GPU FPS/power/utilization, host/loop samples); `S-rounds.png`, `L-rounds.png`, corresponding rounds/FPS/GPU CSVs and `worker-idle.csv` in `experiments/background_verification/`. Scripts there reproduce the aggregates from local archives; no raw logs or private scene paths are committed. The comparison plot includes the F tail, which must not be interpreted as steady state.

Read-only kernel journal contained six `svm_range_restore_work [amdgpu]` workqueue CPU-hog warnings during L, the previously observed non-fatal warning class; no matching Xid, reset, critical thermal alarm, hardware, PCIe, filesystem or I/O error was observed. F/S/L worker render logs had no matching HIP/OptiX/OIDN errors, `CANCELLED` or `INVALID_FRAME`; supervisor logs had no `INVALID_FRAME`, `CancelledError` or executor errors. All three manifests show complete with no failures or unconfirmed releases. No owned ARP, Blender worker or guard remained; NVIDIA returned to 15 MiB and 0% utilization. Journal silence beyond the recorded warnings is not proof of health.

No profiler, alternate layouts, repeated alternating benchmarks, thermal-throttle counter measurement or additional hardware cases were run. No GitHub Actions were dispatched.
