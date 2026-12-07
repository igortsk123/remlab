"""Точки читателя на листе — ПОДСКАЗКА места стен (T-20261207-17; владелец TG 4052/4054/4063; совет 274 § 2–3).

Модель вместе с метрами отдаёт `wall.px_from`, `wall.px_to` (пиксели присланной картинки) и `image_px`. Метры и форма плана — главные; точка только говорит, ГДЕ на листе искать линию.
Правило вето: стену «на линии» не трогаем никогда; двигаем только туда, где на листе есть линия; сдвиг — целиком, без поворота; углы плана не меняются.

Ш1 `razobrat` — разбор и отбраковка, перевод в пиксели листа. Ш2 `sverit` — устойчивое подобие «метры → точки», годен ли лист. Ш3 `start_fit`, `rashozhdenie` — ещё один старт привязки
(`steny/work/vetka_fit.py`). Ш4 `podskazki`, `vrezka` — по каждой стене в `podtyazhka`; `ushli_ot_tochki` — пластилин не уводит притянутую стену. Форму держат прежние сверки подтяжки и пластилина (своих нет). Ш5 `stolbec` — `tochka_tau` в walls.csv.

Файл `tochki.json` лежит рядом с планом ответа; ключ листа — sha256 картинки (выправленный поиском формы лист добавляется своей записью). Нет полей точек в плане — файла нет и поведение прежнее.
Выключатель `vkl_tochki` (`rules/podtyazhka.json`; env `VKL_TOCHKI` 1/0 главнее): ВЫКЛ — точки только измеряются (журнал, `tochka_tau`), ничего не двигают. Числа — `rules/tochki.json`."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
FAJL = 'tochki.json'
UNIT = {'cm': 1.0, 'm': 100.0, 'mm': 0.1}
TOLSHCHINA_PO_VIDU = {'exterior': 30.0, 'partition': 8.0}      # как `vetka_fit.segs_of`
TOLSHCHINA_PROCHAYA = 12.0


def chisla() -> dict:
    return json.loads((HERE / 'rules' / 'tochki.json').read_text(encoding='utf-8'))


def vklyucheno(R: dict | None = None) -> bool:
    """env `VKL_TOCHKI` ('1'/'0') → ключ в R → `rules/podtyazhka.json`. Только булево true включает; файла нет — ВЫКЛ."""
    env = os.environ.get('VKL_TOCHKI')
    if env in ('0', '1'):
        return env == '1'
    if R is not None and 'vkl_tochki' in R:
        return R['vkl_tochki'] is True
    for p in (HERE / 'rules' / 'podtyazhka.json', HERE / 'podtyazhka.json'):      # репо | плоский снимок
        try:
            return json.loads(p.read_text(encoding='utf-8')).get('vkl_tochki') is True
        except (OSError, ValueError):
            continue
    return False


def tau(th_cm: float, s: float, C: dict) -> float:
    """допуск стены, px: толщина стены в пикселях + запас, не меньше пола."""
    return max(float(C['tau_min_px']), th_cm * s + float(C['tau_zapas_px']))


def _tolshchina_cm(w: dict, k: float) -> float:
    return float(w['thickness']) * k if w.get('thickness') else TOLSHCHINA_PO_VIDU.get(w.get('kind'), TOLSHCHINA_PROCHAYA)


def _para(v):
    """[x, y] из конечных чисел или None."""
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        return None
    if not all(isinstance(a, (int, float)) and not isinstance(a, bool) and math.isfinite(a) for a in v):
        return None
    return [float(v[0]), float(v[1])]


def est_polya(plan: dict) -> bool:
    return any('px_from' in w or 'px_to' in w for lv in plan.get('levels') or [] for w in lv.get('walls') or [])


def masshtab(steny: list, C: dict) -> float | None:
    """px листа на см — медиана по стенам длиной от `masshtab_dlina_cm` с обеими точками."""
    v = []
    for w in steny:
        a, b = w['q']
        if a is None or b is None:
            continue
        L = math.dist(*w['m'])
        if L >= C['masshtab_dlina_cm']:
            v.append(math.dist(a, b) / L)
    return float(np.median(v)) if v else None


def uzly(steny: list, C: dict) -> list:
    """узлы плана: концы стен одного уровня с одними метрами. → [{'uroven', 'm': (2,), 'q': [точки], 'th_cm', 'ssylki': [(стена, конец)]}]."""
    out = []
    for i, w in enumerate(steny):
        for e in (0, 1):
            m = np.array(w['m'][e], float)
            u = next((u for u in out if u['uroven'] == w['uroven'] and float(np.hypot(*(u['m'] - m))) <= C['uzel_cm']), None)
            if u is None:
                u = {'uroven': w['uroven'], 'm': m, 'q': [], 'th_cm': 0.0, 'ssylki': []}
                out.append(u)
            u['th_cm'] = max(u['th_cm'], w['th_cm'])
            u['ssylki'].append((i, e))
            if w['q'][e] is not None:
                u['q'].append(w['q'][e])
    return out


# ---------- Ш1 ----------

def razobrat(plan: dict, pasport: dict | None, C: dict | None = None) -> dict | None:
    """Ответ модели → точки в пикселях ЛИСТА. `pasport` — {'razmer_do': [W, H] листа, 'razmer_posle': [W, H] отправленной картинки} (паспорт вызова).
    None — в плане нет полей точек (ничего не пишем). Иначе {'ok', 'prichina', 'steny': [{'uroven','id','kind','m','q','th_cm'}], 'vykinuto': {...}}."""
    if not est_polya(plan):
        return None
    C = C or chisla()
    vyk = {'vne_kartinki': 0, 'uzel_spor': 0, 'ne_chislo': 0}

    def net(pochemu):
        return {'ok': False, 'prichina': pochemu, 'steny': [], 'vykinuto': vyk}

    do, posle = (_para((pasport or {}).get(k)) for k in ('razmer_do', 'razmer_posle'))
    if not do or not posle or min(do + posle) <= 0:
        return net('точки: нет паспорта размера картинки')
    imp = _para(plan.get('image_px'))
    if imp is None or max(abs(imp[0] - posle[0]), abs(imp[1] - posle[1])) > C['razmer_dopusk_px']:
        return net('точки: размер не тот (ответ %s, отправлено %s)' % (plan.get('image_px'), [int(v) for v in posle]))
    k = UNIT.get(plan.get('units', 'cm'), 1.0)
    kx, ky = posle[0] / do[0], posle[1] / do[1]
    steny = []
    for li, lv in enumerate(plan.get('levels') or []):
        for w in lv.get('walls') or []:
            a, b = _para(w.get('from')), _para(w.get('to'))
            if not w.get('id') or a is None or b is None:
                continue
            q, byli = [], False
            for pole in ('px_from', 'px_to'):
                p = _para(w.get(pole))
                if p is None:
                    vyk['ne_chislo'] += pole in w
                elif not (0 <= p[0] <= posle[0] and 0 <= p[1] <= posle[1]):
                    vyk['vne_kartinki'] += 1
                    p, byli = None, True
                else:
                    p = [round(p[0] / kx, 2), round(p[1] / ky, 2)]
                q.append(p)
            steny.append({'uroven': li, 'id': w['id'], 'kind': w.get('kind'), 'm': [[a[0] * k, a[1] * k], [b[0] * k, b[1] * k]], 'q': q, 'th_cm': _tolshchina_cm(w, k), 'byli': byli})
    s = masshtab(steny, C)
    if s is None:
        return net('точки: нет ни одной стены с двумя точками')
    for u in uzly(steny, C):                                  # один узел — разные пиксели дальше τ: этим точкам не верим
        if len(u['q']) >= 2:
            Q = np.array(u['q'], float)
            if float(np.hypot(*(Q - np.median(Q, axis=0)).T).max()) > tau(u['th_cm'], s, C):
                vyk['uzel_spor'] += 1
                for i, e in u['ssylki']:
                    steny[i]['q'][e], steny[i]['byli'] = None, True
    return {'ok': True, 'prichina': None, 'steny': steny, 'vykinuto': vyk, 'sheet_view': plan.get('sheet_view'), 'vypryamlen': (pasport or {}).get('list_vypryamlen') is True}


# ---------- Ш2 ----------

def _podobie_mnk(M, Q, rot_max):
    """МНК-подобие M (см) → Q (px): (s, угол рад, t). Угол ограничен ±rot_max."""
    mc, qc = M.mean(0), Q.mean(0)
    A, B = M - mc, Q - qc
    n = float((A ** 2).sum())
    if n <= 1e-9:
        return None
    th = math.atan2(float((A[:, 0] * B[:, 1] - A[:, 1] * B[:, 0]).sum()), float((A * B).sum()))
    th = max(-rot_max, min(rot_max, th))
    R = np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]])
    s = float(((A @ R.T) * B).sum()) / n
    return s, th, qc - s * (R @ mc)


def primenit(sim, M):
    s, th, t = sim
    R = np.array([[math.cos(th), -math.sin(th)], [math.sin(th), math.cos(th)]])
    return s * (np.asarray(M, float).reshape(-1, 2) @ R.T) + t


def sverit(steny: list, C: dict | None = None) -> dict:
    """Ш2: узлы «метры → точки» — одно подобие (масштаб, поворот ≤ `rot_max_grad`, сдвиг), устойчиво к выбросам (перебор пар узлов, без случайности).
    → {'goden', 'prichina', 'uzlov', 'soglasnyh', 'dolya', 'med_ost_tau', 'sim', 'M', 'Q', 'tau', 'v_soglasii'}."""
    C = C or chisla()
    res = {'goden': False, 'prichina': None, 'uzlov': 0, 'soglasnyh': 0, 'dolya': 0.0, 'med_ost_tau': None, 'sim': None}
    s0 = masshtab(steny, C)
    if s0 is None:
        return dict(res, prichina='мало точек')
    U = uzly(steny, C)
    s_tochkami = [u for u in U if u['q']]
    vsego = len(s_tochkami) + sum(1 for u in U if not u['q'] and any(steny[i].get('byli') for i, _e in u['ssylki']))
    res['uzlov'] = vsego
    if len(s_tochkami) < C['uzlov_min']:
        return dict(res, prichina='мало узлов с точками: %d' % len(s_tochkami))
    M = np.array([u['m'] for u in s_tochkami], float)
    Q = np.array([np.median(np.array(u['q'], float), axis=0) for u in s_tochkami])
    T = np.array([tau(u['th_cm'], s0, C) for u in s_tochkami])
    rot_max = math.radians(C['rot_max_grad'])
    diag = float(np.hypot(*(M.max(0) - M.min(0))))
    ii, jj = np.triu_indices(len(M), 1)
    daleko = np.hypot(*(M[ii] - M[jj]).T) >= C['para_dolya_diag'] * diag
    ii, jj = ii[daleko], jj[daleko]
    shag = max(1, len(ii) // int(C['par_max']))
    best = None
    for i, j in zip(ii[::shag], jj[::shag]):
        sim = _podobie_mnk(M[[i, j]], Q[[i, j]], math.pi)
        if sim is None or abs(sim[1]) > rot_max or not 0.7 * s0 <= sim[0] <= 1.4 * s0:
            continue
        d = np.hypot(*(primenit(sim, M) - Q).T)
        inl = d <= T
        key = (int(inl.sum()), -float(np.minimum(d / T, 1.0).sum()))
        if best is None or key > best[0]:
            best = (key, sim, inl)
    if best is None:
        return dict(res, prichina='подобие не найдено (поворот или масштаб вне пределов)')
    sim, inl = best[1], best[2]
    for _ in range(3):                                       # уточнение по согласным
        if inl.sum() < 2:
            break
        sim2 = _podobie_mnk(M[inl], Q[inl], rot_max)
        if sim2 is None:
            break
        inl2 = np.hypot(*(primenit(sim2, M) - Q).T) <= T
        if inl2.sum() < inl.sum():
            break
        sim, inl = sim2, inl2
    d = np.hypot(*(primenit(sim, M) - Q).T)
    res.update(soglasnyh=int(inl.sum()), dolya=round(float(inl.sum()) / max(vsego, 1), 3), med_ost_tau=round(float(np.median(d / T)), 3),
               sim=sim, M=M, Q=Q, tau=T, v_soglasii=inl)
    if inl.sum() < C['uzlov_min']:
        return dict(res, prichina='согласных узлов %d меньше %d' % (inl.sum(), C['uzlov_min']))
    if res['dolya'] < C['dolya_min']:
        return dict(res, prichina='согласны %.0f %% узлов' % (100 * res['dolya']))
    span, vs = M[inl].max(0) - M[inl].min(0), M.max(0) - M.min(0)
    if any(span[a] < C['razbros_dolya'] * max(vs[a], 1e-9) or vs[a] <= 0 for a in (0, 1)):
        return dict(res, prichina='согласные узлы вдоль одной оси')
    return dict(res, goden=True)


def svodka_sverki(v: dict) -> dict:
    return {k: v.get(k) for k in ('goden', 'prichina', 'uzlov', 'soglasnyh', 'dolya', 'med_ost_tau')}


# ---------- файл ----------

def _sha(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def pasport_iz_calls(calls, sid: str) -> dict | None:
    """последняя строка вызова `<лист>__b` с обоими размерами в calls.jsonl."""
    try:
        rows = [json.loads(x) for x in Path(calls).read_text(encoding='utf-8').splitlines() if x.strip()]
    except (OSError, ValueError):
        return None
    for r in reversed(rows):
        if str(r.get('id', '')).startswith(sid + '__b') and r.get('razmer_do') and r.get('razmer_posle'):
            return {'razmer_do': r['razmer_do'], 'razmer_posle': r['razmer_posle']}
    return None


def zapisat(papka, plan_otveta: dict, pasport: dict | None, list_put) -> dict | None:
    """`<папка>/tochki.json` из сырого ответа модели; плана без полей точек — ничего не пишет и возвращает None."""
    D = razobrat(plan_otveta, pasport)
    if D is None:
        return None
    D = dict(D, list_sha256=_sha(list_put), kriv=None if D.get('vypryamlen') else zamer_krivizny(list_put))
    p = Path(papka) / FAJL
    tmp = p.with_name(p.name + '.tmp')
    tmp.write_text(json.dumps(D, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, p)
    return D


def dobavit_koncy(papka, labels_json, list_chitatelya) -> int:
    """дописать в `tochki.json` концы размеров из ответа читателя подписей, если он читал ТУ ЖЕ картинку (иначе доли 0–1000 — от другого кадра). → сколько размеров."""
    from PIL import Image
    D = prochitat(papka)
    if not D or not D.get('ok') or _sha(list_chitatelya) != D.get('list_sha256'):
        return 0
    W, H = Image.open(list_chitatelya).size
    D['koncy'] = razobrat_koncy(json.loads(Path(labels_json).read_text(encoding='utf-8')).get('dims'), W, H)
    p = Path(papka) / FAJL
    tmp = p.with_name(p.name + '.tmp')
    tmp.write_text(json.dumps(D, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, p)
    return len(D['koncy'])


def prochitat(papka) -> dict | None:
    try:
        return json.loads((Path(papka) / FAJL).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def dlya_lista(papka, list_put) -> dict | None:
    """точки в пикселях ИМЕННО этой картинки (исходный лист или добавленный выправленный); иначе None."""
    D = prochitat(papka)
    if not D or not D.get('ok'):
        return None
    sha = _sha(list_put)
    if sha == D.get('list_sha256'):
        return D
    z = (D.get('listy') or {}).get(sha)
    return dict(D, steny=z, koncy=(D.get('listy_koncy') or {}).get(sha) or []) if z else None


def obratno(fun, Q, shagov: int = 12):
    """обратное к гладкой карте `fun` (px выправленного → px исходного) для точек Q исходного листа — Ньютон с численным якобианом."""
    Q = np.asarray(Q, float).reshape(-1, 2)
    X = Q.copy()
    for _ in range(shagov):
        F = fun(X)
        dx, dy = fun(X + [1.0, 0.0]) - F, fun(X + [0.0, 1.0]) - F
        det = dx[:, 0] * dy[:, 1] - dy[:, 0] * dx[:, 1]
        det = np.where(np.abs(det) < 1e-9, 1.0, det)
        r = Q - F
        X = X + np.stack([(r[:, 0] * dy[:, 1] - r[:, 1] * dy[:, 0]) / det, (r[:, 1] * dx[:, 0] - r[:, 0] * dx[:, 1]) / det], 1)
    return X


def perenesti(D: dict, fun) -> list:
    """стены с точками, перенесёнными на выправленный лист; точка, не сошедшаяся при обращении карты, выкидывается."""
    steny = copy.deepcopy(D['steny'])
    mesta = [(i, e) for i, w in enumerate(steny) for e in (0, 1) if w['q'][e] is not None]
    if not mesta:
        return steny
    Q = np.array([steny[i]['q'][e] for i, e in mesta], float)
    X = obratno(fun, Q)
    ok = np.hypot(*(fun(X) - Q).T) <= 1.0
    for (i, e), x, g in zip(mesta, X, ok):
        steny[i]['q'][e] = [round(float(x[0]), 2), round(float(x[1]), 2)] if g else None
    return steny


def dobavit_list(papka, list_put, fun) -> list | None:
    """записать в `tochki.json` точки для выправленного листа `list_put`."""
    D = prochitat(papka)
    if not D or not D.get('ok'):
        return None
    steny = perenesti(D, fun)
    D.setdefault('listy', {})[_sha(list_put)] = steny
    koncy = copy.deepcopy(D.get('koncy') or [])
    for d in koncy:
        d['p'] = [[round(float(a), 2) for a in q] for q in obratno(fun, d['p'])]
    D.setdefault('listy_koncy', {})[_sha(list_put)] = koncy
    p = Path(papka) / FAJL
    tmp = p.with_name(p.name + '.tmp')
    tmp.write_text(json.dumps(D, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, p)
    return steny


# ---------- Ш3 ----------

def start_fit(D: dict, C: dict | None = None):
    """(s, tx, ty) для `vetka_fit.fit` (без поворота: подгонка его не ищет) по согласным узлам; лист не годен — None."""
    C = C or chisla()
    v = sverit(D['steny'], C)
    if not v['goden'] or kosoj_list(D):
        return None
    s = v['sim'][0]
    t = v['Q'][v['v_soglasii']].mean(0) - s * v['M'][v['v_soglasii']].mean(0)
    return float(s), float(t[0]), float(t[1])


def rashozhdenie(v: dict, topx):
    """D: медиана расстояния между местом узла по привязке и по точкам (согласные узлы), px и в τ."""
    d = np.hypot(*(np.asarray(topx(v['M'][v['v_soglasii']]), float) - primenit(v['sim'], v['M'][v['v_soglasii']])).T)
    t = float(np.median(v['tau'][v['v_soglasii']]))
    return float(np.median(d)), float(np.median(d)) / t


# ---------- Ш4 ----------

def _ta_zhe(w_raw: dict, A, B, C: dict) -> bool:
    """текущая стена (см) — та же, что в ответе: направление и место близки."""
    a, b = np.array(w_raw['m'][0], float), np.array(w_raw['m'][1], float)
    u, v = b - a, np.asarray(B, float) - np.asarray(A, float)
    lu, lv = float(np.hypot(*u)), float(np.hypot(*v))
    if lu < 1e-6 or lv < 1e-6:
        return False
    cos = min(1.0, abs(float(u @ v)) / (lu * lv))
    n = np.array([-u[1], u[0]]) / lu
    mid = (np.asarray(A, float) + np.asarray(B, float)) / 2
    return math.degrees(math.acos(cos)) <= C['ta_zhe_grad'] and abs(float((mid - a) @ n)) <= C['ta_zhe_cm']


def podskazki(D: dict, tekushchie: list, topx, s: float, C: dict | None = None) -> tuple:
    """`tekushchie` — [(ключ=(уровень, id), A см, B см)]. `topx` — см плана → px того листа, на котором лежат точки D.
    Общее расхождение мест (Ш3) вычитается: линия подсказки = место узла по привязке + отклонение точки от подобия.
    → (сводка листа, {ключ: {'h' px по нормали стены, 'r', 'tau', 'doveryat', 'liniya' px, 'liniya_cm'}})."""
    C = C or chisla()
    v = sverit(D['steny'], C)
    sv = svodka_sverki(v)
    if not v['goden']:
        return sv, {}
    d_px, d_tau = rashozhdenie(v, topx)
    sv.update(D_px=round(d_px, 1), D_tau=round(d_tau, 2), mesto_sporit=d_tau > C['mesto_spor_tau'])
    po_id = {(w['uroven'], w['id']): w for w in D['steny']}
    out = {}
    for key, A, B in tekushchie:
        w = po_id.get(key)
        if w is None or w['q'][0] is None or w['q'][1] is None or not _ta_zhe(w, A, B, C):
            continue
        pa, pb = np.asarray(topx([A, B]), float)
        L = float(np.hypot(*(pb - pa)))
        if L < 1.0:
            continue
        u = (pb - pa) / L
        n = np.array([-u[1], u[0]])
        m = np.array(w['m'], float)
        P = np.asarray(topx(m), float) + (np.array(w['q'], float) - primenit(v['sim'], m))
        h = [float((p - pa) @ n) for p in P]
        t = tau(w['th_cm'], s, C)
        out[key] = {'h': (h[0] + h[1]) / 2, 'r': abs(h[0] - h[1]), 'tau': t, 'doveryat': abs(h[0] - h[1]) <= t, 'liniya': P, 'th_cm': w['th_cm']}
    return sv, out


def na_linii(dt, pa, pb, s: float, kind, C: dict | None = None) -> bool:
    """та же мерка «на линии», что у `vetka_fit` (walls.csv, CORRECT_V2): доля оси на чернилах ≥ 0,7 или ось между двух граней одной стены на ≥ 0,6 длины."""
    C = C or chisla()
    H, W = dt.shape
    L = float(np.hypot(*(pb - pa)))
    if L <= 0:
        return False
    P = pa[None] + (pb - pa)[None] * np.linspace(0, 1, max(2, int(L / 2) + 1))[:, None]

    def pik(Q):
        xi, yi = np.rint(Q[..., 0]).astype(int), np.rint(Q[..., 1]).astype(int)
        ok = (xi >= 0) & (xi < W) & (yi >= 0) & (yi < H)
        d = np.full(xi.shape, np.inf)
        d[ok] = dt[yi[ok], xi[ok]]
        return d
    if float((pik(P) <= C['na_linii_tol_px']).mean()) >= C['na_linii_dolya']:
        return True
    n = np.array([-(pb - pa)[1], (pb - pa)[0]]) / L
    gap = (C['grani_naruzh_cm'] if kind == 'exterior' else C['grani_vnutr_cm']) * s
    ds = np.arange(1, int(gap) + 2)

    def blizhajshaya(znak):
        hit = pik(P[:, None, :] + znak * n[None, None, :] * ds[None, :, None]) == 0
        return np.where(hit.any(1), ds[hit.argmax(1)], 10 ** 9)
    return float((blizhajshaya(-1) + blizhajshaya(1) <= gap).mean()) >= C['grani_dolya']


def polosa_okolo(dt, pa, pb, h: float, tau_px: float, t_px: float, C: dict | None = None):
    """параллельная стене полоса чернил той же толщины (± половина) с серединой не дальше τ от подсказки h (px по нормали), закрывающая ≥ `polosa_dolya` длины.
    Одна залитая полоса или две тонкие грани. → (смещение середины px, доля длины) | None."""
    C = C or chisla()
    H, W = dt.shape
    L = float(np.hypot(*(pb - pa)))
    if L < 4:
        return None
    u = (pb - pa) / L
    n = np.array([-u[1], u[0]])
    kraj = min(tau_px, 0.1 * L)
    P = pa[None] + u[None] * np.arange(kraj, L - kraj + 0.5, 2.0)[:, None]
    if len(P) < 2:
        return None
    t_px = max(t_px, 2.0)
    offs = np.arange(int(math.floor(h - tau_px - t_px)), int(math.ceil(h + tau_px + t_px)) + 1)
    Q = P[None, :, :] + n[None, None, :] * offs[:, None, None]
    xi, yi = np.rint(Q[..., 0]).astype(int), np.rint(Q[..., 1]).astype(int)
    ok = (xi >= 0) & (xi < W) & (yi >= 0) & (yi < H)
    hit = np.zeros(xi.shape, bool)
    hit[ok] = dt[yi[ok], xi[ok]] == 0
    cov = hit.mean(1)
    runs, cur = [], []
    for o, c in zip(offs, cov):
        if c >= C['polosa_dolya']:
            cur.append((float(o), float(c)))
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    lo, hi = 0.5 * t_px, 1.5 * t_px + 1.0
    cand = []
    for i, r in enumerate(runs):
        for r2 in runs[i:]:
            w = r2[-1][0] - r[0][0] + 1
            if lo <= w <= hi:
                mid = (r[0][0] + r2[-1][0]) / 2
                if abs(mid - h) <= tau_px:
                    cand.append((abs(mid - h), mid, min(max(c for _o, c in r), max(c for _o, c in r2))))
    if not cand:
        return None
    _d, mid, c = min(cand)
    return mid, c


def _ot_pryamoj(P, A, B) -> float:
    """среднее расстояние точек P от прямой A–B."""
    A, B = np.asarray(A, float), np.asarray(B, float)
    u = (B - A) / max(float(np.hypot(*(B - A))), 1e-9)
    n = np.array([-u[1], u[0]])
    return float(np.mean([abs(float((np.asarray(p, float) - A) @ n)) for p in P]))


def vrezka(pred: dict, geo: dict, stena, topx, dt, s: float, D: dict, zam, R: dict, d_min_cm: float, C: dict | None = None) -> dict:
    """Ш4 — правит строки `pred` подтяжки на месте. `stena(li, i)` → `podtyazhka.Stena`. `zam` — стены, двигавшиеся человеком.
    Старшинство (совет 275): чернила → форма → метры/напечатанные размеры → подсказки. Потолок сдвига — не выше действующего у подтяжки.
    Косой невыпрямленный лист — ничего не двигаем и не запрещаем. Стена на линии — ничего.
    б) подтяжка уже хочет сдвиг: точка Claude выбирает линию или запрещает; конец Gemini может запретить.
    в) подтяжка молчит: только два голоса (Claude + конец Gemini в пределах τ) ИЛИ Claude + сдвиг улучшает напечатанный размер. Gemini один стену не двигает.
    → сводка листа + счётчики + `derzhat` (для сторожа пластилина)."""
    C = C or chisla()
    tek = [((li, w.get('id')), wcm[i][0], wcm[i][1]) for li, (walls, wcm, _o) in geo.items() for i, w in enumerate(walls)]
    sv, hints = podskazki(D, tek, topx, s, C)
    sv.update(predlozheno_b=0, predlozheno_v=0, zapreshcheno_b=0, zapret_gemini=0, zapret_razmera=0, sten_s_tochkoj=len(hints), sten_s_koncom=0, derzhat=[])
    kosoj = kosoj_list(D)
    sv['kosoj'] = kosoj
    kv = koncy_sverka(D.get('koncy') or [], dt, s, C)
    sv['koncy'] = {x: kv[x] for x in ('dano', 'godnyh', 'goden', 'prichina')}
    if kosoj:
        return sv
    th_otv = {(w['uroven'], w['id']): w['th_cm'] for w in D['steny']}      # толщина стены, см — из ответа с точками
    po_klyuchu = {}
    for li, (walls, wcm, _o) in geo.items():
        for i, w in enumerate(walls):
            st = stena(li, i)
            po_klyuchu[(li, w.get('id'))] = (st.pa, st.pb, th_otv.get((li, w.get('id')), TOLSHCHINA_PROCHAYA) * s)
    gem, svyazi = adresa(kv['razmery'], [(key, *v) for key, v in po_klyuchu.items()], C) if kv['goden'] else ({}, [])
    sv['sten_s_koncom'] = len(gem)
    if not hints and not gem:
        return sv
    zam = set(zam or ())
    predel = float(R['lesenka_predel_cm'])
    if R.get('polosa_predel_max_cm'):
        predel = min(predel, float(R['polosa_predel_max_cm']))
    A_inv = None
    for li, (walls, wcm, _o) in geo.items():
        for i, w in enumerate(walls):
            key = (li, w.get('id'))
            h, g = hints.get(key), gem.get(key)
            p = pred.get((li, i))
            if (h is None and g is None) or p is None or w.get('id') in zam:
                continue
            if h is not None and not h['doveryat']:               # концы точки расходятся поперёк — подсказки у стены нет
                continue
            if h is not None and g is not None and do_polosy(h['h'], g) > 2 * h['tau']:      # источники спорят — не слушаем оба
                continue
            st = stena(li, i)
            if st.L < R['min_dlina_cm'] or na_linii(dt, st.pa, st.pb, s, w.get('kind'), C):
                continue
            t_px = po_klyuchu[key][2]
            baza = {k: p[k] for k in ('id', 'kind', 'uroven') if k in p}
            _u, n_st = _normal(st.pa, st.pb)

            def uvodit(x_px):                                     # конец Gemini: сдвиг уводит стену из его полосы, а в полосе есть линия листа
                return (g is not None and do_polosy(x_px, g) > do_polosy(0.0, g) + 0.5
                        and polosa_okolo(dt, st.pa, st.pb, g['h'], g['t'], t_px, C) is not None)

            def huzhe_razmer(x_px):                               # (в) напечатанный размер совпадает хуже больше чем на толщину стены
                return any(posle > do + t_px / s for do, posle in razmer_do_posle(key, x_px, svyazi, po_klyuchu, s))

            def luchshe_razmer(x_px):
                v = razmer_do_posle(key, x_px, svyazi, po_klyuchu, s)
                return bool(v) and all(posle <= do + C['razmer_luchshe_cm'] for do, posle in v) and any(posle < do - C['razmer_luchshe_cm'] for do, posle in v)

            def sdvig():
                z = polosa_okolo(dt, st.pa, st.pb, h['h'], h['tau'], t_px, C)
                if z is None:
                    return None
                d = st.cm(z[0])
                if not d_min_cm <= abs(d) <= predel or uvodit(z[0]) or huzhe_razmer(z[0]):
                    return None
                return d, z[1], z[0]

            def zapretit(pochemu, schet):
                pred[(li, i)] = dict(baza, reshenie='net', prichina=pochemu, zapret_tochki=True)
                sv[schet] += 1

            if p.get('reshenie') == 'dvigat':
                if p.get('povorot'):
                    cel = np.asarray(topx([p['povorot']['A'], p['povorot']['B']]), float)
                else:
                    cel = np.asarray(st.px_line(float(p.get('d_cm') or 0.0)), float)
                x_cel = float((cel.mean(0) - st.pa) @ n_st)
                po_tochke = h is None or _ot_pryamoj(cel, h['liniya'][0], h['liniya'][1]) <= h['tau']
                if po_tochke and not uvodit(x_cel) and not huzhe_razmer(x_cel):
                    continue
                z = None if po_tochke else sdvig()
                if z is None:
                    if uvodit(x_cel):
                        zapretit('спорит с концом размера Gemini', 'zapret_gemini')
                    elif huzhe_razmer(x_cel):
                        zapretit('напечатанный размер станет хуже', 'zapret_razmera')
                    else:
                        zapretit('спорит с точкой Claude', 'zapreshcheno_b')
                    continue
                chto = 'b'
            else:
                if h is None or abs(h['h']) <= h['tau']:
                    continue
                z = sdvig()
                if z is None:
                    continue
                dva = g is not None and do_polosy(h['h'], g) <= h['tau'] and do_polosy(z[2], g) <= h['tau']
                if not dva and not luchshe_razmer(z[2]):
                    continue
                chto = 'v'
            pred[(li, i)] = dict(baza, reshenie='dvigat', prichina='по подсказке на листе', d_cm=round(float(z[0]), 1), uv=round(0.1 * z[1], 3),
                                 predel_cm=predel, ochered='Б', tochka=chto)
            sv['predlozheno_' + chto] += 1
            if A_inv is None:                                # px → см плана (привязка аффинная)
                o, ex, ey = np.asarray(topx([[0.0, 0.0], [100.0, 0.0], [0.0, 100.0]]), float)
                A_inv = (o, np.linalg.inv(np.stack([(ex - o) / 100.0, (ey - o) / 100.0], 1)))
            liniya_px = h['liniya'] if h is not None else cel
            liniya_cm = [(A_inv[1] @ (q - A_inv[0])).round(2).tolist() for q in liniya_px]
            sv['derzhat'].append({'uroven': li, 'id': w.get('id'), 'liniya_cm': liniya_cm, 'tau_cm': round(tau(th_otv.get(key, TOLSHCHINA_PROCHAYA), s, C) / s, 1)})
    return sv


# ---------- пластилин ----------

def _steny_cm(plan: dict) -> dict:
    k = UNIT.get(plan.get('units', 'cm'), 1.0)
    return {(li, w.get('id')): (np.array(w['from'], float) * k, np.array(w['to'], float) * k)
            for li, lv in enumerate(plan.get('levels') or []) for w in lv.get('walls') or [] if w.get('id')}


def ushli_ot_tochki(plan_do: dict, plan: dict, derzhat: list) -> list:
    """стены, подтянутые по точке, которые следующий шаг (пластилин) увёл дальше τ от прямой подсказки. → [id]. Форму проверяют сами подтяжка и пластилин — здесь только место."""
    s0, s1 = _steny_cm(plan_do), _steny_cm(plan)
    out = []
    for d in derzhat or []:
        key = (d['uroven'], d['id'])
        if key not in s0 or key not in s1:
            continue
        a, b = d['liniya_cm']
        if _ot_pryamoj(s1[key], a, b) > max(d['tau_cm'], _ot_pryamoj(s0[key], a, b) + 0.5):
            out.append(d['id'])
    return sorted(set(out))


# ---------- косой лист (совет 275b п.3) ----------

def kosoj_list(D: dict) -> str | None:
    """None — ровный или выпрямленный до чтения; иначе причина «косой». Косой = не выпрямлен И (замер линий листа выше порога ИЛИ модель не сказала "flat"); спорят — косой."""
    if D.get('vypryamlen') is True:
        return None
    pochemu = []
    if D.get('kriv') is True:
        pochemu.append('линии листа кривые')
    if D.get('sheet_view') != 'flat':
        pochemu.append('модель: sheet_view %s' % (D.get('sheet_view') or 'не дан'))
    return ', '.join(pochemu) or None


def zamer_krivizny(list_put) -> bool | None:
    """замер линий листа тем же кодом, что у выпрямления до чтения (`vypryamlenie_do`, T-20261207-18: `otrezki` → `zamer` → `nuzhno`). Модуля нет или сбой — None (голоса нет)."""
    try:
        import cv2
        import vypryamlenie_do as VD
        R = VD.load_rules()
        g = cv2.imread(str(list_put), cv2.IMREAD_GRAYSCALE)
        return bool(VD.nuzhno(VD.zamer(VD.otrezki(g, R), R), R))
    except Exception:  # noqa: BLE001 — замер необязателен
        return None


def vypryamlen_do(workdir) -> bool:
    """лист этого задания выпрямлен ДО чтения (паспорт `vypryamlenie_do` в папке задания)? Модуля или папки нет — нет."""
    try:
        import vypryamlenie_do as VD
        return workdir is not None and VD.vypryamlen(workdir) is True
    except Exception:  # noqa: BLE001
        return False


# ---------- концы размеров от читателя подписей (Gemini), совет 275 § 2 ----------

def razobrat_koncy(dims, W: int, H: int) -> list:
    """`dims` ответа читателя (p1/p2 — доли 0–1000) → [{'dir','cm','p': [[x, y], [x, y]]}] в пикселях листа W×H."""
    out = []
    for d in dims or []:
        if not isinstance(d, dict) or d.get('dir') not in ('h', 'v'):
            continue
        v, p = d.get('value_m'), [_para(d.get('p1')), _para(d.get('p2'))]
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not v > 0 or None in p:
            continue
        if not all(0 <= a <= 1000 for q in p for a in q):
            continue
        out.append({'dir': d['dir'], 'cm': float(v) * 100.0, 'p': [[round(q[0] * W / 1000.0, 2), round(q[1] * H / 1000.0, 2)] for q in p]})
    return out


def koncy_sverka(koncy: list, dt, s: float, C: dict | None = None) -> dict:
    """годность концов (правило T-20261204-19/sverka55: в окне ±8 точек есть линия листа поперёк направления размера длиной ≥ K) и масштаб по осям (порог 1,20;
    меньше двух чисел по оси — «нет данных», не мешает). → {'dano','godnyh','goden','prichina','razmery': [{'dir','cm','p','ok': [bool, bool]}]}."""
    import cv2
    C = C or chisla()
    res = {'dano': 0, 'godnyh': 0, 'goden': True, 'prichina': None, 'razmery': []}
    if not koncy:
        return dict(res, goden=False, prichina='концов нет')
    ink = (dt == 0).astype(np.uint8)
    H, W = ink.shape
    K = max(int(C['konec_liniya_px']), int(round(C['konec_liniya_dolya'] * min(H, W))))
    maska = {'h': cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((K, 1), np.uint8)), 'v': cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, K), np.uint8))}
    r = int(C['konec_okno_px'])
    masht = {'h': [], 'v': []}
    for d in koncy:
        ok = []
        for x, y in d['p']:
            xi, yi = int(round(x)), int(round(y))
            ok.append(bool(maska[d['dir']][max(0, yi - r):max(0, yi + r + 1), max(0, xi - r):max(0, xi + r + 1)].any()))
        res['dano'] += 2
        res['godnyh'] += sum(ok)
        res['razmery'].append(dict(d, ok=ok))
        dl = abs(d['p'][1][0] - d['p'][0][0]) if d['dir'] == 'h' else abs(d['p'][1][1] - d['p'][0][1])
        if all(ok) and 100.0 <= d['cm'] <= 1500.0 and dl >= C['konec_dlina_px']:
            masht[d['dir']].append(dl / d['cm'])
    if len(masht['h']) >= 2 and len(masht['v']) >= 2:
        mh, mv = float(np.median(masht['h'])), float(np.median(masht['v']))
        otk = max(abs(math.log(mh / mv)), abs(math.log(mh / s)), abs(math.log(mv / s)))
        if otk > math.log(C['konec_masshtab_porog']):
            res.update(goden=False, prichina='масштаб концов расходится в %.2f раза' % math.exp(otk))
    return res


def _normal(pa, pb):
    u = (pb - pa) / max(float(np.hypot(*(pb - pa))), 1e-9)
    return u, np.array([-u[1], u[0]])


def adresa(razmery: list, steny_px: list, C: dict | None = None) -> tuple:
    """`steny_px` — [(ключ, pa, pb, толщина px)]. Годный конец → ближайшая ПОПЕРЕЧНАЯ размеру стена плана: её прямая в полосе «толщина + 8 точек», отрезок доходит до
    размера (или дальше всех ближе по продолжению). → ({ключ: {'h' px по нормали стены, 't' px}}, [(размер, ключ конца 1 | None, ключ конца 2 | None)])."""
    C = C or chisla()
    golosa, svyazi = {}, []
    for d in razmery:
        adr = []
        for q, ok in zip(d['p'], d['ok']):
            best = None
            q = np.asarray(q, float)
            for key, pa, pb, t in steny_px if ok else ():
                u, n = _normal(pa, pb)
                os_ = 1 if d['dir'] == 'h' else 0                      # горизонтальный размер — вертикальные стены
                if abs(float(u[os_])) < math.cos(math.radians(C['konec_ugol_grad'])):
                    continue
                off = float((q - pa) @ n)
                if abs(off) > t + C['konec_okno_px']:
                    continue
                along = float((q - pa) @ u)
                gap = max(0.0, -along, along - float(np.hypot(*(pb - pa))))
                if best is None or (gap, abs(off)) < best[0]:
                    best = ((gap, abs(off)), key, off, t)
            adr.append(None if best is None else best[1])
            if best is not None:
                golosa.setdefault(best[1], []).append((best[2], best[3]))
        svyazi.append((d, adr[0], adr[1]))
    out = {}
    for key, v in golosa.items():
        h = [a for a, _t in v]
        t = v[0][1]
        if max(h) - min(h) <= 2 * t:                                   # концы об этой стене спорят между собой — голоса нет
            out[key] = {'h': float(np.median(h)), 't': t}
    return out, svyazi


def do_polosy(x: float, g: dict) -> float:
    """расстояние смещения x (px по нормали) до полосы конца [h − t, h + t]."""
    return max(0.0, abs(x - g['h']) - g['t'])


def razmer_do_posle(key, d_px: float, svyazi: list, po_klyuchu: dict, s: float) -> list:
    """напечатанные размеры между стеной `key` и другой стеной: [(ошибка до, ошибка после, см)] при сдвиге `key` на d_px по её нормали. Ошибка — |расстояние граней − число|."""
    out = []
    for d, a, b in svyazi:
        if key not in (a, b) or a is None or b is None or a == b:
            continue
        drugaya = b if a == key else a
        pa, pb, t = po_klyuchu[key]
        qa, qb, t2 = po_klyuchu[drugaya]
        _u, n = _normal(pa, pb)
        r = float(((qa + qb) / 2 - (pa + pb) / 2) @ n)
        osh = [abs((abs(r - x) - (t + t2) / 2) / s - d['cm']) for x in (0.0, d_px)]
        out.append((osh[0], osh[1]))
    return out


# ---------- запреты сдвига по подсказке: форма и соседи (совет 275 § 3) ----------

def _steny_urovnya(lv: dict, k: float) -> dict:
    return {w.get('id'): (np.array(w['from'], float) * k, np.array(w['to'], float) * k, _tolshchina_cm(w, k)) for w in lv.get('walls') or [] if w.get('id')}


def _do_otrezka(p, a, b) -> float:
    u, _n = _normal(a, b)
    t = max(0.0, min(float(np.hypot(*(b - a))), float((p - a) @ u)))
    return float(np.hypot(*(p - a - t * u)))


def _ploshchad(poly) -> float:
    P = np.array(poly, float)
    return abs(float(np.dot(P[:, 0], np.roll(P[:, 1], -1)) - np.dot(P[:, 1], np.roll(P[:, 0], -1)))) / 2


def zaprety_sdviga(plan_do: dict, plan: dict, li: int, dvigali: list, d_cm: float, k: float, nelzya: set, dt=None, topx=None, s: float | None = None, C: dict | None = None):
    """Сдвиг по подсказке: стены `dvigali` перенесены на ≤ d_cm; соседи удлиняются/укорачиваются по своей прямой. `nelzya` — стены, двигавшиеся человеком или уже
    поставленные по подсказке. → причина запрета | None."""
    C = C or chisla()
    A, B = _steny_urovnya(plan_do['levels'][li], k), _steny_urovnya(plan['levels'][li], k)
    dvigali = [i for i in dvigali if i in A]
    for j, (ja, jb, jt) in A.items():
        if j in dvigali or j not in B:
            continue
        a1, b1, _t = B[j]
        uj, _n = _normal(ja, jb)
        kasaetsya = None
        for i in dvigali:
            ia, ib, it = A[i]
            tol = max(it, jt) / 2 + C['styk_dopusk_cm']
            if min(_do_otrezka(ja, ia, ib), _do_otrezka(jb, ia, ib), _do_otrezka(ia, ja, jb), _do_otrezka(ib, ja, jb)) <= tol:
                ui, _m = _normal(ia, ib)
                ugol = math.degrees(math.acos(min(1.0, abs(float(ui @ uj)))))
                if C['ugol_soosnyj_grad'] < ugol < C['ugol_min_grad']:
                    return 'сосед %s под углом %.0f° — узел уедет далеко' % (j, ugol)
                kasaetsya = it
        hod = max(float(np.hypot(*(a1 - ja))), float(np.hypot(*(b1 - jb))))
        if hod <= 0.05:
            continue
        if hod > max(C['uzel_hod_delta'] * abs(d_cm), kasaetsya or jt) + 0.5:
            return 'узел соседа %s уезжает на %.0f см' % (j, hod)
        if j in nelzya:
            return 'сосед %s держится (рука человека или подсказка)' % j
        L0, L1 = float(np.hypot(*(jb - ja))), float(np.hypot(*(b1 - a1)))
        if L1 < C['sosed_min_cm'] <= L0:
            return 'сосед %s короче %d см' % (j, C['sosed_min_cm'])
        if dt is not None and L1 > L0:
            for staryj, novyj in ((ja, a1), (jb, b1)):
                if float(np.hypot(*(novyj - staryj))) <= jt or float(np.hypot(*(novyj - (ja + jb) / 2))) <= float(np.hypot(*(staryj - (ja + jb) / 2))):
                    continue
                p0, p1 = np.asarray(topx([staryj, novyj]), float)
                P = p0 + (p1 - p0) * np.linspace(0, 1, max(2, int(float(np.hypot(*(p1 - p0))) / 2) + 1))[:, None]
                xi = np.clip(np.rint(P[:, 0]).astype(int), 0, dt.shape[1] - 1)
                yi = np.clip(np.rint(P[:, 1]).astype(int), 0, dt.shape[0] - 1)
                if float((dt[yi, xi] <= jt * s / 2 + C['na_linii_tol_px']).mean()) < C['sosed_chernila_dolya']:
                    return 'удлинение соседа %s не на чернилах' % j
    proemy = {}
    for stage, pl, W in ((0, plan_do, A), (1, plan, B)):
        for n, o in enumerate(pl['levels'][li].get('openings') or []):
            if o.get('wall') in W:
                a, b, _t = W[o['wall']]
                off, wd = float(o.get('offset') or 0.0) * k, float(o.get('width') or 0.0) * k
                proemy.setdefault(n, {})[stage] = (o['wall'], off >= -1.0 and off + wd <= float(np.hypot(*(b - a))) + 1.0)
    for v in proemy.values():
        if v.get(0, ('', False))[1] and not v.get(1, ('', False))[1]:
            return 'проём на стене %s не помещается' % v[0][0]
    for ri, (r0, r1) in enumerate(zip(plan_do['levels'][li].get('rooms') or [], plan['levels'][li].get('rooms') or [])):
        if len(r0.get('polygon') or []) < 3 or r0.get('polygon') == r1.get('polygon'):
            continue
        s0, s1 = (_ploshchad(r['polygon']) * (k / 100.0) ** 2 for r in (r0, r1))
        if abs(s1 - s0) > max(C['ploshchad_dolya'] * s0, C['ploshchad_m2']):
            return 'площадь комнаты %d меняется на %.1f м²' % (ri, s1 - s0)
    return None


# ---------- Ш5 ----------

def stolbec_koncov(D: dict, segs: list, topx, s: float, dt, C: dict | None = None) -> dict:
    """{id: расстояние стены до полосы конца Gemini / τ} — только отметка."""
    C = C or chisla()
    kv = koncy_sverka(D.get('koncy') or [], dt, s, C)
    th = {w['id']: w['th_cm'] for w in D['steny']}
    st = [(wid, *np.asarray(topx([[x0, y0], [x1, y1]]), float), th.get(wid, TOLSHCHINA_PROCHAYA) * s) for x0, y0, x1, y1, _t, wid in segs]
    golosa, _svyazi = adresa(kv['razmery'], st, C)
    return {wid: round(do_polosy(0.0, g) / tau(th.get(wid, TOLSHCHINA_PROCHAYA), s, C), 2) for wid, g in golosa.items()}


def stolbec(D: dict, segs: list, topx, s: float, C: dict | None = None) -> tuple:
    """`segs` — [(x0, y0, x1, y1, толщина, id)] в см (`vetka_fit.segs_of`; уровни листа — подряд). → (сводка, {id: |h| / τ строкой числа})."""
    C = C or chisla()
    tek = []
    for x0, y0, x1, y1, _th, wid in segs:
        for li in sorted({w['uroven'] for w in D['steny']}):
            tek.append(((li, wid), np.array([x0, y0], float), np.array([x1, y1], float)))
    sv, hints = podskazki(D, tek, topx, s, C)
    return sv, {k[1]: round(abs(h['h']) / h['tau'], 2) for k, h in hints.items()}
