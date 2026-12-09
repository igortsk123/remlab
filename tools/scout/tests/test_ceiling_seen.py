"""ПОТОЛОК В КАДРЕ (T-20261209-04 п.3): `render_cycles.py` — камерному лучу потолок отдаёт цвет паспорта × `--ceil-seen`, свету комнаты не прибавляет.
Blender не нужен: проверяем исходник (параметр есть и по умолчанию > 0; узел зависит от «Is Camera Ray», а не просто подсвечивает потолок для всех лучей).
python tools/scout/tests/test_ceiling_seen.py"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, '..', 'cycles_probe', 'render_cycles.py'), encoding='utf-8').read()
fails = []


def check(name, cond):
    print(('OK   ' if cond else 'FAIL ') + name)
    if not cond:
        fails.append(name)


m = re.search(r"add_argument\('--ceil-seen', type=float, default=([0-9.]+)", src)
check('параметр --ceil-seen есть, по умолчанию > 0 (потолок в кадре не чёрный)', bool(m) and float(m.group(1)) > 0)
check('при 0 прежнее поведение: блок под условием `if a.ceil_seen > 0`', 'if a.ceil_seen > 0:' in src)
blk = src.split('if a.ceil_seen > 0:', 1)[1].split('\n\n', 1)[0] if 'if a.ceil_seen > 0:' in src else ''
check("смесь по лучу камеры: LightPath['Is Camera Ray'] → Fac", "outputs['Is Camera Ray']" in blk and "inputs['Fac']" in blk)
check('свет комнаты — прежний BSDF потолка (вход 1 смеси), эмиссия — вход 2', "_cm.inputs[1]" in blk and "_cm.inputs[2]" in blk)
check('цвет эмиссии — цвет потолка паспорта в линейном виде', 'srgb2lin(hexrgb(' in blk and "['ceiling']['colorHex']" in blk)
print('итог: ' + ('чисто' if not fails else f'упало {len(fails)}'))
raise SystemExit(1 if fails else 0)
