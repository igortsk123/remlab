"""test_tkan_22.py — Z4292: таблица «Ткань» (tkan-22.tsv) и код tkan_22.py.
Чего держим: материал — из КАРТОЧКИ (цитата с полем, не фото); UNKNOWN и «плитки нет» всегда с причиной; плитка — только GODEN нужного класса;
масштаб — повторы по реальным см, граница по большей стороне; общее слово «ткань» — не тип. Без сети, без платного.
  python -m pytest tools/assets/p67_tkan -q -p no:cacheprovider   (CI, job assets часть 3)"""
import csv
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import tkan_22 as T  # noqa: E402

TSV = os.path.join(HERE, 'tkan-22.tsv')


def _bib(*obr):
    return {'obrazcy': [dict(kategoriya='tkan', masshtab={'sm': sm, 'status': 'izvesten'}, id=i, klass=k, status=st) for (i, k, st, sm) in obr]}


BIB = _bib(('v1', 'велюр', 'GODEN', 25.0), ('r1', 'рогожа', 'GODEN', 20.0), ('b1', 'букле', 'KANDIDAT', 10.0), ('r2', 'рогожа', 'KLASS_NE_PODTVERZHDEN', 5.0))


def _k(params=None, name='Диван', opis='', cat=''):
    return {'name': name, 'params': params or {}, 'description': opis, 'category_path': cat}


# ---- тип из карточки ----
def test_tip_iz_haracteristiki_obivki_pervee_nazvaniya():
    t = T.tip_iz_kartochki(_k({'Тип обивки': 'велюр'}, name='Пуф рогожка'))
    assert t['tip'] == 'велюр' and t['pole'] == 'характеристика «Тип обивки»' and 'велюр' in t['citata']


def test_tip_iz_nazvaniya_kogda_v_harakteristikah_net():
    t = T.tip_iz_kartochki(_k({}, name='Кровать Букле Бежевый'))
    assert t['tip'] == 'букле' and t['pole'] == 'название'


def test_obshchee_slovo_tkan_ne_tip():
    t = T.tip_iz_kartochki(_k({'Тип обивки: Материал сиденья': 'Ткань'}, name='Кресло'))
    assert t['tip'] == 'ткань' and 'не назван' in t['prichina']
    r = T.stroka('x', _k({'Тип обивки: Материал сиденья': 'Ткань'}), BIB)
    assert r['status'] == 'UNKNOWN' and r['prichina']


def test_tehnicheskaya_tkan_i_cvet_ne_obivka():
    t = T.tip_iz_kartochki(_k({'Техническая ткань': 'файбертекс', 'Цвет обивки': 'серый', 'Материал каркаса': 'ДСП'}))
    assert t['tip'] is None and t['prichina']


def test_dva_raznyh_tipa_v_harakteristikah_spor():
    t = T.tip_iz_kartochki(_k({'Тип обивки': 'велюр', 'Обивка: Ткань 1': 'Кларинс рогожка'}))
    assert t['tip'] is None and 'два разных типа' in t['prichina']


def test_net_kartochki_prichina():
    r = T.tip_iz_kartochki(None)
    assert r['tip'] is None and r['prichina'] == 'нет карточки товара'


def test_konkretnyj_tip_vyigryvaet_u_obshchego_slova():
    assert T.tip_v_tekste('ткань шенилл')[0] == 'шенилл'


# ---- плитка ----
def test_plitka_tolko_goden_nuzhnogo_klassa():
    assert T.plitka(BIB, 'велюр')[0] in ('v1', 'v0')
    i, sm, pr, st = T.plitka(BIB, 'букле')
    assert i is None and st == {'KANDIDAT': 1}


def test_net_plitki_nazyvaet_statusy_klassa():
    r = T.stroka('x', _k({'Тип обивки': 'букле'}), BIB)
    assert r['status'] == 'NET_PLITKI' and r['plitka_est'] == 'нет' and 'KANDIDAT 1' in r['prichina']


def test_klass_ne_zaveden_v_biblioteke_eto_net_plitki():
    r = T.stroka('x', _k({'Тип обивки': 'флок'}), BIB)
    assert r['status'] == 'NET_PLITKI' and 'не заведён' in r['prichina']


def test_nehvataet_schitaet_po_tipam():
    rows = [dict(status='NET_PLITKI', tip='букле'), dict(status='NET_PLITKI', tip='букле'), dict(status='OK', tip='велюр')]
    assert T.nehvataet(rows) == {'букле': 2}


# ---- масштаб ----
def test_masshtab_povtory_po_realnym_sm():
    k = _k({'Тип обивки': 'рогожка', 'Размеры: Длина габаритная': '100см', 'Размеры: Ширина габаритная': '60 см', 'Размеры: Высота габаритная': '0,4 м'})
    r = T.stroka('x', k, BIB)
    assert r['status'] == 'OK' and r['plitka_sm'] == '20' and r['razmer_a_sm'] == '100' and r['razmer_b_sm'] == '60'
    assert r['povtorov_a'] == '5.0' and r['povtorov_b'] == '3.0' and r['razmer_istochnik'] == 'карточка'


def test_gabarity_edinicy_mm_sm_m():
    assert T._santimetry('510 мм') == 51.0 and T._santimetry('2,5м') == 250.0 and T._santimetry('51см') == 51.0
    assert T._santimetry('много') is None


def test_granica_po_bolshej_storone_malaya_storona_mozhet_byt_menshe_dvuh():
    k = _k({'Тип обивки': 'рогожка', 'Размеры: Длина габаритная': '50см', 'Размеры: Ширина габаритная': '20см'})
    r = T.stroka('x', k, BIB)
    assert r['status'] == 'OK' and float(r['povtorov_b']) < 2 <= float(r['povtorov_a'])


def test_granica_slishkom_malo_i_mnogo_povtorov_unknown():
    k = _k({'Тип обивки': 'рогожка', 'Размеры: Длина габаритная': '30см', 'Размеры: Ширина габаритная': '20см'})
    r = T.stroka('x', k, BIB)
    assert r['status'] == 'UNKNOWN' and 'вне границ' in r['prichina']
    k = _k({'Тип обивки': 'рогожка', 'Размеры: Длина габаритная': '9000см', 'Размеры: Ширина габаритная': '2000см'})
    assert T.stroka('x', k, BIB)['status'] == 'UNKNOWN'


def test_net_gabaritov_unknown_s_prichinoj_a_tablica_ih_dayot():
    k = _k({'Тип обивки': 'рогожка'})
    r = T.stroka('x', k, BIB)
    assert r['status'] == 'UNKNOWN' and 'габарит' in r['prichina']
    r = T.stroka('x', k, BIB, ({'dl': 100.0, 'sh': 60.0, 'vy': 40.0}, 'каталог:param'))
    assert r['status'] == 'OK' and r['razmer_istochnik'] == 'каталог:param'


def test_obrazec_bez_razmera_povtora_unknown():
    r = T.stroka('x', _k({'Тип обивки': 'велюр', 'Размеры: Длина габаритная': '80см', 'Размеры: Ширина габаритная': '50см'}), _bib(('v0', 'велюр', 'GODEN', None)))
    assert r['status'] == 'UNKNOWN' and 'размер повтора' in r['prichina']


# ---- сборка по манифесту ----
def test_sobrat_tolko_tovary_s_obivkoj_nomer_iz_manifesta():
    man = [{'n': 7, 'polnyj_id': '1_a'}, {'n': 8, 'polnyj_id': '1_b'}, {'n': 9, 'polnyj_id': '1_c'}]
    kar = {'k1': dict(_k({'Тип обивки': 'велюр'}), shop_mid=1, external_id='a'), 'k2': dict(_k({'Материал каркаса': 'ДСП'}), shop_mid=1, external_id='b'), 'k3': None}
    rows = T.sobrat(man, kar, BIB)
    assert [r['pid'] for r in rows] == ['n7']


# ---- выданная таблица ----
def _rows():
    with open(TSV, encoding='utf-8') as f:
        return list(csv.DictReader(f, delimiter='\t'))


def test_tsv_kolonki_i_nepustaya():
    rows = _rows()
    assert rows and list(rows[0].keys()) == T.KOLONKI
    assert len({r['pid'] for r in rows}) == len(rows)


def test_tsv_statusy_i_prichiny():
    for r in _rows():
        assert r['status'] in ('OK', 'UNKNOWN', 'NET_PLITKI'), r['pid']
        if r['status'] != 'OK':
            assert r['prichina'].strip(), 'не OK без причины: ' + r['pid']


def test_tsv_material_iz_kartochki_a_ne_po_foto():
    for r in _rows():
        assert r['tip'] and r['tip'] != 'ткань' or r['status'] == 'UNKNOWN', r['pid']
        assert r['pole'] and r['citata'], 'нет поля и цитаты карточки: ' + r['pid']
        assert 'фото' not in r['pole'], r['pid']
        if r['tip'] and r['tip'] != 'ткань':
            rx = dict(T.TIPY)[r['tip']]
            assert re.search(rx, r['citata'].lower()), 'цитата не содержит слова типа: ' + r['pid']


def test_tsv_plitka_est_soglasovana_s_polyami():
    for r in _rows():
        if r['status'] == 'NET_PLITKI':
            assert r['plitka_est'] == 'нет' and not r['plitka_id'], r['pid']
        if r['status'] == 'OK':
            assert r['plitka_est'] == 'да' and r['plitka_id'] and r['plitka_sm'], r['pid']
            assert r['razmer_istochnik'] and T.GRANICA_MIN <= float(r['povtorov_a']) <= T.GRANICA_MAX, r['pid']
            assert abs(float(r['povtorov_a']) - float(r['razmer_a_sm']) / float(r['plitka_sm'])) < 0.06, r['pid']


def test_tsv_tip_s_plitkoj_i_bez_soglasovany_po_tipu():
    """плитка есть только у типов, которые в библиотеке имеют GODEN (велюр, рогожа на 01.01); у остальных — «плитки нет»"""
    est = {r['tip'] for r in _rows() if r['plitka_est'] == 'да'}
    net = {r['tip'] for r in _rows() if r['plitka_est'] == 'нет'}
    assert not (est & net), 'один тип не может быть и с плиткой, и без'


def test_tsv_izvestnye_tovary_iz_otchyota_z4292():
    """сверка с карточками: у этих товаров обивка названа в карточке (номера — только здесь)"""
    r = {x['pid']: x for x in _rows()}
    assert r['n3']['tip'] == 'букле' and r['n3']['status'] == 'NET_PLITKI'
    assert r['n17']['tip'] == 'велюр' and r['n17']['status'] == 'OK'
    assert r['n66']['tip'] == 'шенилл' and r['n66']['status'] == 'NET_PLITKI'
    assert r['n23']['tip'] == 'рогожа'


def test_iskhodnik_bez_nomerov_tovarov():
    kod = open(os.path.join(HERE, 'tkan_22.py'), encoding='utf-8').read()
    assert not re.search(r"['\"]n\d+['\"]", kod), 'номера товаров — только в тестах'


if __name__ == '__main__':
    import pytest
    sys.exit(pytest.main([__file__, '-q', '-p', 'no:cacheprovider']))
