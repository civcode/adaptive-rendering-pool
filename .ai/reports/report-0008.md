# Report 0008 — OIDN HIP library diagnosis

**Status: Complete.** The bundled OIDN HIP device module has an unresolved `libamdhip64.so.6` dependency in the tested environment. This is a concrete blocker to loading that module and explains the observed CPU fallback as a well-supported library-load diagnosis; the OIDN verbose log itself does not print the failed HIP load or identify a failed support predicate. No compatible `.so.6` was found in the checked ROCm installation or system library paths, so the conditional process-local library-path test was not applicable. No ARP runtime, system, driver, ROCm, Blender or loader configuration changes; no merge.

## Bundled libraries and loader results

Blender 4.5.17 LTS bundles these exact OIDN 2.3.3 files under its `lib` directory:

| Library | Files / links |
|:---|:---|
| Main | `libOpenImageDenoise.so.2.3.3`; `.so.2` → `.so.2.3.3`; `.so` → `.so.2` |
| Core | `libOpenImageDenoise_core.so.2.3.3` |
| Devices | `libOpenImageDenoise_device_cpu.so.2.3.3`, `libOpenImageDenoise_device_cuda.so.2.3.3`, `libOpenImageDenoise_device_hip.so.2.3.3`, `libOpenImageDenoise_device_sycl.so.2.3.3` |

`ldd` on the HIP module reported exactly one missing dependency: **`libamdhip64.so.6 => not found`**. Its ELF `NEEDED` entry explicitly names that soname; its RUNPATH is `$ORIGIN`. Other reported dependencies, including the bundled OIDN core, C++ runtime, C runtime, math, gcc, dl and pthread, resolved. `ldd` on the CUDA module resolved every dependency, including `libcuda.so.1`; there were **no `not found` entries** for CUDA.

Installed HIP runtime names found in the checked locations:

| Location | Names |
|:---|:---|
| `/opt/rocm/core-10.1/lib` | `libamdhip64.so` → `libamdhip64.so.7` → `libamdhip64.so.7.16.26385-0000000` |
| System library path (`/lib/x86_64-linux-gnu`, also visible under `/usr/lib/x86_64-linux-gnu`) | `libamdhip64.so.5` → `libamdhip64.so.5.7.31921` |

The ROCm tree, `ldconfig` cache and standard library directories were checked read-only; no `libamdhip64.so.6` appeared. A different major soname is not assumed ABI-compatible. No symlink, copy, installation or download was made.

## OIDN verbose direct check

One direct one-frame HIP03 Blender render, report-0007 locks/guards/SafetyWatch wrapper, frozen GPU-request scene, `--debug-cycles` and process-local `OIDN_VERBOSE=4`; `LD_LIBRARY_PATH` and HIP visibility variables were unset. Selected render device was exact BDF 03, and GPU denoising was requested. Exit **0**, render call **0.412 s**, sampled peak HIP03 total VRAM use **1,661,915,136 bytes**. Relevant diagnostic lines:

```text
Loaded module: 'libOpenImageDenoise_device_cuda.so.2.3.3'
Device ... CUDA ... supports OpenImageDenoise.
HIPEW initialization succeeded
Added device "AMD Radeon AI PRO R9700" ... 0000:03:00
Added device "AMD Radeon AI PRO R9700" ... 0000:07:00
Loaded module: 'libOpenImageDenoise_device_cpu.so.2.3.3'
Intel(R) Open Image Denoise 2.3.3
  Device    : AMD Ryzen 9 9950X 16-Core Processor
    Type    : CPU
Path tracing on: AMD Radeon AI PRO R9700 (HIP) [HIP_AMD Radeon AI PRO R9700_0000:03:00]
Denoising on: AMD Ryzen 9 9950X 16-Core Processor (CPU) (6 threads) [CPU]
```

The logs identify both HIP render devices and the CUDA OIDN support, but show no loaded HIP OIDN module, no OIDN HIP physical-device list and no explicit HIP module-load error. HIP path tracing succeeds because Cycles can initialize its HIP runtime independently; that does not resolve the HIP OIDN module's separately linked `.so.6` dependency.

## Implications and checks

A compatible HIP runtime with the exact required soname, correctly resolved for the OIDN HIP module, or a separately validated Blender/OIDN build linked against the installed HIP runtime would be required to test GPU denoising further. Merely setting `LD_LIBRARY_PATH` cannot locate a library absent from the checked installation; no claim is made that supplying a `.so.6` would by itself guarantee compatibility or GPU support. HIP07 conditional testing was not run because no compatible existing library was available and task 4 could not succeed under the constraints.

Local wheel build succeeded and **165 host tests passed** in the existing installed environment (script-based tests can invoke checkout scripts). The single direct Blender process exited 0 and its recorded PID was absent; no matching kernel fault signals appeared in the read-only post-run check, which is not proof of health. No memory pressure was induced. Raw logs and copied diagnostic wrapper are retained only in `out/handoff-0008/`.
