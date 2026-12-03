"""Generate an independent, animated Cycles scene in a fresh archive directory.

Run: blender -b --factory-startup --disable-autoexec --python this_file -- DIR
"""
from pathlib import Path
import sys
import bpy
from mathutils import Vector

root = Path(sys.argv[sys.argv.index('--') + 1]).resolve()
root.mkdir(parents=True, exist_ok=False)
texture = root / 'texture.ppm'
texture.write_bytes(b'P6\n2 2\n255\n' + bytes((255, 40, 20, 20, 180, 240, 240, 210, 30, 50, 220, 100)))
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.world = bpy.data.worlds.new('World')
scene.world.color = (0.12, 0.12, 0.12)
bpy.ops.mesh.primitive_cube_add()
cube = bpy.context.object
material = bpy.data.materials.new('Textured')
material.use_nodes = True
nodes = material.node_tree.nodes
image = nodes.new('ShaderNodeTexImage')
image.image = bpy.data.images.load(str(texture))
image.image.filepath = '//texture.ppm'
material.node_tree.links.new(image.outputs['Color'], nodes.get('Principled BSDF').inputs['Base Color'])
cube.data.materials.append(material)
bpy.ops.object.light_add(type='AREA', location=(2, -3, 5))
bpy.context.object.data.energy = 800
bpy.context.object.data.shape = 'DISK'
bpy.context.object.data.size = 4
bpy.ops.object.camera_add(location=(4, -6, 3))
camera = bpy.context.object
camera.rotation_euler = (Vector((0, 0, 0)) - camera.location).to_track_quat('-Z', 'Y').to_euler()
camera.keyframe_insert(data_path='location', frame=1)
camera.location.x = 3.5
camera.keyframe_insert(data_path='location', frame=240)
scene.camera = camera
scene.frame_start = 1
scene.frame_end = 240
bpy.context.preferences.filepaths.save_version = 0
bpy.ops.wm.save_as_mainfile(filepath=str(root / 'generic.blend'), relative_remap=False)
