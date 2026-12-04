# Report 0026 — Native check of dataset-quality fixes

**Status: Complete.** S0 and D completed without observed hardware faults; the requested scan, warning, saved-settings, relative-time and per-GPU label fields were confirmed. The first SQLite build exposed an integration defect: scaling windows are lists, which SQLite cannot bind directly. Fixed the derived-table writer to encode lists and dictionaries as JSON text and added regression coverage. The rebuilt SQLite database contains the requested fields. No admission, profile, guard, default, scene or system changes were made.

## Setup and safety

Transferred commit `5df6113`, branch `fix/denoise-device`; Blender 4.5.17; report 0025 policy copied locally unchanged: three reviewed dedicated HIP03, OptiX04 and HIP07 devices, HIP 6.4.4 worker runtime, six threads, 20 s admission window, ceiling 8, 80% CPU gate. D: 640×360, 8 samples, frames 1–6000, GPU denoise, 512 MiB reserve, fresh profile and dataset stores. Sources and texture SHA256 matched report 0025. Scans used background Blender, factory startup and autoexec disabled; no scene save or render in S0.

Standalone scans took 2.00 s total; guarded D took 73.01 s including its integrated scan, approximately **75.0 s of the 300 s hardware budget**. D completed normally, 6000/6000 validated frames, no stop; sampled disk minimum 133.89 GB (50 GB floor). No owned scan, ARP, guard or Blender process remained. Read-only kernel journal had no warning entries during the scans and run; no observed amdgpu warning, NVRM/Xid, I/O or thermal fault. Before hardware work, a prior journal query showed two amdgpu Xorg VM-memory-stat warnings at 16:27, outside these runs; no reset or fatal fault was reported in those entries. Nine worker render logs had no matching HIP/OptiX/OIDN error, CANCELLED or INVALID_FRAME. Journal silence is not proof of safety.

## S0 — expected versus observed

Both scans returned `ok` and empty group `errors`. RSS is child peak wait4 RSS.

| Field | Small: expected → observed | Large: expected → observed |
|---|---|---|
| Seconds / peak RSS | measured → 0.401 s / 340.1 MiB | measured → 1.601 s / 2150.5 MiB |
| Image count / unreadable / complete | 1 / 1 / false → 1 / 1 / false | 370 / 0 / true → 370 / 0 / true |
| Pixels / decoded bytes | unknown / 0 → 0 / 0 | 413090106 / 1239270318 → same |
| Warning | unreadable PPM → `unknown file-format` for texture.ppm | no unreadable image → none |
| `render.saved` | engine, resolution, samples, denoising → Cycles, 1920×1080 at 100%, 4096, enabled, OIDN | same fields → Eevee Next, 1920×1080 at 100%, 4096, enabled, OIDN |
| Persistent data | reported → false | reported → false |

These are saved scene settings, not D's effective GPU Cycles render overrides. The small scene's zero pixels describe the readable subset, not the actual PPM dimensions.

## D record and SQLite

Integrated scan was `ok`, 0.401 s, with `scene_scan.warnings` containing the `unknown file-format` texture.ppm line. Probe was one worker per GPU. Relative seconds (rounded): probe window **[18.599, 38.599]**; round openings **38.599, 65.164**. First-round scaling rows for all three GPUs had before window **[18.599, 38.599]** and after window **[45.160, 65.160]**. Second-round rows had null windows because the job tail arrived mid-round. All are run-relative, not absolute monotonic timestamps. `labels.kinds` was `lower_bound` for each of 03/04/07; tail layout 3/3/3, and no steady FPS label was available in this short run.

The initial `python -m arp.run_dataset sqlite` failed with `sqlite3.ProgrammingError: type 'list' is not supported` on the new scaling windows. The fixed installed wheel successfully built a separate derived database: one run, six scaling rows; `runs.scan_warnings=1`; `gpus.label_kind=lower_bound` for each of the three BDFs. Scaling windows are JSON text and round-trip to the original arrays. The failed database and corrected database are retained locally under `out/handoff-0026/dataset/`; neither is committed.

## Code and validation

- `arp/run_dataset.py`: convert list/dict values to JSON text when binding derived SQLite table rows; preserve scalar and boolean handling.
- `tests/test_run_dataset.py`: regression verifies before/after scaling-window arrays survive SQLite serialization.
- Wheel built at transferred commit, SHA256 `9f0393718fa0278fd160a86ace3cab781a8c6121afd85aa675ba8166804627c0`; full installed-environment suite **260 passed** in 326.4 s. An initial invocation from the archive directory lacked the repository tests package on `sys.path`: 161 tests ran with eight import errors; rerun with the installed package first and tests package available passed.
- Fixed wheel SHA256 `72887685a17a01002c535d8d238412e7d4c242409fff4976b85cc84058202970`; targeted installed-environment dataset suite **19 passed**, including regression; real D record SQLite rebuild passed. Full suite was not repeated after this localized SQLite change.
- Initial no-build-isolation wheel attempts failed because the existing venvs lacked setuptools; normal isolated wheel build succeeded. No system packages installed.

Not run: further hardware cases, seeded-profile short-run check (explicitly out of scope), broader scene corpus, GitHub Actions. Retained raw evidence and outputs are local only in `out/handoff-0026/`.
