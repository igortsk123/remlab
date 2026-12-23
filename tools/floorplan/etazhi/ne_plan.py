#!/usr/bin/env python3
"""«Это не план» для /try (T-try-ne-plan, ответы советника 96 и 97; решение владельца TG 2253–2262). Правила — `rules/ne-plan.json` (с `_why`).

Два голоса, отказ только по двум:
  КОД    — ступень 0 «похоже, не план» (OpenCV: нет каркаса стен И много мелких знаков) и признак «фото» ред.5 из `kachestvo_lista` (если он есть);
  ЧИТАТЕЛЬ — поле `plan` ответа `labels7-try`: yes | no | unsure (+ `kind`, `what`).
Отказ = КОД говорит «не план» И (читатель сказал «нет» ИЛИ чтение пустое: 0 комнат, 0 размеров, 0 площадей). Одно без другого — не отказ, строка в журнал
задания (для мерки). «Не уверен» читается как план — отказа по нему нет. Второй путь (читатель «нет» + kind экран/документ/карта/фото комнаты, без кода) —
выключатель `kind_refusal.enabled` в правилах (ВКЛ с 29.11, решение советника 105; откат — false).

Признаки ступени 0 (картинка ≤ 1200 точек, ≈ 0,2 с на ядро), точно как у советника (plan96.py + plan96b.py):
  frame      — охват самого большого связного куска чернил (Оцу, проёмы до 1 % стороны заделаны) по меньшей из двух осей;
  frame_fill — доля чернил в прямоугольнике этого куска;
  char_share — доля чернил (по фону, как в plan96.py) в мелких кусках (< 3 % стороны) — «буквы».
Две «чернильные» маски нарочно разные: пороги подобраны советником на таких же (frame — по Оцу, char_share — по фону); одну маску не подставлять.
Чистые функции без сети и диска, кроме `rules()` (читает JSON рядом) и `kod_govorit()` (kachestvo_lista).
"""
from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.path.join(HERE, 'rules', 'ne-plan.json')
SIDE = 1200.0
PLAN_VALUES = ('yes', 'no', 'unsure')


def rules(path: str | None = None) -> dict:
    with open(path or RULES_PATH, encoding='utf-8') as f:
        return json.load(f)


# ───────────────────────── ступень 0: признаки и «похоже, не план» ─────────────────────────

def _prep(bgr, strip, strip_fn):
    import cv2
    h0, w0 = bgr.shape[:2]
    s = min(1.0, SIDE / max(h0, w0))
    if s < 1.0:
        bgr = cv2.resize(bgr, (int(round(w0 * s)), int(round(h0 * s))), interpolation=cv2.INTER_AREA)
    if strip_fn is not None:
        bgr, _ = strip_fn(bgr, strip)
    return bgr


def ne_plan_features(bgr, strip=None, strip_fn=None) -> dict:
    """→ {'frame', 'frame_fill', 'char_share'}. strip/strip_fn — срез чёрных полей как у features() (kachestvo_lista.strip_dark_bars + rules.border_strip)."""
    import cv2
    import numpy as np
    bgr = _prep(bgr, strip, strip_fn)
    g0 = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    h, w = g0.shape
    S = max(h, w)

    # char_share — как plan96.py: чернила по фону (закрытие большим ядром), доля в мелких связных кусках
    k = max(15, int(0.03 * S)) | 1
    bg = cv2.morphologyEx(g0, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))).astype(np.float32)
    ink_bg = ((bg - g0.astype(np.float32)) > np.maximum(40.0, 0.25 * bg)).astype(np.uint8)
    n_bg = int(ink_bg.sum())
    if n_bg < 200:
        char_share = 0.0
    else:
        _, _, st, _ = cv2.connectedComponentsWithStats(ink_bg, 8)
        ext = np.maximum(st[1:, cv2.CC_STAT_WIDTH], st[1:, cv2.CC_STAT_HEIGHT])
        area = st[1:, cv2.CC_STAT_AREA].astype(np.float64)
        char_share = float(area[ext < 0.03 * S].sum() / n_bg)

    # frame, frame_fill — как plan96b.py: сперва обрезать однотонные поля, чернила по Оцу
    gray = g0
    nz = cv2.findNonZero((cv2.absdiff(gray, np.full_like(gray, int(np.median(gray)))) > 25).astype(np.uint8))
    if nz is not None:
        x, y, ww, hh = cv2.boundingRect(nz)
        if ww * hh < 0.6 * gray.size and ww > 50 and hh > 50:
            gray = gray[y:y + hh, x:x + ww]
    h, w = gray.shape
    S2 = max(h, w)
    t, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    ink = (gray < min(t, 200)).astype(np.uint8)
    if int(ink.sum()) < 200:
        frame, frame_fill = 0.0, 1.0
    else:
        g = max(3, int(0.01 * S2)) | 1
        ink_c = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((g, g), np.uint8))
        nn, _, st, _ = cv2.connectedComponentsWithStats(ink_c, 8)
        if nn > 1:
            i = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
            bw, bh, a = st[i, cv2.CC_STAT_WIDTH], st[i, cv2.CC_STAT_HEIGHT], st[i, cv2.CC_STAT_AREA]
            frame = min(bw / float(w), bh / float(h))
            frame_fill = a / float(bw * bh)
        else:
            frame, frame_fill = 0.0, 1.0
    return {'frame': round(float(frame), 3), 'frame_fill': round(float(frame_fill), 3), 'char_share': round(char_share, 3)}


def not_plan_like(f: dict, rule: dict | None = None) -> tuple[bool, str]:
    """→ (bool, слова). f — результат ne_plan_features; rule — rules['not_plan_like']."""
    r = rule or rules()['not_plan_like']
    no_frame = f['frame'] < r['max_frame'] or f['frame_fill'] > r['min_frame_fill']
    ok = bool(no_frame and f['char_share'] >= r['min_char_share'])
    why = ('похоже, не план: каркаса стен нет (охват %s, пустота %s) и много мелких знаков (%s%% чернил; граница %s%%)' % (
        f['frame'], f['frame_fill'], round(100 * f['char_share']), round(100 * r['min_char_share']))) if ok else ''
    return ok, why


def flags_info(bgr, strip=None, strip_fn=None) -> list:
    """Для `kachestvo_lista.classify_image` (один вызов): [{'key': 'not_plan_like', 'kind': 'info', 'why': …}] или []. Справка, на вердикт не влияет."""
    R = rules()['not_plan_like']
    ok, why = not_plan_like(ne_plan_features(bgr, strip, strip_fn), R)
    return [{'key': 'not_plan_like', 'kind': R['kind'], 'why': why}] if ok else []


def kod_govorit(bgr) -> dict:
    """Голос КОДА по картинке листа: {'ne_plan': bool, 'photo': bool, 'why': слова}. «Фото» — флаг `photo_flag_key` из kachestvo_lista (ред.5; в main его нет —
    тогда молчит). Бросает исключение при сбое чтения — вызывающий решает (try_etazhi: сбой кода ≠ отказ)."""
    import importlib
    K = importlib.import_module('kachestvo_lista')
    d = K.classify_image(bgr, K.load_rules())
    keys = {x['key']: x for x in d['flags']}
    ne = 'not_plan_like' in keys
    photo = rules().get('photo_flag_key') in keys
    why = '; '.join(x['why'] for k, x in keys.items() if k in ('not_plan_like', rules().get('photo_flag_key')))
    return {'ne_plan': ne, 'photo': photo, 'why': why}


# ───────────────────────── ответ читателя: plan / kind / what ─────────────────────────

def chitatel_plan(l6: dict | None, R: dict | None = None) -> dict:
    """Ответ читателя `labels7-try` → {'plan': yes|no|unsure (после нормализации), 'plan_raw', 'kind', 'what', 'zhurnal': [строки]}.
    Нет ключа `plan` (старый ответ, сбой) → «да»; значение не из трёх → «не уверен»; «нет» при kind из положительных (`positive_kinds`) → «не уверен»."""
    R = R or rules()
    l6 = l6 or {}
    raw = l6.get('plan') if isinstance(l6, dict) else None
    kind = l6.get('kind') if isinstance(l6.get('kind'), str) else None
    what = str(l6.get('what'))[:120] if l6.get('what') is not None else None
    zh = []
    if 'plan' not in l6:
        plan = 'yes'
    else:
        v = raw.strip().lower() if isinstance(raw, str) else None
        plan = v if v in PLAN_VALUES else 'unsure'
        if v not in PLAN_VALUES:
            zh.append('читатель: plan=%r не из трёх значений → «не уверен»' % (raw,))
    if plan == 'no' and kind in R['positive_kinds']:
        zh.append('читатель: plan=no при kind=%s (противоречие) → «не уверен»' % kind)
        plan = 'unsure'
    return {'plan': plan, 'plan_raw': raw, 'kind': kind, 'what': what, 'zhurnal': zh}


def chtenie_pustoe(l6: dict | None) -> bool:
    """0 комнат, 0 размеров, 0 площадей (totals) в ответе читателя."""
    l6 = l6 or {}
    return not any(isinstance(l6.get(k), list) and l6.get(k) for k in ('rooms', 'dims', 'totals'))


def reshenie(kod: dict | None, chit: dict, l6: dict | None, R: dict | None = None, partner: bool = False) -> dict:
    """КОД + ЧИТАТЕЛЬ → {'otkaz': bool, 'put': 'kod+chitatel' | 'kind' | 'partner' | None, 'zhurnal': [строки для мерки]}.
    kod — результат `kod_govorit` или None (код не отработал / ответа читателя нет — отказа не бывает: нет двух голосов).
    `partner` — задание партнёра API (`trial_jobs.partner_id`): «нет» читателя — отказ одним голосом (`partner_refusal`, TG 4851 ❓306;
    отказ партнёру не списывается). «Не уверен» и «нет» при положительном kind (`chitatel_plan`) не отказывают и здесь."""
    R = R or rules()
    zh = list(chit.get('zhurnal') or [])
    kod_ne = bool(kod and (kod.get('ne_plan') or kod.get('photo')))
    net = chit['plan'] == 'no'
    pr = R.get('partner_refusal') or {}
    if partner and pr.get('enabled') and net:
        zh.append('партнёр: читатель no (kind=%s) → отказ одним голосом (код: %s)' % (chit.get('kind'), 'не план' if kod_ne else 'план' if kod else 'нет'))
        return {'otkaz': True, 'put': 'partner', 'zhurnal': zh}
    pusto = chtenie_pustoe(l6) and l6 is not None
    if kod_ne and (net or pusto):
        return {'otkaz': True, 'put': 'kod+chitatel', 'zhurnal': zh}
    ke = R['kind_refusal']
    if ke.get('enabled') and net and chit.get('kind') in ke['kinds']:
        zh.append('второй путь: читатель no + kind=%s → отказ (код: %s)' % (chit['kind'], 'не план' if kod_ne else 'план'))
        return {'otkaz': True, 'put': 'kind', 'zhurnal': zh}
    if kod_ne != net:                                        # расхождение — не отказ, строка для мерки
        zh.append('расхождение: код %s, читатель plan=%s kind=%s — не отказ' % ('«не план»' if kod_ne else '«план»', chit['plan'], chit.get('kind')))
    return {'otkaz': False, 'put': None, 'zhurnal': zh}
