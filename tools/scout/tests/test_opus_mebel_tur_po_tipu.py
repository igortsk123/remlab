"""Сторона лица по типу в туре /try (владелец 19.12, TG 8103): кровать изголовьем, шкаф/комод/стеллаж/тумбы/кухня задом к ближней стене,
стул лицом к столу. Только разворот на 180° — центр, размер, ось ответа нейросети не меняются; угол не кратен 90 — не трогаем.
    ~/venvs/scout/bin/python -m pytest tools/scout/tests/test_opus_mebel_tur_po_tipu.py -q"""
import math
import os
import sys

from shapely.geometry import Polygon

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)
import opus_mebel_tur as O  # noqa: E402

T = O.rules()['storona_po_tipu']
SPALNYA = Polygon([(0, 0), (350, 0), (350, 400), (0, 400)])


def it(tip, c, w, d, rot):
    return {'type': tip, 'c': list(c), 'w': w, 'd': d, 'rot': float(rot)}


def zazor_spiny(item, rot, poly):
    n = (math.sin(math.radians(rot)), math.cos(math.radians(rot)))
    return O.wall_gap(tuple(item['c']), n, item['d'] / 2, poly)


def test_pravilo_vklyucheno():
    assert T['enabled'] == 1 and {'кровать', 'шкаф', 'комод', 'стеллаж', 'тумба прикроватная'} <= set(T['k_stene']) and T['v_stenu_cm'] == 30
    assert 'диван' not in T['k_stene']                              # сиденья — своим правилом sidenya


def test_krovat_bez_povorota_izgolovem_k_stene():
    """Тур 19.12 08:29 (HMCcv): кровать без поворота в ответе → rot 0 → лицом вниз листа, изголовье в 168 см от стены, ноги у стены."""
    bed = it('кровать', (175, 299), 160, 200, 0)                     # изножье в 1 см от нижней стены
    assert zazor_spiny(bed, 0, SPALNYA) > 150
    rot, why = O.storona_po_tipu(bed, [], SPALNYA, T)
    assert (rot, why) == (180.0, 'storona') and zazor_spiny(bed, rot, SPALNYA) < 5


def test_pravilnaya_ne_trogaetsya_i_os_ne_menyaetsya():
    bed = it('кровать', (175, 101), 160, 200, 0)                     # изголовье у верхней стены, лицо вниз листа — верно
    assert O.storona_po_tipu(bed, [], SPALNYA, T) == (0.0, None)
    for r0 in (0, 90, 180, 270):
        for c in ((30, 200), (320, 200), (175, 30), (175, 370)):
            rot, _ = O.storona_po_tipu(it('шкаф', c, 120, 60, r0), [], SPALNYA, T)
            assert rot % 180 == r0 % 180                              # только сторона одной оси


def test_shkaf_fasadom_v_stenu_razvorot():
    shkaf = it('шкаф', (320, 200), 150, 60, 90)                      # rot 90 → лицо +x, к правой стене в 0 см
    rot, why = O.storona_po_tipu(shkaf, [], SPALNYA, T)
    assert (rot, why) == (270.0, 'storona') and zazor_spiny(shkaf, rot, SPALNYA) < 1


def test_stul_licom_k_stolu():
    stol = it('стол обеденный', (175, 200), 120, 80, 0)
    stul = it('стул', (175, 270), 45, 45, 0)                          # под столом снизу, rot 0 — лицом от стола
    assert O.storona_po_tipu(stul, [stol], SPALNYA, T) == (180.0, 'storona')
    assert O.storona_po_tipu(it('стул', (175, 130), 45, 45, 0), [stol], SPALNYA, T) == (0.0, None)
    assert O.storona_po_tipu(stul, [], SPALNYA, T) == (0.0, None)                       # стола нет — как в ответе
    assert O.storona_po_tipu(it('стул', (175, 270), 45, 45, 90), [stol], SPALNYA, T) == (90.0, None)   # стол сбоку оси


def test_kosoj_divan_i_chuzhie_ne_trogaem():
    assert O.storona_po_tipu(it('кровать', (175, 299), 160, 200, 75), [], SPALNYA, T) == (75.0, None)
    assert O.storona_po_tipu(it('диван', (175, 299), 200, 90, 0), [], SPALNYA, T) == (0.0, None)
    assert O.storona_po_tipu(it('ковёр', (175, 299), 200, 90, 0), [], SPALNYA, T) == (0.0, None)
    assert O.storona_po_tipu(it('кровать', (175, 299), 160, 200, 0), [], SPALNYA, {**T, 'enabled': 0}) == (0.0, None)


def test_posredi_licom_k_seredine():
    kv = Polygon([(0, 0), (400, 0), (400, 400), (0, 400)])
    rot, _ = O.storona_po_tipu(it('комод', (200, 200), 100, 50, 0), [], kv, T)
    assert rot in (0.0, 180.0)                                        # обе стороны одинаково — решает середина, ось та же
