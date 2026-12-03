# Handoff 0010 — Stability run: HIP 6.4.4 runtime with GPU denoising (about 25 minutes)

## Tier
2 — native stability run with existing code; no ARP runtime changes expected.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault; never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Find out whether the dedicated ROCm 6.4.4 HIP runtime on the ROCm 10.1 kernel driver stays stable under sustained ARP rendering with GPU denoising on all three GPUs. The run covers about 25 minutes of continuous load and many worker start/stop cycles. Report any fault, error, slowdown or resource drift.

## Hardware Test Budget
**30 minutes of active hardware runs for this handoff (Human User approval, 2026-12-03).** Aim for about 25 minutes of rendering; keep the rest for checks and cleanup. The standing 10-minute default is unchanged. At the limit, start no further job, let a running job finish or stop it cooperatively, and report.

## Context
Report 0009 validated `fix/denoise-device` at `5c83716`:
- `arp.hip_runtime_library_dir` = `/opt/arp-hip-6.4.4/opt/rocm-6.4.4/lib` gives HIP workers the 6.4.4 runtime, so OIDN denoises on the R9700.
- A 1,200-frame synthetic run reached 32.3 FPS.

Only short cases have been run on this runtime/driver combination so far. Use the branch head as transferred (STATUS update only since report 0009) and the report 0009 environment if it matches; otherwise build a fresh one.

## Workload
REF-EXTERIOR-0008 (`.ai/DATA.md`), read in place. Verify its SHA256 and inventory before starting; if it differs or is missing, report and use the report 0009 synthetic scene instead.

Settings: frames 1–240, 1280×720, 16 samples, `--denoise on`, `--denoise-device gpu`, output FPS 30. Use the reviewed policy copy with the HIP runtime directory (as in report 0009), all three GPUs, default admission settings.

## Tasks
1. Sync `fix/denoise-device` at the transferred commit. Run the suite in the installed environment (expect 170). Record free disk space for `out/` and estimate per-job output size from the first job. If the jobs planned for 25 minutes would leave less than 20% of the filesystem free, run fewer jobs and report it. Keep all outputs and delete nothing.
2. **Baseline before the run (read-only):** kernel journal state (cursor or time), GPU temperatures and free VRAM per GPU (sysfs/hwmon, nvidia-smi), host available RAM.
3. **Stability run:** fresh ARP jobs back to back, each with a new output directory, until about 25 minutes of rendering have elapsed. A short sequential harness is fine (for example extend `experiments/throughput/compare.py` with a repeat mode, or a small script under `experiments/stability/`). It must:
   - time each job from process creation to exit;
   - never force-kill;
   - stop starting new jobs after any nonzero exit, safety stop, kernel fault signal or budget limit.
4. **Per job record:** exit status; validated frames out of 240; external FPS and render-phase FPS; peak workers per GPU; CPU-gate episodes; mean host CPU; capacity refusals, telemetry gaps, unconfirmed releases; `worker_runtime` per worker (HIP workers on the 6.4.4 files, NVIDIA workers unchanged; flag any worker whose effective `denoising_use_gpu` is false); start-of-job free VRAM per GPU and host available RAM; maximum GPU temperature seen by the existing metrics.
5. **Continuously:** watch the kernel journal read-only for the PROJECT stop signals and for HIP/amdgpu errors or warnings that are not stop signals (record them). Grep every worker log for HIP errors, `hipError`, OIDN errors and `CANCELLED`.
6. **After the run:** repeat the baseline readings; confirm no owned process remains and VRAM returned to the baseline level (within the normal desktop variation).
7. **Analysis:**
   - throughput per job over time (slowdown or drift?);
   - free VRAM and host RAM at job starts (leak?);
   - any errors with job and time;
   - total frames validated and worker launches/exits.

   Also do one image spot check: frame 120 of the first and last job (they must be identical or near-identical, PSNR).

## Constraints
No changes to `arp/`, the system, `/opt/arp-hip-6.4.4`, ROCm, drivers, Blender or defaults. Harness/analysis code under `experiments/`. Policy copies and outputs only in `out/handoff-0010/`; no workstation policy committed. No induced memory pressure. On any PROJECT stop signal: stop cooperatively, start nothing further, archive evidence, report `Stopped (safety)`.

## Completion Criteria
- About 25 minutes of rendering completed, or stopped earlier for a reported reason.
- Per-job table and drift/leak analysis reported.
- Error and kernel-log findings reported (none, or each with context).
- No owned processes remain.

## Reporting
Effective configuration. Per-job table. Totals (frames, jobs, worker launches, wall time). Drift/leak analysis. Errors and kernel findings. Image spot check. Conclusion on the stability of the 6.4.4 runtime in this setup, with the limits of a single 25-minute run.
