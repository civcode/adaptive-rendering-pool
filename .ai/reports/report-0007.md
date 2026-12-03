# Report 0007 — HIP GPU denoising visibility investigation

**Status: Complete; neither visibility setting enabled HIP GPU denoising in the direct checks.** No ARP runtime, system, driver, ROCm or Blender installation changes; no merge. The root cause beyond Blender not advertising OIDN support for the HIP devices remains unconfirmed. As required, stopped after the direct checks: conditional ARP runs and their image comparison were not performed. Local scripts, logs, samples and images are in `out/handoff-0007/`.

## Identification

Blender 4.5.17 LTS, bundled OIDN 2.3.3, ROCm 10.1.0; reused the byte-matched report-0006 installed phase-c environment and read its frozen GPU-request scene without editing it. Default HIP ordinal mapping was measured using HIP `hipGetDeviceCount` and `hipDeviceGetPCIBusId`; `rocminfo` supplied gfx and ROCR UUID. `HIP_VISIBLE_DEVICES=0,1` and `ROCR_VISIBLE_DEVICES=0,1` were separately checked to expose exactly the two dedicated devices, retaining those HIP ordinal mappings.

| HIP / ROCR GPU index | BDF | Device | gfx | ROCR UUID from rocminfo |
|---:|:---|:---|:---|:---|
| 0 | 0000:03:00.0 | R9700 | gfx1201 | `GPU-e39306ee46993aad` |
| 1 | 0000:07:00.0 | R9700 | gfx1201 | `GPU-2f182f01261ba30b` |
| 2 | 0000:7e:00.0 | integrated Radeon | **gfx1036** | `GPU-XX` (not a usable UUID) |

Default Blender Cycles HIP enumeration showed 03, 07, 7e in this order; both filtered environments showed only 03 and 07. The hypothesis that the iGPU here is RDNA 3.5 was incorrect: the observed gfx id is gfx1036. GPU UUIDs and indices are runtime-local mappings, not universal identifiers. AMD documents ROCR index/UUID selection and HIP index selection in its [ROCm environment-variable documentation](https://rocm.docs.amd.com/en/latest/reference/environment-variables/).

## Direct Blender checks

Each fresh direct background Blender process loaded the report-0006 GPU-request scene, set Cycles HIP and enabled only the exact HIP03 BDF, rendered one frame with 640×360, 8 samples and 6 threads, and used `--debug-cycles`. Before launching, a local wrapper acquired the existing ARP and legacy pool locks, enforced the reviewed 1024 MiB reserve, 4096 MiB host-RAM floor and 80% host CPU launch threshold, and monitored the existing SafetyWatch signals read-only. Environment changes applied only to the process and descendants. Results:

| Environment | Visible HIP devices | Exit | Render call s | Debug denoiser s | CPU busy cores sample | Sampled peak HIP03 VRAM used B |
|:---|:---|---:|---:|---:|---:|---:|
| Default | 03, 07, 7e | 0 | 0.404 | 0.302870 | 2.84 | 1,661,915,136 |
| `HIP_VISIBLE_DEVICES=0,1` | 03, 07 | 0 | 0.406 | 0.303544 | 2.78 | 1,661,915,136 |
| `ROCR_VISIBLE_DEVICES=0,1` | 03, 07 | 0 | 0.404 | 0.302430 | 2.90 | 1,661,906,944 |

The CPU values are **one 0.5-second process sample each**, covering startup/render/exit rather than steady state; they are not directly comparable to report 0006's after-first-frame medians. VRAM is sampled total device use, not isolated OIDN memory. The worker's GPU request remained enabled in each check.

All three `--debug-cycles` logs explicitly said:

```text
Path tracing on: AMD Radeon AI PRO R9700 (HIP) [HIP_AMD Radeon AI PRO R9700_0000:03:00]
Denoising on: AMD Ryzen 9 9950X 16-Core Processor (CPU) (6 threads) [CPU]
Denoiser:
  Type: OpenImageDenoise
```

In each log Blender announced that the NVIDIA CUDA device supports OpenImageDenoise, but did **not** make that support announcement for either HIP device, even when the iGPU was hidden. No HIP OIDN errors, crashes, hangs or explicit cause were logged. Thus both environment variables successfully hid the iGPU but **did not change the denoiser decision**. These direct logs provide stronger evidence of actual CPU denoising than report 0006's indirect inference.

For context, the matching [Blender 4.5.17 HIP device source](https://raw.githubusercontent.com/blender/blender/v4.5.17/intern/cycles/device/hip/device.cpp) sets HIP OIDN support only after its architecture and OIDN support predicates pass; the [architecture allowlist](https://raw.githubusercontent.com/blender/blender/v4.5.17/intern/cycles/device/hip/util.h) includes gfx1201. The log does not reveal which build-time or runtime condition prevented support here, so no particular failed predicate or build defect is claimed. The visibility hypothesis is not supported by this test; do not adopt either setting as a fix based on this evidence. A routine source-page fetch through Blender's site returned HTTP 403; the matching official GitHub source above was accessible.

## Validation and safety

Local package build succeeded; **165 host tests passed** in the existing venv with installed `arp` imported first (script-based tests can invoke checkout scripts). The three direct Blender processes exited 0 and their recorded PIDs were absent on inspection. No matching kernel safety signal appeared in the read-only post-run check; this is not proof of system health. No memory pressure was induced, and no active locks or unrelated processes were manipulated. The three hardware cases used about 3 s of process time, within budget. Per the handoff's stop condition, ARP confirmation runs, an ARP supervisor-probe check under the variables, and image comparison were **not run**, because neither variable worked. No GPU-denoise output exists to validate for HIP.
