Turn holder: Coding Agent — handoff 0001 open (Tier 2)

# Current status
- Standalone repository civcode/adaptive-rendering-pool, branch main, workflow v1.5. Independent numbering starts 0001.
- Frozen historical source ba07634afaef858ef1113ae7d48c312be36fb2a1 (showcase handoff 0026, 298 tests and 48 native frames reported; not standalone evidence).
- Faithful extraction 1372dc34219537131d8a9bfd1ffd02c205a2d86b, PROVENANCE.json records source mappings.
- Current host-side known-good development revision 6ae2caeb7f3732d41d894f019df3d86a5a5fc27c; docs/validation.md records 159 tests, wheel build, installed CLI smoke checks; native standalone revision not yet established.
- Policy v5, manifest arp-3; JSON job schema 1; reviewed disabled-by-default discovery, no inference observer or timeline sidecar fallback, installed package worker/scanner paths, dual pool locks. Default 512 MiB reserve, zero estimate, g6/cap3, 80% CPU gate, 5/3/30s, 4096 MiB RAM, 4 frames/2s target.
- Handoff 0001: validate local package installation, discovery, asset handling, independent synthetic render, mixed reference render, cleanup and evidence. No tuning or redesign.
- Next: review report 0001 and native validated commit; then integrate pinned standalone ARP into showcase only after acceptance. Original embedded runtime remains untouched.
- Open decisions: license and eventual release/platform expansion; not part of this turn.
