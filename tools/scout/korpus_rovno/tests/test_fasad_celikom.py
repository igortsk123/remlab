"""Z4567 (p21): тесты fasad_celikom.py — «фасад целиком или FAIL»: покрытие своей поверхности по островам, нетронутые соседи, волокно, второй рубеж по кадрам.
Выдуманные массивы (numpy/scipy/cv2); ни GLB, ни пака, ни сети; номеров товаров нет. Запуск: python -m pytest tools/scout/korpus_rovno/tests -q -p no:cacheprovider."""
import copy
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fasad_celikom as FC  # noqa: E402
from cvet import de00, srgb255_to_lab  # noqa: E402

PR = FC.pravila()


def pryamougolnik(forma, y0, x0, y1, x1):
    m = np.zeros(forma, bool)
    m[y0:y1, x0:x1] = True
    return m


class Pokrytie(unittest.TestCase):
    def test_vse_zapisano_ok(self):
        s = pryamougolnik((300, 300), 20, 20, 220, 220)
        r = FC.pokrytie_detali(s, s.copy(), PR)
        self.assertTrue(r['ok'])
        self.assertEqual(r['pokrytie'], 1.0)
        self.assertEqual(r['kuski'], [])

    def test_zaplatka_iz_bylo_fail(self):
        """кусок 30×30 = 900 текселей остался из «Было» (как светлый прямоугольник на дверце) → FAIL, причина называет размер"""
        s = pryamougolnik((300, 300), 20, 20, 220, 220)
        z = s & ~pryamougolnik((300, 300), 150, 40, 180, 70)
        r = FC.pokrytie_detali(s, z, PR)
        self.assertFalse(r['ok'])
        self.assertEqual(len(r['kuski']), 1)
        self.assertEqual(r['kuski'][0]['tekselov'], 900)
        self.assertIn('кусок из «Было» на фасаде: 900 текселей', r['prichina'])

    def test_kusok_nizhe_poroga_ne_fail(self):
        """10×10 = 100 текселей < kusok_min_tekselej и покрытие 99,75 %: точка края, не заплата"""
        s = pryamougolnik((300, 300), 20, 20, 220, 220)
        z = s & ~pryamougolnik((300, 300), 150, 40, 160, 50)
        self.assertLess(100, PR['pokrytie']['kusok_min_tekselej'])
        self.assertTrue(FC.pokrytie_detali(s, z, PR)['ok'])

    def test_granica_kuska_vklyuchitelnaya(self):
        n = PR['pokrytie']['kusok_min_tekselej']
        s = pryamougolnik((700, 700), 10, 10, 690, 690)
        z_na = s & ~pryamougolnik((700, 700), 100, 100, 101, 100 + n)          # ровно n текселей
        z_pod = s & ~pryamougolnik((700, 700), 100, 100, 101, 100 + n - 1)     # на один меньше
        self.assertFalse(FC.pokrytie_detali(s, z_na, PR)['ok'])
        self.assertTrue(FC.pokrytie_detali(s, z_pod, PR)['ok'])

    def test_rossyp_dyrok_nizhe_pokrytie_min_fail_bez_kuskov(self):
        """2 % текселей не записано, но ни один кусок не велик: FAIL по доле покрытия"""
        rng = np.random.default_rng(3)
        s = pryamougolnik((300, 300), 20, 20, 220, 220)
        dyrki = (rng.random(s.shape) < 0.02) & s
        r = FC.pokrytie_detali(s, s & ~dyrki, PR)
        self.assertFalse(r['ok'])
        self.assertEqual(r['kuski'], [])
        self.assertLess(r['pokrytie'], PR['pokrytie']['pokrytie_min'])
        self.assertIn('записано', r['prichina'])

    def test_malyj_ostrov_ne_tonet_v_dole_bolshogo(self):
        """большой остров записан целиком, малый (900 текселей) — на 90 %: общая доля 99,9 %, куски < порога, но остров ниже ostrov_pokrytie_min → FAIL"""
        forma = (700, 700)
        bol = pryamougolnik(forma, 10, 10, 610, 610)          # 360 000
        mal = pryamougolnik(forma, 640, 640, 670, 670)        # 900
        s = bol | mal
        z = s & ~pryamougolnik(forma, 640, 640, 670, 643)     # не записано 90 текселей малого
        r = FC.pokrytie_detali(s, z, PR)
        self.assertFalse(r['ok'])
        self.assertEqual(r['kuski'], [])
        self.assertGreaterEqual(r['pokrytie'], PR['pokrytie']['pokrytie_min'])
        self.assertEqual(len(r['ostrova']), 1)
        self.assertEqual(r['ostrova'][0]['tekselov'], 900)
        self.assertIn('остров', r['prichina'])

    def test_ostrov_ne_zapisan_sovsem(self):
        forma = (700, 700)
        s = pryamougolnik(forma, 10, 10, 610, 610) | pryamougolnik(forma, 640, 640, 670, 670)
        z = pryamougolnik(forma, 10, 10, 610, 610)
        r = FC.pokrytie_detali(s, z, PR)
        self.assertFalse(r['ok'])
        self.assertEqual(r['ostrova'][0]['pokrytie'], 0.0)

    def test_zapis_vne_svoej_poverhnosti_ne_schitaetsya(self):
        """кайма вокруг детали (запись шире своей поверхности) покрытием не считается: считаем только пересечение"""
        s = pryamougolnik((300, 300), 50, 50, 150, 150)
        z = pryamougolnik((300, 300), 40, 40, 160, 160)
        r = FC.pokrytie_detali(s, z, PR)
        self.assertTrue(r['ok'])
        self.assertEqual(r['pokrytie'], 1.0)

    def test_kusok_po_diagonali_eto_odin_kusok(self):
        """два куска по 300 текселей касаются углом: 8 соседей → один кусок 600 ≥ 400 → FAIL (4 соседей дали бы два по 300 — незаметно)"""
        forma = (400, 400)
        s = pryamougolnik(forma, 10, 10, 390, 390)
        k1 = pryamougolnik(forma, 100, 100, 120, 115)      # 300
        k2 = pryamougolnik(forma, 120, 115, 140, 130)      # 300, общая точка только в углу
        r = FC.pokrytie_detali(s, s & ~(k1 | k2), PR)
        self.assertFalse(r['ok'])
        self.assertEqual([k['tekselov'] for k in r['kuski']], [600])

    def test_pokrytie_rovno_poroga_ok_a_na_tekselo_nizhe_fail(self):
        forma = (100, 100)
        s = pryamougolnik(forma, 10, 10, 50, 60)                      # 40×50 = 2000
        pm = PR['pokrytie']['pokrytie_min']
        ne_zapisano = int(round(2000 * (1 - pm)))                     # 30 текселей полоской 1×30 (< kusok_min)
        z_rovno = s & ~pryamougolnik(forma, 20, 20, 21, 20 + ne_zapisano)
        z_nizhe = s & ~pryamougolnik(forma, 20, 20, 21, 20 + ne_zapisano + 1)
        self.assertTrue(FC.pokrytie_detali(s, z_rovno, PR)['ok'])
        self.assertFalse(FC.pokrytie_detali(s, z_nizhe, PR)['ok'])

    def test_malyj_ostrov_nizhe_ostrov_min_ne_schitaetsya(self):
        """остров 200 текселей (< ostrov_min_tekselej) вообще не записан, кусок < kusok_min, общее покрытие ≥ порога → ok (проверять острова мельче порога не нужно)"""
        forma = (1000, 1000)
        s = pryamougolnik(forma, 10, 10, 610, 610) | pryamougolnik(forma, 700, 700, 720, 710)
        z = pryamougolnik(forma, 10, 10, 610, 610)
        self.assertLess(200, PR['pokrytie']['ostrov_min_tekselej'])
        self.assertTrue(FC.pokrytie_detali(s, z, PR)['ok'])

    def test_regress_zaplatka_5b_razmera_n22(self):
        """регресс 5б Z4502: на атласе 2048² фасад ≈ 0,5 млн текселей, шов оставил из «Было» кусок 102 246 текселей (светлая заплатка) и записан остальной фасад — FAIL с причиной"""
        forma = (2048, 2048)
        s = pryamougolnik(forma, 100, 100, 800, 800)                     # 490 000 текселей
        zaplatka = pryamougolnik(forma, 400, 200, 400 + 314, 200 + 326)  # 314×326 = 102 364 ≈ 102 246
        r = FC.pokrytie_detali(s, s & ~zaplatka, PR)
        self.assertFalse(r['ok'])
        self.assertEqual(len(r['kuski']), 1)
        self.assertGreater(r['kuski'][0]['tekselov'], 100000)
        self.assertIn('кусок из «Было» на фасаде', r['prichina'])

    def test_pustaya_poverhnost_ne_proverena(self):
        r = FC.pokrytie_detali(np.zeros((50, 50), bool), np.ones((50, 50), bool), PR)
        self.assertIsNone(r['ok'])
        self.assertIsNone(r['pokrytie'])

    def test_pravila_menyayutsya_v_json_a_ne_v_kode(self):
        s = pryamougolnik((300, 300), 20, 20, 220, 220)
        z = s & ~pryamougolnik((300, 300), 150, 40, 180, 70)
        pr = copy.deepcopy(PR)
        pr['pokrytie'].update(kusok_min_tekselej=5000, pokrytie_min=0.9, ostrov_pokrytie_min=0.9)
        self.assertTrue(FC.pokrytie_detali(s, z, pr)['ok'])


def lab_fn(x):
    return srgb255_to_lab(x)


class Sosedi(unittest.TestCase):
    def setUp(self):
        self.forma = (200, 200)
        self.m = pryamougolnik(self.forma, 10, 10, 110, 110)
        self.do = np.full(self.forma + (3,), 150, np.uint8)

    def test_bez_izmenenij_ok(self):
        r = FC.sosedi_detalej({'d': self.m}, self.do.copy(), self.do.copy(), lab_fn, de00, PR)
        self.assertTrue(r['d']['ok'])
        self.assertEqual(r['d']['dolya'], 0.0)

    def test_shum_kodeka_ok(self):
        rng = np.random.default_rng(5)
        posle = np.clip(self.do.astype(int) + rng.integers(-1, 2, self.do.shape), 0, 255).astype(np.uint8)
        self.assertTrue(FC.sosedi_detalej({'d': self.m}, posle, self.do, lab_fn, de00, PR)['d']['ok'])

    def test_zapis_protekla_na_soseda_fail(self):
        posle = self.do.copy()
        posle[10:40, 10:110] = (210, 190, 170)        # 30 % детали перекрашено
        r = FC.sosedi_detalej({'d': self.m}, posle, self.do, lab_fn, de00, PR)['d']
        self.assertFalse(r['ok'])
        self.assertGreater(r['dolya'], 0.2)

    def test_dolya_max_granica(self):
        d = PR['sosedi']['dolya_max']
        n = int(self.m.sum())
        k_ok = int(d * n)                 # ровно допустимая доля
        k_bad = k_ok + 2
        for k, ozh in ((k_ok, True), (k_bad, False)):
            posle = self.do.copy()
            ys, xs = np.nonzero(self.m)
            posle[ys[:k], xs[:k]] = (230, 120, 60)
            self.assertEqual(FC.sosedi_detalej({'d': self.m}, posle, self.do, lab_fn, de00, PR)['d']['ok'], ozh, k)

    def test_malaya_detal_ne_izmerena(self):
        m = pryamougolnik(self.forma, 0, 0, 10, 10)
        self.assertIsNone(FC.sosedi_detalej({'d': m}, self.do, self.do, lab_fn, de00, PR)['d']['ok'])


def list_volokna(forma, ugol_grad, seed=1, amplituda=6.0, period=9.0):
    """светлота с полосами волокна под углом (направление полос = ось волокна) + шум"""
    h, w = forma
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    t = np.radians(ugol_grad)
    u = -xx * np.sin(t) + yy * np.cos(t)          # поперёк полос
    rng = np.random.default_rng(seed)
    return (60.0 + amplituda * np.sin(2 * np.pi * u / period) + rng.normal(0, 0.6, forma)).astype(np.float32)


class Volokno(unittest.TestCase):
    def setUp(self):
        self.forma = (160, 160)
        self.m = pryamougolnik(self.forma, 5, 5, 155, 155)
        self.L0 = list_volokna(self.forma, 0.0)

    def test_tot_zhe_risunok_s_drugim_tonom_ok(self):
        r = FC.volokno(self.L0, self.L0 + 7.0, self.m, PR)        # сдвиг тона на всю деталь: рисунок тот же
        self.assertTrue(r['ok'], r)
        self.assertGreater(r['korrelyaciya'], 0.99)
        self.assertLess(r['ugol'], 1.0)

    def test_ploskaya_zalivka_fail(self):
        r = FC.volokno(self.L0, np.full(self.forma, 67.0, np.float32), self.m, PR)
        self.assertFalse(r['ok'])
        self.assertLess(r['otnoshenie'], 0.2)
        self.assertIn('σ волокна', r['prichina'])

    def test_povernutyj_risunok_fail_po_osi(self):
        r = FC.volokno(self.L0, list_volokna(self.forma, 35.0), self.m, PR)
        self.assertFalse(r['ok'])
        self.assertIsNotNone(r['ugol'])
        self.assertGreater(r['ugol'], PR['volokno']['ugol_max_grad'])
        self.assertIn('ось волокна', r['prichina'])

    def test_perenesennyj_risunok_togo_zhe_ugla_fail_po_korrelyacii(self):
        """те же полосы под тем же углом, но со сдвигом фазы на полпериода и та же σ: ось и σ прежние, рисунок — другой"""
        L1 = list_volokna(self.forma, 0.0, seed=2, period=9.0)
        yy = np.arange(self.forma[0], dtype=np.float32)[:, None]
        L1 = (60.0 + 6.0 * np.sin(2 * np.pi * (yy + 4.5) / 9.0) + np.random.default_rng(2).normal(0, 0.6, self.forma)).astype(np.float32)
        r = FC.volokno(self.L0, L1, self.m, PR)
        self.assertFalse(r['ok'])
        self.assertLess(r['korrelyaciya'], PR['volokno']['korrelyaciya_min'])
        self.assertIn('корреляция', r['prichina'])

    def test_bez_osi_v_bylo_ugol_ne_proveryaetsya(self):
        """«Было» — изотропный шум (когерентность ниже порога: оси нет), «после» — тот же шум с еле заметной полосой: ось «после» случайна и отличается от «до» больше допуска, но без оси в «Было» поворот не мерим"""
        forma = self.forma
        for seed in range(40):
            rng = np.random.default_rng(seed)
            L0 = (60.0 + rng.normal(0, 3.0, forma)).astype(np.float32)
            L1 = L0 + list_volokna(forma, 35.0, amplituda=0.5, period=9.0) - 60.0
            vnutri = pryamougolnik(forma, 5 + PR['volokno']['kraj_px'], 5 + PR['volokno']['kraj_px'], 155 - PR['volokno']['kraj_px'], 155 - PR['volokno']['kraj_px'])
            a0, c0 = FC._os_volokna(L0, vnutri)
            a1, _c1 = FC._os_volokna(L1, vnutri)
            povorot = abs((a1 - a0 + 90.0) % 180.0 - 90.0)
            if c0 < PR['volokno']['koherentnost_min'] and povorot > PR['volokno']['ugol_max_grad']:
                r = FC.volokno(L0, L1, self.m, PR)
                self.assertIsNone(r['ugol'])
                self.assertTrue(r['ok'], r)
                return
        self.fail('не нашлось сида с низкой когерентностью «до» и поворотом больше допуска — подобрать параметры теста')

    def test_bez_risunka_do_nechego_sohranyat(self):
        L = np.full(self.forma, 60.0, np.float32)
        r = FC.volokno(L, L + 3.0, self.m, PR)
        self.assertTrue(r['ok'])
        self.assertIn('рисунка нет', r['prichina'])

    def test_malaya_detal_ne_izmerena(self):
        r = FC.volokno(self.L0, self.L0, pryamougolnik(self.forma, 5, 5, 25, 25), PR)
        self.assertIsNone(r['ok'])

    def test_pustaya_maska(self):
        self.assertIsNone(FC.volokno(self.L0, self.L0, np.zeros(self.forma, bool), PR)['ok'])


def kadr_fasada(razmer=200, zaplatka=None, ton=(180, 150, 120)):
    """кадр: белый фон, фасад-прямоугольник ровного тона с мягким градиентом света; zaplatka = (y0, x0, y1, x1, rgb) — кусок другого тона"""
    a = np.full((razmer, razmer, 3), 255, np.uint8)
    y0, x0, y1, x1 = 30, 30, razmer - 30, razmer - 30
    g = np.linspace(-6, 6, x1 - x0)[None, :, None]
    a[y0:y1, x0:x1] = np.clip(np.array(ton, float)[None, None, :] + g, 0, 255).astype(np.uint8)
    if zaplatka:
        a[zaplatka[0]:zaplatka[2], zaplatka[1]:zaplatka[3]] = zaplatka[4]
    det = np.zeros((razmer, razmer), np.int32)
    det[y0:y1, x0:x1] = 1
    return a, det


def perekrasit(a, det, ton, kusok=None):
    """кадр «после»: деталь 1 целиком перекрашена в ton (ровно, с тем же мягким градиентом); kusok = (y0, x0, y1, x1) — там остаётся как в «до»"""
    b = a.copy()
    reg = det == 1
    g = np.linspace(-6, 6, a.shape[1])[None, :, None]
    b[reg] = np.clip(np.array(ton, float)[None, None, :] + g, 0, 255).astype(np.uint8).repeat(a.shape[0], 0)[reg]
    if kusok:
        b[kusok[0]:kusok[2], kusok[1]:kusok[3]] = a[kusok[0]:kusok[2], kusok[1]:kusok[3]]
    return b


class PyatnoKadra(unittest.TestCase):
    ROLI = {1: 'fasad'}
    NOVYJ = (150, 120, 95)

    def test_chistyj_fasad_ok(self):
        a, det = kadr_fasada()
        r = FC.pyatno_kadra(a, perekrasit(a, det, (200, 170, 140)), det, self.ROLI, de00, PR)
        self.assertEqual(r['itog'], 'ok', r)

    def test_svetlaya_zaplatka_iz_bylo_fail(self):
        """фасад перекрашен в более тёмный, кусок 40×40 остался как в «до» (светлый) → FAIL; кусок не менялся, от нового тона далёк"""
        a, det = kadr_fasada()
        b = perekrasit(a, det, self.NOVYJ, kusok=(90, 60, 130, 100))
        r = FC.pyatno_kadra(a, b, det, self.ROLI, de00, PR)
        self.assertEqual(r['itog'], 'FAIL', r)
        self.assertEqual(len(r['pyatna']), 1)
        self.assertGreaterEqual(r['pyatna'][0]['ploshchad'], 1000)
        self.assertLess(r['pyatna'][0]['de_do'], 0.5)
        self.assertGreaterEqual(r['pyatna'][0]['de_posle'], PR['pyatno_kadra']['kontrast_de'])

    def test_zaplatka_bolshe_poloviny_detali_vse_ravno_fail(self):
        """кусок из «Было» занимает 60 % детали (медиана детали — как у заплатки): именно здесь мера «отклонение от медианы детали» молчала"""
        a, det = kadr_fasada()
        b = perekrasit(a, det, self.NOVYJ, kusok=(30, 30, 170, 126))
        self.assertEqual(FC.pyatno_kadra(a, b, det, self.ROLI, de00, PR)['itog'], 'FAIL')

    def test_kusok_sovpal_s_novym_tonom_ne_pyatno(self):
        """кусок в «до» уже был нужного тона: не менялся, но от нового тона не отличается — не пятно"""
        a, det = kadr_fasada(zaplatka=(90, 60, 130, 100, self.NOVYJ))
        b = perekrasit(a, det, self.NOVYJ, kusok=(90, 60, 130, 100))
        self.assertEqual(FC.pyatno_kadra(a, b, det, self.ROLI, de00, PR)['itog'], 'ok')

    def test_malyj_kusok_nizhe_ploshchadi_ok(self):
        a, det = kadr_fasada()
        b = perekrasit(a, det, self.NOVYJ, kusok=(90, 60, 100, 70))      # 10×10 = 100 px < 300
        self.assertEqual(FC.pyatno_kadra(a, b, det, self.ROLI, de00, PR)['itog'], 'ok')

    def test_kusok_chut_vyshe_ploshchadi_poroga_fail(self):
        """кусок 20×20 = 400 px ≥ ploshchad_min_px (300) — пятно"""
        a, det = kadr_fasada()
        b = perekrasit(a, det, self.NOVYJ, kusok=(90, 60, 110, 80))
        self.assertGreaterEqual(400, PR['pyatno_kadra']['ploshchad_min_px'])
        self.assertEqual(FC.pyatno_kadra(a, b, det, self.ROLI, de00, PR)['itog'], 'FAIL')

    def test_poristyj_kusok_sglazhivaetsya_i_lovitsya(self):
        """в куске 40×40 каждый третий пиксель случайно «изменён» (шум кодека): медианное сглаживание возвращает сплошной кусок → FAIL"""
        a, det = kadr_fasada()
        b = perekrasit(a, det, self.NOVYJ, kusok=(90, 60, 130, 100))
        rng = np.random.default_rng(7)
        shum = (rng.random(det.shape) < 0.3) & pryamougolnik(det.shape, 90, 60, 130, 100)
        b2 = perekrasit(a, det, self.NOVYJ)
        b[shum] = b2[shum]
        self.assertEqual(FC.pyatno_kadra(a, b, det, self.ROLI, de00, PR)['itog'], 'FAIL')

    def test_slabyj_kontrast_ok(self):
        a, det = kadr_fasada(zaplatka=(90, 60, 130, 100, (152, 122, 97)))
        b = perekrasit(a, det, self.NOVYJ, kusok=(90, 60, 130, 100))      # от нового тона ΔE00 < 3
        self.assertEqual(FC.pyatno_kadra(a, b, det, self.ROLI, de00, PR)['itog'], 'ok')

    def test_postoyannyj_sdvig_renderera_ne_pyatno(self):
        """«после» = «до» + ровный сдвиг ≈ 2,4 ΔE00 на всём кадре (рендер/кодек) — правка ничего не выровняла: не пятно, и не «годно» из-за сдвига"""
        a, det = kadr_fasada()
        b = np.clip(a.astype(int) + 3, 0, 255).astype(np.uint8)
        self.assertNotEqual(FC.pyatno_kadra(a, b, det, self.ROLI, de00, PR)['itog'], 'FAIL')

    def test_myagkaya_pravka_s_zaplatkoj_fail_pri_sdvige_renderera(self):
        """мягкая правка (≈ 4 ΔE00) + общий сдвиг рендера; кусок не менялся, кроме сдвига, и светлее нового тона на ≥ 2 ΔE00 → FAIL"""
        a, det = kadr_fasada()
        b = perekrasit(a, det, (168, 138, 110), kusok=(90, 60, 130, 100))
        b = np.clip(b.astype(int) + 2, 0, 255).astype(np.uint8)
        b[det != 1] = a[det != 1]
        r = FC.pyatno_kadra(a, b, det, self.ROLI, de00, PR)
        self.assertEqual(r['itog'], 'FAIL', r)

    def test_detal_pravkoj_ne_tronuta_unknown(self):
        """«после» = «до»: правка деталь не тронула, сравнивать нечего — UNKNOWN, а не «годно»"""
        a, det = kadr_fasada(zaplatka=(90, 60, 130, 100, (200, 190, 180)))
        self.assertEqual(FC.pyatno_kadra(a, a.copy(), det, self.ROLI, de00, PR)['itog'], 'UNKNOWN')

    def test_net_detalej_nuzhnoj_roli_unknown(self):
        a, det = kadr_fasada()
        r = FC.pyatno_kadra(a, perekrasit(a, det, self.NOVYJ), det, {1: 'nozhka'}, de00, PR)
        self.assertEqual(r['itog'], 'UNKNOWN')

    def test_razmery_raznye_unknown(self):
        a, det = kadr_fasada()
        self.assertEqual(FC.pyatno_kadra(a, a[:-1], det, self.ROLI, de00, PR)['itog'], 'UNKNOWN')

    def test_porogi_iz_json(self):
        a, det = kadr_fasada()
        b = perekrasit(a, det, self.NOVYJ, kusok=(90, 60, 130, 100))
        for klyuch, znach in (('ploshchad_min_px', 5000), ('kontrast_de', 60.0), ('izmen_de', 99.0), ('ne_izmen_otnoshenie', -1.0)):
            pr = copy.deepcopy(PR)
            pr['pyatno_kadra'][klyuch] = znach
            self.assertNotEqual(FC.pyatno_kadra(a, b, det, self.ROLI, de00, pr)['itog'], 'FAIL', klyuch)


class ItogVidov(unittest.TestCase):
    def test_fail_na_odnom_vide(self):
        itog, plohie = FC.itog_vidov({'pk1': {'itog': 'ok'}, 'pk2': {'itog': 'FAIL'}, 'tel1': {'itog': 'UNKNOWN'}}, PR)
        self.assertEqual((itog, plohie), ('FAIL', ['pk2']))

    def test_ok_esli_hot_odin_vid_izmeren(self):
        self.assertEqual(FC.itog_vidov({'pk1': {'itog': 'ok'}, 'pk2': {'itog': 'UNKNOWN'}}, PR)[0], 'ok')

    def test_nichego_ne_izmereno_unknown_a_ne_ok(self):
        self.assertEqual(FC.itog_vidov({'pk1': {'itog': 'UNKNOWN'}}, PR)[0], 'UNKNOWN')
        self.assertEqual(FC.itog_vidov({}, PR)[0], 'UNKNOWN')

    def test_vidov_min_iz_json(self):
        pr = copy.deepcopy(PR)
        pr['pyatno_kadra']['vidov_min'] = 2
        po = {'pk1': {'itog': 'FAIL'}, 'pk2': {'itog': 'ok'}}
        self.assertEqual(FC.itog_vidov(po, pr)[0], 'ok')
        po['pk2'] = {'itog': 'FAIL'}
        self.assertEqual(FC.itog_vidov(po, pr)[0], 'FAIL')


class Provodka(unittest.TestCase):
    """правило подключено там, где решается судьба модели: без этого чистые функции — мёртвый код (5б: «правило без автопроверки — не правило»)"""
    DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def _src(self, imya):
        return open(os.path.join(self.DIR, imya), encoding='utf-8').read()

    def test_run_korpus_vyzyvaet_pokrytie_sosedej_i_volokno(self):
        s = self._src('run_korpus.py')
        for vyzov in ('FC.pokrytie_detali(', 'FC.sosedi_detalej(', 'FC.volokno(', 'FC.pravila()'):
            self.assertEqual(s.count(vyzov), 1, vyzov)
        import re
        self.assertIsNotNone(re.search(r"if fc_plohoe:\n\s+itog\.update\(status='otkaz'[^\n]*\n\s+return itog, rows", s), 'провал покрытия должен давать отказ и выход без модели')
        self.assertIsNotNone(re.search(r'for imya, rz in FC\.sosedi_detalej\(', s))
        self.assertIsNotNone(re.search(r'= FC\.pokrytie_detali\(', s))
        self.assertIsNotNone(re.search(r'= FC\.volokno\(', s))
        self.assertIsNotNone(re.search(r"if vz\['ok'\] is False:\n\s+plohoe\.append", s))
        self.assertIsNotNone(re.search(r"if rz\['ok'\] is False:\n\s+plohoe\.append", s))

    def test_detektor_kadry_vyzyvaet_vtoroj_rubezh(self):
        s = self._src('detektor_kadry.py')
        for vyzov in ('FC.pyatno_kadra(', 'FC.itog_vidov(', 'FC.pravila()'):
            self.assertEqual(s.count(vyzov), 1, vyzov)
        self.assertIn('v_fc', s[s.index('OK.itog_vorot('):s.index('OK.itog_vorot(') + 200])


class Pravila(unittest.TestCase):
    def test_v_kode_net_nomerov_tovarov(self):
        import re
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'fasad_celikom.py'), encoding='utf-8').read()
        self.assertIsNone(re.search(r"\bn\d{1,3}\b", src))

    def test_json_polnyj(self):
        for razdel, klyuchi in (('pokrytie', ('roli', 'kusok_min_tekselej', 'pokrytie_min', 'ostrov_min_tekselej', 'ostrov_pokrytie_min')),
                                ('sosedi', ('min_tekselej', 'shum_de', 'dolya_max')),
                                ('volokno', ('sigma_px', 'kraj_px', 'min_tekselej', 'sigma_otnoshenie_min', 'korrelyaciya_min', 'ugol_max_grad', 'koherentnost_min', 'sigma_do_min')),
                                ('pyatno_kadra', ('roli', 'detal_min_px', 'kraj_px', 'izmen_de', 'ne_izmen_otnoshenie', 'tronuto_otnoshenie', 'tipichnoe_percentil', 'sglazhivanie_px', 'kontrast_de', 'ploshchad_min_px', 'otkrytie_px', 'vidov_min'))):
            for k in klyuchi:
                self.assertIn(k, PR[razdel], '%s.%s' % (razdel, k))


if __name__ == '__main__':
    unittest.main()
