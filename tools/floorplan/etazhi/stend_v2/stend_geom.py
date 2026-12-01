"""Стенд v2 — геометрия без зависимостей от модулей подтяжки (стенд гоняет чужую подтяжку чёрным ящиком в том же процессе — имена не должны пересечься).
Привязка — формат vetka_fit/fit-ruki: поворот вокруг rot_center_cm (см), зеркало по y, масштаб, сдвиг (как tolshchina.to_px_fn)."""
import math

import numpy as np

UNIT = {'cm': 1.0, 'm': 100.0, 'mm': 0.1}


def k_plana(plan):
    return UNIT.get(plan.get('units', 'cm'), 1.0)


def rot_about(Q, deg, c):
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    d = np.asarray(Q, float).reshape(-1, 2) - np.array(c, float)
    return np.stack([c[0] + d[:, 0] * ca - d[:, 1] * sa, c[1] + d[:, 0] * sa + d[:, 1] * ca], 1)


def v_px(fit, P):
    """план (см) → пиксели листа."""
    P = np.asarray(P, float).reshape(-1, 2)
    rot, rc = fit.get('rot_deg') or 0.0, fit.get('rot_center_cm')
    if rot and rc:
        P = rot_about(P, rot, rc)
    if fit.get('flipy'):
        P = P * [1.0, -1.0]
    return P * float(fit['scale_px_per_unit_cm']) + np.array(fit['shift_px'], float)


def iz_px(fit, Q):
    """пиксели листа → план (см): обратное к v_px."""
    P = (np.asarray(Q, float).reshape(-1, 2) - np.array(fit['shift_px'], float)) / float(fit['scale_px_per_unit_cm'])
    if fit.get('flipy'):
        P = P * [1.0, -1.0]
    rot, rc = fit.get('rot_deg') or 0.0, fit.get('rot_center_cm')
    if rot and rc:
        P = rot_about(P, -rot, rc)
    return P


def fit_po_tochkam(fit, p, q):
    """привязка (поворот вокруг центра точек плана, масштаб, сдвиг; без зеркала), переводящая точки плана p (см) в пиксели q — Прокруст."""
    p, q = np.asarray(p, float), np.asarray(q, float)
    rc = p.mean(0)
    pc, qc = p - rc, q - q.mean(0)
    U, S, Vt = np.linalg.svd(pc.T @ qc)
    Rm = (U @ Vt).T
    if np.linalg.det(Rm) < 0:
        raise ValueError('отражение — привязка с зеркалом не поддержана')
    sc = float(S.sum() / (pc ** 2).sum())
    sh = q.mean(0) - sc * rc
    return dict(fit, scale_px_per_unit_cm=sc, shift_px=[float(sh[0]), float(sh[1])], rot_deg=math.degrees(math.atan2(Rm[1, 0], Rm[0, 0])),
                rot_center_cm=[float(rc[0]), float(rc[1])], flipy=False)


def steny_cm(plan):
    """{id стены: (A, B)} в см (первый уровень — стенд берёт одноуровневые листы)."""
    k = k_plana(plan)
    return {w['id']: (np.array(w['from'], float) * k, np.array(w['to'], float) * k) for w in plan['levels'][0]['walls']}


def steny_px(plan, fit):
    return {i: tuple(v_px(fit, np.array(ab))) for i, ab in steny_cm(plan).items()}


# --- изгиб: гладкое поле из смеси гауссиан (методика mapalignment create_displacement_field_maps; совет 141) ---
def pole(gaussy, X, Y):
    """смещение (px) в точках X, Y: Σ v_k · exp(−|p − c_k|² / 2σ_k²); gaussy — [[cx, cy, σ, vx, vy], …]."""
    Dx = np.zeros_like(X, dtype=np.float64)
    Dy = np.zeros_like(Y, dtype=np.float64)
    for cx, cy, sg, vx, vy in gaussy:
        e = np.exp(-((X - cx) ** 2 + (Y - cy) ** 2) / (2.0 * sg * sg))
        Dx += vx * e
        Dy += vy * e
    return Dx, Dy


def izgib_tochek(gaussy, Q, iters=40):
    """куда точка исходного листа x попадает на изогнутом: y = x + D(y) (лист изогнут выборкой g(y − D(y)))."""
    Q = np.asarray(Q, float).reshape(-1, 2)
    Y = Q.copy()
    for _ in range(iters):
        dx, dy = pole(gaussy, Y[:, 0], Y[:, 1])
        Y = Q + np.stack([dx, dy], 1)
    return Y


def karta(case, Q):
    """пиксели основы → пиксели листа случая (изменение листа известно точно: тот же лист, уменьшение, изгиб)."""
    Q = np.asarray(Q, float).reshape(-1, 2)
    kt = case['karta']
    if kt['tip'] == 'id':
        return Q
    if kt['tip'] == 'umen':                                   # cv2.resize: центр пикселя x → (x + 0,5)·k − 0,5, по осям отдельно
        return (Q + 0.5) * np.array(kt['k'], float) - 0.5
    if kt['tip'] == 'izgib':
        return izgib_tochek(kt['gaussy'], Q)
    raise ValueError(kt['tip'])


# --- расстояния для мерки ---
def os_oshibka(X, T, s):
    """отклонение стены X=(A, B) от истинной прямой T=(A*, B*), см: наибольшее из расстояний её концов до прямой; угол между ними, °."""
    a, b = np.asarray(T[0], float), np.asarray(T[1], float)
    d = b - a
    L = float(np.hypot(*d))
    if L < 1e-9:
        return 0.0, 0.0
    n = np.array([-d[1], d[0]]) / L
    e = max(abs(float(np.dot(np.asarray(X[0], float) - a, n))), abs(float(np.dot(np.asarray(X[1], float) - a, n)))) / s
    dx = np.asarray(X[1], float) - np.asarray(X[0], float)
    if float(np.hypot(*dx)) < 1e-9:
        return e, 90.0
    c = abs(float(np.dot(dx, d))) / (float(np.hypot(*dx)) * L)
    return e, math.degrees(math.acos(min(1.0, c)))
