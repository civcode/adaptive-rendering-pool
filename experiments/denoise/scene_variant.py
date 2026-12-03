"""Save a copy of a scene with an explicit Cycles denoising device; never touches the original.

Run inside background Blender with auto-execution disabled:

    blender --background --factory-startup --disable-autoexec scene.blend \
        --python experiments/denoise/scene_variant.py -- --output out/handoff-0006/scene-gpu.blend --gpu on

Prints one line `DENOISE_VARIANT {...}` with the settings that were saved and the
OpenImageDenoise library Blender reports, if any.
"""
import argparse
import json
from pathlib import Path
import sys

import bpy


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--output', required=True)
    p.add_argument('--gpu', choices=['on', 'off'], required=True)
    a = p.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])
    source = Path(bpy.data.filepath).resolve()
    output = Path(a.output).resolve()
    if output == source or output.exists():
        raise SystemExit('refusing to overwrite: choose a new output path')
    cycles = bpy.context.scene.cycles
    before = dict(denoiser=cycles.denoiser, denoising_use_gpu=cycles.denoising_use_gpu,
                  use_denoising=cycles.use_denoising)
    cycles.denoiser = 'OPENIMAGEDENOISE'
    cycles.denoising_use_gpu = a.gpu == 'on'
    bpy.ops.wm.save_as_mainfile(filepath=str(output), copy=True, relative_remap=True)
    print('DENOISE_VARIANT', json.dumps(dict(
        blender=bpy.app.version_string, source=source.name, output=output.name, before=before,
        after=dict(denoiser=cycles.denoiser, denoising_use_gpu=cycles.denoising_use_gpu,
                   use_denoising=cycles.use_denoising))), flush=True)


if __name__ == '__main__':
    main()
