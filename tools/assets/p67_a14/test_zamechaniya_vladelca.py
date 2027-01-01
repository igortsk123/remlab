"""Тесты Z4273: регресс-набор замечаний владельца и защита «принятое не хуже». Протоколы — синтетика в tmp; номера товаров только здесь и в реестре.
Запуск (cpu1): python3 -m pytest tools/assets/p67_a14/test_zamechaniya_vladelca.py -q"""
import copy
import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sborka_stranicy_a14_c4 as S  # noqa: E402
import test_sborka_stranicy_a14_c4 as T  # noqa: E402  (помощники: страница, манифест, протокол)
import zamechaniya_vladelca as Z  # noqa: E402

SOST = os.path.join(HERE, 'zamechaniya-vladelca.json')


# ---------- синтетика ----------
def mery_pravila(**kw):
    """{ключ: (значение, статус)} → блок pravila; правило берётся по префиксу ключа"""
    pr = {}
    for klyuch, (zn, st) in kw.items():
        k = klyuch.replace('__', '.')
        r = k.split('.')[0]
        r = 'R07' if r == 'zashchita' else r
        pr.setdefault(r, {'status': 'OK', 'mery': []})
        pr[r]['mery'].append({'klyuch': k, 'znachenie': zn, 'etap': 'x', 'status': st})
        if st == 'FAIL':
            pr[r]['status'] = 'FAIL'
        elif st == 'UNKNOWN' and pr[r]['status'] != 'FAIL':
            pr[r]['status'] = 'UNKNOWN'
    return pr


def prot(pid, pravila=None, ves=(1000, 1000), status='PASS', ne_primenimo=()):
    """протокол, проходящий проверки свода (цепочка, этап proverki, вес ОК); pravila — блок итогов этапа proverki"""
    pravila = copy.deepcopy(pravila or {})
    for r in ne_primenimo:
        pravila[r] = {'status': 'NE_PRIMENIMO', 'mery': []}
    return {'product_id': pid, 'status': status, 'prichina': '', 't0': '2027-01-01 10:00:00',
            'etapy': [{'etap': 'cvet', 'status': 'OK', 'vhod_sha256': 'a', 'vyhod_sha256': 'b', 'obyazatelnyj': True},
                      {'etap': 'proverki', 'status': 'OK', 'vhod_sha256': 'b', 'vyhod_sha256': 'b', 'obyazatelnyj': True,
                       'izmereniya': {'pravila': pravila}}],
            'ves': {'bajt': ves[0], 'baza_bajt': ves[1], 'status': 'ОК'}, 'cepochka_heshey': [], 'neopredelennye': [], 'vyhod_sha256': 'b'}


def zam(id_='ZH-90', rezhim='mery', tovary=('n01',), mery=('R11.x',), pravilo='R11', mera='VOSPROIZVEDENO'):
    return {'id': id_, 'tg': [1], 'tovary_vladelca': list(tovary), 'tovar_slovami': 'т', 'detal': 'д', 'slova_vladelca': 'с', 'pravilo': pravilo,
            'rezhim': rezhim, 'mery': list(mery), 'pochemu_eti_mery': '', 'mera_v_reestre': '', 'porog_v_reestre': '', 'mera_vosproizvodit': mera,
            'bylo_na_starom': 'старый замер', 'staryj_fajl': '', 'chto_delat': ''}


def reestr(*zs, q=(2, 3)):
    return {'versiya': 'test', 'zamechanij': len(zs), 'q': {'min': q[0], 'iz': q[1]}, 'znaki_mer': {}, 'zamechaniya': list(zs)}


def ok_prot(pid, **kw):
    return prot(pid, mery_pravila(R11__x=(0, 'OK')), **kw)


def status_zam(svod, id_='ZH-90'):
    return [z for z in svod['zamechaniya'] if z['id'] == id_][0]


# ---------- реестр ----------
def test_reestr_dvadcat_zamechanij_vladelca():
    r = Z.prochitat_reestr()
    assert [z['id'] for z in r['zamechaniya']] == ['ZH-%02d' % i for i in range(1, 21)]
    assert r['zamechanij'] == 20 and r['q'] == {'min': 64, 'iz': 67, 'opisanie': r['q']['opisanie']}
    for z in r['zamechaniya']:
        assert z['tg'] and all(isinstance(x, int) for x in z['tg']) and z['slova_vladelca'] and z['mera_vosproizvodit'] in Z.STATUSY_MERY
        assert re.fullmatch(r'R\d\d', z['pravilo'])


def test_reestr_kazhdaya_mera_imeet_napravlenie_dlya_sravneniya_s_bylo():
    r = Z.prochitat_reestr()
    for z in r['zamechaniya']:
        if z['rezhim'] == 'mery':
            for k in z['mery']:
                assert k in r['znaki_mer'] and r['znaki_mer'][k][0] in ('<=', '<', '>=', '>', '==', 'diapazon'), k


def test_reestr_oshibki(tmp_path):
    r = reestr(zam('ZH-90'), zam('ZH-90'))
    p = tmp_path / 'r.json'
    p.write_text(json.dumps(r), encoding='utf-8')
    with pytest.raises(ValueError, match='повторяется'):
        Z.prochitat_reestr(str(p))
    p.write_text(json.dumps(reestr(zam(rezhim='drugoj'))), encoding='utf-8')
    with pytest.raises(ValueError, match='режим'):
        Z.prochitat_reestr(str(p))
    p.write_text(json.dumps(reestr(zam(mera='mozhet'))), encoding='utf-8')
    with pytest.raises(ValueError, match='mera_vosproizvodit'):
        Z.prochitat_reestr(str(p))
    p.write_text(json.dumps(reestr(zam(tovary=()))), encoding='utf-8')
    with pytest.raises(ValueError, match='нет товаров'):
        Z.prochitat_reestr(str(p))


def test_v_kode_net_nomerov_tovarov():
    s = open(os.path.join(HERE, 'zamechaniya_vladelca.py'), encoding='utf-8').read()
    assert not re.search(r'''["' ]n\d{1,3}["' ,.:)]''', s)
    assert not re.search(r'\bn\d{2}\b', s)


# ---------- закрыто / открыто ----------
def test_zakryto_kogda_svoj_tovar_ok_i_tot_zhe_tip_bez_oshibok():
    r = reestr(zam())
    svod = Z.sobrat_svod(r, {'n01': ok_prot('n01'), 'n02': ok_prot('n02')})
    z = status_zam(svod)
    assert z['status'] == Z.ZAKRYTO and z['zakryto_kogda'] == '2027-01-01 10:00:00' and z['prichina'] == ''
    assert z['tip'] == {'primenimo': 1, 'ok': 1, 'fail': 0, 'unknown': 0, 'fail_spisok': [], 'unknown_spisok': []}
    assert svod['svodka'] == {'iz': 1, 'zakryto': 1, 'otkryto': 0, 'vernulos': 0, 'stroka': 'ваши замечания: закрыто 1 из 1, вернулось 0'}


def test_svoj_tovar_fail_ili_unknown_otkryto():
    r = reestr(zam())
    for st, zn in (('FAIL', 5), ('UNKNOWN', None)):
        p = prot('n01', mery_pravila(R11__x=(zn, st)))
        z = status_zam(Z.sobrat_svod(r, {'n01': p}))
        assert z['status'] == Z.OTKRYTO and 'n01: %s' % st in z['prichina']


def test_net_protokola_svoego_tovara_otkryto():
    z = status_zam(Z.sobrat_svod(reestr(zam()), {'n02': ok_prot('n02')}))
    assert z['status'] == Z.OTKRYTO and 'NET_PROTOKOLA' in z['prichina']


def test_tot_zhe_tip_fail_derzhit_otkrytym_i_nazyvaet_tovar():
    r = reestr(zam())
    svod = Z.sobrat_svod(r, {'n01': ok_prot('n01'), 'n07': prot('n07', mery_pravila(R11__x=(9, 'FAIL'))), 'n08': ok_prot('n08')})
    z = status_zam(svod)
    assert z['status'] == Z.OTKRYTO and z['tip']['fail_spisok'] == ['n07'] and 'FAIL у 1 (n07)' in z['prichina']


def test_tot_zhe_tip_ne_izmereno_derzhit_otkrytym():
    svod = Z.sobrat_svod(reestr(zam()), {'n01': ok_prot('n01'), 'n07': prot('n07', mery_pravila(R11__x=(None, 'UNKNOWN')))})
    z = status_zam(svod)
    assert z['status'] == Z.OTKRYTO and z['tip']['unknown_spisok'] == ['n07'] and 'не измерено у 1' in z['prichina']


def test_sosed_gde_pravilo_ne_primenimo_ne_meshaet():
    p = prot('n07', ne_primenimo=('R11',))
    svod = Z.sobrat_svod(reestr(zam()), {'n01': ok_prot('n01'), 'n07': p})
    z = status_zam(svod)
    assert z['status'] == Z.ZAKRYTO and z['tip']['primenimo'] == 0


def test_svoj_tovar_s_neprimenimym_pravilom_ne_zakryvaet():
    svod = Z.sobrat_svod(reestr(zam()), {'n01': prot('n01', ne_primenimo=('R11',))})
    z = status_zam(svod)
    assert z['status'] == Z.OTKRYTO and 'NE_PRIMENIMO' in z['prichina']


def test_pravila_net_v_itogah_proverok_eto_unknown_a_ne_ok():
    p = prot('n01', mery_pravila(R12__y=(0, 'OK')))      # правила R11 в протоколе вообще нет
    z = status_zam(Z.sobrat_svod(reestr(zam()), {'n01': p}))
    assert z['status'] == Z.OTKRYTO and 'n01: UNKNOWN' in z['prichina']


def test_protokol_bez_etapa_proverok_unknown():
    p = ok_prot('n01')
    p['etapy'] = [e for e in p['etapy'] if e['etap'] != 'proverki']
    z = status_zam(Z.sobrat_svod(reestr(zam()), {'n01': p}))
    assert z['status'] == Z.OTKRYTO and 'n01: UNKNOWN' in z['prichina']


def test_neskolko_mer_zamechaniya_vse_dolzhny_byt_ok():
    r = reestr(zam(mery=('R11.x', 'R11.y')))
    pr = mery_pravila(R11__x=(0, 'OK'), R11__y=(None, 'UNKNOWN'))
    assert status_zam(Z.sobrat_svod(r, {'n01': prot('n01', pr)}))['status'] == Z.OTKRYTO
    pr = mery_pravila(R11__x=(0, 'OK'), R11__y=(0, 'OK'))
    assert status_zam(Z.sobrat_svod(r, {'n01': prot('n01', pr)}))['status'] == Z.ZAKRYTO
    pr = mery_pravila(R11__x=(1, 'FAIL'), R11__y=(0, 'OK'))
    assert status_zam(Z.sobrat_svod(r, {'n01': prot('n01', pr)}))['status'] == Z.OTKRYTO


def test_mera_po_chasti_tovarov_ne_trebuetsya_ne_schitaetsya_ni_oshibkoj_ni_ok():
    # мера R11.y есть только у соседа (у n01 её нет, правило применимо): у n01 не требуется, остальное OK — закрыто
    r = reestr(zam(mery=('R11.x', 'R11.y')))
    svod = Z.sobrat_svod(r, {'n01': ok_prot('n01'), 'n02': prot('n02', mery_pravila(R11__x=(0, 'OK'), R11__y=(0, 'OK')))})
    assert status_zam(svod)['status'] == Z.ZAKRYTO


def test_chastichnaya_mera_zamechanie_ne_zakryvaet():
    for m in ('CHASTICHNO', 'NET_ZAMERA', 'NET_AVTOPROVERKI'):
        z = status_zam(Z.sobrat_svod(reestr(zam(mera=m)), {'n01': ok_prot('n01')}))
        assert z['status'] == Z.OTKRYTO and 'воспроизводит жалобу не полностью (%s)' % m in z['prichina']


def test_rezhim_pravilo_beryot_status_pravila():
    r = reestr(zam(rezhim='pravilo', mery=('R11',)))
    p = prot('n01', mery_pravila(R11__x=(0, 'OK')))
    assert status_zam(Z.sobrat_svod(r, {'n01': p}))['status'] == Z.ZAKRYTO
    p = prot('n01', mery_pravila(R11__x=(None, 'UNKNOWN')))
    assert status_zam(Z.sobrat_svod(r, {'n01': p}))['status'] == Z.OTKRYTO


def test_rezhim_ves_granica_plus_5_i_5_mb():
    r = reestr(zam(rezhim='ves', mery=()))
    assert status_zam(Z.sobrat_svod(r, {'n01': prot('n01', ves=(1050, 1000))}))['status'] == Z.ZAKRYTO
    z = status_zam(Z.sobrat_svod(r, {'n01': prot('n01', ves=(1051, 1000))}))
    assert z['status'] == Z.OTKRYTO and 'n01: FAIL' in z['prichina']
    z = status_zam(Z.sobrat_svod(r, {'n01': prot('n01', ves=(5242881, 5242881))}))
    assert z['status'] == Z.OTKRYTO
    # вес пересчитывается по байтам, а не берётся из текста протокола
    p = prot('n01', ves=(1100, 1000))
    p['ves']['status'] = 'ОК'
    assert status_zam(Z.sobrat_svod(r, {'n01': p}))['status'] == Z.OTKRYTO
    p = prot('n01', ves=(None, 1000))
    assert status_zam(Z.sobrat_svod(r, {'n01': p}))['status'] == Z.OTKRYTO
    for plokho in ('1000', 1000.5, True):       # не целое число байт — не падение, а «не измерено»
        p = prot('n01', ves=(plokho, 1000))
        z = status_zam(Z.sobrat_svod(r, {'n01': p}))
        assert z['status'] == Z.OTKRYTO and z['tovary'][0]['status'] == 'UNKNOWN'


def test_rezhim_ves_tot_zhe_tip_tyazhelyj_sosed_derzhit_otkrytym():
    r = reestr(zam(rezhim='ves', mery=()))
    svod = Z.sobrat_svod(r, {'n01': prot('n01', ves=(1000, 1000)), 'n02': prot('n02', ves=(2000, 1000))})
    z = status_zam(svod)
    assert z['status'] == Z.OTKRYTO and z['tip']['fail_spisok'] == ['n02']


def test_rezhim_Q_porog_iz_reestra():
    r = reestr(zam(rezhim='Q', tovary=(), mery=(), id_='ZH-91'), q=(2, 3))
    p = {'n01': ok_prot('n01'), 'n02': ok_prot('n02'), 'n03': prot('n03', status='FAIL')}
    z = status_zam(Z.sobrat_svod(r, p), 'ZH-91')
    assert z['status'] == Z.ZAKRYTO and z['tovary'][0]['mery']['Q']['stalo'] == {'proshlo': 2, 'iz': 3}
    assert z['tovary'][0]['status'] == 'OK' and z['tovary'][0]['mery']['Q']['status'] == 'OK'
    p['n02'] = prot('n02', status='FAIL')
    z = status_zam(Z.sobrat_svod(r, p), 'ZH-91')
    assert z['status'] == Z.OTKRYTO and z['tovary'][0]['mery']['Q']['stalo'] == {'proshlo': 1, 'iz': 3}
    assert z['tovary'][0]['status'] == 'FAIL' and z['tovary'][0]['mery']['Q']['status'] == 'FAIL'
    # PASS с противоречием внутри протокола в Q не идёт (как в своде Z3486)
    p['n02'] = ok_prot('n02', ves=(2000, 1000))
    p['n02']['ves']['status'] = 'НАРУШЕНИЕ'
    assert status_zam(Z.sobrat_svod(r, p), 'ZH-91')['status'] == Z.OTKRYTO


# ---------- вернулось ----------
def progon(r, protokoly, proshloe=None, kogda=None):
    return Z.sobrat_svod(r, protokoly, proshloe, kogda)


def test_zakrytoe_snova_otkrylos_vernulos_i_zalipaet_do_novogo_zakrytiya():
    r = reestr(zam())
    a = progon(r, {'n01': ok_prot('n01')}, kogda='д1')
    assert status_zam(a)['status'] == Z.ZAKRYTO and status_zam(a)['zakryto_kogda'] == 'д1'
    plohoj = {'n01': prot('n01', mery_pravila(R11__x=(7, 'FAIL')))}
    b = progon(r, plohoj, a, 'д2')
    z = status_zam(b)
    assert z['status'] == Z.VERNULOS and z['vozvratov'] == 1 and z['zakryto_kogda'] == 'д1'
    assert b['svodka']['vernulos'] == 1 and b['svodka']['stroka'] == 'ваши замечания: закрыто 0 из 1, вернулось 1' and Z.vernulis(b) == ['ZH-90']
    c = progon(r, plohoj, b, 'д3')                       # всё ещё плохо: остаётся «вернулось», счётчик не растёт
    assert status_zam(c)['status'] == Z.VERNULOS and status_zam(c)['vozvratov'] == 1
    d = progon(r, {'n01': ok_prot('n01')}, c, 'д4')      # починили: закрыто опять, дата первого закрытия и число возвратов сохранены
    assert status_zam(d)['status'] == Z.ZAKRYTO and status_zam(d)['zakryto_kogda'] == 'д1' and status_zam(d)['vozvratov'] == 1
    e = progon(r, plohoj, d, 'д5')                       # вернулось второй раз
    assert status_zam(e)['status'] == Z.VERNULOS and status_zam(e)['vozvratov'] == 2


def test_nikogda_ne_zakrytoe_ostayotsya_otkrytym_a_ne_vernulos():
    r = reestr(zam())
    plohoj = {'n01': prot('n01', mery_pravila(R11__x=(7, 'FAIL')))}
    a = progon(r, plohoj, None, 'д1')
    b = progon(r, plohoj, a, 'д2')
    assert status_zam(b)['status'] == Z.OTKRYTO and status_zam(b)['zakryto_kogda'] is None and not Z.vernulis(b)


def test_vernulos_iz_za_soseda_tozhe_vernulos():
    r = reestr(zam())
    a = progon(r, {'n01': ok_prot('n01'), 'n02': ok_prot('n02')}, kogda='д1')
    b = progon(r, {'n01': ok_prot('n01'), 'n02': prot('n02', mery_pravila(R11__x=(3, 'FAIL')))}, a, 'д2')
    assert status_zam(b)['status'] == Z.VERNULOS and 'n02' in status_zam(b)['prichina']


def test_bylo_i_stalo_iz_proshlogo_svoda():
    r = reestr(zam())
    a = progon(r, {'n01': prot('n01', mery_pravila(R11__x=(3, 'FAIL')))}, kogda='д1')
    t = status_zam(a)['tovary'][0]['mery']['R11.x']
    assert t['bylo'] is None and t['stalo'] == 3 and t['status'] == 'FAIL'
    assert 'znachenie' not in t         # значение хранится один раз — как «стало»
    b = progon(r, {'n01': prot('n01', mery_pravila(R11__x=(0, 'OK')))}, a, 'д2')
    t = status_zam(b)['tovary'][0]['mery']['R11.x']
    assert t['bylo'] == {'status': 'FAIL', 'znachenie': 3} and t['stalo'] == 0 and t['status'] == 'OK'
    assert status_zam(b)['bylo_na_starom'] == 'старый замер'


def test_svod_vosproizvoditsya_bajt_v_bajt():
    r = reestr(zam())
    p = {'n01': ok_prot('n01'), 'n02': ok_prot('n02')}
    a = json.dumps(progon(r, copy.deepcopy(p)), ensure_ascii=False, sort_keys=True)
    b = json.dumps(progon(r, copy.deepcopy(p)), ensure_ascii=False, sort_keys=True)
    assert a == b


# ---------- CI: закоммиченное состояние и CLI ----------
def test_zakommichennyj_svod_dopustim_i_vernulos_v_nem_nedopustimo():
    svod = json.load(open(SOST, encoding='utf-8'))
    assert Z.sostoyanie_dopustimo(svod) == []
    assert svod['svodka']['iz'] == 20 and svod['svodka']['stroka'].startswith('ваши замечания: закрыто ')
    plohoj = copy.deepcopy(svod)
    plohoj['zamechaniya'][3]['status'] = Z.VERNULOS
    plohoj['svodka']['vernulos'] = 1
    pr = Z.sostoyanie_dopustimo(plohoj)
    assert any('ZH-04' in x and 'снова открылось' in x for x in pr)


def test_sostoyanie_dopustimo_lovit_drugie_narusheniya():
    svod = json.load(open(SOST, encoding='utf-8'))
    a = copy.deepcopy(svod)
    a['zamechaniya'].pop()
    assert any('состав замечаний' in x for x in Z.sostoyanie_dopustimo(a))
    a = copy.deepcopy(svod)
    a['zamechaniya'][0]['status'] = 'strannyj'
    assert any('статус' in x for x in Z.sostoyanie_dopustimo(a))
    a = copy.deepcopy(svod)
    a['zamechaniya'][0]['status'] = Z.ZAKRYTO
    a['zamechaniya'][0]['zakryto_kogda'] = None
    a['svodka']['zakryto'] = 1
    assert any('без даты' in x for x in Z.sostoyanie_dopustimo(a))
    a = copy.deepcopy(svod)
    a['svodka']['zakryto'] += 1
    assert any('числа сводки' in x for x in Z.sostoyanie_dopustimo(a))


def zapisat_protokoly(tmp, d):
    koren = tmp / 'prot'
    for pid, p in d.items():
        (koren / pid).mkdir(parents=True, exist_ok=True)
        (koren / pid / 'itog-protokol.json').write_text(json.dumps(p, ensure_ascii=False), encoding='utf-8')
    return str(koren)


def test_cli_proverit_krasnyj_pri_vernulos_zelyonyj_inache(tmp_path, capsys):
    r = reestr(zam())
    rp = tmp_path / 'reestr.json'
    rp.write_text(json.dumps(r), encoding='utf-8')
    hor = zapisat_protokoly(tmp_path, {'n01': ok_prot('n01')})
    sv = tmp_path / 'svod.json'
    assert Z.main(['svod', '--protokoly', hor, '--reestr', str(rp), '--out', str(sv), '--kogda', 'д1', '--proverit']) == 0
    assert 'закрыто 1 из 1, вернулось 0' in capsys.readouterr().out
    sv2 = tmp_path / 'svod2.json'
    (tmp_path / 'prot' / 'n01' / 'itog-protokol.json').write_text(json.dumps(prot('n01', mery_pravila(R11__x=(9, 'FAIL')))), encoding='utf-8')
    assert Z.main(['svod', '--protokoly', hor, '--reestr', str(rp), '--proshloe', str(sv), '--out', str(sv2), '--proverit']) == 1
    assert 'вернулось 1' in capsys.readouterr().out
    assert Z.main(['svod', '--protokoly', hor, '--reestr', str(rp), '--proshloe', str(sv), '--out', str(sv2)]) == 0   # без --proverit код 0, но файл честный
    assert json.load(open(sv2, encoding='utf-8'))['zamechaniya'][0]['status'] == Z.VERNULOS
    assert Z.main(['svod', '--protokoly', str(tmp_path / 'net-takoj'), '--reestr', str(rp)]) == 0      # нет протоколов: всё открыто, а не падение
    assert Z.main(['svod', '--protokoly', hor, '--reestr', str(tmp_path / 'net.json')]) == 2


# ---------- «принятое не хуже» ----------
ZN = {'a': ['<=', 0.003], 'b': ['>=', 1.2], 'c': ['==', 1], 'd': ['diapazon', [0.7, 1.0]], 'e': ['<', 0.05]}


def test_ne_huzhe_luchshe_ili_ravno_podmena_razreshena():
    r = Z.reshenie_o_podmene({'a': 0.002, 'b': 1.3, 'c': 1, 'd': 0.8, 'e': 0.02}, {'a': 0.002, 'b': 1.5, 'c': 1, 'd': 0.8, 'e': 0.01}, ZN)
    assert r == {'podmena': True, 'prichiny': [], 'hudshe': [], 'sravneno': 5}


@pytest.mark.parametrize('k,bylo,stalo', [('a', 0.001, 0.002), ('b', 1.4, 1.3), ('c', 1, 0), ('d', 0.9, 0.6), ('d', 0.9, 1.1), ('e', 0.01, 0.02)])
def test_ne_huzhe_huzhe_po_odnoj_mere_podmena_zapreshchena(k, bylo, stalo):
    r = Z.reshenie_o_podmene({k: bylo}, {k: stalo}, ZN)
    assert not r['podmena'] and r['hudshe'] and k in r['prichiny'][0] and 'было' in r['prichiny'][0] and 'стало' in r['prichiny'][0]


def test_ne_huzhe_huzhe_dazhe_kogda_obe_v_norme():
    # «по каждой мере не хуже Было»: было 0,001, стало 0,002 — обе в пороге 0,003, но хуже
    assert not Z.reshenie_o_podmene({'a': 0.001}, {'a': 0.002}, ZN)['podmena']


def test_ne_huzhe_luchshe_po_odnoj_no_huzhe_po_drugoj_zapreshcheno():
    r = Z.reshenie_o_podmene({'a': 0.002, 'b': 1.4}, {'a': 0.0, 'b': 1.3}, ZN)
    assert not r['podmena'] and len(r['hudshe']) == 1 and r['sravneno'] == 2


def test_ne_huzhe_pomekha_vychisleniya_ne_blokiruet_a_dopusk_nastraivaetsya():
    assert Z.reshenie_o_podmene({'a': 0.001}, {'a': 0.001 + 1e-12}, ZN)['podmena']
    assert not Z.reshenie_o_podmene({'a': 0.001}, {'a': 0.0010001}, ZN)['podmena']
    assert Z.reshenie_o_podmene({'a': 0.001}, {'a': 0.0010001}, ZN, dopusk_otn=0.01)['podmena']


def test_ne_huzhe_net_izmereniya_posle_zapreshcheno():
    for stalo in ({}, {'a': None}, {'a': 'x'}, {'a': float('nan')}, None):
        r = Z.reshenie_o_podmene({'a': 0.001}, stalo, ZN)
        assert not r['podmena'] and 'не измерено' in r['prichiny'][0]


def test_ne_huzhe_net_bylo_net_napravleniya_bylo_ne_chislo_zapreshcheno():
    assert not Z.reshenie_o_podmene({}, {'a': 0}, ZN)['podmena']
    assert not Z.reshenie_o_podmene(None, {'a': 0}, ZN)['podmena']
    r = Z.reshenie_o_podmene({'zz': 1}, {'zz': 1}, ZN)
    assert not r['podmena'] and 'нет направления' in r['prichiny'][0]
    r = Z.reshenie_o_podmene({'a': None}, {'a': 0}, ZN)
    assert not r['podmena'] and 'нет числа' in r['prichiny'][0]
    assert not Z.reshenie_o_podmene({'a': True}, {'a': 0}, ZN)['podmena']       # bool — не число


def test_stalo_iz_protokola_beryot_chisla_etapa_proverok():
    p = prot('n01', mery_pravila(R11__x=(0.5, 'OK'), R12__y=(None, 'UNKNOWN'), zashchita__p99=(0.2, 'OK')))
    assert Z.stalo_iz_protokola(p) == {'R11.x': 0.5, 'R12.y': None, 'zashchita.p99': 0.2}
    assert Z.stalo_iz_protokola(None) == {}


# ---------- сборщик страницы: не хуже «Было» ----------
def _paket(tmp_path, bylo, znaki, mery_posle, ids=(1, 2)):
    d, rasm = T.stranica(tmp_path, ids=ids)
    nb = T.novaya(1)
    koren = tmp_path / 'prot'
    for n in ids:
        T.protokol(tmp_path, n, T.novaya(n))
    # протокол товара 1 — с итогами проверок (меры «стало»)
    p = json.loads((koren / 'n1' / 'itog-protokol.json').read_text(encoding='utf-8'))
    for e in p['etapy']:
        if e['etap'] == 'proverki':
            e['izmereniya'] = {'pravila': mery_pravila(**mery_posle)}
    (koren / 'n1' / 'itog-protokol.json').write_text(json.dumps(p), encoding='utf-8')
    man = T.manifest(tmp_path, None, rasm, ids)
    out = tmp_path / 'paket'
    paket = S.sobrat(str(tmp_path / 'tek'), str(koren), man, str(out), T.cfg(len(ids)), bylo, znaki)
    return paket, nb


def test_sborka_huzhe_bylo_ne_podmenyaet_i_pishet_prichinu(tmp_path):
    paket, _ = _paket(tmp_path, {'n01': {'R11.x': 0.001}}, {'R11.x': ['<=', 0.003]}, {'R11__x': (0.002, 'OK')})
    z = paket['kartochki']['n1']
    assert not z['novaya'] and z['prichina'].startswith('не хуже «Было»: подмена запрещена') and 'R11.x: было 0.001, стало 0.002' in z['prichina']
    assert z['ne_huzhe']['podmena'] is False and z['pokazano_sha256'] == z['bylo_sha256']
    assert paket['status'] == 'OK'
    assert paket['kartochki']['n2']['prichina'].startswith('не хуже «Было»') and 'нет мер «Было»' in paket['kartochki']['n2']['prichina']


def test_sborka_ne_huzhe_podmenyaet(tmp_path):
    paket, _ = _paket(tmp_path, {'n01': {'R11.x': 0.002}, 'n02': {'R11.x': 0.002}}, {'R11.x': ['<=', 0.003]}, {'R11__x': (0.001, 'OK')})
    z = paket['kartochki']['n1']
    assert z['novaya'] and z['ne_huzhe']['podmena'] is True and z['ne_huzhe']['sravneno'] == 1


def test_sborka_bez_bylo_mery_zashchita_vyklyuchena_kak_ran_she(tmp_path):
    paket, _ = _paket(tmp_path, None, None, {'R11__x': (0.5, 'OK')})
    assert paket['kartochki']['n1']['novaya'] and 'ne_huzhe' not in paket['kartochki']['n1']


def test_sborka_main_flag_bylo_mery_i_vyklyuchennaya_zashchita(tmp_path, capsys):
    d, rasm = T.stranica(tmp_path, ids=(1,))
    T.protokol(tmp_path, 1, T.novaya(1))
    man = T.manifest(tmp_path, None, rasm, (1,))
    kfg = tmp_path / 'kfg.json'
    kfg.write_text(json.dumps(T.cfg(1)), encoding='utf-8')
    base = ['--tekushchaya', str(tmp_path / 'tek'), '--protokoly', str(tmp_path / 'prot'), '--manifest', man, '--konfig', str(kfg)]
    assert S.main(base + ['--out', str(tmp_path / 'p1')]) == 0
    assert 'защита «не хуже Было» выключена' in capsys.readouterr().out
    bm = tmp_path / 'bylo.json'
    bm.write_text(json.dumps({'n01': {'R04.chistota_maski': 0.999}}), encoding='utf-8')
    assert S.main(base + ['--bylo-mery', str(bm), '--out', str(tmp_path / 'p2')]) == 0
    assert 'выключена' not in capsys.readouterr().out
    pk = json.load(open(tmp_path / 'p2' / 'paket.json', encoding='utf-8'))
    assert not pk['kartochki']['n1']['novaya'] and 'не измерено' in pk['kartochki']['n1']['prichina']      # «после» в протоколе нет — подмены нет


def test_cli_ne_huzhe_po_protokolam(tmp_path, capsys):
    hor = zapisat_protokoly(tmp_path, {'n01': prot('n01', mery_pravila(R11__x=(0.001, 'OK'))), 'n02': prot('n02', mery_pravila(R11__x=(0.5, 'FAIL')))})
    bp = tmp_path / 'bylo.json'
    bp.write_text(json.dumps({'n01': {'R11.x': 0.002}, 'n02': {'R11.x': 0.002}}), encoding='utf-8')
    rp = tmp_path / 'r.json'
    rp.write_text(json.dumps(dict(reestr(zam()), znaki_mer={'R11.x': ['<=', 0.003]})), encoding='utf-8')
    out = tmp_path / 'nh.json'
    assert Z.main(['ne-huzhe', '--bylo', str(bp), '--protokoly', hor, '--reestr', str(rp), '--out', str(out)]) == 0
    assert 'разрешена у 1 из 2, запрещена у 1' in capsys.readouterr().out
    r = json.load(open(out, encoding='utf-8'))
    assert r['tovary']['n01']['podmena'] is True and r['tovary']['n02']['podmena'] is False and r['podmena_zapreshchena'] == 1


def test_nichego_ne_publikuet_net_setevyh_vyzovov_v_zamechaniyah():
    s = open(os.path.join(HERE, 'zamechaniya_vladelca.py'), encoding='utf-8').read()
    assert not re.search(r'\b(urllib|requests|socket|subprocess|http\.client)\b', s)
    assert "'w'" in s and s.count("open(") >= 1       # пишет только файлы, которые ему назвали


def test_mera_v_neprimenimom_pravile_ne_schitaetsya_dazhe_esli_v_protokole_est_zapis():
    # правило R11 помечено NE_PRIMENIMO, но запись меры осталась с FAIL: правило главнее — у соседа это не ошибка типа
    r = reestr(zam())
    sosed = prot('n07', mery_pravila(R11__x=(9, 'FAIL')))
    sosed['etapy'][1]['izmereniya']['pravila']['R11']['status'] = 'NE_PRIMENIMO'
    svod = Z.sobrat_svod(r, {'n01': ok_prot('n01'), 'n07': sosed})
    z = status_zam(svod)
    assert z['status'] == Z.ZAKRYTO and z['tip']['primenimo'] == 0 and z['tip']['fail'] == 0
    # а у самого товара владельца — NE_PRIMENIMO, то есть привязка сломана: не закрыто
    svoj = prot('n01', mery_pravila(R11__x=(9, 'OK')))
    svoj['etapy'][1]['izmereniya']['pravila']['R11']['status'] = 'NE_PRIMENIMO'
    assert status_zam(Z.sobrat_svod(r, {'n01': svoj}))['status'] == Z.OTKRYTO
