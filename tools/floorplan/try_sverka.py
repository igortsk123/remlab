#!/usr/bin/env python3
"""Сверка таблицы комнат /try с вектором plan.v1 — срез С5 плана `try-skvoznoy-02` (§ Правила данных п.8; совет 88; владелец TG 1987).

ТОЛЬКО ЧТЕНИЕ. Берёт таблицу комнат (`komnaty.json` шага `komnaty_tablica.py`: длина / ширина / площадь строки, источник цифры `src`) и вектор комнат ответа
(plan.v1, `levels[0]`) и ПОМЕЧАЕТ расхождения. Таблицу, план и цифры человека не правит, человека не переспрашивает (TG 1987: расхождение цифры человека с вектором — только
пометка). В /try не встроен (встройка — после С1); модель не зовёт, сети и диска, кроме CLI, не касается.

Что помечает (пороги — `try_sverka_rules.json`, П7 — `etazhi/storozh_rules.json`):
  • сторона — длина/ширина строки против сторон комнаты вектора по ВНУТРЕННИМ граням стен (контур комнаты на осях минус полоса полутолщины каждой стены ответа, типовые 0,40/0,15,
    как у П4/П7 сторожа): большая со большей, меньшая с меньшей; расхождение ≥ 0,5 м (совет 88) — пометка. Контур не прямоугольник (доля в охватывающем прямоугольнике ниже порога) — стороны
    не сверяются, причина строкой;
  • площадь — П7 сторожа КАК ЕСТЬ (`f7g`/`_p7g_ref`): q = (площадь по внутренним граням / цифра строки) / медиана того же отношения у ДРУГИХ комнат листа; q вне полосы p7g.band — пометка.
    Комнаты с цифрой < min_label_m2 и балконы по имени — не считаются.
Цифры `src: calc` (посчитаны из других) в сверку не идут (правило данных п.5).

Сопоставление строки таблицы с комнатой вектора — по ПОЛОЖЕНИЮ подписи (как П7, а не по имени): точка подписи листа (сетка 0–1000, `pt` строки) → метры плана привязкой по площадям
(копия `storozh.register`), иначе подгонкой плана к чернилам листа (fit.json наложения). Нет привязки — строки «не сверено: причина», это не «пометок нет».

  python tools/floorplan/try_sverka.py --tablica komnaty.json --plan plan-clean.json [--fit fit.json] [--sheet-px W H] [--total М2] --out sverka.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import sys
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

HERE = Path(__file__).resolve().parent
RULES_PATH = HERE / 'try_sverka_rules.json'
STOROZH_RULES_PATH = HERE / 'etazhi' / 'storozh_rules.json'
UNITS = {'m': 1.0, 'cm': 0.01, 'mm': 0.001, 'ft': 0.3048, 'in': 0.0254}
BAL = ('лодж', 'балкон', 'террас', 'loggia', 'balcon', 'terrace')      # как storozh.BAL
EPS = 1e-9


def _json(p) -> dict:
    return json.loads(Path(p).read_text(encoding='utf-8'))


def rules(path=None) -> dict:
    return _json(path or RULES_PATH)


def storozh_rules(path=None) -> dict:
    return _json(path or STOROZH_RULES_PATH)


def rules_ver(path=None) -> str:
    """Версия правил = sha256 обоих файлов (отметка в sverka.json: по каким правилам считано)."""
    h = hashlib.sha256()
    for p in (path or RULES_PATH, STOROZH_RULES_PATH):
        h.update(Path(p).read_bytes())
    return h.hexdigest()[:12]


def is_balcony(name) -> bool:
    n = (name or '').lower()
    return any(b in n for b in BAL)


def _num(v):
    """Число клетки таблицы (метры / м²) или None: «?», пусто, bool — не число."""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


# ── вектор plan.v1 ─────────────────────────────────────────────────────────────────────────────────────────

def _level0(plan: dict) -> dict:
    lv = (plan or {}).get('levels') or []
    return lv[0] if lv and isinstance(lv[0], dict) else {}


def vector_rooms(plan: dict, k: float = 1.0) -> list:
    """Комнаты уровня 0 с контуром ≥ 3 точек: [{'id','name','area' (заявленная|None),'geom' (м)}] — тот же отбор и порядок, что у `storozh.get_rooms`."""
    out = []
    for r in _level0(plan).get('rooms') or []:
        pg = r.get('polygon') or []
        if len(pg) < 3:
            continue
        g = Polygon([(float(x) * k, float(y) * k) for x, y in pg])
        g = g if g.is_valid else g.buffer(0)
        if g.is_empty:
            continue
        a = r.get('area')
        out.append({'id': r.get('id'), 'name': r.get('name') or '', 'area': float(a) if isinstance(a, (int, float)) else None, 'geom': g})
    return out


def wall_cut(plan: dict, k: float, SR: dict):
    """Объединение полос стен ответа (толщины — p4.wall_thickness_m: наружная/внутренняя по `kind`) или None — как `storozh.wall_cut`."""
    th = SR['p4']['wall_thickness_m']
    strips = []
    for w in _level0(plan).get('walls') or []:
        if not (isinstance(w.get('from'), list) and isinstance(w.get('to'), list)):
            continue
        t = th['exterior'] if w.get('kind') == 'exterior' else th['interior']
        ax, ay, bx, by = float(w['from'][0]) * k, float(w['from'][1]) * k, float(w['to'][0]) * k, float(w['to'][1]) * k
        if math.hypot(bx - ax, by - ay) < 1e-6:
            continue
        strips.append(LineString([(ax, ay), (bx, by)]).buffer(t / 2.0, cap_style=2))
    return unary_union(strips) if strips else None


def inner_shapes(plan: dict, rooms: list, k: float, SR: dict) -> list:
    """Контур каждой комнаты по ВНУТРЕННИМ граням: контур минус полосы стен (как `storozh.inner_areas`, только фигура, не число)."""
    cut = wall_cut(plan, k, SR)
    return [r['geom'] if cut is None else r['geom'].difference(cut) for r in rooms]


def _biggest(g):
    if g.is_empty:
        return None
    if g.geom_type == 'Polygon':
        return g
    parts = [p for p in getattr(g, 'geoms', []) if p.geom_type == 'Polygon' and not p.is_empty]
    return max(parts, key=lambda p: p.area) if parts else None


def storony_vektora(g) -> tuple | None:
    """(большая сторона, меньшая сторона, доля контура в охватывающем прямоугольнике) по минимальному повёрнутому прямоугольнику контура; None — контура нет."""
    p = _biggest(g)
    if p is None or p.area <= 0:
        return None
    rect = p.minimum_rotated_rectangle
    if rect.geom_type != 'Polygon' or rect.area <= 0:
        return None
    pts = list(rect.exterior.coords)
    a = math.hypot(pts[1][0] - pts[0][0], pts[1][1] - pts[0][1])
    b = math.hypot(pts[2][0] - pts[1][0], pts[2][1] - pts[1][1])
    return max(a, b), min(a, b), p.area / rect.area


def wall_shell(plan: dict, k: float):
    """Выпуклая оболочка концов стен ответа +0,3 м (как `storozh.wall_shell`); None — стен нет."""
    pts = []
    for w in _level0(plan).get('walls') or []:
        if isinstance(w.get('from'), list) and isinstance(w.get('to'), list):
            pts += [(float(w['from'][0]) * k, float(w['from'][1]) * k), (float(w['to'][0]) * k, float(w['to'][1]) * k)]
    if len(pts) < 3:
        return None
    return LineString(pts).convex_hull.buffer(0.3)


# ── привязка подписи листа к плану ─────────────────────────────────────────────────────────────────────────

def register(rooms: list, labels: list, sheet_px: tuple, PV: dict) -> dict | None:
    """Пары «подпись ↔ комната той же площади», RANSAC по двум парам (как `storozh.register`), но масштаб ОДИН на обе оси (директор router 30.11:
    независимые оси растягивали лист — nVWykO по Y на 25 %, внизу ошибка до 2,25 м): s — проекция вектора центров на вектор подписей
    (наименьшие квадраты без поворота). labels — [(x, y, площадь)] в ПИКСЕЛЯХ листа. → {'ax','bx','ay','by','n','how'} или None."""
    mdx, mdy = PV['min_sep_dolya'] * sheet_px[0], PV['min_sep_dolya'] * sheet_px[1]
    pairs = []
    for i, (_x, _y, a) in enumerate(labels):
        for j, r in enumerate(rooms):
            if r['area'] is not None and abs(r['area'] - a) <= max(PV['para_tol_abs'], PV['para_tol_rel'] * a):
                pairs.append((i, j))
    if len(pairs) < PV['min_par']:
        return None
    cen = [r['geom'].centroid for r in rooms]
    best = None
    for u in range(len(pairs)):
        for v in range(u + 1, len(pairs)):
            (i1, j1), (i2, j2) = pairs[u], pairs[v]
            if i1 == i2 or j1 == j2:
                continue
            dx, dy = labels[i2][0] - labels[i1][0], labels[i2][1] - labels[i1][1]
            if abs(dx) < mdx or abs(dy) < mdy:
                continue
            s = ((cen[j2].x - cen[j1].x) * dx + (cen[j2].y - cen[j1].y) * dy) / (dx * dx + dy * dy)
            if s <= 0:
                continue
            ax = ay = s
            bx, by = cen[j1].x - ax * labels[i1][0], cen[j1].y - ay * labels[i1][1]
            good = sum(1 for (i, j) in pairs if rooms[j]['geom'].buffer(0.15).contains(Point(ax * labels[i][0] + bx, ay * labels[i][1] + by)))
            if best is None or good > best['n']:
                best = {'ax': ax, 'bx': bx, 'ay': ay, 'by': by, 'n': good, 'how': 'по площадям'}
    if best is None or best['n'] < PV['min_popadanij']:
        return None
    return best


def vyrozhdena(fit: dict | None) -> str | None:
    """Подгонка вырождена («план лёг на кусочек листа», T-20261130-podgonka-vyrozhd, совет 117 § 1)? Читает блок `fit['vyrozhd']`, который кладёт ОДНА функция
    `etazhi/podgonka.py:proverit` (признак и вторая попытка — только там; здесь не считается). → причина строкой или None (блока нет / исправлена второй попыткой)."""
    v = fit.get('vyrozhd') if isinstance(fit, dict) else None
    if isinstance(v, dict) and v.get('itog') == 'vyrozhdena':
        return str(v.get('prichina') or 'подгонка плана к листу вырождена')
    return None


def fit_T(fit: dict | None, PV: dict) -> dict | None:
    """Пиксель листа → метры плана по fit.json наложения (масштаб px на единицу плана, сдвиг), если подгонка надёжна (доля точек в 3 px), без отражения по Y. Иначе None.
    Вырожденная подгонка (`vyrozhdena`: вторая попытка тоже не легла) — None: по положению молчат все, кто читает эту функцию (в т. ч. ДК «нарисована другая квартира»)."""
    if not isinstance(fit, dict) or fit.get('found') != 'fit' or fit.get('flipy') or fit.get('rot_deg'):
        return None
    if vyrozhdena(fit):
        return None
    s, sh = fit.get('scale_px_per_unit_cm'), fit.get('shift_px')
    if not (isinstance(s, (int, float)) and s > 0 and isinstance(sh, (list, tuple)) and len(sh) == 2):
        return None
    if (fit.get('inliers_share_le_3px') or 0) < PV['fit_min_doli_3px']:
        return None
    s_m = float(s) * 100.0                                  # px на метр плана (единицы подгонки — см)
    return {'ax': 1.0 / s_m, 'bx': -float(sh[0]) / s_m, 'ay': 1.0 / s_m, 'by': -float(sh[1]) / s_m, 'how': 'по чернилам'}


# ── П7 как есть ────────────────────────────────────────────────────────────────────────────────────────────

def p7_norma(rr: list, P7: dict) -> tuple:
    """Копия `storozh._p7g_ref`: rr — [{'j','имя','цифра','а'}]. → (qmap {j: q}, elig, как)."""
    elig = [r for r in rr if not is_balcony(r['имя']) and r['цифра'] >= P7['min_label_m2'] and P7['sanity'][0] <= r['а'] <= P7['sanity'][1]]
    if len(elig) >= P7['min_rooms_for_median']:
        pool = float(statistics.median([r['а'] for r in elig]))
        qmap = {}
        for r in rr:
            if r in elig:           # leave-one-out: медиана ДРУГИХ комнат листа
                qmap[r['j']] = r['а'] / float(statistics.median([o['а'] for o in elig if o is not r]))
            else:
                qmap[r['j']] = r['а'] / pool
        return qmap, elig, 'медиана остальных комнат листа'
    return {r['j']: r['а'] / P7['glob_median'] for r in rr}, elig, 'общая медиана'


# ── сверка ─────────────────────────────────────────────────────────────────────────────────────────────────

def _fm(v) -> str:
    return ('%.2f' % v).rstrip('0').rstrip('.').replace('.', ',')


def privyazka(tablica: dict, plan: dict, *, sheet_px=None, fit: dict | None = None, total: float | None = None, R: dict | None = None,
              SR: dict | None = None, dlya: str = 'nomera') -> dict:
    """Точки подписей строк таблицы → метры плана: ОДНА привязка для сверки С5 (`sverit`) и номеров комнат (`etazhi/nomera.py`, совет 96 ❓2).
    → {'prichina': почему не привязать|None, 'k', 'rooms' (`vector_rooms`), 'zamechanie', 'L' [(строка, x_px, y_px, площадь листа|None)] без общей,
    'obsh' {номера строк — подпись равна общей площади}, 'T' (привязка|None), 'pts' {номер строки: Point в метрах}, 'svoi' — подписи в пределах плана,
    'vyrozhdena' — причина, если подгонка по чернилам вырождена (`vyrozhdena(fit)`), иначе None}.
    Вырожденная подгонка (совет 117 § 1): по чернилам НЕ берётся; `dlya='nomera'` (по умолчанию: сверка номеров, имена, положение правок через неё) — запасная привязка по площадям
    остаётся, `how = «по площадям (подгонка вырождена)»`; `dlya='polozhenie'` (пометки С5 по положению) — по площадям не подставляется, T = None. Нет и её — T = None, причина названа.
    Чистая функция: входы не меняет."""
    R, SR = R or rules(), SR or storozh_rules()
    PV = R['privyazka']
    stroki = [r for r in (tablica or {}).get('stroki') or [] if isinstance(r, dict)]
    units = (plan or {}).get('units') or 'm'
    k = UNITS.get(units)
    o = {'prichina': None, 'k': k, 'rooms': [], 'zamechanie': None, 'L': [], 'obsh': set(), 'T': None, 'pts': {}, 'svoi': [], 'vyrozhdena': None}
    if k is None:
        o['prichina'] = 'единицы плана неизвестны: %r' % (units,)
        return o
    rooms = vector_rooms(plan, k)
    o['rooms'] = rooms
    if not rooms:
        o['prichina'] = 'в векторе нет комнат'
        return o
    sw, sh = (float(sheet_px[0]), float(sheet_px[1])) if sheet_px else (1000.0, 1000.0)
    if not sheet_px:
        o['zamechanie'] = 'размер листа не задан — лист считаем квадратным'

    # подписи: строки с точкой на листе (сетка 0–1000 → пиксели)
    if total is None:
        total = _num(((tablica or {}).get('obshchaya') or {}).get('ploshchad', {}).get('znach'))
    L = []                                          # [(строка, x_px, y_px, площадь листа|None)]
    for r in stroki:
        pt = r.get('pt')
        if not (isinstance(pt, (list, tuple)) and len(pt) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in pt)):
            continue
        pp = (r.get('ploshchad') or {}).get('plan')
        L.append((r, float(pt[0]) * sw / 1000.0, float(pt[1]) * sh / 1000.0, _num(pp.get('znach')) if isinstance(pp, dict) else None))
    obsh = set()                                    # подпись = общая площадь объявления — не комната (storozh.drop_total_labels, labels_total_not_room)
    LT = SR.get('labels_total_not_room') or {}
    if LT.get('enabled') and total:
        tl = max(float(LT.get('tol_abs', 0.15)), float(LT.get('tol_rel', 0.03)) * total)
        kand = {r['nomer'] for (r, _x, _y, a) in L if a is not None and abs(a - total) <= tl}
        if kand and sum(1 for (_r, _x, _y, a) in L if a is not None) - len(kand) >= int(LT.get('min_others', 2)):
            obsh = kand
    L = [t for t in L if t[0]['nomer'] not in obsh]
    lab_area = [(x, y, a) for (_r, x, y, a) in L if a is not None]

    # наложение по чернилам ПЕРВЫМ, если оно точное (доля точек стен в 3 px ≥ fit_pervym_doli_3px); иначе по площадям; нет — наложение с порогом надёжности
    vyr = vyrozhdena(fit)
    o['vyrozhdena'] = vyr
    Tf = fit_T(fit, PV)                                     # вырождена → None
    T = Tf if Tf and (fit.get('inliers_share_le_3px') or 0) >= PV['fit_pervym_doli_3px'] else None
    if T is None and len(lab_area) >= 1 and not (vyr and dlya == 'polozhenie'):
        T = register(rooms, lab_area, (sw, sh), PV)
        if T is not None and vyr:
            T = dict(T, how='по площадям (подгонка вырождена)')
    if T is None:
        T = Tf
    o.update(L=L, obsh=obsh, T=T)
    if T is None:
        o['prichina'] = ('подгонка плана к листу вырождена (%s), по площадям не привязать' % vyr if vyr and dlya == 'nomera' else
                         'подгонка плана к листу вырождена (%s): по положению не проверяем' % vyr if vyr else
                         'нет привязки подписей к плану (по площадям — меньше 3 пар, по чернилам — подгонка ненадёжна или не дана)')
        return o

    # свои подписи: чужие (соседняя квартира на листе) не сверяем
    uni = unary_union([r['geom'] for r in rooms]).buffer(R['chuzhaya_m'])
    shell = wall_shell(plan, k)
    if shell is not None:
        uni = unary_union([uni, shell])
    pts = {}
    for (r, x, y, _a) in L:
        pts[r['nomer']] = Point(T['ax'] * x + T['bx'], T['ay'] * y + T['by'])
    o['pts'] = pts
    o['svoi'] = [(r, x, y, a) for (r, x, y, a) in L if uni.contains(pts[r['nomer']])]
    return o


def sverit(tablica: dict, plan: dict, *, sheet_px=None, fit: dict | None = None, total: float | None = None, R: dict | None = None, SR: dict | None = None) -> dict:
    """Таблица комнат + plan.v1 → пометки (`sverka.json`). Чистая функция: входы не меняет.
    sheet_px — (W, H) листа в пикселях (для привязки; нет — считаем лист квадратным и пишем это); fit — fit.json наложения (запасная привязка);
    total — общая площадь объявления: подпись листа, равная ей, — не комната (как у сторожа); нет — общая из таблицы."""
    R, SR = R or rules(), SR or storozh_rules()
    P7 = SR['p7g']
    stroki = [r for r in (tablica or {}).get('stroki') or [] if isinstance(r, dict)]
    out = {'versiya': 1, 'pravila': rules_ver(), 'privyazka': None, 'stroki': [], 'pometki': [], 'ne_sverino': [], 'p7': None, 'itog': None}

    def vse_ne_sverino(prichina: str):
        for r in stroki:
            out['stroki'].append({'nomer': r.get('nomer'), 'nazvanie': r.get('nazvanie'), 'komnata': None, 'storony': None, 'ploshchad': None, 'pometki': [],
                                  'ne_sverino': [prichina]})
            out['ne_sverino'].append({'nomer': r.get('nomer'), 'prichina': prichina})
        out['itog'] = _itog(out, len(stroki))
        return out

    pv = privyazka(tablica, plan, sheet_px=sheet_px, fit=fit, total=total, R=R, SR=SR, dlya='polozhenie')     # пометки по положению: на вырожденной подгонке молчат (совет 117 § 1)
    k, rooms = pv['k'], pv['rooms']
    if k is None or not rooms:
        return vse_ne_sverino(pv['prichina'])
    if pv['zamechanie']:
        out['privyazka_zamechanie'] = pv['zamechanie']
    T = pv['T']
    out['privyazka'] = {'kak': T['how'] if T else ('вырождена' if pv['vyrozhdena'] else 'не привязать'), 'par': T.get('n') if T else None}
    if T is None:
        return vse_ne_sverino(pv['prichina'])
    obsh, pts, svoi = pv['obsh'], pv['pts'], pv['svoi']

    # комната ↔ подпись: подпись в комнате (+0,15 м); в комнате несколько — ближе по значению к заявленной площади (иначе к внутренней), как room_ratios
    shapes = inner_shapes(plan, rooms, k, SR)
    ia = [float(g.area) for g in shapes]
    okno = R['okno_podpisi_m']
    by = {}
    for (r, _x, _y, a) in svoi:
        for j, rm in enumerate(rooms):
            if rm['geom'].buffer(okno).contains(pts[r['nomer']]):
                by.setdefault(j, []).append((r, a))
    vybor = {}                                      # j → (строка, площадь листа)
    for j, vs in by.items():
        ref = rooms[j]['area'] if rooms[j]['area'] is not None else ia[j]
        vybor[j] = min(vs, key=lambda t: (abs(t[1] - ref) if t[1] is not None else float('inf')))
    stroka_j = {}                                   # номер строки → j (одна строка — одна комната: первая из подходящих)
    for j, (r, _a) in sorted(vybor.items()):
        stroka_j.setdefault(r['nomer'], j)

    # П7: по строкам с цифрой листа (посчитанные `calc` не идут)
    rr = []
    for j, (r, _a) in sorted(vybor.items()):
        pl = r.get('ploshchad') or {}
        z = _num(pl.get('znach'))
        if z is None or z <= 0 or pl.get('src') == 'calc':
            continue
        rr.append({'j': j, 'имя': rooms[j]['name'], 'цифра': z, 'а': ia[j] / z, 'nomer': r['nomer']})
    n_lab = len(rr)
    p7 = None
    qmap, elig = {}, []
    if n_lab >= R['min_podpisey_p7']:
        qmap, elig, kak = p7_norma(rr, P7)
        lo, hi = P7['band']['lo'], P7['band']['hi']
        vne = [r for r in elig if not lo <= qmap[r['j']] <= hi]
        p7 = {'kak': kak, 'proveryeno': len(elig), 'vne': [r['nomer'] for r in vne], 'polosa': [lo, hi],
              'qmap': {str(j): round(q, 4) for j, q in qmap.items()}}
    out['p7'] = p7
    elig_nomera = {r['nomer'] for r in elig}

    # строки
    tol = float(R['storona_m'])
    prm = float(R['pryamougolnost_min'])
    svoi_nomera = {r['nomer'] for (r, *_rest) in svoi}
    for r in stroki:
        nom = r.get('nomer')
        row = {'nomer': nom, 'nazvanie': r.get('nazvanie'), 'komnata': None, 'storony': None, 'ploshchad': None, 'pometki': [], 'ne_sverino': []}
        j = stroka_j.get(nom)
        if r.get('pt') is None:
            row['ne_sverino'].append('нет подписи на листе (строка из текста человека)')
        elif nom in obsh:
            row['ne_sverino'].append('подпись равна общей площади — не комната')
        elif nom not in pts:
            row['ne_sverino'].append('точка подписи не прочитана')
        elif nom not in svoi_nomera:
            row['ne_sverino'].append('подпись вне плана ответа (чужая квартира на листе или комната потеряна)')
        elif j is None:
            row['ne_sverino'].append('подпись не попала ни в одну комнату вектора')
        if j is not None:
            sv = storony_vektora(shapes[j])
            row['komnata'] = {'id': rooms[j]['id'], 'imya': rooms[j]['name'], 'vnutr_m2': round(ia[j], 3),
                              'storony_m': [round(sv[0], 3), round(sv[1], 3)] if sv else None, 'pryamougolnost': round(sv[2], 3) if sv else None}
            # стороны
            st = {}
            for pole, idx in (('dlina', 0), ('shirina', 1)):
                c = r.get(pole) or {}
                z = _num(c.get('znach'))
                if z is None or c.get('src') == 'calc':
                    st[pole] = {'sverino': False, 'prichina': 'в таблице нет числа' if z is None else 'посчитано, не напечатано'}
                    continue
                if sv is None:
                    st[pole] = {'sverino': False, 'prichina': 'у комнаты вектора нет контура'}
                    continue
                if sv[2] < prm:
                    st[pole] = {'sverino': False, 'prichina': 'контур не прямоугольник (%d %% охватывающего)' % round(100 * sv[2]), 'tablica': z, 'vektor': round(sv[idx], 3)}
                    continue
                d = abs(z - sv[idx])
                m = d >= tol - EPS
                st[pole] = {'sverino': True, 'tablica': z, 'vektor': round(sv[idx], 3), 'raznica_m': round(d, 3), 'src': c.get('src'), 'pometka': m}
                if m:
                    row['pometki'].append('storona_' + pole)
                    out['pometki'].append({'vid': 'storona', 'pole': pole, 'nomer': nom, 'nazvanie': r.get('nazvanie'), 'komnata_plana': rooms[j]['id'],
                                           'tablica': z, 'vektor': round(sv[idx], 3), 'raznica_m': round(d, 3), 'src': c.get('src'),
                                           'tekst': '%s в таблице %s м, на плане %s м (расходится на %s м)' % ('длина' if pole == 'dlina' else 'ширина', _fm(z), _fm(sv[idx]), _fm(d))})
            row['storony'] = st
            # площадь (П7)
            pl = r.get('ploshchad') or {}
            z = _num(pl.get('znach'))
            if z is None or pl.get('src') == 'calc':
                row['ploshchad'] = {'sverino': False, 'prichina': 'в таблице нет напечатанной площади' if z is None else 'посчитано, не напечатано'}
            elif p7 is None:
                row['ploshchad'] = {'sverino': False, 'prichina': 'П7 не считается: подписей с цифрой меньше %d' % R['min_podpisey_p7'], 'tablica': z, 'vnutr_m2': round(ia[j], 3)}
            elif nom not in elig_nomera:
                pr = 'балкон/лоджия по имени' if is_balcony(rooms[j]['name']) else ('цифра меньше %g м²' % P7['min_label_m2'] if z < P7['min_label_m2'] else 'отношение вне «здравых» пределов')
                row['ploshchad'] = {'sverino': False, 'prichina': 'вне П7: ' + pr, 'tablica': z, 'vnutr_m2': round(ia[j], 3), 'q': round(qmap[j], 3) if j in qmap else None}
            else:
                q = qmap[j]
                m = not (P7['band']['lo'] <= q <= P7['band']['hi'])
                row['ploshchad'] = {'sverino': True, 'tablica': z, 'vnutr_m2': round(ia[j], 3), 'q': round(q, 3), 'src': pl.get('src'), 'pometka': m}
                if m:
                    row['pometki'].append('ploshchad_p7')
                    out['pometki'].append({'vid': 'ploshchad', 'nomer': nom, 'nazvanie': r.get('nazvanie'), 'komnata_plana': rooms[j]['id'], 'tablica': z,
                                           'vektor': round(ia[j], 3), 'q': round(q, 3), 'src': pl.get('src'),
                                           'tekst': 'площадь в таблице %s м², на плане %s м² (%s от нормы листа)' % (_fm(z), _fm(ia[j]), _fm(q))})
        for pr in row['ne_sverino']:
            out['ne_sverino'].append({'nomer': nom, 'prichina': pr})
        out['stroki'].append(row)
    out['itog'] = _itog(out, len(stroki))
    return out


def _itog(out: dict, n_strok: int) -> dict:
    storon = sum(1 for r in out['stroki'] for v in (r.get('storony') or {}).values() if v.get('sverino'))
    ploshch = sum(1 for r in out['stroki'] if (r.get('ploshchad') or {}).get('sverino'))
    return {'strok': n_strok, 'strok_s_komnatoj': sum(1 for r in out['stroki'] if r.get('komnata')), 'storon_sverino': storon, 'ploshchadej_sverino': ploshch,
            'pometok': len(out['pometki']), 'pometok_storon': sum(1 for p in out['pometki'] if p['vid'] == 'storona'),
            'pometok_ploshchadi': sum(1 for p in out['pometki'] if p['vid'] == 'ploshchad'), 'est_sverennoe': (storon + ploshch) > 0}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Сверка таблицы комнат /try с вектором plan.v1 (только пометки)')
    ap.add_argument('--tablica', required=True, help='komnaty.json')
    ap.add_argument('--plan', required=True, help='plan-clean.json (plan.v1)')
    ap.add_argument('--fit', help='fit.json наложения (запасная привязка; из него же размер листа)')
    ap.add_argument('--sheet-px', nargs=2, type=float, metavar=('W', 'H'))
    ap.add_argument('--total', type=float, help='общая площадь объявления, м²')
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    fit = _json(a.fit) if a.fit else None
    sheet = tuple(a.sheet_px) if a.sheet_px else (tuple(fit['sheet_px']) if fit and fit.get('sheet_px') else None)
    res = sverit(_json(a.tablica), _json(a.plan), sheet_px=sheet, fit=fit, total=a.total)
    Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print('пометок %d · сверено строк %d из %d · привязка: %s' % (res['itog']['pometok'], res['itog']['strok_s_komnatoj'], res['itog']['strok'], (res['privyazka'] or {}).get('kak')))
    return 0


if __name__ == '__main__':
    sys.exit(main())
