# Report 0001 — standalone native validation

**Status: Complete.** Validated code revision: `86d2115f7171248d859fb779e31d527ea16e2ab6` (the subsequent report commit adds no runtime changes). Installed wheel SHA256: `7f9421737278259c304825ca38f316426342d05f2767a7fa7a16eda56ef301f3`. Evidence, wheel, local policy, scenes and raw logs are retained under the ignored `out/handoff-0001/`; none is published. No runtime fixes were necessary. Added `tests/fixtures/arp_generic_scene.py` to generate the independent scene.

## Environment and package

- Ryzen 9 9950X, allowed CPUs 0–31; Python 3.12.3, system-available Pillow 10.2.0, setuptools 68.1.2, wheel 0.42.0; Blender 4.5.17 LTS (`2f5ec98689b8`); AMD SMI 27.1.0 / ROCm 10.1.0; NVIDIA driver 580.178.04.
- Built from the validated revision without build isolation and installed the wheel into a fresh venv using locally available system dependencies. From the archive directory with `PYTHONPATH` unset, installed `arp`, `python -m arp`, and `arp-watchdog` help worked; installed version is `0.1.0.dev0`, package default policy exists and contains no devices. Actual render identities fingerprint 18 installed ARP files; no implicit timeline sidecar was included. No showcase Python imports or inference observer were used.
- Full checkout discovery: **159 tests passed**, launch-local OpenMP unbound; compileall and diff checks passed. Dual-lock exclusion and inherited lock behavior were exercised by the existing isolated tests, not by a second GPU pool.

## Discovery and preflight

Live vendor inventory and Blender Cycles enumeration agreed on dedicated `0000:03:00.0` and `0000:07:00.0` AMD Radeon AI PRO R9700 / HIP and `0000:04:00.0` GeForce RTX 4070 Ti SUPER / OptiX. Discovery also reported integrated `0000:7e:00.0` HIP; all four candidates were initially disabled. The reviewed archive-only policy enabled only the three dedicated devices. AMD discovery names were generic, so identities were checked against PCI, AMD SMI and Cycles, not inferred from those names.

Policy v5 retained 512 MiB reserve, zero estimate, vendor floors, six threads, cap three, 80% CPU gate, 5/3/30-second delays, 4096 MiB RAM floor and 4-frame/2-second batch defaults. Equivalent reference CLI and job JSON dry-runs matched effective settings except invocation provenance and inspection time. Relative job paths and a CLI samples override were checked, with no output directory created. All three dedicated GPUs were eligible.

Blender-generated fixtures: relative texture, packed/generated images and nested linked libraries accepted; canonical linked inventory was two libraries plus one texture. Missing texture, missing library, sequence and script were rejected before dispatch. The raw scanner listed a texture twice with different path spellings; canonicalization deduplicated it. An initial local verification assertion incorrectly expected three raw scanner paths; the corrected canonical check passed (`linked-verification.log`).

## Native renders

Both runs used the installed CLI outside the checkout, reviewed policy, default automatic elastic admission, 512 MiB reserve and zero initial hint. Independent image decoding verified dimensions, nonblank variation, expected unique frame IDs, unique SHA256 values and agreement with every manifest frame hash. All fingerprinted scene, policy, job, source and dependency files were rehashed unchanged after each render. Both manifests are complete `arp-3`. No capacity refusals, failures, requeues or worker restarts were reported; all owned workers exited 0 and their PIDs were gone on inspection.

- **Generic:** 24/24 frames, 640×360, 8 samples, denoise on; 21 HIP frames on `03:00.0`, 3 OptiX on `04:00.0`. `07:00.0` did not start before this short workload drained, consistent with serialized warmup/admission. Inputs unchanged. Elapsed 14.8 s, descriptive only.
- **REF-EXTERIOR-0008:** scene SHA256 matched `953ae74aec6d8a25291429b51d7aed464cc2eb2bd67ee7423cad360173e744fb`; inventory matched 370 paths / 331 distinct content hashes. Rendered all 48 IDs `1+floor(239*i/47)`, 1280×720, 16 samples, denoise on, FPS metadata 30, persistent data on. Counts: 24 HIP frames on `03:00.0` (two workers), 15 OptiX on `04:00.0` (one), 9 HIP on `07:00.0` (one). All reviewed devices started. Elapsed 44.3 s, descriptive only; peak worker counts 2/1/1 rather than forced ceilings.

The CPU launch gate remained unblocked; no capacity refusals or unconfirmed releases. No matching kernel fault signals appeared in the read-only post-run check; this is not a guarantee of system health. No throughput benchmark, coexistence, native OOM, platform-wide or optimization claim is made. The actual generated data and reference assets remain local and unmodified.
