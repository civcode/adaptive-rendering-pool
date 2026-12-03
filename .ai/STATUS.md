Turn holder: Coding Agent — handoff 0003 open (Tier 2, branch fix/phase-a)

# Current status
- Repository civcode/adaptive-rendering-pool; workflow v1.5. `main` is unchanged at edaa226 (handoff 0002 closed); Phase A work is on `fix/phase-a` and merges into `main` only after report 0003.
- Last known-good native state: code revision 86d2115f7171248d859fb779e31d527ea16e2ab6, wheel 0.1.0.dev0 SHA256 7f9421737278259c304825ca38f316426342d05f2767a7fa7a16eda56ef301f3 (reports 0001, 0002).
- Milestone: Phase A fixes from the Chat AI code review. Implemented and host-tested by Chat AI (170 tests pass, wheel builds); native validation is [handoff 0003](handoffs/handoff-0003.md):
  - `arp-watchdog` launch fix, live progress, owned-process scan, appended telemetry.
  - Worker/host classification of Blender's SIGINT cancellation (native behaviour unverified).
  - Timestamped `supervisor.log`, raw `cpu-samples.jsonl`.
  - Human User decision 2026-12-03: default VRAM reserve 1024 MiB; effective reserve >= largest selected floor + 256 MiB drain band.
  - 10 s grace before telemetry/eligibility loss interrupts and stops (launches block at once).
  - Unconfirmed refusal release is a diagnostic when all frames validated.
- Defaults otherwise unchanged: policy v5, manifest arp-3, job schema 1; g6/cap3, 80% CPU gate, 5/3/30 s, RAM 4096 MiB, batch 4 / target 2 s. Both migration locks remain. Default 10-minute hardware budget.
- Backlog (user-directed, not scheduled): reservation-based worker admission, [docs/proposals/reservation_admission.md](../docs/proposals/reservation_admission.md). Phase B cleanup and Phase C performance items from the review are not started.
- Open decisions: none.
- Next: read report 0003; merge `fix/phase-a` into `main` if validated; then Phase B/C.
