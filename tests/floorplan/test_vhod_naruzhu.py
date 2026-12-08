"""Ч6: входная дверь наружу (T-20261207-29; владелец TG 4404; план etazhi-nejroset-chistki-01 Ф2, совет 283 § 2 Ч6). Без сети, моделей и данных DEV.
  + вход без поля открывания → opens_to наружу (сторона без пола квартиры), src chistka_Ch6; стена задом наперёд — сторона зеркальна; вход без d_entrance — по комнате;
  − поле opens_to есть и смотрит внутрь → как дал Opus, строка в журнал; два кандидата на вход — не трогаем;
  выкл (vhod_naruzhu.json enabled) — план тот же объект (контроль: тест способен упасть)."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import plan_pravila as PP  # noqa: E402
import vhod_naruzhu as V  # noqa: E402


def kv(w1=((0, 0), (6, 0)), dver=None, drugie=()):
    dver = dict({'id': 'd_entrance', 'wall': 'w1', 'type': 'door', 'offset': 2.0, 'width': 0.9}, **(dver or {}))
    walls = [{'id': 'w1', 'from': list(w1[0]), 'to': list(w1[1]), 'kind': 'exterior', 'thickness': 0.3},
             {'id': 'w2', 'from': [6, 0], 'to': [6, 4], 'kind': 'exterior', 'thickness': 0.3},
             {'id': 'w3', 'from': [6, 4], 'to': [0, 4], 'kind': 'exterior', 'thickness': 0.3},
             {'id': 'w4', 'from': [0, 4], 'to': [0, 0], 'kind': 'exterior', 'thickness': 0.3}]
    return {'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'openings': [dver, *drugie],
                                      'rooms': [{'id': 'r1', 'name': 'Комната', 'polygon': [[0, 0], [6, 0], [6, 4], [0, 4]]}]}]}


def dver(p, i='d_entrance'):
    return next(o for o in p['levels'][0]['openings'] if o['id'] == i)


@pytest.fixture(autouse=True)
def _pravilo_vklyucheno(monkeypatch):
    """На /try правило выключено (владелец TG 4562–4568: только ответ нейросети) — тесты поведения включают его сами."""
    monkeypatch.setitem(V.PRAVILA, 'enabled', True)


def test_vyklyuchatel_vykl_s_why():
    zhivoj = json.loads((Path(V.__file__).resolve().parent / 'vhod_naruzhu.json').read_text(encoding='utf-8'))
    assert zhivoj['enabled'] is False and 'TG 4562' in zhivoj['_enabled_why']
    assert 'TG 4404' in V.PRAVILA['_enabled_why']


def test_bez_polya_naruzhu():
    notes = []
    q = V.primenit(kv(), notes)
    assert dver(q)['opens_to'] == 'left' and dver(q)['src'] == 'chistka_Ch6' and 'hinge' not in dver(q)   # снаружи — y < 0: слева от взгляда (0,0)→(6,0)
    assert any('наружу' in n for n in notes)
    p = kv(w1=((6, 0), (0, 0)), dver={'offset': 3.1})                                                   # та же дверь, стена задом наперёд
    assert dver(V.primenit(p))['opens_to'] == 'right'


def test_v_konvejere_pravil_plana():
    q, _h, _s, notes = PP.primenit(kv(), podpisi='')
    assert dver(q)['opens_to'] == 'left' and any('Ч6' in n for n in notes)


def test_pole_vnutr_kak_dal_opus():
    p = kv(dver={'opens_to': 'right', 'hinge': 'start'})
    notes = []
    assert V.primenit(p, notes) is p and any('внутрь — как дал Opus' in n for n in notes)
    p2 = kv(dver={'opens_to': 'left'})
    assert V.primenit(p2) is p2                                                                         # уже наружу — тот же объект


def test_bez_d_entrance_po_komnate_i_dva_kandidata():
    p = kv(dver={'id': 'd1'})
    assert dver(V.primenit(p), 'd1')['opens_to'] == 'left'
    dva = kv(dver={'id': 'd1'}, drugie=({'id': 'd2', 'wall': 'w3', 'type': 'door', 'offset': 1.0, 'width': 0.9},))
    assert V.primenit(dva) is dva                                                                      # два входа-кандидата — не трогаем


def test_vykl_tot_zhe_obekt(monkeypatch):
    p = kv()
    monkeypatch.setitem(V.PRAVILA, 'enabled', False)
    assert V.primenit(p) is p
    q, _h, _s, _n = PP.primenit(p, podpisi='')
    assert 'opens_to' not in dver(q)
