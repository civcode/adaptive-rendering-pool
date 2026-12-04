# Report 0024 — Job profiles and 20 s admission windows

**Status: Complete with qualification.** P1–P4 completed, and an additional in-budget repeat verified an exact lookup after two integration fixes. P2 itself **did not meet its expected exact lookup**, and its record incorrectly downgraded a converged GPU. Both defects were fixed and host-tested; the exact-lookup fix was then exercised natively, but preservation of a previously converged state after the fix remains host-tested only. Single unalternated runs are descriptive, not benchmarks. No merge to main.

## Findings and fixes

1. **P2 classified the same scene as related, not exact.** The full render identity includes the fresh output directory, so its ID changed despite identical inputs. `arp/job_profiles.py` now derives a separate profile identity from the same fingerprint excluding only `settings.output_dir`; the full output-bound render identity remains authoritative for leases, validation and input-change checks. Existing records without that field remain usable as related matches. P3-exact, a repeat of v002 after the fix, returned **exact** with a fresh output directory; P2 was not rerun and remains a documented failure of the transferred implementation.
2. **P2's 04 converged `rule` state became `limited` in the newly written record**, despite no drift and remaining at the seeded cap. `converged_states()` had compared the tail count against the original ceiling 8 instead of recognizing the profile's cap 4. It now preserves the prior converged state when the tail still equals the profile cap, unless pressure or drift invalidates it. Regression tests also cover a shrunk tail. Because P3 inherited the already downgraded P2 record, no native post-fix run exercised preservation of a converged seed; the test covers it.

The P1 profile seeded P2 at 5/4/5. Final-layout readiness was approximately **146.95 s** from P1 supervisor start versus **54.45 s** for P2 including preflight; P1/P2 recorded steady FPS was **173.95 / 174.17**. P2 correctly capped the converged 04 at 4 during that run, and its lower-bound 03/07 were eligible to grow, but CPU-headroom deferrals meant no rounds opened. P3's lower-bound candidates likewise deferred, so actual growth beyond a seed was not demonstrated. At 20 s P1's final deciding margins were +1.31σ, −4.61σ and +1.12σ (03/04/07) from their 4% threshold: 04 was clearer than 0023's −0.64σ at 10 s, but both AMD keeps remained near threshold. Different samples, layouts and single windows prevent a general precision claim.

## Configuration and outcome

Transferred `36407cc`. Before fixes, **238 tests passed**; an initial full-suite attempt exceeded its 250 s command timeout, then a clean rerun passed in 324.7 s. After fixes, **240 tests passed** in 324.7 s, including two new profile-identity tests and strengthened converged-state/shrink regression coverage. Initial wheel SHA256 `30de574f91c8632bceba770091d89cc918f7d5ee06a8d912fb951e3c377eb969`; fixed wheel `1232982ac5532bc04bcb4c447aad4ed1892aadfdfdea3e56c6669ddf6ebc9175` was used for P3 onward.

Blender 4.5.17, HIP runtime 6.4.4 for HIP workers, six threads, 640×360, GPU denoise, 512 MiB reserve, three dedicated GPUs, CPU gate 80%, ceiling 8 and 0.02 s poll. Local report-0023 policy copy was modified only to set `arp.power_admission_window_seconds=20`; manifests confirm 20 s. Profile mode auto and store `out/handoff-0024/profiles/`; no home profile store used. The ext4 output filesystem was `nvme1n1p2`.

Scene copies were retained locally: v001 is a byte copy of the synthetic scene SHA256 `201d0143348b6a0ccef91d673ec4fda94cc08d24f4de45f87da006933949b925`; v002 moved mesh `Cube` x from 0 to 0.1 and was saved by background Blender, SHA256 `ae6835867c2548333bebee3e993398296b27aa1f60eb36fb2846526821dbba7e`. The fixture's relative `texture.ppm` dependency was copied alongside, SHA256 `dd8c6d628dd3ecdd90f5871d1480a1404e896be429aa5442568183eef569212b`. The original v001 attempt stopped before any worker because that dependency was initially missing; it was copied, then P1 used a fresh output directory. No guard was bypassed.

| Run | Scene / samples / frames | Lookup | Seed / effective ceiling | Tail layout | Render FPS | Layout time s | Active wall s |
|---|---|---|---|---|---:|---:|---:|
| P1 | v001 / 8 / 40000 | none | none / 8/8/8 | 5/4/5 | 147.86 | 146.47 pool | 272.06 |
| P2 | v001 / 8 / 40000 | **related**, expected exact | 5/4/5 / 8/4/8 | 5/4/5 | 161.52 | 43.68 pool; ~54.45 incl. startup | 260.06 |
| P3 | v002 / 8 / 20000 | related | 5/4/5 / 8/8/8 | 5/4/5 | 150.29 | 43.63 pool; ~54.40 incl. startup | 145.03 |
| P4 | v001 / 16 / 2000 | none; `samples` rejected | none / 8/8/8 | 2/2/2 | 46.37 | 40.21 pool, trial unfinished | 44.01 |
| P3-exact | v002 / 8 / 20000 | **exact** | 5/4/5 / 8/8/8 | 5/4/5 | 150.62 | 43.63 pool; ~54.41 incl. startup | 145.03 |

P1 final-layout time is the last retirement exit; seeded-run time is last seeded-worker warm. Pool timestamps start **after** the preflight; startup includes the 10 s preflight, asset inspection and initialization. P4 ended during its first round; all three trial verdicts were inconclusive and it had no steady window. Combined monitored active process time including the initial 1.00 s failed inspection was **867.18 s of 900 s**. Lowest free disk was **108.63 GB** (50 GB decimal stop floor); no resource guard was bypassed. All successful runs completed with no unconfirmed releases or capacity refusals.

## P1: 20 s admission rounds and margins

One row per GPU verdict; open-to-verdict is shared. `FPS`/`W`/`util` show before→after and reported σ of change (FPS and power σ are relative fractions; utilization σ is points). Margins are `(rise − 4%)/σ` separately for FPS and power; utilization, where available, uses its 2-point threshold. Positive is above threshold. The selected signal determines the verdict; not every available signal votes. `—` means ineligible or unavailable. Pool column is before→after total FPS and outcome.

| Round / open s | GPU | duration s | FPS before→after (σ; margin σ) | W before→after (σ; margin σ) | Util before→after (σ; margin σ) | verdict / signal | Total before→after / outcome |
|---|---|---:|---|---|---|---|---|
| 1 / 38.65 | 03 | 26.55 | 23.25→39.75 (0.0143; 46.93) | 112.00→182.50 (0.0311; 18.94) | 51.51→77.40 (2.0782; 11.49) | keep / fps | 69.45→121.45 / ok |
| 1 / 38.65 | 04 | 26.55 | 23.55→43.50 (0.0266; 30.36) | 104.81→146.36 (0.0085; 41.76) | 37.46→65.15 (4.9802; 5.16) | keep / power | 69.45→121.45 / ok |
| 1 / 38.65 | 07 | 26.55 | 22.65→38.20 (0.0370; 17.47) | 104.00→164.00 (0.0598; 8.98) | 50.18→70.67 (2.4281; 7.62) | keep / fps | 69.45→121.45 / ok |
| 2 / 65.20 | 03 | 26.79 | 39.75→51.15 (0.0100; 24.71) | 182.50→234.00 (0.0428; 5.65) | 77.40→86.85 (2.2335; 3.33) | keep / fps | 121.45→153.45 / ok |
| 2 / 65.20 | 04 | 26.79 | 43.50→51.25 (0.0092; 14.96) | 146.36→163.94 (0.0071; 11.36) | 65.15→86.44 (2.6026; 7.41) | keep / power | 121.45→153.45 / ok |
| 2 / 65.20 | 07 | 26.79 | 38.20→51.05 (0.0281; 10.54) | 164.00→234.00 (0.0588; 6.58) | 70.67→91.33 (2.6595; 7.02) | keep / fps | 121.45→153.45 / ok |
| 3 / 91.99 | 03 | 26.97 | 51.05→57.75 (0.0076; 11.99) | 234.00→275.50 (0.0352; 3.90) | 86.85→94.33 (1.1497; 4.77) | keep / fps | 153.25→168.80 / ok |
| 3 / 91.99 | 04 | 26.97 | 51.20→55.00 (0.0048; 7.15) | 163.94→173.94 (0.0037; 5.66) | 86.44→92.30 (2.4750; 1.56) | keep / power | 153.25→168.80 / ok |
| 3 / 91.99 | 07 | 26.97 | 51.00→56.05 (0.0160; 3.69) | 234.00→260.50 (0.0349; 2.10) | — | keep / fps | 153.25→168.80 / ok |
| 4 / 118.97 | 03 | 27.25 | 57.65→60.85 (0.0118; 1.31) | 275.50→287.00 (0.0195; 0.09) | — | keep / fps | 168.45→176.45 / ok |
| 4 / 118.97 | 04 | 27.25 | 54.90→56.30 (0.0052; -2.77) | 173.94→178.92 (0.0025; -4.61) | — | retire / power | 168.45→176.45 / ok |
| 4 / 118.97 | 07 | 27.25 | 55.90→59.30 (0.0185; 1.12) | 260.50→284.00 (0.0342; 1.47) | — | keep / fps | 168.45→176.45 / ok |

P1 kept the fifth workers on 03 and 07, retired 04's fifth on power +2.86% and capped 04 at 4. 03/07 remained lower-bound at 5 when CPU headroom deferred further growth to the job tail. Report 0023 S's final deciding margins were +0.17σ / −0.64σ / −1.25σ for 03/04/07; P1's were +1.31σ / −4.61σ / +1.12σ. This illustrates one clearer NVIDIA decision, not a statistically controlled comparison.

## Profile match, preflight and seed

P1 `PROFILE_MATCH`: no record, no rejection. P2: `related` to P1 (incorrect classification); P3: `related` to P2, as expected for edited v002, although the implementation build also changed between P2 and P3. P3-exact: `exact` to P3 under the fixed build; its rejected newer 16-sample record differs in `samples`. P4: no match, all three then-existing records rejected with `differs: [samples]`, and ordinary elastic start. Match-key rejection did not run preflight.

Base measurements below are 20 samples over 10 s; CPU is mean/latest/selected=max(mean,latest), 32 logical CPUs; VRAM values are per-GPU minima. `PROFILE_PREFLIGHT` passed all checks without shrink; storage required includes the 50 GiB floor. Values rounded; exact measurements are in `preflight-base.csv` and `preflight-checks.csv`.

| Run | CPU mean / latest / selected % | RAM available MiB | Free VRAM GB 03 / 04 / 07 | Disk free GB |
|---|---|---:|---|---:|
| P2 | 0.74 / 1.33 / 1.33 | 56933.58 | 34.149 / 16.702 / 34.149 | 127.657 |
| P3 | 0.63 / 1.40 / 1.40 | 57051.92 | 34.149 / 16.702 / 34.149 | 118.287 |
| P3-exact | 0.58 / 0.36 / 0.58 | 57012.64 | 34.149 / 16.702 / 34.149 | 113.215 |

| Run | VRAM required GB 03 / 04 / 07 | RAM required MiB | CPU projected / threshold % | Storage required GB | Result |
|---|---|---:|---|---:|---|
| P2 | 9.286 / 7.529 / 9.286 | 16052.16 | 71.82 / 80 | 62.617 | all pass |
| P3 | 9.348 / 7.529 / 9.348 | 16145.57 | 71.52 / 80 | 58.152 | all pass |
| P3-exact | 9.349 / 7.529 / 9.349 | 16119.48 | 71.19 / 80 | 58.097 | all pass |

`PROFILE_SEEDED`: P2 seed 5/4/5, ceiling 8/4/8, sources lower-bound/converged/lower-bound. P3 and P3-exact seed 5/4/5, ceiling 8/8/8, sources all lower-bound, because P2's erroneous record had already downgraded 04. No new rounds opened in P2, P3 or P3-exact; CPU round-deferral episodes were 3, 4 and 4 respectively. No converged GPU was a round candidate in P2; lower-bound GPUs were considered but blocked by projected CPU. Live GPU, CPU and RAM guards remained active.

### Seed spawn / warm times

Pool-relative seconds; GPU and slot, P2 / P3. First per-GPU warm times include the normal one-at-a-time per-GPU startup rule. P3-exact had the same layout, last warm 43.63 s; all individual times are in `launches.csv`.

| GPU / slot | P2 spawn / warm | P3 spawn / warm |
|---|---|---|
| 0000:03:00.0#1 | 5.36 / 6.73 | 5.36 / 6.72 |
| 0000:03:00.0#2 | 12.25 / 13.66 | 12.27 / 13.71 |
| 0000:03:00.0#3 | 19.30 / 20.91 | 19.32 / 20.89 |
| 0000:03:00.0#4 | 26.41 / 28.19 | 26.38 / 28.16 |
| 0000:03:00.0#5 | 33.51 / 35.49 | 33.47 / 35.43 |
| 0000:04:00.0#1 | 12.23 / 12.81 | 12.23 / 12.81 |
| 0000:04:00.0#2 | 19.30 / 19.96 | 19.32 / 19.97 |
| 0000:04:00.0#3 | 26.40 / 27.15 | 26.37 / 27.14 |
| 0000:04:00.0#4 | 33.50 / 34.35 | 33.46 / 34.40 |
| 0000:07:00.0#1 | 12.23 / 13.71 | 12.25 / 13.71 |
| 0000:07:00.0#2 | 19.30 / 20.89 | 19.32 / 20.88 |
| 0000:07:00.0#3 | 26.41 / 28.18 | 26.38 / 28.17 |
| 0000:07:00.0#4 | 33.51 / 35.52 | 33.46 / 35.50 |
| 0000:07:00.0#5 | 41.56 / 43.68 | 41.50 / 43.63 |

## Records, steady FPS and drift

Steady FPS is the profile's own last up-to-60 s window, not the entire render phase. Drift is percent change in FPS per worker versus the record used. All stated drifts were below the 25% threshold. Record states are shown 03/04/07. P2's all-limited result is the pre-fix defect, not evidence that drift fired.

| Run | States | Steady FPS 03 / 04 / 07 (total) | Drift % 03 / 04 / 07 | Window s |
|---|---|---|---|---|
| P1 | limited / rule / limited | 60.72 / 53.88 / 59.35 (173.95) | — / — / — | 210.03–270.03 |
| P2 | limited / limited / limited | 60.88 / 54.08 / 59.20 (174.17) | +0.27 / +0.37 / -0.25 | 187.08–247.08 |
| P3 | limited / limited / limited | 60.88 / 54.43 / 59.60 (174.92) | +0.00 / +0.65 / +0.68 | 72.60–132.60 |
| P4 | limited / limited / limited | — / — / — (—) | — / — / — | — |
| P3-exact | limited / limited / limited | 61.52 / 54.67 / 59.92 (176.10) | +1.04 / +0.43 / +0.53 | 72.33–132.33 |

P1 record: per-worker VRAM peak 03/04/07 **1,749,839,872 / 1,747,976,192 / 1,749,839,872 bytes**; peak RSS **895,496,192 bytes**, steady CPU estimate **1.611 cores/worker**, output **223,239.30 bytes/frame**; steady window 210.03–270.03 s. For all five sanitized records, including subsequent peaks, FPS, drift and storage estimates, see `experiments/job_profiles/records/`. The retained local profile-store files are:

| Filename | Samples | Identity prefix | Layout 03/04/07 | States 03/04/07 |
|---|---:|---|---|---|
| `20261204T142851541251-1e3f31c1-67b0e38f0673.json` | 8 | `67b0e38f0673` | 5 / 4 / 5 | limited / rule / limited |
| `20261204T143329752797-3936cf45-7b9ed14f920d.json` | 8 | `7b9ed14f920d` | 5 / 4 / 5 | limited / limited / limited |
| `20261204T143658475697-c9bf751b-f551d5133a5b.json` | 8 | `f551d5133a5b` | 5 / 4 / 5 | limited / limited / limited |
| `20261204T143808482547-ad3074a6-f3f8e068979d.json` | 16 | `f3f8e068979d` | 2 / 2 / 2 | limited / limited / limited |
| `20261204T144120027378-46b88b59-ca15425247d9.json` | 8 | `ca15425247d9` | 5 / 4 / 5 | limited / limited / limited |

## Artifacts, safety and limitations

`experiments/job_profiles/` contains sanitized record JSON (absolute paths removed), record/run/preflight/launch CSVs, `P1-round-margins.csv`, GPU/FPS CSVs and `P1-rounds.png`; scripts reproduce these from the local archive. No scenes, policy copies or raw logs are committed. The profile store itself remains local, with five records; no output was deleted.

Read-only kernel journal had no observed amdgpu `svm_range_restore_work`, NVRM/Xid, reset, critical thermal, PCIe, filesystem or I/O error. Later audit callback-suppression notices were present, so suppressed journal content cannot be characterized. No worker log matched HIP/OptiX/OIDN errors, `CANCELLED` or `INVALID_FRAME`; no supervisor `INVALID_FRAME`, `CancelledError` or executor error. All successful workers exited 0, no owned ARP, Blender worker or guard remained; NVIDIA returned to 15 MiB and 0% utilization. Journal silence is not proof of health.

Not run: profile preflight shrink or storage-shortfall on real hardware (host tests only; no induced pressure), native post-fix preservation of an existing converged seed, more alternating repetitions, profiler, other scenes or GitHub Actions. P3's edited-related classification was observed across different builds and cannot isolate scene edit as its sole cause. P3-exact independently confirmed post-fix same-scene classification.
