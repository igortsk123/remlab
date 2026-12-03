"""Б-полоса — стены МЕЛКОГО листа (масштаб < `min_masshtab_px_cm`) без своего замера толщины: «ближайшая к оси Клода полоса, которая идёт как его стена — наша стена»
(T-20261201-razmytaya-polosa; владелец TG 2941, 2947, 2952, 2954; директор router 01.12 — сторож 2). Выключатель `vkl_b_polosa` (работает при `vkl_b`), числа — `polosa_*`
в `rules/podtyazhka.json`. Зовёт `podtyazhka.podtyanut`; чистая функция: входы не меняет, на диск не пишет.

Мелкий лист у модели — увеличенный (`uvelich.for_model`, k = 3–4): подтяжка такого листа идёт по той же картинке, что видел Клод (`uvelichit`), привязка × k.
Профиль поперёк стены — средний тёмный по всей длине (без концов, проёмов, стыков), модель полосы — размытая гауссом σ: «ящик» (заливка, серая, штриховка) или
«две грани» (рисунок БТИ: две линии пера со светлой серединой). σ листа — медиана по стенам листа, вторая подгонка — с σ листа; ширина полосы W — с листа, без размытия.
Кандидаты — пики профиля в ±(T + запас) от оси; «наша стена» — прошедшие все условия, из них — с серединой БЛИЖЕ всего к оси:
  • подгонка R² ≥ `polosa_r2_min`; толщина (ширина МИНУС перо: у «двух граней» своё, у заливки — перо листа) = T Клода ±`polosa_tolshchina_dop` (на рисунке и тоньше, и толще Клода — TG 2947, директор 01.12);
  • полоса есть в ≥ `polosa_pokrytie_min` кусков вдоль стены; угол к стене Клода — уклон ≤ `polosa_ugol_dop`; изломы ≤ `polosa_izlom_dolya` ширины (не меньше
    `polosa_izlom_min_px` — размытие);
  • ДЛИНА полосы на листе — длина Клода ±`polosa_dlina_dop` (TG 2952; на стыке полоса идёт до ближних граней соседок — контур — или до дальних — заливка;
    соосная соседка-продолжение — полоса режется по концу);
  • середина не дальше T + запас от оси.
Ворота сдвига: |d| ≥ d_min, |d| ≤ min(T/2 + запас, 0,75·T) (как у ветки вида), СТОРОЖ 2 — полоса не пересекает другую найденную полосу (R² ≥ порога, толщина в допуске)
больше чем на `polosa_peresech_dolya` узкой из двух (балкон за наружной стеной — ojmqdaNE w_bot). Дальше — общее podtyanut: цепочки, чернила, стыки, судья площадей, сверка формы."""
from __future__ import annotations

import itertools
import math
import os
import sys

import numpy as np

T_UMOLCH = {'exterior': 30.0, 'partition': 8.0}             # толщина, если у Клода её нет (как podtyazhka._primenit)


def _P():
    import podtyazhka
    return podtyazhka


def t_klod(w: dict, k: float) -> float:
    return float(w.get('thickness') or 0.0) * k or T_UMOLCH.get(w.get('kind'), 12.0)


# ---------- увеличенный лист (как у модели) ----------

def fit_k(fit: dict, kk: float) -> dict:
    """привязка к листу, увеличенному в kk раз: масштаб, сдвиг и размер листа × kk; остальное (поворот вокруг точки в см, доли) — как было."""
    f = dict(fit, scale_px_per_unit_cm=float(fit['scale_px_per_unit_cm']) * kk, shift_px=[float(v) * kk for v in fit['shift_px']])
    if fit.get('sheet_px'):
        f['sheet_px'] = [int(round(v * kk)) for v in fit['sheet_px']]
    return f


def list_rgb(sheet, g):
    """картинка листа, как её берёт /try перед моделью: файл листа (прозрачное — белое) или, если файла нет, серый лист."""
    from PIL import Image
    if sheet:
        try:
            im = Image.open(sheet)
            im.load()
            if im.mode in ('RGBA', 'LA', 'P'):
                bg = Image.new('RGB', im.size, (255, 255, 255))
                bg.paste(im.convert('RGBA'), mask=im.convert('RGBA').split()[-1])
                im = bg
            im = im.convert('RGB')
            if im.size == (g.shape[1], g.shape[0]):
                return im
        except (OSError, ValueError):
            pass
    return Image.fromarray(g).convert('RGB')


def uvelichit(g, fit, sheet=None):
    """лист как у модели: `uvelich.for_model` (те же байты JPEG, что ушли Клоду) → (серый увеличенный лист, привязка × k, k) или None (не увеличивается —
    Б-полоса на листе не работает)."""
    import io
    import sys
    from pathlib import Path

    import cv2
    from PIL import Image
    up = str(Path(__file__).resolve().parent.parent)
    if up not in sys.path:
        sys.path.append(up)
    import uvelich as U
    data, meta = U.for_model(list_rgb(sheet, g))
    if float(meta.get('k') or 1.0) <= 1.0:
        return None
    g2 = cv2.cvtColor(np.array(Image.open(io.BytesIO(data)).convert('RGB')), cv2.COLOR_RGB2GRAY)
    kk = g2.shape[1] / float(g.shape[1])
    return g2, fit_k(fit, kk), kk


# ---------- модель полосы ----------

_ERF = None


def _box(x, ctr, w, sg):
    global _ERF
    if _ERF is None:
        from scipy.special import erf as _e
        _ERF = _e
    erf = _ERF
    sg = max(sg, 0.2)
    return 0.5 * (erf((x - ctr + w / 2) / (sg * math.sqrt(2))) - erf((x - ctr - w / 2) / (sg * math.sqrt(2))))


def model(x, forma, c, W, sg, b, A1, A2=None, p=None):
    """zalivka — ящик ширины W; kontur — две линии пера p по краям полосы W. Обе ⊗ гаусс σ."""
    if forma == 'zalivka':
        return b + A1 * _box(x, c, W, sg)
    p = min(p, W / 2)
    return b + A1 * _box(x, c - W / 2 + p / 2, p, sg) + A2 * _box(x, c + W / 2 - p / 2, p, sg)


def model_d(xs, f):
    return model(xs, f['forma'], f['c'], f['W'], f['sg'], f['b'], f['A1'], f.get('A2'), f.get('p'))


def _box3(x, ctr, w, s):
    """_box и его производные по (ctr, w, σ): erf((x−ctr±w/2)/(σ√2)); σ уже не меньше 0,2 (как в _box)."""
    global _ERF
    if _ERF is None:
        from scipy.special import erf as _e
        _ERF = _e
    k = 1.0 / (s * math.sqrt(2))
    u1, u2 = (x - ctr + w / 2) * k, (x - ctr - w / 2) * k
    g1, g2 = 1.1283791670955126 * np.exp(-u1 * u1), 1.1283791670955126 * np.exp(-u2 * u2)   # 2/√π · e^(−u²) — производная erf
    B = 0.5 * (_ERF(u1) - _ERF(u2))
    return B, -0.5 * k * (g1 - g2), 0.25 * k * (g1 + g2), -0.5 / s * (g1 * u1 - g2 * u2)


def _mj(q, x, forma, iW, isg, iA2, ip, W_fix, sg_fix, p_fix, jac=True):
    """модель полосы и (если нужно) матрица производных по вектору свободных параметров q — та же арифметика, что `model`."""
    c, b, A1 = q[0], q[1], q[2]
    W = q[iW] if iW is not None else W_fix
    s = max(q[isg] if isg is not None else sg_fix, 0.2)
    free_sg = isg is not None and q[isg] >= 0.2
    n, m = len(x), len(q)
    if forma == 'zalivka':
        B, Bc, Bw, Bs = _box3(x, c, W, s)
        y = b + A1 * B
        if not jac:
            return y, None
        J = np.zeros((n, m))
        J[:, 0], J[:, 1], J[:, 2] = A1 * Bc, 1.0, B
        if iW is not None:
            J[:, iW] = A1 * Bw
        if free_sg:
            J[:, isg] = A1 * Bs
        return y, J
    A2 = q[iA2]
    p0_ = q[ip] if ip is not None else p_fix
    clamp = p0_ > W / 2
    p = W / 2 if clamp else p0_
    c1, c2 = c - W / 2 + p / 2, c + W / 2 - p / 2
    B1, B1c, B1w, B1s = _box3(x, c1, p, s)
    B2, B2c, B2w, B2s = _box3(x, c2, p, s)
    y = b + A1 * B1 + A2 * B2
    if not jac:
        return y, None
    J = np.zeros((n, m))
    J[:, 0], J[:, 1], J[:, 2], J[:, iA2] = A1 * B1c + A2 * B2c, 1.0, B1, B2
    dpe_dp, dpe_dW = (0.0, 0.5) if clamp else (1.0, 0.0)
    if ip is not None:                                                  # p: меняет и центры, и ширину рёбер
        J[:, ip] = A1 * (B1c * 0.5 * dpe_dp + B1w * dpe_dp) + A2 * (B2c * -0.5 * dpe_dp + B2w * dpe_dp)
    if iW is not None:
        J[:, iW] = A1 * (B1c * (-0.5 + 0.5 * dpe_dW) + B1w * dpe_dW) + A2 * (B2c * (0.5 - 0.5 * dpe_dW) + B2w * dpe_dW)
    if free_sg:
        J[:, isg] = A1 * B1s + A2 * B2s
    return y, J


_JAC = False                                                            # ставит `polosa_urovnya` из правила `polosa_jac`; дети fork его наследуют


def _podgon1(x, y, forma, c0, okno, Tpx, sg_fix, W_fix=None, p_fix=None):
    from scipy.optimize import curve_fit
    A0 = max(float(y.max() - np.percentile(y, 10)), 1.0)
    b0 = float(np.percentile(y, 10))
    names, p0, lo, hi = ['c', 'b', 'A1'], [c0, b0, A0], [c0 - okno, -50.0, 0.0], [c0 + okno, 200.0, 400.0]
    if forma == 'kontur':
        names, p0, lo, hi = names + ['A2'], p0 + [A0], lo + [0.0], hi + [400.0]
        if p_fix is None:
            names, p0, lo, hi = names + ['p'], p0 + [max(1.5, 0.15 * Tpx)], lo + [0.8], hi + [max(2.0, 0.45 * 3 * Tpx)]
    if W_fix is None:
        names, p0, lo, hi = names + ['W'], p0 + [Tpx], lo + [0.3 * Tpx], hi + [3.0 * Tpx + 2]
    if sg_fix is None:
        names, p0, lo, hi = names + ['sg'], p0 + [1.5], lo + [0.3], hi + [8.0]

    def full(q):
        d = dict(zip(names, q))
        d.setdefault('W', W_fix)
        d.setdefault('sg', sg_fix)
        if forma == 'kontur':
            d.setdefault('p', p_fix)
        return d

    ix = {n: i for i, n in enumerate(names)}
    iW, isg, iA2, ip = ix.get('W'), ix.get('sg'), ix.get('A2'), ix.get('p')

    def f(xx, *q):
        # то же, что model(...) от full(q), без словаря на каждый вызов: подгонку зовут сотни раз на стену, и словарь с лишним разбором был главным накладным (T-20261202-6 ч. 2); арифметика та же
        c, b, A1 = q[0], q[1], q[2]
        W = q[iW] if iW is not None else W_fix
        sg = q[isg] if isg is not None else sg_fix
        if forma == 'zalivka':
            return b + A1 * _box(xx, c, W, sg)
        p = q[ip] if ip is not None else p_fix
        p = min(p, W / 2)
        return b + A1 * _box(xx, c - W / 2 + p / 2, p, sg) + q[iA2] * _box(xx, c + W / 2 - p / 2, p, sg)
    def jf(xx, *q):                                                     # аналитическая матрица производных вместо численной (n+1 вычислений модели на шаг): тот же trf, ×2,4 по времени подгонки
        return _mj(np.array(q, float), xx, forma, iW, isg, iA2, ip, W_fix, sg_fix, p_fix)[1]
    try:
        if _JAC:                                                        # выключено по умолчанию: до минимума доходит чуть иначе (R² отличается > 1e-4 у ~1 % подгонок: 28 хуже, 41 лучше из 6557) → ответ не побитово прежний
            q, _ = curve_fit(f, x, y, p0=p0, bounds=(lo, hi), maxfev=6000, jac=jf)
        else:
            q, _ = curve_fit(f, x, y, p0=p0, bounds=(lo, hi), maxfev=6000)
    except Exception:  # noqa: BLE001 — не сошлась: кандидата нет
        return None
    yh = f(x, *q)
    ss = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - float(((y - yh) ** 2).sum()) / ss if ss > 1e-9 else 0.0
    d = full(q)
    d.update(forma=forma, r2=r2, A=max(d['A1'], d.get('A2') or 0.0) if forma == 'zalivka' else min(d['A1'], d['A2']))
    return d


def podgon(D, half, Tpx, c0, okno, sg_fix=None, forma=None, W_fix=None, p_fix=None):
    """лучшая из форм на окне |x − c0| ≤ okno (контур — только если R² лучше заливки на 0,02: у него больше свободы)."""
    xs = np.arange(len(D), dtype=float) - half
    m = np.abs(xs - c0) <= okno
    if m.sum() < 6:
        return None
    best = None
    for fm in ([forma] if forma else ['zalivka', 'kontur']):
        r = _podgon1(xs[m], D[m], fm, c0, okno, Tpx, sg_fix, W_fix, p_fix)
        if r is None:
            continue
        if best is None or r['r2'] > best['r2'] + (0.02 if fm == 'kontur' else 0.0):
            best = r
    return best


# ---------- замер одной стены ----------

def _half(st, R):
    return int(max(12, round((st.T + 2 * R['b_zapas_cm']) * st.s + 10)))


def _glavnaya_para(vse, pary, tol):
    """главная пара граней: из `vse` (отсортированные разные пары) та, что видна в наибольшем числе столбцов (в столбце видна, если какая-то его пара — обе линии в ±tol);
    при равенстве — первая по порядку (как `max` по списку). То же число, что цикл `sum(est(...))`, одним проходом numpy (T-20261202-6 ч. 2: цикл был главным по времени подтяжки на выправленном листе, ~35 %)."""
    fa = np.array([a for pp in pary for a, _b in pp], float)
    fb = np.array([b for pp in pary for _a, b in pp], float)
    if not len(fa):
        return vse[0]
    fc = np.repeat(np.arange(len(pary)), [len(pp) for pp in pary])
    start = np.flatnonzero(np.r_[True, fc[1:] != fc[:-1]])               # столбцы без пар в обход: reduceat по началам непустых столбцов
    Q = np.array(vse, float)
    cnt = np.empty(len(Q), int)
    step = max(1, 4_000_000 // max(1, len(fa)))                          # кусками по строкам: матрица «пара × пара столбцов» не больше ~4 млн
    for i in range(0, len(Q), step):
        q = Q[i:i + step]
        m = (np.abs(fa[None, :] - q[:, :1]) <= tol) & (np.abs(fb[None, :] - q[:, 1:]) <= tol)
        cnt[i:i + step] = np.logical_or.reduceat(m, start, axis=1).sum(1)
    return vse[int(np.argmax(cnt))]


def grani_i_okna(Dm, half, Tpx, st, R):
    """грани и «окна на листе» по столбцам вдоль стены (директор router 01.12, Воронеж a1-211010: у окна толстой стены грани прерваны, вместо них
    3–4 тонкие параллельные линии рамы и стекла уже стены; Клод окно мог не дать — w14: на листе 2, в плане 1 — или сдвинуть).
    Тонкие линии столбца — пики профиля (сглажен вдоль стены на `polosa_okno_stolbcy`) в полосе ±(T + запас) от оси, ≥ `polosa_okno_dolya_pika` высшего.
    Грани — ГЛАВНАЯ пара: из пар линий на расстоянии T ± `polosa_okno_dop`·T — та, что видна в наибольшем числе столбцов (обе линии в ±max(2, 0,15·T) px);
    случайная пара из рамы и соседней линии не главная. Окно — столбец без главной пары, где ≥ `polosa_okno_linij` тонких линий, все между гранями (±допуск),
    размах уже (1 − `polosa_okno_dop`)·T; пары граней нет вовсе — окно: ≥ `polosa_okno_linij` линий, размах уже, ни одной пары на расстоянии T.
    Окна смыкаются через разрывы ≤ T/2 и расширяются на 2 столбца (торцы рамы). → (маска столбцов с гранями или None, маска столбцов-окон)."""
    n, d = Dm.shape[1], R['polosa_okno_dop']
    k = max(1, int(R['polosa_okno_stolbcy']))
    Ds = np.apply_along_axis(lambda r: np.convolve(r, np.ones(k) / k, 'same'), 1, Dm) if k > 1 else Dm
    lim = int(round((st.T + R['b_zapas_cm']) * st.s))
    lo, hi = max(1, half - lim), min(Dm.shape[0] - 2, half + lim)
    B = Ds[lo - 1:hi + 2]
    top = B[1:-1].max(0)
    pik = (B[1:-1] >= B[:-2]) & (B[1:-1] > B[2:]) & (B[1:-1] >= R['polosa_okno_dolya_pika'] * top[None, :]) & (top[None, :] > 0)
    lin = [np.nonzero(pik[:, j])[0].astype(float) for j in range(n)]
    pary = [[(a, b) for ia, a in enumerate(x) for b in x[ia + 1:] if (1 - d) * Tpx <= b - a <= (1 + d) * Tpx] for x in lin]
    tol = max(2.0, 0.15 * Tpx)

    def est(pp, A, Bb):
        return any(abs(a - A) <= tol and abs(b - Bb) <= tol for a, b in pp)
    vse = sorted({pq for pp in pary for pq in pp})
    grani, AB = None, None
    if vse:
        AB = _glavnaya_para(vse, pary, tol)
        grani = np.array([est(pp, *AB) for pp in pary])
    okno = np.zeros(n, bool)
    for j in range(n):
        x = lin[j]
        if len(x) < int(R['polosa_okno_linij']) or x[-1] - x[0] >= (1 - d) * Tpx:
            continue
        if AB is not None:
            okno[j] = not grani[j] and x[0] >= AB[0] - tol and x[-1] <= AB[1] + tol
        else:
            okno[j] = not pary[j]
    gap = max(1, int(round(0.5 * Tpx)))
    j = np.nonzero(okno)[0]
    for a, b in zip(j[:-1], j[1:]):
        if 1 < b - a <= gap:
            okno[a:b] = True
    if okno.any():
        okno = np.convolve(okno.astype(float), np.ones(5), 'same') > 0
    return grani, okno


def _otrezki(m, s):
    """маска столбцов → [(начало, длина)] см вдоль стены (столбец j — j/s см от начала полоски, как проёмы в `_valid`)."""
    j = np.nonzero(np.diff(np.r_[0, m.astype(int), 0]))[0]
    return [(float(a) / s, float(b - a) / s) for a, b in zip(j[::2], j[1::2])]


def profil(g, st, bad_m, R, half=None):
    """средний тёмный профиль поперёк стены по всей длине (кроме концов, проёмов, стыков) + столбцы + уровень бумаги.
    `polosa_okna`: «окна на листе» (`grani_i_okna`, ≥ `polosa_okno_min_stolbcov` столбцов) — как проёмы: из профиля вон, в st.okna_lista и st.opens
    (опора граней их не считает); профиль стены с окном — по столбцам главной пары граней, если их ≥ `polosa_okno_grani_dolya` оставшихся."""
    P = _P()
    half = half or _half(st, R)
    r = P._tl().poloska(g, st.pa, st.pb, half)
    if r is None:
        return None
    S, inside = r
    valid = P._valid(inside, bad_m, st.s)
    if valid.sum() < 4:
        return None
    if R.get('polosa_po_chastyam') is True:                            # (1) зоны стыков и концов — вне знаменателя опоры, как проёмы
        st.vyrezy = [(lo * 100.0, hi * 100.0) for lo, hi in bad_m]
    paper = float(np.percentile(S[:, valid], 90))
    Dm = np.clip(paper - S, 0, None)
    if R.get('polosa_okna') is True:
        grani, okno = grani_i_okna(Dm, half, st.T * st.s, st, R)
        if (okno & valid).sum() >= int(R['polosa_okno_min_stolbcov']):
            v2 = valid & ~okno
            if grani is not None and (v2 & grani).sum() >= max(4, R['polosa_okno_grani_dolya'] * v2.sum()):
                v2 = v2 & grani
            if v2.sum() >= 4:
                valid = v2
                st.okna_lista = _otrezki(okno, st.s)
                st.opens = list(st.opens) + st.okna_lista
    return Dm, valid, half, paper


def zamer(g, st, bad_m, R, sg_list=None, pero=None):
    """→ dict замера ближайшей «нашей» полосы (или лучшей по R² с причиной отказа в 'pochemu_net'); 'kand' — найденные полосы для сторожа 2.
    st — `podtyazhka.Stena` с атрибутами T (см), opens [(offset, width) см], konec ((запас, соосная) для A и B); pero — перо листа, px (для заливки)."""
    pr = profil(g, st, bad_m, R)
    if pr is None:
        return {'pochemu_net': 'мало столбцов'}
    Dm, valid, half, paper = pr
    D = Dm[:, valid].mean(1)
    Tpx = st.T * st.s
    xs = np.arange(len(D), dtype=float) - half
    pk = piki(D, xs, Tpx, st, R, vse=True)
    if not pk:
        return {'pochemu_net': 'полосы нет'}
    vse, prosli = [], []
    for n, c0 in enumerate(pk[:int(R['polosa_kandidatov'])]):
        o = _zamer_c(g, D, Dm, valid, half, xs, Tpx, st, c0, sg_list, R, paper)
        o['kandidat'] = '%d/%d' % (n + 1, len(pk))
        o['pochemu_net'] = povtoryaet(o, st, R, pero)
        vse.append(o)
        if not o['pochemu_net']:
            prosli.append(o)
    ok_ = None
    if not prosli and R.get('polosa_kuski') and R.get('polosa_opora'):   # целиком не прошла — по кускам (изогнутая/наклонная полоса, окно посередине)
        ok_ = zamer_kuski(g, st, bad_m, R, sg_list, pero)
        if not ok_['pochemu_net']:
            prosli.append(ok_)
    o = dict(min(prosli, key=lambda o: abs(o['d_cm']))) if prosli else max(vse, key=lambda o: o.get('r2', -1.0))
    if ok_ is not None and ok_['pochemu_net']:
        o['kuski_net'] = ok_['pochemu_net']
    o['prosli'] = sorted({(x['d_cm'], x['W_cm']) for x in prosli})
    o['kand'] = [(x['d_cm'], x['W_cm']) for x in vse if x.get('r2', 0.0) >= R['polosa_r2_min'] and tolshchina_ok(x, R, pero)]
    return o


def piki(D, xs, Tpx, st, R, vse=False):
    """середины-кандидаты (px поперёк): пики сглаженного профиля в ±(T + запас) от оси, ≥ доли высшего, ближние к оси первыми (без vse — не больше `polosa_kandidatov`)."""
    lim = (st.T + R['b_zapas_cm']) * st.s
    kb = max(3, int(round(0.5 * Tpx)))
    sm = np.convolve(D, np.ones(kb) / kb, 'same')
    sel = np.where(np.abs(xs) <= lim)[0]
    top = float(sm[sel].max()) if len(sel) else 0.0
    out = [i for i in sel if 0 < i < len(sm) - 1 and sm[i] >= sm[i - 1] and sm[i] > sm[i + 1] and sm[i] >= R['polosa_pik_dolya'] * top]
    out = [float(xs[i]) for i in out]
    # две тонкие линии (грани стены от руки, TG 2965 п.3): у сглаживания пики на самих линиях — середина пары на расстоянии ≈ T тоже кандидат
    dop = R['polosa_tolshchina_dop']
    pary = [(a + b) / 2 for a, b in itertools.combinations(sorted(out), 2) if (1 - dop) * Tpx <= b - a <= (1 + dop) * Tpx]
    out += [c for c in pary if abs(c) <= lim and all(abs(c - x) > 2.0 for x in out)]
    out.sort(key=abs)
    return out if vse else out[:int(R['polosa_kandidatov'])]


def _zamer_c(g, D, Dm, valid, half, xs, Tpx, st, c0, sg_list, R, paper, dlina=True):
    okno = 0.8 * Tpx + 3 * (sg_list or 3.0) + 3
    f = podgon(D, half, Tpx, c0, okno, sg_list)
    if f is None:
        return {'pochemu_net': 'подгонка не сошлась'}
    f = podgon(D, half, Tpx, f['c'], okno, sg_list) or f
    o = {'forma': f['forma'], 'W_px': round(f['W'], 2), 'T_px': round(Tpx, 2), 'sg': round(f['sg'], 2), 'r2': round(f['r2'], 3),
         'd_cm': round(st.cm(f['c']), 1), 'W_cm': round(f['W'] / st.s, 1), 'p_px': round(float(f.get('p') or 0.0), 2)}
    cols = np.where(valid)[0]                                           # куски вдоль стены: середина в каждом (W, σ, форма — как у стены)
    nk = int(min(8, max(3, len(cols) // max(4, int(2 * Tpx)))))
    cs, xk, ok_k = [], [], []
    for n_, part in enumerate(np.array_split(cols, nk)):
        if len(part) < 2:
            continue
        fj = podgon(Dm[:, part].mean(1), half, Tpx, f['c'], f['W'] / 2 + 3 * f['sg'] + 2, f['sg'], f['forma'], f['W'], f.get('p'))
        if fj is None or fj['A'] < 0.5 * f['A'] or fj['r2'] < 0.6:
            continue
        cs.append(fj['c'])
        xk.append(float(part.mean()))
        ok_k.append(n_)
    o['pokrytie'] = round(len(cs) / nk, 2)
    o['razryv'] = razryv(cols, nk, ok_k)
    o['kuski_c'], o['kuskov'] = [round(float(v), 2) for v in cs], nk    # середины полосы по кускам (px от оси Клода) — доля длины стены внутри полосы (TG 3020)
    if len(cs) >= 2:
        kk, bb = np.polyfit(xk, cs, 1)
        o['ugol'] = round(float(kk), 4)                                 # уклон: поперёк на единицу длины
        o['lin'] = (float(kk), float(bb))                               # середина полосы: c(x) = kk·x + bb, px листа (x — столбец вдоль стены от pa)
        o['izlom_px'] = round(float(np.max(np.abs(np.array(cs) - (kk * np.array(xk) + bb)))), 2)
    ugol_po_mernoj(o, len(cols) / st.s, f['c'], R)
    if dlina:
        o.update(dlina_polosy(g, st, f, paper, R))
        if R.get('polosa_opora'):
            kk_, bb_ = o.get('lin') or (0.0, f['c'])
            o['opora'] = dolya_opory(g, st, f, kk_, bb_, paper, R)
    return o


def ugol_po_mernoj(o, mer_cm, c, R):
    """(А, `polosa_ugol_merno`) угол полосы — только при мерной длине ≥ `polosa_ugol_merno_min_cm`: короче — угол не берём, только сдвиг. Прямая полосы
    становится параллельной оси Клода через середину c (px поперёк полоски): угол 0, опора — вдоль неё, поворота нет; исходный угол — 'ugol_mer',
    причина — 'ugol_net'. Мерная длина — в 'mer_cm' всегда. → o (тот же словарь)."""
    o['mer_cm'] = round(float(mer_cm), 1)
    if R.get('polosa_ugol_merno') is True and 'lin' in o and mer_cm < float(R['polosa_ugol_merno_min_cm']):
        o['ugol_mer'] = o['ugol']
        o['ugol'], o['lin'] = 0.0, (0.0, float(c))
        o['ugol_net'] = 'мерной длины %.0f см мало для угла (нужно %g) — только сдвиг' % (mer_cm, R['polosa_ugol_merno_min_cm'])
    return o


def zamer_kuski(g, st, bad_m, R, sg_list=None, pero=None):
    """полоса ПО КУСКАМ (`polosa_kuski`, Воронеж a1-211010: у корешка книги полоса стены изогнута и наклонена к оси Клода на 2–4°, средний профиль по всей
    длине размыт и шире стены — «не по всей длине»; у стены с окном посередине средний профиль — линии окна, «полосы нет»). Стена делится на куски
    (до `polosa_kuski_n`, не короче толщины); в каждом — своя подгонка формы у каждого пика, годны R² ≥ polosa_r2_min и толщина в допуске. Через середины
    годных — прямая большинства: перебор пар точек разных кусков, кусок «на прямой», если его точка в `polosa_kuski_dop_dolya`·T; затем МНК по точкам на
    прямой. Дальше — те же проверки, что у полосы целиком (`povtoryaet`: покрытие = доля кусков на прямой, угол, опора по обеим граням вдоль прямой, излом,
    удаление от оси). → замер как у `_zamer_c` или {'pochemu_net': …}."""
    pr = profil(g, st, bad_m, R)
    if pr is None:
        return {'pochemu_net': 'мало столбцов'}
    Dm, valid, half, paper = pr
    Tpx = st.T * st.s
    xs = np.arange(Dm.shape[0], dtype=float) - half
    cols = np.where(valid)[0]
    nk = int(min(R['polosa_kuski_n'], max(3, len(cols) // max(4, int(round(Tpx))))))
    okno = 0.8 * Tpx + 3 * (sg_list or 3.0) + 3
    tochki = []                                                         # (кусок, x, c, W, p, форма, σ, R²)
    for n, part in enumerate(np.array_split(cols, nk)):
        if len(part) < 2:
            continue
        D = Dm[:, part].mean(1)
        for c0 in piki(D, xs, Tpx, st, R, vse=True)[:int(R['polosa_kandidatov'])]:
            for sgx in ((sg_list, None) if sg_list else (None,)):        # σ листа и своя σ куска: у корешка линии размыты сильнее, чем в среднем по листу
                f = podgon(D, half, Tpx, c0, okno, sgx)
                if f is None or f['r2'] < R['polosa_r2_min']:
                    continue
                if not tolshchina_ok({'r2': f['r2'], 'W_px': f['W'], 'p_px': float(f.get('p') or 0.0), 'forma': f['forma'], 'T_px': Tpx}, R, pero):
                    continue
                if any(t[0] == n and abs(t[2] - f['c']) < 1.0 for t in tochki):
                    continue
                tochki.append((n, float(part.mean()), float(f['c']), float(f['W']), float(f.get('p') or 0.0), f['forma'], float(f['sg']), float(f['r2'])))
    if len({t[0] for t in tochki}) < 2:
        return {'pochemu_net': 'куски: годных мало'}
    tol = max(R['polosa_kuski_dop_dolya'] * Tpx, 1.0)
    nuzhno = max(2, int(math.ceil(pokrytie_min(R) * nk)))

    def na_pryamoj(kk, bb):                                             # по куску — ближайшая к прямой точка в допуске
        best = {}
        for t in tochki:
            e = abs(t[2] - (kk * t[1] + bb))
            if e <= tol and (t[0] not in best or e < best[t[0]][0]):
                best[t[0]] = (e, t)
        return best
    pryamye = {}                                                        # прямые большинства (разные наборы точек), с покрытием не меньше нужного
    for a, b in itertools.combinations(tochki, 2):
        if a[0] == b[0]:
            continue
        kk = (b[2] - a[2]) / (b[1] - a[1])
        m = na_pryamoj(kk, a[2] - kk * a[1])
        if len(m) >= nuzhno:
            klyuch = frozenset((t[0], t[2]) for _e, t in m.values())
            pryamye[klyuch] = [t for _e, t in m.values()]
    if not pryamye:
        return {'pochemu_net': 'куски: на одной прямой меньше %d из %d' % (nuzhno, nk)}
    zamery = [_kuski_zamer(g, st, R, pero, pts, nk, Dm, paper, Tpx, tochki, cols) for pts in sorted(pryamye.values(), key=len, reverse=True)[:int(R['polosa_kandidatov'])]]
    prosli = [o for o in zamery if not o['pochemu_net']]
    if prosli:                                                          # больше кусков на прямой, при равенстве — ближе к оси Клода (как у полосы целиком)
        return max(prosli, key=lambda o: (o['pokrytie'], -abs(o['d_cm'])))
    return zamery[0]


def progib_cm(lin, pts, tochki, s, nk, tol, shir_dop):
    """прогиб дуги листа у стены, легшей по кускам (признак «изгиб листа», владелец TG 3149), см: у каждого куска — ближайшая к прямой большинства годная
    середина той же ширины, что у кусков на прямой (±shir_dop; чужая линия — дверь, штриховка — уже/шире); наибольший отступ. Куски дальше tol от прямой
    берутся, только если идут сплошь от конца стены (страница загибается к краю), — одиночный кусок в середине — чужая линия (Воронеж w7: 30,8 см, ширина 29
    против 38–40). Прямая полоса — около 0."""
    kk, bb = lin
    wm = float(np.median([t[3] for t in pts]))
    best = {}
    for t in tochki:
        if abs(t[3] - wm) > shir_dop * wm:
            continue
        e = abs(t[2] - (kk * t[1] + bb))
        if t[0] not in best or e < best[t[0]]:
            best[t[0]] = e
    ot = [e for e in best.values() if e <= tol]
    for hvost in (range(nk), range(nk - 1, -1, -1)):
        for n in hvost:
            if n not in best or best[n] <= tol:
                break
            ot.append(best[n])
    return round(max(ot) / s, 1) if ot else 0.0


def _kuski_zamer(g, st, R, pero, pts, nk, Dm, paper, Tpx, tochki=(), cols=None):
    """прямая по точкам кусков (МНК) → замер полосы по кускам с причиной отказа `povtoryaet` (пусто — прошла); `progib_cm` — прогиб дуги по годным точкам кусков."""
    kk, bb = np.polyfit([t[1] for t in pts], [t[2] for t in pts], 1)
    kk, bb = float(kk), float(bb)
    # форма — по правилу, не по порядку множества (он меняется от запуска к запуску): больше точек, при равенстве выше медиана R² своих точек, потом имя (zalivka раньше kontur)
    forma = max({t[5] for t in pts}, key=lambda fm: (sum(t[5] == fm for t in pts), float(np.median([t[7] for t in pts if t[5] == fm])), fm))
    pf = [t for t in pts if t[5] == forma]
    W, p, sg, r2 = (float(np.median([t[i] for t in pf])) for i in (3, 4, 6, 7))
    xm = 0.5 * Dm.shape[1]
    o = {'forma': forma, 'W_px': round(W, 2), 'T_px': round(Tpx, 2), 'sg': round(sg, 2), 'r2': round(r2, 3), 'd_cm': round(st.cm(kk * xm + bb), 1),
         'W_cm': round(W / st.s, 1), 'p_px': round(p if forma == 'kontur' else 0.0, 2), 'pokrytie': round(len(pts) / nk, 2), 'kuskov': nk,
         'kuski_c': [round(t[2], 2) for t in pts], 'ugol': round(kk, 4), 'lin': (kk, bb), 'kandidat': 'куски',
         'izlom_px': round(float(max(abs(t[2] - (kk * t[1] + bb)) for t in pts)), 2), 'progib_cm': progib_cm((kk, bb), pts, tochki or pts, st.s, nk, max(R['polosa_kuski_dop_dolya'] * Tpx, 1.0), R['izgib_shir_dop'])}
    if cols is not None:
        ugol_po_mernoj(o, len(cols) / st.s, kk * xm + bb, R)
    if R.get('polosa_opora'):
        o['opora'] = dolya_opory(g, st, {'forma': forma, 'W': W, 'p': p}, *o['lin'], paper, R)
    if cols is not None:
        o['razryv'] = razryv(cols, nk, {t[0] for t in pts})
    o['pochemu_net'] = povtoryaet(o, st, R, pero)
    return o


def _proval1(y, xs, c, okno, kb):
    """один профиль: самый тёмный сглаженный провал в |x − c| ≤ okno → (середина на половине глубины, ширина там же, глубина, фон, σ краёв) или None."""
    sm = np.convolve(y, np.ones(kb) / kb, 'same')
    sel = np.where(np.abs(xs - c) <= okno)[0]
    if len(sel) < 3:
        return None
    base = float(np.percentile(sm, 10))
    i = int(sel[int(np.argmax(sm[sel]))])
    glub = float(sm[i] - base)
    if glub <= 0 or i in (0, len(sm) - 1):
        return None

    def kraj(lvl, shag):                                                # x, где сглаженный профиль опускается до base + lvl·glub (с долей пикселя)
        h, j = base + lvl * glub, i
        while 0 < j < len(sm) - 1 and sm[j] > h:
            j += shag
        k_ = j - shag
        d = sm[k_] - sm[j]
        return float(xs[j] + (xs[k_] - xs[j]) * ((h - sm[j]) / d if d > 1e-9 else 0.0))
    a, b = kraj(0.5, -1), kraj(0.5, 1)
    sg = ((kraj(0.2, -1) - kraj(0.8, -1)) + (kraj(0.8, 1) - kraj(0.2, 1))) / 2 / 1.683   # подъём 20→80 % у гаусса = 1,683σ
    return (a + b) / 2, b - a, glub, base, max(abs(sg), 0.3)


def proval_c(g, D, Dm, valid, half, xs, Tpx, st, c0, R, paper, dlina=True):
    """середина РАЗМЫТОЙ линии без подгонки формы (владелец TG 2999: «размыто — ну и что, линия видна, середину найти можно»): центр тёмного провала на половине
    глубины; ширина — на половине глубины минус размытие (в квадратуре, σ — по подъёму краёв 20→80 %); куски вдоль стены — тем же способом (покрытие, уклон,
    излом). Глубина < `shag0_proval_glub_min` — нет. R² не считается (forma 'proval')."""
    kb = max(3, int(round(0.3 * Tpx)))
    lim = (st.T + R['b_zapas_cm']) * st.s
    r = _proval1(D, xs, c0, min(lim, 0.8 * Tpx + 6), kb)
    if r is None or r[2] < R['shag0_proval_glub_min']:
        return {'pochemu_net': 'провала нет'}
    c, fw, gl, base, sg = r
    W = float(math.sqrt(max(fw * fw - (2.355 * sg) ** 2, (0.5 * fw) ** 2)))
    o = {'forma': 'proval', 'W_px': round(W, 2), 'T_px': round(Tpx, 2), 'sg': round(sg, 2), 'r2': None, 'glub': round(gl, 1),
         'd_cm': round(st.cm(c), 1), 'W_cm': round(W / st.s, 1), 'p_px': 0.0}
    cols = np.where(valid)[0]
    nk = int(min(8, max(3, len(cols) // max(4, int(2 * Tpx)))))
    cs, xk = [], []
    for part in np.array_split(cols, nk):
        if len(part) < 2:
            continue
        rj = _proval1(Dm[:, part].mean(1), xs, c, W / 2 + 2 * sg + 2, kb)
        if rj is None or rj[2] < 0.5 * gl or abs(rj[0] - c) > W / 2 + sg:
            continue
        cs.append(rj[0])
        xk.append(float(part.mean()))
    o['pokrytie'] = round(len(cs) / nk, 2)
    o['kuski_c'], o['kuskov'] = [round(float(v), 2) for v in cs], nk
    if len(cs) >= 2:
        kk, bb = np.polyfit(xk, cs, 1)
        o['ugol'] = round(float(kk), 4)
        o['lin'] = (float(kk), float(bb))
        o['izlom_px'] = round(float(np.max(np.abs(np.array(cs) - (kk * np.array(xk) + bb)))), 2)
    ugol_po_mernoj(o, len(cols) / st.s, c, R)
    if dlina:                                                          # длина — та же проверка «обе половины», провал как заливка ширины W
        o.update(dlina_polosy(g, st, {'forma': 'zalivka', 'c': c, 'W': W, 'sg': sg, 'b': 0.0, 'A1': gl}, paper, R))
        if R.get('polosa_opora'):
            kk_, bb_ = o.get('lin') or (0.0, c)
            o['opora'] = dolya_opory(g, st, {'forma': 'proval', 'W': fw}, kk_, bb_, paper, R)   # край маски размытой линии — на половине глубины
    return o


_TENZ = {}


def _tenzor(g):
    """структурный тензор листа (Собель по сглаженному σ 1, окно σ 1,5) → (Jxx, Jxy, Jyy); один на картинку. Кэш держит САМ лист и сверяет `is`:
    ключ по id(g) отдавал тензор удалённого листа новому того же размера (id переиспользуется после сборки мусора — тест падал по порядку/под нагрузкой)."""
    if _TENZ.get('g') is not g:
        cv2 = _P()._tl()._cv2()
        gf = cv2.GaussianBlur(g.astype(np.float32), (0, 0), 1.0)
        gx, gy = cv2.Sobel(gf, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(gf, cv2.CV_32F, 0, 1, ksize=3)
        _TENZ.clear()
        _TENZ.update(g=g, J=tuple(cv2.GaussianBlur(m, (0, 0), 1.5) for m in (gx * gx, gx * gy, gy * gy)))
    return _TENZ['J']


def _bilin(img, x, y):
    h, w = img.shape[:2]
    x, y = np.clip(x, 0, w - 1.001), np.clip(y, 0, h - 1.001)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x - x0, y - y0
    a = img[y0, x0] * (1 - fx) + img[y0, x0 + 1] * fx
    b = img[y0 + 1, x0] * (1 - fx) + img[y0 + 1, x0 + 1] * fx
    return a * (1 - fy) + b * fy


def dolya_opory(g, st, f, kk, bb, paper, R):
    """доля опоры (владелец TG 3047, вместо длины ±10 %): polosa_opora_tochek точек вдоль оси Клода (кроме проёмов его плана); на КАЖДОЙ грани найденной
    полосы точка «своя», если в ±polosa_opora_px поперёк есть грань — у «двух граней» тёмная линия, у заливки (и провала) — край тёмной маски — и линия там
    идёт под углом ≤ polosa_opora_ugol_deg к полосе (структурный тензор листа). → (доля грани «−», доля грани «+»).
    f — форма (forma, W, p); kk, bb — середина полосы c(j) = kk·j + bb, px поперёк (столбец j — на j + 0,5 от начала полоски)."""
    n = int(R['polosa_opora_tochek'])
    t = (np.arange(n) + 0.5) / n * st.L
    ok = np.ones(n, bool)
    for off, wd in st.opens:
        ok &= ~((t >= off) & (t <= off + wd))
    if R.get('polosa_po_chastyam') is True:                            # (1) знаменатель опоры — без зон стыков и концов
        for lo, hi in getattr(st, 'vyrezy', None) or ():
            ok &= ~((t >= lo) & (t <= hi))
    if not ok.any():
        return 0.0, 0.0
    a = t[ok] / max(st.L, 1e-9) * st.Lpx                                   # px вдоль полоски
    c = kk * (a - 0.5) + bb
    hw = (f['W'] - (f.get('p') or 0.0)) / 2 if f['forma'] == 'kontur' else f['W'] / 2
    upx = (st.pb - st.pa) / max(st.Lpx, 1e-9)
    nb = st.vpx - upx * kk
    nb = nb / max(float(np.hypot(*nb)), 1e-9)                              # нормаль полосы на листе
    Jxx, Jxy, Jyy = _tenzor(g)
    gD = paper - g.astype(np.float32)
    es = np.arange(-R['polosa_opora_px'], R['polosa_opora_px'] + 1e-9, 0.5)
    cos_max = math.cos(math.radians(R['polosa_opora_ugol_deg']))
    # порог тёмного: половина тёмности полосы (90-й процентиль внутри неё, по всем точкам)
    vin = np.linspace(-hw, hw, 7)
    pin = st.pa[None, None, :] + upx[None, None, :] * a[:, None, None] + st.vpx[None, None, :] * (c[:, None, None] + vin[None, :, None])
    thr = max(0.5 * float(np.percentile(_bilin(gD, pin[..., 0], pin[..., 1]), 90)), float(R['polosa_opora_temn_min']))   # белая полоса — бумага не «линия»
    gmin2 = float(R['polosa_opora_grad_min']) ** 2                        # ровное место: тензор ~0, угол по нулю ложно «вдоль» — не опора
    out = []
    for zn in (-1.0, 1.0):
        v = c[:, None] + zn * hw + es[None, :]                             # [точка, смещение]
        P_ = st.pa[None, None, :] + upx[None, None, :] * a[:, None, None] + st.vpx[None, None, :] * v[..., None]
        x, y = P_[..., 0], P_[..., 1]
        tem = _bilin(gD, x, y) >= thr
        if f['forma'] == 'kontur':
            est = tem                                                     # линия грани под точкой
        else:                                                             # край маски: тёмное ↔ светлое между соседними смещениями
            est = np.zeros_like(tem)
            est[:, 1:] |= tem[:, 1:] != tem[:, :-1]
            est[:, :-1] |= tem[:, 1:] != tem[:, :-1]
        jxx, jxy, jyy = _bilin(Jxx, x, y), _bilin(Jxy, x, y), _bilin(Jyy, x, y)
        th = 0.5 * np.arctan2(2 * jxy, jxx - jyy)                          # направление градиента (поперёк линии)
        ug_ok = (np.abs(np.cos(th) * nb[0] + np.sin(th) * nb[1]) >= cos_max) & (jxx + jyy >= gmin2)
        out.append(round(float((est & ug_ok).any(axis=1).mean()), 3))
    return tuple(out)


def para_ok(o, R):
    """правило пары по протяжённости: доля опоры ≥ polosa_opora_min на ОБЕИХ гранях (polosa_opora, TG 3047) или, ВЫКЛ, длина ±polosa_dlina_dop (TG 2952)."""
    if R.get('polosa_opora'):
        return 'opora' in o and min(o['opora']) >= R['polosa_opora_min']
    return dlina_ok(o, R)


def r2_ok(o, R):
    """подгонка формы годна (у провала R² нет — его годность: глубина, толщина, покрытие, уклон)."""
    return o.get('forma') == 'proval' or (o.get('r2') is not None and o['r2'] >= R['polosa_r2_min'])


def dlina_ok(o, R):
    return 'L_pol' in o and (1 - R['polosa_dlina_dop']) * o['L_min'] <= o['L_pol'] <= (1 + R['polosa_dlina_dop']) * o['L_max']


def dlina_polosy(g, st, f, paper, R):
    """длина САМОЙ найденной полосы на листе (TG 2952, 2960): полоса продлена за концы стены; столбец «полоса есть», если проекция поперечной картины на КАЖДУЮ
    половину найденной формы (обе грани / обе половины заливки) ≥ порога;
    проёмы стены и щели ≤ max(`polosa_shchel_cm`, `polosa_shchel_dolya_t`·T) не рвут; берётся кусок, накрывающий стену.
    Ожидаемая — от L − запасов (контур: полоса до ближних граней соседок) до L + запасов (заливка: до дальних), запас конца — половина толщины соседки поперёк."""
    P = _P()
    E = 0.35 * st.L + 40.0
    upx = (st.pb - st.pa) / max(st.Lpx, 1e-9)
    half = _half(st, R)
    r = P._tl().poloska(g, st.pa - upx * E * st.s, st.pb + upx * E * st.s, half)
    if r is None:
        return {}
    S, inside = r
    Dm = np.clip(paper - S, 0, None)
    xs = np.arange(Dm.shape[0], dtype=float) - half
    m = np.abs(xs - f['c']) <= f['W'] / 2 + 3 * f['sg'] + 2
    t = (model_d(xs, f) - f['b'])[m]
    sc = None
    for hm in (xs[m] < f['c'], xs[m] >= f['c']):                        # обе половины полосы порознь (TG 2960): у «двух граней» одна линия — это ещё не полоса
        th = t * hm                                                     # (ojmqdaNE w_bot: балкон с наружной линией стены «тянулся» на всю её длину)
        sh = (th @ (Dm[m] - f['b'])) / max(float(th @ th), 1e-9)
        sc = sh if sc is None else np.minimum(sc, sh)
    pres = (sc >= R['polosa_proekciya_min']) & inside
    pos = (np.arange(len(pres)) + 0.5) / st.s - E
    for off, wd in st.opens:
        pres[(pos >= off - 5) & (pos <= off + wd + 5)] = True
    gmax = max(R['polosa_shchel_cm'], R['polosa_shchel_dolya_t'] * st.T)
    runs, a = [], None
    for j, v in enumerate(list(pres) + [False]):
        if v and a is None:
            a = j
        elif not v and a is not None:
            if runs and pos[a] - runs[-1][1] <= gmax:
                runs[-1][1] = pos[j - 1]
            else:
                runs.append([pos[a], pos[j - 1]])
            a = None
    best = max(runs, key=lambda q: min(q[1], st.L) - max(q[0], 0.0), default=None)
    (alA, clA), (alB, clB) = st.konec
    if best is None or min(best[1], st.L) - max(best[0], 0.0) <= 0:
        return {'L_pol': 0.0, 'L_min': round(st.L - alA - alB, 1), 'L_max': round(st.L + alA + alB, 1)}
    a0, b0 = best
    if clA:
        a0 = max(a0, -alA)
    if clB:
        b0 = min(b0, st.L + alB)
    return {'L_pol': round(b0 - a0, 1), 'L_min': round(st.L - alA - alB, 1), 'L_max': round(st.L + alA + alB, 1)}


def konec_info(i, wcm, tl):
    """для концов A, B стены i: (запас см — половина толщины соседки поперёк, есть ли соосная соседка-продолжение)."""
    A, B = wcm[i]
    L = float(np.hypot(*(B - A)))
    u = (B - A) / max(L, 1e-9)
    out = []
    for Pk, znak in ((A, -1.0), (B, 1.0)):
        al, cl = 0.0, False
        for j, (C, D) in enumerate(wcm):
            Lj = float(np.hypot(*(D - C)))
            if j == i or Lj < 1e-6:
                continue
            uj = (D - C) / Lj
            tt = float(np.clip((Pk - C) @ uj, 0, Lj))
            if float(np.hypot(*(C + uj * tt - Pk))) > tl[j] / 2 + max(tl[i] / 2, 5.0) + 5.0:
                continue
            if abs(float(u[0] * uj[1] - u[1] * uj[0])) < math.sin(math.radians(10)):
                if max(float((C - Pk) @ u), float((D - Pk) @ u)) * znak > 5.0:
                    cl = True
            else:
                al = max(al, tl[j] / 2)
        out.append((al, cl))
    return out


def w_eff(o, pero=None):
    """толщина полосы для сравнения с T Клода, px: ширина МИНУС перо (директор TG 2965 п.2) — у «двух граней» своё перо, у заливки — перо листа (медиана «двух
    граней» уровня; нет — 0). Обводка лежит на гранях стены: половина пера снаружи с каждой стороны."""
    return o['W_px'] - (o.get('p_px') or 0.0 if o.get('forma') == 'kontur' else (pero or 0.0))


def tolshchina_ok(o, R, pero=None):
    return 'r2' in o and abs(w_eff(o, pero) - o['T_px']) <= R['polosa_tolshchina_dop'] * o['T_px']


def pokrytie_min(R):
    """(1) `polosa_po_chastyam`: порог покрытия — доля годных кусков от длины БЕЗ проёмов плана и зон стыков/концов (их столбцы вне кусков)."""
    return R['polosa_chasti_pokrytie_min'] if R.get('polosa_po_chastyam') is True else R['polosa_pokrytie_min']


def razryv(cols, nk, ok_k):
    """(1) пропуск посередине полосы прощается только против выреза (проём плана, стык): кусок не на полосе между годными, а столбцы в нём подряд
    (вырезов внутри нет) — разрыв обеих граней, не проём."""
    ok_k = set(ok_k)
    if len(ok_k) < 2:
        return False
    lo, hi = min(ok_k), max(ok_k)
    for n, part in enumerate(np.array_split(cols, nk)):
        if lo < n < hi and n not in ok_k and len(part) > 1 and bool(np.all(np.diff(part) == 1)):
            return True
    return False


def okno_stupeni(st, R, stupen=1):
    """(3) окно середин полосы, см: ступень 1 — T Клода + запас, ступень 2 — не меньше `lesenka_okno_cm`."""
    lim = st.T + R['b_zapas_cm']
    return max(lim, float(R['lesenka_okno_cm'])) if stupen == 2 else lim


def povtoryaet(o, st, R, pero=None):
    """'' — полоса повторяет стену Клода; иначе причина (первая по порядку). Ступень 2 лесенки (o['stupen'] == 2): толщина вне допуска годна —
    толщина листа (ширина минус перо) в o['tolshchina_lista_cm'], удаление — по окну ступени."""
    if 'r2' not in o:
        return o.get('pochemu_net') or 'полосы нет'
    if o['r2'] < R['polosa_r2_min']:
        return 'полосы нет'
    if not tolshchina_ok(o, R, pero):
        if o.get('stupen') != 2:
            return 'толщина не как у Клода'
        o['tolshchina_lista_cm'] = round(max(w_eff(o, pero), 0.0) / st.s, 1)
    if o['pokrytie'] < pokrytie_min(R):
        return 'полоса не по всей длине'
    if o['pokrytie'] < R['polosa_pokrytie_min'] and o.get('razryv'):     # (1) взята только частями — пропуск посередине без проёма не прощаем
        return 'разрыв полосы посередине'
    if 'ugol' not in o:
        return 'угол: кусков мало'
    if abs(o['ugol']) > R['polosa_ugol_dop']:
        return 'угол не как у стены Клода'
    if R.get('polosa_opora'):
        if not para_ok(o, R):
            return 'опоры мало (%s)' % '/'.join('%.2f' % v for v in o.get('opora') or ())
    elif 'L_pol' not in o or not ((1 - R['polosa_dlina_dop']) * o['L_min'] <= o['L_pol'] <= (1 + R['polosa_dlina_dop']) * o['L_max']):
        return 'длина не как у Клода'
    if o['izlom_px'] > max(R['polosa_izlom_dolya'] * o['W_px'], R['polosa_izlom_min_px']):
        return 'излом'
    if abs(o['d_cm']) > okno_stupeni(st, R, o.get('stupen', 1)):
        return 'полоса далеко от оси'
    return ''


def stupen2(g, st, bad_m, R, sg_list=None, pero=None):
    """(3) ступень 2 лесенки (владелец TG 3159): на ступени 1 полосы нет → окно середин `okno_stupeni(…, 2)`, толщина свободная: кандидаты — линии
    профиля (пики) и середины пар линий шириной `lesenka_w_min_cm`…`lesenka_w_max_cm`; каждый — тот же замер и те же проверки, что на ступени 1
    (покрытие, угол, опора по обеим граням, излом). Полоса берётся, только если годная в окне ЕДИНСТВЕННАЯ (годные, чьи середины ближе половины
    ширины + 2 см, — одна полоса). → замер с 'stupen': 2 или {'pochemu_net': …}."""
    lim = okno_stupeni(st, R, 2)
    wmin, wmax = float(R['lesenka_w_min_cm']), float(R['lesenka_w_max_cm'])
    pr = profil(g, st, bad_m, R, half=int(round((lim + wmax / 2.0) * st.s + 10)))
    if pr is None:
        return {'pochemu_net': 'ступень 2: мало столбцов'}
    Dm, valid, half, paper = pr
    D = Dm[:, valid].mean(1)
    xs = np.arange(len(D), dtype=float) - half
    Tpx = st.T * st.s
    sm = np.convolve(D, np.ones(3) / 3, 'same')
    sel = np.where(np.abs(xs) <= (lim + wmax / 2.0) * st.s)[0]
    top = float(sm[sel].max()) if len(sel) else 0.0
    lin = [float(xs[i]) for i in sel if 0 < i < len(sm) - 1 and sm[i] >= sm[i - 1] and sm[i] > sm[i + 1] and sm[i] >= R['polosa_pik_dolya'] * top]
    kand = [(x, max(3.0, 0.5 * Tpx)) for x in lin if abs(x) <= lim * st.s]
    kand += [((a + b) / 2, b - a) for a, b in itertools.combinations(sorted(lin), 2) if wmin * st.s <= b - a <= wmax * st.s and abs(a + b) / 2 <= lim * st.s]
    zam = []
    mer_cm = float(valid.sum()) / st.s                                 # мерная длина: столбцы без проёмов, стыков, концов
    for c0, wg in kand:
        o = _zamer_c(g, D, Dm, valid, half, xs, wg, st, c0, sg_list, R, paper)
        if 'r2' not in o:
            continue
        o.update(T_px=round(Tpx, 2), stupen=2, mer_cm=round(mer_cm, 1))   # толщину сравниваем с Клодом: вне допуска — толщина листа
        nado = max(float(R['lesenka_dlina_min_cm']), float(R['lesenka_dlina_k']) * o['W_cm'])
        if o['W_cm'] < wmin:
            o['pochemu_net'] = 'линия тоньше %g см (размерная, край мебели)' % wmin
        elif mer_cm < nado:                                            # толщина свободная — улика нужна длиннее: полоса короче своей ширины — не стена
            o['pochemu_net'] = 'мерной длины %.0f см мало (нужно %.0f при ширине %.0f)' % (mer_cm, nado, o['W_cm'])
        else:
            o['pochemu_net'] = povtoryaet(o, st, R, pero)
        if not any(abs(o['d_cm'] - z['d_cm']) <= 1.0 and abs(o['W_cm'] - z['W_cm']) <= 1.0 for z in zam):
            zam.append(o)
    if not zam:
        return {'pochemu_net': 'ступень 2: линий нет'}
    good = [o for o in zam if not o['pochemu_net']]
    if not good:
        o = dict(max(zam, key=lambda z: z.get('r2', -1.0)))
        o['pochemu_net'] = 'ступень 2: ' + o['pochemu_net']
        return o
    polosy = []
    for o in sorted(good, key=lambda z: (-z['W_cm'], -z['r2'])):       # перекрывающиеся — одна полоса: берём объемлющую (шире), линии на её гранях — грани
        if not any(abs(o['d_cm'] - p['d_cm']) <= max(o['W_cm'], p['W_cm']) / 2 + 2.0 for p in polosy):
            polosy.append(o)
    if len(polosy) > 1:
        o = dict(polosy[0])
        o['pochemu_net'] = 'ступень 2: полос в окне %d (%s) — не единственная' % (len(polosy), ', '.join('%+.1f' % p['d_cm'] for p in polosy))
        return o
    return dict(polosy[0], kandidat='ступень 2')


def storozh(o, R):
    """сторож 2 (директор 01.12): найденная полоса не пересекает другую найденную больше чем на долю узкой из двух (балкон за наружной стеной)."""
    d, W = o['d_cm'], o['W_cm']
    for dk, Wk in o.get('kand') or []:
        if abs(dk - d) < 1.0:
            continue
        if min(d + W / 2, dk + Wk / 2) - max(d - W / 2, dk - Wk / 2) > R['polosa_peresech_dolya'] * min(W, Wk):
            return True
    return False


def glavnaya_os(wcm):
    """главные направления плана (владелец TG 3033): угол θ0 ∈ [0°, 90°) — максимум гистограммы углов стен по модулю 90°, взвешенной длиной (окно ±5°);
    оси плана — θ0 и θ0 + 90°."""
    ug, ves = [], []
    for A, B in wcm:
        v = np.asarray(B, float) - np.asarray(A, float)
        ug.append(math.degrees(math.atan2(v[1], v[0])) % 90.0)
        ves.append(float(np.hypot(*v)))
    if not ug:
        return 0.0
    ug, ves = np.array(ug), np.array(ves)
    th = np.arange(0.0, 90.0, 0.25)
    dd = np.abs(((ug[None, :] - th[:, None]) + 45.0) % 90.0 - 45.0)
    return float(th[int(np.argmax((np.clip(1 - dd / 5.0, 0, None) * ves[None, :]).sum(1)))])


def otkhod_ot_osej(A, B, th0):
    """на сколько градусов ось стены отходит от ближайшей главной оси плана."""
    v = np.asarray(B, float) - np.asarray(A, float)
    return abs(((math.degrees(math.atan2(v[1], v[0])) - th0) + 45.0) % 90.0 - 45.0)


def _povernut(A, B, deg):
    """концы стены, повёрнутой на deg° вокруг её середины (план, см)."""
    c = (A + B) / 2
    ca, sa = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    M = np.array([[ca, -sa], [sa, ca]])
    return c + M @ (A - c), c + M @ (B - c)


def poisk_ugla(g, st0, A, B, topx, s, bad_m, R, lim_deg):
    """угол рисунка у косой стены: поворот полоски вокруг середины стены (план) в ±lim_deg шагом `polosa_povorot_shag_deg`, где средний тёмный профиль поперёк
    резче всего (линия легла вдоль полоски; у залитой — середина полки ≥ 99 % максимума) → (угол °, Stena повёрнутой оси с T/opens/konec исходной) или None."""
    P = _P()
    sc_all = []
    for a in np.arange(-lim_deg, lim_deg + 1e-9, R['polosa_povorot_shag_deg']):
        A1, B1 = _povernut(A, B, float(a))
        st = P.Stena(topx, s, A1, B1)
        st.T, st.opens, st.konec = st0.T, st0.opens, st0.konec
        pr = profil(g, st, bad_m, R)
        if pr is None:
            continue
        Dm, valid, _half_, _paper = pr
        D = Dm[:, valid].mean(1)
        sm = np.convolve(D, np.ones(3) / 3, 'same')
        sc_all.append((float(sm.max() - np.median(sm)), float(a), st))
    if not sc_all:
        return None
    m = max(range(len(sc_all)), key=lambda j: sc_all[j][0])          # залитая толстая полоса: резкость выходит на полку (чёрное во всю ширину) —
    lo = hi = m                                                          # берём середину полки (≥ 99 % максимума) вокруг лучшего угла
    while lo > 0 and sc_all[lo - 1][0] >= 0.99 * sc_all[m][0]:
        lo -= 1
    while hi < len(sc_all) - 1 and sc_all[hi + 1][0] >= 0.99 * sc_all[m][0]:
        hi += 1
    a_mid = (sc_all[lo][1] + sc_all[hi][1]) / 2
    j = min(range(lo, hi + 1), key=lambda q: abs(sc_all[q][1] - a_mid))
    return sc_all[j][1], sc_all[j][2]


def povorot_po_lin(o, st, A, B):
    """середина полосы по кускам c(x) = kk·x + bb (px поперёк полоски st) → новые концы оси (план, см): (A', B', угол к исходной оси °, сдвиг середины по нормали см).
    A, B — исходные концы стены (полоска st может быть повёрнута)."""
    kk, bb = o['lin']
    nA, nB = st.cm(bb - 0.5 * kk), st.cm(kk * (st.Lpx - 0.5) + bb)     # столбец j полоски — на расстоянии j + 0,5 от начала
    A2, B2 = st.A + st.nrm * nA, st.B + st.nrm * nB
    u0, u2 = (B - A) / max(float(np.hypot(*(B - A))), 1e-9), (B2 - A2) / max(float(np.hypot(*(B2 - A2))), 1e-9)
    ug = math.degrees(math.atan2(u0[0] * u2[1] - u0[1] * u2[0], float(u0 @ u2)))
    n0 = np.array([-u0[1], u0[0]])
    return A2, B2, ug, float(((A2 + B2) / 2 - (A + B) / 2) @ n0)


def dovorot(g, o, st, A, B, na_osi, R, sg=None, pero=None, mer=None):
    """поворот по полосе с доворотом (директор 01.12, 200223 w12 / Воронеж w17: за один замер косая доворачивается не до конца — середины кусков меряются
    в полоске под старым углом): новая ось → замер в полоске по ней → новая линия, до `polosa_povorot_iter` раз, пока угол меняется больше 0,1°;
    замер не прошёл — остаётся прошлый. na_osi(A', B') → (Stena, вырезы) новой оси со стыками и проёмами, пересчитанными по ней. → как `povorot_po_lin`."""
    A2, B2, ug, dmid = povorot_po_lin(o, st, A, B)
    for _ in range(int(R.get('polosa_povorot_iter', 0))):
        st2, bad2 = na_osi(A2, B2)
        o3 = (mer or zamer)(g, st2, bad2, R, sg, pero)                 # mer — замер ступени (лесенка на угле рисунка: stupen2)
        if o3.get('pochemu_net') or 'lin' not in o3:
            break
        if mer is not None and abs(o3['W_cm'] - o['W_cm']) > max(3.0, 0.2 * o['W_cm']):   # толщина свободная — доворот только по той же полосе
            break                                                       # (Воронеж w27: со стыками новой оси — грань-линия 5 см вместо полосы 48)
        r = povorot_po_lin(o3, st2, A, B)
        sdv = abs(r[2] - ug)
        A2, B2, ug, dmid = r
        if sdv <= 0.1:
            break
    return A2, B2, ug, dmid


def bezuprechna(o, st, R):
    """(Б, `polosa_bezuprechna`) полоса безупречна: покрытие ≥ bezupr_pokrytie_min, опора ОБЕИХ граней ≥ bezupr_opora_min, ширина в ±bezupr_tolsh_dop·T
    Клода, прошедшая полоса единственная. Такой — предел сдвига ступени 2 (Воронеж a1-211010 w6: Клод положил ось на внешнюю грань стыка)."""
    if R.get('polosa_bezuprechna') is not True:
        return False
    op = o.get('opora') or ()
    return (len(op) == 2 and min(op) >= float(R['bezupr_opora_min']) and o.get('pokrytie', 0.0) >= float(R['bezupr_pokrytie_min'])
            and abs(o.get('W_cm', 0.0) - st.T) <= float(R['bezupr_tolsh_dop']) * st.T and len(o.get('prosli') or ()) == 1)


def predlozhenie(o, st, R, pov=None):
    """замер → предложение для podtyanut (метка 'polosa': толщина в воротах чернил — T Клода). pov — поворот по полосе (A', B', угол °, сдвиг середины см,
    косая, предел °): стена встаёт на линию полосы концами порознь (владелец TG 3020/3033)."""
    P = _P()
    base = {'polosa': True, 't_cm': round(st.T, 1), 'uv': 1.0, 'd_cm': o.get('d_cm'), 'varianty': {'kriv': o.get('d_cm')},
            'polosa_zamer': {k: o.get(k) for k in ('forma', 'W_cm', 'r2', 'sg', 'ugol', 'izlom_px', 'pokrytie', 'L_pol', 'L_min', 'L_max', 'kandidat', 'prosli',
                                                   'ugol_poiska_deg', 'povorot_net', 'opora', 'progib_cm') if k in o}}
    if pov is not None:
        A2, B2, ug, dmid, kos, lim_deg = pov
        base.update(d_cm=round(dmid, 1), povorot={'A': [round(float(v), 2) for v in A2], 'B': [round(float(v), 2) for v in B2], 'ugol_deg': round(ug, 2),
                                                  'kosaya': kos, 'predel_deg': lim_deg})
    if R.get('polosa_lesenka') is True:                                # (3) лесенка: на какой ступени взята (и почему нет на 2-й)
        base['stupen'] = o.get('stupen', 1)
        if o.get('stupen2_net'):
            base['stupen2_net'] = o['stupen2_net']
        if o.get('tolshchina_lista_cm') and o.get('stupen') == 2:      # толщина с листа: ворота чернил и план — по ней
            base.update(t_cm=o['tolshchina_lista_cm'], tolshchina_lista_cm=o['tolshchina_lista_cm'])
    if o.get('pochemu_net'):
        return dict(base, reshenie='net', prichina='полоса: ' + o['pochemu_net'])
    d = base['d_cm']
    if pov is None and abs(d) < P.d_min(R, st.s):
        return dict(base, reshenie='na_meste', prichina='на месте')
    lim = P.predel_vida(st.T, R)
    if o.get('stupen') == 2:                                           # (3) ступень 2 — свой предел сдвига
        lim = max(lim, float(R['lesenka_predel_cm']))
    elif abs(d) > lim and bezuprechna(o, st, R):                       # (Б) безупречной полосе ступени 1 — предел ступени 2
        lim = max(lim, float(R['lesenka_predel_cm']))
        base['predel_bezuprechnoj'] = round(lim, 1)
    if R.get('polosa_predel_max_cm'):                                  # шаг 0 принят — малый предел шага 1
        lim = min(lim, R['polosa_predel_max_cm'])
    if abs(d) > lim:
        return dict(base, reshenie='net', prichina='полоса: сдвиг больше предела')
    if pov is not None and abs(pov[2]) > pov[5]:
        return dict(base, reshenie='net', prichina='полоса: поворот %.1f° больше предела %.0f°' % (pov[2], pov[5]))
    if storozh(o, R):
        return dict(base, reshenie='net', prichina='полоса: пересекает другую полосу')
    if pov is not None:
        return dict(base, reshenie='dvigat', prichina='Б-полоса: поворот на линию полосы (%s)' % ('косая' if pov[4] else 'ровная'), predel_cm=round(lim, 1))
    return dict(base, reshenie='dvigat', prichina='Б-полоса: к середине полосы', predel_cm=round(lim, 1))


def _steny_celi(walls, wcm, opens, topx, s, k, celi, TC, R):
    P = _P()
    tl = [t_klod(w, k) for w in walls]
    sty = {}
    for i in celi:
        st = P.Stena(topx, s, wcm[i][0], wcm[i][1])
        st.T, st.opens, st.konec = tl[i], opens.get(i, []), konec_info(i, wcm, tl)
        sty[i] = (st, P._bad(i, wcm, opens, TC, R))
    return sty


def _sg_pero(rez, R):
    """σ и перо листа по замерам первого прохода (своя σ): перо — медиана «двух граней» в допуске толщины, σ — медиана σ стен с полосой в допуске."""
    dob = [o for o in rez.values() if o.get('r2', 0.0) >= R['polosa_r2_min']]
    ps = [o['p_px'] for o in dob if o['forma'] == 'kontur' and tolshchina_ok(o, R)]
    pero = float(np.median(ps)) if len(ps) >= R['polosa_pero_sten_min'] else None   # перо листа — для заливки (ширина минус перо); одна стена за лист не решает
    # (стенд v2, spb-14409196: перо 12 px по одной w15 отбросило 13 стен «толщина не как у Клода», на виде 5 с ошибкой w15 те же стены подтянуты)
    sgs = [o['sg'] for o in dob if tolshchina_ok(o, R, pero)]
    return (float(np.median(sgs)) if sgs else None), pero


def sg_lista(g, walls, wcm, opens, topx, s, k, celi, TC, R):
    """(σ, перо) листа по стенам celi уровня — для исходного плана Клода (директор 01.12: одно число на лист до шага 1, шаг 1 не меняет свой вход)."""
    sty = _steny_celi(walls, wcm, opens, topx, s, k, celi, TC, R)
    return _sg_pero({i: zamer(g, st, bad, R) for i, (st, bad) in sty.items()}, R)


def _ustojchiva(o, o_svoj, R):
    """'' — полоса, принятая при σ листа, есть и при своей σ (середина в `polosa_sg_dop_cm`); иначе причина (директор 01.12, 200223 w19: ниша шкафа проходила
    только при σ листа, сдвинутой после 1-го прогона)."""
    if not R.get('polosa_sg_oba') or o.get('pochemu_net') or o_svoj is o:
        return ''
    if any(abs(d - o['d_cm']) <= R['polosa_sg_dop_cm'] for d, _w in o_svoj.get('prosli') or []):
        return ''
    return 'при своей σ полосы нет (%s)' % (o_svoj.get('pochemu_net') or 'другая середина')


_ZADACHA = None                                                         # (функция, ключи) для дочерних процессов: достаются по номеру, большие данные (лист) не пересылаются


_STENA_ATTR = ('vyrezy', 'okna_lista', 'opens')                         # что `profil` дописывает в объект стены: следующий проход (σ листа, лесенка) читает это от предыдущего


def _zapusk(n):
    fn, keys, ob = _ZADACHA
    r = fn(keys[n])
    if ob is None:
        return r, None
    o = ob(keys[n])
    return r, {a: getattr(o, a) for a in _STENA_ATTR if hasattr(o, a)}


def _po_stenam(fn, keys, R, ob=None):
    """{ключ: fn(ключ)} по порядку ключей — параллельно в `polosa_potokov` процессах (fork), если их > 1 и ключей больше одного. Замеры разных стен независимы (общее — только
    чтение листа и правил), результат тот же, что по очереди. Любой сбой пула (нет fork, нельзя переслать ответ, дочерний упал) — считаем по очереди, как раньше.
    ob(ключ) — объект стены, который fn меняет (`profil` дописывает ему вырезы, окна и проёмы): из дочернего процесса эти атрибуты возвращаются и ставятся в родителе, как если бы
    считали здесь (иначе следующий проход не видит окон от первого: опора граней разошлась на сотых — найдено сверкой с последовательным счётом).
    Сторож зависания: fork многопоточного процесса (потоки OpenCV/BLAS) может отдать ребёнку занятый замок — тот встаёт навсегда (поймано замером: 4 процесса на futex, 52 мин).
    Ответа очередной стены нет дольше `polosa_potokov_zhdat_s` (120 с; одна стена — секунды) → пул убиваем (`terminate`), считаем по очереди.
    T-20261202-6 ч. 2: на хорошо поставленном листе подтяжка шла 3–4 мин (замер всех стен), каждая стена считалась одна за другой."""
    global _ZADACHA
    n = min(int(R.get('polosa_potokov') or 1), len(keys), os.cpu_count() or 1)
    if n > 1 and _ZADACHA is None:
        res = None
        try:
            import multiprocessing as mp
            _ZADACHA = (fn, keys, ob)
            pool = mp.get_context('fork').Pool(n)
            try:
                it = pool.imap(_zapusk, range(len(keys)), chunksize=1)
                res = [it.next(timeout=float(R.get('polosa_potokov_zhdat_s') or 120)) for _ in keys]
                pool.close()
            finally:
                pool.terminate()                                        # после close() — просто уборка; при сбое/зависании — убить детей
                _ZADACHA = None
        except Exception as e:  # noqa: BLE001 — пул не сработал (в т.ч. таймаут): по очереди
            _ZADACHA = None
            res = None
            # в журнал задания (stderr туда же): раньше откат был немым, и долгий замер на сайте не отличить от отката (T-20261203-14s)
            print('[polosa] пул замеров откатился — считаю по очереди (%s: %s; стен %d)' % (type(e).__name__, str(e)[:200], len(keys)), file=sys.stderr, flush=True)
        if res is not None:
            if ob is not None:
                for kk, (_r, att) in zip(keys, res):
                    for a, v in (att or {}).items():
                        setattr(ob(kk), a, v)
            return {kk: r for kk, (r, _a) in zip(keys, res)}
    return {i: fn(i) for i in keys}


def polosa_urovnya(g, walls, wcm, opens, topx, s, k, celi, TC, R, sgp=None):
    """предложения Б-полосы стенам celi (индексы) уровня → {i: предложение}. Два прохода: σ листа — медиана σ стен с полосой в допуске толщины
    (sgp — (σ, перо) листа, посчитанные по исходному плану Клода, `sg_lista`; None — по этим стенам). `polosa_sg_oba` — полоса принята, только если
    проходит и при σ листа, и при своей σ."""
    global _JAC
    _JAC = bool(R.get('polosa_jac'))
    sty = _steny_celi(walls, wcm, opens, topx, s, k, celi, TC, R)
    rez0 = _po_stenam(lambda i: zamer(g, sty[i][0], sty[i][1], R), list(sty), R, lambda i: sty[i][0])
    sg, pero = _sg_pero(rez0, R) if sgp is None else sgp
    rez = rez0
    if sg is not None or pero:
        rez = _po_stenam(lambda i: zamer(g, sty[i][0], sty[i][1], R, sg, pero), list(sty), R, lambda i: sty[i][0])
        for i in rez:
            pn = _ustojchiva(rez[i], rez0[i], R)
            if pn:
                rez[i] = dict(rez[i], pochemu_net=pn)
    if not R.get('polosa_povorot'):
        return _po_stenam(lambda i: lesenka(g, sty[i][0], sty[i][1], rez[i], predlozhenie(rez[i], sty[i][0], R), R, sg, pero), list(sty), R, lambda i: sty[i][0])
    # поворот по полосе (владелец TG 3020/3033): косая — ось Клода отходит больше polosa_kosaya_deg от осей листа (list: горизонталь/вертикаль листа)
    # или от главных осей плана (plan: гистограмма углов стен) — Воронеж: дом по диагонали, ошибка Клода внутри диагонального семейства → list
    th0 = glavnaya_os(wcm) if R.get('polosa_kosaya_osi') == 'plan' else 0.0
    P = _P()
    tl = [t_klod(w, k) for w in walls]

    def razbor(i):
        st, bad = sty[i]
        A, B = np.asarray(wcm[i][0], float), np.asarray(wcm[i][1], float)
        kos = otkhod_ot_osej(A, B, th0) > R['polosa_kosaya_deg']
        lim_deg = R['polosa_povorot_kosoj_deg'] if kos else R['polosa_povorot_rovnoj_deg']
        o, pov = rez[i], None
        ugol_r = None

        def na_osi(A2, B2, i=i):                                        # стена на новой оси: стыки и проёмы — по ней (как во 2-м прогоне)
            wc = list(wcm)
            wc[i] = (A2, B2)
            st2 = P.Stena(topx, s, A2, B2)
            st2.T, st2.opens, st2.konec = tl[i], opens.get(i, []), konec_info(i, wc, tl)
            return st2, P._bad(i, wc, opens, TC, R)
        if not o.get('pochemu_net') and 'lin' in o:
            A2, B2, ug, dmid = dovorot(g, o, st, A, B, na_osi, R, sg, pero)
            if abs(ug) > lim_deg:                                       # доворот вывел за предел — первый замер, как без доворота
                A2, B2, ug, dmid = povorot_po_lin(o, st, A, B)
            if R['polosa_povorot_min_deg'] < abs(ug) <= lim_deg:          # ровная с углом больше 3° — как раньше, параллельно к середине
                pov = (A2, B2, ug, dmid, kos, lim_deg)
        elif kos:                                                       # косая, на своей оси полосы нет — ищем угол рисунка в пределе (угол пары = предел)
            r = poisk_ugla(g, st, A, B, topx, s, bad, R, lim_deg)
            if r is not None and abs(r[0]) > R['polosa_povorot_min_deg']:
                o2 = zamer(g, r[1], bad, R, sg, pero)
                sgp2 = (sg, pero)
                if sg is not None or pero is not None:
                    o2s = zamer(g, r[1], bad, R)                        # своя σ повёрнутой полоски
                    if R.get('polosa_sg_oba'):                          # нужна и при σ листа, и при своей
                        pn = _ustojchiva(o2, o2s, R)
                        o2 = dict(o2, pochemu_net=pn) if pn else o2
                    elif o2.get('pochemu_net') or 'lin' not in o2:
                        o2, sgp2 = o2s, (None, None)                    # σ листа не подошла повёрнутой полоске — как в первом проходе (своя σ)
                if not o2.get('pochemu_net') and 'lin' in o2:
                    A2, B2, ug, dmid = dovorot(g, o2, r[1], A, B, na_osi, R, *sgp2)
                    if abs(ug) > lim_deg:                               # доворот вывел за предел — угол поиска и первый замер, как без доворота
                        A2, B2, ug, dmid = povorot_po_lin(o2, r[1], A, B)
                    o, pov = dict(o2, ugol_poiska_deg=r[0]), (A2, B2, ug, dmid, kos, lim_deg)
                else:
                    o = dict(o, povorot_net='угол рисунка %.2f°: %s' % (r[0], o2.get('pochemu_net') or 'нет уклона'))
                    ugol_r = r
        return lesenka(g, st, bad, o, predlozhenie(o, st, R, pov), R, sg, pero,
                       ugol=(ugol_r, A, B, na_osi, kos, lim_deg) if ugol_r is not None else None)
    return _po_stenam(razbor, list(sty), R)


def lesenka(g, st, bad, o, pr, R, sg=None, pero=None, ugol=None):
    """(3) лесенка порогов (владелец TG 3159): ступень 1 (замер целиком, куски, поиск угла косой) полосы не нашла — ступень 2 (`stupen2`); её
    предложение берётся, только если прошло ВСЁ (предел ступени, сторож) — иначе остаётся отказ ступени 1 с причиной ступени 2 в журнале
    (стена, что ехала цепочкой или концами, не теряет этого из-за чужой полосы ступени 2)."""
    if R.get('polosa_lesenka') is not True or not o.get('pochemu_net') or pr.get('reshenie') != 'net':
        return pr
    s2 = stupen2(g, st, bad, R, sg, pero)
    if s2.get('pochemu_net'):
        net = s2['pochemu_net']
    else:
        p2 = predlozhenie(s2, st, R)
        if p2.get('reshenie') == 'dvigat':
            return p2
        net = p2.get('prichina')
    if ugol is not None and R.get('polosa_lesenka_ugol') is True:       # (4) ступень 2 и на угле рисунка, найденном поиском косой
        r, A, B, na_osi, kos, lim_deg = ugol
        s3 = stupen2(g, r[1], bad, R, sg, pero)
        if s3.get('pochemu_net') or 'lin' not in s3:
            net = '%s; на угле рисунка %.2f°: %s' % (net, r[0], s3.get('pochemu_net') or 'нет линии')
        else:
            A2, B2, ug, dmid = dovorot(g, s3, r[1], A, B, na_osi, R, sg, pero, mer=stupen2)
            if abs(ug) > lim_deg:
                A2, B2, ug, dmid = povorot_po_lin(s3, r[1], A, B)
            p3 = predlozhenie(dict(s3, ugol_poiska_deg=r[0]), r[1], R, (A2, B2, ug, dmid, kos, lim_deg))
            if p3.get('reshenie') == 'dvigat':
                return dict(p3, ugol_risunka_stupen=2)
            net = '%s; на угле рисунка %.2f°: %s' % (net, r[0], p3.get('prichina'))
    return dict(pr, stupen=1, stupen2_net=net)
