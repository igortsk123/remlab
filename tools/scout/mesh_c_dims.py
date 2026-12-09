#!/usr/bin/env python3
"""Конвейер С, этап 7 «Размеры» (план mesh-variant-c-pixal3d-01.md § Ш6; владелец TG 4195, диван №2): модель — в пропорциях карточки.

Правило (общее, без чисел под товар): габарит модели читается из самого GLB; самая длинная горизонтальная ось модели = «длина
габаритная» карточки, вторая горизонтальная = «глубина», вертикаль (Y) = «высота»; на сцену надевается внешний узел со scale по осям
(мировая рамка), геометрия и карты не трогаются; единицы после правила — метры. Применять ко ВСЕМ вариантам модели (чтобы крутились вместе).
Нет размеров в карточке (нет высоты или нет двух горизонтальных) — НЕ ТЯНУТЬ, вернуть причину строкой.
Проверка этапа: Ш×Г×В модели = карточке ±1 % (после записи габарит читается заново из выходного файла).

  mesh_c_dims.py <in.glb> <out.glb> --cm Дл Гл В                # размеры из карточки заданы числами
  mesh_c_dims.py <in.glb> <out.glb> --params '<json полей карточки>'  # «Размеры: … габаритная» и т.п.
  mesh_c_dims.py --selftest
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mesh_c_glb as G  # noqa: E402

TOL = 0.01
_KEYS = {'L': r'^Размеры: Длина габаритная$', 'W': r'^Размеры: Ширина габаритная$', 'D': r'^Размеры: Глубина габаритная$', 'H': r'^Размеры: Высота габаритная$'}


def _cm(v):
    m = re.search(r'\d+(?:[.,]\d+)?', str(v))
    return float(m.group(0).replace(',', '.')) if m else None


def card_dims(params):
    """Поля карточки -> ((Дл, Гл, В) см, '') или (None, причина). Дл = наибольшая горизонталь, Гл = глубина (нет — меньшая из длины/ширины)."""
    got = {}
    for k, rx in _KEYS.items():
        for name, v in (params or {}).items():
            if re.search(rx, name) and _cm(v):
                got[k] = _cm(v)
    hs = sorted((got[k] for k in ('L', 'W', 'D') if k in got), reverse=True)
    if 'H' not in got:
        return None, 'в карточке нет высоты габаритной — не тянуть'
    if len(hs) < 2:
        return None, 'в карточке меньше двух горизонтальных габаритов — не тянуть'
    return (hs[0], got['D'] if 'D' in got else hs[1], got['H']), ''


def scales(ext, cm):
    """ext=(X,Y,Z) модели; cm=(Дл,Гл,В) см -> scale по осям X,Y,Z."""
    L, D, H = [v / 100 for v in cm]
    ex, ey, ez = ext
    return [L / ex, H / ey, D / ez] if ex >= ez else [D / ex, H / ey, L / ez]


def apply(src, dst, cm):
    """Пишет dst с внешним узлом scale. -> {'status','было','стало','scale','ok'}; габариты в метрах (X, Y, Z)."""
    j, rest = G.read_glb(src)
    ext = G.extent(j)
    s = scales(ext, cm)
    sc = j['scenes'][j.get('scene', 0)]
    j['nodes'].append({'name': 'proporcii-kartochki', 'scale': [round(v, 6) for v in s], 'children': list(sc['nodes'])})
    sc['nodes'] = [len(j['nodes']) - 1]
    G.write_glb(dst, j, rest)
    after = G.extent(G.read_glb(dst)[0])
    L, D, H = [v / 100 for v in cm]
    want = (L, H, D) if ext[0] >= ext[2] else (D, H, L)
    ok = all(abs(a - w) / w <= TOL for a, w in zip(after, want))
    return {'status': 'по карточке' if ok else 'ОШИБКА: габарит не сошёлся', 'было': tuple(round(v, 4) for v in ext),
            'стало': tuple(round(v, 4) for v in after), 'scale': [round(v, 4) for v in s], 'ok': ok}


def selftest():
    import tempfile
    import numpy as np
    ok = []

    def check(name, cond):
        ok.append(bool(cond))
        print(('ok   ' if cond else 'FAIL ') + name)

    sofa = {'Размеры: Длина габаритная': '237см', 'Размеры: Высота габаритная': '85см', 'Размеры: Ширина габаритная': '170см', 'Размеры: Глубина габаритная': '170см'}
    check('карточка дивана: 237×170×85', card_dims(sofa) == ((237.0, 170.0, 85.0), ''))
    check('без глубины: длина и ширина → Дл=большая, Гл=меньшая', card_dims({k: v for k, v in sofa.items() if 'Глубина' not in k})[0] == (237.0, 170.0, 85.0))
    check('нет высоты — не тянуть', card_dims({k: v for k, v in sofa.items() if 'Высота' not in k})[0] is None)
    check('нет размеров — не тянуть', card_dims({'Цвет': 'белый'})[0] is None and card_dims({})[0] is None)
    check('один горизонтальный размер — не тянуть', card_dims({'Размеры: Длина габаритная': '200см', 'Размеры: Высота габаритная': '80см'})[0] is None)
    # синтетический GLB: коробка 1.0 × 0.4 × 0.5 со сдвигом узла и поворотом на 90° вокруг Y (X и Z меняются местами)
    q = [0, 0.70710678, 0, 0.70710678]
    for name, nd, want_ext in (('прямой узел', {'mesh': 0, 'translation': [3, 1, 2]}, (1.0, 0.4, 0.5)), ('узел повёрнут на 90°', {'mesh': 0, 'rotation': q}, (0.5, 0.4, 1.0))):
        j = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [nd],
             'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}],
             'accessors': [{'componentType': 5126, 'count': 8, 'type': 'VEC3', 'min': [0, 0, 0], 'max': [1.0, 0.4, 0.5]}]}
        with tempfile.TemporaryDirectory() as td:
            a, b = os.path.join(td, 'a.glb'), os.path.join(td, 'b.glb')
            G.write_glb(a, j, b'\x00\x00\x00\x00BIN\x00')
            e = G.extent(G.read_glb(a)[0])
            check('габарит читается: ' + name, np.allclose(e, want_ext, atol=1e-6))
            r = apply(a, b, (200.0, 100.0, 80.0))
            check('Дл×Гл×В 200×100×80 → ±1 %%: %s %s' % (name, r['стало']), r['ok'])
            j2, rest2 = G.read_glb(b)
            check('бинарная часть байт в байт: ' + name, rest2 == b'\x00\x00\x00\x00BIN\x00')
    # квантованный акцессор (нормированный int16, как в лёгких копиях)
    j = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0, 'scale': [0.5, 0.2, 0.25]}],
         'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}],
         'accessors': [{'componentType': 5122, 'normalized': True, 'count': 8, 'type': 'VEC3', 'min': [-32767, -32767, -32767], 'max': [32767, 32767, 32767]}]}
    check('квантование int16: габарит = 2×масштаб узла', np.allclose(G.extent(j), (1.0, 0.4, 0.5), atol=1e-4))
    print('ИТОГ', sum(ok), 'из', len(ok))
    return all(ok)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('paths', nargs='*')
    ap.add_argument('--cm', nargs=3, type=float)
    ap.add_argument('--params')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        sys.exit(0 if selftest() else 1)
    if len(a.paths) != 2:
        ap.error('нужны: in.glb out.glb')
    cm, why = (tuple(a.cm), '') if a.cm else card_dims(json.loads(a.params or '{}'))
    if cm is None:
        print('НЕ ТЯНУТЬ:', why)
        sys.exit(0)
    res = apply(a.paths[0], a.paths[1], cm)
    print(res)
    sys.exit(0 if res['ok'] else 1)
