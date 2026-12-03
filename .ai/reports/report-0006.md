# Report 0006 — GPU denoising study

**Status: Complete.** With this Blender/OIDN build and synthetic scene, the OptiX render worker's GPU-denoising request behaves like GPU denoising; the HIP workers' requests behave like CPU fallback. The latter is an inference from observed performance and CPU use, not an explicit fallback message. No ARP runtime or helper changes were needed; no merge performed. Evidence is retained in `out/handoff-0006/`.

## Setup

Blender **4.5.17 LTS** bundles versioned OpenImageDenoise **2.3.3** libraries, including HIP, CUDA and CPU device libraries. Blender's HIP device enumeration reported both R9700 devices by name and BDF but did not print their gfx architecture; read-only `rocminfo` reported **gfx1201** for both dedicated R9700s. AMD SMI 27.1.0, ROCm 10.1.0; NVIDIA RTX 4070 Ti SUPER on OptiX. The integrated GPU stayed disabled.

Reused the report-0005 phase-c installed environment after all 20 ARP Python/package-data files byte-matched this branch's `arp/` at `83d216573bc0ab00336f058b753704790bb02f5d` and `arp/` matched `8083f6f`. A local wheel build succeeded (SHA256 `868ec1d8ea34296bab839ca2f5bbdd1001555d9c9ceac85c7d8866343dcfe153`); **165 tests passed** in the existing venv with installed `arp` imported first. Script-based tests can invoke checkout scripts.

Copied the frozen generic scene and texture into this handoff archive. Helper-generated CPU and GPU scene copies were reopened in background Blender and verified as OpenImageDenoise with `use_denoising=True` and `denoising_use_gpu=False`/`True` respectively. SHA256: input scene `201d0143348b6a0ccef91d673ec4fda94cc08d24f4de45f87da006933949b925`; CPU copy `ca6d2e4491a139751467f09acba88019f4a4715acb1eb3df82e65ad281100ac8`; GPU copy `4f7c304a9b6a0de622ed365b2f56dd0c59def61fd2f7a0f244f5049fd1805a38`. Original inputs were not modified. All runs used the reviewed policy, one selected GPU/worker, frames 1–120, 640×360, 8 samples, `--denoise scene`; worker manifests confirmed denoising enabled. ARP does not expose a `--debug-cycles` pass-through, so it was not added.

## Results

All six runs completed, supervisor and worker exit 0, 120/120 rendered and decoded, worker final status `stopped`. Busy cores are valid half-second worker samples strictly after the first validated frame; the short OptiX GPU run has only 14 such samples. VRAM columns are the supervisor's sampled `observed_worker_peak_bytes` and `final_required_worker_bytes` for the selected GPU, in bytes; observed peak includes the supervisor's startup-device-delta measurement and is not an instantaneous denoiser allocation.

| Run | Render FPS | After-first FPS | Busy cores median / max (n) | Observed VRAM peak B | Required VRAM B |
|:---|---:|---:|:---|---:|---:|
| HIP03 CPU | 2.4134 | 2.7962 | 5.085 / 5.515 (84) | 1,601,990,656 | 1,762,189,722 |
| HIP03 GPU request | 2.4227 | 2.8156 | 5.059 / 5.498 (83) | 1,602,007,040 | 1,762,207,744 |
| OptiX04 CPU | 2.4560 | 2.8065 | 5.114 / 5.502 (83) | 1,634,729,984 | 1,798,202,983 |
| OptiX04 GPU request | 8.7578 | 15.7684 | 0.994 / 1.065 (14) | 1,747,976,192 | 1,922,773,812 |
| HIP07 GPU request | 2.4047 | 2.7844 | 5.033 / 5.453 (84) | 1,601,994,752 | 1,762,194,228 |
| HIP03 GPU request repeat | 2.4181 | 2.8024 | 5.095 / 5.495 (83) | 1,601,998,848 | 1,762,198,733 |

Every worker log mentioned “Loading denoising kernels”; none named the denoiser or device, nor contained an explicit fallback, OIDN error or warning. The phase-0005 denoise-off reference runs had render-phase FPS **9.3291 HIP03 / 9.8751 OptiX04**, after-first FPS **19.8329 / 19.8443**, and median worker busy cores **1.062 / 0.930**.

## Image check

Compared decoded 8-bit RGB output for frames 1, 60 and 120, PSNR in dB and maximum absolute channel difference in 0–255 units:

| Backend | Frame | CPU vs GPU-request PSNR / max | CPU vs off PSNR / max | GPU-request vs off PSNR / max |
|:---|---:|:---|:---|:---|
| HIP03 | 1 | 91.475 / 1 | 46.765 / 34 | 46.765 / 34 |
| HIP03 | 60 | 91.613 / 1 | 46.612 / 31 | 46.612 / 31 |
| HIP03 | 120 | 92.055 / 1 | 46.612 / 31 | 46.612 / 31 |
| OptiX04 | 1 | 60.282 / 1 | 46.765 / 34 | 46.761 / 34 |
| OptiX04 | 60 | 60.707 / 1 | 46.623 / 31 | 46.608 / 31 |
| OptiX04 | 120 | 60.707 / 1 | 46.623 / 31 | 46.608 / 31 |

The GPU-request images closely match the enabled CPU-denoised references and differ substantially more from the corresponding report-0005 denoise-off output; together with the verified scene setting and worker manifest, this supports that denoising was applied, not simply raw noisy output. This does not independently prove denoiser device identity or general image quality. The animation becomes static after frame 24.

## Conclusions and cost

- **HIP03 and HIP07:** GPU requested but CPU-like throughput (2.40–2.42 render FPS), about five busy cores, and essentially unchanged sampled VRAM versus HIP03 CPU. HIP03 repeat agrees. This strongly indicates CPU fallback on both R9700s in this configuration, but there is no explicit log confirmation and the reason is not established. We cannot estimate a HIP GPU-denoise cost because GPU execution was not established.
- **OptiX04:** GPU request produced 8.7578 render FPS, roughly one busy core, and a sampled observed VRAM peak about **113 MB** higher than the CPU variant, versus 2.4560 FPS and five busy cores with CPU requested. This is strong indirect evidence that GPU denoising is in effect; the worker log does not identify which OIDN GPU device backend ran. It does not show behavior for HIP render workers or prove all configurations supported.
- On this particular workload, the reciprocal render-FPS difference from the report-0005 OptiX denoise-off run is approximately **12.92 ms/frame** (1/8.7578 − 1/9.8751); after-first FPS gives approximately **13.03 ms/frame**. These are descriptive estimates across single runs, not a pure kernel timing or isolated CUDA post-process cost; startup, scene, synchronization, frame I/O and transfers may differ. They do not establish that a separate CUDA post-process would be beneficial. HIP GPU-request minus HIP denoise-off is about 306 ms/frame by render FPS, but represents CPU-like fallback, not GPU cost.

Six hardware runs consumed approximately **265 s**, within the 10-minute budget; none of the requested checks was omitted. No capacity refusals, unconfirmed releases or reported telemetry gaps; no induced memory pressure. All recorded worker PIDs were absent on exit. No matching kernel safety signal appeared in the read-only post-run check; this is not proof of system health.
