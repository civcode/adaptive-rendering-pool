# Standalone migration

The initial extraction at `1372dc34219537131d8a9bfd1ffd02c205a2d86b` in this repository records the original frozen source in [PROVENANCE.json](../PROVENANCE.json). The original showcase repository and runtime are preserved. The first standalone native validation was completed at `86d2115f7171248d859fb779e31d527ea16e2ab6`; see [report 0001](../.ai/reports/report-0001.md).

## Compatibility changes

| Area | Standalone behavior |
| --- | --- |
| Namespace | `arp`; the old `showcase` namespace is not installed. |
| Launch | `arp` or `python -m arp`; source wrapper remains. Blender worker/scanner scripts are installed as package files, so execution does not rely on the current checkout. |
| Device configuration | Policy version 5. Generate candidates with `arp --discover-devices`; review and enable intended GPUs. Explicit policy and CLI layout restrictions continue to apply. |
| Workload observation | No inference-product identity scan, systemd inspection or product-specific eligibility. Admission remains based on live resource measurements. |
| FPS | Explicit `output_fps` / `--output-fps`, otherwise 30 (metadata). No implicit sibling timeline sidecar read or fingerprint. |
| Identity | `arp-3` manifest (removed product-specific fields and changed source fingerprints); no reuse of prior render identities. Job JSON schema remains 1. |
| Lock | New per-user ARP lock plus inherited old embedded-pool lock for migration safety. Both remain held by owned workers until exit. |

To reuse a reviewed local version 4 policy, copy it to a new local filename, set `policy_version` to `5`, remove the old `strata_identity` section, and verify device addresses and enablement. Do not publish workstation paths or private policy details. Alternatively, generate and review a fresh policy. Keep all byte-valued application policy fields and per-device vendor floors; public job memory settings continue to use MiB. Existing JSON job configs need no schema migration, except that jobs relying on an implicit FPS sidecar should set `output_fps` explicitly.

The source commit has historical test and native evidence. Ten obsolete inference-identity/observer tests were retired with that code, while general resource/ownership tests were adapted and new portable discovery, configuration, migration-lock and sidecar-isolation cases added. Benchmark/research tools and unrelated showcase fixtures were not imported. The mixed historical watchdog/search-runner cleanup tests were outside the initial extraction inventory; the optional wrapper is retained, and new native validation must not imply historical tests ran in this repository.

Installed-package workstation validation, including CLI/JSON equivalence, independent synthetic scene and frozen reference workload, is complete. The next integration step is to make the showcase invoke a pinned standalone ARP installation as an external renderer and validate that consumer path before deleting embedded code. Keep separate fresh output directories and both migration locks. Do not run both engines concurrently or modify shared source assets.
