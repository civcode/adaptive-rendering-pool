# Adaptive Rendering Pool development

Preserve the Linux GPU-only Cycles scope and documented safety contracts. Do not modify GPU drivers, system configuration, affinity or unrelated workloads. Do not force GPU admission, deliberately pressure live workloads, terminate unrelated processes or force-kill device workers. Keep input scenes/dependencies immutable; use fresh output directories. Preserve explicit device/backend identity, verified frame ownership, cooperative cleanup and input fingerprints.

Run local tests and package builds before committing. Do not use GitHub Actions unless the human explicitly requests execution; any new workflow must be manual-only (`workflow_dispatch`) unless explicitly requested otherwise. Use vi/vim for interactive editing. No private datasets, generated scenes/videos, credentials or workstation policy files in Git. Native results must identify source revision and actual hardware; do not claim rendering without rendering.
