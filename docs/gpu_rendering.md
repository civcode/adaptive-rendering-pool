# Headless Cycles GPU rendering

For fresh parallel jobs use [standalone Adaptive Rendering Pool](elastic_gpu_workers.md):
`scripts/adaptive-rendering-pool.py --help`. ARP explicitly selects HIP and OptiX
workers by exact PCI BDF and live capacity, not Strata state. Its defaults include
512 vendor-unit minimum free VRAM (AMD MB / NVIDIA MiB), a separate scene-specific
learned demand and 512 MiB default reserve. These are launch guards, not reservations. No
CPU renderer, fallback, encoding or resume is available in ARP.

Blender 4.5.17 LTS was tested natively on each Radeon HIP device and the RTX
4070 Ti SUPER OptiX backend. [Report 0021](../.ai/reports/report-0021.md) documents
mixed-device ARP validation. Eevee isolation and the distinct Cycles CUDA backend
remain unverified. Older Strata-dependent selection and CPU+GPU budget controllers
are historical; see [historical reproduction](../scripts/README.md#retired-drivers).
Linux CPU scheduling is inherited, without reserved cores or an aggregate grant cap.

## Safety

- Inspect current `nvidia-smi`, `nvidia-smi --query-compute-apps=pid,process_name,used_gpu_memory --format=csv`, `amd-smi process --general`, `amd-smi metric --mem-usage --temperature`, and `free -h` immediately before use; identify other graphics/compute activity and never interrupt it. Device telemetry may not show every external process. Permission is not a reservation.
- The independent single-device preview command requires `--approve-dedicated`, exact function-0 PCI BDF and positive vendor-unit `--min-free`. The 4096 MB/MiB example below is conservative for the tested synthetic stills, **not** a guaranteed bound or a real-scene estimate. Measure the actual scene's memory and leave headroom. AMD reports decimal MB and NVIDIA MiB; free VRAM is only a snapshot, not an allocation or workload reservation. The script checks before device initialization and before each frame, but does not police external workloads or hardware faults.
- Monitor hardware during work and stop cooperatively on the signals in `.ai/PROJECT.md`. Do not use force-killing timeouts; there is no arbitrary GPU timeout. Do not change drivers or host settings. Verify exit status, actual enabled-device log, image and telemetry; an enumerated device alone is not proof of GPU execution.

## Tested synthetic invocation

The example retains the four-thread settings for reproduction of handoff 0002. Use these fixed settings only for controlled standalone reproduction. For new parallel jobs use the standalone ARP above.

Run from the checkout; `output/m1_1` is an existing read-only legacy fixture and its external generated textures must remain accessible. New outputs go in `out/`:

```sh
blender -b output/m1_1/synthetic_showcase.blend --threads 4 --python-exit-code 1 \
  --python scripts/render_synthetic.py -- \
  --device hip --approve-dedicated --bdf 0000:03:00.0 --min-free 4096 \
  --threads 4 --samples 16 --width 1920 --height 1080 --denoise off \
  --start 55 --end 150 --step 95 --output out/handoff-0002/example
```

This selects one HIP device, disables all other Cycles devices including CPU, logs effective sampling/denoising and selects frames 55 and 150. Use `0000:07:00.0` for the other Radeon or `--device optix --bdf 0000:04:00.0` for the NVIDIA; thresholds have different vendor units. This independent tool also supports explicit `--device cpu`; ARP does not. CUDA is exposed as an option but not render-tested. Blender IDs lack PCI function, so nonzero functions are rejected rather than guessed. Denoising defaults to the scene setting unless `--denoise on` or `off` is specified; adaptive sampling stays at the scene setting and is logged.

The script numbers output images from `preview_0000.png` for **each process**, not by scene frame. Concurrent workers must use separate output directories and a downstream frame mapping; otherwise files collide. Two independent HIP workers on disjoint synthetic frames improved this small, startup-inclusive test, but VRAM is not pooled and resource contention and different real scenes can change the result. Use concurrent workers only after independent tests and a fresh workload/safety check.

For a real-data preview, replace the `.blend`, frame range and output directory above with the actual produced scene and allocated archive path. Single-Radeon real-data rendering was verified in handoff 0003; dual-HIP real-scene preview completed in handoff 0006. See report 0006 and next_development.md for measurements and review caveats. Keep chronological source scope to indices 0–499, retain original textures for exact features, and validate memory, isolation and output on the real scene first. See Blender's [Cycles GPU manual](https://docs.blender.org/manual/en/4.5/render/cycles/gpu_rendering.html) for backend constraints and the [AMD SMI CLI](https://rocm.docs.amd.com/projects/amdsmi/en/latest/how-to/amdsmi-cli-tool.html) for monitoring semantics.
