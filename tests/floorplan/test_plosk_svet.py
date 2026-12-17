"""Шаг «свет + штрихи» перед увеличением (владелец TG 6958; правило v2 z47: TG 6833/6843/6845): на каждый лист /try и сотни, выключателя нет.
Пятна (как z47-005) — ослабляются, стены-заливки (как z47-004) — остаются тёмными, тонкие линии — не слабее, цветной / контрастный лист — исходный, сторож линий работает."""
import copy
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'))
import plosk_svet as PS  # noqa: E402
import uvelich as U  # noqa: E402

P = U.rules()['plosk_svet']


def paper(w, h, base=215, tilt=30):
    """Серая бумага с неровным светом (слева темнее на tilt)."""
    xx = np.linspace(-tilt, 0, w, dtype=np.float32)[None, :]
    return np.repeat((base + xx + np.zeros((h, 1), np.float32))[:, :, None], 3, axis=2)


def grid_lines(a, step=60, ink=70, t=2):
    h, w = a.shape[:2]
    for x in range(40, w - 40, step):
        cv2.line(a, (x, 40), (x, h - 40), (ink,) * 3, t)
    for y in range(40, h - 40, step):
        cv2.line(a, (40, y), (w - 40, y), (ink,) * 3, t)
    return a


def stains_sheet():
    """Лист-«005»: неровный свет, тонкая сетка линий и мягкие тёмные кляксы без прямых краёв."""
    a = grid_lines(paper(1200, 900))
    blobs = np.zeros(a.shape[:2], np.float32)
    for cx, cy, rr in ((300, 250, 46), (800, 600, 52), (950, 200, 40)):
        yy, xx = np.mgrid[0:a.shape[0], 0:a.shape[1]]
        blobs = np.maximum(blobs, np.exp(-((xx - cx) ** 2 + (yy - cy) ** 2) / (2.0 * (rr / 2.0) ** 2)))
    a = a - blobs[:, :, None] * 150
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)), blobs


def walls_sheet():
    """Лист-«004»: залитые несущие стены (толстые, прямые, резкие), тонкие линии и тот же неровный свет."""
    a = grid_lines(paper(1200, 900, base=205), step=90, ink=95)
    for (p, q) in (((100, 100), (1100, 100)), ((100, 780), (1100, 780)), ((100, 100), (100, 780)), ((1100, 100), (1100, 780))):
        cv2.line(a, p, q, (60, 60, 60), 26)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def test_stains_are_weakened_lines_stay():
    im, blobs = stains_sheet()
    out, info = PS.prigotovit(im, P)
    assert out is not None, info
    g0, g1 = np.array(im.convert('L')).astype(float), np.array(out.convert('L')).astype(float)
    core = blobs > 0.8
    assert core.sum() > 500 and g1[core].mean() > g0[core].mean() + 15          # пятно светлее, чем было
    line = np.zeros(g0.shape, bool)
    line[:, 40 - 1:40 + 2] = True                                                # линии сетки: вертикаль x=40 вне пятен
    line &= blobs < 0.01
    assert g1[line].mean() <= g0[line].mean() + 1                                # линия не слабее (после выравнивания даже темнее)
    assert info['dark_posle'] <= info['dark_do'] + 1e-9 and info['skelet_dolya'] >= P['keep_share']


def test_thick_walls_stay_dark_and_are_not_weakened():
    im = walls_sheet()
    out, info = PS.prigotovit(im, P)
    assert out is not None, info
    g1 = np.array(out.convert('L')).astype(float)
    assert g1[100 - 4:100 + 5, 300:900].mean() < 80                              # стена осталась тёмной (толщина 26)
    assert g1[780 - 4:780 + 5, 300:900].mean() < 80
    assert (g1[88:112, 300:900] < P['dark_t']).mean() > 0.9                      # тело стены не размыто в светлое
    assert info['kuski']['pyatno'] == 0, info                                    # стены пятнами не признаны (не ослаблены)


def _lev_with(draw):
    lev = np.ones((300, 400), np.float32)
    draw(lev)
    return cv2.GaussianBlur(lev, (0, 0), 1.0)


def test_classes_by_features_wall_vs_stain():
    """Признаки кусков: толстая прямая резкая полоса — стена; мягкая неровная клякса — пятно (на выровненном листе, радиус диска мал)."""
    def slab(lev):
        lev[100:130, 40:360] = 0.1
    wall = PS.priznaki_kuskov(_lev_with(slab), 6, P)
    assert len(wall) == 1 and PS.klass(wall[0], P) == 'stena', wall[0]

    def cloud(lev):
        yy, xx = np.mgrid[0:300, 0:400]
        rng = np.random.default_rng(3)
        ang = np.arctan2(yy - 150, xx - 200)
        rad = 62 + 5 * np.sin(3 * ang) + 3 * np.sin(5 * ang + 1.0)
        d = np.hypot(yy - 150, xx - 200)
        lev[:] = 1.0 - 0.9 * np.clip((rad - d) / 60.0, 0, 1)
    st = PS.priznaki_kuskov(_lev_with(cloud), 6, P)
    assert st and PS.klass(max(st, key=lambda p: p['area']), P) == 'pyatno', [(p['elong'], p['straight'], p['sharp']) for p in st]


def test_even_light_flattened():
    im, _ = stains_sheet()
    out, _info = PS.prigotovit(im, P)
    g =np.array(out.convert('L')).astype(float)
    g0 = np.array(im.convert('L')).astype(float)
    a, b = (300, 340), (900, 940)
    assert abs(g0[300:340, a[0]:a[1]].mean() - g0[300:340, b[0]:b[1]].mean()) > 12      # на исходнике перепад света есть
    assert abs(g[300:340, a[0]:a[1]].mean() - g[300:340, b[0]:b[1]].mean()) < 5         # после — выровнен


def test_colored_sheet_kept_original():
    a = paper(800, 600)
    a[100:500, 100:700] = (255, 150, 150)
    cv2.rectangle(a, (100, 100), (700, 500), (0, 0, 0), 4)
    out, info = PS.prigotovit(Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)), P)
    assert out is None and 'цветной' in info['ostavit']


def test_contrasty_sheet_kept_original():
    a = np.full((600, 800, 3), 255, np.uint8)
    for y in range(40, 560, 12):
        cv2.line(a, (40, y), (760, y), (0, 0, 0), 6)
    out, info = PS.prigotovit(Image.fromarray(a), P)
    assert out is None and 'контрастный' in info['ostavit']


def test_line_guard_returns_original():
    im, _ = stains_sheet()
    strict = {**P, 'keep_share': 1.01}                                           # сторож линий «не хватило» — исходник, причина названа
    out, info = PS.prigotovit(im, strict)
    assert out is None and info['ostavit'].startswith('линии не сохранены')


def test_dark_guard_returns_original():
    im, _ = stains_sheet()
    out, info = PS.prigotovit(im, {**P, 'dark_max': 0.0})
    assert out is None and 'тёмных пикселей' in info['ostavit']


def test_prepare_runs_step_before_upscale_and_skips_second_clahe():
    im, _ = stains_sheet()
    small = im.resize((600, 450), Image.LANCZOS)
    out, m = U.prepare(small, U.rules())
    assert 'ostavit' not in m['plosk_svet'] and m['kontrast'] is False           # обработан правилом — второго CLAHE нет
    assert m['k'] > 1.0 and m['razmer_posle'][0] == out.size[0]                  # а увеличение — после шага, по той же логике


def test_prepare_kept_original_gets_old_clahe_path():
    a = paper(800, 600)
    a[100:500, 100:700] = (255, 150, 150)
    cv2.rectangle(a, (100, 100), (700, 500), (60, 60, 60), 4)
    _out, m = U.prepare(Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)), U.rules())
    assert 'цветной' in m['plosk_svet']['ostavit'] and m['kontrast'] is True     # цветной — путь как раньше (CLAHE по L)


def test_input_not_mutated_and_rules_not_mutated():
    im, _ = stains_sheet()
    before, rules_before = np.array(im).copy(), copy.deepcopy(U.rules())
    U.prepare(im, rules_before)
    assert np.array_equal(np.array(im), before)
    assert rules_before == U.rules()


def test_thresholds_live_in_rules_file():
    """Все пороги шага — в `uvelich_rules.json` → plosk_svet, выключателя `on` нет."""
    assert 'on' not in P
    src = (Path(PS.__file__)).read_text(encoding='utf-8')
    for lit in ('0.03', '0.012', '1.7', '0.92', '0.35', '0.06', '0.25', '0.04'):
        assert lit not in src, lit
