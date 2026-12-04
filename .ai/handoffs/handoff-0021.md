# Handoff 0021 — Controlled rerun: supervisor bookkeeping fix

## Tier
2 — measurement with existing code. Implementation and host tests are complete. Fix only ordinary integration defects that block or falsify the run.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault. Never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Repeat the report 0020 run unchanged except for the supervisor fix, to see whether the slowdown over time is gone (Human User request, 2026-12-04). Descriptive single run; do not merge.

## Context
**Report 0020** (fixed 5/5/5, 45,000 frames):
- FPS fell from 128.0 to 112.7 between 120 and 460 s.
- Supervisor CPU rose from 0.58 to 0.65 core-s/s (r = −0.98 with FPS), and CPU per frame from about 4.5 to 5.8 ms.
- Worker CPU fell with FPS (workers waiting). Disk, I/O wait and CPU clocks did not follow the decline.

**Chat AI's change on `fix/denoise-device`** (201 host tests):
- **Ledger:** the open frames are kept incrementally (a set plus a lazy min-heap). `pending_count` replaces `len(pending)` and the truth tests in the supervisor's hot paths. Claims still take the lowest open frames; a randomized test checks this against the old definition.
- **Collection:** `collect()` returns the frames it committed. `collect_owned()` no longer copies the whole done map twice per worker per poll.
- **Device-state counts:** per-GPU completed counts are incremental, instead of a scan of all done frames per snapshot.
- **Local estimate at 40,000 done frames:** the old code spent about 26 ms per poll in this bookkeeping with 15 workers. The new code's cost does not grow with done frames.
- **Loop timing:** work per supervisor loop iteration (excluding the poll sleep) goes to `loop-timing.jsonl` per second: iterations, mean and maximum in ms. The manifest's `supervisor_loop` gives the overall figures and each third of the run.

## Hardware Test Budget
**10 minutes of active hardware runs** (standing default; one run of about 6–7 minutes). At the limit, start nothing further.

## Tasks
1. Sync `fix/denoise-device` at the transferred commit, build a fresh venv, run the suite (expect 201). If the known flaky refusal test fails, rerun it once and report both.
2. **Run** exactly as in report 0020:
   - same policy copy and environment;
   - synthetic scene (SHA256 `201d0143…b925`), 640×360, 8 samples, frames **1–45000**;
   - `--gpu-worker-counts 0000:03:00.0=5,0000:04:00.0=5,0000:07:00.0=5`;
   - `--denoise on --denoise-device gpu --gpu-vram-reserve-mib 512`;
   - output on the same filesystem, in a fresh directory under `out/handoff-0021/`;
   - the committed `experiments/host_telemetry/sample.py` (with the corrected RSS field), started before ARP and stopped after.

   Stop if free disk space would fall below 50 GB. Delete nothing.
3. **Report the same 20 s bin table as report 0020,** plus three columns from `loop-timing.jsonl`: supervisor loop busy mean (ms), busy max (ms) and iterations per second.
4. **Comparison with report 0020, bin by bin** over the post-warm, pre-tail bins:
   - total FPS;
   - supervisor CPU (s/s) and CPU per validated frame (ms);
   - worker CPU;
   - supervisor RSS.

   Give the FPS change from the first to the last full post-warm bin for both runs, and the correlations of FPS with supervisor CPU and with time. Also give `supervisor_loop` thirds from the manifest. This is a single run against a single run: say so, and do not call it a benchmark.
5. **If FPS still declines,** say which signals follow it, including loop busy time.
6. **Plots and data:** commit an overview PNG comparing both runs (total FPS, supervisor CPU per frame, loop busy mean) and compact CSVs under `experiments/host_telemetry_0021/`. No raw logs.
7. **Diagnostics:** worker logs (HIP/OptiX/OIDN errors, `CANCELLED`); read-only kernel journal (amdgpu warnings including `svm_range_restore_work`, NVRM/Xid, I/O or filesystem errors); no owned processes remaining.

## Constraints
- No code, rule, threshold or reserve changes beyond fixes for defects that block or falsify the run, reported with evidence.
- No profiler attaching to the supervisor.
- No system, driver, ROCm, Blender, filesystem or kernel-parameter changes; no induced memory pressure.
- Policy copies stay local. Harness code goes under `experiments/`.

## Completion Criteria
- Suite passes.
- The run completed, or was stopped by a guard with the evidence.
- Bin table, comparison and plots reported and committed.
- No owned processes remain.

## Reporting
- Effective configuration.
- Per-run table.
- 20 s bin table with loop timing.
- Comparison with report 0020.
- `supervisor_loop` summary.
- Plot paths.
- Assessment: is the slowdown gone, reduced or unchanged, and what does the loop timing show?
- Checks not run.
