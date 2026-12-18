"""z47-068 (директор 18.12): тур Bnnl4DNMuVGm7CEmb32fxA — перевыпуск подменил диван (240 → 175 см), а пара картин 80+80 осталась от старого:
170 см = 97 % ширины нового дивана при пределе 85 %, сцена повесила одну, вторая — в цене без места. Теперь после подмены опоры картины
пересчитываются тем же условием, что подбор (`wall_art.fits` — одно с `pick`). Без сети и базы.
    ~/venvs/scout/bin/python -m pytest tests/floorplan/test_fon_kartiny_refit.py -q"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'scout'))

import wall_art as WA  # noqa: E402

R = WA.rules()


def art(name, w=80, h=120, role='картина'):
    return {'role': role, 'strategy': 'procedural_plane', 'place': {}, 'sku': {'name': name, 'w': float(w), 'd': 2.5, 'h': float(h)}}


def var(sofa_w, arts, sofa_h=90, extra=()):
    return {'id': 'opus-living', 'room_id': 'living',
            'items': [{'role': 'диван', 'w': sofa_w, 'd': 90, 'h': sofa_h}, {'role': 'столик', 'w': 100, 'd': 60, 'h': 47}],
            'decor': [{'role': 'ваза', 'sku': {'name': 'ваза'}}, *extra, *arts]}


def names(v):
    return [d['sku']['name'] for d in v['decor'] if WA.is_art(d, R)]


def test_pair_stays_when_support_unchanged():
    v = var(240, [art('A1'), art('A2', role='картина 2')])
    assert WA.refit(v, 270, R) == [] and names(v) == ['A1', 'A2']


def test_z47_068_pair_too_wide_for_new_sofa_keeps_first_only():
    v = var(175, [art('A1'), art('A2', role='картина 2')], sofa_h=76)
    assert WA.refit(v, 270, R) == ['A2'] and names(v) == ['A1']
    assert [d['role'] for d in v['decor']] == ['ваза', 'картина']                         # прочий декор не тронут


def test_even_single_too_wide_goes_away():
    v = var(90, [art("A1"), art("A2", role="картина 2")])
    assert WA.refit(v, 270, R) == ['A1', 'A2'] and names(v) == []


def test_narrow_single_stays_scene_hangs_it_without_lower_bound():
    v = var(300, [art('A1', w=80)])
    assert WA.refit(v, 270, R) == [] and names(v) == ['A1']                               # 80/300 = 27 % < 45 %: сцена нижнюю границу не проверяет


def test_pick_keeps_lower_bound_as_preference_over_fits():
    sup = {'role': 'диван', 'w': 300, 'd': 90, 'h': 90}
    c = {'sid': 'a', 'name': 'Картина a', 'w': 80.0, 'h': 70.0}
    assert WA.fits([c], sup, 270, R) and WA.pick([c], sup, 270, R) == []                 # повесит, но подбор такую не берёт
    wide = {**c, 'sid': 'b', 'w': 150.0}
    assert WA.pick([c, wide], sup, 270, R) == [wide]


def test_tall_support_leaves_no_room_under_ceiling():
    v = var(240, [art('A1', h=120)], sofa_h=140)
    assert WA.refit(v, 270, R) == ['A1']                                                  # 270 − 20 − (140 + 22) = 88 < 120


def test_no_support_drops_all():
    v = {'id': 'x', 'items': [{'role': 'столик', 'w': 100, 'd': 60, 'h': 47}], 'decor': [art('A1')]}
    assert WA.refit(v, 270, R) == ['A1'] and v['decor'] == []


def test_no_art_or_switched_off_is_noop():
    v = var(240, [])
    assert WA.refit(v, 270, R) == []
    v = var(120, [art('A1')])
    assert WA.refit(v, 270, {**R, 'enabled': False}) == [] and names(v) == ['A1']


@pytest.mark.parametrize('sofa_w', [150, 175, 200, 240, 280])
def test_result_always_satisfies_pick_condition(sofa_w):
    v = var(sofa_w, [art('A1'), art('A2', role='картина 2')])
    WA.refit(v, 270, R)
    sup = WA.support(v['items'], R)
    rows = [d['sku'] for d in v['decor'] if WA.is_art(d, R)]
    assert not rows or WA.fits(rows, sup, 270, R)
