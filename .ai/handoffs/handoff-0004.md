# Handoff 0004 — Phase B + throughput metrics: native validation and main-vs-branch FPS comparison

## Tier
2 — implementation, host tests and the comparison harness are complete; what remains is building, running on the workstation, measuring, and correcting ordinary integration defects.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault; never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
1. Validate branch `fix/phase-b` natively (HIP 03/07, OptiX 04).
2. Measure rendering FPS of `main` against `fix/phase-b` on the same workload, and report the throughput metrics.
3. Report whether `fix/phase-b` is ready. Do not merge into `main` (Human User decision 2026-12-03: work stays on fix/ branches).

## Context
`fix/phase-b` starts from `fix/phase-a` (validated in report 0003) and adds, host-tested by Chat AI (159 tests pass; the drop from 170 is 17 removed tests of deleted dead code, plus new tests):
- **Throughput section** in `manifest.json` (`throughput_summary` in `arp/render_pool_host.py`): `wall_seconds`/`fps_wall` (supervisor start to manifest), `startup_seconds`, `finalize_seconds`, `render_phase_seconds`/`fps_render_phase`, `fps_after_first_frame`, `launch_to_first_frame_seconds`, per-GPU and per-backend frames and rates. Validated frames only.
- **Dead code removed:** `AdaptiveBudget`, `capacity_floor`, `thread_budget`, `split_batches`, `plan_assignments`, `read_manifest`, `completed_frames`, `pending_frames`, `verify_manifest`, `merge_manifests`, `measure_devices`. *Unverified natively:* `arp/render_worker.py` is now pooled-GPU only. CPU/CUDA devices, one-shot `--frames`, resume, `--nice`, `--idle-timeout` and `--approve-dedicated` are gone, and every supervisor-supplied argument is required. The supervisor's command line is unchanged.
- **FEEDBACK/telemetry** no longer print the constant `next_threads` grant.
- **Second stop signal:** the first SIGINT/SIGTERM to the supervisor drains at frame boundaries; a second interrupts owned workers at once (`URGENT_STOP`), never SIGKILL. *Unverified natively.*
- Worker status is read once per supervisor loop; completions are appended only when new frames arrive.
- `min_free_mib` units (AMD MB, NVIDIA MiB) documented in README, discovery note and code.
- Harness `experiments/throughput/compare.py`: runs installed `arp` variants sequentially in a given order, times each from just before process creation to exit, never force-kills, and measures both variants from their own manifest + `completions.jsonl` (main's manifest has no `throughput` section). Tested on synthetic run directories.

Report 0003 reference: 120 synthetic frames, 640×360, 8 samples, all three GPUs, 31.11 s, about 3.86 FPS (single descriptive run).

## Tasks
1. Sync `fix/phase-b` at the transferred commit. Build and install the branch into a fresh venv. Install `main` at commit `edaa22621500d8808c599282ec0a9b8a59a6eb72` into a second fresh venv from an extracted copy (for example `git archive` into `out/handoff-0004/src-main/`), not from a second clone or worktree. Run the branch's full unit suite in its venv (expect 159).
2. **Consumer check (read-only):** search the sibling showcase checkout for imports or uses of the removed names above and of the removed worker options. Report any hit; do not edit the showcase.
3. **Workload:** reuse the report 0003 synthetic normal-run scene and settings (120 frames, 640×360, 8 samples, output_fps 30) from `out/handoff-0003/` if frozen there; otherwise regenerate it once into `out/shared/` and add it to `.ai/DATA.md`. Record its SHA256. One job JSON and one reviewed policy copy for both variants. The policy has no `gpu_vram_reserve_bytes`, so each variant applies its shipped default (main 512 MiB, branch 1024 MiB); record the effective reserve per run from the manifest.
4. **Comparison:** run `compare.py run` with order `main,branch,branch,main,main,branch` (three per variant, alternating, fresh output each) within the budget; then `compare.py analyze`. Report per run: external wall FPS, render-phase FPS, FPS after first frame, launch-to-first-frame seconds, frames per GPU, peak workers per GPU, effective reserve, exit status. Report per variant: median and min/max. Apply PROJECT's benchmark rule: a difference inside the spread is "no measurable difference". The two variants differ in default reserve, admission fixes and dead-code removal, so describe any difference as an as-shipped comparison, not a cause.
5. **Branch manifest check:** for the branch runs, compare the manifest's `throughput` section with the harness figures (frame counts must match exactly; `fps_wall` should be a little higher than the external wall FPS because interpreter start-up is outside it). Report both.
6. **Interrupt on OptiX (open from report 0003):** repeat the report 0003 interrupt procedure (copied scene with long frames, `cooperative_stop_grace_seconds` 1, SIGINT to the supervisor mid-frame) but restrict the job to the OptiX device (`--gpu-worker-limits 0000:04:00.0=1`). Record the worker's exit code, final status and `WORKER_INTERRUPTED`.
7. **Second signal:** on a long-frame job across the GPUs, with the normal 150 s grace, send SIGINT to the supervisor twice a few seconds apart while workers are mid-frame. Expect `URGENT_STOP` in the log, workers interrupted within seconds rather than after the grace, status `interrupted`, no abnormal-exit stop, and nothing left running.
8. Do not induce memory pressure, telemetry loss or capacity refusals.

## Constraints
May change: `arp/render_worker.py`, `arp/render_pool_host.py`, `experiments/throughput/`, their tests, and docs describing these items, to fix defects in the behaviour described above. No changes to admission design, defaults or guard values; report anything else as Tier escalation recommended. Work on `fix/phase-b`; do not merge into `main` or `fix/phase-a`. Run outputs only in `out/handoff-0004/` (and `out/shared/` for a reused scene). Commit sanitized comparison results (for example `experiments/throughput/results-0004.json` without private paths) if useful.

## Hardware Test Budget
10 minutes of active hardware runs (PROJECT default). Priority order if time runs short: comparison (task 4), OptiX interrupt (6), second signal (7). Report any check not run.

## Completion Criteria
- Unit suite passes in the installed branch environment.
- The comparison ran, or as many alternating runs as the budget allowed, with per-run and per-variant results reported.
- Branch manifests contain a `throughput` section consistent with the harness figures.
- The OptiX interrupt and the second-signal stop were observed natively (or reported as not run because of budget).
- No owned processes remain.

## Reporting
Effective configuration of both variants (as printed at start-up). Throughput table and per-variant median/spread. Manifest-versus-harness check. OptiX interrupt result. Second-signal result. Consumer check result. Code changes made, if any. Checks not run. Recommendation on `fix/phase-b`.
