"""Замечания Astra 7 и 9 (14.12): рычаг переделки меняет именно ту операцию, чей результат чинит; форма к5 — файл, пропажу которого видно."""
import ast
import json
import os

import numpy as np
import pytest

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import povtor as V
from tools.scout.konveyer import run as R
from tools.scout.konveyer import shag_chasti as C
from tools.scout.konveyer import shag_gen_k3 as K3

trimesh = pytest.importorskip('trimesh')

SHAGI = os.path.join(os.path.dirname(__file__), '..')
WORKER = os.path.join(SHAGI, '..', 'salad', 'trellis', 'worker_trellis.py')
NOMER = '112923:4931844241000074255'
K_ = '112923_4931844241000074255'


def _shag(fayl, imya):
    with open(os.path.join(SHAGI, fayl), encoding='utf-8') as f:
        return json.load(f)['shagi'][imya]


def _tovar(tmp_path, **popytka):
    d = tmp_path / K_
    d.mkdir(exist_ok=True)
    glb = str(d / 'glb_forma.glb')
    trimesh.creation.box((1, 1, 1)).export(glb)
    t = K.Tovar(nomer=NOMER, papka=str(d), fayly={'glb_forma': glb})
    t.popytka = dict(popytka)
    return t


# ---------- 7: «пересчитать части» ----------

def _pasport_cveta(s_chastyami):
    from tools.scout.konveyer import pasport as P
    d = P.novyj(NOMER, 'test')
    d['shagi'] = [{'imya': 'cvet', 'status': 'ne_proshla', 'prichina': 'ΔE 9 по части «обивка»', 'chisla': {'n': 1}}]
    if s_chastyami:
        d['shagi'].insert(0, {'imya': 'chasti', 'status': 'proshla', 'prichina': '', 'chisla': {}})
    return d


@pytest.mark.parametrize('s_chastyami, shag', [(True, 'chasti'), (False, 'cvet')])
def test_pereschet_chastej_vozvrashchaet_na_shag_chastej_esli_on_est(tmp_path, s_chastyami, shag):
    r = V.reshit(_pasport_cveta(s_chastyami), K.Kontekst(papka_progona=str(tmp_path), potolok=5.0))
    assert r.rychag == 'pereschet_chastej' and r.shag_vozvrata == shag


@pytest.mark.parametrize('fayl', ['shagi-k3.json', 'shagi-k4.json', 'shagi-k5.json'])
def test_povtor_chastej_menyaet_hesh_shaga_chastej_a_pervaya_popytka_net(tmp_path, fayl):
    cfg = _shag(fayl, 'chasti')
    assert R.popytka_shaga(cfg, _tovar(tmp_path)) == {} == R.popytka_shaga(cfg, _tovar(tmp_path, chasti_po_materialam=False))
    assert R.popytka_shaga(cfg, _tovar(tmp_path, chasti_po_materialam=True)) == {'chasti_po_materialam': True}


def test_povtor_chastej_zovyot_segmentaciyu_zanovo_a_potom_berjot_iz_kesha(tmp_path):
    zapuski = []

    def zapusk(cmd, log, env=None, cwd=None):
        if '--stop-only' in cmd:
            return 0
        zapuski.append(cmd)
        out = cmd[cmd.index('--out') + 1]
        with open(cmd[cmd.index('--items') + 1], encoding='utf-8') as f:
            for it in json.load(f):
                d = os.path.join(out, it['sid'])
                os.makedirs(d, exist_ok=True)
                np.save(os.path.join(d, 'faces.npy'), np.array([0] * 6 + [1] * 6, np.int32))
                with open(os.path.join(d, 'meta.json'), 'w') as m:
                    json.dump({'names': ['seat', 'leg'], 'rc': 0}, m)
        with open(os.path.join(out, 'summary.json'), 'w') as f:
            json.dump({'cost_usd_est': 0.01, 'group': 'g'}, f)
        return 0

    t = _tovar(tmp_path)
    kont = K.Kontekst(papka_progona=str(tmp_path / 'progon'), potolok=5.0, dop={'chasti_obraz': 'ghcr.io/x/parts@sha256:t', 'chasti_stop_pauza_s': 0, 'chasti_zapusk': zapusk})
    assert C.run(t, kont).status == 'proshla' and len(zapuski) == 1
    assert C.run(t, kont).chisla.get('iz_kesha') and len(zapuski) == 1
    t.popytka = {'chasti_po_materialam': True}
    assert C.run(t, kont).status == 'proshla' and len(zapuski) == 2      # переделка: сегментация заново
    assert C.run(t, kont).chisla.get('iz_kesha') and len(zapuski) == 2   # второй раз за неё не платим
