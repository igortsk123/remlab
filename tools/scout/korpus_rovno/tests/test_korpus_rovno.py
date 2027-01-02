"""Z2374 (c4): тесты korpus_rovno.py на выдуманных данных (numpy/cv2/scipy; ни GLB, ни пака, ни сети). Запуск на cpu1 из папки kod (там a13_labde.py и svetlota_shag.py):
python3 -B -m unittest test_korpus_rovno. Переменная KORPUS_DIR — где лежит korpus_rovno.py (по умолчанию рядом с тестом)."""
import os
import re
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.environ.get('KORPUS_DIR') or HERE)
import korpus_rovno as K  # noqa: E402
from cvet import de00  # noqa: E402
import cvet as S  # noqa: E402  (lab_to_lin, lin_to_srgb255, lin_to_lab, srgb255_to_lab)



class T(unittest.TestCase):
    def test_vzv_mediana_vesa_reshayut(self):
        m = K.vzv_mediana([[10, 0, 0], [20, 0, 0], [90, 0, 0]], [1, 1, 100])
        self.assertEqual(m[0], 90)

    def test_vzv_mediana_ravnye_vesa(self):
        m = K.vzv_mediana([[10, 0, 0], [20, 0, 0], [90, 0, 0]], [1, 1, 1])
        self.assertEqual(m[0], 20)

    def test_cel_gruppy_po_pikselyam(self):
        c = K.cel_gruppy([[50, 20, 20], [30, 10, 10]], [10, 1000])
        self.assertEqual(c[0], 30)

    def _pix(self, n=2000, sd=0.3, seed=1):
        r = np.random.RandomState(seed)
        return np.array([60, 20, 20]) + r.randn(n, 3) * sd

    def test_chast_godna(self):
        self.assertIsNone(K.proverka_chasti(self._pix(), 1.0, de00))

    def test_chast_nepolnaya_maska(self):
        s = K.proverka_chasti(self._pix(), 0.5, de00)
        self.assertIn('неполная', s)

    def test_chast_granica_svoi(self):
        self.assertIsNone(K.proverka_chasti(self._pix(), K.SVOI_MIN, de00))
        self.assertIsNotNone(K.proverka_chasti(self._pix(), K.SVOI_MIN - 0.01, de00))

    def test_chast_mala(self):
        self.assertEqual(K.proverka_chasti(self._pix(n=K.MIN_TEKS - 1), 1.0, de00), 'мало текселей')
        self.assertIsNone(K.proverka_chasti(self._pix(n=K.MIN_TEKS), 1.0, de00))

    def test_chast_ne_odnotonnaya(self):
        p = self._pix(n=2000)
        p[:800, 0] += 40       # 40 % текселей светлее на 40 L — другой цвет
        self.assertIn('не однотонная', K.proverka_chasti(p, 1.0, de00))

    def test_chast_odnoton_granica_dolya(self):
        p = self._pix(n=2000)
        k = int(2000 * (1 - K.ODNOTON_DOLYA)) - 5
        p[:k, 0] += 60
        self.assertIsNone(K.proverka_chasti(p, 1.0, de00))
        p2 = self._pix(n=2000)
        p2[:int(2000 * (1 - K.ODNOTON_DOLYA)) + 40, 0] += 60
        self.assertIsNotNone(K.proverka_chasti(p2, 1.0, de00))

    def test_chast_odnoton_rovno_na_granice(self):
        p = self._pix(n=2000)
        p[:300, 0] += 60           # ровно 15 % вне допуска → доля 0,85 = порог: проходит
        self.assertIsNone(K.proverka_chasti(p, 1.0, de00))

    def test_cel_gruppy_tyazhelyj_vtoroj(self):
        c = K.cel_gruppy([[50, 20, 20], [30, 10, 10]], [1000, 10])
        self.assertEqual(c[0], 50)

    def test_maska_zapisi_svoi_ne_poverh_zanyatogo(self):
        excl = np.zeros((30, 30), bool)
        excl[10:20, 10:20] = True
        zan = np.zeros((30, 30), bool)
        zan[10:12, 10:20] = True
        mw = K.maska_zapisi(excl, excl.copy(), excl.astype(np.int16), zan)
        self.assertFalse(mw[10, 15])
        self.assertTrue(mw[15, 15])

    def test_granica_dve_gruppy_beryot_samuyu_dlinnuyu(self):
        do = self._gr()
        po = do.copy()
        po[:, 80:] = np.clip(po[:, 80:].astype(int) + 40, 0, 255)
        po[10:16, 20:26] = np.clip(po[10:16, 20:26].astype(int) + 60, 0, 255)
        dl, vs = K.granica_pyatna(do, po, de00)
        self.assertGreaterEqual(dl, 100)
        self.assertGreater(vs, dl)

    def test_granica_gorizontalnyj_shov(self):
        do = self._gr()
        po = do.copy()
        po[60:, :] = np.clip(po[60:, :].astype(int) + 40, 0, 255)
        dl, vs = K.granica_pyatna(do, po, de00)
        self.assertGreaterEqual(dl, 100)

    def test_celi_nejtralnaya(self):
        r, de = K.proverka_celi([60, 20, 20], [60, 1, 1], de00)
        self.assertIn('нейтральный', r)

    def test_celi_drugoj_material(self):
        r, de = K.proverka_celi([30, 20, 20], [85, 30, 30], de00)
        self.assertIn('другой материал', r)

    def test_celi_v_norme(self):
        r, de = K.proverka_celi([60, 20, 20], [60.5, 20.3, 20], de00)
        self.assertEqual(r, 'v_norme')

    def test_celi_ok(self):
        r, de = K.proverka_celi([55, 20, 20], [60, 24, 22], de00)
        self.assertEqual(r, 'ok')
        self.assertGreater(de, K.DE_MIN)

    def test_ploskij_teksel_krug(self):
        cel = np.array([55.0, 22.0, 18.0])
        for fac in ([1, 1, 1], [0.9, 0.85, 0.8]):
            rgb, klip = K.ploskij_teksel(cel, fac, S.lab_to_lin, S.lin_to_srgb255)
            self.assertFalse(klip)
            c = rgb[None, :].astype(float) / 255.0
            lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
            lab = S.lin_to_lab(lin * np.asarray(fac, float)[None, :])
            self.assertLess(float(de00(lab, cel[None, :])[0]), 1.5)

    def test_ploskij_teksel_mnozhitel_delitsya(self):
        cel = np.array([55.0, 22.0, 18.0])
        a, _ = K.ploskij_teksel(cel, [1, 1, 1], S.lab_to_lin, S.lin_to_srgb255)
        b, _ = K.ploskij_teksel(cel, [0.5, 0.5, 0.5], S.lab_to_lin, S.lin_to_srgb255)
        self.assertTrue((b.astype(int) > a.astype(int)).all())      # множитель темнит → текстура светлее

    def test_ploskij_teksel_klip(self):
        cel = np.array([90.0, 5.0, 5.0])
        rgb, klip = K.ploskij_teksel(cel, [0.4, 0.4, 0.4], S.lab_to_lin, S.lin_to_srgb255)
        self.assertTrue(klip)

    def test_zalit_tolko_maska(self):
        a = np.random.RandomState(0).randint(0, 255, (20, 20, 3)).astype(np.uint8)
        m = np.zeros((20, 20), bool)
        m[5:10, 5:10] = True
        b = K.zalit(a, m, [1, 2, 3])
        self.assertTrue((b[m] == [1, 2, 3]).all())
        self.assertTrue((b[~m] == a[~m]).all())
        self.assertFalse(np.shares_memory(a, b))

    def test_maska_zapisi_kraj_chuzhoe_zanyatoe(self):
        h = w = 40
        excl = np.zeros((h, w), bool)
        excl[10:20, 10:20] = True
        masks_i = excl.copy()
        cover = excl.astype(np.int16)
        chuzh = np.zeros((h, w), bool)
        chuzh[10:20, 21:24] = True            # чужая деталь рядом, через 1 пиксель
        cover = cover + chuzh.astype(np.int16)
        zan = np.zeros((h, w), bool)
        zan[8:10, 10:20] = True               # уже занято другой залитой
        mw = K.maska_zapisi(excl, masks_i, cover, zan)
        self.assertTrue(mw[10:20, 10:20].all())                 # свои
        self.assertTrue(mw[15, 20])                            # пустое поле рядом
        self.assertFalse(mw[15, 21])                           # чужое
        self.assertFalse(mw[15, 22])
        self.assertFalse(mw[8, 15])                            # занятое
        self.assertTrue(mw[9, 15] == False)                    # noqa: E712  занятое
        self.assertFalse(mw[15, 10 - K.KRAJ_PX - 1])           # дальше KRAJ_PX — нет
        self.assertTrue(mw[15, 10 - K.KRAJ_PX])

    def _gr(self, h=120, w=160):
        y = np.linspace(100, 140, h)[:, None, None] * np.ones((1, w, 3))
        return np.clip(y, 0, 255).astype(np.uint8)

    def test_granica_novyj_shov(self):
        do = self._gr()
        po = do.copy()
        po[:, 80:] = np.clip(po[:, 80:].astype(int) + 40, 0, 255)      # ступенька по всей высоте — новая граница
        dl, vs = K.granica_pyatna(do, po, de00)
        self.assertGreaterEqual(dl, 100)

    def test_granica_shov_byl_do(self):
        do = self._gr()
        do[:, 80:] = np.clip(do[:, 80:].astype(int) + 40, 0, 255)     # шов уже был
        po = do.copy()
        po[:, 80:] = np.clip(po[:, 80:].astype(int) + 3, 0, 255)
        dl, vs = K.granica_pyatna(do, po, de00)
        self.assertEqual(dl, 0)

    def test_granica_nichego(self):
        a = self._gr()
        self.assertEqual(K.granica_pyatna(a, a.copy(), de00), (0, 0))

    def test_granica_gladkij_sdvig_ne_shov(self):
        do = self._gr()
        po = np.clip(do.astype(int) + 8, 0, 255).astype(np.uint8)     # вся деталь светлее на одну величину — шва нет
        dl, vs = K.granica_pyatna(do, po, de00)
        self.assertEqual(dl, 0)

    def test_granica_korotkaya(self):
        do = self._gr()
        po = do.copy()
        po[40:46, 80:86] = np.clip(po[40:46, 80:86].astype(int) + 60, 0, 255)
        dl, vs = K.granica_pyatna(do, po, de00)
        self.assertGreater(dl, 0)
        self.assertLess(dl, K.GRANICA_DLINA)

    def test_granica_ignor(self):
        do = self._gr()
        po = do.copy()
        po[:, 80:] = np.clip(po[:, 80:].astype(int) + 40, 0, 255)
        ign = np.zeros(do.shape[:2], bool)
        ign[:, 70:90] = True
        self.assertEqual(K.granica_pyatna(do, po, de00, ignor=ign), (0, 0))

    def test_razbros(self):
        a = np.full((30, 30, 3), (120, 80, 60), np.uint8)
        m = np.ones((30, 30), bool)
        lab = lambda x: S.srgb255_to_lab(x.astype(float))      # noqa: E731
        self.assertAlmostEqual(K.razbros_p90(a, m, de00, lab), 0.0, places=3)
        a[:6] = (150, 80, 60)       # 20 % отличаются — «хвост» ловит p90, а p10 бы промолчал
        self.assertGreater(K.razbros_p90(a, m, de00, lab), 3.0)
        self.assertIsNone(K.razbros_p90(a, np.zeros((30, 30), bool), de00, lab))

    def test_smezhnyj_ostatok(self):
        h = w = 60
        own = np.zeros((h, w), bool)
        own[20:40, 20:40] = True
        ost = np.zeros((h, w), bool)
        ost[20:40, 40:50] = True               # нетронутая поверхность вплотную справа
        lab_same = lambda m: np.tile([60.0, 20.0, 20.0], (int(m.sum()), 1))      # noqa: E731
        lab_diff = lambda m: np.tile([30.0, 40.0, -20.0], (int(m.sum()), 1))     # noqa: E731
        med = [60, 20, 20]
        s = K.smezhnyj_ostatok(own, ost, lab_same, med, de00)
        self.assertGreater(s, 0.0)
        self.assertLess(s, 1.0)
        self.assertEqual(K.smezhnyj_ostatok(own, ost, lab_diff, med, de00), 0.0)             # другого цвета — не продолжение
        self.assertEqual(K.smezhnyj_ostatok(own, np.zeros((h, w), bool), lab_same, med, de00), 0.0)
        ost2 = np.zeros((h, w), bool)
        ost2[20:40, 44:50] = True               # дальше кольца — не касается
        self.assertEqual(K.smezhnyj_ostatok(own, ost2, lab_same, med, de00), 0.0)

    def test_gruppy(self):
        g = K.gruppy([{'rol': 'a', 'vid': 'x'}, {'rol': 'a', 'vid': 'y'}, {'rol': 'a', 'vid': 'x'}])
        self.assertEqual(g[('a', 'x')], [0, 2])
        self.assertEqual(g[('a', 'y')], [1])

    def test_net_id_tovarov_v_kode(self):
        src = open(os.path.join(os.environ.get('KORPUS_DIR') or HERE, 'korpus_rovno.py'), encoding='utf-8').read()
        src_bez_shapki = src.split('"""', 2)[2]
        self.assertIsNone(re.search(r'(?<![-\w/])n\d{2}(?![-\w/])', src_bez_shapki))
        shapka = src.split('"""', 2)[1]
        self.assertIsNone(re.search(r'(?<![-\w/])n(?:18|31|45|50|67)(?![-\w/])', shapka))

    def test_poroga_zadany_i_neizmenny(self):
        self.assertEqual((K.SVOI_MIN, K.MIN_TEKS, K.ODNOTON_R, K.ODNOTON_DOLYA), (0.90, 300, 12.0, 0.85))
        self.assertEqual((K.GRANICA_DE, K.GRANICA_DLINA, K.RAZBROS_P90_MAX, K.GRUPPA_MIN_TEKS), (3.0, 30, 3.0, 1000))
        self.assertEqual((K.DE_MIN, K.DE_MAX, K.NEITRAL_C, K.KLIP_MAX, K.KRAJ_PX), (2.0, 25.0, 6.0, 0.01, 2))


class TZ2551(unittest.TestCase):
    """Z2551 (p9): мелкие детали другого цвета остаются; продолжение детали в неотнесённой поверхности красится вместе с ней."""

    def _atlas(self, plug_px=5):
        own = np.zeros((60, 60), bool)
        own[5:55, 5:55] = True
        lab = np.tile(np.array([[70.0, 5.0, 40.0]]), (int(own.sum()), 1))     # золотистая деталь
        idx = np.flatnonzero(own.ravel())
        pos = (20 * 60 + 20)                                                   # заглушка plug_px×plug_px в (20,20)
        sel = [k for k, f in enumerate(idx) if (f // 60 - 20) in range(plug_px) and (f % 60 - 20) in range(plug_px)]
        for k in sel:
            lab[k] = [10.0, 0.0, 0.0]                                          # тёмная заглушка
        return own, lab, sel

    def test_zaglushka_sohranyaetsya(self):
        own, lab, sel = self._atlas(5)
        m = K.vybros_maska(own, lab, np.array([70.0, 5.0, 40.0]), de00)
        self.assertGreaterEqual(int(m.sum()), 25)                              # не меньше самой заглушки 5×5
        self.assertLessEqual(int(m.sum()), 81)                                 # не больше 9×9 (заглушка + 2 пикселя вокруг)
        self.assertTrue(m[22, 22])                                             # сама заглушка
        self.assertTrue(m[19, 19])                                             # край вокруг
        self.assertFalse(m[40, 40])                                            # ровная часть детали красится

    def test_bez_vybrosov_maska_pusta(self):
        own, lab, _sel = self._atlas(5)
        lab[:] = [70.0, 5.0, 40.0]
        self.assertFalse(K.vybros_maska(own, lab, np.array([70.0, 5.0, 40.0]), de00).any())

    def test_bolshaya_oblast_drugogo_cveta_krasitsya(self):
        own = np.zeros((300, 300), bool)
        own[:] = True
        lab = np.tile(np.array([[70.0, 5.0, 40.0]]), (own.sum(), 1))
        lab[:150 * 300] = [30.0, 0.0, 0.0]                                        # половина детали темнее: 45000 текселей > VYBROS_MAX_TEKS
        m = K.vybros_maska(own, lab, np.array([70.0, 5.0, 40.0]), de00)
        self.assertFalse(m.any())

    def test_vybros_pustaya_detal(self):
        own = np.zeros((10, 10), bool)
        self.assertFalse(K.vybros_maska(own, np.zeros((0, 3)), np.array([1.0, 0, 0]), de00).any())

    def _prod(self, ost_lab, ost_mask, own):
        def lab_ostatka(m):
            return np.tile(np.array([ost_lab]), (int(m.sum()), 1))
        return K.prodolzhenie_ostatka(own, ost_mask, lab_ostatka, np.array([70.0, 5.0, 40.0]), de00)

    def test_prodolzhenie_togo_zhe_cveta_beretsya(self):
        own = np.zeros((60, 60), bool)
        own[5:30, 5:55] = True
        ost = np.zeros((60, 60), bool)
        ost[30:55, 5:55] = True                                                # лежит вплотную под деталью
        m = self._prod([70.0, 5.0, 40.0], ost, own)
        self.assertTrue(m[40, 20])
        self.assertTrue(m[30, 5])
        self.assertFalse(m[10, 10])                                            # сама деталь в маску не входит
        self.assertEqual(int(m.sum()), int(ost.sum()))

    def test_prodolzhenie_drugogo_cveta_ne_beretsya(self):
        own = np.zeros((60, 60), bool)
        own[5:30, 5:55] = True
        ost = np.zeros((60, 60), bool)
        ost[30:55, 5:55] = True
        self.assertFalse(self._prod([20.0, 0.0, 0.0], ost, own).any())

    def test_ostatok_ne_kasaetsya_detali_ne_beretsya(self):
        own = np.zeros((80, 80), bool)
        own[5:20, 5:20] = True
        ost = np.zeros((80, 80), bool)
        ost[50:70, 50:70] = True                                               # далеко, того же цвета, но не рядом
        self.assertFalse(self._prod([70.0, 5.0, 40.0], ost, own).any())

    def test_dalnij_kusok_togo_zhe_cveta_ne_beretsya(self):
        own = np.zeros((90, 90), bool)
        own[5:30, 5:55] = True
        ost = np.zeros((90, 90), bool)
        ost[30:50, 5:55] = True                                                # прилегает — берётся
        ost[70:85, 60:85] = True                                               # далеко, не связан — остаётся
        m = self._prod([70.0, 5.0, 40.0], ost, own)
        self.assertTrue(m[40, 20])
        self.assertFalse(m[75, 70])
        self.assertEqual(int(m.sum()), 20 * 50)

    def test_ostatok_pustoj(self):
        own = np.zeros((20, 20), bool)
        own[5:10, 5:10] = True
        self.assertFalse(self._prod([70.0, 5.0, 40.0], np.zeros((20, 20), bool), own).any())

    def test_poroga_z2551(self):
        self.assertEqual((K.VYBROS_DE, K.VYBROS_MAX_TEKS, K.VYBROS_KRAJ), (15.0, 30000, 2))


class TPrichinaOshibki(unittest.TestCase):
    def test_net_tekstury_cveta_ponyatno(self):
        p = K.prichina_oshibki(KeyError('baseColorTexture'))
        self.assertIn('нет текстуры цвета', p)
        self.assertNotIn('KeyError', p)

    def test_drugaya_oshibka_ostayotsya_oshibkoj_s_tipom(self):
        p = K.prichina_oshibki(ValueError('x' * 500))
        self.assertTrue(p.startswith('ошибка: ValueError('))
        self.assertLessEqual(len(p), len('ошибка: ') + 200)
        self.assertNotIn('нет текстуры цвета', K.prichina_oshibki(KeyError('normalTexture')))


if __name__ == '__main__':
    unittest.main()
