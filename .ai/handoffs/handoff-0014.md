# Handoff 0014 — GPU utilization gate with a 5 s window, all GPUs

## Tier
2 — measurement with existing code and a policy setting. No code changes are expected; fix only ordinary integration defects that block the run.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault. Never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Repeat the report 0012 setup with the utilization gate's filter window at **5 s instead of 10 s** (Human User request, 2026-12-04). Report how the shorter window changes when each GPU gets its extra workers, where each GPU stops, and per-GPU throughput. One descriptive run; do not merge.

## Context
- **Report 0012** (10 s window, 90%, ceiling 6): workers settled at 3/3/3, once 3/4/3.
  - The trailing window let brief dips admit workers long after a GPU was busy. HIP03's 3rd worker came 79–107 s after its 2nd started rendering, against 16–47 s on HIP07. NVIDIA's 4th came after 138 s at about 98%.
- **Report 0013:** on the NVIDIA card alone, a 4th worker added nothing (+0.4% steady state at 99% utilization).
- **What a 5 s window changes:** each step needs only 5 s of readings since the GPU's last worker change, so ramp-up can be faster. The mean over 5 s (about 10 readings per GPU) is noisier, so dips below 90% may come more often.
- **How to set it:** the window is the policy setting `arp.gpu_admission_window_seconds` (allowed 2–120). There is no CLI flag; set it to 5 in the local policy copy.

## Hardware Test Budget
**10 minutes of active hardware runs** (standing default; one run of about 4.5 minutes). At the limit, start nothing further.

## Tasks
Use the report 0012 environment and reviewed policy copy on `fix/denoise-device` at the transferred commit.

Run settings:
- In a fresh local policy copy, set `"gpu_admission_window_seconds": 5`. Leave `gpu_admission_threshold_percent` at 90 and everything else as in report 0012.
- REF-EXTERIOR-0008 (verify SHA256), frames **1–3600**, 1280×720, 16 samples.
- `--denoise on --denoise-device gpu`, all three GPUs.
- `--max-workers-per-gpu 6 --gpu-vram-reserve-mib 512`; gate on.
- Output in `out/handoff-0014/`. Stop if free disk space would fall below 50 GB. Delete nothing.

1. Run the suite in the installed environment (expect 193).
2. **Run 1** as above. Confirm from the manifest that `gpu_admission.window_seconds` is 5 and `nvidia_source` is `nvml`.
3. **Per run report:** use the same tables as report 0012.
   - Per-run table.
   - Spawn/gate table: average, samples and settled seconds for every extra worker. Also give **absolute spawn and warm times** (seconds since the pool started) for every worker.
   - Utilization per GPU and warmed worker count.
   - Blocked episodes per GPU.
   - The limit that stopped each GPU.
   - VRAM minima.
   - Per-GPU render-phase FPS.
4. **Timing comparison with report 0012:**
   - time until each GPU reached 2 and 3 workers (and 4+ if any);
   - the gap between HIP03's and HIP07's 3rd worker;
   - whether any GPU got more workers than in report 0012, at what reading, and how long after its previous worker change.
5. **Steady state:** if all GPUs hold the same worker count for at least 60 s before the job tail, give per-GPU steady-state FPS over that stretch, using the report 0013 method. Report HIP03 and HIP07 side by side.
6. **Diagnostics:** as in report 0012 (worker logs, read-only kernel journal including `svm_range_restore_work`, `worker_runtime` sanity, no `CancelledError`, no owned processes remaining).

## Constraints
No code, threshold or reserve changes. The window is changed only in the local policy copy, which is not committed. No system, driver, ROCm, Blender or `/opt/arp-hip-6.4.4` changes; no induced memory pressure. Harness code, if any, goes under `experiments/`.

## Completion Criteria
- Suite passes.
- Run 1 completed and reported.
- No owned processes remain.

## Reporting
- Effective configuration.
- The tables listed in task 3.
- The timing comparison with report 0012.
- Steady state, if available.
- Assessment of what the 5 s window changed. Single run: descriptive, not a benchmark.
- Code changes, if any.
- Checks not run.
