"""T-20261207-04: счётчик «стен, ставших кривыми» в замере и мерке В3 (`vkl_krivye_v_merke`): считается по соседнему плану ДО подтяжки; лист с такой стеной не «хороший»,
прежний ответ мерки хранится отдельно; выключено или не с чем сравнить — «не измерено», а не ноль. Чужой модуль мерки подменён: снимок и модель не нужны."""
import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import plastilin as PL  # noqa: E402
import try_etazhi as TE  # noqa: E402
import try_vtoroj_prohod as TV  # noqa: E402

FIT = {'scale_px_per_unit_cm': 0.8, 'shift_px': [40.0, 40.0]}


def _plan(kosaya=0.0):
    """прямоугольник 6 × 4 м; kosaya — на сколько метров уехал вниз правый конец верхней стены."""
    t = [[0.0, 0.0], [6.0, kosaya], [6.0, 4.0], [0.0, 4.0]]
    walls = [{'id': 'w%d' % i, 'from': a, 'to': b} for i, (a, b) in enumerate(zip(t, t[1:] + t[:1]))]
    return {'units': 'm', 'levels': [{'id': 'L1', 'walls': walls}]}


def _para(tmp_path, posle):
    pc = tmp_path / 'plan-clean.json'
    pc.write_text(json.dumps(posle), encoding='utf-8')
    (tmp_path / 'plan-clean.do-podtyazhki.json').write_text(json.dumps(_plan()), encoding='utf-8')
    return pc


def _vkl(monkeypatch, on=True):
    R = dict(PL.load_rules(), vkl_krivye_v_merke=on)
    monkeypatch.setattr(PL, 'load_rules', lambda *a, **k: copy.deepcopy(R))


def test_schet_po_sosednemu_planu(tmp_path, monkeypatch):
    _vkl(monkeypatch)
    (tmp_path / 'a').mkdir()
    (tmp_path / 'b').mkdir()
    assert TE._schet_krivyh(_para(tmp_path / 'a', _plan(0.25)), FIT) >= 1          # 25 см = 20 точек листа
    assert TE._schet_krivyh(_para(tmp_path / 'b', _plan()), FIT) == 0


def test_vykl_i_bez_plana_do_ne_izmereno(tmp_path, monkeypatch):
    assert PL.load_rules()['vkl_krivye_v_merke'] is False
    pc = _para(tmp_path, _plan(0.25))
    assert TE._schet_krivyh(pc, FIT) is None                                        # выключено
    _vkl(monkeypatch)
    assert TE._schet_krivyh(pc, {}) is None                                         # нет масштаба — не ноль
    (tmp_path / 'bez').mkdir()
    odin = tmp_path / 'bez' / 'plan-clean.json'
    odin.write_text(json.dumps(_plan(0.25)), encoding='utf-8')
    assert TE._schet_krivyh(odin, FIT) is None                                      # не с чем сравнить


@pytest.mark.parametrize('prezhnij', [True, False])
def test_merka_s_krivymi_ne_horoshij(tmp_path, monkeypatch, prezhnij):
    monkeypatch.setattr(TV, '_zamena', lambda: SimpleNamespace(steny_csv=lambda p: {}, ocenit=lambda *a: {'horoshij': prezhnij}))
    monkeypatch.setattr(TV, 'mesto', lambda ov, csv_: {'status': 'ok', 'na_linii': 4})
    cv2.imwrite(str(tmp_path / 'list.png'), np.full((50, 50), 255, np.uint8))
    (tmp_path / 'plan.json').write_text(json.dumps(_plan()), encoding='utf-8')

    def mera(ov):
        return TV.mera_v3(tmp_path / 'plan.json', tmp_path / 'list.png', dict(FIT), ov, tmp_path / 'walls.csv')['ocenka']

    o = mera({'krivyh_sten': 2})
    assert o['horoshij'] is False and o['horoshij_bez_scheta'] is prezhnij and o['krivyh_sten'] == 2
    o = mera({'krivyh_sten': 0})
    assert o['horoshij'] is prezhnij and o['horoshij_bez_scheta'] is prezhnij
    o = mera({})                                                                    # счётчика в замере нет — как раньше
    assert o['horoshij'] is prezhnij and 'horoshij_bez_scheta' not in o and 'krivyh_sten' not in o


def test_povorot_na_liniyu_ne_krivaya(tmp_path, monkeypatch):
    _vkl(monkeypatch)
    pc = _para(tmp_path, _plan(0.25))
    vsego = TE._schet_krivyh(pc, FIT)
    zp = tmp_path / 'podtyazhka.json'
    zp.write_text(json.dumps({'pryamo_shag1': {'povorot_na_chernila': [{'uroven': 0, 'stena': 'w0'}]}}), encoding='utf-8')
    assert TE._schet_krivyh(pc, FIT) == vsego - 1                                   # повёрнутая на линию w0 — не кривая
    zp.write_text(json.dumps({'pryamo_shag1': {'povorot_na_chernila': [{'uroven': 0, 'stena': 'w2'}]}}), encoding='utf-8')
    assert TE._schet_krivyh(pc, FIT) == vsego                                       # разрешён поворот другой стены — эта считается
