"""Ускорение подтяжки на выправленном поиском формы листе (T-20261202-6 ч. 2; замер: поиск 10–16 с, подтяжка 225 с, главное — `polosa.grani_i_okna` и повторные подгонки).
Ответ не меняется: векторный выбор главной пары граней = прежний цикл `max(vse, key=sum(est…))` на случайных входах (в т.ч. при равенстве — первая); подгонка из памяти = подгонка заново."""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import polosa as PO  # noqa: E402


def _staryj(vse, pary, tol):
    def est(pp, A, B):
        return any(abs(a - A) <= tol and abs(b - B) <= tol for a, b in pp)
    return max(vse, key=lambda q: sum(est(pp, *q) for pp in pary))


def _vhod(rng, n, maxlin):
    pary = []
    for _ in range(n):
        k = int(rng.integers(0, maxlin + 1))
        x = np.sort(rng.integers(0, 40, k)).astype(float) + (rng.integers(0, 2, k) * 0.5)
        pary.append([(float(a), float(b)) for i, a in enumerate(x) for b in x[i + 1:] if 6 <= b - a <= 14])
    return sorted({pq for pp in pary for pq in pp}), pary


def test_glavnaya_para_kak_staryj_cikl_na_sluchajnyh_vhodah():
    rng = np.random.default_rng(7)
    proverok = 0
    for _ in range(60):
        vse, pary = _vhod(rng, int(rng.integers(3, 60)), int(rng.integers(2, 7)))
        if not vse:
            continue
        for tol in (1.0, 2.0, 3.5):
            assert PO._glavnaya_para(vse, pary, tol) == _staryj(vse, pary, tol)
            proverok += 1
    assert proverok > 100


def test_glavnaya_para_stolbcy_bez_par_i_odin_stolbec():
    vse, pary = [(1.0, 9.0)], [[], [(1.0, 9.0)], []]
    assert PO._glavnaya_para(vse, pary, 2.0) == (1.0, 9.0)
    assert PO._glavnaya_para([(0.0, 8.0), (1.0, 9.0)], [[(0.0, 8.0)], [(1.0, 9.0)]], 0.4) == (0.0, 8.0)      # равенство — первая, как у max


def _podgon1_staryj(x, y, forma, c0, okno, Tpx, sg_fix, W_fix=None, p_fix=None):
    """прежняя подгонка (словарь параметров на каждый вызов модели) — эталон: быстрая версия обязана дать те же числа."""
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

    def f(xx, *q):
        d = full(q)
        return PO.model(xx, forma, d['c'], d['W'], d['sg'], d['b'], d['A1'], d.get('A2'), d.get('p'))
    q, _ = curve_fit(f, x, y, p0=p0, bounds=(lo, hi), maxfev=6000)
    yh = f(x, *q)
    ss = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - float(((y - yh) ** 2).sum()) / ss if ss > 1e-9 else 0.0
    d = full(q)
    d.update(forma=forma, r2=r2, A=max(d['A1'], d.get('A2') or 0.0) if forma == 'zalivka' else min(d['A1'], d['A2']))
    return d


def test_podgon1_tot_zhe_otvet_chto_prezhnyaya_na_obeih_formah_i_fiksah():
    xs = np.arange(-30, 31, dtype=float)
    rng = np.random.default_rng(3)
    zal = 3.0 + 80.0 * PO._box(xs, 2.0, 12.0, 1.5) + rng.normal(0, 0.5, len(xs))
    kon = 3.0 + 70.0 * PO._box(xs, -4.0, 2.5, 1.2) + 60.0 * PO._box(xs, 8.0, 2.5, 1.2) + rng.normal(0, 0.5, len(xs))
    n = 0
    for y, forma in ((zal, 'zalivka'), (kon, 'kontur'), (zal, 'kontur'), (kon, 'zalivka')):
        for sg, W, p in ((None, None, None), (1.4, None, None), (None, 12.0, None), (1.4, 12.0, 2.5)):
            if forma == 'zalivka' and p is not None:
                continue
            PO._JAC = False
            a0 = PO._podgon1(xs, y, forma, 1.0, 15.0, 12.0, sg, W, p)
            b = _podgon1_staryj(xs, y, forma, 1.0, 15.0, 12.0, sg, W, p)
            assert a0 == b, (forma, sg, W, p)                                     # по умолчанию (без аналитических производных) — ответ побитово прежний
            PO._JAC = True
            try:
                a = PO._podgon1(xs, y, forma, 1.0, 15.0, 12.0, sg, W, p)
            finally:
                PO._JAC = False
            assert a.keys() == b.keys(), (forma, sg, W, p)
            assert abs(a['r2'] - b['r2']) < 2e-3 or a['r2'] > b['r2'], (forma, sg, W, p, a['r2'], b['r2'])     # не хуже прежней (другой оптимизатор — те же минимумы с точностью до допуска)
            if abs(a['r2'] - b['r2']) < 2e-3:
                for k in ('c', 'W', 'sg', 'b', 'A1'):
                    if k in a and a[k] is not None:
                        assert abs(a[k] - b[k]) < 0.05 * max(1.0, abs(b[k])), (forma, sg, W, p, k, a[k], b[k])
            n += 1
    assert n >= 12


def test_proizvodnye_modeli_sovpadayut_s_chislennymi():
    xs = np.arange(-25, 26, dtype=float)
    rng = np.random.default_rng(5)
    chisla = 0
    for forma, q, iW, isg, iA2, ip, Wf, sf, pf in (
        ('zalivka', [1.0, 3.0, 60.0, 11.0, 1.7], 3, 4, None, None, None, None, None),
        ('zalivka', [1.0, 3.0, 60.0, 11.0], 3, None, None, None, None, 1.4, None),
        ('kontur', [1.0, 3.0, 60.0, 50.0, 2.5, 11.0, 1.7], 5, 6, 3, 4, None, None, None),
        ('kontur', [1.0, 3.0, 60.0, 50.0, 11.0], 4, None, 3, None, None, 1.4, 2.5),
        ('kontur', [1.0, 3.0, 60.0, 50.0, 7.0, 6.0, 1.7], 5, 6, 3, 4, None, None, None),      # p > W/2: зажим p = W/2
    ):
        q = np.array(q, float)
        args = (xs, forma, iW, isg, iA2, ip, Wf, sf, pf)
        y0, J = PO._mj(q, *args)
        for j in range(len(q)):
            h = 1e-6 * max(1.0, abs(q[j]))
            qp, qm = q.copy(), q.copy()
            qp[j] += h
            qm[j] -= h
            num = (PO._mj(qp, *args, jac=False)[0] - PO._mj(qm, *args, jac=False)[0]) / (2 * h)
            assert np.allclose(J[:, j], num, atol=1e-5 * max(1.0, np.abs(num).max())), (forma, j)
            chisla += 1
        full = dict(zip(['c', 'b', 'A1'] + (['A2'] if forma == 'kontur' else []), q[:3 + (forma == 'kontur')]))
        assert np.allclose(y0, PO.model(xs, forma, q[0], q[iW] if iW is not None else Wf, q[isg] if isg is not None else sf, q[1], q[2],
                                        q[iA2] if iA2 is not None else None, (q[ip] if ip is not None else pf) if forma == 'kontur' else None))
    assert chisla >= 25 and rng is not None


def test_po_stenam_parallelno_to_zhe_chto_po_ocheredi_i_padaet_na_ochered():
    keys = [3, 1, 2, 7, 5]

    def fn(i):
        return {'i': i, 'kvadrat': i * i, 'massiv': np.arange(i, dtype=float)}
    a = PO._po_stenam(fn, keys, {'polosa_potokov': 3})
    b = PO._po_stenam(fn, keys, {'polosa_potokov': 1})
    c = PO._po_stenam(fn, keys, {})
    assert list(a) == keys == list(b) == list(c)                                   # порядок ключей сохранён
    assert all(a[i]['kvadrat'] == b[i]['kvadrat'] == i * i and np.array_equal(a[i]['massiv'], b[i]['massiv']) for i in keys)
    assert PO._ZADACHA is None

    class Stena:                                                               # `profil` дописывает стене проёмы: проход 2 должен их видеть, как при счёте по очереди
        def __init__(self):
            self.opens = [(0.0, 1.0)]

    def prohod(stl, potokov):
        def fn(i):
            stl[i].opens = list(stl[i].opens) + [(float(i), 2.0)]
            stl[i].vyrezy = [(i, i + 1)]
            return len(stl[i].opens)
        R = {'polosa_potokov': potokov}
        r1 = PO._po_stenam(fn, list(stl), R, lambda i: stl[i])
        r2 = PO._po_stenam(fn, list(stl), R, lambda i: stl[i])
        return r1, r2, {i: (stl[i].opens, stl[i].vyrezy) for i in stl}
    assert prohod({i: Stena() for i in (4, 5, 6)}, 3) == prohod({i: Stena() for i in (4, 5, 6)}, 1)
    assert prohod({i: Stena() for i in (4, 5, 6)}, 1)[1] == {4: 3, 5: 3, 6: 3}

    def nepereslat(i):
        return (lambda: i) if i == 2 else i                                       # лямбда не пересылается между процессами → пул падает → по очереди
    d = PO._po_stenam(nepereslat, [1, 2, 3], {'polosa_potokov': 3})
    assert d[1] == 1 and d[3] == 3 and callable(d[2]) and d[2]() == 2 and PO._ZADACHA is None

    import time as _t
    import os as _os
    pid0 = _os.getpid()

    def visit(i):                                                              # в дочернем процессе встаём навсегда (как ребёнок с занятым замком), в родителе — считаем
        if _os.getpid() != pid0:
            _t.sleep(600)
        return i * 10
    t0 = _t.time()
    h = PO._po_stenam(visit, [1, 2, 3], {'polosa_potokov': 2, 'polosa_potokov_zhdat_s': 1.0})
    assert h == {1: 10, 2: 20, 3: 30} and _t.time() - t0 < 30 and PO._ZADACHA is None      # сторож: зависший пул убит, посчитано по очереди

    def padaet(i):
        raise ValueError('вот')
    try:
        PO._po_stenam(padaet, [1, 2], {'polosa_potokov': 2})
        raise AssertionError('ошибка стены должна выйти наружу (как без пула)')
    except ValueError:
        pass
    assert PO._ZADACHA is None

