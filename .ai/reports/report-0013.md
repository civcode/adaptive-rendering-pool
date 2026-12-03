# Report 0013 — NVIDIA-only 3 versus 4 workers

**Status: Complete.** Both exact-count runs finished with 1,650 validated frames. The fourth worker was admitted by the unchanged resource guards. The 4W steady-state rate was 0.43% higher in this pair, while its external rate was 1.72% lower. **These single, non-alternating runs cannot distinguish a small difference from run-to-run variation**; they are descriptive, not a benchmark finding. No merge.

## Configuration and checks

Transferred commit `ec685e2`; installed a freshly built wheel in a new venv and ran the host suite: **193 tests passed**. Used the reviewed report-0012 policy copy; NVIDIA `0000:04:00.0` was enabled as OptiX with `min_free_mib=512`. The exact layouts selected only that BDF, respectively 3 and 4 workers; manifests confirm no HIP worker started. Exact-count mode bypasses the utilization admission gate by design, but retains VRAM, CPU, RAM and safety guards. Both runs requested a 512 MiB VRAM reserve; the effective reserve and floor were each 536,870,912 bytes. No rule, reserve, code, driver, system or Blender changes.

Both used REF-EXTERIOR-0008, SHA256 verified as `953ae74aec6d8a25291429b51d7aed464cc2eb2bd67ee7423cad360173e744fb`, frames 1–1650, 1280×720, 16 samples, GPU denoise, and six CPU threads per worker. The scene animation ends at frame 240, so most frames are static. Before each run, read-only NVIDIA compute-process and GPU-device-holder checks reported no other GPU processes. Sampling used the requested `nvidia-smi` fields at approximately 1 Hz, with CSVs retained under the respective `out/handoff-0013/run-{3,4}w/` directories.

The 3W run preceded 4W; active process wall times totaled **577.16 s**, within the 720 s budget. Lowest sampled disk availability was **111.03 GB**, above the 50 GB floor; no output was deleted. External FPS is 1650 divided by child-process wall time; render-phase FPS is from the manifest.

## Outcomes

| Run | Exit / validated | Process wall s | External FPS | Render FPS | Last warm s | Mean host CPU % | Peak workers | Capacity refusals |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 3W | 0 / 1650 | 286.075 | 5.7677 | 5.8057 | 19.749 | 10.72 | 3 | 0 |
| 4W | 0 / 1650 | 291.080 | 5.6685 | 5.6985 | 26.342 | 13.24 | 4 | 0 |

Both manifests report `exact_layout_satisfied=true`, no failures, unconfirmed releases or refusal PIDs, zero CPU-gate blocked episodes, and no restarts. All 3/4 workers exited 0 with reason `shutdown`.

## Steady state

The window begins at the last worker's `warm` manifest event and ends when the final pending frame is assigned, from the timestamped supervisor `ASSIGN` log. Log timestamps were aligned to manifest event seconds using the first spawn event; log timestamps have 1 ms resolution. FPS counts validated `completions.jsonl` entries with timestamps in the half-open window, divided by its duration; per-worker FPS uses each worker's completions over that same common duration. CSV timestamps were aligned with the manifest's UTC start time using the host's local timezone. The last warm event occurs after each worker's first frame, so the count excludes those warm-up completions. CSV values below are arithmetic mean / median over the same window, not ARP-filtered readings.

| Run | Window s (start–tail) | Frames | Total FPS | Per-worker FPS, slots 1–4 | NVIDIA samples |
|---|---|---:|---:|---|---:|
| 3W | 19.749–283.229 (263.480) | 1644 | 6.2396 | 2.0609 / 2.0874 / 2.0912 | 263 |
| 4W | 26.342–288.366 (262.024) | 1642 | 6.2666 | 1.5571 / 1.5647 / 1.5724 / 1.5724 | 262 |

| Run | GPU utilization % mean / median | Power W mean / median | SM MHz mean / median | Temperature °C mean / median | Memory clock MHz mean / median |
|---|---|---|---|---|---|
| 3W | 99.01 / 100 | 188.41 / 189.35 | 2790.06 / 2790 | 60.85 / 60 | 10251 / 10251 |
| 4W | 99.91 / 100 | 190.37 / 191.03 | 2790.11 / 2790 | 61.19 / 61 | 10251 / 10251 |

The sampled power limit was 285 W in both windows. The 4W/3W changes in mean utilization, power, SM clock and temperature were respectively **+0.91%, +1.04%, +0.002%, +0.56%** (utilization difference +0.90 percentage points; temperature +0.34 °C). Mean host CPU increased 23.5% relatively. These ratios and the FPS figures do not establish causal or repeatable improvements.

## VRAM

| Run | Peak `nvidia-smi memory.used` MiB | Minimum ARP sampled free MiB | `final_required_worker_bytes` | Reserve MiB |
|---|---:|---:|---:|---:|
| 3W | 11188 | 4755 | 3908042752 | 512 |
| 4W | 14897 | 1046 | 3908042752 | 512 |

Peak sampled used increased 33.15%; minimum sampled free fell 78.00% (3709 MiB). The fourth launch had **5,032,116,224 bytes free**, exceeding the measured worker requirement plus reserve (**4,444,913,664 bytes**); no forced admission or lowered reserve was used. The CSV's `memory.total - memory.used` minimum was 5188/1479 MiB, respectively, and is not the same as the driver's reported free memory due to other/reserved accounting; the ARP free-memory minimum is reported separately. All minima and maxima are sampled, not instantaneous guarantees.

## Diagnostics and limits

Worker render logs contained no matched OptiX/CUDA/OIDN error or `CANCELLED`. The read-only kernel journal follow produced no NVRM/Xid or other stop signal and no journal access error; absence of journal messages does not prove hardware health. After completion, NVIDIA compute-process and GPU-device-holder checks found no remaining owned processes. Raw logs and the policy remain local in `out/handoff-0013/`; no private assets were committed.

No alternating repetitions, broader benchmark, stability run, HIP run, or GitHub Actions were performed. The benchmark rule requires at least three fresh alternating runs per variant, with median and spread; this pair is insufficient to draw a performance conclusion.
