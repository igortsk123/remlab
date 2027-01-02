"""Z4625 (p2): тесты «малая деталь не гасит группу» (zashchita.malye_vne_gruppy / reshit_gruppu, gruppa_malaya_pravila.json) на выдуманных цветах — ни GLB, ни пака, ни сети.
Номеров товаров нет, только роли, доли и цвета. Запуск: python -m pytest tools/scout/korpus_rovno/tests/test_gruppa_malaya.py -q -p no:cacheprovider"""
import itertools
import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import fasad_celikom as FC  # noqa: E402
import korpus_rovno as K  # noqa: E402
import zashchita as Z  # noqa: E402
from cvet import de00, srgb255_to_lab  # noqa: E402

PR = Z.pravila_maloj()
SERYJ_KAR = srgb255_to_lab(np.array([120, 100, 80]))       # тон каркаса (тёплый серо-коричневый)
DALEKIJ = srgb255_to_lab(np.array([20, 60, 160]))          # синий: от каркаса ΔE00 сильно больше 25
BLIZKIJ = srgb255_to_lab(np.array([128, 104, 82]))         # почти тот же тон


def gruppa(doli, celi, px=None, meds=None, tek_vsego=800000):
    """→ (tekselov, px, meds, celi) для группы с заданными долями текселей; медиана детали по умолчанию равна её цели"""
    tek = [tek_vsego * d for d in doli]
    px = [float(t) / 10.0 for t in tek] if px is None else px
    return tek, px, (celi if meds is None else meds), celi


def resh(doli, celi, **kw):
    mediana = kw.pop('mediana', False)
    mozhno = kw.pop('mozhno_vyvodit', True)
    tek, px, meds, cl = gruppa(doli, celi, **kw)
    return Z.reshit_gruppu(tek, px, meds, cl, de00, PR, mediana=mediana, mozhno_vyvodit=mozhno)


class Pravila(unittest.TestCase):
    def test_json_i_dalekij_tvet_dejstvitelno_dalek(self):
        self.assertTrue(PR['vklyucheno'])
        self.assertEqual((PR['dolya_tekselov_max'], PR['dolya_pikselej_max'], PR['summa_dolej_max']), (0.10, 1.0, 0.10))
        self.assertGreater(float(de00(SERYJ_KAR[None, :], DALEKIJ[None, :])[0]), K.DE_MAX + 10)
        self.assertLess(float(de00(SERYJ_KAR[None, :], BLIZKIJ[None, :])[0]), K.DE_MIN + 3)

    def test_fasad_i_furnitura_v_roli_ne_vyvodit_run_korpus(self):
        """run_korpus.py: выведение не для фасада (проверка покрытия идёт по записанным деталям) и не для фурнитуры; ссылка на одну функцию решения"""
        tekst = open(os.path.join(os.path.dirname(HERE), 'run_korpus.py'), encoding='utf-8').read()
        self.assertIn('set(Z.FURNITURA_ROLI) | set(FC_PR[\'pokrytie\'][\'roli\'])', tekst)
        self.assertIn('Z.reshit_gruppu(', tekst)
        self.assertIn('mozhno_vyvodit=not ({rows[i][\'rol\'] for i in chleny} & ROLI_NE_VYVODIT)', tekst)
        self.assertTrue(FC.pravila()['pokrytie']['roli'])
        self.assertIn("r['reshenie'] = 'не_трогаем'\n            r['prichina'] = 'малая деталь выведена", tekst)      # выведенная — со своим решением и причиной, не «группа_не_трогается»


class Dve_celi_92_8(unittest.TestCase):
    """группа каркаса: большая деталь 92 % и малая 8 % с ДРУГОЙ целью; раньше отказ малой гасил всю группу"""

    def test_bez_pravila_gruppa_otkaz(self):
        """контроль: тот же отказ, что был до Z4625 (ocenit_gruppu без вывода) — у малой ΔE00 до цели группы выше DE_MAX"""
        tek, px, meds, cl = gruppa([0.92, 0.08], [SERYJ_KAR, DALEKIJ])
        cg, res, bad = Z.ocenit_gruppu(px, meds, cl, de00)
        self.assertTrue(bad and bad[0][0] == 1 and 'другой материал' in bad[0][1])

    def test_bolshaya_idet_malaya_vyvedena(self):
        r = resh([0.92, 0.08], [SERYJ_KAR, DALEKIJ])
        self.assertEqual(r['bad'], [])
        self.assertEqual(r['ostayutsya'], [0])
        self.assertEqual(list(r['vyvedeny']), [1])
        self.assertEqual([k for k, rs, de in r['res']], [0])                 # в плане только большая
        self.assertLess(float(de00(r['cg'][None, :], SERYJ_KAR[None, :])[0]), 1e-6)   # цель — цель большой, малая её не тянет
        v = r['vyvedeny'][1]
        self.assertAlmostEqual(v['dolya'], 0.08, places=6)
        self.assertGreater(v['de_med'], K.DE_MAX)
        self.assertIsNotNone(v['de_foto'])

    def test_tekseli_malojo_ne_tronuty_v_modeli_zapisi(self):
        """синтетический атлас: запись идёт только по членам res (план), малая деталь остаётся байт в байт"""
        r = resh([0.92, 0.08], [SERYJ_KAR, DALEKIJ])
        atlas = np.zeros((100, 100, 3), np.uint8)
        atlas[:, :92] = (120, 100, 80)
        atlas[:, 92:] = (20, 60, 160)
        maski = [np.zeros((100, 100), bool), np.zeros((100, 100), bool)]
        maski[0][:, :92] = True
        maski[1][:, 92:] = True
        posle = atlas.copy()
        for k, rs, de in r['res']:
            posle[maski[k]] = (100, 90, 70)
        self.assertTrue((posle[maski[1]] == atlas[maski[1]]).all())
        self.assertFalse((posle[maski[0]] == atlas[maski[0]]).all())

    def test_malaya_po_fotos_dalekoj_celi_no_medianoj_blizka(self):
        """малая: тексели по цвету как у группы, но цель с фото далёкая (ΔE00 цели остальных > FOTO_DE_MAX) — выводится по фото"""
        r = resh([0.92, 0.08], [SERYJ_KAR, DALEKIJ], meds=[SERYJ_KAR, BLIZKIJ])
        self.assertEqual(r['bad'], [])
        self.assertEqual(list(r['vyvedeny']), [1])
        self.assertIsNotNone(r['vyvedeny'][1]['de_foto'])
        self.assertGreater(r['vyvedeny'][1]['de_foto'], Z.FOTO_DE_MAX)


class CelOstatka(unittest.TestCase):
    def test_cel_ostatka_schitaetsya_bez_kandidatov_i_vozvrashchaetsya(self):
        """малая по текселям, но на фото весит больше большой (px-веса): цель всей группы тянется к малой; цель остатка — цель большой, и именно она возвращается (малая не влияет)"""
        tek, px, meds, cl = gruppa([0.92, 0.08], [SERYJ_KAR, DALEKIJ])
        px = [1000.0, 6000.0]
        cg_vse, res, bad = Z.ocenit_gruppu(px, meds, cl, de00)
        self.assertLess(float(de00(cg_vse[None, :], DALEKIJ[None, :])[0]), 1e-6)          # контроль: с малой цель была бы её цветом
        r = Z.reshit_gruppu(tek, px, meds, cl, de00, PR)
        self.assertEqual(list(r['vyvedeny']), [1])
        self.assertLess(float(de00(r['cg'][None, :], SERYJ_KAR[None, :])[0]), 1e-6)
        self.assertEqual(r['bad'], [])


class Granitsy(unittest.TestCase):
    def test_rovno_10_procentov_ne_malaya(self):
        r = resh([0.90, 0.10], [SERYJ_KAR, DALEKIJ])
        self.assertEqual(r['vyvedeny'], {})
        self.assertTrue(r['bad'])                                               # группа как раньше — отказ

    def test_chut_menshe_10_procentov_malaya(self):
        r = resh([0.901, 0.099], [SERYJ_KAR, DALEKIJ])
        self.assertEqual(list(r['vyvedeny']), [1])

    def test_de_rovno_predelu_ne_vyvoditsya(self):
        tek, px, meds, cl = gruppa([0.92, 0.08], [SERYJ_KAR, DALEKIJ])
        de_m = float(de00(np.asarray(meds[1], float)[None, :], np.asarray(SERYJ_KAR, float)[None, :])[0])
        self.assertEqual(Z.malye_vne_gruppy(tek, px, meds, cl, de00, PR, de_max=de_m, foto_max=de_m), {})           # «> предела», не «≥»
        self.assertEqual(list(Z.malye_vne_gruppy(tek, px, meds, cl, de00, PR, de_max=de_m - 0.01, foto_max=de_m - 0.01)), [1])

    def test_pol_na_pol_nikogo(self):
        r = resh([0.5, 0.5], [SERYJ_KAR, DALEKIJ])
        self.assertEqual(r['vyvedeny'], {})
        self.assertTrue(r['bad'])

    def test_tri_malye_summa_24_procenta_prezhnee_povedenie(self):
        r = resh([0.76, 0.08, 0.08, 0.08], [SERYJ_KAR, DALEKIJ, DALEKIJ, DALEKIJ])
        self.assertEqual(r['vyvedeny'], {})
        self.assertTrue(r['bad'])
        self.assertEqual(r['ostayutsya'], [0, 1, 2, 3])

    def test_malaya_zanimaet_mnogo_pikselej_foto_ne_vyvoditsya(self):
        """по текселям 8 %, но на фото 16,7 % пикселей группы: по умолчанию выводится (как по брифу), при пределе 0,10 — нет"""
        tek, px, meds, cl = gruppa([0.92, 0.08], [SERYJ_KAR, DALEKIJ])
        px = [100000.0, 20000.0]                                                # 16,7 % пикселей
        self.assertEqual(list(Z.malye_vne_gruppy(tek, px, meds, cl, de00, PR)), [1])                                 # по умолчанию предел по пикселям не действует (бриф: только доля текселей)
        self.assertEqual(Z.malye_vne_gruppy(tek, px, meds, cl, de00, dict(PR, dolya_pikselej_max=0.10)), {})        # ручка ужесточения работает

    def test_vesa_pikselej_nedostovernye_nikogo_ne_vyvodim(self):
        """чтение числа пикселей фото вернуло заглушку 1.0 — размер на фото неизвестен"""
        tek, px, meds, cl = gruppa([0.92, 0.08], [SERYJ_KAR, DALEKIJ])
        self.assertEqual(Z.malye_vne_gruppy(tek, [1.0, 1.0], meds, cl, de00, PR), {})
        self.assertEqual(Z.malye_vne_gruppy(tek, [50000.0, 1.0], meds, cl, de00, PR), {})

    def test_ostatok_menshe_tysyachi_tekselej_ne_vyvodim(self):
        tek, px, meds, cl = gruppa([0.92, 0.08], [SERYJ_KAR, DALEKIJ], tek_vsego=900)
        self.assertEqual(Z.malye_vne_gruppy(tek, px, meds, cl, de00, PR), {})

    def test_odna_detal_i_pustoj_spisok(self):
        self.assertEqual(Z.malye_vne_gruppy([1e6], [1e5], [SERYJ_KAR], [SERYJ_KAR], de00, PR), {})
        self.assertEqual(Z.malye_vne_gruppy([], [], [], [], de00, PR), {})

    def test_rubilnik_vyklyuchen(self):
        tek, px, meds, cl = gruppa([0.92, 0.08], [SERYJ_KAR, DALEKIJ])
        self.assertEqual(Z.malye_vne_gruppy(tek, px, meds, cl, de00, dict(PR, vklyucheno=False)), {})


class DveMalye(unittest.TestCase):
    def test_dve_malye_raznyh_tsvetov_vyvodyatsya_vmeste_i_ne_zavisyat_ot_poryadka(self):
        tsvet_a = srgb255_to_lab(np.array([20, 60, 160]))
        tsvet_b = srgb255_to_lab(np.array([30, 170, 70]))
        doli = [0.92, 0.04, 0.04]
        celi = [SERYJ_KAR, tsvet_a, tsvet_b]
        itog = set()
        for perm in itertools.permutations(range(3)):
            r = resh([doli[k] for k in perm], [celi[k] for k in perm])
            self.assertEqual(r['bad'], [])
            itog.add(frozenset(perm[k] for k in r['vyvedeny']))
            self.assertEqual(len(r['ostayutsya']), 1)
        self.assertEqual(itog, {frozenset({1, 2})})

    def test_odna_malaya_blizkaya_ostayotsya_v_gruppe(self):
        """две малые: одна близка к остальным (остаётся в группе, красится вместе), другая далека (выводится)"""
        r = resh([0.90, 0.05, 0.05], [SERYJ_KAR, BLIZKIJ, DALEKIJ])
        self.assertEqual(r['bad'], [])
        self.assertEqual(list(r['vyvedeny']), [2])
        self.assertEqual(r['ostayutsya'], [0, 1])


class Zaschity(unittest.TestCase):
    def test_gruppa_kotoraya_prohodila_ne_menyaetsya(self):
        r = resh([0.92, 0.08], [SERYJ_KAR, BLIZKIJ])
        self.assertEqual(r['vyvedeny'], {})
        self.assertEqual(r['ostayutsya'], [0, 1])

    def test_gruppa_bez_cvetovogo_otkaza_malaya_dalekaya_ne_vyvoditsya(self):
        """Z4625 круг 1 (v2r, мутант m12): группа, прошедшая все проверки, НЕ меняется, даже если малая деталь заметно отличается (ΔE00 ≈ 18 < DE_MAX).
        Вывод малых вообще не вызывается, пока нет цветового отказа: подмена malye_vne_gruppy «выводи всех» результата не меняет."""
        ser = srgb255_to_lab(np.array([120, 100, 80]))
        svetlo_seryj = srgb255_to_lab(np.array([90, 100, 110]))
        self.assertTrue(K.DE_MIN < float(de00(ser[None, :], svetlo_seryj[None, :])[0]) < K.DE_MAX)
        r = resh([0.92, 0.08], [ser, svetlo_seryj])
        self.assertEqual(r['bad'], [])
        self.assertEqual(r['bad_do'], [])
        self.assertEqual(r['vyvedeny'], {})
        self.assertEqual(r['ostayutsya'], [0, 1])
        vyzvano = []

        def lovushka(*a, **kw):
            vyzvano.append(1)
            return {1: dict(dolya=0.08, dolya_px=0.08, de_med=99.0, de_foto=None)}
        staroe = Z.malye_vne_gruppy
        Z.malye_vne_gruppy = lovushka
        try:
            r2 = resh([0.92, 0.08], [ser, svetlo_seryj])
        finally:
            Z.malye_vne_gruppy = staroe
        self.assertEqual(vyzvano, [])                  # без отказа к выводу даже не обращаемся
        self.assertEqual(r2['vyvedeny'], {})
        self.assertEqual(r2['ostayutsya'], [0, 1])

    def test_bolshaya_sama_ne_prohodit_malaya_ne_pomozhet(self):
        """у большой детали медиана далеко от цели (другой материал) — вывод малой не лечит, группа как раньше"""
        r = resh([0.92, 0.08], [SERYJ_KAR, DALEKIJ], meds=[DALEKIJ, DALEKIJ])
        self.assertEqual(r['vyvedeny'], {})
        self.assertTrue(r['bad'])
        self.assertEqual(r['ostayutsya'], [0, 1])

    def test_mediana_rezhim_ne_vyvodit(self):
        r = resh([0.92, 0.08], [SERYJ_KAR, DALEKIJ], meds=[SERYJ_KAR, DALEKIJ], mediana=True)
        self.assertEqual(r['vyvedeny'], {})

    def test_fasad_i_furnitura_mozhno_vyvodit_false(self):
        r = resh([0.92, 0.08], [SERYJ_KAR, DALEKIJ], mozhno_vyvodit=False)
        self.assertEqual(r['vyvedeny'], {})
        self.assertTrue(r['bad'])

    def test_neitralnaya_cel_ostatka_ostayotsya_otkazom(self):
        """цель остатка нейтральная (тон не определён) — остаток не проходит, малая не выводится и группа как раньше"""
        seryj = srgb255_to_lab(np.array([120, 120, 120]))
        r = resh([0.92, 0.08], [seryj, DALEKIJ])
        self.assertEqual(r['vyvedeny'], {})
        self.assertTrue(r['bad'])

    def test_bolshaya_posle_peresscheta_ne_prohodit_po_fotos(self):
        """после вывода остаток сверяется заново: медиана большой далека от её же цели с фото — отказ, вывода нет"""
        r = resh([0.92, 0.08], [SERYJ_KAR, DALEKIJ], meds=[BLIZKIJ, DALEKIJ])
        self.assertEqual(list(r['vyvedeny']), [1])
        r2 = resh([0.92, 0.08], [SERYJ_KAR, DALEKIJ], meds=[srgb255_to_lab(np.array([20, 160, 60])), DALEKIJ])
        self.assertEqual(r2['vyvedeny'], {})
        self.assertTrue(r2['bad'])


if __name__ == '__main__':
    unittest.main()
