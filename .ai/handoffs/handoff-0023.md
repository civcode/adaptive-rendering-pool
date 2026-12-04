# Handoff 0023 — Parallel starts for exact layouts and CPU headroom

## Tier
2 — implementation and host tests are complete. What remains is measuring it natively, checking its decisions and correcting ordinary integration defects.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault. Never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Show natively on `fix/denoise-device` that (Human User request, 2026-12-04):
1. Fixed-count jobs now start their workers in parallel across GPUs.
2. The new CPU headroom check keeps elastic growth below the CPU gate on the light scene, using CPU utilization only.

Descriptive; do not merge.

## Context
**Report 0022:**
- Fixed 5/5/5 (run F) took about 100 s until the full layout was warm, starting one worker at a time across all GPUs, then rendered at a steady 177 fps.
- With fast frame hand-out, host CPU on the light scene reached about 74% (workers 21.9 cores, supervisor 1.1). Round admission (run S) still opened a 5th round at that load. The rule then retired those workers.

New on `fix/denoise-device` (Chat AI, 211 host tests):
- **Exact layouts start in parallel across GPUs.** Each GPU still starts one worker at a time, the learned-RSS host RAM rule still applies (one start until a warmed worker's RSS is known), and slots render only once the whole layout is warm.
- **CPU headroom, elastic jobs only.** A launch needs the projected host CPU to stay below the CPU gate threshold (80%).
  - The projection starts from the latest host CPU sample, or the 3 s gate average if higher.
  - It then adds, for the new worker and every worker still starting, the largest mean CPU of any warm worker over the last about 6 s. Everything is measured from `/proc` like the existing gate.
  - A round opens only if the projection for all of its candidates fits; otherwise it waits (`CPU_ROUND_DEFERRED`).
  - The manifest's `worker_admission.cpu_admission` adds `headroom_blocked_decisions`, `round_deferrals` and `last_worker_cpu_cores`; spawn events carry `cpu_projected_percent` and `worker_cpu_cores`.
  - CPU temperature is not used (Human User decision).

## Hardware Test Budget
**15 minutes of active hardware runs** (three runs of about 4–5 minutes). The standing default is 10 minutes. Follow the priority order; at the limit, start nothing further.

## Tasks
Common settings:
- Report 0022 environment and policy copy, on `fix/denoise-device` at the transferred commit. Defaults: poll 0.02 s, 10 s windows, ceiling 8, CPU gate 80%.
- `--denoise on --denoise-device gpu --gpu-vram-reserve-mib 512`.
- Fresh output directories under `out/handoff-0023/`. Stop if free disk space would fall below 50 GB. Delete nothing.

1. Run the suite in the installed environment (expect 211; if the known flaky refusal test fails, rerun it once and report both).
2. **Run F (priority 1): fixed layout.** Report 0022 F setup: synthetic scene, frames **1–45000**, `--gpu-worker-counts 0000:03:00.0=5,0000:04:00.0=5,0000:07:00.0=5`, the committed host sampler. Report:
   - spawn and warm times of all 15 workers;
   - time until `full-layout-warmed` (report 0022: about 100 s);
   - whether starts on different GPUs overlapped, and any `HOST_RAM_WAIT`;
   - steady FPS, host CPU and Tctl compared with report 0022 F. Single runs are descriptive.
3. **Run S (priority 2): round admission, small scene.** Synthetic, frames **1–40000**, all GPUs, admission defaults. Report:
   - the round table as in report 0022;
   - per round: host CPU before opening, `last_worker_cpu_cores` and the projected percentage;
   - every `CPU_ROUND_DEFERRED` note and headroom-blocked decision;
   - final layout, and what stopped each GPU (rule, CPU headroom, ceiling, VRAM, RAM, tail);
   - FPS, mean host CPU, CPU PSI and Tctl, compared with report 0022 S (5/5/5, 154.3 fps).
4. **Run L (priority 3): round admission, large scene.** REF-EXTERIOR-0008 (verify SHA256), 1280×720, 16 samples, frames **1–3600**. Report the round table, stopping reasons and CPU figures, compared with report 0022 L (3/2/3, 14.16 fps). The CPU check should not limit this scene; say whether it did.
5. **For each run:**
   - the `cpu_admission` manifest section;
   - the sampled host CPU percentage over time, plotted with the 80% line;
   - verification that no launch happened while the projection was at or above 80%.
6. **Plots and data:** commit plots and compact CSVs under `experiments/parallel_exact_cpu/`. No raw logs.
7. **Diagnostics:** worker logs (HIP/OptiX/OIDN errors, `CANCELLED`, `INVALID_FRAME`); read-only kernel journal (amdgpu warnings including `svm_range_restore_work`, NVRM/Xid, I/O, thermal); no executor errors; no owned processes remaining.

## Constraints
- May change `arp/render_pool_host.py`, `arp/render_elastic.py`, `arp/render_power_gate.py`, `arp/arp_cli.py`, their tests and docs to fix defects in the behaviour described above.
- Do not change the admission method or defaults, the CPU gate threshold, the RAM rule or the reserve. If the method looks wrong on real data, report it with the evidence (Tier escalation recommended).
- No system, driver, ROCm, Blender, filesystem or kernel-parameter changes; no profiler attaching to the supervisor; no induced memory pressure. Policy copies stay local.

## Completion Criteria
- Suite passes.
- Run F completed. Runs S and L completed, or omitted for budget with the reason.
- Plots and compact CSVs committed.
- No owned processes remain.

## Reporting
- Effective configuration.
- Per-run table.
- Run F start timeline.
- S and L round tables with CPU projections.
- Stopping reasons.
- CPU and thermal comparison with report 0022.
- Plot paths.
- Assessment: do exact layouts start in parallel, and does the CPU headroom check keep growth below the gate without costing throughput?
- Code changes, if any.
- Checks not run.
