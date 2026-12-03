# Handoff 0008 — Study: why OpenImageDenoise rejects the R9700 HIP devices

## Tier
2 — short read-only diagnosis with at most a few one-frame direct Blender runs; no ARP changes.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault; never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Find the concrete reason OIDN's HIP backend reports the R9700s (gfx1201) as unsupported in Blender 4.5.17, and whether a process-local setting fixes it.

## Context
Report 0007: with the iGPU hidden or not, Blender's `--debug-cycles` log says `Denoising on: ... (CPU)` for HIP03. It announces OIDN support for the NVIDIA CUDA device but not for either HIP device.

In Blender 4.5.17 (`intern/cycles/device/hip/device.cpp`), a HIP device gets OIDN only if `hipSupportsDeviceOIDN(num) && oidnIsHIPDeviceSupported(num)`. Blender's own allowlist in `hip/util.h` includes gfx1201, so the expected failing part is OIDN's runtime check `oidnIsHIPDeviceSupported`. That check fails silently, for example when OIDN's HIP device module cannot be loaded.

Chat AI hypothesis (unverified): Blender bundles OIDN 2.3.3, whose HIP module is linked against a specific HIP runtime soname (for example `libamdhip64.so.6`). The workstation runs ROCm 10.1, so that soname may be missing, or there may be an ABI mismatch. Cycles itself loads the HIP runtime dynamically and still renders.

## Tasks
1. Sync `fix/denoise` at the transferred commit; reuse the report 0006/0007 environment, scripts and the GPU-request scene in `out/handoff-0006/` (read-only; outputs to `out/handoff-0008/`).
2. **Read-only library check:** list the OIDN libraries Blender bundles (core, device modules) with exact file names. Run `ldd` on the HIP device module (for example `libOpenImageDenoise_device_hip*.so*`) and on the CUDA module for comparison. Report every `not found` dependency and the HIP runtime soname it expects. Record the HIP runtime libraries installed on the system (`libamdhip64.so*` names and their locations under the ROCm installation and the system library path; read-only listing).
3. **OIDN diagnostics:** repeat the report 0007 direct one-frame HIP03 check (same locks and guards wrapper, GPU-request scene) once with `OIDN_VERBOSE=4` in that process's environment only, plus `--debug-cycles`. Capture and report the OIDN lines: modules loaded or failing, physical devices found, errors.
4. **Only if** tasks 2–3 show a missing or mismatched HIP runtime library *and* a compatible library already exists on the system: run the same one-frame check with a process-local `LD_LIBRARY_PATH` (or `OIDN_DEVICE_HIP`-related setting the OIDN output points to) that makes the existing library resolvable. Do not install, copy, symlink or download anything, and do not modify Blender or ROCm. Report whether `Denoising on:` becomes the HIP device, plus render time and VRAM.
5. If task 4 makes HIP GPU denoising work, also run it once for HIP07, still one frame each. No ARP runs in this handoff.

## Constraints
No changes to `arp/`, the system, drivers, ROCm, Blender or library search configuration (`ld.so.conf`). Environment variables only on processes you start. If a HIP OIDN run crashes or hangs, stop cooperatively, record it and run no further cases. Scripts and sanitized excerpts under `experiments/denoise/`; raw logs in `out/handoff-0008/`.

## Hardware Test Budget
10 minutes of active hardware runs (PROJECT default); expected well under one minute.

## Completion Criteria
- OIDN module list and `ldd` results for HIP and CUDA modules, plus installed HIP runtime library names.
- `OIDN_VERBOSE` output for the HIP03 check.
- A concrete stated cause, or the evidence that rules out the library hypothesis.
- Task 4/5 results if applicable.
- No owned processes remain.

## Reporting
Library table, OIDN diagnostic excerpt, conclusion, and what would be needed to enable HIP GPU denoising (process-local setting usable by ARP workers, a different Blender/OIDN build, or not possible). Checks not run.
