#!/usr/bin/env python3
"""Конвейер С, этап 7 «Размеры» (план mesh-variant-c-pixal3d-01.md § Ш6; владелец TG 4195, диван №2): модель — в пропорциях карточки.

Правило (общее, без чисел под товар): габарит модели читается из самого GLB; самая длинная горизонтальная ось модели = «длина
габаритная» карточки, вторая горизонтальная = «глубина», вертикаль (Y) = «высота»; на сцену надевается внешний узел со scale по осям
(мировая рамка), геометрия и карты не трогаются; единицы после правила — метры. Применять ко ВСЕМ вариантам модели (чтобы крутились вместе).
Нет размеров в карточке (нет высоты или нет двух горизонтальных) — НЕ ТЯНУТЬ, вернуть причину строкой.
Предохранитель (директор, 09.12): растяжка одной оси относительно другой больше MAX_STRETCH (2,5×, одна общая константа) — не тянуть молча:
модель остаётся как была, статус «размеры: проверить» (флаг, код выхода 2), строка в журнал (--log) и кадр с пометкой на этапе страницы —
так ловим повёрнутую модель или неверные размеры карточки.
Проверка этапа: Ш×Г×В модели = карточке ±1 % (после записи габарит читается заново из выходного файла).

  mesh_c_dims.py <in.glb> <out.glb> --cm Дл Гл В                # размеры из карточки заданы числами
  mesh_c_dims.py <in.glb> <out.glb> --params '<json полей карточки>'  # «Размеры: … габаритная» и т.п.
  mesh_c_dims.py --selftest
"""
import argparse
import json
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mesh_c_glb as G  # noqa: E402

TOL = 0.01
MAX_STRETCH = 2.5   # предохранитель: растяжка одной оси относительно другой больше — модель не тянем, товар «размеры: проверить»
CHECK = 'размеры: проверить'
_KEYS = {'L': r'^Размеры: Длина габаритная$', 'W': r'^Размеры: Ширина габаритная$', 'D': r'^Размеры: Глубина габаритная$', 'H': r'^Размеры: Высота габаритная$'}


def _cm(v):
    m = re.search(r'\d+(?:[.,]\d+)?', str(v))
    return float(m.group(0).replace(',', '.')) if m else None


def card_dims(params):
    """Поля карточки -> ((Дл, Гл, В) см, '') или (None, причина). Дл = наибольшая из длины/ширины, Гл = глубина (нет — меньшая из длины/ширины); глубина — один раз (см. _sbor)."""
    got = {}
    for k, rx in _KEYS.items():
        for name, v in (params or {}).items():
            if re.search(rx, name) and _cm(v):
                got[k] = _cm(v)
    return _sbor(got, 'в карточке нет высоты габаритной — не тянуть', 'в карточке меньше двух горизонтальных габаритов — не тянуть')


def _sbor(got, net_v, net_g):
    """Поля {L, W, D, H} → ((Дл, Гл, В), '') или (None, причина). Z167-n25: глубина (D) берётся ОДИН раз — Дл = наибольшая из длины/ширины БЕЗ глубины.
    Раньше Дл брали из всех трёх, и при Г > Ш (Ш 60, Г 177) выходило 177/177 — глубина дважды (162 карточки каталога). Порядок «Г > Ш» как в карточке не меняем:
    это сигнал для сверки карточки (sverka_kartochki), не повод переставлять здесь. Глубины нет — Дл = большая, Гл = меньшая из длины/ширины, как раньше."""
    if 'H' not in got:
        return None, net_v
    if sum(1 for k in ('L', 'W', 'D') if k in got) < 2:
        return None, net_g
    lw = sorted((got[k] for k in ('L', 'W') if k in got), reverse=True)
    if 'D' in got:
        return (lw[0], got['D'], got['H']), ''
    return (lw[0], lw[1], got['H']), ''


_FLAT = {'L': 'Длина', 'W': 'Ширина', 'D': 'Глубина', 'H': 'Высота'}
_FLAT_RX = re.compile(r'\s*(\d+(?:[.,]\d+)?)\s*(см|мм)?\s*')
FLAT_BARE_MAX = 400.0     # голое число без единицы больше этого — см или мм, не угадываем (единицы — задача dim_resolver по магазину)
FLAT_MAX_CM = 500.0       # даже с «см» больше этого — ошибка фида (комод «1050см», шкаф «2400см»: это мм с чужой подписью), не разбираем


def _cm_flat(v):
    """Значение плоского поля → см или None. Берём только «N», «N см», «Nсм», «N мм» целиком; «N/N», «N-N», «N+N», «от…», «Dxx» — не разбираем (не придумываем)."""
    m = _FLAT_RX.fullmatch(str(v))
    if not m:
        return None
    x = float(m.group(1).replace(',', '.'))
    if m.group(2) == 'мм':
        x /= 10.0
    elif m.group(2) is None and x > FLAT_BARE_MAX:
        return None
    return x if 0 < x <= FLAT_MAX_CM else None


def card_dims_flat(params):
    """card_dims + запасной разбор плоских полей «Длина/Ширина/Глубина/Высота» (у ~половины карточек каталога нет «Размеры: …габаритная»).
    Плоские поля берутся ТОЛЬКО если основной разбор ничего не дал — уже разобранный размер не меняется никогда; пробелы основного набора (напр. нет «Размеры: Высота»)
    дополняются плоскими полями. Нет двух горизонталей или высоты — (None, причина), как в card_dims."""
    cm, why = card_dims(params)
    if cm is not None:
        return cm, why
    got = {}
    for k, rx in _KEYS.items():
        for name, v in (params or {}).items():
            if re.search(rx, name) and _cm(v):
                got[k] = _cm(v)
    for k, name in _FLAT.items():
        if k not in got and name in (params or {}):
            x = _cm_flat(params[name])
            if x:
                got[k] = x
    return _sbor(got, why or 'в карточке нет высоты габаритной — не тянуть', why or 'в карточке меньше двух горизонтальных габаритов — не тянуть')


def scales(ext, cm):
    """ext=(X,Y,Z) модели; cm=(Дл,Гл,В) см -> scale по осям X,Y,Z."""
    L, D, H = [v / 100 for v in cm]
    ex, ey, ez = ext
    return [L / ex, H / ey, D / ez] if ex >= ez else [D / ex, H / ey, L / ez]


def apply(src, dst, cm):
    """Пишет dst с внешним узлом scale. -> {'status','было','стало','scale','ok'}; габариты в метрах (X, Y, Z)."""
    j, rest = G.read_glb(src)
    ext = G.extent(j, G.bin_chunk(rest))
    s = scales(ext, cm)
    ratio = max(s) / min(s)
    if ratio > MAX_STRETCH:
        # повёрнутая модель или неверные размеры карточки: молча не тянем — модель без изменений, товар помечен (журнал и кадр — по флагу)
        shutil.copyfile(src, dst)
        return {'status': CHECK, 'flag': True, 'ok': False, 'ratio': round(ratio, 2), 'было': tuple(round(v, 4) for v in ext), 'карточка_см': tuple(cm),
                'scale': [round(v, 4) for v in s], 'причина': 'растяжка осей %.2f× > %.1f×: повёрнутая модель или неверные размеры карточки' % (ratio, MAX_STRETCH)}
    sc = j['scenes'][j.get('scene', 0)]
    j['nodes'].append({'name': 'proporcii-kartochki', 'scale': [round(v, 6) for v in s], 'children': list(sc['nodes'])})
    sc['nodes'] = [len(j['nodes']) - 1]
    G.write_glb(dst, j, rest)
    j2, rest2 = G.read_glb(dst)
    after = G.extent(j2, G.bin_chunk(rest2))
    L, D, H = [v / 100 for v in cm]
    want = (L, H, D) if ext[0] >= ext[2] else (D, H, L)
    ok = all(abs(a - w) / w <= TOL for a, w in zip(after, want))
    return {'status': 'по карточке' if ok else 'ОШИБКА: габарит не сошёлся', 'flag': False, 'ratio': round(ratio, 2), 'было': tuple(round(v, 4) for v in ext),
            'стало': tuple(round(v, 4) for v in after), 'scale': [round(v, 4) for v in s], 'ok': ok}


def log_flag(path, src, res):
    """Строка журнала «размеры: проверить» (время по Лондону): файл, растяжка, габарит модели, карточка."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    line = '\t'.join([datetime.now(ZoneInfo('Europe/London')).strftime('%Y-%m-%d %H:%M'), os.path.basename(src), CHECK, res['причина'],
                      'модель X×Y×Z м %s' % (res['было'],), 'карточка Дл×Гл×В см %s' % (res['карточка_см'],)])
    with open(path, 'a', encoding='utf-8') as f:
        f.write(line + '\n')
    return line


def selftest():
    import remlab_tmp  # временное селфтеста — на диске, не в /tmp (T-20261107-13)
    remlab_tmp.use('mesh_c_dims-selftest')
    import tempfile
    import numpy as np
    ok = []

    def check(name, cond):
        ok.append(bool(cond))
        print(('ok   ' if cond else 'FAIL ') + name)

    sofa = {'Размеры: Длина габаритная': '237см', 'Размеры: Высота габаритная': '85см', 'Размеры: Ширина габаритная': '170см', 'Размеры: Глубина габаритная': '170см'}
    check('карточка дивана: 237×170×85', card_dims(sofa) == ((237.0, 170.0, 85.0), ''))
    check('Г > Ш: Ширина 60, Глубина 177, Высота 220 → 60/177/220 (глубина один раз, не 177/177)', card_dims_flat({'Ширина': '60', 'Глубина': '177', 'Высота': '220'}) == ((60.0, 177.0, 220.0), ''))
    check('без глубины: длина и ширина → Дл=большая, Гл=меньшая', card_dims({k: v for k, v in sofa.items() if 'Глубина' not in k})[0] == (237.0, 170.0, 85.0))
    check('нет высоты — не тянуть', card_dims({k: v for k, v in sofa.items() if 'Высота' not in k})[0] is None)
    check('нет размеров — не тянуть', card_dims({'Цвет': 'белый'})[0] is None and card_dims({})[0] is None)
    flat = {'Длина': '163', 'Ширина': '41 см', 'Высота': '81см'}
    check('плоские поля (card_dims их не читает; card_dims_flat — читает): 163×41×81', card_dims(flat)[0] is None and card_dims_flat(flat) == ((163.0, 41.0, 81.0), ''))
    check('плоские поля: «мм» → см, голое число > 400 и «1050см» (> 500) — не угадываем', card_dims_flat({'Длина': '1630 мм', 'Ширина': '410мм', 'Высота': '810 мм'})[0] == (163.0, 41.0, 81.0)
          and card_dims_flat({'Длина': '1630', 'Ширина': '41', 'Высота': '81'})[0] is None and card_dims_flat({'Длина': '52см', 'Ширина': '1050см', 'Высота': '75см'})[0] is None)
    check('плоские поля: «N/N», «N-N», «от N до N» не разбираем', all(card_dims_flat({'Длина': '100', 'Ширина': '50', 'Высота': v})[0] is None for v in ('80/90', '80-90', 'от 80 до 90 см')))
    check('уже разобранная карточка не меняется, плоские поля её не трогают', card_dims_flat({**sofa, 'Длина': '10', 'Ширина': '10', 'Глубина': '10', 'Высота': '10'}) == card_dims(sofa))
    check('основной набор без высоты + плоская высота → достраивается', card_dims_flat({'Размеры: Длина габаритная': '200см', 'Размеры: Ширина габаритная': '90см', 'Высота': '80'})[0] == (200.0, 90.0, 80.0))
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
    # предохранитель: растяжка осей > MAX_STRETCH — не тянуть, пометить, модель байт в байт
    def box(ext_xyz):
        return {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0}],
                'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}],
                'accessors': [{'componentType': 5126, 'count': 8, 'type': 'VEC3', 'min': [0, 0, 0], 'max': list(ext_xyz)}]}
    blob = b'\x00\x00\x00\x00BIN\x00'
    with tempfile.TemporaryDirectory() as td:
        a, b, lg = os.path.join(td, 'a.glb'), os.path.join(td, 'b.glb'), os.path.join(td, 'log.tsv')
        G.write_glb(a, box((0.9309, 0.357, 0.3621)), blob)
        r = apply(a, b, (237.0, 170.0, 85.0))
        check('образец (диван №2): растяжка %.2f× ≤ %.1f× — тянем' % (r['ratio'], MAX_STRETCH), r['ok'] and not r['flag'] and r['ratio'] < MAX_STRETCH)
        G.write_glb(a, box((1.0, 0.4, 0.5)), blob)
        r = apply(a, b, (300.0, 30.0, 80.0))      # размеры карточки не сходятся с формой модели (или модель повёрнута)
        check('растяжка %.2f× > %.1f× — не тянем, «%s»' % (r['ratio'], MAX_STRETCH, CHECK), r['flag'] and not r['ok'] and r['status'] == CHECK)
        check('при пометке модель байт в байт как была', open(a, 'rb').read() == open(b, 'rb').read())
        line = log_flag(lg, a, r)
        check('строка журнала: имя, пометка, карточка', CHECK in line and 'a.glb' in line and '300.0' in line and open(lg, encoding='utf-8').read().count('\n') == 1)
        r = apply(a, b, (200.0, 100.0, 80.0))      # те же формы, но карточка сходится — тянем (растяжка 1×)
        check('карточка сходится — тянем', r['ok'] and r['ratio'] == 1.0)
        # граница: ровно в пороге ещё тянем, чуть выше — нет
        G.write_glb(a, box((1.0, 1.0, 1.0)), blob)
        check('граница: ровно %.1f× — тянем' % MAX_STRETCH, apply(a, b, (250.0, 100.0, 100.0))['ok'])
        check('граница: %.1f× чуть выше — не тянем' % (MAX_STRETCH + 0.05), apply(a, b, (255.0, 100.0, 100.0))['flag'])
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
    ap.add_argument('--log', help='файл журнала: строка при «размеры: проверить»')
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
    if res['flag'] and a.log:
        log_flag(a.log, a.paths[0], res)
    sys.exit(0 if res['ok'] else 2 if res['flag'] else 1)   # 2 = «размеры: проверить» (модель не тронута, кадр с пометкой — на этапе страницы)
