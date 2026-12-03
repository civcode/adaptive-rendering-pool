"""Read-only inventory for ARP's supported Blender 4.5 static-asset scenes.

Run inside factory-startup, no-autoexec, background Blender. No frame evaluation,
rendering, saving, or dependency repair. This is a scope check, not a sandbox.
"""
import json
from pathlib import Path
import sys

import bpy


PREFIX = 'ARP_DEPENDENCIES_V1 '


def require(condition, message):
    if not condition:
        raise ValueError(message)


def inventory():
    require(bpy.app.version[:2] == (4, 5), 'ARP dependency inspection supports Blender 4.5 LTS')
    require(bpy.app.background and not bpy.context.preferences.filepaths.use_scripts_auto_execute,
            'dependency inspection requires background Blender with auto-execution disabled')
    require(bool(bpy.data.filepath), 'Blender did not load the requested scene')
    require(not bpy.app.autoexec_fail, 'scene requested automatic code execution')
    data = bpy.data
    paths, libraries = set(), set()

    def register(raw, owner, library=None):
        require(bool(raw), f'{owner}: missing dependency path')
        require(not any(marker in raw for marker in ('<', '>', '####', '://')),
                f'{owner}: unsupported templated or remote dependency: {raw!r}')
        path = Path(bpy.path.abspath(raw, library=library))
        require(path.is_absolute() and path.is_file(), f'{owner}: missing or non-file dependency: {path}')
        with path.open('rb') as handle:
            require(bool(handle.read(1)), f'{owner}: empty dependency: {path}')
        paths.add(str(path))
        return str(path)

    for lib in data.libraries:
        if not lib.packed_file:
            # Blender rebases loaded Library.filepath to the main blend, even
            # for indirect libraries. Linked data-block paths use their library.
            libraries.add(register(lib.filepath, f'linked library {lib.name}'))
    for image in data.images:
        if image.source in ('GENERATED', 'VIEWER'):
            continue  # Procedural images and Blender's internal render/viewer buffers.
        require(image.source == 'FILE' and not image.use_multiview and not image.is_multiview,
                f'image {image.name}: unsupported {image.source} or multiview dependency')
        if image.packed_files:
            require(len(image.packed_files) == 1, f'image {image.name}: unexpected multiple packed files')
        else:
            register(image.filepath, f'image {image.name}', image.library)
    for font in data.fonts:
        if font.filepath != '<builtin>' and not font.packed_file:
            register(font.filepath, f'font {font.name}', font.library)

    for label in ('cache_files', 'volumes', 'movieclips', 'sounds', 'texts', 'particles'):
        blocks = getattr(data, label)
        require(not blocks, f'unsupported {label} datablock: {blocks[0].name}' if blocks else '')
    for obj in data.objects:
        # Modifiers can load files or disk caches via implicit paths that are
        # not reported by blend_paths. Do not try to infer these from filenames.
        require(not obj.modifiers, f'object {obj.name}: unsupported modifier/cached evaluation')
    for scene in data.scenes:
        require(not scene.sequence_editor or not scene.sequence_editor.strips,
                f'scene {scene.name}: unsupported sequencer strips')
        require(not scene.rigidbody_world, f'scene {scene.name}: unsupported rigid-body cache')
        require(not scene.node_tree or not scene.node_tree.nodes,
                f'scene {scene.name}: unsupported compositor nodes')
    # Include embedded node trees, which need not appear as standalone IDs.
    ids = set(data.user_map())
    for block in tuple(ids):
        tree = getattr(block, 'node_tree', None)
        if tree:
            ids.add(tree)
    for block in ids:
        require(not block.is_missing, f'missing linked datablock: {block.name}')
        animation = getattr(block, 'animation_data', None)
        require(not animation or not animation.drivers, f'{block.name}: unsupported driver-dependent evaluation')
        if isinstance(block, bpy.types.NodeTree):
            require(block.bl_idname != 'GeometryNodeTree', f'{block.name}: unsupported geometry nodes')
            for node in block.nodes:
                require(node.bl_idname != 'ShaderNodeScript', f'{block.name}: unsupported script node')

    # The 4.5 native implementation (bpy.cc) skips packed data with
    # packed=False, despite the reversed docstring. Absolute traversal uses
    # the owning library's base path. Independently reject unclassified paths.
    canonical = {Path(p).resolve(strict=True) for p in paths}
    for raw in bpy.utils.blend_paths(absolute=True, packed=False, local=False):
        if not raw:
            continue  # Unset fields; typed references were checked above.
        path = Path(raw)
        require(path.is_absolute() and path.resolve() in canonical,
                f'unsupported or unresolved Blender file reference: {raw!r}')
        paths.add(str(path))
    return dict(scene=bpy.data.filepath, paths=sorted(paths), libraries=sorted(libraries),
                blender=bpy.app.version_string, build_hash=bpy.app.build_hash.decode('ascii'))


if __name__ == '__main__':
    try:
        result = inventory()
    except (OSError, RuntimeError, ValueError) as exc:
        print(f'ARP dependency inspection: {exc}', file=sys.stderr, flush=True)
        raise
    print(PREFIX + json.dumps(result, sort_keys=True), flush=True)
