"""«Рисунок не как на фото» — наблюдение шага цвета (`risunok.py`): число растёт на потерянной печати, не растёт на общем сдвиге цвета, без сравнимых силуэтов — «не проверено»."""
import numpy as np

from tools.scout.konveyer import risunok as R

SERYJ, KRASNYJ = (150, 150, 150), (200, 60, 50)


def _kartinka(pechat=True, svet=1.0, sdvig=0):
    rgb = np.full((200, 200, 3), 255, np.uint8)
    maska = np.zeros((200, 200), bool)
    maska[20:180, 20 + sdvig:180 + sdvig] = True
    rgb[maska] = SERYJ
    if pechat:
        rgb[20:110, 20:110] = KRASNYJ
    return (rgb * svet).astype(np.uint8), maska


def test_poteryannaya_pechat_vidna_a_obshchij_sdvig_cveta_net():
    foto, m = _kartinka()
    ta_zhe = R.nablyudenie(foto, m, *_kartinka())
    bez_pechati = R.nablyudenie(foto, m, *_kartinka(pechat=False))
    temnee = R.nablyudenie(foto, m, *_kartinka(svet=0.75))                       # весь предмет темнее — дело шага цвета, не рисунка
    assert ta_zhe['iou'] == 1.0 and ta_zhe['rasklad'] == 0.0, ta_zhe
    assert bez_pechati['rasklad'] > 10 and bez_pechati['rasklad_foto'] > 10, bez_pechati
    assert temnee['rasklad'] < 10 and temnee['rasklad'] < bez_pechati['rasklad'] / 2, temnee


def test_bez_sravnimyh_siluetov_ne_provereno():
    foto, m = _kartinka()
    mimo = R.nablyudenie(foto, m, *_kartinka(sdvig=20))                          # силуэты разъехались
    assert set(mimo) == {'iou', 'ne_provereno'} and mimo['iou'] < 0.85, mimo
    melkij = np.zeros((200, 200), bool)
    melkij[20:40, 20:40] = True
    assert R.nablyudenie(foto, melkij, foto, melkij) == {'iou': 1.0, 'ne_provereno': 'мало сравнимых клеток'}


def test_sboj_nablyudeniya_ne_padaet():
    foto, m = _kartinka()
    out = R.nablyudenie(foto, m, None, m)                                        # шаг цвета из-за числа не должен ни упасть, ни сменить статус
    assert set(out) == {'ne_provereno'} and out['ne_provereno'].startswith('сбой: '), out
