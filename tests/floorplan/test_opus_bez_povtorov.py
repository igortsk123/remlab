"""Z27 (план fon-try-07, Ф3): режим 2 не ставит одну и ту же модель в двух комнатах квартиры, пока есть другая подходящая (`bez_povtorov` в
`rules/opus-mebel-tur.json`, по умолчанию выключено). Выбор — `vybrat`; сквозная проверка — настоящий лист с двумя спальнями (кровать 200×160 и
шкаф 120×55 в каждой, `tests/fixtures/opus-pustye-komnaty-*.json`)."""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'scout'))

import opus_mebel_tur as T  # noqa: E402

FX = Path(__file__).resolve().parents[1] / 'fixtures'
CFG = {'storona_max': 1.8, 'proporciya_max': 1.6, 'bez_korobok': 1, 'ploskie': {'ковёр': ['products:ковёр']},
       'bez_povtorov': {'enabled': 1, 'dobavka_max': 0.25}}


def tov(sid, w, d, h=50.0, msid='m'):
    return {'sid': sid, 'msid': sid if msid == 'm' else msid, 'w': float(w), 'd': float(d), 'h': h, 'name': sid, 'img': None, 'origin': 'products',
            'role': 'x', 'foto': None}


def test_zanyatyj_zamenyaetsya_blizhajshim_svobodnym():
    cat = {'кровать': [tov('a', 200, 160), tov('b', 190, 150), tov('c', 120, 50)]}
    assert T.vybrat('кровать', 200, 160, cat, CFG, set())[0]['sid'] == 'a'           # ничего не занято — прежний выбор
    p, why, povtor = T.vybrat('кровать', 200, 160, cat, CFG, {'a'})
    assert (p['sid'], why, povtor) == ('b', '', '')                                   # «a» стоит в другой комнате — берём «b»
    assert T.vybrat('кровать', 200, 160, cat, CFG, {'a', 'b'})[2] != ''               # остался «c», он не по форме — повтор


def test_povtor_s_prichinoj_a_ne_hudshaya_posadka():
    odin = {'кровать': [tov('a', 200, 160)]}
    assert T.vybrat('кровать', 200, 160, odin, CFG, {'a'}) == (odin['кровать'][0], '', 'нет другой')
    # свободный есть, но по размеру сильно хуже (сумма |ln| 0,69 > 0,25) — повтор «хуже посадка»; модель без mesh вне выбора
    hud = {'кровать': [tov('a', 200, 160), tov('b', 120, 100), tov('n', 200, 160, msid=None)]}
    p, why, povtor = T.vybrat('кровать', 200, 160, hud, CFG, {'a'})
    assert (p['sid'], povtor) == ('a', 'хуже посадка')


def test_vyklyucheno_ili_pusto_prezhnij_vybor():
    cat = {'кровать': [tov('a', 200, 160), tov('b', 190, 150)]}
    off = {**CFG, 'bez_povtorov': {'enabled': 0, 'dobavka_max': 0.25}}
    assert T.vybrat('кровать', 200, 160, cat, off, {'a'}) == (cat['кровать'][0], '', '')
    assert T.vybrat('кровать', 200, 160, cat, {k: v for k, v in CFG.items() if k != 'bez_povtorov'}, {'a'})[0]['sid'] == 'a'
    assert T.vybrat('кровать', 200, 160, {}, CFG, {'a'}) == (None, 'нет товара', '')


def test_koverok_tozhe_ne_povtoryaetsya():
    cat = {'ковёр': [tov('r1', 200, 300, msid=None), tov('r2', 190, 290, msid=None), tov('r3', 80, 120, msid=None)]}
    assert T.vybrat('ковёр', 200, 300, cat, CFG, {'r1'})[0]['sid'] == 'r2'
    assert T.vybrat('ковёр', 200, 300, {'ковёр': [cat['ковёр'][0], cat['ковёр'][2]]}, CFG, {'r1'})[2] == 'хуже посадка'


def _sdelat(monkeypatch, vklyucheno: bool):
    res = json.loads((FX / 'opus-pustye-komnaty-result.json').read_text(encoding='utf-8'))
    plan = json.loads((FX / 'opus-pustye-komnaty-plan.json').read_text(encoding='utf-8'))
    orig = T.rules
    monkeypatch.setattr(T, 'rules', lambda: {**orig(), 'bez_povtorov': {'enabled': int(vklyucheno), 'dobavka_max': 0.25}})
    cat = {'кровать': [tov('bed1', 200, 160), tov('bed2', 195, 155)], 'шкаф': [tov('wardrobe', 120, 55)]}
    return T.build('PustyeKomnaty0000000000', res, plan, catalog=cat)


def _predmety(data):
    return {v['room_id']: {i['role']: i['sku'].get('msid') for i in v['items']} for v in data['variants']}


def test_dve_spalni_raznye_krovati(monkeypatch):
    data, st = _sdelat(monkeypatch, True)
    p = _predmety(data)
    krovati = {r: x['кровать'] for r, x in p.items() if 'кровать' in x}
    assert len(krovati) == 2 and len(set(krovati.values())) == 2, krovati
    # шкаф в каталоге один — повтор допустим и записан с причиной
    assert [x['pochemu'] for x in st['povtory'] if x['type'] == 'шкаф'] == ['нет другой']
    assert not [x for x in st['povtory'] if x['type'] == 'кровать']


def test_vyklyucheno_vyvod_prezhnij(monkeypatch):
    data, st = _sdelat(monkeypatch, False)
    krovati = [x['кровать'] for x in _predmety(data).values() if 'кровать' in x]
    assert krovati == ['bed1', 'bed1'] and st['povtory'] == []          # −контроль: без правила обе спальни получают одну и ту же кровать


def test_postavlyaemoe_pravilo_vyklyucheno():
    r = T.rules()['bez_povtorov']
    assert r['enabled'] == 0 and r['dobavka_max'] > 0
