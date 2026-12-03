# Handoff 0006 — Study: GPU denoising on HIP (R9700) and OptiX

## Tier
2 — measurement study with a ready helper script; no ARP runtime changes.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault; never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Decide whether Blender 4.5.17 can run OpenImageDenoise on the GPU for HIP (R9700, RDNA4) and for OptiX (RTX 4070 Ti SUPER) inside ARP workers. If it can, say what it costs and gains compared with CPU denoising. The study prepares two Human User decisions:
1. how ARP should select the denoising device;
2. whether a separate CUDA denoising post-process is worth building.

Do not merge anything into `main` (Human User decision 2026-12-03).

## Context
Report 0005: the synthetic scene saves `denoiser='OPENIMAGEDENOISE'`, `denoising_use_gpu=False`, and the ARP worker never sets the device. With one worker on one GPU, denoising cut FPS from about 9.3–9.9 to 2.4 and raised busy cores from about 1 to 5 on both backends, which indicates CPU denoising. Upstream background, not verified here: OpenImageDenoise 2.3.3 added AMD RDNA4 GPU support, and Blender 4.2 enabled OIDN on AMD GPUs. Which OIDN version Blender 4.5.17 bundles is unknown.

New helper: `experiments/denoise/scene_variant.py` saves a copy of a scene with OIDN and an explicit `denoising_use_gpu` value. It never overwrites its input and prints the saved settings. It has not been run in Blender yet. Fix ordinary defects in it if needed.

## Tasks
1. Sync `fix/denoise` at the transferred commit. Use the report 0005 phase-c venv if it matches this branch's runtime (`arp/` is identical to `fix/phase-c` at `8083f6f`); otherwise build a fresh one.
2. Record the OpenImageDenoise version Blender 4.5.17 bundles (for example the versioned `libOpenImageDenoise*` file names in the Blender installation), and the HIP architecture Blender reports for the R9700 (gfx id).
3. From the report 0004/0005 synthetic scene copy, create two variants with the helper in `out/handoff-0006/`: `scene-gpu.blend` (`--gpu on`) and `scene-cpu.blend` (`--gpu off`). Never edit the original or the 0005 copy.
4. Six fresh ARP runs, frames 1–120, 640×360, 8 samples, `--denoise scene` (so the variant's saved setting applies; check the worker logs or settings to confirm denoising stays enabled), one worker on one GPU:
   - HIP03 (`--gpu-worker-limits 0000:03:00.0=1`): cpu variant, gpu variant
   - OptiX04 (`--gpu-worker-limits 0000:04:00.0=1`): cpu variant, gpu variant
   - HIP07 (`--gpu-worker-limits 0000:07:00.0=1`): gpu variant only. This checks the second R9700 behaves the same.
   - One HIP03 gpu-variant repeat, run last.

   Add `--debug-cycles` only if ARP can pass it through without code changes; otherwise rely on the measures below.
5. Per run report: exit status; render-phase FPS and FPS after first frame (manifest `throughput`); worker busy cores median and max after the first frame (`cpu-samples.jsonl`); learned per-worker VRAM (`observed_worker_peak_bytes` and `final_required_worker_bytes` in the manifest); any denoiser or OIDN lines in the worker log, especially errors or fallback messages.
6. **Image check:** for HIP03 and OptiX04, compare the gpu-variant frames with the cpu-variant frames of the same frame IDs (for example PSNR and maximum absolute pixel difference over frames 1, 60, 120). Confirm frames are denoised and not raw noise, for example against one `--denoise off` frame. GPU and CPU OIDN are not expected to be bit-identical.
7. **Conclusion per backend:**
   - GPU denoising is in effect: busy cores fall back near the denoise-off level, FPS rises well above 2.4, VRAM rises.
   - CPU fallback: about 5 busy cores and about 2.4 FPS persist.
   - Failure: errors or an incomplete run.

   Also estimate the per-frame GPU denoise cost from the FPS difference to report 0005's denoise-off runs (same scene and settings). This sizes a possible CUDA post-process.

## Constraints
No changes to `arp/`. You may fix `experiments/denoise/scene_variant.py` and add analysis scripts under `experiments/denoise/`. No system, driver or policy changes; no induced memory pressure. Run outputs in `out/handoff-0006/` only. Commit sanitized results (for example `experiments/denoise/results-0006.json`) if useful.

## Hardware Test Budget
10 minutes of active hardware runs (PROJECT default). Priority: HIP03 cpu/gpu, OptiX04 cpu/gpu, image check, then HIP07 and the repeat.

## Completion Criteria
- OIDN version and HIP gfx id recorded.
- The four core runs (HIP03 and OptiX04, cpu and gpu variants) completed and reported, with a per-backend conclusion.
- Image check reported.
- No owned processes remain.

## Reporting
Environment (Blender, OIDN, gfx id). Run table. Image check. Per-backend conclusion with evidence and uncertainty. Estimated GPU denoise cost per frame. Checks not run.
