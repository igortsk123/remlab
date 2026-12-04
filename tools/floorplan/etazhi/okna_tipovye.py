"""Ширины окон — к типовым, только если новые края не дальше 15 см от краёв окна на листе (T-20261203-14m, владелец TG 4514). Пороги и ряд — rules/okna_tipovye.json.
Вход: план (после подтяжки стен), серый лист, привязка (`scale_px_per_unit_cm`, `shift_px`). Края окна на листе: вдоль стены плана — полоса листа; полосу самой стены
берём по участкам слева и справа от окна; косяк — где снова идёт сплошная стена. Стена не залита (контуром), косяк не виден, рядом проём без простенка — окно как прочитано.
Центр окна не двигаем; из всего ряда пробуем по порядку «худший край ближе к листу». Окна одной стены или комнат близкой площади с почти равной шириной — одной шириной, тем же условием."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np

import okna_balkona
import tolshchina as TL

RULES = Path(__file__).resolve().parent / 'rules' / 'okna_tipovye.json'
_UNITS = {'m': 1.0, 'cm': 0.01, 'mm': 0.001}


def pravila(path: Path | None = None) -> dict:
    try:
        d = json.loads(Path(path or RULES).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _okna(lv, k):
    walls = {w['id']: w for w in lv.get('walls') or [] if w.get('id')}
    out = []
    for i, o in enumerate(lv.get('openings') or []):
        w = walls.get(o.get('wall'))
        if not w or o.get('type') != 'window':
            continue
        a, b = np.array(w['from'], float) * k, np.array(w['to'], float) * k
        L = float(np.hypot(*(b - a)))
        sh = float(o.get('width') or 0) * k
        if L < 1e-6 or sh <= 0:
            continue
        u = (b - a) / L
        out.append({'i': i, 'id': o.get('id') or 'o%d' % i, 'stena': w['id'], 'a': a, 'u': u, 'n': np.array([-u[1], u[0]]), 'L': L, 'off': float(o['offset']) * k, 'w': sh,
                    't': float(w.get('thickness') or 0.2) * k})
    return out


def kosyaki(gray, to_px, ppm, o, R) -> tuple:
    """Края окна `o` на листе в метрах вдоль стены (от `from`) → ((j0, j1), None) или (None, причина)."""
    import cv2
    if ppm < float(R['max_px_na_m_min']):
        return None, 'лист мелкий'
    step = 1.0 / ppm
    poisk, h = float(R['poisk_m']), o['t'] / 2 + 0.2
    s = np.arange(o['off'] - poisk, o['off'] + o['w'] + poisk + step, step)
    n = np.arange(-h, h + step, step)
    P = o['a'] + o['u'] * s[None, :, None] + o['n'] * n[:, None, None]
    px = to_px((P.reshape(-1, 2)) * 100.0).astype(np.float32).reshape(len(n), len(s), 2)
    strip = cv2.remap(gray, px[:, :, 0], px[:, :, 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=255)
    dark = strip < float(np.percentile(strip, 95)) * float(R['temnee_bumagi'])
    # полоса стены: строки, тёмные по бокам окна; берём связный кусок, ближайший к оси стены плана
    boka = ((s < o['off'] - 0.1) & (s > o['off'] - poisk)) | ((s > o['off'] + o['w'] + 0.1) & (s < o['off'] + o['w'] + poisk))
    rows = np.flatnonzero(dark[:, boka].mean(axis=1) >= 0.5)
    if not rows.size:
        return None, 'стена на листе не залита или не найдена'
    kuski = np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1)
    seredina = (len(n) - 1) / 2
    band = min(kuski, key=lambda c: abs((c[0] + c[-1]) / 2 - seredina))
    if len(band) < max(3, float(R['polosa_ot_tolshchiny']) * o['t'] * ppm):
        return None, 'стена на листе тоньше 3 px или тоньше стены плана (контуром)'
    solid = dark[band].mean(axis=0) >= float(R['dolya_steny'])
    min_run = max(2, int(round(float(R['min_stena_m']) * ppm)))
    idx = np.flatnonzero(solid)
    stena = np.zeros(len(s), bool)
    if idx.size:
        for c in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1):
            if len(c) >= min_run:
                stena[c] = True
    mid = int(np.argmin(np.abs(s - (o['off'] + o['w'] / 2))))
    if stena[mid]:
        return None, 'в середине окна на листе сплошная стена'
    left, right = np.flatnonzero(stena[:mid]), np.flatnonzero(stena[mid:])
    if not left.size or not right.size:
        return None, 'косяк на листе не найден'
    j0, j1 = float(s[left[-1]] + step / 2), float(s[mid + right[0]] - step / 2)
    vnutri = dark[np.abs(n) <= o['t'] / 2][:, left[-1] + 1:mid + right[0]]          # окно на листе — в основном бумага; залито — это пилон/стена, а не окно
    if vnutri.size and vnutri.mean() > float(R['zalivka_okna_max']):
        return None, 'на месте окна на листе залитый участок'
    return (j0, j1), None


def kosyaki_konturom(gray, to_px, ppm, o, R) -> tuple:
    """Стена нарисована КОНТУРОМ (две тонкие линии, белое внутри — планы БТИ): окно — участок, где внутри стены есть линии рамы, с чертой поперёк стены на обоих
    краях и пустой стеной дальше. Всё это вместе обязательно, иначе (None, причина)."""
    import cv2
    if ppm < float(R['max_px_na_m_min']):
        return None, 'лист мелкий'
    step = 1.0 / ppm
    poisk, h = float(R['poisk_m']), o['t'] / 2 + 0.2
    s = np.arange(o['off'] - poisk, o['off'] + o['w'] + poisk + step, step)
    n = np.arange(-h, h + step, step)
    P = o['a'] + o['u'] * s[None, :, None] + o['n'] * n[:, None, None]
    px = to_px((P.reshape(-1, 2)) * 100.0).astype(np.float32).reshape(len(n), len(s), 2)
    strip = cv2.remap(gray, px[:, :, 0], px[:, :, 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=255)
    dark = strip < float(np.median(strip)) * float(R['temnee_kontur'])          # опора — медиана: в стене контуром бумага занимает большую часть полосы
    boka = ((s < o['off'] - 0.1) & (s > o['off'] - poisk)) | ((s > o['off'] + o['w'] + 0.1) & (s < o['off'] + o['w'] + poisk))
    rows = np.flatnonzero(dark[:, boka].mean(axis=1) >= 0.5)
    if not rows.size:
        return None, 'линии стены на листе не найдены'
    linii = np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1)
    t_px, seredina = o['t'] * ppm, (len(n) - 1) / 2
    pary = [(abs((a[0] + b[-1]) / 2 - seredina) + abs((b[-1] - a[0]) - t_px), a, b) for i, a in enumerate(linii) for b in linii[i + 1:]
            if max(4, 0.5 * t_px) <= b[-1] - a[0] <= 1.6 * t_px and abs((a[0] + b[-1]) / 2 - seredina) <= t_px / 2 + 0.1 * ppm]
    if not pary:
        return None, 'две линии стены на листе не найдены'
    _c, a, b = min(pary, key=lambda x: x[0])
    vnutri = dark[a[-1] + 2:b[0] - 1]
    if vnutri.shape[0] < 2:
        return None, 'стена контуром тоньше, чем можно мерить'
    chernila, cherta = vnutri.any(axis=0), vnutri.mean(axis=0) >= float(R['dolya_steny'])
    mid = int(np.argmin(np.abs(s - (o['off'] + o['w'] / 2))))
    if not chernila[mid]:
        return None, 'внутри стены у центра окна нет линий рамы'
    l = r = mid
    while l > 0 and chernila[l - 1]:
        l -= 1
    while r < len(s) - 1 and chernila[r + 1]:
        r += 1
    pusto = max(2, int(round(float(R['min_stena_m']) * ppm)))
    if l < pusto or r > len(s) - 1 - pusto or chernila[l - pusto:l].any() or chernila[r + 1:r + 1 + pusto].any():
        return None, 'за краем окна нет пустой стены'
    if not (cherta[l:l + 3].any() and cherta[max(l, r - 2):r + 1].any()):
        return None, 'на краю окна нет черты поперёк стены'
    return (float(s[l]), float(s[r])), None


def _ostekleni_balkona(lv, k, o) -> bool:
    """Окно, по обе стороны которого из комнат только балкон/лоджия (остекление), — не жилое окно."""
    from shapely.geometry import Point, Polygon
    c = o['a'] + o['u'] * (o['off'] + o['w'] / 2)
    ryadom = []
    for side in (1, -1):
        p = Point(*(c + o['n'] * side * (o['t'] / 2 + 0.25)))
        for r in lv.get('rooms') or []:
            if len(r.get('polygon') or []) >= 3 and Polygon(np.array(r['polygon'], float) * k).buffer(0).contains(p):
                ryadom.append(r)
    return bool(ryadom) and all(okna_balkona.ulichnaya(r) for r in ryadom)


def _ploshchad_komnaty(lv, k, o) -> float | None:
    from shapely.geometry import Point, Polygon
    c = o['a'] + o['u'] * (o['off'] + o['w'] / 2)
    for side in (1, -1):
        p = Point(*(c + o['n'] * side * (o['t'] / 2 + 0.25)))
        for r in lv.get('rooms') or []:
            if len(r.get('polygon') or []) >= 3 and not okna_balkona.ulichnaya(r):
                g = Polygon(np.array(r['polygon'], float) * k).buffer(0)
                if g.contains(p):
                    return float(g.area)
    return None


def _rodnye(a, b, R) -> bool:
    """Одна линия стены или комнаты близкой площади."""
    odna_liniya = abs(float(a['u'][0] * b['u'][1] - a['u'][1] * b['u'][0])) < 0.05 and abs(float((b['a'] - a['a']) @ a['n'])) < 0.2
    pa, pb = a.get('ploshchad'), b.get('ploshchad')
    return odna_liniya or bool(pa and pb and abs(pa - pb) <= float(R['komnaty_dolya']) * max(pa, pb))


def _hudshij_kraj(o, w: float) -> float:
    """Расстояние до листа у худшего из двух краёв окна `o`, если поставить ширину `w` (центр не двигаем)."""
    c = o['off'] + o['w'] / 2
    j0, j1 = o['list']
    return max(abs(c - w / 2 - j0), abs(c + w / 2 - j1))


def _kandidaty(okna, ryad) -> list:
    """Весь типовой ряд по порядку пробы: сперва ширина, у которой худший край (по всем окнам группы) ближе к листу (совет 159); поровну — ближе к прочитанной."""
    sred = sum(o['w'] for o in okna) / len(okna)
    return sorted(ryad, key=lambda w: (round(max(_hudshij_kraj(o, w) for o in okna), 3), abs(w - sred)))


def _goditsya(o, w, R, lv, k) -> str | None:
    """None — ширину `w` ставить можно; иначе причина."""
    c = o['off'] + o['w'] / 2
    e0, e1 = c - w / 2, c + w / 2
    j0, j1 = o['list']
    tol = float(R['dopusk_lista_m']) + 1e-9
    if abs(e0 - j0) > tol or abs(e1 - j1) > tol:
        return 'до листа больше 15 см'
    if e0 < -0.001 or e1 > o['L'] + 0.001:
        return 'не помещается в стену'
    for i, p in enumerate(lv.get('openings') or []):
        if i != o['i'] and p.get('wall') == o['stena']:
            p0 = float(p['offset']) * k
            p1 = p0 + float(p['width']) * k
            nahlest = min(e1, p1) - max(e0, p0)
            bylo = min(o['off'] + o['w'], p1) - max(o['off'], p0)
            if nahlest > max(0.001, bylo + 0.001):
                return 'наезжает на соседний проём'
    return None


def primenit(plan: dict, gray, fit: dict, notes: list | None = None, R: dict | None = None) -> tuple:
    """→ (план: тот же объект, если менять нечего, иначе копия; отчёт {'okna': [{id, bylo, stalo, list, prichina}], 'privedeno', 'ostavleno', 'uzhe'}). Только уровень 0."""
    import storozh_pachki
    storozh_pachki.list_idet(gray, 'okna')              # ≥ 50 разных листов в одном запуске — только Salad
    R = pravila() if R is None else R
    rep = {'okna': [], 'privedeno': 0, 'ostavleno': 0, 'uzhe': 0}
    lv = (plan.get('levels') or [{}])[0]
    k = _UNITS.get(str(plan.get('units') or 'm'), 1.0)
    to_px_cm, s_cm = TL.to_px_fn(fit)
    ppm = s_cm * 100.0
    ryad = [float(x) for x in R['ryad_m']]
    okna, novoe = _okna(lv, k), {}
    for o in okna:
        o['list'], o['prichina'] = (None, 'остекление балкона') if _ostekleni_balkona(lv, k, o) else kosyaki(gray, to_px_cm, ppm, o, R)
        o['vid'] = 'заливка'
        if o['list'] is None and R.get('kontur') and str(o['prichina']).startswith('стена на листе'):          # не залита / тоньше — пробуем замер по контуру
            lst, pr = kosyaki_konturom(gray, to_px_cm, ppm, o, R)
            o['list'], o['prichina'], o['vid'] = lst, None if lst else 'контуром: ' + pr, 'контур'
        o['ploshchad'] = _ploshchad_komnaty(lv, k, o)
    merimye = [o for o in okna if o['list']]
    # одинаковые: сперва группы (все пары родные или связаны с первым, разброс ширин всей группы ≤ порога) — одна типовая ширина на всех
    ostalis = sorted(merimye, key=lambda o: o['w'])
    while ostalis:
        pervoe = ostalis.pop(0)
        gr = [pervoe]
        for o in list(ostalis):
            if o['w'] - pervoe['w'] <= float(R['odinakovye_m']) + 1e-9 and any(_rodnye(o, g, R) for g in gr):
                gr.append(o)
        if len(gr) < 2:
            continue
        for w in _kandidaty(gr, ryad):
            if all(_goditsya(o, w, R, lv, k) is None for o in gr):
                for o in gr:
                    novoe[o['i']] = w
                    ostalis = [x for x in ostalis if x is not o]
                break
    for o in merimye:
        if o['i'] in novoe:
            continue
        prichiny = []
        for w in _kandidaty([o], ryad):
            pr = _goditsya(o, w, R, lv, k)
            if pr is None:
                novoe[o['i']] = w
                break
            prichiny.append(pr)
        else:
            o['prichina'] = prichiny[0]
    out = plan
    for o in okna:
        w = novoe.get(o['i'])
        row = {'id': o['id'], 'bylo': round(o['w'], 3), 'stalo': round(o['w'] if w is None else w, 3),
               'list': [round(o['list'][0] - o['off'], 3), round(o['list'][1] - o['off'] - o['w'], 3)] if o['list'] else None,   # насколько края листа от краёв «как прочитано»
               'prichina': o['prichina'] if w is None else None, 'vid': o['vid']}
        rep['okna'].append(row)
        if w is None:
            rep['ostavleno'] += 1
        elif abs(w - o['w']) < 0.005:
            rep['uzhe'] += 1
        else:
            rep['privedeno'] += 1
            if out is plan:
                out = copy.deepcopy(plan)
            p = out['levels'][0]['openings'][o['i']]
            p['width'] = round(w / k, 4)
            p['offset'] = round((o['off'] + o['w'] / 2 - w / 2) / k, 4)
            if notes is not None:
                notes.append('окно %s: %.2f → %.2f м (типовая)' % (o['id'], o['w'], w))
    return out, rep
