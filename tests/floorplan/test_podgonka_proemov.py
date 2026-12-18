"""Подгонка проёмов /try к стандарту (podgonka_proemov.py; владелец TG 7427, ❓102, 17.12.2026). Без сети, моделей и данных DEV.
  + дверь по виду 0,96 → 0,9 (вход), окно 1,43 → 1,5, центр на месте, src podgonka_proemov;
  − двустворчатая, проход, окно вне допуска 10 см, не влезает — не трогаем; выкл (podgonka_proemov.json enabled) — план тот же объект."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import plan_pravila as PP  # noqa: E402
import podgonka_proemov as PG  # noqa: E402


def plan(ops):
    sq = [[0, 0], [4, 0], [4, 4], [0, 4]]
    walls = [{'id': 'w_out', 'from': [0, 0], 'to': [4, 0]}, {'id': 'w_top', 'from': [0, 4], 'to': [4, 4]}]
    return {'version': 'plan.v1', 'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'openings': ops, 'rooms': [{'id': 'A', 'name': 'Комната 1', 'polygon': sq}]}]}


def widths(p):
    return {o['id']: o['width'] for o in p['levels'][0]['openings']}


def test_dver_po_vidu_i_okno_k_ryadu_centr_na_meste():
    ops = [{'id': 'd1', 'type': 'door', 'wall': 'w_out', 'offset': 1.0, 'width': 0.96}, {'id': 'w1', 'type': 'window', 'wall': 'w_top', 'offset': 1.0, 'width': 1.43}]
    got, *_ = PP.primenit(plan(ops))
    assert abs(widths(got)['d1'] - 0.9) < 1e-9 and abs(widths(got)['w1'] - 1.5) < 1e-9
    for o, o0 in zip(got['levels'][0]['openings'], ops):
        assert abs(o['offset'] + o['width'] / 2 - (o0['offset'] + o0['width'] / 2)) < 1e-6 and o['src'] == PG.SRC


def test_shirokaya_dver_k_standartu_prohod_vne_dopuska_okno_vyklyuchatel_ne_trogayut():
    ops = [{'id': 'd2', 'type': 'door', 'wall': 'w_out', 'offset': 0.5, 'width': 1.5}, {'id': 'p1', 'type': 'passage', 'wall': 'w_out', 'offset': 2.5, 'width': 1.0},
           {'id': 'w2', 'type': 'window', 'wall': 'w_top', 'offset': 1.0, 'width': 1.65}]
    p = plan(ops)
    got = PG.primenit(p, [])
    assert got is not p and widths(got) == {'d2': 1.2, 'p1': 1.0, 'w2': 1.65}         # дверь 1,5 м → 1,2; проход и окно вне допуска как есть
    on = [{'id': 'w1', 'type': 'window', 'wall': 'w_top', 'offset': 1.0, 'width': 1.43}]
    p = plan(on)
    assert PG.primenit(p, [], dict(PG.PRAVILA, enabled=False)) is p                       # выкл — ответ как есть
    assert PG.primenit(p, [], dict(PG.PRAVILA)) is not p                                    # контроль: включённое правило тест способен уронить
