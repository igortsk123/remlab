"""Деление tests/floorplan на шарды CI (T-20261217-ci-uskorenie): ни один файл тестов не теряется и не берётся дважды.
Деление — tools/ops/floorplan_shards.py (веса floorplan-shards.json), доля шарда в CI — переменная FLOORPLAN_SHARD (conftest.py)."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

OPS = Path(__file__).resolve().parents[2] / 'tools' / 'ops'
sys.path.insert(0, str(OPS))
import floorplan_shards as S  # noqa: E402


def test_kazhdyj_fajl_rovno_v_odnom_share():
    w = S.load()
    files = S.suite_files()
    assert len(files) > 100
    plan = S.assign(files, w['shards'], w)
    assert set(plan) == set(files)
    assert set(plan.values()) == set(range(1, w['shards'] + 1)), 'пустой шард'


def test_novyj_fajl_bez_vesa_popadaet_v_shard():
    w = S.load()
    files = S.suite_files() + ['tests/floorplan/test_novyj_bez_vesa.py']
    assert 'tests/floorplan/test_novyj_bez_vesa.py' not in w['files']
    assert S.assign(files, w['shards'], w)['tests/floorplan/test_novyj_bez_vesa.py'] in range(1, w['shards'] + 1)


def test_select_shardy_vmeste_dayut_ves_nabor_bez_povtorov():
    w = S.load()
    items = [SimpleNamespace(nodeid='%s::t%d' % (f, k)) for f in S.suite_files() for k in range(3)]
    items.append(SimpleNamespace(nodeid='tests/other/test_x.py::t'))      # не из tests/floorplan — не трогаем ни в одном шарде
    got = []
    for n in (1, 2, 3):
        keep, drop = S.select(items, '%d/3' % n, w)
        assert len(keep) + len(drop) == len(items)
        got += [it.nodeid for it in keep if it.nodeid.startswith('tests/floorplan/')]
        assert any(it.nodeid.startswith('tests/other/') for it in keep)
    assert sorted(got) == sorted(it.nodeid for it in items if it.nodeid.startswith('tests/floorplan/'))


def test_delenie_odinakovo_pri_kazhdom_vyzove():
    w = S.load()
    files = S.suite_files()
    assert S.assign(files, 3, w) == S.assign(list(reversed(files)), 3, w)


@pytest.mark.parametrize('bad', ['', '0/3', '4/3', '1', 'a/b', '1/3/5'])
def test_plohaya_peremennaya_otkaz(bad):
    with pytest.raises(ValueError):
        S.parse_spec(bad)
