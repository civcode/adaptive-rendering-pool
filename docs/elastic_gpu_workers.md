# Adaptive Rendering Pool (ARP)

ARP is the GPU-only headless Cycles batch engine. It schedules complete canonical
frames across enabled HIP and OptiX devices. It does not render on CPU, encode
video, resume old jobs, manipulate affinity, or choose a fallback scheduler.

## Run a fresh job

```sh
arp --help
arp \
  --config render-policy.json --scene scene.blend \
  --output-dir out/render --frames 1-240 --dry-run
```

With a reviewed device policy, only `--scene`, `--output-dir` and `--frames` are required (Blender defaults to
`blender` on PATH). Dry-run starts a read-only Blender inspector and lists live
VRAM candidates; it does not start render workers or create an output directory.
Repeat `--asset` only to supplement the [supported dependency inventory](arp_assets.md).
Remove `--dry-run` to render after reviewing the candidates.

ARP takes the per-user locks (including the old embedded-pool lock during migration), checks its inherited CPU mask and fingerprints
scene, resolved inputs, config, Blender executable and implementation. Outputs
must pass full PNG decode, hash and worker/lease/device/thread-grant checks.
`arp-3` manifests store the actual native asset inventory, not a declaration.
They are not compatible with historical `arp-1`/`arp-2` identities; no resume is offered.

| Setting | Default |
| --- | --- |
| Configured scope | Enabled devices in a reviewed local policy; no preselected hardware |
| Worker ceiling, stable thread grant | 8 per device, 6 per worker, Persistent Data on |
| Live VRAM reserve | 512 MiB per GPU (minimum 512; a device's larger `min_free_mib` applies to that GPU). Launch needs measured worker peak + reserve; below the reserve one worker retires; below half of it workers are interrupted |
| Host available RAM floor | 4096 MiB |
| Scale-up / scale-down / cooldown | 5 / 3 / 30 seconds |
| Rolling host CPU launch inhibit | 80%, current load and, for elastic jobs, projected load of the workers about to start; no CPU-based stop |
| Worker admission | synchronized rounds: every GPU still growing adds one worker at the same time; per GPU the most precise of frame rate, median power and utilization (below 90%) must rise ≥ 4% (2 points for utilization), else the worker is retired and the GPU capped; growth stops if the pool's total frame rate does not follow (20 s windows, 5 s settle) |
| Render settings | 1280×720, 2 samples, scene denoising, frame-rate metadata 30 (or explicit `output_fps`) |

`--threads-per-worker N` changes the stable grant. `--max-workers-per-gpu N|uncapped`
sets a uniform ceiling, or `--gpu-worker-limits BDF=N|uncapped,...` selects a subset
and per-device ceilings. `uncapped` removes only the numerical ceiling. These
options and `--gpu-worker-counts BDF=N,...` are mutually exclusive. Exact counts
must be finite, and the frame set must contain at least one frame per worker.
Exact mode uses the same admission engine and holds warmed workers until every
requested slot has rendered one validated calibration frame; only then does
ordinary dispatch begin. Warm-ups count toward the job, including when there
are exactly as many frames as slots. An unsafe or lost layout stops incomplete
rather than silently shrinking before drain. Failure to warm the next slot
within 300 seconds plus the configured scale-up delay stops cooperatively; this
is not an overall job timeout. There is no occupancy promise during startup or
normal final drain.

## Admission and safety

- Exact PCI/vendor/backend identity and fresh resource checks govern admission.
  No application-specific process identity is consulted. No interference-free
  concurrency guarantee; do not deliberately induce memory pressure.
- The CPU launch gate uses a time-weighted 3-second window on the inherited
  allowed CPU set, sampled about every 0.5 s, with a 1.5 s maximum sample age.
  Invalid/stale observations or load at/above the threshold inhibit new starts,
  not existing workers' leases or grants. Set `--worker-admission-cpu-threshold-percent`
  to change the launch gate. There is no separate external CPU target or CPU-driven
  stop, retirement or grant change. Exact jobs can still time out waiting for safe
  admission.
- VRAM learning is per job and device/backend, using the measured process peaks
  and startup device-free delta (no extra margin: the reserve is the only one); equivalent configured
  calibration groups can share measurements. `--worker-vram-estimate-mib` is an optional
  lower-bound hint, not a hardcoded estimate or a reservation. Each GPU starts
  one worker at a time and validates its first frame and telemetry before its next launch.
  Require the learned peak plus the reserve for spawn and first-frame dispatch,
  and the reserve on later leases. Set `--gpu-vram-reserve-mib` to change the
  reserve (at least 512; fractional MiB allowed, rounded up to whole bytes). Reset stable-headroom dwell on invalid
  samples or calibration gaps. See [NVIDIA identity and recovery](nvidia_arp_telemetry.md).
- Ordinary elastic jobs avoid tail launches. Free VRAM between the reserve and
  half the reserve is the drain band: no new leases, and after the
  scale-down delay one worker retires at a frame boundary. Below half, critical
  pressure interrupts affected owned workers (SIGINT; Blender cancels the render,
  the worker reports `interrupted` and exits 1, which counts as cooperative only
  after the supervisor's own signal). Missing GPU memory telemetry or vendor
  eligibility blocks launches at once and stops the job, interrupting owned
  workers, only after 10 s without recovery; actual hardware faults stop
  conservatively at once. Exact (`--gpu-worker-counts`) jobs still stop at once
  when a required device leaves the live inventory. Verified
  owned capacity refusals requeue unfinished leases and preserve healthy
  workers in ordinary elastic jobs. Retry requires verified PID release,
  cooldown and materially more free memory; other errors are not recoverable
  OOMs. If every frame is validated but a refused worker's release is never
  confirmed, the job stays complete and the manifest lists
  `unconfirmed_refusal_pids`. Cleanup is cooperative; no force kill.
- Session diagnostics: `supervisor.log` lines carry monotonic seconds since the
  session started (stdout is unchanged), and `cpu-samples.jsonl` records every
  0.5 s host CPU sample with per-worker busy cores.
- The manifest's `throughput` section counts validated frames only:
  `fps_wall` over `wall_seconds` (supervisor start, after interpreter start-up,
  to the manifest: input inspection and hashing, the pool, and the post-run
  re-check), `fps_render_phase` over the pool session, `fps_after_first_frame`,
  `launch_to_first_frame_seconds` (ramp-up), and per-GPU and per-backend frame
  counts, rates and first launch/frame times (seconds since the pool started).
  External end-to-end timing still needs a wrapper timing the `arp` process.
- Round admission (`--worker-admission-power-threshold-percent`, policy
  `arp.power_admission_threshold_percent`, default 4, 0 disables; window
  `arp.power_admission_window_seconds` 20; settle `arp.power_admission_settle_seconds` 5;
  utilization limit `arp.power_admission_utilization_percent` 90 and rise
  `arp.power_admission_min_utilization_rise_points` 2; not used for exact counts):
  - The first worker on a GPU is never gated. Extra workers start only in rounds.
  - *Before*: once no worker has changed on any GPU for 25 s, the last 20 s are every
    GPU's before-window.
  - *Start*: every GPU still growing (warm workers, below its ceiling, VRAM and RAM
    permitting, not capped) starts one worker. A GPU that cannot start within 20 s
    sits the round out.
  - *After*: 20 s from 5 s after the last new worker's first frame, the same window for
    every GPU. Identical GPUs are thus measured under identical conditions, and load
    on the shared host is part of the measurement.
  - *Per GPU*: three signals, each with an uncertainty from its own window (spread of
    five 2 s sub-windows): frame rate and median power (relative rise, threshold 4%),
    and mean utilization (rise in points, threshold 2, only while the before-window
    is below 90%). The signal with the smallest uncertainty relative to its threshold
    decides: keep if it reaches the threshold, otherwise retire the worker
    cooperatively and cap the GPU. Light scenes are decided by the frame rate, heavy
    scenes by power.
  - *Total*: if the pool's total frame rate rose by less than half of the kept GPUs'
    own gains, the round's workers are retired and no GPU grows any more.
  - Any other worker change during a round voids it (workers stay, no caps). Only
    relative changes are used; nothing is carried over from earlier jobs. Events
    `round-open` and `round-verdict`; manifest `worker_admission.round_admission`.
- Starts per GPU: each GPU starts one worker at a time and keeps its own stable-headroom
  dwell; GPUs do not wait for each other (VRAM is per GPU). Host RAM is shared, so a
  start also needs available RAM ≥ the RAM floor plus the largest worker RSS peak seen
  this job for the new worker and every worker still starting; until one warmed
  worker's RSS is known, only one worker starts at a time. Short RAM before a start
  waits instead of stopping the job (the running RAM floor guard still stops it).
  Exact (`--gpu-worker-counts`) jobs start in parallel across GPUs the same way; their
  slots render only once the whole layout is warm. Manifest:
  `worker_admission.host_ram`.
- GPU telemetry: every job samples each GPU every 0.5 s (utilization; power from
  amdgpu hwmon `power1_average` or NVML) into `gpu-samples.jsonl` with the GPU's live
  and warm worker counts (manifest `worker_admission.gpu_samples`). Diagnostics only.
- Experiments: `--worker-step-seconds S` lets another worker start on a GPU only S
  seconds after that GPU's last worker change (normally the previous worker's first
  frame). It is a fixed cadence for measuring a GPU's response to each worker, not an
  adaptive rule; combine with `--max-workers-per-gpu` and, to isolate it,
  `--worker-admission-gpu-threshold-percent 0`. All safety guards still apply.
- CPU headroom (elastic jobs): besides the rolling host CPU gate (80%), a launch needs
  the projected load to stay below the gate: the latest host CPU (or the 3 s average if
  higher) plus, for the new worker and every worker still starting, the largest mean
  CPU of any warm worker, all measured from `/proc` like the gate. Worker demand counts
  only readings that begin after the worker's first committed frame (scene loading is a
  start-up spike). Without a current steady reading the last steady estimate of the job
  is used, and before any exists, readings including start-up (the estimate errs high).
  A round opens only if the projection
  for all its candidates fits, so identical GPUs stay equal; GPUs already capped by the
  round rule are not candidates and do not count. Otherwise it waits
  (`CPU_ROUND_DEFERRED`, logged again when the candidate set changes). Manifest `cpu_admission`: `headroom_blocked_decisions`,
  `round_deferrals`, `last_worker_cpu_cores`. CPU temperature is not used.
- Supervisor loop: per-poll bookkeeping is bounded by the active leases, not by the
  number of finished frames (incremental open-frame set and heap in the ledger;
  collection returns the frames it committed). Work per loop iteration, excluding the
  poll sleep, is written per second to `loop-timing.jsonl`; the manifest's
  `supervisor_loop` gives the mean and maximum overall and per third of the run.
  Frame verification (PNG decode and SHA256) runs on four background threads; the
  loop only submits records of the current lease and commits finished verifications,
  waiting for them only at boundaries where no further record can arrive (idle
  acknowledgement, worker exit, cleanup). A pass that did nothing sleeps for the poll
  interval (0.02 s) or until a verification finishes; otherwise the next pass starts
  at once.
- Stopping: the first SIGINT/SIGTERM drains workers at frame boundaries within
  the cooperative grace; a second signal sends the interrupt to owned workers
  at once (`URGENT_STOP`) instead of after the grace. Blender still finishes its
  in-flight GPU work before the cancelled render returns: in report 0004 HIP
  workers exited 19 s and 36 s after the interrupt on 2048-sample frames. Neither
  signal ever sends SIGKILL.

## Job profiles

Iterative work renders the same scene many times with small edits. After every
complete run ARP writes a job profile: the final workers per GPU, why each GPU stopped
growing, and what the run used (VRAM per worker per GPU, peak RSS and steady CPU per
worker, bytes per frame, steady fps per GPU). The next run of the same job reuses it:

- **Same job**: the scene folder plus file name without one trailing `_vN`, `-vN` or
  `.vN` marker (`shot_010_v003.blend` → `shot_010`; plain trailing numbers are kept),
  or `--profile-key NAME`. Resolution, samples, denoise settings, threads per worker,
  Blender build and the GPUs must also match. Exact profile matching ignores the
  fresh output directory but preserves other fingerprint inputs; frame leases still
  use the full output-bound render identity. Older records without the output-independent
  profile identity remain usable as related matches.
- **Preflight** (10 s before any worker starts): the recorded layout must fit today's
  free VRAM per GPU (workers × peak + reserve), available RAM (floor + workers × RSS),
  host CPU (current + workers × CPU per worker < 80%) and storage (frames × bytes per
  frame + 50 GiB). If VRAM, RAM or CPU is short, the layout shrinks to what fits; if
  storage is short, the job stops before launching.
- **Seeded run**: the layout starts at once (parallel starts per GPU). A GPU whose count
  was converged (stopped by the round rule, or by an unchanged ceiling) runs that count
  with no rounds; a GPU with only a lower bound (stopped by VRAM, RAM, CPU, job end or a
  fixed user layout) keeps running rounds up to the ceiling. All live guards stay active.
- **Drift**: if a GPU's fps per worker changed by more than 25 % against the profile,
  the new record marks it as a lower bound, so the next run probes again.

Options: `--profile auto|off|require` (default auto), `--profile-key`, `--profile-store`
(default `~/.local/state/arp/profiles`, last 20 records per job), `--reconverge` (ignore
the stored layout once). Policy: `arp.profile_drift_percent` (25),
`arp.profile_storage_floor_gib` (50). Manifest section `job_profile`; events
`PROFILE_MATCH`, `PROFILE_PREFLIGHT`, `PROFILE_SEEDED`, `PROFILE_WRITTEN`. Concept and
decisions: [proposals/job_profiles.md](proposals/job_profiles.md).

## Run dataset (experiment)

Every run writes a local JSON record (`--dataset-dir`, default `~/.local/state/arp/dataset`):
scene features from a read-only background Blender scan (timed, before any worker), the
one-worker probe before the first round, the converged layout and its states, every round's
measurements, resource peaks and throughput. Paths are not stored. `python -m arp.run_dataset
sqlite` rebuilds `dataset.sqlite` from the records for analysis. `--dataset off` disables
records and scan; policy `arp.dataset_scene_scan: false` keeps records without the scan. Every
5th run of a job converges from scratch for independent labels (`arp.profile_reconverge_every`,
0 disables). Concept: [proposals/run_dataset_ml.md](proposals/run_dataset_ml.md).

## Job JSON

`--job-config job.json` accepts a flat JSON object, for example:

```json
{
  "schema_version": 1,
  "scene": "scene.blend",
  "output_dir": "render",
  "frames": "1-240",
  "asset": ["textures"],
  "samples": 16,
  "worker_vram_estimate_mib": 0,
  "gpu_vram_reserve_mib": 512,
  "max_workers_per_gpu": 3
}
```

Run `arp --job-config job.json`, or override
individual values, e.g. `--job-config job.json --samples 8 --asset extras`.
CLI-only `--scene scene.blend --output-dir render --frames 1-240` also works.
Explicit CLI values override the job, then policy and built-in defaults apply.
CLI assets replace the entire job array. A CLI worker constraint replaces the
entire job constraint group; at most one constraint is allowed in either layer.
Job keys are public option names in snake_case, except invocation-only `config`,
`job_config`, `discover_devices`, `dry_run`, `reconverge` and `help` (`profile`,
`profile_key`, `profile_store`, `dataset` and `dataset_dir` are accepted). `schema_version` is optional integer 1.
Unknown, duplicate, nested, null, nonfinite or incorrectly typed values are
rejected; numeric strings are not numbers. Paths in the job are relative to the
job file, including Blender paths containing a slash; bare Blender commands use
PATH. CLI paths are relative to the current directory. No shell expansion occurs.
The job is fingerprinted and checked with other inputs. `--dry-run` inspects
without creating output; render-identity.json records resolved settings and input
hashes. The retired `--worker-vram-estimate-bytes` and corresponding job key are
not accepted. Both public VRAM settings are fractional MiB rounded upward to
bytes; the worker hint defaults to zero and never caps allocation. Host RAM is
integer MiB (minimum 4096). Vendor device floors remain separate.

## Configuration v5

`--config` selects a JSON file. The default is the reviewed per-user `arp/render_policy.json` under `$XDG_CONFIG_HOME` (or `~/.config`); otherwise the packaged [empty template](../arp/default_policy.json) is used. Generate a local policy using `arp --discover-devices` and enable only reviewed supported discrete devices. See [GPU discovery](gpu_rendering.md).
`devices` sets exact BDFs, enabled backends and vendor-unit floors
(`devices[].min_free_mib` is binary MiB for every vendor).
Floors cannot be set below 512. `arp` holds worker and resource defaults;
`arp.gpu_vram_reserve_bytes` and `arp.worker_vram_estimate_bytes` remain in bytes. `render` holds resolution, samples
and denoising defaults. CLI options override supported settings. Persistent
Data is always on. Unknown operational keys and unsafe ranges are rejected.

Advanced timings belong in `scheduling`, not on the command line:

| JSON key | Default |
| --- | ---: |
| `max_frames_per_batch` | 4 |
| `target_batch_seconds` | 2 |
| `supervisor_poll_interval_seconds` | 0.02 (max 1); the loop sleeps only when a pass did nothing |
| `device_poll_interval_seconds` | 2 (max 2) |
| `feedback_interval_seconds` | 2 |
| `slot_relaunch_delay_seconds` | 2 |
| `cooperative_stop_grace_seconds` | 150 |

The slot delay is distinct from per-GPU recovery cooldown. The stop grace
controls cooperative worker shutdown, not ordinary render duration.

See [GPU preflight](gpu_rendering.md) and [migration notes](migration.md). No online FPS
optimizer or claim of optimal worker count is implemented.
