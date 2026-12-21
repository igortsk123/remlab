"""Конвейер 2 той же командой (T-20261212-12): ключи dop `gen_worker_env` / `gen_vid` / `gen_gotovye`. Без них команда и хеш входа прежние; посчитанное берётся без машины;
уточнённая сетка не на месте — брак. Без сети, Salad и денег."""
import json
import os

import numpy as np
import pytest

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import run as R
from tools.scout.konveyer import shag_gen as G
from tools.scout.konveyer import shag_gen_k2 as G2
from tools.scout.konveyer import sovmeshchenie as SOV

NOMER, KOD = '112923:100', '112923_100'
ENV = {'PIXTEX_SHAPE_FROM': 'comfy-d3d', 'PIXTEX_COMFY_QUANT': 'int8'}


def _korobka(put, dx=1.0, dy=1.0, dz=1.0, sdvig=0.0):
    v = np.array([[x, y, z] for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)], np.float32) * (dx, dy, dz) + (sdvig, 0, 0)
    f = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]
    with open(put, 'wb') as fh:
        fh.write(G._glb_bytes(v, f))
    return str(put)


def _tovar(tmp_path):
    papka = tmp_path / KOD
    papka.mkdir()
    rgba = papka / 'rgba.png'
    rgba.write_bytes(b'x')
    return K.Tovar(nomer=NOMER, papka=str(papka), fayly={'rgba': str(rgba)})


def _dop(tmp_path, sdvig=0.0, imya=f'{KOD}-1024-42-0-tex'):
    d = tmp_path / 'gotovye'
    d.mkdir(exist_ok=True)
    _korobka(d / f'{imya}.glb')
    _korobka(d / f'{imya}.c.glb', sdvig=sdvig)
    _korobka(d / f'{imya}.c-rm.glb')
    return {'gen_worker_env': ENV, 'gen_vid': 'c', 'gen_gotovye': [str(d)]}


def _kom(dop):
    return G.komanda('odno', dop, '/s', NOMER, '/o', 'sufx', 0.3, 'fit')


def test_bez_klyuchej_komanda_i_vhod_prezhnie(tmp_path):
    start, _ = _kom({})
    assert 'PIXTEX_SHAPE_FROM=comfy' in start and 'PIXTEX_SHAPE_FROM=comfy-d3d' not in start
    t = _tovar(tmp_path)
    assert set(G.vneshnij_vhod(t, K.Kontekst(papka_progona=str(tmp_path)))) == {'variant', 'image', 'mv_skript', 'obhod'}


def test_worker_env_i_v_start_i_v_stop():
    for kom in _kom({'gen_worker_env': ENV}):
        assert 'PIXTEX_SHAPE_FROM=comfy-d3d' in kom and 'PIXTEX_SHAPE_FROM=comfy' not in kom
        assert kom.count('--model') == 1


@pytest.mark.parametrize('imya', [f'{KOD}-1024-42-0-tex', f'{KOD}-1024-42-0', f'{KOD}-1024-42-0-tex-fit'])
def test_gotovyj_bazovoe_zadanie(tmp_path, imya):
    glb, baza = G.gotovyj_glb(NOMER, _dop(tmp_path, imya=imya))
    assert os.path.basename(glb) == f'{imya}.c.glb' and os.path.basename(baza) == f'{imya}.glb'


def test_gotovyj_ne_beryot_varianty_i_chuzhie(tmp_path):
    dop = _dop(tmp_path, imya=f'{KOD}-1024-42-0-tex-fit-d1')
    assert G.gotovyj_glb(NOMER, dop) is None
    assert G.gotovyj_glb('112923:10', _dop(tmp_path)) is None


def test_gotovyj_bez_mashiny_i_deneg(tmp_path):
    t, dop = _tovar(tmp_path), _dop(tmp_path)

    def net_zapuska(*a, **k):
        raise AssertionError('машину не звать')
    k = K.Kontekst(papka_progona=str(tmp_path), suho=True, potolok=0.0, dop={**dop, 'zapusk': net_zapuska})
    assert G.gotovo_bez_mashiny(t, k)
    assert not R.nuzhna_mashina({'sh': {'mashina': True}, 'bez': G.bez_mashiny, 'gotovo': G.gotovo_bez_mashiny}, t, k)
    rez = G.run_paket([t], k)[NOMER]
    assert (rez.status, rez.dollary, rez.chisla['iou_min']) == ('proshla', 0.0, 1.0)
    assert os.path.isfile(rez.vyhod['glb_syroy'])
    assert rez.pasport['gen']['vetka'] == 'pixal3d-tex/comfy-d3d'


def test_peredelka_schitaetsya_zanovo(tmp_path):
    t, dop = _tovar(tmp_path), _dop(tmp_path)
    t.popytka = {'seed_formy_plus': 1}
    k = K.Kontekst(papka_progona=str(tmp_path), dop=dop)
    assert G.PUT.popytka_tovara(t)['seed'] == 1
    assert not G.gotovo_bez_mashiny(t, k)


def test_setka_ne_na_meste_brak(tmp_path):
    t, dop = _tovar(tmp_path), _dop(tmp_path, sdvig=0.9)
    rez = G.run_paket([t], K.Kontekst(papka_progona=str(tmp_path), dop=dop))[NOMER]
    assert rez.status == 'ne_proshla' and 'не совмещается' in rez.prichina
    assert not rez.vyhod


def test_mashina_beryot_nuzhnyj_vid(tmp_path):
    out = tmp_path / 'out'
    out.mkdir()
    for h in ('.a-rm.glb', '.c-d3d.glb', '.c.glb', '.glb'):
        _korobka(out / f'{KOD}-1024-42-0-tex{h}')
    assert G._najti_glb(str(out), KOD, 'odno', 42, 'c').endswith('-tex.c.glb')


def test_obyortka_k2_daet_nastrojki_bez_vneshnego_dop(tmp_path):
    k = K.Kontekst(papka_progona=str(tmp_path))
    v = G2.vneshnij_vhod(_tovar(tmp_path), k)
    assert v['image'] == G2.OBRAZ and v['gen_vid'] == 'c'
    assert v['gen_worker_env']['PIXTEX_SHAPE_FROM'] == 'comfy-d3d' and v['gen_worker_env']['PIXTEX_D3D_FETCH'] == '1'   # только вход хеша (готовые не пересчитываются); на ноду не уходит — ниже
    start, _ = _kom(k.dop)
    assert G2.OBRAZ in start and '_FETCH' not in start and 'PIXTEX_D3D_FETCH' not in k.dop['gen_worker_env']   # Z103: докачки на ноде нет


def test_k2_vhod_kak_do_snyatiya_fetch(tmp_path):
    """Z103 снял докачку с ноды, а вход шага gen готовых к2 не изменился: тот же словарь, что давали настройки с PIXTEX_D3D_FETCH=1 (иначе — платный пересчёт всех)."""
    staryj = dict(G2.NASTROJKI, gen_worker_env={'PIXTEX_SHAPE_FROM': 'comfy-d3d', 'PIXTEX_COMFY_QUANT': 'int8', 'PIXTEX_D3D_FETCH': '1'})
    tovar = _tovar(tmp_path)
    assert G2.vneshnij_vhod(tovar, K.Kontekst(papka_progona=str(tmp_path))) == G.vneshnij_vhod(tovar, K.Kontekst(papka_progona=str(tmp_path), dop=staryj))


def test_obyortka_k2_dop_progona_glavnee(tmp_path):
    k = K.Kontekst(papka_progona=str(tmp_path), dop={'gen_image': 'drugoj', 'gen_reuse': 'gruppa'})
    v = G2.vneshnij_vhod(_tovar(tmp_path), k)
    assert v['image'] == 'drugoj' and k.dop['gen_reuse'] == 'gruppa'


def test_obrezka_vyhoda_ne_menyaet_vhod(tmp_path):
    k = K.Kontekst(papka_progona=str(tmp_path))
    v = G2.vneshnij_vhod(_tovar(tmp_path), k)
    assert G2.TOLKO_ITOG not in v['gen_worker_env'] and k.dop['gen_worker_env'][G2.TOLKO_ITOG] == '1'
    start, _ = _kom(k.dop)
    assert f'{G2.TOLKO_ITOG}=1' in start


def test_pochistit_tolko_vydachu_proshedshih(tmp_path):
    out = tmp_path / 'gen-paket' / 'out-x'
    out.mkdir(parents=True)
    fayly = {n: _korobka(out / f'{n}-1024-42-0-tex.c.glb') for n in ('112923_100', '112923_101', '112923_1000')}
    itog = _korobka(tmp_path / 'itog.glb')
    rez = {'112923:100': K.Rezultat(status='proshla', vyhod={'glb_syroy': itog}), '112923:101': K.Rezultat(status='ne_proshla', prichina='брак')}
    assert G2.pochistit(str(tmp_path), rez) > 0
    assert not os.path.exists(fayly['112923_100']) and os.path.exists(fayly['112923_101']) and os.path.exists(fayly['112923_1000']) and os.path.isfile(itog)


def test_shagi_k2_zovut_obyortku():
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'shagi-k2.json'), encoding='utf-8') as f:
        assert json.load(f)['shagi']['gen']['modul'] == 'tools.scout.konveyer.shag_gen_k2'


def test_iou_sama_s_soboj_i_povyornutaya(tmp_path):
    a = _korobka(tmp_path / 'a.glb', 1.0, 1.0, 0.2)
    b = _korobka(tmp_path / 'b.glb', 0.2, 1.0, 1.0)
    assert SOV.sravnit_faily(a, a)['verdict'] == 'ok'
    assert SOV.sravnit_faily(a, b)['verdict'] == 'mimo'


def test_obraz_zapisan_v_odnom_meste():
    konveyer = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    s_obrazom = []
    for imya in sorted(os.listdir(konveyer)):
        if imya.startswith('shag_gen') and imya.endswith('.py'):
            with open(os.path.join(konveyer, imya), encoding='utf-8') as f:
                if 'mesh-pixal3d-trial@sha256:' in f.read():
                    s_obrazom.append(imya)
    assert s_obrazom == ['shag_gen.py']
