"""z47-068 (директор 18.12, ❓1 да): «опора картины стоит спинкой у стены» — ОДНО правило сцены (`lib/configurator/wall-art.ts:supportWall`) и сборки
тура (`wall_art.at_wall`). Спальни тура Bnnl4DNMuVGm7CEmb32fxA: кровать не изголовьем к стене (зазор 125 и 135 см), 4 картины в цене, в 3D нет.
Те же случаи, что читает `tests/unit/wall-art.test.ts` (фикстура `tests/fixtures/wall-art-back.json`). Без сети и базы.
    ~/venvs/scout/bin/python -m pytest tests/floorplan/test_fon_wall_art_back.py -q"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'scout'))

import opus_dekor as ODK  # noqa: E402
import wall_art as WA  # noqa: E402

R = WA.rules()
FX = json.loads((ROOT / 'tests' / 'fixtures' / 'wall-art-back.json').read_text(encoding='utf-8'))
ROOM = (400.0, 350.0)
WALL_BED = {'role': 'кровать', 'x': 200, 'y': 106, 'rot': 0, 'w': 180, 'd': 210, 'h': 60}
MID_BED = {**WALL_BED, 'y': 185}                                       # зазор спинки 80 см
CHEST = {'role': 'комод', 'x': 200, 'y': 330, 'rot': 180, 'w': 100, 'd': 40, 'h': 80}


def cand(sid, w=100, h=70):
    return {'sid': sid, 'mid': '1', 'eid': sid, 'name': f'Картина {sid}', 'w': float(w), 'h': float(h), 'img': f'img/{sid}.jpg'}


def art(name, w=100, h=70, role='картина'):
    return {'role': role, 'strategy': 'procedural_plane', 'place': {}, 'sku': {'name': name, 'w': float(w), 'd': 2.5, 'h': float(h)}}


def test_fixture_threshold_is_rules_threshold():
    assert FX['back_gap_cm'] == R['back_gap_cm']


@pytest.mark.parametrize('c', FX['cases'], ids=[c['name'] for c in FX['cases']])
def test_twin_of_scene_back_wall(c):
    it = {'role': 'диван', **c['it'], 'w': 100, 'h': 80}
    back = WA.back_wall(tuple(c['room']), it)
    assert (back[1] if back else None) == c['gap']
    assert WA.at_wall(it, tuple(c['room']), R) == (c['wall'] is not None)
    assert (back[0] if back and c['wall'] else None) == c['wall']


def test_supports_skip_support_away_from_wall_and_fall_to_next_role():
    items = [MID_BED, CHEST]
    assert WA.supports(items, R) == [MID_BED, CHEST]                                       # без комнаты — как было (витрина /demo)
    assert WA.supports(items, R, ROOM) == [CHEST]


def test_refit_bed_in_middle_of_room_drops_all_pictures():
    v = {'id': 'opus-bedroom-1', 'items': [MID_BED], 'decor': [art('A1')]}
    assert WA.refit(v, 270, R, ROOM) == ['A1'] and v['decor'] == []


def test_refit_bed_at_wall_keeps_pictures():
    v = {'id': 'opus-bedroom-1', 'items': [WALL_BED], 'decor': [art('A1')]}
    assert WA.refit(v, 270, R, ROOM) == [] and len(v['decor']) == 1


def test_refit_hangs_over_next_support_like_scene():
    v = {'id': 'opus-bedroom-1', 'items': [MID_BED, CHEST], 'decor': [art('A1', w=60)]}
    assert WA.refit(v, 270, R, ROOM) == [] and len(v['decor']) == 1                       # 60/100 = 60 % над комодом


def test_refit_without_room_keeps_old_behaviour():
    v = {'id': 'x', 'items': [MID_BED], 'decor': [art('A1')]}
    assert WA.refit(v, 270, R) == [] and len(v['decor']) == 1


def test_assembly_no_picture_over_bed_away_from_wall():
    rows, log = ODK.kartiny([MID_BED], 270, [cand('a')], set(), ROOM)
    assert rows == [] and log == ['картина: нет опоры у стены (кровать, диван, комод)']


def test_assembly_picture_over_bed_at_wall():
    rows, log = ODK.kartiny([WALL_BED], 270, [cand('a')], set(), ROOM)
    assert [x['role'] for x in rows] == ['картина'] and log == []


def test_assembly_goes_to_chest_when_bed_not_at_wall():
    used = set()
    rows, _ = ODK.kartiny([MID_BED, CHEST], 270, [cand('a', w=60)], used, ROOM)
    assert [x['role'] for x in rows] == ['картина'] and used == {'a'}


def test_assembly_without_room_is_unchanged():
    rows, _ = ODK.kartiny([MID_BED], 270, [cand('a')], set())
    assert len(rows) == 1


def test_assembly_and_refit_agree_on_every_case():
    for c in FX['cases']:
        it = {'role': 'кровать', **c['it'], 'w': 180, 'h': 60}
        rows, _ = ODK.kartiny([it], 270, [cand('a', w=100)], set(), tuple(c['room']))
        v = {'id': 'v', 'items': [it], 'decor': [art('A1', w=100)]}
        gone = WA.refit(v, 270, R, tuple(c['room']))
        assert bool(rows) == (c['wall'] is not None) == (not gone), c['name']
