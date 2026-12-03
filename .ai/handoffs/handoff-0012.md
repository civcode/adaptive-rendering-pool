# Handoff 0012 — Functional test: GPU utilization admission and single VRAM reserve

## Tier
2 — implementation and host tests are complete. What remains is to run it natively, check its decisions and correct ordinary integration defects.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault. Never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Show natively on `fix/denoise-device` that:
- the new per-GPU utilization gate adds workers only while a GPU's filtered utilization is ≤ 90%;
- the gate stops scaling on its own below the ceiling of 6;
- NVIDIA utilization is read through NVML;
- VRAM admission uses one reserve of 512 MiB.

This is a functional test, not a stability or benchmark campaign. Do not merge.

## Context
Report 0011 showed that FPS-based marginal gain was too noisy at this job length. It also included a run with the rule off and a ceiling of 6. That run filled both AMD GPUs to 6 workers without extra throughput, while NVIDIA stayed at 3 only because of a hidden 1.1 × VRAM margin. The Human User then decided (2026-12-03):

- **GPU utilization gate (`arp/render_gpu_gate.py`).** Another worker may start on a GPU that already has workers only while the mean of its whole-GPU busy readings is ≤ 90% (`arp.gpu_admission_threshold_percent`, default 90; CLI `--worker-admission-gpu-threshold-percent`).
  - **Window:** 10 s (`arp.gpu_admission_window_seconds`). Only readings since that GPU's last worker change (spawn, warm, drain, interrupt, exit) count, so each step waits at least one full window.
  - **Sources, every 0.5 s:** AMD from sysfs `gpu_busy_percent`; NVIDIA through NVML (`arp/render_nvml.py`, ctypes, read-only). `nvidia-smi` from the device probe is used only if NVML cannot be loaded (`NVML_UNAVAILABLE`).
  - **Fail closed:** missing, stale or invalid readings block extra workers on that GPU. The first worker on a GPU is never gated. Utilization never stops or retires workers.
  - **Evidence:** every reading goes to `gpu-samples.jsonl`. Each spawn event carries the gate observation. The manifest has `worker_admission.gpu_admission`.
- **One VRAM reserve.** Each GPU has one reserve: the job reserve (default and minimum 512 MiB) or the device's larger `min_free_mib`.
  - Launch needs the measured worker peak plus the reserve. The 1.1 × margin is removed.
  - Below the reserve, one worker retires at a frame boundary. Below half the reserve, workers are interrupted.
  - The automatic floor + 256 MiB raise (`VRAM_RESERVE_RAISED`) is gone.
- **Marginal-gain admission is removed.**
- **Host tests:** 192 pass. Gate behaviour was validated in simulation: a GPU at 100% with one worker stays at 1; a GPU at 40% per worker grows to 3. NVML was tested only against a fake library, because Chat AI has no NVIDIA driver.

## Hardware Test Budget
**15 minutes of active hardware runs** (Human User request for 3,600-frame jobs; one run takes about 4.5 minutes at report 0011 rates). The standing default stays 10 minutes. Follow the priority order below. At the limit, start nothing further.

## Tasks
Use the report 0011 setup:
- reviewed policy copy with `hip_runtime_library_dir`;
- `--denoise on --denoise-device gpu`, all three GPUs;
- REF-EXTERIOR-0008 (`.ai/DATA.md`; verify SHA256), frames 1–3600, 1280×720, 16 samples;
- **`--max-workers-per-gpu 6` and `--gpu-vram-reserve-mib 512`**, everything else at defaults (gate on, 90%, 10 s).

Fresh output directories under `out/handoff-0012/`. Stop if free disk space would fall below 50 GB. Delete nothing. No run with the gate off.

1. Sync `fix/denoise-device` at the transferred commit, build a fresh venv and run the suite (expect 192). Report whether `libnvidia-ml.so.1` is present (read-only check).
2. **Run 1 (priority 1)** as above.
3. **Run 2 (priority 2, if budget remains):** an identical repeat, to see whether the worker counts the gate settles on are consistent.
4. **During each run** (read-only, a few times): `nvidia-smi --query-gpu=pci.bus_id,utilization.gpu --format=csv` and AMD `gpu_busy_percent`, to compare with the readings ARP logs.
5. **Per run report:**
   - exit status and validated frames; external and render-phase FPS;
   - peak workers per GPU; mean host CPU; CPU-gate episodes;
   - per-GPU frames and render-phase FPS (`throughput.devices`);
   - capacity refusals, telemetry gaps, unconfirmed releases;
   - worker exits with their reasons;
   - minimum sampled free VRAM per GPU.
6. **Gate evidence:**
   - `gpu_admission` from the manifest: `nvidia_source` must be `nvml` with a 0.5 s interval; also report blocked episodes per GPU.
   - For every spawn of a 2nd or later worker on a GPU: the gate observation (average, samples, settled seconds, reason).
   - From `gpu-samples.jsonl`: mean utilization per GPU **per worker count**, using only readings after that count's warm event.
   - Did each GPU stop where its filtered utilization first exceeded 90%? Or did something else stop it (ceiling, VRAM, CPU, job tail)? Name the limit.
   - Any extra worker started at > 90%, or before a full window since that GPU's last change, is a defect.
7. **VRAM evidence:**
   - effective reserve per GPU from the manifest;
   - per-device `min_free_mib` from the policy copy;
   - `final_required_worker_bytes`;
   - confirm no `VRAM_RESERVE_RAISED`;
   - whether NVIDIA got a 4th worker. If not, give the limit that stopped it, with the free VRAM numbers.
8. **Comparison (descriptive, single runs):** per-GPU render-phase FPS against report 0011's ceiling-3 and ceiling-6 runs (for example 3D: 4.12/5.63/3.87; 6D: 4.07/5.57/3.81).
9. **Diagnostics:**
   - worker logs for HIP/OIDN errors and `CANCELLED`;
   - kernel journal (read-only) for stop signals and amdgpu warnings, including `svm_range_restore_work`;
   - `worker_runtime` sanity (HIP workers on the 6.4.4 files, NVIDIA unchanged);
   - no `CancelledError` at shutdown.

## Constraints
May change `arp/render_gpu_gate.py`, `arp/render_nvml.py`, `arp/render_pool_host.py`, `arp/render_elastic.py`, `arp/arp_cli.py`, their tests and the related docs, to fix defects in the behaviour described above. Do not change the gate method, threshold, window or the reserve rules. If the method looks wrong on real data (for example, AMD reporting > 90% while extra workers would still add throughput), report it with the evidence (Tier escalation recommended).

No system, driver, ROCm, Blender or `/opt/arp-hip-6.4.4` changes, and no induced memory pressure. Outputs and policy copies go in `out/handoff-0012/`; no workstation policy is committed. Harness code, if any, goes under `experiments/`.

## Completion Criteria
- Unit suite passes in the installed environment.
- Run 1 completed and reported with gate and VRAM evidence. Run 2 completed, or omitted for budget with the reason.
- No owned processes remain.

## Reporting
- Effective configuration.
- Per-run table.
- Spawn/gate table.
- Utilization per GPU and worker count.
- The limit that stopped each GPU.
- VRAM evidence.
- Per-GPU comparison with report 0011.
- Assessment: does the gate behave as designed on real hardware, and are its stopping points plausible?
- Code changes made, if any.
- Checks not run.
