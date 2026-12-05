"""Тесты правила замены второго прохода (T-20261205-28). Без листа и замера: подставные планы и оценки."""
import copy
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import zamena as Z  # noqa: E402


def kvartira(area=(12.0, 9.0), okna=2, vhod=True, zamknut=True):
    """прямоугольник 4×5 м из 4 наружных стен + перегородка → 2 комнаты, подписи площади `area`."""
    w = [
        {'id': 'a', 'from': [0, 0], 'to': [4, 0], 'kind': 'exterior', 'thickness': 0.3},
        {'id': 'b', 'from': [4, 0], 'to': [4, 5], 'kind': 'exterior', 'thickness': 0.3},
        {'id': 'c', 'from': [4, 5], 'to': [0, 5], 'kind': 'exterior', 'thickness': 0.3},
        {'id': 'd', 'from': [0, 5], 'to': [0, 0], 'kind': 'exterior', 'thickness': 0.3},
        {'id': 'p', 'from': [0, 3], 'to': [4, 3], 'kind': 'interior', 'thickness': 0.1},
    ]
    if not zamknut:
        w = [x for x in w if x['id'] != 'd']
    op = [{'id': 'win%d' % i, 'wall': 'a', 'type': 'window', 'offset': 0.5 + 1.5 * i, 'width': 1.0} for i in range(okna)]
    if vhod:
        op.append({'id': 'd_entrance', 'wall': 'c', 'type': 'door', 'offset': 1.0, 'width': 0.9})
    rooms = [{'id': 'r1', 'name': '1', 'area': area[0], 'polygon': [[0, 0], [4, 0], [4, 3], [0, 3]]},
             {'id': 'r2', 'name': '2', 'area': area[1], 'polygon': [[0, 3], [4, 3], [4, 5], [0, 5]]}]
    return {'version': 1, 'units': 'm', 'levels': [{'id': 'L1', 'walls': w, 'openings': op, 'rooms': rooms}]}


FIT = {'scale_px_per_unit_cm': 1.0, 'shift_px': [10.0, 10.0], 'rot_deg': 0.0, 'rot_center_cm': None, 'flipy': False}
NEHOR = {'horoshij': False, 'mesto_verno': True, 'sten_na_linii': 3, 'sten': 10}
HOR = {'horoshij': True, 'mesto_verno': True, 'sten_na_linii': 9, 'sten': 10}


def imena(prov):
    return {p['imya']: p['proshla'] for p in prov}


def test_ploshchad_i_oshibka():
    assert Z.ploshchad_m2([[0, 0], [4, 0], [4, 3], [0, 3]]) == pytest.approx(12.0)
    e = Z.oshibka_ploshchadej(kvartira(area=(12.0, 10.0)))   # полигоны 12 и 8 м²
    assert e['n'] == 2 and e["srednyaya"] == pytest.approx(0.1)
    p = kvartira(area=(12.0, 8.0))
    p['units'] = 'cm'
    p['levels'][0]['rooms'][0]['polygon'] = [[0, 0], [400, 0], [400, 300], [0, 300]]
    p['levels'][0]['rooms'][1]['polygon'] = [[0, 300], [400, 300], [400, 500], [0, 500]]
    assert Z.oshibka_ploshchadej(p)['srednyaya'] == pytest.approx(0.0)


def test_kontur():
    assert Z.kontur(kvartira())['zamknut'] is True
    k = Z.kontur(kvartira(zamknut=False))
    assert k['zamknut'] is False and k['vislyachih'] == 2
    p = kvartira()
    p['levels'][0]['walls'][1]['from'] = [4.1, 0.05]            # стык в пределах допуска — всё ещё замкнут
    assert Z.kontur(p)['zamknut'] is True
    p['levels'][0]['walls'][1]['from'] = [4.6, 0.0]             # щель 0,6 м — висячие концы
    assert Z.kontur(p)['zamknut'] is False


def test_vhod():
    assert Z.vhod_est(kvartira()) and not Z.vhod_est(kvartira(vhod=False))


def test_okna_px_i_pokrytie():
    a = Z.okna_px(kvartira(okna=2), FIT)
    assert len(a) == 2 and a[0][0] == pytest.approx(10 + 100.0) and a[0][1] == pytest.approx(10.0) and a[0][2] == pytest.approx(100.0)
    assert Z.okna_pokryto(a, a) == 1.0
    assert Z.okna_pokryto(a, a[:1]) == pytest.approx(0.5)
    assert Z.okna_pokryto(a, []) == 0.0
    assert Z.okna_pokryto([], []) == 1.0


def test_proverki_vse_prohodyat():
    star, nov = kvartira(area=(12.0, 9.0)), kvartira(area=(12.0, 8.0))
    assert all(imena(Z.proverki(star, nov, FIT, FIT)).values())
    assert len(Z.proverki(star, nov, FIT, FIT)) == 5


def test_proverki_kazhdaya_lovit():
    star = kvartira()
    odna = copy.deepcopy(star)
    odna['levels'][0]['rooms'] = odna['levels'][0]['rooms'][:1]
    assert imena(Z.proverki(star, odna, FIT, FIT))['комнат'] is False
    assert imena(Z.proverki(odna, star, FIT, FIT))['комнат'] is True                 # комнат больше — можно
    assert imena(Z.proverki(star, kvartira(area=(20.0, 20.0)), FIT, FIT))['площади'] is False
    bez = kvartira()
    for r in bez['levels'][0]['rooms']:
        r.pop('area')
    assert imena(Z.proverki(star, bez, FIT, FIT))['площади'] is False               # подписи потеряны
    assert imena(Z.proverki(bez, star, FIT, FIT))['площади'] is True                # у нынешнего подписей нет — неприменимо
    assert imena(Z.proverki(star, kvartira(zamknut=False), FIT, FIT))['контур'] is False
    assert imena(Z.proverki(star, kvartira(vhod=False), FIT, FIT))['вход'] is False
    assert imena(Z.proverki(star, kvartira(okna=0), FIT, FIT))['окна'] is False
    assert imena(Z.proverki(kvartira(okna=0), star, FIT, FIT))['окна'] is True      # окон не было — терять нечего


def test_okna_bez_privyazok_po_shirine():
    assert imena(Z.proverki(kvartira(okna=2), kvartira(okna=2)))['окна'] is True
    assert imena(Z.proverki(kvartira(okna=2), kvartira(okna=1)))['окна'] is False


def test_komnatnost_obyavleniya():
    p = kvartira()
    assert imena(Z.proverki(p, p, FIT, FIT, komnat_obyavl=2))['комнат'] is True
    assert imena(Z.proverki(p, p, FIT, FIT, komnat_obyavl=3))['комнат'] is False


def test_reshenie_tablica():
    star, nov = kvartira(), kvartira()
    prov = Z.proverki(star, nov, FIT, FIT)
    assert Z.reshenie(NEHOR, HOR, prov)['zamenit'] is True
    r = Z.reshenie(HOR, HOR, prov)
    assert r['zamenit'] is False and 'хорош' in r['prichina']                      # хорошие не трогаем
    assert Z.reshenie(NEHOR, NEHOR, prov)['zamenit'] is False
    bad = Z.proverki(star, kvartira(vhod=False), FIT, FIT)
    r = Z.reshenie(NEHOR, HOR, bad)
    assert r['zamenit'] is False and 'вход' in r['prichina']
    assert Z.reshenie(NEHOR, HOR, prov, vid='render_3d')['zamenit'] is False


def test_opredelenie_to_zhe_chto_na_sajte():
    """замена опирается на horoshij.ocenka: на листе «не легло» новый не может быть хорошим."""
    import horoshij as H
    steny = {str(i): 'на линии' for i in range(10)}
    novye = [{'id': str(i), 'klass': 'на линии', 'dlina_cm': 300} for i in range(10)]
    plan = kvartira()
    plan['levels'][0]['walls'] = [{'id': str(i), 'from': [0, i], 'to': [1, i], 'kind': 'interior'} for i in range(10)]
    assert H.ocenka('floor_plan', 'легло', steny, novye, plan=plan, vkl_d=True, opredelenie='В3')['horoshij'] is True
    assert H.ocenka('floor_plan', 'не легло', steny, novye, plan=plan, vkl_d=True, opredelenie='В3')['horoshij'] is False
