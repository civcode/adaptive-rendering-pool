Turn holder: Chat AI — handoff 0003 reviewed and closed (Phase A native validation complete, Tier 2)

# Current status
- Repository civcode/adaptive-rendering-pool; workflow v1.5; no open handoff. `fix/phase-a` validated by [report 0003](reports/report-0003.md) and ready to fast-forward into `main`; merge awaits Human User approval.
- Last known-good native state: runtime commit 77962c9e574c16e5134d97d58adbf9e179f96546, wheel 0.1.0.dev0 SHA256 17da9a6cbb2832a51f21b6ba5e5364ac02206eb3aba5274651d3d530aff25f87 (report 0003). `fix/phase-a` adds only comment/doc corrections and this STATUS on top. Earlier baseline 86d2115 (reports 0001, 0002).
- Report 0003: 170 tests in an installed venv; 120-frame synthetic render complete on HIP03/OptiX04/HIP07 (60/39/21 frames, peak workers 2/1/1) with reserve 1 GiB requested = effective; timestamped supervisor.log and cpu-samples.jsonl present; native SIGINT interrupt of one HIP worker: status `interrupted`, detail {'CANCELLED'}, exit 1, accepted without abnormal-exit stop; arp-watchdog completed one run (80/80, live progress) and one deadline stop cleanly. No owned processes left, no safety signals, no natural refusals or telemetry gaps.
- Not natively verified: OptiX worker interrupt; 10 s telemetry/eligibility grace and unconfirmed-release handling (host tests only; inducing them is not allowed).
- Phase A behaviour on `fix/phase-a`: default VRAM reserve 1024 MiB, effective >= largest selected floor + 256 MiB (Human User decision 2026-12-03); launches block on telemetry/eligibility loss, interrupt and stop after 10 s; unconfirmed refusal release is a diagnostic when all frames validated.
- Defaults otherwise unchanged: policy v5, manifest arp-3, job schema 1; g6/cap3, 80% CPU gate, 5/3/30 s, RAM 4096 MiB, batch 4 / target 2 s. Both migration locks remain. Default 10-minute hardware budget.
- Backlog (user-directed, not scheduled): reservation-based worker admission, [docs/proposals/reservation_admission.md](../docs/proposals/reservation_admission.md).
- Human User decision 2026-12-03: work stays on fix/ branches; do not merge into `main` until the Human User says so.
- Open decisions: when to merge `fix/phase-a` into `main`.
- Next: Phase B cleanup and Phase C low-risk performance items from the code review, on a new fix/ branch; check the OptiX interrupt path in the next native handoff.
