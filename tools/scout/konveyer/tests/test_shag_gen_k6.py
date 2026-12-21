"""Конвейер 6 (Z99, TG 3798): шаг gen — образ только digest к6, ключи машины к6, в паспорте сумма графа к6; файл шагов и строка реестра. Без сети, Salad и денег."""
import json
import os

import pytest

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import run as R
from tools.scout.konveyer import shag_gen as G
from tools.scout.konveyer import shag_gen_k6 as G6

KONV = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIGEST = 'ghcr.io/igortsk123/mesh-pixal3d-trial@sha256:' + 'a' * 64
NOMER, KOD = '112923:100', '112923_100'


def _tovar(tmp_path):
    papka = tmp_path / KOD
    papka.mkdir()
    (papka / 'rgba.png').write_bytes(b'x')
    return K.Tovar(nomer=NOMER, papka=str(papka), fayly={'rgba': str(papka / 'rgba.png')})


@pytest.mark.parametrize('obraz,chast', [('', 'нет digest'), ('ghcr.io/x/mesh-pixal3d-trial:k6', 'нет digest'), (G.IMAGE, 'образ конвейера 1')])
def test_bez_obraza_k6_mashinu_ne_zapuskaem(tmp_path, monkeypatch, obraz, chast):
    monkeypatch.setattr(G6, 'OBRAZ', '')
    monkeypatch.setattr(G6, 'NASTROJKI', {**G6.NASTROJKI, 'gen_image': ''})
    monkeypatch.setattr(G, 'run_paket', lambda *a, **k: pytest.fail('машина запущена без образа к6'))
    rez = G6.run_paket([_tovar(tmp_path)], K.Kontekst(papka_progona=str(tmp_path), dop={'gen_image': obraz} if obraz else {}))
    assert rez[NOMER].status == 'ne_provereno' and chast in rez[NOMER].prichina


def test_s_digest_klyuchi_k6_i_summa_grafa_k6(tmp_path, monkeypatch):
    videl = {}

    def fake(tovary, kontekst):
        videl['dop'] = dict(kontekst.dop)
        return {t.nomer: K.Rezultat(status='proshla', vyhod={}, pasport={'gen': {'graf_sha': 'k1'}}) for t in tovary}

    monkeypatch.setattr(G, 'run_paket', fake)
    rez = G6.run_paket([_tovar(tmp_path)], K.Kontekst(papka_progona=str(tmp_path), dop={'gen_image': DIGEST}))
    env = videl['dop']['gen_worker_env']
    assert env['PIXTEX_SHAPE_FROM'] == 'k6' and env['PIXTEX_K6_FETCH'] == '1' and env['PIXTEX_COMFY_QUANT'] == 'int8' and videl['dop']['gen_image'] == DIGEST
    pravilo = json.load(open(os.path.join(KONV, '..', 'rules', 'put-c-k6.json'), encoding='utf-8'))
    assert rez[NOMER].pasport['gen']['graf_sha'] == pravilo['sha256_kanon']


def test_komanda_drajvera_k6():
    dop = G6._k6(K.Kontekst(papka_progona='/p', dop={'gen_image': DIGEST})).dop
    start, stop = G.komanda('odno', dop, '/s', NOMER, '/o', 'sufx', 0.3, 'fit')
    for kom in (start, stop):
        assert 'PIXTEX_SHAPE_FROM=k6' in kom and 'PIXTEX_SHAPE_FROM=comfy' not in kom and kom[kom.index('--image') + 1] == DIGEST
    assert start[start.index('--model') + 1] == 'pixal3d-tex' and start[start.index('--tex-align') + 1] == 'fit'


def test_vhod_shaga_menyaet_obraz(tmp_path):
    t = _tovar(tmp_path)
    a = G6.vneshnij_vhod(t, K.Kontekst(papka_progona=str(tmp_path), dop={'gen_image': DIGEST}))
    b = G6.vneshnij_vhod(t, K.Kontekst(papka_progona=str(tmp_path), dop={'gen_image': DIGEST[:-1] + 'b'}))
    assert a != b and a['gen_worker_env']['PIXTEX_SHAPE_FROM'] == 'k6'


def test_fajl_shagov_k6():
    cfg = R.zagruzit_konfig(os.path.join(KONV, 'shagi-k6.json'))
    assert cfg['poryadok'] == ['put', 'gen', 'forma', 'upak', 'list'] and cfg['ostanovka_posle_otkaza'] is False
    assert cfg['shagi']['gen']['modul'] == 'tools.scout.konveyer.shag_gen_k6' and cfg['shagi']['gen']['mashina'] is True
    assert not {'cvet', 'chasti', 'proekciya', 'dozalivka', 'shvy'} & set(cfg['shagi'])                       # краска — граф владельца; переноса фото нет
    assert cfg['zamena_vhoda']['glb_cvet'] == 'glb_forma' and cfg['shagi']['upak']['vhod'] == ['glb_cvet']


def test_reestr_k6():
    d = json.load(open(os.path.join(KONV, 'konvejery.json'), encoding='utf-8'))
    k6 = [x for x in d['konvejery'] if x['klyuch'] == 'k6']
    assert len(k6) == 1 and k6[0]['dorogi'] == ['odno'] and k6[0]['progony'] == ['~/remlab-logs/konveyer-75/k6*', '~/remlab-logs/konveyer-75/kodom']
