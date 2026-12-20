"""Z95 (владелец TG 5786, «другие предметы все пересмотри»): нейросеть даёт место и ось, лицо — код. Унитаз, раковина, стиральная машина,
вешалка — задом к ближней стене (`storona_po_tipu.k_stene_dop`); стул — лицом к ближнему столу с любой из 4 сторон (`storona_po_tipu.stul_4`);
перевыпуск применяет к перенесённой мебели и правило сидений (`sidenya`), значки 2D — тем же поворотом, что 3D.
    ~/venvs/scout/bin/python -m pytest tools/scout/tests/test_opus_mebel_tur_storona_z95.py -q"""
import math
import os
import sys

from shapely.geometry import Polygon

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)
import opus_mebel_tur as O  # noqa: E402
import trial_bundle as TB  # noqa: E402
from test_trial_bundle import CTX, DOOR, JOB, WINDOW, panel, result, room  # noqa: E402

CFG = O.rules()
T = CFG['storona_po_tipu']
VYKL = {**T, 'k_stene_dop': {**T['k_stene_dop'], 'enabled': 0}, 'stul_4': {**T['stul_4'], 'enabled': 0}}
SANUZEL = Polygon([(0, 0), (200, 0), (200, 250), (0, 250)])
KOMNATA = Polygon([(0, 0), (350, 0), (350, 400), (0, 400)])
STOL = {'type': 'стол обеденный', 'c': [175, 200], 'w': 120, 'd': 80, 'rot': 0.0}


def it(tip, c, w, d, rot):
    return {'type': tip, 'c': list(c), 'w': w, 'd': d, 'rot': float(rot)}


def zazor_spiny(item, rot, poly):
    return O.wall_gap(tuple(item['c']), (math.sin(math.radians(rot)), math.cos(math.radians(rot))), item['d'] / 2, poly)


def test_vyklyuchateli_vklyucheny():
    assert T['k_stene_dop']['enabled'] == 1 and set(T['k_stene_dop']['vidy']) == {'унитаз', 'раковина', 'стиральная машина', 'вешалка'}
    assert T['stul_4']['enabled'] == 1 and T['stul_4']['kvadrat_do_cm'] == 15
    assert not set(T['k_stene_dop']['vidy']) & set(T['k_stene'])                     # один источник: виды Z95 — только в своём списке


def test_santehnika_i_veshalka_zadom_k_stene():
    """Сотня v18: унитаз без поворота → rot 0 → лицом вниз листа, бачком от стены (37 из 94 лицом в стену)."""
    for tip, w, d in (('унитаз', 40, 65), ('раковина', 60, 45), ('стиральная машина', 60, 60), ('вешалка', 60, 40)):
        x = it(tip, (100, 250 - d / 2), w, d, 0)                                         # лицо к нижней стене вплотную
        rot, why = O.storona_po_tipu(x, [], SANUZEL, T)
        assert (rot, why) == (180.0, 'storona') and zazor_spiny(x, rot, SANUZEL) < 1, tip
        assert O.storona_po_tipu(x, [], SANUZEL, VYKL) == (0.0, None), tip              # выключено — как в ответе
        verno = it(tip, (100, d / 2), w, d, 0)                                           # спиной к верхней стене — верно, не трогаем
        assert O.storona_po_tipu(verno, [], SANUZEL, T) == (0.0, None), tip
        for r0 in (0, 90, 180, 270):                                                     # ось ответа не меняется
            assert O.storona_po_tipu(it(tip, (30, 125), w, d, r0), [], SANUZEL, T)[0] % 180 == r0 % 180, (tip, r0)


def test_stul_na_4_storony_k_stolu():
    """Сотня v18: 75 из 287 стульев боком к столу — стол сбоку оси ответа, а правило знало только rot/rot+180."""
    for c, r0, ok in (((90, 200), 0, 90.0), ((260, 200), 0, 270.0), ((175, 270), 90, 180.0), ((175, 130), 270, 0.0)):
        rot, why = O.storona_po_tipu(it('стул', c, 45, 45, r0), [STOL], KOMNATA, T)
        assert (rot, why) == (ok, 'storona'), (c, r0)
        assert O.storona_po_tipu(it('стул', c, 45, 45, ok), [STOL], KOMNATA, T) == (ok, None)     # уже к столу — не трогаем
    assert O.storona_po_tipu(it('стул', (90, 200), 45, 45, 0), [STOL], KOMNATA, VYKL) == (0.0, None)
    assert O.storona_po_tipu(it('стул', (90, 200), 45, 70, 0), [STOL], KOMNATA, T) == (0.0, None)  # не квадратный — пятно повернулось бы
    assert O.storona_po_tipu(it('стул', (100, 125), 45, 45, 0), [STOL], KOMNATA, T) == (0.0, None)  # стол по диагонали — не решить
    assert O.storona_po_tipu(it('стул рабочий', (175, 60), 50, 50, 90),
                             [{**STOL, 'type': 'стол рабочий', 'c': [175, 20]}], KOMNATA, T) == (180.0, 'storona')


GEO = {'poly': [[0, 0], [350, 0], [350, 400], [0, 400]], 'poly_openings': []}


def predmet(role, x, y, w, d, rot):
    return {'role': role, 'x': float(x), 'y': float(y), 'w': w, 'd': d, 'rot': float(rot), 'h': 50, 'sku': {}}


def test_perevypusk_sidenya_stul_i_unitaz():
    """Перевыпуск переносит мебель готового тура: теперь к ней применяются и сиденья, и Z95 — как у сборки."""
    items = [predmet('диван', 175, 355, 200, 90, 0),                                   # лицом в нижнюю стену
             predmet('стол обеденный', 175, 200, 120, 80, 0), predmet('стул', 90, 200, 45, 45, 0),
             predmet('унитаз', 320, 30, 40, 65, 180)]                                     # лицом в верхнюю стену
    new, rep = O.perenesennaya_komnata(items, GEO, (0, 0), KOMNATA, T, [])
    assert [i['rot'] for i in new] == [180.0, 0.0, 90.0, 0.0]
    assert sorted(x['pochemu'] for x in rep['povernuto']) == ['sidenya_storona', 'storona', 'storona']
    assert [i['x'] for i in new] == [i['x'] for i in items] and [i['rot'] for i in items] == [0.0, 0.0, 0.0, 180.0]   # место то же, вход не тронут
    again, rep2 = O.perenesennaya_komnata(new, GEO, (0, 0), KOMNATA, T, [])
    assert again == new and rep2['povernuto'] == []                                      # второй перевыпуск ничего не меняет
    bez = O.perenesennaya_komnata(items, GEO, (0, 0), KOMNATA, VYKL, [], scfg={**CFG['sidenya'], 'enabled': 0})[0]
    assert [i['rot'] for i in bez] == [0.0, 0.0, 0.0, 180.0]                              # всё выключено — как было


SANUZEL_STOL = {'units': 'm', 'levels': [{'furniture': [
    {'id': 'f1', 'type': 'стиральная машина', 'room': 'r1', 'center': [4.7, 3.5], 'size': [0.6, 0.6], 'rotation': 90},   # лицом в правую стену
    {'id': 'f2', 'type': 'стол обеденный', 'room': 'r1', 'center': [1.5, 2.0], 'size': [1.2, 0.8]},
    {'id': 'f3', 'type': 'стул', 'room': 'r1', 'center': [0.7, 2.0], 'size': [0.45, 0.45]}]}]}   # слева от стола, без поворота — боком


def test_sborka_2d_kak_3d(monkeypatch):
    monkeypatch.setattr(TB, 'scene_live', lambda skus: {})
    res = result(panel('p0', [room('r1', 'living', name='Гостиная')], [WINDOW, DOOR]))
    data, st = O.build(JOB, res, SANUZEL_STOL, catalog={}, ctx=CTX)
    items = {i['role']: i for i in data['variants'][0]['items']}
    znachki = {f['type']: f for f in data['trial']['panels'][0]['furniture']}
    assert (items['стиральная машина']['rot'], items['стул']['rot']) == (270.0, 90.0)
    for tip in ('стиральная машина', 'стул'):
        assert znachki[tip]['rot'] == (-items[tip]['rot']) % 360, tip                     # значок 2D = предмет 3D
    assert st['po_tipu']['storona'] >= 2
