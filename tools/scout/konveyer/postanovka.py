#!/usr/bin/env python3
"""Постановка формы — ОДНА для всех конвейеров (план forma-postanovka-01, совет 307, владелец TG 5290–5298).

Что делает (по сырой форме нейросети, до карточки): 0) читает без прежних масштабов узлов; 1) очищает: тело = крупнейшая связная часть + касающиеся,
оторванный кусок ≤ 3 % площади тела — отрезан и помечен, больше — брак; 2) низ по телу (наклон ≤ 15° принимаем; больше — «не проверено: низ»);
3) поворот в плане по модулю 90° двумя свидетелями (грани и наименьшая коробка проекции), расходятся — решает силуэт ближе к фото;
4) перёд = сторона, обращённая к камере фото (силуэт по 4 поворотам; 180° — тот же ряд), «построена вглубь» (длинная сторона карточки ушла в глубину) — брак генерации;
5) мерки в СВОИХ осях тела ДО растяжки по карточке: пропорции (≤ 20 % годна, 20–75 % глазом, > 75 % брак), трапеция, наклон стоек;
6) сторож формы против фото (`forma_check.check`, он сам меряет углы/дыры/силуэт), опоры с допуском max(4 мм, 0,5 % длины) и полом по низам трёх ножек.
Всё, чего измерить нельзя, — «не проверено» с причиной, не брак. Каскад ориентации `orient_worker` и VLM здесь НЕ зовутся (совет 307 п.10).
Пороги — стартовые (в `DEFAULTS`), правятся по пробе.

`postanovka(glb_syroy, rgba, kar)` → словарь: статус (`godna` / `brak` / `ne_provereno`), причины [{kod, tekst}], шаги (числа каждого), тело (V, F в метрах, y вверх, пол y=0),
матрица M (сырая вершина → поставленная, без растяжки).
`--proba` — прогон на готовых сырых GLB (23 брака + контроль годных), CPU, без денег; результат — паспорт пробы и листы «было/стало».
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import time

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (_HERE, os.path.dirname(_HERE), os.path.join(os.path.dirname(_HERE), 'salad', 'trellis')):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def rules(put: str | None = None) -> dict:
    """Пороги и списки кодов — единственное место: tools/scout/rules/forma-postanovka.json (ключи с «_» — комментарии)."""
    put = put or os.path.join(os.path.dirname(_HERE), "rules", "forma-postanovka.json")
    with open(put, encoding="utf-8") as fh:
        return {k: v for k, v in json.load(fh).items() if not k.startswith("_")}


DEFAULTS = rules()


def razdelit(prichiny: list, R: dict | None = None) -> tuple[list, list]:
    """Причины [{kod, tekst}] → (твёрдый брак, сомнение) по спискам кодов правил (совет 312, путь В). Код вне обоих списков — сомнение."""
    R = R or DEFAULTS
    tverd = set(R.get("tverdyj_brak") or ())
    return [p for p in prichiny if p["kod"] in tverd], [p for p in prichiny if p["kod"] not in tverd]


# ---------- вспомогательное ----------
def _libs():
    import mesh_rovno_razmer as RR
    import forma_check as FC
    import mesh_c_pose as P
    return RR, FC, P


def _gab(V):
    return V.max(0) - V.min(0)


def _poverh(V, F):
    t = V[F]
    return 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)


def _podrezat(V, F, maska):
    """Только грани по маске, вершины перенумерованы."""
    Fm = F[maska]
    u, inv = np.unique(Fm, return_inverse=True)
    return V[u], inv.reshape(Fm.shape)


def _yaw(theta):
    c, s = math.cos(theta), math.sin(theta)
    return np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]])


def _pol_i_centr(V):
    """Пол y=0, центр плана в нуле (только сдвиг)."""
    lo, hi = V.min(0), V.max(0)
    return V - np.array([(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2])


# ---------- 1. очистка ----------
def kuski(V, F, R):
    """Тело = крупнейшая связная часть по площади + все, что её касаются (зазор между поверхностями < kusok_kasaetsya габарита).
    Оторванное: доля площади тела ≤ kusok_otrezat_do — отрезаем и помечаем, больше — брак. → (V, F тела, отчёт, брак[])."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    import forma_check as FC
    diag = float(np.linalg.norm(_gab(V)))
    q = np.round(V / (diag * 1e-4)).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    Fw = inv[F]
    n = int(inv.max()) + 1
    e = np.concatenate([Fw[:, [0, 1]], Fw[:, [1, 2]]])
    g = coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n))
    nc, lab = connected_components(g, directed=False)
    fl = lab[Fw[:, 0]]
    ar = _poverh(V, F)
    ca = np.bincount(fl, weights=ar, minlength=nc)
    main = int(np.argmax(ca))
    keep = fl == main
    rep = {'kuskov_vsego': int(nc), 'otrezano': [], 'krupnye': []}
    brak = []
    if nc > 1:
        tree = cKDTree(FC._surface_samples(V, F[fl == main], 40000))
        for c in np.argsort(-ca):
            c = int(c)
            if c == main:
                continue
            dolya = float(ca[c] / ca[main])
            if dolya < R['kusok_shum']:
                continue
            Fi = F[fl == c]
            gap = float(tree.query(FC._surface_samples(V, Fi, 3000))[0].min()) / diag
            item = {'dolya_ploshchadi': round(dolya, 4), 'zazor_dolya_gabarita': round(gap, 4), 'granej': int(len(Fi))}
            if gap < R['kusok_kasaetsya']:
                keep |= (fl == c)                                       # касается — часть изделия
            elif dolya <= R['kusok_otrezat_do']:
                rep['otrezano'].append(item)
            else:
                rep['krupnye'].append(item)
                brak.append(('lishnij_kusok', f'оторванный кусок {item["dolya_ploshchadi"] * 100:.1f} % площади тела (> {R["kusok_otrezat_do"] * 100:g} %), зазор {gap * 100:.1f} % габарита'))
    Vb, Fb = _podrezat(V, F, keep)
    rep['telo_ploshchad_dolya'] = round(float(ar[keep].sum() / ar.sum()), 4)
    return Vb, Fb, rep, brak


# ---------- 2. низ ----------
def niz(V, R, RR):
    n, deg, share = RR.bottom(V)
    tmin, ng = RR.bottom_min_tilt(V)
    rep = {'nakl_grani_grad': round(float(deg), 2), 'nakl_znachimoj_grad': round(float(tmin), 2), 'dolya_niza': round(float(share), 3), 'znachimyh_granej': int(ng)}
    if share <= 0:
        rep['zametka'] = 'плоской нижней грани нет (круглое/мягкое): низ не выровнен'
        return np.eye(3), rep, None
    tilt = min(deg, tmin)
    if tilt > R['niz_max_grad']:
        from . import na_polu as NP
        if NP.verh_rovnyj(V):
            rep['zametka'] = f'нижняя грань наклонена на {tilt:.1f}°, но крышка ровная: стоит как в сетке'
            return np.eye(3), rep, None
        return None, rep, f'низ: наклон {tilt:.1f}° > {R["niz_max_grad"]:g}° — положение неясно'
    M = np.eye(3)
    if deg <= R['niz_max_grad'] and deg >= RR.LEVEL_MIN_DEG:
        M = RR.rot_to_down(n)
        rep['povernuto_nizom_grad'] = round(float(deg), 2)
    elif deg > R['niz_max_grad']:
        rep['zametka'] = f'наибольшая нижняя грань наклонена на {deg:.1f}°, ровная значимая — {tmin:.1f}°: выровнено по ней не стали'
    return M, rep, None


def niz_po_karte(V, F, card):
    """Мягкому без плоского дна (подушка) низ не ищем — ставим по карточке: самая тонкая ось сетки (по поверхности) ложится вдоль тонкой стороны карточки
    (размер, которого в карточке нет, — это толщина; все три есть — самый малый). → (M, отчёт)."""
    net = [i for i, x in enumerate(card or []) if not x]
    if card and len(net) == 1:
        i = net[0]
    elif card and not net and sorted(card)[0] < 0.8 * sorted(card)[1]:
        i = int(np.argmin(card))
    else:
        return np.eye(3), {'po_karte': 'тонкой стороны по карточке нет: стоит как в сетке'}
    tri = V[F]
    s = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    c = tri.mean(1)
    c = c - (c * s[:, None]).sum(0) / s.sum()
    u = np.linalg.eigh((c * s[:, None]).T @ c)[1][:, 0]
    if u[2 if i != 2 and abs(u[2]) > 0.5 else i] < 0:          # знак оси случаен: лицо (смотрело в камеру, +z) кладём вверх
        u = -u
    v, co = np.cross(u, np.eye(3)[i]), float(u[i])
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    M = np.eye(3) + K + K @ K / (1 + co)
    return M, {'po_karte': 'тонкая ось → ' + 'ШВГ'[i], 'povernuto_grad': round(math.degrees(math.acos(min(1.0, co))), 2)}


def simmetrichno(V, grad, R):
    """Тело совпадает с собой после поворота на grad° вокруг вертикали: 95 % точек после поворота не дальше `simmetriya_dopusk` габарита. → (да/нет, отклонение)."""
    from scipy.spatial import cKDTree
    P = V - np.array([(V[:, 0].min() + V[:, 0].max()) / 2, 0.0, (V[:, 2].min() + V[:, 2].max()) / 2])
    idx = np.random.default_rng(0).choice(len(P), min(len(P), 20000), replace=False)
    d = cKDTree(P).query(P[idx] @ _yaw(math.radians(grad)).T)[0]
    dev = float(np.percentile(d, 95) / _gab(V).max())
    return dev <= R['simmetriya_dopusk'], round(dev, 4)


def simmetriya_nuzhna(role, R, name: str = '') -> bool:
    """Правило «симметричному перёд не нужен» — только типам из списка `simmetriya_roli`: у мебели с дверцами и ящиками перёд есть, даже если силуэты одинаковы.
    `simmetriya_ne` (в роли или названии) снимает: «столик» по началу слова берёт и прикроватный, и туалетный — у них перёд есть (совет 25)."""
    t = f'{role or ""} {name or ""}'.lower()
    if any(w in t for w in R.get('simmetriya_ne', [])):
        return False
    return bool(R.get('simmetriya_pered')) and any((role or '').lower().startswith(w) for w in R.get('simmetriya_roli', []))


def razobrat_storozha(fc: dict) -> tuple[list, list]:
    """Что сторож формы оставил «не проверенным» → (решает глаз, не измерено). Угол, который измерен и отдан глазу («глазом: …»), не числится неизмеренным."""
    fc_ne = fc.get('не_проверено') or []
    glaz = [x for x in fc_ne if 'глазом:' in x]
    ne = [x for x in fc_ne if x not in glaz]
    if fc.get('итог') != 'не проверено' or (glaz and not ne):
        ne = []
    elif not ne:
        ne = ['нет причины']
    return ['сторож формы: ' + x.replace('глазом: ', '') for x in glaz], ['сторож формы: ' + x for x in ne]


def nozhki_snizu(W, zona: float, max_dolya: float) -> list:
    """Раздельные пятна вершин нижней полосы в плане (ножки) → списки номеров вершин; широкое пятно (цоколь, корпус) не ножка."""
    from scipy import ndimage
    h = W[:, 1] - W[:, 1].min()
    vn = np.flatnonzero(h <= zona * np.ptp(W[:, 1]))
    side = max(np.ptp(W[:, 0]), np.ptp(W[:, 2]))
    ij = np.floor((W[vn][:, [0, 2]] - W[:, [0, 2]].min(0)) / (side / 64)).astype(int) + 1
    img = np.zeros(ij.max(0) + 3, bool)
    img[ij[:, 0], ij[:, 1]] = True
    lab, m = ndimage.label(ndimage.binary_dilation(img), structure=np.ones((3, 3)))
    k = lab[ij[:, 0], ij[:, 1]]
    pyatna = [vn[k == i] for i in range(1, m + 1)]
    return [s for s in pyatna if len(s) >= 4 and np.ptp(W[s][:, [0, 2]], axis=0).max() <= max_dolya * side]


def nozhki_na_polu(W, dop: float | None = None, R: dict | None = None) -> bool:
    """Мебель стоит на ножках (≥3 раздельных пятна) и все они на полу — на любом уровне до niz_nogi_zona_shire:
    коротышка выше обычной полосы отдельным пятном видна лишь на своём уровне."""
    import shag_forma as SF
    R = R or DEFAULTS
    z, md = SF.DEFAULTS['noga_zona'], SF.DEFAULTS['noga_max_dolya']
    if dop is None:
        dop = max(SF.DEFAULTS['noga_dopusk_mm'] / 1000 * _gab(W).max(), SF.DEFAULTS['noga_dopusk_dolya'] * _gab(W)[1])
    if len(nozhki_snizu(W, z, md)) < 3:
        return False
    pol = W[:, 1].min()
    return all(W[p, 1].min() - pol <= dop for u in np.arange(z, R['niz_nogi_zona_shire'] + 1e-9, 0.01) for p in nozhki_snizu(W, u, md))


def naklon_ploskostej(V, F):
    """Наклон почти горизонтальных граней (крышка, сиденье, полки) от горизонта, град; None — таких граней мало."""
    t = V[F]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    s = np.linalg.norm(n, axis=1)
    n = n / (s[:, None] + 1e-15)
    n[n[:, 1] < 0] *= -1
    osj = np.array([0.0, 1.0, 0.0])
    for porog in (25, 15, 10, 8, 8):
        m = n @ osj > np.cos(np.radians(porog))
        if s[m].sum() < 0.03 * s.sum():
            return None
        x = (n[m] * s[m, None]).sum(0)
        osj = x / np.linalg.norm(x)
    return float(np.degrees(np.arccos(min(1.0, osj[1]))))


def niz_po_nozhkam(V, F, M, R):
    """Мебель на ножках без плоского дна (З22): пол — по НИЖНИМ ТОЧКАМ НОЖЕК, а не по крупнейшей грани корпуса. M — что дал `niz` (None — не решил).
    Берём только поворот, при котором на полу ВСЕ ножки и крышка/сиденье не заваливаются; ножки разной длины поворотом не лечатся — это брак формы (`opory`).
    → (M, отчёт) или None (ничего не менять)."""
    from scipy import optimize
    from scipy.spatial import ConvexHull
    import shag_forma as SF
    z, md = SF.DEFAULTS['noga_zona'], SF.DEFAULTS['noga_max_dolya']
    M0 = np.eye(3) if M is None else M
    A = V @ M0.T
    dop = max(SF.DEFAULTS['noga_dopusk_mm'] / 1000 * _gab(A).max(), SF.DEFAULTS['noga_dopusk_dolya'] * _gab(A)[1])   # модель ~1 ед. ≈ 1 м
    hv = np.unique(ConvexHull(V).vertices)

    def povorot(x):
        (ca, cb), (sa, sb) = np.cos(x), np.sin(x)
        return np.array([[cb, -sb, 0], [sb, cb, 0], [0, 0, 1]]) @ np.array([[1, 0, 0], [0, ca, -sa], [0, sa, ca]])

    def zazory(W, pyatna):
        pol = W[:, 1].min()
        return np.array([W[s, 1].min() - pol for s in pyatna])

    for zona in (R['niz_nogi_zona_shire'], 2 * z - 0.04, z):          # у заваленной модели дальние ножки выше обычной полосы
        L = nozhki_snizu(A, zona, md)
        if len(L) < 3:
            continue
        byl = zazory(A, L)
        if byl.max() <= dop:
            continue
        idx = np.concatenate([hv] + L)
        B, gde = A[idx], np.cumsum([len(hv)] + [len(s) for s in L])

        def cel(x, B=B, gde=gde):
            y = B @ povorot(x)[1]
            return max(y[a:b].min() for a, b in zip(gde[:-1], gde[1:])) - y.min() + 1e-3 * np.abs(x).sum()

        best = min((optimize.minimize(cel, x0, method='Nelder-Mead', options={'xatol': 1e-4, 'fatol': 1e-6, 'maxiter': 600})
                    for x0 in ([0, 0], [0.15, 0], [-0.15, 0], [0, 0.15], [0, -0.15])), key=lambda r: r.fun)
        M1 = povorot(best.x) @ M0
        W = V @ M1.T
        L1 = nozhki_snizu(W, z, md)
        ugol = math.degrees(math.acos(float(np.clip(M1[1, 1], -1, 1))))
        if len(L1) < 3 or zazory(W, L).max() > dop or ugol > R['niz_nogi_max_grad']:
            continue
        if not nozhki_na_polu(W, dop, R):          # иначе «починка» ложная: коротышки остались в воздухе (кресло 567751)
            continue
        do, posle = naklon_ploskostej(A, F), naklon_ploskostej(W, F)
        if posle is None:
            if len(L) < 4:                                                          # три точки ложатся на пол всегда — без крышки проверить нечем
                continue
        elif posle > max(R['niz_nogi_ploskost_grad'], do or 0.0):
            continue
        return M1, {'nozhek': len(L1), 'povernuto_grad': round(ugol, 2), 'zazor_byl_dolya': round(float(byl.max() / _gab(A)[1]), 4),
                    'ploskosti_grad': None if posle is None else round(posle, 2)}
    return None


# ---------- 3. поворот в плане ----------
def _koroben_yaw(V):
    """Поворот φ (градусы, −45…45), при котором прямоугольник плана тела наименьший; None — круглое (площадь почти не зависит от угла)."""
    from scipy.spatial import ConvexHull
    p = V[:, [0, 2]]
    try:
        h = p[ConvexHull(p).vertices]
    except Exception:
        return None, None

    def area(phi):
        c, s = math.cos(math.radians(phi)), math.sin(math.radians(phi))
        x = h[:, 0] * c - h[:, 1] * s
        z = h[:, 0] * s + h[:, 1] * c
        return float(np.ptp(x) * np.ptp(z))
    grid = [(area(phi), phi) for phi in np.arange(-45, 45.001, 0.5)]
    a0, phi0 = min(grid)
    fine = [(area(phi), phi) for phi in np.arange(phi0 - 0.5, phi0 + 0.501, 0.05)]
    a1, phi1 = min(fine)
    amax = max(a for a, _ in grid)
    if (amax - a1) / amax < 0.02:
        return None, round((amax - a1) / amax, 4)
    return float(phi1), round((amax - a1) / amax, 4)


def _svideteli(V, F, RR):
    """Два свидетеля: φ_грани (по вертикальным граням) и φ_коробка (наименьшая коробка проекции). Оба — поворот ВОКРУГ y, который ставит тело по осям (RR._yaw_mat(φ°))."""
    d = RR.faces_dirs(V, F)
    fa = None if d is None else -float(d['yaw'])                  # так же, как plan_fix: _yaw_mat(−yaw)
    fb, kruglost = _koroben_yaw(V)
    return fa, fb, {'grani_grad': None if fa is None else round(fa, 2), 'korobka_grad': None if fb is None else round(fb, 2), 'okruglost': kruglost,
                    'koncentraciya_granej': None if d is None else round(float(d['R']), 3)}


def _raznica90(a, b):
    d = (a - b) % 90.0
    return d if d <= 45 else 90 - d


def krugloe_v_plane(V, R, card=None):
    """Тело вращения (круглый стол, пуф): выпуклая оболочка тела в плане — круг, разброс радиуса границы ≤ `kruglost_cv_max`, и по карточке Ш ≈ Г (≤ `kruglost_karta_dolya`).
    У такого тела «перёд» не определён и не нужен: любая сторона равноценна (З1: столик 122989, круглый на конусе). → (да/нет, {'cv_tela', 'sh_k_g'})."""
    from scipy.spatial import ConvexHull
    p = V[:, [0, 2]]
    try:
        h = p[ConvexHull(p).vertices]
    except Exception:  # noqa: BLE001
        return False, {'prichina': 'оболочка не построена'}
    e = np.roll(h, -1, axis=0) - h
    dl = np.hypot(e[:, 0], e[:, 1])
    seg = np.concatenate([np.linspace(h[j], h[(j + 1) % len(h)], max(2, int(720 * dl[j] / dl.sum())), endpoint=False) for j in range(len(h))])   # точки границы по длине
    cx = ((h + np.roll(h, -1, axis=0)) / 2 * dl[:, None]).sum(0) / dl.sum()                       # центр — по длине периметра (не по числу вершин)
    r = np.hypot(seg[:, 0] - cx[0], seg[:, 1] - cx[1])
    cv = float(r.std() / r.mean())
    rep = {'cv_tela': round(cv, 4)}
    ok = cv <= R['kruglost_cv_max']
    if card and card[0] and card[2]:
        rep['sh_k_g'] = round(float(card[0]) / float(card[2]), 3)
        ok = ok and abs(float(card[0]) / float(card[2]) - 1) <= R['kruglost_karta_dolya']
    return bool(ok), rep


# ---------- 4. перёд ----------
def _sil_po_chetyrem(V, F, foto, Rs, FC, kandidat_grad):
    """Силуэт по 4 поворотам вокруг y (0/90/180/270) от угла kandidat_grad. → список {k, iou, iou_dop, kamera, ...}."""
    out = []
    base = _yaw(math.radians(kandidat_grad))
    for k in range(4):
        Vk = V @ (_yaw(math.radians(90 * k)) @ base).T
        s = FC.silhouette_check(Vk, F, foto, Rs)
        out.append({'k': k, 'iou': s.get('iou', 0.0), 'iou_dop': s.get('iou_допуск', 0.0), 'kamera': s.get('камера'), 'provalov': s.get('провал_макс_кусок'), 'lishnego': s.get('лишнее_макс_кусок'),
                    '_M': s.get('_M'), '_P': s.get('_P')})
    return out


def _dev(razmer_sm, karta):
    """Несовпадение пропорций (общий масштаб вне счёта): max(отношение)/min(отношение) − 1 по осям, где в карточке есть число."""
    r = [a / b for a, b in zip(razmer_sm, karta) if b]
    return max(r) / min(r) - 1.0 if r and min(r) > 0 else 9.9


def vybor_180(k0: int, iou0: float, iou_protiv: float, R: dict) -> tuple[int, bool]:
    """Выбор между перёдом k0 и противоположным (k0+2) при почти равных силуэтах. → (k, спорный).
    Разница IoU ≥ порога силуэта — берём k0 (его IoU выше). Меньше — ничья: оставляем поворот входа (ближний к k=0: 0 лучше 2; 1 и 3 равны — остаётся k0) и помечаем спорным.
    Раньше при ничьей перёд решали проверки «зад/перёд» и выбор шёл по шуму (Дигарс, 12.12: 0,964 против 0,969 — тумба встала задом).
    """
    if abs(iou0 - iou_protiv) >= R["siluet_raznica"]:
        return k0, False
    kb = (k0 + 2) % 4
    return (k0 if min(k0, 4 - k0) <= min(kb, 4 - kb) else kb), True


def pered(V, F, foto, kar, kandidat_grad, R, FC, Rs, chet=None):
    """→ (k, отчёт, причина «не проверено» или None). k — сколько раз повернуть на 90° от кандидата. `chet` — разрешённые чётности k (кровать: задаёт карточка)."""
    res = _sil_po_chetyrem(V, F, foto, Rs, FC, kandidat_grad)
    if chet:
        res = [r for r in res if r['k'] % 2 in chet]                    # прочие повороты не рассматриваем ни силуэтом, ни нейросетью
    card = kar['card_cm']
    ordr = sorted(res, key=lambda r: -r['iou_dop'])
    best = ordr[0]
    rep = {'po_povorotam': [{'k': r['k'], 'iou_dop': r['iou_dop'], 'iou': r['iou'], 'kamera_grad': None if not r['kamera'] else r['kamera'][0]} for r in res]}

    def razmer_k(k):
        Vk = V @ (_yaw(math.radians(90 * k + kandidat_grad))).T
        return [float(x) * 100 for x in _gab(Vk)]       # Ш, В, Г модели в условных единицах (до карточки)
    kam = best['kamera'][0] if best['kamera'] else 99
    rep['kamera_grad'] = kam
    RR = _libs()[0]

    def zad_uzhe(k):
        return RR.rear_narrow(V @ (_yaw(math.radians(90 * k + kandidat_grad))).T)

    def vybrat_180(k0):
        """Тот же ряд (k0 и k0+2): если силуэт почти не различает (IoU разница < 2×порога) — перёд там, где план шире (трапеция сужается назад)."""
        sosed = [r for r in res if r['k'] == (k0 + 2) % 4][0]
        me = [r for r in res if r['k'] == k0][0]
        if abs(me['iou_dop'] - sosed['iou_dop']) >= 2 * R['siluet_raznica']:
            return (k0 if me['iou_dop'] > sosed['iou_dop'] else sosed['k']), None
        rn = {k0: zad_uzhe(k0), sosed['k']: zad_uzhe(sosed['k'])}
        vals = {k: v for k, v in rn.items() if v is not None}
        kk = min(vals, key=vals.get) if len(vals) == 2 else k0                    # rear_narrow > 0 — зад уже переда (брак); берём сторону, где зад не уже
        return kk, 'перёд/зад по силуэту не различить (IoU разница < %g): перёд — там, где зад не уже (зад уже: %s)' % (2 * R['siluet_raznica'], {k: (None if v is None else round(float(v), 3)) for k, v in rn.items()})
    kand = [r for r in ordr if r['kamera'] and abs(r['kamera'][0]) <= R['pered_karta_grad'] and best['iou_dop'] - r['iou_dop'] < R['siluet_raznica']]
    karta_govorit = bool(card and card[2] and abs(card[0] / card[2] - 1) > R['karta_razlichie'])
    # силуэт нормирован по рамке и почти не отличает поворот на 90° у «коробок» — если они в пределах порога, карточка выбирает, какая сторона Ш, а какая Г
    if karta_govorit and len({r['k'] % 2 for r in kand}) == 2:
        par = min({r['k'] % 2 for r in kand}, key=lambda p: min(_dev(razmer_k(r['k']), card) for r in kand if r['k'] % 2 == p))
        k0 = max((r for r in kand if r['k'] % 2 == par), key=lambda r: r['iou_dop'])['k']
        kk, zam = vybrat_180(k0)
        if zam:
            rep['zametka'] = zam
        rep['reshen'] = 'kartochka (силуэт не отличает поворот на 90°)'
        return kk, rep, None, res
    if abs(kam) <= R['pered_reshen_grad'] and best['iou_dop'] > 0:
        kk, zam = vybrat_180(best['k'])
        if zam:
            rep['zametka'] = zam
        rep['reshen'] = 'foto'
        return kk, rep, None, res
    # 35–55° или камера не нашла — по карточке Ш/Г, если они заметно различаются; иначе по разнице IoU
    if karta_govorit and kand:
        kk = min(kand, key=lambda r: _dev(razmer_k(r['k']), card))
        rep['reshen'] = 'kartochka'
        return kk['k'], rep, None, res
    vtoroj = ordr[1]['iou_dop'] if len(ordr) > 1 else 0.0
    if best['iou_dop'] - vtoroj >= R['siluet_raznica'] and best['iou_dop'] > 0:
        rep['reshen'] = 'siluet'
        return best['k'], rep, None, res
    return None, rep, f'перёд не решён: камера {kam}°, IoU лучших {best["iou_dop"]:.2f}/{vtoroj:.2f}', res


def _pered_po_kraske(V2, F1, rgb, yaw_kand, ks, res, foto, R, FC) -> tuple[int | None, dict]:
    """Ничья силуэта перёд/зад → сторона, чья краска явно ближе к фото (pered_kraska). → (k | None, {k: ΔE})."""
    import pered_kraska as PK
    err = {}
    for k in ks:
        Vk = V2 @ (_yaw(math.radians(90 * k)) @ _yaw(math.radians(yaw_kand))).T
        kam = ([r for r in res if r['k'] == k][0].get('kamera')) or (0, 10)
        err[k] = PK.raznica(*PK.kadr(Vk, F1, rgb, float(kam[0]), float(kam[1]), FC), foto)
    return PK.vybrat(err, R['pered_kraska_de'], R['pered_kraska_dolya']), {k: (None if v is None else round(v, 2)) for k, v in err.items()}


def nuzhen_klyuch() -> bool:
    """Шагам постановки нужен ключ шлюза: спорный перёд решает нейросеть (`vlm_pered` в rules/forma-postanovka.json)."""
    return bool(rules().get('vlm_pered'))


def _vlm_pered(V2, F1, yaw_kand, ks, res, foto, kar, R, out, td, cvet=None):
    """Перёд нейросетью (З1): кадры модели с каждой стороны-кандидата k (тот же ракурс камеры, что дал сторож силуэта) + фото → VLM, дважды в разном порядке.
    → k | None (не решила / выключено / недоступна — перёд остаётся спорным). Расход — в out['vlm_zaprosov'], отчёт — out['shagi']['pered_vlm']."""
    if not R.get('vlm_pered'):
        return None
    rep = {'kandidaty_k': list(ks), 'indeks': None, 'prichina': None}
    try:
        import pered_vlm as PV
        base = _yaw(math.radians(yaw_kand))
        kadry = []
        for k in ks:
            Vk = V2 @ (_yaw(math.radians(90 * k)) @ base).T
            kam = ([r for r in res if r['k'] == k][0].get('kamera')) or (0, 10)
            kadry.append(PV.kadr(Vk, F1, float(kam[0]), float(kam[1]), cvet=cvet))
        try:
            from PIL import Image
            lenta = Image.new('RGB', (PV.PX * (len(kadry) + 1), PV.PX), (255, 255, 255))
            for i, im in enumerate([PV._foto_na_belom(foto)] + kadry):
                lenta.paste(im, (i * PV.PX, 0))
            lenta.save(os.path.join(td, 'pered-vlm.png'))
            rep['lenta'] = 'pered-vlm.png'
        except Exception:  # noqa: BLE001 — лента нужна глазу, не решению
            pass
        rep.update(PV.reshit(foto, kadry, kar.get('role') or 'предмет', R.get('vlm_porog', 0.6), R.get('vlm_model', PV.MODEL)))
    except (Exception, SystemExit) as e:  # noqa: BLE001 — любая сбойность (в т.ч. нет ключа шлюза — SystemExit): не решено, не падаем
        rep['prichina'] = f'{type(e).__name__}: {str(e)[:100]}'
    out['shagi'].setdefault('pered_vlm', []).append(rep)
    out['vlm_zaprosov'] = out.get('vlm_zaprosov', 0) + int(rep.get('zaprosov') or 0)
    return ks[rep['indeks']] if rep.get('indeks') is not None else None


# ---------- 5. мерки в своих осях ----------
def sosednyaya_gran(V, yaw: float, k: int, karta, R, bez_pereda: bool = False) -> tuple[int, str]:
    """Сетка в камере фото (директор 13.12): ближняя грань не сходится с карточкой (> prop_godna), а соседняя сходится — на фото в три четверти (отворот ближней грани
    от камеры > anfas_grad) передом берём соседнюю, ту из двух, что обращена к камере. Фото анфас — не поворачиваем: перёд виден, а расхождение с карточкой — это
    пропорции модели, их бракуют мерки (кресло 5797944114757567751 ради карточки вставало боком). Это выбор грани модели, не перестановка осей карточки. → (k, пометка).
    bez_pereda — у вещи переда нет (тип из simmetriya_roli, в плане симметрична): поворот по карточке безвреден и при фото анфас (пуф 9516552720674323005)."""
    sz = _gab(V @ (_yaw(math.radians(90 * k)) @ _yaw(math.radians(yaw))).T) * 100
    dev, dev_sosed = _dev(sz, karta), _dev([sz[2], sz[1], sz[0]], karta)
    if dev <= R['prop_godna'] or (dev_sosed > R['prop_godna'] and dev - dev_sosed < R['vglub_vyigrysh']):
        return k, ''
    ostatok = k_kamere(yaw)                                             # насколько ближняя грань отвёрнута от камеры, ±45°
    if abs(ostatok) <= R['anfas_grad'] and not bez_pereda:
        return k, f'перёд: пропорции не сходятся с карточкой ({dev * 100:.0f} %) — фото анфас (отворот {abs(ostatok):.0f}°), на 90° ради карточки не поворачиваем'
    k_new = (k - (1 if ostatok > 0 else -1)) % 4
    return k_new, f'перёд: ближняя грань не сходится с карточкой ({dev * 100:.0f} %) — взята соседняя ({dev_sosed * 100:.0f} %)'


def izgolovie(V, yaw: float, k0: int, kar, R, chet=None) -> tuple[int, str]:
    """Кровать: перёд — изножье, изголовье (самая высокая сторона) сзади. → (k, пометка); пометка пуста — поворот не меняли."""
    t = f'{kar.get("role") or ''} {kar.get("name") or ''}'.lower()
    if not any(w in t for w in R.get('izgolovie_roli', [])):
        return k0, ''
    card, hody = kar.get('card_cm'), {}
    for k in range(4):
        if chet and k % 2 not in chet:
            continue
        W = V @ (_yaw(math.radians(90 * k)) @ _yaw(math.radians(yaw))).T
        sz = _gab(W) * 100
        dev = _dev(sz, card) if card and all(card) else 0.0
        z, y = W[:, 2], W[:, 1] - W[:, 1].min()
        d = float(np.ptp(z))
        zad, pered_ = y[z < z.min() + 0.15 * d], y[z > z.max() - 0.15 * d]
        perepad = float(np.percentile(zad, 99) - np.percentile(pered_, 99)) / max(float(y.max()), 1e-9)
        hody[k] = (dev, perepad)
    luchshij = min(d for d, _ in hody.values())
    godnye = [k for k, (d, _) in hody.items() if d <= luchshij + R['izgolovie_dev_zapas']]
    k = max(godnye, key=lambda i: hody[i][1])
    if k0 not in hody:                                                  # поворот не той чётности не возвращаем
        return k, 'перёд: кровать повёрнута по карточке, изголовье назад'
    if k == k0 or hody[k][1] < R['izgolovie_min'] or hody[k][1] - hody[k0][1] < R['izgolovie_min']:
        return k0, ''
    return k, f'перёд: изголовье повёрнуто назад (перепад высот {hody[k][1] * 100:.0f} % против {hody[k0][1] * 100:.0f} %)'


def merki(V, F, kar, R, RR):
    """V — тело, поставленное (y вверх, пол 0), без растяжки. → (отчёт, брак[], глазом[])."""
    brak, glazom = [], []
    card = kar['card_cm']
    role = (kar.get('role') or '').lower()
    sz = [float(x) * 100 for x in _gab(V)]                         # Ш, В, Г
    rep = {'razmer_tela_usl_sm': [round(x, 1) for x in sz]}
    if card and all(card):
        i = kar.get('os_tolshchiny')
        if i is not None:                                                    # толщина подушки назначена нами: пропорции модели и карточки судим по лицу
            j = 0 if i != 0 else 1
            card = [sz[i] * card[j] / sz[j] if n == i else c for n, c in enumerate(card)]
        dev = _dev(sz, card)
        dev_sw = _dev([sz[2], sz[1], sz[0]], card)
        rep['proporcii_dev'] = round(dev, 3)
        rep['proporcii_dev_Sh_G_pereklyucheny'] = round(dev_sw, 3)
        if dev > R['prop_godna'] and dev_sw < dev - R['vglub_vyigrysh']:
            brak.append(('neverna_glubina', f'построена вглубь: длинная сторона карточки ушла в глубину (пропорции расходятся на {dev * 100:.0f} %, с переставленными Ш/Г — {dev_sw * 100:.0f} %); оси по карточке не переставляем'))
        elif dev > R['prop_brak']:
            brak.append(('proporcii', f'пропорции модели и карточки расходятся на {dev * 100:.0f} % (> {R["prop_brak"] * 100:g} %)'))
        elif dev > R['prop_godna']:
            glazom.append(f'пропорции расходятся на {dev * 100:.0f} % (20–75 %): смотрит глаз')
    else:
        rep['proporcii_dev'] = None
    if not any(w in role for w in RR.REAR_SKIP_ROLES):
        rn = RR.rear_narrow(V)
        rep['zad_uzhe_pered'] = None if rn is None else round(float(rn), 3)
        if rn is not None and rn > R['trapeciya_max']:
            brak.append(('trapeciya', f'зад уже переда на {rn * 100:.0f} % (> {R["trapeciya_max"] * 100:g} %) в своих осях тела'))
    if role in RR.LEAN_ROLES:
        ln = RR.lean_posts(V)
        rep['naklon_stoek_grad'] = None if ln is None else [round(float(x), 1) for x in ln]
        if ln is not None and max(abs(ln[0]), abs(ln[1])) > RR.LEAN_REFUSE_DEG:
            brak.append(('naklon', f'стойки наклонены вбок на {max(abs(ln[0]), abs(ln[1])):.1f}° (> {RR.LEAN_REFUSE_DEG:g}°) в своих осях тела'))
    return rep, brak, glazom


# ---------- 5б. волны плоского фасада (З21) ----------
def volny_fasada(V, F, kar, R):
    """Волнистость плоского фасада корпусной мебели воротами (план konveyer-75-vse-01 З21): мерка `volnistost.izmerit_vershiny`, порог `max_volna_mm` — в rules/forma-check.json:volnistost.
    → (шаг для паспорта, строка «глазом» | None). Это пометка, не брак и не стоп: порог — гипотеза, сверять с глазом; не корпусная или не измерить — шаг без пометки."""
    if not R.get('volny_vorota', True):
        return {'status': 'vyklyuchen'}, None
    try:
        import volnistost as VO
        r = VO.izmerit_vershiny(V, F, kar.get('role') or '', storona=R.get('volny_storona', '+z'))                # перёд поставленного тела — +z: волну меряем на нём, не на «где ровнее»
    except Exception as e:  # noqa: BLE001 — мерка косметическая: сбой не рушит постановку
        return {'status': 'ne_provereno', 'prichina': f'{type(e).__name__}: {str(e)[:100]}'}, None
    shag = {'status': r['status'], 'prichina': r.get('prichina') or '', 'chisla': r.get('chisla') or {}}
    if r['status'] == 'ne_proshla':
        return shag, f'волны фасада: {r["prichina"]} — смотрит глаз (пометка, не брак)'
    return shag, None


# ---------- 5в. местный нарост на боках и задней стенке корпуса ----------
def korpusnaya(role, R: dict) -> bool:
    """Корпусная мебель — по началу названия роли из `korpus_roli`: «шкаф» берёт и «шкаф-купе», и «шкаф для одежды», «тумба» — и «тумба прикроватная»."""
    r = str(role or '').strip().lower()
    return any(r.startswith(k) for k in R.get('korpus_roli') or [])


def vystupy(V, F, kar, R):
    """Местный нарост, торчащий из бока или задней стенки корпусной мебели (коробочка внизу бока, «ручка» на задней стенке — шкаф-купе 93965:14065369684880576403):
    он сросся с телом, поэтому проверка оторванных кусков его не видит. Плоскость грани подгоняется по самым наружным точкам ячеек (наклон и клин бока не в счёт);
    нарост — пятно ячеек дальше порога. Полоса почти на всю ширину грани (карниз, цоколь) и большое пятно — не нарост. Пометка «глазом», не брак.
    → (шаг для паспорта, строка «глазом» | None)."""
    if not R.get('vystup_vorota', True):
        return {'status': 'vyklyuchen'}, None
    if not korpusnaya(kar.get('role'), R) or str(kar.get('role')).strip().lower().startswith(tuple(R.get('vystup_bez_roley') or [])):   # открытые — без плоских боков
        return {'status': 'ne_primenimo'}, None
    card = kar.get('card_cm')
    if not (card and card[1]):
        return {'status': 'ne_provereno', 'prichina': 'нет высоты в карточке — сантиметры не посчитать'}, None
    import forma_check as FC
    from scipy import ndimage
    pts = FC._surface_samples(V, F, 300000)
    lo = pts.min(0)
    sm = float(card[1]) / float(pts[:, 1].max() - lo[1])                        # сантиметров в единице модели — по высоте карточки
    porog = max(R['vystup_min_sm'], R['vystup_min_dolya'] * float(card[1])) / sm
    step = R['vystup_yacheyka_sm'] / sm
    naydeno = []
    for os_, znak, vdol, gran in ((0, 1.0, 2, 'правый бок'), (0, -1.0, 2, 'левый бок'), (2, -1.0, 0, 'задняя стенка')):
        i = ((pts[:, 1] - lo[1]) / step).astype(int)
        j = ((pts[:, vdol] - lo[vdol]) / step).astype(int)
        m = np.full((i.max() + 1, j.max() + 1), -np.inf)
        np.maximum.at(m, (i, j), znak * pts[:, os_])
        cnt = np.isfinite(m).sum(axis=1)
        est = cnt >= 0.8 * np.percentile(cnt, 75)                          # ряды, где корпуса нет (только ножки под ним), и стык «ножки — дно» не судим
        est[1:] &= est[:-1].copy()
        m[~est] = -np.inf
        ii, jj = np.nonzero(np.isfinite(m))
        if len(ii) < 10:
            continue
        v = m[ii, jj]
        A = np.c_[np.ones(len(v)), ii, jj]
        w = np.ones(len(v), bool)
        k = np.zeros(3)
        for _ in range(8):
            k = np.linalg.lstsq(A[w], v[w], rcond=None)[0]
            r = v - A @ k
            w = np.abs(r - np.median(r[w])) < porog / 2
            if w.sum() < 10:
                break
        r = v - A @ k
        r = r - np.median(r[np.abs(r - np.median(r)) < porog])
        out = np.zeros(m.shape, bool)
        out[ii[r > porog], jj[r > porog]] = True
        lab, n = ndimage.label(out, structure=np.ones((3, 3)))
        r_setka = np.zeros(m.shape)
        r_setka[ii, jj] = r
        for c in range(1, n + 1):
            yi, xi = np.nonzero(lab == c)
            dolya = len(yi) / len(v)
            shirina = (xi.max() - xi.min() + 1) / m.shape[1]
            if len(yi) < 2 or dolya > R['vystup_max_dolya_grani'] or shirina > R['vystup_max_shirina']:
                continue
            naydeno.append({'gran': gran, 'na_sm': round(float(r_setka[yi, xi].max()) * sm, 1), 'ot_pola_sm': [round(float(yi.min() * step * sm)), round(float((yi.max() + 1) * step * sm))]})
    if not naydeno:
        return {'status': 'proshla'}, None
    tekst = '; '.join(f'{x["gran"]}: на {x["na_sm"]} см, высота {x["ot_pola_sm"][0]}–{x["ot_pola_sm"][1]} см от пола' for x in naydeno[:4])
    return {'status': 'ne_proshla', 'chisla': {'narosty': naydeno}}, f'нарост на корпусе ({tekst}) — смотрит глаз (пометка, не брак)'


# ---------- 6. опоры ----------
def _stoit_na_ostalnyh(V, F, o, pol, dop, visyat, R):
    """Висящая ножка — брак, только если тело на остальных не стоит (З «ложная висячая ножка», комод 15473120 k2: одна ножка выше на 20 мм, остальные 4 на полу, корпус ровный).
    Стоит = касающихся пола ножек (зазор от пола ≤ допуска) не меньше `noga_opor_min`, центр массы в плане (площади граней) внутри их выпуклой оболочки с запасом
    `noga_zapas_dolya` габарита, а самый большой зазор не выше `noga_derzhit_max_dolya` высоты. → {'stoit', 'tekst', ...}."""
    from scipy.spatial import Delaunay
    zaz = o['zazory_mm']
    cen = np.asarray(o.get('centry_m') or [], float)
    if len(cen) != len(zaz):
        return {'stoit': False, 'tekst': 'центры ножек не известны'}
    kasayutsya = [i for i, z in enumerate(zaz) if z is not None and z <= dop]                 # на полу — по НАСТОЯЩЕМУ полу (самая низкая вершина), не по «трём низшим»
    mx = max(visyat)                                                                           # зазор над настоящим полом, мм
    H = float(_gab(V)[1])
    if len(kasayutsya) < R['noga_opor_min']:
        return {'stoit': False, 'tekst': f'на полу {len(kasayutsya)} ножек < {R["noga_opor_min"]}', 'na_polu': len(kasayutsya)}
    if mx > R['noga_derzhit_max_dolya'] * H * 1000:
        return {'stoit': False, 'tekst': f'зазор {mx:.1f} мм больше {R["noga_derzhit_max_dolya"] * 100:g} % высоты', 'na_polu': len(kasayutsya)}
    t = V[F]
    ar = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
    c = (t.mean(1)[:, [0, 2]] * ar[:, None]).sum(0) / ar.sum()
    pts = cen[kasayutsya]
    try:
        tri = Delaunay(pts)
    except Exception:  # noqa: BLE001 — все точки на одной прямой
        return {'stoit': False, 'tekst': 'ножки на одной прямой', 'na_polu': len(kasayutsya)}
    zapas = R['noga_zapas_dolya'] * max(float(_gab(V)[0]), float(_gab(V)[2]))
    vnutri = tri.find_simplex(c) >= 0
    if vnutri:
        from scipy.spatial import ConvexHull
        hull = ConvexHull(pts)
        d = min(-(float(np.dot(e[:2], c) + e[2])) for e in hull.equations)               # расстояние от центра до ближайшей стороны оболочки
        vnutri = d >= zapas
    tekst = (f'ножка(и) выше пола на {mx:.1f} мм, но тело стоит на {len(kasayutsya)} остальных (центр массы внутри их опоры) — пометка, не брак' if vnutri
             else 'центр массы вне опоры остальных ножек')
    return {'stoit': bool(vnutri), 'tekst': tekst, 'na_polu': len(kasayutsya), 'zazor_mm': round(mx, 1)}


def opory(V, F, kar, R):
    import shag_forma as SF
    zh = any(w in ((kar.get('role') or '') + ' ' + (kar.get('name') or '')).lower() for w in SF.DEFAULTS['nogi_ne_zhdem'])
    if zh:
        return {'primenimo': False, 'prichina': 'подвесное / колёса / консоль — ножек у пола не ждём'}, None
    card = kar.get('card_cm')
    if card and all(card):                                                           # зазоры — в миллиметрах РЕАЛЬНОГО предмета: форму растягиваем по карточке (Ш, В, Г = x, y, z)
        V = V * (np.array(card, float) / (_gab(V) * 100))
    o = SF.nozhki_kasayutsya(V, F, dict(SF.DEFAULTS, noga_dopusk_mm=0.0))          # сырые зазоры (допуск 0), ниже — свой допуск и свой пол
    if not o.get('primenimo'):
        return o, None
    g = sorted(z for z in o['zazory_mm'] if z is not None)
    if len(g) < 3:
        return dict(o, ok=True, zametka='меньше трёх ножек с вершинами: пол по низшей'), None
    pol = g[0]                                                                       # пол — по самой низкой ножке: по третьей две висящие на равной высоте проходили
    dop = max(R['noga_dopusk_mm'], R['noga_dopusk_dolya'] * max(float(_gab(V)[0]), float(_gab(V)[2])) * 1000)
    visyat = [z for z in g if z - pol > dop]
    o2 = dict(o, pol_mm=pol, dopusk_mm=round(dop, 1), visyat=len(visyat), ok=not visyat)
    if visyat and R.get('noga_stoit_na_ostalnyh', True):
        uch = _stoit_na_ostalnyh(V, F, o, pol, dop, visyat, R)
        o2['stoit_na_ostalnyh'] = uch
        if uch['stoit']:
            o2.update(ok=True, polosa='glazom', zametka=uch['tekst'])
            return o2, None
    return o2, (None if not visyat else f'ножки не касаются пола: {len(visyat)} из {o["nozhek"]} выше самой низкой больше чем на {dop:.1f} мм ({", ".join(f"{z - pol:.1f}" for z in visyat)})')


# ---------- сама постановка ----------
def k_kamere(grad: float) -> float:
    """Тот же поворот по осям, приведённый в пределы ±45° (добавляется или снимается целое число четвертей оборота)."""
    return (grad + 45.0) % 90.0 - 45.0


def _po_vetke(papka: str, klyuch: str, R: dict | None) -> bool:
    """Ветка генератора из паспорта товара начинается с одной из перечисленных в правиле `klyuch`. Паспорта нет (список форм) — нет."""
    try:
        with open(os.path.join(papka, 'pasport.json'), encoding='utf-8') as fh:
            vetka = str(json.load(fh)['gen']['vetka'])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return vetka.startswith(tuple((R or DEFAULTS).get(klyuch) or ()))


def v_kadre_kamery(papka: str, R: dict | None = None) -> bool:
    """Сетка построена в камере фото? — по ветке генератора (правило `setka_v_kadre_kamery`)."""
    return _po_vetke(papka, 'setka_v_kadre_kamery', R)


def os_z_po_karte(V, yaw: float, card, R: dict) -> bool:
    """Годится ли ось +Z передом: пропорции в плане при ней не заметно хуже (на pered_os_z_dev_zapas), чем при повороте на 90°. Нет карточки — годится."""
    if not (card and all(card)):
        return True
    k_os = pered_v_kamere(yaw, None)[0]
    dev_os, dev_bok = (_dev(_gab(V @ (_yaw(math.radians(90 * k)) @ _yaw(math.radians(yaw))).T) * 100, card) for k in (k_os, k_os + 1))
    return bool(dev_os <= dev_bok + R['pered_os_z_dev_zapas'])


def pered_po_osi(yaw: float, k: int | None) -> tuple[int, str]:
    """Перёд сетки — ось +Z сырой формы (ветки `pered_os_z`): итоговый поворот yaw + 90·k только в ±45° — на бок и задом не ставим, что бы ни показали силуэт и карточка.
    → (k, пометка; '' — они хотели того же)."""
    k_os = pered_v_kamere(yaw, k)[0]
    if k == k_os:
        return k_os, ''
    hotel = 'перёд не решили' if k is None else f'хотели повернуть ещё на {90 * ((k - k_os) % 4)}°'
    return k_os, f'перёд взят по оси генератора: силуэт и карточка {hotel}'


def pered_v_kamere(yaw: float, k: int | None) -> tuple[int, str]:
    """Сетка в камере фото: передом остаётся сторона, обращённая к камере, — итоговый поворот yaw + 90·k только в ±45° (З18: силуэт и карточка ставили зад или бок вперёд).
    → (k, пометка; '' — силуэт и карточка хотели того же)."""
    k_kam = int(round((k_kamere(yaw) - yaw) / 90.0)) % 4
    if k == k_kam:
        return k_kam, ''
    hotel = 'перёд не решили' if k is None else f'хотели повернуть ещё на {90 * ((k - k_kam) % 4)}°'
    return k_kam, f'перёд взят из камеры фото (±45°): силуэт и карточка {hotel}'


def postanovka(glb_syroy: str, rgba: str, kar: dict, R: dict | None = None, rabota: str | None = None) -> dict:
    """kar — как `shag_forma.kartochka`: {'role','name','params','card_cm'}. → словарь результата (см. докстринг модуля)."""
    from PIL import Image
    R = dict(DEFAULTS, **(R or {}))
    RR, FC, P = _libs()
    t0 = time.time()
    out = {'status': 'godna', 'prichiny': [], 'glazom': [], 'ne_provereno': [], 'shagi': {}, 'zametki': []}
    brak = []
    own = rabota is None
    td = tempfile.mkdtemp(prefix='postanovka-') if own else rabota

    def stop(prichina, shag):
        out['status'] = 'ne_provereno'
        out['ne_provereno'].append(f'{shag}: {prichina}')
        out['vremya_s'] = round(time.time() - t0, 1)
        return out

    # 0. чтение без прежних масштабов узлов
    try:
        flat, cut0 = RR.flatten(glb_syroy, td)
        V0, F0 = P.load(flat)
    except Exception as e:  # noqa: BLE001
        return stop(f'сырой файл не прочитан: {type(e).__name__}: {str(e)[:140]}', 'чтение')
    out['shagi']['chtenie'] = {'masshtabov_snyato': cut0, 'syroj_sm': [round(float(x) * 100, 1) for x in _gab(V0)], 'vershin': int(len(V0)), 'granej': int(len(F0))}
    out['syroe'] = (V0, F0)
    foto = np.array(Image.open(rgba).convert('RGBA'))
    Rs = FC.rules()['siluet']

    kraska_kesh = []

    def kraska():
        """Цвета граней очищенной сетки из текстуры сырого файла; нет — None (тогда перёд решают по серой форме)."""
        if not kraska_kesh:
            try:
                import pered_kraska as PK
                rgb0 = PK.cveta_granej(flat)
                kraska_kesh.append(None if rgb0 is None else PK.perenesti(V0, F0, rgb0, V1, F1))
            except Exception as e:  # noqa: BLE001 — краска не прочиталась: не брак товара
                out['zametki'].append(f'краска для выбора переда не прочитана: {type(e).__name__}: {str(e)[:100]}')
                kraska_kesh.append(None)
        return kraska_kesh[0]

    # 1. очистка
    V1, F1, rep1, b1 = kuski(V0, F0, R)
    out['shagi']['kuski'] = rep1
    brak += b1
    if rep1['otrezano']:
        out['zametki'].append(f'кусок отрезан: {len(rep1["otrezano"])} шт., доли площади {[x["dolya_ploshchadi"] for x in rep1["otrezano"]]}')

    # 2. низ
    if any((kar.get('role') or '').lower().startswith(w) for w in R.get('niz_po_karte_roli', [])):
        (M2, rep2), why2 = niz_po_karte(V1, F1, kar.get('card_cm')), None
        out['zametki'].append('низ: неприменимо (мягкое без плоского дна) — поставлено по карточке')
    else:
        M2, rep2, why2 = niz(V1, R, RR)
        po_nozhkam = niz_po_nozhkam(V1, F1, M2, R)
        if po_nozhkam:
            M2, rep2['po_nozhkam'], why2 = po_nozhkam[0], po_nozhkam[1], None
            out['zametki'].append(f'низ выровнен по ножкам ({po_nozhkam[1]["nozhek"]}), поворот {po_nozhkam[1]["povernuto_grad"]:g}°')
        import ploskost as PL
        pl = PL.popravka(V1, F1, np.eye(3) if M2 is None else M2, R, RR.rot_to_down)
        if pl:
            M2, rep2['po_ploskosti'], why2 = pl[0], pl[1], None
            out['zametki'].append(f'выровнено по главной горизонтальной плоскости, поворот {pl[1]["naklon_grad"]:g}°')
    out['shagi']['niz'] = rep2
    if why2:
        return stop(why2, 'низ')
    V2 = V1 @ M2.T

    # 3. поворот в плане
    fa, fb, rep3 = _svideteli(V2, F1, RR)
    out['shagi']['povorot'] = rep3
    if fa is None and fb is None:
        kand = [0.0]
        rep3['reshenie'] = 'круглое / неопределённое: в плане не вращаем'
    elif fa is None or fb is None:
        kand = [fa if fa is not None else fb]
        rep3['reshenie'] = 'один свидетель'
    elif _raznica90(fa, fb) <= R['yaw_svideteli_grad']:
        kand = [fa]
        rep3['reshenie'] = 'свидетели сошлись (разница %.1f°)' % _raznica90(fa, fb)
    else:
        kand = [fa, fb]
        rep3['reshenie'] = 'свидетели разошлись на %.1f°: решает силуэт' % _raznica90(fa, fb)
    # 3а. числа карточки — по осям модели: порядку в карточке не верим (директор 14.12, TG 2986). Не сходится ни в каком — не ставим, решает глаз.
    karta0, chetnosti = kar.get('card_cm'), {}                             # chetnosti: кандидат → разрешённые k % 2 (только у кровати)
    if karta0 and all(karta0) and kar.get('os_tolshchiny') is None:
        import razmery_istochniki as RI
        nov, out['shagi']['razmer'] = RI.osi_po_modeli([[float(x) for x in _gab(V2 @ _yaw(math.radians(kd)).T)] for kd in kand], karta0, kar.get('role'), kar.get('name'))
        if nov is None:
            chisla = '×'.join(f'{float(x):g}' for x in karta0)
            return stop(f'размер не сходится: карточка {chisla} см не ложится на модель '
                        f'(расхождение пропорций {100 * out["shagi"]["razmer"]["otklonenie"]:.0f} %)', 'размер')
        if 'chetnosti' in out['shagi']['razmer']:                                  # кровать: кандидаты, не сошедшиеся ни одной стороной, не берём
            chetnosti = {kand[i]: p for i, p in out['shagi']['razmer']['chetnosti'].items()}
            kand = [kd for kd in kand if kd in chetnosti]
        if nov != [float(x) for x in karta0]:
            out['karta_sm'] = nov
            out['zametki'].append(f'числа карточки расставлены по осям модели: Ш×В×Г {"×".join(f"{x:g}" for x in nov)} см')
            kar = dict(kar, card_cm=nov)

    # 4. перёд (для каждого кандидата поворота; при двух — берём тот, чей лучший IoU выше)
    cands = []
    for kd in kand:
        k, rep4, why4, res4 = pered(V2, F1, foto, kar, kd, R, FC, Rs, chetnosti.get(kd))
        iou = max((r['iou_dop'] for r in rep4['po_povorotam']), default=0.0)
        kam = rep4.get('kamera_grad')
        cands.append({'yaw': kd, 'k': k, 'rep': rep4, 'why': why4, 'iou': iou, 'res': res4, 'ost': 99.0 if kam is None else abs(float(kam))})
    best = cands[0]
    if len(cands) == 2:
        a, b = cands
        # «силуэт ближе к фото»: у кого лучше IoU (разница ≥ порога); иначе — чьё доказательство сильнее (концентрация граней ≥ 0,8 — грани; наименьшая коробка заметно меньше
        # наибольшей, ≥ 10 % — коробка); иначе не решено. Остаток камеры не годится: 3/4-фото каталога бывают под 40°, и камера в силуэте поглощает поворот модели.
        if abs(a['iou'] - b['iou']) >= R['siluet_raznica']:
            best = a if a['iou'] > b['iou'] else b
            rep3['reshil_siluet'] = 'IoU'
        elif rep3.get('koncentraciya_granej') is not None and rep3['koncentraciya_granej'] >= R['grani_sila']:
            best = [c for c in cands if abs(c['yaw'] - fa) < 1e-9][0]
            rep3['reshil_siluet'] = 'IoU равны; грани сильные (концентрация %.2f)' % rep3['koncentraciya_granej']
        elif rep3.get('okruglost') is not None and rep3['okruglost'] >= R['korobka_sila']:
            best = [c for c in cands if abs(c['yaw'] - fb) < 1e-9][0]
            rep3['reshil_siluet'] = 'IoU равны; грани слабые (%.2f), коробка плана выражена (%.2f)' % (rep3.get('koncentraciya_granej') or 0, rep3['okruglost'])
        else:
            rep3['reshil_siluet'] = None
            best = a if a['iou'] >= b['iou'] else b
            if _raznica90(fa, fb) > R['yaw_ne_reshen_grad']:
                out['shagi']['pered'] = best['rep']
                rep3['kandidaty'] = [{'yaw': round(c['yaw'], 2), 'iou_dop': c['iou'], 'ostatok_kamery': c['ost']} for c in cands]
                return stop(f'свои оси неустойчивы: свидетели расходятся на {_raznica90(fa, fb):.1f}°, силуэт не решил (IoU {a["iou"]:.2f}/{b["iou"]:.2f}, остаток камеры {a["ost"]:.0f}°/{b["ost"]:.0f}°)', 'поворот в плане')
    rep3['kandidaty'] = [{'yaw': round(c['yaw'], 2), 'iou_dop': c['iou'], 'ostatok_kamery': c['ost']} for c in cands]
    out['shagi']['pered'] = best['rep']
    if best['k'] is None and R.get('kruglost_pered'):
        krug, krug_rep = krugloe_v_plane(V2, R, kar.get('card_cm'))
        if krug:                                                                          # тело вращения: перёд не определён и не нужен — берём лучший по силуэту, нейросеть не спрашиваем
            best['k'] = max(best['res'], key=lambda r: r['iou_dop'])['k']
            best['rep']['reshen'] = 'krugloe (тело вращения: перёд не нужен)'
            best['rep']['kruglost'] = krug_rep
    if best['k'] is None and simmetriya_nuzhna(kar.get('role'), R, kar.get('name')) and simmetrichno(V2, 180, R)[0]:
        card = kar.get('card_cm')
        s90, dev90 = simmetrichno(V2, 90, R)
        po_karte = bool(card and card[0] and card[2] and abs(card[0] / card[2] - 1) > R['karta_razlichie'])
        if s90 or po_karte:                                                             # иначе Ш от Г не отличить — перёд всё ещё нужен
            kand_k = best['res']
            if not s90:
                chet = min((0, 1), key=lambda p: _dev(_gab(V2 @ (_yaw(math.radians(90 * p)) @ _yaw(math.radians(best['yaw']))).T) * 100, card))
                kand_k = [r for r in best['res'] if r['k'] % 2 == chet]
            best['k'] = max(kand_k, key=lambda r: r['iou_dop'])['k']
            best['rep']['reshen'] = 'simmetrichno (перёд не нужен)'
            best['rep']['simmetriya'] = {'povorot90': dev90}
            out['zametki'].append('перёд: неприменимо (тип из списка, в плане симметрично)')
    v_kamere = kar['v_kadre_kamery'] if 'v_kadre_kamery' in kar else v_kadre_kamery(os.path.dirname(rgba), R)
    po_osi = not v_kamere and _po_vetke(os.path.dirname(rgba), 'pered_os_z', R)
    if po_osi and not os_z_po_karte(V2, best['yaw'], kar.get('card_cm'), R):  # длинная сторона поперёк оси генератора (диван-кровать с выкатным ящиком) — решают прежние доводы
        po_osi = False
        out['zametki'].append('перёд: ось генератора не сходится с карточкой в плане — решают силуэт и карточка')
    if po_osi:                                                              # перёд сетки известен (ось +Z) — не гадаем по силуэту и не спрашиваем нейросеть
        best['k'], pometka = pered_po_osi(best['yaw'], best['k'])
        if pometka:
            out['zametki'].append(pometka)
        best['rep']['reshen'] = 'os_z'
    if v_kamere:                                                             # З18: сетка в камере фото — силуэт и карточка перёд не разворачивают
        best['k'], pometka = pered_v_kamere(best['yaw'], best['k'])
        if pometka:
            out['zametki'].append(pometka)
        karta = kar.get('card_cm')
        if karta and all(karta):
            bez_pereda = simmetriya_nuzhna(kar.get('role'), R, kar.get('name')) and simmetrichno(V2, 180, R)[0]
            best['k'], pometka = sosednyaya_gran(V2, best['yaw'], best['k'], karta, R, bez_pereda)
            if pometka:
                out['zametki'].append(pometka)
            best['rep']['reshen'] = 'kamera'
    chet = chetnosti.get(best['yaw'])
    if chet and best['k'] is not None and best['k'] % 2 not in chet:          # камера или ось генератора поставили торцом вперёд — берём соседнюю грань, что обращена к камере
        best['k'] = (best['k'] - (1 if k_kamere(best['yaw']) > 0 else -1)) % 4
        out['zametki'].append('перёд: кровать повёрнута ещё на 90° — торцом вперёд размеры карточки не ложатся')
    if best['k'] is None:
        k_v = _vlm_pered(V2, F1, best['yaw'], sorted(r['k'] for r in best['res']), best['res'], foto, kar, R, out, td, cvet=kraska())
        if k_v is None:
            return stop(best['why'], 'перёд')
        best['k'] = k_v
        best['rep']['reshen'] = 'nejroset (VLM) решила; силуэт сам не решил — ' + str(best['why']).replace('перёд не решён: ', '')
    import shag_forma as SF

    def pozu(k):
        """Поставленное тело при повороте на k·90° от выбранного кандидата: + скос в плане (углы граней не 90°) и остаток поворота — как делал mesh_rovno_razmer.plan."""
        Mp = _yaw(math.radians(90 * k)) @ _yaw(math.radians(best['yaw']))
        Vp = V2 @ Mp.T
        Y2, prep2 = RR.plan_fix(Vp, F1)
        return _pol_i_centr(Vp @ Y2.T), Y2 @ Mp @ M2, prep2

    def hvost(V3):
        """Шаги 5–6 на поставленном теле: мерки в своих осях ДО растяжки, сторож формы против фото (на том же нерастянутом теле), опоры."""
        h = {'brak': [], 'glazom': [], 'ne_provereno': [], 'zametki': [], 'shagi': {}}
        rep5, b5, g5 = merki(V3, F1, kar, R, RR)
        h['shagi']['merki'] = rep5
        h['brak'] += b5
        h['glazom'] += g5
        try:
            import copy
            import trimesh
            glb_post = os.path.join(td, 'telo.glb')
            trimesh.Trimesh(vertices=V3, faces=F1, process=False).export(glb_post)
            card = kar['card_cm']
            Rfc = copy.deepcopy(FC.rules())
            Rfc.setdefault('prop', {})['refuse'] = False        # пропорции судим сами (≤20 / 20–75 / >75 %), порог 1,65 сторожа — только подсказка
            fc = FC.check(glb_post, rgba, kar.get('role') or None, R=Rfc, name=kar.get('name') or None, dims_h_cm=(card[1] if card else None), card_params=kar.get('params') or (_fake_params(card) if card and all(card) else None))
            fc.pop('_sil', None)
        except Exception as e:  # noqa: BLE001
            h['ne_provereno'].append(f'сторож формы упал: {type(e).__name__}: {str(e)[:140]}')
            return h
        h['shagi']['forma_check'] = {'itog': fc.get('итог'), 'prichiny': fc.get('причины'), 'ne_provereno': fc.get('не_проверено'), 'podskazki': fc.get('подсказки'),
                                     'siluet': {k: v for k, v in (fc.get('силуэт') or {}).items() if not k.startswith('_')}, 'uglu': fc.get('углы')}
        for p_ in fc.get('причины') or []:
            if any(m in p_ for m in SF.DEFAULTS['myagkie_prichiny']) or ('на плоской грани «зад»' in p_ and R['zad_myagko']):
                h['zametki'].append('мягкое: ' + p_)
            else:
                h['brak'].append((SF.kod_prichiny(p_), 'форма: ' + p_))
        glaz, ne = razobrat_storozha(fc)
        h['zametki'] += ['неприменимо: ' + x for x in fc.get('неприменимо') or []]
        h['glazom'] += glaz
        h['ne_provereno'] += ne
        vf, vf_txt = volny_fasada(V3, F1, kar, R)
        h['shagi']['volny'] = vf
        if vf_txt:
            h['glazom'].append(vf_txt)
        vy, vy_txt = vystupy(V3, F1, kar, R)
        h['shagi']['vystup'] = vy
        if vy_txt:
            h['glazom'].append(vy_txt)
        o, why_o = opory(V3, F1, kar, R)
        h['shagi']['opory'] = o
        if why_o:
            h['brak'].append(('visyashchaya_nozhka', 'опоры: ' + why_o))
        elif o.get('zametka') and o.get('stoit_na_ostalnyh'):
            h['glazom'].append('опоры: ' + o['zametka'])
        return h

    k0 = best['k']
    me = [r for r in best['res'] if r['k'] == k0][0]
    sosed = [r for r in best['res'] if r['k'] == (k0 + 2) % 4][0]
    # 180°: силуэт спереди и сзади почти не различается (разница IoU < siluet_raznica) — это шум, а не довод (Дигарс 0,964 против 0,969 встал задом, r3 12.12):
    # оставляем поворот входа (ближний к k=0), а спорный перёд помечаем — его решает нейросеть ориентации (план konveyer-75-vse-01, З1), а не проверки «зад/перёд»
    iou_a, iou_b = float(me['iou_dop']), float(sosed['iou_dop'])
    k_vybran, spornyj = (k0, False) if v_kamere or po_osi else vybor_180(k0, iou_a, iou_b, R)  # в камере фото и при известной оси спора «перёд или зад» нет
    spornyj = spornyj and not best['rep'].get('kruglost')                               # тело вращения: ни 90°, ни 180° не различимы и не нужны
    if spornyj and simmetriya_nuzhna(kar.get('role'), R, kar.get('name')):
        s180, dev180 = simmetrichno(V2, 180, R)
        if s180:
            spornyj = False
            out['shagi']['pered_180'] = {'iou_a': round(iou_a, 4), 'iou_b': round(iou_b, 4), 'k_vybran': k_vybran, 'vybran': f'симметрично в плане (отклонение {dev180}): перёд не нужен', 'spornyj': False}
    if spornyj and kraska() is not None:
        k_kr, de = _pered_po_kraske(V2, F1, kraska(), best['yaw'], [k0, (k0 + 2) % 4], best['res'], foto, R, FC)
        out['shagi']['pered_kraska'] = {'de_po_k': de, 'k': k_kr}
        if k_kr is not None:
            k_vybran, spornyj = k_kr, False
            out['shagi']['pered_180'] = {'iou_a': round(iou_a, 4), 'iou_b': round(iou_b, 4), 'k_vybran': k_kr, 'vybran': f'по краске: эта сторона ближе к фото (ΔE по сторонам {de})', 'spornyj': False}
    if spornyj:
        k_v = _vlm_pered(V2, F1, best['yaw'], [k0, (k0 + 2) % 4], best['res'], foto, kar, R, out, td, cvet=kraska())
        if k_v is not None:
            k_vybran, spornyj = k_v, False
            out['shagi']['pered_180'] = {'iou_a': round(iou_a, 4), 'iou_b': round(iou_b, 4), 'k_vybran': k_v, 'vybran': 'нейросеть ориентации (VLM): ничья силуэта', 'spornyj': False}
    if k_vybran != k0:
        k0, me = k_vybran, sosed
    k_izg, pometka_izg = izgolovie(V2, best['yaw'], k0, kar, R, chet)
    if pometka_izg:
        k0, spornyj = k_izg, False
        out['zametki'].append(pometka_izg)
    V3, Mfull, prep2 = pozu(k0)
    h = hvost(V3)
    if spornyj:
        out['shagi']['pered_180'] = {'iou_a': round(iou_a, 4), 'iou_b': round(iou_b, 4), 'k_vybran': k_vybran, 'vybran': 'оставлен поворот входа (ничья силуэта)', 'spornyj': True}
        out['ne_provereno'].append(f'перёд спорный: силуэт спереди и сзади одинаков (IoU {iou_a:.3f} / {iou_b:.3f}) — решает нейросеть ориентации')
    out['shagi']['povorot']['plan_fix'] = prep2
    out["M"] = Mfull
    out["shift"] = (V3[0] - V1[0] @ Mfull.T)          # сырая вершина (тела) → поставленная: v @ M.T + shift (для P.bake по сырому файлу)
    out['telo'] = (V3, F1)
    out['siluet_posle'] = me
    out['shagi'].update(h['shagi'])
    out['glazom'] += h['glazom']
    out['ne_provereno'] += h['ne_provereno']
    out['zametki'] += h['zametki']
    brak += h['brak']

    # итог
    seen, uniq = set(), []
    for kod, tekst in brak:
        if tekst not in seen:
            seen.add(tekst)
            uniq.append({'kod': kod, 'tekst': tekst})
    out['prichiny'] = uniq
    out['status'] = 'brak' if uniq else ('ne_provereno' if out['ne_provereno'] else 'godna')
    out['vremya_s'] = round(time.time() - t0, 1)
    return out


def _fake_params(card):
    import shag_forma as SF
    return SF._fake_params(card)


def _bez_massivov(o):
    """JSON-безопасная копия результата (без numpy)."""
    skip = {'telo', 'syroe', 'M', 'shift', 'siluet_posle'}
    d = {k: v for k, v in o.items() if k not in skip}
    if 'M' in o:
        d['M'] = np.round(o['M'], 5).tolist()
    return json.loads(json.dumps(d, ensure_ascii=False, default=lambda x: x.item() if hasattr(x, 'item') else str(x)))


# =====================================================================================================================================
# ПРОБА: готовые сырые GLB (без генерации), CPU, 0 долл. Набор: браки из lozhnyj-brak-primery.tsv + контроль (всё остальное с сырой формой).
# =====================================================================================================================================
LOGS = os.path.expanduser('~/remlab-logs')
_PROBA = DEFAULTS.get("proba") or {}                              # пути набора пробы (от ~/remlab-logs) и сам набор — rules/forma-postanovka.json
IZ_BRAKA = os.path.join(LOGS, _PROBA.get("iz_braka") or "")
KON_PAPKI = dict(_PROBA.get("kon_papki") or {})
DOP = os.path.join(LOGS, _PROBA.get("dop") or "")
NASTOYASHCHIE = tuple(_PROBA.get("nastoyashchie") or ())          # из плана: должны остаться браком (набор — в rules/forma-postanovka.json)
GODNYE6 = tuple(tuple(x) for x in (_PROBA.get("godnye6") or ()))      # «ЛОЖНЫЙ (товар годен)»: после — годными


def _papka_syrogo(kon, sku6):
    for rel in KON_PAPKI[kon]:
        for d in sorted(os.listdir(os.path.join(LOGS, rel))) if os.path.isdir(os.path.join(LOGS, rel)) else []:
            full = os.path.join(LOGS, rel, d)
            if d.endswith(sku6) and os.path.isfile(full + '/glb_syroy.glb') and os.path.isfile(full + '/rgba.png'):
                return full
    return None


def _nabor():
    """→ [{'id','kon','sku','papka','metka': 'brak'|'kontrol','staroe': {...}}]."""
    import csv
    brak = []
    for r in list(csv.reader(open(IZ_BRAKA, encoding='utf-8'), delimiter='\t'))[1:]:
        kon, sku, pravilo, verdikt = r[0], r[1], r[2], r[3]
        brak.append({'kon': kon, 'sku': sku, 'pravilo': pravilo, 'verdikt': verdikt, 'chto_vidno': r[4] if len(r) > 4 else ''})
    zanyato = {(b['kon'], b['sku']) for b in brak}
    nab = []
    for b in brak:
        pk = _papka_syrogo(b['kon'], b['sku'])
        nab.append({'id': f'k{b["kon"]}-{b["sku"]}', 'kon': b['kon'], 'sku': b['sku'], 'papka': pk, 'metka': 'brak', 'staroe': b})
    vse = {}
    for kon, rels in KON_PAPKI.items():
        for rel in rels:
            base = os.path.join(LOGS, rel)
            if not os.path.isdir(base):
                continue
            for d in sorted(os.listdir(base)):
                full = os.path.join(base, d)
                if os.path.isfile(full + '/glb_syroy.glb') and os.path.isfile(full + '/rgba.png'):
                    vse.setdefault((kon, d[-6:]), full)
    # подтверждение годности: глаз директора, итоги c7, шаг forma = proshla в старом прогоне
    godnye = set()
    for fn in _PROBA.get("godnye_itogi") or ():
        for l in open(os.path.join(LOGS, fn), encoding='utf-8'):
            d = json.loads(l)
            if d.get('itog') == 'годен':
                godnye.add(d['nomer'][-6:])
    for (kon, sku), full in sorted(vse.items()):
        if (kon, sku) in zanyato:
            continue
        try:
            ps = json.load(open(full + '/pasport.json', encoding='utf-8'))
            f = [s for s in ps.get('shagi', []) if s.get('imya') == 'forma']
            if f and f[0].get('status') == 'proshla':
                godnye.add(sku)
        except Exception:  # noqa: BLE001
            pass
        nab.append({'id': f'k{kon}-{sku}', 'kon': kon, 'sku': sku, 'papka': full, 'metka': 'kontrol', 'godnyj_podtverzhden': sku in godnye})
    return nab


def _kartochka(papka, dop):
    import kontrakt as K
    import shag_forma as SF
    nomer = os.path.basename(papka).replace('_', ':', 1)
    tovar = K.Tovar(nomer, papka, {'glb_syroy': papka + '/glb_syroy.glb', 'rgba': papka + '/rgba.png'})
    ktx = K.Kontekst(os.path.dirname(papka), suho=True, dop=dop)
    return SF.kartochka(tovar, ktx)


def _prochitat_staroe_forma(papka):
    try:
        ps = json.load(open(papka + '/pasport.json', encoding='utf-8'))
        f = [s for s in ps.get('shagi', []) if s.get('imya') == 'forma']
        return {'status': f[0].get('status'), 'prichina': (f[0].get('prichina') or '')[:160]} if f else None
    except Exception:  # noqa: BLE001
        return None


def _odin(elem, dop, vyhod):
    """Один товар → json в vyhod/res/<id>.json (если уже есть — пропуск)."""
    pj = os.path.join(vyhod, 'res', elem['id'] + '.json')
    if os.path.isfile(pj):
        return json.load(open(pj, encoding='utf-8'))
    rec = {'id': elem['id'], 'kon': elem['kon'], 'sku': elem['sku'], 'metka': elem['metka'], 'papka': elem['papka'], 'staroe': elem.get('staroe'),
           'godnyj_podtverzhden': elem.get('godnyj_podtverzhden')}
    if not elem['papka']:
        rec.update(status='net_syrogo', prichiny=[], ne_provereno=['сырой GLB не найден'])
    else:
        kar = _kartochka(elem['papka'], dop)
        rec['kartochka'] = {k: kar[k] for k in ('role', 'name', 'card_cm', 'istochnik')}
        rec['staroe_forma'] = _prochitat_staroe_forma(elem['papka'])
        if not kar['card_cm']:
            rec.update(status='ne_provereno', prichiny=[], ne_provereno=['нет размеров карточки'])
        else:
            try:
                o = postanovka(elem['papka'] + '/glb_syroy.glb', elem['papka'] + '/rgba.png', kar)
                rec.update(_bez_massivov(o))
                _sheet_data(o, elem, vyhod, kar)
            except Exception as e:  # noqa: BLE001
                import traceback
                rec.update(status='ne_provereno', prichiny=[], ne_provereno=[f'postanovka упала: {type(e).__name__}: {str(e)[:200]}'], traceback=traceback.format_exc()[-600:])
    os.makedirs(os.path.dirname(pj), exist_ok=True)
    json.dump(rec, open(pj, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return rec


def _sheet_data(o, elem, vyhod, kar):
    """Маски для листа «было/стало»: силуэт сырой формы (как есть, камера по фото) и поставленной."""
    from PIL import Image
    RR, FC, P = _libs()
    foto = np.array(Image.open(elem['papka'] + '/rgba.png').convert('RGBA'))
    Rs = FC.rules()['siluet']
    V0, F0 = o['syroe']
    s0 = FC.silhouette_check(V0, F0, foto, Rs)
    d = os.path.join(vyhod, 'maski')
    os.makedirs(d, exist_ok=True)
    arr = {'bylo_M': s0.get('_M'), 'bylo_P': s0.get('_P')}
    post = o.get('siluet_posle')
    if post and post.get('_M') is not None:
        arr.update(stalo_M=post['_M'], stalo_P=post['_P'])
    np.savez_compressed(os.path.join(d, elem['id'] + '.npz'), **{k: v for k, v in arr.items() if v is not None},
                        bylo_iou=s0.get('iou_допуск', 0.0), bylo_kamera=np.array(s0.get('камера') or (0, 0)))


def _svod(vyhod, nab):
    """Считаем четыре критерия по плану и пишем паспорт пробы."""
    recs = {e['id']: json.load(open(os.path.join(vyhod, 'res', e['id'] + '.json'), encoding='utf-8')) for e in nab if os.path.isfile(os.path.join(vyhod, 'res', e['id'] + '.json'))}
    brak = [r for r in recs.values() if r['metka'] == 'brak']
    kod_stary = {'proporcii': ('proporcii', 'neverna_glubina'), 'perekos': ('perekos',), 'trapeciya': ('trapeciya',), 'visyashchaya_nozhka': ('visyashchaya_nozhka',), 'dyra': ('dyra',),
                 'naklon': ('naklon',), 'forma_drugoe (рябь/волна грани)': ('forma_drugoe',)}
    tabl = []
    for r in brak:
        st = r.get('staroe') or {}
        kody = sorted({p['kod'] for p in r.get('prichiny', [])})
        staryj = st.get('pravilo')
        ushla = staryj not in kody and not (staryj == 'proporcii' and 'neverna_glubina' in kody)
        lozh = 'ЛОЖНЫЙ' in st.get('verdikt', '') or 'причина ложная' in st.get('verdikt', '')
        tabl.append({'id': r['id'], 'staroe_pravilo': staryj, 'staryj_vyerdikt': st.get('verdikt'), 'novyj_status': r['status'], 'novye_kody': kody, 'staraya_prichina_ushla': ushla,
                     'lozhnaya_prichina': lozh, 'godnyj_tovar': 'товар годен' in st.get('verdikt', ''), 'nastoyashchij': r['sku'] in NASTOYASHCHIE})
    k1 = [t for t in tabl if t['lozhnaya_prichina']]
    k2 = [t for t in tabl if t['godnyj_tovar']]
    k3 = [t for t in tabl if t['nastoyashchij']]
    kont = [r for r in recs.values() if r['metka'] == 'kontrol']
    kont_pod = [r for r in kont if r.get('godnyj_podtverzhden')]
    sv = {
        'kriterij_1_lozhnyh_ushlo': {'ozhidanie': '≥ 8 из 11', 'fakt': f'{sum(t["staraya_prichina_ushla"] for t in k1)} из {len(k1)}', 'strok': k1},
        'kriterij_2_godnyh_godnymi': {'ozhidanie': '≥ 5 из 6', 'fakt': f'{sum(t["novyj_status"] == "godna" for t in k2)} из {len(k2)}', 'strok': k2},
        'kriterij_3_nastoyashchih_ostalis_brakom': {'ozhidanie': 'все 9', 'fakt': f'{sum(t["novyj_status"] == "brak" for t in k3)} из {len(k3)} строк', 'strok': k3},
        'kriterij_4_novyh_brakov_v_kontrole': {'ozhidanie': '0 (допуск 1)', 'kontrol_vsego': len(kont), 'kontrol_podtverzhdenno_godnyh': len(kont_pod),
                                                'novyh_brakov_sredi_vseh': sum(r['status'] == 'brak' for r in kont), 'novyh_brakov_sredi_podtverzhdennyh': sum(r['status'] == 'brak' for r in kont_pod),
                                                'ne_provereno': sum(r['status'] == 'ne_provereno' for r in kont), 'godnyh': sum(r['status'] == 'godna' for r in kont)},
        'brak_do_posle': {'bylo_forma_ne_proshla': None, 'novyj_brak': sum(t['novyj_status'] == 'brak' for t in tabl), 'novyj_ne_provereno': sum(t['novyj_status'] == 'ne_provereno' for t in tabl),
                          'novyj_godna': sum(t['novyj_status'] == 'godna' for t in tabl), 'iz': len(tabl)},
        'tablica_braka': tabl,
        'kontrol': [{'id': r['id'], 'podtverzhden': r.get('godnyj_podtverzhden'), 'status': r['status'], 'prichiny': [p['tekst'][:140] for p in r.get('prichiny', [])], 'ne_provereno': r.get('ne_provereno'),
                     'glazom': r.get('glazom'), 'staroe_forma': r.get('staroe_forma')} for r in kont],
        'shagi_chto_sdelal': _shagi_svod(recs),
    }
    json.dump(sv, open(os.path.join(vyhod, 'pasport-proby.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return sv, recs


def _shagi_svod(recs):
    """Итог каждого шага: сколько раз сработал / что изменил."""
    s = {'kuski_otrezano_modelej': 0, 'kuski_krupnyj_brak': 0, 'niz_ne_proveren': 0, 'niz_vyrovnen': 0, 'povorot_svideteli_soshlis': 0, 'povorot_svideteli_razoshlis': 0, 'povorot_kruglye': 0,
         'pered_foto': 0, 'pered_kartochka': 0, 'pered_siluet': 0, 'pered_ne_reshen': 0, 'vglub': 0, 'proporcii_brak': 0, 'proporcii_glazom': 0, 'trapeciya': 0, 'naklon': 0, 'opory': 0, 'vsego': len(recs)}
    for r in recs.values():
        sh = r.get('shagi') or {}
        k = sh.get('kuski') or {}
        s['kuski_otrezano_modelej'] += bool(k.get('otrezano'))
        s['kuski_krupnyj_brak'] += bool(k.get('krupnye'))
        n = sh.get('niz') or {}
        s['niz_vyrovnen'] += bool(n.get('povernuto_nizom_grad'))
        s['niz_ne_proveren'] += any('низ:' in x for x in (r.get('ne_provereno') or []))
        p = sh.get('povorot') or {}
        txt = p.get('reshenie') or ''
        s['povorot_svideteli_soshlis'] += 'сошлись' in txt
        s['povorot_svideteli_razoshlis'] += 'разошлись' in txt
        s['povorot_kruglye'] += 'круглое' in txt
        pr = (sh.get('pered') or {}).get('reshen')
        s['pered_foto'] += pr == 'foto'
        s['pered_kartochka'] += pr == 'kartochka'
        s['pered_siluet'] += pr == 'siluet'
        s['pered_ne_reshen'] += any('перёд' in x for x in (r.get('ne_provereno') or []))
        kods = {x['kod'] for x in r.get('prichiny', [])}
        s['vglub'] += 'neverna_glubina' in kods
        s['proporcii_brak'] += 'proporcii' in kods
        s['proporcii_glazom'] += any('пропорции расходятся' in x for x in (r.get('glazom') or []))
        s['trapeciya'] += 'trapeciya' in kods
        s['naklon'] += 'naklon' in kods
        s['opory'] += 'visyashchaya_nozhka' in kods
    return s


def _listy(vyhod, recs):
    """Листы «было/стало»: на строку — фото-силуэт и модель сырой формы (было), фото-силуэт и модель после постановки (стало); по 3 на лист."""
    from PIL import Image, ImageDraw
    d = os.path.join(vyhod, 'maski')
    ids = [i for i in sorted(recs) if os.path.isfile(os.path.join(d, i + '.npz'))]
    kont = [i for i in ids if recs[i]['metka'] == 'kontrol']
    brak = [i for i in ids if recs[i]['metka'] == 'brak']

    def pic(M, Pm):
        im = np.zeros(M.shape + (3,), np.uint8)
        im[Pm & ~M] = (60, 200, 60)              # только фото — зелёное
        im[M & ~Pm] = (220, 60, 60)              # только модель — красное
        im[M & Pm] = (230, 230, 230)             # совпало — светлое
        return Image.fromarray(im)

    def lines(r):
        st = r.get('staroe') or {}
        a = f'{r["id"]} {r.get("kartochka", {}).get("role", "")}'
        b = f'было: {st.get("pravilo", "-")} · {st.get("verdikt", "")[:34]}' if st else f'было: forma {(r.get("staroe_forma") or {}).get("status", "-")}'
        kody = ', '.join(sorted({p['kod'] for p in r.get('prichiny', [])})) or '-'
        c = f'стало: {r["status"]} [{kody}]'
        e = ('; '.join(p['tekst'] for p in r.get('prichiny', []))[:90]) or ('; '.join(r.get('ne_provereno') or [])[:90])
        return a, b, c, e

    def sheet(ids_, name):
        W = 420
        rows = []
        for i in ids_:
            z = np.load(os.path.join(d, i + '.npz'))
            r = recs[i]
            a, b, c, e = lines(r)
            row = Image.new('RGB', (W * 2 + 20, W + 90), (24, 24, 28))
            dr = ImageDraw.Draw(row)
            row.paste(pic(z['bylo_M'], z['bylo_P']).resize((W, W)), (0, 90))
            if 'stalo_M' in z.files:
                row.paste(pic(z['stalo_M'], z['stalo_P']).resize((W, W)), (W + 20, 90))
            dr.text((6, 4), a, fill=(255, 255, 255))
            dr.text((6, 22), b, fill=(255, 210, 120))
            dr.text((6, 40), c, fill=(150, 230, 150) if r['status'] == 'godna' else ((255, 130, 130) if r['status'] == 'brak' else (200, 200, 120)))
            dr.text((6, 58), e, fill=(210, 210, 210))
            dr.text((6, 76), 'ДО (сырая как есть): зелёное — только фото, красное — только модель', fill=(160, 160, 160))
            dr.text((W + 26, 76), 'ПОСЛЕ постановки', fill=(160, 160, 160))
            rows.append(row)
        sh = Image.new('RGB', (rows[0].width, sum(x.height for x in rows)), (24, 24, 28))
        y = 0
        for x in rows:
            sh.paste(x, (0, y))
            y += x.height
        sh.save(os.path.join(vyhod, name), quality=88)
    out = []
    for nm, lst in (('list-brak', brak), ('list-kontrol', kont)):
        for j in range(0, len(lst), 3):
            fn = f'{nm}-{j // 3 + 1:02d}.jpg'
            sheet(lst[j:j + 3], fn)
            out.append(fn)
    return out


def _plan_vid(V, F, W, FC, card=None, podpis=''):
    """Вид сверху (x вправо, z вниз: камера внизу, перёд — к ней) сетки; жёлтая рамка — карточка Ш×Г той же площади, что габарит модели. → PIL.Image W×W."""
    import cv2
    from PIL import Image, ImageDraw, ImageFont
    lo, hi = V.min(0), V.max(0)
    sc = (W - 70) / max(hi[0] - lo[0], hi[2] - lo[2], 1e-9)
    cx, cz = (lo[0] + hi[0]) / 2, (lo[2] + hi[2]) / 2
    Vs = V[:: max(1, len(V) // 300000)]
    ij = np.round(np.stack([(Vs[:, 2] - cz) * sc + W / 2 - 8, (Vs[:, 0] - cx) * sc + W / 2], axis=1)).astype(int)
    ij = ij[(ij >= 0).all(1) & (ij < W).all(1)]
    m = np.zeros((W, W), np.uint8)
    m[ij[:, 0], ij[:, 1]] = 200
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    im = Image.fromarray(np.stack([m, m, m], axis=2))
    dr = ImageDraw.Draw(im)
    f = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 12)
    x0, x1 = (lo[0] - cx) * sc + W / 2, (hi[0] - cx) * sc + W / 2
    z0, z1 = (lo[2] - cz) * sc + W / 2 - 8, (hi[2] - cz) * sc + W / 2 - 8
    dr.rectangle([x0, z0, x1, z1], outline=(90, 160, 255))
    if card and card[0] and card[2]:
        k = math.sqrt((x1 - x0) * (z1 - z0) / (card[0] * card[2]))
        w, d = card[0] * k, card[2] * k
        dr.rectangle([W / 2 - w / 2, (z0 + z1) / 2 - d / 2, W / 2 + w / 2, (z0 + z1) / 2 + d / 2], outline=(255, 210, 60))
    dr.text((4, W - 18), podpis, fill=(220, 220, 220), font=f)
    return im


def _listy_novye(vyhod, recs):
    """Листы «было/стало», по 3 товара: фото | сырая форма сверху (как лежит в файле) | после постановки сверху | силуэт после постановки на фото.
    Жёлтая рамка — карточка (Ш×Г) того же объёма; синяя — габарит модели; перёд — внизу картинки (камера)."""
    from PIL import Image, ImageDraw, ImageFont
    RR, FC, P = _libs()
    f1 = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 13)
    f2 = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 14)
    d = os.path.join(vyhod, 'maski')
    W = 300
    ids = sorted(recs)
    groups = {'list-brak': [i for i in ids if recs[i]['metka'] == 'brak'], 'list-kontrol': [i for i in ids if recs[i]['metka'] == 'kontrol']}

    def foto(path):
        im = Image.open(path).convert('RGBA')
        bg = Image.new('RGBA', im.size, (60, 60, 64, 255))
        bg.alpha_composite(im)
        bg = bg.convert('RGB')
        bg.thumbnail((W, W))
        out = Image.new('RGB', (W, W), (24, 24, 28))
        out.paste(bg, ((W - bg.width) // 2, (W - bg.height) // 2))
        return out

    def stroki(r):
        st = r.get('staroe') or {}
        kar = r.get('kartochka') or {}
        sm = kar.get('card_cm')
        a = f'{r["id"]} · {kar.get("role", "")} · карточка {sm}'
        if st:
            b = f'БЫЛО: {st.get("pravilo", "-")} · {st.get("verdikt", "")}'
        else:
            sf = r.get('staroe_forma') or {}
            b = f'БЫЛО: форма {sf.get("status", "-")}' + (' (подтверждённо годна)' if r.get('godnyj_podtverzhden') else '')
        kody = ', '.join(sorted({p['kod'] for p in r.get('prichiny', [])}))
        c = f'СТАЛО: {r["status"]}' + (f' [{kody}]' if kody else '')
        txt = '; '.join(p['tekst'] for p in r.get('prichiny', [])) or '; '.join(r.get('ne_provereno') or []) or '; '.join(r.get('glazom') or [])
        return a, b, c, txt[:150]
    out = []
    for nm, lst in groups.items():
        for j in range(0, len(lst), 3):
            rows = []
            for i in lst[j:j + 3]:
                r = recs[i]
                a, b, c, txt = stroki(r)
                row = Image.new('RGB', (W * 4 + 30, W + 92), (24, 24, 28))
                dr = ImageDraw.Draw(row)
                dr.text((6, 4), a, fill=(255, 255, 255), font=f2)
                dr.text((6, 24), b, fill=(255, 210, 120), font=f1)
                dr.text((6, 44), c, fill=(150, 230, 150) if r['status'] == 'godna' else ((255, 130, 130) if r['status'] == 'brak' else (230, 220, 120)), font=f1)
                dr.text((6, 64), txt[:100], fill=(200, 200, 200), font=f1)
                dr.text((6, 78), txt[100:200], fill=(200, 200, 200), font=f1)
                try:
                    row.paste(foto(r['papka'] + '/rgba.png'), (0, 92))
                    with tempfile.TemporaryDirectory() as td:
                        flat, _ = RR.flatten(r['papka'] + '/glb_syroy.glb', td)
                        V0, F0 = P.load(flat)
                    card = (r.get('kartochka') or {}).get('card_cm')
                    row.paste(_plan_vid(V0, F0, W, FC, card, 'было: сверху, как в файле'), (W + 10, 92))
                    if r.get('M'):
                        M = np.array(r['M'])
                        row.paste(_plan_vid(V0 @ M.T, F0, W, FC, card, 'стало: сверху, перёд — вниз'), (2 * W + 20, 92))
                    z = os.path.join(d, i + '.npz')
                    if os.path.isfile(z):
                        zz = np.load(z)
                        if 'stalo_M' in zz.files:
                            M_, P_ = zz['stalo_M'], zz['stalo_P']
                            im = np.zeros(M_.shape + (3,), np.uint8)
                            im[P_ & ~M_] = (60, 200, 60)
                            im[M_ & ~P_] = (220, 60, 60)
                            im[M_ & P_] = (230, 230, 230)
                            row.paste(Image.fromarray(im).resize((W, W)), (3 * W + 30, 92))
                            dr.text((3 * W + 34, 96), 'силуэт стало: зелёное только фото, красное только модель', fill=(180, 180, 180), font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 10))
                except Exception as e:  # noqa: BLE001
                    dr.text((W + 14, 120), f'нет картинки: {type(e).__name__}', fill=(255, 130, 130), font=f1)
                rows.append(row)
            sh = Image.new('RGB', (rows[0].width, sum(x.height for x in rows)), (24, 24, 28))
            y = 0
            for x in rows:
                sh.paste(x, (0, y))
                y += x.height
            fn = f'{nm}-{j // 3 + 1:02d}.jpg'
            sh.save(os.path.join(vyhod, fn), quality=86)
            out.append(fn)
    return out


def _korobka(sx, sy, sz, n=4):
    """Сетчатая коробка (вершины, грани) с центром в нуле; n ячеек на сторону — чтобы у граней были нормали по всем сторонам."""
    V, F = [], []

    def plane(o, a, b):
        base = len(V)
        for i in range(n + 1):
            for j in range(n + 1):
                V.append(np.array(o) + np.array(a) * i / n + np.array(b) * j / n)
        for i in range(n):
            for j in range(n):
                k = base + i * (n + 1) + j
                F.append([k, k + 1, k + n + 1])
                F.append([k + 1, k + n + 2, k + n + 1])
    h = np.array([sx, sy, sz]) / 2
    for s_ in (-1, 1):
        plane([-h[0], -h[1], s_ * h[2]], [2 * h[0], 0, 0], [0, 2 * h[1], 0])
        plane([s_ * h[0], -h[1], -h[2]], [0, 0, 2 * h[2]], [0, 2 * h[1], 0])
        plane([-h[0], s_ * h[1], -h[2]], [2 * h[0], 0, 0], [0, 0, 2 * h[2]])
    return np.array(V, float), np.array(F, int)


def selftest() -> int:
    """Самопроверка без фото и без GLB: очистка кусков, низ, свидетели поворота, мерки. Возвращает число провалов."""
    RR = _libs()[0]
    bad = 0

    def chk(nm, ok):
        nonlocal bad
        print(('OK   ' if ok else 'FAIL ') + nm)
        bad += 0 if ok else 1
    V, F = _korobka(1.0, 0.8, 0.4)
    # 1. кусок: касающийся остаётся, оторванный мелкий отрезается, оторванный крупный — брак
    Vm, Fm = _korobka(0.06, 0.06, 0.06, 2)
    Vk = np.concatenate([V, Vm + np.array([2.0, 0, 0])])
    Fk = np.concatenate([F, Fm + len(V)])
    Vb, Fb, rep, brak = kuski(Vk, Fk, DEFAULTS)
    chk('оторванный мелкий кусок (<3 %) отрезан, брака нет', len(rep['otrezano']) == 1 and not brak and len(Vb) == len(V))
    Vm2, Fm2 = _korobka(0.5, 0.5, 0.5, 2)
    Vk2 = np.concatenate([V, Vm2 + np.array([2.0, 0, 0])])
    Fk2 = np.concatenate([F, Fm2 + len(V)])
    _, _, rep2, brak2 = kuski(Vk2, Fk2, DEFAULTS)
    chk('оторванный крупный кусок (>3 %) — брак «lishnij_kusok»', brak2 and brak2[0][0] == 'lishnij_kusok')
    Vt, Ft = _korobka(0.3, 0.3, 0.3, 2)
    Vk3 = np.concatenate([V, Vt + np.array([0, 0.4 + 0.15, 0])])                                  # куб сверху касается
    Fk3 = np.concatenate([F, Ft + len(V)])
    _, _, rep3, brak3 = kuski(Vk3, Fk3, DEFAULTS)
    chk('касающийся кусок остаётся частью тела', not rep3['otrezano'] and not brak3)
    # 2. низ: наклон 8° принимаем и выравниваем, 25° — «не проверено»
    for deg, ok in ((8.0, True), (25.0, False)):
        Vr = V @ np.array([[1, 0, 0], [0, math.cos(math.radians(deg)), -math.sin(math.radians(deg))], [0, math.sin(math.radians(deg)), math.cos(math.radians(deg))]]).T
        M, rp, why = niz(Vr, DEFAULTS, RR)
        chk(f'низ наклонён на {deg}°: {"принят" if ok else "не проверено"}', (why is None) == ok)
    # 3. свидетели поворота на коробке, повёрнутой на 25°
    Vy = V @ _yaw(math.radians(25)).T
    fa, fb, rp3 = _svideteli(Vy, F, RR)
    chk('свидетели сходятся на повёрнутой коробке (оба ≈ −25° по модулю 90)', fa is not None and fb is not None and _raznica90(fa, -25) < 1.5 and _raznica90(fb, -25) < 1.5)
    # 4. мерки: пропорции
    kar = {'role': 'шкаф', 'name': '', 'card_cm': [100.0, 80.0, 40.0]}
    r5, b5, g5 = merki(V * 100, F, kar, DEFAULTS, RR)
    chk('пропорции совпали: нет брака и «глазом»', not b5 and not g5)
    r5, b5, g5 = merki(_korobka(0.4, 0.8, 1.0)[0] * 100, F, kar, DEFAULTS, RR)
    chk('построена вглубь (Ш и Г карточки поменялись): брак neverna_glubina', b5 and b5[0][0] == 'neverna_glubina')
    print('провалов:', bad)
    return bad


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description='Постановка формы: проба на готовых сырых GLB (23 брака + контроль).')
    ap.add_argument('--proba', action='store_true')
    ap.add_argument('--out', default=os.path.join(LOGS, _PROBA.get("vyhod") or "proba"))
    ap.add_argument('--tolko', default='', help='id через запятую (k1-228055,…) — только они')
    ap.add_argument('--svod', action='store_true', help='не считать заново, только свод и листы по готовому')
    ap.add_argument('--chast', default='0/1', help='i/n — свой кусок набора, для двух процессов')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    if a.selftest:
        return 1 if selftest() else 0
    if not a.proba:
        ap.print_help()
        return 2
    nab = _nabor()
    sel = [e for e in nab if not a.tolko or e['id'] in a.tolko.split(',')]
    i, n = (int(x) for x in a.chast.split('/'))
    work = [e for k, e in enumerate(sel) if k % n == i]
    dop = json.load(open(DOP, encoding='utf-8'))
    os.makedirs(a.out, exist_ok=True)
    if not a.svod:
        for e in work:
            t0 = time.time()
            r = _odin(e, dop, a.out)
            print(f'{e["id"]:12s} {e["metka"]:7s} {r["status"]:13s} {time.time() - t0:5.0f}с  {"; ".join(p["kod"] for p in r.get("prichiny", []))}  {"; ".join(r.get("ne_provereno") or [])[:80]}', flush=True)
    if n == 1 or a.svod:
        sv, recs = _svod(a.out, nab)
        print(json.dumps({k: (v if k not in ('tablica_braka', 'kontrol') else '…') for k, v in sv.items()}, ensure_ascii=False, indent=1)[:3500])
        print('листы:', _listy_novye(a.out, recs))
    return 0


if __name__ == '__main__':
    sys.exit(main())
