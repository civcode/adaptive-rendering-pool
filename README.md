# Adaptive Rendering Pool (ARP)

<p align="center"><img src="docs/assets/arp-banner.svg" width="100%" alt="ARP: frames flow from a queue into the adaptive core, which spreads them across worker slots on AMD HIP and NVIDIA OptiX GPUs and outputs validated frames; resource feedback from the GPUs adapts the worker count. Observe, render, adapt."></p>

ARP is a project-independent, resource-adaptive GPU rendering engine for Blender Cycles on Linux. It distributes complete frames across AMD HIP and NVIDIA OptiX devices, learns worker VRAM demand, admits workers using live CPU and GPU resource measurements, and validates every completed frame.

## Status

Development snapshot 0.2.0.dev0, validated natively on one Linux workstation with two AMD HIP GPUs and one NVIDIA OptiX GPU (Blender 4.5.17 LTS, HIP runtime 6.4.4). 260 host regression tests use simulated GPUs and workers. Each feature below was exercised natively by the Coding Agent in numbered handoffs; the reports under [.ai/reports](.ai/reports) hold the measurements and their limits. This is not a production release or a claim of compatibility with all GPUs.

Since 0.1.0.dev0:

- **Batch scheduling and a MiB interface** for all memory settings (reports 0002–0005).
- **GPU denoising** with an explicit denoise device and an optional dedicated HIP runtime ([denoising](docs/denoising.md); reports 0006–0010).
- **Round admission:** extra workers start in synchronized rounds on every GPU still growing. A worker stays only if its GPU's most precise signal (frame rate, power or utilization) rises at least 4%. Pool throughput must follow, and 20 s measurement windows are used (reports 0011–0024).
- **Parallel starts** across GPUs for elastic and fixed layouts, with a host RAM rule learned from the first warm worker (reports 0017, 0023).
- **Host CPU guards:** a rolling 80% gate, plus a projected-headroom check before each start and each round. CPU utilization only, no temperature (reports 0023–0024).
- **Supervisor scaling:** incremental frame ledger, background frame verification, loop timing (reports 0020–0022).
- **Job profiles:** a complete run stores its converged layout. The next run of the same job (or of a `_vN` version of its file) starts that layout directly after a resource preflight. Converged GPUs keep their count; others continue rounds (report 0024).
- **Run dataset (experiment, on by default, local only):** every run writes a JSON record of scene features, measurements and the converged layout. See [below](#run-dataset) (reports 0025–0026).

Known limits: one workstation and a few scenes; the preflight shrink and storage stop are host-tested only; amdgpu logs non-fatal `svm_range_restore_work` warnings with more than three workers per AMD card on this machine; one simulated lifecycle test is timing-sensitive under heavy load. [PROVENANCE.json](PROVENANCE.json) records historical extraction mappings, not hashes of the current files.

## Install

Linux, Python 3.11+, Pillow, Blender 4.5 LTS, and supported GPU drivers/vendor telemetry tools (`amd-smi` and/or `nvidia-smi`) are required. ARP does not install or modify drivers, alter system configuration or reserve CPU cores. For isolation, use a virtual environment:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
arp --help
```

The `arp` console script and `python -m arp` are equivalent. The source-tree wrapper `python3 scripts/adaptive-rendering-pool.py` remains available.

## First run: discover and review local devices

```sh
arp --discover-devices > render-policy.json
vi render-policy.json
```

Use a new policy filename to avoid overwriting an existing configuration. Discovery enumerates vendor-reported PCI identities without loading a scene or spawning workers. All candidates start **disabled**; confirm each intended device has dedicated memory and supports the corresponding Cycles backend, then set its `enabled` field to `true`. All memory settings, including the per-device `min_free_mib` floor, are binary MiB for every vendor. A missing vendor tool does not prevent enumeration of the other vendor. Enumeration does not prove render compatibility or available resources; dry-run and native worker checks still apply. The generic shipped policy contains no preselected hardware. You can place your reviewed policy at `~/.config/arp/render_policy.json` (or `$XDG_CONFIG_HOME/arp/render_policy.json`) for subsequent jobs, or pass `--config` explicitly.

## Render

With a trusted supported `.blend` scene, a fresh output directory and a reviewed device policy:

```sh
arp --config render-policy.json \
  --scene scene.blend --output-dir out/render --frames 1-240 --dry-run
```

Review the reported dependency inventory and GPU candidates. Remove `--dry-run` to render. Jobs are not resumed, and no CPU rendering or fallback is used. Alternatively, prepare a JSON job file (paths relative to that file):

```json
{
  "schema_version": 1,
  "scene": "scene.blend",
  "output_dir": "out/render",
  "frames": "1-240",
  "samples": 16
}
```

```sh
arp --config render-policy.json --job-config render-job.json
```

CLI overrides job JSON; job JSON overrides policy defaults. Default worker grant is 6 CPU threads, ceiling 8 workers per device, VRAM reserve 512 MiB per GPU, extra workers added in synchronized rounds and kept only if the GPU's most precise signal (frame rate, power or utilization) rises at least 4%, workers start in parallel across GPUs, RAM floor 4096 MiB, and output FPS metadata 30. A zero VRAM estimate enables learned demand. All existing resource guards are retained.

## Run dataset

ARP is also a data-collection experiment: can the converged worker layout of a scene that was never rendered be predicted from the scene itself and a short probe? For that, **every run writes a local record** to `~/.local/state/arp/dataset/`. Records hold scene features from a read-only background Blender scan (counts and sizes of geometry, images, materials and lights; render settings; frame evaluation time), host and GPU models, the measurements and the converged layout. They contain no scene content and no paths. Nothing is sent anywhere. `python -m arp.run_dataset sqlite` builds a local SQLite file for analysis. To opt out, use `--dataset off`, or set `arp.dataset_scene_scan: false` to keep records without the scan. Every 5th run of a job reconverges from scratch for independent measurements (`arp.profile_reconverge_every`, 0 disables). Concept: [docs/proposals/run_dataset_ml.md](docs/proposals/run_dataset_ml.md).

## Documentation

- [Lessons learned](docs/lessons_learned.md)
- [Worker admission and configuration](docs/elastic_gpu_workers.md)
- [GPU discovery, preflight and safety](docs/gpu_rendering.md)
- [Supported Blender dependencies](docs/arp_assets.md)
- [NVIDIA identity and recovery](docs/nvidia_arp_telemetry.md)
- [Denoising device and a dedicated HIP runtime](docs/denoising.md)
- [Migration from the extracted baseline](docs/migration.md)
- [Job profiles (concept and decisions)](docs/proposals/job_profiles.md)
- [Run dataset experiment (concept and decisions)](docs/proposals/run_dataset_ml.md)

## Validation

From the repository root, run `OPENBLAS_NUM_THREADS=1 OMP_PROC_BIND=false python3 -m unittest discover -s tests`. Tests use simulated GPU inventories and worker processes rather than the local GPU policy. Run builds and tests locally; no GitHub Actions workflow is included. Native validation of the installed package on HIP and OptiX began in [report 0001](.ai/reports/report-0001.md) and continued through report 0026. Other hardware, native OOM recovery and active-workload coexistence remain unverified; the throughput comparisons in the reports are single descriptive runs, not benchmarks.

## License

Copyright (C) 2026 Christian Roth.

This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version. It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See [LICENSE](LICENSE) for the full text.

ARP's worker and scene scanners run inside Blender and use its Python API; Blender asks that such scripts be published under a GPL-compatible license. Renders you produce with ARP are yours and are not covered by this license.
