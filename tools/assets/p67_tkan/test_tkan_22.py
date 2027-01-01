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


# ---- Z4327: переплетение рогожки и прогон кандидатов по правилам допуска ----
def _o(i, kl, st, sm=25.0, teg=(), zerno=None, krupnyj=False, biblioteka='ambientCG', kadr=None, glaza=None, klass_podtv=None, **kw):
    o = dict(kategoriya='tkan', id=i, klass=kl, status=st, masshtab={'sm': sm, 'status': 'izvesten' if sm else 'ne_ukazan'}, teg=list(teg), zerno_sko_L=zerno,
             krupnyj_risunok=krupnyj, biblioteka=biblioteka, licenziya='CC0')
    if kadr:
        o['kadr_3d'] = {'itog': kadr, 'tekst': 'кадр рядом с фото'}
    if glaza:
        o['proverka_glazami'] = {'ploskij_kadr_vblizi': glaza, 'na_modeli': 'ne_vypolnena'}
    if klass_podtv:
        o['klass_podtverzhden'] = klass_podtv
    o.update(kw)
    return o


def test_pereplet_sarzha_proveryaetsya_pervoj_a_polotno_po_tegam():
    assert T.pereplet({'teg': ['jeans', 'denim', 'twill', 'weave']}) == 'саржа'
    assert T.pereplet({'teg': ['burlap', 'rough', 'hessian']}) == 'полотно'
    assert T.pereplet({'teg': ['woven', 'weave']}) == 'не указано'
    assert T.pereplet({}) == 'не указано'


def test_rogozha_polotnyanoe_pereplyotenie_vyigryvaet_u_sarzhi():
    bib = {'obrazcy': [_o('a-den', 'рогожа', 'GODEN', 27.1, ['denim', 'twill']), _o('z-bur', 'рогожа', 'GODEN', 27.4, ['burlap', 'hessian'])]}
    assert T.plitka(bib, 'рогожа')[0] == 'z-bur'      # vybrat по id отдал бы a-den (саржу)
    r = T.stroka('x', _k({'Тип обивки': 'рогожка'}), bib)
    assert r['plitka_id'] == 'z-bur' and r['pereplet'] == 'полотно' and r['zamena'] == ''


def test_pereplet_polotno_po_kazhdomu_slovu_otdelno():
    for w in ('burlap', 'hessian', 'linen', 'canvas', 'hopsack', 'poplin', 'tight weave', 'jute', 'sack'):
        assert T.pereplet({'teg': [w]}) == 'полотно', w
    for w in ('twill', 'denim', 'jeans', 'herringbone', 'tweed'):
        assert T.pereplet({'teg': [w, 'linen']}) == 'саржа', w


def test_rogozha_bez_polotna_sarzha_s_pometkoj_zamena():
    bib = {'obrazcy': [_o('den', 'рогожа', 'GODEN', 27.1, ['denim', 'twill']), _o('pop', 'рогожа', 'FAKTURA_NE_VIDNA', 28.0, ['poplin'])]}
    r = T.stroka('x', _k({'Тип обивки': 'рогожка'}), bib)
    assert r['plitka_id'] == 'den' and r['zamena'] == 'саржа вместо рогожи'


def test_polotno_negodnoe_ne_beryotsya_tolko_goden():
    bib = {'obrazcy': [_o('den', 'рогожа', 'GODEN', 27.1, ['denim', 'twill']), _o('bur', 'рогожа', 'KLASS_NE_PODTVERZHDEN', 27.4, ['burlap'])]}
    assert T.plitka(bib, 'рогожа')[0] == 'den'


def test_pereplet_tolko_u_rogozhi_u_drugih_tipov_pusto():
    r = T.stroka('x', _k({'Тип обивки': 'велюр'}), BIB)
    assert r['plitka_est'] == 'да' and r['pereplet'] == '' and r['zamena'] == ''


KAND = {'obrazcy': [
    _o('ext-ne-klass', 'букле', 'KLASS_NE_PODTVERZHDEN', 30.0, ['fabric', 'wool', 'woven'], zerno=3.0),
    _o('ext-towel', 'букле', 'KLASS_NE_PODTVERZHDEN', 30.0, ['boucle', 'towel'], zerno=3.0),
    _o('ext-krupnyj', 'букле', 'KRUPNYJ_RISUNOK', 35.0, ['boucle', 'woven'], zerno=18.0, krupnyj=True),
    _o('ext-gladkij', 'букле', 'FAKTURA_NE_VIDNA', 30.0, ['boucle'], zerno=0.4),
    _o('ext-ok', 'букле', 'GODEN', 30.0, ['boucle'], zerno=2.5),
    _o('gen-kadr-ne-sovpal', 'шенилл', 'KANDIDAT', 5.0, ['шенилл'], zerno=4.0, biblioteka='sgenerirovano-z3473', kadr='ne_sovpalo', glaza='prinyato', klass_podtv='да'),
    _o('gen-kadr-net', 'шенилл', 'KANDIDAT', 5.0, ['шенилл'], zerno=4.0, biblioteka='sgenerirovano-z3473', glaza='prinyato', klass_podtv='да'),
    _o('gen-glaza-ne-prinyaty', 'шенилл', 'PROVERIT_KADRY', 5.0, ['шенилл'], zerno=4.0, biblioteka='sgenerirovano-z3473', kadr='sovpalo', glaza='ne_prinyato', klass_podtv='да'),
    _o('gen-vse-ok', 'шенилл', 'GODEN', 5.0, ['шенилл'], zerno=4.0, biblioteka='sgenerirovano-z3473', kadr='sovpalo', glaza='prinyato', klass_podtv='да'),
    _o('gen-bez-masshtaba', 'шенилл', 'UNKNOWN_MASSHTAB', None, ['шенилл'], zerno=4.0, biblioteka='sgenerirovano-z3473', kadr='sovpalo', glaza='prinyato', klass_podtv='да'),
    _o('velur-ne-v-proverke', 'велюр', 'GODEN', 25.0, ['velvet'], zerno=1.0),
]}


def _kand():
    return {r['id']: r for r in T.proverka_kandidatov(KAND)}


def test_kandidaty_tolko_zaprosennye_klassy():
    r = _kand()
    assert 'velur-ne-v-proverke' not in r and len(r) == 10


def test_kandidaty_klass_po_tegam_a_tovar_s_protivopokazannym_tegom_net():
    r = _kand()
    assert r['ext-ne-klass']['itog'] == 'KLASS_NE_PODTVERZHDEN' and 'нет слова класса' in r['ext-ne-klass']['prichina']
    assert r['ext-towel']['itog'] == 'KLASS_NE_PODTVERZHDEN' and 'towel' in r['ext-towel']['prichina']


def test_kandidaty_krupnyj_risunok_i_faktura_ne_vidna():
    r = _kand()
    assert r['ext-krupnyj']['itog'] == 'KRUPNYJ_RISUNOK'
    assert r['ext-gladkij']['itog'] == 'FAKTURA_NE_VIDNA'


def test_kandidaty_vneshnij_obrazec_proshedshij_vse_pravila_goden_bez_kadra():
    r = _kand()
    assert r['ext-ok']['itog'] == 'GODEN' and r['ext-ok']['soglasovano'] == 'да'


def test_kandidaty_postroennyj_kodom_goden_tolko_s_kadrom_vblizi_i_kadrom_3d_sovpalo():
    r = _kand()
    assert r['gen-kadr-ne-sovpal']['itog'] == 'KADR_3D_NE_SOVPAL' and 'кадр рядом с фото' in r['gen-kadr-ne-sovpal']['prichina']
    assert r['gen-kadr-net']['itog'] == 'KADR_3D_NET'
    assert r['gen-glaza-ne-prinyaty']['itog'] == 'KADR_VBLIZI_NE_PRINYAT'
    assert r['gen-vse-ok']['itog'] == 'GODEN'
    assert r['gen-bez-masshtaba']['itog'] == 'UNKNOWN_MASSHTAB'


def test_kandidaty_postroennyj_kodom_s_klass_podtverzhden_net_ne_goden():
    bib = {'obrazcy': [_o('gen', 'шенилл', 'KLASS_NE_PODTVERZHDEN', 5.0, ['шенилл'], zerno=4.0, biblioteka='sgenerirovano-z3473', kadr='sovpalo', glaza='prinyato', klass_podtv='нет')]}
    assert T.proverka_kandidatov(bib)[0]['itog'] == 'KLASS_NE_PODTVERZHDEN'
    bib['obrazcy'][0].pop('klass_podtverzhden')
    assert T.proverka_kandidatov(bib)[0]['itog'] == 'KLASS_NE_PODTVERZHDEN'      # нет поля — не «да» по умолчанию


def test_sobrat_kladyot_svodku_kandidatov_v_prichinu_net_plitki():
    man = [{'n': 7, 'polnyj_id': '1_a'}]
    kar = {'k1': dict(_k({'Тип обивки': 'шенилл'}), shop_mid=1, external_id='a')}
    bib = {'obrazcy': [_o('gen', 'шенилл', 'KANDIDAT', 5.0, ['шенилл'], zerno=4.0, biblioteka='sgenerirovano-z3473', kadr='ne_sovpalo', glaza='prinyato', klass_podtv='да')]}
    r = T.sobrat(man, kar, bib)[0]
    assert r['status'] == 'NET_PLITKI' and 'не прошёл ни один' in r['prichina'] and 'не сошёлся 1' in r['prichina']


def test_kandidaty_kadr_ne_sovpal_zakryvaet_dopusk_i_u_vneshnego_obrazca():
    bib = {'obrazcy': [_o('ext', 'букле', 'GODEN', 30.0, ['boucle'], zerno=2.5, kadr='ne_sovpalo')]}
    r = T.proverka_kandidatov(bib)[0]
    assert r['itog'] == 'KADR_3D_NE_SOVPAL' and r['soglasovano'] == 'НЕТ'      # паспорт говорил GODEN, правила — нет: расхождение видно


def test_kandidaty_soglasovano_schitaetsya_po_goden_a_ne_po_tekstu_statusa():
    r = _kand()
    assert r['gen-kadr-net']['soglasovano'] == 'да' and r['ext-ne-klass']['soglasovano'] == 'да'


def test_svodka_kandidatov_po_klassu_schet_po_prichinam():
    rows = T.proverka_kandidatov(KAND)
    sv = T.svodka_kandidatov(rows, 'букле')
    assert 'класс не подтверждён тегами 2' in sv and 'крупный рисунок 1' in sv and sv.startswith('класс не подтверждён')
    assert T.svodka_kandidatov(rows, 'мех') == ''


def test_net_plitki_prichina_soderzhit_svodku_kandidatov():
    bib2 = {'obrazcy': [o for o in KAND['obrazcy'] if o['id'] in ('gen-kadr-ne-sovpal', 'gen-kadr-net')]}
    r2 = T.stroka('x', _k({'Тип обивки': 'шенилл'}), bib2, None, T.proverka_kandidatov(bib2))
    assert r2['status'] == 'NET_PLITKI' and 'не прошёл ни один' in r2['prichina'] and 'кадр на 3D-модели рядом с фото не сошёлся 1' in r2['prichina']


def test_kandidaty_tsv_kolonki_i_prichina_u_kazhdogo_otkaza(tmp_path):
    p = str(tmp_path / 'k.tsv')
    T.zapisat_kandidatov(T.proverka_kandidatov(KAND), p)
    rows = list(csv.DictReader(open(p, encoding='utf-8'), delimiter='\t'))
    assert list(rows[0].keys()) == T.KOLONKI_KANDIDATOV and len(rows) == 10
    assert all(r['prichina'] for r in rows if r['itog'] != 'GODEN')


KAND_TSV = os.path.join(HERE, 'kandidaty-bukle-shenill.tsv')


def test_tsv_kandidaty_vydannyj_nepustoj_soglasovan_s_tablicej():
    """у типа «плитки нет» в таблице нет допущенного образца в прогоне кандидатов; правила и паспорт не расходятся"""
    with open(KAND_TSV, encoding='utf-8') as f:
        kand = list(csv.DictReader(f, delimiter='\t'))
    assert kand and list(kand[0].keys()) == T.KOLONKI_KANDIDATOV
    assert all(r['soglasovano'] == 'да' for r in kand), 'правила и паспорт разошлись: ' + ','.join(r['id'] for r in kand if r['soglasovano'] != 'да')
    net = {r['tip'] for r in _rows() if r['plitka_est'] == 'нет'}
    for r in kand:
        if r['klass'] in net:
            assert r['itog'] != 'GODEN', r['id']
    for r in _rows():
        if r['status'] == 'NET_PLITKI' and r['tip'] in {k['klass'] for k in kand}:
            assert 'не прошёл ни один' in r['prichina'], r['pid']


def test_tsv_rogozha_polotno_ili_zamena_soglasovany():
    for r in _rows():
        if r['tip'] == 'рогожа' and r['status'] == 'OK':
            assert r['pereplet'] in ('полотно', 'саржа', 'не указано'), r['pid']
            assert (r['zamena'] == '') == (r['pereplet'] == 'полотно'), r['pid']
        elif r['tip'] != 'рогожа':
            assert r['pereplet'] == '' and r['zamena'] == '', r['pid']


if __name__ == '__main__':
    import pytest
    sys.exit(pytest.main([__file__, '-q', '-p', 'no:cacheprovider']))
