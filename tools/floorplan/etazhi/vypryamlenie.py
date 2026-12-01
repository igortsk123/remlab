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
    kl = 'vkl_forma_b' if metod == 'B' else 'vkl_forma_v'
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
