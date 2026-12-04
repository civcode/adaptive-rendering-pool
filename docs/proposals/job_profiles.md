# Proposal: job profiles — reuse a converged worker layout

Status: implemented on `fix/denoise-device` (`arp/job_profiles.py`), pending native
validation (handoff 0024). Human User request and decisions 2026-12-04. Differences from
the first draft are listed under "Implementation notes" at the end.

## Why

In real use the same scene or storyboard is rendered many times with small edits in
between. Each elastic run spends time re-learning the same layout: rounds of 10 s
windows, about 110 s to reach 5/5/5 on the small scene (report 0022 S). A fixed layout
with parallel starts (handoff 0023) is ready much sooner. A job profile remembers the
layout an earlier run converged to, along with what that run consumed. The next run of
the same or a related job can then start that layout directly, provided the machine
has room for it *now*.

Relation to the earlier rule that "ARP logic should be independent of previous data
records": that rule is about not deriving built-in constants from test data. Profiles
are per-job measurements the user's own runs produce, are optional, and never replace
the live guards. Without a profile, or when a profile does not apply, ARP behaves
exactly as today.

## Overview

```
launch ─► compute job key + match key ─► look up profile store
            │ no usable profile ───────────────────────────► elastic (today)
            ▼
         preflight: does the recorded layout fit the current base load?
            │ fits ─► seeded run: start recorded layout in parallel
            │          converged profile  → no further rounds (fixed)
            │          lower-bound profile → rounds continue above it
            │ partly ─► seeded run with the largest layout that fits,
            │          rounds may grow back up to the recorded layout
            ▼
         run with all live guards (VRAM, RAM, CPU, telemetry) unchanged
            ▼
         at completion: drift check, write a new profile record
```

## 1. Which jobs count as "the same"

The existing `render-identity.json` already fingerprints the scene, every discovered
asset, the policy and the effective settings (`identity.id`). That is too strict for
iteration: any edit changes it. Two levels:

| Level | Rule | Use |
|---|---|---|
| Exact | same `identity.id` | profile applies as recorded |
| Related | same **job key** and same **match key**, different identity | profile applies, drift check is mandatory |
| Unrelated | anything else | no reuse |

**Job key** = which storyboard this is (decided 2026-12-04). Default: the scene's
resolved directory plus its file name with one trailing explicit version marker removed:
`_v<digits>`, `-v<digits>` or `.v<digits>`, case-insensitive (`shot_010_v003.blend`,
`shot_010-v3.blend`, `shot_010.V12.blend` → `shot_010`). Plain trailing numbers are
never stripped (`shot_010` and `shot_011` stay separate jobs; `shot_010_003.blend` is
its own key). An explicit `--profile-key NAME` (or `profile_key` in the job config)
overrides the derived key; use it for other versioning schemes or after renaming or
moving files. A moved project folder gets a new derived key: one elastic run, then a
new profile.

**Match key** = everything that changes per-worker cost so much that an old layout means
little. A profile is used only if all of these are equal:

- Resolution (width × height), samples, denoise mode and denoise device, persistent data.
- Blender build hash (a new build can change memory use and kernels).
- GPU set per device: BDF, vendor, model, total VRAM, driver/runtime version (from
  device discovery). A GPU missing today drops only its own entry (see section 4).
- Threads per worker.

Not part of the match key: frame range and frame count, output directory, the scene
contents themselves (that is what the drift check is for).

## 2. What a profile record holds

One JSON file per finished run, append-only. Written only when the run completed every
frame without a fatal error; interrupted, failed or dry runs write nothing.

```json
{
  "schema": "arp-profile-1",
  "job_key": "…", "match_key": {…}, "identity_id": "…",
  "created": "2026-12-04T13:10:00+01:00", "source_run": "out/…/manifest.json",
  "layout": {"0000:03:00.0": 5, "0000:04:00.0": 5, "0000:07:00.0": 5},
  "converged": {"0000:03:00.0": "rule", "0000:04:00.0": "rule", "0000:07:00.0": "ceiling"},
  "per_gpu": {
    "0000:03:00.0": {"peak_vram_per_worker_mib": 1530, "frame_seconds_per_worker": 0.11,
                     "fps": 46.2}
  },
  "per_worker": {"peak_rss_mib": 2100, "cpu_cores_mean": 1.46, "cpu_cores_p95": 1.8},
  "host": {"cpu_percent_steady": 74, "baseline_cpu_percent": 3,
           "baseline_ram_available_mib": 98000},
  "storage": {"bytes_per_frame": 1840000, "session_bytes": 52000000},
  "throughput": {"fps_steady": 154.3, "frames": 40000}
}
```

Where each figure comes from (all already measured today):

| Field | Source |
|---|---|
| `layout`, `converged` | final layout and why each GPU stopped growing: `rule` (round retired or total check), `ceiling`, or `limited` (VRAM, RAM, CPU headroom, job tail, start timeout) |
| `peak_vram_per_worker_mib` | learned per-worker VRAM peak (`required_bytes`) per GPU |
| `peak_rss_mib` | `host_ram.worker_peak_rss_bytes` |
| `cpu_cores_mean/p95` | warm-worker CPU readings (`last_worker_cpu_cores` and its distribution) |
| `fps`, `frame_seconds_per_worker` | steady-state completions per GPU (rounds after the last change) |
| `baseline_*` | host CPU and available RAM sampled before the first worker started |
| `bytes_per_frame`, `session_bytes` | output sizes at completion |

**Converged vs lower bound.** A GPU whose growth stopped by `rule` or `ceiling` holds a
converged count. A GPU stopped by `limited` holds a **lower bound**: more workers might
have helped, but the machine or the job length did not allow testing it. That
distinction decides whether the next run keeps probing (section 4).

**Store** (decided: per user, never beside the scene). Default `~/.local/state/arp/profiles/<sha256(job_key)[:16]>/<timestamp>-<identity[:12]>.json`,
overridable with `--profile-store DIR`. Lookup takes the newest record with a matching
match key, exact identity first. Keep the last 20 records per job key; older ones are
pruned. Files are written atomically like the manifest.

## 3. Preflight: does the recorded layout fit the system now?

The base load may have changed since the recorded run (another app holding VRAM, a
browser using CPU, a fuller disk). Before starting any worker, ARP samples the host for
one window (10 s, the same as the admission window) and checks each resource with the
figures from the profile. N_b is the recorded count on GPU b, N = Σ N_b.

| Resource | Check (all must hold) | Same rule as today |
|---|---|---|
| VRAM, per GPU | free_b ≥ N_b × peak_vram_per_worker_b + reserve_b (512 MiB or the device floor) | launch rule `peak + reserve`; no extra margin |
| Host RAM | available ≥ min_host_free + N × peak_rss | learned-RSS start rule |
| Host CPU | max(window mean, latest sample) + 100 × N × cpu_cores_mean / capacity < CPU gate (80%) | CPU headroom guard, utilization only |
| Storage | free on output filesystem ≥ frames × bytes_per_frame + session_bytes + 50 GB floor | new |

Free VRAM and available RAM use the lowest value seen in the window; CPU uses the mean
and the latest sample, as the headroom guard does.

Outcome:

- **All fit** → seed with the recorded layout.
- **VRAM, RAM or CPU short** → find the largest layout that fits. Remove one worker at a
  time from the GPU that currently has the most workers (ties: the GPU with the lowest
  recorded per-worker fps), until all checks hold. Seed with that layout, and let rounds
  grow back up to the recorded layout as the live guards allow.
- **Storage short** → stop before launching (fewer workers does not help). Same message
  style as other input refusals.
- **Nothing fits even with one worker per GPU** → elastic exactly as today; the live
  guards decide.

Preflight results go into the manifest (`job_profile.preflight`: each check, its inputs,
pass/fail, the chosen layout).

## 4. Seeded run

One new mechanism covers all cases: **seed layout S_b** (workers to start in parallel)
and **ceiling C_b** (most workers rounds may reach).

| Profile state on GPU b | S_b | C_b |
|---|---|---|
| converged, fits | N_b | N_b (fixed, no rounds) |
| lower bound, fits | N_b | policy ceiling (8) |
| shrunk by preflight | fitted count | N_b if converged, else policy ceiling |
| GPU not in profile | 1 | policy ceiling |
| no profile | 1 | policy ceiling (today's elastic) |

Starting uses the parallel starts from handoff 0023: one start at a time per GPU, all
GPUs together, the learned-RSS host RAM rule. Unlike `--gpu-worker-counts`, a seeded
layout is a target, not a requirement: frames are dispatched as soon as each worker is
warm, and a VRAM, RAM or CPU guard that retires a worker reduces the layout instead of
failing the job. Rounds, when allowed, begin only after all seeded workers are warm and
the before-window is quiet; they use the existing round rule unchanged.

## 5. Drift check: is the profile still right?

Scene edits change the per-frame cost. After the seeded layout is warm and steady (one
admission window), compare per GPU:

- per-worker VRAM peak vs profile
- per-worker frame time vs profile
- per-worker CPU vs profile

Interpretation:

- **Within ±25 %**: profile confirmed. The new record keeps the same `converged` state.
- **Heavier (VRAM or CPU up more than 25 %)**: the live guards already protect the system.
  The new record carries what was actually held and marks affected GPUs `limited` if a
  guard intervened.
- **Frame time changed more than 25 % in either direction**: the old optimum may have
  moved. The run continues as seeded, but the new record marks those GPUs as lower
  bounds. The next run therefore keeps probing above the layout (one round step) and
  converges again.

The 25 % is a single policy value (`profile_drift_percent`), not tuned from earlier
records. The record always stores what this run measured, so the profile follows the
scene as it evolves.

## 6. Interface

| Option / policy key | Default | Meaning |
|---|---|---|
| `--profile {auto,off,require}` | auto | `off`: ignore and write nothing; `require`: stop if no usable profile |
| `--profile-key NAME` | derived | explicit storyboard key |
| `--profile-store DIR` | `~/.local/state/arp/profiles` | store location |
| `--reconverge` | off | ignore the stored layout for this run (seed 1 per GPU), still write a new record |
| `profile_drift_percent` | 25 | drift threshold |
| `profile_storage_floor_gib` | 50 | storage floor in preflight |

`--gpu-worker-counts` (an explicit exact layout) bypasses profiles for the layout, but
still writes a record (marked `converged: "user"`) so that resource figures are known.

Manifest section `job_profile`: lookup result (exact / related / none, record path),
match-key differences if rejected, preflight table, seed and ceiling per GPU, drift
results, written record path. Events: `PROFILE_MATCH`, `PROFILE_PREFLIGHT`,
`PROFILE_SEEDED`, `PROFILE_DRIFT`, `PROFILE_WRITTEN`.

## 7. Safety

- Profiles only choose a starting point. VRAM reserve, interrupt below half the reserve,
  host RAM floor, CPU gate and CPU headroom, telemetry-loss stop: all stay active and
  unchanged.
- A corrupt, unreadable or wrong-schema record is ignored with a note, never fatal.
- No record is written from a failed or interrupted run, so a bad run cannot teach a
  bad layout.
- The store holds no scene content, only paths, hashes and measurements.

## 8. Validation plan

Host tests (simulated):

- Key derivation: version suffix handling, explicit key, match-key differences reject reuse.
- Lookup order: exact identity before related; newest; corrupt record skipped.
- Preflight arithmetic for each resource; shrink order; storage refusal.
- Seeded starts in parallel; converged GPUs run no rounds; lower-bound GPUs continue rounds.
- A guard retiring a seeded worker reduces the layout, the job finishes.
- Records written only on success; `converged` states set from stop reasons; drift marks lower bounds.

Native (one handoff, about 15 minutes; no induced load on the workstation):

1. Elastic run on the small scene → writes a profile.
2. Same job again → exact match, seeded fixed layout. Compare time to full layout and
   steady fps with run 1.
3. Edited copy of the scene (`…_v002.blend`, e.g. one object moved) → related match,
   drift check within tolerance, seeded fixed.
4. Large scene at different samples → match-key rejection, elastic.

The shrink path under a busy machine is covered by host tests only; creating artificial
CPU, RAM or VRAM pressure on the workstation stays off limits.

## Decisions (Human User, 2026-12-04)

1. Job key: derived automatically, stripping only explicit version markers
   (`_vN`, `-vN`, `.vN`), never plain trailing numbers; `--profile-key` overrides.
2. Lower-bound GPUs: a seeded run continues rounds up to the policy ceiling (8).
3. Store: per user in `~/.local/state/arp/profiles` (override `--profile-store`);
   nothing is written next to the scene.

## Implementation notes

- **Exact vs related** is reported (`job_profile.lookup`) but both are handled the same:
  the drift check always runs. The identity includes the frame range, so the same scene
  with other frames is a related match.
- **Match key**: render settings, threads per worker, Blender version and build hash, HIP
  runtime folder, and per GPU vendor, backend and policy name. Driver versions and total
  VRAM are not read by ARP today and are not part of it.
- **`user` state** (from `--gpu-worker-counts`) is treated as a lower bound: a later
  elastic run seeds that layout and rounds continue above it.
- **Drift** is computed from the steady part of the run when the last frame is handed
  out (fps per worker over up to 60 s after the last worker change plus settle),
  not after the first window; it only affects the record that is written.
- **Tail layout**: the record's layout is the number of running workers per GPU when
  the last frame is handed out. Guard interventions (VRAM retire or interrupt, capacity
  refusal) mark that GPU `limited`.
- **Preflight** samples for 10 s before any worker starts, while the pool lock is held.
  A preflight that shrinks the seed keeps the planned ceiling, so rounds can grow back.
- Profiles are skipped for `--dry-run`; a failure to write a record is noted
  (`PROFILE_WRITE_FAILED`) and never fails the job.
