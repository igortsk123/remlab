"""Ворота перед показом владельцу (`konveyer/sverka_etalon.py`): паспорта против эталонов — совпало, разошлось, сверять нечем."""
import json
import os

import pytest

from tools.scout.konveyer import sverka_etalon as E

KONV = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def shag(imya, status='proshla', prichina='', **kw):
    return {'imya': imya, 'status': status, 'prichina': prichina, 'chisla': {}, 'vyhod': {}, **kw}


def pasport(*shagi, nomer='9:1', put='odno', itog='ne_provereno'):
    return {'nomer': nomer, 'itog': {'status': itog, 'prichina': ''}, 'shagi': list(shagi), 'popytki': [], 'put': {'put': put}}


HOROSHIJ = pasport(shag('put'), shag('gen'), shag('forma'), shag('cvet'), put='mv')


@pytest.mark.parametrize('imya,d,na_dele', [
    ('forma_ne_brak', HOROSHIJ, ''),
    ('forma_ne_brak', pasport(shag('forma', 'ne_provereno', 'полоски по краям', chisla={'polosa': 'glazom'})), ''),
    ('forma_ne_brak', pasport(shag('forma', 'ne_proshla', 'dyra: …')), 'Брак: в модели дыра.'),
    ('forma_ne_brak', pasport(shag('forma', 'ne_provereno', 'нет входа: glb_syroy')), 'форма не проверялась'),
    ('forma_ne_brak', pasport(shag('put')), 'форма не проверялась'),
    ('cvet_provereno', pasport(shag('cvet', 'ne_proshla', 'не тот цвет')), ''),
    ('cvet_provereno', pasport(shag('forma', 'ne_proshla', 'dyra: …')), 'цвет не проверялся'),
    ('prorezi_provereny', HOROSHIJ, 'проверки прорезей в паспорте нет'),
    ('prorezi_provereny', pasport(shag('forma', chisla={'prorezi': 'proshla'})), ''),
    ('prorezi_provereny', pasport(shag('cvet', chisla={'prorezi': 'proshla'})), 'проверки прорезей в паспорте нет'),
    ('prorezi_provereny', pasport(shag('forma', chisla={'prorezi': 'ne_provereno'})), 'проверки прорезей в паспорте нет'),
    ('vhodit', HOROSHIJ, ''),
    ('vhodit', pasport(shag('put', 'ne_proshla', 'нет пригодного фото')), 'не прошёл вход: нет пригодного фото'),
    ('razmery_iz_mcp', pasport(shag('put', 'ne_proshla', 'нет размеров в MCP: известно 2 из 3 мер')), ''),
    ('razmery_iz_mcp', pasport(shag('put', 'ne_proshla', 'нет размеров в карточке: известно 2 из 3')), 'не прошёл вход: нет размеров в карточке: известно 2 из 3'),
    ('put_mv', HOROSHIJ, ''),
    ('put_mv', pasport(shag('put'), put='odno'), 'идёт не по нескольким фото (путь: odno)'),
    ('put_mv', pasport(shag('put', 'ne_provereno', 'в задании одно фото'), put='mv'), 'не прошёл вход: в задании одно фото'),
])
def test_proverka(imya, d, na_dele):
    assert E.PROVERKI[imya][1]([('/net', d)], d) == na_dele


def test_model_po_fajlu_v_papke(tmp_path):
    d = pasport(shag('put'))
    assert E.est_model([(str(tmp_path), d)], d) == 'модели в паспортах нет'
    (tmp_path / 'glb_syroy.glb').write_bytes(b'g' * 6000)
    assert E.est_model([(str(tmp_path), d)], d) == ''


def test_fajl_etalonov_chitaetsya_i_stroki_vhoda_iz_koda():
    et = E.chitat_etalony(E.ETALONY)
    assert len(et) >= 33 and {x for e in et for x in e['zhdem']} == set(E.PROVERKI)
    with open(os.path.join(KONV, 'vhod_mcp.py'), encoding='utf-8') as f:
        src = f.read()
    for stroka in E.NET_RAZMEROV_MCP:
        assert f"'{stroka}'" in src, stroka


def etalony(tmp_path, *stroki):
    put = tmp_path / 'e.json'
    put.write_text(json.dumps({'etalony': list(stroki)}, ensure_ascii=False), encoding='utf-8')
    return str(put)


def et(nomer='9:1', zhdem=('forma_ne_brak',)):
    return {'nomer': nomer, 'slova': 'не брак', 'istochnik': 'TG 1', 'zhdem': list(zhdem)}


def progon(tmp_path, d):
    papka = tmp_path / 'p' / d['nomer'].replace(':', '_')
    papka.mkdir(parents=True)
    (papka / 'pasport.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    return str(tmp_path / 'p')


def test_kod_vozvrata_0_pri_sovpadenii_1_pri_rashozhdenii(tmp_path, capsys):
    p = progon(tmp_path, HOROSHIJ)
    assert E.main(['--progon', p, '--etalony', etalony(tmp_path, et())]) == 0
    assert E.main(['--progon', p, '--etalony', etalony(tmp_path, et(), et('9:2'))]) == 1
    out = capsys.readouterr().out
    assert 'на деле: паспорта нет' in out and 'совпали 1 · расходятся 1' in out


def test_otsev_vhoda_sovpadaet_tolko_tam_gde_zhdali(tmp_path):
    p = progon(tmp_path, HOROSHIJ)
    o = tmp_path / 'otsev.txt'
    o.write_text('9:2\tнет размеров в MCP: известно 2 из 3 мер, не текстиль\n9:3\tнет размеров в MCP: известно 2 из 3 мер\n', encoding='utf-8')
    assert E.main(['--progon', p, '--otsev', str(o), '--etalony', etalony(tmp_path, et('9:2', ['razmery_iz_mcp']))]) == 0
    assert E.main(['--progon', p, '--otsev', str(o), '--etalony', etalony(tmp_path, et('9:3', ['vhodit']))]) == 1


@pytest.mark.parametrize('stroki', [[], [et(zhdem=['net_takoj'])], [et(), et()], [{'nomer': '9:1', 'zhdem': ['vhodit']}]])
def test_plohoj_fajl_etalonov_eto_2(tmp_path, stroki):
    assert E.main(['--progon', progon(tmp_path, HOROSHIJ), '--etalony', etalony(tmp_path, *stroki)]) == 2


def test_bez_pasportov_eto_2(tmp_path):
    assert E.main(['--progon', str(tmp_path / 'pusto'), '--etalony', etalony(tmp_path, et())]) == 2


def test_razmer_dayot_stranica_kalvi_i_boss_ne_trebuyut_mcp():
    """TG 5667: нет размера в MCP — его даёт страница магазина (Кальви, Босс); Кашемир — на странице размеров нет, остаётся «без MCP не входит»."""
    po_nomeru = {e['nomer']: e for e in E.chitat_etalony(E.ETALONY)}
    for nomer in ('112923:9946975706398844571', '114082:3999628418760437254'):
        assert po_nomeru[nomer]['zhdem'] == ['vhodit'] and 'TG 5667' in po_nomeru[nomer]['istochnik'], nomer
    assert po_nomeru['114667:15720171431240619440']['zhdem'] == ['razmery_iz_mcp']
