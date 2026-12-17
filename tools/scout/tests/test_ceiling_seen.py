"""ПОТОЛОК В КАДРЕ (T-20261209-04 п.3; Z47 17.12): `render_cycles.py` — камерному лучу потолок рисуется как в живой 3D, свету комнаты не прибавляет.
С выгрузкой сцены: свет комнаты + свечение цвета потолка × `ceiling.emissive` (одна константа `CEILING_EMISSIVE` — у живой 3D и у выгрузки);
без неё — прежнее `--ceil-seen` (цвет × яркость вместо света). Blender не нужен: проверяем исходники. Вид в настоящем Blender — `ceiling_look_blender.py`.
python tools/scout/tests/test_ceiling_seen.py"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, '..', '..', '..')
src = open(os.path.join(HERE, '..', 'cycles_probe', 'render_cycles.py'), encoding='utf-8').read()
ts = lambda p: open(os.path.join(ROOT, 'lib', 'viewer3d', p), encoding='utf-8').read()
fails = []


def check(name, cond):
    print(('OK   ' if cond else 'FAIL ') + name)
    if not cond:
        fails.append(name)


m = re.search(r"add_argument\('--ceil-seen', type=float, default=([0-9.]+)", src)
check('параметр --ceil-seen есть, по умолчанию > 0 (потолок в кадре не чёрный)', bool(m) and float(m.group(1)) > 0)
check('при 0 и без emissive прежнее поведение: блок под условием', 'if a.ceil_seen > 0 or _ceil_emissive:' in src)
blk = src.split('if a.ceil_seen > 0 or _ceil_emissive:', 1)[1].split('\n\n', 1)[0] if 'if a.ceil_seen > 0 or _ceil_emissive:' in src else ''
check("смесь по лучу камеры: LightPath['Is Camera Ray'] → Fac", "outputs['Is Camera Ray']" in blk and "inputs['Fac']" in blk)
check('свет комнаты — прежний BSDF потолка (вход 1 смеси)', "_cm.inputs[1]" in blk)
check('цвет эмиссии — цвет потолка паспорта в линейном виде', 'srgb2lin(hexrgb(' in blk and "['ceiling']['colorHex']" in blk)
check('есть emissive выгрузки: камерному лучу СЛОЖЕНИЕ света и свечения (потолок не плоский)', "ShaderNodeAddShader" in blk and "float(_ceil_emissive)" in blk)
check('нет emissive: прежнее `--ceil-seen` вместо света (вход 2 смеси)', "a.ceil_seen" in blk and "_cm.inputs[2]" in blk)
check("emissive читается из выгрузки сцены `rooms[0].ceiling`", "['rooms'][0].get('ceiling')" in src)

fp, rooms, exp = ts('finish-passport.ts'), ts('rooms.ts'), ts('scene-export.ts')
check('одна константа CEILING_EMISSIVE в паспорте отделки', len(re.findall(r'export const CEILING_EMISSIVE = ([0-9.]+);', fp)) == 1)
check('живая 3D берёт её на обоих потолках (прямоугольный и по контуру), числа 0.32 рядом нет',
      rooms.count('emissiveIntensity: CEILING_EMISSIVE') == 2 and 'emissiveIntensity: 0.32' not in rooms)
check('выгрузка сцены отдаёт её Blender', 'emissive: CEILING_EMISSIVE' in exp and 'emissive: number' in exp)
print('итог: ' + ('чисто' if not fails else f'упало {len(fails)}'))
raise SystemExit(1 if fails else 0)
