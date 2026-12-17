"""Потолок в кадре — вид как у живой 3D (свет комнаты + свечение 0,32), а не плоское свечение. Запуск в настоящем Blender (0 ₽, CPU, секунды):
  ~/opt/blender-5.3.0-linux-x64/blender -b -P tools/scout/tests/ceiling_look_blender.py -- <папка-вывода>
Игрушечная комната 4×3×2,6 м, свет — сбоку у стены, камера внутри смотрит в потолок. Печатает разброс яркости потолка по кадру для двух видов:
  mix (было: цвет × 0,55 вместо света — плоский) и add (стало: свет + цвет × 0,32 — с градиентом от света)."""
import os
import sys

import bpy
import numpy as np

OUT = sys.argv[sys.argv.index('--') + 1] if '--' in sys.argv else '/tmp'
os.makedirs(OUT, exist_ok=True)
CEIL = (0.92, 0.91, 0.89)


def build(mode):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = 'CYCLES'
    sc.cycles.samples = 24
    sc.cycles.device = 'CPU'
    sc.render.resolution_x, sc.render.resolution_y = 240, 160
    sc.view_settings.view_transform = 'Standard'
    W, D, H = 4.0, 3.0, 2.6

    def diffuse(name, col):
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = (*col, 1)
        return m

    def slab(name, loc, size, mat):
        bpy.ops.mesh.primitive_cube_add(location=loc)
        o = bpy.context.object
        o.name = name
        o.scale = (size[0] / 2, size[1] / 2, size[2] / 2)
        o.data.materials.append(mat)
        return o

    wall, floor, ceil = diffuse('w', (0.8, 0.75, 0.7)), diffuse('f', (0.6, 0.5, 0.4)), diffuse('c', CEIL)
    slab('floor', (0, 0, -0.05), (W + 0.2, D + 0.2, 0.1), floor)
    slab('wallL', (-W / 2 - 0.05, 0, H / 2), (0.1, D, H), wall)
    slab('wallR', (W / 2 + 0.05, 0, H / 2), (0.1, D, H), wall)
    slab('wallF', (0, D / 2 + 0.05, H / 2), (W, 0.1, H), wall)
    slab('wallB', (0, -D / 2 - 0.05, H / 2), (W, 0.1, H), wall)
    slab('ceiling', (0, 0, H + 0.05), (W + 0.2, D + 0.2, 0.1), ceil)
    nt = ceil.node_tree
    bsdf, out = nt.nodes['Principled BSDF'], nt.nodes['Material Output']
    em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = (*CEIL, 1)
    lp, mx = nt.nodes.new('ShaderNodeLightPath'), nt.nodes.new('ShaderNodeMixShader')
    nt.links.new(lp.outputs['Is Camera Ray'], mx.inputs['Fac'])
    nt.links.new(bsdf.outputs['BSDF'], mx.inputs[1])
    if mode == 'mix':
        em.inputs['Strength'].default_value = 0.55
        nt.links.new(em.outputs['Emission'], mx.inputs[2])
    else:
        em.inputs['Strength'].default_value = 0.32
        ad = nt.nodes.new('ShaderNodeAddShader')
        nt.links.new(bsdf.outputs['BSDF'], ad.inputs[0])
        nt.links.new(em.outputs['Emission'], ad.inputs[1])
        nt.links.new(ad.outputs['Shader'], mx.inputs[2])
    nt.links.new(mx.outputs['Shader'], out.inputs['Surface'])
    bpy.ops.object.light_add(type='POINT', location=(-W / 2 + 0.4, 0, 1.2))
    bpy.context.object.data.energy = 25
    bpy.ops.object.camera_add(location=(-1.2, 0, 1.4), rotation=(2.0, 0, -1.57))
    sc.camera = bpy.context.object
    return sc


for mode in ('mix', 'add'):
    sc = build(mode)
    sc.render.filepath = os.path.join(OUT, f'ceil-{mode}.png')
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(sc.render.filepath)
    px = np.array(img.pixels[:]).reshape(-1, 4)[:, :3].mean(axis=1)
    top = px.reshape(160, 240)[100:, :]
    print(f'CEIL {mode}: средняя {top.mean():.3f}, разброс (max−min) {top.max() - top.min():.3f}, std {top.std():.4f}')
