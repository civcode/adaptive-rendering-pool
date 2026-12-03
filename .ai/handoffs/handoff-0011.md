# Handoff 0011 — Functional test: marginal-gain worker admission

## Tier
2 — implementation and host tests are complete; what remains is running it natively, checking its decisions, and correcting ordinary integration defects.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault; never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Show natively that marginal-gain admission on `fix/denoise-device` works as designed:
- extra workers start as trials;
- verdicts (keep / retire / inconclusive) are made from live measurements;
- retired workers leave cleanly;
- the verdicts match what the GPUs actually deliver.

This is a functional test, not a stability or benchmark campaign (Human User direction 2026-12-03). Do not merge.

## Context
Reports 0009 and 0010 showed that with GPU denoising (dedicated HIP 6.4.4 runtime for HIP workers) CPU is no longer the limit. But jobs of 240 frames ended before workers could use up GPU or VRAM capacity: peak workers stayed at 2/2/1. The Human User asked for three times longer jobs for this test and lifted the 20% free-space limit (about 120 GB free is enough).

New since report 0010 (Chat AI, host-tested, 185 tests):
- **`arp/render_gain.py` (marginal gain).** An extra worker on a GPU that already has warm workers is a trial. Throughput is measured relative to the other GPUs; worker rates come from the intervals between worker-side finish times (`finished_monotonic` in each frame record). The gain's standard error comes from the job's own intervals. Keep if gain − 2·SE ≥ threshold, retire if gain + 2·SE < threshold; otherwise keep measuring up to 6 × window frames, then cap the GPU. No launches anywhere while a trial is open. Policy `arp.marginal_gain_percent` (default 10, 0 disables) and `arp.marginal_gain_window_frames` (default 8); CLI `--worker-marginal-gain-percent`. Verdicts are in the manifest under `worker_admission.marginal_gain` and as `marginal-gain` admission events.
- **Fix:** `SafetyWatch.close()` no longer raises `CancelledError` for a queued journal read cancelled at shutdown. This is the ARP-side cause of the report 0010 harness cleanup error.
- **Simulation check:** in the time-based simulation, a saturated GPU's second worker was retired (+0.4% ± 0.3%), and a scaling GPU's second and third workers were kept (+98% ± 1%, +50% ± 1%).

## Hardware Test Budget
**20 minutes of active hardware runs for this handoff.** This follows from the Human User's request for three-times longer jobs; the standing default stays 10 minutes. Priority order below. At the limit start nothing further.

## Tasks
Use the report 0009/0010 setup: reviewed policy copy with `hip_runtime_library_dir`, `--denoise on --denoise-device gpu`, all three GPUs, default admission settings, marginal gain at its default unless stated. Fresh output directories; no 20% free-space limit, but stop if free space would fall below 50 GB. Delete nothing.

1. Sync `fix/denoise-device` at the transferred commit; build a fresh venv; run the suite (expect 185).
2. **Run A (priority 1):** REF-EXTERIOR-0008 (`.ai/DATA.md`, verify SHA256), frames **1–3600**, 1280×720, 16 samples, marginal gain on (default 10%). The animation ends at frame 240, so later frames are static; that is fine for this test. Expect roughly 10 minutes at report 0010's rate.
3. **Runs B and C (priority 2):** the report 0009 synthetic scene, frames **1–3600**, 640×360, 8 samples. B with marginal gain on, C with `--worker-marginal-gain-percent 0` (off). This pair shows whether the decisions match reality on a light workload.
4. **Run D (priority 3, only if budget remains):** REF-EXTERIOR-0008 as in A but marginal gain off, as the reference for A's verdicts.
5. **Per run report:**
   - exit status and validated frames; external FPS and render-phase FPS; peak workers per GPU; mean host CPU; CPU-gate episodes;
   - from the manifest: every marginal-gain verdict (GPU, workers before, action, method, gain, noise, baseline/after frame counts and times, reason) and the final caps;
   - per-GPU frames and render-phase FPS (`throughput.devices`);
   - capacity refusals, telemetry gaps, unconfirmed releases;
   - worker exits with their reasons. Retired workers should exit 0 or with a cooperative status and reason `resource release`, with their frames requeued and no failures.
6. **Check the decisions:**
   - Do verdict timings line up with spawn/exit events?
   - Was no other worker launched while a trial was open?
   - Did every trial use the relative method (all three GPUs active)?
   - Are noise values plausible (small relative to the gains)?
   - Compare per-GPU throughput between B and C (and A and D if run). Where B (or A) retired or capped a GPU, did C (or D) with more workers on that GPU deliver no meaningful extra per-GPU throughput? Where B kept a worker, did it pay off? Treat each run as a single descriptive run, not a benchmark.
7. **Diagnostics:** worker logs for HIP/OIDN errors, `CANCELLED`; kernel journal (read-only) for stop signals and amdgpu warnings; `worker_runtime` sanity (HIP workers on the 6.4.4 files, NVIDIA workers unchanged); confirm no `CancelledError` at supervisor shutdown.

## Constraints
May change `arp/render_gain.py`, `arp/render_pool_host.py`, `arp/render_elastic.py`, `arp/arp_cli.py`, their tests and the marginal-gain docs, to fix defects in the behaviour described above. Do not change the decision method, defaults or thresholds; if the method looks wrong on real data, report it with the evidence (Tier escalation recommended). No system, driver, ROCm, Blender or `/opt/arp-hip-6.4.4` changes; no induced memory pressure. Outputs and policy copies in `out/handoff-0011/`; no workstation policy committed. Harness code, if any, under `experiments/`.

## Completion Criteria
- Unit suite passes in the installed environment.
- Run A completed and reported with all verdicts; runs B and C completed, or omitted for budget with the reason.
- Decision check (task 6) reported.
- No owned processes remain.

## Reporting
Effective configuration. Per-run table. Verdict table per run. Per-GPU throughput comparison (B vs C, A vs D if run). Assessment: does marginal gain behave as designed on real hardware, and are its decisions supported by the comparison runs? Code changes made, if any. Checks not run.
