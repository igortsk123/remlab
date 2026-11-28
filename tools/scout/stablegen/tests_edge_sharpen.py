"""Тесты выпрямления кромок (T-20261121-175): синтетические формы, без файлов и без ID товаров. Запуск: python3 tools/scout/stablegen/tests_edge_sharpen.py"""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import remlab_tmp  # noqa: E402
remlab_tmp.use("tests_edge_sharpen")
import edge_sharpen as E  # noqa: E402


def grid_box(n=60, ripple=0.0015, seed=1):
    """Коробка 1×0.6×0.8 из сетки n×n на грань, швы совпадают точно (склейка), потом каждая вершина получает шум `ripple` (доля 1) по всем осям — рябь плоскостей и волна кромок."""
    rng = np.random.default_rng(seed)
    dims = np.array([1.0, 0.6, 0.8])
    V, F, base = [], [], 0
    for axis in range(3):
        for sign in (-1, 1):
            a, b = [i for i in range(3) if i != axis]
            u, v = np.meshgrid(np.linspace(0, 1, n), np.linspace(0, 1, n), indexing="ij")
            P = np.zeros((n * n, 3))
            P[:, a] = u.ravel() * dims[a]
            P[:, b] = v.ravel() * dims[b]
            P[:, axis] = dims[axis] if sign > 0 else 0.0
            idx = np.arange(n * n).reshape(n, n)
            t1 = np.stack([idx[:-1, :-1].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel()], 1)
            t2 = np.stack([idx[:-1, :-1].ravel(), idx[1:, 1:].ravel(), idx[:-1, 1:].ravel()], 1)
            Ft = np.concatenate([t1, t2])
            nrm = np.cross(P[Ft[:, 1]] - P[Ft[:, 0]], P[Ft[:, 2]] - P[Ft[:, 0]]).mean(0)
            if nrm[axis] * sign < 0:
                Ft = Ft[:, ::-1]
            V.append(P)
            F.append(Ft + base)
            base += n * n
    V, F = E.weld(np.concatenate(V), np.concatenate(F), 1e-9)
    V = V + rng.normal(0, ripple, V.shape)
    return V, F


def rules(**kw):
    r = E.load_rules()
    r.update(kw)
    return r


class T(unittest.TestCase):
    def test_rules_ok(self):
        self.assertEqual(E.check(), 0)

    def test_box_flattened(self):
        V, F = grid_box()
        R = rules(tol_plane=0.004)
        planes, ctx = E.find_planes(V, F, R)
        self.assertGreaterEqual(len(planes), 6)
        before = E.measure(V, F, planes, R)
        V2, kind, rep = E.sharpen(V, F, planes, R, ctx)
        after = E.measure(V2, F, planes, R)
        self.assertEqual(rep["flipped_after"], 0)
        self.assertLess(after["ripple_std_pct"], before["ripple_std_pct"] / 2)
        self.assertLessEqual(rep["shift_max_pct"], R["max_shift"] * 100 + 1e-9)
        self.assertEqual(len(V2), len(V))                                 # топология та же

    def test_non_flat_refused(self):
        rng = np.random.default_rng(3)
        # сфера: плоских кусков нет
        n = 80
        u, v = np.meshgrid(np.linspace(0, np.pi, n), np.linspace(0, 2 * np.pi, n), indexing="ij")
        P = np.stack([np.sin(u) * np.cos(v), np.sin(u) * np.sin(v), np.cos(u)], -1).reshape(-1, 3) * 0.5
        idx = np.arange(n * n).reshape(n, n)
        F = np.concatenate([np.stack([idx[:-1, :-1].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel()], 1), np.stack([idx[:-1, :-1].ravel(), idx[1:, 1:].ravel(), idx[:-1, 1:].ravel()], 1)])
        V, F = E.weld(P, F, 1e-9)
        V2, kind, planes, ctx, rep = E.analyze(V, F, rules(), role="комод")
        self.assertIsNone(V2)
        self.assertIn("не корпусная", rep["refused"])

    def test_role_gate(self):
        V, F = grid_box(n=40)
        self.assertFalse(E.role_allowed("диван", rules()))
        V2, kind, planes, ctx, rep = E.analyze(V, F, rules(), role="диван")
        self.assertIsNone(V2)
        self.assertTrue(E.role_allowed("Комод", rules()))

    def test_milling_survives(self):
        # ниша 4 мм на фасаде (глубже допуска 0,3 % диагонали ≈ 3 мм при диагонали ~1,4) остаётся: зазор параллельных плоскостей ±
        V, F = grid_box(n=90, ripple=0.0005)
        diag = float(np.linalg.norm(np.ptp(V, axis=0)))
        depth = 0.012                                                       # ≈ 0,9 % диагонали — заведомо глубже допуска
        m = (np.abs(V[:, 2] - 0.8) < 1e-3) & (np.abs(V[:, 0] - 0.5) < 0.12) & (np.abs(V[:, 1] - 0.3) < 0.12)
        V = V.copy()
        V[m, 2] -= depth
        R = rules(tol_plane=0.003)
        planes, ctx = E.find_planes(V, F, R)
        V2, kind, rep = E.sharpen(V, F, planes, R, ctx)
        got = float(np.median(V2[m, 2]))
        self.assertLess(abs((0.8 - got) - depth), depth * 0.1)               # глубина ниши ±10 %


    # ───── режим «задняя панель» (T-20261123-41) ─────
    def _relief_back(self, amp=0.02, ripple=0.0005, n=70):
        """Коробка с рельефом на ЗАДУ (z≈0; камера смотрит с +z): две «рамки» шириной 0,2 выдавлены наружу (в −z) — как продублированные двери."""
        V, F = grid_box(n=n, ripple=ripple)
        back = (V[:, 2] < 0.05) & (V[:, 0] > 0.05) & (V[:, 0] < 0.95) & (V[:, 1] > 0.05) & (V[:, 1] < 0.55)
        stripe = back & (((V[:, 0] > 0.15) & (V[:, 0] < 0.35)) | ((V[:, 0] > 0.6) & (V[:, 0] < 0.8)))
        V = V.copy()
        V[stripe, 2] -= amp
        return V, F, back

    def test_back_relief_meter(self):
        """Мерка «рельеф зада» (T-20261123-43/5; tools/scout/back_relief.py)."""
        import back_relief as BR
        V, F, back = self._relief_back(amp=0.02, n=70)
        cam = np.array([0.0, 0.0, 1.0])
        rl = rules()["back_panel"]["relief"]
        b = BR.back_relief(V, F, cam, rules())
        self.assertTrue(b["ok"], b)
        self.assertFalse(b["passed"])                                                # рельеф есть: σ выше порога
        Vp, Fp = grid_box(n=70, ripple=0.00005)                                      # ровный зад — сторож не срабатывает
        flat = BR.back_relief(Vp, Fp, cam, rules())
        self.assertTrue(flat["passed"], flat)
        Vq, Fq = grid_box(n=70, ripple=0.003)                                        # мелкая рябь при малом σ: σ и доля площади в пороге, а круто наклонённых граней много — сторож срабатывает
        rip = BR.back_relief(Vq, Fq, cam, rules())
        self.assertLessEqual(rip["sigma_pct"], rl["sigma_max_pct"], rip)
        self.assertGreater(rip["steep_pct"], rl["steep_share_max_pct"], rip)
        self.assertFalse(rip["passed"], rip)


    def test_deterministic(self):
        V, F = grid_box(n=40)
        a = E.sharpen(V, F, E.find_planes(V, F, rules())[0], rules())[0]
        b = E.sharpen(V, F, E.find_planes(V, F, rules())[0], rules())[0]
        self.assertTrue(np.array_equal(a, b))


class FrontByRelief(unittest.TestCase):
    """Сторона фасада по форме (T-20261125-80; tools/scout/front_by_relief.py — один источник; голос по форме у pose_rank)."""

    @staticmethod
    def _two_sided(stripes_back, rough_front, rough_back, rough=0.002, amp=0.02, n=70):
        """Коробка 1×0.6×0.8 (грань z≈0 — «зад» при камере +z, z≈0.8 — «лицо»). `stripes_back` полос глубиной amp на заду; `rough_*` — мелкая шершавость грани
        (круто наклонённые грани — признак детального фасада: двери, ящики, ручки; у ровной плиты их нет)."""
        V, F = grid_box(n=n, ripple=0.0003)
        V = V.copy()
        rng = np.random.default_rng(3)
        inner = (V[:, 0] > 0.05) & (V[:, 0] < 0.95) & (V[:, 1] > 0.05) & (V[:, 1] < 0.55)
        bk, fr = (V[:, 2] < 0.05) & inner, (V[:, 2] > 0.75) & inner
        for k in range(stripes_back):
            lo = 0.06 + 0.15 * k
            V[bk & (V[:, 0] > lo) & (V[:, 0] < lo + 0.07), 2] -= amp
        if rough_back:
            V[bk, 2] += rng.normal(0, rough, int(bk.sum()))
        if rough_front:
            V[fr, 2] += rng.normal(0, rough, int(fr.sum()))
        return V, F

    def test_no_enabled_switch(self):
        self.assertNotIn("enabled", E.load_rules()["back_panel"]["front_by_relief"])           # T-175/В-чистка: выключателя нет; числа читает pose_rank

    def test_verdicts(self):
        import front_by_relief as FB
        R = E.load_rules()
        Vb, Fb = self._two_sided(6, False, True)                                              # детальный фасад только на z≈0
        v = FB.front_by_relief(Vb, Fb, np.array([0.0, 0.0, 1.0]), R)
        self.assertEqual(v["verdict"], "opposite", v)                                            # камера +z: фасад позади камеры → az перевёрнут
        v = FB.front_by_relief(Vb, Fb, np.array([0.0, 0.0, -1.0]), R)
        self.assertEqual(v["verdict"], "camera", v)                                              # камера −z: фасад на стороне камеры
        Vf, Ff = self._two_sided(6, True, True)                                               # одинаково детально с обеих сторон (дубль) — не различить
        self.assertEqual(FB.front_by_relief(Vf, Ff, np.array([0.0, 0.0, 1.0]), R)["verdict"], "ambiguous")
        Vp, Fp = self._two_sided(0, False, False)                                             # обе гладкие
        v = FB.front_by_relief(Vp, Fp, np.array([0.0, 0.0, 1.0]), R)
        self.assertEqual(v["verdict"], "ambiguous", v)
        self.assertIn("гладкие", v["reason"])

if __name__ == "__main__":
    unittest.main()
