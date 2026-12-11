"""Тёмное поле скана у края листа не схлопывает привязку (T-20261201-ink-kraj; находка a1-015850: левый край 30–33 px яркостью 41–63 при бумаге 165).

`vetka_fit.ink_mask` берёт порог Оцу по всему листу: тёмное поле у края сдвигает его вниз (109), бледные линии плана в маску не попадают,
маска = само поле, старт масштаба = поле / план — привязка садит план в точку с «долей точек» 1,0. Правка: поле закрашивается бумагой ДО Оцу
(`temnoe_pole`, числа — `steny/work/ink_kraj.json`).
  • плохой ловит: синтетический лист с бледными линиями и тёмным полем слева (и снизу) → в маске поля нет, линии есть; настоящая привязка
    (`vetka_fit.py`) — правильный масштаб и сдвиг; −контроль: тот же vetka_fit без ink_kraj.json (шаг выключен) схлопывает план;
  • хороший молчит: чистый лист, тонкая рамка чертежа (у края и с отступом), фон фото за полем (за тёмным не бумага), широкая тёмная заливка
    → лист не тронут, маска побайтно как без шага.
Модель, сеть, снимок воронки не нужны."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys

import cv2
import numpy as np
import pytest
from PIL import Image

WORK = os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'floorplan', 'etazhi', 'steny', 'work')
FIT = os.path.join(WORK, 'vetka_fit.py')
H, W = 800, 560
X0, Y0, S = 120, 150, 1.0              # угол квартиры на листе, px; масштаб px/см
PAPER, LINE = 200, 140                  # бледные линии: темнее бумаги (rel 178 < 190) и потолка 150, но светлее порога Оцу при тёмном поле


def _vf():
    sp = importlib.util.spec_from_file_location('vetka_fit_ink_kraj', FIT)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


VF = _vf()


def _list(pole=None, rama=None, fon=None, zalivka=None, paper=PAPER, line=LINE):
    """Лист: бумага с шумом, контур 3,6×5,0 м и перегородка бледными линиями 4 px. pole — {'L'|'B': ширина} тёмного поля скана (41→63 к листу);
    rama — (отступ, толщина) тёмной рамки чертежа; fon — ширина тёмного фона фото слева, за которым серое, а не бумага; zalivka — ширина тёмной заливки слева.
    paper/line 180/162 — как a1-015850 (линии светлее потолка чернил 150)."""
    rng = np.random.default_rng(7)
    g = np.full((H, W), float(paper))
    x1, y1 = X0 + int(360 * S), Y0 + int(500 * S)
    cv2.rectangle(g, (X0, Y0), (x1, y1), line, 4)
    cv2.line(g, (X0 + 180, Y0), (X0 + 180, y1), line, 4)
    g = g + rng.normal(0, 3.0, (H, W))              # шум скана — и по бумаге, и по линиям
    for side, w in (pole or {}).items():
        ramp = np.linspace(41, 63, w)
        if side == 'L':
            g[:, :w] = ramp[None, :] + rng.normal(0, 2.0, (H, w))
        else:
            g[H - w:, :] = ramp[::-1][:, None] + rng.normal(0, 2.0, (w, W))
    if rama:
        o, t = rama
        cv2.rectangle(g, (o, o), (W - 1 - o, H - 1 - o), 30, t)
    if fon:
        g[:, :fon] = 50
        g[:, fon:fon + 60] = 130                     # за тёмным — серый фон фото (не «тёмное» < 0,6 бумаги, но и не бумага)
    if zalivka:
        g[:, :zalivka] = 45
    return np.clip(g, 0, 255).astype(np.uint8)


def _plan(path):
    def w(i, a, b, kind):
        return {'id': 'w%d' % i, 'from': list(a), 'to': list(b), 'kind': kind, 'thickness': 0.12}
    p = [(0, 0), (3.6, 0), (3.6, 5.0), (0, 5.0)]
    walls = [w(i, p[i], p[(i + 1) % 4], 'exterior') for i in range(4)] + [w(5, (1.8, 0), (1.8, 5.0), 'partition')]
    json.dump({'schema': 'plan.v1', 'units': 'm', 'levels': [{'id': 'l1', 'walls': walls, 'rooms': []}]}, open(path, 'w'))


def _mask_bez_shaga(g):
    old = VF.INK_KRAJ
    VF.INK_KRAJ = {}
    try:
        return VF.ink_mask(g)
    finally:
        VF.INK_KRAJ = old


def _fit(vf_path, sheet, plan, out):
    os.makedirs(out, exist_ok=True)
    env = dict(os.environ, CORRECT_V2='1', SOFT_INK='1', OMP_NUM_THREADS='1')     # среда как overlay_status на /try
    for k in ('INK_PALE', 'INK_THICK', 'INK_LAYERS', 'KEEP_FRAME'):
        env.pop(k, None)
    r = subprocess.run([sys.executable, '-B', '-I', vf_path, '--plan', plan, '--sheet', sheet, '--out', out], env=env, capture_output=True, text=True, timeout=900)   # срок теста: prepush гонит шаги разом, машина под нагрузкой (load 50+) — проверка прежняя
    assert r.returncode == 0, r.stderr[-400:]
    return json.load(open(os.path.join(out, 'fit.json'), encoding='utf-8'))


def test_rules_file_present():
    c = json.load(open(os.path.join(WORK, 'ink_kraj.json'), encoding='utf-8'))
    for k in ('dolya_bumagi', 'min_pokrytie_storony', 'max_shirina', 'min_tolshchina', 'zapas', 'za_polem_bumaga', 'min_dolya_bumaga_za_polem'):
        assert isinstance(c[k], (int, float)), k
    assert VF.INK_KRAJ == c


def _linii_v_maske(m, paper, line):
    """Маска = линии плана: покрывает ≥ 95 % линий (рисунок того же листа без шума, темнее середины бумага–линия) и почти ничего вне них."""
    ref = np.full((H, W), float(paper))
    x1, y1 = X0 + int(360 * S), Y0 + int(500 * S)
    cv2.rectangle(ref, (X0, Y0), (x1, y1), line, 4)
    cv2.line(ref, (X0 + 180, Y0), (X0 + 180, y1), line, 4)
    lin = ref < (paper + line) / 2.0
    near = cv2.dilate(lin.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    return (m & lin).sum() >= 0.95 * lin.sum() and (m & ~near).sum() <= 0.02 * lin.sum()


@pytest.mark.parametrize('pole', [{'L': 34}, {'B': 40}, {'L': 34, 'B': 40}])
@pytest.mark.parametrize('paper,line', [(PAPER, LINE), (180, 162)], ids=['linii-140', 'blednye-162'])
def test_pole_ubrano_linii_v_maske(pole, paper, line):
    g = _list(pole=pole, paper=paper, line=line)
    _g2, polya = VF.temnoe_pole(g)
    assert set(polya) == set(pole)
    for side, w in pole.items():
        assert w <= polya[side] <= w + 0.02 * (W if side == 'L' else H) + 2
    m0, m = _mask_bez_shaga(g), VF.ink_mask(g)
    zone = np.zeros_like(m, bool)
    if 'L' in pole:
        zone[:, :pole['L']] = True
    if 'B' in pole:
        zone[H - pole['B']:, :] = True
    assert m0[zone].sum() > 5000 and m0[~zone].sum() < 200           # −контроль: без шага маска = поле, линий нет (как a1-015850)
    assert m[zone].sum() == 0                                         # поля в маске нет
    assert _linii_v_maske(m, paper, line)                             # линии плана есть, лишнего нет


@pytest.mark.parametrize('paper,line', [(PAPER, LINE), (180, 162)], ids=['linii-140', 'blednye-162'])
def test_fit_pravilnyj_masshtab(tmp_path, paper, line):
    sheet, plan = str(tmp_path / 'list.png'), str(tmp_path / 'plan.json')
    Image.fromarray(_list(pole={'L': 34}, paper=paper, line=line)).save(sheet)
    _plan(plan)
    f = _fit(FIT, sheet, plan, str(tmp_path / 'new'))
    assert f['found'] in ('fit', 'fit-v3'), f
    assert abs(f['scale_px_per_unit_cm'] / S - 1) <= 0.03, f
    assert abs(f['shift_px'][0] - X0) <= 4 and abs(f['shift_px'][1] - Y0) <= 4, f
    # −контроль: тот же vetka_fit без ink_kraj.json (шаг выключен) — привязка схлопнута: план в пару десятков px у поля
    d = tmp_path / 'bez'
    d.mkdir()
    shutil.copy(FIT, d / 'vetka_fit.py')
    f0 = _fit(str(d / 'vetka_fit.py'), sheet, plan, str(tmp_path / 'old'))
    assert not f0.get('scale_px_per_unit_cm') or f0['scale_px_per_unit_cm'] < 0.3 * S, f0


@pytest.mark.parametrize('kw', [{}, {'rama': (0, 3)}, {'rama': (8, 3)}, {'rama': (0, 6)}, {'fon': 40}, {'zalivka': 120}, {'paper': 180, 'line': 162}],
                         ids=['chistyj', 'rama-u-kraya', 'rama-otstup', 'rama-6px', 'fon-foto', 'shirokaya-zalivka', 'blednyj-bez-polya'])
def test_horoshij_molchit(kw):
    g = _list(**kw)
    g2, polya = VF.temnoe_pole(g)
    assert polya == {} and g2 is g
    m0, m = _mask_bez_shaga(g), VF.ink_mask(g)
    assert m.dtype == m0.dtype and m.shape == m0.shape and m.tobytes() == m0.tobytes()


def test_bez_fajla_pravil_vyklyucheno():
    g = _list(pole={'L': 34})
    g2, polya = VF.temnoe_pole(g, {})
    assert polya == {} and g2 is g
