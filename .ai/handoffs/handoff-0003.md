# Handoff 0003 — Phase A fixes: native validation

## Tier
2 — implementation and host tests are complete; what remains is building, running on the workstation and correcting ordinary integration defects.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault; never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Validate the Phase A fixes on branch `fix/phase-a` natively (HIP 03/07, OptiX 04), fix ordinary defects the runs expose, and report whether the branch is ready to merge into `main`.

## Context
Chat AI implemented and host-tested these changes (full suite: 170 tests pass in the Chat AI environment, wheel builds). Native behaviour of the items marked *unverified* has not been observed:

1. `arp-watchdog` launched nothing (`NameError: ROOT`). Fixed: no `cwd` override; progress is projected from `session-*/completions.jsonl`; only Blender processes descended from the owned supervisor are reported (tracked by PID + start time, so orphans after supervisor exit still count); `external-telemetry.jsonl` is appended per sample; GPU keys are canonical BDFs with free VRAM in bytes. New `tests/test_render_pool_watchdog.py`.
2. *Unverified:* Blender in background mode handles SIGINT itself. The worker (`arp/render_worker.py`) now treats a cancelled render (or a RuntimeError) while a stop request is pending as an interrupt: it writes status `interrupted` and exits 0. The host (`cooperative_exit` in `arp/render_pool_host.py`) accepts exit 0, or 1/2/−SIGINT/−SIGTERM only after it signalled the worker. Simulators now model this.
3. `supervisor.log` lines carry `[seconds]` since session start (stdout unchanged); every 0.5 s CPU sample goes to `session-*/cpu-samples.jsonl`. `experiments/batch_scheduling/analysis.py` accepts the prefix.
4. Human User decision: default VRAM reserve 1024 MiB (`arp/default_policy.json`); the effective reserve is raised to at least the largest selected device floor + 256 MiB, with a `VRAM_RESERVE_RAISED` line on stderr and `requested_reserve_bytes` in the manifest. This makes the drain band (reserve to `max(floor, reserve/2)`) real.
5. Missing GPU memory telemetry or vendor eligibility now blocks launches at once and interrupts/stops only after 10 s (`TELEMETRY_GRACE_SECONDS` in `arp/render_elastic.py`). Exact-count jobs still stop at once when a required device leaves the inventory.
6. An unconfirmed capacity-refusal release no longer marks a fully validated job incomplete; it is logged (`CAPACITY_RELEASE_UNCONFIRMED`) and listed as `unconfirmed_refusal_pids`.

Design background: `docs/proposals/reservation_admission.md` is backlog only; do not implement it.

## Tasks
1. Sync `fix/phase-a` at the transferred commit. Build the wheel and install it into a fresh venv; run the full unit suite there (expect 170 passing).
2. **Normal render:** a short job (e.g. the synthetic `tests/fixtures/arp_generic_scene.py` scene, about 24 frames) with your reviewed local policy on all three GPUs. Expect a complete `arp-3` manifest, all frames validated, all workers exit 0. Record whether `VRAM_RESERVE_RAISED` appeared and the effective/requested reserve, peak workers per GPU compared with report 0001/0002 (the larger reserve may admit fewer workers on tight cards), timestamped `supervisor.log`, and a populated `cpu-samples.jsonl`.
3. **Interrupt path (item 2):** use a copy of the policy with `cooperative_stop_grace_seconds` set to 1 and a scene/sample count giving frames of roughly 10 s or more. Send SIGINT to the supervisor while workers are mid-frame. This makes the supervisor send SIGINT to its own workers after 1 s; it is a cooperative stop, not memory pressure. Record each worker's exit code, its final `status.json` state, `WORKER_INTERRUPTED` in its log, and whether the supervisor reports `exited abnormally during cleanup`. Expected: exit 0 and status `interrupted`, or 1/2 accepted without an abnormal-exit stop. If Blender behaves differently (for example the render op returns something other than `CANCELLED`, or the process exits with another code), fix the worker/host classification within the files named below, keeping the rule that nonzero codes are accepted only after the supervisor signalled.
4. **Watchdog:** run `arp-watchdog` on a short job to completion (exit 0, `remaining_blender_processes` empty, `pool_completed` growing in `external-telemetry.jsonl`), then once with `--stop-at` set early enough that the deadline triggers a cooperative stop. Confirm the owned supervisor and workers exit and nothing is left running.
5. Do not induce memory pressure, telemetry loss or capacity refusals to test items 5–6; they are covered by host tests. Record any that occur naturally.

## Constraints
May change: `arp/render_worker.py`, `arp/render_pool_host.py`, `arp/render_pool_watchdog.py`, `arp/render_elastic.py`, `arp/arp_cli.py`, their tests and the simulators, and docs describing these items. Do not change admission design, defaults or guard values beyond fixing defects in the behaviour described above; report anything else as Tier escalation recommended. Work on `fix/phase-a`; do not merge into `main`. Run outputs only in `out/handoff-0003/`.

## Hardware Test Budget
Default 10 minutes of active hardware runs (PROJECT).

## Completion Criteria
- Unit suite passes in the installed environment.
- One normal multi-GPU render completes and validates with the new default reserve.
- The interrupt path is observed natively and classified as cooperative (or corrected and re-observed within budget).
- `arp-watchdog` completes one run and performs one deadline stop cleanly.
- No owned processes remain.

## Reporting
Effective/requested reserve and peak workers per GPU; observed worker exit codes and status states on interrupt, with any code changes made; watchdog results; any natural telemetry gaps, capacity refusals or safety signals; checks not run because of the budget; recommendation on merging `fix/phase-a` into `main`.
