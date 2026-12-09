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
    """Правило поведения: включено, без «всегда» (прежнее поведение Ч6, TG 4404) — страховка TG 4267 включается тестами `vsegda` сама."""
    monkeypatch.setitem(V.PRAVILA, 'enabled', True)
    monkeypatch.setitem(V.PRAVILA, 'vsegda', False)


def test_vyklyuchatel_vkl_s_why():
    zhivoj = json.loads((Path(V.__file__).resolve().parent / 'vhod_naruzhu.json').read_text(encoding='utf-8'))
    assert zhivoj['enabled'] is True and zhivoj['vsegda'] is True and 'TG 4267' in zhivoj['_enabled_why'] and 'TG 4267' in zhivoj['_vsegda_why']


def two_rooms(entr=None, mid=None):
    """Две комнаты 3×4 (A слева, B справа), вход d_entrance на верхней наружной стене (наружу — y < 0 → 'left' при from→to слева направо),
    межкомнатная d_mid на перегородке x=3."""
    walls = [{'id': 'w1', 'from': [0, 0], 'to': [6, 0], 'kind': 'exterior', 'thickness': 0.3},
             {'id': 'w2', 'from': [6, 0], 'to': [6, 4], 'kind': 'exterior', 'thickness': 0.3},
             {'id': 'w3', 'from': [6, 4], 'to': [0, 4], 'kind': 'exterior', 'thickness': 0.3},
             {'id': 'w4', 'from': [0, 4], 'to': [0, 0], 'kind': 'exterior', 'thickness': 0.3},
             {'id': 'w5', 'from': [3, 0], 'to': [3, 4], 'kind': 'interior', 'thickness': 0.12}]
    ops = [dict({'id': 'd_entrance', 'wall': 'w1', 'type': 'door', 'offset': 0.5, 'width': 0.9}, **(entr or {})),
           dict({'id': 'd_mid', 'wall': 'w5', 'type': 'door', 'offset': 1.5, 'width': 0.8}, **(mid or {}))]
    rooms = [{'id': 'A', 'name': 'Прихожая', 'polygon': [[0, 0], [3, 0], [3, 4], [0, 4]]}, {'id': 'B', 'name': 'Комната', 'polygon': [[3, 0], [6, 0], [6, 4], [3, 4]]}]
    return {'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'openings': ops, 'rooms': rooms}]}


def test_vsegda_vhod_vnutr_stanovitsya_naruzhu_mezhkomnatnaya_ne_menyaetsya(monkeypatch):
    """Страховка TG 4267: нейросеть дала входной opens_to внутрь → наружу (src chistka_Ch6, петля как дала нейросеть); межкомнатная — как дала нейросеть."""
    monkeypatch.setitem(V.PRAVILA, 'vsegda', True)
    p = two_rooms(entr={'opens_to': 'right', 'hinge': 'end'}, mid={'opens_to': 'right', 'hinge': 'start'})
    do = json.loads(json.dumps(p))
    notes = []
    q = V.primenit(p, notes)
    assert p == do                                                                                  # вход не меняется — копия
    assert dver(q)['opens_to'] == 'left' and dver(q)['src'] == 'chistka_Ch6' and dver(q)['hinge'] == 'end'
    assert dver(q, 'd_mid') == dver(do, 'd_mid')                                                    # межкомнатная — ровно как дала нейросеть
    assert any('страховка TG 4267' in n for n in notes)
    q2, _h, _s, _n = PP.primenit(two_rooms(entr={'opens_to': 'right'}, mid={'opens_to': 'left'}), podpisi='')        # и в конвейере плана
    assert dver(q2)['opens_to'] == 'left' and dver(q2, 'd_mid')['opens_to'] == 'left'


def test_vsegda_vhod_uzhe_naruzhu_tot_zhe_obekt(monkeypatch):
    monkeypatch.setitem(V.PRAVILA, 'vsegda', True)
    p = two_rooms(entr={'opens_to': 'left'}, mid={'opens_to': 'right'})
    assert V.primenit(p) is p


def test_vsegda_vykl_vnutr_kak_dal_opus(monkeypatch):
    """Контроль (способен упасть): без «всегда» тот же вход внутрь остаётся как дала нейросеть."""
    p = two_rooms(entr={'opens_to': 'right'})
    assert V.primenit(p) is p and dver(p)['opens_to'] == 'right'


def test_vsegda_ne_trogaet_vkl_off(monkeypatch):
    monkeypatch.setitem(V.PRAVILA, 'vsegda', True)
    monkeypatch.setitem(V.PRAVILA, 'enabled', False)
    p = two_rooms(entr={'opens_to': 'right'})
    assert V.primenit(p) is p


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
