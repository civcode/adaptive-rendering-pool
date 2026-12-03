# Standalone migration validation

Baseline: extraction commit `1372dc34219537131d8a9bfd1ffd02c205a2d86b`. Local source archive matched all 41 extraction inventory destination blob IDs. Full extracted baseline suite: 156 tests passed (30.562 s). The original full showcase suite of 298 tests is historical evidence, not this suite.

## Local checks

- Python 3.13.5; Linux container, no Blender executable or AMD/NVIDIA vendor tools available.
- `OPENBLAS_NUM_THREADS=1 OMP_PROC_BIND=false python -m unittest discover -s tests`: 159 passed (27.757 s). Ten obsolete product-observation/eligibility tests removed; 13 new portable discovery, policy, identity, sidecar and lock cases. Resource and lease safety assertions retained; simulated resource transitions now originate in resource probes instead of the deleted observer.
- `python -m compileall -q arp tests scripts` and `git diff --cached --check` passed.
- `python -m pip wheel . --no-build-isolation --no-deps` built `adaptive_rendering_pool-0.1.0.dev0-py3-none-any.whl`. Installed with `pip install --no-deps` in an isolated virtual environment with available system Pillow. `arp --help`, `arp-watchdog --help`, all installed runtime fingerprint paths and package default policy verified. Installed CLI exercised from outside checkout using a fake Blender executable: launch-local OpenMP bootstrap, inherited CPU affinity, installed scanner path and failure before output creation verified. No actual Blender or GPU execution in this container.
- Actual `arp --discover-devices` on this container returned valid empty policy JSON and nonzero exit; missing vendor tools diagnosed independently. Mocked AMD and NVIDIA inventories validate portable nonzero-domain BDFs and conservative disabled candidates. This does not establish compatibility of live vendor tools on untested driver versions.

## Remaining validation

Perform installed-package native checks on the workstation: review discovered device policy, verify old and new lock mutual exclusion, run synthetic packed/static/linked-asset fixtures and an independent representative scene, compare equivalent CLI and JSON dry-runs, and run a matched frozen reference render with the validated default 512 MiB reserve. Validate every frame, device assignment, cleanup and input fingerprint. No changes to hardware/system/inference settings, no deliberate pressure, no GitHub Actions. No throughput, native OOM, interference-free concurrency or cross-platform claim.
