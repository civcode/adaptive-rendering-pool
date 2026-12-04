# Handoff 0016 — Power response per GPU: one more worker every 60 s

## Tier
2 — measurement with new diagnostics. Implementation and host tests are complete. Fix only ordinary integration defects that block or falsify the runs.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault. Never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Record how each GPU's power (and utilization) responds as workers are added one by one. Each step must last long enough that the new level is unmistakable. The data will be used to design a power-based admission rule (Human User request, 2026-12-04).
- All three GPUs.
- One more worker per GPU **60 s after its previous worker started rendering**, up to **4 per GPU**.
- About 5 minutes per run.
- Two scenes: the small one (about 1.5 GB per worker) and the large one (about 3.5 GB per worker).

Descriptive; do not merge.

## Context
- **Report 0015** showed power tracks throughput better than utilization (HIP03 2 → 3 workers: +11.9% FPS, +9.5% power, +2.2 points utilization).
- **Its power CSVs only show idle → N**, because exact-count workers started together. They also showed that with spare GPU capacity the power level takes about 15–30 s to settle and then drifts.
- **This run measures real mid-job steps N → N+1** with 60 s per level.

New on `fix/denoise-device` (Chat AI, 196 host tests):
- Every job now samples each GPU every 0.5 s into `gpu-samples.jsonl` with `seconds, bdf, percent, power_w, workers, warm_workers, source`:
  - AMD power: hwmon `power1_average`, else `power1_input`, converted from µW to W.
  - NVIDIA power: NVML `nvmlDeviceGetPowerUsage`.
  - The manifest's `worker_admission.gpu_samples` records the settings.
- `--worker-step-seconds S` (experiments): another worker may start on a GPU only S seconds after that GPU's last worker change, normally its previous worker's first validated frame. All safety guards still apply. The manifest's `worker_admission.step_schedule` records it.

## Hardware Test Budget
**12 minutes of active hardware runs** (two runs of about 5 minutes plus start-up). The standing default is 10 minutes. At the limit, start nothing further.

## Tasks
Common settings for both runs:
- Report 0014 environment and reviewed policy copy, with HIP 6.4.4 for HIP workers, on `fix/denoise-device` at the transferred commit.
- All three GPUs.
- `--max-workers-per-gpu 4 --worker-step-seconds 60 --worker-admission-gpu-threshold-percent 0 --gpu-vram-reserve-mib 512`.
- `--denoise on --denoise-device gpu`; defaults otherwise.
- Fresh output directories under `out/handoff-0016/`. Stop if free disk space would fall below 50 GB. Delete nothing.

1. Run the suite in the installed environment (expect 196). Confirm that `power_w` values are present and plausible in a short read-only check: read the sysfs/NVML values once, before rendering.
2. **Run L (large scene):** REF-EXTERIOR-0008 (verify SHA256), 1280×720, 16 samples, frames **1–4000**.
   - Estimate: one worker per GPU in the first minute, then one more per minute. That gives about 4,000 frames by about 5 minutes and leaves at least 60 s at 4 workers.
3. **Run S (small scene):** the synthetic scene used in reports 0009 and 0011 (SHA256 `201d0143…b925`), 640×360, 8 samples, frames **1–14000**.
   - Estimated the same way from report 0011's synthetic rates.
   - The Human User expects about 1.5 GB per worker. Report the actual `final_required_worker_bytes`; if it differs substantially, still run it and say so.
4. For both runs, the goal is **at least 60 s at every worker count, including 4, on every GPU before the job tail**. If a run reaches its tail earlier, or a guard (VRAM, CPU gate, RAM) prevents a step, report which, when and on which GPU. Do not change limits to force it.
5. **Per run report:**
   - exit status, validated frames, external and render-phase FPS, mean host CPU, CPU-gate episodes, capacity refusals, worker exits with reasons;
   - absolute spawn and warm times for every worker.
6. **Per GPU and worker count** (stretches from a warm event to the next membership change on that GPU, excluding the job tail), from `gpu-samples.jsonl` and `completions.jsonl`:
   - Steady-state FPS of that GPU.
   - Power: median, mean, robust spread (MAD), and the median of the last 30 s of the stretch.
   - Utilization: mean and median.
   - **Settling time after each warm event:** the first time from which the 10 s rolling median of power stays within 2% of the stretch's last-30 s median.
7. **Step table**, per GPU for each step N → N+1:
   - change in power (last-30 s medians);
   - change in steady-state FPS;
   - change in utilization;
   - settling time.
8. **Plots:** per run, power over time for each GPU, with worker warm events marked; a second panel with utilization. PNG files under `experiments/power_response/` from a script there that reads the session files.
   - Commit the script and the PNGs only, no raw logs.
   - Also commit, per run, a compact CSV with `seconds, bdf, power_w, percent, workers, warm_workers` under `experiments/power_response/data/`. It contains no private paths.
9. **Diagnostics:** worker logs (HIP/OptiX/OIDN errors, `CANCELLED`); read-only kernel journal (amdgpu warnings including `svm_range_restore_work`, NVRM/Xid); `worker_runtime` sanity; no owned processes remaining.

## Constraints
No changes to admission rules, thresholds or reserve. Fixes only for defects that block or falsify the runs, reported with evidence. No system, driver, ROCm, Blender or `/opt/arp-hip-6.4.4` changes; no induced memory pressure. Policy copies stay local.

## Completion Criteria
- Suite passes.
- Both runs completed and reported, or stopped by a guard with the evidence.
- Plots, script and compact CSVs committed.
- No owned processes remain.

## Reporting
- Effective configuration.
- Per-run table.
- Spawn/warm table.
- Per GPU × worker-count table.
- Step table.
- Plot paths.
- Observations on the settling time and noise of power per vendor and scene.
- Code changes, if any.
- Checks not run.
