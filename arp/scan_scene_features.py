"""Read-only scene features for the ARP run dataset (experiment).

Run inside factory-startup, no-autoexec, background Blender, like the dependency
scan. No rendering and no saving. Unlike the dependency scan it evaluates the scene
for three frames to time per-frame evaluation. Every feature group is independent:
an error drops that group (reported under `errors`), never the whole scan.
"""
import json
import sys
import time

import bpy

PREFIX = 'ARP_SCENE_FEATURES_V1 '
TEXTURE_NODES_IMAGE = {'ShaderNodeTexImage', 'ShaderNodeTexEnvironment'}
VOLUME_NODES = {'ShaderNodeVolumePrincipled', 'ShaderNodeVolumeScatter', 'ShaderNodeVolumeAbsorption'}


def triangles_of(mesh):
    """Triangles of a mesh's faces without building loop triangles."""
    n = len(mesh.polygons)
    if not n:
        return 0
    try:
        import numpy as np
        totals = np.empty(n, dtype=np.int32)
        mesh.polygons.foreach_get('loop_total', totals)
        return int((totals - 2).clip(min=0).sum())
    except ImportError:
        return sum(max(0, p.loop_total - 2) for p in mesh.polygons)


def files():
    data = bpy.data
    return dict(blend_bytes=_size(bpy.data.filepath), libraries=len(data.libraries),
                library_bytes=sum(_size(bpy.path.abspath(lib.filepath)) for lib in data.libraries
                                  if not lib.packed_file),
                images_file_bytes=sum(_size(bpy.path.abspath(i.filepath, library=i.library))
                                      for i in data.images if i.source == 'FILE' and not i.packed_files),
                images_packed=sum(1 for i in data.images if i.packed_files),
                fonts=sum(1 for f in data.fonts if f.filepath != '<builtin>'))


def _size(path):
    import os
    try:
        return os.path.getsize(path)
    except (OSError, TypeError, ValueError):
        return 0


def images():
    """Decoded image memory (w x h x bits per pixel); reading size loads the image."""
    used = [i for i in bpy.data.images if i.source == 'FILE' and i.users]
    decoded, largest, pixels, floats, unreadable = 0, 0, 0, 0, 0
    for image in used:
        w, h = image.size[0], image.size[1]
        if w <= 0 or h <= 0 or not image.has_data:
            unreadable += 1        # Blender could not decode it: its memory is unknown, not zero
            continue
        size = w * h * max(image.depth, 8) // 8
        decoded += size
        largest = max(largest, size)
        pixels += w * h
        floats += bool(image.is_float)
    world = bpy.context.scene.world
    hdri = 0
    if world and world.node_tree:
        for node in world.node_tree.nodes:
            if node.bl_idname == 'ShaderNodeTexEnvironment' and node.image:
                hdri = max(hdri, node.image.size[0] * node.image.size[1] * max(node.image.depth, 8) // 8)
    # With unreadable images the totals cover only the readable ones (complete=False).
    return dict(count=len(used), unreadable=unreadable, complete=not unreadable, decoded_bytes=decoded,
                largest_decoded_bytes=largest, pixels=pixels, float_images=floats, hdri_decoded_bytes=hdri)


def geometry():
    scene = bpy.context.scene
    objects = list(scene.objects)
    by_type = {}
    for obj in objects:
        by_type[obj.type] = by_type.get(obj.type, 0) + 1
    meshes, users = {}, {}
    for obj in objects:
        if obj.type == 'MESH' and obj.data is not None:
            meshes[obj.data.name_full] = obj.data
            users[obj.data.name_full] = users.get(obj.data.name_full, 0) + 1
    tris = {name: triangles_of(mesh) for name, mesh in meshes.items()}
    collection_instances = sum(1 for obj in objects if obj.instance_type == 'COLLECTION' and obj.instance_collection)
    return dict(objects=len(objects), objects_by_type=by_type, unique_meshes=len(meshes),
                mesh_objects=sum(users.values()),
                unique_triangles=sum(tris.values()),
                instanced_triangles=sum(tris[n] * users[n] for n in tris),
                vertices=sum(len(m.vertices) for m in meshes.values()),
                largest_mesh_triangles=max(tris.values(), default=0),
                collection_instances=collection_instances,
                curves_objects=by_type.get('CURVE', 0) + by_type.get('CURVES', 0) + by_type.get('FONT', 0))


def evaluated():
    """Render-visible instances and triangles after evaluation at the current frame."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    instances = mesh_instances = 0
    triangles = 0
    seen = {}
    for inst in depsgraph.object_instances:
        instances += 1
        obj = inst.object
        if obj.type != 'MESH':
            continue
        mesh_instances += 1
        key = obj.data.name_full if obj.data is not None else None
        if key not in seen:
            seen[key] = triangles_of(obj.data) if obj.data is not None else 0
        triangles += seen[key]
    return dict(instances=instances, mesh_instances=mesh_instances, triangles=triangles,
                unique_evaluated_meshes=len(seen))


def shading():
    materials = [m for m in bpy.data.materials if m.users]
    nodes = image_nodes = procedural = volume = principled = emission = 0
    displacement = 0
    for m in materials:
        if getattr(m, 'displacement_method', 'BUMP') in ('DISPLACEMENT', 'BOTH'):
            displacement += 1
        if not m.use_nodes or not m.node_tree:
            continue
        for node in m.node_tree.nodes:
            nodes += 1
            name = node.bl_idname
            if name in TEXTURE_NODES_IMAGE:
                image_nodes += 1
            elif name.startswith('ShaderNodeTex'):
                procedural += 1
            elif name in VOLUME_NODES:
                volume += 1
            elif name == 'ShaderNodeBsdfPrincipled':
                principled += 1
            elif name == 'ShaderNodeEmission':
                emission += 1
    return dict(materials=len(materials), nodes=nodes, image_texture_nodes=image_nodes,
                procedural_texture_nodes=procedural, volume_shader_nodes=volume,
                principled_nodes=principled, emission_nodes=emission, true_displacement_materials=displacement)


def lights():
    scene = bpy.context.scene
    by_type = {}
    for obj in scene.objects:
        if obj.type == 'LIGHT' and obj.data is not None:
            by_type[obj.data.type] = by_type.get(obj.data.type, 0) + 1
    world = scene.world
    environment = bool(world and world.use_nodes and world.node_tree and any(
        n.bl_idname == 'ShaderNodeTexEnvironment' for n in world.node_tree.nodes))
    cycles = getattr(scene, 'cycles', None)
    return dict(count=sum(by_type.values()), by_type=by_type, world_environment_texture=environment,
                light_tree=bool(getattr(cycles, 'use_light_tree', False)) if cycles else None)


def render():
    scene = bpy.context.scene
    r, c = scene.render, getattr(scene, 'cycles', None)
    # Values ARP's workers override (engine, resolution, samples, denoising, persistent
    # data) are the saved scene's, kept apart: the effective ones are in the run record.
    saved = dict(engine=r.engine, resolution_x=r.resolution_x, resolution_y=r.resolution_y,
                 resolution_percentage=r.resolution_percentage, persistent_data=bool(r.use_persistent_data))
    out = dict(saved=saved, motion_blur=bool(r.use_motion_blur), film_transparent=bool(r.film_transparent),
               view_layers=sum(1 for v in scene.view_layers if v.use),
               frame_start=scene.frame_start, frame_end=scene.frame_end, frame_step=scene.frame_step,
               cameras=sum(1 for o in scene.objects if o.type == 'CAMERA'),
               markers_with_camera=sum(1 for m in scene.timeline_markers if m.camera))
    if c is not None:
        for name in ('samples', 'use_denoising', 'denoiser', 'use_adaptive_sampling', 'adaptive_threshold',
                     'max_bounces', 'diffuse_bounces', 'glossy_bounces', 'transmission_bounces', 'volume_bounces',
                     'transparent_max_bounces', 'caustics_reflective', 'caustics_refractive'):
            value = getattr(c, name, None)
            value = value if isinstance(value, (bool, int, float, str)) or value is None else str(value)
            (saved if name in ('samples', 'use_denoising', 'denoiser') else out)[name] = value
    passes = 0
    for layer in scene.view_layers:
        if not layer.use:
            continue
        for name in ('use_pass_z', 'use_pass_normal', 'use_pass_vector', 'use_pass_mist', 'use_pass_position',
                     'use_pass_object_index', 'use_pass_material_index', 'use_pass_cryptomatte_object',
                     'use_pass_cryptomatte_material', 'use_pass_cryptomatte_asset', 'use_pass_diffuse_direct',
                     'use_pass_glossy_direct', 'use_pass_emit', 'use_pass_ambient_occlusion', 'use_pass_shadow'):
            passes += bool(getattr(layer, name, False))
        passes += len(getattr(layer, 'aovs', ()))
    out['enabled_passes'] = passes
    return out


def animation():
    scene = bpy.context.scene
    animated = shape_keys = fcurves = 0
    camera_animated = False
    for obj in scene.objects:
        ad = obj.animation_data
        if ad and ad.action:
            animated += 1
            fcurves += len(ad.action.fcurves)
            camera_animated = camera_animated or obj.type == 'CAMERA'
        data = getattr(obj, 'data', None)
        keys = getattr(data, 'shape_keys', None)
        if keys is not None and keys.animation_data and keys.animation_data.action:
            shape_keys += 1
    return dict(actions=len(bpy.data.actions), animated_objects=animated, fcurves=fcurves,
                animated_shape_keys=shape_keys, camera_animated=camera_animated,
                frames=len(range(scene.frame_start, scene.frame_end + 1, max(1, scene.frame_step))))


def frame_evaluation():
    """Wall seconds to evaluate the scene at its first, middle and last frame."""
    scene = bpy.context.scene
    frames = sorted({scene.frame_start, (scene.frame_start + scene.frame_end) // 2, scene.frame_end})
    seconds = []
    for frame in frames:
        start = time.perf_counter()
        scene.frame_set(frame)
        bpy.context.evaluated_depsgraph_get()
        seconds.append(time.perf_counter() - start)
    return dict(frames=frames, seconds=seconds, max_seconds=max(seconds), mean_seconds=sum(seconds) / len(seconds))


GROUPS = (('files', files), ('images', images), ('geometry', geometry), ('shading', shading),
          ('lights', lights), ('render', render), ('animation', animation),
          ('frame_evaluation', frame_evaluation), ('evaluated', evaluated))


def scan():
    if not bpy.app.background or bpy.context.preferences.filepaths.use_scripts_auto_execute:
        raise RuntimeError('scene feature scan requires background Blender with auto-execution disabled')
    result, errors, timing = {}, {}, {}
    for name, fn in GROUPS:
        start = time.perf_counter()
        try:
            result[name] = fn()
        except Exception as exc:          # one group must never lose the others
            errors[name] = '%s: %s' % (type(exc).__name__, exc)
        timing[name] = time.perf_counter() - start
    return dict(schema='arp-scene-features-1', blender=bpy.app.version_string, features=result,
                errors=errors, group_seconds=timing)


if __name__ == '__main__':
    print(PREFIX + json.dumps(scan(), sort_keys=True, default=str), flush=True)
