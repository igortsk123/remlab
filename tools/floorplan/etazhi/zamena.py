"""Правило замены плана при втором проходе /try (T-20261205-28; совет 256 § 3, план `try-knopka-peredelat-01`).

ЗАЧЕМ. Второй проход рисует план заново (вариант А пилота перерисовки) для листов, где нынешний план «нехороший». Новый план заменяет нынешний ТОЛЬКО при явной победе:
нынешний «нехороший» по В3, новый «хороший» по В3 (та же `horoshij.ocenka`, режим Д — не копия) И новый прошёл проверки, НЕ зависящие от чернил листа
(мерка В3 смотрит чернила — «лучше по мерке, хуже глазом» этой проверкой не поймать). Иначе остаётся нынешний: хуже, чем сейчас, не станет; на хороших ничего не меняем.

Проверки (пороги записаны ДО счёта на пилоте, не подбирались):
  1. комнат не меньше, чем у нынешнего (`komnat`);
  2. площади комнат против подписей листа (`area` комнаты — число с листа): средняя относительная ошибка не хуже нынешней + `PLOSHCHAD_DOPUSK`; подписи есть у нынешнего, у нового
     нет — не прошла; у нынешнего подписей нет — «неприменимо» (проходит);
  3. наружный контур замкнут: стены `kind=exterior` без висячих концов, ≥ 3 стен, одна связная петля (≥ `KONTUR_ODNA_DOLYA` длины в крупнейшей компоненте);
  4. вход есть (проём `d_entrance`);
  5. окна не потеряны: каждое окно нынешнего плана (центр на листе, px) имеет окно нового в пределах max(`OKNO_ROVNO_PX_MIN`, `OKNO_ROVNO_DOLYA` × ширины окна);
     доля покрытой ширины ≥ `OKNA_DOLYA_MIN`; без привязок — по суммарной ширине. Остекление лоджии/балкона — те же `window`.
  6. комнатность из объявления (`komnatnost_proverka`): жилых комнат нового плана = числу в объявлении; числа нет (нет текста, студия, не нашли, имена комнат не читаются) —
     «нет данных», НЕ провал.
Вход для второго прохода — `reshit(old, new, pravila, listing_text)` (интерфейс T-27, `try_vtoroj_prohod.pravilo_zameny`): {'plan', 'ocenka': {'horoshij', 'status', 'na_linii'}, 'celostnost'}
на каждый план; хороший/нехороший берётся из `ocenka` (в интерфейсе нет листа и привязки, пересчитать В3 тут нечем; полный В3 по листу — `izmerit`/`ocenit`, их зовёт `tablica.py`).
Необязательно в `old`/`new`: 'fit' — тогда окна сверяются по положению на листе (px), иначе по суммарной ширине.

Чистые функции (план, привязка, оценки → решение), на диск не пишут; `izmerit` запускает боевой путь замера (overlay_po_poisku снимка + мерка сечений) как сборка тура."""
from __future__ import annotations

import csv
import json
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import horoshij as HOR  # noqa: E402
import os_po_secheniyam as OS  # noqa: E402

POROGI_PATH = HERE / 'zamena.json'
POROGI = json.loads(POROGI_PATH.read_text(encoding='utf-8'))          # пороги — в json, не в коде (записаны до счёта; `_why` там же)
PLOSHCHAD_DOPUSK = float(POROGI['ploshchad_dopusk'])    # разброс формы нового ≤ нынешнего + 2 п. п.
MASSHTAB_MIN, MASSHTAB_MAX = float(POROGI['masshtab_min']), float(POROGI['masshtab_max'])    # медиана отношений площадь/подпись нового плана
OKNA_KLASSY = tuple(POROGI['okna_klassy'])              # окна нынешнего считаются только на стенах этих классов (нынешней мерки)
SNAP_M = float(POROGI['snap_m'])                        # концы наружных стен ближе — один узел
KONTUR_ODNA_DOLYA = float(POROGI['kontur_odna_dolya'])
OKNA_DOLYA_MIN = float(POROGI['okna_dolya_min'])
OKNO_ROVNO_DOLYA = float(POROGI['okno_rovno_dolya'])
OKNO_ROVNO_PX_MIN = float(POROGI['okno_rovno_px_min'])
VID_3D = HOR.VID_3D
VID_PLAN = 'floor_plan'


# --- чистые признаки плана ------------------------------------------------------------------------------------
def _urovni(plan: dict) -> list:
    return list(plan.get('levels') or [])


def _k_cm(plan: dict) -> float:
    return OS.MP.M_NA_CM.get(plan.get('units', 'cm'), 1.0)


def komnat(plan: dict) -> int:
    return sum(len(lv.get('rooms') or []) for lv in _urovni(plan))


def ploshchad_m2(polygon: list) -> float:
    s = 0.0
    for i, (x1, y1) in enumerate(polygon):
        x2, y2 = polygon[(i + 1) % len(polygon)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def oshibka_ploshchadej(plan: dict) -> dict:
    """комнаты с подписью `area` (м² с листа): {'n': сколько, 'srednyaya': средняя |S − подпись| / подпись или None}. План в метрах (units m) или сантиметрах."""
    k2 = (_k_cm(plan) / 100.0) ** 2
    err = []
    for lv in _urovni(plan):
        for r in lv.get('rooms') or []:
            a, poly = r.get('area'), r.get('polygon') or []
            if a and float(a) > 0 and len(poly) >= 3:
                err.append(abs(ploshchad_m2(poly) * k2 - float(a)) / float(a))
    return {'n': len(err), 'srednyaya': (sum(err) / len(err)) if err else None}


def forma_ploshchadej(plan: dict) -> dict:
    """площади по ФОРМЕ: отношения площадь_полигона/подпись по комнатам с подписью → {'n', 'mediana', 'razbros', 'otnosheniya'}; разброс — средняя |r/медиана − 1|.
    Ровный сдвиг всех площадей (контур по внешней кромке стены вместо внутренней) разброса не даёт; сдвиг масштаба виден по медиане. Нет подписей — mediana/razbros None."""
    k2 = (_k_cm(plan) / 100.0) ** 2
    r = []
    for lv in _urovni(plan):
        for room in lv.get('rooms') or []:
            a, poly = room.get('area'), room.get('polygon') or []
            if a and float(a) > 0 and len(poly) >= 3:
                r.append(ploshchad_m2(poly) * k2 / float(a))
    if not r:
        return {'n': 0, 'mediana': None, 'razbros': None, 'otnosheniya': []}
    s = sorted(r)
    med = s[len(s) // 2] if len(s) % 2 else (s[len(s) // 2 - 1] + s[len(s) // 2]) / 2.0
    return {'n': len(r), 'mediana': med, 'razbros': sum(abs(v / med - 1.0) for v in r) / len(r), 'otnosheniya': [round(v, 3) for v in r]}


def porogi_sha() -> str:
    import hashlib
    return hashlib.sha256(POROGI_PATH.read_bytes()).hexdigest()[:12]


def kontur(plan: dict, tol_m: float = SNAP_M) -> dict:
    """наружный контур: {'zamknut': bool, 'vislyachih': n, 'sten': n, 'dolya_krupnoj': доля длины}. Считается по каждому уровню, берётся худший."""
    hudshij = None
    for lv in _urovni(plan):
        ext = [w for w in lv.get('walls') or [] if w.get('kind') == 'exterior']
        tol = tol_m * 100.0 / _k_cm(plan)                                     # допуск в единицах плана
        reps: list = []

        def uzel(p):
            for i, q in enumerate(reps):
                if math.hypot(p[0] - q[0], p[1] - q[1]) <= tol:
                    return i
            reps.append(tuple(p))
            return len(reps) - 1
        rebra = [(uzel(w['from']), uzel(w['to']), math.hypot(w['to'][0] - w['from'][0], w['to'][1] - w['from'][1])) for w in ext]
        rebra = [e for e in rebra if e[0] != e[1]]
        step: dict = {}
        for a, b, _ in rebra:
            step[a] = step.get(a, 0) + 1
            step[b] = step.get(b, 0) + 1
        rod = {i: i for i in step}

        def nayti(i):
            while rod[i] != i:
                rod[i] = rod[rod[i]]
                i = rod[i]
            return i
        for a, b, _ in rebra:
            rod[nayti(a)] = nayti(b)
        dl: dict = {}
        for a, _b, L in rebra:
            dl[nayti(a)] = dl.get(nayti(a), 0.0) + L
        vsego = sum(dl.values())
        dolya = (max(dl.values()) / vsego) if vsego else 0.0
        vis = sum(1 for n in step.values() if n == 1)
        r = {'zamknut': len(rebra) >= 3 and vis == 0 and dolya >= KONTUR_ODNA_DOLYA, 'vislyachih': vis, 'sten': len(rebra), 'dolya_krupnoj': round(dolya, 3)}
        if hudshij is None or (hudshij['zamknut'] and not r['zamknut']):
            hudshij = r
    return hudshij or {'zamknut': False, 'vislyachih': 0, 'sten': 0, 'dolya_krupnoj': 0.0}


def vhod_est(plan: dict) -> bool:
    return any(o.get('id') == 'd_entrance' for lv in _urovni(plan) for o in lv.get('openings') or [])


def okna_px(plan: dict, fit: dict, klassy: dict | None = None, razresheno: tuple = OKNA_KLASSY) -> list:
    """окна плана на листе: [(x, y, ширина_px)] — центр проёма вдоль стены от её начала (offset) через привязку.
    klassy — {id стены: класс нынешней мерки}: берутся только окна на стенах классов `razresheno` (окна на «выдуманных» и непроверенных стенах не идут); None — все окна."""
    topx, s = OS.TL.to_px_fn(fit)
    k = _k_cm(plan)
    out = []
    for lv in _urovni(plan):
        po_id = {w['id']: w for w in lv.get('walls') or []}
        for o in lv.get('openings') or []:
            w = po_id.get(o.get('wall'))
            if o.get('type') != 'window' or w is None:
                continue
            if klassy is not None and klassy.get(str(w['id'])) not in razresheno:
                continue
            A, B = [float(v) * k for v in w['from']], [float(v) * k for v in w['to']]
            L = math.hypot(B[0] - A[0], B[1] - A[1])
            if L <= 0:
                continue
            t = (float(o['offset']) + float(o['width']) / 2.0) * k / L
            c = topx([[A[0] + (B[0] - A[0]) * t, A[1] + (B[1] - A[1]) * t]])[0]
            out.append((float(c[0]), float(c[1]), float(o['width']) * k * s))
    return out


def shirina_okon_m(plan: dict) -> float:
    return sum(float(o['width']) for lv in _urovni(plan) for o in lv.get('openings') or [] if o.get('type') == 'window') * _k_cm(plan) / 100.0


def okna_pokryto(starye: list, novye: list) -> float:
    """доля ширины окон нынешнего (px листа), у которых есть окно нового рядом."""
    vsego = sum(w for _, _, w in starye)
    if vsego <= 0:
        return 1.0
    ok = 0.0
    for x, y, w in starye:
        lim = max(OKNO_ROVNO_PX_MIN, OKNO_ROVNO_DOLYA * w)
        if any(math.hypot(x - u, y - v) <= lim for u, v, _ in novye):
            ok += w
    return ok / vsego


# --- проверки и решение -----------------------------------------------------------------------------------------
def _p(imya: str, proshla: bool, podrobno: str) -> dict:
    return {'imya': imya, 'proshla': bool(proshla), 'podrobno': podrobno}


def proverki(star: dict, nov: dict, fit_star: dict | None = None, fit_nov: dict | None = None, por: dict | None = None, klassy_star: dict | None = None) -> list:
    """независимые от чернил проверки нового плана против нынешнего → [{'imya', 'proshla', 'podrobno'}] (шесть проверок, порядок фиксирован:
    комнат · площади · масштаб · контур · вход · окна).
    площади — по ФОРМЕ: разброс отношений площадь/подпись после деления на медиану (ровный сдвиг от толщины стены не штрафуется); масштаб — медиана этих отношений у нового в [MASSHTAB_MIN, MASSHTAB_MAX];
    окна — окна нынешнего только на стенах классов OKNA_KLASSY (`klassy_star` = {id стены: класс нынешней мерки}); без `klassy_star` — все окна нынешнего.
    `por` — необязательные пороги из правил (`ploshchad_dopusk`, `masshtab_min`, `masshtab_max`, `okna_dolya_min`); нет — из zamena.json."""
    por = por or {}
    dopusk = float(por.get('ploshchad_dopusk', PLOSHCHAD_DOPUSK))
    m_min, m_max = float(por.get('masshtab_min', MASSHTAB_MIN)), float(por.get('masshtab_max', MASSHTAB_MAX))
    okna_min = float(por.get('okna_dolya_min', OKNA_DOLYA_MIN))
    res = []
    ks, kn = komnat(star), komnat(nov)
    res.append(_p('комнат', kn >= ks, 'новый %d, нынешний %d' % (kn, ks)))
    fs, fn = forma_ploshchadej(star), forma_ploshchadej(nov)
    if fs['n'] == 0:
        res.append(_p('площади', True, 'неприменимо: у нынешнего нет подписей площади'))
    elif fn['n'] == 0:
        res.append(_p('площади', False, 'у нового нет подписей площади (у нынешнего %d)' % fs['n']))
    else:
        res.append(_p('площади', fn['razbros'] <= fs['razbros'] + dopusk,
                      'разброс формы новый %.0f %% (комнат с подписью %d), нынешний %.0f %% (%d)' % (100 * fn['razbros'], fn['n'], 100 * fs['razbros'], fs['n'])))
    if fn['n'] == 0:
        res.append(_p('масштаб', True, 'нет данных: у нового нет подписей площади'))
    else:
        res.append(_p('масштаб', m_min <= fn['mediana'] <= m_max,
                      'медиана площадь/подпись у нового %.2f (допустимо %.1f–%.1f), у нынешнего %s' % (fn['mediana'], m_min, m_max, 'н/д' if fs['mediana'] is None else '%.2f' % fs['mediana'])))
    kn_ = kontur(nov)
    res.append(_p('контур', kn_['zamknut'], 'стен %d, висячих концов %d, крупнейшая петля %.0f %%' % (kn_['sten'], kn_['vislyachih'], 100 * kn_['dolya_krupnoj'])))
    res.append(_p('вход', vhod_est(nov), 'есть' if vhod_est(nov) else 'нет d_entrance'))
    if fit_star and fit_nov:
        sw = okna_px(star, fit_star, klassy_star)
        if klassy_star is not None and not sw:
            res.append(_p('окна', True, 'неприменимо: у нынешнего нет окон на стенах «%s»' % '/'.join(OKNA_KLASSY)))
        else:
            dolya = okna_pokryto(sw, okna_px(nov, fit_nov))
            res.append(_p('окна', dolya >= okna_min, 'окон у нынешнего %d%s; покрыто новым %.0f %% ширины' % (
                len(sw), '' if klassy_star is None else ' (на стенах «%s»)' % '/'.join(OKNA_KLASSY), 100 * dolya)))
    else:
        ws, wn = shirina_okon_m(star), shirina_okon_m(nov)
        res.append(_p('окна', ws <= 0 or wn >= okna_min * ws, 'суммарная ширина новый %.1f м, нынешний %.1f м (без привязок)' % (wn, ws)))
    return res


def reshenie(star_ocenka: dict, nov_ocenka: dict, prov: list, vid: str = VID_PLAN) -> dict:
    """замена только при: нынешний «нехороший» И новый «хороший» (оба — `horoshij.ocenka`) И все проверки прошли. → {'zamenit': bool, 'prichina': строка для таблицы}."""
    if vid == VID_3D:
        return {'zamenit': False, 'prichina': 'нет: 3D-картинка'}
    if star_ocenka['horoshij']:
        return {'zamenit': False, 'prichina': 'нет: нынешний уже хороший (хорошие не трогаем)'}
    if not nov_ocenka['horoshij']:
        return {'zamenit': False, 'prichina': 'нет: новый не хороший по В3 (место %s, стен на линии %d из %d)' % (
            'верно' if nov_ocenka['mesto_verno'] else 'неверно', nov_ocenka['sten_na_linii'], nov_ocenka['sten'])}
    bad = [p['imya'] for p in prov if not p['proshla']]
    if bad:
        return {'zamenit': False, 'prichina': 'нет: не прошла проверка: ' + ', '.join(bad)}
    return {'zamenit': True, 'prichina': 'да: нынешний нехороший, новый хороший и все проверки прошли'}


# --- интерфейс второго прохода (T-27, r3): reshit ---------------------------------------------------------------------
NEZHILYE = ('кухн', 'ванн', 'санузел', 'сан.', 'с/у', 'туалет', 'wc', 'коридор', 'прихож', 'холл', 'тамбур', 'лоджи', 'балкон', 'гардероб', 'кладов', 'постиров', 'котел', 'терраc', 'террас', 'вестибюл', 'лестниц')
ZHILYE = ('гостин', 'спальн', 'детск', 'кабинет', 'комнат', 'жил', 'студи', 'зал', 'bedroom', 'living')
_RE_KOMNATNOST = None


def komnatnost_obyavleniya(listing_text: str = '', pravila: dict | None = None) -> int | None:
    """число комнат из правил (`komnat_obyavl`) или текста объявления («2-комнатная», «комнат: 2», «3к»); студия, нет числа или не 1–12 — None («нет данных»)."""
    import re
    global _RE_KOMNATNOST
    v = (pravila or {}).get('komnat_obyavl')
    if isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 12:
        return v
    t = listing_text or ''
    if not t.strip() or re.search(r'студи', t, re.I):
        return None
    if _RE_KOMNATNOST is None:
        _RE_KOMNATNOST = re.compile(r'комнат\w*\s*[:=\-—]?\s*(\d{1,2})(?!\d)|(?<![\d,.])(\d{1,2})\s*[-‑–]?\s*(?:комн\b|комнатн|к\.?\s*кв|к\b)', re.I)
    m = _RE_KOMNATNOST.search(t)
    n = int(m.group(1) or m.group(2)) if m else 0
    return n if 1 <= n <= 12 else None


def zhilyh_komnat(plan: dict) -> int | None:
    """жилых комнат по именам (кухня, санузел, коридор, лоджия… — не жилые); имена не читаются (меньше половины комнат с опознанным именем, например «1», «2») — None."""
    imena = [str(r.get('name') or '').strip().lower() for lv in _urovni(plan) for r in lv.get('rooms') or []]
    zh = sum(1 for n in imena if any(k in n for k in ZHILYE))
    nezh = sum(1 for n in imena if n and not any(k in n for k in ZHILYE) and any(k in n for k in NEZHILYE))
    if not imena or (zh + nezh) * 2 < len(imena):
        return None
    return zh


def komnatnost_proverka(star: dict, nov: dict, n_obyavl: int | None) -> dict:
    """жилых комнат нового = числу в объявлении. Нет числа или имена не читаются — ok=True, текст «нет данных» (не провал)."""
    if n_obyavl is None:
        return _p('komnatnost', True, 'нет данных: в объявлении нет комнатности')
    zn = zhilyh_komnat(nov)
    if zn is None:
        return _p('komnatnost', True, 'нет данных: имена комнат нового плана не читаются (объявление: %d)' % n_obyavl)
    zs = zhilyh_komnat(star)
    return _p('komnatnost', zn == n_obyavl, 'жилых комнат: объявление %d, новый %d, нынешний %s' % (n_obyavl, zn, 'н/д' if zs is None else zs))


def _kod(imya: str) -> str:
    return {'комнат': 'komnat', 'площади': 'ploshchadi', 'масштаб': 'masshtab', 'контур': 'kontur', 'вход': 'vhod', 'окна': 'okna', 'komnatnost': 'komnatnost'}.get(imya, imya)


def reshit(old: dict, new: dict, pravila: dict | None = None, listing_text: str = '') -> tuple:
    """Заменять ли нынешний план новым → (ok, pochemu, proverki=[{'kod', 'ok', 'tekst'}]). Интерфейс T-27 (`try_vtoroj_prohod.pravilo_zameny`).
    old/new = {'plan': dict, 'ocenka': {'horoshij', 'status', 'na_linii'}, 'celostnost': [{'kod', …}], 'fit': dict (необязательно)}; `pravila` — блок правил второго прохода (пороги `ploshchad_dopusk`,
    `okna_dolya_min`, `komnat_obyavl` — необязательно); `listing_text` — текст объявления ('' — нет).
    Заменить, только если нынешний НЕ хороший И новый хороший (по `ocenka`) И все проверки прошли; строка «почему» — по-русски, для отказа начинается с «не заменён: »."""
    pravila = pravila or {}
    po, pn = (old.get('ocenka') or {}), (new.get('ocenka') or {})
    plan_o, plan_n = old.get('plan') or {}, new.get('plan') or {}
    prov = [{'kod': 'staryj_nehoroshij', 'ok': not po.get('horoshij'), 'tekst': 'нынешний %s (место %s, на линии %s)' % ('хороший' if po.get('horoshij') else 'нехороший', po.get('status'), po.get('na_linii'))},
            {'kod': 'novyj_horoshij', 'ok': bool(pn.get('horoshij')), 'tekst': 'новый %s (место %s, на линии %s)' % ('хороший' if pn.get('horoshij') else 'не хороший', pn.get('status'), pn.get('na_linii'))}]
    for p in proverki(plan_o, plan_n, old.get('fit'), new.get('fit'), pravila, old.get('klassy')):
        prov.append({'kod': _kod(p['imya']), 'ok': p['proshla'], 'tekst': p['podrobno']})
    k = komnatnost_proverka(plan_o, plan_n, komnatnost_obyavleniya(listing_text, pravila))
    prov.append({'kod': 'komnatnost', 'ok': k['proshla'], 'tekst': k['podrobno']})
    kz = [c for c in (new.get('celostnost') or []) if isinstance(c, dict) and c.get('kod') == 'kontur_ne_zamknut']
    if kz:                                                      # строгая проверка целостности (shapely) ловит то, что прошло мою — контур не замкнут
        for p in prov:
            if p['kod'] == 'kontur' and p['ok']:
                p['ok'], p['tekst'] = False, p['tekst'] + '; целостность плана: контур не замкнут вокруг жилых комнат'
    bad = [p['kod'] for p in prov if not p['ok']]
    if po.get('horoshij'):
        return False, 'не заменён: нынешний план уже хороший, хорошие не трогаем', prov
    if bad:
        return False, 'не заменён: не прошло — ' + ', '.join(bad), prov
    return True, 'заменён: нынешний нехороший, новый хороший, все проверки прошли', prov


# --- замер боевым путём ---------------------------------------------------------------------------------------------
def steny_csv(path: Path) -> dict:
    """walls.csv замера наложения → {id стены: класс} (строки без длины — не стены, как у сборки)."""
    if not Path(path).is_file():
        return {}
    with Path(path).open(encoding='utf-8') as f:
        return {r['стена']: r['класс'] for r in csv.DictReader(f) if r.get('длина_px')}


def izmerit(plan_path: str, sheet_path: str, fit_path: str, out_dir: str, snap: str, py: str = sys.executable, timeout: int = 1500) -> dict:
    """место (статус «легло»/…) и стены плана на листе БЕЗ поиска места, привязка `fit_path`: `overlay_po_poisku.py` снимка (как сборка тура) → колонка + walls.csv.
    → {'kolonka': {...}, 'nyneshnie': {id: класс}}; сбой замера — исключение с хвостом stderr."""
    r = subprocess.run([py, '-B', '-I', str(HERE.parent / 'overlay_po_poisku.py'), '--snap', snap, '--plan', plan_path, '--sheet', sheet_path, '--out', out_dir, '--fit', fit_path],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError('замер упал: ' + (r.stderr or r.stdout)[-400:])
    kol = json.loads(r.stdout.strip().splitlines()[-1])
    return {'kolonka': kol, 'nyneshnie': steny_csv(Path(out_dir) / 'walls.csv')}


def ocenit(plan: dict, sheet_gray, fit: dict, status: str, nyneshnie: dict, kind: str = VID_PLAN) -> dict:
    """В3 по режиму Д одного плана: статус места (`status`) и классы нынешней мерки (`nyneshnie`) приходят из `izmerit`; здесь — мерка сечений (`os_po_secheniyam.izmerit`) и `horoshij.ocenka`."""
    novye = OS.izmerit(plan, sheet_gray, fit)['steny']
    return HOR.ocenka(kind, status, nyneshnie, novye, plan=plan, vkl_d=True, opredelenie='В3')
