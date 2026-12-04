# Handoff 0017 — Validate power-step admission and parallel starts

## Tier
2 — implementation and host tests are complete. What remains is running it natively, checking its decisions and correcting ordinary integration defects.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault. Never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Show natively on `fix/denoise-device` that the new admission works as designed on both scenes (Human User request, 2026-12-04):
- each GPU keeps adding workers while its power rises by at least 4%, and stops and retires the extra worker when it does not;
- GPUs start workers in parallel, gated by learned host RAM.

Descriptive; do not merge.

## Context
Report 0016 (60 s steps, large scene) showed:
- 2 → 3 workers raised power by +7.3..+10.5%;
- 3 → 4 workers raised it by +0.8..+2.9%;
- the step was visible within about 5 s. Chat AI's analysis of the committed CSVs found that a 20 s median from 5 s after the new worker's first frame matched the full 60 s result within about 2 points.

The small scene's GPUs were far from saturated at 3 workers.

New on `fix/denoise-device` (Chat AI, 201 host tests):
- **Power-step admission (`arp/render_power_gate.py`), per GPU and independent of the other GPUs:**
  - **Before:** the median power over the last 20 s with N warm workers. The window must start at least 5 s after that GPU's last worker change.
  - **After:** the median over 20 s from 5 s after the new worker's first frame.
  - **Decision:** keep if the rise is ≥ 4%; the next worker may start at once. Otherwise retire it cooperatively and cap the GPU.
  - **Fail closed:** too few readings, or another worker change on that GPU during a trial, means keep and cap.
  - **Settings:** policy `arp.power_admission_threshold_percent` 4, `..._window_seconds` 20, `..._settle_seconds` 5; CLI `--worker-admission-power-threshold-percent`.
  - **Evidence:** verdicts are `power-step` events and appear under `worker_admission.power_admission`. Only relative changes are used.
- **The utilization gate is removed.** Utilization is still logged in `gpu-samples.jsonl` with power and worker counts.
- **Per-GPU starts:** one start at a time per GPU, with a stable-headroom dwell per GPU. Exact layouts keep the global serial ramp.
- **Host RAM gating:** host RAM per worker is learned from worker RSS (`/proc/<pid>/status` VmRSS; `worker_admission.host_ram`). A start needs available RAM ≥ floor + peak RSS × (starting workers + 1). Until a warmed worker's RSS is known, only one worker starts. Short RAM before a start now waits (`HOST_RAM_WAIT`) instead of stopping. The running RAM floor still stops the job.

## Hardware Test Budget
**12 minutes of active hardware runs** (two runs of about 5 minutes plus start-up). The standing default is 10 minutes. At the limit, start nothing further.

## Tasks
Common settings for both runs:
- Report 0016 environment and reviewed policy copy, on `fix/denoise-device` at the transferred commit.
- All three GPUs.
- `--max-workers-per-gpu 6 --gpu-vram-reserve-mib 512`; power admission at defaults.
- `--denoise on --denoise-device gpu`.
- Fresh output directories under `out/handoff-0017/`. Stop if free disk space would fall below 50 GB. Delete nothing.

1. Run the suite in the installed environment (expect 201).
2. **Run L:** REF-EXTERIOR-0008 (verify SHA256), 1280×720, 16 samples, frames **1–3600**.
3. **Run S:** the synthetic scene from reports 0009/0011/0016, 640×360, 8 samples, frames **1–20000**.
   - S may scale beyond 3 workers per GPU. If the CPU gate, VRAM or RAM limits it, report which guard, when and where.
4. **Per run report:**
   - exit status, validated frames, external and render-phase FPS;
   - mean host CPU and CPU-gate episodes; capacity refusals; worker exits with reasons;
   - absolute spawn and warm times for every worker.
5. **Power verdicts:** every `power-step` event, with GPU, workers before, before/after watts, rise, action, windows, and the time from the new worker's spawn to its verdict. Also give the final caps and peak and final workers per GPU.
6. **Check the decisions against measured throughput.**
   - **Each kept or retired step:** that GPU's frames per second in the 20 s before the spawn and in the after-window, from `completions.jsonl`.
   - **Plausibility:** does each verdict match its throughput change?
   - **Large scene:** compare with report 0016's steps.
   - **Retirements:** each retired worker exits 0 with reason `resource release`, its frames are requeued, and nothing fails.
7. **Parallel starts:**
   - when the first worker on each GPU started (compare with report 0016: 5.4 / 13.4 / 21.0 s);
   - whether starts on different GPUs overlapped;
   - the learned `worker_peak_rss_bytes` and per-worker RSS peaks;
   - any `HOST_RAM_WAIT` notes;
   - the minimum sampled host available RAM.
8. **Time to final layout:** when each GPU reached its final worker count, and the per-GPU steady-state FPS from then until the job tail, using the report 0013 method.
9. **Plots:** rerun `experiments/power_response/plot.py` (or extend it) for both runs, with verdicts marked. Commit the PNGs and compact CSVs under `experiments/power_admission/`. No raw logs.
10. **Diagnostics:** worker logs (HIP/OptiX/OIDN errors, `CANCELLED`); read-only kernel journal (amdgpu warnings including `svm_range_restore_work`, NVRM/Xid); `worker_runtime` sanity; no `CancelledError`; no owned processes remaining.

## Constraints
- May change `arp/render_power_gate.py`, `arp/render_elastic.py`, `arp/render_pool_host.py`, `arp/arp_cli.py`, their tests and docs to fix defects in the behaviour described above.
- Do not change the method, the defaults (4%, 20 s, 5 s), the RAM rule or the reserve. If the method looks wrong on real data, report it with the evidence (Tier escalation recommended).
- No system, driver, ROCm, Blender or `/opt/arp-hip-6.4.4` changes; no induced memory pressure. Policy copies stay local.

## Completion Criteria
- Suite passes.
- Both runs completed and reported, or stopped by a guard with the evidence.
- Plots and compact CSVs committed.
- No owned processes remain.

## Reporting
- Effective configuration.
- Per-run table.
- Spawn/warm table.
- Verdict table with the throughput check.
- Parallel-start and RAM evidence.
- Time to final layout and steady state.
- Plot paths.
- Assessment: does the power rule pick sensible worker counts on both scenes, and how long does it take?
- Code changes, if any.
- Checks not run.
