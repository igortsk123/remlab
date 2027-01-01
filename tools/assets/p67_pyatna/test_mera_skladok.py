"""Z4306: тесты меры «складки и плетение не сглажены» (mera_skladok.py) — на синтетике: складки + пятно, рогожка + пятно; границы порогов — на числах (литералами, названы до прогона).
Запуск (cpu1): python -I -B -m pytest tools/assets/p67_pyatna/test_mera_skladok.py -q -p no:cacheprovider. Файлов не пишет. Номера товаров допустимы только в тестах."""
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mera_skladok as M  # noqa: E402

H = W = 256


def osnova(vid, seed=1):
    """ткань без пятна: 'skladki' — мягкая ткань: складки (синус с тенями) + мелкое зерно; 'rogozhka' — плетение клеткой + слабые складки"""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    L = np.full((H, W), 128.0, np.float32)
    L += 14.0 * np.sin(2 * np.pi * (y + 0.4 * x) / 44.0)                         # складки: перегибы/тени швов (период 44 px)
    if vid == 'rogozhka':
        L += 9.0 * (((y // 3).astype(int) + (x // 3).astype(int)) % 2 * 2 - 1)   # плетение клеткой 3 px
        L += rng.normal(0, 2.0, (H, W)).astype(np.float32)
    else:
        L += rng.normal(0, 3.5, (H, W)).astype(np.float32)                       # зерно
    return L


PYATNO = np.zeros((H, W), bool)
cv2.circle(PYATNO.view(np.uint8), (128, 128), 34, 1, -1)
OWN = np.ones((H, W), bool)


def v_rgb(L):
    g = np.clip(L, 0, 255).astype(np.uint8)
    return np.stack([g, g, g], -1)


def s_pyatnom(L):
    """пятно: тёмное пятно с мягким краем на месте PYATNO"""
    m = cv2.GaussianBlur(PYATNO.astype(np.float32), (0, 0), 4.0)
    return L - 38.0 * m


def blur(L, s):
    return cv2.GaussianBlur(L, (0, 0), s)


def mid_band(L):
    return blur(L, M.SIGMA_SKL_MALYJ) - blur(L, M.SIGMA_SKL_BOLSHOJ)


def pravka_tolko_v_pyatne(L_do_bez, L_s_pyatnom, chem):
    """исполнитель правит ТОЛЬКО область правки: внутри PYATNO (с мягким краем) картинка заменена на chem, снаружи — как было"""
    m = cv2.GaussianBlur(cv2.dilate(PYATNO.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(np.float32), (0, 0), 3.0)
    return L_s_pyatnom * (1 - m) + chem * m


# ───────────────────────── хорошие правки → OK
def test_dobraya_pravka_skladki_i_rogozhka():
    for vid in ('skladki', 'rogozhka'):
        chistaya = osnova(vid)
        do = s_pyatnom(chistaya)
        posle = pravka_tolko_v_pyatne(chistaya, do, chistaya)          # пятно убрано, вокруг ничего не тронуто
        r = M.izmerit(v_rgb(do), v_rgb(posle), OWN, PYATNO)
        assert r['status'] == 'OK', (vid, r)
        assert r['pletenie']['dolya'] >= 0.97 and r['skladki']['dolya'] >= 0.97, (vid, r)
        assert r['vnutri']['ok'], (vid, r['vnutri'])


def test_gladkaya_zalivka_v_pyatne_ne_vred():
    """внутри пятна рисунка МЕНЬШЕ, чем у соседней ткани — допустимо («не больше», а не «равно»)"""
    chistaya = osnova('skladki')
    do = s_pyatnom(chistaya)
    posle = pravka_tolko_v_pyatne(chistaya, do, blur(chistaya, 4.0))
    r = M.izmerit(v_rgb(do), v_rgb(posle), OWN, PYATNO)
    assert r['status'] == 'OK' and r['vnutri']['ok'], r


# ───────────────────────── плохие правки → FAIL с причиной
def test_sglazhena_vsya_kartinka_pletenie():
    chistaya = osnova('rogozhka')
    do = s_pyatnom(chistaya)
    posle = blur(pravka_tolko_v_pyatne(chistaya, do, chistaya), 2.2)   # убрали пятно и заодно размыли всё
    r = M.izmerit(v_rgb(do), v_rgb(posle), OWN, PYATNO)
    assert r['status'] == 'FAIL' and 'pletenie_sglazheno' in r['prichina'], r
    assert r['pletenie']['dolya'] < 0.9


def test_sglazheny_tolko_skladki_pletenie_cel():
    chistaya = osnova('rogozhka')
    do = s_pyatnom(chistaya)
    ok = pravka_tolko_v_pyatne(chistaya, do, chistaya)
    posle = ok - mid_band(ok)                                         # средняя полоса вынута: складок нет, плетение на месте
    r = M.izmerit(v_rgb(do), v_rgb(posle), OWN, PYATNO)
    assert r['status'] == 'FAIL' and 'skladki_sglazheny' in r['prichina'] and 'pletenie_sglazheno' not in r['prichina'], r
    assert r['pletenie']['ok'] and not r['skladki']['ok']


def test_sglazheno_tolko_pletenie_skladki_cely():
    chistaya = osnova('rogozhka')
    do = s_pyatnom(chistaya)
    ok = pravka_tolko_v_pyatne(chistaya, do, chistaya)
    posle = ok - (ok - blur(ok, 1.2))                                 # самый мелкий слой вынут: плетения нет, складки на месте
    r = M.izmerit(v_rgb(do), v_rgb(posle), OWN, PYATNO)
    assert r['status'] == 'FAIL' and 'pletenie_sglazheno' in r['prichina'], r
    assert r['skladki']['ok'], r['skladki']


def test_v_pyatne_grubee_soseda():
    """в пятне после правки остался шум/след грубее соседней ткани — FAIL, хотя вне пятна всё цело"""
    chistaya = osnova('skladki')
    do = s_pyatnom(chistaya)
    rng = np.random.default_rng(7)
    shum = chistaya + rng.normal(0, 16.0, (H, W)).astype(np.float32)
    posle = pravka_tolko_v_pyatne(chistaya, do, shum)
    r = M.izmerit(v_rgb(do), v_rgb(posle), OWN, PYATNO)
    assert r['status'] == 'FAIL' and 'v_pyatne_bolshe_soseda' in r['prichina'], r
    assert r['pletenie']['ok'] and r['skladki']['ok'] and not r['vnutri']['ok_pletenie']


def test_pravka_vyshla_za_pyatno():
    """правка размыла и то, что вне области правки (пятно на 34 px, размытие по всей полосе шире) — поймано как «вне области правки»"""
    chistaya = osnova('skladki')
    do = s_pyatnom(chistaya)
    shir = cv2.dilate(PYATNO.astype(np.uint8), np.ones((121, 121), np.uint8)).astype(np.float32)
    shir = cv2.GaussianBlur(shir, (0, 0), 6.0)
    posle = do * (1 - shir) + blur(do, 3.0) * shir
    r = M.izmerit(v_rgb(do), v_rgb(posle), OWN, PYATNO)
    assert r['status'] == 'FAIL' and 'pletenie_sglazheno' in r['prichina'], r


# ───────────────────────── честность
def test_pyaten_net_kartinka_ne_izmenilas():
    chistaya = v_rgb(osnova('skladki'))
    r = M.izmerit(chistaya, chistaya.copy(), OWN, np.zeros((H, W), bool))
    assert r['status'] == 'OK' and 'vnutri' not in r and abs(r['pletenie']['dolya'] - 1.0) < 1e-6, r


def test_pyaten_net_a_kartinka_sglazhena():
    L = osnova('rogozhka')
    r = M.izmerit(v_rgb(L), v_rgb(blur(L, 2.5)), OWN, np.zeros((H, W), bool))
    assert r['status'] == 'FAIL', r


def test_malaya_detal_unknown():
    own = np.zeros((H, W), bool)
    own[:40, :40] = True
    L = v_rgb(osnova('skladki'))
    r = M.izmerit(L, L, own, np.zeros((H, W), bool))
    assert r['status'] == 'UNKNOWN' and 'мало пикселей' in r['prichina'], r


def test_pyatno_s_tonkim_koltsom_unknown():
    own = np.zeros((H, W), bool)
    own[:, :] = True
    pyatno = np.zeros((H, W), bool)
    pyatno[4:250, 4:250] = True                                       # пятно почти на всю деталь: соседней ткани нет
    L = v_rgb(osnova('skladki'))
    r = M.izmerit(L, L, own, pyatno)
    assert r['status'] == 'UNKNOWN', r


def test_gladkaya_tkan_bez_risunka_unknown():
    r = M.izmerit(np.full((H, W, 3), 128, np.uint8), np.full((H, W, 3), 128, np.uint8), OWN, np.zeros((H, W), bool))
    assert r['status'] == 'UNKNOWN' and 'нет рисунка' in r['prichina'], r


def test_razmery_ne_sovpadayut():
    L = v_rgb(osnova('skladki'))
    try:
        M.izmerit(L, L[:-1], OWN, PYATNO)
    except ValueError:
        return
    raise AssertionError('ждали ValueError')


def test_oblasti_ne_peresekayutsya():
    """«вне», кайма, ядро и кольцо: кольцо не трогает ни пятно, ни его запас; «вне» не трогает запас; всё в детали без края"""
    own = np.zeros((H, W), bool)
    own[10:-10, 10:-10] = True                                        # рамка вне детали
    ob = M.oblasti(own, PYATNO)
    zapas = M._rasshirit(PYATNO, M.ZAPAS_PYATNA)
    assert not (ob['kolco'] & zapas).any() and not (ob['vne'] & zapas).any()
    assert ob['yadro'].any() and ob['kolco'].any() and ob['yadro'].sum() < PYATNO.sum()
    assert not ob['vne'][:10 + M.ERODE_DETALI].any() and not ob['vne'][:, -(10 + M.ERODE_DETALI):].any()   # край детали не считается
    assert ob['vne'][10 + M.ERODE_DETALI + 1, 128]
    assert not (ob['yadro'] & ~own).any() and not (ob['kolco'] & ~own).any()


def test_kolco_ne_beryot_pyatno():
    """если бы кольцо включало само пятно, грубый шум в пятне маскировал бы себя: шум сильный и пятно большое — всё равно FAIL"""
    chistaya = osnova('skladki')
    do = s_pyatnom(chistaya)
    rng = np.random.default_rng(11)
    posle = pravka_tolko_v_pyatne(chistaya, do, chistaya + rng.normal(0, 40.0, (H, W)).astype(np.float32))
    r = M.izmerit(v_rgb(do), v_rgb(posle), OWN, PYATNO)
    assert r['status'] == 'FAIL' and 'v_pyatne_bolshe_soseda' in r['prichina'], r


# ───────────────────────── границы порогов (на числах, литералами)
def test_porogi_literalami():
    assert (M.DOLYA_SOHRAN, M.VNUTRI_MAKS, M.SIGMA_HF, M.SIGMA_SKL_MALYJ, M.SIGMA_SKL_BOLSHOJ) == (0.9, 1.10, 2.0, 2.0, 10.0)
    assert (M.ZAPAS_PYATNA, M.KOLCO, M.ERODE_DETALI, M.ERODE_YADRO, M.MIN_PX_VNE, M.MIN_PX_YADRO, M.MIN_PX_KOLCO) == (6, 24, 4, 6, 4000, 200, 400)


def test_granitsa_dolya_sohraneniya():
    assert M.dolya_ok(1.0, 0.9) is True or bool(M.dolya_ok(1.0, 0.9))       # ровно 0,9 — проходит
    assert not M.dolya_ok(1.0, 0.8999)                                        # чуть меньше — нет
    assert M.dolya_ok(2.0, 1.8) and not M.dolya_ok(2.0, 1.79)


def test_granitsa_vnutri():
    assert M.vnutri_ok(1.10, 1.0, 0.0) and not M.vnutri_ok(1.1001, 1.0, 0.0)  # ровно 1,10 от соседа — проходит
    assert M.vnutri_ok(0.0, 1.0, 5.0) and M.vnutri_ok(0.0, 0.0, 0.0)           # гладкая заливка допустима
    assert not M.vnutri_ok(0.001, 0.0, 0.0)                                   # соседняя ткань гладкая, в пятне было гладко, а стало с рисунком — нет
    assert M.vnutri_ok(2.2, 1.0, 2.0) and not M.vnutri_ok(2.2001, 1.0, 2.0)  # грубее соседа, но не грубее, чем было (ровно 1,10 от «до») — проходит
    assert not M.vnutri_ok(3.0, 1.0, 2.0)                                     # грубее и соседа, и «до» — нет


def test_bolshaya_oblast_grubee_kolca_bez_izmeneniya():
    """область правки от природы грубее кольца (другой кусок ткани), правка её не тронула и шума не добавила — OK (урок пробы на настоящих рогожке и букле)"""
    L = osnova('skladki')
    shum = np.random.default_rng(3).normal(0, 9.0, (H, W)).astype(np.float32)
    grubaya = np.where(cv2.dilate(PYATNO.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool), L + shum, L)
    do = s_pyatnom(grubaya)
    r = M.izmerit(v_rgb(do), v_rgb(do.copy()), OWN, PYATNO)
    assert r['vnutri']['pletenie'] > 1.1 * r['vnutri']['kolco_pletenie'], r['vnutri']    # условие теста: в пятне рисунок грубее кольца
    assert r['status'] == 'OK', r


# ───────────────────────── Z4306 (приёмка p1, мутант M8): ветка «ядро пятна или кольцо мало → UNKNOWN» — границы 200 и 400 px
def _pryamougolnoe_pyatno(a, b):
    """деталь — весь кадр; пятно — прямоугольник a×b в центре: ядро = (a−2·ERODE_YADRO)×(b−2·ERODE_YADRO)"""
    pyatno = np.zeros((H, W), bool)
    pyatno[60:60 + a, 60:60 + b] = True
    return pyatno


MALO = 'пятно или его кольцо мало'


def test_yadro_ravno_200_px_ne_malo_a_198_malo():
    L = v_rgb(osnova('skladki'))
    r200 = M.izmerit(L, L, OWN, _pryamougolnoe_pyatno(22, 32))       # ядро 10×20 = 200 ровно: порог «меньше», граница проходит
    assert r200['px']['yadro'] == 200 and r200['px']['kolco'] >= 400 and MALO not in r200['prichina'] and r200['status'] == 'OK', r200
    r198 = M.izmerit(L, L, OWN, _pryamougolnoe_pyatno(21, 34))       # ядро 9×22 = 198
    assert r198['px']['yadro'] == 198 and r198['px']['kolco'] >= 400, r198['px']
    assert r198['status'] == 'UNKNOWN' and MALO in r198['prichina'] and 'ядро 198 < 200' in r198['prichina'], r198


def _ostrov(p, B):
    """большая деталь (даёт «вне»), рядом отдельная деталь-остров с пятном p×30: сверху и снизу деталь кончается ровно на кайме пятна, слева и справа оставлено
    B px кольца: кольцо «соседней ткани» = (p + 2·ZAPAS_PYATNA) × B px — число задаётся точно"""
    own = np.zeros((H, W), bool)
    own[10:110, 10:110] = True
    pyatno = np.zeros((H, W), bool)
    y0, x0, q = 120, 150, 30
    pyatno[y0:y0 + p, x0:x0 + q] = True
    z, k = M.ZAPAS_PYATNA, M.ERODE_DETALI
    own[y0 - z - k:y0 + p + z + k, x0 - z - k - B // 2:x0 + q + z + k + (B - B // 2)] = True
    return own, pyatno


def test_vne_4000_px_ne_malo_a_3999_malo():
    """граница MIN_PX_VNE: деталь без пятен — «вне» = деталь без края в 4 px; 50×80 = 4000 ровно, 43×93 = 3999"""
    L = v_rgb(osnova('skladki'))
    k = M.ERODE_DETALI

    def kusok(a, b):
        own = np.zeros((H, W), bool)
        own[20:20 + a + 2 * k, 20:20 + b + 2 * k] = True
        return M.izmerit(L, L, own, np.zeros((H, W), bool))
    r4000, r3999 = kusok(50, 80), kusok(43, 93)
    assert r4000['px']['vne'] == 4000 and r4000['status'] == 'OK', r4000
    assert r3999['px']['vne'] == 3999 and r3999['status'] == 'UNKNOWN' and 'вне области правки мало пикселей (3999 < 4000)' in r3999['prichina'], r3999


def test_kolco_400_px_ne_malo_a_399_malo():
    L = v_rgb(osnova('skladki'))
    own, pyatno = _ostrov(28, 10)                                        # область с каймой 40 px высотой × 10 = 400
    r400 = M.izmerit(L, L, own, pyatno)
    assert r400['px']['kolco'] == 400 and r400['px']['yadro'] >= 200 and r400['px']['vne'] >= 4000 and MALO not in r400['prichina'], r400['px']
    own, pyatno = _ostrov(45, 7)                                         # область с каймой 57 px высотой × 7 = 399
    r399 = M.izmerit(L, L, own, pyatno)
    assert r399['px']['kolco'] == 399 and r399['px']['yadro'] >= 200 and r399['px']['vne'] >= 4000, r399['px']
    assert r399['status'] == 'UNKNOWN' and MALO in r399['prichina'] and 'кольцо 399 < 400' in r399['prichina'], r399
