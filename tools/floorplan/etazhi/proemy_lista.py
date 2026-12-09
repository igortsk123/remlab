#!/usr/bin/env python3
"""Проёмы по значкам листа (T-20261202-1; замечания владельца с сайта 9000006 и 9000008, /try этажи). Три общих правила, без ID листов и стен;
выключатели и пороги — `proemy_lista.json` (у каждого `_why`), строки реестра — `tools/scout/rules/rule-registry.json` (`try_rules`).

  1. `arka_ne_dver` — «нет такого же значка, как у остальных дверей этого листа — двери нет (арка, проход)» (9000006). Мера — чернила листа: у внутренней
     двери ищем дугу створки (четверть окружности радиусом = ширина двери от петли; контраст дуги против колец-фона внутри и снаружи — штриховка и мебель
     дают оба кольца, дуга — только своё). Лист считается «рисующим дуги», если у ≥ `etalonov_min` внутренних дверей и у ≥ `dolya_etalonov` их общего числа
     дуга есть. Тогда внутренняя дверь без дуги → `passage` (план для 3D). Хороший молчит: лист без дуг (крестики БТИ, низкое разрешение), мало эталонов,
     наружная дверь, дверь с дугой — план как был. Ничего не удаляется: дверь превращается в проход той же ширины на той же стене.
  2. `otkryvanie` — сторона открывания (9000008). Дуга на листе ясная (`dugi_min`, отрыв одной стороны от другой `zapas_storony`; петля — если одна из двух петель стороны сильнее другой на `zapas_petli`, иначе пишется одна сторона) — сторона и петля как на листе
     (`swing.src = list`). Не видно: входная — наружу (`vhod`); внутренняя между коридором/холлом и комнатой — в коридор (`koridor`), в комнату — только если в коридоре
     створке не хватает места: сектор радиуса «ширина + запас» вне пола коридора (`mesto`). Сторона записана на проёме плана ОТНОСИТЕЛЬНО стены
     (`swing = {side: ±1 к нормали (−uy, ux), hinge: a|b — конец стены, у которого петля}`) — подтяжка стен её не ломает; `v_result` переводит в вектор результата.
  3. `balkon_propal` — сторож: у читателя листа есть подпись балкона/лоджии, а на плане рядом с ней нет внешней комнаты → строка в журнал и флаг итога (чинит ли план —
     решает директор: повторное чтение агентом платное). Подпись в точке листа; комната «рядом» — её контур в `ryadom_m` от точки.
Ничего не пишет на диск и не вызывает сеть: функции чистые (план, лист, привязка) → (план, отчёт)."""
import copy
import json
import math
import os
import re
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
PRAVILA = json.loads((HERE / 'proemy_lista.json').read_text(encoding='utf-8'))
UNIT_M = {'m': 1.0, 'cm': 0.01, 'mm': 0.001}
HALL_RE = re.compile(r'прихож|коридор|холл|тамбур|вестибюл|\bhall|corridor|lobby|entrance', re.I)
OUTDOOR_RE = re.compile(r'балкон|лодж|террас|веранд|balcon|loggia|terrace|veranda', re.I)


def _cv2():
    import cv2
    return cv2


# ───────────────────────── мера: значок двери на листе ─────────────────────────

def chernila(gray, ppm):
    """Чернила листа: темнее местного среднего (адаптивный порог — фото с тенью), + расширение на 1 px."""
    cv2 = _cv2()
    bs = min(max(int(round(0.5 * ppm)) | 1, 11), 41)
    ink = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, bs, 12) > 0
    return cv2.dilate(ink.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0


def _on(ink, P):
    H, W = ink.shape
    xi = np.rint(P[..., 0]).astype(int)
    yi = np.rint(P[..., 1]).astype(int)
    ok = (xi >= 0) & (xi < W) & (yi >= 0) & (yi < H)
    r = np.zeros(xi.shape, bool)
    r[ok] = ink[yi[ok], xi[ok]]
    return r


def dugi(ink, to_px, c, u, w, shifts=(-0.1, 0.0, 0.1), radii=(0.85, 0.95, 1.05), angles=range(10, 86, 5), fon=((0.55, 0.65), (1.25, 1.35)), shifts_perp=(0.0,)):
    """Контраст дуги створки по каждой из четырёх пар (конец петли e, сторона s) → {(e, s): доля − фон}; e: 0 — петля в начале (c − u·w/2), 1 — в конце;
    s: +1/−1 — сторона нормали n = (−uy, ux). c, u — план, м; w — м. Доля = попадания чернил на радиусах `radii`·w по углам 10°…85° от стены; фон = то же на кольцах
    внутри и снаружи дуги (штриховка, мебель, подпись дают чернила на всех кольцах, дуга — только на своём). Лучший сдвиг центра вдоль стены (`shifts`) и поперёк неё
    (`shifts_perp`) — по каждой паре: до подтяжки стены плана на листе стоят неточно (десятки см), значок рядом."""
    c = np.asarray(c, float)
    u = np.asarray(u, float)
    n = np.array([-u[1], u[0]])
    th = np.radians(np.array(list(angles), float))
    out = {}
    for e in (0, 1):
        for s in (1, -1):
            best = -1.0
            for sh in shifts:
                for sp in shifts_perp:
                    h = c + u * sh + n * sp + (-u if e == 0 else u) * (w / 2)
                    d = u if e == 0 else -u
                    sv = n * s

                    def band(fs):
                        hit = np.zeros(len(th), bool)
                        for f in fs:
                            P = h[None, :] + (w * f) * (np.cos(th)[:, None] * d[None, :] + np.sin(th)[:, None] * sv[None, :])
                            hit |= _on(ink, to_px(P * 100.0))
                        return float(hit.mean())
                    best = max(best, band(radii) - max(band(f) for f in fon))
            out[(e, s)] = max(0.0, best)
    return out


def stena_na_liste(ink, to_px, g, poperek=(0.0,), dlina=0.35, otstup=0.05, tol=0.04, nuzhno=0.6):
    """Лежат ли куски стены по обе стороны проёма на чернилах листа (план приложен к листу в этом месте)? → (да/нет/None, доля).
    Куски — по оси стены, от `otstup` до `dlina` м от края проёма, в пределах стены; поперёк — в полосе ±(толщина/2 + tol) со сдвигом оси из `poperek` (лучший сдвиг):
    стена — толстая чёрная полоса или контур, чернила есть везде; план «мимо листа» даёт пустое место. Сторона короче 0,12 м (проём у угла) не считается;
    нет ни одной стороны → None (непроверяемо — не образец и не кандидат)."""
    u, c, w = g['u'], g['c'], g['w']
    n = np.array([-u[1], u[0]])
    L = float(np.hypot(*(g['b'] - g['a'])))
    off = float(np.dot(c - g['a'], u)) - w / 2                    # расстояние от начала стены до начала проёма
    storony = []
    for lo, hi in ((off - dlina, off - otstup), (off + w + otstup, off + w + dlina)):
        lo, hi = max(lo, 0.0), min(hi, L)
        if hi - lo >= 0.12:
            storony.append(np.linspace(lo, hi, 9))
    if not storony:
        return None, 0.0
    cross = np.linspace(-(g['t'] / 2 + tol), g['t'] / 2 + tol, 5)
    best = 0.0
    for sp in poperek:
        mn = 1.0
        for t in storony:
            hit = np.zeros(len(t), bool)
            for q in cross:
                P = g['a'][None, :] + t[:, None] * u[None, :] + (q + sp) * n[None, :]
                hit |= _on(ink, to_px(P * 100.0))
            mn = min(mn, float(hit.mean()))
        best = max(best, mn)
    return best >= nuzhno, best


def shchel(ink, to_px, c, u, w):
    """Доля точек оси проёма (центральные 70 % ширины, ±0,08 м поперёк), где на листе есть чернила: 0 — чистая щель (арка / проход разрывом стены), больше — в проёме нарисовано
    (створка, черта БТИ, раздвижная, стена проведена насквозь)."""
    n = np.array([-u[1], u[0]])
    ts = np.linspace(-0.35 * w, 0.35 * w, 15)
    hit = np.zeros(len(ts), bool)
    for q in np.linspace(-0.08, 0.08, 5):
        P = np.asarray(c, float)[None, :] + ts[:, None] * u[None, :] + q * n[None, :]
        hit |= _on(ink, to_px(P * 100.0))
    return float(hit.mean())


def vid_znachka(ev: dict, gap: float, w: float, pr=None) -> str:
    """Вид значка двери по замеру (для журнала и мерки): 'duga' | 'dvustvorchataya' (две петли, ширина ≥ 1 м) | 'v_shcheli' (дуги нет, в проёме чернила: створка/черта/раздвижная) |
    'neyasno' (слабая дуга) | 'pusto' (ни дуги, ни чернил в проёме)."""
    pr = PRAVILA if pr is None else pr
    ks = sorted(ev, key=ev.get, reverse=True)
    top = ev[ks[0]]
    if top >= float(pr['dugi_sil']):
        return 'dvustvorchataya' if w >= float(pr['dvustv_m']) and ev[ks[1]] >= float(pr['dvustv_vtoraya']) and ks[1][0] != ks[0][0] else 'duga'
    if top >= float(pr['risunok_min']):
        return 'neyasno'
    return 'v_shcheli' if gap >= float(pr['risunok_min']) else 'pusto'


def storona_dugi(ev: dict) -> tuple:
    """(лучшая пара (e, s), сила, сила второй по силе пары)."""
    k = max(ev, key=lambda x: ev[x])
    return k, ev[k], max(v for x, v in ev.items() if x != k)


def storona_i_petlya(ev: dict, pr=None) -> dict | None:
    """Сторона и петля по дуге листа → {'side': ±1[, 'hinge': 'a'|'b']} или None (дуги нет / двусмысленна).
    Сторона и петля решаются ОТДЕЛЬНО (T-20261202-1, цикл 4; Ran0 санузел 4,5: ясная дуга в санузле, но обе петли той же стороны дали 0,62 и 0,56 — прежнее «лучшая пара
    сильнее ВСЕХ других на 0,2» отбрасывало и сторону): сторона — лучшая из двух петель каждой стороны (`dugi_min` и отрыв от другой стороны ≥ `zapas_storony`);
    петля — только если и на этой стороне одна из двух петель сильнее другой на `zapas_petli` (иначе её выберет расстановка: «не выдумывать»)."""
    pr = PRAVILA if pr is None else pr
    sila = {s: max(ev[(0, s)], ev[(1, s)]) for s in (1, -1)}
    s = 1 if sila[1] >= sila[-1] else -1
    if sila[s] < float(pr['dugi_min']) or sila[s] - sila[-s] < float(pr['zapas_storony']):
        return None
    e = 0 if ev[(0, s)] >= ev[(1, s)] else 1
    out = {'side': s}
    if sila[s] - ev[(1 - e, s)] >= float(pr['zapas_petli']):
        out['hinge'] = 'a' if e == 0 else 'b'
    return out


# ───────────────────────── план: геометрия проёмов ─────────────────────────

def _geom(lv, k):
    """Проёмы уровня с геометрией: [{'o', 'wall', 'a', 'b', 'u', 'c', 'w', 't'}] в метрах; проём на неизвестной стене пропускается."""
    walls = {w['id']: w for w in lv.get('walls') or []}
    out = []
    for o in lv.get('openings') or []:
        w = walls.get(o.get('wall'))
        if not w:
            continue
        a = np.array(w['from'], float) * k
        b = np.array(w['to'], float) * k
        L = float(np.hypot(*(b - a)))
        if L < 1e-6:
            continue
        u = (b - a) / L
        wd = float(o['width']) * k
        out.append({'o': o, 'wall': w, 'a': a, 'b': b, 'u': u, 'w': wd, 'c': a + u * (float(o['offset']) * k + wd / 2),
                    't': float(w.get('thickness') or 0.12) * k if w.get('thickness') else 0.12})
    return out


def _rooms(lv, k):
    from shapely.geometry import Polygon
    out = []
    for r in lv.get('rooms') or []:
        try:
            p = Polygon(np.array(r['polygon'], float) * k).buffer(0)
        except Exception:  # noqa: BLE001 — кривой контур комнаты: её нет в разборе сторон
            continue
        if not p.is_empty:
            out.append((r, p))
    return out


def _vid(r) -> str:
    """'hall' | 'outdoor' | 'room' — по `use`, имени и `ceiling: false`."""
    nm = f"{r.get('name') or ''} {r.get('use') or ''}"
    if r.get('use') in ('balcony', 'loggia', 'terrace') or OUTDOOR_RE.search(nm) or r.get('ceiling') is False:
        return 'outdoor'
    return 'hall' if r.get('use') in ('hall', 'corridor') or HALL_RE.search(nm) else 'room'


def _storony(g, rooms, probe):
    """Комнаты по обе стороны проёма: ((комната|None) на стороне +n, на стороне −n); n = (−uy, ux)."""
    from shapely.geometry import Point
    n = np.array([-g['u'][1], g['u'][0]])
    res = []
    for s in (1, -1):
        p = Point(*(g['c'] + n * s * (g['t'] / 2 + probe)))
        res.append(next((r for r, poly in rooms if poly.contains(p)), None))
    return tuple(res)


# ───────────────────────── правила 1 и 2 ─────────────────────────

def primenit(plan, gray, fit, notes=None, pr=None, tj=None):
    """План + лист + привязка → (план, отчёт). Выключены оба правила или нет чернил — тот же объект плана и пустой отчёт.
    `tj` — `tolshchina.to_px_fn(fit)` (подставляется в тестах); отчёт: {'arki': [...], 'otkryvanie': [...], 'stil': 'dugi'|None, 'dveri': N}."""
    pr = PRAVILA if pr is None else pr
    rep = {'arki': [], 'otkryvanie': [], 'stil': None, 'dveri': 0, 'vidy': {}, 'storozh': []}
    po_pravilu = bool(pr.get('otkryvanie')) and pr.get('rezhim_otkryvaniya') == 'po_pravilu'     # «pusto»: в план сторону не дописываем
    if not (pr.get('arka_ne_dver') or po_pravilu or pr.get('bez_dugi_v_komnatu')):
        return plan, rep
    if tj is None:
        import tolshchina as TL
        tj = TL.to_px_fn(fit)
    to_px, s = tj
    ppm = s * 100.0
    ink = chernila(gray, ppm)
    p2 = copy.deepcopy(plan)
    k = UNIT_M.get(plan.get('units') or 'm', 1.0)
    for lv in p2.get('levels') or []:
        rooms = _rooms(lv, k)
        gs = [g for g in _geom(lv, k) if g['o'].get('type') == 'door']
        rep['dveri'] += len(gs)
        for g in gs:
            pp = tuple(float(v) for v in pr['poperek_m'])
            g['na'], g['na_f'] = stena_na_liste(ink, to_px, g, pp, nuzhno=float(pr['stena_na_chernilah'])) if pr.get('privyazka') else (True, 1.0)
            ev = dugi(ink, to_px, g['c'], g['u'], g['w'], shifts_perp=pp)
            g['ev'] = ev
            g['best'], g['sila'], g['vtoraya'] = storona_dugi(ev)
            g['gap'] = shchel(ink, to_px, g['c'], g['u'], g['w'])
            g['v'] = max(g['sila'], g['gap'])                       # рисунок в проёме: дуга или чернила в щели
            g['sides'] = _storony(g, rooms, float(pr['zond_m']))
            g['ext'] = g['wall'].get('kind') == 'exterior'
        # ПРИВЯЗКА: дверь участвует (образец и кандидат в арку, сторона с листа), только если куски её стены по обе стороны лежат на чернилах листа; план мимо листа
        # у большинства проверяемых дверей — правило арки и сторона с листа молчат целиком (остаётся сторона по правилу коридора)
        prov = [g for g in gs if g['na'] is not None]
        rep['privyazka'] = {'proveryaemyh': len(prov), 'na_liste': sum(1 for g in prov if g['na']), 'mimo': [g['o'].get('id') for g in prov if not g['na']]}
        if prov and rep['privyazka']['na_liste'] < float(pr['dolya_na_liste']) * len(prov):
            rep['privyazka']['itog'] = 'mimo'
            na_gs = []
        else:
            rep['privyazka']['itog'] = 'na_liste'
            na_gs = [g for g in gs if g['na']]
        for g in gs:
            g['sheet_ok'] = g in na_gs
            if g['sheet_ok']:
                rep['vidy'][vid_znachka(g['ev'], g['gap'], g['w'], pr)] = rep['vidy'].get(vid_znachka(g['ev'], g['gap'], g['w'], pr), 0) + 1
        inner = [g for g in na_gs if not g['ext'] and g['w'] >= float(pr['dver_min_m'])]
        strong = [g for g in inner if g['sila'] >= float(pr['dugi_sil'])]
        risuet = len(strong) >= int(pr['etalonov_min']) and len(strong) >= float(pr['dolya_etalonov']) * len(inner)
        if risuet:
            rep['stil'] = 'dugi'
        # образец С ЭТОГО ЛИСТА: у большинства дверей в проёме или рядом есть рисунок (любой: дуга, створка, черта, раздвижная), у этого проёма — чистая щель
        ris = [g for g in inner if g['v'] >= float(pr['risunok_min'])]
        if pr.get('arka_ne_dver') and len(ris) >= int(pr['etalonov_min']) and len(ris) >= float(pr['dolya_etalonov']) * len(inner):
            ref = float(np.median([g['v'] for g in ris]))
            porog = min(float(pr['dugi_net']), float(pr['otnos_net']) * ref)       # порог — по распределению у дверей листа (но не выше абсолютного «значка нет»)
            for g in inner:
                if g['v'] < porog and g['w'] <= float(pr['arka_shirina_max_m']):
                    g['o']['type'] = 'passage'
                    g['arka'] = True
                    rep['arki'].append({'id': g['o'].get('id'), 'wall': g['wall'].get('id'), 'dugi': round(g['sila'], 2), 'shchel': round(g['gap'], 2), 'porog': round(porog, 2),
                                        'etalonov': len(ris), 'dverej': len(inner)})
        if po_pravilu:
            _otkryvanie(lv, gs, rooms, pr, rep)
        if pr.get('bez_dugi_v_komnatu') and rep['stil'] == 'dugi':      # лист рисует дуги — значит, у двери без дуги её нет не случайно
            for g in gs:
                g['lst'] = storona_i_petlya(g['ev'], pr) if g.get('sheet_ok') else None
            storozh_bez_dugi(gs, pr, rep)
    if notes is not None:
        if rep['stil']:
            notes.append(f"двери по значкам листа: лист рисует дуги ({rep['dveri']} дверей)")
        for a in rep['arki']:
            notes.append(f"проём {a['id']}: на листе нет значка двери (дуга {a['dugi']}, щель {a['shchel']} < порога {a['porog']}; рисунок у {a['etalonov']} из {a['dverej']} дверей) — проход, не дверь")
        for o in rep['otkryvanie']:
            notes.append(f"дверь {o['id']}: открывание {o['src']} — {o['kuda'] or 'сторона и петля по листу'}")
        for o in rep['storozh']:
            notes.append(f"дверь {o['id']}: на листе дуг рисуют, у этой нет, нейросеть открыла её {o['bylo']} — открыта в комнату (страховка bez_dugi_v_komnatu)")
    return (p2 if (rep['arki'] or rep['otkryvanie'] or rep['storozh']) else plan), rep


def _sektor(h, u_dir, n_dir, r, m=18):
    """Четверть круга радиуса r с вершиной в петле h: от направления u_dir к n_dir (shapely-полигон)."""
    from shapely.geometry import Polygon
    pts = [tuple(h)] + [tuple(h + r * (math.cos(t) * u_dir + math.sin(t) * n_dir)) for t in np.linspace(0, math.pi / 2, m)]
    return Polygon(pts)


def _mesto(g, poly_h, side_h, pr) -> float:
    """Доля сектора створки (радиус = ширина + запас) в стороне `side_h` двери, лежащая в полу комнаты poly_h; лучшая из двух петель."""
    n = np.array([-g['u'][1], g['u'][0]]) * side_h
    r = g['w'] + float(pr['zapas_m'])
    best = 0.0
    for e in (0, 1):
        h = g['c'] + (-g['u'] if e == 0 else g['u']) * (g['w'] / 2)
        d = g['u'] if e == 0 else -g['u']
        sec = _sektor(h, d, n, r)
        best = max(best, sec.intersection(poly_h).area / sec.area) if sec.area > 0 else 0.0
    return best


def swing_otveta(o) -> dict | None:
    """Сторона и петля, как их дала нейросеть: `opens_to` left|right (смотря from→to, y вниз: left → −1), `hinge` start|end → a|b. Стороны нет — None."""
    if o.get('opens_to') not in ('left', 'right'):
        return None
    sw = {'side': -1 if o['opens_to'] == 'left' else 1}
    if o.get('hinge') in ('start', 'end'):
        sw['hinge'] = 'a' if o['hinge'] == 'start' else 'b'
    return sw


def plan_s_otvetom(plan) -> dict:
    """Копия плана ТОЛЬКО для переноса в итог (режим «pusto»): `swing` — из полей нейросети; чужой `swing` и двери без `opens_to` — без стороны."""
    out = copy.deepcopy(plan)
    for lv in out.get('levels') or []:
        for o in lv.get('openings') or []:
            sw = swing_otveta(o)
            if sw:
                o['swing'] = sw
            else:
                o.pop('swing', None)
    return out


def _otkryvanie(lv, gs, rooms, pr, rep):
    polys = {r.get('id'): p for r, p in rooms}
    vhodnaya = _vhodnaya(gs, rooms)
    for g in gs:
        o = g['o']
        if o.get('type') != 'door':
            continue
        sila = g['sila']
        sw = None
        lst = storona_i_petlya(g['ev'], pr) if rep['stil'] == 'dugi' and g.get('sheet_ok') else None
        vsegda = _naruzhu(g) if pr.get('vhod_vsegda_naruzhu') and _vhod_plana(g, vhodnaya) else None
        if vsegda is not None:                                  # владелец TG 4449: входная — ВСЕГДА наружу, поверх дуги листа и opens_to нейросети
            sw = {'side': vsegda, 'src': 'vhod'}
            kuda = 'наружу из квартиры (входная — всегда, TG 4449)'
        elif pr.get('opens_to_plana') and o.get('opens_to') in ('left', 'right') and (pr.get('opens_to_vnutrennie') or _vhod_plana(g, vhodnaya)):
            # Ч6 (владелец TG 4404, директор 07.12): ясной дуги нет — сторона из ответа нейросети (Opus видел дугу или черту створки) или чистки Ч6
            # (вход без поля — наружу), раньше правил vhod/koridor. opens_to — сторона, если смотреть from→to стены (y вниз): left = (u_y, −u_x) = −нормаль → −1.
            # Нейросеть дала — берём как есть, раньше дуги листа (T-20261208-15), с петлёй, если дана. Внутренние двери — при opens_to_vnutrennie (владелец TG 4449: как нарисовано
            # на листе — дуга, иначе opens_to нейросети; не видно — в коридор).
            sw = {**swing_otveta(o), 'src': 'chistka_Ch6' if o.get('src') == 'chistka_Ch6' else 'opus'}
            kuda = 'сторона из плана (%s)%s' % (sw['src'], '' if 'hinge' in sw else ', петлю выберет расстановка')
        elif lst:
            sw = {**lst, 'src': 'list'}
            kuda = None if 'hinge' in lst else 'сторона по листу, петлю выберет расстановка'
        elif g is vhodnaya and pr.get('vhodnaya_naruzhu'):
            side = _naruzhu(g)
            if side is not None:
                sw = {'side': side, 'src': 'vhod'}
                kuda = 'наружу из квартиры'
        elif not g['ext'] and pr.get('koridor'):
            ra, rb = g['sides']
            if ra is not None and rb is not None:
                va, vb = _vid(ra), _vid(rb)
                if (va == 'hall') != (vb == 'hall') and 'outdoor' not in (va, vb):
                    hall_side = 1 if va == 'hall' else -1
                    hall = ra if va == 'hall' else rb
                    if _mesto(g, polys[hall.get('id')], hall_side, pr) >= float(pr['mesto_min_dolya']):
                        sw = {'side': hall_side, 'src': 'koridor'}
                        kuda = 'в коридор'
                    else:
                        sw = {'side': -hall_side, 'src': 'mesto'}
                        kuda = 'в комнату (в коридоре створке не хватает места)'
        if sw:
            o['swing'] = sw
            rep['otkryvanie'].append({'id': o.get('id'), 'wall': g['wall'].get('id'), 'src': sw['src'], 'kuda': kuda,
                                      'dugi': round(sila, 2)})


def storozh_bez_dugi(gs, pr, rep):
    """СТРАХОВКА (директор 09.12, дверь Воронежа 14865499 комната 8↔коридор; выключатель `bez_dugi_v_komnatu`): межкомнатная дверь, у которой на листе, рисующем дуги, дуги НЕТ
    (`g['lst']` — сторона с листа — пуста), а нейросеть открыла её в коридор/прихожую (или стороны не дала), — открывается В КОМНАТУ (в жилую и в санузел: проходное помещение
    никогда не «внутрь»). Дуга на листе ясная — не трогаем (ответ нейросети и дуга как были); наружная и входная — не трогаем; между двумя комнатами или двумя проходными — не трогаем.
    `mokrye_naruzhu` = true: санузел/ванная/туалет остаются как дала нейросеть (из мокрой комнаты наружу, как в промпте v10). Пишет `opens_to` в `g['o']` (петля `hinge` как была)
    и строку в `rep['storozh']`. g: нужны ключи o, wall, ext, sides, lst; sides — (комната на +n, комната на −n), n = (−uy, ux)."""
    mokrye = None
    if pr.get('mokrye_naruzhu'):
        r = json.loads((HERE.parents[1] / 'scout' / 'rules' / 'plan-editor.json').read_text(encoding='utf-8'))['vnutr_imena']['mokrye']
        mokrye = re.compile(r, re.I)
    for g in gs:
        o = g['o']
        if o.get('type') != 'door' or g.get('ext') or g.get('lst') or o.get('id') == 'd_entrance' or o.get('src') == 'chistka_Ch6':
            continue
        vs = [_vid(r) if r is not None else None for r in g['sides']]
        if sorted(v or '' for v in vs) != ['hall', 'room']:
            continue
        hall_s = 1 if vs[0] == 'hall' else -1                       # сторона проходного помещения: +1 — к комнате на +n, −1 — на −n
        komnata = g['sides'][1 if hall_s == 1 else 0]
        if mokrye is not None and mokrye.search('%s' % (komnata.get('name') or '')):
            continue
        sw = swing_otveta(o)
        if sw is not None and sw['side'] != hall_s:
            continue                                                # нейросеть уже открыла в комнату
        bylo = 'в коридор' if sw is not None else 'без стороны'
        o['opens_to'] = 'left' if -hall_s == -1 else 'right'
        o['opens_to_src'] = 'storozh_bez_dugi'
        rep['storozh'].append({'id': o.get('id'), 'wall': g['wall'].get('id'), 'bylo': bylo, 'komnata': komnata.get('name')})


def _naruzhu(g):
    """Сторона «наружу из квартиры» у двери (+1/−1 к нормали стены): там, где нет комнаты; снаружи комната (подъезд нарисован) — к ней, если не коридор. Нет — None."""
    side = next((i for i, r in zip((1, -1), g['sides']) if r is None), None)
    if side is None:
        side = next((i for i, r in zip((1, -1), g['sides']) if r is not None and _vid(r) != 'hall'), None)
    return side


def _vhod_plana(g, vhodnaya) -> bool:
    """Входная дверь для стороны из плана: найдена здесь (`_vhodnaya`), или Opus назвал её d_entrance, или её нашла чистка Ч6 (`src: chistka_Ch6`)."""
    return g is vhodnaya or g['o'].get('id') == 'd_entrance' or g['o'].get('src') == 'chistka_Ch6'


def _vhodnaya(gs, rooms):
    """Входная дверь: наружная стена, снаружи нет комнаты-балкона, внутри — коридор/холл; коридора в плане нет — единственная такая дверь. Нет — None."""
    cand = []
    for g in gs:
        if not g['ext'] or g['o'].get('type') != 'door':
            continue
        vs = [_vid(r) if r is not None else None for r in g['sides']]
        if 'outdoor' in vs:
            continue
        cand.append((g, vs))
    hall = [g for g, vs in cand if 'hall' in vs]
    if len(hall) == 1:
        return hall[0]
    if not hall and not any(_vid(r) == 'hall' for r, _ in rooms) and len(cand) == 1:
        return cand[0][0]
    return None


# ───────────────────────── план → результат /try ─────────────────────────

def v_result(res: dict, plan: dict, tol_cm: float = 6.0) -> int:
    """Сторона открывания плана → проёмы результата (`openings[].swing = {n: [x, y] — единичный вектор в сторону створки, h: [x, y] — петля, см}`; поля нет — не писали).
    Центр проёма результата — как в `plan_to_result`: ось стены + (offset + ширина/2). Сопоставление по центру (≤ tol_cm) и ширине (±3 см). → сколько записано."""
    n_zap = 0
    pans = res.get('panels') or []
    for pi, lv in enumerate(plan.get('levels') or []):
        k = UNIT_M.get(plan.get('units') or 'm', 1.0)
        for g in _geom(lv, k):
            sw = g['o'].get('swing')
            if not isinstance(sw, dict) or g['o'].get('type') != 'door':
                continue
            n = np.array([-g['u'][1], g['u'][0]]) * int(sw['side'])
            c = g['c'] * 100.0
            wcm = g['w'] * 100.0
            h = None
            if sw.get('hinge') in ('a', 'b'):
                h = c + (-g['u'] if sw['hinge'] == 'a' else g['u']) * (wcm / 2)
            for pn in (pans[pi:pi + 1] if len(pans) > pi and len(plan.get('levels') or []) > 1 else pans):
                best = None
                for op in pn.get('openings') or []:
                    if op.get('kind') not in ('door', 'opening'):
                        continue
                    d = math.hypot(op['c'][0] - c[0], op['c'][1] - c[1])
                    if d <= tol_cm and abs(float(op['widthCm']) - wcm) <= 3.0 and (best is None or d < best[0]):
                        best = (d, op)
                if best:
                    best[1]['swing'] = {'n': [round(float(n[0]), 4), round(float(n[1]), 4)], **({'h': [round(float(h[0]), 1), round(float(h[1]), 1)]} if h is not None else {})}
                    n_zap += 1
                    break
    return n_zap


# ───────────────────────── правило 3: сторож «балкон пропал» ─────────────────────────

def balkon_propal(plan: dict, podpisi: list, to_px, sheet_wh, pr=None) -> list:
    """Подписи читателя листа (`podpisi`: [{'name', 'type', 'pt': [x, y] в сетке 0–1000 по ширине и высоте листа}]; `sheet_wh` — (ширина, высота) листа, px),
    которые названы балконом/лоджией, а рядом на плане нет внешней комнаты → список [{'name', 'pt'}] (pt — px листа). Рядом — контур комнаты в `ryadom_m` от точки
    подписи (подпись стоит на самом балконе или у его рамки). Нет привязки (to_px None) или выключено — []."""
    pr = PRAVILA if pr is None else pr
    if not pr.get('balkon_propal') or to_px is None:
        return []
    from shapely.geometry import Point, Polygon
    ppm = None
    lost = []
    k = UNIT_M.get(plan.get('units') or 'm', 1.0)
    outs = []
    for lv in plan.get('levels') or []:
        for r in lv.get('rooms') or []:
            if _vid(r) == 'outdoor':
                P = to_px(np.array(r['polygon'], float) * k * 100.0)
                outs.append(Polygon(P).buffer(0))
    a = to_px(np.array([[0.0, 0.0], [100.0, 0.0]]))
    ppm = float(np.hypot(*(a[1] - a[0]))) * 1.0                # px на метр листа
    for p in podpisi or []:
        if not isinstance(p, dict) or not p.get('pt') or not (p.get('type') == 'balcony' or OUTDOOR_RE.search(str(p.get('name') or ''))):
            continue
        pt = Point(float(p['pt'][0]) / 1000.0 * float(sheet_wh[0]), float(p['pt'][1]) / 1000.0 * float(sheet_wh[1]))
        if not any(o.distance(pt) <= float(pr['ryadom_m']) * ppm for o in outs):
            lost.append({'name': p.get('name'), 'pt': [round(pt.x, 1), round(pt.y, 1)]})
    return lost


if __name__ == '__main__':
    # ручная проверка: proemy_lista.py plan.json fit.json sheet.png
    import tolshchina as TL
    plan = json.load(open(sys.argv[1], encoding='utf-8'))
    fit = json.load(open(sys.argv[2]))
    gray = _cv2().imread(sys.argv[3], _cv2().IMREAD_GRAYSCALE)
    notes = []
    p2, rep = primenit(plan, gray, fit, notes)
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    print('\n'.join(notes))
