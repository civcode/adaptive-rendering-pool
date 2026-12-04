# Handoff 0020 — Diagnose the small-scene slowdown at fixed worker counts

## Tier
2 — diagnostic measurement with existing code plus a read-only sampler under `experiments/`. No ARP code changes are expected.

FIRST RULE — Protect the workstation and its data. Stop cooperatively at any hardware or system fault. Never force-kill a device-owning process, bypass a resource guard, or interfere with another workload.

## Objective
Find what makes the small-scene job slow down over time (Human User request, 2026-12-04). Run the synthetic scene for about 6–7 minutes with **fixed worker counts (5 per GPU)**, so admission plays no part, and record host telemetry once per second next to ARP's own per-GPU data. Descriptive; do not merge. The admission threshold stays at 4% (Human User decision).

## Context
- **Report 0019, small scene.** Chat AI binned the committed per-second completions into 20 s bins. Total throughput fell from about **132 fps (160–180 s) to about 110 fps (320–360 s)** with constant worker counts (5/6/5). The fall hit every GPU, and GPU power fell with it, so the GPUs were waiting more.
- **Large scene.** It stayed flat at 15.2 fps. The small scene writes about 120 frames per second, the large one about 15.
- **Candidate causes:** disk or filesystem writes, dirty page cache and writeback, CPU clocks or temperature, I/O wait.
- **Chat AI's main suspect: the supervisor itself.** Code reading found per-poll work that grows with the number of completed frames:
  - `collect_owned()` in `arp/render_pool_host.py` builds `set(ledger.done)` twice per worker per poll. `ledger.done` reaches tens of thousands of entries.
  - `Ledger.pending` in `arp/render_pool.py` computes a set difference over all frames and sorts it on every access.

  The supervisor is single-threaded and also validates every frame (decode and hash). If its CPU time per second rises towards one full core as frames accumulate, dispatch slows and the GPUs wait. That would explain an even slowdown on all GPUs with falling power. **This handoff only measures; it does not change that code.**

## Hardware Test Budget
**10 minutes of active hardware runs** (standing default; one run of about 6–7 minutes). At the limit, start nothing further.

## Tasks
Run setup:
- Report 0019 environment and policy copy, on `fix/denoise-device` at the transferred commit.
- Synthetic scene (SHA256 `201d0143…b925`), 640×360, 8 samples, frames **1–45000**.
- `--gpu-worker-counts 0000:03:00.0=5,0000:04:00.0=5,0000:07:00.0=5` (exact counts; verify the BDFs in the policy copy). This gives 15 workers and bypasses round admission by design. The VRAM, CPU and RAM guards still apply.
- `--denoise on --denoise-device gpu --gpu-vram-reserve-mib 512`.
- Fresh output directory under `out/handoff-0020/`, on the same filesystem as in report 0019; name it. Stop if free disk space would fall below 50 GB. Delete nothing.

1. Run the suite in the installed environment (expect 199; if the known flaky refusal test fails, rerun it once and report both).
2. **Sampler.** Write a read-only sampler under `experiments/host_telemetry/sample.py`. Start it before ARP and stop it cooperatively after ARP exits. Once per second, it records:
   - **supervisor process** (the `arp` process and its threads): CPU seconds per second from `/proc/<pid>/stat` and `/proc/<pid>/task/*/stat`, RSS, voluntary and involuntary context switches;
   - **workers:** the sum of CPU seconds per second over all Blender worker processes;
   - **host CPU:** user, system, iowait, irq and softirq from `/proc/stat`; `/proc/pressure/cpu` and `/proc/pressure/io` if present;
   - **CPU clocks:** mean and minimum `scaling_cur_freq` over all CPUs;
   - **CPU temperature:** `Tctl`/`Tdie` or package temperature from hwmon, naming the sensor;
   - **memory:** `/proc/meminfo` `Dirty`, `Writeback`, `MemAvailable`, `Cached`;
   - **output disk** (the device behind the output directory, from `/proc/diskstats`): sectors written per second, ms spent writing per second, I/Os in progress;
   - **output folder:** file count, every 10 s only (a full directory scan each second would itself load the host). The number of validated frames from ARP's `completions.jsonl` is the per-second proxy.
3. **ARP data:** keep the manifest, `completions.jsonl` and `gpu-samples.jsonl` as usual.
4. **Report, in 20 s bins over the whole run:**
   - total FPS and per-GPU FPS;
   - supervisor CPU (s/s) and its busiest thread;
   - worker CPU (s/s); host user, system and iowait %; PSI cpu and io;
   - mean and minimum CPU clock; CPU temperature;
   - Dirty and Writeback; disk write MB/s and write-busy ms/s;
   - files written; GPU power per GPU.
5. **Correlation:** which signals change together with the FPS decline?
   - Give the correlation coefficient of each signal with total FPS over the bins after the last worker warmed.
   - Plot FPS and the strongest candidates over time.
   - State plainly whether the supervisor reaches about 1.0 CPU-s/s (one full core) while FPS falls.
6. **Plots and data:** commit `experiments/host_telemetry/` (the sampler, a plot script, PNGs and a compact CSV of the 1 s samples and 20 s bins). No raw ARP logs, no private paths.
7. **Diagnostics:** worker logs (HIP/OptiX/OIDN errors, `CANCELLED`); read-only kernel journal (amdgpu warnings including `svm_range_restore_work`, NVRM/Xid, I/O or filesystem errors); no owned processes remaining.

## Constraints
- No ARP code, rule, threshold or reserve changes. No profiler that attaches to or modifies the supervisor (no ptrace or py-spy); `/proc` reads only.
- No system, driver, ROCm, Blender, filesystem or kernel-parameter changes (no `vm.dirty_*`, no cache drops); no induced memory pressure.
- Policy copies stay local. Harness code goes under `experiments/`.

## Completion Criteria
- Suite passes.
- The run completed, or was stopped by a guard with the evidence.
- 20 s bin table, correlation and plots reported and committed.
- No owned processes remain.

## Reporting
- Effective configuration, including the output filesystem and device.
- Per-run table.
- 20 s bin table.
- Correlation table.
- Plot paths.
- Assessment: which cause the data supports (supervisor CPU, disk/writeback, CPU clocks/thermal, other), and which it rules out.
- Checks not run.
