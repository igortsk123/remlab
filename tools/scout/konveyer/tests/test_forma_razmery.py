"""Z99, владелец TG 4322/4326/4332: форма корпуса против размеров каталога — брак кодом (forma_razmery.py)."""
import numpy as np

from tools.scout.konveyer import forma_razmery as FRZ
from tools.scout.konveyer import povtor as PV
from tools.scout.konveyer import shag_forma as SF


def korobka(sh, v, g, srez_verha=0.0, dyra_szadi=False):
    """Коробка Ш×В×Г (м); srez_verha — доля глубины, срезанная у верха (клин); dyra_szadi — задней стенки нет."""
    x0, x1, y0, y1, z0, z1 = 0, sh, 0, v, 0, g
    def z_zad(y):
        return z0 + srez_verha * g * (y / v)                    # зад уходит вперёд к верху — клин
    V = np.array([[x0, y0, z_zad(y0)], [x1, y0, z_zad(y0)], [x1, y1, z_zad(y1)], [x0, y1, z_zad(y1)],
                  [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]], float)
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


def test_myagkaya_i_stellazh_ne_primenimo():
    V, F = korobka(1.77, 2.10, 0.60, srez_verha=0.5)
    for rol in ('диван', 'стул', 'стеллаж открытый', None):
        assert not FRZ.proverit(V, F, [177, 210, 60], rol)['primenimo']


def test_kod_zhestkij_brak_s_peredelkoj():
    t = FRZ.BRAK + ': клин: глубина в слое 15 из 15 снизу — 33 см'
    assert SF.kod_prichiny(t) == 'ne_po_razmeram'
    assert 'ne_po_razmeram' not in SF.MYAGKIE_KODY                    # не уходит в «решает глаз»: брак кодом, слово владельца TG 4332
    assert SF.GRUPPA['ne_po_razmeram'] == 'A' and PV.PRICHINY['ne_po_razmeram']['shag'] == 'forma'
