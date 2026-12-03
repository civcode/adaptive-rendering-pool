# Adaptive Rendering Pool (ARP)

ARP is a project-independent, resource-adaptive GPU rendering engine for Blender Cycles on Linux. It distributes complete frames across AMD HIP and NVIDIA OptiX devices, learns worker VRAM demand, admits workers using live CPU and GPU resource measurements, and validates every completed frame.

## Status

Development snapshot, not yet a hardware-validated standalone release. The rendering engine was extracted from a source revision validated on a mixed HIP/OptiX workstation. [PROVENANCE.json](PROVENANCE.json) records the historical source commit, original hashes, and initial extraction mappings. These mappings describe the extraction commit, not the current refactored files. The original source repository's 298 tests and 48 native frames are historical validation evidence; standalone native verification is still required.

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

Use a new policy filename to avoid overwriting an existing configuration. Discovery enumerates vendor-reported PCI identities without loading a scene or spawning workers. All candidates start **disabled**; confirm each intended device has dedicated memory and supports the corresponding Cycles backend, then set its `enabled` field to `true`. A missing vendor tool does not prevent enumeration of the other vendor. Enumeration does not prove render compatibility or available resources; dry-run and native worker checks still apply. The generic shipped policy contains no preselected hardware. You can place your reviewed policy at `~/.config/arp/render_policy.json` (or `$XDG_CONFIG_HOME/arp/render_policy.json`) for subsequent jobs, or pass `--config` explicitly.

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

CLI overrides job JSON; job JSON overrides policy defaults. Default worker grant is 6 CPU threads, ceiling 3 workers per device, reserve 512 MiB, RAM floor 4096 MiB, and output FPS metadata 30. A zero VRAM estimate enables learned demand. All existing resource guards are retained.

## Documentation

- [Worker admission and configuration](docs/elastic_gpu_workers.md)
- [GPU discovery, preflight and safety](docs/gpu_rendering.md)
- [Supported Blender dependencies](docs/arp_assets.md)
- [NVIDIA identity and recovery](docs/nvidia_arp_telemetry.md)
- [Migration from the extracted baseline](docs/migration.md)

## Validation

From the repository root, run `OPENBLAS_NUM_THREADS=1 OMP_PROC_BIND=false python3 -m unittest discover -s tests`. Tests use simulated GPU inventories and worker processes rather than the local GPU policy. Run builds and tests locally; no GitHub Actions workflow is included. Native validation of the standalone package on actual HIP and OptiX hardware is a separate step.

## License

No license has been selected. Public visibility does not grant an open-source license.
