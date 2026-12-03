# Report 0002 — exploratory batch scheduling

**Status: Completed exploratory campaign; comparison limited.** W1 has only two valid A trials; the first was cooperatively stopped after an unintended single-CPU process binding. All six W2 trials completed. There is also a timing limitation affecting every completed trial: the harness started its wall timer immediately *after* `Popen` returned, rather than immediately before invoking `arp`. The unmeasured process-creation interval makes the reported wall FPS approximate, not the strictly specified end-to-end metric. The harness has been corrected for future use; these trials were not repeated. Retain defaults; no established speedup is claimed.

## Setup and execution

Runtime source `86d2115f7171248d859fb779e31d527ea16e2ab6`: all 20 installed package files byte-matched that revision. Reused the validated wheel SHA256 `7f9421737278259c304825ca38f316426342d05f2767a7fa7a16eda56ef301f3`, installed in a new venv; no engine, guard, default, consumer pin or shared policy changes. Python 3.12.3, Pillow 10.2.0, Blender 4.5.17 LTS (`2f5ec98689b8`), AMD SMI 27.1.0 / ROCm 10.1.0, NVIDIA driver 580.178.04. CPU: Ryzen 9950X; resumed trials inherited CPUs 0–31. Vendor inventory and Cycles enumeration verified two R9700 HIP devices `03:00.0`/`07:00.0` and RTX 4070 Ti SUPER OptiX `04:00.0`; iGPU remained disabled. Dry-runs showed all three eligible. Background load and vendor snapshots before/after trials are in the local archive.

Copied the reviewed v5 policy locally; A and B differed only in 4/2 versus 16/8 batch cap/target. Other specified settings, floors, automatic admission and both locks were retained. Generated W1 once with the extended 1–240 camera animation; W2 scene SHA256 matched the handoff, with 370 canonical dependencies and 331 content hashes. All completed trials used the same installed package, Blender and frozen inputs. Full unit discovery passed **163 tests** before execution; the four host-only harness tests and compile check passed again after the harness corrections.

The initial campaign process inherited OpenMP binding settings; importing Pillow bound that process to CPU 0 before its child environment was sanitized. This was an unintended process-local affinity change, not a system configuration change. At 41/240 frames, the CPU gate was blocked and only one HIP worker was active; the attempt was interrupted cooperatively rather than consuming the budget under a noncomparable constraint. Its worker exited 0; the supervisor's exit code was not retained. The next launch cleared OpenMP binding **before Python/Pillow startup**, confirmed 0–31 CPU eligibility, reused the frozen scene and continued with W1's next planned B trial, not a replacement A. No other attempts were repeated. The corrected harness also prevents import-time binding and starts timing before process creation.

Campaign elapsed from original start through resumed verification: **1117.8 s of 1800 s**, leaving about 682.2 s. Initial trial began with about 1797 s remaining; remaining before the subsequent trials, in table order, was approximately 1580, 1530, 1481, 1431, 1381, 1331, 1223, 1115, 1008, 898 and 790 s. Eleven of twelve planned trials completed; no further trial was authorized to replace the interrupted attempt. Raw evidence is retained in `out/handoff-0002/`; compact sanitized per-run statistics and histograms are in `experiments/batch_scheduling/results-0002.json`.

## Results

Wall seconds and FPS below exclude the unmeasured `Popen` creation interval. `workers` is peak concurrent counts in HIP03/OptiX04/HIP07 order; `frames by GPU` uses the same order. Successful rows decoded every requested image, verified unique IDs and hashes, and matched manifest SHA256. The first incomplete attempt is excluded from FPS comparisons.

| Workload | Pair/order | Variant | Frames | Measured s | Approx FPS | Assignments | Mean/max batch | Peak workers | Frames by GPU |
|---|---:|:---:|---:|---:|---:|---:|---:|:---:|:---:|
| W1 | 1/1 | A | 41/240, stopped | 119.8 engine s | — | 41 | 1/1 | 1/0/0 | 41/0/0 |
| W1 | 1/2 | B | 240 | 47.39 | 5.064 | 41 | 5.85/16 | 2/2/1 | 114/79/47 |
| W1 | 2/3 | B | 240 | 47.56 | 5.046 | 41 | 5.85/16 | 2/2/1 | 113/80/47 |
| W1 | 2/4 | A | 240 | 48.06 | 4.994 | 83 | 2.89/4 | 2/2/1 | 112/80/48 |
| W1 | 3/5 | A | 240 | 47.90 | 5.010 | 82 | 2.93/4 | 2/2/1 | 112/80/48 |
| W1 | 3/6 | B | 240 | 47.34 | 5.070 | 41 | 5.85/16 | 2/2/1 | 112/81/47 |
| W2 | 1/1 | A | 160 | 104.12 | 1.537 | 160 | 1.00/1 | 2/2/2 | 62/55/43 |
| W2 | 1/2 | B | 160 | 102.63 | 1.559 | 64 | 2.50/5 | 2/2/1 | 68/61/31 |
| W2 | 2/3 | B | 160 | 103.17 | 1.551 | 62 | 2.58/5 | 2/2/1 | 68/61/31 |
| W2 | 2/4 | A | 160 | 104.67 | 1.529 | 160 | 1.00/1 | 2/2/2 | 66/56/38 |
| W2 | 3/5 | A | 160 | 104.34 | 1.533 | 160 | 1.00/1 | 2/2/2 | 67/61/32 |
| W2 | 3/6 | B | 160 | 103.06 | 1.552 | 64 | 2.50/5 | 2/2/1 | 67/61/32 |

Approximate FPS median [min, max]: W1 A **5.002 [4.994, 5.010]** (n=2), B **5.064 [5.046, 5.070]** (n=3), median B/A +1.24%; paired observations +1.05% and +1.18%, first pair incomplete. W2 A **1.533 [1.529, 1.537]**, B **1.552 [1.551, 1.559]** (n=3 each), median +1.24%; paired observations +1.45%, +1.45%, +1.24%. Although W2's observed ranges separate, the median difference is below the 2% candidate threshold, and the timing limitation prevents a strict end-to-end claim. W1 lacks three valid A trials. These results do not justify a default change.

Batch sizes actually contrasted: W1 A used 34.38 assignments/100 frames versus B 17.08; B reached 16, while A capped at 4. W2 A assigned single frames throughout (100/100), whereas B used 39.58/100 with max 5, not 16. The rate/remaining-work rules therefore limited realized batch size. Histograms and first-per-worker versus later assignment sizes are retained in the sanitized JSON. Calibration and tail are not separately timed; ASSIGN lines have no timestamps, so inter-batch idle, preflight and tail-drain durations cannot be inferred.

## Integrity, resources and limits

The 11 completed runs independently decoded **2160/2160** correctly sized, nonblank images, with unique frame IDs/hashes and hashes matching complete `arp-3` manifests; fingerprinted scene, texture/dependencies, policy, job and installed sources rehashed unchanged after each. The 41 partial W1 frames were also decoded and hash-checked but are not a complete trial. Hashes establish file integrity, not bit-identical images across devices.

All 58 workers from completed trials and the initial worker exited 0 and were absent on inspection. No reported failures, reassignments, capacity refusals, restarts or unconfirmed releases. CPU launch-gate blocking occurred naturally (including 1–7 blocked episodes in individual completed trials); mean host CPU ranges were about 45–47% for W1 and 62–66% for W2. Across completed runs sampled minimum free VRAM was 27.26 GB / 9.61 GB / 27.26 GB on HIP03/OptiX04/HIP07; sampled worker/device-delta peaks reached 3.45 / 3.55 / 3.45 GB respectively. These are sampled diagnostics, not instantaneous extrema or causal proof. No matching kernel fault signals were observed; journal monitoring is not proof of system health. No throughput-generalization, safety-equivalence, PCIe or inference-coexistence claim is made.
