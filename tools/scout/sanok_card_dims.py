#!/usr/bin/env python3
"""Размеры сантехники Санок с карточки магазина (T-20261210-p-sanok; продолжение T-20261209-05). Без БД и сети: текст
страницы → оси w/d/h в см. Скрейпер, который качает страницы и пишет в каталог, лежит в папке задачи и берёт правила отсюда.

ОСИ (см): w — вдоль стены (у ванны — длина), d — от стены, h — высота (как в `bath_dims`).

ЧТО ПИШЕТ КАРТОЧКА. «Размеры (ДхШхВ)» (пустое звено бывает: «х |66.0см|х |83.0см»), поля «Размер (ширина), см»,
«Размер (глубина), см», «Высота:», «Высота с ножками/опорой». Порядок «Д» и «Ш» подписью верить нельзя: у части карточек
(Villeroy&Boch, Vitra, Jacob Delafon) первой стоит ширина, у раковин при пустой «Д» в «Ш» лежит длина. Поэтому порядок решает
физика и поля карточки, а не подпись:
  • унитаз — глубина (от стены) всегда больше ширины: w = меньшее из Д, Ш; d = большее; h = В. Если одно из двух чисел пусто —
    какая это ось, неизвестно: w, d не даём (слепая сверка 10.12 на товарах с размерами из описания: 101 из 104 значений в 6 %,
    три расхождения — другой вариант товара, не порядок осей);
  • раковина — пару Д/Ш ставим по полям «Размер (ширина)» и «Размер (глубина)» (лучшая перестановка, обе в пределах 15 %,
    иначе отказ); одного поля нет — по тому, что есть; полей нет — Д → w, Ш → d; одно из чисел пусто — только поля карточки;
    h = В (86 из 86 значений в 6 %);
  • ванна — «В» из ДхШхВ это глубина чаши, не высота: h только из «Высота с ножками/опорой» (середина диапазона у регулируемых);
  • полотенцесушитель — w и h из полей «Размер (ширина)» и «Высота»; d — первое число ДхШхВ, если оно есть.
Ничего не придумываем: нет числа — нет оси.
"""
from __future__ import annotations

import html
import re

TOL = 0.15                                   # карточка против уже стоящего / поля против пары ДхШхВ
R_TOILET, R_BATH, R_SINK, R_TOWEL = 'унитаз', 'ванна', 'раковина', 'полотенцесушитель'

_NUM = r'(\d{1,4}(?:[.,]\d{1,2})?)'


def text_of(t: str) -> str:
    t = re.sub(r'<script.*?</script>|<style.*?</style>', '', t, flags=re.S)
    s = re.sub(r'<[^>]+>', '|', t)
    s = html.unescape(re.sub(r'\s+', ' ', s))
    return re.sub(r'(\|\s*)+', '|', s)


def _f(v):
    return float(v.replace(',', '.')) if v else None


def parse_card(page: str) -> dict:
    """→ {'dhv': (Д,Ш,В) см или None-ы, 'len','wid','depf','hgt','dep','hsup'} — только то, что прямо написано."""
    s = text_of(page)
    out = {}
    m = re.search(r'Размеры \(ДхШхВ\):\|?(.{0,120}?)(?:\|Выбор размера|\|Размер|$)', s)
    if m:
        parts = re.split(r'\|?\s*х\s*\|?', m.group(1))
        vals = []
        for p in parts[:3]:
            mm = re.search(_NUM + r'\s*(см|мм)', p)
            v = _f(mm.group(1)) if mm else None
            if v is not None and mm.group(2) == 'мм':
                v /= 10
            vals.append(v)
        while len(vals) < 3:
            vals.append(None)
        out['dhv'] = tuple(vals)
    # «Высота с ножками (h) - 528-543 мм» / «Высота с опорой, см - 60»: полная высота ванны
    mm = re.search(r'Высота с (?:ножками|опорой|ножек)([^0-9|]{0,25})(\d{2,4}(?:[.,]\d)?)(?:\s*[-–—]\s*(\d{2,4}(?:[.,]\d)?))?\s*(мм|см)?', s)
    if mm:
        lo, hi = _f(mm.group(2)), _f(mm.group(3)) if mm.group(3) else None
        unit = mm.group(4) or ('см' if 'см' in mm.group(1) else 'мм' if 'мм' in mm.group(1) else '')
        v = lo if hi is None else round((lo + hi) / 2, 1)
        if unit == 'мм' or (not unit and v > 250):
            v = round(v / 10, 1)
        out['hsup'] = v
    for key, rx in (('len', r'Размер \(длина\), см:\|' + _NUM), ('wid', r'Размер \(ширина\), см:\|' + _NUM),
                    ('depf', r'Размер \(глубина\), см:\|' + _NUM),
                    ('hgt', r'(?<![А-Яа-я])Высота:\|' + _NUM), ('dep', r'(?<![А-Яа-я])Глубина:\|' + _NUM)):
        mm = re.search(rx, s)
        if mm:
            out[key] = _f(mm.group(1))
    return out


def _far(a: float, b: float) -> bool:
    return abs(a - b) / b > TOL


def derive(role: str, c: dict) -> tuple[dict, str]:
    """Разобранная карточка → ({'w','d','h'} (значения могут быть None), причина отказа или '')."""
    a, b, h = c.get('dhv') or (None, None, None)
    if role == R_BATH:
        return {'w': a, 'd': b, 'h': c.get('hsup')}, ''
    if role == R_TOWEL:
        return {'w': c.get('wid'), 'h': c.get('hgt'), 'd': a}, ''
    if role == R_TOILET:
        if a and b:
            return {'w': min(a, b), 'd': max(a, b), 'h': h}, ''
        return {'h': h}, ''
    if role != R_SINK:
        return {}, 'role_not_supported'
    wid, dep = c.get('wid'), c.get('depf')
    if not a or not b:
        return {'w': wid, 'd': dep, 'h': h}, ''
    if wid and dep:
        p1 = abs(a - wid) / wid + abs(b - dep) / dep
        p2 = abs(b - wid) / wid + abs(a - dep) / dep
        w, d = (a, b) if p1 <= p2 else (b, a)
        if _far(w, wid) or _far(d, dep):
            return {}, 'card_fields_vs_dhv'
    elif wid:
        w, d = (a, b) if abs(a - wid) <= abs(b - wid) else (b, a)
        if _far(w, wid):
            return {}, 'card_fields_vs_dhv'
    elif dep:
        d, w = (b, a) if abs(b - dep) <= abs(a - dep) else (a, b)
        if _far(d, dep):
            return {}, 'card_fields_vs_dhv'
    else:
        w, d = a, b
    return {'w': w, 'd': d, 'h': h}, ''
