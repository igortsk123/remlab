"""Вертикаль корпуса: у мебели с крышкой и стенками после постановки они обязаны стоять ровно.

Пол по кончикам ножек заваливает корпус, когда ножки в сетке нейросети разной длины; настенную панель оставляет наклонённой сама сетка (пересмотр к1 13.12:
вешалка 7°, обувница, стол и тумба 3–6° — все стояли «годен»). Выравниваем поворотом по плоскостям корпуса, короткие ножки дотягиваем до пола, габарит
возвращаем прежний (он по карточке). Мягкой мебели и стульям не применяется: там нет плоскостей, по которым судить. 0 долл.

    python -m tools.scout.konveyer.vertikal ФАЙЛ.glb "тип и название" [КУДА.glb]     # замер; с КУДА — записать выровненный
"""
from __future__ import annotations

import math
import os
import sys
import tempfile

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_SCOUT = os.path.dirname(_HERE)
for _p in (_HERE, _SCOUT):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def podhodit(rol: str, R: dict) -> bool:
    """Тип из списка rules/forma-postanovka.json `vertikal_tipy` (корень слова в типе или названии)."""
    t = ' ' + str(rol or '').lower()
    return any(' ' + w in t for w in R.get('vertikal_tipy', []))


def vverh(V, F):
    """Куда у корпуса «верх»: крышки и полки смотрят вдоль него, стенки — поперёк. → (u, доля площади в этих плоскостях). Сужения и раскос симметричных стенок взаимно гасятся."""
    t = V[F]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    a = np.linalg.norm(n, axis=1)
    ok = a > 0
    n, a = n[ok] / a[ok, None], a[ok]
    u, dolya = np.array([0.0, 1.0, 0.0]), 0.0
    for porog in (20, 12, 8, 6):
        c = n @ u
        verh = np.abs(c) > math.cos(math.radians(porog))
        bok = np.abs(c) < math.sin(math.radians(porog))
        if not (verh.any() or bok.any()):
            break
        M = (n[verh] * a[verh, None]).T @ n[verh] - (n[bok] * a[bok, None]).T @ n[bok]
        u = np.linalg.eigh(M)[1][:, -1]
        u = -u if u[1] < 0 else u
        dolya = float((a[verh].sum() + a[bok].sum()) / a.sum())
    return u, dolya


def verh_naklon(V, F, porog: float = 12.0):
    """Наклон только «верхних» плоскостей (крышка, полка, сиденье — нормаль в пределах `porog`° от вертикали), без стенок. → (наклон °, доля площади); (None, 0) — таких плоскостей нет.
    Стенки сами бывают наклонены по конструкции (спинка стула), а ровная крышка или сиденье говорят, что корпус стоит ровно."""
    t = V[F]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    a = np.linalg.norm(n, axis=1)
    ok = a > 0
    n, a = n[ok] / a[ok, None], a[ok]
    verh = np.abs(n[:, 1]) > math.cos(math.radians(porog))
    if not verh.any():
        return None, 0.0
    u = np.linalg.eigh((n[verh] * a[verh, None]).T @ n[verh])[1][:, -1]
    return math.degrees(math.acos(min(1.0, abs(float(u[1]))))), float(a[verh].sum() / a.sum())


def naklon_grad(V, F) -> float:
    return math.degrees(math.acos(min(1.0, float(vverh(V, F)[0][1]))))


def _povorot(u):
    """Кратчайший поворот u → +Y."""
    k = np.cross(u, np.array([0.0, 1.0, 0.0]))
    c = float(u[1])
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)


def _niz_korpusa(W) -> float:
    """Высота, где кончаются ножки: первый снизу слой, занимающий не меньше четверти клеток плана (пол = 0)."""
    h = float(W[:, 1].max())
    lo, hi = W[:, [0, 2]].min(0), W[:, [0, 2]].max(0)
    kl = np.clip(((W[:, [0, 2]] - lo) / np.maximum(hi - lo, 1e-9) * 10).astype(int), 0, 9)
    kod, sloj = kl[:, 0] * 10 + kl[:, 1], np.clip((W[:, 1] / h * 200).astype(int), 0, 199)
    for i in range(200):
        if len(np.unique(kod[sloj == i])) >= 25:
            return i * h / 200
    return 0.0


def dotyanut_nozhki(W, dopusk: float):
    """Ножки разной длины после выравнивания корпуса. → (функция вершин или None, высоты кончиков по четвертям). Ниже низа корпуса ножка растягивается до пола."""
    c = (W.min(0) + W.max(0)) / 2
    konchiki = {}
    for sx in (0, 1):
        for sz in (0, 1):
            m = ((W[:, 0] > c[0]) == bool(sx)) & ((W[:, 2] > c[2]) == bool(sz))
            if not m.any():
                return None, []
            P = W[m]
            konchiki[sx, sz] = P[np.argmin(P[:, 1])]
    y = [float(konchiki[k][1]) for k in sorted(konchiki)]
    hb = _niz_korpusa(W)
    if max(y) <= dopusk or hb <= max(y) * 1.5:          # все на полу; или «ножек» нет — низ корпуса сам у пола (тогда это не ножки)
        return None, y
    x0 = (konchiki[0, 0][0] + konchiki[0, 1][0]) / 2
    x1 = (konchiki[1, 0][0] + konchiki[1, 1][0]) / 2
    z0 = (konchiki[0, 0][2] + konchiki[1, 0][2]) / 2
    z1 = (konchiki[0, 1][2] + konchiki[1, 1][2]) / 2

    def tochki(P):
        a = np.clip((P[:, 0] - x0) / max(x1 - x0, 1e-9), 0, 1)
        b = np.clip((P[:, 2] - z0) / max(z1 - z0, 1e-9), 0, 1)
        t = ((1 - a) * (1 - b) * konchiki[0, 0][1] + (1 - a) * b * konchiki[0, 1][1]
             + a * (1 - b) * konchiki[1, 0][1] + a * b * konchiki[1, 1][1])
        Q = P.copy()
        Q[:, 1] = P[:, 1] - t * np.clip((hb - P[:, 1]) / np.maximum(hb - t, 1e-9), 0, 1)       # без обрезки снизу: она делает производную нулевой, нормали не пересчитать
        return Q

    return tochki, y


def vyrovnyat(glb: str, rol: str, R: dict, kuda: str | None = None) -> dict | None:
    """Выравнивает файл на месте (или в `kuda`). → None, если тип не из списка; иначе отчёт {'bylo_grad', 'stalo_grad', 'sdelano', 'pochemu', 'nozhki_dotyanuty'}."""
    if not podhodit(rol, R):
        return None
    import mesh_rovno_razmer as RR
    with tempfile.TemporaryDirectory(prefix='vertikal-', dir=os.path.dirname(os.path.abspath(kuda or glb))) as work:
        flat = RR.flatten(glb, work)[0]
        V, F = RR.P.load(flat)
        V, F = np.asarray(V, float), np.asarray(F)
        u, dolya = vverh(V, F)
        grad = math.degrees(math.acos(min(1.0, float(u[1]))))
        rep = {'bylo_grad': round(grad, 2), 'stalo_grad': round(grad, 2), 'dolya_ploskostej': round(dolya, 2), 'sdelano': False, 'nozhki_dotyanuty': False}
        if dolya < R['vertikal_dolya_ploskostej']:
            rep['pochemu'] = 'плоскостей корпуса мало — наклон по ним не судим'
            return rep
        if grad <= R['vertikal_min_grad']:
            rep['pochemu'] = 'стоит ровно'
            return rep
        if grad > R['vertikal_max_grad']:
            rep['pochemu'] = 'наклон больше предела выравнивания — это форма, не постановка'
            return rep
        M = _povorot(u)
        W = V @ M.T
        shift = np.array([0.0, -W[:, 1].min(), 0.0])
        W = W + shift
        tochki, _ = dotyanut_nozhki(W, R['vertikal_nozhka_dopusk_m'])
        if tochki is not None:
            W = tochki(W)
        # габарит — прежний (по карточке): завал раздувал его по горизонтали
        S = np.diag(np.ptp(V, axis=0) / np.maximum(np.ptp(W, axis=0), 1e-9))
        W2 = W @ S
        sdvig = V.min(0) - W2.min(0)
        sdvig[0], sdvig[2] = ((V.min(0) + V.max(0)) / 2 - (W2.min(0) + W2.max(0)) / 2)[[0, 2]]

        def vse(P):                                              # P — вершины после M (договор `bake`)
            Q = P + shift
            return (tochki(Q) if tochki is not None else Q) @ S

        out = os.path.join(work, 'rovno.glb')
        RR.P.bake(flat, out, M, sdvig, tochki=vse)
        V2, F2 = RR.P.load(out)
        stalo = naklon_grad(np.asarray(V2, float), np.asarray(F2))
        rep['stalo_grad'] = round(stalo, 2)
        if stalo >= grad:
            rep['pochemu'] = 'после поворота не ровнее — оставлено как было'
            return rep
        os.replace(out, kuda or glb)
        rep.update(sdelano=True, nozhki_dotyanuty=tochki is not None, pochemu=f'корпус выровнен: {grad:.1f}° → {stalo:.1f}°')
        return rep


def main(argv) -> int:
    import postanovka as PO
    glb, rol = argv[0], argv[1]
    if len(argv) > 2:
        print(vyrovnyat(glb, rol, PO.rules(), argv[2]))
        return 0
    import mesh_rovno_razmer as RR
    with tempfile.TemporaryDirectory(prefix='vertikal-') as work:
        V, F = RR.P.load(RR.flatten(glb, work)[0])
    print('подходит тип:', podhodit(rol, PO.rules()), '· наклон', round(naklon_grad(np.asarray(V, float), np.asarray(F)), 2), '°')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
