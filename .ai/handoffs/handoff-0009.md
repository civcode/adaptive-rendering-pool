# Handoff 0009 — Denoising device option and dedicated HIP 6.4 runtime: native validation

## Tier
2 — implementation and host tests are complete; what remains is building, running on the workstation, measuring, and correcting ordinary integration defects.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault; never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Validate on branch `fix/denoise-device`:
1. `--denoise-device scene|gpu|cpu`;
2. the policy setting `arp.hip_runtime_library_dir`, which points HIP workers, and only HIP workers, at the dormant ROCm 6.4.4 HIP runtime the Human User unpacked;
3. whether HIP GPU denoising now works on the R9700s, and what it gains.

Do not merge (Human User decision 2026-12-03).

## Context
Reports 0006–0008 showed:
- OptiX GPU denoising works.
- HIP falls back to CPU OIDN because Blender 4.5.17's OIDN 2.3.3 HIP module needs `libamdhip64.so.6`, while the system has `.so.7` (ROCm 10.1) and `.so.5`.

The Human User unpacked ROCm 6.4.4 `hip-runtime-amd`, `hsa-rocr`, `comgr`, `rocprofiler-register` and `rocm-core` with `dpkg-deb -x` into `/opt/arp-hip-6.4.4`. The runtime directory is `/opt/arp-hip-6.4.4/opt/rocm-6.4.4/lib`; it contains `libamdhip64.so` → `.so.6` → `.so.6.4.60404` and `libhsa-runtime64.so.1`. The user verified that `LD_LIBRARY_PATH` set to that directory resolves the OIDN HIP module, and that `/opt/rocm`, `/etc/ld.so.conf.d` and the loader cache are unchanged (procedure in `docs/denoising.md`).

Chat AI implemented and host-tested (170 tests):
- **`--denoise-device`** (job `denoise_device`, policy `render.denoise_device`, default `scene`). The worker sets `scene.cycles.denoising_use_gpu` for `gpu`/`cpu`.
- **`arp.hip_runtime_library_dir`** (policy only). `worker_env` in `arp/render_pool_host.py` prepends it to `LD_LIBRARY_PATH` for HIP workers only. The resolved `libamdhip64`/`libhsa-runtime64` files join the input fingerprint.
- **`runtime.json`** from each worker after its first frame: requested and effective denoise settings, `LD_LIBRARY_PATH`, and the HIP/HSA/comgr/OIDN/CUDA libraries mapped in the process. The manifest collects it as `worker_runtime`.

*Not verified natively:* a ROCm 6.4.4 user-space runtime with the ROCm 10.1 kernel driver; Cycles path tracing on that runtime; OIDN HIP on gfx1201.

## Tasks
1. Sync `fix/denoise-device` at the transferred commit; build a fresh venv; run the suite (expect 170). Make a copy of the reviewed policy in `out/handoff-0009/` with `"hip_runtime_library_dir": "/opt/arp-hip-6.4.4/opt/rocm-6.4.4/lib"`. Read-only first: confirm the directory contents and that `ldconfig -p` still shows no `libamdhip64.so.6`.
2. **Direct smoke test, before any ARP run:** one frame on HIP03 with the report 0006 GPU-request scene, using the report 0007/0008 wrapper (locks, guards, SafetyWatch), `--debug-cycles`, `OIDN_VERBOSE=2` and `LD_LIBRARY_PATH` set to the runtime directory. Expected log lines: `Denoising on: AMD Radeon AI PRO R9700 (HIP)` and the OIDN HIP module loading. If the process crashes or hangs, or a kernel/GPU fault appears, stop all HIP 6.4 work and report.
3. **One-worker ARP runs** on the report 0006 synthetic scene (frames 1–120, 640×360, 8 samples, `--denoise on`):
   - a. HIP03, no runtime dir, `--denoise-device gpu` (expected CPU fallback);
   - b. HIP03, runtime dir, `--denoise-device gpu`;
   - c. HIP03, runtime dir, `--denoise-device cpu` (path tracing on the 6.4 runtime with CPU denoising, for comparison with a and report 0006);
   - d. OptiX04, runtime dir configured, `--denoise-device gpu`.

   Per run report: render FPS and after-first FPS, busy cores (median/max after first frame), learned VRAM, exit status, and `worker_runtime`. Specifically: mapped `libamdhip64`/`libhsa-runtime64` paths (only 6.4.4 files in b and c, no `.so.7` mixed in), whether `libOpenImageDenoise_device_hip`/`_cuda` is mapped, and `ld_library_path` (unchanged for OptiX in d).
4. **Isolation check:** during one run with the runtime dir set, read the supervisor's `/proc/<pid>/maps` and environment, and confirm it maps no 6.4.4 library and has no added `LD_LIBRARY_PATH`. Confirm supervisor probes (amd-smi, sysfs) still identify HIP03/HIP07 normally.
5. **Full run:** if 3b shows HIP GPU denoising working and stable, do one three-GPU 1,200-frame run with the runtime dir and `--denoise-device gpu`, same scene and settings as report 0005. Report external FPS, peak workers per GPU, CPU-gate episodes, mean host CPU, and `worker_runtime` per worker. Compare descriptively with report 0005's phase-c median of 6.845 FPS (CPU denoising). It is a single run, so no benchmark claim.
6. **Image check:** frames 1, 60, 120 of 3b against 3c (HIP CPU-denoised) and of 3d against report 0006's OptiX CPU-denoised frames (PSNR, max difference).

## Constraints
May change `arp/render_worker.py`, `arp/render_pool_host.py`, `arp/arp_cli.py`, `arp/render_devices.py`, their tests and `docs/denoising.md`, to fix defects in the behaviour described above. No changes to the system, `/opt/arp-hip-6.4.4`, ROCm, drivers, Blender, loader configuration or defaults. Environment variables only on processes you start. No induced memory pressure. Policy copies and outputs only in `out/handoff-0009/`; do not commit workstation policy files.

## Hardware Test Budget
10 minutes of active hardware runs (PROJECT default). Priority: task 2, then 3b, 3a, 3d, 3c, task 4 (inside a run), then task 5 if time remains.

## Completion Criteria
- Unit suite passes in the installed environment.
- Smoke test result reported (and HIP 6.4 work stopped if it failed).
- One-worker runs and isolation check reported with `worker_runtime` evidence.
- Full run and image check reported, or stated as not run with the reason.
- No owned processes remain.

## Reporting
Smoke test log excerpt. Run table with library evidence. Isolation result. Full-run result. Image check. Conclusion: does HIP GPU denoising work through the dedicated runtime, what does it gain, and is the 6.4 runtime stable on this system in the cases run. Code changes made, if any. Checks not run.
