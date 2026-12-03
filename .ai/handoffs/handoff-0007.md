# Handoff 0007 — Study: why HIP GPU denoising falls back, and whether hiding the iGPU fixes it

## Tier
2 — short measurement study, no ARP runtime changes.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault; never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Find out why Blender 4.5.17 does not use GPU denoising on the R9700s (report 0006), and whether a process-local environment setting makes it work inside ARP workers.

## Context
Report 0006 found:
- **OptiX04 with GPU denoising requested:** 8.76 render FPS, about 1 busy core, about 113 MB more VRAM, against 2.46 FPS and about 5 cores with CPU denoising.
- **HIP03 and HIP07 with GPU denoising requested:** CPU-like (about 2.41 FPS, about 5 cores, unchanged VRAM) and no fallback message.
- **Versions:** Blender bundles OIDN 2.3.3, the version that added RDNA4 support; both R9700s report gfx1201.

Hypothesis (Chat AI, unverified): Blender only enables OIDN for HIP when every HIP device in the process is supported. Blender 4.1-era fixes ("disable OIDN for HIP entirely if any unsupported HIP device is present", projects.blender.org PR #119448) did this because unsupported AMD GPUs could crash OIDN initialisation. The workstation's AMD integrated GPU (disabled in the ARP policy but visible to the HIP runtime) is likely RDNA 3.5, which OIDN only supports from 2.4.0, so OIDN 2.3.3 would count it as unsupported.

Test: limit the GPUs the HIP runtime sees in the Blender process only, using an environment variable (`HIP_VISIBLE_DEVICES` or `ROCR_VISIBLE_DEVICES`). This is process-local, not a system or driver change.

## Tasks
1. Sync `fix/denoise` at the transferred commit; reuse the report 0006 environment and scene variants in `out/handoff-0006/` (read-only; write new outputs to `out/handoff-0007/`).
2. Read-only identification: the iGPU's gfx id and PCI BDF (`rocminfo`), the HIP device order Blender reports, and which index or UUID each R9700 and the iGPU have for `HIP_VISIBLE_DEVICES` and `ROCR_VISIBLE_DEVICES`.
3. **Direct Blender check (outside ARP),** one frame each with `scene-gpu.blend`. Use a short Python startup script that selects HIP and only HIP03 in the Cycles preferences, as `arp/render_worker.py` does. Run with `--debug-cycles` and capture the log:
   - a. no environment change (expected: fallback);
   - b. iGPU hidden via `HIP_VISIBLE_DEVICES` (only the two R9700s visible);
   - c. if b does not change anything, the same with `ROCR_VISIBLE_DEVICES`.

   Report the denoiser/OIDN lines and the device Blender selected. Watch for the 0006 indicators: busy cores, render time, VRAM.
4. **Through ARP,** if b or c makes HIP GPU denoising work: two fresh one-worker HIP03 runs as in report 0006 (frames 1–120, `scene-gpu.blend`, `--denoise scene`), without and with the working variable set in the environment of the `arp` process (workers inherit it). Report render FPS, after-first FPS, busy cores, learned VRAM, exit status. Confirm that the supervisor's own device probes (amd-smi, sysfs, eligibility) still see and identify HIP03 correctly with the variable set. Also run one HIP07 run with the variable to confirm the second R9700.
5. **Image check** for any HIP GPU-denoised run against the report 0006 HIP03 CPU-denoised frames 1, 60, 120 (PSNR, max difference).
6. If neither variable works, stop after task 3 and report the logs. Do not try driver, ROCm or Blender changes.

## Constraints
No changes to `arp/` or to system, driver, ROCm or Blender installation. Environment variables only on processes you start. Scripts and sanitized results under `experiments/denoise/`; run outputs in `out/handoff-0007/`. No induced memory pressure. If a HIP OIDN run crashes or hangs, stop cooperatively, record it and run no further HIP OIDN cases.

## Hardware Test Budget
10 minutes of active hardware runs (PROJECT default).

## Completion Criteria
- Device identification recorded.
- Direct Blender checks a and b (and c if needed) reported with log evidence.
- If a variable works: the ARP runs and image check reported, including whether supervisor probes were unaffected.
- No owned processes remain.

## Reporting
Device table (BDF, gfx id, HIP/ROCr index or UUID). Log excerpts showing the OIDN/denoiser device decision for each case. Run table. Image check. Conclusion, and what ARP would need (for example setting the variable per worker) if the fix works. Checks not run.
