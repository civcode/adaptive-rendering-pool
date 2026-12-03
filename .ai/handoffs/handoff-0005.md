# Handoff 0005 — Phase C and MiB units: native validation and phase-b vs phase-c comparison

## Tier
2 — implementation and host tests are complete; what remains is building, running on the workstation, measuring, and correcting ordinary integration defects.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault; never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
1. Validate branch `fix/phase-c` natively (HIP 03/07, OptiX 04).
2. Confirm the AMD memory units on this workstation.
3. Compare `fix/phase-b` with `fix/phase-c` on the report 0004 workload.

Do not merge into `main` (Human User decision 2026-12-03).

## Context
`fix/phase-c` builds on `fix/phase-b` (report 0004 plus the MiB merge). Chat AI host-tested everything (164 tests pass). Nothing below has run on hardware yet:
- **Binary MiB everywhere** (merged before this branch). Per-device floors, worker thresholds, capacity readings and eligibility use MiB for AMD and NVIDIA. amd-smi's `--mem-usage` "MB" is read as MiB: the AMD SMI CLI source computes `bytes // 2**20`. AMD floors are about 25 MB stricter than in report 0004 (512 MiB instead of 512,000,000 B). A reserve below floor + 256 MiB is raised, not rejected.
- **Background safety journal** (`SafetyWatch` in `arp/render_pool_host.py`). `journalctl -k` runs in a background thread every 5 s and continues from the last `--show-cursor` cursor. Faults are latched. Temperature alarms are still checked synchronously on every loop.
- **Single-read PNG validation** (`png_verify` in `arp/render_pool.py`): one file read for hash, CRC check and decode.
- **Worker manifest written once** (`arp/render_worker.py`). `worker-manifest.json` is no longer rewritten after every frame; the record files stay authoritative.
- **Cached AMD listing** (`AmdListing` in `arp/render_scheduler.py`). `amd-smi list` runs once per session and per probing thread instead of every 1–2 s. It is re-listed when a reading names an unknown GPU index or a query fails. Free memory and per-process memory are still queried fresh every time.

## Tasks
1. Sync `fix/phase-c` at the transferred commit. Build and install it into a fresh venv; run the full suite there (expect 164). Install `fix/phase-b` at `e04f20d115f2136cb699759bbd9efc9852fe9973` into a second fresh venv from an extracted copy (for example `git archive` into `out/handoff-0005/`), not a second clone or worktree.
2. **AMD unit check (read-only, no rendering):** for HIP03 and HIP07, record `amd-smi metric --mem-usage --json` (total/used/free values and labels) and sysfs `mem_info_vram_total`/`mem_info_vram_used` bytes taken right after. Confirm that amd-smi values equal sysfs bytes // 2**20 (within 1 MiB for used/free, which can move between the two reads), or report what they are. Record the amd-smi version. Also capture one `amd-smi process --json` while a worker runs (from task 4) and report the `vram_mem` format (plain integer or `{value, unit}`, and the unit).
3. **Effective configuration:** from a dry run with the reviewed policy, report the effective floors per GPU in bytes. Expect 536,870,912 for all three, and an effective reserve of 1,073,741,824 bytes.
4. **Comparison:** `experiments/throughput/compare.py run` with variants `b` (phase-b) and `c` (phase-c), the report 0004 120-frame synthetic job and reviewed policy, and order `b,c,c,b,b,c`. Report per run and per variant (median and min/max): external wall FPS, render-phase FPS, launch-to-first-frame seconds, frames and peak workers per GPU, and the manifest's `mean_host_cpu_percent`. Apply the benchmark rule: a difference inside the spread is "no measurable difference". The variants differ only in Phase C and the MiB change. Phase C targets supervisor overhead, so a CPU or FPS change is plausible but not expected to be large.
5. **Safety monitor:** in one phase-c run, confirm `SAFETY_MONITOR_LIMIT` does not appear when the journal is readable. If journal access is restricted for your user, report that instead. Do not create kernel messages.
6. **Worker output:** in one phase-c session, confirm each worker's `worker-manifest.json` is written once at start (no `frames` list), the record files and manifest frames match, and frame validation passes for every frame.
7. Do not induce memory pressure, telemetry loss or capacity refusals.

## Constraints
May change: `arp/render_pool_host.py`, `arp/render_pool.py`, `arp/render_worker.py`, `arp/render_scheduler.py`, `arp/render_capacity.py`, `arp/gpu_preflight.py`, `experiments/throughput/`, their tests, and docs describing these items, to fix defects in the behaviour described above. If the AMD unit check contradicts the MiB reading, report it with the measured values and do not change the unit handling yourself (Tier escalation recommended). No changes to admission design, defaults or guard values. Work on `fix/phase-c`; no merges. Run outputs only in `out/handoff-0005/`. Commit sanitized results (for example `experiments/throughput/results-0005.json`) if useful.

## Hardware Test Budget
10 minutes of active hardware runs (PROJECT default). Task 2 needs no rendering. Priority if short: tasks 2 and 3, then 4, then 5–6 (which can use a comparison run).

## Completion Criteria
- Unit suite passes in the installed phase-c environment.
- AMD amd-smi vs sysfs units reported for both HIP GPUs, plus the `amd-smi process` VRAM format.
- Effective floors and reserve reported.
- The comparison ran (or as many alternating runs as the budget allowed) with results reported.
- Safety-monitor and worker-output checks reported.
- No owned processes remain.

## Reporting
amd-smi version and the unit check table. Effective configuration. Throughput and host CPU table with per-variant median/spread. Safety-monitor and worker-output results. Code changes made, if any. Checks not run. Recommendation on `fix/phase-c`.
