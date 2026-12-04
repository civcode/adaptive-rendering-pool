# Handoff 0026 — Native check of the run-dataset quality fixes

## Tier
2 — implementation and host tests are complete. What remains is confirming the fixes natively and correcting ordinary integration defects.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault. Never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Confirm in real Blender, on `fix/denoise-device`, the dataset-quality fixes made after report 0025 (Chat AI, 260 host tests; Human User request 2026-12-04). Descriptive; do not merge.

## Context
Fixes since report 0025: `docs/proposals/run_dataset_ml.md`, "Data-quality fixes after report 0025".
- **Unreadable images:** `scan_scene_features.py` counts images whose size is 0×0 or that have no data after loading, as `images.unreadable`, with `images.complete = false`. Totals cover readable images only.
- **Blender warnings:** `run_feature_scan` keeps Blender's warning and error lines as `scene_scan.warnings`.
- **Saved scene settings:** engine, resolution, samples, denoising and persistent data from the saved scene sit under `render.saved`.
- **Record:** probe window, round openings and scaling windows are run-relative seconds; `labels.kinds` holds a label kind per GPU.
- **Profiles:** a short seeded run that ends before all seeded workers started keeps the seeded count. This is host-tested only and **not part of this check**.

## Hardware Test Budget
**5 minutes of active hardware runs**, including scans. Priority order; at the limit, start nothing further.

## Tasks
**Common settings:**
- Report 0025 environment and local policy copy (20 s window), at the transferred commit.
- `--denoise on --denoise-device gpu --gpu-vram-reserve-mib 512 --profile-store out/handoff-0026/profiles --dataset-dir out/handoff-0026/dataset`.
- Fresh output directories under `out/handoff-0026/`. Stop if free disk space would fall below 50 GB. Delete nothing.

1. Run the suite in the installed environment (expect 260; if the known flaky refusal test fails, rerun it once and report both).
2. **S0 (priority 1): standalone scans, no rendering.** Run `run_feature_scan` on the report 0025 `synthetic_v001.blend` copy (with its `texture.ppm`) and on REF-EXTERIOR-0008. Expect:
   - **small scene:** `images.count` 1, `unreadable` 1, `complete` false, `decoded_bytes` 0, and a warning line about the unreadable PPM;
   - **large scene:** `unreadable` 0, `complete` true, image totals as in report 0025 (413,090,106 pixels, 1,239,270,318 decoded bytes);
   - **both:** `render.saved` holds engine, resolution, samples and denoising; there are no group `errors`.

   Report status, seconds, peak RSS and these fields.
3. **D (priority 2): one short elastic run.** v001, 640×360, 8 samples, frames **1–6000**, all GPUs, fresh stores. Expect a one-worker probe, because the first round should open before the tail. Report from the dataset record:
   - `scene_scan.warnings`;
   - `probe.window`, `rounds[].opened` and `scaling[].before_window`/`after_window`: these should be small run-relative values, not large clock values;
   - `labels.kinds`.

   Then run `python -m arp.run_dataset sqlite` and report `runs.scan_warnings` and `gpus.label_kind`.
4. **Diagnostics:**
   - worker logs: HIP, OptiX or OIDN errors, `CANCELLED`, `INVALID_FRAME`;
   - read-only kernel journal: amdgpu warnings, NVRM/Xid, I/O, thermal;
   - no owned processes remaining, including scan processes.

## Constraints
- **May change:** `arp/scan_scene_features.py`, `arp/run_dataset.py`, `arp/render_pool_host.py`, their tests and docs, to fix defects in the behaviour above. The scan stays read-only: background mode, autoexec off, no render, no save.
- **Do not change:** admission, profiles, guards or defaults.
- **No:** system, driver, ROCm, Blender or kernel changes; induced load; SIGKILL.
- **Do not commit:** policy or scene copies, the SQLite file or raw logs. A compact CSV of the checked fields under `experiments/run_dataset/` is welcome.

## Completion Criteria
- Suite passes.
- S0 done on both scenes.
- D completed, or omitted for budget with the reason.
- No owned processes remain.

## Reporting
- Effective configuration.
- S0 expected-vs-observed table.
- D record fields.
- SQLite fields.
- Assessment: are the fixes confirmed?
- Code changes, if any.
- Checks not run.
