Turn holder: Coding Agent — handoff 0005 open (Tier 2, branch fix/phase-c)

# Current status
- Repository civcode/adaptive-rendering-pool; workflow v1.5; [handoff 0005](handoffs/handoff-0005.md) open on `fix/phase-c`. Human User decision 2026-12-03: work stays on fix/ branches; do not merge into `main` until the Human User says so. `main` is unchanged at edaa226.
- Branches: `fix/phase-a` (Phase A, report 0003); `fix/phase-b` = Phase A + Phase B + throughput metrics (report 0004) + binary-MiB memory units (merged from `chat/vram-units` after report 0004); `fix/phase-c` = `fix/phase-b` + Phase C (background safety journal with cursor, single-read PNG validation, worker manifest written once, cached `amd-smi list`), host-tested (164 tests).
- Last known-good native state: runtime commit b682dde526395d1f76d088029f2fdbb5186140a0, wheel SHA256 2c6cd8e9d0ee2bffbdf6cb846ca8385c4281f456f6524750df356033c76d58d9 ([report 0004](reports/report-0004.md)). The MiB unit change on top is host-tested only (160 tests).
- Report 0004 throughput (120 synthetic frames, 640x360, 8 spp, 3 GPUs, 3 alternating runs each): wall FPS main 3.790 [3.782, 3.796], branch 3.818 [3.798, 3.826]; no measurable difference (as-shipped, reserve 512 vs 1024 MiB). Peak workers 2/1/1. Single descriptive 1,200-frame runs: branch 6.77 FPS, main 6.76 FPS, peak 2/2/2, all six workers warm by about 46 s; the CPU gate (80%) blocked a third HIP03 worker at about 87-91% host CPU.
- Natively observed: OptiX interrupt (exit 1, status `interrupted`, {'CANCELLED'}); second stop signal sends the interrupt at once but HIP workers took 19 s and 36 s to exit on 2048-sample frames (Blender returns after in-flight GPU work). Manifest `throughput` matches the harness.
- Consumer check: no showcase source uses removed ARP symbols; retired showcase campaign scripts mention `--approve-dedicated` as their own legacy arguments.
- Memory units: all policy/CLI memory values are binary MiB for every vendor; amd-smi `--mem-usage` "MB" is bytes // 2**20 (AMD SMI CLI source). AMD floors are about 25 MB stricter than before. Not yet checked against the workstation's amd-smi 27.1.
- Not natively verified: 10 s telemetry/eligibility grace and unconfirmed-release handling (host tests only; inducing them is not allowed).
- Defaults: policy v5, manifest arp-3, job schema 1; VRAM reserve 1024 MiB (effective >= floor + 256 MiB); g6/cap3, 80% CPU gate, 5/3/30 s, RAM 4096 MiB, batch 4 / target 2 s. Both migration locks remain. Default 10-minute hardware budget.
- Backlog: reservation-based worker admission ([proposal](../docs/proposals/reservation_admission.md)); validating frames off the dispatch thread (deferred from Phase C); merging NVIDIA queries / NVML; parallel input hashing.
- Open decisions: when to merge the fix/ branches into `main`.
- Next: read report 0005 (Phase C validation, amd-smi vs sysfs unit check, phase-b vs phase-c comparison).
