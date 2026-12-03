# Standalone migration validation

Baseline: extraction commit `1372dc34219537131d8a9bfd1ffd02c205a2d86b`. Local source archive matched all 41 extraction inventory destination blob IDs. Full extracted baseline suite: 156 tests passed (30.562 s). The original full showcase suite of 298 tests is historical evidence, not this suite.

## Local checks

- Python 3.13.5; Linux container, no Blender executable or AMD/NVIDIA vendor tools available.
- `OPENBLAS_NUM_THREADS=1 OMP_PROC_BIND=false python -m unittest discover -s tests`: 159 passed (27.757 s). Ten obsolete product-observation/eligibility tests removed; 13 new portable discovery, policy, identity, sidecar and lock cases. Resource and lease safety assertions retained; simulated resource transitions now originate in resource probes instead of the deleted observer.
- `python -m compileall -q arp tests scripts` and `git diff --cached --check` passed.
- `python -m pip wheel . --no-build-isolation --no-deps` built `adaptive_rendering_pool-0.1.0.dev0-py3-none-any.whl`. Installed with `pip install --no-deps` in an isolated virtual environment with available system Pillow. `arp --help`, `arp-watchdog --help`, all installed runtime fingerprint paths and package default policy verified. Installed CLI exercised from outside checkout using a fake Blender executable: launch-local OpenMP bootstrap, inherited CPU affinity, installed scanner path and failure before output creation verified. No actual Blender or GPU execution in this container.
- Actual `arp --discover-devices` on this container returned valid empty policy JSON and nonzero exit; missing vendor tools diagnosed independently. Mocked AMD and NVIDIA inventories validate portable nonzero-domain BDFs and conservative disabled candidates. This does not establish compatibility of live vendor tools on untested driver versions.

## Native workstation validation — complete

[Report 0001](../.ai/reports/report-0001.md), completion commit `c72ebd6eaa8ac098fb3be0c9ef6f53eab2b5b922`, records the first standalone native validation at code revision `86d2115f7171248d859fb779e31d527ea16e2ab6`. No runtime fixes were needed; a deterministic independent scene generator was added at `tests/fixtures/arp_generic_scene.py`.

- Python 3.12.3, Pillow 10.2.0, Blender 4.5.17 LTS, Ryzen 9950X, two R9700 HIP GPUs and RTX 4070 Ti SUPER OptiX. Installed wheel SHA256 `7f9421737278259c304825ca38f316426342d05f2767a7fa7a16eda56ef301f3`.
- Agent reports 159 passing tests, wheel installation outside checkout, live discovery with all candidates initially disabled, reviewed dedicated devices only, CLI/JSON parity, dual-lock isolated checks, supported and rejected dependency fixtures.
- Independent synthetic render: 24/24 verified frames, 640x360, 8 samples, 14.8 s; 21 HIP and 3 OptiX. Reference render: 48/48 verified frames, 1280x720, 16 samples, 44.3 s; 24/15/9 across HIP/OptiX/HIP. Both runs used 512 MiB reserve, automatic admission and zero initial hint. Input rehashes and worker cleanup passed per report. No runtime source changes during validation.
- Chat AI checked the committed report, commit ancestry and changed files; raw local wheel, logs, PNGs and test execution were not independently inspected. Timings are descriptive, not a comparative benchmark. No general GPU/platform, native OOM, interference-free coexistence or throughput claim.
