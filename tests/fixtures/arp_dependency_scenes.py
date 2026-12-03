"""Build tiny Blender 4.5 dependency-inspection scenes in a fresh scratch directory."""
from pathlib import Path
import sys

import bpy


root = Path(sys.argv[sys.argv.index('--') + 1]).resolve()
root.mkdir(parents=True, exist_ok=False)
tex = root/'textures/pixel.ppm'
tex.parent.mkdir()
tex.write_bytes(b'P6\n1 1\n255\n\xff\x20\x10')


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def save(name):
    path = root/name
    path.parent.mkdir(parents=True, exist_ok=True)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(path), relative_remap=False)
    return path


def image(path):
    img = bpy.data.images.load(str(tex))
    img.filepath = path
    img.use_fake_user = True
    return img


reset()
image('//textures/pixel.ppm')
save('relative.blend')

reset()
packed = image(str(tex))
packed.pack()
packed.filepath = '//absent-packed-original.ppm'
bpy.data.images.new('Generated', 4, 4).use_fake_user = True
save('packed.blend')

reset()
image('//absent.ppm')
save('missing.blend')

reset()
image('//textures/pixel.ppm').source = 'SEQUENCE'
save('sequence.blend')

reset()
bpy.data.texts.new('Scene script').use_fake_user = True
save('script.blend')

reset()
m = bpy.data.materials.new('ExternalTexture')
m.use_fake_user = True
m.use_nodes = True
m.node_tree.nodes.new('ShaderNodeTexImage').image = image('//../textures/pixel.ppm')
lib = save('nested/textures.blend')

reset()
save('library/geometry.blend')
with bpy.data.libraries.load(str(lib), link=True, relative=True) as (_, dst):
    dst.materials = ['ExternalTexture']
mesh = bpy.data.meshes.new('AssetMesh')
mesh.materials.append(dst.materials[0])
obj = bpy.data.objects.new('LinkedAsset', mesh)
bpy.context.scene.collection.objects.link(obj)
geometry = save('library/geometry.blend')

reset()
save('linked.blend')
with bpy.data.libraries.load(str(geometry), link=True, relative=True) as (_, dst):
    dst.objects = ['LinkedAsset']
bpy.context.scene.collection.objects.link(dst.objects[0])
save('linked.blend')

reset()
save('library/absent-link.blend')
with bpy.data.libraries.load(str(geometry), link=True, relative=True) as (_, dst):
    dst.objects = ['LinkedAsset']
bpy.context.scene.collection.objects.link(dst.objects[0])
dst.objects[0].library.filepath = '//missing-library.blend'
save('library/absent-link.blend')
