Turn holder: Coding Agent — handoff 0004 open (Tier 2, branch fix/phase-b)

# Current status
- Repository civcode/adaptive-rendering-pool; workflow v1.5. Human User decision 2026-12-03: work stays on fix/ branches; do not merge into `main` until the Human User says so. `main` is unchanged at edaa226.
- Branches: `fix/phase-a` (Phase A fixes, validated by [report 0003](reports/report-0003.md)); `fix/phase-b` builds on it and carries [handoff 0004](handoffs/handoff-0004.md).
- Last known-good native state: runtime commit 77962c9e574c16e5134d97d58adbf9e179f96546, wheel SHA256 17da9a6cbb2832a51f21b6ba5e5364ac02206eb3aba5274651d3d530aff25f87 (report 0003). Earlier baseline 86d2115 (reports 0001, 0002).
- Milestone: Phase B cleanup and throughput metrics, implemented and host-tested by Chat AI (159 tests; 17 dead-code tests removed): manifest `throughput` section, dead code and the worker's non-pooled paths removed, constant `next_threads` dropped from FEEDBACK, second stop signal interrupts at once, status read once per loop, `min_free_mib` units documented, comparison harness `experiments/throughput/compare.py`.
- Handoff 0004 also measures FPS of `main` against `fix/phase-b` (same workload, three alternating runs each) and checks the open OptiX interrupt case. Report 0003 single run: 120 frames in 31.11 s, about 3.86 FPS.
- Not natively verified yet: 10 s telemetry/eligibility grace and unconfirmed-release handling (host tests only; inducing them is not allowed).
- Phase A behaviour (on both fix branches): default VRAM reserve 1024 MiB, effective >= largest selected floor + 256 MiB; 10 s grace before telemetry/eligibility loss stops; unconfirmed refusal release is a diagnostic when all frames validated.
- Defaults otherwise unchanged: policy v5, manifest arp-3, job schema 1; g6/cap3, 80% CPU gate, 5/3/30 s, RAM 4096 MiB, batch 4 / target 2 s. Both migration locks remain. Default 10-minute hardware budget.
- Backlog: reservation-based worker admission ([proposal](../docs/proposals/reservation_admission.md)); Phase C low-risk performance items from the code review.
- Open decisions: when to merge the fix/ branches into `main`.
- Next: read report 0004; then Phase C on a new fix/ branch.
