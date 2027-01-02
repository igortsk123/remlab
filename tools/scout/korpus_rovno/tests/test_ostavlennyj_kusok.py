"""Z3923 (p17): тесты ostavlennyj_kusok.py — вторая проверка «оставленный кусок» (Астра №9 п.1) на выдуманных кадрах (numpy/scipy/cv2; ни GLB, ни пака, ни сети).
Запуск: python -m pytest tools/scout/korpus_rovno/tests -q -p no:cacheprovider · номеров товаров нет, только цвета, маски, числа.
Кадры: тело — однотонная плоскость на белом фоне; «до» — цвет C0 везде; «после» — изменённая плоскость C1 и «оставленный кусок» прежнего цвета C0."""
import json
import os
import sys
import unittest

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
import remlab_tmp  # noqa: E402
import detektor_kadry as DK  # noqa: E402
import ostavlennyj_kusok as OK  # noqa: E402
import zashchita as Z  # noqa: E402
from cvet import de00  # noqa: E402

remlab_tmp.use('test_ostavlennyj_kusok')

C0 = (200, 190, 170)      # прежний цвет
C1 = (180, 171, 153)      # новый: темнее, ΔE00 заметно больше 2
C1_SVETLEE = (214, 204, 184)   # новый: светлее


def kadr(cvet, h=200, w=200, telo=(20, 180, 20, 180)):
    a = np.full((h, w, 3), 255, np.uint8)
    y0, y1, x0, x1 = telo
    a[y0:y1, x0:x1] = cvet
    return a


def para(novyj, kusok=(60, 90, 60, 90), tsvet_kuska=C0):
    """(до, после): плоскость перекрашена в novyj, прямоугольник kusok остался tsvet_kuska"""
    do = kadr(C0)
    posle = kadr(novyj)
    y0, y1, x0, x1 = kusok
    posle[y0:y1, x0:x1] = tsvet_kuska
    return do, posle


def de_serye(a, b):
    """ΔE00 двух серых (g,g,g) тем же путём, каким считает проверка"""
    return float(de00(OK._lab(np.full((1, 1, 3), a, np.uint8))[0], OK._lab(np.full((1, 1, 3), b, np.uint8))[0])[0])


class Pyatno(unittest.TestCase):
    def test_svetlyj_ostatok_FAIL(self):
        do, posle = para(C1)
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'FAIL', r)
        self.assertGreaterEqual(r['de'], OK.PYATNO_DE)
        self.assertEqual(r['ploshchad'], 900)

    def test_temnyj_ostatok_FAIL(self):
        do, posle = para(C1_SVETLEE)
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'FAIL', r)

    def test_obe_storony_granicy_pyatno_pokrashennoe_v_neizmenennom(self):      # малый ПОКРАШЕННЫЙ кусок посреди НЕтронутой плоскости — тоже пятно
        do = kadr(C0)
        posle = kadr(C0)
        posle[60:90, 60:90] = C1
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'FAIL', r)

    def test_ploskost_pokrashena_celikom_chisto(self):
        r = OK.pyatna_kadra(kadr(C0), kadr(C1), de00)
        self.assertEqual(r['itog'], 'ok', r)
        self.assertEqual(r['par'], 0)

    def test_ten_ne_FAIL(self):      # левая часть в тени уже «до» (ΔE00 между частями ≫ 3): граница была до покраски, кусок остался нетронутым — это не пятно
        do = kadr(C0)
        do[20:180, 20:100] = (120, 114, 104)
        posle = do.copy()
        posle[20:180, 100:180] = C1
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'ok', r)
        self.assertGreaterEqual(r['par'], 1)      # пара сравнивалась и была отвергнута как «не та же плоскость», а не пропущена

    def test_shov_ne_FAIL(self):      # нить 3 px нетронутого посреди перекрашенной плоскости — шов, не область
        do = kadr(C0)
        posle = kadr(C1)
        posle[20:180, 98:101] = C0
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'ok', r)

    def test_rvanyj_kraj_ne_FAIL(self):      # рваная кайма нетронутого вдоль внешнего края (≤ 4 px) — не область
        do = kadr(C0)
        posle = kadr(C1)
        posle[20:180, 20:24] = C0
        posle[20:24, 20:180] = C0
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'ok', r)

    def test_furnitura_mala_ne_FAIL(self):      # ручка 12×12 другого цвета, не тронута покраской — мала
        do = kadr(C0)
        do[60:72, 60:72] = (40, 40, 40)
        posle = kadr(C1)
        posle[60:72, 60:72] = (40, 40, 40)
        self.assertEqual(OK.pyatna_kadra(do, posle, de00)['itog'], 'ok')

    def test_furnitura_krupnaya_ne_FAIL(self):      # металл 30×30 другого тона уже «до», защита его не тронула — граница была до покраски
        do = kadr(C0)
        do[60:90, 60:90] = (70, 70, 72)
        posle = kadr(C1)
        posle[60:90, 60:90] = (70, 70, 72)
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'ok', r)
        self.assertGreaterEqual(r['par'], 1)

    def test_fon_ne_schitaetsya_oblastyu(self):      # белый фон вокруг тела не «оставленный кусок»
        r = OK.pyatna_kadra(kadr(C0), kadr(C1), de00)
        self.assertEqual(r['itog'], 'ok')


class Granicy(unittest.TestCase):
    def test_granica_de_dva(self):      # ΔE00 ровно на пороге 2,0: ниже — не пятно, не ниже — пятно (серые считаются тем же путём, что проверка)
        base = 180
        nizh = vyshe = None
        for g in range(base - 1, 0, -1):
            d = de_serye(base, g)
            if d >= OK.PYATNO_DE:
                vyshe, nizh = g, g + 1
                break
        self.assertIsNotNone(vyshe)
        self.assertLess(de_serye(base, nizh), OK.PYATNO_DE)
        self.assertGreater(de_serye(base, nizh), OK.IZM_DE)      # иначе «после» не отличалось бы от «до» и кадр был бы «нечего проверять»
        self.assertGreaterEqual(de_serye(base, vyshe), OK.PYATNO_DE)
        for g, ozhid in ((nizh, 'ok'), (vyshe, 'FAIL')):
            do = np.full((200, 200, 3), 255, np.uint8)
            do[20:180, 20:180] = base
            posle = do.copy()
            posle[20:180, 20:180] = g
            posle[60:90, 60:90] = base
            r = OK.pyatna_kadra(do, posle, de00)
            self.assertEqual(r['itog'], ozhid, (g, r))

    def test_ploshchad_chetyresta(self):      # кусок 20×20 = 400 px — пятно, 19×21 = 399 — нет
        for kusok, ozhid in (((60, 80, 60, 80), 'FAIL'), ((60, 79, 60, 81), 'ok')):
            do, posle = para(C1, kusok=kusok)
            r = OK.pyatna_kadra(do, posle, de00)
            self.assertEqual(r['itog'], ozhid, (kusok, r))
        do, posle = para(C1, kusok=(60, 80, 60, 80))
        self.assertEqual(OK.pyatna_kadra(do, posle, de00)['ploshchad'], 400)

    def test_konstanty_po_reshenyu_astry(self):
        self.assertEqual(OK.PYATNO_DE, 2.0)
        self.assertEqual(OK.PLOSHCHAD_MIN, 400)
        self.assertEqual(Z.SHOV_DLINA, 30)      # проверка границ 30 px остаётся

    def test_nechego_krasit_unknown(self):      # ничего не изменилось — «нечего красить» успехом не считается
        r = OK.pyatna_kadra(kadr(C0), kadr(C0), de00)
        self.assertEqual(r['itog'], 'UNKNOWN', r)
        self.assertEqual(r['izmeneno'], 0)

    def test_izmeneno_menshe_chetyrehsot_unknown(self):
        do = kadr(C0)
        posle = kadr(C0)
        posle[60:80, 60:79] = C1      # 380 px
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'UNKNOWN', r)
        self.assertEqual(r['izmeneno'], 380)

    def test_raznye_razmery_unknown(self):
        self.assertEqual(OK.pyatna_kadra(kadr(C0, 200, 200), kadr(C1, 200, 210), de00)['itog'], 'UNKNOWN')

    def test_ignor_ubiraet_oblast(self):      # маска «не смотреть» (как фон в детекторе границ) выбрасывает кусок
        do, posle = para(C1)
        ign = np.zeros(do.shape[:2], bool)
        ign[60:90, 60:90] = True
        self.assertEqual(OK.pyatna_kadra(do, posle, de00, ignor=ign)['itog'], 'ok')


class Myagkij(unittest.TestCase):
    """Случай n22: граница куска не ступенька, а плавный переход на 5 px — шаг между соседними px 0,5, склейка по соседям через неё перепрыгивает."""

    def _kadry(self, g, vys=(60, 100), shir=(60, 100), rampa=5):
        do = np.full((200, 200, 3), 255, np.uint8)
        do[20:180, 20:180] = 180
        m = np.zeros((200, 200), np.float32)
        m[vys[0]:vys[1], shir[0]:shir[1]] = 1.0
        k = np.ones(rampa, np.float32) / rampa
        for ax in (0, 1):
            m = np.apply_along_axis(lambda r: np.convolve(r, k, mode='same'), ax, m)
        posle = do.copy()
        znach = np.round(g + (180 - g) * m).astype(np.uint8)
        posle[20:180, 20:180] = znach[20:180, 20:180, None]
        return do, posle

    def test_myagkaya_stupenka_FAIL(self):
        g = next(x for x in range(179, 0, -1) if 2.4 <= de_serye(180, x) <= 3.0)
        do, posle = self._kadry(g)
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'FAIL', r)

    def test_plavnyj_gradient_plity_ne_FAIL(self):      # по плите свет плавно темнеет (180→150 на 160 px, ΔE00 около 10 всего) — это не пятно: по соседним px шаг ≈ 0,07
        do = np.full((200, 200, 3), 255, np.uint8)
        do[20:180, 20:180] = 180
        posle = do.copy()
        gr = np.linspace(180, 150, 160).round().astype(np.uint8)
        posle[20:180, 20:180] = gr[None, :, None]
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'ok', r)

    def test_dva_pyatna_berem_hudshee(self):      # слабое пятно (ΔE00 ≈ 1,5: не пятно) и сильное (≈ 3): итог FAIL по сильному, а не по тому, что попалось первым
        ploskost = 160
        slabyj = next(x for x in range(ploskost + 1, 255) if 1.3 <= de_serye(ploskost, x) <= 1.7)
        silnyj = next(x for x in range(ploskost + 1, 255) if 3.0 <= de_serye(ploskost, x) <= 3.6)
        do = np.full((200, 200, 3), 255, np.uint8)
        do[20:180, 20:180] = 180
        posle = do.copy()
        posle[20:180, 20:180] = ploskost
        posle[40:70, 40:70] = slabyj       # слабый кусок
        posle[120:150, 120:150] = silnyj   # сильный кусок
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertGreaterEqual(r['par'], 2, r)
        self.assertEqual(r['itog'], 'FAIL', r)


class Oblasti(unittest.TestCase):
    """Поиск областей напрямую: склейка по соседям, доращивание краёв, полоса у границы (мутанты SHAG_DE, DOROST_PX, POLOSA_MIN)."""

    def test_kusok_dvadtsat_na_dvadtsat_rovno_chetyresta_px(self):      # край области режется на 2 px (сила края на 4 px), медиана срезает углы: точные 400 возвращает только доращивание
        posle = np.full((120, 120, 3), 255, np.uint8)
        posle[50:70, 50:70] = C0
        tel = np.any(posle != 255, axis=2)
        lab, ids = OK.oblasti(posle, tel, de00)
        self.assertEqual(len(ids), 1, ids)
        self.assertEqual(int((lab == ids[0]).sum()), 400)

    def test_shum_v_odin_px_ne_skleivaetsya_v_oblast(self):      # столбцы 1 px через один с ΔE00 между соседями от 0,85 до 2 (> SHAG_DE 0,8, но по масштабу 4 px разницы нет): это шум, а не одна плоскость
        g = next(x for x in range(179, 0, -1) if 0.85 <= de_serye(180, x) <= 2.0)
        posle = np.full((120, 120, 3), 255, np.uint8)
        polosy = np.where(np.arange(100) % 2 == 0, 180, g).astype(np.uint8)
        posle[10:110, 10:110] = polosy[None, :, None]
        tel = np.any(posle != 255, axis=2)
        lab, ids = OK.oblasti(posle, tel, de00)
        self.assertEqual(ids, [], 'шум 1 px склеен в область')

    def _dve_oblasti(self, smeshenie):      # две плиты 40×40; вторая сдвинута по диагонали на `smeshenie` px — чем больше, тем короче общая граница
        lab = np.zeros((160, 160), np.int32)
        lab[20:60, 20:60] = 1
        lab[60 - smeshenie:100 - smeshenie, 60:100] = 2
        do = np.full((160, 160, 3), 200, np.uint8)
        posle = do.copy()
        posle[lab == 2] = 160
        return do, posle, lab

    def test_sosedstvo_po_uglu_ne_para(self):      # плиты касаются в одной точке: полоса у границы у каждой < POLOSA_MIN px, сравнивать нечего
        do, posle, lab = self._dve_oblasti(0)
        self.assertEqual(OK.pary_oblastej(do, posle, de00, lab, [1, 2]), [])

    def test_sosedstvo_po_storone_para(self):      # контроль к прошлому: общая граница 40 px — пара есть, полоса ≥ POLOSA_MIN
        do, posle, lab = self._dve_oblasti(40)
        pary = OK.pary_oblastej(do, posle, de00, lab, [1, 2])
        self.assertEqual(len(pary), 1, pary)
        self.assertGreaterEqual(min(pary[0]['polosa_i'], pary[0]['polosa_n']), OK.POLOSA_MIN)


def kadry_prirost(y, x, plita_do=180, plita_po=150):
    """до: плита plita_do, вставка 30×30 серого y (контраст «до» = de_serye(plita_do, y)); после: плита plita_po, вставка серого x (контраст «после» = de_serye(plita_po, x))"""
    do = np.full((200, 200, 3), 255, np.uint8)
    do[20:180, 20:180] = plita_do
    do[60:90, 60:90] = y
    posle = np.full((200, 200, 3), 255, np.uint8)
    posle[20:180, 20:180] = plita_po
    posle[60:90, 60:90] = x
    return do, posle


def kadry_polosa(shirina, a=180, b=None, dlina=6):
    """«после»: левый блок серого a, справа блок серого b, между ними полоса `shirina` px линейного перехода; «до» — всё a. lab: 1 левый, 2 правый, 0 полоса"""
    b = b if b is not None else next(g for g in range(a - 1, 0, -1) if de_serye(a, g) >= 2.6)
    do = np.full((200, 200, 3), 255, np.uint8)
    do[20:180, 20:180] = a
    posle = do.copy()
    lab = np.zeros((200, 200), np.int32)
    x1 = 100
    posle[20:180, 20:x1] = a
    lab[20:180, 20:x1] = 1
    for k in range(shirina):
        posle[20:180, x1 + k] = round(a + (b - a) * (k + 1) / (shirina + 1))
    x2 = x1 + shirina
    posle[20:180, x2:180] = b
    lab[20:180, x2:180] = 2
    return do, posle, lab


class Prirost(unittest.TestCase):
    """Астра №11 §4.1 (Z4253): FAIL только при приросте ΔE00 ≥ 1,0 — контраст, бывший до правки, пятном не считается."""

    def test_kontrast_byl_do_pravki_ne_FAIL(self):      # «до» у вставки уже ΔE00 ≈ 1,9 к плите, «после» ≈ 2,4: прирост ~0,5 < 1,0 — старый перепад света, не оставленный кусок
        y = next(g for g in range(179, 0, -1) if 1.8 <= de_serye(180, g) <= 2.0)
        x = next(g for g in range(151, 255) if 2.3 <= de_serye(150, g) <= 2.6)
        do, posle = kadry_prirost(y, x)
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'ok', r)
        self.assertLess(r['priros'], OK.PRIROST_DE, r)
        self.assertGreaterEqual(r['de'], OK.PYATNO_DE, r)      # старое правило (только ΔE00 ≥ 2,0) здесь дало бы FAIL
        self.assertIn('прирост', r['primechanie'])

    def test_granica_prirosta_odin(self):      # прирост = de_po − de_do: чуть ниже 1,0 — ok, чуть выше — FAIL (серые считаются тем же путём, что проверка)
        x = next(g for g in range(151, 255) if 2.5 <= de_serye(150, g) <= 2.9)
        de_po = de_serye(150, x)
        nizh = vyshe = None
        for y in range(179, 0, -1):
            d = de_serye(180, y)
            if d > 2.9:
                break
            if de_po - d >= OK.PRIROST_DE and vyshe is None:
                vyshe = y      # тут прирост ещё ≥ 1,0; идём дальше, пока не станет меньше
            if de_po - d < OK.PRIROST_DE:
                nizh = y
                break
        self.assertIsNotNone(nizh)
        self.assertIsNotNone(vyshe)
        self.assertLess(de_po - de_serye(180, nizh), OK.PRIROST_DE)
        self.assertGreaterEqual(de_po - de_serye(180, vyshe), OK.PRIROST_DE)
        for y, ozhid in ((nizh, 'ok'), (vyshe, 'FAIL')):
            do, posle = kadry_prirost(y, x)
            r = OK.pyatna_kadra(do, posle, de00)
            self.assertEqual(r['itog'], ozhid, (y, r))

    def test_prirost_vydan_v_rezultate(self):      # чистый оставленный кусок: «до» контраста нет → прирост = ΔE00 после
        do, posle = para(C1)
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'FAIL', r)
        self.assertAlmostEqual(r['priros'], r['de'], delta=0.05)
        self.assertLessEqual(r['shirina'], OK.SHIRINA_MAX_PX)

    def test_konstanty_astry_11(self):
        self.assertEqual(OK.PRIROST_DE, 1.0)
        self.assertEqual(OK.SHIRINA_MAX_PX, 6.0)
        self.assertEqual(OK.PYATNO_DE, 2.0)
        self.assertEqual(OK.PLOSHCHAD_MIN, 400)


class Stupenka(unittest.TestCase):
    """Ширина перехода (10–90 % подъёма цвета поперёк границы) ≤ 6 px — ступенька; шире — плавный переход, не пятно."""

    def _shirina(self, sh):
        do, posle, lab = kadry_polosa(sh)
        pary = OK.pary_oblastej(do, posle, de00, lab, [1, 2])
        self.assertEqual(len(pary), 1, pary)
        return pary[0]

    def _pryamo(self, sh):      # ширина самой функцией профиля, без отбора пар по полосе у границы
        do, posle, lab = kadry_polosa(sh)
        ri, rn = lab == 1, lab == 2
        lp = OK._lab(posle)
        telo = np.zeros(lab.shape, bool)
        telo[20:180, 20:180] = True
        return OK.shirina_perekhoda(lp, ri, rn, np.median(lp[ri], axis=0), np.median(lp[rn], axis=0), telo & ~ri & ~rn)

    def test_rezkaya_stupenka_shirina_odin(self):
        p = self._shirina(0)
        self.assertEqual(p['shirina'], 1.0, p)

    def test_shirina_rastet_s_polosoj(self):      # линейный переход на k px: 10–90 % ≈ 0,8·(k+1) px
        for k in (1, 3, 5, 7):      # полоса у границы POLOSA_PX = 8: при зазоре > 8 px пары нет вовсе, шире меряем самой функцией (ниже)
            p = self._shirina(k)
            self.assertAlmostEqual(p['shirina'], 0.8 * (k + 1), delta=1.3, msg=(k, p))

    def test_shirina_ne_schitaetsya_bez_prirosta(self):      # контраст был и до правки (прирост 0) — ширина не считается, незачем
        do = np.full((200, 200, 3), 255, np.uint8)
        do[20:180, 20:100] = 180
        b = next(g for g in range(179, 0, -1) if 2.3 <= de_serye(180, g) <= 2.8)
        do[20:180, 100:180] = b
        lab = np.zeros((200, 200), np.int32)
        lab[20:180, 20:100] = 1
        lab[20:180, 100:180] = 2
        p = OK.pary_oblastej(do, do.copy(), de00, lab, [1, 2])[0]
        self.assertAlmostEqual(p['priros'], 0.0, places=6)
        self.assertIsNone(p['shirina'])

    def test_shirokij_pereshod_ne_FAIL(self):      # вставка, край которой плавный на ~12 px (шире 6 px): свет/градиент, не оставленный кусок
        g = next(x for x in range(179, 0, -1) if 2.6 <= de_serye(180, x) <= 3.0)
        do, posle = Myagkij()._kadry(g, rampa=13)
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'ok', r)

    def test_uzkij_pereshod_FAIL(self):      # тот же кадр с краем 3 px — ступенька
        g = next(x for x in range(179, 0, -1) if 2.6 <= de_serye(180, x) <= 3.0)
        do, posle = Myagkij()._kadry(g, rampa=3)
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'FAIL', r)
        self.assertLessEqual(r['shirina'], OK.SHIRINA_MAX_PX)

    def test_granica_shirina_shest(self):      # ширина 6 px — ещё пятно, больше — нет: граница перехода по самой функции профиля
        uzko = self._shirina(5)['shirina']      # ≈ 4,8
        shiroko = self._pryamo(15)              # ≈ 12,8
        self.assertLessEqual(uzko, OK.SHIRINA_MAX_PX)
        self.assertGreater(shiroko, OK.SHIRINA_MAX_PX)

    def test_dlinnyj_gradient_bez_granicy_neizmerim(self):      # переход шире окна профиля: inf, а не ошибка и не «ступенька»
        do, posle, lab = kadry_polosa(40)
        ri = lab == 1
        rn = lab == 2
        lp = OK._lab(posle)
        mi, mn = lp[ri].mean(axis=0), lp[rn].mean(axis=0)
        telo = np.zeros(lab.shape, bool)
        telo[20:180, 20:180] = True
        w = OK.shirina_perekhoda(lp, ri, rn, mi, mn, telo & ~ri & ~rn)
        self.assertTrue(w is None or w == float('inf') or w > OK.SHIRINA_MAX_PX, w)


def profil_lab(tcols, telo_rows=None, telo=True, rn_s=None):
    """Lab-кадр 60×40 для shirina_perekhoda напрямую: область i — колонки 0…9 (t = 0), переход — колонки 10…, затем область n (t = 1); L = 50 + 10·t.
    tcols — t по колонкам перехода (x = 1, 2, …); telo_rows — только эти строки перехода считаются телом; telo=False — переход не тело (дыра/фон)."""
    H, W = 60, 40
    n = len(tcols)
    ri = np.zeros((H, W), bool)
    ri[:, :10] = True
    rn = np.zeros((H, W), bool)
    rn[:, 10 + n:] = True
    lp = np.zeros((H, W, 3), float)
    lp[..., 0] = 60.0
    lp[ri, 0] = 50.0
    for k, t in enumerate(tcols):
        lp[:, 10 + k, 0] = 50.0 + 10.0 * t
    tl = np.zeros((H, W), bool)
    if telo:
        tl[:, 10:10 + n] = True
        if telo_rows is not None:
            tl[:, 10:10 + n] = False
            tl[list(telo_rows), 10:10 + n] = True
    return lp, ri, rn, np.array([50.0, 0, 0]), np.array([60.0, 0, 0]), tl


class ProfilPryamo(unittest.TestCase):
    """shirina_perekhoda на точно заданных профилях Lab (мутанты: обрезка 0…1, ячейки с < 3 px, «не тело» в профиле)."""

    def test_vybros_za_granicu_obrezaetsya(self):      # t = 0,05 / 0,5 / 1,3 / 1,0: без обрезки до 1 уровень 90 % пересекался бы раньше (ширина 1,39 вместо 1,69)
        lp, ri, rn, mi, mn, tl = profil_lab([0.05, 0.5, 1.3, 1.0])
        self.assertAlmostEqual(OK.shirina_perekhoda(lp, ri, rn, mi, mn, tl), 1.689, places=2)

    def test_yachejka_menee_treh_px_ne_schitaetsya(self):      # в переходе только 2 px тела (t = 0 — выброс): ячейки x = 1, 2 пустые, профиль идёт от x = 0 сразу к x = 3 → ширина 2,4
        lp, ri, rn, mi, mn, tl = profil_lab([0.0, 0.0], telo_rows=(30, 31))
        self.assertAlmostEqual(OK.shirina_perekhoda(lp, ri, rn, mi, mn, tl), 2.4, places=2)
        self.assertEqual(OK.PROFIL_MIN_PX, 3)

    def test_ne_telo_v_profil_ne_popadaet(self):      # переход — дыра (фон, L намного выше): без тела ячеек нет, ширина = 0,8 · 5 = 4,0; если бы фон считался — 1,0
        lp, ri, rn, mi, mn, tl = profil_lab([5.0, 5.0, 5.0, 5.0], telo=False)
        self.assertAlmostEqual(OK.shirina_perekhoda(lp, ri, rn, mi, mn, tl), 4.0, places=2)

    def test_ploskij_otrezok_neizmerim(self):
        lp, ri, rn, mi, mn, tl = profil_lab([0.5])
        self.assertIsNone(OK.shirina_perekhoda(lp, ri, rn, mi, mi, tl))


class StaryeGranicy(unittest.TestCase):
    """Пары, у которых контраст был и до правки (≥ 3,0), — не эта мера, даже если правка его усилила на ≥ 1,0; фон между плитами в профиль не входит."""

    def test_staraya_granica_usilena_ne_FAIL(self):      # в «до» правая половина уже темнее на ΔE00 ≈ 3,4 (тень/другой материал), правка довела до ≈ 4,8: прирост ≥ 1,0, ступенька резкая — но граница старая (R11–R13)
        gd = next(g for g in range(179, 0, -1) if 3.2 <= de_serye(180, g) <= 3.6)
        gp = next(g for g in range(gd - 1, 0, -1) if de_serye(180, g) >= de_serye(180, gd) + 1.3)
        do = np.full((200, 200, 3), 255, np.uint8)
        do[20:180, 20:100] = 180
        do[20:180, 100:180] = gd
        posle = do.copy()
        posle[20:180, 100:180] = gp
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'ok', r)
        self.assertGreaterEqual(r['par'], 1, r)

    def test_malyj_de_posle_shirina_ne_schitaetsya(self):      # ΔE00 после ≈ 1,5 (< 2,0) при нулевом контрасте «до»: прирост ≥ 1,0, но пятна нет; ширина не мерилась
        x = next(g for g in range(151, 255) if 1.3 <= de_serye(150, g) <= 1.8)
        do, posle = kadry_prirost(180, x)
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'ok', r)
        self.assertGreaterEqual(r['par'], 1, r)
        self.assertIsNone(r['shirina'], r)
        self.assertIn('ΔE00 после', r['primechanie'])

    def _dve_plity(self, zazor):      # две плиты одного цвета «до»; «после» правая перекрашена; между ними белый зазор zazor px (не тело)
        do = np.full((200, 200, 3), 255, np.uint8)
        do[20:180, 20:90] = 180
        do[20:180, 90 + zazor:160 + zazor] = 180
        posle = do.copy()
        b = next(g for g in range(179, 0, -1) if de_serye(180, g) >= 2.8)
        posle[20:180, 90 + zazor:160 + zazor] = b
        return do, posle

    def test_belyj_zazor_semi_px_pereshod_shirokij_ne_FAIL(self):      # переход через белый зазор 7 px: ширина 0,8 · 8 = 6,4 > 6 — не ступенька (фон в профиль не входит; если входит — 1,0 и FAIL)
        r = OK.pyatna_kadra(*self._dve_plity(7), de00)
        self.assertEqual(r['itog'], 'ok', r)
        self.assertGreater(r['shirina'], OK.SHIRINA_MAX_PX, r)
        self.assertGreaterEqual(r['par'], 1, r)

    def test_belyj_zazor_dva_px_FAIL(self):      # тот же кадр с зазором 2 px: ширина 0,8 · 3 = 2,4 ≤ 6 — ступенька
        r = OK.pyatna_kadra(*self._dve_plity(2), de00)
        self.assertEqual(r['itog'], 'FAIL', r)
        self.assertLessEqual(r['shirina'], OK.SHIRINA_MAX_PX, r)


class Vorota(unittest.TestCase):
    def test_vse_shest_ok(self):
        self.assertEqual(OK.vidy_pyatno({v: {'itog': 'ok'} for v in OK.VIDY}), ('ok', [], []))

    def test_fail_vazhnee_nehvatki(self):
        r = {v: {'itog': 'ok'} for v in OK.VIDY}
        r['pk2'] = {'itog': 'FAIL'}
        del r['tel3']
        self.assertEqual(OK.vidy_pyatno(r), ('FAIL', ['pk2'], ['tel3']))

    def test_vid_bez_dannyh_unknown_ne_chisto(self):
        r = {v: {'itog': 'ok'} for v in OK.VIDY}
        r['tel1'] = {'itog': 'UNKNOWN'}
        self.assertEqual(OK.vidy_pyatno(r), ('UNKNOWN', [], ['tel1']))
        self.assertEqual(OK.vidy_pyatno({})[0], 'UNKNOWN')
        self.assertEqual(OK.vidy_pyatno(None)[0], 'UNKNOWN')

    def test_itog_vorot_hudshij(self):
        self.assertEqual(OK.itog_vorot('ok', 'ok'), 'ok')
        self.assertEqual(OK.itog_vorot('ok', 'UNKNOWN'), 'UNKNOWN')
        self.assertEqual(OK.itog_vorot('UNKNOWN', 'FAIL'), 'FAIL')
        self.assertEqual(OK.itog_vorot('FAIL', 'ok'), 'FAIL')
        self.assertEqual(OK.itog_vorot(), 'UNKNOWN')


class Detektor(unittest.TestCase):
    """detektor_kadry.py целиком: файлы кадров → таблица; граница 30 px чистая, а пятно — FAIL (то, чего Z3866 не ловила)."""

    def _zapisat(self, papka, nid, do, posle, vidy=None):
        for v in (vidy or OK.VIDY):
            Image.fromarray(do).save('%s/%s-do-%s.png' % (papka, nid, v))
            Image.fromarray(posle).save('%s/%s-posle-%s.png' % (papka, nid, v))

    def _prognat(self, papka, nid):
        vyh = os.path.join(papka, 'itog.tsv')
        argv = sys.argv
        sys.argv = ['detektor_kadry.py', papka, vyh, nid]
        try:
            import contextlib
            import io
            with contextlib.redirect_stdout(io.StringIO()):
                DK.main()
        finally:
            sys.argv = argv
        with open(vyh, encoding='utf-8') as f:
            return [x.rstrip('\n').split('\t') for x in f.readlines()[1:]]

    def test_pyatno_lovitsya_granica_30_chistaya(self):
        import tempfile
        g = next(x for x in range(179, 0, -1) if 2.2 <= de_serye(180, x) <= 2.8)      # ΔE00 ≈ 2,2–2,8: как у n22 (2,17): ниже GRANICA_DE = 3 — детектор границ 30 px ничего не видит
        with tempfile.TemporaryDirectory() as d:
            do = np.full((200, 200, 3), 255, np.uint8)
            do[20:180, 20:180] = 180
            posle = do.copy()
            posle[20:180, 20:180] = g
            posle[60:90, 60:90] = 180      # оставленный кусок 30×30 прежнего цвета
            self._zapisat(d, 'nA', do, posle)
            t = self._prognat(d, 'nA')
            itog = {r[1]: r for r in t}
            self.assertEqual(itog['ИТОГ границы 30 px'][2], 'chisto')      # Z3866 его пропускала
            self.assertEqual(itog['ИТОГ пятно'][2], 'FAIL')
            self.assertEqual(itog['ИТОГ'][2], 'FAIL')
            self.assertIn('pk1 пятно', itog)

    def test_prozrachnyj_fon_rgba_ne_telo(self):      # кадры тура — RGBA, фон альфа 0 с цветом (0,0,0): фон не должен стать «чёрным телом» (ошибка первого прогона: ΔE00 65 с фоном)
        import tempfile
        g = next(x for x in range(179, 0, -1) if 2.2 <= de_serye(180, x) <= 2.8)
        with tempfile.TemporaryDirectory() as d:
            do = np.zeros((200, 200, 4), np.uint8)
            do[20:180, 20:180, :3] = 180
            do[20:180, 20:180, 3] = 255
            posle = do.copy()
            posle[20:180, 20:180, :3] = g
            posle[60:90, 60:90, :3] = 180
            for v in OK.VIDY:
                Image.fromarray(do, 'RGBA').save('%s/nR-do-%s.png' % (d, v))
                Image.fromarray(posle, 'RGBA').save('%s/nR-posle-%s.png' % (d, v))
            b = DK.na_belom('%s/nR-do-pk1.png' % d)
            self.assertEqual(tuple(b[0, 0]), (255, 255, 255))      # прозрачное стало белым
            self.assertEqual(tuple(b[100, 100]), (180, 180, 180))
            t = {r[1]: r for r in self._prognat(d, 'nR')}
            self.assertEqual(t['pk1 пятно'][2], 'FAIL', t['pk1 пятно'])
            self.assertEqual(t['ИТОГ пятно'][2], 'FAIL')

    def test_chistaya_pokraska_chisto(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self._zapisat(d, 'nB', kadr(C0), kadr(C1))
            t = {r[1]: r for r in self._prognat(d, 'nB')}
            self.assertEqual(t['ИТОГ'][2], 'chisto')

    def test_net_kadrov_unknown(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self._zapisat(d, 'nC', kadr(C0), kadr(C1), vidy=('pk1', 'pk2', 'pk3', 'tel1', 'tel2'))      # tel3 нет
            t = {r[1]: r for r in self._prognat(d, 'nC')}
            self.assertEqual(t['ИТОГ'][2], 'UNKNOWN')


POLKA = (70, 110, 20, 180)      # горизонтальная полка 40×160 на стойке (Z4337): целая деталь, перекрашена светлее


def kadry_polka(novyj=C1_SVETLEE):
    """(до, после, метки деталей): «до» — всё C0; «после» — полка (метка 1) перекрашена в novyj, стойка (метка 2, оба куска над и под полкой) осталась C0."""
    do = kadr(C0)
    posle = kadr(C0)
    y0, y1, x0, x1 = POLKA
    posle[y0:y1, x0:x1] = novyj
    det = np.zeros((200, 200), np.int32)
    det[20:180, 20:180] = 2
    det[y0:y1, x0:x1] = 1
    return do, posle, det


class CelayaDetal(unittest.TestCase):
    """Z4337 (решение ведущей v2 по ❓ r11): меньшая область = целая деталь паспорта — разный тон деталей, не заплата."""

    def test_bez_maski_polka_svetlee_FAIL_kak_ranshe(self):      # контроль к прошлому: без маски деталей поведение Z4253 прежнее
        do, posle, _ = kadry_polka()
        r = OK.pyatna_kadra(do, posle, de00)
        self.assertEqual(r['itog'], 'FAIL', r)

    def test_tselaya_polka_svetlee_ne_zaplata(self):
        do, posle, det = kadry_polka()
        r = OK.pyatna_kadra(do, posle, de00, detali=det)
        self.assertEqual(r['itog'], 'ok', r)
        self.assertEqual(r['celye_detali'], 2)      # полка граничит с двумя кусками стойки (над и под ней): две пары, обе — целая деталь
        self.assertIn('целая деталь', r['primechanie'])

    def test_tselaya_polka_temnee_tozhe_ne_zaplata(self):      # в обе стороны: светлее и темнее
        do, posle, det = kadry_polka(C1)
        r = OK.pyatna_kadra(do, posle, de00, detali=det)
        self.assertEqual(r['itog'], 'ok', r)

    def test_pyatno_na_polovine_stojki_zaplata(self):      # единственная деталь — стойка целиком; меньшая область — пятно на её доле: заплата
        do, posle = para(C1)
        det = np.zeros((200, 200), np.int32)
        det[20:180, 20:180] = 1
        r = OK.pyatna_kadra(do, posle, de00, detali=det)
        self.assertEqual(r['itog'], 'FAIL', r)
        self.assertEqual(r['celye_detali'], 0)

    def test_polovina_stojki_pokrashena_zaplata(self):      # левая половина детали C1, правая C0 — обе области по 50 % детали: не целая деталь
        do = kadr(C0)
        posle = kadr(C0)
        posle[20:180, 20:100] = C1_SVETLEE
        det = np.zeros((200, 200), np.int32)
        det[20:180, 20:180] = 1
        r = OK.pyatna_kadra(do, posle, de00, detali=det)
        self.assertEqual(r['itog'], 'FAIL', r)

    def test_polka_i_zaplata_na_stojke_zaplata_ostayotsya(self):      # полка перекрашена целиком (не заплата), а на стойке есть пятно цвета полки — итог FAIL по пятну
        do, posle, det = kadry_polka()
        posle[140:170, 100:130] = C1_SVETLEE
        r = OK.pyatna_kadra(do, posle, de00, detali=det)
        self.assertEqual(r['itog'], 'FAIL', r)

    def test_oblast_na_styke_dvuh_detalej_ne_tselaya(self):      # полка = метки 1 и 2 пополам (полка из двух деталей): область в одной детали лишь на 50 % — не целая деталь
        do, posle, det = kadry_polka()
        det[POLKA[0]:POLKA[1], 100:180] = 3
        r = OK.pyatna_kadra(do, posle, de00, detali=det)
        self.assertEqual(r['itog'], 'FAIL', r)

    def test_maska_drugogo_razmera_ne_dejstvuet(self):
        do, posle, det = kadry_polka()
        r = OK.pyatna_kadra(do, posle, de00, detali=det[:100])
        self.assertEqual(r['itog'], 'FAIL', r)

    def test_tselaya_detal_granica_doli_detali(self):      # область закрывает 95 % детали — целая; 80 % — нет (порог 0,9)
        det = np.zeros((100, 100), np.int32)
        det[10:30, 10:60] = 1        # деталь 20×50 = 1000 px
        m95 = np.zeros((100, 100), bool)
        m95[10:30, 10:60] = True
        m95[10:12, 10:35] = False      # минус 50 px = 95 %
        self.assertEqual(OK.tselaya_detal(m95, det), 1)
        m80 = np.zeros((100, 100), bool)
        m80[10:30, 10:50] = True       # 800 px = 80 %
        self.assertIsNone(OK.tselaya_detal(m80, det))

    def test_tselaya_detal_granica_doli_oblasti(self):      # область лишь на 85 % в детали (остальное — фон без метки) — не целая; на 95 % — целая
        det = np.zeros((100, 100), np.int32)
        det[10:30, 10:60] = 1
        m = np.zeros((100, 100), bool)
        m[10:30, 10:60] = True
        m[40:43, 10:60] = True         # +150 px вне детали: 1000 / 1150 = 87 %
        self.assertIsNone(OK.tselaya_detal(m, det))
        m2 = np.zeros((100, 100), bool)
        m2[10:30, 10:60] = True
        m2[40:42, 10:35] = True        # +50 px вне детали: 1000 / 1050 = 95 %
        self.assertEqual(OK.tselaya_detal(m2, det), 1)

    def test_tselaya_detal_bez_metok_none(self):
        m = np.zeros((50, 50), bool)
        m[5:25, 5:25] = True
        self.assertIsNone(OK.tselaya_detal(m, np.zeros((50, 50), np.int32)))
        self.assertIsNone(OK.tselaya_detal(np.ones((50, 50), bool), np.zeros((50, 50), np.int32)))      # вся кадровая область без метки — метка 0 деталью не считается
        self.assertIsNone(OK.tselaya_detal(np.zeros((50, 50), bool), np.ones((50, 50), np.int32)))

    def test_konstanty_z4337(self):
        self.assertEqual((OK.CELAYA_V_DETALI, OK.CELAYA_DETAL_V_OBLASTI), (0.9, 0.9))
        self.assertEqual((OK.FURN_DE, OK.FURN_MIN_PX), (3.0, 30))
        self.assertEqual(OK.ROLI_FURNITURY, ('furnitura',))


def kadry_furnitura(novyj_cvet=(245, 245, 245), razmer=14):
    """(до, после, метки, роли): держатель razmer×razmer на стойке (метка 3, роль furnitura) — «после» цвета novyj_cvet; стойка (метка 2) не тронута."""
    do = kadr(C0)
    posle = kadr(C0)
    posle[100:100 + razmer, 100:100 + razmer] = novyj_cvet
    det = np.zeros((200, 200), np.int32)
    det[20:180, 20:180] = 2
    det[100:100 + razmer, 100:100 + razmer] = 3
    return do, posle, det, {2: 'karkas', 3: 'furnitura'}


class Furnitura(unittest.TestCase):
    def test_derzhatel_stal_belym_cvet_smenen(self):
        do, posle, det, roli = kadry_furnitura()
        r = OK.furnitura_smenena(do, posle, de00, det, roli)
        self.assertTrue(r['smenena'], r)
        self.assertEqual(r['detali'][0]['metka'], 3)
        self.assertEqual(r['detali'][0]['px'], 196)
        self.assertGreaterEqual(r['detali'][0]['de'], OK.FURN_DE)

    def test_derzhatel_ne_tronut_cela(self):
        do, posle, det, roli = kadry_furnitura(C0)
        r = OK.furnitura_smenena(do, posle, de00, det, roli)
        self.assertIs(r['smenena'], False, r)

    def test_granica_furn_de(self):      # ΔE00 чуть ниже 3 — не сменён, чуть выше — сменён (серые считаются тем же путём, что в проверке)
        a, b_ok, b_smena = None, None, None
        for g in range(150, 255):
            d = de_serye(150, g)
            if d < OK.FURN_DE - 0.25:
                b_ok = g
            if d >= OK.FURN_DE + 0.05 and b_smena is None:
                b_smena = g
        do = np.full((200, 200, 3), 150, np.uint8)
        det = np.zeros((200, 200), np.int32)
        det[100:114, 100:114] = 3
        for g, ozhid in ((b_ok, False), (b_smena, True)):
            posle = do.copy()
            posle[100:114, 100:114] = g
            self.assertIs(OK.furnitura_smenena(do, posle, de00, det, {3: 'furnitura'})['smenena'], ozhid, (g, de_serye(150, g)))

    def test_mala_furnitura_ne_merim(self):      # 5×5 = 25 px < FURN_MIN_PX — None, не «цела»
        do, posle, det, roli = kadry_furnitura(razmer=5)
        self.assertIsNone(OK.furnitura_smenena(do, posle, de00, det, roli)['smenena'])

    def test_drugaya_rol_ne_furnitura(self):      # тот же белый кусок, но роль karkas — фурнитурой не считается
        do, posle, det, _ = kadry_furnitura()
        self.assertIsNone(OK.furnitura_smenena(do, posle, de00, det, {2: 'karkas', 3: 'karkas'})['smenena'])

    def test_bez_furnitury_none(self):
        do, posle, det, roli = kadry_furnitura()
        self.assertIsNone(OK.furnitura_smenena(do, posle, de00, det, {2: 'karkas'})['smenena'])
        self.assertIsNone(OK.furnitura_smenena(do, posle, de00, det, {})['smenena'])

    def test_dve_furnitury_odna_smenena(self):
        do, posle, det, roli = kadry_furnitura()
        det[150:170, 30:50] = 4      # вторая ручка 20×20, цвет не тронут
        roli = dict(roli)
        roli[4] = 'furnitura'
        r = OK.furnitura_smenena(do, posle, de00, det, roli)
        self.assertTrue(r['smenena'])
        self.assertEqual([(d['metka'], d['smenena']) for d in r['detali']], [(3, True), (4, False)])

    def test_maska_drugogo_razmera_none(self):
        do, posle, det, roli = kadry_furnitura()
        self.assertIsNone(OK.furnitura_smenena(do, posle, de00, det[:100], roli)['smenena'])


class DetektorDetali(unittest.TestCase):
    """detektor_kadry.py с маской деталей: файлы `nNN-detali-<вид>.png` + `nNN-detali.json`."""

    def _kadry(self, papka, nid, s_maskoj=True, json_tekst=None):
        do, posle, det = kadry_polka()
        posle[100:114, 100:114] = (245, 245, 245)      # держатель на стойке, в «после» белый
        roli = {1: 'list_tonkij', 2: 'karkas', 3: 'furnitura'}
        det[100:114, 100:114] = 3
        for v in OK.VIDY:
            Image.fromarray(do).save('%s/%s-do-%s.png' % (papka, nid, v))
            Image.fromarray(posle).save('%s/%s-posle-%s.png' % (papka, nid, v))
            if s_maskoj:
                Image.fromarray(det.astype(np.uint8), 'L').save('%s/%s-detali-%s.png' % (papka, nid, v))
        if s_maskoj:
            with open('%s/%s-detali.json' % (papka, nid), 'w', encoding='utf-8') as f:
                f.write(json_tekst if json_tekst is not None else json.dumps({'roli': {str(k): v for k, v in roli.items()}}))

    def _prognat(self, papka, nid):
        return {r[1]: r for r in Detektor._prognat(self, papka, nid)}

    def test_s_maskoj_polka_chisto_furnitura_smenena(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self._kadry(d, 'nF')
            t = self._prognat(d, 'nF')
            self.assertEqual(t['ИТОГ пятно'][2], 'chisto', t['ИТОГ пятно'])
            self.assertEqual(t['фурнитура: цвет сменён'][2], 'смена')
            self.assertEqual(t['pk1 фурнитура'][2], 'цвет сменён')
            self.assertIn('целая деталь', t['pk1 пятно'][5])

    def test_bez_maski_zaplata_kak_ranshe_furnitury_net(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self._kadry(d, 'nG', s_maskoj=False)
            t = self._prognat(d, 'nG')
            self.assertEqual(t['ИТОГ пятно'][2], 'FAIL')
            self.assertNotIn('pk1 фурнитура', t)
            self.assertFalse([k for k in t if k.startswith('фурнитура')])

    def test_bityj_json_kak_bez_maski(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self._kadry(d, 'nH', json_tekst='{не json')
            t = self._prognat(d, 'nH')
            self.assertEqual(t['ИТОГ пятно'][2], 'FAIL')

    def test_furnitura_ne_menyaet_itog_korpusa(self):      # фурнитура сменена, а корпус чист: ИТОГ — chisto (строка про фурнитуру — отдельная)
        import tempfile
        g = next(x for x in range(179, 0, -1) if 2.2 <= de_serye(180, x) <= 2.8)      # полка чуть темнее стойки: ΔE00 ниже порога границы 30 px, но выше порога пятна 2,0
        with tempfile.TemporaryDirectory() as d:
            do = np.full((200, 200, 3), 255, np.uint8)
            do[20:180, 20:180] = 180
            posle = do.copy()
            posle[70:110, 20:180] = g
            posle[100:106, 100:106] = 245      # держатель 6×6 = 36 px: белый, граница короче 30 px
            det = np.zeros((200, 200), np.uint8)
            det[20:180, 20:180] = 2
            det[70:110, 20:180] = 1
            det[100:106, 100:106] = 3
            for v in OK.VIDY:
                Image.fromarray(do).save('%s/nK-do-%s.png' % (d, v))
                Image.fromarray(posle).save('%s/nK-posle-%s.png' % (d, v))
                Image.fromarray(det, 'L').save('%s/nK-detali-%s.png' % (d, v))
            with open('%s/nK-detali.json' % d, 'w', encoding='utf-8') as f:
                json.dump({'roli': {'1': 'list_tonkij', '2': 'karkas', '3': 'furnitura'}}, f)
            t = self._prognat(d, 'nK')
            self.assertEqual(t['фурнитура: цвет сменён'][2], 'смена', t)
            self.assertEqual(t['ИТОГ границы 30 px'][2], 'chisto')
            self.assertEqual(t['ИТОГ пятно'][2], 'chisto', t['ИТОГ пятно'])
            self.assertEqual(t['ИТОГ'][2], 'chisto', t['ИТОГ'])

    def test_maska_detalej_chitaet_i_otkazyvaet(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self._kadry(d, 'nJ')
            m = DK.maska_detalej(d, 'nJ', 'pk1', (200, 200))
            self.assertEqual(m[1], {1: 'list_tonkij', 2: 'karkas', 3: 'furnitura'})
            self.assertEqual(int(m[0][80, 50]), 1)
            self.assertIsNone(DK.maska_detalej(d, 'nJ', 'pk1', (100, 100)))      # размер кадра другой
            self.assertIsNone(DK.maska_detalej(d, 'net', 'pk1', (200, 200)))      # файлов нет


def _kadry_v_papku(papka, nid, do, posle, masky=None, roli=None, json_tekst=None, vidy=None):
    """кадры «до»/«после» на все виды + (необязательно) маски деталей: masky — {вид: массив меток uint8}; roli — {метка: роль}"""
    for v in OK.VIDY:
        Image.fromarray(do).save('%s/%s-do-%s.png' % (papka, nid, v))
        Image.fromarray(posle).save('%s/%s-posle-%s.png' % (papka, nid, v))
    for v, m in (masky or {}).items():
        Image.fromarray(m.astype(np.uint8), 'L').save('%s/%s-detali-%s.png' % (papka, nid, v))
    if roli is not None or json_tekst is not None:
        with open('%s/%s-detali.json' % (papka, nid), 'w', encoding='utf-8') as fj:
            fj.write(json_tekst if json_tekst is not None else json.dumps({'roli': {str(k): v for k, v in roli.items()}}))


def _maska_polka(do_doli=1.0):
    """метки: стойка 2 на всём теле 160×160; доля тела в деталях do_doli — верхние строки тела (остальное — метка 0)"""
    det = np.zeros((200, 200), np.int32)
    k = int(round(160 * do_doli))
    det[20:20 + k, 20:180] = 2
    return det


class StrokaMaski(unittest.TestCase):
    """Z4337 круг 3: правило «целая деталь» не выключается молча — по товару строка «маска деталей» и слово в «ИТОГ пятно»."""

    def _t(self, **kw):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            do, posle, det = kadry_polka()
            _kadry_v_papku(d, 'nM', do, posle, **{k: (v(det) if callable(v) else v) for k, v in kw.items()})
            return {r[1]: r for r in Detektor._prognat(self, d, 'nM')}

    def test_net_faylov_stroka_net_i_pravilo_ne_dejstvovalo(self):
        t = self._t()
        self.assertEqual(t['маска деталей'][2], 'нет')
        self.assertIn('НЕ действовало', t['маска деталей'][5])
        self.assertIn('нет файлов', t['маска деталей'][5])
        self.assertIn('маска деталей: нет', t['ИТОГ пятно'][5])

    def test_razmer_maski_drugoj_ne_podoshla(self):
        t = self._t(masky=lambda det: {v: det[:100, :100] for v in OK.VIDY}, roli={1: 'list_tonkij', 2: 'karkas'})
        self.assertEqual(t['маска деталей'][2], 'не подошла')
        self.assertIn('размер маски 100x100 не равен размеру кадра 200x200', t['маска деталей'][5])
        self.assertIn('маска деталей: не подошла', t['ИТОГ пятно'][5])
        self.assertEqual(t['ИТОГ пятно'][2], 'FAIL')           # правило не действует — пятно считается как до Z4337

    def test_bityj_json_ne_podoshla(self):
        t = self._t(masky=lambda det: {v: det for v in OK.VIDY}, json_tekst='{не json')
        self.assertEqual(t['маска деталей'][2], 'не подошла')
        self.assertIn('не читаются', t['маска деталей'][5])

    def test_est_polnaya_maska_pravilo_dejstvovalo(self):
        t = self._t(masky=lambda det: {v: det for v in OK.VIDY}, roli={1: 'list_tonkij', 2: 'karkas'})
        self.assertEqual(t['маска деталей'][2], 'есть')
        self.assertIn('действовало на всех измеренных видах (6)', t['маска деталей'][5])
        self.assertIn('pk1 100 %', t['маска деталей'][5])
        self.assertIn('маска деталей: есть', t['ИТОГ пятно'][5])
        self.assertEqual(t['ИТОГ пятно'][2], 'chisto')

    def test_maska_na_chasti_vidov_chastichno(self):
        t = self._t(masky=lambda det: {'pk1': det, 'pk2': det}, roli={1: 'list_tonkij', 2: 'karkas'})
        self.assertEqual(t['маска деталей'][2], 'частично')
        self.assertIn('лишь на видах pk1,pk2 из 6', t['маска деталей'][5])
        self.assertIn('pk3: нет файлов', t['маска деталей'][5])

    def test_maska_na_chasti_vidov_drugogo_razmera_tozhe_chastichno(self):
        t = self._t(masky=lambda det: {'pk1': det, 'pk2': det[:50, :50]}, roli={1: 'list_tonkij', 2: 'karkas'})
        self.assertEqual(t['маска деталей'][2], 'частично')
        self.assertIn('pk2: размер маски', t['маска деталей'][5])

    def test_granica_pokrytiya_tela_079_nepolnaya_081_est(self):
        import tempfile
        self.assertEqual(DK.POKRYTIE_MIN, 0.8)
        for doli, ozhid in ((0.79, 'неполная'), (0.81, 'есть')):
            with tempfile.TemporaryDirectory() as d:
                do, posle, _ = kadry_polka()
                det = _maska_polka(doli)
                _kadry_v_papku(d, 'nM', do, posle, masky={v: det for v in OK.VIDY}, roli={2: 'karkas'})
                t = {r[1]: r for r in Detektor._prognat(self, d, 'nM')}
                self.assertEqual(t['маска деталей'][2], ozhid, (doli, t['маска деталей']))
                if ozhid == 'неполная':
                    self.assertIn('почти не действует', t['маска деталей'][5])
                    self.assertIn('меньше 80 %', t['маска деталей'][5])

    def test_pokrytie_tela_schitaetsya_po_telu_a_ne_po_kadru(self):
        telo = np.zeros((10, 10), bool)
        telo[:5] = True
        det = np.zeros((10, 10), np.int32)
        det[:5, :5] = 1         # половина тела
        det[7:, :] = 1          # вне тела — не считается
        self.assertAlmostEqual(DK.pokrytie_tela(det, telo), 0.5)
        self.assertEqual(DK.pokrytie_tela(det, np.zeros((10, 10), bool)), 0.0)

    def test_stroka_maski_bez_kadrov(self):
        r = DK.stroka_maski('nX', {}, {})
        self.assertEqual(r[2], 'нет кадров')


class FurnituraGranicy(unittest.TestCase):
    """Z4337 круг 3: выжившие F8/F13 и границы порогов поведением."""

    def test_F8_mediana_a_ne_maksimum_neskolko_goryachih_pikselej_ne_smena(self):
        do, posle, det, roli = kadry_furnitura(C0)         # держатель 14×14 не тронут
        posle[100:102, 100:110] = (245, 245, 245)           # 20 белых px из 196: максимум ΔE велик, медиана 0
        r = OK.furnitura_smenena(do, posle, de00, det, roli)
        self.assertIs(r['smenena'], False, r)
        self.assertEqual(r['detali'][0]['de'], 0.0)

    def test_F8_mediana_bolshinstvo_smeneno_smena_nesmotrya_na_netronutye(self):
        do, posle, det, roli = kadry_furnitura()            # держатель 14×14 белый
        posle[100:102, 100:114] = C0                         # 28 px из 196 не тронуты: среднее ниже, но медиана — белое
        r = OK.furnitura_smenena(do, posle, de00, det, roli)
        self.assertIs(r['smenena'], True, r)

    def test_F13_furnituri_net_v_roli_stroki_net(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            do, posle, det = kadry_polka()
            _kadry_v_papku(d, 'nN', do, posle, masky={v: det for v in OK.VIDY}, roli={1: 'list_tonkij', 2: 'karkas'})
            t = {r[1]: r for r in Detektor._prognat(self, d, 'nN')}
            self.assertFalse([k for k in t if 'фурнитура' in k], [k for k in t if 'фурнитура' in k])
            self.assertEqual(t['маска деталей'][2], 'есть')

    def test_F13_furnitura_melche_poroga_stroki_net(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            do, posle, det, roli = kadry_furnitura(razmer=5)        # 25 px < FURN_MIN_PX: не измерить
            _kadry_v_papku(d, 'nO', do, posle, masky={v: det for v in OK.VIDY}, roli=roli)
            t = {r[1]: r for r in Detektor._prognat(self, d, 'nO')}
            self.assertFalse([k for k in t if 'фурнитура' in k])

    def test_furn_min_px_29_ne_merim_30_merim(self):
        do = kadr(C0)
        posle = kadr(C0)
        for px, ozhid in ((29, None), (30, True)):
            det = np.zeros((200, 200), np.int32)
            det[100, 100:100 + px] = 3
            posle[100, 100:100 + px] = (245, 245, 245)
            r = OK.furnitura_smenena(do, posle, de00, det, {3: 'furnitura'})
            self.assertIs(r['smenena'], ozhid, (px, r))
            posle[100, 100:100 + px] = C0

    def _para_de(self, niz, verh):
        """(база, цвет) с ΔE00 в [niz, verh): перебор по двум каналам вокруг серого 150"""
        baza = (150, 150, 150)
        for dr in range(0, 9):
            for db in range(0, 9):
                for dg in range(0, 9):
                    c = (150 + dr, 150 + dg, 150 + db)
                    d = float(de00(OK._lab(np.full((1, 1, 3), baza, np.uint8))[0], OK._lab(np.full((1, 1, 3), c, np.uint8))[0])[0])
                    if niz <= d < verh:
                        return baza, c, d
        self.fail('нет пары цветов с ΔE00 в [%s, %s)' % (niz, verh))

    def test_furn_de_29_ne_smena_31_smena(self):
        self.assertEqual(OK.FURN_DE, 3.0)
        for (niz, verh), ozhid in (((2.85, 2.99), False), ((3.01, 3.15), True)):
            baza, c, d = self._para_de(niz, verh)
            do = np.full((200, 200, 3), baza, np.uint8)
            posle = do.copy()
            det = np.zeros((200, 200), np.int32)
            det[100:114, 100:114] = 3
            posle[100:114, 100:114] = c
            self.assertIs(OK.furnitura_smenena(do, posle, de00, det, {3: 'furnitura'})['smenena'], ozhid, (c, d))

    def test_tselaya_detal_v_detali_089_ne_tselaya_091_tselaya(self):      # CELAYA_V_DETALI: доля пикселей области в одной детали; деталь = её пиксели, область = деталь + пиксели вне детали
        for v_detali, ozhid in ((890, None), (910, 1)):
            det = np.zeros((100, 100), np.int32)
            flat = det.reshape(-1)
            flat[:v_detali] = 1                                      # деталь: v_detali px, целиком внутри области
            det = flat.reshape(100, 100)
            m = np.zeros(10000, bool)
            m[:1000] = True                                          # область 1000 px: v_detali в детали, остальное — метка 0
            self.assertEqual(OK.tselaya_detal(m.reshape(100, 100), det), ozhid, v_detali)

    def test_tselaya_detal_oblast_v_detali_089_ne_tselaya_091_tselaya(self):      # CELAYA_DETAL_V_OBLASTI: доля детали, закрытая областью; вся область внутри детали
        for zakryto, ozhid in ((890, None), (910, 1)):
            det = np.zeros(10000, np.int32)
            det[:1000] = 1                                           # деталь 1000 px
            m = np.zeros(10000, bool)
            m[:zakryto] = True
            self.assertEqual(OK.tselaya_detal(m.reshape(100, 100), det.reshape(100, 100)), ozhid, zakryto)

    def test_tselaya_detal_rovno_090_v_detali_tselaya(self):      # граница включительно: ровно 0,9 — целая (не строже)
        det = np.zeros(10000, np.int32)
        det[:900] = 1
        m = np.zeros(10000, bool)
        m[:1000] = True          # 900 из 1000 px области в детали, деталь закрыта целиком
        self.assertEqual(OK.tselaya_detal(m.reshape(100, 100), det.reshape(100, 100)), 1)

    def test_tselaya_detal_rovno_090_detali_v_oblasti_tselaya(self):
        det = np.zeros(10000, np.int32)
        det[:1000] = 1
        m = np.zeros(10000, bool)
        m[:900] = True          # область закрывает ровно 900 из 1000 px детали
        self.assertEqual(OK.tselaya_detal(m.reshape(100, 100), det.reshape(100, 100)), 1)



if __name__ == '__main__':
    unittest.main()
