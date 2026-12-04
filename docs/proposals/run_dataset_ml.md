# Proposal: run dataset and a learned layout predictor (experiment)

Status: Phase 0 (collection) implemented on `fix/denoise-device` (`arp/run_dataset.py`,
`arp/scan_scene_features.py`), pending native validation (handoff 0025). Human User request
2026-12-04. See "Implementation notes (Phase 0)" at the end. This is a science
project, not a product feature: collect data from every ARP run, then find out how
accurately the converged layout of a never-rendered scene can be predicted. ARP's
behaviour does not depend on any prediction until the results justify it.

## Research questions

- **Q1:** Can the converged workers per GPU be predicted for a scene ARP has never rendered?
  - *From the scene alone:* a read-only scan plus one evaluated frame.
  - *With a probe:* the scan plus 10–20 s of one warm worker per GPU.
- **Q2:** Which inputs matter? In particular, does the scene scan add anything beyond the probe?
- **Q3:** Can the resource needs per worker (VRAM, host RAM, CPU) be predicted from the scan?
  This is expected to be easier, and the predictions are useful on their own.

**Kill criterion:** if the scene scan makes launches tedious (its duration is
recorded in every run), the scan is switched off and the project ends. The run
measurements stay useful for job profiles.

## Hypotheses (to be tested, not assumed)

- **H1:** VRAM per worker is predictable from the scan within ±15% on unseen scenes; RAM per worker likewise.
- **H2:** With scan and probe, the converged count is within ±1 for at least 80% of GPU-runs on unseen scenes.
- **H3:** The probe carries most of the count information. One warm worker's GPU busy fraction b and its frame time give a first estimate N ≈ ceil(1/b). The scan improves on that only for scenes whose per-frame CPU work varies (animation, simulations, many output passes).
- **H4:** Label noise limits all models. Identical GPUs in one run, and repeated runs of one scene, differ by up to one worker (report 0023). Accuracy cannot be better than the agreement between repeats.

## Data per run

One record per complete or incomplete run, written locally next to the job profiles
(`~/.local/state/arp/dataset/`, one JSON file per run, schema `arp-run-1`). Only numbers
and hashes: scene paths are hashed, no scene content, nothing is committed to the public
repository. The report data that goes into the repository is aggregated and sanitized.

### A. Scene scan (inputs, before any worker starts)

A second background Blender pass, `scan_scene_features.py`. It is read-only and never
renders or saves; unlike the dependency scan, it evaluates the scene. It has its own
timeout (300 s), and a failure only drops the features, never fails the job. It runs before the
first worker so it does not disturb the probe. The pass records its own duration and
peak RSS (the scene's host memory footprint is itself a feature).

| Group | Features | Expected to explain |
|---|---|---|
| File and assets | .blend size; linked libraries count and size; external file count and size by type | load time; weak memory signal |
| Images | count; Σ w × h × channels × bytes per channel (decoded size); UDIM tiles; largest image; HDRI size | VRAM, RAM |
| Geometry (evaluated at render level, frame 1) | triangles; objects; unique meshes vs instances (Σ instanced triangles); curves and hair strands; point clouds; volumes (voxel count or VDB size) | VRAM, BVH build time |
| Shading | materials; total shader nodes; procedural vs image textures; subsurface, volume shaders, true displacement, emission-only | frame time, kernel compile time |
| Lights | count by type; light tree on/off; world strength from HDRI or constant | frame time |
| Render settings | resolution; samples; adaptive threshold; max bounces per type; caustics; motion blur; denoiser and device; persistent data; film transparency | frame time; CPU share per frame |
| Output | view layers; passes (depth, normal, vector, object/material index, cryptomatte, AOVs); format, bit depth, compression; compositor on/off | CPU save time per frame, a likely driver of extra workers in computer-vision jobs |
| Animation | frame range; animated objects (transform only vs deforming: armatures, shape keys, animated modifiers, geometry nodes); simulation caches (size); camera path; drivers | per-frame CPU work |
| Per-frame evaluation | wall time to evaluate the dependency graph for 3 frames (first, middle, last); timed in the scan, no render | CPU work per frame for each worker |

The engineering, computer-vision and robotics focus mostly shows up as:
- CAD imports with many objects and triangles but few textures;
- instanced fleets or parts;
- procedural materials;
- many output passes;
- multiple cameras;
- long camera or robot trajectories.

These features are chosen to cover that.

### B. Probe (inputs, measured, 10–20 s)

An elastic run already has one: until the first round, each GPU runs exactly one warm
worker, and round 1's before-window (20 s) measures it. The record stores per GPU:

- one-worker fps;
- mean GPU utilization (busy fraction b);
- median power;
- CPU per worker;
- RSS and VRAM of that worker;
- time from spawn to its first frame (load, kernel compile, BVH build).

Seeded runs (job profiles) have no one-worker window; their probe fields stay empty.

### C. Labels (what is predicted)

- **Per GPU:**
  - converged count and its state (`rule`, `ceiling`, `limited`, `user`).
    Only `rule` (and `ceiling`) are exact labels; `limited` is a lower bound (a censored label);
  - the scaling curve: fps at each worker count measured in the rounds (1, 2, …, N+1),
    with σ. This is richer than the count: a model can predict the curve, and the 4% rule then picks the count;
  - VRAM peak per worker.
- **Per worker:** RSS peak and steady CPU.
- **Per run:** steady total fps, time to the final layout, guard interventions.

### D. Context (for comparability, not prediction)

- GPU model, VRAM total, backend; driver and runtime versions; Blender version and build;
- CPU model and cores; RAM;
- base load at start (host CPU, VRAM held by others);
- host CPU temperature (observation only);
- ARP version and admission parameters (window, threshold, ceiling).

A run with other admission parameters produces different labels and is analysed separately.

### E. Timing and cost of collection

Scan duration and peak RSS, probe length, and their share of the job's wall time. These
numbers decide the kill criterion.

## Independence of labels and job profiles

A seeded run with a converged profile does not converge again, so it adds no independent
label. Only lower-bound GPUs and first runs of a job do. To measure label noise (H4)
and collect repeat labels, some runs must converge from scratch: `--reconverge`, or
`--profile off`. This is a choice for the Human User (see questions).

## Analysis plan

- **Phase 0 — collect (implementation):**
  - dataset record, scene-feature scan, probe fields, aggregation script;
  - default on, local only;
  - `--dataset off` switch, and a policy key to disable the scan.
- **Phase 1 — describe (about 30 runs):**
  - scan and probe cost;
  - label noise from repeats and from identical GPUs;
  - physical baselines:
    - VRAM ≈ a + Σ image bytes + k × triangles;
    - N ≈ ceil(1/b).
- **Phase 2 — model (about 100 runs, at least 15 distinct jobs):**
  - per GPU model:
    - gradient-boosted trees and linear models on log-scaled features;
    - an ordinal model for the count;
    - a curve model (fps at k workers).
  - **Evaluation:**
    - grouped cross-validation by job key, so versions of a scene never sit on both sides;
    - metrics: exact-count accuracy, ±1 accuracy, mean absolute error, and calibration of predicted VRAM.
  - **Compared with:**
    - the median count;
    - probe-only N ≈ ceil(1/b);
    - formula baselines.
  - Censored labels are used as lower bounds, not as exact values.
- **Phase 3 — optional use:**
  - only if H2 holds: predictions seed the first run of a new job as a lower bound (like a job profile), and rounds continue;
  - predicted VRAM and RAM can feed the preflight.

**Data diversity:** real jobs are the main source. If the space is too thin (say all jobs
are small CAD scenes), parametric synthetic scenes can fill gaps. Examples: triangles,
textures, passes and samples varied on purpose. They are kept separate in the analysis
so they do not bias the evaluation on real jobs.

## Safety

- The scan is read-only: background Blender with autoexec off, never rendering or saving. It runs before any worker, under the pool lock, with a timeout and cooperative stop.
- No prediction changes ARP's behaviour before Phase 3, and even then only as a starting layout with all guards active.
- Collection never fails a job: record or scan errors are noted and skipped.

## Decisions (Human User, 2026-12-04)

1. Independent labels: every 5th run of a job converges from scratch automatically
   (the 4 runs before it were seeded from a profile), in addition to `--reconverge`.
   Counted per job key from the profile store; policy key `profile_reconverge_every`
   (5, 0 disables). The run still writes a profile, so the next 4 runs use the fresh layout.
2. Synthetic scenes: not now; revisit once enough real-world data exists.
3. Order: Phase 0 is implemented after report 0024.
4. Storage: one JSON file per run (`~/.local/state/arp/dataset/`, schema `arp-run-1`) is the
   original data, written by ARP. An offline aggregation script rebuilds a SQLite file
   (`dataset.sqlite`, Python's built-in `sqlite3`) with linked tables (runs, GPUs, workers,
   rounds, scaling points) from those files whenever needed. The SQLite file is derived and
   can be deleted at any time; ARP never writes to it, so its table layout can change
   without touching ARP.

## Implementation notes (Phase 0)

- **ARP's scene scope limits the features.** ARP accepts only static-asset scenes: the
  dependency scan rejects modifiers, geometry nodes, particles, volumes and other cache
  datablocks, drivers, compositor nodes and sequencer strips. Hair, volumes, simulations
  and modifier-level geometry therefore cannot occur yet. Render-level geometry equals
  the mesh data (no evaluation needed). Collection instances, curves and text objects,
  keyframed transforms and shape keys remain. The scan still records the evaluated
  instance and triangle counts and the per-frame evaluation time, for when the scope widens.
- **Output passes:** ARP workers write PNG (combined) only. View-layer passes are recorded
  as a render-cost feature, not as a save-time feature.
- **Scan:** `arp/scan_scene_features.py` runs in background Blender after the
  identity and before the profile preflight, inside the pool lock.
  - Timeout 300 s, then SIGINT, then SIGTERM, to its own child only.
  - Duration and peak RSS (from the child's own rusage) are recorded.
  - Feature groups: files, images (reading an image's size loads it, so the decoded size
    is real), geometry, shading, lights, render, animation, frame evaluation (3 frames),
    evaluated.
  - Each group fails independently.
- **Probe:** captured at the first round that opens with one worker per GPU. It holds
  the before-window per GPU (fps, power, utilization with errors), steady CPU per
  worker, peak RSS and VRAM. Seeded runs have none.
- **Record** `arp-run-1`, one JSON per run, complete or not, in `--dataset-dir`
  (default `~/.local/state/arp/dataset`). It holds:
  - settings and admission parameters;
  - context (CPU model, cores, RAM, kernel, driver strings, GPUs with total VRAM where sysfs gives it);
  - scene scan, profile use, probe;
  - labels: tail layout, states, ceilings, steady fps;
  - scaling points (every round verdict with all signals), rounds, first-frame times,
    resources, throughput, guard interventions.

  Paths are not stored; the job key is hashed.
- **SQLite:** `python -m arp.run_dataset sqlite [--dataset-dir D] [--out F]` rebuilds tables
  `runs` (one wide row per run; scene features as `f__group__name`), `gpus`, `scaling`,
  `workers`.
- **Every 5th run:** `arp.profile_reconverge_every` (5). Profile records carry `seeded`. When
  the newest matching records include `every - 1` consecutive seeded runs, the run converges
  from scratch (`job_profile.reconverge_reason`).
- **Switches:** `--dataset off` (no record, no scan); `arp.dataset_scene_scan: false` (record without scan).

## Data-quality fixes after report 0025

- **Unreadable images** (Blender could not decode the synthetic fixture's PPM) count as
  `images.unreadable` with `images.complete = false`; totals cover readable images only and
  must be treated as missing when incomplete. Blender's warning lines during the scan
  are kept in `scene_scan.warnings` (SQLite `runs.scan_warnings`).
- **Saved vs effective settings:** engine, resolution, samples, denoising and persistent data
  that ARP's workers override sit under `render.saved` (SQLite `f__render__saved__*`). Use
  the run's `settings` for the effective values.
- **Run-relative times:** probe windows, round openings and scaling windows are seconds from
  pool start (manifest `worker_admission.monotonic_origin`).
- **Label kinds** per GPU: `exact` (rule or ceiling with a steady window), `lower_bound`,
  `none` (SQLite `gpus.label_kind`).
- **Job profiles:** a short seeded run whose last frame was handed out before every seeded
  worker started keeps the seeded count, and the profile's fps for it. In report 0025, R1's
  tail of 4 on GPU 07 would otherwise have shrunk the profile. A guard intervention or a
  round-rule cap still records what actually held (`unreached_seed` lists such GPUs).
