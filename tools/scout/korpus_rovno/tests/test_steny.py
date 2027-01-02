"""Z2640 (p20): тесты steny.py — стенки по геометрии и острова крышки. Запуск: python -m unittest test_steny (из папки kod, cpu1)."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import steny as ST  # noqa: E402


def kvadrat(p0, p1, p2, p3):
    """два треугольника квадрата p0-p1-p2-p3 (против часовой, если смотреть со стороны нормали)."""
    return [[p0, p1, p2], [p0, p2, p3]]


def korobka():
    """единичный ящик 0..1: 12 граней, нормали наружу. Порядок: верх(2), низ(2), -z(2), +z(2), -x(2), +x(2)."""
    A = (0, 0, 0); B = (1, 0, 0); C = (1, 1, 0); D = (0, 1, 0)
    E = (0, 0, 1); F = (1, 0, 1); G = (1, 1, 1); H = (0, 1, 1)
    f = []
    f += kvadrat(D, H, G, C)   # верх y=1, нормаль +y
    f += kvadrat(A, B, F, E)   # низ y=0, нормаль -y
    f += kvadrat(A, D, C, B)   # z=0, нормаль -z
    f += kvadrat(E, F, G, H)   # z=1, нормаль +z
    f += kvadrat(A, E, H, D)   # x=0, нормаль -x
    f += kvadrat(B, C, G, F)   # x=1, нормаль +x
    return np.array(f, float)


class TestSteny(unittest.TestCase):
    def test_korobka_po_storonam(self):
        t = korobka()
        s = ST.steny(t, np.arange(12))
        self.assertEqual(sorted(s['verh']), [0, 1])
        self.assertEqual(sorted(s['niz']), [2, 3])
        self.assertEqual(sorted(s['-z']), [4, 5])
        self.assertEqual(sorted(s['+z']), [6, 7])
        self.assertEqual(sorted(s['-x']), [8, 9])
        self.assertEqual(sorted(s['+x']), [10, 11])

    def test_toolko_perechislennye_grani(self):
        t = korobka()
        s = ST.steny(t, np.array([0, 4, 9]))
        self.assertEqual(list(s['verh']), [0])
        self.assertEqual(list(s['-z']), [4])
        self.assertEqual(list(s['-x']), [9])
        self.assertEqual(len(s['+z']), 0)

    def test_naklonnaya_gran_ne_stenka(self):
        t = korobka()
        # малая грань у самого края z (центр в 1,6 % габарита), нормаль смотрит в -z, но наклонена: cos = 0,90 < 0,95
        naklon = np.array([[[0, 0, 0], [0.1, 0.1, 0.048], [0.1, 0, 0]]], float)
        tt = np.concatenate([t, naklon])
        s = ST.steny(tt, np.array([12]))
        for k, v in s.items():
            self.assertEqual(len(v), 0, k)

    def test_gran_v_seredine_ne_stenka(self):
        t = korobka()
        # вертикальная перегородка в плоскости z=0,5: нормаль вдоль z, но центр в 50 % габарита — не у края (порог 6 %)
        peregorodka = np.array(kvadrat((0, 0, .5), (1, 0, .5), (1, 1, .5), (0, 1, .5)), float)
        tt = np.concatenate([t, peregorodka])
        s = ST.steny(tt, np.array([12, 13]))
        for k, v in s.items():
            self.assertEqual(len(v), 0, k)

    def test_gran_blizko_k_krayu_stenka(self):
        t = korobka()
        # перегородка в 3 % от края (порог 6 %) — это стенка
        bliz = np.array(kvadrat((0, 0, .03), (0, 1, .03), (1, 1, .03), (1, 0, .03)), float)
        tt = np.concatenate([t, bliz])
        s = ST.steny(tt, np.array([12, 13]))
        self.assertEqual(len(s['-z']) + len(s['+z']), 2)

    def test_vyrozhdennaya_gran(self):
        t = np.concatenate([korobka(), np.array([[[0, 0, 0], [1, 1, 1], [2, 2, 2]]], float)])
        s = ST.steny(t, np.array([12]))
        for k, v in s.items():
            self.assertEqual(len(v), 0, k)


def uv_kvadrata(x0, y0, dx=0.1, dy=0.1):
    a, b, c, d = (x0, y0), (x0 + dx, y0), (x0 + dx, y0 + dy), (x0, y0 + dy)
    return [[a, b, c], [a, c, d]]


class TestOstrova(unittest.TestCase):
    def test_dva_ostrova(self):
        uvf = np.array(uv_kvadrata(0.0, 0.0) + uv_kvadrata(0.5, 0.5), float)
        o = ST.ostrova(uvf)
        self.assertEqual(o[0], o[1])
        self.assertEqual(o[2], o[3])
        self.assertNotEqual(o[0], o[2])

    def test_obshchaya_vershina_svyazyvaet(self):
        # два квадрата касаются ребром x=0,1 — один остров
        uvf = np.array(uv_kvadrata(0.0, 0.0) + uv_kvadrata(0.1, 0.0), float)
        o = ST.ostrova(uvf)
        self.assertEqual(len(set(o.tolist())), 1)

    def test_zazor_razdelyaet(self):
        uvf = np.array(uv_kvadrata(0.0, 0.0) + uv_kvadrata(0.1005, 0.0), float)
        o = ST.ostrova(uvf)
        self.assertEqual(len(set(o.tolist())), 2)


class TestKryshka(unittest.TestCase):
    def ostrov(self, x0, bolshie):
        """квадрат из 2 треугольников + ещё 2 грани рядом: площади задаются размером"""
        return uv_kvadrata(x0, 0.0, 0.1, 0.1)

    def test_ostrov_na_bolshuyu_dolyu_vverh_vhodit_ves(self):
        # остров из 4 граней (2 больших квадрата + 2 малых рядом, общая вершина); вверх — большие (площадь 0,01 из 0,0125)
        bolshoy = uv_kvadrata(0.0, 0.0, 0.1, 0.1)
        malyy = uv_kvadrata(0.1, 0.0, 0.05, 0.05)
        uvf = np.array(bolshoy + malyy, float)
        kr = ST.ostrova_kryshki(uvf, np.array([0, 1]))
        self.assertEqual(sorted(kr.tolist()), [0, 1, 2, 3])

    def test_ostrov_s_maloy_dolei_vverh_ne_vhodit(self):
        bolshoy = uv_kvadrata(0.0, 0.0, 0.1, 0.1)
        malyy = uv_kvadrata(0.1, 0.0, 0.05, 0.05)
        uvf = np.array(bolshoy + malyy, float)
        kr = ST.ostrova_kryshki(uvf, np.array([2, 3]))   # вверх только малые (0,0025 из 0,0125 = 20 %)
        self.assertEqual(len(kr), 0)

    def test_chuzhoy_ostrov_ne_trogaem(self):
        a = uv_kvadrata(0.0, 0.0, 0.1, 0.1)
        b = uv_kvadrata(0.5, 0.5, 0.1, 0.1)
        uvf = np.array(a + b, float)
        kr = ST.ostrova_kryshki(uvf, np.array([0, 1]))
        self.assertEqual(sorted(kr.tolist()), [0, 1])

    def test_dolya_po_ploshchadi_a_ne_po_chislu_granej(self):
        # 3 малые грани вверх (число 3 из 4 = 75 %), но площадь 3 * 0,00125 из 0,00125 * 3 + 0,02 → меньше 50 %
        mal = [[(0.0, 0.0), (0.05, 0.0), (0.05, 0.05)],
               [(0.05, 0.0), (0.1, 0.0), (0.1, 0.05)],
               [(0.1, 0.0), (0.15, 0.0), (0.15, 0.05)],
               [(0.0, 0.0), (0.0, -0.2), (0.2, -0.2)]]
        uvf = np.array(mal, float)
        kr = ST.ostrova_kryshki(uvf, np.array([0, 1, 2]))
        self.assertEqual(len(kr), 0)

    def test_pustoy_verh(self):
        uvf = np.array(uv_kvadrata(0.0, 0.0), float)
        self.assertEqual(len(ST.ostrova_kryshki(uvf, np.array([], int))), 0)

    def test_pustye_grani(self):
        self.assertEqual(len(ST.ostrova_kryshki(np.zeros((0, 3, 2)), np.array([0]))), 0)


if __name__ == '__main__':
    unittest.main()
