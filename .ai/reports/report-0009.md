# Report 0009 — Denoising device and dedicated HIP runtime

**Status: Complete.** HIP GPU denoising worked through the dedicated ROCm 6.4.4 runtime in the short cases run, including a three-GPU job. The 6.4 userspace / 10.1 driver combination is only validated for these cases, not established generally stable or supported. No ARP runtime changes; no merge. One documentation correction was necessary: a mapped OIDN GPU module alone does **not** prove that module performed denoising. Evidence and local policy copies are retained in `out/handoff-0009/`.

## Setup and smoke test

Validated runtime `5c83716eee0eecef36b44c7d8b8bceb41778d344`. Fresh system-site-packages venv; locally built wheel SHA256 `debf7d3cd7496faabea59e305c0c639dbc724b812ab91cb8ce2fdb8e5cdd67b8`. **170 host tests passed**, with installed `arp` imported first (script-based tests can invoke checkout scripts). Blender 4.5.17 LTS / OIDN 2.3.3, HIP03/HIP07 R9700 gfx1201, OptiX04 RTX 4070 Ti SUPER. Reviewed policy, iGPU disabled; 1024 MiB reserve, 512 MiB floors, CPU gate 80%, 6 threads/worker, cap 3/device, 5/3/30 s delays. Frozen report-0006 generic scene copy SHA256 `201d0143348b6a0ccef91d673ec4fda94cc08d24f4de45f87da006933949b925`; 640×360, 8 samples, denoise on.

Read-only inspection confirmed the dedicated HIP directory contains `libamdhip64.so` → `.so.6` → `.so.6.4.60404`, `libhsa-runtime64.so.1.15.60404`, `libamd_comgr.so.3.0.60404` and `librocprofiler-register.so.0.4.0`. `ldconfig -p` still listed `.so.5`, not `.so.6`; the OIDN HIP module's `.so.6` resolved under process-local `LD_LIBRARY_PATH` to the dedicated directory.

Before ARP runs, the report-0007/0008-style guarded direct smoke test, with HIP03 selected by exact BDF, `--debug-cycles`, `OIDN_VERBOSE=2`, and dedicated `LD_LIBRARY_PATH` for Blender only, exited 0 in about 1 s. The log showed:

```text
Loaded module: 'libOpenImageDenoise_device_hip.so.2.3.3'
Path tracing on: AMD Radeon Graphics (HIP) [HIP_AMD Radeon Graphics_0000:03:00]
Denoising on: AMD Radeon Graphics (HIP) [HIP_AMD Radeon Graphics_0000:03:00]
```

The 6.4 runtime reports the generic device name, but the explicit BDF was HIP03. No crash, hang or hardware fault was observed, so the scoped ARP cases proceeded.

## One-worker runs

Each used frames 1–120 and exit 0 with 120/120 rendered and decoded. Render and after-first FPS are manifest values. Busy-core median/max are valid samples after the first validated frame; the faster GPU runs have 14 samples. Observed and required VRAM are manifest values for the selected GPU, in bytes.

| Run | Render FPS | After-first FPS | Busy cores median / max | Observed / required VRAM B | Runtime evidence |
|:---|---:|---:|:---|:---|:---|
| HIP03, default runtime, GPU requested | 2.4175 | 2.8096 | 5.095 / 5.453 | 1,601,990,656 / 1,762,189,722 | GPU property true; `.so.7`/HSA 10.1; OIDN CPU and CUDA modules; no HIP OIDN module; LD path unset |
| HIP03, HIP6, GPU requested | 8.3237 | 16.1742 | 1.242 / 1.303 | 1,525,000,000 / 1,677,500,000 | GPU property true; HIP6/HSA6/comgr6; OIDN HIP and CUDA modules; LD path HIP6 |
| HIP03, HIP6, CPU requested | 2.4047 | 2.7977 | 5.049 / 5.472 | 1,571,143,680 / 1,728,258,048 | GPU property false; HIP6/HSA6/comgr6; OIDN CPU, HIP and CUDA modules; LD path HIP6 |
| OptiX04, HIP6 policy, GPU requested | 8.9502 | 16.4168 | 0.980 / 1.097 | 1,747,976,192 / 1,922,773,812 | GPU property true; OIDN CUDA, no HIP OIDN module; LD path unset; system HIP7/HSA10.1 mapped during enumeration |

HIP6 denotes the user-provided dedicated ROCm 6.4.4 library directory. In both HIP6 HIP workers, recorded mapped HIP/HSA paths resolved to `libamdhip64.so.6.4.60404` and `libhsa-runtime64.so.1.15.60404`, with `libamd_comgr.so.3.0.60404`, all in that directory; no HIP `.so.7` was mapped. The OptiX worker did not inherit the directory or a modified `LD_LIBRARY_PATH`; its system HIP7 mapping reflects Blender device enumeration, not a HIP6 leak. All `worker_runtime` records report denoising enabled and OpenImageDenoise.

**Important distinction:** the HIP6 CPU-request case mapped the HIP OIDN module even though its `denoising_use_gpu` property was false and its performance was CPU-like. Mapping indicates availability, not actual execution; the direct smoke's explicit Cycles device line plus busy-core/FPS evidence supports GPU execution in the GPU-request case. The documentation was corrected accordingly.

## Supervisor isolation

During the warm HIP03 GPU-request run, `/proc` inspection of the live supervisor showed no mapped dedicated HIP6 library and no added `LD_LIBRARY_PATH`. Concurrent `amd-smi list` identified HIP03 and HIP07 at their normal BDFs; sysfs memory files remained readable and the supervisor admitted HIP03 and completed the run. The two resolved dedicated HIP and HSA binaries were recorded in the render input fingerprint. Raw process environment/maps remain local only.

## Three-GPU run

One fresh 1,200-frame job, same scene/settings with HIP6 policy and `--denoise-device gpu`, completed and validated **1200/1200**, all five workers exit 0. External process elapsed **37.17 s**, approximately **32.28 FPS**; render-phase **32.7945 FPS**, after-first **41.0486 FPS**. Peak workers HIP03/OptiX04/HIP07 **2/2/1**; frames **580/383/237**; CPU-gate blocked episodes **0**; mean host CPU **9.668%**. Report 0005's CPU-denoised phase-c external median was 6.845 FPS, but this is **one descriptive GPU-denoised run**, not an alternating benchmark or a causal performance claim; the animation is static after frame 24.

Per-worker `worker_runtime` summary (all requested GPU, `denoising_use_gpu=True`, denoising on, OIDN):

| Slot | LD path | HIP/HSA mappings | OIDN GPU modules mapped |
|:---|:---|:---|:---|
| HIP03 #1 | HIP6 | HIP `.so.6.4.60404`, HSA `.so.1.15.60404` | HIP and CUDA |
| HIP03 #2 | HIP6 | HIP `.so.6.4.60404`, HSA `.so.1.15.60404` | HIP and CUDA |
| OptiX04 #1 | unset | system HIP `.so.7.16.26385-0000000`, HSA `.so.1.21.0` | CUDA only |
| OptiX04 #2 | unset | system HIP `.so.7.16.26385-0000000`, HSA `.so.1.21.0` | CUDA only |
| HIP07 #1 | HIP6 | HIP `.so.6.4.60404`, HSA `.so.1.15.60404` | HIP and CUDA |

Mappings establish loaded libraries, not by themselves the selected denoising device. HIP07's full-run evidence is limited to requested setting, loaded libraries and successful rendering; the direct HIP GPU denoiser line was observed specifically on HIP03.

## Image check and safety

Decoded 8-bit RGB PSNR (dB) / maximum absolute channel difference for frames 1, 60, 120: HIP03 GPU6 versus HIP03 CPU6 **60.258/1, 60.688/1, 60.702/1**; OptiX GPU versus report-0006 OptiX CPU **60.271/1, 60.703/1, 60.703/1**. GPU and CPU results are close but not bit-identical; this does not establish general image quality.

No naturally reported capacity refusals, telemetry gaps, unconfirmed releases or safety faults. No matching kernel fault signals appeared in the read-only post-run check; it is not proof of health. No memory pressure induced. All recorded worker PIDs and the direct Blender PID were absent on exit. All requested runs and image checks completed within the default 10-minute active-hardware budget. No checks omitted for budget.
