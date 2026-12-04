# Handoff 0024 — Job profiles and 20 s admission windows

## Tier
2 — implementation and host tests are complete. What remains is measuring it natively, checking its decisions and correcting ordinary integration defects.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault. Never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Show natively on `fix/denoise-device` (Human User decisions, 2026-12-04):
1. The first native rounds with the default window back at **20 s**: are verdicts less marginal than with 10 s (report 0023)?
2. **Job profiles** work end to end:
   - a complete run writes a profile;
   - the next run of the same job, and of an edited `_v002` copy, finds the profile, passes the preflight and starts the stored layout directly;
   - GPUs with a converged count run no rounds, and GPUs with only a lower bound keep growing;
   - the drift check and the new record are sensible.

Descriptive; do not merge.

## Context
Concept, decisions and implementation notes: `docs/proposals/job_profiles.md`. User docs: `docs/elastic_gpu_workers.md` (Job profiles).

**Since report 0023 (Chat AI, 238 host tests):**
- **CPU guard fixes:**
  - GPUs already capped by the round rule no longer count in a round's CPU projection. In 0023 S this blocked 03's 6th worker: 88% projected instead of about 77%.
  - Worker CPU demand counts only readings after a worker's first committed frame, so scene loading no longer counts as demand (0023 L estimated 6.7 cores instead of about 1.25).
- **Admission window:** default `power_admission_window_seconds` is 20.
- **Job key:** the scene folder plus the file name with one trailing `_vN`, `-vN` or `.vN` removed, or `--profile-key`. The match key covers render settings, threads, the Blender build and the GPUs. Store: `--profile-store`, default `~/.local/state/arp/profiles`.
- **Preflight (10 s, before any worker starts):**
  - VRAM per GPU: workers × recorded peak + reserve.
  - RAM: floor + workers × peak RSS.
  - CPU: current + workers × steady CPU per worker < 80%.
  - Storage: frames × bytes per frame + 50 GiB.

  A VRAM, RAM or CPU shortfall shrinks the starting layout; a storage shortfall stops the job before launch.
- **Seeded run:**
  - The stored layout starts at once, one start at a time per GPU, all GPUs together, without rounds.
  - Converged GPUs (`rule`, or `ceiling` at an unchanged ceiling) are capped at their count.
  - Lower-bound GPUs (`limited`, `user`) keep running rounds up to the ceiling (8).
- **Record:** written after every complete run. It holds the layout when the last frame was handed out, the state per GPU, and steady fps per GPU over up to 60 s after the last worker change. A GPU whose fps per worker changed by more than 25% against the profile used is marked `limited`.
- **Where to look:** manifest `job_profile`; events `PROFILE_MATCH`, `PROFILE_PREFLIGHT`, `PROFILE_SEEDED`, `PROFILE_WRITTEN`; `worker_admission.profile_tail`, `seed`, `pressure_gpus`, `cpu_admission.steady_worker_cpu_cores`.

## Hardware Test Budget
**15 minutes of active hardware runs.** The standing default is 10 minutes. Follow the priority order; at the limit, start nothing further.

## Tasks
**Common settings:**
- Report 0023 environment on `fix/denoise-device` at the transferred commit.
- Local policy copy as in report 0023, **except** `arp.power_admission_window_seconds` set to **20** (or the key removed). Everything else unchanged: ceiling 8, poll 0.02 s, CPU gate 80%.
- `--denoise on --denoise-device gpu --gpu-vram-reserve-mib 512 --profile-store out/handoff-0024/profiles`. This keeps the test store out of the home folder; keep it as an output.
- Fresh output directory per run under `out/handoff-0024/`. Stop if free disk space would fall below 50 GB. Delete nothing.

**Scene copies:** `out/handoff-0024/scenes/`, not committed.
- `synthetic_v001.blend`: a byte copy of the report 0023 synthetic scene (verify SHA256).
- `synthetic_v002.blend`: v001 with one small edit made by Blender in background mode. For example, move one mesh object 0.1 units with a `--python-expr` that saves under the new name. Report the edit and both SHA256s.

1. Run the suite in the installed environment (expect 238; if the known flaky refusal test fails, rerun it once and report both).
2. **P1 (priority 1): elastic, writes the first profile.** v001, 640×360, 8 samples, frames **1–40000**, all GPUs, admission defaults (rounds, 20 s windows). Report:
   - the round table as in report 0023, including σ per signal and each verdict's distance from the 4% threshold in σ;
   - final layout, and what stopped each GPU;
   - time until the final layout and steady FPS;
   - the written record: layout, converged states, per-GPU VRAM peak and fps, per-worker RSS and CPU, bytes per frame, steady window.

   Compare the verdict margins with report 0023 S (10 s windows); a single run is descriptive.
3. **P2 (priority 2): same job again (expect `lookup: exact`).** Same command, same frames, new output directory. Report:
   - `PROFILE_MATCH`, the full `PROFILE_PREFLIGHT` table (base load, each check, seed) and `PROFILE_SEEDED` (seed, ceiling, source);
   - spawn and warm times, and the time until all seeded workers are warm, against the time P1 took to reach its layout;
   - rounds that opened (only lower-bound GPUs should have candidates);
   - steady FPS against P1, the drift values, and the new record's states.
4. **P3 (priority 3): edited copy (expect `lookup: related`, same job key).** v002, frames **1–20000**. Report the same items as P2, and say whether the drift check marked any GPU.
5. **P4 (priority 4, only if budget allows): match-key rejection.** v001 with `--samples 16`, frames **1–2000**. Expect `lookup: null` with `rejected[].differs` = `samples`, and an ordinary elastic start.
6. **Store contents:** list the files in `out/handoff-0024/profiles/` (names and a compact table: layout, states, identity prefix). Commit a sanitized copy of the records (drop absolute paths) and compact CSVs or plots under `experiments/job_profiles/`. No raw logs.
7. **Diagnostics:**
   - worker logs: HIP, OptiX or OIDN errors, `CANCELLED`, `INVALID_FRAME`;
   - read-only kernel journal: amdgpu warnings (including `svm_range_restore_work`), NVRM/Xid, I/O, thermal;
   - no executor errors;
   - no owned processes remaining.

## Constraints
- **May change:** `arp/job_profiles.py`, `arp/render_pool_host.py`, `arp/render_power_gate.py`, `arp/render_elastic.py`, `arp/arp_cli.py`, their tests and docs, to fix defects in the behaviour described above.
- **Do not change:** the admission method or defaults, the profile rules (key, match key, preflight checks, converged vs lower bound, 25% drift), the CPU gate, the RAM rule or the reserve. If a rule looks wrong on real data, report it with evidence (Tier escalation recommended).
- **No:** system, driver, ROCm, Blender, filesystem or kernel-parameter changes; profiler; induced CPU, RAM or VRAM load. The preflight shrink path is covered by host tests only.
- **Do not commit:** policy copies, scene copies or raw logs.

## Completion Criteria
- Suite passes.
- P1–P3 completed, or omitted for budget with the reason.
- The profile store and sanitized records reported.
- Plots and CSVs committed.
- No owned processes remain.

## Reporting
- Effective configuration and scene hashes.
- Per-run table: lookup, seed, ceiling, final layout, FPS, time to layout, wall time.
- P1 round table with margins in σ.
- Preflight tables.
- Record states per run.
- Drift values.
- Assessment:
  - Do profiles shorten time to the final layout without losing throughput?
  - Are converged and lower-bound GPUs handled as described?
  - Are 20 s verdicts clearer than 10 s?
- Code changes, if any.
- Checks not run.
