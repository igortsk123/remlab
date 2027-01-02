"""Z4529: готовность Q/67 кодом — таблица «товар × этапы», «полностью годен» = все применимые этапы OK/KEEP и принят владельцем. Номера товаров — только здесь.
Синтетика: протоколы интегратора и реестр пишутся во временную папку.
Запуск: python -m pytest tools/assets/p67_integrator/test_gotovnost_67.py -q -p no:cacheprovider"""
import hashlib
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gotovnost_67 as G  # noqa: E402

IMENA = ['cvet', 'pyatna', 'tkan', 'derevo']
VSEGDA = ['cvet', 'pyatna']            # этапы «всегда»; ткань и дерево — по паспорту
T1, T2, T3 = '2027-01-01 10:00:00', '2027-01-02 03:00:00', '2027-01-02 09:00:00'


def konfig(tmp_path, imena=IMENA, posle=('proverki',)):
    cfg = dict(versiya='t', etapy=[dict(imya=i, kogda='vsegda' if i in VSEGDA else 'uslovno') for i in imena] + [dict(imya=i, kogda='vsegda', posle_ostanovki=True) for i in posle])
    p = tmp_path / 'etapy.json'
    p.write_text(json.dumps(cfg), encoding='utf-8')
    return str(p)


def etap(imya, status='OK', prichina='', **izm):
    e = dict(etap=imya, status=status, obyazatelnyj=True, izmereniya=izm)
    if prichina:
        e['prichina'] = prichina
    return e


def protokol(koren, pid, etapy, t0=T2, polnyj=True):
    """koren/<pid>/itog-protokol.json; polnyj — добавить итоговую сверку proverki (признак полного прогона)"""
    es = list(etapy) + ([etap('proverki')] if polnyj else [])
    d = os.path.join(koren, pid)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, 'itog-protokol.json'), 'w', encoding='utf-8') as f:
        json.dump(dict(product_id=pid, t0=t0, etapy=es, status='PASS'), f)
    return d


def vse_ok(koren, pid, t0=T2):
    protokol(koren, pid, [etap(i) for i in IMENA], t0)


def reestr(tmp_path, *tovary, sha='a' * 64):
    p = tmp_path / 'reestr.json'
    p.write_text(json.dumps([dict(tovar=t, sha256=sha, data='2027-01-02', tg='1') for t in tovary]), encoding='utf-8')
    return str(p)


def schet(tmp_path, papki, reest=None, stranica=None, imena=IMENA):
    po_tovaru, osh, lish = G.zagruzit_prohody([str(x) for x in papki])
    rr = G.zagruzit_reestr(reest) if reest else {}
    return G.gotovnost(po_tovaru, imena, rr, stranica, VSEGDA), osh, lish


def test_polnostyu_godyen_tolko_s_prinyatiem(tmp_path):
    k = tmp_path / 'r1'
    vse_ok(str(k), 'n05')
    vse_ok(str(k), 'n06')
    g, _, _ = schet(tmp_path, [k], reestr(tmp_path, 'n06'))
    assert g['Q'] == 1 and g['vsego'] == 67
    assert g['tovary']['n06']['polnostyu_godyen'] is True and g['tovary']['n06']['pochemu_net'] == []
    assert g['tovary']['n05']['polnostyu_godyen'] is False and g['tovary']['n05']['pochemu_net'] == ['не принят владельцем']
    assert g['prinyato_vladelcem'] == 1 and g['s_protokolom'] == 2 and g['Q_dolya'] == round(1 / 67, 4)


def test_keep_dopustim_fail_i_unknown_net(tmp_path):
    k = tmp_path / 'r1'
    protokol(str(k), 'n01', [etap('cvet'), etap('pyatna', 'KEEP', 'правка не нужна'), etap('tkan'), etap('derevo')])
    protokol(str(k), 'n02', [etap('cvet'), etap('pyatna', 'FAIL', 'пятна остались'), etap('tkan'), etap('derevo')])
    protokol(str(k), 'n03', [etap('cvet'), etap('pyatna'), etap('tkan', 'UNKNOWN', 'паспорт не ответил'), etap('derevo')])
    g, _, _ = schet(tmp_path, [k], reestr(tmp_path, 'n01', 'n02', 'n03'))
    assert g['Q'] == 1 and g['tovary']['n01']['polnostyu_godyen']
    assert g['tovary']['n02']['pochemu_net'] == ['этап pyatna: FAIL — пятна остались']
    assert g['tovary']['n03']['pochemu_net'] == ['этап tkan: UNKNOWN — паспорт не ответил']


def test_etap_bez_zapisi_ne_nachat_a_pri_polnom_protokole_neprimenim(tmp_path):
    k = tmp_path / 'r1'
    protokol(str(k), 'n01', [etap('cvet'), etap('pyatna'), etap('derevo')], polnyj=True)          # ткани нет, но протокол полный: по паспорту не нужна
    protokol(str(k), 'n02', [etap('cvet'), etap('pyatna'), etap('derevo')], polnyj=False)         # прогон неполный: ткань просто не начата
    g, _, _ = schet(tmp_path, [k], reestr(tmp_path, 'n01', 'n02'))
    assert g['tovary']['n01']['etapy']['tkan']['status'] == 'NEPRIMENIMO' and g['tovary']['n01']['primenimo'] == 3 and g['tovary']['n01']['polnostyu_godyen']
    assert g['tovary']['n02']['etapy']['tkan']['status'] == 'NE_NACHAT' and not g['tovary']['n02']['polnostyu_godyen']
    assert g['tovary']['n02']['pochemu_net'] == ['этап tkan: не начат — записи этапа нет ни в одном прогоне']
    assert g['po_etapam']['tkan']['NEPRIMENIMO'] == 1 and g['po_etapam']['tkan']['NE_NACHAT'] == 66 and g['po_etapam']['tkan']['primenimo'] == 66


def test_nepolnyj_protokol_neprimenimo_ne_vyvoditsya(tmp_path):
    k = tmp_path / 'r1'
    protokol(str(k), 'n01', [etap('cvet', 'ZAGLUSHKA'), etap('pyatna', 'ZAGLUSHKA')])            # есть оба этапа «всегда» и proverki: состав полный
    protokol(str(k), 'n02', [etap('cvet')])                                                       # нет pyatna («всегда»): протокол не полный
    g, _, _ = schet(tmp_path, [k])
    assert g['tovary']['n01']['etapy']['tkan']['status'] == 'NEPRIMENIMO'
    assert g['tovary']['n02']['etapy']['tkan']['status'] == 'NE_NACHAT' and g['tovary']['n02']['etapy']['derevo']['status'] == 'NE_NACHAT'


def test_neprimenimo_po_protokolu_dvumya_sposobami(tmp_path):
    k = tmp_path / 'r1'
    protokol(str(k), 'n01', [etap('cvet'), etap('pyatna', 'KEEP', 'неприменимо: хрома нет'), etap('tkan', 'KEEP', 'x', **{'tkan.status_koda': 'neprimenimo'}), etap('derevo')])
    g, _, _ = schet(tmp_path, [k], reestr(tmp_path, 'n01'))
    assert [g['tovary']['n01']['etapy'][i]['status'] for i in IMENA] == ['OK', 'NEPRIMENIMO', 'NEPRIMENIMO', 'OK']
    assert g['tovary']['n01']['primenimo'] == 2 and g['tovary']['n01']['polnostyu_godyen']


def test_poslednyaya_zapis_kazhdogo_etapa_iz_raznyh_progonov(tmp_path):
    a, b = tmp_path / 'r1', tmp_path / 'r2'
    protokol(str(a), 'n01', [etap('cvet'), etap('pyatna', 'FAIL', 'старое'), etap('tkan'), etap('derevo', 'FAIL', 'старое')], T1)
    protokol(str(b), 'n01', [etap('derevo')], T3, polnyj=False)                                   # новый прогон — только дерево
    protokol(str(b), 'n02', [etap('derevo', 'FAIL', 'новое')], T3, polnyj=False)
    protokol(str(a), 'n02', [etap('cvet'), etap('pyatna'), etap('tkan'), etap('derevo')], T1)
    g, _, _ = schet(tmp_path, [a, b], reestr(tmp_path, 'n01', 'n02'))
    e1, e2 = g['tovary']['n01']['etapy'], g['tovary']['n02']['etapy']
    assert e1['derevo']['status'] == 'OK' and e1['derevo']['t0'] == T3 and e1['pyatna']['status'] == 'FAIL' and e1['cvet']['istochnik'].startswith('r1/')
    assert e2['derevo']['status'] == 'FAIL' and e2['derevo']['prichina'] == 'новое' and e2['cvet']['status'] == 'OK'


def test_ravnye_vremena_pobezhdaet_bolee_pozdnyaya_papka(tmp_path):
    a, b = tmp_path / 'r1', tmp_path / 'r2'
    protokol(str(a), 'n01', [etap('cvet', 'FAIL', 'из первой')], T2, polnyj=False)
    protokol(str(b), 'n01', [etap('cvet')], T2, polnyj=False)
    g, _, _ = schet(tmp_path, [a, b])
    assert g['tovary']['n01']['etapy']['cvet']['status'] == 'OK'
    g2, _, _ = schet(tmp_path, [b, a])
    assert g2['tovary']['n01']['etapy']['cvet']['status'] == 'FAIL'


def test_sostoyaniya_zaglushka_otkat_i_neznakomyj_status(tmp_path):
    k = tmp_path / 'r1'
    protokol(str(k), 'n01', [etap('cvet', 'ZAGLUSHKA'), etap('pyatna', 'NET_KODA'), etap('tkan', 'NE_ZAPUSCHEN'), etap('derevo', 'PLAN')])
    protokol(str(k), 'n02', [etap('cvet', 'OTKAT', 'сдвиг откатили'), etap('pyatna', 'ЧТО-ТО'), etap('tkan'), etap('derevo')])
    g, _, _ = schet(tmp_path, [k])
    assert [g['tovary']['n01']['etapy'][i]['status'] for i in IMENA] == ['NE_NACHAT'] * 4
    assert g['tovary']['n01']['etapy']['cvet']['prichina'] == 'этап — заглушка'
    assert g['tovary']['n02']['etapy']['cvet'] == dict(status='FAIL', prichina='откат: сдвиг откатили', istochnik='r1/n02/itog-protokol.json', t0=T2)
    assert g['tovary']['n02']['etapy']['pyatna']['status'] == 'UNKNOWN' and 'ЧТО-ТО' in g['tovary']['n02']['etapy']['pyatna']['prichina']


def test_status_otkat_bez_slova_v_prichine_tozhe_fail(tmp_path):
    k = tmp_path / 'r1'
    protokol(str(k), 'n01', [etap('cvet', 'OTKAT', 'сдвиг вернули'), etap('pyatna'), etap('tkan'), etap('derevo')])
    g, _, _ = schet(tmp_path, [k])
    assert g['tovary']['n01']['etapy']['cvet']['status'] == 'FAIL'


def test_slovo_otkat_v_prichine_i_popytka_s_otkatom_tozhe_fail(tmp_path):
    k = tmp_path / 'r1'
    e2 = etap('pyatna', 'NEZNAKOMYJ', 'сдвиг ОТКАТ по мерке')
    e3 = dict(etap('tkan', 'NEZNAKOMYJ'), popytki=[{'otkat': True}])
    protokol(str(k), 'n01', [etap('cvet'), e2, e3, etap('derevo')])
    g, _, _ = schet(tmp_path, [k])
    assert g['tovary']['n01']['etapy']['pyatna']['status'] == 'FAIL' and g['tovary']['n01']['etapy']['tkan']['status'] == 'FAIL'


def test_staraya_papka_s_novym_vremenem_pobezhdaet(tmp_path):
    """решает время запуска протокола, а не порядок папок в командной строке"""
    a, b = tmp_path / 'r1', tmp_path / 'r2'
    protokol(str(a), 'n01', [etap('cvet', 'FAIL', 'новее')], T3, polnyj=False)
    protokol(str(b), 'n01', [etap('cvet')], T1, polnyj=False)
    g, _, _ = schet(tmp_path, [a, b])
    assert g['tovary']['n01']['etapy']['cvet']['status'] == 'FAIL' and g['tovary']['n01']['etapy']['cvet']['prichina'] == 'новее'


def test_reestr_sha_v_verhnem_registre_prinimaetsya(tmp_path):
    dobro = b'glTF-prinyataya'
    sha = hashlib.sha256(dobro).hexdigest()
    r = G.zagruzit_reestr(reestr(tmp_path, 'n01', sha=sha.upper()))
    assert r['n01']['sha256'] == sha


def test_tovar_bez_protokola_i_bez_primenimyh_etapov_ne_godyen(tmp_path):
    k = tmp_path / 'r1'
    protokol(str(k), 'n02', [etap(i, 'KEEP', 'неприменимо: нет') for i in IMENA])
    g, _, _ = schet(tmp_path, [k], reestr(tmp_path, 'n01', 'n02'))
    assert g['tovary']['n01']['pochemu_net'][0] == 'нет протокола' and g['tovary']['n01']['protokolov'] == 0 and not g['tovary']['n01']['polnostyu_godyen']
    assert g['tovary']['n02']['primenimo'] == 0 and 'нет применимых этапов' in g['tovary']['n02']['pochemu_net'] and not g['tovary']['n02']['polnostyu_godyen']
    assert g['Q'] == 0 and len(g['tovary']) == 67 and 'n67' in g['tovary']


def test_schet_po_etapam_i_znamenatel(tmp_path):
    k = tmp_path / 'r1'
    vse_ok(str(k), 'n01')
    protokol(str(k), 'n02', [etap('cvet', 'KEEP', 'ok'), etap('pyatna', 'FAIL', 'x'), etap('tkan'), etap('derevo')])
    g, _, _ = schet(tmp_path, [k])
    assert dict(g['po_etapam']['cvet']) == dict(OK=1, KEEP=1, FAIL=0, UNKNOWN=0, NE_NACHAT=65, NEPRIMENIMO=0, primenimo=67)
    assert g['po_etapam']['pyatna']['OK'] == 1 and g['po_etapam']['pyatna']['FAIL'] == 1
    for imya in IMENA:
        c = g['po_etapam'][imya]
        assert sum(c[s] for s in G.STATUSY) == 67


def test_stranica_sovpadenie_podmena_net(tmp_path):
    k = tmp_path / 'r1'
    for pid in ('n01', 'n02', 'n03'):
        vse_ok(str(k), pid)
    st = tmp_path / 'stranica'
    (st / 'm').mkdir(parents=True)
    dobro = b'glTF-prinyataya'
    (st / 'm' / 'n01.glb').write_bytes(dobro)
    (st / 'm' / 'n02.glb').write_bytes(b'glTF-drugaya')
    rp = reestr(tmp_path, 'n01', 'n02', 'n03', sha=hashlib.sha256(dobro).hexdigest())
    g, _, _ = schet(tmp_path, [k], rp, str(st))
    t = g['tovary']
    assert t['n01']['na_stranice'] == 'sovpadaet' and t['n01']['polnostyu_godyen']
    assert t['n02']['na_stranice'] == 'podmena' and not t['n02']['polnostyu_godyen'] and t['n02']['pochemu_net'] == ['на странице не принятая модель (sha256 другой)']
    assert t['n03']['na_stranice'] == 'net' and t['n03']['pochemu_net'] == ['принятой модели нет на странице']
    assert g['Q'] == 1
    g2, _, _ = schet(tmp_path, [k], rp)                    # без страницы совпадение не проверяется
    assert g2['Q'] == 3 and g2['tovary']['n01']['na_stranice'] is None


@pytest.mark.parametrize('soderzhimoe', ['не json', '{"tovar": "n01"}', '[{"tovar": "n01"}]', '[{"tovar": "n01", "sha256": "abc"}]', '[{"tovar": "xx", "sha256": "%s"}]' % ('a' * 64),
                                         '[{"tovar": "n01", "sha256": "%s"}, {"tovar": "n1", "sha256": "%s"}]' % ('a' * 64, 'b' * 64), '[5]'])
def test_reestr_bitiy_otkaz(tmp_path, soderzhimoe):
    p = tmp_path / 'r.json'
    p.write_text(soderzhimoe, encoding='utf-8')
    with pytest.raises(G.Otkaz):
        G.zagruzit_reestr(str(p))


def test_reestr_net_fajla_otkaz(tmp_path):
    with pytest.raises(G.Otkaz):
        G.zagruzit_reestr(str(tmp_path / 'net.json'))


def test_konfig_bez_etapov_posle_ostanovki(tmp_path):
    assert G.etapy_iz_konfiga(konfig(tmp_path)) == (IMENA, VSEGDA)
    assert G.etapy_iz_konfiga(konfig(tmp_path, imena=['a'], posle=())) == (['a'], [])
    for plohoj in ('{', '{"etapy": []}', '{"etapy": [{"imya": "x", "posle_ostanovki": true}]}', '{"net": 1}'):
        (tmp_path / 'p.json').write_text(plohoj, encoding='utf-8')
        with pytest.raises(G.Otkaz):
            G.etapy_iz_konfiga(str(tmp_path / 'p.json'))
    with pytest.raises(G.Otkaz):
        G.etapy_iz_konfiga(str(tmp_path / 'net.json'))


def test_lishnie_nomera_i_povtory_v_oshibkah_a_ne_v_tablice(tmp_path):
    k = tmp_path / 'r1'
    vse_ok(str(k), 'n68')
    os.makedirs(str(k / 'kopiya'))
    (k / 'kopiya' / 'itog-protokol.json').write_text(json.dumps(dict(product_id='n03', t0=T2, etapy=[])), encoding='utf-8')
    vse_ok(str(k), 'n03')
    g, osh, lish = schet(tmp_path, [k])
    assert lish == ['r1/n68/itog-protokol.json'] and len(osh) == 1 and 'повторный протокол товара n03' in osh[0]
    assert 'n68' not in g['tovary'] and len(g['tovary']) == 67


def test_main_pishet_json_i_tablicu_bajt_v_bajt(tmp_path, capsys):
    k = tmp_path / 'r1'
    vse_ok(str(k), 'n06')
    cfg, rp = konfig(tmp_path), reestr(tmp_path, 'n06')
    o1, o2 = tmp_path / 'o1', tmp_path / 'o2'
    for o in (o1, o2):
        assert G.main(['--prohody', str(k), '--reestr', rp, '--konfig', cfg, '--out', str(o)]) == 0
    assert (o1 / 'gotovnost-67.json').read_bytes() == (o2 / 'gotovnost-67.json').read_bytes()
    assert (o1 / 'gotovnost-67.md').read_bytes() == (o2 / 'gotovnost-67.md').read_bytes()
    j = json.loads((o1 / 'gotovnost-67.json').read_text(encoding='utf-8'))
    assert j['Q'] == 1 and j['etapy'] == IMENA and any('страница не задана' in p for p in j['preduprezhdeniya'])
    md = (o1 / 'gotovnost-67.md').read_text(encoding='utf-8')
    assert md.startswith('# Готовность: Q = 1 из 67') and '| n06 | OK | OK | OK | OK | да | ДА |  |' in md and '| n01 | — | — | — | — | нет | нет | нет протокола; не принят владельцем |' in md
    assert 'Q = 1 из 67' in capsys.readouterr().out


def test_main_otkaz_reestr_kod_2_i_bez_vyvoda(tmp_path, capsys):
    k = tmp_path / 'r1'
    vse_ok(str(k), 'n06')
    cfg = konfig(tmp_path)
    o = tmp_path / 'o'
    assert G.main(['--prohody', str(k), '--reestr', str(tmp_path / 'net.json'), '--konfig', cfg, '--out', str(o)]) == 2
    assert G.main(['--prohody', str(tmp_path / 'net'), '--konfig', cfg, '--out', str(o)]) == 2
    assert G.main(['--prohody', str(k), '--stranica', str(tmp_path / 'net'), '--konfig', cfg, '--out', str(o)]) == 2
    assert not o.exists() and 'ОТКАЗ' in capsys.readouterr().err


def test_main_bez_reestra_preduprezhdenie_i_q_nol(tmp_path, monkeypatch):
    k = tmp_path / 'r1'
    vse_ok(str(k), 'n06')
    monkeypatch.setattr(G, 'REESTR_PO_UMOLCHANIYU', str(tmp_path / 'net-reestra.json'))
    o = tmp_path / 'o'
    assert G.main(['--prohody', str(k), '--konfig', konfig(tmp_path), '--out', str(o)]) == 0
    j = json.loads((o / 'gotovnost-67.json').read_text(encoding='utf-8'))
    assert j['Q'] == 0 and j['prinyato_vladelcem'] == 0 and any('реестра принятых владельцем нет' in p for p in j['preduprezhdeniya'])


def test_main_reestr_po_umolchaniyu_bityj_otkaz(tmp_path, monkeypatch):
    k = tmp_path / 'r1'
    vse_ok(str(k), 'n06')
    bitiy = tmp_path / 'bityj.json'
    bitiy.write_text('{', encoding='utf-8')
    monkeypatch.setattr(G, 'REESTR_PO_UMOLCHANIYU', str(bitiy))
    assert G.main(['--prohody', str(k), '--konfig', konfig(tmp_path), '--out', str(tmp_path / 'o')]) == 2


def test_odna_stroka_obrezaet_i_shlopyvaet_probely():
    assert G.odna_stroka('a\n  b\t c') == 'a b c'
    assert len(G.odna_stroka('x' * 500)) == 160 and G.odna_stroka('x' * 500).endswith('…')
    assert G.odna_stroka(None) == ''
