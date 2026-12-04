# Report 0019 — Synchronized admission rounds
**Status: Complete with qualification — Tier escalation recommended for method review.** Both runs completed; HIP03 and HIP07 ended equal in both. The S total-throughput check stopped further growth. L HIP07 was retired by power despite a measured FPS gain above 4%; the single window is not proof of an incorrect or suboptimal decision, but merits review. Single runs are descriptive, not benchmarks; no merge. No code or defaults changed.

Transferred `56851d8`; all three dedicated GPUs, Blender 4.5.17, HIP 6.4.4, GPU denoise, six threads, 512 MiB VRAM reserve and default ceiling 8. L: 1280×720, 16 samples, frames 1–3600; S: 640×360, 8 samples, frames 1–40000. Scene hashes matched DATA and report 0018 (L `953ae74a…3e744fb`, S `201d0143…949b925`). The policy is the reviewed 0018 copy without a worker ceiling. Animation becomes static after frame 240 / 24.

Package built and installed in a fresh venv; **199 tests passed**. Initial no-build-isolation build lacked setuptools; isolated build succeeded. First tests without Pillow had seven import errors; installing Pillow in the venv and rerunning produced 199 passes. No changes to the host environment.

Active process time 645.2 s of 720 s budget. Disk sampled every second; lowest 124.71 GB, above the 50 GB floor. Nothing deleted. Local evidence: `out/handoff-0019/`.

## Run L

Exit 0; validated 3600/3600; process wall 268.08 s, external 13.429 FPS, render-phase 13.545 FPS. Mean host CPU 30.54%; CPU gate episodes 0; capacity refusals 0. Peak workers 03/04/07: 4/4/4; caps {'0000:03:00.0': 3, '0000:04:00.0': 3, '0000:07:00.0': 3}. Job tail 264.36 s.

### Spawn/warm times

Seconds since pool start; each cell is spawn / first completed frame.

| GPU | Workers in order |
|---|---|
| 03 | #1 5.39/7.95, #2 41.02/44.02, #3 69.67/72.67, #4 98.65/102.01 |
| 04 | #1 13.50/15.25, #2 41.12/43.34, #3 69.81/72.10, #4 98.80/101.62 |
| 07 | #1 13.40/15.94, #2 41.29/44.41, #3 69.95/73.42, #4 98.91/102.28 |

### Round table

One row per shared round; times are seconds since pool start. Signals are before→after (σ of change): FPS and power σ are relative fractions; utilization σ is percentage points. Deciding rise is relative percent for FPS/power and points for utilization. K/R = keep/retire. Total column shows pool FPS and outcome. *Ineligible utilization is reconstructed from saved GPU samples using the same five-block standard-error calculation; it was excluded when before utilization was at least 90%.

| Round/open | Candidates; spawn times | Open→verdict | Per GPU: FPS; W; util; decision (rise) | Total before→after; outcome |
|---|---|---:|---|---|
| 1 / 41.02 | 03,04,07; 03@41.02, 04@41.12, 07@41.29 | 28.51 | 03: 2.60→4.00 (0.0473); 188.00→247.00 (0.0388); 73.69→95.57 (4.9360); power +31.38% K<br>04: 3.95→5.75 (0.0272); 134.66→173.47 (0.0168); 67.86→84.94 (5.5512); power +28.82% K<br>07: 2.60→4.00 (0.0473); 181.00→253.00 (0.0461); 75.97→97.06 (3.2489); power +39.78% K | 9.15→13.75; ok (kept gain 4.60) |
| 2 / 69.67 | 03,04,07; 03@69.67, 04@69.81, 07@69.95 | 28.87 | 03: 3.95→4.45 (0.0486); 247.00→271.50 (0.0102); 95.57→97.29 (2.2450, ineligible*); power +9.92% K<br>04: 5.70→6.35 (0.0201); 173.47→188.51 (0.0102); 84.94→99.44 (3.4007); power +8.67% K<br>07: 4.05→4.55 (0.0269); 253.00→276.00 (0.0157); 97.06→99.88 (1.3832, ineligible*); power +9.09% K | 13.70→15.35; ok (kept gain 1.65) |
| 3 / 98.65 | 03,04,07; 03@98.65, 04@98.80, 07@98.91 | 28.63 | 03: 4.45→4.45 (0.0346); 271.00→278.00 (0.0074); 97.21→99.26 (1.8446, ineligible*); power +2.58% R<br>04: 6.30→6.25 (0.0148); 188.51→189.37 (0.0020); 99.45→100.00 (0.2878, ineligible*); power +0.45% R<br>07: 4.45→4.65 (0.0361); 276.00→286.00 (0.0076); 99.88→100.00 (0.0700, ineligible*); power +3.62% R | 15.20→15.35; ok (kept gain 0.00) |

No voided rounds recorded.

### Final layout, stopping and steady state

Final-layout time is last retirement exit (or last kept worker warm). FPS counts completions from each GPU’s own final-layout time to the last pending-frame assignment; total uses the latest of those layout times for all GPUs. This includes any later trial on another GPU, as in report 0013.

| GPU | Final workers | Layout time s | Stop reason | Frames to tail | FPS |
|---|---:|---:|---|---:|---:|
| 03 | 3 | 127.76 | per-GPU rule cap | 609 | 4.458 |
| 04 | 3 | 127.66 | per-GPU rule cap | 851 | 6.225 |
| 07 | 3 | 128.43 | per-GPU rule cap | 609 | 4.480 |

Common interval 128.43–264.36 s: FPS 03/04/07 4.458/6.224/4.480; total 15.162.

**Disagreements with positive/negative measured FPS:** 07 #4 retire with FPS +4.49% (decider power).

Worker exits (reason, exit code): resource release / 0: 3, shutdown / 0: 9. No unconfirmed releases: True.

Learned peak RSS 3017789440 bytes; minimum sampled host available RAM 27828.4 MiB. HOST_RAM_WAIT: {'candidate': '0000:07:00.0#1', 'available_mib': 57962.5859375, 'required_mib': 4096.0, 'starting_workers': 1, 'worker_peak_rss_bytes': 0}.

## Run S

Exit 0; validated 40000/40000; process wall 377.12 s, external 106.068 FPS, render-phase 106.575 FPS. Mean host CPU 36.76%; CPU gate episodes 0; capacity refusals 0. Peak workers 03/04/07: 6/7/6; caps {'0000:03:00.0': 5, '0000:04:00.0': 6, '0000:07:00.0': 5}. Job tail 374.72 s.

### Spawn/warm times

Seconds since pool start; each cell is spawn / first completed frame.

| GPU | Workers in order |
|---|---|
| 03 | #1 5.43/6.92, #2 39.45/41.03, #3 66.50/68.25, #4 93.72/95.41, #5 121.08/123.01, #6 149.04/151.04 |
| 04 | #1 12.91/13.59, #2 39.58/40.35, #3 66.65/67.43, #4 93.94/94.85, #5 121.29/122.13, #6 149.29/150.28, #7 202.30/203.57 |
| 07 | #1 12.80/14.32, #2 39.71/41.33, #3 66.81/68.45, #4 94.11/95.84, #5 121.50/123.68, #6 149.57/151.60 |

### Round table

One row per shared round; times are seconds since pool start. Signals are before→after (σ of change): FPS and power σ are relative fractions; utilization σ is percentage points. Deciding rise is relative percent for FPS/power and points for utilization. K/R = keep/retire. Total column shows pool FPS and outcome. *Ineligible utilization is reconstructed from saved GPU samples using the same five-block standard-error calculation; it was excluded when before utilization was at least 90%.

| Round/open | Candidates; spawn times | Open→verdict | Per GPU: FPS; W; util; decision (rise) | Total before→after; outcome |
|---|---|---:|---|---|
| 1 / 39.44 | 03,04,07; 03@39.45, 04@39.58, 07@39.71 | 26.90 | 03: 14.90→25.90 (0.0234); 93.00→130.00 (0.0455); 31.79→46.06 (5.5763); fps +73.83% K<br>04: 15.40→26.25 (0.0243); 65.34→103.79 (0.0188); 23.45→45.27 (4.1823); power +58.86% K<br>07: 15.10→25.70 (0.0306); 89.00→133.00 (0.0836); 33.34→59.21 (4.2242); fps +70.20% K | 45.40→77.85; ok (kept gain 32.45) |
| 2 / 66.50 | 03,04,07; 03@66.50, 04@66.65, 07@66.81 | 27.02 | 03: 25.90→32.90 (0.0129); 130.00→157.00 (0.0463); 46.06→58.65 (6.2148); fps +27.03% K<br>04: 26.15→33.55 (0.0061); 103.79→119.41 (0.0097); 45.27→59.49 (6.5024); fps +28.30% K<br>07: 25.70→33.20 (0.0155); 133.00→152.00 (0.0552); 59.21→65.05 (3.4023); fps +29.18% K | 77.75→99.65; ok (kept gain 21.90) |
| 3 / 93.71 | 03,04,07; 03@93.72, 04@93.94, 07@94.11 | 27.16 | 03: 32.85→39.20 (0.0064); 156.50→187.00 (0.0536); 58.33→70.19 (4.6798); fps +19.33% K<br>04: 33.45→38.90 (0.0170); 119.48→135.25 (0.0114); 59.47→66.22 (7.4370); power +13.20% K<br>07: 33.30→39.10 (0.0157); 152.00→182.50 (0.0342); 65.14→76.59 (3.2389); fps +17.42% K | 99.60→117.20; ok (kept gain 17.60) |
| 4 / 121.07 | 03,04,07; 03@121.08, 04@121.29, 07@121.50 | 27.76 | 03: 39.00→42.85 (0.0120); 186.00→210.00 (0.0322); 70.15→75.31 (3.7787); fps +9.87% K<br>04: 39.10→42.70 (0.0117); 135.25→143.02 (0.0138); 66.67→63.52 (7.7143); fps +9.21% K<br>07: 38.95→42.75 (0.0159); 183.00→193.00 (0.0347); 77.18→76.59 (3.7345); fps +9.76% K | 117.05→128.30; ok (kept gain 11.25) |
| 5 / 149.03 | 03,04,07; 03@149.04, 04@149.29, 07@149.57 | 27.87 | 03: 42.55→44.05 (0.0189); 208.00→217.00 (0.0567); 74.90→75.64 (4.2856); fps +3.53% R<br>04: 42.40→44.50 (0.0103); 143.07→147.35 (0.0126); 64.47→81.69 (7.0727); fps +4.95% K<br>07: 42.60→44.25 (0.0148); 193.00→195.00 (0.0447); 76.33→77.39 (4.3771); fps +3.87% R | 127.55→132.80; ok (kept gain 2.10) |
| 6 / 202.30 | 04; 04@202.30 | 26.40 | 04: 46.45→51.85 (0.0148); 153.57→167.22 (0.0089); 76.82→87.24 (4.5428); power +8.89% R | 124.90→126.30; total throughput did not rise: round retired, growth stopped (kept gain 5.40) |

No voided rounds recorded.

### Final layout, stopping and steady state

Final-layout time is last retirement exit (or last kept worker warm). FPS counts completions from each GPU’s own final-layout time to the last pending-frame assignment; total uses the latest of those layout times for all GPUs. This includes any later trial on another GPU, as in report 0013.

| GPU | Final workers | Layout time s | Stop reason | Frames to tail | FPS |
|---|---:|---:|---|---:|---:|
| 03 | 5 | 177.10 | per-GPU rule cap | 7299 | 36.935 |
| 04 | 6 | 228.93 | total-throughput check | 6313 | 43.304 |
| 07 | 5 | 177.11 | per-GPU rule cap | 7396 | 37.428 |

Common interval 228.93–374.72 s: FPS 03/04/07 36.479/43.304/36.993; total 116.776.

**Disagreements with positive/negative measured FPS:** 03 #6 retire with FPS +3.53% (decider fps); 07 #6 retire with FPS +3.87% (decider fps); 04 #7 retire with FPS +11.63% (decider power; total check).

Worker exits (reason, exit code): resource release / 0: 3, shutdown / 0: 16. No unconfirmed releases: True.

Learned peak RSS 919617536 bytes; minimum sampled host available RAM 49574.9 MiB. HOST_RAM_WAIT: {'candidate': '0000:07:00.0#1', 'available_mib': 57335.8046875, 'required_mib': 4096.0, 'starting_workers': 1, 'worker_peak_rss_bytes': 0}.

## Assessment and diagnostics

HIP03 and HIP07 ended at **3/3 in L and 5/5 in S**. L all three GPUs stopped by the power rule. In S both HIP cards retired their sixth on FPS below the 4% threshold; OptiX retained its sixth but its seventh was retired by the total check. The total check compared +1.40 FPS pool gain with 0.5 × 5.40 FPS kept gain. These outcomes match the configured method; a positive measured FPS rise can still be below the 4% threshold or be overridden by the total check. Growth stopped by about 128 s in L and 229 s in S.

Reports 0017/0018: L final 3/3/4 at 13.55/13.69 FPS; S 6/6/4 at 99.3 and 6/5/8 at 108.7 FPS. This run: L 3/3/3 at 13.545, S 5/6/5 at 106.575. S lengths differed (20,000 versus 40,000); all are single descriptive observations, not causal comparisons.

Plots: `experiments/admission_rounds/run-L.png`, `run-S.png`. Sanitized per-sample and per-second completion CSVs are in `experiments/admission_rounds/data/`; blue and green bands are before/after windows. Raw logs remain local. See local archive for manifests and resource samples.

Read-only kernel journal checked for amdgpu errors/warnings, `svm_range_restore_work`, NVRM/Xid, resets, fatal hardware and thermal signals; none matched during the runs. Worker logs were checked for HIP/OptiX/OIDN errors and CANCELLED; supervisor logs for CancelledError. Runtime records report GPU OIDN enabled and expected backend libraries. No owned Blender or supervisor processes remained; no GitHub Actions, additional hardware runs or alternating benchmarks were performed. Journal silence is not proof of health.
