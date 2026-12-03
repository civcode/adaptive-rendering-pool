# Report 0004 — Phase B native validation and throughput

**Status: Complete with a stop-latency limitation.** `fix/phase-b` is ready for its scoped integration review, provided urgent stop is understood as an immediate cooperative interrupt request, not a guarantee of worker exit within seconds. The HIP workers took 18.9 and 35.7 seconds after the second signal to exit. No runtime changes made. No merge performed.

## Setup

Branch runtime `b682dde526395d1f76d088029f2fdbb5186140a0`; main comparison runtime `edaa22621500d8808c599282ec0a9b8a59a6eb72`, extracted with `git archive` into the handoff archive. Separate fresh venvs, system-site dependencies, locally built wheels: branch SHA256 `2c6cd8e9d0ee2bffbdf6cb846ca8385c4281f456f6524750df356033c76d58d9`, main `be8354b4a996ae2013af93e14c3fbd9e796bed472b0d8d7e56850a6500b03adc`. Branch full suite **159 passed** in its venv with installed `arp` imported before checkout test paths; explicitly script-based tests still invoke checkout scripts. Blender 4.5.17 LTS, Linux, 32 eligible logical CPUs. Logs, wheel environments, analysis, and copied inputs are in `out/handoff-0004/`.

Same copied report 0003 synthetic scene and texture for all comparisons, scene SHA256 `201d0143348b6a0ccef91d673ec4fda94cc08d24f4de45f87da006933949b925`; texture SHA256 `dd8c6d628dd3ecdd90f5871d1480a1404e896be429aa5442568183eef569212b`. One job and reviewed policy: frames 1–120, 640×360, 8 samples, denoise on, output FPS metadata 30; HIP03, OptiX04 and HIP07, iGPU disabled. Serialized elastic admission, cap 3/device, 6 threads/worker, CPU gate 80%, RAM floor 4096 MiB, scale-up/down/cooldown 5/3/30 s, zero initial worker estimate, batches 4 frames/2 s, persistent data on. Configured GPU floors 512 (AMD MB, NVIDIA MiB), effective 512000000/536870912/512000000 bytes. Reserve omitted from policy: main requested/effective **536870912 bytes**, branch **1073741824 bytes**. These are as-shipped configurations, not an isolated measurement of a specific change.

## Matched throughput comparison

Order main, branch, branch, main, main, branch; fresh outputs; all six exit 0 with complete 120-frame manifests. Wall FPS is frames divided by time from immediately before process creation through exit. Render FPS and FPS after first frame are calculated consistently by the branch harness from each run's validated completion records and supervisor events. Launch-to-first is first worker launch to first validated frame, not process startup to first frame. GPU ordering in the table: HIP03/OptiX04/HIP07; peak workers 2/1/1 for every run. Effective reserve is 512 MiB main and 1024 MiB branch in every run.

| Run | Variant | Exit | Wall FPS | Render FPS | After-first FPS | Launch-to-first s | Frames per GPU |
|---:|:---|---:|---:|---:|---:|---:|:---|
| 1 | main | 0 | 3.7960 | 3.8566 | 5.0145 | 1.6208 | 60/39/21 |
| 2 | branch | 0 | 3.7976 | 3.8569 | 5.0144 | 1.6185 | 60/39/21 |
| 3 | branch | 0 | 3.8178 | 3.8774 | 5.0499 | 1.6185 | 59/40/21 |
| 4 | main | 0 | 3.7901 | 3.8492 | 5.0026 | 1.6190 | 60/39/21 |
| 5 | main | 0 | 3.7816 | 3.8398 | 4.9862 | 1.6193 | 60/39/21 |
| 6 | branch | 0 | 3.8264 | 3.8886 | 5.0696 | 1.6204 | 59/40/21 |

Median [min, max], three runs each:

| Variant | Wall FPS | Render FPS | After-first FPS | Launch-to-first s | External wall s |
|:---|:---|:---|:---|:---|:---|
| main | 3.7901 [3.7816, 3.7960] | 3.8492 [3.8398, 3.8566] | 5.0026 [4.9862, 5.0145] | 1.6193 [1.6190, 1.6208] | 31.6610 [31.6120, 31.7329] |
| branch | 3.8178 [3.7976, 3.8264] | 3.8774 [3.8569, 3.8886] | 5.0499 [5.0144, 5.0696] | 1.6185 [1.6185, 1.6204] | 31.4314 [31.3607, 31.5987] |

Wall medians differ by 0.0277 FPS (+0.73% branch); this is within the branch's 0.0288 FPS observed min–max spread. **No measurable difference** under the project rule; the tiny separation of wall ranges is not a robust performance finding. No causality claim: the variants differ in reserve, admission behavior and removed code.

Branch manifest validated frame counts exactly match the harness at 120 and device/backend frame sums agree. Manifest wall FPS for runs 2/3/6: **3.8019/3.8219/3.8305**, slightly above their external wall FPS as expected; render-phase, after-first and launch-to-first match the harness values (at displayed precision). Per-device render-phase FPS, HIP03/OptiX04/HIP07, respectively: run 2 **1.9284/1.2535/0.6749**, run 3 **1.9064/1.2925/0.6785**, run 6 **1.9119/1.2962/0.6805**. HIP backend FPS **2.6034/2.5849/2.5924**, OptiX **1.2535/1.2925/1.2962**. Branch FEEDBACK did not include `next_threads`.

## Native stop checks

- OptiX-only long frame (adaptive sampling off, 1280×720, 2048 samples), worker grace 1 s: supervisor SIGINT mid-frame, intentional incomplete supervisor exit 1. OptiX worker exit **1**, final status **interrupted**, detail `{'CANCELLED'}`, `WORKER_INTERRUPTED 1` present, no abnormal cleanup report.
- Three-GPU long-frame job, normal 150 s worker grace: first supervisor SIGINT at log time 66.733 s; second about 2 s later. OptiX finished its current frame and exited **0**, status `stopped`, before the second signal. At 68.652 s the supervisor logged `URGENT_STOP` and interrupt events for HIP03 and HIP07, immediately requesting their cooperative interrupts rather than waiting 150 s. HIP03 and HIP07 exited **1** at 87.557 and 104.326 s, respectively, both status `interrupted`, both with `WORKER_INTERRUPTED` and cancelled-render details. No abnormal cleanup report, no SIGKILL. The requested expectation of worker exits within seconds was **not met**: Blender returned from the in-flight GPU operations only 18.9 and 35.7 s after interrupt. This observation does not establish a bounded exit latency; no guard or cleanup behavior was weakened to force it.

## Consumer and safety

Read-only sibling source search found no imports/calls of the removed ARP symbols or worker module in the searched source. `showcase/render_arp_benchmark.py` uses `pending_frames` as a telemetry JSON field, not the removed function. Historical `scripts/confirm_arp_campaign.py`, `scripts/confirm_render_configs.py` and their tests contain `--approve-dedicated` (and frame/resume options) as legacy campaign argument validation; the campaign script identifies itself as a retired driver. Those flags must not be interpreted as the new pooled worker's CLI; no sibling files were changed.

No naturally reported capacity refusals, unconfirmed releases, or telemetry gaps; no induced memory pressure, telemetry loss or refusal. No matching kernel safety signal in the read-only journal checks (not proof of system health). All 28 recorded worker PIDs were absent on exit. All requested native cases ran within the 10-minute active hardware budget, approximately 305 s of supervisor/external wall time; no requested case omitted for budget. No system, driver, affinity, other workload or original scene changes.

## Follow-up — 1,200-frame admission run

At Human User direction, the 10-minute active-hardware limit was overridden for this follow-up. One fresh branch run used the same installed wheel, reviewed policy, synthetic scene and rendering settings as above, but frames 1–1200. This is a **single descriptive validation run**, not a benchmark or a comparison against main; the animation ends at frame 24, so later frames do not represent a varied production scene. Evidence is retained in `out/handoff-0004/extended-1200/` and its adjacent log and timing file.

The job exited 0 with a complete `arp-3` manifest: **1200/1200 frames rendered and decoded**, no failures, and all six workers exited 0 with final status `stopped`. Supervisor render-phase time was 176.735 s; manifest wall time 177.231 s, **6.7708 FPS**; externally measured process wall time 177.29 s, approximately **6.768 FPS**. Render-phase FPS was 6.7898 and after-first-frame FPS 7.0802. These figures are descriptive; they cannot be used to claim a speedup over the shorter run or any other variant.

| GPU | Peak workers | Frames | Render-phase FPS |
|:---|---:|---:|---:|
| HIP 03 | 2 | 432 | 2.4443 |
| OptiX 04 | 2 | 401 | 2.2689 |
| HIP 07 | 2 | 367 | 2.0766 |

Worker launch timeline (seconds from supervisor render-phase start): 03#1 **5.47**, 04#1 **12.51**, 07#1 **18.55**, 03#2 **27.20**, 04#2 **35.64**, 07#2 **42.42**. All six were warm by 46.29 s and remained until normal shutdown around 176.5–176.7 s. Thus the longer run exercised two persistent workers on each GPU, unlike the short run's 2/1/1 peak; it did not reach the configured ceiling of three per GPU.

The CPU admission gate naturally blocked new launches at the configured 80% threshold: one blocked episode and 24 sampled blocked decisions; during the six-worker phase sample averages were approximately 87–91%. At 104.9 s admission selected 03#3 but the CPU gate was blocked, so that worker was not launched. This is evidence of a concrete admission limit in this run, not proof that CPU was the only constraint at every point. No capacity refusals, unconfirmed releases, or reported telemetry gaps; reserve remained 1,073,741,824 bytes. Sampled minimum free VRAM was 30,944,436,224 / 13,421,772,800 / 30,944,423,936 bytes on HIP03/OptiX04/HIP07. No owned worker PIDs remained. No matching kernel safety signal appeared in the read-only post-run check; that check is not proof of system health. No resource pressure was deliberately induced and no guard was changed.

## Follow-up — 1,200-frame main run

At Human User direction, ran the same 1,200-frame scene and settings on the installed main wheel at `edaa22621500d8808c599282ec0a9b8a59a6eb72`, with the same reviewed policy; as above, its shipped reserve was 536,870,912 bytes versus branch's 1,073,741,824 bytes. This was one fresh run per variant, not the three alternating runs required for a benchmark. **No performance difference is established.**

Main exited 0 with a complete `arp-3` manifest, **1,200/1,200** rendered and decoded, no failures. External elapsed time **177.46 s**, approximately **6.762 FPS**; supervisor render-phase time **176.943 s**, approximately **6.782 FPS**. Main has no manifest throughput section. Peak workers HIP03/OptiX04/HIP07 were **2/2/2**, and frames **432/399/369**. Launch times were 5.47/12.52/18.65 s for first workers and 27.23/35.82/42.62 s for second workers, with all six warm by 46.70 s. The CPU admission gate naturally had one blocked episode and 24 sampled blocked decisions; no capacity refusals or reported telemetry gaps. All six workers exited 0, status `stopped`, and their recorded PIDs were absent on exit. No matching kernel safety signal in the read-only post-run check; this is not proof of health. Local evidence is retained in `out/handoff-0004/extended-main-1200/` and adjacent timing and log files.
