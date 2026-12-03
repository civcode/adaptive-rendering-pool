# Handoff 0015 — One HIP GPU only: 2 versus 3 workers

## Tier
2 — measurement with existing code. No code changes are expected; fix only ordinary integration defects that block the runs.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault. Never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Measure on one AMD GPU alone (no NVIDIA GPU and no second HIP GPU in the job) how throughput, utilization, power and VRAM differ between **2 and 3 workers**, using the reference scene at about 3.6 GiB per worker. Human User request, 2026-12-04. This tells us whether the 3rd worker on an AMD card pays off. Descriptive single runs; do not merge.

## Context
- With 2 workers the AMD cards read about 90–97% utilization; with 3 workers, 99%. Whether the 3rd worker adds throughput has never been measured directly.
- Report 0014 found HIP03 and HIP07 equally fast at equal worker counts (steady state 4.490 vs 4.447 fps at 3/3/3), so one card represents both. Use **HIP03 (`0000:03:00.0`)**; verify the BDF in the policy copy.
- Exact counts (`--gpu-worker-counts`) start exactly that many workers and bypass the utilization gate by design. The VRAM, CPU and RAM guards still apply.
- At report 0014 rates (about 4.5 fps with 3 workers, probably somewhat less with 2), **1,250 frames** take about 5 minutes per run, including start-up.
- Report 0013 (the NVIDIA card alone, 3 vs 4 workers) is the template for method and tables.

## Hardware Test Budget
**12 minutes of active hardware runs** (two runs of about 5 minutes, plus start-up margin over the standing 10-minute default). At the limit, start nothing further.

## Tasks
Setup:
- Use the report 0014 environment and the reviewed policy copy on `fix/denoise-device` at the transferred commit, including `hip_runtime_library_dir` (HIP 6.4.4 for HIP workers).
- REF-EXTERIOR-0008 (verify SHA256), frames **1–1250**, 1280×720, 16 samples.
- `--denoise on --denoise-device gpu --gpu-vram-reserve-mib 512`; defaults otherwise.
- Fresh output directories under `out/handoff-0015/`. Stop if free disk space would fall below 50 GB. Delete nothing.
- No NVIDIA or other HIP worker may start. Confirm before each run that no other process uses the GPUs.

1. Run the suite in the installed environment (expect 193).
2. **Run 2W:** `--gpu-worker-counts 0000:03:00.0=2`.
3. **Run 3W:** `--gpu-worker-counts 0000:03:00.0=3`. If the 3rd worker cannot be admitted, report the guard, the free VRAM figures and the stop reason. Do not lower the reserve or force it.
4. **During each run**, sample read-only about once per second into a CSV in the run directory, from amdgpu sysfs for `0000:03:00.0`:
   - `gpu_busy_percent`
   - `mem_info_vram_used` and `mem_info_vram_total`
   - from its `hwmon`: average power, the SCLK frequency, and the edge and junction temperatures, if exposed

   Name the files used. `amd-smi` read-only queries are acceptable instead. Stop the sampler cooperatively afterwards.
5. **Per run report** (as in report 0013):
   - exit status, validated frames, external and render-phase FPS;
   - time to the last worker's warm event;
   - **steady-state FPS**: from the last worker's warm event to the assignment of the last pending frame. Give it in total and per worker;
   - mean and median utilization, power, SCLK and temperatures over that window;
   - peak VRAM used; minimum sampled free VRAM; `final_required_worker_bytes`;
   - mean host CPU; capacity refusals; worker exits with reasons;
   - `worker_runtime`: the HIP worker mapped the 6.4.4 runtime.
6. **Comparison:** 3W versus 2W for steady-state FPS, external FPS, utilization, power, clock, temperature, VRAM headroom and host CPU. Also compare with HIP03's steady state in report 0014 (4.490 fps at 3/3/3, all GPUs busy).

   This is a single pair, so state that it cannot separate a small difference from run-to-run variation. Give the difference in percent anyway.
7. **Diagnostics:** worker logs for HIP/OIDN errors and `CANCELLED`; read-only kernel journal for amdgpu warnings (including `svm_range_restore_work`) and stop signals; no owned processes remaining.

## Constraints
No code, policy-rule, reserve or threshold changes; fixes only for defects that block the runs, reported with evidence. No system, driver, ROCm, Blender or `/opt/arp-hip-6.4.4` changes; no induced memory pressure. Outputs, CSVs and policy copies go in `out/handoff-0015/`; nothing private is committed. Harness code, if any, goes under `experiments/`.

## Completion Criteria
- Suite passes.
- Both runs completed and reported, or the 3W run stopped by a guard with the evidence.
- No owned processes remain.

## Reporting
- Effective configuration.
- Per-run table.
- Steady-state table: total and per-worker FPS, utilization, power, clock, temperatures.
- VRAM table.
- 3W versus 2W comparison, with the single-run caveat.
- Comparison with report 0014.
- Code changes, if any.
- Checks not run.
