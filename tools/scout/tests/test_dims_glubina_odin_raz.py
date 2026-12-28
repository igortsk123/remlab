#!/usr/bin/env python3
"""Z167-n25 шаг 1: card_dims / card_dims_flat не берут глубину дважды (Г > Ш → было 177/177, стало 60/177). Случаи — как 162 карточки каталога
(Astra otvet-pereputannoe, a1-n23-162: «Ширина» + «Глубина» с Г > Ш, без «Длина», без «Размеры: …габаритная»). Без БД и сети.

  python3 tools/scout/tests/test_dims_glubina_odin_raz.py
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import mesh_c_dims as D  # noqa: E402


def osn(dl=None, sh=None, gl=None, v=None):
    """Поля основного набора «Размеры: …габаритная» (то, что читает card_dims)."""
    f = {'Размеры: Длина габаритная': dl, 'Размеры: Ширина габаритная': sh, 'Размеры: Глубина габаритная': gl, 'Размеры: Высота габаритная': v}
    return {k: '%sсм' % x for k, x in f.items() if x is not None}


class GlubinaOdinRaz(unittest.TestCase):
    def test_162_ploskie_polya_g_bolshe_sh(self):
        # шкаф 1510789: Ш 60, В 220, Г 177 — было (177, 177, 220)
        cm, why = D.card_dims_flat({'Ширина': '60', 'Глубина': '177', 'Высота': '220'})
        self.assertEqual((cm, why), ((60.0, 177.0, 220.0), ''))
        self.assertNotEqual(cm[:2], (177.0, 177.0))

    def test_162_shag_forma_vidit_sh_v_g(self):
        # shag_forma.kartochka кладёт card_cm = [Дл, В, Гл] = [Ш, В, Г]: Ш60 В220 Г177, как просил владелец (60/220/177)
        cm, _ = D.card_dims_flat({'Ширина': '60', 'Глубина': '177', 'Высота': '220'})
        self.assertEqual([cm[0], cm[2], cm[1]], [60.0, 220.0, 177.0])

    def test_162_mm_i_zapyataya(self):
        cm, _ = D.card_dims_flat({'Ширина': '600 мм', 'Глубина': '1770мм', 'Высота': '2200 мм'})
        self.assertEqual(cm, (60.0, 177.0, 220.0))
        cm, _ = D.card_dims_flat({'Ширина': '45,5', 'Глубина': '190', 'Высота': '75'})
        self.assertEqual(cm, (45.5, 190.0, 75.0))

    def test_osnovnoj_nabor_g_bolshe_sh(self):
        # card_dims: Длина 60 (ширина), Глубина 177 — то же исправление в основном разборе
        self.assertEqual(D.card_dims(osn(dl=60, gl=177, v=220)), ((60.0, 177.0, 220.0), ''))
        self.assertEqual(D.card_dims_flat(osn(dl=60, gl=177, v=220)), ((60.0, 177.0, 220.0), ''))

    def test_tri_gorizontali_g_naibolshaya(self):
        # Д 120, Ш 60, Г 177: Дл = большая из Д/Ш (120), глубина 177 — один раз (было 177/177)
        self.assertEqual(D.card_dims(osn(dl=120, sh=60, gl=177, v=80)), ((120.0, 177.0, 80.0), ''))

    def test_kontrol_g_menshe_ostalnogo_ne_menyaetsya(self):
        sofa = osn(dl=237, sh=170, gl=170, v=85)
        self.assertEqual(D.card_dims(sofa), ((237.0, 170.0, 85.0), ''))
        self.assertEqual(D.card_dims(osn(dl=200, sh=90, gl=60, v=80)), ((200.0, 60.0, 80.0), ''))      # Г < Ш, как раньше
        self.assertEqual(D.card_dims_flat({'Длина': '120', 'Ширина': '60', 'Глубина': '45', 'Высота': '75'}), ((120.0, 45.0, 75.0), ''))

    def test_kontrol_g_ravna_naibolshej(self):
        self.assertEqual(D.card_dims_flat({'Ширина': '80', 'Глубина': '80', 'Высота': '75'}), ((80.0, 80.0, 75.0), ''))

    def test_kontrol_bez_glubiny_bolshaya_i_menshaya(self):
        self.assertEqual(D.card_dims(osn(dl=90, sh=200, v=80)), ((200.0, 90.0, 80.0), ''))
        self.assertEqual(D.card_dims_flat({'Длина': '163', 'Ширина': '41', 'Высота': '81'}), ((163.0, 41.0, 81.0), ''))

    def test_nedostatochno_ne_tyanut(self):
        self.assertIsNone(D.card_dims_flat({'Глубина': '177', 'Высота': '220'})[0])                    # одна горизонталь (только Г)
        self.assertIsNone(D.card_dims_flat({'Ширина': '60', 'Высота': '220'})[0])                      # одна горизонталь (только Ш)
        self.assertIsNone(D.card_dims_flat({'Ширина': '60', 'Глубина': '177'})[0])                     # нет высоты
        self.assertIsNone(D.card_dims(osn(gl=177, v=220))[0])

    def test_osnovnoj_nabor_vazhnee_ploskih(self):
        osnov = osn(dl=237, sh=170, gl=170, v=85)
        self.assertEqual(D.card_dims_flat({**osnov, 'Ширина': '10', 'Глубина': '999', 'Высота': '10'}), D.card_dims(osnov))

    def test_ploskie_dopolnyayut_osnovnoj_g_bolshe_sh(self):
        # основной набор без высоты + плоские поля: Г > Ш всё равно не дублируется
        cm, _ = D.card_dims_flat({**osn(dl=60, gl=177), 'Высота': '220'})
        self.assertEqual(cm, (60.0, 177.0, 220.0))


if __name__ == '__main__':
    unittest.main(verbosity=2)
