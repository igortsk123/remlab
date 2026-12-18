"""Сторона лица у сидений в туре /try (владелец 18.12, TG 7763/7771): ось ответа нейросети не меняется, код решает лишь, какой из двух сторон оси смотрит лицо.
    ~/venvs/scout/bin/python -m pytest tools/scout/tests/test_opus_mebel_tur_sidenya.py -q"""
import math
import os
import sys

from shapely.geometry import Polygon

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)
import opus_mebel_tur as O  # noqa: E402

S = O.rules()['sidenya']
Z47_001 = Polygon([(0, 0), (362, 0), (362, 583), (0, 583)])     # гостиная листа z47-001


def it(tip, c, d, rot):
    return {'type': tip, 'c': list(c), 'w': 210, 'd': d, 'rot': float(rot)}


def zazor_lica(item, rot, poly):
    n = (math.sin(math.radians(rot)), math.cos(math.radians(rot)))
    return O.wall_gap(tuple(item['c']), (-n[0], -n[1]), item['d'] / 2, poly)


def test_pravilo_vklyucheno_v_zhivyh_pravilah():
    assert S['enabled'] == 1 and {'диван', 'кресло', 'пуф'} <= set(S['vidy']) and S['v_stenu_cm'] == 60


def test_z47_001_divan_spinkoj_k_stene_licom_v_komnatu():
    """Кадр владельца 7758: диван rot 90 стоит спинкой в комнату, лицом к стене (зазор 13 см), ТВ-тумба у противоположной стены."""
    sofa, tv = it('диван', (304, 270), 90, 90), it('тв-тумба', (31, 270), 40, 90)
    assert zazor_lica(sofa, 90, Z47_001) < 60
    rot, why = O.storona_sidenya(sofa, [tv], Z47_001, S)
    assert (rot, why) == (270.0, 'storona')
    assert zazor_lica(sofa, rot, Z47_001) > 200


def test_ось_ответа_не_меняется_только_сторона():
    for r0 in (0, 90, 180, 270):
        for c in ((60, 100), (300, 500), (181, 290), (40, 560)):
            rot, _ = O.storona_sidenya(it('диван', c, 90, r0), [], Z47_001, S)
            assert (rot - r0) % 180 == 0


def test_10_divanov_ni_odin_ne_licom_v_stenu():
    """Диваны у каждой из четырёх стен, обе стороны оси в ответе: после правила лицо не ближе 60 см к стене."""
    spots = [((304, 270), 90), ((304, 270), 270), ((58, 270), 90), ((58, 270), 270), ((181, 540), 0), ((181, 540), 180),
             ((181, 45), 0), ((181, 45), 180), ((60, 500), 90), ((300, 80), 270)]
    for c, r0 in spots:
        sofa = it('диван', c, 90, r0)
        rot, _ = O.storona_sidenya(sofa, [], Z47_001, S)
        assert zazor_lica(sofa, rot, Z47_001) >= 60, (c, r0, rot)


def test_kreslo_u_steny_ne_licom_v_stenu():
    """Кресло 44–58 см до стены лицом (лист z47-007/013/020/021): после правила лицо смотрит в комнату."""
    for r0, c in ((0, (176, 560)), (180, (176, 560)), (90, (320, 300)), (270, (320, 300))):
        k = it('кресло', c, 85, r0)
        rot, _ = O.storona_sidenya(k, [], Z47_001, S)
        assert zazor_lica(k, rot, Z47_001) > 150, (c, r0, rot)


def test_ne_u_steny_licom_k_yakoryu():
    sofa, tv = it('диван', (181, 290), 90, 0), it('тв-тумба', (181, 20), 40, 0)
    rot, why = O.storona_sidenya(sofa, [tv], Z47_001, S)
    assert (rot, why) == (180.0, 'storona')
    tv2 = it('столик', (181, 560), 60, 0)
    assert O.storona_sidenya(sofa, [tv2], Z47_001, S) == (0.0, None)


def test_storozh_razvorachivaet_lico_iz_steny():
    """Якорь по скалярному произведению сзади-сбоку: лицо выбрано к стене ближе 60 см, якоря впереди нет — сторож разворачивает на 180."""
    sofa, stol = it('диван', (181, 100), 90, 0), it('столик', (360, 30), 60, 0)
    rot, why = O.storona_sidenya(sofa, [stol], Z47_001, S)
    assert (rot, why) == (0.0, 'storozh')
    assert zazor_lica(sofa, rot, Z47_001) >= 60


def test_storozh_ne_trogaet_lico_k_tv_u_steny():
    """ТВ-тумба стоит у той стены, куда смотрит диван, — «стена» за ней не в счёт."""
    sofa, tv = it('диван', (181, 100), 90, 0), it('тв-тумба', (181, 25), 40, 0)
    rot, why = O.storona_sidenya(sofa, [tv], Z47_001, S)
    assert rot == 180.0


def test_ne_menyaem_nekratnyj_ugol_drugoj_vid_i_vyklyuchatel():
    sofa = it('диван', (304, 270), 90, 90)
    assert O.storona_sidenya({**sofa, 'rot': 45.0}, [], Z47_001, S) == (45.0, None)
    assert O.storona_sidenya(it('стол', (304, 270), 90, 90), [], Z47_001, S) == (90.0, None)
    assert O.storona_sidenya(it('шкаф', (304, 270), 90, 90), [], Z47_001, S) == (90.0, None)
    assert O.storona_sidenya(sofa, [], Z47_001, {**S, 'enabled': 0}) == (90.0, None)
