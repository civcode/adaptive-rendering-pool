# Lessons learned

What developing ARP on one workstation (two AMD Radeon AI PRO R9700 on HIP, one NVIDIA RTX 4070 Ti SUPER on OptiX,
32 logical CPUs, Blender 4.5.17) taught us, in the order we learned it. Numbers come
from the numbered reports in [.ai/reports](../.ai/reports). Almost all of them are single
descriptive runs: they show what happened, not benchmark-grade effect sizes.

## 1. First find the real bottleneck: it was the CPU, because denoising ran there

The early phases (reports 0002–0005) tuned admission, batching and CPU overhead. The CPU
gate kept stopping new workers: with six workers the host sat at 87–91% CPU (report 0004).

The cause was not ARP but denoising. The scenes requested OpenImageDenoise, and it ran
on the CPU: about five busy cores per worker, against about one without denoising (report 0005).
On HIP, even a GPU-denoising request fell back to the CPU at 2.4 fps per worker, while OptiX
reached 8.8 fps with real GPU denoising (report 0006).

**Lesson:** before optimizing the scheduler, check what each worker actually spends its
time on. A per-worker busy-core count was the clue that a GPU renderer was CPU-bound.

## 2. GPU denoising on AMD: a missing library, fixed without touching the system

On HIP, Blender's bundled OIDN HIP module needs `libamdhip64.so.6`. The installed ROCm
had no compatible version, so the module could not load, and Blender silently used the
CPU (reports 0007–0008).

The fix was a dedicated ROCm 6.4.4 runtime loaded only by ARP's HIP workers (process-local
library path). No system ROCm, driver or loader change was needed (report 0009). The same
1200-frame job went from 6.8 fps with CPU denoising to 32.3 fps with GPU denoising on all
three GPUs, and mean host CPU dropped to about 10%.

Two smaller lessons:
- **A mapped library proves nothing.** The HIP OIDN module was mapped into the process
  even when denoising ran on the CPU. Only device logs, plus busy cores and fps together,
  showed where denoising really ran (report 0009).
- **Fix the environment of your own processes, not the machine.** A process-local
  runtime kept the workstation's configuration and other workloads untouched.

## 3. Deciding when another worker helps: which signal?

With the CPU free, the GPUs became the limit. The question became how many workers per
GPU are useful. We tried three signals.

**GPU utilization is not useful for this decision.** It saturates long before the GPU
does:
- one HIP GPU at about 90–97% utilization with two workers still gained about 12%
  throughput from a third (report 0015, and its overlap analysis);
- on NVIDIA, a GPU averaging 98.3% at three workers admitted a fourth after one brief low window (report 0012);
- on NVIDIA, a fourth worker at saturation changed steady throughput by only +0.43% (report 0013).

High utilization only says the GPU is busy *some* of the time, not that a further worker
would add no work. The current rule uses utilization only while it is below 90%.

**GPU power is a good signal, used as a relative change.** The Human User's rule: never
compare against the card's rated maximum, only the change when a worker is added.
- **It needs a settle time.** After a worker starts, power takes seconds to show its step,
  so a decision has to wait for a distinct level change (report 0016).
- **Alone, it sometimes retired useful workers.** Several workers were retired on a
  power rise below 4% while measured fps rose by more than 4% (reports 0017–0019).
  Power does not always rise in proportion to work done.

**Throughput (frames per second) is the direct measure, but its precision depends on the
scene.** It is a count of completed frames. A fast scene yields hundreds of frames per window and a precise rate; a
slow scene yields a few dozen and a coarse one.

**What the data says, from all 30 round decisions with 20 s windows (reports 0024–0025):**

| GPU | Smaller uncertainty | Typical σ: fps / power | Power rise ÷ fps rise |
|---|---|---|---|
| NVIDIA (OptiX) | power in 10 of 10 | 1.2% / 0.6% | about 0.7: power rises less than the work |
| AMD (HIP), small scene | fps in 16 of 16 | 1.6% / 2.8% | about 1.1 |
| AMD (HIP), large scene | power in 4 of 4 | 3–5% / 1–2% | about 0.8–0.9 |

So no single signal is best everywhere:
- power is the most precise on NVIDIA, and on AMD for heavy scenes with few frames per window;
- fps is the most precise on AMD for light scenes.

The final rule measures both (and utilization below 90%), estimates each one's
uncertainty from five sub-windows, and lets the most precise one decide against 4%, per
GPU and per round.

**More lessons from the admission work:**
- **GPUs in one machine are not independent.** Identical GPUs ended with different worker
  counts. The disputed decisions had another GPU's new worker starting inside their measurement
  window, competing for host CPU. Fix: synchronized rounds, where every GPU still growing adds its
  worker at the same time and all are measured over the same windows, plus a check that the
  pool's total throughput follows the per-GPU gains (report 0019).
- **Window length is a trade-off between speed and certainty.** With 10 s windows,
  3 of 4 close decisions were within one σ of the threshold (report 0023). 20 s windows made
  the NVIDIA decision much clearer, while AMD decisions stayed close (report 0024). We chose
  20 s and recover the time with job profiles.
- **Expect label noise.** Repeated runs and identical GPUs can differ by one worker near the
  threshold. That is a property of the measurement, not necessarily a wrong decision.

## 4. Then ARP itself became the bottleneck

With fast GPU denoising and light scenes, the supervisor could not hand out frames fast enough.
- **Bookkeeping that grew with the job:** the frame ledger rescanned all frames. Throughput fell
  12% over one run; after an incremental ledger, the decline was 1.6% (reports 0020–0021).
- **Verification on the dispatch thread:** each finished frame was decoded and hashed in the
  main loop.
  - Moving that to four background threads and making the loop's sleep adaptive cut loop work
    from 118 ms to 4 ms.
  - Workers' waits between batches fell from 190–280 ms to 29–47 ms.
  - A fixed 5/5/5 layout on the small scene went from 136.9 to 177.3 fps (report 0022).

**Lesson:** an orchestrator's per-frame overhead matters once frames take tens of
milliseconds. Profile the supervisor loop itself: ARP now logs its loop timing in every run.

## 5. After the GPUs, the CPU becomes the limit again on light scenes

Even with GPU denoising, each worker needs about 1.2–1.8 CPU cores (scene sync, image
saving, denoise handling). At 15 workers on the small scene, the host reached about 74% CPU, with
CPU temperatures near 95 °C. A purely reactive gate let one more round start and push the CPU over its limit.
- ARP now projects the CPU load *before* starting a worker or a round. The projection is the
  current load plus the measured per-worker demand times the number of new and starting workers.
  It uses utilization only, no temperature (report 0023).
- **The per-worker figure must exclude start-up.** Scene loading briefly costs several cores and
  made the projection far too cautious (report 0023, fixed).
- **A round needs room for all its candidates.** This keeps identical GPUs equal, but it also
  means growth stops when only one more worker would fit (report 0024).

## 6. Getting to full speed faster

- **Parallel starts:** workers on different GPUs start at the same time, while each GPU still
  starts one at a time and host RAM per worker is learned from the first warm worker. A fixed 5/5/5
  layout was ready after 41.8 s instead of 100.4 s (report 0023).
- **Job profiles:** iterative work renders the same scene many times. Reusing the converged
  layout, after checking the machine has room for it now, had the full layout ready after
  54.5 s instead of 147.0 s, at the same steady throughput (report 0024).
- **Treat a profile as knowledge to keep, not overwrite.** A short run that ends before all
  seeded workers started must not shrink the stored layout (reports 0024–0025, fixed).

## 7. Safety and working practice

- **Protect the workstation first:** cooperative stops at frame boundaries, never force-killing
  a process that owns a GPU, no system, driver or ROCm changes, and no artificially induced
  memory pressure.
  - This ruled out some tests (for example, the preflight shrink under real load), which
    remain host-tested.
  - No report recorded a GPU reset, a fatal kernel error or a lost validated frame.
- **One VRAM reserve, in MiB, no hidden margins.** AMD tools report MB and NVIDIA tools report MiB,
  so mixing them caused confusion. Everything is now binary MiB with a single 512 MiB reserve per GPU
  on top of the learned worker peak (report 0005 and the Human User decision).
- **Watch the kernel log.** amdgpu logs non-fatal `svm_range_restore_work` warnings, so far only
  with more than three workers per AMD card. They stayed harmless here, but they are the first sign
  to watch on other machines.
- **Single runs are descriptive.** Most comparisons here are one run against one run. We said so
  every time and did not draw benchmark conclusions from them.
- **Simulated end-to-end tests catch what unit tests miss.** The simulated supervisor
  loop (fake GPUs and workers) caught a variable that shadowed the device probe, and a missing
  capped-GPU filter. A database writer was tested only up to the record, and its list values failed
  natively (report 0026): **test the whole path**.
- **Silent zeros are dangerous in data.** Blender could not decode a PPM texture and reported
  size 0 without an error (report 0025). Missing data must be marked as unknown, never as zero.
- **Write down decisions with their reasons.** Every Human User decision is recorded in
  `.ai/STATUS.md` and the concept documents. That kept a long, iterative project traceable:
  utilization → power → combined rule → rounds, and 10 s → 20 s windows.

## What remains open

- Behaviour on other GPUs, drivers and Blender versions.
- How noisy the converged layout is across repeated runs. This is the label-noise question of
  the [run dataset experiment](proposals/run_dataset_ml.md).
- Whether the converged layout of a never-rendered scene can be predicted from scene features
  and a short probe (the same experiment).
