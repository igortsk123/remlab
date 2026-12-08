"""Углы стен в `result.json` без выемок и зубцов (T-20261207-30б, владелец TG 4405): переходник Этажей заливает внешний угол стыка той же функцией,
что и тело стен тура; куски над и под проёмами — из полос, как раньше (по ним тур узнаёт проём)."""
import json
import math
import sys
from pathlib import Path

from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'scout'))
import plan_to_result as PTR  # noqa: E402
import trial_walls as TW  # noqa: E402

T = 20.0                                              # толщина обеих стен, см
KOS = (300 + 300 * math.sqrt(0.5), 300 * math.sqrt(0.5))    # излом 135°: вторая стена уходит под 45°
OSTRIE = (300 + T / 2 * math.tan(math.radians(22.5)), -T / 2)    # где сходятся внешние грани


def _wall(wid, a, b):
    return {'id': wid, 'from': [a[0] / 100, a[1] / 100], 'to': [b[0] / 100, b[1] / 100], 'thickness': T / 100, 'kind': 'exterior'}


def _panel(end, openings=()):
    lv = {'walls': [_wall('a', (0, 0), (300, 0)), _wall('b', (300, 0), end)], 'openings': list(openings), 'rooms': []}
    return PTR.convert_level(lv, 100.0, 0, [])


def _band(panel, i):
    return unary_union([Polygon(p['outer'], p['holes']) for p in panel['walls'][i]['polys']])


def test_izlom_135_grani_shodyatsya_v_odnoj_tochke():
    g = _band(_panel(KOS), 0)
    assert g.geom_type == 'Polygon'
    assert g.covers(Point(OSTRIE[0] - 0.2, OSTRIE[1] + 0.1))              # выемки нет
    assert g.exterior.distance(Point(OSTRIE)) < 0.15                      # вершина контура — ровно в пересечении граней
    assert g.bounds[1] >= -T / 2 - 0.05                                   # и ничего не торчит наружу


def test_pryamoj_ugol_zapolnen():
    g = _band(_panel((300, 200)), 0)
    assert g.covers(Point(300 + T / 2 - 0.2, -T / 2 + 0.2))
    assert g.bounds[2] <= 300 + T / 2 + 0.05 and g.bounds[1] >= -T / 2 - 0.05


def test_kuski_nad_proyomom_bez_zalivki_ugla():
    """Проём накрыл угол: в сплошной стене он вырезан, а перемычка — только из полос стен (заливка в неё не попадает)."""
    p = _panel(KOS, [{'wall': 'a', 'type': 'door', 'offset': 2.6, 'width': 0.6}])
    tochka = Point(OSTRIE[0] - 0.4, OSTRIE[1] + 0.2)
    assert not _band(p, 0).covers(tochka)
    assert not _band(p, 1).covers(tochka)


def test_odna_funkciya_i_odni_porogi_s_turom():
    wcfg = json.loads((ROOT / 'tools' / 'scout' / 'rules' / 'trial-room.json').read_text(encoding='utf-8'))['telo_sten']
    assert (PTR.UGOL_JOIN_CM, PTR.UGOL_MITRE) == (float(wcfg['join_tol_cm']), float(wcfg['mitre_limit']))
    axes = _panel(KOS)['wallAxes']
    tur = unary_union(TW._corner_fills(axes, [(T, 'agent')] * len(axes), wcfg))
    perehodnik = unary_union(PTR.corner_fills([(w['a'], w['b']) for w in axes], [T] * len(axes)))
    assert tur.area > 1 and tur.symmetric_difference(perehodnik).area < 1e-6
