#!/usr/bin/env python3
"""Z167-n6: `merka_cveta_chastej.py` — мерка цвета ЧАСТЕЙ (Δab по медианам Lab фото и модели без бликов/теней, тонкие части — центральная линия).
Синтетика: Lab-пиксели с шумом (без геометрии и без GL): «ножки серые вместо зелёных» → не совпал; свет/тень без смены оттенка → совпал; блик, чужой оттенок на краю;
половины спорят → не проверено; мало точек → не проверено; ось тонкой части; привязка оси к линии на фото; ворота IoU; свёртка по товару; мутанты (правка кода → проверка краснеет).
  python3 tools/scout/tests/test_merka_cveta_chastej.py      (нужны numpy, scipy; на pakardev их нет — гонять на cpu1/в CI)"""
from __future__ import annotations

import os
import sys
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
KON = os.path.join(os.path.dirname(HERE), 'konveyer')
sys.path.insert(0, KON)
sys.path.insert(0, os.path.dirname(HERE))
import merka_cveta_chastej as M0  # noqa: E402

PUT = os.path.join(KON, 'merka_cveta_chastej.py')
RNG = np.random.default_rng(7)


def pix(n, L, a, b, sd=1.5, sdl=6.0):
    """n пикселей Lab вокруг (L, a, b) с шумом."""
    return np.column_stack([RNG.normal(L, sdl, n), RNG.normal(a, sd, n), RNG.normal(b, sd, n)])


def xs_(n):
    return np.arange(n) % 100


# ── чистые функции ─────────────────────────────────────────────────────────────────────────────────────────
def check_dab(M):
    assert abs(M.dab([50, 3, 4], [90, 0, 0]) - 5.0) < 1e-9, 'Δab — только a*b*: 3-4-5, яркость не входит'
    assert M.dab([10, -2, 7], [99, -2, 7]) == 0.0, 'одинаковый оттенок при разной яркости → 0'


def check_otobrat(M):
    P = dict(M.DEFAULTS)
    L = np.linspace(0, 100, 1000)
    pl = np.column_stack([L, np.zeros(1000), np.zeros(1000)])
    a, _ = M.otobrat(pl, pl, P)
    assert 0.65 * 1000 <= len(a) <= 0.75 * 1000 and a[:, 0].max() <= 86 and a[:, 0].min() >= 14, 'окно яркости 15–85: блики и глубокая тень вон'
    sm = np.vstack([pix(300, 40, -6, 8), pix(60, 40, 14, 8)])               # 60 пикселей другого оттенка (a +20) — смесь на краю
    a, _ = M.otobrat(sm, sm, P)
    assert a[:, 1].max() < 4 + 3 * 2, 'чужой оттенок дальше ab_trim от медианы вон'


def check_os(M):
    m = np.zeros((40, 30), bool)
    m[5:35, 10:13] = True                                                    # ножка шириной 3 px
    o = M.os_tonkoj(m, 0.6)
    assert o.sum() > 0 and o.sum() <= 30 * 1 + 2, 'ось — одна линия, не вся полоса'
    assert not o[:, 10].any() and not o[:, 12].any() and o[10:30, 11].all(), 'края полосы (смесь с фоном) вон, середина остаётся'


def check_privyazka(M):
    P = dict(M.DEFAULTS)
    mod = np.zeros((60, 60), bool)
    mod[10:50, 20:22] = True                                                 # вертикальная ось модели
    foto = np.zeros((60, 60), bool)
    foto[10:50, 25:30] = True                                                # на фото та же ножка правее на 4–5 px и шире
    ys, xs, nad = M.privyazat_tonkuyu(mod, foto, P)
    assert nad >= 0.95 and 24 <= np.median(xs) <= 28, ('ось не легла на линию фото', nad, np.median(xs))
    mod2 = np.zeros((60, 60), bool)
    mod2[20:22, 10:50] = True                                                # горизонтальная
    foto2 = np.zeros((60, 60), bool)
    foto2[25:30, 10:50] = True
    ys, xs, nad = M.privyazat_tonkuyu(mod2, foto2, P)
    assert nad >= 0.95 and 24 <= np.median(ys) <= 28, ('сдвиг по вертикали не найден', nad, np.median(ys))
    ys, xs, nad = M.privyazat_tonkuyu(mod, np.zeros((60, 60), bool), P)
    assert nad == 0.0 and len(ys) == 0, 'на фото линии нет → привязка ничего не находит'
    kor = np.zeros((60, 60), bool)
    kor[10:12, 20:22] = True                                                 # полоса короче privyazka_min_px — шум, не привязываем
    assert M.privyazat_tonkuyu(kor, np.ones((60, 60), bool), P)[2] == 0.0


def check_koord(M):
    ys, xs = np.arange(50), np.full(50, 7)
    assert (M._koord(ys, xs) == ys).all(), 'ножка (вытянута по высоте): половины по высоте'
    assert (M._koord(xs, ys) == ys).all(), 'спинка (вытянута по ширине): половины по ширине'


# ── одна часть ─────────────────────────────────────────────────────────────────────────────────────────────
def check_nogi_seryje(M):
    """788573-подобно: ножки на фото зеленоватые (a −6,7 b 7,9), у модели серые (a −1,7 b 2,4)."""
    n = 220
    r = M.reshenie_chasti(pix(n, 46, -6.7, 7.9), pix(n, 55, -1.7, 2.4), xs_(n))
    assert r['статус'] == M.ST_NE_SOVPALO and 6.5 < r['Δab'] < 8.5, r
    assert all(v > M.DEFAULTS['dab_porog'] for v in r['Δab_половины']), r


def check_svet_ne_cvet(M):
    """Тень/свет: яркость модели на 25 ниже фото, оттенок тот же → совпало (мерка не про яркость)."""
    n = 300
    r = M.reshenie_chasti(pix(n, 70, -6, 8), pix(n, 45, -6, 8), xs_(n))
    assert r['статус'] == M.ST_SOVPALO and r['Δab'] < 1.5, r


def check_porog(M):
    n = 300
    r3 = M.reshenie_chasti(pix(n, 50, 0, 0), pix(n, 50, 2.4, 1.8), xs_(n))          # Δab 3,0
    r6 = M.reshenie_chasti(pix(n, 50, 0, 0), pix(n, 50, 4.8, 3.6), xs_(n))          # Δab 6,0
    assert r3['статус'] == M.ST_SOVPALO and r6['статус'] == M.ST_NE_SOVPALO, (r3, r6)


def check_blik_ne_meshaet(M):
    """14 % пикселей фото — пересвеченный блик с обесцвеченным тоном: окно яркости его снимает, часть совпала."""
    n = 400
    f = np.vstack([pix(int(n * 0.86), 45, -6, 8), pix(int(n * 0.14), 97, 0, 0, sdl=1)])
    r = M.reshenie_chasti(f, pix(len(f), 45, -6, 8), xs_(len(f)))
    assert r['статус'] == M.ST_SOVPALO and r['Δab'] < 1.5, r


def check_chuzhoj_ottenok(M):
    """45 % пикселей фото на краю — соседний цвет (a +20): без отсева по оттенку медиана уползает → ложное «не совпал»."""
    n = 1000
    f = np.vstack([pix(550, 45, -4, 8, sd=3), pix(450, 45, 16, 8, sd=3)])
    f = f[RNG.permutation(len(f))]
    m = pix(n, 45, -6.5, 8, sd=3)
    r = M.reshenie_chasti(f, m, xs_(len(f)), xs_(n))
    assert r['статус'] == M.ST_SOVPALO, r


def check_poloviny_sporyat(M):
    n = 300
    f = np.vstack([pix(180, 45, -6, 8), pix(120, 45, 4, 18)])               # правые 40 % — другой цвет
    xs = np.concatenate([np.arange(180) % 60, 60 + np.arange(120) % 40])
    r = M.reshenie_chasti(f, pix(len(f), 45, -6, 8), xs)
    assert r['статус'] == M.ST_NE_PROVERENO and 'неустойчиво' in r['причина'], r


def check_malo_tochek(M):
    r = M.reshenie_chasti(pix(80, 45, 0, 0), pix(80, 45, 9, 9), xs_(80))
    assert r['статус'] == M.ST_NE_PROVERENO and 'видимых' in r['причина'], r


def check_polovina_pustaya(M):
    xs = np.concatenate([np.arange(170) % 5, np.full(20, 99)])               # справа всего 20 точек < min_px_polovina
    n = len(xs)
    r = M.reshenie_chasti(pix(n, 45, 0, 0), pix(n, 45, 9, 9), xs)
    assert r['статус'] == M.ST_NE_PROVERENO and 'половин' in r['причина'], r


# ── ворота и свёртка ───────────────────────────────────────────────────────────────────────────────────────
def check_vorota(M):
    assert M.vorota_ploshchadi(0.69) and 'IoU' in M.vorota_ploshchadi(0.69), 'IoU 0,69 — площади не верим'
    assert M.vorota_ploshchadi(0.9) is None
    assert M.vorota_tonkoj(0.69, 0.95) is None, 'тонкой части хватает грубой камеры, если линия на фото нашлась'
    assert M.vorota_tonkoj(0.4, 0.95) and 'камера' in M.vorota_tonkoj(0.4, 0.95)
    assert M.vorota_tonkoj(0.9, 0.3) and 'линия' in M.vorota_tonkoj(0.9, 0.3)


def check_svertka(M):
    ploh = {'имя': 'ножка', 'статус': M.ST_NE_SOVPALO, 'Δab': 8.7, 'доля': 0.05}
    ok = {'имя': 'сиденье', 'статус': M.ST_SOVPALO, 'Δab': 1.0, 'доля': 0.6}
    nep = {'имя': 'спинка', 'статус': M.ST_NE_PROVERENO, 'доля': 0.3}
    s = M.svertka([ploh, ok, nep])
    assert s['итог'] == 'цвет части не совпал' and s['не_совпали'] == ['ножка'] and '8.7' in s['причина'], s
    assert M.svertka([ok, nep])['итог'] == M.ST_SOVPALO, 'измерено 0,6 из 0,9 площади (> половины) → совпало'
    assert M.svertka([ok, {**nep, 'доля': 0.8}])['итог'] == M.ST_NE_PROVERENO, 'измерено меньше половины площади → не проверено'
    assert M.svertka([ok])['итог'] == M.ST_SOVPALO
    mel = {'имя': 'бирка', 'статус': M.ST_NE_SOVPALO, 'Δab': 12.0, 'доля': 0.002}
    assert M.svertka([ok, mel])['итог'] == M.ST_SOVPALO, 'крошечная часть (< dolya_min) в итог не идёт'
    assert M.svertka([])['итог'] == M.ST_NE_PROVERENO


PROVERKI = [check_dab, check_otobrat, check_os, check_privyazka, check_koord, check_nogi_seryje, check_svet_ne_cvet, check_porog, check_blik_ne_meshaet,
            check_chuzhoj_ottenok, check_poloviny_sporyat, check_malo_tochek, check_polovina_pustaya, check_vorota, check_svertka]

# ── мутанты: (старый текст, новый) → хотя бы одна проверка обязана покраснеть ────────────────────────────────────
MUTANTY = [
    ("dab_porog=4.5,", "dab_porog=40.0,"),
    ("dab_porog=4.5,", "dab_porog=0.1,"),
    ("d = np.asarray(a_lab, float)[1:3] - np.asarray(b_lab, float)[1:3]", "d = np.asarray(a_lab, float)[0:2] - np.asarray(b_lab, float)[0:2]"),
    ("    if all(vyshe):", "    if any(vyshe):"),
    ("    elif not any(vyshe):", "    elif False:"),
    ("<= P['ab_trim']]", "<= 1e9]"),
    ("lo, hi = np.percentile(x[:, 0], list(P['okno_L']))", "lo, hi = -1e9, 1e9"),
    ("okno_L=(15, 85),", "okno_L=(0, 100),"),
    ("    if min(len(pl), len(ml)) < P['min_px']:", "    if False:"),
    ("    if None in pol:", "    if False:"),
    ("return maska & (d >= max(1.0, dolya * d.max()))", "return maska"),
    ("for dy in range(-R, R + 1):", "for dy in range(0, 1):"),
    ("for dx in range(-R, R + 1):", "for dx in range(0, 1):"),
    ("if len(ys) < P['privyazka_min_px']:", "if False:"),
    ("if iou < P['iou_min'] else None", "if False else None"),
    ("    if iou < P['iou_tonkaya_min']:", "    if False:"),
    ("    if nad < P['privyazka_min']:", "    if False:"),
    ("    if plohie:", "    if False:"),
    ("c.get('доля', 0) >= P['dolya_min']]", "c.get('доля', 0) >= -1]"),
    ("izm / total < P['pokrytie_min']", "izm / total < -1"),
    ("    return ys if (ys.max() - ys.min()) > (xs.max() - xs.min()) else xs", "    return xs"),
    ("    return float(np.hypot(d[0], d[1]))", "    return float(np.abs(d).max())"),
    ("mid_p, mid_m = (xs_p.min() + xs_p.max()) / 2, (xs_m.min() + xs_m.max()) / 2", "mid_p, mid_m = xs_p.max() + 1, xs_m.max() + 1"),
]


def zagruzit_mutant(star, nov):
    src = open(PUT, encoding='utf-8').read()
    assert src.count(star) == 1, ('мутант не нашёл место ровно один раз', star, src.count(star))
    mod = types.ModuleType('merka_mutant')
    mod.__file__ = PUT
    exec(compile(src.replace(star, nov), PUT, 'exec'), mod.__dict__)
    return mod


def prognat(M):
    padeniya = []
    for ch in PROVERKI:
        try:
            ch(M)
        except Exception as e:                                                      # noqa: BLE001
            padeniya.append((ch.__name__, repr(e)[:200]))
    return padeniya


def test_proverki():
    p = prognat(M0)
    assert not p, p


def test_mutanty():
    zhivye = []
    for star, nov in MUTANTY:
        if not prognat(zagruzit_mutant(star, nov)):
            zhivye.append(star)
    assert not zhivye, ('мутанты остались зелёными', zhivye)


if __name__ == '__main__':
    p = prognat(M0)
    for n, e in p:
        print('КРАСНЫЙ', n, e)
    zh = []
    for star, nov in MUTANTY:
        if not prognat(zagruzit_mutant(star, nov)):
            zh.append(star)
            print('МУТАНТ ЗЕЛЁНЫЙ:', star)
    print(f'проверок {len(PROVERKI)} · красных {len(p)} · мутантов {len(MUTANTY)} · зелёных мутантов {len(zh)}')
    sys.exit(1 if (p or zh) else 0)
