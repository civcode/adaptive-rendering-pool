# Adaptive Rendering Pool (ARP)

ARP is a project-independent, resource-adaptive GPU rendering engine for Blender Cycles on Linux. It distributes complete frames across AMD HIP and NVIDIA OptiX devices, learns worker VRAM demand, admits workers using live CPU and GPU resource measurements, and validates every completed frame.

## Status

Development snapshot 0.1.0.dev0, validated natively on one Linux mixed HIP/OptiX workstation (Blender 4.5.17 LTS). At code revision `86d2115f7171248d859fb779e31d527ea16e2ab6`, the Coding Agent reported 159 passing regression tests, an installed-wheel run outside the checkout, 24 independent synthetic frames and 48 reference-scene frames verified with clean worker exits. See [validation](docs/validation.md) and [report 0001](.ai/reports/report-0001.md). This is not a production release or a claim of compatibility with all GPUs. [PROVENANCE.json](PROVENANCE.json) records historical extraction mappings, not hashes of the current refactored files.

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

## Documentation

- [Worker admission and configuration](docs/elastic_gpu_workers.md)
- [GPU discovery, preflight and safety](docs/gpu_rendering.md)
- [Supported Blender dependencies](docs/arp_assets.md)
- [NVIDIA identity and recovery](docs/nvidia_arp_telemetry.md)
- [Denoising device and a dedicated HIP runtime](docs/denoising.md)
- [Migration from the extracted baseline](docs/migration.md)

## Validation

From the repository root, run `OPENBLAS_NUM_THREADS=1 OMP_PROC_BIND=false python3 -m unittest discover -s tests`. Tests use simulated GPU inventories and worker processes rather than the local GPU policy. Run builds and tests locally; no GitHub Actions workflow is included. Native validation of the installed standalone package on HIP and OptiX was completed in [handoff 0001](.ai/reports/report-0001.md). Other hardware, native OOM recovery, active-workload coexistence and throughput comparisons remain unverified.

## License

No license has been selected. Public visibility does not grant an open-source license.
