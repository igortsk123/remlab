"""Z99, владелец TG 4322/4326/4332: форма корпуса против размеров каталога — брак кодом (forma_razmery.py)."""
import numpy as np

from tools.scout.konveyer import forma_razmery as FRZ
from tools.scout.konveyer import povtor as PV
from tools.scout.konveyer import shag_forma as SF


def korobka(sh, v, g, srez_verha=0.0, dyra_szadi=False, skat=0.0, x0=0.0, y0=0.0):
    """Коробка Ш×В×Г (м); srez_verha — доля глубины, срезанная у верха (клин); dyra_szadi — задней стенки нет; skat — доля высоты, на которую
    левый край крыши ниже правого (перекошенная крыша); x0, y0 — сдвиг (надстройка на корпусе)."""
    x1, y1, z0, z1 = x0 + sh, y0 + v, 0, g
    def z_zad(y):
        return z0 + srez_verha * g * ((y - y0) / v)             # зад уходит вперёд к верху — клин
    yl = y1 - skat * v                                          # верх левого края
    V = np.array([[x0, y0, z_zad(y0)], [x1, y0, z_zad(y0)], [x1, y1, z_zad(y1)], [x0, yl, z_zad(yl)],
                  [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, yl, z1]], float)
    F = [[4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [3, 7, 6], [3, 6, 2], [0, 4, 7], [0, 7, 3], [1, 2, 6], [1, 6, 5]]
    if not dyra_szadi:
        F += [[0, 2, 1], [0, 3, 2]]
    return V, np.array(F)


def test_rovnaya_korobka_ne_brak():
    V, F = korobka(1.77, 2.10, 0.60)
    r = FRZ.proverit(V, F, [177, 210, 60], 'шкаф')
    assert r['primenimo'] and r['ok'], r


def test_klin_brak():
    V, F = korobka(1.77, 2.10, 0.60, srez_verha=0.5)              # как Беррингтон: вверху глубина вдвое меньше
    r = FRZ.proverit(V, F, [177, 210, 60], 'шкаф')
    assert not r['ok'] and r['prichina'].startswith(FRZ.BRAK) and 'клин' in r['prichina']


def test_dyra_szadi_brak():
    V, F = korobka(1.77, 2.10, 0.60, dyra_szadi=True)
    r = FRZ.proverit(V, F, [177, 210, 60], 'шкаф')
    assert not r['ok'] and 'зад не сплошной' in r['prichina']


def test_gabarit_brak():
    V, F = korobka(1.77, 2.10, 0.67)                               # глубина 67 см при 60 в каталоге (+12 %)
    r = FRZ.proverit(V, F, [177, 210, 60], 'шкаф')
    assert not r['ok'] and 'глубина модели 67' in r['prichina']


def test_stupen_ne_brak():
    """22.12, красный CI: тумба 80×65×40 = корпус 80×50 + уступ 30×15 сверху слева (как учебная модель test_shag_kak_v_boyu и её фото) браковалась
    «крыша не сплошная» (у верхней плоскости только уступ, около 37 %). Ступень — две ровные площадки, не дыра и не перекос."""
    V1, F1 = korobka(0.8, 0.5, 0.4)
    V2, F2 = korobka(0.3, 0.15, 0.4, y0=0.5)
    V, F = np.vstack([V1, V2]), np.vstack([F1, F2 + len(V1)])
    r = FRZ.proverit(V, F, [80, 65, 40], 'тумба')
    assert r['primenimo'] and r['ok'], r
    assert r['chisla']['verh_zapolnen'] >= 0.85, r['chisla']


def test_skat_kryshi_brak():
    V, F = korobka(1.77, 2.10, 0.60, skat=0.3)                    # левый край крыши на 63 см ниже правого: скат около 20°
    r = FRZ.proverit(V, F, [177, 210, 60], 'шкаф')
    assert not r['ok'] and 'крыша не сплошная или перекошена' in r['prichina'], r


def test_myagkaya_i_stellazh_ne_primenimo():
    V, F = korobka(1.77, 2.10, 0.60, srez_verha=0.5)
    for rol in ('диван', 'стул', 'стеллаж открытый', None):
        assert not FRZ.proverit(V, F, [177, 210, 60], rol)['primenimo']


def test_kod_zhestkij_brak_s_peredelkoj():
    t = FRZ.BRAK + ': клин: глубина в слое 15 из 15 снизу — 33 см'
    assert SF.kod_prichiny(t) == 'ne_po_razmeram'
    assert 'ne_po_razmeram' not in SF.MYAGKIE_KODY                    # не уходит в «решает глаз»: брак кодом, слово владельца TG 4332
    assert SF.GRUPPA['ne_po_razmeram'] == 'A' and PV.PRICHINY['ne_po_razmeram']['shag'] == 'forma'
