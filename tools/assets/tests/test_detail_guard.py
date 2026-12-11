#!/usr/bin/env python3
"""Сторож мелких деталей при сжатии (T-20261211-szhatie, П1.261): `tools/assets/detail_guard.py` + ключ `error` в `runtime_mesh.pack`.
Синтетика без gltfpack: тумба 50×90×40 см с круглой ручкой 3 см на верхней грани. Проверяем:
 · контроль +: копия БЕЗ ручки — сторож находит одну потерянную деталь, называет место (верху) и размер (≈3 см);
 · контроль −: копия с ручкой (другая сетка, та же поверхность) — потерь нет;
 · `shrink_keep_details`: старая настройка (мягкая ошибка) даёт копию без ручки и сторож её отбрасывает, берётся строгая; без сторожа
   (охрана выключена) та же лестница взяла бы безручковую — то есть охрана действительно что-то решает;
 · все копии теряют — отказ с названием детали, `dst` не создан;
 · `pack(error=…)` дописывает `-se` только вместе с `-si`.
Запуск: python tools/assets/tests/test_detail_guard.py (нужны numpy scipy trimesh)"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.append(os.path.join(HERE, '..', '..', 'scout'))
import remlab_tmp  # noqa: E402
TMP = remlab_tmp.use('test_detail_guard')
import numpy as np  # noqa: E402
import trimesh  # noqa: E402
import detail_guard as DG  # noqa: E402
import runtime_mesh as RM  # noqa: E402

FAILS = []


def ok(name, cond, extra=''):
    print(('ok   ' if cond else 'FAIL ') + name + (f'  {extra}' if extra and not cond else ''))
    if not cond:
        FAILS.append(name)


def body(div: int):
    m = trimesh.creation.box(extents=(0.5, 0.9, 0.4))
    for _ in range(div):
        m = m.subdivide()
    return m


def knob():
    k = trimesh.creation.cylinder(radius=0.015, height=0.015, sections=24)       # ручка: Ø3 см, 1,5 см высотой, стоит на верхней грани (y = 0.45)
    k.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
    k.apply_translation((0.0, 0.45 + 0.0075, 0.0))
    return k


def save(m, name):
    p = os.path.join(TMP, name)
    m.export(p)
    return p


full = save(trimesh.util.concatenate([body(5), knob()]), 'full.glb')           # «до сжатия»: густая тумба + ручка
nok = save(body(4), 'noknob.glb')                                              # копия без ручки
withk = save(trimesh.util.concatenate([body(2), knob()]), 'withknob.glb')      # редкая сетка, но ручка на месте

r = DG.lost_details(full, nok)
ok('контроль +: без ручки — одна потерянная деталь', len(r['потеряно']) == 1, str(r['потеряно'])[:200])
d = r['потеряно'][0] if r['потеряно'] else {}
ok('…названа: наверху, размер ≈3 см, срезано ≈1,5 см', 'верху' in d.get('где', '') and 2.0 <= d.get('размер_см', [0])[0] <= 4.5 and 0.8 <= d.get('срезано_см', 0) <= 2.0, str(d))
ok('…и в строку для отчёта попадает место', 'верху' in DG.names(r))
r2 = DG.lost_details(full, withk)
ok('контроль −: ручка на месте на другой сетке — потерь нет', not r2['потеряно'], str(r2['потеряно'])[:200])
ok('допуск считается от габарита (0,4 % от 90 см ≈ 0,36 см), не меньше 3 шагов выборки', r['допуск_см'] >= 0.3, str(r['допуск_см']))


def fake_pack(calls):
    """gltfpack подменён: доля 1.0 — густая (не влезает), мягкая ошибка — без ручки, строгая (≤0.002) — с ручкой."""
    def pack(src, dst, simplify=0.0, ktx2=True, tex_flags=(), error=None):
        calls.append((simplify, error))
        pick = full if not simplify else (withk if error is not None and error <= 0.002 else nok)
        open(dst, 'wb').write(open(pick, 'rb').read())
        return True, ''
    return pack


LIM = os.path.getsize(full) - 1
calls = []
out = os.path.join(TMP, 'shrunk.glb')
res = DG.shrink_keep_details(full, out, LIM, pack=fake_pack(calls))
ok('лестница: взяла копию с ручкой (строгая ошибка)', res['ok'] and res['error'] is not None and res['error'] <= 0.002 and os.path.exists(out), str({k: res[k] for k in ('ok', 'ratio', 'error')}))
ok('…мягкие ошибки пробовались и были отброшены сторожем', any(t.get('потеряно') for t in res['tried']), str(res['tried']))
ok('…итог — копия с ручкой', not DG.lost_details(full, out)['потеряно'])
res0 = DG.shrink_keep_details(full, out + '.2.glb', LIM, pack=fake_pack([]), guard=lambda a, b: {'потеряно': []})
ok('контроль: без охраны та же лестница взяла бы безручковую (охрана решает)', res0['ok'] and res0['error'] == 0.01 and DG.lost_details(full, out + '.2.glb')['потеряно'], str(res0))


def always_nok(src, dst, simplify=0.0, ktx2=True, tex_flags=(), error=None):
    open(dst, 'wb').write(open(full if not simplify else nok, 'rb').read())
    return True, ''


bad = os.path.join(TMP, 'refused.glb')
rf = DG.shrink_keep_details(full, bad, LIM, pack=always_nok)
ok('все копии без ручки — отказ с названием детали, файла нет', not rf['ok'] and rf['lost'] and 'верху' in DG.names({'потеряно': rf['lost']}) and not os.path.exists(bad), str(rf)[:300])

seen = []
orig = RM.subprocess.run
RM.GLTFPACK = sys.executable                      # любой существующий файл: pack дойдёт до вызова, сам вызов подменён ниже
RM.subprocess.run = lambda cmd, **kw: (seen.append(cmd), type('R', (), {'returncode': 1, 'stderr': 'x', 'stdout': ''})())[1]
try:
    RM.pack(full, os.path.join(TMP, 'z.glb'), simplify=0.5, ktx2=False, error=0.002)
    RM.pack(full, os.path.join(TMP, 'z.glb'), simplify=0.0, ktx2=False, error=0.002)
    RM.pack(full, os.path.join(TMP, 'z.glb'), simplify=0.5, ktx2=False)
finally:
    RM.subprocess.run = orig
if seen:
    ok('pack: -se только вместе с -si и только если задан', '-se' in seen[0] and seen[0][seen[0].index('-se') + 1] == '0.002' and '-se' not in seen[1] and '-se' not in seen[2], str(seen))
else:
    print('skip pack-флаги: gltfpack не найден (pack вернул раньше)')

print('FAILS:', FAILS or 'нет')
sys.exit(1 if FAILS else 0)
