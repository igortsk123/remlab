#!/usr/bin/env python3
"""Стадии формы (P0-3, ночная версия, решение Р2: без пересборки образа на Salad, 0 долл.; р.6).

Зачем. У 4 из 6 моделей первой волны перекос низа, и не доказано, где он рождается: в сыром файле нейросети, при повороте и «ровно», при размере
по карточке или при упаковке. Здесь одна модель проходит ЧЕТЫРЕ стадии, и на каждой меряются габариты, наклон низа, поворот и прямые углы в плане:
  1 syroj     — файл нейросети как есть (узлы с прежним масштабом не трогаем);
  2 ravno     — после поворота в плане и «ровно» (низ горизонтален), БЕЗ растяжки: масштаб ещё равный;
  3 razmer    — после размера по карточке (три масштаба) — то, что пишет шаг `forma`;
  4 upakovano — после упаковки gltfpack -cc (то, что пишет шаг `upak`).
Если перекос уже в сыром файле (стадия 1) — вопрос к дню: чинить надо в генерации, а не в «ровно». Стадии 2–4 считаются тем же кодом, что шаг (`mesh_rovno_razmer.plan/apply`),
но с отключённым порогом растяжки: стадии нужны и для форм, которые шаг отклонил (в итог пишется, чем шаг ответил).

Запуск: stadii.py --spisok spisok.json [--out таблица] — список [{"nomer": "...", "glb": "...", "cm": [Ш, В, Г], "role": "..."}]; результат: <out>.md и <out>.json.
Функция `stadii(glb, card_cm, role)` → список из 4 словарей. Зависимости: numpy, scipy, gltfpack (как у `mesh_rovno_razmer`).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
for _p in (os.path.join(SCOUT, 'salad', 'trellis'), SCOUT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

STADII = ('syroj', 'ravno', 'razmer', 'upakovano')
BEZ_PREDELA = 100.0                  # предел растяжки для стадий: не отказывать, а мерить


def zamer(RR, v, f) -> dict:
    """Что меряем на каждой стадии: габарит (м → см) по осям X(Ш) Y(В) Z(Г), наклон низа, доля низа, поворот в плане, углы формы."""
    ext = (v.max(0) - v.min(0)) * 100
    n, deg, share = RR.bottom(v)
    try:
        tilt_min, _ = RR.bottom_min_tilt(v)
        tilt = min(deg, tilt_min)
    except Exception:  # noqa: BLE001
        tilt = deg
    out = {'gabarit_sm': [round(float(x), 1) for x in ext], 'naklon_niza_grad': round(float(tilt), 2), 'dolya_niza': round(float(share), 2)}
    d = RR.faces_dirs(v, f) if f is not None else None
    out['povorot_v_plane_grad'] = None if d is None else round(float(d['yaw']), 1)
    FP = RR._forma()
    if FP is not None and f is not None:
        a = FP.angles(v, f)
        out['ugly_grad'] = {k: (None if a.get(k) is None else round(float(a[k]), 1)) for k in RR.ANGLE_KEYS}
        out['kruglo'] = bool(a.get('круглое'))
    return out


def stadii(glb: str, card_cm, role: str = '', force_level: bool = False) -> list[dict]:
    """Четыре стадии одной модели. Каждая — {'stadiya', 'zamer' {...}} или {'stadiya', 'net': причина}; в стадии 4 ещё 'apply' — чем ответил шаг."""
    import mesh_rovno_razmer as RR
    P = RR.P
    out = []
    with tempfile.TemporaryDirectory(prefix='stadii-') as td:
        try:
            flat_as_is, _ = RR.flatten(glb, td, keep_scale=True)
            v0, f0 = P.load(flat_as_is)
            out.append({'stadiya': STADII[0], 'zamer': zamer(RR, v0, f0)})
            flat, cut = RR.flatten(glb, td)
            v, f = P.load(flat)
        except Exception as e:  # noqa: BLE001
            return [{'stadiya': STADII[0], 'net': f'файл не прочитан: {type(e).__name__}: {str(e)[:160]}'}] + \
                   [{'stadiya': s, 'net': 'нет сырого файла'} for s in STADII[1:]]
        out[0]['masshtabov_snyato'] = cut
        M, shift, rep, why = RR.plan(v, list(card_cm), role, force_level, BEZ_PREDELA, f=f)
        if M is None:
            out += [{'stadiya': s, 'net': f'поворот и размер не посчитаны: {why}'} for s in STADII[1:]]
            return out
        s = np.array(rep['масштаб'], float)
        R = np.diag(1.0 / s) @ M                                 # M = diag(s) · R: поворот без растяжки
        out.append({'stadiya': STADII[1], 'zamer': zamer(RR, v @ R.T, f), 'povernuto': bool(rep.get('повернуто')),
                    'dovorotov_niza': rep.get('доворотов_низа')})
        out.append({'stadiya': STADII[2], 'zamer': zamer(RR, v @ M.T, f), 'masshtab': rep['масштаб'], 'rastyazhka_max_pct': rep.get('растяжка_макс_%'),
                    'rastyazhka_osi_pct': [round(100 * (float(x) - 1), 1) for x in rep.get('искажение_формы', [])]})
        dst = os.path.join(td, 'upak.glb')
        a = RR.apply(glb, dst, list(card_cm), role, force_level=force_level, pack=True, stretch_limit=BEZ_PREDELA)
        st4 = {'stadiya': STADII[3], 'apply': {'status': a.get('статус'), 'prichina': a.get('причина', ''), 'proverit': a.get('проверить')}}
        if os.path.exists(dst):
            fv, ff = P.load(RR.flatten(dst, td, keep_scale=True)[0])
            st4['zamer'] = zamer(RR, fv, ff)
        else:
            st4['net'] = 'упакованный файл не записан: ' + str(a.get('причина', ''))
        out.append(st4)
    return out


def tablica(rez: dict) -> str:
    """Markdown: на товар 4 строки; колонки — габарит, наклон низа, поворот в плане, углы."""
    s = ['| товар | стадия | габарит Ш×В×Г, см | наклон низа, ° | доля низа | поворот в плане, ° | углы перед–бок / перед–верх / бок–верх, ° |', '|---|---|---|---|---|---|---|']
    for imya, st in rez.items():
        for z in st:
            if 'zamer' not in z:
                s.append(f'| {imya} | {z["stadiya"]} | — | — | — | — | {z.get("net", "")} |')
                continue
            m = z['zamer']
            u = m.get('ugly_grad') or {}
            ug = ' / '.join('—' if u.get(k) is None else f'{u[k]:g}' for k in ('перед_бок', 'перед_верх', 'бок_верх')) if u else '—'
            if m.get('kruglo'):
                ug += ' (круглое)'
            yaw = '—' if m['povorot_v_plane_grad'] is None else f'{m["povorot_v_plane_grad"]:g}'
            s.append(f'| {imya} | {z["stadiya"]} | {" × ".join(f"{x:g}" for x in m["gabarit_sm"])} | {m["naklon_niza_grad"]:g} | {m["dolya_niza"]:g} | {yaw} | {ug} |')
    return '\n'.join(s) + '\n'


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Таблица стадий формы: сырой → ровно → размер → упаковка (0 долл.).')
    ap.add_argument('--spisok', required=True, help='JSON: [{"nomer", "glb", "cm": [Ш, В, Г], "role", "force_level"}]')
    ap.add_argument('--out', required=True, help='префикс результата: <out>.md и <out>.json')
    a = ap.parse_args(argv)
    with open(a.spisok, encoding='utf-8') as f:
        spisok = json.load(f)
    rez = {}
    for it in spisok:
        imya = f'{it.get("nomer", "?")[-6:]} {it.get("role", "")}'.strip()
        rez[imya] = stadii(it['glb'], it['cm'], it.get('role', ''), bool(it.get('force_level')))
        print(imya, 'готово', flush=True)
    with open(a.out + '.json', 'w', encoding='utf-8') as f:
        json.dump(rez, f, ensure_ascii=False, indent=1, default=str)
    with open(a.out + '.md', 'w', encoding='utf-8') as f:
        f.write(tablica(rez))
    print(f'таблица: {a.out}.md')
    return 0


if __name__ == '__main__':
    sys.exit(main())
