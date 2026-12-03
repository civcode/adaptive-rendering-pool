# Adaptive Rendering Pool (ARP)

ARP is a resource-adaptive GPU rendering engine for Blender Cycles on Linux. It schedules complete frames across AMD HIP and NVIDIA OptiX devices, learns worker VRAM demand, admits workers using live resource measurements, and validates completed outputs.

## Status: extracted reference implementation

This is the initial extraction from the validated Visual Odometry Showcase ARP implementation, not yet a portable standalone release. The original source structure and rendering behavior are intentionally retained. The source revision `ba07634afaef858ef1113ae7d48c312be36fb2a1` was validated on the original workstation: 298 tests passed in the full source repository; 48/48 native frames completed across two HIP GPUs and one OptiX GPU. Those results are not an execution of this repository's extracted test subset.

See [source provenance](PROVENANCE.json) for the frozen source commit, tree, original file SHA256 values and Git blob mappings. All selected Python modules, scripts, tests and technical documents match their source blobs. The historical example hardware policy has personal absolute paths replaced by placeholders. Some imported documents reference the private source repository's historical tools and reports, which are intentionally not included here.

## Requirements

- Linux with procfs/sysfs, supported GPU drivers and vendor telemetry tools (including `nvidia-smi` for NVIDIA).
- Blender 4.5 LTS (validated upstream with 4.5.17), Cycles with supported HIP/OptiX devices.
- Host Python 3 (validated upstream with 3.12.3) and Pillow for PNG validation.

**Before rendering:** review `config/render_policy.json`. Its PCI addresses and enabled/disabled devices are a historical example, not automatic GPU discovery. Select a local policy appropriate to your actual devices. Optional inference-observation paths are placeholders. Do not start a second pool concurrently with the original showcase pool; the inherited lock is intentionally preserved for mutual exclusion. All existing safety guards remain in effect.

From the repository root, inspect the interface:

```bash
python3 scripts/adaptive-rendering-pool.py --help
```

With a locally reviewed policy and supported Blender scene:

```bash
python3 scripts/adaptive-rendering-pool.py \
  --config config/render_policy.json \
  --scene scene.blend --output-dir out/render --frames 1-240 --dry-run
```

Omit `--dry-run` only after reviewing the dependency inventory and GPU candidates. Alternatively, supply a JSON job file with `--job-config`. New jobs require a fresh output directory. Default VRAM reserve is 512 MiB, worker estimate is learned (zero hint), and the host RAM minimum is 4096 MiB.

## Technical documentation

- [Worker admission and configuration](docs/elastic_gpu_workers.md)
- [Supported Blender dependencies](docs/arp_assets.md)
- [NVIDIA identity and recovery](docs/nvidia_arp_telemetry.md)
- [GPU preflight and historical context](docs/gpu_rendering.md)

The selected regression tests are under `tests/`. Run them locally with `python3 -m unittest discover -s tests`. No GitHub Actions workflow is included. Standalone test execution and native validation are pending.

## License

No license has been selected. Public visibility does not grant an open-source license.
