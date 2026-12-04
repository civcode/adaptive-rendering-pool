# Handoff 0019 — Validate synchronized admission rounds

## Tier
2 — implementation and host tests are complete. What remains is running it natively, checking its decisions and correcting ordinary integration defects.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault. Never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Show natively on `fix/denoise-device` that synchronized admission rounds measure identical GPUs under identical conditions, pick sensible worker counts on both scenes, and stop growth when the pool's total throughput no longer follows (Human User request, 2026-12-04). Descriptive; do not merge.

## Context
- **Report 0018 (combined rule):** HIP03 ended with 6 workers and HIP07 with 8 on the small scene, although the cards are identical.
- **Chat AI's analysis:** both disputed retirements (HIP03 6 → 7, FPS +8.1%; OptiX04 5 → 6, FPS +4.2%) had another GPU's worker start inside their after-window. A starting worker loads its scene and takes host CPU; on the light scene the host is the shared limit, so it depressed the others' utilization and power.
- **Light scenes:** late steps add 4–8% frames, but utilization and power move by less than their noise, while the frame rate is precise (about 900 frames per 20 s window).

New on `fix/denoise-device` (Chat AI, 199 host tests):
- **Round admission (`arp/render_power_gate.py`, `RoundAdmission`):**
  - **Before:** once no worker has changed on any GPU for 25 s, the last 20 s are every GPU's before-window.
  - **Start:** every GPU still growing (warm workers, below its ceiling, VRAM and RAM permitting, not capped) starts one worker. A GPU that cannot start within 20 s sits the round out.
  - **After:** a shared 20 s window from 5 s after the last new worker's first frame.
  - **Per GPU:** three signals — frame rate, median power and mean utilization. The last counts only while the before-window is below 90%. Each signal's uncertainty comes from five 4 s sub-windows. The one with the smallest uncertainty relative to its threshold (4%, or 2 points for utilization) decides: keep, or retire and cap.
  - **Total check:** if the pool's total FPS rose by less than half of the kept GPUs' own gains, the round's workers are retired and growth stops.
  - **Voiding:** any other worker change during a round voids it.
  - **Evidence:** events `round-open` and `round-verdict`; the manifest has `worker_admission.round_admission` with `rounds`, `verdicts` (all signals with before, after, rise and sigma) and `caps`.
- **Unchanged:** the first worker per GPU is ungated; per-GPU parallel starts with learned host RAM; default ceiling 8; utilization and power logged every 0.5 s.
- **Known flaky test:** `test_readmission_requires_release_confirmation_and_increased_headroom` is timing-sensitive and occasionally fails under load. It fails in the same way on the previous commit; it is unrelated to this change.

## Hardware Test Budget
**12 minutes of active hardware runs** (two runs of about 5 minutes plus start-up). The standing default is 10 minutes. At the limit, start nothing further.

## Tasks
Common settings for both runs:
- Report 0018 environment, on `fix/denoise-device` at the transferred commit.
- Policy copy without `max_workers_per_gpu` (default 8).
- All three GPUs, `--gpu-vram-reserve-mib 512`, defaults otherwise.
- `--denoise on --denoise-device gpu`.
- Fresh output directories under `out/handoff-0019/`. Stop if free disk space would fall below 50 GB. Delete nothing.

1. Run the suite in the installed environment (expect 199). If the known flaky test fails, rerun it once and report both results.
2. **Run L:** REF-EXTERIOR-0008 (verify SHA256), 1280×720, 16 samples, frames **1–3600**.
3. **Run S:** the synthetic scene (SHA256 `201d0143…b925`), 640×360, 8 samples, frames **1–40000**.
   - If the CPU gate, VRAM, RAM or the job tail limits a round, report which, when and where. Do not change limits.
4. **Per run report:**
   - exit status, validated frames, external and render-phase FPS;
   - mean host CPU and CPU-gate episodes; capacity refusals;
   - worker exits with reasons;
   - absolute spawn and warm times for every worker.
5. **Round table, one row per round:**
   - open time; candidates; which GPUs started and when;
   - time from open to verdict;
   - per GPU: before and after FPS, power and utilization, each with its sigma; the deciding signal; rise; action;
   - total FPS before and after, and the total-check outcome;
   - voided rounds with their reason.
6. **Plausibility:**
   - Do HIP03 and HIP07 end with the same count? If not, show the round where they diverged and its signals.
   - List every verdict that disagrees with that GPU's measured FPS change.
   - Compare with reports 0017 and 0018 (L 3/3/4 at 13.55 and 13.69 fps; S 6/6/4 and 6/5/8 at 99.3 and 108.7 fps — note the different S lengths).
7. **Final layout and steady state:**
   - when each GPU reached its final count, and what stopped it (rule, total check, ceiling, CPU gate, VRAM, RAM, job tail);
   - per-GPU and total steady-state FPS from then until the job tail (report 0013 method).
8. **RAM:** learned `worker_peak_rss_bytes`, `HOST_RAM_WAIT` notes, minimum sampled host available RAM.
9. **Plots:** per run, power, utilization and per-GPU FPS over time, with round windows shaded and verdicts marked with their deciding signal. Commit them under `experiments/admission_rounds/` with compact CSVs: samples, plus per-GPU completions binned per second. No raw logs.
10. **Diagnostics:** worker logs (HIP/OptiX/OIDN errors, `CANCELLED`); read-only kernel journal (amdgpu warnings including `svm_range_restore_work`, NVRM/Xid); `worker_runtime` sanity; no `CancelledError`; no owned processes remaining.

## Constraints
- May change `arp/render_power_gate.py`, `arp/render_elastic.py`, `arp/render_pool_host.py`, `arp/arp_cli.py`, their tests and docs to fix defects in the behaviour described above.
- Do not change the method or the defaults (4%, 2 points, 90%, 20 s, 5 s, five sub-windows, 20 s start timeout, total fraction 0.5, ceiling 8), the RAM rule or the reserve. If the method looks wrong on real data, report it with the evidence (Tier escalation recommended).
- No system, driver, ROCm, Blender or `/opt/arp-hip-6.4.4` changes; no induced memory pressure. Policy copies stay local.

## Completion Criteria
- Suite passes, apart from at most the known flaky test with one rerun reported.
- Both runs completed and reported, or stopped by a guard with the evidence.
- Plots and compact CSVs committed.
- No owned processes remain.

## Reporting
- Effective configuration.
- Per-run table.
- Spawn/warm table.
- Round table.
- Disagreement list.
- Stopping reason per GPU.
- Final layout and steady state.
- RAM evidence.
- Plot paths.
- Assessment: do rounds give identical GPUs identical counts and sensible totals on both scenes, and how long does growth take?
- Code changes, if any.
- Checks not run.
