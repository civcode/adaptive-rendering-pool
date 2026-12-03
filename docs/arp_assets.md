# ARP dependency inspection

ARP runs the selected **Blender 4.5 LTS** headlessly with factory settings and
`--disable-autoexec`, including in `--dry-run`. The inspector opens the scene
read-only, does not render, advance frames, save, run embedded scripts or repair
inputs. Workers also load with auto-execution disabled. This is a conservative
scope check for trusted `.blend` inputs, not a sandbox for untrusted files.

Supported: ordinary static external images and fonts, packed data for those
types, generated images/internal buffers, and native linked `.blend` libraries
(including nested links) that remain within the supported scope. Relative paths
are resolved in the owning library's context; loaded library references are
rebased by Blender. Original paths for packed data need not be present. The
containing blend or library is fingerprinted instead.

The scanner checks typed references and cross-checks the native `blend_paths`
traversal. Missing files/libraries, unsupported paths or datablocks fail before
workers start. In particular, ARP does not attest scenes with UDIM/sequence/movie
or multiview inputs, sequencer strips, compositor node graphs, modifiers/geometry
nodes, simulation caches, driver-dependent evaluation or script datablocks/nodes.
It does not try to discover arbitrary code-generated filenames. For unsupported
scenes, adapt a scratch copy to the supported scope; no CLI flag bypasses these
checks. Independent scene-specific preview tools have separate contracts.

`--asset PATH` adds verified files or directories for ancillary inputs; it is
not a completeness claim. A nested directory symlink needs a separate explicit
`--asset`. Output cannot contain any input or be inside a supplemental asset
folder. Paths deduplicate by canonical name, not identical content. For example,
the frozen exterior inventories 370 distinct paths with 331 distinct hashes.

`arp-2` identities record the actual discovered and supplemental sets, Blender
build and source fingerprints. The supervisor hashes the scene, libraries,
assets, config, Blender executable, scanner and engine; checks the scene/control
files across inspection; and takes a second inventory bracketed by matching
snapshots for linked libraries. It rechecks inputs after rendering and marks a
changed job invalid. This detects observed changes, not modification-and-restore
races between checks: keep sources stable for the entire job.

API basis: Blender 4.5 [native path traversal](https://github.com/blender/blender/blob/blender-v4.5-release/source/blender/python/intern/bpy.cc)
and [`bpy.path`](https://docs.blender.org/api/4.5/bpy.path.html). The 4.5 native
implementation skips packed paths with `packed=False`, despite the inverted
docstring. Packed and nested fixtures were checked on the actual 4.5.17 build.
