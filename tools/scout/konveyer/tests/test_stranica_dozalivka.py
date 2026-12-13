"""Модель без записи шага «dozalivka» на странице не показывается — «пересобрать» (P-068, директор 13.12; диван 112923_13755710248006612839 с белой полосой
показали моделью, сделанной до шага)."""
import json
import os

from tools.scout.konveyer import stranica as S
from tools.scout.konveyer import stranica_konvejerov as SK

N = '112923:13755710248006612839'


def pasport(dozalivka: bool, put: str = 'odno') -> dict:
    shagi = [{'imya': 'put', 'status': 'proshla'}, {'imya': 'gen', 'status': 'proshla'}]
    if dozalivka:
        shagi.append({'imya': 'dozalivka', 'status': 'proshla'})
    return {'nomer': N, 'put': {'put': put}, 'shagi': shagi, 'itog': {'status': 'gotovo'}}


def progon(tmp_path, konvejer: str, d: dict) -> list:
    papka = tmp_path / 'progon' / N.replace(':', '_')
    papka.mkdir(parents=True)
    (tmp_path / 'progon' / 'svodka.json').write_text(json.dumps({'konvejer': konvejer}), encoding='utf-8')
    (papka / 'glb.glb').write_bytes(b'g' * 6000)
    return [(str(papka), d)]


def test_shag_dozalivka_est_u_k3_i_k5():
    assert S.est_shag_dozalivka('k3') and S.est_shag_dozalivka('shagi-k3') and S.est_shag_dozalivka('k5')
    assert not S.est_shag_dozalivka('k1') and not S.est_shag_dozalivka('shagi') and not S.est_shag_dozalivka('')


def test_staraya_model_k3_ne_pokazyvaetsya(tmp_path):
    spisok = progon(tmp_path, 'shagi-k3', pasport(dozalivka=False))
    assert S.nado_peresobrat(spisok)
    blok = S.blok_modeli(N, spisok, str(tmp_path / 'out'), None, False)
    assert S.PERESOBRAT in blok and '.glb' not in blok


def test_s_zapisyu_kodom_i_drugoj_konvejer_pokazyvayutsya(tmp_path):
    assert not S.nado_peresobrat(progon(tmp_path / 'a', 'shagi-k3', pasport(dozalivka=True)))
    assert not S.nado_peresobrat(progon(tmp_path / 'b', 'shagi-k3', pasport(dozalivka=False, put='kod')))
    assert not S.nado_peresobrat(progon(tmp_path / 'c', 'shagi', pasport(dozalivka=False)))


def test_svodki_net_konvejer_po_kopii_shagov(tmp_path):
    spisok = progon(tmp_path, 'shagi-k3', pasport(dozalivka=False))
    os.remove(tmp_path / 'progon' / 'svodka.json')
    (tmp_path / 'progon' / 'shagi-k3.json').write_text('{}', encoding='utf-8')
    assert S.nado_peresobrat(spisok)


def versiya(**dop) -> dict:
    return {'sha': 'a', 'src': '/x/glb.glb', 'kogda': 1.0, 'vid': 'ok', 'pochemu': 'Прошёл проверки программы.', 'proverka': '', 'gruppa': 'gotovo',
            'odobrena': True, 'gotovaya': '', 'iz_pasporta': True, **dop}


def test_vkladka_ne_delaet_model_godnoj_i_predpochitaet_proverennuyu():
    t = {'foto': None, 'pochemu': '', 'versii': {'a': versiya()}, 'popytki': []}
    SK.pometit_bez_dozalivki({N: t})
    v = SK.pokazat(t)
    assert SK.peresobrat(v) and SK.vid_tovara(v) == 'net' and v[-1]['pochemu'] == S.PERESOBRAT and not v[-1]['odobrena']
    t['versii']['b'] = versiya(sha='b', kogda=0.5, dozalivka=True, odobrena=False)
    SK.pometit_bez_dozalivki({N: t})
    assert [x['sha'] for x in SK.pokazat(t)] == ['b'] and not SK.peresobrat(SK.pokazat(t))
    assert SK.schet_spiska([N], {N: {'versii': {'a': t['versii']['a']}}})['nedostayet'] == [N]


def test_korobka_kodom_etap_i_komnatnaya_ne_pometyayutsya():
    t = {'versii': {'a': versiya(zapas=True), 'b': versiya(sha='b', gruppa='zerkalo'), 'c': versiya(sha='c', etap='форма'),
                     'd': versiya(sha='d', komnata=True)}}
    SK.pometit_bez_dozalivki({N: t})
    assert not any(v['bez_dozalivki'] for v in t['versii'].values())


def test_kartochka_bez_modeli(tmp_path):
    t = {'foto': None, 'pochemu': '', 'versii': {'a': versiya(pokaz='modeli/x.glb')}, 'popytki': []}
    SK.pometit_bez_dozalivki({N: t})
    html = SK.stroka(N, t, 'Диван', str(tmp_path), [], False)
    assert 'ПЕРЕСОБРАТЬ' in html and '.glb' not in html and 'data-v="net"' in html


def test_odobrennaya_komnatnaya_kopiya_bez_dozalivki_ne_godna():
    """Копия в позе комнаты видна (TG 2683), но без записи шага «годен» не получает ни решением, ни вердиктом программы (ответ 16 § 1)."""
    for dop in ({}, {'odobrena': False}, {'vid': '?'}):
        t = {'foto': None, 'pochemu': '', 'versii': {'a': versiya(komnata=True, **dop)}, 'popytki': []}
        SK.pometit_bez_dozalivki({N: t})
        v = SK.pokazat(t)
        assert not SK.peresobrat(v) and SK.vid_tovara(v) == 'proverka' and not v[-1]['odobrena'] and v[-1]['vid'] == '?'
        assert v[-1]['pochemu'] == SK.KOMNATA_BEZ_DOZALIVKI


def test_komnatnaya_kopiya_s_zapisyu_i_brak_ne_menyayutsya():
    t = {'foto': None, 'pochemu': '', 'versii': {'a': versiya(komnata=True, dozalivka=True),
                                                 'b': versiya(sha='b', komnata=True, vid='brak', odobrena=False, pochemu='криво')}, 'popytki': []}
    SK.pometit_bez_dozalivki({N: t})
    assert t['versii']['a']['vid'] == 'ok' and t['versii']['a']['odobrena']
    assert (t['versii']['b']['vid'], t['versii']['b']['pochemu'], t['versii']['b']['bez_dozalivki']) == ('brak', 'криво', False)
