# Handoff 0025 — Run dataset Phase 0: scene feature scan and run records

## Tier
2 — implementation and host tests are complete. What remains is measuring it natively, checking its outputs and correcting ordinary integration defects.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault. Never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Show natively on `fix/denoise-device` that Phase 0 of the run-dataset experiment works (Human User request and decisions, 2026-12-04):
1. The read-only scene feature scan runs in real Blender, produces plausible features and reports its own cost.
2. Every run writes a dataset record, including the one-worker probe and round scaling points.
3. `python -m arp.run_dataset sqlite` builds the analysis database.
4. The automatic periodic reconverge of job profiles triggers as designed.

Descriptive; do not merge.

## Context
Concept, decisions and implementation notes: `docs/proposals/run_dataset_ml.md`. User docs: `docs/elastic_gpu_workers.md` (Run dataset).

**Report 0024 fixes are in:** profile identity without the output folder, and converged-state preservation (agent, dd0fa4c).

**New (Chat AI, 257 host tests):**
- **The scan script was written without access to Blender.** `arp/scan_scene_features.py` uses the Blender 4.5 Python API but has only been tested through a fake executable. Expect possible API mistakes; each feature group fails on its own and reports `errors`, so a mistake drops a group, not the scan.
  - Groups: files, images, geometry, shading, lights, render, animation, frame_evaluation (3 frames), evaluated.
  - It runs in background Blender with autoexec off. It renders nothing and saves nothing.
- **Scan runner** (`arp/run_dataset.py::run_feature_scan`):
  - runs after the identity and before the profile preflight, inside the pool lock;
  - timeout 300 s, then SIGINT, then SIGTERM to its own child only;
  - records duration and peak RSS from `wait4`.
- **Record** `arp-run-1` (complete or not) in `--dataset-dir`, default `~/.local/state/arp/dataset`. It holds:
  - settings, context, the scan result;
  - profile use;
  - the `probe` (first round with one worker per GPU: before-window fps, power and utilization with errors, steady worker CPU, RSS, VRAM);
  - labels (tail layout, states, ceilings, steady fps);
  - `scaling` (every verdict with all signals), rounds, first-frame times, resources, throughput, guards.

  Paths are not stored.
- **Periodic reconverge:** `arp.profile_reconverge_every` (default 5). Profile records carry `seeded`. After `every − 1` consecutive seeded runs, the next run converges from scratch (`job_profile.reconverge_reason`).
- **Where to look:** events `SCENE_FEATURE_SCAN`, `DATASET_WRITTEN`; manifest `run_dataset`.

## Hardware Test Budget
**15 minutes of active hardware runs**, including scan time. The standing default is 10 minutes. Follow the priority order; at the limit, start nothing further.

## Tasks
**Common settings:**
- Report 0024 environment and local policy copy (20 s window) on `fix/denoise-device` at the transferred commit.
- Add `"profile_reconverge_every": 3` to the local policy copy so that the periodic reconverge can be shown in short runs. Do not commit the policy.
- `--denoise on --denoise-device gpu --gpu-vram-reserve-mib 512 --profile-store out/handoff-0025/profiles --dataset-dir out/handoff-0025/dataset`.
- Fresh output directory per run under `out/handoff-0025/`. Stop if free disk space would fall below 50 GB. Delete nothing.
- Scenes: the report 0024 `synthetic_v001.blend` copy (with its `texture.ppm`), and REF-EXTERIOR-0008 (verify SHA256).

1. Run the suite in the installed environment (expect 257; if the known flaky refusal test fails, rerun it once and report both).
2. **S0 (priority 1): standalone scan, no rendering.** Run the feature scan through `run_feature_scan` (for example `python -c` with the ARP package and `BLENDER_READ_ONLY`) on both scenes. Report:
   - status, seconds, peak RSS, per-group seconds, and any group `errors`;
   - the features, checked against what is known about each scene: texture sizes from the files, object and triangle counts (verify with an independent read-only Blender query if needed), resolution, samples, frame range.

   **Fix API mistakes** in `scan_scene_features.py` (Tier 2 integration defects); keep it read-only and keep per-group isolation. If a group cannot work within ARP's scene scope, report it.
3. **D1 (priority 2): elastic, small scene.** v001, 640×360, 8 samples, frames **1–30000**, all GPUs. Report:
   - the `SCENE_FEATURE_SCAN` note;
   - the dataset record summary: probe per GPU, labels, scaling rows, resources, guards;
   - scan seconds as a share of wall time.
4. **D2 (priority 3): elastic, large scene.** REF-EXTERIOR-0008, 1280×720, 16 samples, frames **1–2400**, all GPUs. Report the same items as D1.
5. **R1–R3 (priority 4): periodic reconverge.** v001 again, frames **1–4000** each, same store. D1's record is unseeded, so expect:
   - R1 seeded;
   - R2 seeded;
   - R3 `reconverge_reason: every 3 runs`, starting from 1 worker per GPU.

   Report the lookup, seed and reconverge fields, and the `seeded` flags in the profile records.
6. **SQLite:**
   - Run `python -m arp.run_dataset sqlite --dataset-dir out/handoff-0025/dataset`.
   - Report the table row counts, the `runs` column count, and two example queries: probe fps against final workers per GPU; scan seconds against wall seconds per run.
   - Commit compact CSV extracts (`runs` subset, `gpus`, `scaling`) under `experiments/run_dataset/`. Do not commit the database, records with host-specific strings beyond what reports already contain, or raw logs.
7. **Diagnostics:**
   - worker logs: HIP, OptiX or OIDN errors, `CANCELLED`, `INVALID_FRAME`;
   - scan output: Blender warnings;
   - read-only kernel journal: amdgpu warnings, NVRM/Xid, I/O, thermal;
   - no executor errors;
   - no owned processes remaining, including scan processes.

## Constraints
- **May change:** `arp/scan_scene_features.py`, `arp/run_dataset.py`, `arp/render_pool_host.py`, `arp/job_profiles.py`, `arp/arp_cli.py`, their tests and docs, to fix defects in the behaviour described above. The scan must stay read-only: background mode, autoexec off, no render, no save, no file writes.
- **Do not change:** the admission method or defaults, the profile rules, the CPU gate, the RAM rule or the reserve. Report doubts about the feature list or the record content with evidence (Tier escalation recommended).
- **No:** system, driver, ROCm, Blender, filesystem or kernel-parameter changes; profiler; induced load. No SIGKILL of any process, scan processes included.
- **Do not commit:** policy copies, scene copies, the SQLite file or raw logs.

## Completion Criteria
- Suite passes.
- S0 done on both scenes.
- D1 completed; D2 and R1–R3 completed, or omitted for budget with the reason.
- SQLite built.
- CSV extracts committed.
- No owned processes remain.

## Reporting
- Effective configuration and scene hashes.
- S0 tables: status, cost, features against known facts, errors and fixes.
- Per-run table: scan seconds, wall seconds, lookup, seed, reconverge, final layout, FPS.
- Probe and label summary per GPU.
- SQLite counts and queries.
- Assessment:
  - Is the scan cheap enough for every launch (the Human User's stop rule)?
  - Are the features plausible?
  - Is anything important missing or useless for the experiment?
- Code changes, if any.
- Checks not run.
