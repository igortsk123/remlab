"""Z3866 (p20): тесты zashchita.py — три правила Астры №7 §1 «p20» на выдуманных массивах (numpy/scipy/cv2; ни GLB, ни пака, ни сети).
Запуск: python -m pytest tools/scout/korpus_rovno/tests -q -p no:cacheprovider · номеров товаров нет, только роли, классы, маски, числа."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import korpus_rovno as K  # noqa: E402
import zashchita as Z  # noqa: E402
from cvet import de00, srgb255_to_lab  # noqa: E402


def seryj(h, w, v=120):
    return np.full((h, w, 3), v, np.uint8)


class Furnitura(unittest.TestCase):
    def test_roli_i_klassy(self):
        self.assertTrue(Z.zashchishchena('furnitura', 'korpusnaya'))      # роль важнее класса
        self.assertTrue(Z.zashchishchena('karkas', 'metall'))             # класс metall — защита, какая бы ни была роль
        self.assertTrue(Z.zashchishchena('furnitura', None))
        self.assertFalse(Z.zashchishchena('karkas', 'korpusnaya'))
        self.assertFalse(Z.zashchishchena('list_tonkij', 'derevo'))
        self.assertFalse(Z.zashchishchena(None, None))

    def test_malaya_i_bolshaya_zashchishcheny_odinakovo(self):
        forma = (300, 300)
        m_mal = np.zeros(forma, bool)
        m_mal[100:103, 100:103] = True                       # 9 текселей
        m_bol = np.zeros(forma, bool)
        m_bol[:, :220] = True                                # 66 000 > VYBROS_MAX_TEKS: «ΔE>15 до 30 000» такую бы не взяла
        self.assertGreater(int(m_bol.sum()), K.VYBROS_MAX_TEKS)
        for m in (m_mal, m_bol):
            z = Z.maska_zashchity([m], ['furnitura'], ['korpusnaya'], forma)
            self.assertTrue(z[m].all())

    def test_kajma_i_chuzhoe(self):
        forma = (60, 60)
        f = np.zeros(forma, bool)
        f[30, 30] = True
        d = np.zeros(forma, bool)
        d[5:10, 5:10] = True
        z = Z.maska_zashchity([f, d], ['furnitura', 'karkas'], ['korpusnaya', 'korpusnaya'], forma)
        self.assertTrue(z[28:33, 28:33].all())                # кайма 2 px со всех сторон
        self.assertFalse(z[27, 30])
        self.assertFalse(z[30, 33])
        self.assertFalse(z[5:10, 5:10].any())                 # обычная деталь не защищается

    def test_krishka_vhodit_celikom(self):
        forma = (40, 40)
        krm = np.zeros(forma, bool)
        krm[10:20, 10:30] = True
        z = Z.maska_zashchity([], [], [], forma, krm=krm)
        self.assertTrue(np.array_equal(z, krm))

    def test_izmeneno_tekselov(self):
        do = seryj(20, 20)
        posle = do.copy()
        maska = np.zeros((20, 20), bool)
        maska[5:10, 5:10] = True
        self.assertEqual(Z.izmeneno_tekselov(do, posle, maska), 0)
        posle[0, 0] = (130, 120, 120)                         # вне маски — не считается
        self.assertEqual(Z.izmeneno_tekselov(do, posle, maska), 0)
        posle[6, 6, 2] = 121                                  # один канал на единицу внутри маски — считается
        self.assertEqual(Z.izmeneno_tekselov(do, posle, maska), 1)
        posle[7, 7] = 0
        self.assertEqual(Z.izmeneno_tekselov(do, posle, maska), 2)
        self.assertEqual(Z.izmeneno_tekselov(do, posle, None), 0)
        self.assertEqual(Z.izmeneno_tekselov(do, posle, np.zeros((20, 20), bool)), 0)

    def test_maska_zapisi_ne_pishet_v_zashchitu(self):
        forma = (40, 40)
        excl = np.zeros(forma, bool)
        excl[10:20, 10:20] = True
        cover = excl.astype(np.int16)
        zash = np.zeros(forma, bool)
        zash[18:24, 10:20] = True                              # фурнитура врезана в кайму и в свои текселя
        bez = K.maska_zapisi(excl, excl, cover, np.zeros(forma, bool))
        s = K.maska_zapisi(excl, excl, cover, np.zeros(forma, bool), zash)
        self.assertTrue((bez & zash).any())
        self.assertFalse((s & zash).any())
        self.assertTrue(np.array_equal(s, bez & ~zash))


class Shov(unittest.TestCase):
    def _poloska(self, h, v=160):
        do = seryj(h, 40)
        posle = do.copy()
        posle[:, :20] = v
        kusok = np.zeros((h, 40), bool)
        kusok[:, :20] = True
        return do, posle, kusok

    def test_granica_30_eto_shov_29_net(self):
        for h, ozhid in ((30, True), (29, False), (31, True)):
            do, posle, kusok = self._poloska(h)
            dl = Z.shov_kuska(do, posle, kusok, de00)
            self.assertEqual(dl, h)
            self.assertEqual(dl >= Z.SHOV_DLINA, ozhid, h)

    def test_malyj_sdvig_ne_shov(self):
        do, posle, kusok = self._poloska(40, v=121)
        self.assertEqual(Z.shov_kuska(do, posle, kusok, de00), 0)

    def test_porog_30_eto_porog_detektora(self):
        self.assertEqual(Z.SHOV_DLINA, K.GRANICA_DLINA)
        self.assertEqual(Z.SHOV_DLINA, 30)

    def test_ignor_pustoe_pole_atlasa_ne_shov(self):
        do, posle, kusok = self._poloska(40)
        pole = np.ones(kusok.shape, bool)
        pole[:, 19:22] = False                                  # по ней граница со смежной поверхностью — настоящая
        self.assertEqual(Z.shov_kuska(do, posle, kusok, de00, ignor=pole), 40)
        self.assertEqual(Z.shov_kuska(do, posle, kusok, de00, ignor=np.ones(kusok.shape, bool)), 0)   # всё — пустое поле: швов нет

    def test_pustoj_kusok(self):
        do = seryj(10, 10)
        self.assertEqual(Z.shov_kuska(do, do, np.zeros((10, 10), bool), de00), 0)

    def _kuski(self):
        forma = (40, 100)
        a = np.zeros(forma, bool)
        a[:, :20] = True                                       # лицо: шов 40 у края не тронутой поверхности
        b = np.zeros(forma, bool)
        b[15:20, 60:65] = True                                 # малый кусок: шов по контуру 20
        return {(0, 1): a, (0, 2): b}

    def _postroit(self, do, kuski, vsegda=False):
        def f(ostavit):
            p = do.copy()
            for k, m in kuski.items():
                if vsegda or k not in ostavit:
                    p[m] = 160
            return p
        return f

    def test_otsev_vozvrashchaet_tolko_kusok_so_shvom(self):
        do = seryj(40, 100)
        kuski = self._kuski()
        ostavit, dl, soshlos = Z.otsev_po_shvu(do, self._postroit(do, kuski), kuski, de00)
        self.assertTrue(soshlos)
        self.assertEqual(ostavit, {(0, 1)})                    # исходное лицо сохранено, малый кусок красится
        self.assertLess(dl[(0, 2)], Z.SHOV_DLINA)
        self.assertNotIn((0, 1), dl)

    def test_net_shva_nichego_ne_vozvrashaem(self):
        do = seryj(40, 100)
        kuski = self._kuski()
        kuski = {(0, 2): kuski[(0, 2)]}
        ostavit, dl, soshlos = Z.otsev_po_shvu(do, self._postroit(do, kuski), kuski, de00)
        self.assertEqual((ostavit, soshlos), (set(), True))

    def _cepochka(self, n=8):
        """цепная реакция: шов у куска k появляется, только когда k-1 уже возвращён «Было» (у куска 0 — с самого начала)"""
        kuski = {k: np.full((3, 3), k, int) for k in range(n)}
        chisla = []

        def fake(do, posle, m, de, **kw):
            k = int(m[0, 0])
            chisla.append(k)
            return 40 if (k == 0 or (k - 1) in posle) else 0
        return kuski, fake, chisla

    def test_ne_soshlos_ostaetsya_vse_prezhnee(self):
        from unittest import mock
        kuski, fake, chisla = self._cepochka()
        with mock.patch.object(Z, 'shov_kuska', fake):
            ostavit, dl, soshlos = Z.otsev_po_shvu(None, lambda ost: ost, kuski, de00, maks_krugov=3)
        self.assertFalse(soshlos)
        self.assertEqual(ostavit, set(kuski))                  # не сошлось — запись снята целиком

    def test_otsev_granica_30(self):
        from unittest import mock
        kuski = {'a': np.zeros((3, 3), bool), 'b': np.zeros((3, 3), bool), 'c': np.zeros((3, 3), bool)}
        dlini = {'a': 29, 'b': 30, 'c': 31}
        with mock.patch.object(Z, 'shov_kuska', lambda do, posle, m, de, **kw: next(v for k, v in dlini.items() if kuski[k] is m)):
            ostavit, dl, soshlos = Z.otsev_po_shvu(None, lambda ost: ost, kuski, de00)
        self.assertEqual(ostavit, {'b', 'c'})          # 30 и 31 — шов, 29 — нет
        self.assertTrue(soshlos)

    def test_soshlos_za_dostatochnoe_chislo_krugov(self):
        from unittest import mock
        kuski, fake, chisla = self._cepochka(n=4)
        with mock.patch.object(Z, 'shov_kuska', fake):
            ostavit, dl, soshlos = Z.otsev_po_shvu(None, lambda ost: ost, kuski, de00, maks_krugov=6)
        self.assertTrue(soshlos)
        self.assertEqual(ostavit, {0, 1, 2, 3})


class Gruppa(unittest.TestCase):
    def test_gruppa_razreshena(self):
        self.assertTrue(Z.gruppa_razreshena([True]))
        self.assertTrue(Z.gruppa_razreshena([True, True, np.bool_(True)]))
        self.assertFalse(Z.gruppa_razreshena([]))
        self.assertFalse(Z.gruppa_razreshena([True, None]))    # не проверена — не подтверждена
        self.assertFalse(Z.gruppa_razreshena([True, False]))
        self.assertFalse(Z.gruppa_razreshena([1, 1]))          # «примерно да» не считается

    def test_vidy_vorota(self):
        ok = {v: 10 for v in Z.VIDY}
        self.assertEqual(Z.vidy_vorota(ok), ('ok', []))
        self.assertEqual(Z.vidy_vorota({**ok, 'tel2': 29}), ('ok', []))
        self.assertEqual(Z.vidy_vorota({**ok, 'tel2': 30}), ('FAIL', ['tel2']))
        self.assertEqual(Z.vidy_vorota({**ok, 'pk1': 99, 'tel3': 35}), ('FAIL', ['pk1', 'tel3']))

    def test_vidy_vorota_net_vida_eto_unknown(self):
        ok = {v: 10 for v in Z.VIDY}
        for plohoe in ({k: v for k, v in ok.items() if k != 'pk3'}, {**ok, 'pk3': None}, {**ok, 'pk3': float('nan')}, {**ok, 'pk3': -1}, {**ok, 'pk3': True}, {**ok, 'pk3': '5'}, {}, None):
            self.assertEqual(Z.vidy_vorota(plohoe)[0], 'UNKNOWN', plohoe)
        self.assertEqual(len(Z.VIDY), 6)

    def test_vidy_vorota_shov_vazhnee_nehvatki(self):
        self.assertEqual(Z.vidy_vorota({'pk1': 50}), ('FAIL', ['pk1']))
        self.assertEqual(Z.vidy_vorota({v: 5 for v in Z.VIDY if v != 'tel1'}), ('UNKNOWN', ['tel1']))


class KryshkaFotoDerevo(unittest.TestCase):
    def test_sverka_s_foto(self):
        lab = srgb255_to_lab(np.array([120, 90, 60]))
        ok, de = Z.sverka_s_foto(lab, lab, de00)
        self.assertTrue(ok)
        self.assertAlmostEqual(de, 0.0, places=6)
        dal = srgb255_to_lab(np.array([20, 120, 220]))
        ok, de = Z.sverka_s_foto(lab, dal, de00)
        self.assertFalse(ok)
        self.assertGreater(de, Z.FOTO_DE_MAX)
        self.assertEqual(Z.sverka_s_foto(lab, None, de00), (None, None))   # фото нет — не сверено

    def test_sverka_granica(self):
        lab = np.array([50.0, 0.0, 0.0])
        for dl, ozhid in ((Z.FOTO_DE_MAX - 3, True), (Z.FOTO_DE_MAX + 15, False)):
            cel = lab + np.array([dl, 0.0, 0.0])
            ok, de = Z.sverka_s_foto(lab, cel, de00)
            self.assertEqual(ok, ozhid, de)

    def test_rezhim_po_klassu(self):
        self.assertEqual(Z.rezhim_po_klassu('korpusnaya'), 'rovno')
        self.assertEqual(Z.rezhim_po_klassu('derevo'), 'ton')      # дерево ровно не заливаем
        for k in ('metall', 'myagkaya', 'UNKNOWN', '', None):
            self.assertIsNone(Z.rezhim_po_klassu(k))

    def test_volokno(self):
        rng = np.random.default_rng(1)
        do = 50 + rng.normal(0, 4, 5000)
        self.assertTrue(Z.volokno_vidno(do, do + 7))               # сдвиг тона — рисунок тот же
        self.assertFalse(Z.volokno_vidno(do, np.full_like(do, 57.0)))   # ровная заливка — рисунка нет
        self.assertTrue(Z.volokno_vidno(do, 50 + (do - 50) * 0.85))
        self.assertFalse(Z.volokno_vidno(do, 50 + (do - 50) * 0.5))
        self.assertTrue(Z.volokno_vidno(np.full(10, 50.0), np.full(10, 60.0)))   # рисунка не было
        self.assertFalse(Z.volokno_vidno([], []))


if __name__ == '__main__':
    unittest.main()
