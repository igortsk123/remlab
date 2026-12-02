"""Выпрямление фото листа по уверенным стенам (T-20261202-3, rab-2 router; план try-podtyazhka-sten-01 § 14.4 п. 5 «v2-5», § 14.6 строка 6).

Зачем: на фото страницы книги стены по полосам порознь повторяют сгиб, «форма сохраняется» (план § 16) откатывает их — на своей линии остаётся 8 стен из 28.
Выпрямляем САМУ КАРТИНКУ (план — чертёж Клода, прямой — не гнём; ADR-0529): полосы стен на листе становятся прямыми и параллельными плану, и шаг 1 по ровной картинке
двигает стены параллельно, без искажения формы.

Схема (`vypryamit_i_podtyanut`):
  1. Шаг 1 (`podtyazhka.podtyanut`) на исходном листе → план 1 и журнал.
  2. Лист с признаком «фото» (kachestvo_lista) или «изгиб» (`podtyazhka.izgib_lista`) — иначе возвращаем план 1 («нет признака»).
  3. ОПОРЫ — стены, которые шаг 1 уверенно поставил на СВОЮ полосу (не «по соседям»; без отката формы — откатанные в журнале «net») и стены «на месте». У опоры берём 3 точки
     (по `tochki_na_stene`): полоса на листе (где её оставил шаг 1) ↔ линия стены по плану Клода; смещение пары — ТОЛЬКО поперёк стены (вдоль неё точное положение не известно).
     Опор меньше `opory_min`, не по обоим направлениям или не разнесены по листу — не выпрямляем, причина в журнал.
  4. ОТОБРАЖЕНИЕ — MLS (Schaefer 2006, аффинное или подобия; `mls_rezhim`), СГЛАЖЕННОЕ: вес 1/(d² + eps²)^α, eps = `mls_eps_dolya` × диагональ плана. Карта «ровный лист → исходный»,
     лист строится заново через `cv2.remap`. Сглаживание нужно, чтобы карта не запекала ошибки самого Клода (±5…30 см у одной стены): гладкая часть (сгиб страницы) — в карте,
     остаток у каждой стены — шагу 1 на ровной картинке.
  5. Шаг 1 повторно на выпрямленном листе. Система координат результата — СИСТЕМА ПЛАНА Клода и та же привязка fit (выпрямленный лист «приведён к плану»): обратного пересчёта в
     координаты исходного листа нет, форма плана не искажается ничем, кроме сдвигов стен шагом 1. Для кадров на исходном листе есть `obratno_na_list` (точки плана → лист через карту).
  6. СТОРОЖА — выпрямление не берём, если: локальный масштаб/поворот/анизотропия карты вне предела (относительно общего подобия опор); прямизна длинной стены после выпрямления
     > `pryamizna_max_dolya` длины; на выпрямленном листе хоть одна стена, бывшая «на своей линии», ею быть перестала; нарушений формы стало больше.
Чистая функция: исходный план, лист и привязку не меняет, на диск пишет только выпрямленный лист в `rabota` (для увеличения мелкого листа шагом 1)."""
from __future__ import annotations

import json
import math
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RULES_PATH = HERE / 'rules' / 'vypryamlenie.json'
UNIT = {'cm': 1.0, 'm': 100.0, 'mm': 0.1}
for _p in (str(HERE), str(HERE / 'steny')):
    if _p not in sys.path:
        sys.path.append(_p)


def load_rules(path=None) -> dict:
    return json.loads(Path(path or RULES_PATH).read_text(encoding='utf-8'))


def vklyucheno(R: dict) -> bool:
    return R.get('vkl_vypryamlenie') is True


def _cv2():
    import cv2
    return cv2


def _tl():
    import tolshchina as TL
    return TL


def _pod():
    import podtyazhka
    return podtyazhka


# ---------- геометрия плана на листе ----------

def _koncy(plan, topx):
    """{(уровень, id): (A px, B px, длина см, толщина см)} — концы стен плана на листе по привязке."""
    k = UNIT.get(plan.get('units') or 'cm', 1.0)
    out = {}
    for li, lv in enumerate(plan.get('levels') or []):
        for w in lv.get('walls') or []:
            ab = topx(np.array([w['from'], w['to']], float) * k)
            L = float(np.hypot(*(np.array(w['to'], float) - np.array(w['from'], float)))) * k
            out[(li, w.get('id'))] = (ab[0], ab[1], L, float(w.get('thickness') or 0.0) * k)
    return out


def _svoya(r) -> bool:
    return r.get('reshenie') == 'podtyanuta' and r.get('ochered') != 'по соседям'


def svoi_na_linii(steny, R_vyp=None) -> set:
    """стены «на своей линии»: подтянуты своей полосой (не по соседям) и «на месте» — как мерка rab-1 (mer.py) плюс «на месте»."""
    na_meste = True if R_vyp is None else R_vyp.get('opory_na_meste', True)
    return {(r.get('uroven', 0), r['id']) for r in steny if _svoya(r) or (na_meste and r.get('reshenie') == 'na_meste')}


def _orient(A, B):
    d = B - A
    n = float(np.hypot(*d)) or 1.0
    return 'h' if abs(d[0]) / n >= 0.7 else ('v' if abs(d[1]) / n >= 0.7 else 'k')


# ---------- опоры ----------

def prognib_polosy(g, A, B, t_px, R):
    """прогиб самой полосы стены (шаг 1 даёт прямую, а на изогнутой странице полоса — дуга): середины полосы блоками вдоль стены (`seredina_polosy`) → парабола;
    → коэффициент c2 (px⁻¹: прогиб(u) = c2·(u² − L·u), u вдоль стены в px, ноль на концах) или None — мало блоков, прогиб < `prognib_min_px`, больше `prognib_max_dolya` длины или
    парабола ложится хуже `prognib_nevyazka_px` (шум: дверь, штриховка, мебель у стены — прогиб не берём, стена остаётся прямой)."""
    TL = _tl()
    A, B = np.asarray(A, float), np.asarray(B, float)
    L = float(np.hypot(*(B - A)))
    win = int(R['pryamizna_okno_t'] * max(t_px, 3.0) + R['pryamizna_zapas_px'])
    half = win + 2
    ps = TL.poloska(g, A, B, half)
    if ps is None:
        return None
    pts = seredina_polosy(ps[0], half, win, int(R["pryamizna_blok_px"]), t_px, R)
    if len(pts) < max(8, 0.4 * (int(L) // int(R['pryamizna_blok_px']))):
        return None
    u, v = pts[:, 0], pts[:, 1]
    keep = np.ones(len(u), bool)
    for _ in range(3):
        if keep.sum() < 8:
            return None
        c = np.polyfit(u[keep], v[keep], 2)
        res = v - np.polyval(c, u)
        mad = float(np.median(np.abs(res[keep] - np.median(res[keep])))) or 0.5
        keep = np.abs(res) <= max(3.0 * 1.4826 * mad, 1.0)
    if keep.sum() < 8:
        return None
    sag = abs(c[0]) * L * L / 4.0
    if sag < R['prognib_min_px'] or sag > R['prognib_max_dolya'] * L or float(np.percentile(np.abs(res[keep]), 90)) > R['prognib_nevyazka_px']:
        return None
    return float(c[0])


def opory(plan0, plan1, steny, fit, R, g=None) -> dict:
    """→ {'a': [N,2] где полоса должна быть (линия плана Клода), 'b': [N,2] где она на листе (px), 'ids': [...], 'sten': n, 'prichina': None | str}.
    plan0 — план Клода, plan1 — план после шага 1 на исходном листе, steny — журнал шага 1 (`zh['steny']`); g — исходный лист: у опоры к прямой шага 1 добавляется измеренный
    прогиб полосы (`prognib_polosy`), без g — только прямая."""
    TL = _tl()
    topx, _s = TL.to_px_fn(fit)
    K0, K1 = _koncy(plan0, topx), _koncy(plan1, topx)
    a, b, ids, nrm, bows = [], [], [], [], []
    napr = {'h': 0, 'v': 0, 'k': 0}
    for r in steny:
        key = (r.get('uroven', 0), r['id'])
        own = _svoya(r) or (R['opory_na_meste'] and r.get('reshenie') == 'na_meste')
        if not own or key not in K0 or key not in K1:
            continue
        A0, B0, L, _t = K0[key]
        if L < R['opory_dlina_min_cm']:
            continue
        A1, B1 = K1[key][0], K1[key][1]
        d0 = B0 - A0
        ln = float(np.hypot(*d0))
        if ln < 1e-6:
            continue
        n0 = np.array([-d0[1], d0[0]]) / ln
        d1 = B1 - A1
        l1 = float(np.hypot(*d1)) or 1.0
        n1 = np.array([-d1[1], d1[0]]) / l1                  # та же сторона, что у `tolshchina.poloska` (v = (−u_y, u_x))
        c2 = prognib_polosy(g, A1, B1, (K0[key][3] or 12.0) * _s, R) if g is not None else None
        bows.append(0.0 if c2 is None else abs(c2) * l1 * l1 / 4.0)
        for t in R['tochki_na_stene']:
            p = A1 + (B1 - A1) * t                           # полоса на листе — там, где её поставил шаг 1
            if c2 is not None:
                u = t * l1
                p = p + n1 * (c2 * (u * u - l1 * u))         # плюс измеренный прогиб самой полосы
            q = p - n0 * float((p - A0) @ n0)                # линия плана Клода: только поперёк стены
            a.append(q)
            b.append(p)
            ids.append(key)
            nrm.append(n0)
        napr[_orient(A0, B0)] += 1
    a, b, nrm = (np.array(a, float).reshape(-1, 2), np.array(b, float).reshape(-1, 2), np.array(nrm, float).reshape(-1, 2))
    out = {'a': a, 'b': b, 'nrm': nrm, 'ids': ids, 'sten': len({i for i in ids}), 'napravleniya': napr, 'prognib_sten': sum(1 for x in bows if x > 0), 'prognib_max_px': round(max(bows, default=0.0), 1), 'prichina': None}
    if out['sten'] < int(R['opory_min']):
        out['prichina'] = 'опор мало: %d стен (нужно %d)' % (out['sten'], R['opory_min'])
        return out
    if napr['h'] < int(R['opory_napravlenij_min']) or napr['v'] < int(R['opory_napravlenij_min']):
        out['prichina'] = 'опоры только в одном направлении: гор. %d, верт. %d (нужно по %d)' % (napr['h'], napr['v'], R['opory_napravlenij_min'])
        return out
    allp = np.array([[K0[k_][0], K0[k_][1]] for k_ in K0]).reshape(-1, 2)
    for ax, nm in ((0, 'x'), (1, 'y')):
        ext = float(np.ptp(allp[:, ax])) or 1.0
        if float(np.ptp(a[:, ax])) / ext < R['opory_ohvat_min']:
            out['prichina'] = 'опоры не разнесены по листу: размах по %s %.0f%% плана (нужно ≥ %.0f%%)' % (nm, 100 * float(np.ptp(a[:, ax])) / ext, 100 * R['opory_ohvat_min'])
            return out
    out['plan_bbox'] = [float(allp[:, 0].min()), float(allp[:, 1].min()), float(allp[:, 0].max()), float(allp[:, 1].max())]
    return out


# ---------- MLS ----------

def podobie_2d(a, b):
    """общее подобие a → b (Umeyama, без отражения): (масштаб, угол рад, сдвиг [2]) — b ≈ s·R·a + t."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    ma, mb = a.mean(0), b.mean(0)
    A, B = a - ma, b - mb
    H = A.T @ B / len(a)
    U, D, Vt = np.linalg.svd(H)
    d = np.sign(np.linalg.det(Vt.T @ U.T)) or 1.0
    Rm = Vt.T @ np.diag([1.0, d]) @ U.T
    var = float((A ** 2).sum() / len(a)) or 1.0
    s = float(D[0] + d * D[1]) / var
    t = mb - s * (Rm @ ma)
    return s, float(math.atan2(Rm[1, 0], Rm[0, 0])), t


def _mls(X, a, b, eps, alpha, rezhim, ridge):
    """карта MLS в точках X [G,2]: контрольные a (выпрямленный лист) → b (исходный лист)."""
    d2 = ((X[:, None, :] - a[None, :, :]) ** 2).sum(-1)
    w = 1.0 / (d2 + eps * eps) ** alpha
    ws = w.sum(1)
    ast = (w @ a) / ws[:, None]
    bst = (w @ b) / ws[:, None]
    ah, bh = a[None] - ast[:, None], b[None] - bst[:, None]
    if rezhim == 'podobie':
        ac, bc = ah[..., 0] + 1j * ah[..., 1], bh[..., 0] + 1j * bh[..., 1]
        M = (w * np.conj(ac) * bc).sum(1) / ((w * (ac.real ** 2 + ac.imag ** 2)).sum(1) + 1e-12)
        xc = (X[:, 0] - ast[:, 0]) + 1j * (X[:, 1] - ast[:, 1])
        f = xc * M
        return np.stack([f.real + bst[:, 0], f.imag + bst[:, 1]], 1)
    A = np.einsum('gn,gni,gnj->gij', w, ah, ah)
    B = np.einsum('gn,gni,gnj->gij', w, ah, bh)
    tr = np.trace(A, axis1=1, axis2=2)
    A = A + (ridge * tr + 1e-12)[:, None, None] * np.eye(2)[None]
    M = np.linalg.solve(A, B)
    return np.einsum('gi,gij->gj', X - ast, M) + bst


def dopolnit_vdol(op, eps, R):
    """стена знает смещение полосы только ПОПЕРЁК себя; вдоль — не знает (нулём его считать нельзя: на пересечении две стены дали бы противоречивые пары).
    Достраиваем: смещение вдоль стены — из поля, собранного по ОСТАЛЬНЫМ стенам (MLS без этой стены), `kasat_iter` кругов. → b [N,2] с полным смещением."""
    a, b, nrm, ids = op['a'], op['b'].copy(), op['nrm'], op['ids']
    keys = list(dict.fromkeys(ids))
    mask = {k_: np.array([i == k_ for i in ids]) for k_ in keys}
    dperp = ((b - a) * nrm).sum(1)
    tang = np.stack([-nrm[:, 1], nrm[:, 0]], 1)
    for _ in range(int(R['kasat_iter'])):
        new = a + nrm * dperp[:, None]
        for k_ in keys:
            m = mask[k_]
            if (~m).sum() < 3:
                continue
            f = _mls(a[m], a[~m], b[~m], eps, float(R['mls_alpha']), R['mls_rezhim'], float(R['mls_ridge']))
            new[m] += tang[m] * (((f - a[m]) * tang[m]).sum(1))[:, None]
        b = new
    return b


def karta(op, shape, R) -> dict:
    """→ {'mapx','mapy' [H,W] float32 (выпрямленный → исходный), 'xs','ys','fx','fy' (грубая сетка), 'eps', 'S', 'a', 'b' (опоры с достроенным смещением вдоль стены)}."""
    from scipy.ndimage import map_coordinates
    H, W = shape
    step = float(R['setka_px'])
    xs = np.linspace(0, W - 1, max(2, int(math.ceil((W - 1) / step)) + 1))
    ys = np.linspace(0, H - 1, max(2, int(math.ceil((H - 1) / step)) + 1))
    gx, gy = np.meshgrid(xs, ys)
    X = np.stack([gx.ravel(), gy.ravel()], 1)
    bb = op['plan_bbox']
    diag = float(math.hypot(bb[2] - bb[0], bb[3] - bb[1]))
    eps = float(R['mls_eps_dolya']) * diag
    b = dopolnit_vdol(op, eps, R) if (R.get('kasat_iter') and op.get('nrm') is not None) else op['b']
    f = _mls(X, op['a'], b, eps, float(R['mls_alpha']), R['mls_rezhim'], float(R['mls_ridge']))
    fx, fy = f[:, 0].reshape(gx.shape), f[:, 1].reshape(gx.shape)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    cy, cx = yy * ((len(ys) - 1) / max(H - 1, 1)), xx * ((len(xs) - 1) / max(W - 1, 1))
    mapx = map_coordinates(fx, [cy, cx], order=1, mode='nearest').astype(np.float32)
    mapy = map_coordinates(fy, [cy, cx], order=1, mode='nearest').astype(np.float32)
    s, ang, t = podobie_2d(op['a'], b)
    return {'a': op['a'], 'b': b, 'mapx': mapx, 'mapy': mapy, 'xs': xs, 'ys': ys, 'fx': fx, 'fy': fy, 'eps': eps, 'S': {'masshtab': round(s, 4), 'ugol_grad': round(math.degrees(ang), 3), 'sdvig_px': [round(float(t[0]), 1), round(float(t[1]), 1)]}, 'diag': diag}


def primenit(img, kt, fon=255):
    """лист заново по карте: каждая точка выпрямленного листа берётся с исходного там, где её даёт карта; вне листа — фон."""
    cv2 = _cv2()
    v = tuple([int(fon)] * (img.shape[2] if img.ndim == 3 else 1))
    return cv2.remap(img, kt['mapx'], kt['mapy'], cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=v if img.ndim == 3 else int(fon))


def obratno_na_list(kt, P):
    """точки [N,2] в системе выпрямленного листа (= плана) → на исходный лист (по карте MLS): для кадров. Билинейно по грубой сетке."""
    from scipy.interpolate import RegularGridInterpolator
    P = np.asarray(P, float).reshape(-1, 2)
    ix = RegularGridInterpolator((kt['ys'], kt['xs']), kt['fx'], bounds_error=False, fill_value=None)
    iy = RegularGridInterpolator((kt['ys'], kt['xs']), kt['fy'], bounds_error=False, fill_value=None)
    q = np.stack([P[:, 1], P[:, 0]], 1)
    return np.stack([ix(q), iy(q)], 1)


def predely_karty(kt, op, R, srednee=False) -> dict:
    """сторож отображения: локальный якобиан карты (выпрямленный → исходный) относительно общего подобия опор (srednee=True — относительно СРЕДНЕГО якобиана внутри рамки: общая
    перспектива фото допускается, проверяется только местная неоднородность), внутри рамки плана ± 5 %.
    → {'masshtab': [min, max], 'povorot_grad': макс, 'anizotropiya': макс, 'ok': bool, 'prichina': str|None}."""
    xs, ys = kt['xs'], kt['ys']
    dfx_dy, dfx_dx = np.gradient(kt['fx'], ys, xs)
    dfy_dy, dfy_dx = np.gradient(kt['fy'], ys, xs)
    bb = op['plan_bbox']
    mx, my = 0.05 * (bb[2] - bb[0]), 0.05 * (bb[3] - bb[1])
    gx, gy = np.meshgrid(xs, ys)
    inside = (gx >= bb[0] - mx) & (gx <= bb[2] + mx) & (gy >= bb[1] - my) & (gy <= bb[3] + my)
    if srednee:
        Lm = np.array([[dfx_dx[inside].mean(), dfx_dy[inside].mean()], [dfy_dx[inside].mean(), dfy_dy[inside].mean()]])
        Li = np.linalg.inv(Lm)
    else:
        s, ang, _t = podobie_2d(kt['a'], kt['b'])
        c, sn = math.cos(ang) * s, math.sin(ang) * s
        Li = np.linalg.inv(np.array([[c, -sn], [sn, c]]))
    sc, ro, an = [], [], []
    for iy, ix in zip(*np.nonzero(inside)):
        J = np.array([[dfx_dx[iy, ix], dfx_dy[iy, ix]], [dfy_dx[iy, ix], dfy_dy[iy, ix]]]) @ Li
        det = float(np.linalg.det(J))
        sv = np.linalg.svd(J, compute_uv=False)
        sc.append(math.sqrt(abs(det)))
        ro.append(abs(math.degrees(math.atan2(J[1, 0] - J[0, 1], J[0, 0] + J[1, 1]))))
        an.append(float(sv[0] / max(sv[1], 1e-9)) - 1.0)
    out = {'masshtab': [round(min(sc), 3), round(max(sc), 3)], 'povorot_grad': round(max(ro), 2), 'anizotropiya': round(max(an), 3), 'ok': True, 'prichina': None}
    if min(sc) < 1.0 - R['predel_masshtab'] or max(sc) > 1.0 + R['predel_masshtab']:
        out.update(ok=False, prichina='локальный масштаб карты %.3f…%.3f вне ±%.2f' % (min(sc), max(sc), R['predel_masshtab']))
    elif max(ro) > R['predel_povorot_grad']:
        out.update(ok=False, prichina='локальный поворот карты %.1f° > %.1f°' % (max(ro), R['predel_povorot_grad']))
    elif max(an) > R['predel_anizotropiya']:
        out.update(ok=False, prichina='карта растягивает в одну сторону: %.2f > %.2f' % (max(an), R['predel_anizotropiya']))
    return out


# ---------- прямизна ----------

def seredina_polosy(S, half, win, blok, t_px, R):
    """середина полосы стены блоками вдоль неё — ОТСЛЕЖИВАНИЕМ дуги: S — полоса `tolshchina.poloska` (ось в строке half); в каждом блоке — отклик «полоса толщиной t»
    (средняя темнота внутри минус доля тёмного у краёв, 0…1; блок без контраста — отклик 0, дверной проём/пустота), путь по блокам — динамическое программирование
    (Viterbi): сумма откликов минус `trek_shtraf` × |скачок| (не больше `trek_skachok_px` за блок) в окне ± win строк. → [(u, v)] — v поперёк, пиксели; только блоки с контрастом.
    Слепая середина по центру масс (первый вариант) на дуге с прогибом больше окна ловила рядом стоящий рисунок и «видела» прямую."""
    D = 255.0 - S.astype(np.float64)
    nb = D.shape[1] // blok
    lo, hi = max(0, half - win), min(D.shape[0], half + win + 1)
    tw = max(3, int(round(t_px)))
    ow = max(3, tw // 2)
    if not nb:
        return np.zeros((0, 2))

    def bm(cs, a, b):                                           # средняя по строкам [a, b) профиля (cs — накопленные суммы), края обрезаются
        a, b = np.clip(a, 0, D.shape[0]), np.clip(b, 0, D.shape[0])
        return (cs[b] - cs[a]) / np.maximum(b - a, 1)
    J = np.arange(lo, hi)
    resp = np.zeros((nb, len(J)))
    info = np.zeros(nb, bool)
    for i in range(nb):
        pr = D[:, i * blok:(i + 1) * blok].mean(1)
        cs = np.concatenate([[0.0], np.cumsum(pr)])
        inner = bm(cs, J - tw // 2, J - tw // 2 + tw)
        outer = 0.5 * (bm(cs, J - tw // 2 - ow, J - tw // 2) + bm(cs, J - tw // 2 + tw, J - tw // 2 + tw + ow))
        box = np.clip(inner - outer, 0, None)                 # сплошная или заштрихованная полоса: внутри темнее, чем у краёв
        h = np.clip(pr - float(np.median(pr)), 0, None)       # стена, нарисованная двумя линиями (контур без штриховки): тёмные линии на расстоянии t друг от друга
        hm = np.convolve(h, np.ones(3) / 3.0, mode='same')
        hm = np.maximum.reduce([np.roll(hm, k) for k in (-2, -1, 0, 1, 2)])
        i1, i2 = np.clip(J - tw // 2, 0, len(hm) - 1), np.clip(J + tw // 2, 0, len(hm) - 1)
        r = np.minimum(hm[i1], hm[i2]) * 2.0 + 0.5 * box      # обе линии обязательны (min): одна яркая линия рядом — не стена
        span = float(r.max() - r.min())
        if span < 12.0:
            continue
        resp[i] = (r - r.min()) / span
        info[i] = True
    ms = int(R['trek_skachok_px'])
    lam = float(R['trek_shtraf'])
    sc = resp[0].copy()
    back = np.zeros((nb, len(J)), int)
    for i in range(1, nb):
        best = np.full(len(J), -1e18)
        arg = np.zeros(len(J), int)
        for d in range(-ms, ms + 1):
            sh = np.full(len(J), -1e18)
            if d >= 0:
                sh[d:] = sc[:len(J) - d] if d else sc
            else:
                sh[:d] = sc[-d:]
            val = sh - lam * abs(d)
            m = val > best
            best[m] = val[m]
            arg[m] = (np.arange(len(J)) - d)[m]
        sc = best + resp[i]
        back[i] = arg
    j = int(np.argmax(sc))
    path = np.zeros(nb, int)
    for i in range(nb - 1, -1, -1):
        path[i] = j
        j = back[i][j]
    out = [(i * blok + blok / 2.0, float(J[path[i]]) - half) for i in range(nb) if info[i]]
    return np.array(out, float).reshape(-1, 2)


def pryamizna(g, A, B, t_px, R):
    """отклонение середин полосы стены от своей прямой (95-й процентиль, px) вдоль отрезка A–B листа → (px, доля длины, блоков) или None (мало блоков)."""
    TL = _tl()
    L = float(np.hypot(*(np.asarray(B, float) - np.asarray(A, float))))
    win = int(R['pryamizna_okno_t'] * max(t_px, 3.0) + R['pryamizna_zapas_px'])
    half = win + 2
    ps = TL.poloska(g, A, B, half)
    if ps is None:
        return None
    pts = seredina_polosy(ps[0], half, win, int(R["pryamizna_blok_px"]), t_px, R)
    nb = int(L) // int(R['pryamizna_blok_px'])
    if len(pts) < max(6, 0.4 * nb):
        return None
    u, v = pts[:, 0], pts[:, 1]
    keep = np.ones(len(u), bool)
    for _ in range(3):
        c = np.polyfit(u[keep], v[keep], 1)
        res = v - np.polyval(c, u)
        mad = float(np.median(np.abs(res[keep] - np.median(res[keep])))) or 0.5
        keep = np.abs(res) <= max(3.0 * 1.4826 * mad, 1.0)
        if keep.sum() < 6:
            return None
    dev = float(np.percentile(np.abs(res[keep]), 95))
    mid = float(np.polyval(c, L / 2.0))                       # где полоса в середине стены относительно линии, px
    return dev, dev / L, int(len(pts)), mid, math.degrees(math.atan(float(c[0])))


def pryamizna_opor(g, plan0, plan1, fit, op, R, posle):
    """прямизна у опор не короче `pryamizna_dlina_min_cm`: до — на исходном листе вдоль линии шага 1, после — на выпрямленном вдоль линии плана Клода → {(ур., id): (до, после)} (доли длины)."""
    TL = _tl()
    topx, s = TL.to_px_fn(fit)
    K0, K1 = _koncy(plan0, topx), _koncy(plan1, topx)
    out = {}
    for key in dict.fromkeys(op['ids']):
        A0, B0, L, t = K0[key]
        if L < R['pryamizna_dlina_min_cm']:
            continue
        t_px = (t or 12.0) * s
        r0 = pryamizna(g, K1[key][0], K1[key][1], t_px, R)
        r = pryamizna(posle, A0, B0, t_px, R)
        out[key] = [None if r0 is None else round(r0[1], 4), None if r is None else round(r[1], 4)]
        if r is not None:
            out[key] += [round(r[3], 1), round(r[4], 2)]          # остаток после выпрямления: смещение середины полосы от линии Клода (px) и наклон (градусы)
    return out


# ---------- главное ----------

def priznak_foto(bgr) -> bool:
    """признак «фото» листа (kachestvo_lista: photo / photo_bg — ред.5/6/7 с исключениями для ровного скана и цветного плана)."""
    import kachestvo_lista as KL
    d = KL.classify_image(bgr)
    fl = d.get('flags') or []
    names = set(fl.keys()) if isinstance(fl, dict) else {(x if isinstance(x, str) else (x.get('name') or x.get('flag') or x.get('key'))) for x in fl}
    return bool(names & {'photo', 'photo_bg'})


def _forma_n(zh) -> int:
    fm = (zh.get('svodka') or {}).get('forma') or {}
    return len(fm.get('ugly_narusheno') or []) + len(fm.get('fasad_narusheno') or [])


def dolya_na_chernilah(plan, g, fit, tol_px=3.0) -> float | None:
    """доля точек стен плана, лежащих на чернилах листа ближе tol_px (по длине стен, как «доля ≤ 3 px» подгонки fit): пересчёт на выпрямленном листе — число из fit.json относится к исходному."""
    P = _pod()
    TL = _tl()
    topx, _s = TL.to_px_fn(fit)
    dt = P.ink_dt(g)
    num = den = 0.0
    for (_lv, _id), (p0, p1, _L, _t) in _koncy(plan, topx).items():
        L = float(np.hypot(*(p1 - p0)))
        sh = P.share(dt, p0, p1, tol_px, [])
        if sh is not None and L > 0:
            num += sh * L
            den += L
    return None if den <= 0 else num / den


def _mimo(zh) -> bool:
    """шаг 1 не тронул ни одной стены из-за «весь план мимо листа» (привязка признана негодной)."""
    pr = (zh.get('svodka') or {}).get('prichiny') or {}
    return bool(pr) and set(pr) <= {'весь план мимо листа'}


def vypryamit_i_podtyanut(plan, g, fit, Rv=None, Rp=None, sheet=None, foto=False, rabota=None, zh1=None, plan1=None, zamorozheny=()):
    """шаг 1 с выпрямлением листа. → dict:
      'plan', 'zh' — итог (план 1 как есть, если выпрямление не взято); 'prinyato': bool; 'prichina': str | None;
      'plan1', 'zh1' — шаг 1 на исходном листе; 'plan2', 'zh2' — на выпрямленном (если считали); 'g2' — выпрямленный лист; 'karta'; 'info' — числа сторожей.
    zh1/plan1 — готовый прогон шага 1 на исходном листе (чтобы не считать второй раз)."""
    Rv = Rv or load_rules()
    P = _pod()
    Rp = Rp or P.load_rules()
    t0 = time.time()
    if plan1 is None or zh1 is None:
        plan1, zh1 = P.podtyanut(plan, g, fit, Rp, zamorozheny=zamorozheny, sheet=sheet)
    res = {'plan': plan1, 'zh': zh1, 'prinyato': False, 'prichina': None, 'plan1': plan1, 'zh1': zh1, 'plan2': None, 'zh2': None, 'g2': None, 'karta': None, 'info': {}}
    info = res['info']
    if not vklyucheno(Rv):
        res['prichina'] = 'выключено'
        info['vyklyucheno'] = True
        return res
    izg = P.izgib_lista(zh1['steny'], Rp)
    info['izgib'] = izg
    info['foto'] = bool(foto)
    if Rv.get('tolko_foto_izgib') and not (foto or izg.get('est')):
        res['prichina'] = 'нет признака фото/изгиб'
        return res
    fit2 = fit
    if foto and Rv.get('mimo_poslablenie') and _mimo(zh1):
        # привязка плана к фото изогнутой страницы «мимо листа» (доля на чернилах чуть ниже порога): прямой план на выгнутом листе не ложится на чернила, хотя привязка верная —
        # опоры берём из шага 1 с ослабленным порогом доли; после выпрямления долю считаем заново и на выпрямленном листе гоняем шаг 1 с ПРЕЖНИМ, строгим порогом
        info['mimo'] = {'dolya_fit': fit.get('inliers_share_le_3px'), 'porog': Rp.get('ves_mimo_dolya_min'), 'porog_oslablen': Rv['mimo_dolya_min']}
        if (fit.get('inliers_share_le_3px') or 0) < Rv['mimo_dolya_min'] or (fit.get('residual_median_px') or 0) > Rp.get('ves_mimo_ostatok_max_px', 1e9):
            res['prichina'] = 'привязка мимо листа и после ослабления порога (доля на чернилах %s < %s)' % (fit.get('inliers_share_le_3px'), Rv['mimo_dolya_min'])
            return res
        plan1, zh1 = P.podtyanut(plan, g, fit, dict(Rp, ves_mimo_dolya_min=Rv['mimo_dolya_min']), zamorozheny=zamorozheny, sheet=sheet)
        res.update(plan=plan1, zh=zh1, plan1=plan1, zh1=zh1)
        info['mimo']['svoih_oslablennyj'] = len(svoi_na_linii(zh1['steny'], Rv))
    op = opory(plan, plan1, zh1['steny'], fit, Rv, g=g)
    info['opory'] = {'sten': op['sten'], 'tochek': len(op['ids']), 'napravleniya': op['napravleniya'], 'prognib_sten': op['prognib_sten'], 'prognib_max_px': op['prognib_max_px']}
    if op['prichina']:
        res['prichina'] = op['prichina']
        return res
    kt = karta(op, g.shape[:2], Rv)
    res['karta'] = kt
    info['karta'] = {'eps_px': round(kt['eps'], 1), 'S': kt['S']}
    pr = predely_karty(kt, op, Rv)
    info['predely'] = pr
    if not pr['ok']:
        res['prichina'] = 'сторож отображения: ' + pr['prichina']
        return res
    g2 = primenit(g, kt, Rv['fon_ostalnoe'])
    res['g2'] = g2
    cv2 = _cv2()
    rab = Path(rabota) if rabota else Path(tempfile.mkdtemp(prefix='vypr-'))
    rab.mkdir(parents=True, exist_ok=True)
    sheet2 = str(rab / 'list-pryamoj.png')
    cv2.imwrite(sheet2, g2)
    pz = pryamizna_opor(g, plan, plan1, fit, op, Rv, g2)
    info['pryamizna'] = {'%s/%s' % k: v for k, v in pz.items()}
    huzhe = {k: v[1] for k, v in pz.items() if v[1] is not None and v[1] > Rv['pryamizna_max_dolya'] and (v[0] is None or v[1] > v[0] + Rv['pryamizna_huzhe_dopusk'])}
    if huzhe:
        res['prichina'] = 'прямизна после выпрямления > %.1f%% длины: %s' % (100 * Rv['pryamizna_max_dolya'], ', '.join('%s %.1f%%' % (k[1], 100 * v) for k, v in sorted(huzhe.items(), key=lambda kv: -kv[1])[:4]))
        return res
    if info.get('mimo') is not None:
        d2 = dolya_na_chernilah(plan, g2, fit)
        info['mimo']['dolya_posle'] = None if d2 is None else round(d2, 3)
        if d2 is not None:
            fit2 = dict(fit, inliers_share_le_3px=round(d2, 4))
    plan2, zh2 = P.podtyanut(plan, g2, fit2, Rp, zamorozheny=zamorozheny, sheet=sheet2)
    res.update(plan2=plan2, zh2=zh2)
    s1, s2 = svoi_na_linii(zh1['steny'], Rv), svoi_na_linii(zh2['steny'], Rv)
    info['svoih'] = [len(s1), len(s2)]
    info['forma_narusheno'] = [_forma_n(zh1), _forma_n(zh2)]
    info['sek'] = round(time.time() - t0, 1)
    if Rv.get('svoih_ne_huzhe') and (s1 - s2):
        res['prichina'] = 'хуже по своей линии: ушли %s' % ', '.join(sorted(str(k[1]) for k in (s1 - s2)))
        return res
    if Rv.get('forma_nol') and _forma_n(zh2) > _forma_n(zh1):
        res['prichina'] = 'нарушений формы стало больше: %d → %d' % (_forma_n(zh1), _forma_n(zh2))
        return res
    res.update(plan=plan2, zh=zh2, prinyato=True)
    return res


# ---------- варианты Б и В: форма целиком «как пластилин» (план try-podtyazhka-sten-01 § 17) ----------
# Старт — привязка fit (план в px листа). Ищем гладкое отображение f: система плана → лист, под которым ВЕСЬ план ложится на форму листа:
#   Б — shape context (Belongie, Malik, Puzicha 2002) по силуэту квартиры + тонкий сплайн TPS (сглаживание ослабляется по кругам);
#   В — CPD, нежёсткий (Myronenko, Song 2010): точки стен плана ↔ точки чернил, часть чернил (мебель, текст) — «лишняя» (w).
# Дальше как у варианта А: лист строится заново по f (`primenit`), шаг 1 — на нём, сторожа.

def _inkmask(g):
    return _pod()._vf().ink_mask(g)


def tochki_plana(plan, fit, shag_px=5.0):
    """точки по осям ВСЕХ стен плана в px листа (по привязке): [N,2], [(ур,id)→(a,b)], рамка (x0,y0,x1,y1)."""
    TL = _tl()
    topx, _s = TL.to_px_fn(fit)
    K = _koncy(plan, topx)
    pts = []
    for (_lv, _id), (A, B, L, t) in K.items():
        A, B = np.asarray(A, float), np.asarray(B, float)
        n = max(2, int(float(np.hypot(*(B - A))) / shag_px) + 1)
        pts.append(A + (B - A) * np.linspace(0, 1, n)[:, None])
    P = np.concatenate(pts) if pts else np.zeros((0, 2))
    bb = (float(P[:, 0].min()), float(P[:, 1].min()), float(P[:, 0].max()), float(P[:, 1].max())) if len(P) else (0, 0, 1, 1)
    return P, K, bb


def tochki_chernil(ink, bb, okno, shag=4, maxn=3500):
    """точки чернил листа в рамке плана ± okno (доля рамки), прорежены сеткой shag px: [M,2] (x, y)."""
    H, W = ink.shape
    mx, my = okno * (bb[2] - bb[0]), okno * (bb[3] - bb[1])
    x0, y0, x1, y1 = int(max(0, bb[0] - mx)), int(max(0, bb[1] - my)), int(min(W, bb[2] + mx)), int(min(H, bb[3] + my))
    sub = ink[y0:y1, x0:x1]
    ys, xs = np.nonzero(sub)
    if not len(xs):
        return np.zeros((0, 2))
    key = (ys // shag) * 100000 + (xs // shag)
    _, ix = np.unique(key, return_index=True)
    pts = np.stack([xs[ix] + x0, ys[ix] + y0], 1).astype(float)
    if len(pts) > maxn:
        pts = pts[np.linspace(0, len(pts) - 1, maxn).astype(int)]
    return pts


def _zalit(mask, k):
    """закрытие kxk → заливка дыр → наибольшая компонента (uint8 0/1)."""
    cv2 = _cv2()
    from scipy.ndimage import binary_fill_holes
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    m = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, ker)
    m = binary_fill_holes(m > 0).astype(np.uint8)
    n, lab, st, _c = cv2.connectedComponentsWithStats(m, 8)
    if n <= 1:
        return m
    j = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    return (lab == j).astype(np.uint8)


def silhuet_plana(plan, fit, shape, R):
    """силуэт плана (система плана = px листа по fit): стены толщиной по плану → закрытие → заливка → наибольшая компонента."""
    cv2 = _cv2()
    TL = _tl()
    topx, s = TL.to_px_fn(fit)
    K = _koncy(plan, topx)
    m = np.zeros(shape[:2], np.uint8)
    for _k, (A, B, L, t) in K.items():
        cv2.line(m, (int(round(A[0])), int(round(A[1]))), (int(round(B[0])), int(round(B[1]))), 1, max(2, int(round((t or 12.0) * s))))
    P, _K, bb = tochki_plana(plan, fit)
    k = max(5, int(R['forma_zakrytie_dolya'] * math.hypot(bb[2] - bb[0], bb[3] - bb[1])) | 1)
    return _zalit(m, k)


def silhuet_lista(ink, S_plan, bb, R):
    """силуэт квартиры на листе: чернила только вблизи плана (рамка страницы и текст вне окна) → закрытие → заливка → компонента, пересекающаяся с силуэтом плана больше всего."""
    cv2 = _cv2()
    H, W = ink.shape
    okno = np.zeros((H, W), np.uint8)
    mx, my = R['forma_okno_dolya'] * (bb[2] - bb[0]), R['forma_okno_dolya'] * (bb[3] - bb[1])
    okno[int(max(0, bb[1] - my)):int(min(H, bb[3] + my)), int(max(0, bb[0] - mx)):int(min(W, bb[2] + mx))] = 1
    k = max(5, int(R['forma_zakrytie_dolya'] * math.hypot(bb[2] - bb[0], bb[3] - bb[1])) | 1)
    r = int(R['forma_polosa_dolya'] * math.hypot(bb[2] - bb[0], bb[3] - bb[1]))
    if r > 0:                                                  # силуэт квартиры не дальше полосы от силуэта плана: иначе закрытие склеивает его с рамкой страницы и подписями (находка: сдвиг листа на 8 px)
        okno = okno & cv2.dilate((S_plan > 0).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
    m = (ink & (okno > 0)).astype(np.uint8)
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    from scipy.ndimage import binary_fill_holes
    m = binary_fill_holes(cv2.morphologyEx(m, cv2.MORPH_CLOSE, ker) > 0).astype(np.uint8)
    n, lab, st, _c = cv2.connectedComponentsWithStats(m, 8)
    if n <= 1:
        return m
    best, bj = -1, 1
    for j in range(1, n):
        ov = int(((lab == j) & (S_plan > 0)).sum())
        if ov > best:
            best, bj = ov, j
    return (lab == bj).astype(np.uint8)


def _zakrytie_dt(m, r):
    """закрытие круглым ядром радиуса r через карту расстояний (время не зависит от r): расширение = расстояние до маски ≤ r, сжатие = расстояние внутри расширенной > r."""
    cv2 = _cv2()
    m = (np.asarray(m) > 0).astype(np.uint8)
    dil = (cv2.distanceTransform(1 - m, cv2.DIST_L2, 3) <= r).astype(np.uint8)
    return (cv2.distanceTransform(dil, cv2.DIST_L2, 3) > r).astype(np.uint8)


def opisanie_plana(plan, fit, Rv):
    """описание плана без масштаба и положения на листе (T-20261202-6 ч. 3): отношение сторон повёрнутого прямоугольника (меньшая/большая) и заполнение (площадь силуэта / площадь прямоугольника).
    Силуэт — тот же `silhuet_plana`, но в масштабе 1 px = 1 см и без сдвига: привязка fit (в т.ч. вдвое неверная) на описание не влияет. → {'aspect', 'zapolnenie'} или None."""
    cv2 = _cv2()
    f1 = dict(fit, scale_px_per_unit_cm=1.0, shift_px=[0.0, 0.0], rot_deg=0.0, rot_center_cm=None)
    P, _K, bb = tochki_plana(plan, f1)
    if len(P) < 4 or bb[2] - bb[0] < 30 or bb[3] - bb[1] < 30:
        return None
    f1['shift_px'] = [10.0 - bb[0], 10.0 - bb[1]]
    S = silhuet_plana(plan, f1, (int(bb[3] - bb[1]) + 21, int(bb[2] - bb[0]) + 21), Rv)
    cs, _h = cv2.findContours(S.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cs:
        return None
    (_c, (w, h), _a) = cv2.minAreaRect(max(cs, key=cv2.contourArea))
    if min(w, h) < 1:
        return None
    return {'aspect': float(min(w, h) / max(w, h)), 'zapolnenie': float((S > 0).sum() / (w * h))}


def _tona_zalivki(g, h, w, Rv):
    """маски «сплошной заливки одного тона» (ч. 3б, T-20261202-6): на гистограмме листа (копия h×w) пики тона между чернилами и фоном — серая/тёмно-серая заливка стен (плотный узкий пик),
    а не фото (размазанное). Пик — локальный максимум ±`figura_ton_okno`, доля листа ≥ `figura_ton_dolya_min`, тон в `figura_ton_diapazon`; берутся `figura_ton_chislo` самых больших.
    Маска пика = |тон − пик| ≤ `figura_ton_dopusk` на слегка сглаженной копии. → список uint8-масок."""
    cv2 = _cv2()
    gs = g if g.shape[:2] == (h, w) else cv2.resize(g, (w, h), interpolation=cv2.INTER_AREA)
    gs = cv2.GaussianBlur(gs, (0, 0), 1.0)
    hist = np.bincount(gs.ravel(), minlength=256).astype(float) / gs.size
    okno = int(Rv['figura_ton_okno'])
    lo_t, hi_t = Rv['figura_ton_diapazon']
    pk = []
    fon = int(np.argmax(hist))                         # мода листа — фон (белый, фото, тень): заливка стен — другой пик, не он (фон-мода давала «фигуру» из пятна тени)
    for t in range(int(lo_t), int(hi_t) + 1):
        a, b = max(0, t - okno), min(256, t + okno + 1)
        if abs(t - fon) <= okno:
            continue
        if hist[t] >= float(Rv['figura_ton_dolya_min']) and hist[t] >= hist[a:b].max():
            pk.append((hist[t], t))
    pk = sorted(pk, reverse=True)[:int(Rv['figura_ton_chislo'])]
    d = int(Rv['figura_ton_dopusk'])
    return [(np.abs(gs.astype(np.int16) - t) <= d).astype(np.uint8) for _p, t in pk]


def figura_lista(g, Rv, op):
    """«ФИГУРА» квартиры на листе БЕЗ положения плана (T-20261202-6 ч. 3, совет forma: эталон не должен подстраиваться под догадку о положении плана).
    Маска стен — чернила листа, открытые ядром k ≈ толщина стены (тонкие линии, текст и штриховка уходят; ядро перебирается по `figura_yadra_px`), закрытые ядром ~`figura_zakrytie_k`·k (проёмы дверей), залитые.
    Кандидат — связная область: площадь листа в `figura_ploshchad`, стены не более `figura_stena_max` её площади (кольцо стен с пустой серединой; сплошное фото — нет), выпуклость ≥ `figura_vypuklost_min`,
    отношение сторон и заполнение прямоугольника ближе всего к описанию плана `op` (`opisanie_plana`). Всё считается на копии листа ≤ `figura_storona` px по большей стороне.
    → (маска uint8 0/1 размером с лист, info) или (None, {'prichina': …})."""
    cv2 = _cv2()
    from scipy.ndimage import binary_fill_holes
    H, W = g.shape[:2]
    if op is None:
        return None, {'prichina': 'нет описания плана'}
    k_sc = min(1.0, float(Rv['figura_storona']) / max(H, W))
    ink = _inkmask(g).astype(np.uint8)
    ink_s = ink if k_sc >= 1.0 else (cv2.resize(ink.astype(np.float32), (max(1, int(W * k_sc)), max(1, int(H * k_sc))), interpolation=cv2.INTER_AREA) > 0.35).astype(np.uint8)
    h, w = ink_s.shape
    lo, hi = Rv['figura_ploshchad']
    best = None
    kand = []
    pul = []
    prohody = [(ink_s, 0, int(kc) | 1) for kc in Rv['figura_zakrytie_syroe_px']] + [(ink_s, int(k), max(3, int(float(mk) * int(k)) | 1)) for k in Rv['figura_yadra_px'] for mk in Rv['figura_zakrytie_k']]
    for ton_m in _tona_zalivki(g, h, w, Rv):                              # ч. 3б: стены — сплошная заливка одного тона (серая/тёмно-серая), а не только тёмные чернила; закрытие крупнее — контур на коллаже может быть не замкнут
        prohody += [(ton_m, int(k), max(3, int(float(mk) * int(k)) | 1)) for k in Rv['figura_ton_yadra_px'] for mk in Rv['figura_ton_zakrytie_k']]
    for base, k, kc in prohody:                                           # k = 0: стены — полые полосы из двух тонких линий со штриховкой (закрытие склеивает их без открытия)
        if k * 4 >= min(h, w) or kc * 2 >= min(h, w):
            continue
        op_k = base if k == 0 else cv2.morphologyEx(base, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        if int(op_k.sum()) < 0.002 * h * w:
            continue
        m = binary_fill_holes(_zakrytie_dt(op_k, kc // 2) > 0).astype(np.uint8)
        n, lab, st, _c = cv2.connectedComponentsWithStats(m, 8)
        for j in range(1, n):
            area = int(st[j, cv2.CC_STAT_AREA])
            if not (lo <= area / (h * w) <= hi):
                continue
            comp = (lab == j)
            if base is not ink_s:                              # заливка одного тона + крупное закрытие раздувает область за стены (до края листа): оставляем в выпуклой оболочке самих стен
                wl = (comp & (op_k > 0)).astype(np.uint8)
                if int(wl.sum()) < 50:
                    continue
                if float(Rv['figura_ton_obrezka_k']) > 0:      # ч. 3б: без выпуклой оболочки (она срезала выемки диагональю): остаётся то, что не дальше `figura_ton_obrezka_k`·k от стен (+ замкнутые ими дыры), вогнутости сохраняются
                    clip = binary_fill_holes(cv2.distanceTransform(1 - wl, cv2.DIST_L2, 3) <= float(Rv['figura_ton_obrezka_k']) * k)
                else:                                          # прежнее: выпуклая оболочка стен
                    clip = np.zeros((h, w), np.uint8)
                    cv2.fillConvexPoly(clip, cv2.convexHull(cv2.findNonZero(wl)).astype(np.int32), 1)
                comp = comp & (clip > 0)
                area = int(comp.sum())
                if not (lo <= area / (h * w) <= hi):
                    continue
                bx, by, bw_, bh_ = cv2.boundingRect(comp.astype(np.uint8))
                st = st.copy()
                st[j, 0:4] = (bx, by, bw_, bh_)
            stena = float((comp & (op_k > 0)).sum()) / area
            if stena > float(Rv['figura_stena_max']):
                continue
            cs, _h = cv2.findContours(comp.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            c = max(cs, key=cv2.contourArea)
            hull = cv2.contourArea(cv2.convexHull(c))
            vyp = float(cv2.contourArea(c)) / max(hull, 1.0)
            if vyp < float(Rv['figura_vypuklost_min']):
                continue
            (_cc, (rw, rh), _a) = cv2.minAreaRect(c)
            if min(rw, rh) < 1:
                continue
            asp = min(rw, rh) / max(rw, rh)
            zap = area / (rw * rh)
            ocen = 1.0 - float(Rv['figura_ves_aspect']) * abs(math.log(asp / op['aspect'])) - float(Rv['figura_ves_zapoln']) * abs(zap - op['zapolnenie']) + 0.3 * vyp
            kand.append({'o': round(ocen, 3), 'k': k, 'kc': kc, 'pl': round(area / (h * w), 4), 'st': round(stena, 3), 'asp': round(asp, 3), 'zap': round(zap, 3), 'vyp': round(vyp, 3),
                         'bbox': [int(st[j, 0] / k_sc), int(st[j, 1] / k_sc), int(st[j, 2] / k_sc), int(st[j, 3] / k_sc)]})
            if ocen >= float(Rv['figura_ocenka_min']) - 0.3:   # в пул — только годные по оценке (память)
                pul.append({'ocenka': round(ocen, 3), 'yadro_px': round(k / k_sc, 1), 'zakrytie_px': round(kc / k_sc, 1), 'ploshchad_lista': round(area / (h * w), 4), 'stena_dolya': round(stena, 3), 'vypuklost': round(vyp, 3), 'ton': base is not ink_s,
                            'aspect': round(asp, 3), 'zapolnenie': round(zap, 3), 'bbox': [int(st[j, 0] / k_sc), int(st[j, 1] / k_sc), int(st[j, 2] / k_sc), int(st[j, 3] / k_sc)], '_comp': comp})
    if pul:                                                # лучшая оценка; среди почти равных по оценке (в пределах `figura_dopusk_zakrytie`) — с НАИМЕНЬШИМ закрытием: крупное закрытие перекидывает мосты через выемки (диагональ вместо выемки)
        top = max(a['ocenka'] for a in pul)
        best = min((a for a in pul if a['ocenka'] >= top - float(Rv['figura_dopusk_zakrytie'])), key=lambda a: (a['zakrytie_px'], -a['ocenka']))
    if best is None:
        return None, {'prichina': 'фигура квартиры на листе не найдена (нет замкнутой области стен подходящей площади и формы)'}
    comp = best.pop('_comp').astype(np.uint8)
    mask = comp if k_sc >= 1.0 else cv2.resize(comp, (W, H), interpolation=cv2.INTER_NEAREST)
    best.update(op_aspect=round(op['aspect'], 3), op_zapolnenie=round(op['zapolnenie'], 3), kandidaty=sorted(kand, key=lambda a: -a['o'])[:8])
    if best['ocenka'] < float(Rv['figura_ocenka_min']):
        return None, dict(best, prichina='фигура неуверенная: оценка %.2f < %.2f' % (best['ocenka'], float(Rv['figura_ocenka_min'])))
    return mask, best


def figura_zamer(plan, g, fit, Rv, poisk=None, rabota=None):
    """ч. 3 (T-20261202-6): только МЕРКА, решений не меняет. Фигура квартиры на листе без плана (`figura_lista`) и её IoU с силуэтом плана по исходной привязке и (если поиск принят) по найденной.
    Пишет `rabota/figura.png` (зелёный — фигура, красный — план по исходной привязке, синий — по найденной) и `rabota/figura.json`; возвращает словарь (`figura` = None с причиной, если не найдена). Сбой не бросает."""
    cv2 = _cv2()
    out = {'figura': None}
    try:
        op = opisanie_plana(plan, fit, Rv)
        mask, info = figura_lista(g, Rv, op)
        out['info'] = {k: v for k, v in info.items() if k != 'kandidaty'}
        S_old = silhuet_plana(plan, fit, g.shape, Rv)
        masks = [(S_old, (0, 0, 220))]
        if mask is not None:
            out['figura'] = True
            out['iou_staroj'] = round(float(((mask > 0) & (S_old > 0)).sum()) / max(float(((mask > 0) | (S_old > 0)).sum()), 1.0), 4)
            if poisk:                                       # найденное положение — на выправленном листе: фигуру считаем и там
                g2 = cv2.imread(str(poisk['sheet2']), cv2.IMREAD_GRAYSCALE) if isinstance(poisk.get('sheet2'), (str, Path)) else poisk.get('g2')
                if g2 is not None:
                    m2, i2 = figura_lista(g2, Rv, op)
                    S_new = silhuet_plana(plan, poisk['fit_g2'], g2.shape, Rv)
                    out['iou_poisk'] = None if m2 is None else round(float(((m2 > 0) & (S_new > 0)).sum()) / max(float(((m2 > 0) | (S_new > 0)).sum()), 1.0), 4)
                    out['figura_poisk'] = m2 is not None
        if rabota is not None:
            rabota = Path(rabota)
            rabota.mkdir(parents=True, exist_ok=True)
            im = (cv2.cvtColor(g, cv2.COLOR_GRAY2BGR) * 0.6 + 255 * 0.4).astype(np.uint8)
            for m, col in ((S_old, (0, 0, 220)), (mask, (0, 160, 0))):
                if m is None:
                    continue
                cs, _h = cv2.findContours((m > 0).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                cv2.drawContours(im, cs, -1, col, max(2, g.shape[1] // 300))
            cv2.rectangle(im, (0, 0), (im.shape[1], 22), (255, 255, 255), -1)
            cv2.putText(im, 'figura (green) vs plan by old fit (red) IoU=%s' % out.get('iou_staroj', 'n/a'), (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
            cv2.imwrite(str(rabota / 'figura.png'), im)
            (rabota / 'figura.json').write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float) + '\n', encoding='utf-8')
    except Exception as e:  # noqa: BLE001
        out['sboj'] = '%s: %s' % (type(e).__name__, e)
    return out


def _sil_fun(X, fun, ks, shape_s, Rv):
    """силуэт плана при отображении fun (система плана по привязке X → px листа) на копии листа в масштабе ks: стены по отображённым концам и толщине × местный масштаб → закрытие → заливка (uint8 0/1)."""
    cv2 = _cv2()
    m = np.zeros(shape_s, np.uint8)
    scs = []
    for _k, (A, B, _L, t) in X['K'].items():
        pa, pb = np.asarray(fun(np.array([A, B], float)), float) * ks
        Lpx = float(np.hypot(*(np.asarray(B, float) - np.asarray(A, float)))) * ks
        sc = float(np.hypot(*(pb - pa))) / max(Lpx, 1e-6)
        scs.append(sc)
        cv2.line(m, (int(round(pa[0])), int(round(pa[1]))), (int(round(pb[0])), int(round(pb[1]))), 1, max(1, int(round((t or 12.0) * X['s'] * sc * ks))))
    return _zalit(m, max(5, int(float(Rv['forma_zakrytie_dolya']) * X['diag'] * float(np.mean(scs)) * ks) | 1))


def _tochki_sten(X, shag):
    """точки вдоль осей стен вектора (px привязки X), шаг `shag` px: (Q Nx2, номер стены N, допуск px N — доля толщины стены)."""
    Q, idx, tl = [], [], []
    for j, (_k, (A, B, _L, t)) in enumerate(X['K'].items()):
        A, B = np.asarray(A, float), np.asarray(B, float)
        n = max(2, int(float(np.hypot(*(B - A))) / shag) + 1)
        Q.append(A + (B - A) * np.linspace(0, 1, n)[:, None])
        idx += [j] * n
        tl += [(t or 12.0) * X['s']] * n
    return np.vstack(Q), np.array(idx), np.array(tl)


def steny_sovpadenie(fun, Qs, tols, dtW, ks, Rv, tol_px=None):
    """доля длины стен вектора (периметр + перегородки), легшая на стены фото (ч. 3в, владелец TG 3400): точка оси стены совпала, если её расстояние до стен фото (чернила и серая заливка) ≤ max(`pf_tol_min_px`, `pf_tol_dolya`·толщина стены).
    dtW — расстояние до стен фото на копии ks. → (доля, bool N); непрерывный вариант для подбора — `steny_myagko`."""
    P = np.asarray(fun(Qs), float) * ks
    ix, iy = np.round(P[:, 0]).astype(int), np.round(P[:, 1]).astype(int)
    ok = (ix >= 0) & (iy >= 0) & (ix < dtW.shape[1]) & (iy < dtW.shape[0])
    d = np.full(len(P), 1e6)
    d[ok] = dtW[iy[ok], ix[ok]]
    tol = np.maximum(float(Rv['pf_tol_min_px']), float(Rv['pf_tol_dolya']) * tols * ks) if tol_px is None else np.full(len(P), max(float(Rv['pf_tol_min_px']), float(tol_px) * ks))   # tol_px — допуск в px листа (полоса вокруг стен фото)
    return float((d <= tol).mean()), d <= tol, d, tol


def poisk_po_figure(plan, g, Rv, fit_base):
    """ч. 3в (T-20261202-6): положение плана на листе ОТ ФИГУРЫ ЛИСТА, без исходной привязки (она нужна только как носитель отражения и единиц: масштаб 1, сдвиг 0, поворот 0).
    Фигура — по стенам: проёмы (окна, двери, балкон в наружной стене) уже `pf_proem_m` закрываются закрытием, контур без зубцов.
    Старт: масштаб = √(площадь фигуры / площадь силуэта плана), центры совмещены, поворот — перебор с шагом `pf_fi_shag_grad` по IoU силуэтов; лучшие `pf_starty` — Нелдер–Мид по IoU.
    Подбор по ВСЕМ стенам: из каждого результата — Нелдер–Мид в окрестности (`pf_tonk_*`) по сумме «доля длины стен вектора на стенах фото» + `pf_ves_sil`·IoU силуэтов.
    Решений /try не меняет. → (dict, {}) | (None, {'prichina'}); dict: fun, X, F (фигура), iou (силуэт), steny (доля длины), ok (bool по точкам), Qs, ks, dtW, p, fit_f, finfo."""
    from scipy.optimize import minimize
    cv2 = _cv2()
    from scipy.ndimage import binary_fill_holes
    op = opisanie_plana(plan, fit_base, Rv)
    if op is None:
        return None, {'prichina': 'описание плана не построено'}
    F0, finfo = figura_lista(g, Rv, op)
    if F0 is None:
        return None, {'prichina': 'фигура листа не найдена: %s' % finfo.get('prichina', '?')}
    f1 = dict(fit_base, scale_px_per_unit_cm=1.0, shift_px=[0.0, 0.0], rot_deg=0.0, rot_center_cm=None)
    _P1, _K1, bb = tochki_plana(plan, f1)
    S1 = silhuet_plana(plan, dict(f1, shift_px=[10.0 - bb[0], 10.0 - bb[1]]), (int(bb[3] - bb[1]) + 21, int(bb[2] - bb[0]) + 21), Rv)
    if S1.sum() < 1:
        return None, {'prichina': 'силуэт плана пуст'}
    # фигура по стенам: закрыть проёмы (ширина pf_proem_m), заполнить, наибольшая компонента
    s_est = math.sqrt(float((F0 > 0).sum()) / float(S1.sum()))
    r = max(2, int(round(float(Rv['pf_proem_m']) * 50.0 * s_est)))
    pad = r + 3
    Fp = np.pad((F0 > 0).astype(np.uint8), pad)
    Fp = binary_fill_holes(_zakrytie_dt(Fp, r) > 0).astype(np.uint8)
    L_osi = max(3, int(round(float(Rv['pf_proem_osi_m']) * 100.0 * s_est)) | 1)       # широкий проём (окна + балконная дверь) в наружной стене: закрытие линией по осям листа — углы не скругляет
    for kk_ in ((L_osi, 1), (1, L_osi)):
        Fp = cv2.morphologyEx(Fp, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, kk_))
    Fp = binary_fill_holes(Fp > 0).astype(np.uint8)
    n, lab, st, _c = cv2.connectedComponentsWithStats(Fp, 8)
    if n > 1:
        Fp = (lab == 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))).astype(np.uint8)
    F = Fp[pad:-pad, pad:-pad]
    H, W = g.shape[:2]
    ks = min(1.0, float(Rv['pf_storona']) / max(H, W))
    h, w = max(1, int(H * ks)), max(1, int(W * ks))
    Fs = cv2.resize(F, (w, h), interpolation=cv2.INTER_NEAREST) > 0
    yy, xx = np.nonzero(S1)
    c1 = np.array([xx.mean() + bb[0] - 10.0, yy.mean() + bb[1] - 10.0])
    ys, xs = np.nonzero(F)
    cF = np.array([xs.mean(), ys.mean()])
    s0 = math.sqrt(float(F.sum()) / float(S1.sum()))
    fit_f = dict(f1, scale_px_per_unit_cm=float(s0), shift_px=[float(cF[0] - s0 * c1[0]), float(cF[1] - s0 * c1[1])])
    X = _kontekst_poiska(plan, g, fit_f, Rv)
    # стены фото: чернила + серая заливка, у фигуры (не дальше вылета от неё)
    ink = (_inkmask(g) > 0).astype(np.uint8)
    inks = ink if ks >= 1.0 else (cv2.resize(ink.astype(np.float32), (w, h), interpolation=cv2.INTER_AREA) > 0.35).astype(np.uint8)
    Wm = inks.copy()
    for tm in _tona_zalivki(g, h, w, Rv):
        Wm |= tm
    near = cv2.dilate(Fs.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13)))
    Wm = (Wm & near).astype(np.uint8)
    dtW = cv2.distanceTransform(1 - Wm, cv2.DIST_L2, 3)
    Qs, _idx, tols = _tochki_sten(X, max(2.0, 3.0 / ks))

    def fun_p(p):
        return lambda Q, p=p: _sim(Q, cF, p)

    def iou_p(p):
        Ssil = _sil_fun(X, fun_p(p), ks, (h, w), Rv) > 0
        return float((Ssil & Fs).sum()) / max(float((Ssil | Fs).sum()), 1.0)

    tol_px = float(Rv['pf_tol_m']) * 100.0 * s0                       # допуск полосы вокруг стен фото (владелец TG 3402: ~0,2–0,3 м); формулу % и порог не фиксировать до ответа советника

    def steny_p(p):
        return steny_sovpadenie(fun_p(p), Qs, tols, dtW, ks, Rv, tol_px)[0]

    wsil = float(Rv['pf_ves_sil'])

    def J(p):
        return steny_p(p) + wsil * iou_p(p)
    shag = float(Rv['pf_fi_shag_grad'])
    grube = sorted(((iou_p(np.array([0.0, math.radians(a), 0.0, 0.0])), a) for a in np.arange(0.0, 360.0, shag)), reverse=True)
    pick = []
    for _i, a in grube:
        if all(min(abs(a - b), 360 - abs(a - b)) >= 30 for b in pick):
            pick.append(a)
        if len(pick) >= int(Rv['pf_starty']):
            break
    diag = X['diag']
    nm = {'maxiter': int(Rv['pf_nm_iter']), 'xatol': 1e-3, 'fatol': 1e-4}

    def simplex(p0, k):
        return np.array([p0, p0 + [0.06 * k, 0, 0, 0], p0 + [0, 0.08 * k, 0, 0], p0 + [0, 0, 0.03 * diag * k, 0], p0 + [0, 0, 0, 0.03 * diag * k]])
    kand = []
    for a in pick:
        p0 = np.array([0.0, math.radians(a), 0.0, 0.0])
        r1 = minimize(lambda p: -iou_p(p), p0, method='Nelder-Mead', options=dict(nm, initial_simplex=simplex(p0, 1.0)))
        p_g = r1.x
        lo = p_g - np.array([float(Rv['pf_tonk_kappa']), math.radians(float(Rv['pf_tonk_fi_grad'])), float(Rv['pf_tonk_tau']) * diag, float(Rv['pf_tonk_tau']) * diag])
        hi = p_g + (p_g - lo)

        def cena_ogr(p, lo=lo, hi=hi):
            return -J(p) + 1e3 * float(np.sum(np.maximum(lo - p, 0) + np.maximum(p - hi, 0)))
        r2 = minimize(cena_ogr, p_g, method='Nelder-Mead', options=dict(nm, initial_simplex=simplex(p_g, 0.4)))
        p_t = np.clip(r2.x, lo, hi)
        kand.append((J(p_t), p_t, -float(r1.fun), p_g))
    kand.sort(key=lambda a: -a[0])
    _j, p, iou_gr, p_gr = kand[0]
    dol, okf, dd, tol = steny_sovpadenie(fun_p(p), Qs, tols, dtW, ks, Rv, tol_px)
    return {'fun': fun_p(p), 'X': X, 'F': F, 'F_syroe': F0, 'iou_gr': round(iou_gr, 4), 'iou': round(iou_p(p), 4), 'steny': round(dol, 4), 'ok': okf, 'Qs': Qs, 'idx': _idx, 'ks': ks, 'dtW': dtW,
            'steny_gr': round(steny_p(p_gr), 4), 'p': [round(float(v), 4) for v in p], 'fit_f': fit_f, 'finfo': finfo, 'reshenie': 'podgonyaem' if dol >= float(Rv['pf_porog']) else 'bez_podgonki'}, {}


def pohozhest_priznaki(res, Rv):
    """три признака похожести ПОСЛЕ совмещения против независимой фигуры листа (совет 02.12, otvet-pohozhest.md; решений не меняет, веса S — по меткам глаза, здесь только признаки):
    iou — IoU залитых силуэтов (вектор против фигуры листа); bf_kontur — BF-score (F1 точности и полноты точек границы в полосе τ) наружного контура вектора против контура фигуры;
    bf_vnutr — доля длины ВНУТРЕННИХ стен вектора (дальше полутолщины + τ от наружного контура), лёгшая в полосу τ от стен фото (полноту по фото не берём: внутри листа мебель и размеры).
    τ = max(½ толщины стены по плану × масштаб, `pf_bf_tau_diag` · диагональ квартиры). → dict (доли 0–1, tau_px — в px листа)."""
    cv2 = _cv2()
    X, fun, ks, dtW = res['X'], res['fun'], res['ks'], res['dtW']
    h, w = dtW.shape
    s0 = float(res['fit_f']['scale_px_per_unit_cm'])
    ts = [float(t or 12.0) for (_A, _B, _L, t) in X['K'].values()]
    tau = max(0.5 * float(np.median(ts)) * X['s'], float(Rv['pf_bf_tau_diag']) * X['diag'])       # px листа
    tk = tau * ks
    Fs = cv2.resize((res['F'] > 0).astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST)
    Sv = (_sil_fun(X, fun, ks, (h, w), Rv) > 0).astype(np.uint8)
    inter, uni = float((Sv & Fs).sum()), float((Sv | Fs).sum())
    ker = np.ones((3, 3), np.uint8)
    Bv, Bf = Sv - cv2.erode(Sv, ker), Fs - cv2.erode(Fs, ker)
    out = {'iou': inter / max(uni, 1.0), 'tau_px': tau}
    if Bv.sum() and Bf.sum():
        dBv = cv2.distanceTransform(1 - Bv, cv2.DIST_L2, 3)
        dBf = cv2.distanceTransform(1 - Bf, cv2.DIST_L2, 3)
        P = float((dBf[Bv > 0] <= tk).mean())
        R = float((dBv[Bf > 0] <= tk).mean())
        out['bf_kontur'] = 2 * P * R / max(P + R, 1e-9)
    else:
        out['bf_kontur'] = 0.0
        dBv = None
    Qs, _idx, tols = _tochki_sten(X, max(2.0, 3.0 / ks))
    dol, okf, _d, _t = steny_sovpadenie(fun, Qs, tols, dtW, ks, Rv, tau)
    if dBv is not None:
        Pm = np.asarray(fun(Qs), float) * ks
        ix, iy = np.clip(np.round(Pm[:, 0]).astype(int), 0, w - 1), np.clip(np.round(Pm[:, 1]).astype(int), 0, h - 1)
        vnutr = dBv[iy, ix] > (0.5 * tols * ks + tk)
        out['bf_vnutr'] = float(okf[vnutr].mean()) if vnutr.any() else 1.0
        out['dolya_vnutr_sten'] = float(vnutr.mean())
    else:
        out['bf_vnutr'] = 0.0
        out['dolya_vnutr_sten'] = 0.0
    out['steny_tau'] = dol
    return out


def kontur(mask, n):
    """внешний контур маски, n точек равномерно по длине: [n,2] (x, y)."""
    cv2 = _cv2()
    cs, _h = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cs:
        return np.zeros((0, 2))
    c = max(cs, key=cv2.contourArea)[:, 0, :].astype(float)
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(np.vstack([c, c[:1]]), axis=0).T))]
    t = np.linspace(0, d[-1], n, endpoint=False)
    return np.stack([np.interp(t, d, np.r_[c[:, 0], c[0, 0]]), np.interp(t, d, np.r_[c[:, 1], c[0, 1]])], 1)


def _sc(pts, nr=5, nth=12):
    """дескрипторы shape context: лог-полярные гистограммы положения остальных точек, расстояния — в долях среднего."""
    d = pts[None, :, :] - pts[:, None, :]
    r = np.hypot(d[..., 0], d[..., 1])
    r = r / max(float(r.mean()), 1e-9)
    th = np.arctan2(d[..., 1], d[..., 0])
    rb = np.digitize(r, np.logspace(math.log10(0.125), math.log10(2.0), nr))        # 0..nr
    tb = np.floor((th + math.pi) / (2 * math.pi) * nth).astype(int) % nth
    n = len(pts)
    H = np.zeros((n, (nr + 1) * nth))
    for i in range(n):
        m = np.arange(n) != i
        np.add.at(H[i], rb[i][m] * nth + tb[i][m], 1.0)
    return H / np.maximum(H.sum(1, keepdims=True), 1e-9)


def _hi2(H1, H2):
    """стоимость χ² между наборами дескрипторов: [n1,n2]."""
    a, b = H1[:, None, :], H2[None, :, :]
    return 0.5 * (((a - b) ** 2) / (a + b + 1e-9)).sum(2)


def shape_context_tps(P_k, Q_k, diag, R, Pint=None, ink_pts=None):
    """контур плана P_k → контур листа Q_k: круги «пары по shape context (+ слабая близость) → гладкий TPS»; → f(x) для точек [n,2] (система плана → лист), info."""
    from scipy.interpolate import RBFInterpolator
    from scipy.optimize import linear_sum_assignment
    n = int(R['b_tochek'])
    glad = list(np.atleast_1d(R['b_gladkost']))
    cur = P_k.copy()
    f = None
    infoit = []
    for it in range(int(R['b_iter'])):
        Hp, Hq = _sc(cur, int(R['b_nr']), int(R['b_nth'])), _sc(Q_k, int(R['b_nr']), int(R['b_nth']))
        C = _hi2(Hp, Hq) + R['b_blizost'] * (np.hypot(*(cur[:, None, :] - Q_k[None, :, :]).transpose(2, 0, 1)) / diag) ** 2
        ri, ci = linear_sum_assignment(C)
        lam = glad[min(it, len(glad) - 1)]
        src, dst = P_k, Q_k[ci]
        if Pint is not None and len(Pint) and R.get('b_vnutri_px'):                  # внутренние стены: пары «точка плана (под текущим f) → ближайшее чернило» ближе b_vnutri_px — цена как у vetka_fit
            from scipy.spatial import cKDTree
            now = Pint if f is None else f(Pint / diag) * diag
            dd, jj = cKDTree(ink_pts).query(now)
            ok = dd <= float(R['b_vnutri_px'])
            src, dst = np.vstack([P_k, Pint[ok]]), np.vstack([Q_k[ci], ink_pts[jj[ok]]])
        f = RBFInterpolator(src / diag, dst / diag, kernel='thin_plate_spline', smoothing=lam, degree=1)
        cur = f(P_k / diag) * diag
        infoit.append({'stoimost': round(float(C[ri, ci].mean()), 4), 'sglazhivanie': lam, 'ostatok_px': round(float(np.hypot(*(cur - Q_k[ci]).T).mean()), 2)})
    return (lambda X: f(np.asarray(X, float) / diag) * diag), infoit


def cpd_nezhestkij(Y, X, diag, R):
    """CPD (Myronenko–Song 2010), нежёсткий: подвижное облако Y (точки стен плана) → неподвижное X (точки чернил); w — доля «лишних» точек X; beta, lam — гладкость.
    Координаты — в долях диагонали плана. → f(x) = x + Σ w_m·exp(−|x − y_m|²/2β²) (система плана → лист), info."""
    c0 = Y.mean(0)
    Yn, Xn = (Y - c0) / diag, (X - c0) / diag
    M, N = len(Yn), len(Xn)
    beta, lam, w = float(R['v_beta_dolya']), float(R['v_lambda']), float(R['v_w'])
    G = np.exp(-((Yn[:, None, :] - Yn[None, :, :]) ** 2).sum(2) / (2 * beta * beta))
    W = np.zeros((M, 2))
    T = Yn.copy()
    s2 = float(((Xn[None, :, :] - Yn[:, None, :]) ** 2).sum() / (2 * M * N))
    hist = []
    for it in range(int(R['v_iter'])):
        d2 = ((Xn[None, :, :] - T[:, None, :]) ** 2).sum(2)                         # [M,N]
        Pm = np.exp(-d2 / (2 * s2))
        c = (2 * math.pi * s2) * w / (1 - w) * M / N
        Pm = Pm / (Pm.sum(0, keepdims=True) + c)
        P1, Pt1, PX = Pm.sum(1), Pm.sum(0), Pm @ Xn
        A = np.diag(P1) @ G + (lam * s2 + float(R['v_ridge']) * float(P1.mean())) * np.eye(M)
        W = np.linalg.solve(A, PX - np.diag(P1) @ Yn)
        T = Yn + G @ W
        Np = float(P1.sum())
        s2n = float(((Xn ** 2).sum(1) @ Pt1 - 2 * np.trace((Pm @ Xn).T @ T) + (T ** 2).sum(1) @ P1) / (2 * Np))
        s2 = max(s2n, 1e-8)
        hist.append(round(math.sqrt(s2) * diag, 2))
    Wf = W.copy()

    def f(X_):
        X_ = (np.asarray(X_, float) - c0) / diag
        out = np.empty_like(X_)
        for i in range(0, len(X_), 4000):
            xi = X_[i:i + 4000]
            K = np.exp(-((xi[:, None, :] - Yn[None, :, :]) ** 2).sum(2) / (2 * beta * beta))
            out[i:i + 4000] = xi + K @ Wf
        return out * diag + c0
    return f, {'sigma_px': hist[-1], 'sigma_start_px': hist[0]}


def karta_polya(fun, shape, R, bb):
    """карта (система плана → лист) из функции f на грубой сетке; формат как у `karta` (для `primenit`, сторожей): + 'a' (узлы внутри рамки плана), 'b' = f(a)."""
    from scipy.ndimage import map_coordinates
    H, W = shape[:2]
    step = float(R['setka_px'])
    xs = np.linspace(0, W - 1, max(2, int(math.ceil((W - 1) / step)) + 1))
    ys = np.linspace(0, H - 1, max(2, int(math.ceil((H - 1) / step)) + 1))
    gx, gy = np.meshgrid(xs, ys)
    f = fun(np.stack([gx.ravel(), gy.ravel()], 1))
    fx, fy = f[:, 0].reshape(gx.shape), f[:, 1].reshape(gx.shape)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    cy, cx = yy * ((len(ys) - 1) / max(H - 1, 1)), xx * ((len(xs) - 1) / max(W - 1, 1))
    mapx = map_coordinates(fx, [cy, cx], order=1, mode='nearest').astype(np.float32)
    mapy = map_coordinates(fy, [cy, cx], order=1, mode='nearest').astype(np.float32)
    ins = (gx >= bb[0]) & (gx <= bb[2]) & (gy >= bb[1]) & (gy <= bb[3])
    a = np.stack([gx[ins], gy[ins]], 1)
    return {'a': a, 'b': np.stack([fx[ins], fy[ins]], 1), 'mapx': mapx, 'mapy': mapy, 'xs': xs, 'ys': ys, 'fx': fx, 'fy': fy}


def metriki_formy(g, ink, dt, P_plan, ink_pts, S_plan, S_list, kt, R):
    """похожесть формы целиком: доля точек стен на чернилах ≤ tol, chamfer в обе стороны (px, усечённый cap), IoU силуэтов (на выпрямленном листе; kt=None — до)."""
    from scipy.spatial import cKDTree
    cv2 = _cv2()
    tol, cap = float(R['forma_dolya_tol_px']), float(R['forma_cap_px'])
    Pm = P_plan if kt is None else obratno_na_list(kt, P_plan)
    H, W = dt.shape
    xi, yi = np.rint(Pm[:, 0]).astype(int), np.rint(Pm[:, 1]).astype(int)
    inb = (xi >= 0) & (xi < W) & (yi >= 0) & (yi < H)
    d = np.full(len(Pm), cap)
    d[inb] = np.minimum(dt[yi[inb], xi[inb]], cap)
    d2 = np.minimum(cKDTree(Pm).query(ink_pts)[0], cap)
    if kt is None:
        Sl = S_list
    else:
        Sl = cv2.remap(S_list, kt['mapx'], kt['mapy'], cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    inter, union = float(((Sl > 0) & (S_plan > 0)).sum()), float(((Sl > 0) | (S_plan > 0)).sum())
    return {'dolya': round(float((d <= tol).mean()), 4), 'chamfer_plan_list': round(float(d.mean()), 2), 'chamfer_list_plan': round(float(d2.mean()), 2), 'iou': round(inter / max(union, 1.0), 4)}


def forma_i_podtyanut(plan, g, fit, Rv=None, Rp=None, sheet=None, foto=False, rabota=None, zh1=None, plan1=None, metod='B', zamorozheny=()):
    """варианты Б (`metod='B'`: shape context + TPS) и В (`'V'`: CPD): форма листа целиком → карта f → лист заново → шаг 1 → сторожа. → тот же dict, что у `vypryamit_i_podtyanut`
    (+ info['metriki']: до/после доля на чернилах, chamfer в обе стороны, IoU)."""
    Rv = Rv or load_rules()
    P = _pod()
    Rp = Rp or P.load_rules()
    t0 = time.time()
    if plan1 is None or zh1 is None:
        plan1, zh1 = P.podtyanut(plan, g, fit, Rp, zamorozheny=zamorozheny, sheet=sheet)
    res = {'plan': plan1, 'zh': zh1, 'prinyato': False, 'prichina': None, 'plan1': plan1, 'zh1': zh1, 'plan2': None, 'zh2': None, 'g2': None, 'karta': None, 'info': {'metod': metod, 'foto': bool(foto)}}
    info = res['info']
    kl = {'B': 'vkl_forma_b', 'B2': 'vkl_forma_b2'}.get(metod, 'vkl_forma_v')
    if not Rv.get(kl):
        res['prichina'] = 'выключено'
        return res
    if Rv.get('tolko_foto_izgib') and not foto:
        res['prichina'] = 'нет признака фото/изгиб'
        return res
    cv2 = _cv2()
    Pp, _K, bb = tochki_plana(plan, fit, float(Rv['forma_shag_px']))
    diag = float(math.hypot(bb[2] - bb[0], bb[3] - bb[1]))
    ink = _inkmask(g)
    dt = P.ink_dt(g)
    ink_pts = tochki_chernil(ink, bb, float(Rv['forma_okno_dolya']), maxn=int(Rv['forma_chernil_max']))
    S_plan = silhuet_plana(plan, fit, g.shape, Rv)
    S_list = silhuet_lista(ink, S_plan, bb, Rv)
    m0 = metriki_formy(g, ink, dt, Pp, ink_pts, S_plan, S_list, None, Rv)
    info['metriki_do'] = m0
    if len(ink_pts) < 50 or S_list.sum() < 100:
        res['prichina'] = 'на листе не нашли форму (чернил %d, силуэт %d px)' % (len(ink_pts), int(S_list.sum()))
        return res
    if metod == 'B':
        n = int(Rv['b_tochek'])
        Pk, Qk = kontur(S_plan, n), kontur(S_list, n)
        if len(Pk) < n or len(Qk) < n:
            res['prichina'] = 'нет контура силуэта'
            return res
        fun, itinfo = shape_context_tps(Pk, Qk, diag, Rv, Pp[::max(1, len(Pp) // 400)], ink_pts)
        info['it'] = itinfo
    elif metod == 'B2':
        fun, itinfo = ugly_stiki_tps(plan, g, fit, ink, S_plan, Rv)
        info['it'] = itinfo
        if fun is None:
            res['prichina'] = 'Б2: ' + str(itinfo.get('prichina'))
            return res
    else:
        sub = Pp[np.linspace(0, len(Pp) - 1, min(len(Pp), int(Rv['v_tochek_plan']))).astype(int)]
        fun, itinfo = cpd_nezhestkij(sub, ink_pts, diag, Rv)
        info['it'] = itinfo
    kt = karta_polya(fun, g.shape, Rv, bb)
    res['karta'] = kt
    m1 = metriki_formy(g, ink, dt, Pp, ink_pts, S_plan, S_list, kt, Rv)
    info['metriki_posle'] = m1
    op = {'plan_bbox': bb}
    pr = predely_karty(kt, op, dict(Rv, predel_masshtab=Rv['forma_predel_masshtab'], predel_povorot_grad=Rv['forma_predel_povorot_grad'], predel_anizotropiya=Rv['forma_predel_anizotropiya']), srednee=True)
    info['predely'] = pr
    g2 = primenit(g, kt, Rv['fon_ostalnoe'])
    res['g2'] = g2
    if not pr['ok']:
        res['prichina'] = 'сторож отображения: ' + pr['prichina']
        return res
    ok_iou = m1['iou'] >= m0['iou'] + Rv['forma_prirost_iou']
    ok_dolya = m1['dolya'] >= m0['dolya'] - Rv['forma_dolya_dopusk']
    ok_cham = m1['chamfer_plan_list'] <= m0['chamfer_plan_list'] + Rv['forma_chamfer_dopusk'] and m1['chamfer_list_plan'] <= m0['chamfer_list_plan'] + Rv['forma_chamfer_dopusk']
    if not (ok_iou and ok_dolya and ok_cham):
        res['prichina'] = 'форма не стала заметно похожей: IoU %.3f → %.3f (нужно +%.2f), доля на чернилах %.3f → %.3f, chamfer план→лист %.2f → %.2f, лист→план %.2f → %.2f' % (m0['iou'], m1['iou'], Rv['forma_prirost_iou'], m0['dolya'], m1['dolya'], m0['chamfer_plan_list'], m1['chamfer_plan_list'], m0['chamfer_list_plan'], m1['chamfer_list_plan'])
        return res
    rab = Path(rabota) if rabota else Path(tempfile.mkdtemp(prefix='vypr-'))
    rab.mkdir(parents=True, exist_ok=True)
    sheet2 = str(rab / ('list-%s.png' % metod))
    cv2.imwrite(sheet2, g2)
    d2 = dolya_na_chernilah(plan, g2, fit)
    fit2 = dict(fit, inliers_share_le_3px=round(d2, 4)) if d2 is not None else fit
    info['dolya_fit_posle'] = None if d2 is None else round(d2, 4)
    plan2, zh2 = P.podtyanut(plan, g2, fit2, Rp, zamorozheny=zamorozheny, sheet=sheet2)
    res.update(plan2=plan2, zh2=zh2)
    s1, s2 = svoi_na_linii(zh1['steny'], Rv), svoi_na_linii(zh2['steny'], Rv)
    info['svoih'] = [len(s1), len(s2)]
    info['forma_narusheno'] = [_forma_n(zh1), _forma_n(zh2)]
    info['sek'] = round(time.time() - t0, 1)
    if Rv.get('svoih_ne_huzhe') and (s1 - s2):
        res['prichina'] = 'хуже по своей линии: ушли %s' % ', '.join(sorted(str(k[1]) for k in (s1 - s2)))
        return res
    if Rv.get('forma_nol') and _forma_n(zh2) > _forma_n(zh1):
        res['prichina'] = 'нарушений формы стало больше: %d → %d' % (_forma_n(zh1), _forma_n(zh2))
        return res
    res.update(plan=plan2, zh=zh2, prinyato=True)
    return res


# ---------- поиск формы плана на листе: повороты, подобие, гомография (T-20261202-4, rab-1 router; план § 17 п. 1) ----------

def _rot(phi):
    c, s = math.cos(phi), math.sin(phi)
    return np.array([[c, -s], [s, c]])


def _sim(Q, c, p):
    """подобие поверх привязки: p = (ln κ, φ рад, τx, τy) вокруг центра c."""
    return math.exp(p[0]) * (np.asarray(Q, float) - c) @ _rot(p[1]).T + c + np.array([p[2], p[3]])


def _gom(Q, c1, diag, h):
    """гомография в долях диагонали вокруг c1: h = (h11−1, h12, h13, h21, h22−1, h23, h31, h32); знаменатель не ниже 0,3 (за краем листа не уходит в ноль)."""
    u = (np.asarray(Q, float) - c1) / diag
    w = np.clip(1.0 + h[6] * u[:, 0] + h[7] * u[:, 1], 0.3, None)
    x = ((1.0 + h[0]) * u[:, 0] + h[1] * u[:, 1] + h[2]) / w
    y = (h[3] * u[:, 0] + (1.0 + h[4]) * u[:, 1] + h[5]) / w
    return c1 + diag * np.stack([x, y], 1)


def _d_dt(dt, P, cap):
    """расстояние до чернил в точках P (билинейно); вне листа — cap."""
    from scipy.ndimage import map_coordinates
    H, W = dt.shape
    d = map_coordinates(dt, [P[:, 1], P[:, 0]], order=1, mode='nearest')
    out = (P[:, 0] < 0) | (P[:, 0] > W - 1) | (P[:, 1] < 0) | (P[:, 1] > H - 1)
    return np.where(out, cap, d)


def _cena(dt, P, cap):
    return float(np.mean(_d_dt(dt, P, cap)))                    # dt здесь — карта цены, cap — цена вне листа


def _kontekst_poiska(plan, g, fit, Rv):
    """всё, что не зависит от кандидата: точки стен плана (px по привязке), концы стен, чернила, DT, облако чернил."""
    P = _pod()
    TL = _tl()
    topx, s = TL.to_px_fn(fit)
    Qf, K, bb = tochki_plana(plan, fit, float(Rv['forma_shag_px']))
    ink = _inkmask(g)
    dt = P.ink_dt(g)
    ink_pts = tochki_chernil(ink, bb, float(Rv['forma_okno_dolya']) * 3, maxn=int(Rv['forma_chernil_max']))
    cap = float(Rv['poisk_cap_px'])
    hw = float(Rv['poisk_glubina_px'])
    sd = _cv2().distanceTransform(ink.astype(np.uint8), _cv2().DIST_L2, 3)
    cm = cap * np.tanh(dt / cap) + float(Rv['poisk_glubina_ves']) * (1.0 - np.minimum(sd, hw) / hw)       # цена поиска: усечённое расстояние до чернил + штраф у края полосы (середина толстой линии — минимум, плоская «долина» не гуляет)
    return {'Qf': Qf, 'K': K, 'bb': bb, 's': float(s), 'ink': ink, 'dt': dt, 'cm': cm.astype(np.float32), 'ink_pts': ink_pts, 'shape': g.shape,
            'diag': float(math.hypot(bb[2] - bb[0], bb[3] - bb[1])), 'c': Qf.mean(0)}


def metriki_karty(fun, X, Rv):
    """похожесть формы целиком при отображении fun (система плана по привязке → px исходного листа): доля стен на чернилах ≤ 3 px, chamfer в обе стороны (усечённый), IoU силуэтов.
    Силуэт плана — стены по отображённым осям и толщине × местный масштаб (закрытие → заливка), силуэт листа — как у Б (`silhuet_lista` вокруг силуэта плана)."""
    from scipy.spatial import cKDTree
    cv2 = _cv2()
    cap, tol = float(Rv['forma_cap_px']), float(Rv['forma_dolya_tol_px'])
    Pm = fun(X['Qf'])
    d = _d_dt(X['dt'], Pm, cap)
    d2 = np.minimum(cKDTree(Pm).query(X['ink_pts'])[0], cap) if len(X['ink_pts']) else np.zeros(1)
    m = np.zeros(X['shape'][:2], np.uint8)
    for _k, (A, B, L, t) in X['K'].items():
        Lpx = float(np.hypot(*(B - A)))
        n = max(2, int(Lpx / 15.0) + 1)
        pts = fun(A + (B - A) * np.linspace(0, 1, n)[:, None])
        sc = float(np.hypot(*np.diff(pts, axis=0).T).sum()) / max(Lpx, 1e-6)
        cv2.polylines(m, [np.round(pts).astype(np.int32)], False, 1, max(2, int(round((t or 12.0) * X['s'] * sc))))
    k = max(5, int(Rv['forma_zakrytie_dolya'] * X['diag']) | 1)
    S_plan = _zalit(m, k)
    ys, xs = np.nonzero(S_plan)
    if not len(xs):
        return {'dolya': 0.0, 'chamfer_plan_list': cap, 'chamfer_list_plan': cap, 'iou': 0.0}
    bbm = (float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max()))
    S_list = silhuet_lista(X['ink'], S_plan, bbm, Rv)
    inter, union = float(((S_list > 0) & (S_plan > 0)).sum()), float(((S_list > 0) | (S_plan > 0)).sum())
    return {'dolya': round(float((d <= tol).mean()), 4), 'chamfer_plan_list': round(float(d.mean()), 2), 'chamfer_list_plan': round(float(d2.mean()), 2), 'iou': round(inter / max(union, 1.0), 4)}


def _ball(m, Rv):
    """одно число «похожести» для выбора между кандидатами: IoU минус вес × (chamfer в обе стороны)."""
    return m['iou'] - float(Rv['poisk_ves_chamfer']) * (m['chamfer_plan_list'] + m['chamfer_list_plan'])


def _homografiya(fun, bb):
    """3×3 по отображению fun на сетке 3×3 рамки плана (композиция подобия и гомографии — точная гомография)."""
    cv2 = _cv2()
    xs, ys = np.linspace(bb[0], bb[2], 3), np.linspace(bb[1], bb[3], 3)
    src = np.array([[x, y] for y in ys for x in xs], float)
    Hm, _ = cv2.findHomography(src, fun(src), 0)
    return Hm


def _fun_H(Hm):
    Hm = np.asarray(Hm, float)

    def f(Q):
        Q = np.asarray(Q, float).reshape(-1, 2)
        w = np.clip(Q[:, 0] * Hm[2, 0] + Q[:, 1] * Hm[2, 1] + Hm[2, 2], 0.3, None)
        return np.stack([(Q[:, 0] * Hm[0, 0] + Q[:, 1] * Hm[0, 1] + Hm[0, 2]) / w, (Q[:, 0] * Hm[1, 0] + Q[:, 1] * Hm[1, 1] + Hm[1, 2]) / w], 1)
    return f


def _proverki_gom(c1, diag, h, Q1, Rv):
    """перспектива и площадь: знаменатель по рамке плана не меняется больше чем в poisk_persp_max раз, площадь рамки — в [min, max]."""
    xs, ys = Q1[:, 0], Q1[:, 1]
    cor = np.array([[xs.min(), ys.min()], [xs.max(), ys.min()], [xs.max(), ys.max()], [xs.min(), ys.max()]])
    u = (cor - c1) / diag
    w = 1.0 + h[6] * u[:, 0] + h[7] * u[:, 1]
    if w.min() <= 0.3 or w.max() / w.min() > float(Rv['poisk_persp_max']):
        return 'перспектива: знаменатель %.2f…%.2f' % (w.min(), w.max())
    q = _gom(cor, c1, diag, h)

    def pl(a):
        return 0.5 * abs(float(np.dot(a[:, 0], np.roll(a[:, 1], -1)) - np.dot(a[:, 1], np.roll(a[:, 0], -1))))
    r = pl(q) / max(pl(cor), 1e-9)
    lo, hi = Rv['poisk_ploshchad']
    if not (lo <= r <= hi):
        return 'площадь рамки плана ×%.2f вне [%.2f, %.2f]' % (r, lo, hi)
    return None


def poisk_formy(plan, g, fit, Rv=None, Pn=None):
    """поиск формы плана на листе (план § 17 п. 1): старты по повороту 0/90/180/270° (зеркало — только как в fit.flipy), масштаб по fit, по площадям комнат и по рамке чернил, центр — fit и рамка чернил;
    на каждом старте подобие (Нелдер–Мид по chamfer), затем гомография (8 чисел, scipy least_squares, ограничения наклона и площади); выбор — IoU силуэтов и chamfer в обе стороны (`metriki_karty`).
    → fit2 (dict: fit + 'gomografiya' 3×3 «система плана по привязке → px листа», 'podobie', 'poisk' с числами) или None, если заметно лучше исходного fit не вышло (причина — `poisk_formy.prichina`).
    Выключатель `vkl_poisk_formy` проверяет вызывающий (функция — мерка, как остальные варианты)."""
    from scipy.optimize import least_squares, minimize
    Rv = Rv or load_rules()
    poisk_formy.prichina = None
    X = _kontekst_poiska(plan, g, fit, Rv)
    Qf, dt, diag, c = X['Qf'], X['dt'], X['diag'], X['c']
    cap = float(Rv["poisk_cap_px"])
    cm, cout = X["cm"], float(Rv["poisk_cap_px"]) + float(Rv["poisk_glubina_ves"])
    if len(Qf) < 20 or len(X['ink_pts']) < 50:
        poisk_formy.prichina = 'мало точек: плана %d, чернил %d' % (len(Qf), len(X['ink_pts']))
        return None
    H_, W_ = g.shape[:2]
    ys, xs = np.nonzero(X['ink'])
    ib = (np.percentile(xs, 0.5), np.percentile(ys, 0.5), np.percentile(xs, 99.5), np.percentile(ys, 99.5))
    ci = np.array([(ib[0] + ib[2]) / 2, (ib[1] + ib[3]) / 2])
    # масштабы-кандидаты
    s_fit = float(fit['scale_px_per_unit_cm'])
    kap0 = {1.0}
    try:
        import podgonka
        m2 = podgonka.summa_komnat_m2(plan)
        cv2 = _cv2()
        sil = _zalit(X['ink'].astype(np.uint8), max(5, int(0.03 * math.hypot(W_, H_)) | 1))
        a_px = float(sil.sum())
        if m2 and 0.02 * H_ * W_ < a_px < 0.9 * H_ * W_:
            kap0.add(math.sqrt(a_px / (m2 * 1e4)) / s_fit)
    except Exception:
        pass
    m0 = metriki_karty(lambda Q: np.asarray(Q, float), X, Rv)
    cands = []
    for phi_g in Rv['poisk_fi_start_grad']:
        phi = math.radians(phi_g)
        Qr = (Qf - c) @ _rot(phi).T
        bw, bh = np.ptp(Qr[:, 0]), np.ptp(Qr[:, 1])
        kb = min((ib[2] - ib[0]) / max(bw, 1e-6), (ib[3] - ib[1]) / max(bh, 1e-6))
        kaps = sorted({round(k * f, 4) for k in (kap0 | {kb}) for f in Rv['poisk_masshtab_mnozh']})
        stp = float(Rv['poisk_setka_dolya']) * diag
        nn = int(Rv['poisk_setka_n'])
        grid = []
        for cen in (c, ci):
            for k in kaps:
                for ix in range(-nn, nn + 1):
                    for iy in range(-nn, nn + 1):
                        p = np.array([math.log(k), phi, cen[0] - c[0] + ix * stp, cen[1] - c[1] + iy * stp])
                        grid.append((_cena(cm, _sim(Qf, c, p), cout), p))
        grid.sort(key=lambda a: a[0])
        pick = []
        for cs, p in grid:
            if all(abs(p[0] - q[0]) > 0.05 or np.hypot(p[2] - q[2], p[3] - q[3]) > 0.05 * diag for q in pick):
                pick.append(p)
            if len(pick) >= int(Rv['poisk_starty_na_ugol']):
                break
        for p0 in pick:
            r = minimize(lambda p: _cena(cm, _sim(Qf, c, p), cout), p0, method='Nelder-Mead',
                         options={'maxiter': int(Rv['poisk_nm_iter']), 'xatol': 1e-3, 'fatol': 1e-3,
                                  'initial_simplex': np.array([p0, p0 + [0.04, 0, 0, 0], p0 + [0, 0.03, 0, 0], p0 + [0, 0, 0.02 * diag, 0], p0 + [0, 0, 0, 0.02 * diag]])})
            cands.append((float(r.fun), r.x, phi_g))
    cands.sort(key=lambda a: a[0])
    uniq = []                                                       # разные «бассейны», а не десять копий одного: иначе лучший по форме остаётся за бортом (находка: сдвиг листа на 8 px)
    for cs, p, phi_g in cands:
        if all(abs(p[0] - q[1][0]) > 0.03 or abs(p[1] - q[1][1]) > math.radians(1.5) or np.hypot(p[2] - q[1][2], p[3] - q[1][3]) > 0.03 * diag for q in uniq):
            uniq.append((cs, p, phi_g))
    cands = uniq
    # гомография и оценка — для лучших по цене подобия (не больше poisk_kandidatov)
    itog = []
    N = len(Qf)
    lam = float(Rv['poisk_lam'])
    for cs, p, phi_g in cands[:int(Rv['poisk_kandidatov'])]:
        Q1 = _sim(Qf, c, p)
        c1 = Q1.mean(0)
        podobie = {'kappa': round(math.exp(p[0]), 4), 'phi_grad': round(math.degrees(p[1]), 2), 'tau_px': [round(float(p[2]), 1), round(float(p[3]), 1)], 'start_phi': phi_g, 'cena_podobiya': round(cs, 3)}
        variants = [('podobie', lambda Q, p=p: _sim(Q, c, p), None)]

        def res(h, Q1=Q1, c1=c1):
            d = _d_dt(cm, _gom(Q1, c1, diag, h), cout)
            return np.concatenate([d / math.sqrt(N), lam * h])
        lim = np.array([0.35] * 6 + [float(Rv['poisk_persp_lim'])] * 2)
        try:
            sol = least_squares(res, np.zeros(8), bounds=(-lim, lim), loss='soft_l1', f_scale=cap / 3.0 / math.sqrt(N), max_nfev=int(Rv['poisk_lsq_nfev']))
            h = sol.x
            bad = _proverki_gom(c1, diag, h, Q1, Rv)
            if bad is None:
                variants.append(('gomografiya', lambda Q, p=p, c1=c1, h=h: _gom(_sim(Q, c, p), c1, diag, h), h))
            else:
                podobie['gomografiya_otkaz'] = bad
        except Exception as e:                                       # вырожденный кандидат — только подобие
            podobie['gomografiya_otkaz'] = 'least_squares: %s' % e
        for tip, fun, h in variants:
            m = metriki_karty(fun, X, Rv)
            itog.append({'tip': tip, 'fun': fun, 'm': m, 'ball': _ball(m, Rv), 'podobie': podobie, 'h': None if h is None else [round(float(v), 4) for v in h]})
    if not itog:
        poisk_formy.prichina = 'нет кандидатов'
        return None
    b0 = _ball(m0, Rv)
    itog.sort(key=lambda a: -a['ball'])
    best = itog[0]
    for a in itog[1:]:                                              # из почти равных — простейший (подобие)
        if a['tip'] == 'podobie' and a['ball'] >= best['ball'] - float(Rv['poisk_prosto_dopusk']) and best['tip'] != 'podobie':
            best = a
            break
    m1 = best['m']
    info = {'metriki_do': m0, 'metriki_posle': m1, 'ball_do': round(b0, 4), 'ball_posle': round(best['ball'], 4), 'tip': best['tip'], 'podobie': best['podobie'], 'h': best['h'],
            'kandidaty': [{'tip': a['tip'], 'ball': round(a['ball'], 4), 'iou': a['m']['iou'], 'dolya': a['m']['dolya'], 'pl': a['m']['chamfer_plan_list'], 'lp': a['m']['chamfer_list_plan'], 'phi': a['podobie']['start_phi']} for a in itog[:8]]}
    ok_ball = best['ball'] >= b0 + float(Rv['poisk_prirost_ball'])
    ok_dolya = m1['dolya'] >= m0['dolya'] - float(Rv['forma_dolya_dopusk'])
    ok_cham = m1['chamfer_plan_list'] <= m0['chamfer_plan_list'] + float(Rv['poisk_chamfer_dopusk']) and m1['chamfer_list_plan'] <= m0['chamfer_list_plan'] + float(Rv['poisk_chamfer_dopusk'])
    if not (ok_ball and ok_dolya and ok_cham):
        poisk_formy.prichina = 'заметно лучше исходного fit не вышло: балл %.3f → %.3f (нужно +%.2f), IoU %.3f → %.3f, доля %.3f → %.3f, chamfer %.2f/%.2f → %.2f/%.2f' % (
            b0, best['ball'], Rv['poisk_prirost_ball'], m0['iou'], m1['iou'], m0['dolya'], m1['dolya'], m0['chamfer_plan_list'], m0['chamfer_list_plan'], m1['chamfer_plan_list'], m1['chamfer_list_plan'])
        poisk_formy.info = info
        return None
    Hm = _homografiya(best['fun'], X['bb'])
    aniz = anizotropiya(Hm, X['bb'])
    info['anizotropiya'] = round(aniz, 3)
    if best['ball'] < float(Rv.get('poisk_ball_min', 0.0)) or aniz > float(Rv.get('poisk_anizotropiya_max', 1e9)):
        # «лучше исходного» — не значит «хорошо» (T-20261202-6, живое 5c2F44 коллаж с фото дома: исходная привязка вдвое крупнее листа, поиск вытянул план по высоте в 1,5 раза,
        # балл 0,09, подтяжка «весь план мимо листа»). Нет нормального результата — не брать: всё как до поиска.
        poisk_formy.prichina = 'найденное положение слабое: балл %.3f (нужно ≥ %.2f), вытянутость %.2f (нужно ≤ %.2f) — не берём' % (
            best['ball'], float(Rv.get('poisk_ball_min', 0.0)), aniz, float(Rv.get('poisk_anizotropiya_max', 1e9)))
        poisk_formy.info = info
        return None
    poisk_formy.info = info
    return dict(fit, gomografiya=[[float(v) for v in row] for row in Hm], podobie=best['podobie'], poisk=info)


poisk_formy.prichina = None
poisk_formy.info = None


def anizotropiya(Hm, bb) -> float:
    """вытянутость гомографии в центре листа: отношение сингулярных чисел её локальной аффинной части (1 — подобие; скан листа ≈ 1,0–1,1; живое 5c2F44 с неверным поиском — 1,4–1,5)."""
    H = np.asarray(Hm, float)
    cx, cy = (bb[0] + bb[2]) / 2.0, (bb[1] + bb[3]) / 2.0

    def pr(x, y):
        v = H @ np.array([x, y, 1.0])
        return v[:2] / v[2]
    J = np.stack([(pr(cx + 1.0, cy) - pr(cx - 1.0, cy)) / 2.0, (pr(cx, cy + 1.0) - pr(cx, cy - 1.0)) / 2.0], axis=1)
    s = np.linalg.svd(J, compute_uv=False)
    return float(s[0] / max(float(s[1]), 1e-12))


def list_po_fit2(g, fit2, Rv):
    """лист заново по найденной гомографии: система плана (по привязке) → исходный лист; → (g2, karta, fun). Точки плана по fit2 лежат на чернилах g2."""
    fun = _fun_H(fit2['gomografiya'])
    sh = fit2['sheet_px'] if fit2.get('sheet_px') else None
    bb = (0.0, 0.0, float(g.shape[1]), float(g.shape[0]))
    kt = karta_polya(fun, g.shape, Rv, bb)
    return primenit(g, kt, Rv['fon_ostalnoe']), kt, fun


# ---------- Б2: пары по углам и стыкам плана (T-20261202-4, дополнение директора; владелец TG 3374 «считать форму на листе верной и гнуть план под неё») ----------

def uzly_plana(plan, fit, Rv):
    """узлы плана в px по привязке: концы стен, слитые в пределах b2_stik_cm, плюс примыкание конца стены к середине другой (Т-стык).
    → [{'p': [x,y], 'inc': [(ключ стены, конец 0/1/None, единичный вектор от узла вдоль стены, доступная длина px)], 'ugol': bool (угол: есть две стены под ≥ b2_ugol_min_grad), 't_px': средняя толщина}]."""
    TL = _tl()
    topx, s = TL.to_px_fn(fit)
    K = _koncy(plan, topx)
    tol = float(Rv['b2_stik_cm']) * s
    ends = []
    for k, (A, B, L, t) in K.items():
        ends.append((A, k, 0))
        ends.append((B, k, 1))
    par = list(range(len(ends)))

    def fnd(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i
    for i in range(len(ends)):
        for j in range(i + 1, len(ends)):
            if float(np.hypot(*(ends[i][0] - ends[j][0]))) <= tol:
                par[fnd(i)] = fnd(j)
    gr = {}
    for i in range(len(ends)):
        gr.setdefault(fnd(i), []).append(i)
    nodes = []
    smin = math.sin(math.radians(float(Rv['b2_ugol_min_grad'])))
    for mem in gr.values():
        p = np.mean([ends[i][0] for i in mem], 0)
        inc, have = [], set()
        for i in mem:
            _pt, k, e = ends[i]
            A, B, L, t = K[k]
            other = B if e == 0 else A
            dv = other - p
            n = float(np.hypot(*dv))
            if n > 1e-6:
                inc.append((k, e, dv / n, n))
                have.add(k)
        for k, (A, B, L, t) in K.items():
            if k in have:
                continue
            ab = B - A
            n2 = float(ab @ ab)
            if n2 < 1e-6:
                continue
            tt = float((p - A) @ ab / n2)
            if 0.02 < tt < 0.98 and float(np.hypot(*(A + ab * tt - p))) <= tol:
                n = math.sqrt(n2)
                inc.append((k, None, ab / n, tt * n))
                inc.append((k, None, -ab / n, (1 - tt) * n))
        ugol = any(abs(a[2][0] * b[2][1] - a[2][1] * b[2][0]) >= smin for ia, a in enumerate(inc) for b in inc[ia + 1:])
        tpx = float(np.mean([K[k][3] for k, *_r in inc])) * s if inc else 0.0
        nodes.append({'p': p, 'inc': inc, 'ugol': bool(ugol), 't_px': tpx})
    ks = list(K)                                                   # пересечения стен насквозь (крест без общего конца)
    for ia, ka in enumerate(ks):
        A1, B1 = K[ka][0], K[ka][1]
        d1 = B1 - A1
        for kb in ks[ia + 1:]:
            A2, B2 = K[kb][0], K[kb][1]
            d2 = B2 - A2
            den = d1[0] * d2[1] - d1[1] * d2[0]
            if abs(den) < 1e-9:
                continue
            dA = A2 - A1
            t1 = (dA[0] * d2[1] - dA[1] * d2[0]) / den
            t2 = (dA[0] * d1[1] - dA[1] * d1[0]) / den
            if not (0.02 < t1 < 0.98 and 0.02 < t2 < 0.98):
                continue
            p = A1 + d1 * t1
            if any(float(np.hypot(*(p - nd['p']))) <= tol for nd in nodes):
                continue
            n1, n2_ = float(np.hypot(*d1)), float(np.hypot(*d2))
            inc = [(ka, None, d1 / n1, t1 * n1), (ka, None, -d1 / n1, (1 - t1) * n1), (kb, None, d2 / n2_, t2 * n2_), (kb, None, -d2 / n2_, (1 - t2) * n2_)]
            nodes.append({'p': p, 'inc': inc, 'ugol': abs(den) / (n1 * n2_) >= smin, 't_px': float(np.mean([K[ka][3], K[kb][3]])) * s})
    return nodes


def _utochnit_uzel(node, blur, r_px, luch_px, lam_pr=0.15):
    """положение узла на листе: сдвиг, при котором оси стен, сходящихся в узле (звезда), ложатся на середину чернильных полос; → (сдвиг, значение, второй максимум вдали от первого)."""
    from scipy.ndimage import map_coordinates
    rel = []
    for _k, _e, dv, Lpx in node['inc']:
        ts = np.arange(4.0, min(luch_px, 0.6 * Lpx) + 1e-6, 2.0)
        if len(ts):
            rel.append(dv[None, :] * ts[:, None])
    if not rel:
        return None
    rel = np.concatenate(rel)
    st = 1.5
    o = np.arange(-r_px, r_px + 1e-6, st)
    ox, oy = np.meshgrid(o, o)
    off = np.stack([ox.ravel(), oy.ravel()], 1)
    pos = node['p'][None, None, :] + off[:, None, :] + rel[None, :, :]
    v = map_coordinates(blur, [pos[..., 1].ravel(), pos[..., 0].ravel()], order=1, mode='constant', cval=0.0).reshape(len(off), len(rel)).mean(1)
    v = v - lam_pr * np.hypot(*off.T) / max(r_px, 1e-6)                # слабое предпочтение ближайшего: там, где чернил много везде, узел остаётся у привязки
    i = int(np.argmax(v))
    near = np.hypot(*(off - off[i]).T) <= 5.0
    plato = near & (v >= v[i] - 0.02)                                 # толстая полоса: берём середину площадки, а не случайный край
    far = ~near
    v2 = float(v[far].max()) if far.any() else 0.0
    return off[plato].mean(0), float(v[i]), v2


def _poryadok_ok(src, dst, ordr, orient0):
    """порядок обхода контура: найденные углы в порядке контура плана образуют простой многоугольник того же направления обхода (без перестановок)."""
    if len(ordr) < 4:
        return True
    from shapely.geometry import Polygon
    pg = Polygon([tuple(dst[i]) for i in ordr])
    if not pg.is_valid:
        return False
    a = 0.5 * float(sum(dst[ordr[i]][0] * dst[ordr[(i + 1) % len(ordr)]][1] - dst[ordr[(i + 1) % len(ordr)]][0] * dst[ordr[i]][1] for i in range(len(ordr))))
    return a * orient0 > 0


def ugly_stiki_tps(plan, g, fit, ink, S_plan, Rv):
    """Б2: пары «угол/стык плана → найденный угол/стык на листе» вместо равномерных точек силуэта. Узел плана ищется на листе в окне b2_radius_dolya·диагональ вокруг положения по привязке:
    звезда осей сходящихся стен ложится на середину чернильных полос (размытие под толщину стен), берётся, если плотность ≥ b2_plotnost_min и максимум единственный (второй вдали ≤ первый − b2_unikalnost).
    Часть силуэта листа, которой нет в плане (балкон, шахта вне комнат плана), пар не даёт — пары исходят из узлов плана. Порядок: углы наружного контура плана (узлы у контура силуэта) в порядке обхода дают
    простой многоугольник того же направления; нарушившие порядок снимаются по одному (наибольший выброс от медианы соседей). Стены между найденными концами — прямые (промежуточные точки на линейной интерполяции сдвигов концов);
    TPS (thin plate, сильная гладкость b2_gladkost) — только по этим парам и 4 углам листа с нулевым сдвигом. → (f(Q): система плана → лист | None, info)."""
    from scipy.interpolate import RBFInterpolator
    cv2 = _cv2()
    TL = _tl()
    topx, s = TL.to_px_fn(fit)
    Pp, K, bb = tochki_plana(plan, fit, float(Rv['forma_shag_px']))
    diag = float(math.hypot(bb[2] - bb[0], bb[3] - bb[1]))
    nodes = [nd for nd in uzly_plana(plan, fit, Rv) if nd['ugol']]
    info = {'uglov_v_plane': len(nodes)}
    if len(nodes) < int(Rv['b2_par_min']):
        info['prichina'] = 'в плане мало углов/стыков: %d' % len(nodes)
        return None, info
    dt = _pod().ink_dt(g)
    hw = float(Rv['b2_glubina_px'])
    sd = cv2.distanceTransform(ink.astype(np.uint8), cv2.DIST_L2, 3)                 # глубина внутри чернил: середина толстой полосы ценится выше края
    sc_map = (np.exp(-(np.minimum(dt, 60.0) / float(Rv['b2_sigma_px'])) ** 2) * (1.0 + 0.5 * np.minimum(sd, hw) / hw) / 1.5).astype(np.float32)   # ≤ 1; спад с расстоянием до чернил — не зависит от толщины линии на фото
    r_px = float(Rv['b2_radius_dolya']) * diag
    found = {}
    diag_l = []
    info['uzly'] = diag_l
    for i, nd in enumerate(nodes):
        r = _utochnit_uzel(nd, sc_map, r_px, float(Rv["b2_luch_px"]), float(Rv["b2_prior"]))
        if r is None:
            continue
        off, v1, v2 = r
        diag_l.append([i, [round(float(nd['p'][0])), round(float(nd['p'][1]))], round(v1, 2), round(v2, 2), [float(off[0]), float(off[1])]])
        if v1 >= float(Rv['b2_plotnost_min']) and v1 - v2 >= float(Rv['b2_unikalnost']):
            found[i] = off
    info['naideno'] = len(found)
    if len(found) < int(Rv['b2_par_min']) or len(found) < float(Rv['b2_dolya_min']) * len(nodes):
        info['prichina'] = 'на листе найдено %d из %d углов/стыков' % (len(found), len(nodes))
        return None, info
    idx = sorted(found)
    # выбросы: сдвиг пары сильно отличается от медианы ближайших пар
    P0 = np.array([nodes[i]['p'] for i in idx])
    T0 = np.array([found[i] for i in idx])
    keep = np.ones(len(idx), bool)
    for _ in range(3):
        for a in range(len(idx)):
            if not keep[a]:
                continue
            dd = np.hypot(*(P0 - P0[a]).T)
            nb = [b for b in np.argsort(dd) if b != a and keep[b]][:5]
            if len(nb) >= 3 and float(np.hypot(*(T0[a] - np.median(T0[nb], 0)))) > float(Rv['b2_vybros_px']):
                keep[a] = False
    # порядок обхода контура
    cont = kontur(S_plan, 400)
    outer = []
    if len(cont):
        for a in range(len(idx)):
            if keep[a]:
                dc = np.hypot(*(cont - P0[a]).T)
                if float(dc.min()) <= float(Rv['b2_kontur_dolya']) * diag:
                    outer.append((int(np.argmin(dc)), a))
    outer.sort()
    ordr = [a for _p, a in outer]
    dst = P0 + T0
    orient0 = 0.0
    if len(ordr) >= 4:
        orient0 = 0.5 * float(sum(P0[ordr[i]][0] * P0[ordr[(i + 1) % len(ordr)]][1] - P0[ordr[(i + 1) % len(ordr)]][0] * P0[ordr[i]][1] for i in range(len(ordr))))
        orient0 = 1.0 if orient0 > 0 else -1.0
    snyato = 0
    while len(ordr) >= 4 and not _poryadok_ok(P0, dst, ordr, orient0) and snyato < 10:
        med = np.median(T0[ordr], 0)
        worst = max(ordr, key=lambda a: float(np.hypot(*(T0[a] - med))))
        keep[worst] = False
        ordr.remove(worst)
        snyato += 1
    info.update(vybrosy=int((~keep).sum()), kontur_par=len(ordr), poryadok_snyato=snyato)
    if keep.sum() < int(Rv['b2_par_min']):
        info['prichina'] = 'после выбросов пар %d' % int(keep.sum())
        return None, info
    kept = [idx[a] for a in range(len(idx)) if keep[a]]
    src = [nodes[i]['p'] for i in kept]
    dsp = [found[i] for i in kept]
    # прямые стены между найденными концами: промежуточные точки с линейно интерполированным сдвигом
    end_of = {}
    for i in kept:
        for k, e, _dv, _L in nodes[i]['inc']:
            if e is not None:
                end_of.setdefault(k, {})[e] = i
    npr = 0
    for k, d in end_of.items():
        if 0 in d and 1 in d and d[0] != d[1]:
            A, B = nodes[d[0]]['p'], nodes[d[1]]['p']
            for t in (0.25, 0.5, 0.75):
                src.append(A + (B - A) * t)
                dsp.append(found[d[0]] * (1 - t) + found[d[1]] * t)
                npr += 1
    H_, W_ = g.shape[:2]
    for cx, cy in ((0, 0), (W_ - 1, 0), (W_ - 1, H_ - 1), (0, H_ - 1)):
        src.append(np.array([cx, cy], float))
        dsp.append(np.zeros(2))
    src, dsp = np.array(src, float), np.array(dsp, float)
    f = RBFInterpolator(src / diag, dsp / diag, kernel='thin_plate_spline', smoothing=float(Rv['b2_gladkost']), degree=1)
    info.update(par=len(kept), promezhutochnyh=npr, sdvig_cm_max=round(float(np.hypot(*np.array(dsp[:len(kept)]).T).max()) / max(s, 1e-9), 1), sdvig_px_max=round(float(np.hypot(*np.array(dsp[:len(kept)]).T).max()), 1))
    return (lambda X: np.asarray(X, float) + f(np.asarray(X, float) / diag) * diag), info


# ---------- цепочка: поиск формы → лист по гомографии → шаг 1 → Б / Б2 ----------

def _list_po_poisku(plan, g, fit, fit2, Rv, rab):
    """лист заново по найденной гомографии + привязка для шага 1 на нём (план остаётся в системе привязки fit): общая часть `poisk_i_forma` и `poisk_dlya_shaga1`.
    → {'g2', 'fun' (система плана → px ИСХОДНОГО листа), 'sheet2' (путь картинки g2 в rab), 'fit_g2' (fit с долей на чернилах g2), 'dolya_g2'}; fit2['inliers_share_le_3px'] дописывается."""
    g2, kt, funH = list_po_fit2(g, fit2, Rv)
    sheet2 = str(Path(rab) / 'list-poisk.png')
    _cv2().imwrite(sheet2, g2)
    d2 = dolya_na_chernilah(plan, g2, fit)
    fit_g2 = dict(fit, inliers_share_le_3px=round(d2, 4)) if d2 is not None else fit
    fit2['inliers_share_le_3px'] = fit_g2.get('inliers_share_le_3px')
    return {'g2': g2, 'fun': funH, 'sheet2': sheet2, 'fit_g2': fit_g2, 'dolya_g2': d2}


def poisk_dlya_shaga1(plan, g, fit, Rv=None, rabota=None):
    """ЕДИНАЯ точка решения встройки поиска формы в шаг 1 /try (T-20261202-34-vliv): положение, найденное `poisk_formy`, берём вместо жёсткой привязки fit, только если
    выключатель `vkl_poisk_formy` ВКЛ и найденное лучше на `poisk_prirost_ball` (порог — `rules/vypryamlenie.json`, проверяет сам `poisk_formy`). Иначе — None: шаг 1 как был.
    Без Б/Б2. → None или {'g2', 'fun', 'sheet2', 'fit_g2', 'fit2', 'poisk_info', 'dolya_g2'} (шаг 1 идёт на g2 с fit_g2, путь листа — sheet2); причина «не взято» — `poisk_dlya_shaga1.prichina`."""
    Rv = Rv or load_rules()
    poisk_dlya_shaga1.prichina = None
    if Rv.get('vkl_poisk_formy') is not True:
        poisk_dlya_shaga1.prichina = 'выключено (vkl_poisk_formy)'
        return None
    fit2 = poisk_formy(plan, g, fit, Rv)
    poisk_dlya_shaga1.prichina = poisk_formy.prichina
    if fit2 is None:
        return None
    rab = Path(rabota) if rabota else Path(tempfile.mkdtemp(prefix='poisk-'))
    rab.mkdir(parents=True, exist_ok=True)
    return dict(_list_po_poisku(plan, g, fit, fit2, Rv, rab), fit2=fit2, poisk_info=poisk_formy.info)


poisk_dlya_shaga1.prichina = None


def poisk_i_forma(plan, g, fit, Rv=None, Rp=None, sheet=None, rabota=None, zamorozheny=(), metod='B'):
    """цепочка T-20261202-4: `poisk_formy` → лист g2 по найденной гомографии (план остаётся в системе привязки) → шаг 1 на g2 → вариант Б (`'B'`) или Б2 (`'B2'`) от нового положения.
    Без встройки в /try. → dict: 'fit2' (None — поиск ничего не дал: тогда всё как до поиска), 'g2', 'fun' (система плана → px ИСХОДНОГО листа после поиска и после Б/Б2, если взято),
    'poisk_info', 'step1' (plan, zh на g2 или на исходном), 'forma' (результат `forma_i_podtyanut` или None)."""
    Rv = Rv or load_rules()
    P = _pod()
    Rp = Rp or P.load_rules()
    rab = Path(rabota) if rabota else Path(tempfile.mkdtemp(prefix='poisk-'))
    rab.mkdir(parents=True, exist_ok=True)
    out = {'fit2': None, 'g2': None, 'fun': None, 'poisk_prichina': None, 'poisk_info': None, 'step1': None, 'forma': None, 'forma_prinyata': False}
    fit2 = poisk_formy(plan, g, fit, Rv)
    out['poisk_prichina'], out['poisk_info'] = poisk_formy.prichina, poisk_formy.info
    cv2 = _cv2()
    if fit2 is None:
        out['step1'] = P.podtyanut(plan, g, fit, Rp, zamorozheny=zamorozheny, sheet=sheet)
        return out
    gp = _list_po_poisku(plan, g, fit, fit2, Rv, rab)
    g2, funH, fit_g2, sheet2, d2 = gp['g2'], gp['fun'], gp['fit_g2'], gp['sheet2'], gp['dolya_g2']
    out.update(fit2=fit2, g2=g2, fun=funH, fit_g2=fit_g2, sheet2=sheet2, dolya_g2=d2)
    plan1, zh1 = P.podtyanut(plan, g2, fit_g2, Rp, zamorozheny=zamorozheny, sheet=sheet2)
    out['step1'] = (plan1, zh1)
    Rb = dict(Rv, vkl_forma_b=True, vkl_forma_b2=True, tolko_foto_izgib=False)
    fr = forma_i_podtyanut(plan, g2, fit_g2, Rb, Rp, sheet=sheet2, foto=True, rabota=str(rab / 'forma'), zh1=zh1, plan1=plan1, metod=metod, zamorozheny=zamorozheny)
    out['forma'] = fr
    if fr['prinyato'] and fr.get('karta') is not None:
        ktb = fr['karta']
        out['fun'] = lambda Q, ktb=ktb, funH=funH: funH(obratno_na_list(ktb, Q))
        out['forma_prinyata'] = True
    else:
        out['fun'] = funH
    return out
