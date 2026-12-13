"""Шаг «швы» (З15): договор kontrakt.py — glb_shvy пишется ВСЕГДА (прорезанная форма или та же), роль вне белого списка — ne_primenyaetsya, нет входа — ne_provereno,
сбой ядра — форма как есть и proshla; цвет читает glb_shvy, если шаг стоит в порядке (иначе glb_forma). Без сети и Salad, 0 долл.
    pytest tools/scout/konveyer/tests/test_shag_shvy.py"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
sys.path.append(os.path.join(ROOT, 'tools', 'scout', 'salad', 'trellis'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_shag_shvy')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import shag_shvy as SS  # noqa: E402
from tools.scout.konveyer import shag_cvet as SC  # noqa: E402

NOMER = '112923:10588882839817258224'


def _tovar(papka, forma=True, rgba=True, razresheno=None):
    t = K.Tovar(nomer=NOMER, papka=papka, razresheno=razresheno)
    if forma:
        p = os.path.join(papka, 'glb_forma.glb')
        open(p, 'wb').write(b'FORMA')
        t.fayly['glb_forma'] = p
    if rgba:
        p = os.path.join(papka, 'rgba.png')
        open(p, 'wb').write(b'RGBA')
        t.fayly['rgba'] = p
    return t


def _kont(papka, rol):
    return K.Kontekst(papka_progona=papka, dop={'kartochki': {NOMER: {'role': rol, 'razmery_sm': [140, 74, 40]}}})


def test_ne_korpusnaya_ne_primenyaetsya_i_forma_idet_dalshe():
    d = tempfile.mkdtemp(prefix='shvy-')
    r = SS.run(_tovar(d), _kont(d, 'диван'))
    assert r.status == K.STATUSY[3] and 'не корпусная' in r.prichina
    assert open(r.vyhod['glb_shvy'], 'rb').read() == b'FORMA'                 # цвет читает glb_shvy — файл есть и равен форме


def test_net_vhoda_ne_provereno():
    d = tempfile.mkdtemp(prefix='shvy-')
    r = SS.run(_tovar(d, forma=False), _kont(d, 'тв-тумба'))
    assert r.status == K.STATUSY[2]
    assert not os.path.exists(os.path.join(d, 'glb_shvy.glb'))


def test_net_pozy_proshla_forma_kak_est():
    d = tempfile.mkdtemp(prefix='shvy-')
    SS._poza = lambda *a, **k: (None, None)
    r = SS.run(_tovar(d), _kont(d, 'тв-тумба'))
    assert r.status == K.STATUSY[0] and r.chisla['shvy_status'] == 'ne_rezano'
    assert open(r.vyhod['glb_shvy'], 'rb').read() == b'FORMA'


def test_sboj_yadra_ne_ostanavlivaet_konveyer():
    import numpy as np
    d = tempfile.mkdtemp(prefix='shvy-')
    SS._poza = lambda *a, **k: (np.eye(3), 'poza.json')
    SS._s_teksturoj = lambda glb: False

    def boom(*a, **k):
        raise ValueError('нет ракурса')
    SS.porezat = boom
    r = SS.run(_tovar(d), _kont(d, 'комод'))
    assert r.status == K.STATUSY[0] and 'швы не режем' in r.prichina
    assert open(r.vyhod['glb_shvy'], 'rb').read() == b'FORMA'


def test_uspeh_pishet_glb_shvy_i_pasport():
    import numpy as np
    d = tempfile.mkdtemp(prefix='shvy-')
    SS._poza = lambda *a, **k: (np.eye(3), 'poza.json')
    SS._s_teksturoj = lambda glb: False

    def ok(glb, rgba, dst, rol, Rm, Rr, rabota=None, **k):
        open(dst, 'wb').write(b'SHVY')
        return {'shvy_status': 'rezano', 'shvov_foto': 3, 'somnenie': ''}
    SS.porezat = ok
    r = SS.run(_tovar(d), _kont(d, 'ТВ-тумба'))                              # регистр роли не важен
    assert r.status == K.STATUSY[0] and r.chisla['shvov_foto'] == 3 and r.chisla['poza_iz'] == 'poza.json'
    assert open(r.vyhod['glb_shvy'], 'rb').read() == b'SHVY'


def test_cvet_chitaet_glb_shvy_esli_shag_v_poryadke():
    d = tempfile.mkdtemp(prefix='shvy-')
    t = _tovar(d, razresheno=frozenset({'glb_forma', 'glb_shvy', 'rgba'}))
    assert SC._forma_vhod(t, K).endswith('glb_forma.glb')                      # glb_shvy ещё не записан → форма
    p = os.path.join(d, 'glb_shvy.glb')
    open(p, 'wb').write(b'S')
    t.fayly['glb_shvy'] = p
    assert SC._forma_vhod(t, K) == p
    t2 = _tovar(d, razresheno=frozenset({'glb_forma', 'rgba'}))                # к1: шаг швов не стоит — glb_shvy не читать
    t2.fayly['glb_shvy'] = p
    assert SC._forma_vhod(t2, K).endswith('glb_forma.glb')


def test_shagi_json_shvy_podklyuchaem_modul():
    cfg = json.load(open(os.path.join(ROOT, 'tools', 'scout', 'konveyer', 'shagi.json'), encoding='utf-8'))
    sh = cfg['shagi']['shvy']
    assert sh['modul'] == 'tools.scout.konveyer.shag_shvy' and 'glb_shvy' in K.IMYA_FAYLA
    assert set(sh['vhod']) <= set(K.IMYA_FAYLA)
