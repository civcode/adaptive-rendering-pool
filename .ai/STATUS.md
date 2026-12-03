Turn holder: Coding Agent — handoff 0006 open (Tier 2 study, branch fix/denoise)

# Current status
- Repository civcode/adaptive-rendering-pool; workflow v1.5; [handoff 0006](handoffs/handoff-0006.md) open on `fix/denoise` (study: GPU denoising on HIP and OptiX). Human User decision 2026-12-03: work stays on fix/ branches; do not merge into `main` until the Human User says so. `main` is unchanged at edaa226.
- Branch chain: `fix/phase-a` (report 0003) -> `fix/phase-b` (report 0004, plus MiB units) -> `fix/phase-c` (report 0005). `fix/phase-c` holds all validated work; `fix/denoise` = `fix/phase-c` + study helper `experiments/denoise/scene_variant.py` (no runtime change).
- Last known-good native state: runtime commit 56b01b0f2f38cf5429c8b8773234511c85e2826d, wheel SHA256 38e0b5ae10931548711de6ba0913c38325309d52ae4c0d89ab96cac11662a57a ([report 0005](reports/report-0005.md)); the agent's harness fix on top is host-tested (165 tests).
- Report 0005, 1,200 synthetic frames (640x360, 8 spp, denoise on), 3 alternating runs each: external FPS phase-b 6.768 [6.739, 6.770], phase-c 6.845 [6.841, 6.851] (+1.1%, ranges separate; as-shipped, includes MiB change); host CPU no measurable difference (~77%); peak 2/2/2 workers, no third worker (CPU gate).
- Memory units confirmed natively (amd-smi 27.1): amd-smi `--mem-usage` "MB" = sysfs bytes // 2**20; `amd-smi process` vram_mem is `{value, unit: "B"}`. All floors 536,870,912 B; reserve 1,073,741,824 B.
- Denoising: the synthetic scene uses OpenImageDenoise with `denoising_use_gpu=False`; the ARP worker never sets the denoising device. Single-GPU, one-worker runs: denoise off 9.3 (HIP03) / 9.9 (OptiX04) FPS at about 1 busy core; denoise on 2.4 / 2.4 FPS at about 5 busy cores. Indicates CPU denoising on both backends (indirect evidence, single runs). This is the dominant CPU cost and likely why the CPU gate limits workers.
- Not natively verified: 10 s telemetry/eligibility grace and unconfirmed-release handling (host tests only).
- Defaults: policy v5, manifest arp-3, job schema 1; VRAM reserve 1024 MiB (effective >= floor + 256 MiB); g6/cap3, 80% CPU gate, 5/3/30 s, RAM 4096 MiB, batch 4 / target 2 s. Both migration locks remain. Default 10-minute hardware budget.
- Backlog: reservation-based worker admission ([proposal](../docs/proposals/reservation_admission.md)); validating frames off the dispatch thread; merging NVIDIA queries / NVML; parallel input hashing.
- Open decisions: how ARP should handle the denoising device (scene setting, force GPU, or a job option); when to merge the fix/ branches into `main`.
- Human User direction 2026-12-03: find out whether HIP can denoise on the GPU; consider rendering without denoising and denoising afterwards on CUDA.
- Next: read report 0006; then decide denoising-device handling and whether a CUDA denoise post-process is worth building.
