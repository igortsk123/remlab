"""Край балкона/лоджии тонкой линией — не «выдуманная» стена (T-20261207-04 (в); бриф п. 5).

ЗАЧЕМ. Ограждение балкона на листе — тонкая светлая черта: замер наложения (`vetka_fit`) такой стене пишет «выдуманная»/«неполная», хотя стена лежит на своей линии.
Здесь такая стена получает СВОЙ класс `horoshij.KRAJ_BALKONA` в walls.csv и свой цвет на кадре; мерка «хороший» её не штрафует и в плюс не засчитывает.
Класс только при ПОДТВЕРЖДЕНИИ линии на листе (не «балкон — значит можно»): стена у уличной комнаты, по виду ограждение (`sudya_balkony.vidy_sten`), и тонкая линия
под ней не меньше чем на `dolya_a` длины (`sudya_balkony.po_balkonu` — то же правило, что у судьи наложения; своего детектора нет). Выдуманная или сдвинутая стена
не проходит. Оговорка: сдвиг на соседнюю черту двойного ограждения (8–15 см) от самого ограждения не отличается.

Выключатель — `rules/kraj_balkona.json` (`vkl_kraj_balkona`, по умолчанию ВЫКЛ)."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import cv2
import numpy as np

import horoshij as HOR
import sudya_balkony as SB
import sudya_nezavisimyj as SN

HERE = Path(__file__).resolve().parent
NE_PRINYATYE = ('выдуманная', 'неполная')
CVET = (30, 100, 150)                                   # BGR, коричневый: у замера такого цвета нет
SHRIFT = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'


def load_rules(path=None) -> dict:
    return json.loads(Path(path or HERE / 'rules' / 'kraj_balkona.json').read_text(encoding='utf-8'))


def podtverzhdennye(plan: dict, g: np.ndarray, fit: dict, klassy: dict) -> dict:
    """{id стены: (p0, p1) в px листа} — непринятые замером стены, под которыми на листе есть тонкая линия ограждения. klassy — {id: класс} из walls.csv.
    Стена с неуникальным id (несколько этажей) не трогается: неизвестно, чья это строка замера."""
    kand = {str(i) for i, k in klassy.items() if k in NE_PRINYATYE}
    if not kand:
        return {}
    cfg, R = SB.load_rules(), SN.load_rules()
    S, s = SN.steny_px(plan, fit, R)
    bez_okon = dict(plan, levels=[dict(lv, openings=[]) for lv in plan.get('levels') or []])      # без «наружная стена из окон — тоже ограждение»: только у уличной комнаты
    vidy, maski = SB.vidy_sten(bez_okon, cfg), SN.Maski(g, R)
    ids = [str(st['id']) for st in S]
    out = {}
    for st in S:
        i = str(st['id'])
        vid = vidy.get(st['id']) or {}
        if i not in kand or ids.count(i) != 1 or not vid.get('ograzhdenie'):
            continue
        alt = SB.po_balkonu(plan, st, S, s, vid, maski, cfg, R)
        if alt is not None and float(alt[1].mean()) >= cfg['dolya_a']:
            out[i] = (st['p0'], st['p1'])
    return out


def _podpis(W: int, n: int) -> np.ndarray:
    from PIL import Image, ImageDraw, ImageFont
    pil = Image.new('RGB', (W, 24), (255, 255, 255))
    d = ImageDraw.Draw(pil)
    try:
        font = ImageFont.truetype(SHRIFT, 14)
    except OSError:
        font = ImageFont.load_default()
    d.rectangle((6, 9, 30, 14), fill=CVET[::-1])
    d.text((36, 4), 'край балкона по тонкой линии листа: %d (не штраф)' % n, fill=(0, 0, 0), font=font)
    return cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)


def pometit(papka, plan: dict, g: np.ndarray, fit: dict) -> list:
    """Замер в папке `papka` (walls.csv + overlay.png по листу g и привязке fit): подтверждённым стенам — класс края балкона и свой цвет. → [id].
    Кадр не того размера, что лист, — ValueError и ничего не меняется (числа и картинка не должны расходиться)."""
    papka = Path(papka)
    with (papka / 'walls.csv').open(encoding='utf-8', newline='') as f:
        r = csv.DictReader(f)
        polya, stroki = r.fieldnames, list(r)
    nashi = podtverzhdennye(plan, g, fit, {x['стена']: x['класс'] for x in stroki if x.get('длина_px')})
    if not nashi:
        return []
    kadr = cv2.imread(str(papka / 'overlay.png'), cv2.IMREAD_COLOR)
    if kadr is None or kadr.shape[1] != g.shape[1] or kadr.shape[0] < g.shape[0]:
        raise ValueError('кадр наложения не того размера, что лист')
    sdvig = np.array([0, kadr.shape[0] - g.shape[0]])                       # сверху кадра — шапка замера
    for p0, p1 in nashi.values():
        a, b = (np.round(p).astype(int) + sdvig for p in (p0, p1))
        cv2.line(kadr, (int(a[0]), int(a[1])), (int(b[0]), int(b[1])), CVET, 3)
    for x in stroki:
        if x['стена'] in nashi and x.get('длина_px'):
            x['класс'] = HOR.KRAJ_BALKONA
    with (papka / 'walls.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=polya, lineterminator='\n')
        w.writeheader()
        w.writerows(stroki)
    cv2.imwrite(str(papka / 'overlay.png'), np.vstack([_podpis(kadr.shape[1], len(nashi)), kadr]))
    return sorted(nashi)
