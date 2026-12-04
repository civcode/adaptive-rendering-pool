# Handoff 0022 — Background frame verification and 10 s admission windows

## Tier
2 — implementation and host tests are complete. What remains is measuring it natively, checking its decisions and correcting ordinary integration defects.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault. Never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Measure natively on `fix/denoise-device` (Human User request, 2026-12-04):
1. What background frame verification and the adaptive loop sleep change at fixed worker counts.
2. How round admission now behaves on both scenes with the new 10 s windows.

Descriptive; do not merge.

## Context
- **Report 0021** (fixed 5/5/5, small scene, after the bookkeeping fix):
  - FPS was flat at about 136–138 (−1.6% over the run) and render-phase FPS 104.3.
  - The supervisor loop spent about **118 ms of work per iteration** plus a 100 ms poll sleep, so only about 4.6 iterations per second.
  - Most of that work was verifying every frame (PNG decode plus SHA256, about 0.54 core). Workers on the light scene finish a 4-frame batch in about 0.45 s and then wait for the next pass.
- **Window replay** (Chat AI, report 0019 rounds and report 0021 noise): 10 s windows decide like 20 s except on near-threshold steps. Estimated per-decision error on the light scene is about 1–3%; the heavy scene is safe.

New on `fix/denoise-device` (Chat AI, 209 host tests):
- **Background verification (`RecordCollector`):**
  - Verification runs on four threads.
  - The loop submits records of the current lease after the cheap lease checks, and commits finished verifications on the main thread, but only for the same lease token and still-leased frames.
  - It waits for a worker's verifications only at idle acknowledgement, worker exit and cleanup.
  - What counts as a valid frame is unchanged.
- **Adaptive sleep:** the loop sleeps only after a pass that did nothing, for `supervisor_poll_interval_seconds` (default now **0.02 s**, was 0.1) or until a verification finishes.
- **Window default:** `arp.power_admission_window_seconds` is now **10** (was 20). Settle stays 5 s, so a clean baseline needs 15 s after a change; sub-windows are 2 s.
- **Manifest:** `supervisor_loop` now also gives `verify_threads` and `poll_seconds`.

## Hardware Test Budget
**15 minutes of active hardware runs** (three runs of about 4.5–6 minutes; Human User request for this validation). The standing default is 10 minutes. Follow the priority order; at the limit, start nothing further.

## Tasks
Common settings:
- Report 0021 environment and policy copy, on `fix/denoise-device` at the transferred commit.
- Remove `max_workers_per_gpu`, `supervisor_poll_interval_seconds` and `power_admission_window_seconds` from the policy copy if present, so the new defaults apply. State what was removed.
- `--denoise on --denoise-device gpu --gpu-vram-reserve-mib 512`.
- Fresh output directories under `out/handoff-0022/`. Stop if free disk space would fall below 50 GB. Delete nothing.

1. Run the suite in the installed environment (expect 209; if the known flaky refusal test fails, rerun it once and report both).
2. **Run F (priority 1): fixed workers, the report 0021 setup.**
   - Synthetic scene (SHA256 `201d0143…b925`), 640×360, 8 samples, frames **1–45000**.
   - `--gpu-worker-counts 0000:03:00.0=5,0000:04:00.0=5,0000:07:00.0=5`.
   - The committed `experiments/host_telemetry/sample.py` running alongside.
   - Report the report 0021 bin table including loop timing.
   - **Comparison with report 0021:** render-phase and steady FPS per GPU and total, supervisor CPU and CPU per frame, worker CPU, GPU utilization and power per GPU, loop busy mean and maximum, iterations per second.
   - Also report each worker's idle time between batches, if derivable: from the gap between a batch's last frame `finished_monotonic` and the next batch's first frame start (`finished_monotonic − seconds`), per worker, mean and 95th percentile, for both runs if the report 0021 data allow.
3. **Run S (priority 2): round admission, small scene.** Synthetic scene, frames **1–40000**, all GPUs, default ceiling 8, admission defaults (now 10 s windows). Report the round table as in report 0019 and the stopping reason per GPU. Compare with report 0019 (5/6/5, 106.6 fps, growth done at 229 s).
4. **Run L (priority 3): round admission, large scene.** REF-EXTERIOR-0008 (verify SHA256), 1280×720, 16 samples, frames **1–3600**, same admission settings. Round table, stopping reasons; compare with report 0019 (3/3/3, 13.55 fps, growth done at 128 s).
5. **For S and L:**
   - Do HIP03 and HIP07 end with the same count?
   - List every verdict that disagrees with the measured FPS change.
   - Give the time per round and the time to the final layout.
   - Give `supervisor_loop` per third.
6. **Plots and data:** commit plots and compact CSVs under `experiments/background_verification/`: F vs report 0021 comparison; S and L rounds as in report 0019. No raw logs.
7. **Diagnostics:** worker logs (HIP/OptiX/OIDN errors, `CANCELLED`, invalid frames); read-only kernel journal (amdgpu warnings including `svm_range_restore_work`, NVRM/Xid, I/O errors); no `CancelledError` or executor errors at shutdown; no owned processes remaining. Any `INVALID_FRAME` note is a defect to report.

## Constraints
- May change `arp/render_pool_host.py`, `arp/render_pool.py`, `arp/render_power_gate.py`, `arp/render_elastic.py`, `arp/arp_cli.py`, their tests and docs to fix defects in the behaviour described above.
- Do not change the admission method or defaults, the frame validity rules, the RAM rule or the reserve. If the method looks wrong on real data, report it with the evidence (Tier escalation recommended).
- No system, driver, ROCm, Blender, filesystem or kernel-parameter changes; no profiler attaching to the supervisor; no induced memory pressure. Policy copies stay local.

## Completion Criteria
- Suite passes.
- Run F completed. Runs S and L completed, or omitted for budget with the reason.
- Plots and compact CSVs committed.
- No owned processes remain.

## Reporting
- Effective configuration.
- Per-run table.
- Run F bin table and comparison with report 0021, including worker idle time.
- S and L round tables, stopping reasons and comparisons with report 0019.
- Plot paths.
- Assessment: did background verification shorten the loop and raise throughput, and do 10 s rounds decide sensibly and faster?
- Code changes, if any.
- Checks not run.
