"""Z3190 (p21), возврат 3: тесты ГРАНИЦ порогов zerno_ostrova.py и pyatna_detalej.py — на готовых полях клеток, без картинок (граница «ровно на пороге» на картинке недостижима).
Каждое число порога — литералом (решение названо до прогона, под результат не менять); «ровно на пороге» и «на шаг за порогом» — по разные стороны.
Запуск (cpu1): python -I -B -m pytest tools/assets/p67_pyatna -q -p no:cacheprovider. Файлов не пишет. Номера товаров допустимы только в тестах."""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pyatna_detalej as P  # noqa: E402
import zerno_ostrova as Z  # noqa: E402


def pole20(v=1.0, ny=20, nx=20):
    return np.full((ny, nx), v, np.float64), np.ones((ny, nx), bool)


def gladkij(z, kletki, v=0.0):
    for y, x in kletki:
        z[y, x] = v
    return z


def ryad(y, x0, k):
    return [(y, x0 + i) for i in range(k)]


def test_porogi_zerna_literalami():
    assert (Z.CELL, Z.ERODE, Z.SIGMA_HF, Z.REL, Z.G_MIN, Z.P_ZERNO) == (8, 4, 2.0, 0.4, 0.3, 80)
    assert (Z.MIN_KLETOK, Z.DOLYA_FAIL, Z.MIN_DETAL_KLETOK, Z.RASHIRENIE, Z.SIGMA_NIZ) == (6, 0.05, 120, 3, 6.0)


def test_porogi_tona_literalami():
    assert (P.TON_OKNO, P.DE_TON, P.MIN_TON_KLETOK, P.DOLYA_TON, P.MIN_DETAL_PX) == (41, 3.0, 12, 0.03, 20000)


# ── зерно: REL ──
@pytest.mark.parametrize('v,ozhid', [(0.39, 9), (0.40, 0), (0.41, 0)])
def test_rel_gladkaya_kletka_strogo_menshe_REL_na_g(v, ozhid):
    z, pol = pole20()
    gladkij(z, [(y, x) for y in range(5, 8) for x in range(5, 8)], v)
    r, _ = Z.ocenit_pole(z, pol)
    assert r['g'] == 1.0 and r['v_ostrovah'] == ozhid


# ── зерно: G_MIN ──
@pytest.mark.parametrize('v,st', [(0.29, 'bez_zerna'), (0.30, 'ok')])
def test_g_min_rovno_porogu_zerno_est(v, st):
    z, pol = pole20(v)
    r, _ = Z.ocenit_pole(z, pol)
    assert r['status'] == st


# ── зерно: P_ZERNO (уровень = 80-й перцентиль) ──
def test_p_zerno_vosmidesyatyj_percentil():
    z = (np.arange(200) / 199.0).reshape(10, 20)
    g = Z.ostrova(z, np.ones((10, 20), bool))[0]
    assert g == pytest.approx(0.8, abs=1e-12)


# ── зерно: MIN_DETAL_KLETOK ──
@pytest.mark.parametrize('n,st', [(119, 'malo'), (120, 'ok')])
def test_min_detal_kletok_granica(n, st):
    z, pol = pole20(1.0, 1, n)
    r, _ = Z.ocenit_pole(z, pol)
    assert r['status'] == st and r['kletok'] == n


# ── зерно: MIN_KLETOK ──
@pytest.mark.parametrize('k,ostrovov', [(5, 0), (6, 1), (7, 1)])
def test_min_kletok_granica(k, ostrovov):
    z, pol = pole20()
    gladkij(z, ryad(3, 2, k))
    r, _ = Z.ocenit_pole(z, pol)
    assert r['ostrovov'] == ostrovov and r['v_ostrovah'] == (k if ostrovov else 0) and r['maks'] == (k if ostrovov else 0)


# ── зерно: DOLYA_FAIL (400 клеток; 20 клеток = ровно 5 %) ──
@pytest.mark.parametrize('k,st', [(19, 'ok'), (20, 'FAIL')])
def test_dolya_fail_rovno_pyat_procentov_fail(k, st):
    z, pol = pole20()
    gladkij(z, ryad(2, 0, k))
    r, _ = Z.ocenit_pole(z, pol)
    assert r['dolya'] == pytest.approx(k / 400.0, abs=1e-15) and r['status'] == st


# ── зерно: 8 соседей (диагональ склеивает), оба прохода ──
def test_vosem_sosedej_diagonal_skleivaet_ostrov():
    z, pol = pole20()
    gladkij(z, ryad(2, 2, 3) + ryad(3, 5, 3))                      # (2,4) и (3,5) — по диагонали
    r, _ = Z.ocenit_pole(z, pol)
    assert r['ostrovov'] == 1 and r['v_ostrovah'] == 6 and r['maks'] == 6


def test_cherez_kletku_ne_skleivaet():
    z, pol = pole20()
    gladkij(z, ryad(2, 2, 3) + ryad(2, 6, 3))                      # между ними одна зернистая клетка
    r, _ = Z.ocenit_pole(z, pol)
    assert r['ostrovov'] == 0 and r['v_ostrovah'] == 0


# ── зерно: клетки вне детали ──
def test_kletki_vne_detali_ne_v_urovne_i_ne_ostrova():
    z, pol = pole20()
    pol[:10, :] = False
    z[:10, :] = 100.0                                              # вне детали: если попадут в p80, уровень g станет 100
    gladkij(z, [(y, x) for y in range(12, 15) for x in range(5, 8)])
    r, (_, _, keep) = Z.ocenit_pole(z, pol)
    assert r['g'] == 1.0 and r['kletok'] == 200 and r['v_ostrovah'] == 9 and r['ostrovov'] == 1
    z2, pol2 = pole20()
    pol2[:3, :] = False
    gladkij(z2, [(y, x) for y in range(0, 3) for x in range(4, 8)])  # гладкий кусок целиком вне детали — не остров
    r2, _ = Z.ocenit_pole(z2, pol2)
    assert r2['ostrovov'] == 0 and r2['v_ostrovah'] == 0


# ── клетки: ERODE, целая клетка внутри детали, медиана ──
@pytest.mark.parametrize('pravyj_kraj,kolonok', [(100, 12), (99, 11), (98, 11), (104, 12), (107, 12), (108, 13)])
def test_erode_chetyre_tekselya_kletka_tselikom(pravyj_kraj, kolonok):
    own = np.zeros((640, 640), bool)
    own[:, :pravyj_kraj] = True
    _, pol = Z.kletki(np.zeros((640, 640), np.float32), own)
    assert int(pol.sum()) == 80 * kolonok                           # kromka уходит на ERODE=4: полная клетка — только целиком внутри


def test_kletka_mediana_ne_srednee():
    hf = np.zeros((64, 64), np.float32)
    hf[0:3, 0:8] = 5.0                                              # 24 из 64 текселей клетки — выброс
    own = np.ones((64, 64), bool)
    znach, _ = Z.kletki(hf, own)
    assert znach[0, 0] == 0.0 and znach[0, 1] == 0.0


# ── тон: вес яркости 0,5 и порог DE_TON, строго «больше» ──
def tonpole(ny=20, nx=20):
    z = np.zeros((ny, nx, 3), np.float64)
    return z, z.copy(), np.ones((ny, nx), bool)


@pytest.mark.parametrize('kanal,znach,vo', [(0, 6.0, 0), (0, 6.2, 12), (1, 3.0, 0), (1, 3.1, 12), (2, 3.0, 0), (2, 3.1, 12)])
def test_de_ton_ves_yarkosti_i_porog_strogo_bolshe(kanal, znach, vo):
    pole, ref, pol = tonpole()
    pole[2:5, 2:6, kanal] = znach                                   # 12 клеток; L вдвое «дешевле» (0,5·ΔL), a и b — полным весом
    r, _ = P.ton_po_polyu(pole, pol, ref)
    assert r['v_ostrovah'] == vo


# ── тон: MIN_TON_KLETOK и DOLYA_TON ──
@pytest.mark.parametrize('k,vo', [(11, 0), (12, 12), (13, 13)])
def test_min_ton_kletok_granica(k, vo):
    pole, ref, pol = tonpole()
    pole[3, 2:2 + k, 1] = 5.0
    r, _ = P.ton_po_polyu(pole, pol, ref)
    assert r['v_ostrovah'] == vo and r['ostrovov'] == (1 if vo else 0) and r['maks'] == vo


def test_dolya_ton_rovno_tri_procenta_fail_chut_nizhe_ok():
    pole, ref, pol = tonpole()
    pole[3, 2:14, 1] = 5.0                                          # 12 клеток из 400 = ровно 3 %
    r, _ = P.ton_po_polyu(pole, pol, ref)
    assert r['dolya'] == 0.03 and r['status'] == 'FAIL'
    pole2, ref2, pol2 = tonpole(21, 20)
    pol2[20, :19] = False                                           # в детали 401 клетка: 12/401 < 3 %
    pole2[3, 2:14, 1] = 5.0
    r2, _ = P.ton_po_polyu(pole2, pol2, ref2)
    assert r2['kletok'] == 401 and r2['v_ostrovah'] == 12 and r2['status'] == 'ok'


def test_ton_vosem_sosedej_i_neskolko_ostrovov():
    pole, ref, pol = tonpole()
    pole[2, 2:8, 1] = 5.0
    pole[3, 8:14, 1] = 5.0                                          # два куска по 6, касаются по диагонали → один остров 12
    r, _ = P.ton_po_polyu(pole, pol, ref)
    assert r['ostrovov'] == 1 and r['maks'] == 12 and r['v_ostrovah'] == 12
    pole2, ref2, pol2 = tonpole()
    pole2[2, 2:14, 1] = 5.0
    pole2[10, 2:15, 1] = 5.0                                        # два отдельных острова 12 и 13
    r2, _ = P.ton_po_polyu(pole2, pol2, ref2)
    assert r2['ostrovov'] == 2 and r2['maks'] == 13 and r2['v_ostrovah'] == 25


def test_ton_kletki_vne_detali_ne_ostrova():
    pole, ref, pol = tonpole()
    pol[:, :6] = False
    pole[3:6, 0:6, 1] = 50.0                                        # большое отличие, но клетки вне детали
    r, _ = P.ton_po_polyu(pole, pol, ref)
    assert r['v_ostrovah'] == 0 and r['kletok'] == 20 * 14


def test_ozhidaemyj_ton_vne_detali_medianoj_detali():
    pole = np.zeros((41, 85, 3))
    pole[:, :40, 0] = 100.0
    pole[:, 45:, 0] = 100.0
    pol = np.zeros((41, 85), bool)
    pol[:, 40:45] = True
    ref = P.ozhidaemyj_ton(pole, pol)
    assert ref[20, 42, 0] == 0.0                                    # без подмены вне-деталь-клеток окно 41 на 86 % из «100» утянуло бы ожидание к 100


@pytest.mark.parametrize('pravyj_kraj,status', [(99, 'malo'), (100, 'ok')])
def test_ton_min_detal_kletok_granica_120(pravyj_kraj, status):
    rgb = np.full((640, 640, 3), 140, np.uint8)
    own = np.zeros((640, 640), bool)
    own[:84, :pravyj_kraj] = True                                   # 10 рядов × 12 (или 11) полных клеток = 120 (или 110)
    r, _ = P.ton_ostrova(rgb, own)
    assert r['kletok'] == (120 if status == 'ok' else 110) and r['status'] == status


def test_ton_malo_kletok_v_detali():
    rgb = np.full((640, 640, 3), 140, np.uint8)
    own = np.zeros((640, 640), bool)
    own[:80, :80] = True
    r, _ = P.ton_ostrova(rgb, own)
    assert r['status'] == 'malo' and r['kletok'] < Z.MIN_DETAL_KLETOK


# ── материалы: точный состав списков ──
def test_sostav_spiskov_materialov_tochno():
    assert P.PRAVIT == {'velour', 'velvet', 'rogozhka', 'boucle', 'chenille', 'faux_fur', 'ecoleather', 'fabric', 'fabric_unknown', 'leather', 'plastic'}
    assert P.NE_TROGAT == {'chrome', 'black_metal', 'metal', 'mirror', 'glass'}
    assert P.SLOVA_TKAN == {'velour', 'rogozhka', 'boucle', 'chenille', 'fabric'}
    assert P.klass('plastic') == 'pravit' and P.klass('PLASTIC') == 'pravit' and P.klass('Chrome') == 'ne_trogat'
    assert not (P.PRAVIT & P.NE_TROGAT)
