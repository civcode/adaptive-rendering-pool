# Handoff 0018 — Validate combined utilization/power admission with ceiling 8

## Tier
2 — implementation and host tests are complete. What remains is running it natively, checking its decisions and correcting ordinary integration defects.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault. Never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Show natively on `fix/denoise-device` how the combined admission rule behaves on both scenes, with the new default ceiling of 8 workers per GPU (Human User request, 2026-12-04). The small-scene job must be long enough to see where ARP stops scaling. Descriptive; do not merge.

## Context
- **Report 0017 (power-only rule):** on the small scene, HIP07's 5th worker was retired at +3.24% power, although its FPS rose +7.4%; HIP07 then ran at 32.5 fps against about 48 fps on the other GPUs.
- **Why:** Chat AI's analysis of the committed CSVs found the uncertainty of a 20 s power rise is about ±5–8.5% for AMD on the small scene. Utilization there stayed at 35–85% even with 6 workers, while every step still added frames.
- **Large scene:** utilization reaches 94–100% at 2–3 workers.

New on `fix/denoise-device` (Chat AI, 206 host tests):
- **Combined rule in `arp/render_power_gate.py`**, per GPU, with the same 20 s windows and 5 s settle:
  - **Before-window utilization below 90%** (`arp.power_admission_utilization_percent`): the new worker stays unless neither utilization rose by 2 points (`arp.power_admission_min_utilization_rise_points`) nor median power by 4%.
  - **At or above 90%:** power decides alone (+4%).
  - **Retire:** the worker leaves cooperatively and the GPU is capped.
  - **Evidence:** verdicts carry `basis` (`utilization`/`power`), `before_util` and `after_util`.
- **Default `max_workers_per_gpu` is now 8** (was 3).
- **Unchanged:** per-GPU parallel starts with learned host RAM; utilization and power sampled every 0.5 s into `gpu-samples.jsonl`.
- **Replay of report 0017:** the large-scene decisions are unchanged (3/3/4), and every small-scene step is kept.

## Hardware Test Budget
**12 minutes of active hardware runs** (two runs of about 5 minutes plus start-up). The standing default is 10 minutes. At the limit, start nothing further.

## Tasks
Common settings for both runs:
- Report 0017 environment, on `fix/denoise-device` at the transferred commit.
- Reviewed policy copy: remove `max_workers_per_gpu` if present, so the new default of 8 applies, or set it to 8. State which.
- All three GPUs, `--gpu-vram-reserve-mib 512`, admission at defaults.
- `--denoise on --denoise-device gpu`.
- Fresh output directories under `out/handoff-0018/`. Stop if free disk space would fall below 50 GB. Delete nothing.

1. Run the suite in the installed environment (expect 206).
2. **Run L:** REF-EXTERIOR-0008 (verify SHA256), 1280×720, 16 samples, frames **1–3600**.
3. **Run S:** the synthetic scene (SHA256 `201d0143…b925`), 640×360, 8 samples, frames **1–40000**.
   - **Sizing estimate:** from report 0017, about 27 s per step, so 8 workers per GPU by roughly 200 s, plus at least 60 s at the final count.
   - **If S stops scaling earlier,** the job simply ends sooner.
   - **If the CPU gate (80%), VRAM, RAM or the job tail limits S,** report which, when and on which GPU. Do not change limits.
4. **Per run report:**
   - exit status, validated frames, external and render-phase FPS;
   - mean host CPU and CPU-gate episodes (with the times they blocked); capacity refusals;
   - worker exits with reasons;
   - absolute spawn and warm times for every worker.
5. **Verdict table:** every `power-step` event, giving:
   - GPU and workers before;
   - basis, before and after utilization, before and after power, rise and action;
   - the GPU's FPS in the before-window and the after-window (from `completions.jsonl`), with Δ FPS %.

   Then give the final caps, the peak and final workers per GPU, and what stopped each GPU (rule, ceiling, CPU gate, VRAM, RAM, job tail).
6. **Plausibility:**
   - Does each keep or retire match the measured FPS change?
   - List every step where they disagree.
   - Compare L with report 0017 (3/3/4, 13.55 fps).
   - Compare S with report 0017 (6/6/4, 99.3 fps over 20,000 frames). The job lengths differ, so state that.
7. **Final layout and steady state:** when each GPU reached its final count, and per-GPU steady-state FPS from then until the job tail (report 0013 method). Report HIP03 and HIP07 side by side.
8. **RAM:** learned `worker_peak_rss_bytes`, `HOST_RAM_WAIT` notes, minimum sampled host available RAM.
9. **Plots:** extend `experiments/power_admission/plot.py`, with power and utilization panels and verdicts marked with their basis. Commit the PNGs and compact CSVs under `experiments/power_admission_0018/`. No raw logs.
10. **Diagnostics:** worker logs (HIP/OptiX/OIDN errors, `CANCELLED`); read-only kernel journal (amdgpu warnings including `svm_range_restore_work`, NVRM/Xid); `worker_runtime` sanity; no `CancelledError`; no owned processes remaining.

## Constraints
- May change `arp/render_power_gate.py`, `arp/render_elastic.py`, `arp/render_pool_host.py`, `arp/arp_cli.py`, their tests and docs to fix defects in the behaviour described above.
- Do not change the method, the defaults (90%, 2 points, 4%, 20 s, 5 s, ceiling 8), the RAM rule or the reserve. If the method looks wrong on real data, report it with the evidence (Tier escalation recommended).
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
- Stopping reason per GPU.
- Final layout and steady state.
- RAM evidence.
- Plot paths.
- Assessment of whether the combined rule picks sensible worker counts on both scenes.
- Code changes, if any.
- Checks not run.
