"""Метка происхождения в GLB и «готово» по хешу (`konveyer/proishozhdenie.py`, З8)."""
import json
import os
import struct

import pytest

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import proishozhdenie as P
from tools.scout.konveyer import stranica as S

NOMER = '112923:12504151862916647424'
BIN = b'\x01\x02\x03\x04' * 3000


def glb(path, dop: str = 'a') -> None:
    js = json.dumps({'asset': {'version': '2.0', 'generator': dop, 'extras': {'chuzhoe': 1}}, 'buffers': [{'byteLength': len(BIN)}]}).encode()
    js += b' ' * ((4 - len(js) % 4) % 4)
    data = struct.pack('<II', len(js), 0x4E4F534A) + js + struct.pack('<II', len(BIN), 0x004E4942) + BIN
    with open(path, 'wb') as f:
        f.write(struct.pack('<4sII', b'glTF', 2, 12 + len(data)) + data)


def tovar_s_pasportom(koren, progon='k3', itog='gotovo', nomer=NOMER):
    papka = os.path.join(koren, progon, nomer.replace(':', '_'))
    os.makedirs(papka)
    put = os.path.join(papka, 'glb.glb')
    glb(put)
    sha = K.sha_fayla(put)
    d = {'nomer': nomer, 'shagi': [{'imya': 'upak', 'status': 'proshla', 'prichina': '', 'chisla': {}, 'vyhod': {'glb': ['glb.glb', sha]}}],
         'itog': {'status': itog, 'prichina': '' if itog == 'gotovo' else 'шаг cvet: брак: цвет', 'sha_glb': sha}, 'popytki': []}
    with open(os.path.join(papka, 'pasport.json'), 'w', encoding='utf-8') as f:
        json.dump(d, f)
    return papka, put, d


def test_metka_v_fajle_geometriya_te_zhe_bajty_i_povtor_daet_tot_zhe_sha(tmp_path):
    put = str(tmp_path / 'm.glb')
    glb(put)
    m = {'skhema': 1, 'tovar': NOMER, 'konvejer': 'k3', 'shagi': [{'shag': 'cvet', 'status': 'ne_proshla', 'vhod_sha': 'f' * 64}]}
    P.postavit(put, m)
    data = open(put, 'rb').read()
    assert P.prochitat(put) == m and data.endswith(BIN) and struct.unpack('<I', data[8:12])[0] == len(data)
    j, _ = P._razobrat_glb(data)
    assert j['asset']['extras']['chuzhoe'] == 1 and j['asset']['generator'] == 'a'
    sha = K.sha_fayla(put)
    P.postavit(put, m)
    assert K.sha_fayla(put) == sha and os.listdir(tmp_path) == ['m.glb']


def test_metka_iz_pasporta_bez_shagov_posle_upakovki(tmp_path):
    papka = str(tmp_path / 'k2' / NOMER.replace(':', '_'))
    os.makedirs(papka)
    cvet = os.path.join(papka, 'glb_cvet.glb')
    glb(cvet)
    d = {'nomer': NOMER, 'vhod': {'foto': ['a' * 64]}, 'put': {'put': 'mv'}, 'gen': {'seed': 7},
         'shagi': [{'imya': i, 'status': 'proshla', 'vhod_sha': i} for i in ('put', 'gen', 'cvet', 'upak', 'list')]}
    with open(os.path.join(papka, 'pasport.json'), 'w', encoding='utf-8') as f:
        json.dump(d, f)
    m = P.metka(K.Tovar(nomer=NOMER, papka=papka, fayly={'glb_cvet': cvet}), K.Kontekst(papka_progona=str(tmp_path / 'k2'), versiya_koda='abc'))
    assert m['konvejer'] == 'k2' and m['versiya_koda'] == 'abc' and m['foto_sha'] == ['a' * 64] and m['gen'] == {'seed': 7} and m['put'] == 'mv'
    assert [z['shag'] for z in m['shagi']] == ['put', 'gen', 'cvet'] and m['vhod_upak_sha'] == K.sha_fayla(cvet)
    assert P.metka(K.Tovar(nomer=NOMER, papka=papka), K.Kontekst(papka_progona='/x/y', dop={'konvejer': 'k4'}))['konvejer'] == 'k4'


def test_gotovo_tolko_poka_fajl_tot_zhe(tmp_path):
    papka, put, d = tovar_s_pasportom(str(tmp_path))
    assert P.pochemu_ne_gotovo(papka, d) == ''
    s = P.schet([str(tmp_path / '**' / '*.glb')], {NOMER})
    assert s['gotovo'] == {NOMER} and s['modelej'] == {NOMER} and not s['podmeneny']
    glb(put, 'drugoj')                                                          # файл подменили после «готово»
    assert 'sha не совпал' in P.pochemu_ne_gotovo(papka, d)
    s = P.schet([str(tmp_path / '**' / '*.glb')], {NOMER})
    assert not s['gotovo'] and not s['modelej'] and s['podmeneny'] == {NOMER}
    vse, _ = S.chitat_progony([str(tmp_path / 'k3')])                            # страницы видят то же: один источник
    assert vse[NOMER][0][1]['itog']['status'] == 'ne_gotovo' and 'sha не совпал' in vse[NOMER][0][1]['itog']['prichina']


def test_brak_eto_model_no_ne_gotovo_a_fajl_bez_pasporta_ne_model(tmp_path):
    tovar_s_pasportom(str(tmp_path), itog='ne_gotovo')
    drugoj = '93965:2952771967529803137'
    os.makedirs(tmp_path / 'staroe' / drugoj.replace(':', '_'))
    glb(str(tmp_path / 'staroe' / drugoj.replace(':', '_') / 'm.glb'))
    s = P.schet([str(tmp_path / '**' / '*.glb')], {NOMER, drugoj})
    assert s['modelej'] == {NOMER} and not s['gotovo'] and s['bez_zapisi'] == {drugoj}
    assert P.stroka('k1', s, 75) == 'k1: моделей 1/75 · готово 0 · файлов без записи в паспорте 1'


def test_schet_po_reestru(tmp_path, capsys):
    tovar_s_pasportom(str(tmp_path))
    (tmp_path / 'spisok.txt').write_text(f'{NOMER}\n93965:2952771967529803137\n', encoding='utf-8')
    reestr = tmp_path / 'r.json'
    reestr.write_text(json.dumps({'spisok': str(tmp_path / 'spisok.txt'), 'konvejery': [{'klyuch': 'k3', 'modeli': [str(tmp_path / 'k3' / '**' / '*.glb')]}]}), encoding='utf-8')
    assert P.main(['--reestr', str(reestr)]) == 0
    assert capsys.readouterr().out.strip() == 'k3: моделей 1/2 · готово 1'


def test_zapis_zadnim_chislom_tolko_po_stroke_zhurnala_s_tem_zhe_fajlom(tmp_path):
    papka = tmp_path / 'progon' / NOMER.replace(':', '_')
    papka.mkdir(parents=True)
    fajl, otvet, chuzhoj = str(papka / 'glb_syroy.glb'), str(tmp_path / 'otvet.glb'), str(tmp_path / 'chuzhoj.glb')
    glb(fajl)
    glb(otvet)
    glb(chuzhoj, 'b')
    zhurnal = tmp_path / 'salad.log'
    zhurnal.write_text(f'10:00:00 товар {NOMER} done  видео 14 ГБ {chuzhoj}\n10:00:01 товар 1:2 done {otvet}\n10:00:02 товар {NOMER} done  видео 14 ГБ {otvet}\n', encoding='utf-8')
    maski = [str(tmp_path / 'progon' / '**' / '*.glb')]
    assert P.schet(maski, {NOMER})['bez_zapisi'] == {NOMER}
    for n in (1, 2, 9):                                                            # другой файл, другой товар, нет строки
        with pytest.raises(ValueError):
            P.vosstanovit(fajl, f'{zhurnal}:{n}')
    assert not (papka / P.VOSSTANOVLENO).exists()
    z = P.vosstanovit(fajl, f'{zhurnal}:3')
    assert z['pometka'] == f'восстановлено по журналу {zhurnal}:3' and z['sha'] == K.sha_fayla(otvet)
    s = P.schet(maski, {NOMER})
    assert s['modelej'] == s['vosstanovleno'] == {NOMER} and not s['bez_zapisi'] and not s['gotovo']
    glb(fajl, 'c')                                                                  # файл подменили — запись его не держит
    s = P.schet(maski, {NOMER})
    assert not s['modelej'] and s['podmeneny'] == {NOMER}


def test_ne_gnali_bez_razmera_v_stroke_schyota(tmp_path, capsys):
    pom = tmp_path / 'ne-gnali.jsonl'
    pom.write_text(json.dumps({'nomer': NOMER, 'pochemu': 'не гнали: нет размера'}, ensure_ascii=False) + '\n', encoding='utf-8')
    (tmp_path / 'spisok.txt').write_text(NOMER + '\n', encoding='utf-8')
    r = {'spisok': str(tmp_path / 'spisok.txt'), 'konvejery': [{'klyuch': 'k1', 'modeli': [str(tmp_path / 'net' / '*.glb')], 'bez_razmera': str(pom)}]}
    (tmp_path / 'r.json').write_text(json.dumps(r), encoding='utf-8')
    assert P.main(['--reestr', str(tmp_path / 'r.json')]) == 0
    assert 'не гнали: нет размера 1' in capsys.readouterr().out
