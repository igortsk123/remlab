#!/usr/bin/env python3
"""КЛАСС КАДРА, когда его берут на вход (владелец TG 5608–5611; его канон конвейера, шаг 1а; пороги черновые — `rules/views-gate.json` → `klass_foto`).

  • `gotovo`   — у кадра родная альфа и она ЧИСТАЯ: не касается рамки оригинала (полоса по краю прозрачна), не прямоугольник, один крупный кусок, без тени на полу → берём как есть;
                 тень (полупрозрачное тёмное внизу предмета) — тоже на вырезку сетью;
  • `studiya`  — предмет на однотонном фоне (≥ 0,95 полосы шириной 3 % близки к её медиане, ΔE < 6) → наша вырезка сетью (цепочка c2); после неё 2+ крупных куска → `interyer`;
  • `interyer` — фон не однотонный, 2+ куска или касание рамки → главным не идёт: только дополнительным ракурсом или «найти другие фото».
ПРИ СОМНЕНИИ — СТРОЖЕ, никогда «как есть»: нет оригинала (касание не проверить) → не `gotovo`; полоса между 0,8 и 0,95 → `interyer`.
Только PIL (без numpy): функцию зовут и вход конвейера, и общий шаг `put`.
"""
from __future__ import annotations

ALFA = 96
UMOLCHANIYA = {'polosa': 0.03, 'odnoton_de': 6.0, 'studiya_ot': 0.95, 'interyer_do': 0.8, 'kasanie_max': 0.005, 'pryamougolnik_ot': 0.995, 'kusok_ot': 0.03, 'ten_max': 0.15}


def pravila(r: dict | None = None) -> dict:
    return {**UMOLCHANIYA, **((r or {}).get('klass_foto') or {})}


def _alfa(im):
    """Альфа кадра или None, если прозрачности у него нет вовсе."""
    if im.mode not in ('RGBA', 'LA', 'PA') and not (im.mode == 'P' and 'transparency' in im.info):
        return None
    a = im.convert('RGBA').getchannel('A')
    return a if a.getextrema()[0] < ALFA else None


def kasanie(a, shirina: float = 0.01) -> float:
    """Доля непрозрачного в узкой полосе по краю холста: предмет, упёршийся в рамку, обрезан."""
    w, h = a.size
    t = max(2, round(min(w, h) * shirina))
    polosy = [a.crop((0, 0, w, t)), a.crop((0, h - t, w, h)), a.crop((0, t, t, h - t)), a.crop((w - t, t, w, h - t))]
    gist = [p.histogram() for p in polosy]
    return sum(sum(g[ALFA:]) for g in gist) / max(1, sum(sum(g) for g in gist))


def zapolnenie(a) -> float:
    """Доля непрозрачного в своей рамке: ≈1,0 — это прямоугольный снимок с фоном, а не вырезанный предмет."""
    bb = a.point([255 if v >= ALFA else 0 for v in range(256)]).getbbox()
    if not bb:
        return 0.0
    c = a.crop(bb)
    return sum(c.histogram()[ALFA:]) / (c.width * c.height)


def ten(kadr) -> float:
    """Доля полупрозрачного тёмного в нижней части предмета (нижние 30 % его рамки и чуть под ней) — тень, впечатанная в родную альфу."""
    from PIL import Image, ImageChops
    im = kadr.convert('RGBA')
    im.thumbnail((400, 400))
    a, yarkost = im.getchannel('A'), im.convert('RGB').convert('L')
    bb = a.point([255 if v >= 200 else 0 for v in range(256)]).getbbox()
    if not bb:
        return 0.0
    niz = (bb[0], bb[1] + int((bb[3] - bb[1]) * 0.7), bb[2], min(im.height, bb[3] + int((bb[3] - bb[1]) * 0.1)))
    tochki = ImageChops.multiply(a.point([255 if 16 <= v < 200 else 0 for v in range(256)]), yarkost.point([255 if v < 100 else 0 for v in range(256)])).crop(niz)
    return tochki.histogram()[255] / max(1, (niz[2] - niz[0]) * (niz[3] - niz[1]))


def kuskov(a, ot: float) -> int:
    """Число крупных связных кусков: плотная (альфа ≥ `ALFA`) площадь куска ≥ `ot` всей плотной. Связность считаем на уменьшенной маске по низкому порогу,
    чтобы тонкая ножка не рвала связь; полупрозрачное пятно без плотных точек (тень на полу, альфа ≈50) — не предмет (кресло 2295103692483064794, 14.12)."""
    from PIL import Image
    k = 256 / max(a.size)
    m = a.resize((max(1, round(a.width * k)), max(1, round(a.height * k))), Image.BOX) if k < 1 else a
    w, h = m.size
    dannye = m.tobytes()
    px = bytearray(1 if v >= ALFA // 2 else 0 for v in dannye)
    plotnye = []                                                  # плотных точек в каждом связном куске
    for start in range(w * h):
        if not px[start]:
            continue
        px[start] = 0
        stek, n = [start], 0
        while stek:
            i = stek.pop()
            n += dannye[i] >= ALFA
            x, y = i % w, i // w
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)):
                xx, yy = x + dx, y + dy
                if 0 <= xx < w and 0 <= yy < h and px[yy * w + xx]:
                    px[yy * w + xx] = 0
                    stek.append(yy * w + xx)
        plotnye.append(n)
    vsego = max(1, sum(plotnye))
    return sum(1 for n in plotnye if n >= ot * vsego)


def _lab(rgb):
    def lin(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    def f(t):
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116

    r, g, b = (lin(c) for c in rgb)
    x = f((0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047)
    y = f(0.2126 * r + 0.7152 * g + 0.0722 * b)
    z = f((0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883)
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def odnoton(im, polosa: float, de: float) -> float:
    """Доля точек полосы по краю снимка, близких (ΔE < `de`) к медианному цвету этой полосы."""
    src = im.convert('RGB')
    src.thumbnail((400, 400))
    w, h = src.size
    tx, ty = max(2, round(w * polosa)), max(2, round(h * polosa))
    pix = src.load()
    lab = {}
    tochki = []
    for y in range(h):
        for x in range(w):
            if x < tx or x >= w - tx or y < ty or y >= h - ty:
                c = pix[x, y]
                if c not in lab:
                    lab[c] = _lab(c)
                tochki.append(lab[c])
    med = [sorted(t[i] for t in tochki)[len(tochki) // 2] for i in range(3)]
    return sum(1 for t in tochki if sum((t[i] - med[i]) ** 2 for i in range(3)) < de * de) / len(tochki)


def klass(kadr, original=None, r: dict | None = None) -> tuple[str, str, dict]:
    """(класс, причина, замеры). `kadr` — PIL-кадр входа; `original` — тот же снимок ДО обрезки по предмету (для касания рамки), None — проверить нечем."""
    p = pravila(r)
    a = _alfa(kadr)
    m = {}
    if a is not None:
        m['zapolnenie'] = round(zapolnenie(a), 4)
        if m['zapolnenie'] < p['pryamougolnik_ot']:                  # фон снят: это предмет на прозрачном
            a0 = _alfa(original) if original is not None else None
            m['kuskov'] = kuskov(a, p['kusok_ot'])
            m['kasanie'] = None if a0 is None else round(kasanie(a0), 4)
            if m['kuskov'] >= 2:
                return 'interyer', f'крупных кусков {m["kuskov"]}', m
            if m['kasanie'] is None:
                return 'studiya', 'касание рамки проверить нечем (нет оригинала) — «как есть» не берём', m
            if m['kasanie'] > p['kasanie_max']:
                return 'interyer', f'предмет касается рамки ({m["kasanie"]:.1%} полосы)', m
            m['ten'] = round(ten(kadr), 4)
            if m['ten'] > p['ten_max']:
                return 'studiya', f'в родной альфе тень на полу ({m["ten"]:.0%} низа) — режем сетью', m
            return 'gotovo', 'родная альфа чистая', m
        bb = a.point([255 if v >= ALFA else 0 for v in range(256)]).getbbox()
        kadr = kadr.crop(bb)                                         # прямоугольник: судим о самом снимке внутри рамки
    m['odnoton'] = round(odnoton(kadr, p['polosa'], p['odnoton_de']), 4)
    if m['odnoton'] >= p['studiya_ot']:
        return 'studiya', f'фон однотонный ({m["odnoton"]:.0%} полосы)', m
    sm = '' if m['odnoton'] <= p['interyer_do'] else ' — сомнение, берём строже'
    return 'interyer', f'фон не однотонный ({m["odnoton"]:.0%} полосы){sm}', m


def posle_vyrezki(shape, r: dict | None = None) -> tuple[str, str]:
    """Что вышло из вырезки сетью: 2+ крупных куска — в кадре не только товар."""
    p = pravila(r)
    a = shape.convert('RGBA').getchannel('A')
    n = kuskov(a, p['kusok_ot'])
    return ('interyer', f'после вырезки крупных кусков {n}') if n >= 2 else ('studiya', '')


def kak_est_mozhno(shape, r: dict | None = None) -> str:
    """Последняя линия на шаге put для входа «как есть» (родная альфа): '' — чисто; иначе причина."""
    p = pravila(r)
    a = _alfa(shape)
    if a is None:
        return 'нет прозрачного фона'
    if zapolnenie(a) >= p['pryamougolnik_ot']:
        return 'прямоугольник: фон не снят'
    n = kuskov(a, p['kusok_ot'])
    return f'крупных кусков {n}' if n >= 2 else ''
