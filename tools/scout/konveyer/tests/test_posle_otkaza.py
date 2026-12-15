"""Ключ `posle_otkaza` (план konveyer-75-vse-01): после брака модели упаковка и лист идут, платные шаги — нет. Без сети, Salad и денег."""
import json
import os

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import run as R

NOMER = '112923:1111111111111111111'
IMENA = ['put', 'gen', 'forma', 'cvet', 'upak', 'list']


def _zap(put, tekst):
    os.makedirs(os.path.dirname(put), exist_ok=True)
    with open(put, 'w', encoding='utf-8') as f:
        f.write(tekst)
    return put


def _progon(tmp_path, vyzovy, mashina_cvet=False, posle=('upak', 'list'), peredelka=False):
    def put(t, k):
        return K.Rezultat('proshla', vyhod={'rgba': _zap(t.novyj_put('rgba'), 'foto')})

    def gen(t, k):
        return K.Rezultat('proshla', vyhod={'glb_syroy': _zap(t.novyj_put('glb_syroy'), 'syroy')})

    def forma(t, k):
        vyzovy.append('forma')
        return K.Rezultat('ne_proshla', prichina='брак: dyra')

    def cvet(t, k):
        vyzovy.append('cvet')
        return K.ne_provereno('не должен вызываться')

    def upak(t, k):
        vyzovy.append('upak')
        with open(t.fayl('glb_cvet'), encoding='utf-8') as f:
            return K.Rezultat('proshla', vyhod={'glb': _zap(t.novyj_put('glb'), f.read())})

    def lst(t, k):
        vyzovy.append('list')
        return K.Rezultat('proshla', vyhod={'list': _zap(t.novyj_put('list'), 'list')})

    vhody = {'put': [], 'gen': ['rgba'], 'forma': ['glb_syroy'], 'cvet': ['glb_forma'], 'upak': ['glb_cvet'], 'list': ['glb']}
    cfg = {'poryadok': IMENA, 'obyazatelnye': IMENA, 'ostanovka_posle_otkaza': True, 'posle_otkaza': list(posle),
           'zamena_vhoda': R.zagruzit_konfig(R.SHAGI_JSON)['zamena_vhoda'],
           'shagi': {i: {'modul': 'x.' + i, 'vhod': vhody[i], 'popytka': [], 'mashina': i == 'cvet' and mashina_cvet, 'versiya': '1'} for i in IMENA}}
    podmena = {i: (f, '1') for i, f in zip(IMENA, (put, gen, forma, cvet, upak, lst))}
    if not peredelka:
        podmena['_povtor'] = None            # здесь проверяется только `posle_otkaza`; переделка по «брак: dyra» — отдельным тестом ниже
    return R.vypolnit_tovar(NOMER, K.Kontekst(papka_progona=str(tmp_path), versiya_koda='test'), cfg, podmena, log=lambda *a: None)


def test_posle_braka_est_finalnyj_fajl(tmp_path):
    vyzovy = []
    _progon(tmp_path, vyzovy)
    assert vyzovy == ['forma', 'upak', 'list']
    papka = tmp_path / NOMER.replace(':', '_')
    assert (papka / 'glb.glb').read_text(encoding='utf-8') == 'syroy'
    zapisi = json.loads((papka / 'pasport.json').read_text(encoding='utf-8'))
    assert 'dyra' in json.dumps(zapisi, ensure_ascii=False)


def test_povtor_nichego_ne_pereschityvaet(tmp_path):
    _progon(tmp_path, [])
    vyzovy = []
    _progon(tmp_path, vyzovy)
    assert vyzovy == []


def test_platnyj_shag_posle_braka_ne_idet_dazhe_nazvannyj(tmp_path):
    vyzovy = []
    _progon(tmp_path, vyzovy, mashina_cvet=True, posle=('cvet', 'upak', 'list'))
    assert 'cvet' not in vyzovy and 'upak' in vyzovy


def test_bez_klyucha_kak_ranshe(tmp_path):
    vyzovy = []
    _progon(tmp_path, vyzovy, posle=())
    assert vyzovy == ['forma']


def test_dyra_idet_v_peredelku_odin_raz_i_stop(tmp_path):
    """«брак: dyra» от общей постановки узнаётся: одна переделка с новым зерном; тот же отказ второй раз — стоп."""
    vyzovy = []
    _progon(tmp_path, vyzovy, posle=(), peredelka=True)
    assert vyzovy == ['forma', 'forma']
    pas = json.loads((tmp_path / NOMER.replace(':', '_') / 'pasport.json').read_text(encoding='utf-8'))
    assert len(pas['popytki']) == 1 and 'rychag=zerno_plus1' in pas['popytki'][0]['prichina']
    assert 'два одинаковых отказа подряд' in pas['itog']['prichina']


def test_v_obshchem_poryadke_posle_braka_tolko_besplatnye():
    cfg = R.zagruzit_konfig(R.SHAGI_JSON)
    assert cfg['posle_otkaza'] == ['upak', 'list']
    assert not any(cfg['shagi'][i].get('mashina') for i in cfg['posle_otkaza'])
