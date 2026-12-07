"""Выпрямление листа ДО первого чтения, без плана (T-20261207-18; владелец TG 4071/4073; совет 275b п. 2).

ЗАЧЕМ. На косом листе обе модели путаются. `vypryamlenie.py` работает ПОСЛЕ чтения и подгоняет лист под план; здесь — только сам лист: длинные прямые отрезки (LSD) → два семейства стен
(почти горизонтальные и почти вертикальные) → поворот и перспектива (гомография, 4 числа), без изгибов. Холст берётся целиком (ничего не обрезается).

    pryamit(bgr, R)         → (картинка | None, паспорт) — None: лист не трогаем (причина в паспорте)
    shag(workdir, R)        → паспорт | None: встройка после `pipeline.prepare`. `sheet.png` = выпрямленный, исходный — `sheet-ishodnyj.png`, паспорт — `vypryamlenie-do.json`
    zamer(S, Hm)            → мерка линий (медиана отклонения от осей, неперпендикулярность семейств) — одна на выпрямитель, его сторожа и разбор

Включается, только если медиана отклонения или неперпендикулярность выше порога; иначе `sheet.png` побайтно прежний. Сторожа (иначе исходный лист): поворот и угол листа в пределах,
линии после не кривее и стали ровными (изогнутую страницу гомография не выпрямит — отказ).
Выключатель — `vkl_vypryamlenie_do` в `rules/vypryamlenie.json` (ВЫКЛ); для пробы и пересчёта — env `VKL_VYPRYAMLENIE_DO=1/0`."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RULES_PATH = HERE / 'rules' / 'vypryamlenie.json'
PASPORT = 'vypryamlenie-do.json'
ISHODNYJ = 'sheet-ishodnyj.png'
ENV = 'VKL_VYPRYAMLENIE_DO'


def load_rules(path=None) -> dict:
    return json.loads(Path(path or RULES_PATH).read_text(encoding='utf-8'))


def vklyucheno(R: dict | None = None) -> bool:
    v = os.environ.get(ENV)
    if v in ('0', '1'):
        return v == '1'
    try:
        return (R or load_rules()).get('vkl_vypryamlenie_do') is True
    except (OSError, ValueError):
        return False


# ───────────────────────── отрезки и мерка ─────────────────────────

def otrezki(g: np.ndarray, R: dict) -> np.ndarray:
    """длинные прямые отрезки листа (n, 4): x0, y0, x1, y1 в пикселях листа. Мелкий лист увеличиваем для детектора (как `figura_graf.otrezki_lista`)."""
    import cv2
    if g.ndim == 3:
        g = cv2.cvtColor(g, cv2.COLOR_BGR2GRAY)
    f = max(1.0, float(R['vd_lsd_storona']) / max(g.shape))
    gw = cv2.resize(g, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC) if f > 1.0 else g
    L = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(gw)[0]
    if L is None:
        return np.zeros((0, 4))
    S = np.asarray(L, float).reshape(-1, 4) / f
    return S[np.hypot(S[:, 2] - S[:, 0], S[:, 3] - S[:, 1]) >= float(R['vd_otrezok_min_px'])]


def perenos(Hm, P: np.ndarray) -> np.ndarray:
    v = np.c_[P, np.ones(len(P))] @ np.asarray(Hm, float).T
    return v[:, :2] / v[:, 2:3]


def _ugly(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """направление отрезков, градусы в (−90, 90]: 0 — горизонталь."""
    d = b - a
    return 90.0 - (90.0 - np.degrees(np.arctan2(d[:, 1], d[:, 0]))) % 180.0


def semejstva(S: np.ndarray, R: dict) -> tuple[np.ndarray, np.ndarray]:
    """отрезки в пределах ±`vd_osi_grad` от оси кадра → маски (горизонтальные, вертикальные). Косые стены и штриховка в счёт не идут."""
    if not len(S):
        return np.zeros(0, bool), np.zeros(0, bool)
    u = _ugly(S[:, :2], S[:, 2:])
    t = float(R['vd_osi_grad'])
    return np.abs(u) <= t, np.abs(u) >= 90.0 - t


def _mediana(x: np.ndarray, w: np.ndarray) -> float:
    """взвешенная медиана."""
    i = np.argsort(x)
    c = np.cumsum(w[i])
    return float(x[i][int(np.searchsorted(c, 0.5 * c[-1]))])


def otkloneniya(S: np.ndarray, gor: np.ndarray, ver: np.ndarray, Hm=None) -> np.ndarray:
    """отклонение (со знаком, градусы) каждого отрезка семейств от СВОЕЙ оси после отображения Hm; порядок — сначала горизонтальные, потом вертикальные."""
    out = []
    for m, os_ in ((gor, 0.0), (ver, 90.0)):
        a, b = S[m, :2], S[m, 2:]
        if Hm is not None and len(a):
            a, b = perenos(Hm, a), perenos(Hm, b)
        out.append((_ugly(a, b) - os_ + 90.0) % 180.0 - 90.0 if len(a) else np.zeros(0))
    return np.concatenate(out)


def zamer(S: np.ndarray, R: dict, Hm=None) -> dict:
    """мерка листа: семейства отбираются по ИСХОДНЫМ отрезкам (до и после — одни и те же), отклонения — после Hm. Веса — длины.
    med — медиана |отклонения от осей|, med_sem — худшая из медиан двух семейств (симметричный «вид снизу»: боковые стены косые в разные стороны, горизонтали ровные — общая медиана 0),
    neperp — расхождение медианных наклонов семейств (насколько прямой угол не прямой), dolya_kosyh — доля длины с отклонением > `vd_kosoj_grad`."""
    gor, ver = semejstva(S, R)
    n_g, n_v = int(gor.sum()), int(ver.sum())
    res = {'n_gor': n_g, 'n_ver': n_v, 'med': None, 'med_sem': None, 'neperp': None, 'dolya_kosyh': None}
    if n_g + n_v == 0:
        return res
    d = otkloneniya(S, gor, ver, Hm)
    ln = np.hypot(S[:, 2] - S[:, 0], S[:, 3] - S[:, 1])
    w = np.concatenate([ln[gor], ln[ver]])
    res['med'] = round(_mediana(np.abs(d), w), 3)
    res['med_sem'] = round(max(_mediana(np.abs(x), y) for x, y in ((d[:n_g], w[:n_g]), (d[n_g:], w[n_g:])) if len(x)), 3)
    res['dolya_kosyh'] = round(float(w[np.abs(d) > float(R['vd_kosoj_grad'])].sum() / w.sum()), 3)
    if n_g and n_v:
        res['neperp'] = round(abs(_mediana(d[:n_g], w[:n_g]) - _mediana(d[n_g:], w[n_g:])), 3)
    return res


def nuzhno(m: dict, R: dict) -> bool:
    return (m['med_sem'] is not None and m['med_sem'] > float(R['vd_med_vkl_grad'])) or (m['neperp'] is not None and m['neperp'] > float(R['vd_neperp_vkl_grad']))


# ───────────────────────── подбор поворота и перспективы ─────────────────────────

def _matrica(x, w: int, h: int) -> np.ndarray:
    """4 числа → гомография «пиксель листа → пиксель выпрямленного» с неподвижным центром: перспектива (p1, p2), затем направления семейств (a — горизонтали, b — вертикали) на оси."""
    a, b, p1, p2 = x
    d = math.hypot(w, h)
    N = np.array([[1 / d, 0, -w / 2 / d], [0, 1 / d, -h / 2 / d], [0, 0, 1.0]])
    P = np.array([[1.0, 0, 0], [0, 1.0, 0], [p1, p2, 1.0]])
    A = np.eye(3)
    A[:2, :2] = np.linalg.inv(np.array([[math.cos(a), -math.sin(b)], [math.sin(a), math.cos(b)]]))
    return np.linalg.inv(N) @ A @ P @ N


def podobrat(S: np.ndarray, gor: np.ndarray, ver: np.ndarray, w: int, h: int, R: dict) -> tuple[np.ndarray, np.ndarray]:
    """робастный подбор по отклонениям отрезков → (x = a, b, p1, p2; матрица)."""
    from scipy.optimize import least_squares
    ln = np.hypot(S[:, 2] - S[:, 0], S[:, 3] - S[:, 1])
    ves = np.concatenate([ln[gor], ln[ver]])
    ves = np.sqrt(ves / ves.mean())
    d0 = otkloneniya(S, gor, ver)
    n_g = int(gor.sum())
    a0 = math.radians(_mediana(d0[:n_g], ves[:n_g] ** 2))
    b0 = math.radians(_mediana(d0[n_g:], ves[n_g:] ** 2))
    lam = float(R['vd_persp_shtraf'])

    def res(x):
        d = np.radians(otkloneniya(S, gor, ver, _matrica(x, w, h)))
        return np.concatenate([d * ves, lam * x[2:]])
    pr = float(R['vd_persp_predel'])
    ug = math.radians(float(R['vd_osi_grad']) + 4.0)
    lim = np.array([ug, ug, pr, pr])
    sol = least_squares(res, np.clip([a0, b0, 0.0, 0.0], -lim, lim), bounds=(-lim, lim), loss='soft_l1', f_scale=math.radians(float(R['vd_f_scale_grad'])))
    return sol.x, _matrica(sol.x, w, h)


def _holst(Hm: np.ndarray, w: int, h: int, max_side: int) -> tuple[np.ndarray, tuple, float]:
    """холст целиком: все четыре угла листа внутри → (матрица со сдвигом и, если длиннее max_side, уменьшением; (W, H); насколько уехал самый дальний угол, доля диагонали)."""
    ugly = np.array([[0, 0], [w, 0], [w, h], [0, h]], float)
    kuda = perenos(Hm, ugly)
    uehal = float(np.hypot(*(kuda - ugly).T).max() / math.hypot(w, h))
    lo, hi = kuda.min(0), kuda.max(0)
    k = min(1.0, max_side / float((hi - lo).max()))
    T = np.array([[k, 0, -k * lo[0]], [0, k, -k * lo[1]], [0, 0, 1.0]])
    W2, H2 = (int(math.ceil(v * k - 1e-6)) for v in (hi - lo))
    return T @ Hm, (W2, H2), uehal


def pryamit(bgr: np.ndarray, R: dict | None = None) -> tuple[np.ndarray | None, dict]:
    """→ (выпрямленный лист | None, паспорт {'primeneno', 'prichina', 'kod', 'do', 'posle', …}). kod: rovnyj | malo_linij | povorot | ugol | krivee | ostalsya_kosym | primeneno."""
    import cv2
    R = R or load_rules()
    h, w = bgr.shape[:2]
    S = otrezki(bgr, R)
    do = zamer(S, R)
    out = {'primeneno': False, 'kod': None, 'prichina': None, 'do': do, 'posle': None}

    def net(kod, why):
        out.update(kod=kod, prichina=why)
        return None, out
    mn = int(R['vd_min_otrezkov_semejstva'])
    if do['n_gor'] < mn or do['n_ver'] < mn:
        return net('malo_linij', 'мало длинных линий: горизонтальных %d, вертикальных %d (нужно по %d)' % (do['n_gor'], do['n_ver'], mn))
    if not nuzhno(do, R):
        return net('rovnyj', 'лист ровный: медиана отклонения %.2f° (худшее семейство %.2f°), неперпендикулярность %.2f°' % (do['med'], do['med_sem'], do['neperp']))
    gor, ver = semejstva(S, R)
    x, Hm = podobrat(S, gor, ver, w, h, R)
    povorot = math.degrees((x[0] + x[1]) / 2.0)
    out['povorot_grad'] = round(povorot, 3)
    out['perspektiva'] = [round(float(x[2]), 4), round(float(x[3]), 4)]
    if abs(povorot) > float(R['vd_povorot_max_grad']):
        return net('povorot', 'поворот %.1f° больше %.1f°' % (povorot, R['vd_povorot_max_grad']))
    Hc, razmer, uehal = _holst(Hm, w, h, int(R['vd_max_storona']))
    out['ugol_uehal_dolya'] = round(uehal, 4)
    if uehal > float(R['vd_ugol_max_dolya']):
        return net('ugol', 'угол листа уезжает на %.1f %% диагонали (не больше %.0f %%)' % (100 * uehal, 100 * R['vd_ugol_max_dolya']))
    posle = out['posle'] = zamer(S, R, Hm)
    zap = float(R['vd_ne_huzhe_grad'])
    d0, d1 = np.abs(otkloneniya(S, gor, ver)), np.abs(otkloneniya(S, gor, ver, Hm))
    ln = np.hypot(S[:, 2] - S[:, 0], S[:, 3] - S[:, 1])
    ves = np.concatenate([ln[gor], ln[ver]])
    huzhe = float(ves[d1 - d0 >= float(R['vd_kosoj_grad'])].sum() / ves.sum())
    out['dolya_huzhe'] = round(huzhe, 3)
    if posle['med'] > do['med'] + zap or posle['med_sem'] > do['med_sem'] + zap or posle['neperp'] > do['neperp'] + zap or huzhe > float(R['vd_dolya_huzhe_max']):
        return net('krivee', 'линии после кривее: медиана %.2f° → %.2f°, неперпендикулярность %.2f° → %.2f°, кривее стало %.0f %% длины'
                   % (do['med'], posle['med'], do['neperp'], posle['neperp'], 100 * huzhe))
    if nuzhno(posle, R) or posle['dolya_kosyh'] > float(R['vd_dolya_kosyh_max']):
        return net('ostalsya_kosym', 'поворотом и перспективой не выпрямляется (изгиб?): после медиана %.2f°, неперпендикулярность %.2f°, косых %.0f %% длины'
                   % (posle['med'], posle['neperp'], 100 * posle['dolya_kosyh']))
    kraj = np.concatenate([bgr[0], bgr[-1], bgr[:, 0], bgr[:, -1]])
    fon = np.median(kraj.reshape(len(kraj), -1), axis=0)
    img = cv2.warpPerspective(bgr, Hc, razmer, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=[float(v) for v in fon])
    out.update(primeneno=True, kod='primeneno', H=[[float(v) for v in row] for row in Hc], vhod=[w, h], vyhod=[razmer[0], razmer[1]])
    return img, out


# ───────────────────────── встройка в задание ─────────────────────────

def shag(workdir, R: dict | None = None) -> dict | None:
    """после `pipeline.prepare`: `workdir/sheet.png` → выпрямленный (исходный рядом), паспорт — `vypryamlenie-do.json`. Выключено — None, ничего не читает и не пишет.
    Лист не тронут (ровный, отказ сторожа, сбой) — `sheet.png` побайтно прежний, причина в паспорте."""
    wd = Path(workdir)
    if not vklyucheno(R):
        (wd / PASPORT).unlink(missing_ok=True)      # паспорт прошлого прогона этой папки не должен говорить «выпрямлен» про свежий исходный лист
        return None
    import cv2
    sheet = wd / 'sheet.png'
    try:
        R = R or load_rules()
        bgr = cv2.imdecode(np.fromfile(sheet, np.uint8), cv2.IMREAD_COLOR)
        img, p = pryamit(bgr, R)
        if img is not None:
            ok, buf = cv2.imencode('.png', img)
            if not ok:
                raise ValueError('не закодировать PNG')
            (wd / ISHODNYJ).write_bytes(sheet.read_bytes())
            tmp = wd / 'sheet.png.tmp'
            tmp.write_bytes(buf.tobytes())
            os.replace(tmp, sheet)
    except Exception as e:  # noqa: BLE001 — шаг необязательный: сбой — лист как был
        p = {'primeneno': False, 'kod': 'sboj', 'prichina': '%s: %s' % (type(e).__name__, e)}
    (wd / PASPORT).write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding='utf-8')
    return p


def v_source(source: dict, p: dict | None) -> None:
    """паспорт → `source` результата: новый размер листа и шаг `rectify` с матрицей (его читает `apartment_cut.source_point` — точка листа → точка исходного)."""
    if not (p and p.get('primeneno')):
        return
    source['imageW'], source['imageH'] = p['vyhod']
    source['inputTransform'] = list(source.get('inputTransform') or []) + [{'op': 'rectify', 'by': 'vypryamlenie_do', 'H': p['H'], 'in': p['vhod'], 'out': p['vyhod']}]
    source['inputOps'] = list(source.get('inputOps') or []) + ['vypryamlenie_do']


def vypryamlen(workdir) -> bool:
    """лист этого задания уже выпрямлен до чтения? (для поиска формы после чтения: кандидат «гомография» не нужен)."""
    try:
        return json.loads((Path(workdir) / PASPORT).read_text(encoding='utf-8')).get('primeneno') is True
    except (OSError, ValueError, AttributeError):
        return False


def na_ishodnyj(workdir, doc):
    """экран комнат (Э2): сайт рисует кружки поверх ИСХОДНОГО файла человека (`tour-source.inputSheetResponse`), а `pt`/`kr` строк — в сетке 0–1000
    выпрямленного листа. Возвращает КОПИЮ документа (и экранов квартир) с точками на исходном листе; лист не выпрямлялся — тот же документ."""
    try:
        p = json.loads((Path(workdir) / PASPORT).read_text(encoding='utf-8'))
        if p.get('primeneno') is not True or not isinstance(doc, dict):
            return doc
    except (OSError, ValueError, AttributeError):
        return doc
    Hi = np.linalg.inv(np.array(p['H'], dtype=float))
    (wi, hi), (wo, ho) = p['vhod'], p['vyhod']

    def nazad(q):
        x, y, z = Hi @ np.array([q[0] / 1000.0 * wo, q[1] / 1000.0 * ho, 1.0])
        return [round(float(min(1000.0, max(0.0, v))), 1) for v in (x / z / wi * 1000.0, y / z / hi * 1000.0)]

    def ekran(d):
        if not d.get('rows'):
            return dict(d)
        return dict(d, rows=[dict(r, **{k: nazad(r[k]) for k in ('pt', 'kr') if r.get(k)}) for r in d['rows']])
    out = ekran(doc)
    if out.get('kvartiry'):
        out['kvartiry'] = [dict(k, doc=ekran(k['doc'])) for k in out['kvartiry']]
    return out
