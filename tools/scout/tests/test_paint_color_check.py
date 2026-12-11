"""Автопроверка цвета готовых 3D-моделей (T-20261211-cvet-check, tools/scout/paint_color_check.py): синтетика без файлов конвейера.
Что держим:
- цвет: белый/чёрный/серый в L*a*b*, вес светлоты у ΔE;
- проверка 2 (чужой цвет): цвета модели есть на фото — ~0; крупный цвет, которого на фото нет, — выше порога; запас на задний бок (в 1,5 раза больше площади — норма);
  чистая белая текстура при светлой фото — не брак; пустое фото — «не измерено», не «проходит»;
- фото: светлый предмет на светлом фоне (контур, середина «как фон») заливается, а не пропадает;
- вердикт: две части одного цвета на фото, разные в модели — брак (проверка 1); цвет части далёк от фото — брак (проверка 3); нет данных — «не измерено»;
- в коде и правилах нет ID товаров (длинных чисел), пороги — только в `rules/paint-color-check.json`.
    python3 tools/scout/tests/test_paint_color_check.py"""
import os
import re
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import paint_color_check as C  # noqa: E402

RULES = C.load_rules()
RNG = np.random.default_rng(7)


def lab_cloud(center, n, spread=1.5):
    return np.asarray(center, dtype=np.float64) + RNG.normal(0, spread, size=(n, 3))


def test_lab_basics():
    lab = C.srgb_to_lab(np.array([[255, 255, 255], [0, 0, 0], [119, 119, 119]], dtype=np.uint8))
    assert abs(lab[0, 0] - 100) < 0.1 and abs(lab[0, 1]) < 0.1 and abs(lab[0, 2]) < 0.1, lab
    assert abs(lab[1, 0]) < 0.1, lab
    assert abs(lab[2, 0] - 50) < 1.0 and abs(lab[2, 1]) < 0.5, lab
    a, b = np.array([50.0, 0, 0]), np.array([60.0, 3.0, 4.0])
    assert abs(float(C.delta_e(a, b, 1.0)) - np.sqrt(100 + 9 + 16)) < 1e-9
    assert abs(float(C.delta_e(a, b, 0.5)) - np.sqrt(25 + 9 + 16)) < 1e-9          # вес светлоты


def test_excess_same_colors_is_zero():
    px = np.vstack([lab_cloud([60, 10, 55], 4000), lab_cloud([50, 8, 25], 800)])
    lab = np.vstack([lab_cloud([60, 10, 55], 800), lab_cloud([50, 8, 25], 150)])
    ex, alien = C.color_excess(lab, np.ones(len(lab)), px, RULES)
    assert ex.sum() < 0.01 and not alien.any(), (ex.sum(), alien.sum())


def test_excess_alien_color_flagged():
    px = lab_cloud([60, 10, 55], 5000)                                            # на фото только жёлтое
    lab = np.vstack([lab_cloud([60, 10, 55], 700), lab_cloud([75, 8, 8], 300)])   # в модели 30 % розового бока, которого на фото нет
    ex, alien = C.color_excess(lab, np.ones(len(lab)), px, RULES)
    assert ex.sum() >= RULES['color_excess']['min_area_frac'] * 3, ex.sum()
    assert alien[700:].mean() > 0.9 and alien[:700].mean() < 0.05


def test_excess_scatter_of_small_colors_is_not_a_patch():
    """Занятая фотография (книги, вазы, узор): десятки мелких цветов модели без пары на фото — россыпь, не пятно; одно крупное пятно того же суммарного объёма — брак."""
    px = lab_cloud([72, 1, 5], 5000, 1.0)                                                  # на фото только бежевая полка
    base = lab_cloud([72, 1, 5], 700, 1.0)
    cols = [[L, a, b] for L in (20, 35, 50) for a in (-24, -8, 8, 24) for b in (-24, -8, 8, 24)]    # 48 разных цветов, по ~0,6 % площади
    scatter = np.vstack([lab_cloud(c, 6, 0.3) for c in cols])
    lab = np.vstack([base, scatter])
    ex, _ = C.color_excess(lab, np.ones(len(lab)), px, RULES)
    assert ex.sum() < RULES['color_excess']['min_area_frac'], ex.sum()
    patch = np.vstack([base, lab_cloud([35, -8, 8], len(scatter), 0.5)])                    # те же 288 граней одним цветом
    ex2, _ = C.color_excess(patch, np.ones(len(patch)), px, RULES)
    assert ex2.sum() >= RULES['color_excess']['min_area_frac'], ex2.sum()


def test_excess_back_side_margin():
    px = np.vstack([lab_cloud([60, 10, 55], 3000), lab_cloud([45, 5, 12], 2000)])        # на фото 60 % / 40 %
    lab = np.vstack([lab_cloud([60, 10, 55], 500), lab_cloud([45, 5, 12], 500)])         # в модели 50 / 50: цвет сзади занимает больше — норма
    ex, _ = C.color_excess(lab, np.ones(len(lab)), px, RULES)
    assert ex.sum() < RULES['color_excess']['min_area_frac'], ex.sum()


def test_excess_white_model_on_light_photo_is_ok():
    px = np.vstack([lab_cloud([82, 0, 1], 4000, 1.0), lab_cloud([60, 0, 1], 500)])         # белое в тени на фото (L≈82)
    lab = lab_cloud([99.6, 0, 0], 800, 0.05)                                               # текстура модели — чистая белая
    ex, _ = C.color_excess(lab, np.ones(len(lab)), px, RULES)
    assert ex.sum() < RULES['color_excess']['min_area_frac'], ex.sum()
    px_dark = lab_cloud([30, 5, 10], 4000)                                                 # на тёмной фото белая текстура — чужой цвет
    ex2, _ = C.color_excess(lab, np.ones(len(lab)), px_dark, RULES)
    assert ex2.sum() > 0.9, ex2.sum()


def test_photo_light_item_filled():
    from PIL import Image
    im = np.full((200, 200, 3), (237, 241, 245), dtype=np.uint8)
    im[40:160, 40:160] = (252, 252, 252)                                                   # белый предмет, контур заметен, середина почти как фон
    im[48:152, 48:152] = (238, 242, 246)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'f.jpg')
        Image.fromarray(im).save(p, quality=100)
        rules = dict(RULES)
        rules['photo'] = dict(RULES['photo'], min_fg_px=100)
        px = C.photo_lab(p, rules)
        assert len(px) > 8000, len(px)                                                      # середина залита (≈ 100×100 − эрозия), а не только контур
        flat = dict(rules['photo'], close_px=0)
        px_flat = C.photo_lab(p, dict(rules, photo=flat))
        assert len(px_flat) < len(px) / 3, (len(px_flat), len(px))


def _part(share, model, photo=None, votes=999):
    d = {'доля_площади': share, 'модель_Lab': list(model), 'граней': 100}
    if photo is not None:
        d.update({'фото_Lab': list(photo), 'ΔE_медианы': round(float(C.delta_e(np.array(model), np.array(photo), RULES['l_weight'])), 2), 'доля_далёких': 0.0})
    return d


def test_verdict_same_material_and_part_vs_photo():
    ok = {'части': {'A': _part(0.5, [70, 1, 6], [70.5, 1, 6])}, 'пары': [], 'чужой_цвет': {'доля_площади': 0.0, 'na': False}}
    assert C.verdict(ok, RULES)['итог'] == 'проходит'
    # проверка 1: на фото части одного цвета (ΔE 2.5), в модели — верх темнее на 7
    pair = {'части': ['Seat', 'Seat Support'], 'ΔE_фото': 2.5, 'ΔE_модель': 7.1}
    r = C.verdict(dict(ok, пары=[pair]), RULES)
    assert r['итог'] == 'брак' and r['причины'][0]['проверка'] == 'same_material', r
    # в модели те же различия, что на фото (разные материалы) — не брак
    assert C.verdict(dict(ok, пары=[{'части': ['a', 'b'], 'ΔE_фото': 14.0, 'ΔE_модель': 13.0}]), RULES)['итог'] == 'проходит'
    # проверка 3: часть в модели красная, на фото синяя
    far = {'части': {'A': dict(_part(0.5, [50, 60, 40], [50, -10, -50]), доля_далёких=0.9)}, 'пары': [], 'чужой_цвет': {'доля_площади': 0.0, 'na': False}}
    r = C.verdict(far, RULES)
    assert r['итог'] == 'брак' and r['причины'][0]['проверка'] == 'part_vs_photo', r
    # проверка 2 в вердикте
    alien = dict(ok, чужой_цвет={'доля_площади': 0.2, 'na': False, 'серый': True, 'по_частям': {'Mattress': 0.2}})
    r = C.verdict(alien, RULES)
    assert r['итог'] == 'брак' and r['причины'][0]['проверка'] == 'color_excess' and 'серое' in r['причины'][0]['причина'], r


def test_same_material_pair_from_real_numbers():
    """Цвета, снятые с модели пуфа до исправления (верх светлее низа при одном цвете на фото) и с хороших моделей: пары считаются тем же весом светлоты, что в measure."""
    lw = RULES['same_material']['l_weight']
    bad_model = (np.array([58.87, -1.47, 5.46]), np.array([65.49, 0.94, 6.8]))             # «низ» темнее «верха»
    photo = (np.array([68.0, 0.6, 7.1]), np.array([70.5, 0.6, 6.7]))
    pr = {'части': ['Seat Support', 'Seat'], 'ΔE_фото': float(C.delta_e(photo[0], photo[1], lw)), 'ΔE_модель': float(C.delta_e(bad_model[0], bad_model[1], lw))}
    base = {'части': {}, 'пары': [pr], 'чужой_цвет': {'доля_площади': 0.0, 'na': False}}
    assert C.verdict(base, RULES)['итог'] == 'брак', pr
    # хорошие модели: максимальные расхождения «модель − фото» среди пар одного цвета на фото (замер по папке конвейера) — не брак
    for dp, dm in ((2.2, 5.0), (1.5, 5.3), (3.9, 5.6), (2.8, 3.1), (0.8, 1.5)):
        ok = dict(base, пары=[{'части': ['a', 'b'], 'ΔE_фото': dp, 'ΔE_модель': dm}])
        assert C.verdict(ok, RULES)['итог'] == 'проходит', (dp, dm)


def test_verdict_nothing_measured_is_not_pass():
    nothing = {'части': {'A': _part(0.5, [70, 1, 6])}, 'пары': [], 'чужой_цвет': {'доля_площади': 0.0, 'na': True}}
    assert C.verdict(nothing, RULES)['итог'] == 'не измерено'


def test_rules_and_no_ids_in_code():
    for k in ('l_weight', 'part', 'photo', 'same_material', 'color_excess', 'part_vs_photo'):
        assert k in RULES, k
    for path in (C.__file__, C.RULES_PATH):
        txt = open(path, encoding='utf-8').read()
        assert not re.findall(r'\b\d{12,}\b', txt), 'в %s есть ID товара' % path


TESTS = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]

if __name__ == '__main__':
    bad = 0
    for t in TESTS:
        try:
            t()
            print('ok  ', t.__name__)
        except AssertionError as e:
            bad += 1
            print('FAIL', t.__name__, e)
    print('%d passed, %d failed' % (len(TESTS) - bad, bad))
    sys.exit(1 if bad else 0)
