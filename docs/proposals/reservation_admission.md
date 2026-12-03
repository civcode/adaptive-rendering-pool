# Proposal: reservation-based worker admission

Status: backlog (not implemented). Replaces the global "no launch while any
worker is warming or stopping" rule with one budget check. Existing pressure
handling (retire, interrupt, cooldown, refusal release) is unchanged.

## Worker states

| State | Meaning | Resource accounting |
|---|---|---|
| Starting | spawned, first frame not yet validated and sampled | holds a reservation of the predicted peak CPU, host RAM and VRAM |
| Measured | first frame validated and a sample taken after it | reservation released; measured usage counts |
| Draining | no new leases (pressure, tail, shutdown) | measured usage counts until exit |
| Exited | process gone | everything released |

Refusal or failure goes from Starting directly to Exited. Missing or stale
samples never release a reservation; only reaching Measured or process exit do.

## Admission decision (at most one launch per supervisor poll)

1. Inputs fresh: CPU, RAM and VRAM samples valid and newer than the last launch.
2. Candidate GPU: free slot, cooldown over, 5 s stable headroom. A CPU-gate
   block also resets the stability timer.
3. Peak known for the calibration group; otherwise only one Starting worker
   in that group (K = 1, today's behaviour).
4. Budget fits for every limit:
   - CPU: max 1 s average in the last 3 s + open CPU reservations + predicted
     peak <= threshold - 10 points.
   - Host RAM: available - open RAM reservations - predicted >= min_host_free_mib.
   - VRAM per GPU: free - open reservations on that GPU - required_bytes >= reserve.
5. Launch one worker, add its reservation, reset only that GPU's stability timer.

Prediction = learned warm-up peak of the calibration group (highest per-process
usage between launch and first frame; PSS for RAM) x 1.2.

## Rules to verify

- R1-R3: no launch unless measured + reserved + predicted fits each limit.
- R4: missing/stale/invalid input means no launch; running workers unaffected.
- R5: at most one launch per decision, using samples newer than the last launch.

## Rollout

1. Move CPU gate, RAM check and reservations into one pure module next to
   `WorkerAdmission`; add per-decision telemetry (measured, reserved,
   predicted, margin) without changing behaviour.
2. Add reservations with K = 1; regression test: launch order matches today.
3. Allow budget-limited parallel starts for calibrated groups; default only
   after >= 3 alternating native runs per variant.

Tests: Hypothesis property tests for R1-R5; simulator with launch-to-load lag
and warm-up CPU/RAM spikes; offline checker that re-verifies R1-R5 from run
telemetry. Log every 0.5 s CPU sample so window/statistic choices can be
replayed from recorded runs.
