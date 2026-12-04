# Report 0025 — Run dataset Phase 0

**Status: Complete with qualification — Tier escalation recommended for dataset-quality review.** S0, D1, D2 and R1–R3 completed; five dataset records and the derived SQLite database were produced. The periodic reconvergence triggered as requested. All 257 host tests passed. No ARP code, policy defaults or system configuration were changed; the local policy alone set `profile_reconverge_every=3` and retained the 20 s admission window.

The scan was quick in these two cases: standalone **0.60 s** (small) and **1.60 s** (large), and integrated scans accounted for **0.19%** of D1 and **0.85%** of D2 recorded wall time. This supports continuing the experiment for these scenes, not a general claim for arbitrary scenes: the large scan peaked at **2.16 GiB RSS**, and its image group alone took 1.20 s. The synthetic fixture is a smoke test, not a new training-scene corpus.

**Data-quality qualification:** Blender 4.5.17 could not decode the fixture's valid 2×2 PPM image. The scan nevertheless returned `status=ok`, no group errors and image `pixels=0`, `decoded_bytes=0`. A read-only independent Blender reload explicitly reported `unknown file-format`; Pillow verified the file header. Successful `run_feature_scan` output discards Blender stdout/stderr warnings, so this condition is not represented in the dataset as missing/unreadable. Treat the zero as unknown, not evidence of no texture memory. Escalation is recommended before using these features for training. Other caveats: probe windows/round-open times are absolute monotonic values, not portable cross-run timestamps; seeded short runs have no probe and can have no steady FPS; `limited` layouts are lower bounds, not converged ground truth.

## Setup and safety

Transferred `466e024`; fresh venv, wheel SHA256 `ee04fcce46389c32431b4fb18ce1d6ba2444de47580c692caa81d377a0854fdc`. **257 tests passed** in 326.1 s. Blender 4.5.17, HIP runtime 6.4.4 for HIP workers, six threads, GPU denoise and 512 MiB reserve, three dedicated GPUs; local 0024 policy copy, 20 s admission window, 0.02 s poll, ceiling 8, 80% CPU gate and `arp.profile_reconverge_every=3`. Isolated stores: `out/handoff-0025/profiles/` and `out/handoff-0025/dataset/`. Small scene is the existing v001 copy SHA256 `201d0143348b6a0ccef91d673ec4fda94cc08d24f4de45f87da006933949b925`; large REF-EXTERIOR-0008 SHA256 `953ae74aec6d8a25291429b51d7aed464cc2eb2bd67ee7423cad360173e744fb`. Small texture SHA256 `dd8c6d628dd3ecdd90f5871d1480a1404e896be429aa5442568183eef569212b`. Output was under `out/handoff-0025/`, ext4 `nvme1n1p2`; sources were read-only.

Active process time including standalone scans and independent read-only checks was approximately **572.0 s of 900 s** (render guards 569.11 s, scans/checks ~2.85 s). Lowest sampled free disk **94.70 GB**, above the 50 GB decimal stop floor. Each run finished with exit 0; all worker exits were 0, with no capacity refusals or unconfirmed releases.

## S0: standalone read-only scans

`run_feature_scan` used background, factory startup and autoexec disabled; no rendering, saving or scene writes. Peak RSS is child `wait4` max RSS, not incremental memory. Both scans had `errors={}`. Independent Blender queries used `calc_loop_triangles()` and matched object/mesh/triangle counts; independent Pillow header inspection of 370 large-scene JPEGs matched the scan's file bytes and total pixels.

| Scene | Status | Whole scan s | Peak RSS MiB | Group errors |
|---|---|---:|---:|---|
| Small | ok | 0.601 | 339.46 | none reported; unsupported PPM warning was hidden as described above |
| Large | ok | 1.601 | 2156.74 | none reported |

| Group | Small s | Large s |
|---|---:|---:|
| files | 0.000036 | 0.001207 |
| images | 0.010473 | 1.198004 |
| geometry | 0.058678 | 0.028776 |
| shading | 0.000084 | 0.000669 |
| lights | 0.000036 | 0.000056 |
| render | 0.069248 | 0.064552 |
| animation | 0.000065 | 0.000112 |
| frame evaluation | 0.000096 | 0.000896 |
| evaluated | 0.000107 | 0.003510 |

| Feature | Small | Large |
|---|---|---|
| Objects / mesh objects | 3 / 1 | 78 / 68 |
| Unique / instanced triangles | 12 / 12 | 118053 / 118053 |
| Vertices / unique meshes | 8 / 1 | 77779 / 68 |
| File images / file bytes | 1 / 23 | 370 / 94211369 |
| Reported pixels / decoded bytes | 0 / 0 **unknown**, PPM unsupported | 413090106 / 1239270318 |
| Materials / shader nodes / image nodes | 1 / 3 / 1 | 371 / 1112 / 370 |
| Lights / cameras | 1 area / 1 | 1 sun / 6 |
| Scene frame range | 1–24 | 1–240 |
| Saved scene resolution / Cycles samples | 1920×1080 / 4096 | 1920×1080 / 4096 |
| Saved engine | Cycles | Eevee Next |

Those are **saved scene** settings; ARP renders override them to GPU Cycles and the run configurations below. Independent JPEG headers yielded exactly 370 images, 94,211,369 file bytes, 413,090,106 pixels and largest 10,694,380 pixels; the scan's largest decoded size 32,083,140 bytes equals three bytes per pixel. The small 23-byte PPM is 2×2 RGB according to Pillow but Blender's image size/depth stayed zero even after `reload()`. The geometry query showed 3/1/12 and 78/68/118053 objects/mesh objects/unique triangles respectively. No named group raised an API error, so no scan API change was needed.

## Runs and periodic reconvergence

`scan s / wall s` uses the JSON dataset record's wall time, which is taken after writing the profile; the manifest's wall measurement is taken slightly earlier. FPS is render-phase validated frames/s; layouts are tail counts 03/04/07. Whole-run guarded process wall times were D1 214.04, D2 189.03, R1 54.01, R2 54.01 and R3 58.01 s.

| Run | Frames / effective settings | Scan s / wall s (% wall) | Lookup | Seed | Reconverge | Tail layout | Render FPS |
|---|---|---|---|---|---|---|---:|
| D1 | 30000, 640×360/8 | 0.401 / 213.011 (0.19%) | none | none | no | 5/4/5 | 141.60 |
| D2 | 2400, 1280×720/16 | 1.601 / 188.479 (0.85%) | none | none | no | 2/2/2 | 12.91 |
| R1 | 4000, 640×360/8 | 0.401 / 53.172 (0.75%) | related | 5/4/5 | no | 5/4/4 | 95.44 |
| R2 | 4000, 640×360/8 | 0.401 / 53.161 (0.75%) | exact | 5/4/4 | no | 5/4/4 | 95.50 |
| R3 | 4000, 640×360/8 | 0.401 / 57.417 (0.70%) | exact | none | **every 3 runs** | 2/2/2 | 70.88 |

`SCENE_FEATURE_SCAN` reported `ok`, error `None`, and the times above for every run. R1 used D1 as a related profile (different frame range), R2 used the R1 exact profile, and R3 matched R2 but deliberately reconverged. R3's first three spawns were slot #1 on the respective GPUs; its first round was cut short at the job tail and all three verdicts were inconclusive. Small-scene profile records were written in order with `seeded` flags **false, true, true, false** (D1, R1, R2, R3). D2's independent large-scene record was unseeded. R1/R2 finished before a stable tail window was available: all three recorded steady FPS values are null, and R1's tail had 07=4 even though its seed requested 5. This is expected as a tail observation, not evidence of a converged optimum; it limits the labels and causes drift to be unavailable on these short runs.

## Probe, labels and resources

Probe FPS/power errors are relative fractions; utilization error is percentage points. CPU is the first worker's observed cores and RSS is that worker's peak MiB. VRAM is the probe per-GPU peak MiB. Final `state` is the recorded tail label; `limited` is a lower bound. D1 has 12 scaling rows (11 keep, 1 retire), D2 has 6 (3 keep, 3 retire); the full per-signal rows are in `scaling.csv`.

| Run / GPU | Probe FPS (rel err) | Power W (rel err) | Util % (err points) | Worker CPU cores / RSS MiB | Probe VRAM MiB | Final workers / state / steady FPS |
|---|---|---|---|---|---:|---|
| D1 / 03 | 23.40 (0.0099) | 109.00 (0.0085) | 47.33 (0.770) | 1.760 / 725.2 | 1606.6 | 5 / limited / 61.48 |
| D1 / 04 | 23.95 (0.0039) | 105.13 (0.0025) | 37.73 (2.848) | 1.516 / 843.4 | 1667.0 | 4 / rule / 54.40 |
| D1 / 07 | 22.90 (0.0066) | 104.00 (0.0090) | 49.60 (1.023) | 1.762 / 695.5 | 1600.7 | 5 / limited / 59.58 |
| D2 / 03 | 2.80 (0.0179) | 194.00 (0.0184) | 80.85 (1.880) | 1.285 / 2767.4 | 3608.3 | 2 / rule / 4.20 |
| D2 / 04 | 4.30 (0.0116) | 145.60 (0.0044) | 63.65 (4.631) | 1.256 / 2872.0 | 3727.0 | 2 / rule / 6.67 |
| D2 / 07 | 2.80 (0.0179) | 182.50 (0.0144) | 78.17 (2.565) | 1.278 / 2750.1 | 3896.4 | 2 / rule / 4.08 |

Probe baselines covered 20 s each, with D1 458–479 validated frames/GPU and D2 56–86. D1 final tail window was 151.68–211.43 s and D2 124.92–184.92 s, pool-relative. D1/D2 resources respectively: peak worker RSS **901,922,816 / 3,011,555,328 bytes**, steady-worker CPU estimate **1.606 / 1.254 cores**, mean host CPU **53.05% / 25.24%**. Minimum free VRAM bytes 03/04/07: D1 **25,724,682,240 / 7,950,303,232 / 25,730,945,024**; D2 **22,820,233,216 / 5,007,998,976 / 22,820,249,600**. Guards: both had zero capacity refusals, zero per-launch headroom blocks and no pressure GPUs; D1 logged two round-deferral episodes, D2 zero. R1/R2 had no probe or scaling rows because they used seeded starts; R3 had a one-worker probe and three inconclusive scaling rows.

## SQLite build and example queries

`python -m arp.run_dataset sqlite --dataset-dir out/handoff-0025/dataset` succeeded. Derived database is retained locally, not committed. Table counts: **runs 5, gpus 15, scaling 21, workers 56**; `runs` has **176 columns** (flattened fields vary with available data). The following queries ran against that database; labels in the result tables are associated by local run ID.

```sql
SELECT r.frames, g.bdf, g.probe_fps, g.final_workers, g.state
FROM gpus g JOIN runs r USING(run_id) ORDER BY r.created, g.bdf;
```

| Run | Probe FPS 03 / 04 / 07 | Final workers 03 / 04 / 07 | States 03 / 04 / 07 |
|---|---|---|---|
| D1 | 23.40 / 23.95 / 22.90 | 5 / 4 / 5 | limited / rule / limited |
| D2 | 2.80 / 4.30 / 2.80 | 2 / 2 / 2 | rule / rule / rule |
| R1 | NULL / NULL / NULL | 5 / 4 / 4 | limited / rule / limited |
| R2 | NULL / NULL / NULL | 5 / 4 / 4 | limited / rule / limited |
| R3 | 23.50 / 24.00 / 22.70 | 2 / 2 / 2 | limited / limited / limited |

```sql
SELECT frames, scan_seconds, throughput__wall_seconds
FROM runs ORDER BY created;
```

| Run | Frames | Scan s | Wall s |
|---|---:|---:|---:|
| D1 | 30000 | 0.401 | 213.011 |
| D2 | 2400 | 1.601 | 188.479 |
| R1 | 4000 | 0.401 | 53.172 |
| R2 | 4000 | 0.401 | 53.161 |
| R3 | 4000 | 0.401 | 57.417 |

## Artifacts and diagnostics

Compact, non-host-specific `runs.csv`, `gpus.csv`, `scaling.csv` and S0 summary CSVs, plus the export script, are in `experiments/run_dataset/`. The JSON records, profiles, independent query logs and SQLite database remain only in `out/handoff-0025/`; no database, scenes, policy or raw logs were committed. There are only two scenes and five runs, and the synthetic fixture has an unreadable texture: these data are insufficient for a predictive model or general performance claim.

Read-only kernel journal reported no warning entries during the turn; no observed amdgpu `svm_range_restore_work`, NVRM/Xid, reset, critical thermal, PCIe, filesystem or I/O error. Worker logs had no matching HIP/OptiX/OIDN errors, `CANCELLED`, `INVALID_FRAME` or image-load warning; supervisor logs had no `INVALID_FRAME`, `CancelledError`, executor or dataset-write error. Successful scan stdout is not exposed by the runner, so the independent PPM query is the only direct scan-warning observation. All five run records were written; no owned scan, ARP, Blender worker or guard process remained; NVIDIA returned to 15 MiB and 0% utilization. Journal silence is not proof of health.

Not run: training, cross-scene accuracy evaluation, additional scenes, forced preflight failures, profiler or GitHub Actions. No API fix was required by the scans; the unreadable-image signaling issue is reported for review rather than silently changing the feature schema.
