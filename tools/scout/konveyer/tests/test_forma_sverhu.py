"""Корпус сверху — прямоугольник: трапеция бракуется с любой стороны, поворот, ручка и скругление — нет. Без сети и настоящих моделей."""
import json
import os
import sys
import types

import numpy as np
import trimesh

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
for p in (ROOT, os.path.join(ROOT, 'tools', 'scout'), os.path.join(ROOT, 'tools', 'scout', 'konveyer')):
    sys.path.insert(0, p)
import forma_sverhu as FS  # noqa: E402
from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import povtor  # noqa: E402
from tools.scout.konveyer import shag_forma as F  # noqa: E402

with open(os.path.join(ROOT, 'tools', 'scout', 'rules', 'forma-postanovka.json'), encoding='utf-8') as f:
    R = json.load(f)


def prizma(plan, vysota=0.8):
    """Выпуклый контур сверху [(x, z)…] → тело высотой `vysota`."""
    return trimesh.Trimesh(vertices=[(x, y, z) for x, z in plan for y in (0.0, vysota)]).convex_hull


def reshenie(m, povorot=0.0):
    a = np.radians(povorot)
    V = np.asarray(m.vertices) @ np.array([[np.cos(a), 0, -np.sin(a)], [0, 1, 0], [np.sin(a), 0, np.cos(a)]])
    return FS.prigovor(FS.kromki(V, np.asarray(m.faces)), R['korpus_sverhu_porog'])


def pryam(pered=1.0, zad=1.0, g=0.4):
    return [(-zad / 2, -g / 2), (zad / 2, -g / 2), (pered / 2, g / 2), (-pered / 2, g / 2)]


def test_trapeciya_brak_s_lyuboj_storony_i_pri_povorote():
    assert reshenie(prizma(pryam())) is None
    for povorot in (0.0, 7.0, -11.0):
        assert 'передние' in reshenie(prizma(pryam(pered=0.92)), povorot)
        assert 'задние' in reshenie(prizma(pryam(zad=0.92)), povorot)
    assert reshenie(prizma(pryam(pered=0.98))) is None          # в пределах порога


def test_ruchka_i_skruglenie_ne_brak():
    ruchka = trimesh.creation.box((0.2, 0.03, 0.05))
    ruchka.apply_translation((0, 0.6, 0.22))
    assert reshenie(trimesh.util.concatenate([prizma(pryam()), ruchka]), 5.0) is None
    r, ugly = 0.05, []
    for sx, sz, ot in ((1, 1, 0), (-1, 1, 90), (-1, -1, 180), (1, -1, 270)):
        ugly += [(sx * (0.5 - r) + r * np.cos(np.radians(ot + i)), sz * (0.2 - r) + r * np.sin(np.radians(ot + i))) for i in range(0, 91, 10)]
    assert reshenie(prizma(ugly)) is None


def test_godnaya_trapeciya_stanovitsya_brakom_bez_platnoj_peredelki(tmp_path):
    put = str(tmp_path / 'm.glb')
    prizma(pryam(pered=0.9)).export(put)
    kar = {'role': 'комод', 'name': 'Комод 100'}
    rez = K.Rezultat(status='proshla', vyhod={'glb_forma': put}, chisla={})
    F.proverka_sverhu(rez, kar, types.SimpleNamespace())
    assert rez.status == 'ne_proshla' and rez.prichina.startswith('trapeciya: корпус сверху не прямоугольник: передние')
    pasport = {'shagi': [{'imya': 'forma', 'status': rez.status, 'prichina': rez.prichina, 'chisla': rez.chisla}], 'popytki': []}
    assert povtor.reshit(pasport, types.SimpleNamespace(suho=False)).to_dict()['reshenie'] == 'ne_provereno'

    for chuzhoj in ({'role': 'тумба', 'name': 'Тумба угловая'}, {'role': 'стул', 'name': 'Стул'}):
        rez2 = K.Rezultat(status='proshla', vyhod={'glb_forma': put}, chisla={})
        F.proverka_sverhu(rez2, chuzhoj, types.SimpleNamespace())
        assert rez2.status == 'proshla'
