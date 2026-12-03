# Report 0012 — GPU utilization admission and single VRAM reserve

**Status: Complete with qualification; Tier escalation recommended for admission-method review.** Two requested native runs completed, followed by one native confirmation of an ordinary gate race fix. All completed 3,600 validated frames. The original second run exposed a worker launch with a >90% launch-time observation; the fix rechecks the existing gate immediately before launch. The fixed run had no such violation, but its NVIDIA GPU eventually admitted a fourth worker after a transient low window despite a 98.33% mean at three workers. The gate is not a permanent cap and first exceeding 90% does not permanently stop scaling. No merge or change to the gate method, window, threshold, or reserve rules.

## Setup and validation

Transferred `b9777c7`; reference SHA256 matched DATA (`953ae74aec6d8a25291429b51d7aed464cc2eb2bd67ee7423cad360173e744fb`). Both original runs and the fixed confirmation used frames 1–3600, 1280×720, 16 samples, GPU denoise, ceiling 6, 512 MiB requested reserve, default GPU gate 90%/10 s, and the reviewed report-0011 policy copied locally with HIP 6.4.4 and all three dedicated GPUs. Policy min_free_mib was 512 for each; integrated GPU disabled. Six CPU threads per worker; CPU gate 80%. Scene animation ends at frame 240, so later frames are static.

Fresh venv and wheel: 192 host tests passed initially; after fix, rebuilt wheel and 193 host tests passed, including a new supervisor-loop regression. The wheel was installed in the venv for native runs. `libnvidia-ml.so.1` was present; every manifest identifies NVIDIA source `nvml`, with 0.5 s sampling (AMD also 0.5 s), max age 6 s, minimum 3 samples. The initial local monitoring harness had a NameError before the ARP CLI finished importing; it sent SIGINT and reaped that process before any worker was launched. It was corrected and the two actual requested runs used fresh directories. No project code changed for the harness.

Active native runs consumed 269.47 + 269.43 + 270.36 = **809.26 s**, plus the aborted pre-import attempt, within the 900 s hardware budget. Lowest sampled disk was 116.42 GB; the 50 GB floor was never approached. Outputs, local policy, monitoring and logs remain under `out/handoff-0012/`; no outputs deleted.

## Runs

Device order throughout: HIP `03`, OptiX `04`, HIP `07`. External FPS = 3600 / supervisor process wall time; render FPS and device FPS use manifest render-phase duration. These are descriptive single observations, not a benchmark.

| Run | exit / frames | external / render FPS | peak workers 03/04/07 | frames 03/04/07 | device FPS 03/04/07 | mean CPU % | GPU blocked episodes 03/04/07 |
|---|---|---|---|---|---|---:|---|
| 1 original | 0 / 3600 | 13.360 / 13.429 | 3/3/3 | 1055/1484/1061 | 3.9355/5.5359/3.9579 | 29.14 | 3/3/3 |
| 2 original | 0 / 3600 | 13.361 / 13.433 | 3/3/3 | 1079/1471/1050 | 4.0263/5.4890/3.9181 | 29.36 | 4/3/3 |
| fixed confirmation | 0 / 3600 | 13.316 / 13.390 | 3/4/3 | 1070/1481/1049 | 3.9798/5.5085/3.9017 | 29.27 | 5/4/3 |

Every run had zero CPU-gate blocked episodes, capacity refusals, reported unconfirmed releases or refusal PIDs, failures, and restarts. Memory-monitor resource samples had no errors; GPU samples had zero invalid values and maximum per-device sample gaps were 0.687/0.708/0.768 s, respectively, below the 6 s freshness limit. All 9/9/10 workers respectively exited 0 with reason `shutdown`. Each first GPU worker is deliberately exempt from the utilization gate.

## Every extra-worker spawn

Rows give GPU/slot, gate average % / number of samples / settled seconds. Reason was null (allowed) for all except the explicitly marked original run 2 violation. All settled times exceeded 10 s. Times are gate observations recorded at spawn, not whole-count averages.

| Run | 03#2 | 04#2 | 07#2 | 04#3 | 07#3 | 03#3 | 04#4 |
|---|---|---|---|---|---|---|---|
| 1 | 76.12/17/19.84 | 47.22/18/13.12 | 70.79/19/27.08 | 75.56/18/13.24 | 89.88/17/16.21 | 87.88/17/107.31 | — |
| 2 | 76.53/17/20.77 | 71.28/18/13.05 | 73.94/18/27.77 | 89.76/17/13.28 | 89.83/18/17.36 | **90.47/17/79.10; above threshold, not allowed** | — |
| fixed | 79.33/18/19.77 | 62.74/19/13.28 | 69.84/19/27.21 | 89.44/18/31.92 | 89.67/18/46.68 | 87.12/17/100.14 | 89.12/17/137.87 |

**Defect and correction:** `decide()` selected an eligible GPU, then a fresh sample was added before the launch loop; the launch was not rechecked against that changed observation. In run 2, 03#3 at 110.24 s recorded `allowed=false`, `reason=utilization above threshold`, 90.47%. Added a launch-boundary recheck for extra workers, preserving the first-worker and explicit required-layout exemptions. The same observation is recorded on the spawn. Added a regression simulating a permissive decision followed by a blocked launch-time reading. Fixed confirmation's seven extra-worker observations were all allowed, fresh and settled, including the NVIDIA fourth. No extra spawn before the full window was observed in any run.

## Utilization by warmed worker count

Mean raw `gpu-samples.jsonl` values, grouped by live worker count after the most recent membership event was the corresponding warm event, through the next membership change. Values are mean % (sample count), not the rolling gate mean; brief transient and tail samples are included.

| Run/device | 1 | 2 | 3 | 4 |
|---|---|---|---|---|
| 1 / 03 | 72.80 (35) | 93.93 (186) | 99.56 (215) | — |
| 1 / 04 | 42.96 (23) | 78.67 (24) | 97.78 (364) | — |
| 1 / 07 | 75.69 (49) | 89.66 (29) | 99.28 (345) | — |
| 2 / 03 | 75.78 (37) | 96.12 (138) | 99.24 (261) | — |
| 2 / 04 | 66.46 (24) | 88.96 (24) | 98.11 (362) | — |
| 2 / 07 | 74.32 (50) | 91.61 (31) | 98.95 (340) | — |
| fixed / 03 | 77.06 (36) | 94.02 (175) | 99.13 (228) | — |
| fixed / 04 | 66.17 (24) | 91.79 (57) | 98.33 (234) | 99.95 (95) |
| fixed / 07 | 65.86 (50) | 96.01 (82) | 99.15 (293) | — |

Both AMD GPUs eventually settled at 3; NVIDIA at 3 in original runs and 4 in fixed. All were repeatedly blocked by the utilization gate below ceiling; at 3/4 their warmed-count means were ~98–100%. This is consistent with the final limit being utilization, but not a permanent stop at the *first* filtered crossing: the rolling mean can later fall below 90 and resume admission. Run 2's 03#3 was the identified race. A fourth NVIDIA worker did start in the fixed run at 209.87 s after a 89.12% window, even though its preceding full three-worker mean was 98.33%. The gate's stopping points therefore vary with short low-utilization windows. **Tier escalation recommended:** assess whether this behavior is desirable and whether whole-GPU busy reflects useful throughput; the report-0011 ceiling-6 AMD runs did not show an obvious FPS improvement over ceiling 3, but these single runs cannot prove optimal worker counts.

External read-only samples were collected about every 2 s. For example in fixed at ~89/134/179 s, AMD03/07 sysfs were 100/100, 100/99, 100/100%; `nvidia-smi` was 97/100/100%; nearest ARP readings were 100/99/100, 100/100/100, 100/100/100 (03/04/07). Samples are asynchronous and need not match exactly. In original run 1, rapidly varying values differed more (e.g. at ~89 s external 52/99/100 versus ARP nearest 88/99/91), so these comparisons establish plausible live readings, not synchronized equality.

## VRAM evidence and comparisons

All manifests report `reserve_bytes` and `requested_reserve_bytes` **536,870,912 bytes**, with per-device floor 536,870,912 bytes. Thus effective reserve for each device is 512 MiB, the maximum of the single job reserve and its 512 MiB policy floor. Final required worker bytes (03/04/07): run 1 `3783602176/3908042752/3783602176`; run 2 `3783610368/3908042752/3783610368`; fixed `3783606272/3908042752/3783606272`. No `VRAM_RESERVE_RAISED` was found.

Minimum independently sampled free VRAM MiB (03/04/07): run 1 **21763/4778/21763**; run 2 **21763/4756/21763**; fixed **21763/1047/21785**. NVIDIA did not reach four in original runs; its minimum free memory remained above the final worker requirement plus reserve (4,444,913,664 bytes, about 4239 MiB), and it was blocked by the utilization gate. In fixed, NVIDIA #4 launched with **5,032,116,224 bytes** free, greater than that requirement; afterwards its sampled minimum was 1047 MiB. This confirms the fourth can fit under the single reserve, without deliberately inducing pressure. Sampled minima are not instantaneous minima.

Report 0011's gate-off ceiling-3 / ceiling-6 reference per-GPU render FPS were 4.1233/5.6340/3.8734 and 4.0671/5.5684/3.8094, respectively, versus this report's 3.9355/5.5359/3.9579, 4.0263/5.4890/3.9181, and fixed 3.9798/5.5085/3.9017. No benchmark or causal claim follows.

## Diagnostics and limits

Worker render logs contained no matched HIP/OIDN errors or `CANCELLED`; supervisor logs contained no `CancelledError`. All HIP worker runtime records mapped HIP 6.4.4; NVIDIA worker LD paths remained unset. Kernel follow logs were empty with no journal-access error; read-only kernel journal inspection found no matching stop signals or amdgpu warnings during the monitored interval, including `svm_range_restore_work`. Absence of journal events is not proof of hardware health. Recorded worker exit PIDs were gone; no owned Blender or ARP process remained. No stability run, gate-off run, benchmark campaign, further fixed repeat, or GitHub Actions was performed; the remaining budget was insufficient for another representative run.
