# Report 0003 — Phase A native validation

**Status: Complete. Recommendation: ready to merge `fix/phase-a` into `main` for the scoped Phase A fixes.** Validated runtime commit `77962c9e574c16e5134d97d58adbf9e179f96546`; no runtime changes were needed. Native evidence and the fresh environment are in `out/handoff-0003/` (ignored, local only).

## Build and tests

Built a wheel without build isolation and installed it in a fresh system-site-packages venv. Wheel SHA256 `17da9a6cbb2832a51f21b6ba5e5364ac02206eb3aba5274651d3d530aff25f87`. Full suite: **170 passed** in the venv. To test installed ARP while retaining checkout test fixtures, the runner imported the installed package before adding the checkout to the test path; subprocess tests that explicitly run checkout scripts still exercise those scripts. An earlier direct discovery from the archive failed because the checkout `tests` package was not on the path; the corrected run passed. Blender 4.5.17 LTS and the reviewed v5 policy were used; the old reserve override was removed so the new package default applied. The integrated GPU stayed disabled.

## Normal multi-GPU render

The installed CLI completed 120 synthetic frames, 640×360, 8 samples: complete `arp-3` manifest, 120/120 rendered and decoded by ARP, all four workers exit 0. Frames per GPU HIP03/OptiX04/HIP07: **60/39/21**; peak concurrent workers **2/1/1**, matching report 0001's longer reference run and within report 0002's observed 2/2/1–2 range (different workload; not a performance comparison). Requested and effective reserve were both **1,073,741,824 bytes**; no `VRAM_RESERVE_RAISED` line, as the reserve already exceeded the largest selected floor plus 256 MiB. The supervisor log has elapsed-time prefixes and the CPU sample file has 60 records. No capacity refusals or unconfirmed refusal releases.

## Cooperative interruption

A copied scene with adaptive sampling disabled, 1280×720 and 2048 samples, ensured a long in-flight frame. With worker stop grace set to one second, SIGINT to the supervisor during the HIP03 frame resulted in supervisor exit 1 for the intentionally incomplete job, worker exit **1**, final status **interrupted**, detail `{'CANCELLED'}`, and `WORKER_INTERRUPTED 1` in its log. No `exited abnormally during cleanup` message occurred. Thus Blender's nonzero exit was accepted after the supervisor signalled it; the cancelled render path was observed, not merely simulated. This native signal case involved one HIP worker; it does not establish per-backend interrupt behavior on OptiX or HIP07.

Two preparatory attempts are retained: the first used adaptive sampling and the worker finished its batch before forced worker interruption; the second accidentally sent SIGINT to a background shell rather than the supervisor and completed all 24 long frames normally. Neither establishes the interrupt result; the subsequent correctly targeted run above does. The latter long run consumed about 169 seconds of the hardware budget.

## Watchdog

- Completion: watchdog and supervisor exit 0, 80/80 frames in a complete manifest, 27 telemetry records with `pool_completed` increasing from 0 to 80, no remaining Blender processes.
- Deadline: at 14.13 s watchdog signalled its supervisor with SIGINT; supervisor and watchdog exited 1 as expected for an incomplete job. The worker reported `interrupted` and `WORKER_INTERRUPTED 1`; the record lists no remaining Blender processes. No SIGTERM escalation was needed.

Recorded worker PIDs and both watchdog supervisor PIDs were absent on exit. No matching kernel safety signals appeared in the read-only journal check; journal checks are not proof of health. No natural capacity refusals, unconfirmed releases, or reported telemetry gaps were observed. Telemetry loss, resource pressure, and capacity refusals were not induced. The cases fit within the 10-minute active hardware budget; no additional hardware checks were required or run. No system configuration, drivers, affinity, external workload, or original inputs were changed.
