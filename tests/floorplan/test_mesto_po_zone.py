"""Спасение по зоне «по граням» (T-20261204-52, try-mesto-plana-01 Ш0, совет 216): под выключателем `zone_rescue_po_granyam`, в репозитории ВКЛ с 05.12 (пачка «место», T-20261204-68; откат — false). ВЫКЛ — статус и замер
побайтно прежние; ВКЛ — в спасении по зоне доля «на линии» берётся по граням (тот же счёт, что mesto_plana.dolya_po_granyam), пороги не меняются. Синтетика, копии модулей снимка."""
import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
SNAP = ROOT / 'tools' / 'floorplan' / 'etazhi' / 'steny' / 'work'
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(SNAP))
import mesto_plana as MP  # noqa: E402
import overlay_status as OV  # noqa: E402
import tolshchina as TL  # noqa: E402

CFG = json.loads((SNAP / 'overlay_status_config.json').read_text(encoding='utf-8'))
VKL = dict(CFG, zone_rescue_po_granyam=True)
VYKL = dict(CFG, zone_rescue_po_granyam=False)


def _m(on, pg, pok=0.30, zona=0.50):
    return {'plan': 'net.json', 'sheet': 'net.png', 'rc': 0, 'на_линии': on, 'покрыто': pok, 'покрыто_в_зоне': zona, 'доля_точек_3px': 0.8, 'лишнее_м': 0.0, 'пропущено_м': 0.0,
            **({} if pg is None else {'на_линии_по_граням': pg})}


def _bajty(c):
    return json.dumps(c, ensure_ascii=False, sort_keys=False, default=str).encode()


def test_vyklyuchatel_v_repozitorii_vkl():
    assert CFG['zone_rescue_po_granyam'] is True and CFG['zone_rescue'] is True and 'ВКЛ с 05.12' in CFG['_why_po_granyam']


@pytest.mark.parametrize('on,pok,zona', [(0.55, 0.30, 0.50), (0.72, 0.30, 0.50), (0.55, 0.40, 0.50), (0.30, 0.10, 0.20)])
def test_vykl_pobajtno(on, pok, zona):
    bylo = {k: v for k, v in CFG.items() if k not in ('zone_rescue_po_granyam', '_why_po_granyam')}      # настройки до правки
    assert _bajty(OV.column(_m(on, 0.95, pok, zona), VYKL)) == _bajty(OV.column(_m(on, None, pok, zona), bylo))


@pytest.mark.parametrize('on,pg,pok,zona,zhdu', [
    (0.55, 0.80, 0.30, 0.50, 'легло'),        # по граням ≥ 0,7 и зона ≥ 0,45 — спасён
    (0.55, 0.69, 0.30, 0.50, 'частично'),     # порог 0,7 тот же
    (0.55, 0.80, 0.30, 0.44, 'частично'),     # порог зоны 0,45 тот же
    (0.30, 0.80, 0.10, 0.50, 'легло'),        # «не легло» тоже спасается
    (0.55, None, 0.30, 0.50, 'частично'),     # нет числа по граням — как раньше
])
def test_vkl_po_granyam(on, pg, pok, zona, zhdu):
    c = OV.column(_m(on, pg, pok, zona), VKL)
    assert c['overlay_status'] == zhdu
    assert c['на_линии'] == on                                   # число сайта в выходе не подменяется
    assert c.get('на_линии_по_граням') == pg
    assert c['легло_по_зоне'] is (zhdu == 'легло')


def test_vkl_obychnoe_leglo_ne_po_granyam():
    """без зоны «легло» решает число сайта: «по граням» работает только в спасении по зоне."""
    assert OV.column(_m(0.45, 0.95, pok=0.50, zona=0.44), VKL)['overlay_status'] == 'частично'


@pytest.mark.parametrize('rows,zhdu', [
    ([{'длина_px': '100', 'доля_на_чернилах': '0.0', 'между_гранями': 'да'}, {'длина_px': '100', 'доля_на_чернилах': '0.5', 'между_гранями': ''},
      {'длина_px': '', 'доля_на_чернилах': '', 'между_гранями': ''}], 0.75),
    ([], None),
    ([{'длина_px': '100', 'доля_на_чернилах': '', 'между_гранями': ''}], None),      # битая строка — нет числа, замер не падает
])
def test_schet_po_granyam(rows, zhdu):
    assert OV.po_granyam(rows) == zhdu


def _polye_steny(tmp_path):
    """две полые стены-коробки: линии граней на ±15 см от оси плана — число сайта низкое, по граням высокое."""
    fit = {'found': 'fit', 'scale_px_per_unit_cm': 0.55, 'shift_px': [70.0, 80.0], 'rot_deg': 0.0, 'rot_center_cm': None, 'flipy': False,
           'sheet_px': [640, 560], 'residual_median_px': 1.0, 'residual_mean_px_capped': 1.0, 'inliers_share_le_3px': 0.9}
    walls = [('w1', (0, 0), (800, 0)), ('w2', (800, 0), (800, 600)), ('w3', (800, 600), (0, 600)), ('w4', (0, 600), (0, 0))]
    plan = {'units': 'cm', 'levels': [{'walls': [{'id': i, 'from': list(a), 'to': list(b), 'kind': 'exterior', 'thickness': 30.0} for i, a, b in walls], 'openings': [],
                                       'rooms': [{'id': 'r1', 'polygon': [[0, 0], [800, 0], [800, 600], [0, 600]]}]}]}
    rng = np.random.default_rng(1)
    g = rng.integers(225, 245, (560, 640), dtype=np.uint8)
    topx, _s = TL.to_px_fn(fit)
    liniya = np.zeros_like(g)
    for d in (-15, 15):
        (x0, y0), (x1, y1) = np.rint(topx(np.array([[-d, -d], [800 + d, 600 + d]], float))).astype(int)
        cv2.rectangle(liniya, (int(x0), int(y0)), (int(x1), int(y1)), 1, 2)
    g[liniya == 1] = rng.integers(20, 60, int(liniya.sum()), dtype=np.uint8)
    cv2.imwrite(str(tmp_path / 'list.png'), g)
    (tmp_path / 'plan.json').write_text(json.dumps(plan), encoding='utf-8')
    return plan, fit


def _zamer(tmp_path, fit, cfg, imya):
    out = tmp_path / imya
    OV._run_fit, staroe = (lambda p, s, o: _privyazka(p, s, o, fit)), OV._run_fit
    try:
        return OV._measure_once(str(tmp_path / 'plan.json'), str(tmp_path / 'list.png'), str(out), cfg), out
    finally:
        OV._run_fit = staroe


def _privyazka(plan_path, sheet_path, out_dir, fit):
    import os
    import subprocess

    import overlay_po_poisku as OP
    os.makedirs(out_dir, exist_ok=True)
    env = dict(os.environ, CORRECT_V2='1', SOFT_INK='1', OMP_NUM_THREADS='1')
    r = subprocess.run([sys.executable, '-I', str(SNAP / 'vetka_fit.py'), '--plan', plan_path, '--sheet', sheet_path, '--out', out_dir] + OP.frame_args(fit),
                       env=env, capture_output=True, text=True, timeout=900)   # срок теста: prepush гонит шаги разом, машина под нагрузкой (load 50+) — проверка прежняя
    return r.returncode, r.stderr[-300:]


def test_zamer_vkl_i_vykl_na_polyh_stenah(tmp_path):
    _plan, fit = _polye_steny(tmp_path)
    vykl, _o = _zamer(tmp_path, fit, VYKL, 'vykl')
    vkl, out = _zamer(tmp_path, fit, VKL, 'vkl')
    assert 'не_проверено' not in vkl, vkl
    assert 'на_линии_по_граням' not in vykl
    assert {k: v for k, v in vkl.items() if k != 'на_линии_по_граням'} == vykl                      # ВКЛ добавляет только число по граням
    assert vkl['на_линии_по_граням'] == pytest.approx(MP.dolya_po_granyam(out / 'walls.csv'), abs=5e-4)
    rows = list(csv.DictReader((out / 'walls.csv').open(encoding='utf-8')))
    assert any(r['между_гранями'] for r in rows) and vkl['на_линии'] < 0.4 < 0.9 < vkl['на_линии_по_граням'], (vkl, rows)
    assert OV.column(vykl, VYKL)['overlay_status'] != 'легло'
    c = OV.column(vkl, dict(VKL, covered_min=0.99))                                                  # покрыто «без зоны» недостаточно (мебель) — решает спасение
    assert vkl['покрыто_в_зоне'] >= CFG['covered_zone_min'] and c['overlay_status'] == 'легло' and c['легло_по_зоне'] is True, c
