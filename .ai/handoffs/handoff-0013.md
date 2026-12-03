# Handoff 0013 — NVIDIA only: 3 versus 4 workers

## Tier
2 — measurement with existing code. No code changes are expected; fix only ordinary integration defects that block the runs.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault. Never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Measure on the NVIDIA GPU alone (no HIP GPU in the job) how throughput, utilization, power and VRAM differ between **3 and 4 workers** with the reference scene, which uses about 3.6 GiB per worker. Human User request, 2026-12-04. Descriptive single runs; do not merge.

## Context
- In report 0012, the NVIDIA GPU averaged about 98% utilization with 3 workers. Once it got a 4th worker (fixed run), it averaged 99.95%, with a minimum sampled free VRAM of 1,047 MiB under the 512 MiB reserve. Whether the 4th worker adds throughput is unknown.
- Exact counts (`--gpu-worker-counts`) start exactly that many workers and bypass the utilization gate by design. The VRAM, CPU and RAM guards still apply.
- At report 0012 rates, the NVIDIA GPU renders about 5.5 frames per second, so **1,650 frames** take about 5 minutes per run, including start-up and ramp.

## Hardware Test Budget
**12 minutes of active hardware runs** (two runs of about 5 minutes). This is within the request; the standing default of 10 minutes is exceeded only by the margin for start-up. At the limit, start nothing further.

## Tasks
Setup:
- Use the report 0012 environment and the reviewed policy copy, on `fix/denoise-device` at the transferred commit.
- Verify the NVIDIA BDF in the policy copy (expected `0000:04:00.0`) and the REF-EXTERIOR-0008 SHA256 (`.ai/DATA.md`).
- Render settings for both runs: frames **1–1650**, 1280×720, 16 samples, `--denoise on --denoise-device gpu`, `--gpu-vram-reserve-mib 512`, defaults otherwise.
- Fresh output directories under `out/handoff-0013/`. Stop if free disk space would fall below 50 GB. Delete nothing.
- No HIP worker may start. Confirm before each run that no other process uses the GPUs.

1. Run the suite in the installed environment (expect 193).
2. **Run 3W:** `--gpu-worker-counts 0000:04:00.0=3`.
3. **Run 4W:** `--gpu-worker-counts 0000:04:00.0=4`. If the 4th worker cannot be admitted (VRAM or other guard), report the guard, the free VRAM figures and the stop reason. Do not lower the reserve or force it.
4. **During each run**, sample read-only about once per second into a CSV in the run directory: `nvidia-smi --query-gpu=timestamp,utilization.gpu,power.draw,power.limit,clocks.sm,clocks.mem,temperature.gpu,memory.used,memory.total --format=csv -lms 1000` (stop the sampler cooperatively afterwards). Also record host CPU as ARP already does.
5. **Per run report:**
   - exit status, validated frames, external and render-phase FPS;
   - time to the last worker's warm event;
   - **steady-state FPS**: validated frames per second from the last worker's warm event until the job tail begins (the last pending frame is assigned), taken from `completions.jsonl` and the manifest events. Also give the same figure per worker;
   - mean and median utilization, power, SM clock and temperature over that same steady-state window;
   - peak `memory.used`; minimum sampled free VRAM; `final_required_worker_bytes`;
   - mean host CPU; capacity refusals; worker exits with reasons.
6. **Comparison:** 4W versus 3W for steady-state FPS, external FPS, utilization, power, clock, temperature and VRAM headroom. Single descriptive runs: under the benchmark rules (at least 3 alternating runs; a difference inside the spread is no finding), state that a pair cannot separate a small difference from run-to-run variation. Give the difference in percent anyway.
7. **Diagnostics:** worker logs for OptiX/CUDA/OIDN errors and `CANCELLED`; kernel journal (read-only) for NVRM/Xid messages; no owned processes remaining.

## Constraints
No code, policy-rule, reserve or threshold changes; fixes only for defects that block the runs, reported with evidence. No system, driver or Blender changes; no induced memory pressure. Outputs, CSVs and policy copies go in `out/handoff-0013/`; nothing private is committed. Harness code, if any, goes under `experiments/`.

## Completion Criteria
- Suite passes.
- Both runs completed and reported, or the 4W run stopped by a guard with the evidence.
- No owned processes remain.

## Reporting
- Effective configuration.
- Per-run table.
- Steady-state table: total and per worker FPS, utilization, power, clock, temperature.
- VRAM table.
- 4W versus 3W comparison with the single-run caveat.
- Code changes, if any.
- Checks not run.
