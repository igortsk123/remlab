"""«Не измерено» → честная метка (к2, разбор r7 § 3): стол на опорах, мягкое, круглое, подушка, симметричное в плане, «глазом» ≠ «не измерено»."""
import math
import os
import sys

import numpy as np

_SCOUT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [_SCOUT, os.path.join(_SCOUT, 'salad', 'trellis'), os.path.join(_SCOUT, 'konveyer')]

import forma_check as FC  # noqa: E402
import forma_pryamo as FY  # noqa: E402

from konveyer import postanovka as PS  # noqa: E402

RY = FC.rules()['pryamo']


def prizma(plan, y0, y1, n=20):
    """Призма по выпуклому контуру плана [(x, z)] — крышка, дно и стенки мелкими гранями."""
    plan = [np.array(p, float) for p in plan]
    V, F = [], []

    def tri(a, b, c, k):
        for i in range(k):
            for j in range(k - i):
                p = [a + (b - a) * (i + di) / k + (c - a) * (j + dj) / k for di, dj in ((0, 0), (1, 0), (0, 1), (1, 1))]
                for t in ((0, 1, 2), (1, 3, 2))[:2 if j < k - i - 1 else 1]:
                    F.append([len(V), len(V) + 1, len(V) + 2])
                    V.extend(p[q] for q in t)
    c = sum(plan) / len(plan)
    tocka = lambda p, y: np.array([p[0], y, p[1]])
    for i in range(len(plan)):
        a, b = plan[i], plan[(i + 1) % len(plan)]
        tri(tocka(c, y1), tocka(a, y1), tocka(b, y1), n)
        tri(tocka(c, y0), tocka(b, y0), tocka(a, y0), n)
        tri(tocka(a, y0), tocka(b, y0), tocka(b, y1), n)
        tri(tocka(a, y0), tocka(b, y1), tocka(a, y1), n)
    V = np.array(V)
    F = np.array(F)
    nrm = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    out = (nrm * (V[F].mean(1) - V.mean(0))).sum(1) < 0
    F[out] = F[out][:, ::-1]
    return V, F


def test_bokovaya_kromka_stoleshnicy_vmesto_vtoroj_grani():
    pryam = [(-0.6, -0.4), (0.6, -0.4), (0.6, 0.4), (-0.6, 0.4)]
    V, F = prizma(pryam, 0.70, 0.73)
    s = FY.bok_po_stoleshnice(V, F, np.array([0.0, 1.0, 0.0]), np.array([0.0, 0.0, 1.0]))
    assert s is not None and abs(FY._ang(np.array([0.0, 0.0, 1.0]), s) - 90) < 0.6
    sdvig = 0.8 / math.tan(math.radians(75))
    V, F = prizma([(-0.6, -0.4), (0.6, -0.4), (0.6 + sdvig, 0.4), (-0.6 + sdvig, 0.4)], 0.70, 0.73)
    s = FY.bok_po_stoleshnice(V, F, np.array([0.0, 1.0, 0.0]), np.array([0.0, 0.0, 1.0]))
    assert abs(FY._ang(np.array([0.0, 0.0, 1.0]), s) - 75) < 0.6                     # контроль: косая столешница даёт свой угол
    krug = [(0.5 * math.cos(a), 0.5 * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 72, endpoint=False)]
    V, F = prizma(krug, 0.70, 0.73, n=4)
    assert FY.bok_po_stoleshnice(V, F, np.array([0.0, 1.0, 0.0]), np.array([0.0, 0.0, 1.0])) is None


def _ang(**k):
    return dict({'верх_от_горизонта': 0.0, 'доля_верха': 0.3, 'перед_бок': None, 'перед_верх': 90.0, 'бок_верх': None, 'круглое': False, 'заполнение_плана': 0.9, 'поворот_плана': 0.0}, **k)


def test_myagkomu_i_stulu_vtoraya_gran_ne_nuzhna():
    for kind in ('soft', 'eye'):
        assert FY.guard(_ang(), RY, straightened=True, kind=kind) == ([], [])
    why, unm = FY.guard(_ang(), RY, straightened=True, kind='corpus')
    assert not why and any('перед–бок не измерен' in x for x in unm)                   # контроль: корпусной — по-прежнему «не измерено»


def test_myagkomu_kromka_stoleshnicy_ne_merka():
    a = _ang(перед_бок=76.0, перед_бок_по='контур столешницы')
    assert FY.guard(a, RY, straightened=True, kind='soft') == ([], [])
    assert any('по кромке столешницы' in x for x in FY.guard(a, RY, straightened=True, kind='corpus')[1])


def test_kruglomu_mera_naklon_k_polu_a_ne_bokovaya_gran():
    a = _ang(круглое=True, перед_верх=87.0)
    assert FY.guard(a, RY, straightened=True, kind='corpus', naklon_k_polu=0.4) == ([], [])
    why, unm = FY.guard(a, RY, straightened=True, kind='eye', naklon_k_polu=3.5)
    assert not why and unm[0].startswith('глазом:')
    assert FY.guard(a, RY, straightened=True, kind='corpus')[1][0].startswith('глазом:')  # без наклона — как раньше


def test_glazom_eto_ne_ne_izmereno():
    fc = {'итог': 'не проверено', 'не_проверено': ['углы: глазом: план повёрнут на -11°']}
    assert PS.razobrat_storozha(fc) == (['сторож формы: углы: план повёрнут на -11°'], [])
    fc['не_проверено'].append('пропорции: нет карточки')
    assert PS.razobrat_storozha(fc)[1] == ['сторож формы: пропорции: нет карточки']
    assert PS.razobrat_storozha({'итог': 'не проверено', 'не_проверено': []})[1] == ['сторож формы: нет причины']
    assert PS.razobrat_storozha({'итог': 'ok', 'не_проверено': []}) == ([], [])


def test_podushke_niz_ne_ishchem_stavim_po_kartochke():
    V, F = prizma([(-0.25, -0.07), (0.25, -0.07), (0.25, 0.07), (-0.25, 0.07)], 0.0, 0.5, n=8)
    t = math.radians(30)
    V = V @ np.array([[1, 0, 0], [0, math.cos(t), -math.sin(t)], [0, math.sin(t), math.cos(t)]]).T
    M, rep = PS.niz_po_karte(V, F, [50, 50, 14])
    assert abs(rep['povernuto_grad'] - 30) < 1.5
    assert abs(np.ptp((V @ M.T)[:, 2]) - 0.14) < 0.01
    M, rep = PS.niz_po_karte(V, F, [50, None, 30])                                  # высоты в карточке нет — это толщина: лежит плашмя
    assert abs(np.ptp((V @ M.T)[:, 1]) - 0.14) < 0.01 and rep['po_karte'].endswith('В')
    assert np.array_equal(PS.niz_po_karte(V, F, None)[0], np.eye(3))
    assert np.array_equal(PS.niz_po_karte(V, F, [50, None, None])[0], np.eye(3))


def test_lezhashchej_podushke_siluet_smotrit_i_sverhu():
    Rs = FC.rules()['siluet']
    assert max(FC.siluet_pravila(Rs, 'подушка')['elevacii']) == 90
    assert FC.siluet_pravila(Rs, 'пуф') is Rs
    foto = np.zeros((400, 600, 4), np.uint8)
    foto[50:350, 50:550] = 255                                                       # подушка 50×30 анфас
    V, F = prizma([(-0.25, -0.15), (0.25, -0.15), (0.25, 0.15), (-0.25, 0.15)], 0.0, 0.1, n=10)          # та же, лежит плашмя
    assert FC.silhouette_check(V, F, foto, Rs)['iou_допуск'] < 0.95
    assert FC.silhouette_check(V, F, foto, FC.siluet_pravila(Rs, 'подушка'))['iou_допуск'] > 0.98


def test_simmetrichnomu_v_plane_perjod_ne_nuzhen():
    R = PS.DEFAULTS
    kvadrat, _ = prizma([(-0.3, -0.3), (0.3, -0.3), (0.3, 0.3), (-0.3, 0.3)], 0.0, 0.4, n=40)
    assert PS.simmetrichno(kvadrat, 90, R)[0] and PS.simmetrichno(kvadrat, 180, R)[0]
    pryam, _ = prizma([(-0.6, -0.3), (0.6, -0.3), (0.6, 0.3), (-0.6, 0.3)], 0.0, 0.4, n=40)
    assert PS.simmetrichno(pryam, 180, R)[0] and not PS.simmetrichno(pryam, 90, R)[0]
    klin, _ = prizma([(-0.5, -0.3), (0.5, -0.3), (0.0, 0.4)], 0.0, 0.4, n=40)
    assert not PS.simmetrichno(klin, 180, R)[0]
    assert PS.simmetriya_nuzhna('пуф', R) and PS.simmetriya_nuzhna('столик', R)
    assert not any(PS.simmetriya_nuzhna(r, R) for r in ('шкаф-купе', 'комод', 'стол рабочий', 'кресло', ''))


def test_perekos_po_kromke_stoleshnicy_reshaet_glaz_a_ne_brak():
    why, unm = FY.guard(_ang(перед_бок=80.0, перед_бок_по='контур столешницы'), RY, straightened=True, kind='corpus')
    assert not why and any(x.startswith('глазом: перед–бок по кромке') for x in unm)
    assert FY.guard(_ang(перед_бок=80.0), RY, straightened=True, kind='corpus')[0]          # контроль: по боковой грани — отказ, как был
