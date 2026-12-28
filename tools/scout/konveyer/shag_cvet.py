#!/usr/bin/env python3
"""Шаг конвейера «ЦВЕТ ПО ЧАСТЯМ» (P0-6 плана `priemka-astra/konveyer-75-plan-itog.md`, ночь 11→12.12; р.5).

Что делает. На НЕСЖАТОМ файле формы (`glb_forma`) правит цвет только по частям способом Б (принятый Дикинс): материал = части с одной текстурой модели;
ОДИН общий сдвиг L*a*b* на материал — к цвету фото на самой освещённой вертикальной стороне; насыщенность ×≤1,5, тон ≤15° (за пределом цель обрезается,
а мерка честно не проходит). Потом МЕРКА ПО КАЖДОЙ ВИДИМОЙ ЧАСТИ: ΔL ≥ −5 и ΔE ≤ 5 против светлых мест той же части на фото (не медиана силуэта).
Плюс проверка «цвета, которого нет на фото» (`tools/scout/paint_color_check.py`: color_excess / color_missing — ловит полку 376658, которую пропускала медиана).
Часть без видимых точек или с ненадёжным сопоставлением — «не проверено», не «прошла»; вся покрытая площадь ниже порога — шаг «не проверено».

Статус шага — одно из четырёх (договор частей `konveyer/kontrakt.py`): proshla · ne_proshla (+причина) · ne_provereno · ne_primenyaetsya.
Исходный GLB формы не трогается: результат — новый файл `glb_cvet` (Б). Пороги — словарь DEFAULTS ниже (ID товаров в коде нет).

Свет. ПОДБОР сдвига — по «светлым местам части» кадра БЕЗ света (альбедо), как у `var_b.py` и `paint_color_check.py`. ВОРОТА шага — мерка владельца
(канва, решение 3): ΔL ≥ −5 и ΔE ≤ 5 против фото ПРИ СВЕТЕ ТУРА 0,9, по каждой видимой части. Кадры тура снимает тот же рисовальщик, что и лист
(`tools/assets/sides_sheet.py`, свет сайта из `data/flat3d/sides-sheet.json`), с той же камерой, что у кадра без света (точки совпадают). Не прошло —
ne_proshla «брак: цвет …», файл всё равно отдаётся дальше; кадр тура снять не удалось — ne_provereno («не проверено» не равно «прошла»).

Вход функции `vypolnit`: glb формы, фото `.rgba.png`, (необязательно) метки частей `chasti = {'mesh': <glb с метками>, 'faces': <faces.npy>, 'names': <names.json>}`,
необязательно `views=[(фото, yaw, el)]` (несколько фото) и `rx` (наклон). Без `chasti` весь предмет — одна часть («Lamp»-режим).
`tur(glb, [(фото, yaw, el)], rx, px) -> [rgb uint8 px×px×3]` — кадры при свете тура; по умолчанию `kadry_tura` (Chromium, нужен node с playwright).
Последним в списке идёт перёд постановки (yaw 0): часть, видимая спереди, меряется по нему — так покупатель открывает тур (свет тура привязан к модели).
Ракурс фото для настроек без `views` считается от переда (`rakurs_ot_pereda`), по цвету не разворачивается.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
for _p in (os.path.join(SCOUT, 'salad', 'trellis'), SCOUT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

DEFAULTS = {
    'dl_min': -5.0,         # порог владельца: часть не темнее фото больше чем на 5 L*
    'de_max': 5.0,          # и ΔE76 ≤ 5
    'sat_max': 1.5,         # множитель насыщенности (хроматичность цели / хроматичность модели) ≤ 1,5
    'hue_max_deg': 15.0,    # сдвиг тона ≤ 15°
    'chroma_min': 8.0,      # у почти серого тон не определён — ограничение тона и множителя не применяется
    'dl_max': 16.0,         # сдвиг светлоты материала вниз не больше (как у color_fidelity)
    'dl_max_vverh': 40.0,   # вверх — до 40, как `sdvig_l_rovnaya` пути по главному цвету: генератор красит серое почти чёрным, нужно 20–36 (13.12, 15.12)
    'ab_max': 30.0,         # и сдвиг a*, b*
    'sosed_de': 14.0,       # Р4: часть без видимых точек берёт сдвиг материала, чья текстура не дальше этого ΔE (удвоенный порог слияния mat_de — сдвиг относительный)
    'tur_prohody': 2,      # Р3: сколько раз после первой мерки при свете тура добавлять светлоту (каждый проход — кадры тура, Chromium)
    'tur_dopusk': 2.0,      # темнее фото при свете тура не больше этого L — не трогаем
    'tur_koef': 1.0,        # доля недостачи, добавляемая за проход
    'tur_sverhu': 3.0,      # предел сверху: при свете тура часть не светлее фото больше чем на столько L
    'tur_max_dobavka': 20.0,  # за один проход не больше этого L (свет тура так не темнит; больше — признак чужой ошибки, пересвет)
    'tur_min_dobavka': 0.5, # меньше этого — не стоит прохода
    'svet_otnyal': 8.0,     # счётчик пачки: свет тура отнял у части больше этого L (ΔL без света − ΔL при свете) — красный флаг
    'razdel_dl': 8.0,     # Р2: части одного материала, светлые места которых на фото различаются больше этого L, красятся своими сдвигами
    'cel_razhod': 15.0,    # Р1: цель по частям и цель по стороне расходятся больше этого L — «цель неустойчива», шаг не красит (ne_provereno)
    'min_px': 120,          # меньше точек части в кадре — «не проверено»
    'tonkaya_vyzhivanie': 0.3,  # у части после срезки края силуэтом фото∩модели уцелело меньше этой доли пикселей — «тонкая» (ножки, каркас)
    'own_area': 0.005,      # часть меньше этой доли атласа в материал не берём (кроме ножек/мелочи ниже)
    'own_area_small': 0.0015,  # ножки, ручки, планки — свои зоны, порог ниже
    'mat_de': 7.0,          # части ближе этого ΔE по средней текстуре — один материал
    'cover_min': 0.85,      # «прошла» только если измерено ≥ этой доли площади частей (≥ 1 % атласа)
    'part_min_share': 0.01,
    'edge_px': 4,
    'yaw_predel': 60.0,     # фото повёрнуто от переда постановки дальше — цвет не меряем ('не проверено')
    'yaw_iou': 0.08,        # на столько силуэт спереди может быть хуже силуэта со спины, прежде чем считать, что фото снято сзади
    'a2_dopusk': 2.0,       # A2: после покраски часть не дальше от фото, чем была, больше чем на столько (ΔE; у белого и чёрного — L)
    'a2_belyj_l': 85.0,     # A2: «белое» — светлота фото не ниже
    'a2_chernyj_l': 20.0,   # A2: «чёрное» — светлота фото не выше
    'blik_dl': 25.0,       # A3: на тёмной части точки светлее её медианы больше чем на столько L — блик/фон, в «светлые места» не берём
    'blik_max_l': 60.0,     # A3: «тёмная» — медиана L части ниже этого
    'blik_dolya': 0.4,      # A3: выбросить можно не больше этой доли точек
    'win': (60, 90),       # «светлые места» части на фото и в модели: перцентили L*
    'side_vertical': (0, 1, 4, 5),   # стороны нормали: ±x, ±z (ось y — вертикаль: верх и низ не берём целью)
    'iznanka_max': 0.15,    # изнанка (низ столешницы) занимает в кадре больше — камера ниже фото, берём ракурс повыше (kamera_sverhu; 122989: 0,28 при 0°, 0,07 при 8°)
    'iznanka_iou': 0.1,     # и силуэт повыше хуже подобранного не более чем на столько (122989: 0,87 → 0,81)
    # «на фото один главный цвет» — тогда цвет без частей правится способом к2 (ключ dop `cvet_odin_cvet_bez_chastej`, владелец 13.12 TG 2598)
    'odin_otn': 0.09,       # свой цвет: a*/(L+16), b*/(L+16) не дальше этого от главного (тень той же краски это отношение почти не меняет)
    'odin_dl': 32.0,        # и светлота не дальше этой (белое и чёрное различаются только ею)
    'odin_dolya': 0.45,     # главный цвет — не меньше этой доли силуэта (как dolya_min способа к2: тени и рисунок ткани долю занижают)
    'odin_chuzhoe': 0.18,   # и крупных пятен другого цвета не больше этой доли (калибровка на 29 фото 13.12: один цвет ≤ 0,12, два цвета ≥ 0,24)
    'odin_tolshchina': 20,  # крупное пятно — шире 2·(корень из площади силуэта / это число): тонкие ножки и рамка не в счёт
}
# Светлая ткань (директор 15.12, otvet-68 §5): свет тура и тень ворса букле темнят светлую обивку, ложный «брак» запускал платную переделку — такой товар решает глаз.
DEFAULTS.update({
    'tkan_roli': ('диван', 'кресло', 'кровать', 'пуф', 'банкетка', 'кушетка'),
    'tkan_L': 70.0,         # «светлая»: светлые места части на фото не темнее этого L*
    'tkan_dl_pol': -15.0,   # темнее этого — уже не свет и не ворс, остаётся брак (почерневший диван глазу не отдаём)
})

LEG = ('leg', 'foot', 'feet', 'rod', 'caster', 'glide', 'runner', 'stand')
SMALL = ('handle', 'knob', 'button', 'piping', 'trim', 'pull', 'strip', 'bar')

NZ_POROG = 0.005          # тот же порог, что `nalezanie.POROG` (сам модуль импортируется ниже)
PROSHLA, NE_PROSHLA, NE_PROVERENO, NE_PRIMENYAETSYA = 'proshla', 'ne_proshla', 'ne_provereno', 'ne_primenyaetsya'


# ───────────────────────────── чистые функции (тесты без геометрии) ─────────────────────────────
def kind(nm: str) -> str:
    return re.sub(r'[^a-z ]', '', str(nm).lower()).strip()


def is_small(nm: str) -> bool:
    k = kind(nm)
    return any(w in k for w in LEG) or any(w in k for w in SMALL)


def gruppy_materialov(mean_lab, share, names, P: dict | None = None) -> dict:
    """Части → материалы. Материал = части с одной текстурой (ΔE средних Lab < mat_de), кроме ножек/мелочи: те — каждая своя зона (план: «мелкие детали — отдельные зоны»).
    Часть меньше своего порога доли — без сдвига (причина в отчёте). → {'группы': [[p…]], 'без_сдвига': {p: причина}}."""
    P = {**DEFAULTS, **(P or {})}
    n = len(mean_lab)
    base = [p for p in range(n) if share[p] >= P['own_area'] and not is_small(names[p])]
    par = {p: p for p in base}

    def root(q):
        while par[q] != q:
            q = par[q]
        return q
    for i, p in enumerate(base):
        for q in base[i + 1:]:
            if float(np.sqrt(((np.asarray(mean_lab[p]) - np.asarray(mean_lab[q])) ** 2).sum())) < P['mat_de']:
                par[root(q)] = root(p)
    groups: dict[int, list[int]] = {}
    for p in base:
        groups.setdefault(root(p), []).append(p)
    out = list(groups.values())
    skip = {}
    for p in range(n):
        if p in par:
            continue
        if is_small(names[p]) and share[p] >= P['own_area_small']:
            out.append([p])
        else:
            skip[p] = 'мала доля' if share[p] < (P['own_area_small'] if is_small(names[p]) else P['own_area']) else 'не взята'
    return {'группы': out, 'без_сдвига': skip}


def ogranichit_sdvig(target, model, P: dict | None = None) -> tuple[np.ndarray, list]:
    """Сдвиг материала model→target Lab: ΔL в ±dl_max, a*b* в ±ab_max; насыщенность цели ≤ sat_max × насыщенность модели, тон ≤ hue_max_deg (если модель хроматична).
    → (сдвиг [dL, da, db], флаги: что обрезано). Обрезанное = цель за пределом правила — мерка потом честно покажет, достаточно ли."""
    P = {**DEFAULTS, **(P or {})}
    t, m = np.asarray(target, float), np.asarray(model, float)
    d = t - m
    flags = []
    dl = float(np.clip(d[0], -P['dl_max'], max(P['dl_max'], P['dl_max_vverh'])))
    if abs(dl - d[0]) > 1e-6:
        flags.append('светлота')
    ab = np.clip(d[1:], -P['ab_max'], P['ab_max'])
    if np.abs(ab - d[1:]).max() > 1e-6:
        flags.append('a*b*')
    tab = m[1:] + ab
    cm, ct = float(np.hypot(*m[1:])), float(np.hypot(*tab))
    if cm > P['chroma_min']:
        if ct > cm * P['sat_max'] + 1e-6:
            tab = tab * (cm * P['sat_max'] / ct)
            flags.append('насыщенность ×%.1f' % P['sat_max'])
            ct = float(np.hypot(*tab))
        if ct > 1e-6:
            hm, ht = np.degrees(np.arctan2(m[2], m[1])), np.degrees(np.arctan2(tab[1], tab[0]))
            dh = (ht - hm + 180.0) % 360.0 - 180.0
            if abs(dh) > P['hue_max_deg'] + 1e-6:
                hh = np.radians(hm + np.sign(dh) * P['hue_max_deg'])
                tab = np.array([np.cos(hh), np.sin(hh)]) * ct
                flags.append('тон %d°' % int(P['hue_max_deg']))
    return np.array([dl, tab[0] - m[1], tab[1] - m[2]]), flags


def razdelit_po_foto(ps, foto_l: dict, share: dict, P: dict | None = None) -> list:
    """Р2: части одного материала (одна текстура модели), чьи светлые места на фото различаются больше `razdel_dl`, красятся каждая своим сдвигом, а не одним на всех
    (стол 979270: задняя панель на фото на 21 L темнее остальных — общий сдвиг делал её светлее фото; стеллаж 376658: полки светлее рамы на 14–17 L).
    foto_l — {часть: L* светлых мест на фото} только по измеренным; невидимая часть остаётся с самой крупной по площади кластером. → список групп (по возрастанию L)."""
    P = {**DEFAULTS, **(P or {})}
    izm = sorted((p for p in ps if p in foto_l), key=lambda p: foto_l[p])
    if len(izm) < 2:
        return [list(ps)]
    kl: list = []
    for p in izm:
        if kl and foto_l[p] - foto_l[kl[-1][0]] <= P['razdel_dl']:
            kl[-1].append(p)
        else:
            kl.append([p])
    if len(kl) == 1:
        return [list(ps)]
    skrytye = [p for p in ps if p not in foto_l]
    if skrytye:
        max(kl, key=lambda c: sum(share[p] for p in c)).extend(skrytye)
    return [[p for p in ps if p in c] for c in kl]


def cel_iz_chastej(rows) -> tuple[np.ndarray, np.ndarray]:
    """Р1: цель и цвет модели материала — по светлым местам САМИХ частей в том же кадре, что и мерка (а не по самой светлой стороне, где цель и мерка расходились:
    шкаф: цель 60,9 при светлых местах части на фото 31,9). rows — [(фото_Lab, модель_Lab, точек)] по измеренным частям материала → (цель, модель): среднее с весом «точек»."""
    w = np.array([max(float(r[2]), 1.0) for r in rows])
    return (np.average(np.array([r[0] for r in rows], float), axis=0, weights=w), np.average(np.array([r[1] for r in rows], float), axis=0, weights=w))


def cel_ustojchiva(cel_chasti, cel_storony, P: dict | None = None) -> tuple[bool, float]:
    """Р1: цель по частям и цель по стороне — один и тот же цвет? Расхождение по светлоте больше `cel_razhod` — цель неустойчива: шаг не красит, пишет ne_provereno. → (устойчива, расхождение L)."""
    P = {**DEFAULTS, **(P or {})}
    d = abs(float(cel_chasti[0]) - float(cel_storony[0]))
    return d <= P['cel_razhod'], d


def popravka_tura(gruppy: list, tur_rep: dict, dop_l: dict, P: dict | None = None) -> dict:
    """Р3: второй проход по свету тура. Подбор сдвига идёт по кадру БЕЗ света, а ворота и покупатель видят модель при свете тура, который отнимает у серого и тёмного 5–16 L.
    По каждому материалу: взвешенная (по точкам) ΔL его частей при свете тура темнее фото больше `tur_dopusk` — добавляем светлоты на ту же величину, но так, чтобы самая светлая часть
    при свете не стала светлее фото больше чем на `tur_sverhu` (предел сверху — цвет фото) и общий сдвиг вверх не вышел за `dl_max_vverh`.
    gruppy — [(части, сдвиг L)] по материалам; dop_l — уже добавленное {номер: L}. → {номер материала: добавка L}."""
    P = {**DEFAULTS, **(P or {})}
    out = {}
    for i, (ps, dl0) in enumerate(gruppy):
        rows = [tur_rep[p] for p in ps if p in tur_rep and tur_rep[p].get('статус') in ('ok', 'ne_ok')]
        if not rows:
            continue
        w = [max(float(r.get('точек') or 1), 1.0) for r in rows]
        dl = float(np.average([r['ΔL'] for r in rows], weights=w))
        if dl >= -P['tur_dopusk']:
            continue
        dobavka = min(-dl * P['tur_koef'], P['tur_sverhu'] - max(r['ΔL'] for r in rows), P['dl_max_vverh'] - (dl0 + dop_l.get(i, 0.0)), P['tur_max_dobavka'])
        if dobavka >= P['tur_min_dobavka']:
            out[i] = float(dobavka)
    return out


def sosed_po_teksture(mean_lab_chasti, gruppy_lab: list, P: dict | None = None) -> tuple[int | None, float]:
    """Р4: часть без видимых точек (мала доля, ножка, скрытая сторона) берёт сдвиг ближайшего по текстуре материала, а не остаётся цветом генератора (подушки, ножки у шкафа 576403).
    gruppy_lab — средний Lab текстуры материалов, которым посчитан сдвиг. → (номер материала, ΔE текстур) или (None, ΔE ближайшего), если ближайший дальше `sosed_de`."""
    P = {**DEFAULTS, **(P or {})}
    if not gruppy_lab:
        return None, float('inf')
    d = [float(np.sqrt(((np.asarray(mean_lab_chasti, float) - np.asarray(g, float)) ** 2).sum())) for g in gruppy_lab]
    i = int(np.argmin(d))
    return (i if d[i] <= P['sosed_de'] else None), d[i]


def zashchita_posle(pre: dict, posle: dict, P: dict | None = None) -> dict:
    """A2: после покраски часть не должна быть дальше от фото, чем была до неё. Меряем по светлым местам (`фото_Lab`, `модель_Lab` строки мерки): обычная часть — ΔE76,
    белая (L фото ≥ `a2_belyj_l`) и чёрная (≤ `a2_chernyj_l`) — отдельно, по одной светлоте |ΔL|: у них цветность на фото шум, ΔE её раздувает, а портит их именно светлота
    (белое темнеет от общего сдвига материала, чёрное светлеет). Допуск `a2_dopusk`. → {часть: причина} для частей, ушедших от фото дальше."""
    P = {**DEFAULTS, **(P or {})}
    out = {}
    for p, a in pre.items():
        b = posle.get(p)
        if not b or a.get('фото_Lab') is None or b.get('фото_Lab') is None or a.get('модель_Lab') is None or b.get('модель_Lab') is None:
            continue
        f = np.asarray(a['фото_Lab'], float)
        da, db = np.asarray(a['модель_Lab'], float) - f, np.asarray(b['модель_Lab'], float) - f
        if f[0] >= P['a2_belyj_l']:
            kind, ra, rb = 'белое', abs(da[0]), abs(db[0])
        elif f[0] <= P['a2_chernyj_l']:
            kind, ra, rb = 'чёрное', abs(da[0]), abs(db[0])
        else:
            kind, ra, rb = 'цвет', float(np.sqrt((da ** 2).sum())), float(np.sqrt((db ** 2).sum()))
        if rb > ra + P['a2_dopusk']:
            out[p] = f'{kind}: от фото было {ra:.1f}, стало {rb:.1f} (допуск {P["a2_dopusk"]:g})'
    return out


def shtraf_tura(rep: dict | None, P: dict | None = None) -> float:
    """Насколько мерка при свете тура далека от ворот (0 — все части в мерке). Часть «не измерена» — большой штраф (пересвет вывел её из кадра мерки). Нужен второму проходу Р3: проход,
    который ухудшил мерку, откатывается."""
    P = {**DEFAULTS, **(P or {})}
    if rep is None:
        return 1e9
    s = 0.0
    for r in rep.values():
        if r.get('статус') == 'ne_provereno':
            s += 100.0 * float(r.get('доля') or 0.0) + 1.0
        elif r.get('ΔL') is not None:
            s += max(0.0, P['dl_min'] - r['ΔL']) + max(0.0, r['ΔE'] - P['de_max'])
    return s


def tonkaya_ne_sovmeshchena(v: dict, part: int, R: dict, P: dict) -> bool:
    """Кадр, где силуэт фото и модели не совпал (IoU < iou_min), а часть тонкая (ножки, каркас): пиксели фото под ней — чужая обивка, мерка ложная.
    Тонкая — после срезки края общим силуэтом уцелело меньше `tonkaya_vyzhivanie` её пикселей (Элиза-1: основание 0,14, прочие части ≥ 0,73)."""
    if v.get('iou', 1.0) >= R['iou_min']:
        return False
    import color_fidelity as CF
    chast = (v['ids'] == part)
    syroe = int((chast & v['msk']).sum())
    ostalos = int((CF.erode(v['msk'] & v['pm'], R['edge_px']) & chast).sum())
    return ostalos < P['tonkaya_vyzhivanie'] * max(1, syroe)


def merka_chasti(photo_lab, model_lab, P: dict | None = None) -> dict:
    """Одна видимая часть: ΔL (модель − фото; отрицательное — темнее) и ΔE76; «ok» при ΔL ≥ dl_min и ΔE ≤ de_max.
    Справочно (Z167-n6, совет Astra): Δab = √(Δa²+Δb²) — расхождение ЦВЕТНОСТИ без яркости; на «ok» не влияет. Решение по Δab — отдельная мерка `merka_cveta_chastej.py`
    (медианы без бликов/теней, устойчивость по половинам, тонкие части по оси): серые ножки вместо зелёных проходят ΔE 1,2, но Δab ≈ 8 (788573)."""
    P = {**DEFAULTS, **(P or {})}
    d = np.asarray(model_lab, float) - np.asarray(photo_lab, float)
    dl, de = float(d[0]), float(np.sqrt((d ** 2).sum()))
    dab = float(np.hypot(d[1], d[2]))
    return {'ΔL': round(dl, 1), 'ΔE': round(de, 1), 'Δab': round(dab, 1), 'ok': bool(dl >= P['dl_min'] and de <= P['de_max'])}


from tools.scout.konveyer import nalezanie as NZ  # noqa: E402

PCC_IZMERENO = ('брак', 'проходит', 'проверено частично')      # ответы paint_color_check, означающие «проверка состоялась»


def _svetlaya_tkan(p: dict, P: dict) -> bool:
    """Часть не прошла мерку только тем, что светлая ткань вышла темнее фото: тон тот же (расхождение без светлоты ≤ de_max), темнота не глубже пола."""
    imya, foto = str(p.get('имя') or '').lower(), p.get('фото_Lab')
    if not foto or foto[0] < P['tkan_L'] or any(w in imya for w in LEG + SMALL):
        return False
    dl, de = float(p['ΔL']), float(p['ΔE'])
    return P['tkan_dl_pol'] <= dl < 0 and max(de * de - dl * dl, 0.0) ** 0.5 <= P['de_max']


def reshaet_glaz(chasti: list, rol: str, chisla: dict, P: dict | None = None) -> str:
    """«Решает глаз» вместо брака для светлой мягкой мебели: все не прошедшие части — светлая ткань чуть темнее фото; «краска налезла» на такой обивке —
    тень ворса, не другой материал. «Цвета нет на фото» (paint_color_check) остаётся браком. → чем объяснить глазу; пусто — решение не меняется."""
    P = {**DEFAULTS, **(P or {})}
    pcc = chisla.get('paint_color_check')
    if str(rol or '').strip().lower() not in P['tkan_roli'] or (pcc.get('итог') if isinstance(pcc, dict) else pcc) == 'брак':
        return ''
    izm = [p for p in chasti if p.get('статус') in ('ok', 'ne_ok')]
    plohie = [p for p in izm if p['статус'] == 'ne_ok']
    if not izm or not all(_svetlaya_tkan(p, P) for p in plohie):
        return ''
    glavnaya = max(izm, key=lambda p: p.get('доля', 0))
    if not plohie and not ((glavnaya.get('фото_Lab') or [0])[0] >= P['tkan_L'] and chisla.get('nalezanie', 0) > NZ_POROG):
        return ''
    return 'глазом: светлая ткань (%s)' % (', '.join('%s ΔL %s' % (p.get('имя'), p['ΔL']) for p in plohie[:4]) or '«краска налезла» на ворсе')


def itog_shaga(chasti: dict, share: dict, pcc: dict | None = None, P: dict | None = None) -> tuple[str, str, dict]:
    """Свёртка. chasti {p: {'статус': 'ok'|'ne_ok'|'ne_provereno', 'имя', …}}; share {p: доля атласа}; pcc — отчёт paint_color_check или None.
    → (статус шага, причина, числа). ne_proshla: любая видимая часть не в мерке ИЛИ чужой/пропавший цвет (paint_color_check «брак»). proshla — только при покрытии ≥ cover_min.
    Иначе (нет измеренных частей/мало покрытия) — ne_provereno: «не проверено» не равно «прошла»."""
    P = {**DEFAULTS, **(P or {})}
    big = [p for p in chasti if share.get(p, 0) >= P['part_min_share']]
    tot = sum(share[p] for p in big) or 1.0
    meas = [p for p in big if chasti[p]['статус'] in ('ok', 'ne_ok')]
    cover = sum(share[p] for p in meas) / tot
    bad = [p for p in chasti if chasti[p]['статус'] == 'ne_ok']
    nums = {'покрытие': round(cover, 3), 'измерено_частей': len(meas), 'не_ok_частей': len(bad), 'без_проверки_частей': sum(1 for p in big if chasti[p]['статус'] == 'ne_provereno')}
    why = []
    if bad:
        why.append('часть вне мерки: ' + ', '.join('%s (ΔL %s, ΔE %s)' % (chasti[p]['имя'], chasti[p].get('ΔL'), chasti[p].get('ΔE')) for p in bad[:4]))
    pit = (pcc or {}).get('итог')
    if pit == 'брак':
        why.append('paint_color_check: брак — ' + '; '.join(str(x.get('причина', x)) if isinstance(x, dict) else str(x) for x in ((pcc or {}).get('причины') or [])[:3]))
    nums['paint_color_check'] = pit
    if pit not in PCC_IZMERENO:
        nums['ne_izmereno'] = [f'цвет, которого нет на фото (paint_color_check): {(pcc or {}).get("ошибка") or pit or "не запускалась"}']
    if why:
        return NE_PROSHLA, ' | '.join(why), nums
    if cover < P['cover_min'] or not meas:
        return NE_PROVERENO, 'измерено %.0f %% площади частей (нужно ≥ %.0f %%)' % (cover * 100, P['cover_min'] * 100), nums
    return PROSHLA, '', nums


def itog_shaga_tura(tur: dict | None, oshibka: str, share: dict, pcc: dict | None = None, P: dict | None = None,
                    bez_sveta: dict | None = None) -> tuple[str, str, dict]:
    """Ворота шага: мерка по частям ПРИ СВЕТЕ ТУРА. Не прошло — ne_proshla «брак: цвет …». Кадра тура нет — статус по мерке без света (`bez_sveta`) с пометкой
    «цвет при свете тура не измерен: причина»: сбой съёмки — не брак и не повод терять модель (совет 315 P1). В числах — худшие ΔL и ΔE при свете тура."""
    status, why, nums = itog_shaga(tur if tur is not None else (bez_sveta or {}), share, pcc, P)
    pometka = ''
    if tur is None:
        pometka = f'цвет при свете тура не измерен: {oshibka or "нет кадра"}'
        nums.update({'свет_тура': 'не измерен', 'сбой_кадра_тура': oshibka, 'пометка': pometka})
        nums['ne_izmereno'] = [pometka, *nums.get('ne_izmereno', [])]
    else:
        izm = [c for c in tur.values() if c['статус'] in ('ok', 'ne_ok')]
        nums['свет_тура'] = 'измерен'
        if izm:
            nums['ΔL_тур_худшая'] = min(c['ΔL'] for c in izm)
            nums['ΔE_тур_худшая'] = max(c['ΔE'] for c in izm)
    if status == NE_PROSHLA:
        why = 'брак: цвет — ' + why
    return status, ' | '.join(x for x in (why, pometka) if x), nums


# ───────────────────────────── геометрия: перенос var_b_ch.py ─────────────────────────────
def _svetlye(rgb, R, win, blik_dl=None):
    """Светлые места: Lab медиана точек между перцентилями win по L*, без пересвета (copy `cfp_mat._light`).
    A3: `blik_dl` — на тёмной и тонкой части (медиана L < `blik_max_l`) точки светлее медианы больше чем на blik_dl — блик или фон, просочившийся через край маски; их
    выбрасываем, иначе «светлые места» тёмной части оказываются светлым фоном и мерка даёт ложный брак. Не больше `blik_dolya` точек (больше — это не блик, а цвет части)."""
    import color_fidelity as CF
    if len(rgb) < 30:
        return None
    ok = ~(rgb >= R['clip_max']).any(1)
    if ok.sum() < 30:
        return None
    lab = CF.rgb_to_lab(rgb[ok])
    if blik_dl is not None:
        med = float(np.median(lab[:, 0]))
        keep = lab[:, 0] <= med + blik_dl
        if med < DEFAULTS['blik_max_l'] and 0 < (~keep).sum() <= DEFAULTS['blik_dolya'] * len(lab) and keep.sum() >= 30:
            lab = lab[keep]
    lo, hi = np.percentile(lab[:, 0], win)
    s = (lab[:, 0] >= lo) & (lab[:, 0] <= hi)
    return np.median(lab[s], axis=0), int(ok.sum())


def _despeckle_labels(tm, fl, min_faces=30, min_share=0.0005):
    """Острова из нескольких граней чужой метки внутри другой → метка соседа (copy `cfp_mat.despeckle_labels`)."""
    from scipy import sparse
    import scipy.sparse.csgraph  # noqa: F401
    fl = np.asarray(fl).astype(int).copy()
    ad = np.asarray(tm.face_adjacency)
    if not len(ad):
        return fl
    lim = max(min_faces, min_share * len(fl))
    for _ in range(2):
        same = fl[ad[:, 0]] == fl[ad[:, 1]]
        g = sparse.coo_matrix((np.ones(int(same.sum())), (ad[same, 0], ad[same, 1])), shape=(len(fl), len(fl)))
        nc, cc = sparse.csgraph.connected_components(g, directed=False)
        small = np.bincount(cc, minlength=nc)[cc] < lim
        if not small.any():
            break
        votes: dict = {}
        for a, b in ad[~same]:
            for x, y in ((a, b), (b, a)):
                if small[x] and not small[y]:
                    votes.setdefault(int(cc[x]), {}).setdefault(int(fl[y]), 0)
                    votes[int(cc[x])][int(fl[y])] += 1
        ch = 0
        for c, v in votes.items():
            m = cc == c
            fl[m] = max(v, key=v.get)
            ch += int(m.sum())
        if not ch:
            break
    return fl


def atlas_chastei(lab_glb, faces, S, H, Wd, uvc):
    """Метки граней меша с метками → растр атласа S×S и метки граней полного меша по центрам UV (copy `cfp_mat._atlas`)."""
    import cv2
    import trimesh
    from scipy import ndimage
    import a1_tone as A
    import color_fidelity as CF
    tm = trimesh.load(lab_glb, force='mesh', process=False)
    fl = np.asarray(faces).astype(int)
    assert len(fl) == len(tm.faces), (len(fl), len(tm.faces))
    jl, bl = A.read_glb(lab_glb)
    _, _, uvc_l = CF.mesh_arrays(jl, bl)
    uvt = np.asarray(tm.visual.uv, float)[np.asarray(tm.faces)]
    flip = np.abs(np.stack([uvt[..., 0], 1 - uvt[..., 1]], -1).mean(1) - uvc_l).mean() < np.abs(uvt.mean(1) - uvc_l).mean()
    if flip:
        uvt = np.stack([uvt[..., 0], 1 - uvt[..., 1]], -1)
    fl = _despeckle_labels(tm, fl)
    uniq = sorted(set(fl.tolist()))
    assert len(uniq) < 255, 'частей ≥ 255'
    remap = {u: i for i, u in enumerate(uniq)}
    tris = np.round(uvt * np.array([S, S]) * 16).astype(np.int32)
    lab8 = np.full((S, S), 255, np.uint8)
    for kk in range(len(fl)):
        cv2.fillConvexPoly(lab8, tris[kk], int(remap[fl[kk]]), lineType=cv2.LINE_8, shift=4)
    miss = lab8 == 255
    if miss.any():
        _, (iy, ix) = ndimage.distance_transform_edt(miss, return_indices=True)
        lab8 = lab8[iy, ix]
    atlas = lab8.astype(np.int32)
    rr = np.clip((uvc[:, 1] * S).astype(int), 0, S - 1)
    cc = np.clip((uvc[:, 0] * S).astype(int), 0, S - 1)
    return atlas, atlas[rr, cc], uniq


def dolya_iznanki(V, F, yaw: float, el: float) -> float:
    """Доля силуэта, занятая горизонтальными гранями выше камеры, — изнанкой (низ столешницы, дно полки). Порядок обхода граней не важен."""
    import color_fidelity as CF
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    lo, hi = V.min(0), V.max(0)
    kamera_y = (lo[1] + hi[1]) / 2 + float(np.linalg.norm(hi - lo) / 2) / np.sin(np.radians(CF.FOV_DEG / 2)) * 0.98 * np.sin(np.radians(el))   # как в CF.project
    iznanka = (np.abs(n[:, 1]) > 0.7 * (np.linalg.norm(n, axis=1) + 1e-12)) & (V[F][:, :, 1].mean(1) > kamera_y)
    _img, idm, msk = CF.render_flat2(V, F, np.zeros((len(F), 3), np.uint8), iznanka.astype(np.int64), yaw, el, CF.VIEW_PX)
    return float(((idm == 2) & msk).sum() / max(int(msk.sum()), 1))


def kamera_sverhu(V, F, pmask, key: tuple, iou: float, R: dict, P: dict | None = None) -> tuple[tuple, dict]:
    """Силуэт не отличает вид сверху от вида снизу (круглая столешница: 0° и 8° почти одного контура), а в каталоге мебель не снимают из-под столешницы: освещённый верх
    на фото сравнивался с теневой изнанкой и перекрашивал её (стол 122989, 14.12: ΔL −42 вместо −3). Если в подобранном кадре изнанка занимает больше `iznanka_max`
    силуэта — берём лучший по силуэту ракурс повыше, где её не больше и силуэт хуже не более чем на `iznanka_iou`. → ((yaw, el), запись в журнал)."""
    import color_fidelity as CF
    P = {**DEFAULTS, **(P or {})}
    bylo = dolya_iznanki(V, F, *key)
    if bylo <= P['iznanka_max']:
        return key, {}
    vyshe = [(CF.fit_view(pmask, {(y, e): CF.silhouette(V, F, y, e, 192)}, R['view_px'])[1], (y, e)) for y in CF.YAWS for e in CF.ELS if e > key[1]]
    for v, k in sorted(vyshe, reverse=True):
        if v < iou - P['iznanka_iou']:
            break
        if dolya_iznanki(V, F, *k) <= P['iznanka_max']:
            return k, {'kamera_el_bylo': key[1], 'kamera_el': k[1], 'kamera_yaw': k[0], 'iznanka_bylo': round(bylo, 3)}
    return key, {'iznanka_bylo': round(bylo, 3), 'kamera': 'ракурса сверху с похожим силуэтом нет'}


def rakurs_ot_pereda(V, F, fa, prgb, pmask, yaw: float, el: float, P: dict | None = None) -> tuple[float, str, dict]:
    """Ракурс фото считается от переда постановки (+z после forma), а не по цвету (совет 324): прежний разворот по средней ΔE принимал ровную тыльную стенку комода за перёд,
    камера уезжала назад, в тень света тура, и одна и та же краска получала ΔE 19 вместо 6. Силуэт перёд и спину не различает, поэтому ракурс дальше 90° от переда —
    это тот же силуэт спереди; кроме случая, когда спереди силуэт заметно хуже. → (yaw в (−90, 90], причина отказа или , запись в журнал)."""
    import color_fidelity as CF
    P = {**DEFAULTS, **(P or {})}
    y = (float(yaw) + 180) % 360 - 180
    zap = {'yaw': round(y)}

    def iou(yw):
        _img, _idm, msk = CF.render_flat2(V, F, fa, np.zeros(len(F), np.int32), yw, el, CF.VIEW_PX)
        _pr, pm = CF.align_photo_to_view(prgb, pmask, msk)
        return float(CF.iou(pm, msk))

    if abs(y) > 90:
        y2 = y - 180 if y > 0 else y + 180
        i_bylo, i_pered = iou(y), iou(y2)
        zap.update(yaw_ot_pereda=round(y2), IoU=round(i_bylo, 2), IoU_ot_pereda=round(i_pered, 2))
        if i_pered < i_bylo - P['yaw_iou']:
            return y, f'ракурс фото не с перёда: силуэт подходит только со спины модели (IoU {i_bylo:.2f} против {i_pered:.2f} спереди)', zap
        y = y2
    if abs(y) > P['yaw_predel']:
        return y, f'ракурс фото не с перёда (поворот {y:.0f}°, предел {P["yaw_predel"]:g}°)', zap
    return y, '', zap


def _pcc_na_foto(glb_cvet, foto, chasti, sku='tovar', rol='', kamery=()):
    """Проверка «цвета, которого нет на фото» (paint_color_check): временная папка в раскладке `konv/` (ссылки на файлы шага). Сбой проверки = «не измерено», не «брак»."""
    try:
        import paint_color_check as PCC
        from PIL import Image
        with tempfile.TemporaryDirectory(prefix='shag-cvet-') as tmp:
            for d in ('glb', 'img', 'rec', 'in', f'parts/{sku}'):
                os.makedirs(os.path.join(tmp, d), exist_ok=True)
            os.symlink(os.path.abspath(glb_cvet), os.path.join(tmp, 'glb', sku + '.glb'))
            im = Image.open(foto).convert('RGBA')
            bg = Image.new('RGBA', im.size, (255, 255, 255, 255))
            bg.alpha_composite(im)
            bg.convert('RGB').save(os.path.join(tmp, 'img', sku + '-f.jpg'), quality=95)
            if im.getchannel('A').getextrema()[0] < 128:      # у вырезки есть прозрачность — предмет на фото по ней (просветы — не предмет)
                im.getchannel('A').save(os.path.join(tmp, 'img', sku + '-a.png'))
            if chasti:
                os.symlink(os.path.abspath(chasti['mesh']), os.path.join(tmp, 'in', sku + '.glb'))
                os.symlink(os.path.abspath(chasti['faces']), os.path.join(tmp, 'parts', sku, 'faces.npy'))
                os.symlink(os.path.abspath(chasti['names']), os.path.join(tmp, 'parts', sku, 'names.json'))
            with open(os.path.join(tmp, 'rec', sku + '.json'), 'w', encoding='utf-8') as f:      # камера фото и роль: что на фото не видно
                json.dump({'роль': rol, 'камеры': [[float(x) for x in k] for k in kamery]}, f, ensure_ascii=False)
            rep = PCC.check_sku(tmp, sku)
        return {k: rep.get(k) for k in ('итог', 'причины', 'измерено', 'покрытие', 'пропущено', 'чужой_цвет', 'нет_в_модели') if k in rep} or rep
    except Exception as e:  # noqa: BLE001
        return {'итог': 'не измерено', 'ошибка': f'{type(e).__name__}: {str(e)[:120]}'}


def _szhatie_glb(glb: str) -> str:
    """'' — вершины читаются напрямую; иначе имя расширения (meshopt/квантование), на котором читалка индексов падает IndexError."""
    import struct
    with open(glb, 'rb') as f:
        head = f.read(20)
        j = json.loads(f.read(struct.unpack('<I', head[12:16])[0]))
    ext = set(j.get('extensionsUsed') or []) & {'EXT_meshopt_compression', 'KHR_mesh_quantization', 'KHR_draco_mesh_compression'}
    return ', '.join(sorted(ext))


def _povorot_uzlov(glb: str) -> bool:
    """Есть узел с поворотом/сдвигом/масштабом: вершины в файле тогда не там, где их рисует тур, и кадр не совместить с картой частей."""
    import a1_tone as A
    j, _ = A.read_glb(glb)
    edin = {'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], 'rotation': [0, 0, 0, 1], 'translation': [0, 0, 0], 'scale': [1, 1, 1]}
    return any(k in n and not np.allclose(n[k], v, atol=1e-6) for n in j.get('nodes', []) for k, v in edin.items())


def kak_otdaem(glb: str, papka: str) -> str:
    """Модель с тем материалом, что уйдёт покупателю: упаковка снимает карту блеска (`runtime_mesh.snyat_karty`), а кадр несжатой модели показывал блик,
    которого на сайте нет — стул 13.12 «брак» ΔE 17,9 по блику на спинке. Карты остаются только по правилу упаковки → файл тот же; иначе копия в `papka`."""
    import a1_tone as A
    assets = os.path.join(os.path.dirname(SCOUT), 'assets')
    if assets not in sys.path:
        sys.path.append(assets)
    import runtime_mesh as RM
    j, binc = A.read_glb(glb)
    mrule = RM.weight_rule().get('material') or {}
    if RM.ostayutsya_karty(j, mrule):
        return glb
    for m in j.get('materials', []):
        RM.snyat_karty(m)
    put = os.path.join(papka, 'kak-otdaem.glb')
    A.write_glb(put, j, binc)
    return put


def kadry_tura(glb: str, views: list, rx: float, px: int) -> list:
    """Кадры модели при свете тура (свет сайта 0,9) с камерой `color_fidelity.project`: тот же угол обзора и расстояние, поэтому точки кадра
    совпадают с точками кадра без света. Рисует `sides_sheet` (тот же, что у листа) — второго рисовальщика нет."""
    import color_fidelity as CF
    from PIL import Image
    assets = os.path.join(os.path.dirname(SCOUT), 'assets')
    if assets not in sys.path:
        sys.path.append(assets)
    import sides_sheet as SS
    if abs(rx) > 1e-6:
        raise ValueError(f'наклон rx={rx:g}: кадр тура с наклоном не снимается')
    if _povorot_uzlov(glb):
        raise ValueError('у файла есть повороты/масштаб узлов — кадр тура не совместить с картой частей')
    sh = SS.load_rules()
    # расстояние камеры в project(): радиус / sin(FOV/2) × 0.98 — то же даёт orbit «98%» при distance_k = 1
    sh = dict(sh, size=px, radius='98%', views=[{'name': f'{i}', 'dtheta': yaw, 'elev': el} for i, (_f, yaw, el) in enumerate(views)],
              site=dict(sh['site'], fov=CF.FOV_DEG, distance_k=1.0))
    with tempfile.TemporaryDirectory(prefix='shag-cvet-tur-') as tmp:
        t = SS.batch([{'id': 'm', 'glb': os.path.abspath(kak_otdaem(glb, tmp)), 'photo': views[0][0], 'az': 0.0}], tmp, rules=sh, light='site', keep_work=True)
        st = t.get('m') or {}
        if not st.get('ok'):
            raise RuntimeError('кадр тура не снят: ' + '; '.join(str(x) for x in st.get('notes', []))[:200])
        return [np.array(Image.open(os.path.join(tmp, '_work', 'm', f'{i}.png')).convert('RGB').resize((px, px))) for i in range(len(views))]


def vypolnit(glb: str, foto: str, out_glb: str, chasti: dict | None = None, views: list | None = None, rx: float = 0.0, P: dict | None = None, pcc: bool = True, tur=None, rol: str = '') -> dict:
    """Цвет по частям (Б) + мерка по каждой видимой части + paint_color_check. Пишет out_glb (исходный glb не трогает). → отчёт {статус, причина, числа, части, материалы, …}."""
    import cv2
    import a1_tone as A
    import color_fidelity as CF
    P = {**DEFAULTS, **(P or {})}
    R = dict(CF.rules())
    R.update({'enabled': True, 'l_only': False, 'cluster_l_weight': 0.3, 'dark_l': 0})     # порог тёмного материала не выкидывает товар (директор 11.12 18:23)
    szhat = _szhatie_glb(glb)
    if szhat:
        return {'статус': NE_PROVERENO, 'причина': f'вход сжат ({szhat}): шаг цвета читает несжатый glb_forma (до упаковки), на сжатом не считает', 'числа': {}, 'части': [], 'материалы': [], 'камера': [None, None, None], 'svet_tura': None}
    j, binc, ii, tex, V, F, uvc = CF.load_glb(glb)
    H, Wd = tex.shape[:2]
    yaw_log: list = []
    if views is None:                                              # ракурсы из настроек (несколько фото) берём как есть
        prgb, pmask = CF.load_photo(foto)
        key, iou_k = CF.camera(V, F, pmask, R)
        key, zap_k = kamera_sverhu(V, F, pmask, key, iou_k, R, P)
        yaw, otkaz, zap = rakurs_ot_pereda(V, F, CF.face_colors(tex, uvc), prgb, pmask, key[0], key[1], P)
        yaw_log = [{'фото': os.path.basename(foto), **zap_k, **zap}]
        if otkaz:
            return {'статус': NE_PROVERENO, 'причина': otkaz, 'числа': {'ракурс': round(yaw)}, 'части': [], 'материалы': [], 'камера': [], 'yaw_журнал': yaw_log, 'svet_tura': None}
        views = [(foto, yaw, key[1])]
    S = min(max(H, Wd), 2048)
    if chasti:
        names = json.load(open(chasti['names'], encoding='utf-8'))
        atlas, lab_f, uniq = atlas_chastei(chasti['mesh'], np.load(chasti['faces']), S, H, Wd, uvc)
    else:
        names = {'0': 'cel'}
        atlas, lab_f, uniq = np.zeros((S, S), np.int32), np.zeros(len(F), np.int64), [0]
    atlas_t = cv2.resize(atlas.astype(np.uint8), (Wd, H), interpolation=cv2.INTER_NEAREST).astype(np.int32) if (S, S) != (H, Wd) else atlas
    NP = len(uniq)
    cnt = np.bincount(atlas_t.ravel(), minlength=NP)
    share = [float(cnt[p] / atlas_t.size) for p in range(NP)]
    nmx = [str(names.get(str(uniq[p]), uniq[p])) for p in range(NP)]
    c_, s_ = np.cos(np.radians(rx)), np.sin(np.radians(rx))
    V2 = V @ np.array([[1, 0, 0], [0, c_, -s_], [0, s_, c_]]).T
    PX = CF.VIEW_PX
    tex_lab = CF.rgb_to_lab(tex.reshape(-1, 3)).reshape(tex.shape).astype(np.float32)
    mean_lab = [tex_lab[atlas_t == p].mean(0) if cnt[p] else np.zeros(3) for p in range(NP)]
    # кадры: «стороны» поверхности (часть × сторона нормали), голоса по хорошо видимым точкам
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    ax = np.abs(fn).argmax(1)
    fb = (ax * 2 + (fn[np.arange(len(F)), ax] > 0)).astype(np.int64)
    sub_ids = lab_f.astype(np.int64) * 6 + fb
    fa = CF.face_colors(tex, uvc)
    vs = []
    for p_, yaw, el in views:
        prgb, pmask = CF.load_photo(p_)
        img_m, idm, msk = CF.render_flat2(V2, F, fa, lab_f, yaw, el, PX)
        pr, pm = CF.align_photo_to_view(prgb, pmask, msk)
        _i, idm_s, _m = CF.render_flat2(V2, F, fa, sub_ids, yaw, el, PX)
        vs.append({'name': os.path.basename(p_), 'yaw': yaw, 'el': el, 'ids': idm - 1, 'ids_s': idm_s, 'msk': msk, 'pr': pr, 'pm': pm, 'img': img_m,
                   'iou': float(CF.iou(pm, msk))})
    sent: dict = {}
    for v in vs:
        both = CF.erode(v['msk'] & v['pm'], R['edge_px'])
        for sid in np.unique(v['ids_s'][both]) - 1:
            if sid < 0:
                continue
            m = CF.erode(both & (v['ids_s'] == sid + 1), 1)
            if m.sum() < P['min_px']:
                continue
            if tonkaya_ne_sovmeshchena(v, int(sid) // 6, R, P):
                continue
            a, b = _svetlye(v["pr"][m], R, P["win"], P["blik_dl"]), _svetlye(v["img"][m], R, P["win"], P["blik_dl"])
            if a is not None and b is not None:
                sent.setdefault(int(sid), []).append((a[0], b[0], min(a[1], b[1])))
    gm = gruppy_materialov(mean_lab, share, nmx, P)
    ent_pb = {}
    for sid, es in sent.items():
        p_, b_ = divmod(sid, 6)
        w_ = np.array([e[2] for e in es], float)
        ent_pb[(p_, b_)] = (CF._wmed(np.array([e[0] for e in es]), w_), CF._wmed(np.array([e[1] for e in es]), w_), float(w_.sum()))
    def merka_vseh(fcol_=None, kadry=None, pered=None):
        """Мерка по каждой видимой части: светлые места части на фото ↔ светлые места той же части в модели. Кадры модели — без света
        с раскраской fcol_ или готовые `kadry` (по одному на ракурс: кадры тура). `pered` = (кадр тура спереди, силуэт, метки частей): часть, видимая спереди,
        меряется по нему."""
        if kadry is None:
            kadry = [CF.render_flat2(V2, F, fcol_, lab_f, v['yaw'], v['el'], PX)[0] for v in vs]
        rep_: dict = {}
        for p in range(NP):
            best = None
            ne_sovm = False
            for v, img_v in zip(vs, kadry):
                m = CF.erode(CF.erode(v['msk'] & v['pm'], R['edge_px']) & (v['ids'] == p), 1)
                if m.sum() < P['min_px']:
                    continue
                if tonkaya_ne_sovmeshchena(v, p, R, P):
                    ne_sovm = True
                    continue
                a, b = _svetlye(v["pr"][m], R, P["win"], P["blik_dl"]), _svetlye(img_v[m], R, P["win"], P["blik_dl"])
                if a is None or b is None:
                    continue
                if best is None or m.sum() > best[0]:
                    best = (int(m.sum()), a[0], b[0], v['name'])
            vid = best[3] if best else ''
            if best is not None and pered is not None:          # покупатель открывает тур спереди: свет тура на другом ракурсе красит ту же краску иначе
                m = CF.erode(CF.erode(pered[1], R['edge_px']) & (pered[2] == p), 1)
                b = _svetlye(pered[0][m], R, P["win"], P["blik_dl"]) if m.sum() >= P['min_px'] else None
                if b is not None:
                    best, vid = (best[0], best[1], b[0], best[3]), 'перёд'
            row = {'имя': nmx[p], 'доля': round(share[p], 4)}
            if best is None:
                row.update({'статус': 'ne_provereno', 'почему': 'силуэт фото и модели не совпал, часть тонкая — мерка по ней ненадёжна' if ne_sovm else 'не видна на фото или мало точек'})
            else:
                mr = merka_chasti(best[1], best[2], P)
                row.update({'статус': 'ok' if mr['ok'] else 'ne_ok', 'ΔL': mr['ΔL'], 'ΔE': mr['ΔE'], 'точек': best[0], 'кадр': best[3], 'кадр_тура': vid, 'фото_Lab': [round(float(x), 1) for x in best[1]], 'модель_Lab': [round(float(x), 1) for x in best[2]]})
            rep_[p] = row
        return rep_

    pre = merka_vseh(fa)                       # мерка модели ДО сдвига: часть уже в мерке — не трогаем (подбор по самой освещённой стороне иначе ломает тёмное с тенями — Кела 216007)
    mat_rep = []
    primen: list = []                                    # материалы, чей сдвиг идёт в текстуру: {ps, sh, mdl, row} (сдвиг может быть нулевым — поправка по свету тура Р3 тоже его двигает)
    neust: dict = {}                                     # часть → причина «цель неустойчива» (Р1): не красим, в отчёте «не проверено»
    metall_tov = NZ.metall(j, binc, tex.shape[:2])
    gruppy = [g for ps0 in gm['группы'] for g in razdelit_po_foto(ps0, {p: pre[p]['фото_Lab'][0] for p in ps0 if pre[p].get('фото_Lab')}, dict(enumerate(share)), P)]
    for ps in gruppy:
        ents = {k_: v for k_, v in ent_pb.items() if k_[0] in ps and v[2] >= 2 * P['min_px']}
        row = {'части': [nmx[p] for p in ps], 'доля': round(sum(share[p] for p in ps), 3)}
        pre_st = [pre[p]['статус'] for p in ps]
        izm = [(pre[p]['фото_Lab'], pre[p]['модель_Lab'], pre[p]['точек']) for p in ps if pre[p].get('фото_Lab')]
        if 'ok' in pre_st and 'ne_ok' not in pre_st:
            row.update({'сдвиг': [0.0, 0.0, 0.0], 'почему': 'модель уже в мерке до сдвига — без сдвига', 'до_сдвига': {nmx[p]: {k_: pre[p].get(k_) for k_ in ('ΔL', 'ΔE')} for p in ps if pre[p]['статус'] == 'ok'}})
            mat_rep.append(row)
            if izm:
                primen.append({'ps': ps, 'sh': np.zeros(3), 'mdl': cel_iz_chastej(izm)[1], 'row': row})
            continue
        if not ents and not izm:
            row.update({'сдвиг': None, 'почему': 'нет хорошо видимых точек на фото — без сдвига'})
            mat_rep.append(row)
            continue
        kl = None
        if ents:
            cand = [k_ for k_ in ents if k_[1] in P['side_vertical']] or list(ents)
            kl = max(cand, key=lambda k_: ents[k_][0][0])       # самая освещённая вертикальная сторона — теперь только для сверки цели
        if izm:                                                 # Р1: цель — светлые места самих частей в кадре мерки
            T, mdl = cel_iz_chastej(izm)
            if kl is not None:
                ust, razhod = cel_ustojchiva(T, ents[kl][0], P)
                if not ust:
                    prich = f'цель неустойчива: по частям L {T[0]:.1f}, по стороне L {ents[kl][0][0]:.1f} (расхождение {razhod:.1f} > {P["cel_razhod"]:g})'
                    row.update({'сдвиг': None, 'почему': prich, 'цель_неустойчива': True, 'цель_Lab': [round(float(x), 1) for x in T], 'цель_по_стороне_Lab': [round(float(x), 1) for x in ents[kl][0]]})
                    neust.update({p: prich for p in ps})
                    mat_rep.append(row)
                    continue
        else:                                                   # у частей нет измерения, есть только стороны — как прежде
            T, mdl, _w = ents[kl]
        sh, flags = ogranichit_sdvig(T, mdl, P)
        primen.append({'ps': ps, 'sh': sh, 'mdl': mdl, 'row': row})
        row.update({'цель_Lab': [round(float(x), 1) for x in T], 'модель_Lab': [round(float(x), 1) for x in mdl], 'сдвиг': [round(float(x), 1) for x in sh], 'сторона': [int(kl[0]), int(kl[1])] if kl is not None else None, 'цель_из': 'частей' if izm else 'сторон', 'обрезано': flags})
        mat_rep.append(row)
    if P.get('tolko_merka'):                             # К5.2 P3: цвет уже согласован шагом проекции (`glb_proekciya`) — второго сдвига нет, только мерка (ключ cvet_tolko_merka_posle_proekcii)
        primen = []
        for row in mat_rep:
            row.update({'сдвиг': [0.0, 0.0, 0.0], 'почему': 'после проекции фото в развёртку цвет только меряем, сдвига нет'})
    # Р4: части без видимых точек (ножки, мелочь, скрытые стороны) берут сдвиг ближайшего по текстуре материала со сдвигом, а не остаются цветом генератора
    sdvinutye = [g for g in primen if np.abs(g['sh']).max() > 1e-6]
    zanyaty = {p for g in primen for p in g['ps']} | set(neust)
    vzyali: dict = {}
    for p in range(NP):
        if p in zanyaty or not cnt[p] or share[p] < P['own_area_small'] or not sdvinutye:
            continue
        i, de_ = sosed_po_teksture(mean_lab[p], [np.average([mean_lab[q] for q in g['ps']], axis=0, weights=[max(share[q], 1e-6) for q in g['ps']]) for g in sdvinutye], P)
        if i is not None:
            g = sdvinutye[i]
            g.setdefault('svoi', {})[p] = np.asarray(mean_lab[p], float)
            g['ps'] = [*g['ps'], p]
            g['row'].setdefault('взяли_сдвиг_без_точек', []).append({nmx[p]: round(de_, 1)})
            vzyali[p] = round(de_, 1)

    def tekstura(dop_l: dict):
        """Текстура с сдвигами материалов (+ поправка по свету тура `dop_l` {номер материала: добавка L})."""
        sf = np.zeros((H, Wd, 3), np.float32)
        for i, g in enumerate(primen):
            sh_i = g['sh'] + np.array([dop_l.get(i, 0.0), 0.0, 0.0])
            for p in g['ps']:                                 # только точки своего материала: кромка другого цвета внутри метки части остаётся как есть
                sel = atlas_t == p
                if sel.any():
                    sf[sel] = sh_i * NZ.ves_svoego(tex_lab[sel], np.asarray(g.get('svoi', {}).get(p, g['mdl'])))[:, None]     # свой — тот цвет, по которому сдвиг и посчитан (у части без точек — её средний)
                    sf[NZ.detal(metall_tov, sel)] = 0.0       # мелкий металл внутри части — своего цвета
        return np.round(CF.lab_to_rgb(tex_lab + sf)[0]).astype(np.uint8)

    el_p = views[0][2]
    _img, idm_p, msk_p = CF.render_flat2(V2, F, fa, lab_f, 0.0, el_p, PX)
    dop_l: dict = {}
    lucshij, otkat, zapret = None, False, set()
    def _zapis(new_tex_):
        """Файл результата. После проекции (tolko_merka) — копия входа байт в байт: цвет не меняется вовсе."""
        if P.get('tolko_merka'):
            import shutil
            shutil.copyfile(glb, out_glb)
            return
        nj_, nb_ = A.swap_texture(j, binc, CF.texture_png(new_tex_))
        A.write_glb(out_glb, nj_, nb_)

    for prohod in range(1 + (0 if P.get('tolko_merka') else P['tur_prohody'])):
        new_tex = tex.copy() if P.get('tolko_merka') else tekstura(dop_l)
        _zapis(new_tex)
        # мерка по каждой видимой части: светлые места части на фото ↔ светлые места той же части в модели «после»
        bez_sveta = merka_vseh(CF.face_colors(new_tex, uvc))
        if prohod == 0:                                   # A2: сдвиг, уведший часть от фото дальше, чем она была, — снимаем у её материала и красим заново
            plohie = zashchita_posle(pre, bez_sveta, P)
            snyat = [i for i, g in enumerate(primen) if np.abs(g['sh']).max() > 1e-6 and any(p in plohie for p in g['ps'])]
            if snyat:
                for i in snyat:
                    g = primen[i]
                    g['row']['защита_A2'] = {'сдвиг_был': [round(float(x), 1) for x in g['sh']], 'части': {nmx[p]: plohie[p] for p in g['ps'] if p in plohie}}
                    g['row']['сдвиг'] = [0.0, 0.0, 0.0]
                    g['sh'] = np.zeros(3)
                    zapret.add(i)
                new_tex = tekstura(dop_l)
                nj, nb = A.swap_texture(j, binc, CF.texture_png(new_tex))
                A.write_glb(out_glb, nj, nb)
                bez_sveta = merka_vseh(CF.face_colors(new_tex, uvc))
        # ВОРОТА: та же мерка по частям на кадрах при свете тура — число владельца
        try:
            kadry = (tur or kadry_tura)(out_glb, [*views, (foto, 0.0, el_p)], rx, PX)          # последний кадр — перёд постановки
            assert len(kadry) == len(vs) + 1, f'кадров тура {len(kadry)}, ракурсов {len(vs) + 1}'
            tur_rep, tur_oshibka = merka_vseh(kadry=kadry[:-1], pered=(kadry[-1], msk_p, idm_p - 1)), ''
        except Exception as e:  # noqa: BLE001 — сбой съёмки ≠ брак товара
            tur_rep, tur_oshibka = None, f'{type(e).__name__}: {str(e)[:160]}'
            break
        sh_tura = shtraf_tura(tur_rep, P)
        if lucshij is not None and sh_tura > lucshij['shtraf'] + 1e-6:      # проход ухудшил мерку (пересвет вывел часть из кадра мерки и т.п.) — возвращаем прежнюю текстуру
            dop_l, new_tex, bez_sveta, tur_rep = lucshij['dop_l'], lucshij['tex'], lucshij['bez'], lucshij['tur']
            nj, nb = A.swap_texture(j, binc, CF.texture_png(new_tex))
            A.write_glb(out_glb, nj, nb)
            otkat = True
            break
        lucshij = {'shtraf': sh_tura, 'dop_l': dict(dop_l), 'tex': new_tex, 'bez': bez_sveta, 'tur': tur_rep}
        if prohod == P['tur_prohody']:
            break
        pop = popravka_tura([(g['ps'], float(g['sh'][0])) for g in primen], tur_rep, dop_l, P)        # Р3: свет тура темнит — добавить светлоты, не светлее фото
        pop = {i: v for i, v in pop.items() if i not in zapret}          # материал, чей сдвиг снят защитой A2, поправкой не возвращаем
        if not pop:
            break
        for i, dl_ in pop.items():
            dop_l[i] = dop_l.get(i, 0.0) + dl_
    for i, g in enumerate(primen):
        if dop_l.get(i):
            g['row'].update({'сдвиг_до_поправки': [round(float(x), 1) for x in g['sh']], 'поправка_тура_L': round(dop_l[i], 1), 'сдвиг': [round(float(g['sh'][0] + dop_l[i]), 1), *[round(float(x), 1) for x in g['sh'][1:]]]})
    pc = _pcc_na_foto(out_glb, foto, chasti, rol=rol, kamery=[(v['yaw'], v['el'], rx) for v in vs]) if pcc else None
    for rep_ in (bez_sveta, tur_rep):                          # Р1: часть, которую не красили из-за неустойчивой цели, — «не проверено», не «прошла» и не «брак»
        for p, prich in neust.items():
            if rep_ is not None and rep_[p]['статус'] != 'ne_provereno':
                rep_[p] = {'имя': nmx[p], 'доля': round(share[p], 4), 'статус': 'ne_provereno', 'почему': prich}
    status, why, nums = itog_shaga_tura(tur_rep, tur_oshibka, dict(enumerate(share)), pc, P, bez_sveta=bez_sveta)
    if neust:
        nums['cel_neustojchiva'] = sorted({nmx[p] for p in neust})
        nums.setdefault('ne_izmereno', []).append('цель неустойчива (по частям и по стороне разные): ' + ', '.join(sorted({nmx[p] for p in neust})))
    sdv = [g for g in primen if g['row'].get('цель_из')]            # материалы, которым считали сдвиг (не «уже в мерке»)
    obr = sum(1 for g in sdv if g['row'].get('обрезано'))
    svet = [nmx[p] for p in range(NP) if tur_rep and bez_sveta[p].get('ΔL') is not None and tur_rep[p].get('ΔL') is not None and bez_sveta[p]['ΔL'] - tur_rep[p]['ΔL'] > P['svet_otnyal']]
    nums['schetchik_cvet'] = {'materialov_s_sdvigom': len(sdv), 'materialov_obrezano': obr, 'chastej_svet_otnyal_bolshe_8': svet, 'popravka_tura_materialov': len(dop_l), 'otkat_tura': otkat}
    if obr or svet:
        nums['krasnyj_flag'] = 'цвет: обрезано материалов %d, свет тура отнял > %g L у частей: %s' % (obr, P['svet_otnyal'], ', '.join(svet) or '—')
    from tools.scout.konveyer import risunok as RS
    nums['risunok'] = RS.nablyudenie(vs[0]['pr'], vs[0]['pm'], vs[0]['img'], vs[0]['msk'])          # только число, статус не меняет
    return {'статус': status, 'причина': why, 'числа': nums, 'части': [(tur_rep or bez_sveta)[p] for p in range(NP)], 'части_без_света': [bez_sveta[p] for p in range(NP)],
            'материалы': mat_rep, 'без_сдвига': {nmx[p]: w for p, w in gm['без_сдвига'].items() if p not in vzyali}, 'взяли_сдвиг_соседа': {nmx[p]: de_ for p, de_ in vzyali.items()},
            'paint_color_check': pc, 'камера': [{'yaw': v['yaw'], 'el': v['el'], 'фото': v['name']} for v in vs], 'yaw_журнал': yaw_log, 'выход': out_glb,
            'svet_tura': 'izmereno' if tur_rep else 'ne_provereno', 'вход_glb': glb, 'tex': [H, Wd]}


def _kontrakt():
    try:
        from . import kontrakt as K          # как пакет: python -m tools.scout.konveyer.run
    except ImportError:
        import kontrakt as K                 # отдельно: тесты и ручной запуск из папки konveyer
    return K


def _chasti_tovara(tovar, kontekst):
    """Метки частей товара: `kontekst.dop['chasti'][номер]` или папка товара `chasti/{mesh.glb,faces.npy,names.json}`; нет — весь предмет одна часть."""
    dop = getattr(kontekst, 'dop', None) or {}
    c = (dop.get('chasti') or {}).get(tovar.nomer)
    if c:
        return c
    d = os.path.join(tovar.papka, 'chasti')
    if all(os.path.exists(os.path.join(d, f)) for f in ('mesh.glb', 'faces.npy', 'names.json')):
        return {'mesh': os.path.join(d, 'mesh.glb'), 'faces': os.path.join(d, 'faces.npy'), 'names': os.path.join(d, 'names.json')}
    return None


def _rol_tovara(tovar, kontekst) -> str:
    """Роль товара: inputs.json вырезок (как у шага chasti), иначе `dop['roli']`; не нашли — пусто."""
    from tools.scout.konveyer.shag_chasti import _rol
    dop = getattr(kontekst, 'dop', None) or {}
    return _rol(tovar, {'vyrezki': dop.get('vyrezki')}) or str((dop.get('roli') or {}).get(tovar.nomer) or '')


def _pometka_bez_chastej(tovar) -> str:
    """«цвет не по частям: причина» — из `chasti/chasti.json` шага chasti; шага не было — так и пишем."""
    try:
        with open(os.path.join(tovar.papka, 'chasti', 'chasti.json'), encoding='utf-8') as f:
            p = str(json.load(f).get('prichina') or '')
    except (OSError, ValueError):
        p = ''
    return p if p.startswith('цвет не по частям') else 'цвет не по частям: частей PartLLM нет (шаг chasti не отработал)'


def odin_cvet_na_foto(foto: str, P: dict | None = None) -> tuple[bool, dict]:
    """Один ли главный цвет у товара на фото → (да/нет, числа). Свой цвет — близкое отношение a*, b* к светлоте (тень той же краски его не меняет) и не слишком другая
    светлота; чужой — остальное, в долю пятен идут только крупные участки (ножки, рамка, кромки и тонкие тени отсеиваются открытием)."""
    import color_fidelity as CF
    import cv2

    from tools.scout.konveyer import shag_cvet_k2 as K2
    P = {**DEFAULTS, **(P or {})}
    rgb, maska = CF.load_photo(foto)
    maska = CF.erode(maska, 3)
    if maska.sum() < P['min_px']:
        return False, {'фото_один_цвет': 'силуэт товара на фото пуст'}
    lab = CF.rgb_to_lab(rgb[maska]).astype(np.float64)
    vyborka = lab[:: max(1, len(lab) // 20000)]
    c = K2.centr_materiala(vyborka, np.ones(len(vyborka)))
    otn = lab[:, 1:] / (lab[:, :1] + 16.0) - c[1:] / (c[0] + 16.0)
    svoj = np.zeros(maska.shape, bool)
    svoj[maska] = (np.hypot(otn[:, 0], otn[:, 1]) < P['odin_otn']) & (np.abs(lab[:, 0] - c[0]) < P['odin_dl'])
    r = max(2, int(round(np.sqrt(maska.sum()) / P['odin_tolshchina'])))
    chuzhoe = cv2.morphologyEx((maska & ~svoj).astype(np.uint8), cv2.MORPH_OPEN, np.ones((2 * r + 1, 2 * r + 1), np.uint8))
    dolya, pyatna = float(svoj.sum() / maska.sum()), float(chuzhoe.sum() / maska.sum())
    return bool(dolya >= P['odin_dolya'] and pyatna <= P['odin_chuzhoe']), {'фото_главный_цвет': round(dolya, 3), 'фото_пятна_другого': round(pyatna, 3)}


def po_glavnomu_cvetu(tovar, kontekst, glb: str, foto: str, pometka: str = '', chisla_foto: dict | None = None):
    """Цвет без меток частей: главный материал модели, один сдвиг L·a·b в пределах, пятно другого цвета → брак (`shag_cvet_k2.vypolnit`).
    Один код для к2 и для товаров одного цвета у к3/к4. → Rezultat шага «cvet»."""
    import time
    K = _kontrakt()
    from tools.scout.konveyer import shag_cvet_k2 as K2
    t0 = time.time()
    tmp = os.path.join(tovar.papka, 'cvet-neproverennyj.glb')
    try:
        rol = _rol_tovara(tovar, kontekst)
        rep = K2.vypolnit(glb, foto, tmp, **({'rol': rol} if rol else {}))
        odin, _chisla = odin_cvet_na_foto(foto)
        if odin:                                                                # один цвет — части этому товару не нужны
            rep['числа']['zamenyaet'] = ['chasti']
        else:                                                                   # несколько цветов без частей: проверен только главный — «готово» не даётся
            rep['числа'].setdefault('ne_izmereno', []).append('на фото несколько цветов, а частей нет — проверен только главный')
    except Exception as e:  # noqa: BLE001 — сбой шага ≠ брак товара
        return K.ne_provereno(f'сбой шага цвета: {type(e).__name__}: {str(e)[:160]}', vremya_s=round(time.time() - t0, 1))
    rep['числа'] = {**rep['числа'], **(chisla_foto or {})}
    with open(os.path.join(tovar.papka, 'cvet-otchet.json'), 'w', encoding='utf-8') as f:
        json.dump(rep, f, ensure_ascii=False, indent=1, default=str)
    if rep['статус'] == NE_PROVERENO:
        if os.path.exists(tmp):
            os.unlink(tmp)
        return K.ne_provereno(rep['причина'], chisla=rep['числа'], vremya_s=round(time.time() - t0, 1))
    out = tovar.novyj_put('glb_cvet')
    os.replace(tmp, out)
    prichina = '; '.join(x for x in (rep['причина'], pometka) if x)
    status, prichina = proverit_nalezanie(glb, out, rep['статус'], prichina, rep['числа'])
    ochistka_posle_cveta(tovar, kontekst, out, foto, rep['числа'])             # Г1 после цвета (Z116): ворота налезания смотрели работу самого цвета — до очистки
    n, chasti = rep['числа'], []
    if 'ΔL' in n and 'фото_Lab' in n and ' | ' not in rep['причина']:        # второй брак мерки (пятно другого цвета, цвета нет на фото) глазу не отдаём
        chasti = [{'имя': 'главный материал', 'доля': 1.0, 'статус': 'ne_ok' if rep['причина'] else 'ok', 'ΔL': n['ΔL'], 'ΔE': n['ΔE'], 'фото_Lab': n['фото_Lab']}]
    r = K.Rezultat(status=status, prichina=prichina, chisla=n, vyhod={'glb_cvet': out}, vremya_s=round(time.time() - t0, 1))
    return _posle_vorot(r, chasti, _rol_tovara(tovar, kontekst)).proverit()


SETKA_ROLI = ('кресл', 'диван', 'пуф', 'банкет', 'подушк', 'кроват')       # Г3б «решётка» — только ткань и обивка (совет Z116 25.12, паспорт mesh-type-rules-01 п.5б); подстроки роли, `dop.cvet_ochistka_setka_roli` заменяет


def ochistka_posle_cveta(tovar, kontekst, out: str, foto: str, chisla: dict) -> bool:
    """Г1 после цвета (Z116, директор 25.12; `kraska_ochistka.py`): места, где генератор выдумал краску (нет на фото, зад/верх/низ далеко от красок видимой стороны), красим в краску своей части.
    Ключ `cvet_ochistka_posle` в `dop` шагов (k6t); без него шаг цвета прежний. Только без меток частей (один главный цвет): по частям Г1 не считали. Файл `out` (glb_cvet, несжатый)
    правится на месте — дальше его, как и прежде, берёт `upak` (упаковка ≤ 5 МБ) без изменений; сбой или «ракурс фото не найден» — файл как был, причина в числах, не брак.
    Ворота налезания идут ДО очистки: иначе перекраска чужих граней в центр читалась бы как «краска налезла». Числа до/после (доля пятен и др.) — в `chisla['ochistka_posle']`.
    Ключи `dop`: `cvet_ochistka_posle` — Г1; `cvet_ochistka_setka` — Г3б «решётка» (сетка тёмных клеток на ткани, Риббл-7), блеск и рельеф Г3 НЕ трогаем;
    `cvet_ochistka_vidimoe` — Г1 красит и ВИДИМЫЕ грани дальше ΔE 20 от красок части (только когда на фото таких пятен нет, решает человек по фото; по умолчанию выкл)."""
    dop = getattr(kontekst, 'dop', None) or {}
    g1, g3b = bool(dop.get('cvet_ochistka_posle')), bool(dop.get('cvet_ochistka_setka'))
    if not (g1 or g3b):
        return False
    propusk = {}
    if g3b:                                                                     # решётка — тёмные клетки на ткани: у корпуса с рельефом они часть вещи, роль неизвестна — не трогаем
        rol = _rol_tovara(tovar, kontekst)
        if not any(x in rol.lower() for x in (dop.get('cvet_ochistka_setka_roli') or SETKA_ROLI)):
            g3b = False
            propusk = {'решётка_пропущена': f'роль «{rol or "не найдена"}» — не ткань и не обивка'}
    if not (g1 or g3b):
        chisla['ochistka_posle'] = {'статус': NE_PRIMENYAETSYA, **propusk}
        return False
    tmp = os.path.join(tovar.papka, 'cvet-ochistka.glb')
    try:
        from tools.scout.konveyer import kraska_ochistka as KO
        rep = KO.vypolnit(out, foto, tmp, g1=g1, g3=g3b, P={'svet_vkl': 0, **({'vidimoe_de': 20.0} if g1 and dop.get('cvet_ochistka_vidimoe') else {})})
        if rep.get('статус') != 'ok':
            chisla['ochistka_posle'] = {'статус': rep.get('статус'), 'причина': rep.get('причина'), **propusk}
            return False
        os.replace(tmp, out)
    except Exception as e:  # noqa: BLE001 — сбой очистки не брак товара: файл цвета остаётся как был
        chisla['ochistka_posle'] = {'статус': NE_PROVERENO, 'причина': f'{type(e).__name__}: {str(e)[:160]}', **propusk}
        return False
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    chisla['ochistka_posle'] = {'статус': 'ok', 'до': rep.get('числа_до'), 'после': rep.get('числа_после'), 'г1': rep.get('г1', {}).get('граней_перекрашено_доля'), 'решётка': (rep.get('г3') or {}).get('решётка'), **propusk}
    return True


def proverit_nalezanie(glb_do: str, glb_posle: str, status: str, prichina: str, chisla: dict, chasti: dict | None = None) -> tuple[str, str]:
    """После цвета мелкая деталь другого цвета и металл должны остаться собой. Нарушено — «не прошла»; сравнить не вышло — «не проверено», файл цел."""
    try:
        dolya = NZ.utyanuto(glb_do, glb_posle, np.load(chasti['faces']) if chasti else None)
    except Exception as e:  # noqa: BLE001 — сбой проверки не брак товара
        dolya = None
        chisla['nalezanie_oshibka'] = f'{type(e).__name__}: {str(e)[:120]}'
    if dolya is None:
        chisla.setdefault('ne_izmereno', []).append('не проверено, не налезла ли краска на другой материал')
        return status, prichina
    chisla['nalezanie'] = round(dolya, 4)
    if dolya <= NZ.POROG:
        return status, prichina
    tekst = f'брак: краска налезла на другой материал ({dolya:.1%} поверхности)'
    return NE_PROSHLA, ' | '.join(x for x in (tekst, prichina) if x)


def _kadr_setki(put: str, syr: str, post: str, dopusk_m: float = 0.02) -> str | None:
    """В чьём кадре сетка: 'post' (уже поставленная), 'syr' (сырая) или None. По границам: швы режут грани (sha и число вершин не годятся), а постановка растягивает по карточке и
    кладёт низ на пол. Обе подошли одинаково (аффинное тождественное) — 'post': переносить нечего."""
    import trimesh
    g = {k: np.asarray(trimesh.load(p, force='mesh', process=False).bounds, float) for k, p in (('x', put), ('post', post), ('syr', syr))}
    d_post, d_syr = (float(np.abs(g['x'] - g[k]).max()) for k in ('post', 'syr'))
    if min(d_post, d_syr) > dopusk_m:
        return None
    return 'post' if d_post <= d_syr else 'syr'


def _po_postavlennomu(tovar, glb: str, chasti: dict | None, td: str):
    """Цвет по поставленной геометрии (директор common 13.12, цель владельца «ровно»): форма не принята, поставленный файл есть (`glb_postavlen`), а части посчитаны по сырой.
    Постановка не меняет порядок граней и UV, вершины — точное аффинное от сырой, поэтому метки частей (faces.npy) годятся без пересчёта, платного нет. Аффинное применяем ТОЛЬКО к тому,
    что ещё в кадре сырой: вход цвета часто уже поставленный (`glb_forma` подменён на `glb_postavlen`), и повторное применение удваивало масштаб (14.12, диван …612839: 420 см вместо 205).
    → (glb, chasti, число) или None — всё как раньше."""
    if not chasti:
        return None
    post, syr = tovar.fayly.get('glb_postavlen'), tovar.fayly.get('glb_syroy')
    if not (post and syr and os.path.isfile(post) and os.path.isfile(syr)):
        return None
    from tools.scout.konveyer import shag_forma_post as FP
    af = FP.affinnoe(syr, post)
    if af is None:
        return None
    K = _kontrakt()
    odna = os.path.abspath(chasti['mesh']) == os.path.abspath(glb) or K.sha_fayla(chasti['mesh']) == K.sha_fayla(glb)

    def v_kadr_posta(put: str, imya: str) -> str | None:
        kadr = _kadr_setki(put, syr, post)
        if kadr != 'syr':
            return put if kadr == 'post' else None
        novyj = os.path.join(td, imya)
        FP.postavit_affinno(put, novyj, *af)
        return novyj

    nov_glb = v_kadr_posta(glb, 'glb.glb')
    nov_mesh = nov_glb if odna or nov_glb is None else v_kadr_posta(chasti['mesh'], 'mesh.glb')
    if nov_glb is None or nov_mesh is None:
        return None
    import trimesh
    gab = [round(float(x) * 100, 1) for x in np.diff(trimesh.load(nov_glb, force='mesh', process=False).bounds, axis=0)[0]]
    return nov_glb, {**chasti, 'mesh': nov_mesh}, gab


def _po_forme_cheloveka(tovar, glb: str, chasti: dict | None, td: str):
    """Случай «части посчитаны по сырой (6а: форма «на глаз»), а цвет идёт по `glb_forma` после слова человека» (совет 11, дополнение п. 3): `glb_postavlen` уже нет (стал `glb_forma`),
    сетка меток — в кадре сырой, вход цвета — в кадре формы. То же аффинное «сырая → glb_forma» (порядок граней тот же) переносит сетку меток; вход цвета не трогаем.
    Сетка цвета и сетка меток должны иметь одни и те же грани, иначе None — как раньше (платных частей это не касается)."""
    if not chasti:
        return None
    syr, forma = tovar.fayly.get('glb_syroy'), tovar.fayly.get('glb_forma')
    if not (syr and forma and os.path.isfile(syr) and os.path.isfile(forma)):
        return None
    K = _kontrakt()
    if K.sha_fayla(chasti['mesh']) != K.sha_fayla(syr) or K.sha_fayla(glb) == K.sha_fayla(syr):
        return None                                                              # части не по сырой или цвет сам по сырой — переносить нечего
    from tools.scout.konveyer import shag_forma_post as FP
    af = FP.affinnoe(syr, forma)
    if af is None:
        return None
    import trimesh
    nov_mesh = os.path.join(td, 'mesh.glb')
    FP.postavit_affinno(chasti['mesh'], nov_mesh, *af)
    a = trimesh.load(nov_mesh, force='mesh', process=False)
    b = trimesh.load(glb, force='mesh', process=False)
    if len(a.faces) != len(b.faces) or not np.array_equal(a.faces, b.faces):
        return None                                                              # швы (З15) перестроили грани цвета — метки сюда не ляжут
    gab = [round(float(x) * 100, 1) for x in np.diff(b.bounds, axis=0)[0]]
    return glb, {**chasti, 'mesh': nov_mesh}, gab


def _postavlennye(tovar, glb: str, chasti: dict | None, td: str):
    """Цвет по поставленной геометрии без пересчёта платных частей: сперва `glb_postavlen` (форма не принята), иначе — `glb_forma` после слова человека. Нет случая — None (красим как раньше)."""
    return _po_postavlennomu(tovar, glb, chasti, td) or _po_forme_cheloveka(tovar, glb, chasti, td)


def dop_vhod(tovar, kontekst):
    """Вход сверх файлов (run.py `vhod_shaga`): метки частей товара. Частей нет — None: хеш прежний, ранее посчитанный цвет не пересчитывается; появились/изменились — цвет считается заново."""
    c = _chasti_tovara(tovar, kontekst)
    if not c:                                                                    # «только по частям»: прежний цвет всей модели одним сдвигом пересчитать (станет «не проверено»)
        dop = getattr(kontekst, 'dop', None) or {}
        if not dop.get('cvet_tolko_po_chastyam'):
            return None
        v = {'tolko_po_chastyam': True}
        if dop.get('cvet_odin_cvet_bez_chastej'):                                # считает код к2: его правка тоже меняет результат
            v['po_glavnomu'] = _kontrakt().sha_fayla(os.path.join(HERE, 'shag_cvet_k2.py'))
        if dop.get('cvet_ochistka_posle') or dop.get('cvet_ochistka_setka'):     # Г1 после цвета считает kraska_ochistka: её правка тоже меняет результат
            v['ochistka_posle'] = _kontrakt().sha_fayla(os.path.join(HERE, 'kraska_ochistka.py'))
        return v
    _K = _kontrakt()
    vhod = {k: _K.sha_fayla(c[k]) for k in ('mesh', 'faces', 'names') if os.path.isfile(c[k])}
    post = tovar.fayly.get('glb_postavlen')
    if post and os.path.isfile(post) and tovar.fayly.get('glb_syroy'):          # цвет по поставленной геометрии: смена поставленного файла пересчитывает цвет; нет его — хеш прежний
        vhod['postavlen'] = _K.sha_fayla(post)
    elif c and os.path.isfile(c['mesh']) and tovar.fayly.get('glb_forma') and tovar.fayly.get('glb_syroy') and os.path.isfile(tovar.fayly['glb_forma']) \
            and os.path.isfile(tovar.fayly['glb_syroy']) and _K.sha_fayla(c['mesh']) == _K.sha_fayla(tovar.fayly['glb_syroy']):
        vhod['forma_kadr'] = _K.sha_fayla(tovar.fayly['glb_forma'])           # части в кадре сырой, форма прошла по слову человека: смена `glb_forma` пересчитывает цвет
    return vhod


def bez_mashiny(tovar) -> bool:
    """run.py: модели из кода цвет не мерят — шаг идёт без машины и без денег."""
    from tools.scout.konveyer import kodom as KD
    return KD.est(tovar)


def _rezhim_tolko_merka(tovar, dop) -> bool:
    """Z167-n8: цвет только меряем, файл — байт в байт. Два повода: настоящий `glb_proekciya` (К5.2 P3) ИЛИ ключ `cvet_ne_menyat` (ветка VecShape/1.1: краска генератора одобрена владельцем,
    её правит не шаг цвета; пятна на сжатом кресле 287916 дал именно `vyrovnyat` — совет Astra otvet-szhatie §1). Диагностика (мерка частей, паспорт) остаётся."""
    return bool(dop.get('cvet_ne_menyat')) or _proekciya_zapisana(tovar, dop)


def _proekciya_zapisana(tovar, dop) -> bool:
    """К5.2 P3: шаг проекции записал `glb_proekciya` и стоит ключ `cvet_tolko_merka_posle_proekcii` — цвет только меряем. Проекция выключена: `run.py` подставляет вместо
    `glb_proekciya` запасной вход (`zamena_vhoda`: `glb_forma`) — это не её файл, цвет правится как раньше (иначе «только мерка» без проекции = краска без согласования с фото)."""
    if not dop.get('cvet_tolko_merka_posle_proekcii'):
        return False
    gp = tovar.fayly.get('glb_proekciya')
    return bool(gp and os.path.isfile(gp) and os.path.basename(gp) == _kontrakt().IMYA_FAYLA['glb_proekciya'])


def _forma_vhod(tovar, K):
    """Форма для цвета: `glb_shvy` (после шага швов кодом, З15), если он объявлен в `vhod` шага (к2–к4) и записан; иначе `glb_forma` (к1: шаг швов не стоит)."""
    for imya in ('glb_shvy', 'glb_proekciya', 'glb_forma'):                      # К5.2 P3: glb_proekciya — форма после проекции фото (если шаг стоял и записал файл)
        if tovar.razresheno is not None and imya not in tovar.razresheno:
            continue
        try:
            p = tovar.fayl(imya)
        except K.NetFayla:
            continue
        if imya != 'glb_forma' and os.path.basename(p) != K.IMYA_FAYLA[imya]:       # run.py подставил вместо отсутствующего шага запасной вход (zamena_vhoda) — это не его файл: идём к следующему, иначе glb_shvy-запасной (= glb_forma) закрыл бы проекцию
            continue
        return p
    raise K.NetFayla('нет файла формы (glb_forma / glb_shvy) от предыдущих шагов')


KLYUCH_DALSHE = 'cvet_ne_provereno_dalshe'
POMETKA_DALSHE = 'цвет не проверен — краска генератора без коррекции (временно, до исправленной)'


def run(tovar, kontekst):
    """Шаг «cvet» (сам шаг — `_run`). Ключ `cvet_ne_provereno_dalshe` в `kontekst.dop` (Z167-n2, совет Astra через директора 27.12): цвет не проверен, а модель
    для просмотра нужна — дальше идёт краска генератора без коррекции (копия входа), статус ne_proshla и chisla.polosa = 'ne_provereno': по договору
    (`kontrakt.na_proverke`) это «не проверено», файл идёт дальше, итог товара «готово» не получает. Нет входа или вход сжат — как без ключа: ne_provereno без файла."""
    import shutil
    K = _kontrakt()
    r = _run(tovar, kontekst)
    if r.status != NE_PROVERENO or not (getattr(kontekst, 'dop', None) or {}).get(KLYUCH_DALSHE):
        return r
    try:
        glb = _forma_vhod(tovar, K)
        if _szhatie_glb(glb):
            return r
    except Exception:  # noqa: BLE001 — входа нет или он не читается: отдавать нечего
        return r
    out = tovar.novyj_put('glb_cvet')
    shutil.copyfile(glb, out)
    return K.Rezultat(status=NE_PROSHLA, prichina=f'{POMETKA_DALSHE}: {r.prichina}'[:600], chisla={**(r.chisla or {}), 'polosa': 'ne_provereno', 'bez_korrekcii': True},
                      vyhod={'glb_cvet': out}, vremya_s=r.vremya_s).proverit()


def _run(tovar, kontekst):
    """Шаг «cvet» по договору `kontrakt.py`: вход — `glb_forma` и `rgba` от предыдущих шагов (нет файла → ne_provereno), выход — `glb_cvet` (Б), числа мерки — в паспорт.
    ne_provereno файлов не отдаёт (договор): Б при этом лежит рядом как `cvet-neproverennyj.glb` для глаза, но дальше по конвейеру не идёт.
    Доп. вход из `kontekst.dop`: `chasti` {номер: {mesh, faces, names}}, `views` {номер: [(фото, yaw, el)]}, `rx` {номер: градусы},
    `kadry_tura` — подмена съёмки кадров тура (тесты)."""
    import time
    K = _kontrakt()
    from tools.scout.konveyer import kodom as KD
    if KD.est(tovar):
        return KD.propustit(tovar, 'glb_forma', 'glb_cvet', 'цвет')
    t0 = time.time()
    try:
        glb, foto = _forma_vhod(tovar, K), tovar.fayl('rgba')
    except K.NetFayla as e:
        return K.ne_provereno(str(e))
    dop = getattr(kontekst, 'dop', None) or {}
    # К5.2 P3: есть настоящий `glb_proekciya` (цвет уже согласован с фото на 360°) и стоит ключ `cvet_tolko_merka_posle_proekcii` — цвет только меряем, второго сдвига нет.
    tolko_merka = _rezhim_tolko_merka(tovar, dop)                               # вход — `_forma_vhod`: glb_shvy (дозаливка поверх проекции) или glb_proekciya, иначе glb_forma
    # Канон (директор 11.12, владелец TG 5646): цвет правится ТОЛЬКО по частям, один сдвиг на всю модель запрещён. С ключом `cvet_tolko_po_chastyam` товар без меток частей
    # не трогаем: краска остаётся от генератора, в паспорте «не проверено» с причиной. Без ключа поведение прежнее.
    # Исключение (владелец 13.12, TG 2598, ключ `cvet_odin_cvet_bez_chastej`): на фото один главный цвет — правим только главный материал способом к2.
    if dop.get('cvet_tolko_po_chastyam') and _chasti_tovara(tovar, kontekst) is None:
        net = 'нет меток частей — цвет не правился (только по частям): краска от генератора'
        if not dop.get('cvet_odin_cvet_bez_chastej'):
            return K.ne_provereno(net, vremya_s=round(time.time() - t0, 2))
        try:
            odin, chisla_foto = odin_cvet_na_foto(foto)
            prepyatstvie = _szhatie_glb(glb) and 'вход сжат' or _povorot_uzlov(glb) and 'у файла есть повороты/масштаб узлов — кадр тура не совместить с моделью'
        except Exception as e:  # noqa: BLE001 — сбой чтения ≠ брак товара
            return K.ne_provereno(f'сбой шага цвета: {type(e).__name__}: {str(e)[:160]}', vremya_s=round(time.time() - t0, 1))
        if not odin:
            return K.ne_provereno(f'{net}; на фото не один цвет — нужны части', chisla=chisla_foto, vremya_s=round(time.time() - t0, 2))
        if prepyatstvie:
            return K.ne_provereno(f'{net}; {prepyatstvie}', chisla=chisla_foto, vremya_s=round(time.time() - t0, 2))
        return po_glavnomu_cvetu(tovar, kontekst, glb, foto, pometka='цвет по главному цвету (частей нет)', chisla_foto={**chisla_foto, 'по_главному_цвету': True})
    # Без частей мерка «весь товар одним куском» верна только на одном цвете: на белых ящиках по дереву она сравнивала дерево фото с ящиками модели (ΔE 15 при похожей краске, 13.12).
    if _chasti_tovara(tovar, kontekst) is None:
        try:
            odin, chisla_foto = odin_cvet_na_foto(foto)
        except Exception:  # noqa: BLE001 — фото не прочиталось: дальше шаг сам назовёт сбой
            odin, chisla_foto = True, {}
        if not odin:
            return K.ne_provereno('нет меток частей, а на фото не один цвет: мерить всю модель одним куском нельзя — цвет не правился, краска от генератора', chisla=chisla_foto, vremya_s=round(time.time() - t0, 2))
    out = tovar.novyj_put('glb_cvet')
    tmp = os.path.join(tovar.papka, 'cvet-neproverennyj.glb')
    chasti_tov = _chasti_tovara(tovar, kontekst)
    rol = _rol_tovara(tovar, kontekst)
    import tempfile
    gab_post = None
    try:
        with tempfile.TemporaryDirectory(prefix='cvet-post-') as td:
            try:
                p = _postavlennye(tovar, glb, chasti_tov, td)
            except Exception:  # noqa: BLE001 — не вышло поставить: красим по сырой, как раньше
                p = None
            if p:
                glb, chasti_tov_v, gab_post = p
            else:
                chasti_tov_v = chasti_tov
            rep = vypolnit(glb, foto, tmp, **({'rol': rol} if rol else {}), chasti=chasti_tov_v, views=(dop.get('views') or {}).get(tovar.nomer), rx=float((dop.get('rx') or {}).get(tovar.nomer, 0.0)), tur=dop.get('kadry_tura'), **({'P': {'tolko_merka': True}} if tolko_merka else {}))
    except Exception as e:  # noqa: BLE001 — сбой шага ≠ брак товара: «не проверено» с причиной
        return K.ne_provereno(f'сбой шага цвета: {type(e).__name__}: {str(e)[:160]}', vremya_s=round(time.time() - t0, 1))
    with open(os.path.join(tovar.papka, 'cvet-otchet.json'), 'w', encoding='utf-8') as f:
        json.dump(rep, f, ensure_ascii=False, indent=1, default=str)
    chisla = {**rep['числа'], 'части': [{k: v for k, v in p.items() if k in ('имя', 'статус', 'ΔL', 'ΔE', 'доля')} for p in rep['части']],
              'материалы': [{k: m.get(k) for k in ('части', 'сдвиг', 'обрезано')} for m in rep['материалы']], 'svet_tura': rep['svet_tura'], 'камера': rep['камера'][:2]}
    if rep['статус'] == NE_PROVERENO:
        return K.ne_provereno(rep['причина'] or 'не проверено', chisla=chisla, vremya_s=round(time.time() - t0, 1))
    chisla['po_chastyam'] = bool(chasti_tov)
    if gab_post:
        chisla['po_postavlennoj'] = True
        chisla['gabarit_sm'] = gab_post
    prichina = rep['причина']
    if not chasti_tov:                                                              # З6: частей PartLLM нет — красим одной частью и ЯВНО говорим об этом (модель идёт дальше)
        prichina = f'{prichina}; {_pometka_bez_chastej(tovar)}' if prichina else _pometka_bez_chastej(tovar)
    os.replace(tmp, out)
    status, prichina = proverit_nalezanie(glb, out, rep['статус'], prichina, chisla, chasti_tov_v)
    r = K.Rezultat(status=status, prichina=prichina, chisla=chisla, vyhod={'glb_cvet': out}, vremya_s=round(time.time() - t0, 1))
    return _posle_vorot(r, rep['части'], rol).proverit()


def _posle_vorot(r, chasti: list, rol: str):
    """Крап на отданной краске (З16), потом правило светлой ткани: крап остаётся браком, остальное на светлой обивке может уйти глазу."""
    from tools.scout.konveyer import pyatna as PY                                # З16: крап на отданной краске — пометка «брак», не стоп
    do = r.prichina
    r = PY.vorota(r)
    if r.status == NE_PROSHLA and r.prichina == do:
        glazu = reshaet_glaz(chasti, rol, r.chisla)
        if glazu:
            r.chisla['polosa'] = 'glazom'
            r.prichina = f'{glazu} | {r.prichina}'
    return r


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) < 3:
        print('shag_cvet.py <glb_forma> <фото.rgba.png> <выход.glb> [меш_с_метками faces.npy names.json]')
        return 2
    chasti = {'mesh': a[3], 'faces': a[4], 'names': a[5]} if len(a) >= 6 else None
    rep = vypolnit(a[0], a[1], a[2], chasti=chasti)
    json.dump(rep, open(a[2] + '.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    print(json.dumps({k: rep[k] for k in ('статус', 'причина', 'числа')}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
