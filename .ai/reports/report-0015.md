# Report 0015 — One HIP GPU, 2 versus 3 workers

**Status: Complete.** Both HIP03-only exact-count runs finished with 1,250 validated frames. The third worker was admitted by the unchanged resource guards. The 3W steady-state rate was 11.90% higher than 2W in this pair. **These single, non-alternating runs cannot separate a small difference from run-to-run variation** and are descriptive, not a benchmark finding. No merge.

## Setup and outcome

Transferred `e38cb49`; built and installed a fresh wheel in a new venv and ran the host suite: **193 tests passed**. Copied the reviewed report-0014 policy locally, including the HIP 6.4.4 runtime and its 5 s GPU gate setting. The enabled, selected device was HIP `0000:03:00.0`, policy `min_free_mib=512`; exact layouts selected only that BDF, with 2 then 3 workers. Manifests confirm no NVIDIA or HIP07 workers started. Exact-count mode bypasses the utilization admission gate by design but retains VRAM, CPU, RAM and safety guards. Both runs requested and used a **512 MiB** reserve. No code, policy-rule, threshold, reserve, system, driver, ROCm or Blender changes.

REF-EXTERIOR-0008 SHA256 matched DATA: `953ae74aec6d8a25291429b51d7aed464cc2eb2bd67ee7423cad360173e744fb`. Both runs used frames 1–1250, 1280×720, 16 samples, GPU denoise, and six CPU threads per worker. Scene animation ends at frame 240, so later frames are static. Before each run, read-only NVIDIA compute-process and GPU-device-holder checks found no other GPU processes. The 2W run preceded 3W; their active process times totaled **629.18 s**, within the 720 s budget. Lowest sampled disk availability was **118.45 GB**, above the 50 GB floor; no output was deleted. External FPS is 1250 divided by child-process wall time; render-phase FPS is from the manifest.

| Run | Exit / validated | Process wall s | External FPS | Render FPS | Last warm s | Mean host CPU % | Peak workers | Capacity refusals |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 2W | 0 / 1250 | 327.091 | 3.8216 | 3.8344 | 15.590 | 8.54 | 2 | 0 |
| 3W | 0 / 1250 | 302.093 | 4.1378 | 4.1531 | 23.695 | 11.57 | 3 | 0 |

Both manifests report `exact_layout_satisfied=true`, no failures, unconfirmed releases or refusal PIDs, zero CPU-gate blocked episodes, and no restarts. All 2/3 workers exited 0 with reason `shutdown`. Each HIP worker's `worker_runtime` mapped `libamdhip64.so.6.4.60404` from the dedicated HIP 6.4.4 runtime.

## Steady state

The window begins at the last worker's `warm` manifest event and ends at the final pending-frame assignment in timestamped `supervisor.log`. Log timestamps were aligned to manifest event seconds using the first spawn event; log resolution is 1 ms. Validated `completions.jsonl` entries with timestamps in the half-open window were counted and divided by its duration; per-worker rates use the same common duration. The warm-up completions are excluded. Independently sampled sysfs CSV timestamps were aligned to the manifest UTC start time. Values below are arithmetic mean / median over the same window.

| Run | Window s (start–tail) | Frames | Total FPS | Per-worker FPS, slots 1–3 | Samples |
|---|---|---:|---:|---|---:|
| 2W | 15.590–325.054 (309.464) | 1246 | 4.0263 | 2.0067 / 2.0196 | 309 |
| 3W | 23.695–299.814 (276.119) | 1244 | 4.5053 | 1.5030 / 1.4849 / 1.5175 | 276 |

| Run | GPU utilization % mean / median | Average power W mean / median | SCLK MHz mean / median | Edge °C mean / median | Junction °C mean / median |
|---|---|---|---|---|---|
| 2W | 97.28 / 100 | 257.66 / 262 | 3106.23 / 3163 | 65.64 / 69 | 85.05 / 87 |
| 3W | 99.47 / 100 | 282.11 / 284 | 3133.17 / 3150 | 69.83 / 71 | 89.36 / 90 |

Sampling was approximately once per second into `out/handoff-0015/run-{2,3}w/sysfs.csv`; no sampling errors were recorded. Under PCI device `0000:03:00.0`, the files were `gpu_busy_percent`, `mem_info_vram_used`, `mem_info_vram_total`, and `hwmon/hwmon8/{power1_average,freq1_input,temp1_input,temp2_input}`. The hwmon labels identify these as PPT average power, SCLK, edge and junction respectively. Units were converted from microwatts, hertz and millidegrees; readings are whole-device samples, not per-process power. The power sample ranges were 98–395 W and 201–353 W, respectively; brief sysfs readings should not be treated as independently verified instantaneous board-power peaks.

## VRAM

| Run | Peak sampled used MiB | Minimum sampled free MiB | `final_required_worker_bytes` | Reserve MiB |
|---|---:|---:|---:|---:|
| 2W | 7273.82 | 25350.18 | 4085596160 | 512 |
| 3W | 10860.18 | 21763.82 | 3775221760 | 512 |

Free was calculated from the sysfs total minus used; these sampled minima match the manifest minima. The 3W third launch had **26,627,719,168 bytes** free, greater than its launch estimate plus reserve (**4,312,092,672 bytes**); no forced admission or lowered reserve was used. Effective floor and reserve were each 536,870,912 bytes. Sampled extrema are not instantaneous guarantees.

## Comparison and limitations

| Metric | 2W | 3W | 3W vs 2W |
|---|---:|---:|---:|
| Steady FPS | 4.0263 | 4.5053 | +11.90% |
| External FPS | 3.8216 | 4.1378 | +8.28% |
| Mean utilization | 97.28% | 99.47% | +2.26% relative (+2.20 percentage points) |
| Mean power | 257.66 W | 282.11 W | +9.49% |
| Mean SCLK | 3106.23 MHz | 3133.17 MHz | +0.87% |
| Mean edge temperature | 65.64 °C | 69.83 °C | +6.38% (+4.19 °C) |
| Mean junction temperature | 85.05 °C | 89.36 °C | +5.07% (+4.31 °C) |
| Minimum free VRAM | 25350.18 MiB | 21763.82 MiB | −14.15% |
| Mean host CPU | 8.54% | 11.57% | +35.50% relative (+3.03 percentage points) |

Report 0014's all-GPU 3/3/3 steady HIP03 rate was **4.4904 FPS**, versus **4.5053 FPS** here with HIP03 alone and three workers (+0.33% descriptively). Different workloads, periods and concurrent GPU activity limit this comparison. The project benchmark rule requires at least three fresh alternating runs per variant, with median and spread; this single pair cannot establish a repeatable effect or distinguish small differences from variation.

## Diagnostics and limits

Worker logs contained no matched HIP/OIDN error or `CANCELLED`; supervisor logs contained no `CancelledError`. Read-only kernel journal follow produced no amdgpu warning, `svm_range_restore_work`, or hardware stop signal, and no journal access error. It did record unrelated AppArmor denials for a Samba service; no system changes were made. Journal silence is not proof of health. After completion, NVIDIA compute-process and GPU-device-holder checks found no owned processes. Raw logs, CSVs and policy remain under `out/handoff-0015/`; no private assets were committed.

No alternating repetitions, broader benchmark, stability run, NVIDIA-worker run, run using the second HIP GPU, or GitHub Actions were performed.
