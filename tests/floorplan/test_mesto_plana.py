"""Мерка допуска места (tools/floorplan/etazhi/mesto_plana.py; T-20261204-19, план try-mesto-plana-01 Ш0): стена между гранями засчитана, «измерить нельзя» не равно «легло»,
остаток после преобразования считается заново. Сквозной замер — на копиях модулей снимка из etazhi/steny/work и синтетическом листе (без внешних данных)."""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import mesto_plana as MP  # noqa: E402
import tolshchina as TL  # noqa: E402

SNAP = ROOT / 'tools' / 'floorplan' / 'etazhi' / 'steny' / 'work'
CFG = json.loads((SNAP / 'overlay_status_config.json').read_text(encoding='utf-8'))
FIT = {'found': 'fit', 'scale_px_per_unit_cm': 0.55, 'shift_px': [70.0, 80.0], 'rot_deg': 0.0, 'rot_center_cm': None, 'flipy': False,
       'sheet_px': [640, 560], 'residual_median_px': 15.0, 'residual_mean_px_capped': 14.0, 'inliers_share_le_3px': 0.9}
WALLS = [('w1', (0, 0), (800, 0)), ('w2', (800, 0), (800, 600)), ('w3', (800, 600), (0, 600)), ('w4', (0, 600), (0, 0)),
         ('w5', (300, 0), (300, 600)), ('w6', (0, 250), (800, 250))]


def _plan(dx=0.0, dy=0.0):
    return {'units': 'cm', 'levels': [{'walls': [{'id': i, 'from': [a[0] + dx, a[1] + dy], 'to': [b[0] + dx, b[1] + dy], 'kind': 'exterior', 'thickness': 15.0} for i, a, b in WALLS],
                                       'openings': [], 'rooms': []}]}


def _list():
    rng = np.random.default_rng(1)                        # бумага и линии с шумом: на двух чистых тонах порог Оцу равен тону линии и маска пуста
    g = rng.integers(225, 245, (560, 640), dtype=np.uint8)
    liniya = np.zeros_like(g)
    topx, _s = TL.to_px_fn(FIT)
    for _i, a, b in WALLS:
        p, q = np.asarray(topx(np.array([a, b], float)))
        cv2.line(liniya, tuple(int(round(v)) for v in p), tuple(int(round(v)) for v in q), 1, 3)
    g[liniya == 1] = rng.integers(20, 60, int(liniya.sum()), dtype=np.uint8)
    return g


def test_stena_mezhdu_granyami_zaschitana(tmp_path):
    p = tmp_path / 'walls.csv'
    p.write_text('стена,длина_px,доля_на_чернилах,класс,между_гранями\nw1,100,0.0,выдуманная,да\nw2,100,0.5,неполная,\nw3,,,не проверено,\n', encoding='utf-8')
    assert MP.dolya_po_granyam(p) == pytest.approx(0.75)
    assert MP.dolya_po_granyam(tmp_path / 'net.csv') is None


@pytest.mark.parametrize('on,pok,zona,zhdu', [(0.5, 0.35, 0.0, True), (0.49, 0.9, 0.9, False), (0.7, 0.2, 0.45, True), (0.69, 0.2, 0.9, False), (0.9, 0.2, 0.44, False)])
def test_porog_kak_u_snimka(on, pok, zona, zhdu):
    assert MP.leglo(on, pok, zona, CFG) is zhdu


def test_ostatok_schitaetsya_na_tom_liste_gde_plan():
    fit = MP.fit_s_ostatkom(_plan(), _list(), FIT)
    assert fit['residual_median_px'] <= 1.5 and fit['residual_mean_px_capped'] < 3 and fit['inliers_share_le_3px'] == 0.9
    assert FIT['residual_median_px'] == 15.0                      # вход не тронут
    mimo = MP.fit_s_ostatkom(_plan(dx=70.0), _list(), FIT)        # сдвинутый план: часть стен мимо — средний остаток растёт
    assert mimo['residual_mean_px_capped'] > fit['residual_mean_px_capped'] + 3
    assert MP.fit_s_ostatkom(_plan(), np.full((560, 640), 255, np.uint8), FIT) is FIT


def test_izmerit_nelzya_ne_legko(tmp_path):
    r = MP.mesto_po_granyam(_plan(), tmp_path / 'net.png', {k: v for k, v in FIT.items() if k != 'scale_px_per_unit_cm'}, SNAP, tmp_path / 'a')
    assert r['est'] is None and 'масштаб' in r['prichina']
    r = MP.mesto_po_granyam(_plan(), tmp_path / 'net.png', FIT, SNAP, tmp_path / 'b')       # листа нет — сбой замера, не исключение
    assert r['est'] is None and r['prichina'].startswith('измерить нельзя')
    pustoj = tmp_path / 'pustoj.png'
    cv2.imwrite(str(pustoj), np.full((560, 640), 255, np.uint8))
    r = MP.mesto_po_granyam(_plan(), pustoj, FIT, SNAP, tmp_path / 'c')
    assert r['est'] is None and r['prichina'].startswith('измерить нельзя')


def test_skvoznoj_zamer_svoyo_mesto_i_chuzhoe(tmp_path):
    list_png = tmp_path / 'list.png'
    cv2.imwrite(str(list_png), _list())
    svoyo = MP.mesto_po_granyam(_plan(), list_png, FIT, SNAP, tmp_path / 'svoyo')
    assert svoyo['est'] is True and svoyo['prichina'] is None and svoyo['po_granyam'] > 0.9, svoyo
    chuzhoe = MP.mesto_po_granyam(_plan(dx=65.0, dy=55.0), list_png, FIT, SNAP, tmp_path / 'chuzhoe')      # по обеим осям: сдвиг вдоль одной оставляет половину стен на своих линиях
    assert chuzhoe['est'] is False and chuzhoe['prichina'].startswith('мимо'), chuzhoe
