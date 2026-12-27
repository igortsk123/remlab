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
sys.path.append(os.path.join(HERE, "..", "..", ".."))  # корень репо: тест идёт скриптом, а шаг цвета импортируется как tools.scout…
import remlab_tmp  # noqa: E402

remlab_tmp.use("test_paint_color_check")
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


def _meas(parts, pairs=(), ce=None, miss=None, cover=None, labels=True, excluded=None):
    """Числа товара для verdict(): по умолчанию всё измерено и чисто."""
    cov = cover if cover is not None else round(sum(p['доля_площади'] for p in parts.values() if 'фото_Lab' in p), 3)
    return {'части': parts, 'пары': list(pairs), 'чужой_цвет': ce or {'доля_площади': 0.0, 'na': False}, 'нет_в_модели': miss or {'доля_фото': 0.0, 'na': False},
            'покрытие': {'метки': labels, 'части': cov, 'исключено': excluded or {}, 'исключено_доля': round(sum((excluded or {}).values()), 3)}}


def test_verdict_same_material_and_part_vs_photo():
    ok = _meas({'A': _part(0.6, [70, 1, 6], [70.5, 1, 6])})
    assert C.verdict(ok, RULES)['итог'] == 'проходит'
    # проверка 1: на фото части одного цвета (ΔE 2.5), в модели — верх темнее на 7
    pair = {'части': ['Seat', 'Seat Support'], 'ΔE_фото': 2.5, 'ΔE_модель': 7.1}
    r = C.verdict(dict(ok, пары=[pair]), RULES)
    assert r['итог'] == 'брак' and r['причины'][0]['проверка'] == 'same_material', r
    # в модели те же различия, что на фото (разные материалы) — не брак
    assert C.verdict(dict(ok, пары=[{'части': ['a', 'b'], 'ΔE_фото': 14.0, 'ΔE_модель': 13.0}]), RULES)['итог'] == 'проходит'
    # проверка 3: часть в модели красная, на фото синяя
    far = _meas({'A': dict(_part(0.6, [50, 60, 40], [50, -10, -50]), доля_далёких=0.9)})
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
    base = _meas({'A': _part(0.6, [70, 1, 6], [70.5, 1, 6])}, pairs=[pr])
    assert C.verdict(base, RULES)['итог'] == 'брак', pr
    # хорошие модели: максимальные расхождения «модель − фото» среди пар одного цвета на фото (замер по папке конвейера) — не брак
    for dp, dm in ((2.2, 5.0), (1.5, 5.3), (3.9, 5.6), (2.8, 3.1), (0.8, 1.5)):
        ok = dict(base, пары=[{'части': ['a', 'b'], 'ΔE_фото': dp, 'ΔE_модель': dm}])
        assert C.verdict(ok, RULES)['итог'] == 'проходит', (dp, dm)


def test_verdict_nothing_measured_is_not_pass():
    nothing = _meas({'A': _part(0.5, [70, 1, 6])}, ce={'доля_площади': 0.0, 'na': True}, miss={'доля_фото': 0.0, 'na': True}, cover=0.0)
    assert C.verdict(nothing, RULES)['итог'] == 'не измерено'


def test_verdict_partial_is_never_a_silent_pass():
    """Приёмка 305: без меток / с малой долей измеренных частей / без выделенного предмета на фото / со стеклом — не «проходит», а «проверено частично» с причиной и долей."""
    good = {'A': _part(0.6, [70, 1, 6], [70.5, 1, 6])}
    assert C.verdict(_meas(good), RULES)['итог'] == 'проходит'
    r = C.verdict(_meas(good, labels=False, cover=0.0), RULES)
    assert r['итог'] == 'проверено частично' and 'метки' in r['причины'][0]['причина'], r
    r = C.verdict(_meas({'A': _part(0.3, [70, 1, 6], [70.5, 1, 6])}), RULES)                      # цвет на фото известен у 30 % площади (< порога покрытия)
    assert r['итог'] == 'проверено частично' and r['измерено']['части'] == 0.3, r
    r = C.verdict(_meas(good, ce={'доля_площади': 0.0, 'na': True}, miss={'доля_фото': 0.0, 'na': True}), RULES)      # белая мебель на белом фоне: проверок 2 не было
    assert r['итог'] == 'проверено частично' and 'не выделился' in r['причины'][0]['причина'], r
    r = C.verdict(_meas(good, excluded={'Glass Top': 0.2}), RULES)
    assert r['итог'] == 'проверено частично' and 'Glass Top' in r['причины'][0]['причина'], r
    line = C.summary_line('sku', C.verdict(_meas({'A': _part(0.3, [70, 1, 6], [70.5, 1, 6])}), RULES))
    assert 'проверено частично (части 30 %)' in line, line                                          # в таблице `all` доля видна
    bad = C.verdict(_meas(good, ce={'доля_площади': 0.2, 'na': False, 'серый': True}, labels=False, cover=0.0), RULES)
    assert bad['итог'] == 'брак', bad                                                              # брак приоритетнее «частично»


def test_verdict_color_missing_from_model():
    miss = _meas({'A': _part(0.6, [70, 1, 6], [70.5, 1, 6])}, miss={'доля_фото': 0.4, 'na': False, 'цвет_Lab': [70, 15, 40]})
    r = C.verdict(miss, RULES)
    assert r['итог'] == 'брак' and r['причины'][0]['проверка'] == 'color_missing', r


def test_white_model_forgiven_only_up_to_white_on_photo():
    """Приёмка 305 P1: белая непокрашенная модель при фото «пол-дерева, пол-белого» — брак; а белый шкаф в тени — норма; светло-серый диван (на фото нет белого) с белой моделью — брак."""
    white = lab_cloud([99.6, 0, 0], 1000, 0.05)
    area = np.ones(len(white))
    half = np.vstack([lab_cloud([75, 12, 30], 3000, 2.0), lab_cloud([93, 0, 1], 3000, 1.0)])               # на фото половина дерева, половина белого
    miss, col = C.photo_color_missing(white, area, half, RULES)                                              # обратная: дерева в модели нет
    assert miss >= RULES['color_excess']['min_area_frac_rev'] and col is not None and col[2] > 15, (miss, col)
    shaded = np.vstack([lab_cloud([88, 0, 1], 1500, 1.5), lab_cloud([70, 0, 1], 2500, 3.0), lab_cloud([52, 0, 1], 1500, 3.0)])    # белый шкаф: свет и тени одного белого
    ex2, _ = C.color_excess(white, area, shaded, RULES)
    assert ex2.sum() < RULES['color_excess']['min_area_frac'], ex2.sum()
    sofa = lab_cloud([77, 0, 1], 5000, 1.5)                                                                  # светло-серый диван: белого на фото нет
    ex3, _ = C.color_excess(white, area, sofa, RULES)
    assert ex3.sum() >= RULES['color_excess']['min_area_frac'], ex3.sum()
    miss2, _ = C.photo_color_missing(white, area, shaded, RULES)                                             # нейтральные тени от света — не «пропавший цвет»
    assert miss2 < RULES['color_excess']['min_area_frac_rev'], miss2


def test_dark_is_compared_softly():
    """Приёмка 305: чёрная модель чуть светлее/темнее чёрной на фото (блик) — не брак; чёрная против светлого фото — брак."""
    px = lab_cloud([12, 1, 1], 5000, 3.0)
    lab = lab_cloud([24, 1, 1], 800, 1.0)
    ex, _ = C.color_excess(lab, np.ones(len(lab)), px, RULES)
    assert ex.sum() < RULES['color_excess']['min_area_frac'], ex.sum()
    ex2, _ = C.color_excess(lab_cloud([12, 1, 1], 800, 1.0), np.ones(800), lab_cloud([75, 5, 10], 5000, 3.0), RULES)
    assert ex2.sum() > 0.9, ex2.sum()


def _final(boxes, tex):
    """Синтетический итог: список (центр, размер, uv) → {'verts','faces','uv','tex'} без файла."""
    import trimesh
    v, f, uv, off = [], [], [], 0
    for c, s, u in boxes:
        b = trimesh.creation.box(extents=[s, s, s])
        v.append(b.vertices + np.array(c))
        f.append(b.faces + off)
        uv.append(np.tile(np.array(u, dtype=np.float64), (len(b.vertices), 1)))
        off += len(b.vertices)
    return {'verts': np.concatenate(v), 'faces': np.concatenate(f), 'uv': np.concatenate(uv), 'tex': tex}


def _tex(colors):
    t = np.zeros((16, 16 * len(colors), 3), dtype=np.uint8)
    for i, c in enumerate(colors):
        t[:, 16 * i:16 * (i + 1)] = c
    return t


def test_measure_excludes_glass_and_mirror_parts():
    tex = _tex([(200, 120, 50), (90, 150, 200)])
    fin = _final([((0, 0, 0), 1.0, (0.25, 0.5)), ((3, 0, 0), 1.0, (0.75, 0.5))], tex)
    n = len(fin['faces']) // 2
    labels = np.array([0] * n + [1] * n)
    names = {'0': 'Frame', '1': 'Glass Top'}
    lab_frame = C.srgb_to_lab(np.array([[200, 120, 50]], dtype=np.uint8))[0]
    rec = {'Frame': {'фото_Lab': lab_frame.tolist(), 'голосов': 999}}
    px = lab_cloud(lab_frame, 5000, 1.0)
    m = C.measure(fin, labels, names, rec, px, RULES)
    assert 'Glass Top' in m['покрытие']['исключено'] and abs(m['покрытие']['исключено_доля'] - 0.5) < 0.01, m['покрытие']
    assert 'Glass Top' not in m['части'] and 'Frame' in m['части']
    assert m['чужой_цвет']['доля_площади'] < 0.01, m['чужой_цвет']                                          # синее стекло не считается «чужим цветом»
    assert C.verdict(m, RULES)['итог'] == 'проверено частично'


def test_glass_reflection_on_photo_does_not_make_a_reject():
    """Codex 59 P2: стекло исключено из модели, а его отражение (синее) осталось на фото — «цвет с фото, которого нет в модели» не должен давать брак; итог — «проверено частично»."""
    tex = _tex([(200, 120, 50), (90, 150, 200)])
    fin = _final([((0, 0, 0), 1.0, (0.25, 0.5)), ((3, 0, 0), 1.0, (0.75, 0.5))], tex)
    n = len(fin['faces']) // 2
    labels = np.array([0] * n + [1] * n)
    lab_frame = C.srgb_to_lab(np.array([[200, 120, 50]], dtype=np.uint8))[0]
    rec = {'Frame': {'фото_Lab': lab_frame.tolist(), 'голосов': 999}}
    blue = C.srgb_to_lab(np.array([[90, 150, 200]], dtype=np.uint8))[0]
    px = np.vstack([lab_cloud(lab_frame, 3000, 1.0), lab_cloud(blue, 3000, 1.0)])                          # на фото: половина рамы, половина отражения в стекле
    m = C.measure(fin, labels, {'0': 'Frame', '1': 'Glass Top'}, rec, px, RULES)
    assert m['нет_в_модели']['na'], m['нет_в_модели']
    r = C.verdict(m, RULES)
    assert r['итог'] == 'проверено частично' and 'отражение' in r['причины'][0]['причина'], r
    m2 = C.measure(fin, labels, {'0': 'Frame', '1': 'Door'}, rec, px, RULES)                                # то же без стекла (вторая часть — просто дверь) — цвет с фото, которого нет в модели, виден
    assert not m2['нет_в_модели']['na']


def test_load_final_multiplies_base_color_factor_in_linear_light():
    """Codex 60 P1: белая текстура × чёрный baseColorFactor — это чёрное, а не белое; серый множитель 0,5 (линейный) даёт sRGB ≈ 188; одна текстура с разным множителем у двух частей."""
    import trimesh
    from PIL import Image
    white = Image.fromarray(np.full((8, 8, 3), 255, dtype=np.uint8))
    boxes = []
    for i, fac in enumerate(([0, 0, 0, 255], [128, 128, 128, 255], [255, 255, 255, 255])):
        b = trimesh.creation.box(extents=[1, 1, 1])
        b.apply_translation([3 * i, 0, 0])
        b.visual = trimesh.visual.TextureVisuals(uv=np.tile([0.5, 0.5], (len(b.vertices), 1)),
                                                 material=trimesh.visual.material.PBRMaterial(name='m%d' % i, baseColorTexture=white, baseColorFactor=fac))
        boxes.append(b)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'f.glb')
        trimesh.Scene(boxes).export(p)
        fin = C.load_final(p, d)
        assert len(fin['texs']) == 3, 'одна текстура с разными множителями — три разных цвета'
        lab, area, cen = C.face_colors(fin)
        black, grey, whit = (lab[(cen[:, 0] >= 3 * i - 1.5) & (cen[:, 0] < 3 * i + 1.5), 0].mean() for i in range(3))
        assert black < 3.0, black                                  # белая × чёрный = чёрное
        assert abs(grey - C.srgb_to_lab(np.array([[188, 188, 188]], dtype=np.uint8))[0, 0]) < 2.0, grey
        assert whit > 98.0, whit
    # множитель 1,1,1 — текстура как есть, без копии и без округления
    t = np.full((2, 2, 3), 77, dtype=np.uint8)
    assert C._apply_factor(t, (1.0, 1.0, 1.0)) is t


def test_load_final_each_part_has_its_own_texture_and_transform():
    """Codex 59 P1: у каждой части свой материал — красный куб и синий куб читаются своими цветами, а не первой найденной текстурой; своё UV-преобразование у каждого материала."""
    import trimesh
    from PIL import Image
    red, blue = (220, 30, 30), (30, 30, 220)
    boxes = []
    for i, c in enumerate((red, blue)):
        b = trimesh.creation.box(extents=[1, 1, 1])
        b.apply_translation([3 * i, 0, 0])
        im = Image.fromarray(np.full((8, 8, 3), c, dtype=np.uint8))
        b.visual = trimesh.visual.TextureVisuals(uv=np.tile([0.5, 0.5], (len(b.vertices), 1)), material=trimesh.visual.material.PBRMaterial(name='m%d' % i, baseColorTexture=im))
        boxes.append(b)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'two.glb')
        trimesh.Scene(boxes).export(p)
        fin = C.load_final(p, d)
        lab, area, cen = C.face_colors(fin)
        want = C.srgb_to_lab(np.array([red, blue], dtype=np.uint8))
        left, right = cen[:, 0] < 1.5, cen[:, 0] >= 1.5
        assert left.any() and right.any()
        assert np.abs(lab[left] - want[0]).max() < 1.0 and np.abs(lab[right] - want[1]).max() < 1.0, (lab[left][:1], lab[right][:1], want)
    # материалы с разными преобразованиями, а имя материала части найти нельзя — честный отказ, не чужое преобразование
    tr = [('a', [1.0, 1.0], [0.0, 0.0]), ('b', [2.0, 2.0], [0.0, 0.0])]
    try:
        C._pick_transform(tr, 'нет такого')
        raise AssertionError('неоднозначное преобразование должно давать отказ')
    except RuntimeError:
        pass
    assert C._pick_transform(tr, 'b') == ([2.0, 2.0], [0.0, 0.0])


def test_all_does_not_take_a_stale_report_after_a_crash():
    """Codex 59 P1: процесс товара упал (код 1), в `--out` лежит старый «проходит» — в таблице «не измерено», общий код ≠ 0, старый отчёт не тронут."""
    import io
    import json
    import contextlib
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, 'glb'))
        open(os.path.join(d, 'glb', 'sku1.glb'), 'wb').close()
        out = os.path.join(d, 'out')
        os.makedirs(out)
        old = os.path.join(out, 'sku1.json')
        with open(old, 'w', encoding='utf-8') as f:
            json.dump({'sku': 'sku1', 'итог': 'проходит', 'причины': [], 'измерено': {'части': 1.0}}, f)

        class Dead:
            returncode = 1
        real = C.subprocess.run
        C.subprocess.run = lambda *a, **k: Dead()
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                rc = C.main(['all', d, '--out', out])
        finally:
            C.subprocess.run = real
        txt = buf.getvalue()
        assert rc != 0 and 'не измерено' in txt and 'проходит' not in txt, (rc, txt)
        assert json.load(open(old, encoding='utf-8'))['итог'] == 'проходит'                                    # старый отчёт на месте


def test_load_final_labels_and_check_sku_on_synthetic_glb():
    """Чтение настоящего GLB (UV, текстура, Lab), перенос меток по ближайшей грани и весь check_sku на папке в раскладке конвейера."""
    import json
    import trimesh
    from PIL import Image
    colors = [(200, 120, 50), (90, 150, 200)]
    tex = _tex(colors)
    fin = _final([((0, 0, 0), 1.0, (0.25, 0.5)), ((3, 0, 0), 1.0, (0.75, 0.5))], tex)
    mesh = trimesh.Trimesh(vertices=fin['verts'], faces=fin['faces'], process=False,
                           visual=trimesh.visual.TextureVisuals(uv=fin['uv'], material=trimesh.visual.material.PBRMaterial(baseColorTexture=Image.fromarray(tex))))
    with tempfile.TemporaryDirectory() as d:
        konv = os.path.join(d, 'konv')
        sku = 's1'
        for sub in ('glb', 'in', 'parts/' + sku, 'img', 'rec'):
            os.makedirs(os.path.join(konv, sub))
        mesh.export(os.path.join(konv, 'glb', sku + '.glb'))
        mesh.export(os.path.join(konv, 'in', sku + '.glb'))
        n = len(mesh.faces) // 2
        np.save(os.path.join(konv, 'parts', sku, 'faces.npy'), np.array([0] * n + [1] * n))
        with open(os.path.join(konv, 'parts', sku, 'names.json'), 'w', encoding='utf-8') as f:
            json.dump({'0': 'Top', '1': 'Base'}, f)
        # чтение GLB: цвет граней = цвет текстуры в их UV
        fin2 = C.load_final(os.path.join(konv, 'glb', sku + '.glb'), d)
        lab, area, cen = C.face_colors(fin2)
        want = C.srgb_to_lab(np.array(colors, dtype=np.uint8))
        assert np.abs(lab[:n] - want[0]).max() < 1.0 and np.abs(lab[n:] - want[1]).max() < 1.0, (lab[:2], want)
        assert area.min() > 0 and abs(area.sum() - 12.0) < 1e-6, area.sum()                                  # 2 куба 1×1×1 → 12 м²
        lb = C.label_faces(cen, [os.path.join(konv, 'in', sku + '.glb')], os.path.join(konv, 'parts', sku, 'faces.npy'))
        assert (lb[:n] == 0).all() and (lb[n:] == 1).all(), lb
        try:
            C.label_faces(cen, [os.path.join(konv, 'in', sku + '.glb')], os.path.join(d, 'nofile.npy'))
            raise AssertionError('метки без файла должны падать')
        except (OSError, ValueError):
            pass
        # фото: два цвета на фоне конвейера; rec — цвет частей на фото
        im = np.full((400, 400, 3), (237, 241, 245), dtype=np.uint8)
        im[100:300, 60:200] = colors[0]
        im[100:300, 200:340] = colors[1]
        Image.fromarray(im).save(os.path.join(konv, 'img', sku + '-f.jpg'), quality=100)
        rec = {'цвет': {'части': [{'часть': 'Top', 'фото_Lab': C.srgb_to_lab(np.array([colors[0]], dtype=np.uint8))[0].tolist(), 'голосов': 999},
                                  {'часть': 'Base', 'фото_Lab': C.srgb_to_lab(np.array([colors[1]], dtype=np.uint8))[0].tolist(), 'голосов': 999}]}}
        with open(os.path.join(konv, 'rec', sku + '.json'), 'w', encoding='utf-8') as f:
            json.dump(rec, f)
        r = C.check_sku(konv, sku, RULES)
        assert r['итог'] == 'проходит' and r['измерено']['части'] >= 0.99, r
        # перекрашено: модель поменяла цвета частей местами — брак (проверка 3), хотя метки легли
        tex2 = _tex(colors[::-1])
        mesh.visual = trimesh.visual.TextureVisuals(uv=fin['uv'], material=trimesh.visual.material.PBRMaterial(baseColorTexture=Image.fromarray(tex2)))
        mesh.export(os.path.join(konv, 'glb', sku + '.glb'))
        r2 = C.check_sku(konv, sku, RULES)
        assert r2['итог'] == 'брак' and any(x['проверка'] == 'part_vs_photo' for x in r2['причины']), r2
        # метки не легли на меш (число граней не совпало): проверки по частям не сделаны — «проверено частично», не «проходит»
        np.save(os.path.join(konv, 'parts', sku, 'faces.npy'), np.array([0] * (n - 1)))
        mesh.visual = trimesh.visual.TextureVisuals(uv=fin['uv'], material=trimesh.visual.material.PBRMaterial(baseColorTexture=Image.fromarray(tex)))
        mesh.export(os.path.join(konv, 'glb', sku + '.glb'))
        r3 = C.check_sku(konv, sku, RULES)
        assert r3['итог'] == 'проверено частично' and r3['измерено']['части'] == 0.0 and r3.get('пропущено'), r3
        # нет файла итога — «не измерено» с причиной, не падение
        os.remove(os.path.join(konv, 'glb', sku + '.glb'))
        assert C.check_sku(konv, sku, RULES)['итог'] == 'не измерено'


WOOD, BOTTOM, GREY = (120, 100, 80), (27, 28, 31), (150, 150, 150)


def _komod(niz_y=0.21, zad=WOOD, vyvernut=False, pered=WOOD, dno=BOTTOM, verh=WOOD):
    """Корпус 2,0×0,75×0,5 м на 4 ножках (высота низа niz_y): дерево, дно почти чёрное, задняя стенка — цвет zad; ножки чёрные. Размеры — как у комода с ложным браком."""
    import trimesh
    body = trimesh.creation.box(extents=[2.0, 0.75, 0.5])
    body.apply_translation([0, niz_y + 0.375, 0])
    meshes = [body]
    for x in (-0.95, 0.95):
        for z in (-0.2, 0.2):
            if niz_y > 0:
                leg = trimesh.creation.box(extents=[0.04, niz_y, 0.04])
                leg.apply_translation([x, niz_y / 2, z])
                meshes.append(leg)
    tri = np.concatenate([np.asarray(m.vertices)[np.asarray(m.faces)] for m in meshes])
    ny = np.concatenate([m.face_normals[:, 1] for m in meshes])
    nz = np.concatenate([m.face_normals[:, 2] for m in meshes])
    col = np.zeros(len(tri), dtype=int)                                     # 0 дерево, 1 дно, 2 зад, 3 ножки
    nb = len(body.faces)
    col[:nb][ny[:nb] < -0.9] = 1
    col[:nb][nz[:nb] < -0.9] = 2
    col[:nb][nz[:nb] > 0.9] = 4                                             # перёд
    col[:nb][ny[:nb] > 0.9] = 5                                             # верх
    col[nb:] = 3
    f = np.arange(len(tri) * 3).reshape(-1, 3)
    if vyvernut:
        f = f[:, ::-1]
    uv = np.repeat(np.stack([(col + 0.5) / 6, np.full(len(col), 0.5)], axis=1), 3, axis=0)
    return {'verts': tri.reshape(-1, 3), 'faces': f, 'uv': uv, 'tex': _tex([WOOD, dno, zad, (12, 12, 12), pered, verh])}


def _komod_meas(fin, rol='комод', rules=RULES, kamery=()):
    lab = lambda c: C.srgb_to_lab(np.array([c], dtype=np.uint8))[0]
    px = np.vstack([lab_cloud(lab(WOOD), 9700, 1.0), lab_cloud(lab((12, 12, 12)), 300, 0.5)])      # фото: дерево и чёрные ножки, дна не видно
    return C.measure(fin, np.zeros(len(fin['faces']), dtype=np.int64), {'0': 'всё'}, {}, px, rules, False, rol, kamery)


def _excess(m):
    return any(w['проверка'] == 'color_excess' for w in C.verdict(m, RULES)['причины'])


def test_dark_underside_of_raised_case_is_not_a_reject():
    m = _komod_meas(_komod())
    assert not _excess(m) and m['чужой_цвет']['доля_площади'] < 0.02 and m['чужой_цвет']['тёмное_невидимое_не_сверяли'] > 0.12, m['чужой_цвет']
    off = dict(RULES, color_excess={k: v for k, v in RULES['color_excess'].items() if k != 'nevidimoe'})    # без правила — тот самый ложный брак
    assert _komod_meas(_komod(), rules=off)['чужой_цвет']['доля_площади'] >= RULES['color_excess']['min_area_frac']


def test_underside_rule_keeps_real_defects():
    m = _komod_meas(_komod(zad=GREY))                                       # настоящий непокрас — серая задняя стенка
    r = C.verdict(m, RULES)
    assert _excess(m) and 'серое непокрашенное место' in r['причины'][0]['причина'], r
    assert _excess(_komod_meas(_komod(), rol='люстра'))                     # у висящего низ виден
    assert _excess(_komod_meas(_komod(), rol='тумба подвесная'))
    flat = _komod_meas(_komod(niz_y=0.0), rol='тумба')                      # дно у самой нижней точки — подвесной без слова в роли: сверяем
    assert _excess(flat) and 'тёмное_невидимое_не_сверяли' not in flat['чужой_цвет'], flat['чужой_цвет']
    assert _excess(_komod_meas(_komod(niz_y=1.5)))                          # выше уровня глаз — снизу видно
    assert 'чёрное место' in C.verdict(flat, RULES)['причины'][0]['причина']
    assert 'тёмное_невидимое_не_сверяли' not in _komod_meas(_komod(vyvernut=True))['чужой_цвет']                  # вывернутые нормали — ничего не прячем


def test_dark_on_sides_the_photo_does_not_show_is_not_a_reject():
    """Камера фото спереди-справа-сверху (yaw 20, el 15): чёрный тыл не виден — не брак; чёрный ПЕРЁД виден — брак; серый тыл (непокрас) — брак."""
    cam = [(20.0, 15.0, 0.0)]
    black = _komod(zad=BOTTOM)
    m = _komod_meas(black, kamery=cam)
    assert not _excess(m) and m['чужой_цвет']['тёмное_невидимое_не_сверяли'] > 0.3, m['чужой_цвет']
    assert _excess(_komod_meas(black))                                      # камера неизвестна — тыл сверяем
    assert _excess(_komod_meas(black, rol='люстра', kamery=cam))
    assert _excess(_komod_meas(_komod(pered=BOTTOM), kamery=cam))
    assert not _excess(_komod_meas(_komod(zad=GREY), kamery=cam))           # Z167-n5: серый тыл при известной камере фото не сверяем (фото его не показывает)
    assert _excess(_komod_meas(_komod(zad=GREY)))                           # камеры нет — тыл неизвестен: серый непокрас сверяем, как раньше
    assert _excess(_komod_meas(black, kamery=[(200.0, 15.0, 0.0)]))         # камера сзади — тот же тыл виден
    assert _excess(_komod_meas(black, kamery=cam + [(200.0, 15.0, 0.0)]))   # виден хоть на одном фото


RED = (190, 60, 70)


def test_z167n5_tyl_i_dno_lyubogo_cveta_ne_meryaem_kogda_kamera_izvestna():
    """Z167-n5: на 41 модели у 24 из 26 «не прошла» цвет спереди совпал, а брак давали тыл и низ — их фото не показывает. Камера известна: тыл/низ ЛЮБОГО цвета
    (серый, красный) не сверяем; перёд (виден камере) — сверяем; камеры нет — как раньше."""
    cam = [(20.0, 15.0, 0.0)]
    for zad in (GREY, RED):
        m = _komod_meas(_komod(zad=zad), kamery=cam)
        assert not _excess(m) and m['чужой_цвет']['доля_площади'] < 0.02 and m['чужой_цвет']['тёмное_невидимое_не_сверяли'] > 0.1, (zad, m['чужой_цвет'])
        assert _excess(_komod_meas(_komod(zad=zad))), zad                           # камеры нет — тыл сверяем
        assert not _excess(_komod_meas(_komod(zad=zad), kamery=[(20.0, 15.0, 0.0), (-25.0, 10.0, 0.0)]))   # два ракурса: тыл не виден ни на одном
    assert _excess(_komod_meas(_komod(pered=GREY), kamery=cam))                    # серый ПЕРЁД виден — сверяем
    assert _excess(_komod_meas(_komod(pered=RED), kamery=cam))
    assert _excess(_komod_meas(_komod(zad=GREY), kamery=cam, rol='люстра'))         # висящий: виден и снизу, и сзади — сверяем всё
    assert _excess(_komod_meas(_komod(zad=GREY), kamery=[(200.0, 15.0, 0.0)]))      # камера сзади — тыл виден


def test_z167n5_dno_lyubogo_cveta_bez_kamery_sveryaem_s_kameroj_net():
    """Дно (грань вниз, над опорой) — как тыл: камеры нет — красное и серое дно сверяем (брак), как на main; камера известна — дно не видно, не сверяем."""
    cam = [(20.0, 15.0, 0.0)]
    for dno in (RED, GREY):
        assert _excess(_komod_meas(_komod(dno=dno))), dno
        m = _komod_meas(_komod(dno=dno), kamery=cam)
        assert not _excess(m) and m['чужой_цвет']['тёмное_невидимое_не_сверяли'] > 0.1, (dno, m['чужой_цвет'])


def test_z167n5_kos_min_gran_edva_vidnaya_s_rebra_ne_meryaem():
    """Верх красный, камера почти вровень (el 3° → косинус верха 0,05 — между 0 и kos_min 0,1): грань видна лишь с ребра — не сверяем; камера повыше (el 15°) — верх виден, красное сверяем."""
    assert 0.0 < RULES['color_excess']['nevidimoe']['kos_min'] <= 0.15
    assert not _excess(_komod_meas(_komod(verh=RED), kamery=[(0.0, 3.0, 0.0)]))
    assert _excess(_komod_meas(_komod(verh=RED), kamery=[(0.0, 15.0, 0.0)]))


def test_z167n5_mutant_tyl_snova_schitaetsya():
    """Мутант: `tyl_ne_meryaem=False` (так зовёт правка краски) — серый и красный тыл при известной камере остаются «чужими»; по умолчанию (мерка) — не считаются."""
    cam = [(20.0, 15.0, 0.0)]
    for zad in (GREY, RED):
        fin = _komod(zad=zad)
        lab, area, _c = C.face_colors(fin)
        px = np.vstack([lab_cloud(C.srgb_to_lab(np.array([WOOD], dtype=np.uint8))[0], 9700, 1.0), lab_cloud(C.srgb_to_lab(np.array([(12, 12, 12)], dtype=np.uint8))[0], 300, 0.5)])
        excl = np.zeros(len(lab), dtype=bool)
        ex_m, alien_m, _sk, _sub = C.chuzhie_grani(fin, lab, area, px, RULES, excl, 'комод', cam)
        ex_r, alien_r, _sk, _sub = C.chuzhie_grani(fin, lab, area, px, RULES, excl, 'комод', cam, tyl_ne_meryaem=False)
        assert ex_m.sum() < 0.02 and ex_r.sum() >= RULES['color_excess']['min_area_frac'] and alien_r.any() and not alien_m.any(), (zad, ex_m.sum(), ex_r.sum())


def test_z167n5_vyklyuchatel_vse_cveta_vozvrashchaet_staroe():
    """`nevidimoe.vse_cveta = false` — как раньше (камера известна, прячется только почти чёрное): серый и красный тыл дают брак; включён — нет."""
    cam = [(20.0, 15.0, 0.0)]
    off = dict(RULES, color_excess=dict(RULES['color_excess'], nevidimoe=dict(RULES['color_excess']['nevidimoe'], vse_cveta=False)))
    assert RULES['color_excess']['nevidimoe']['vse_cveta'] is True
    for zad in (GREY, RED):
        assert _excess(_komod_meas(_komod(zad=zad), kamery=cam, rules=off)), zad
        assert not _excess(_komod_meas(_komod(zad=zad), kamery=cam)), zad


def test_no_part_labels_is_said_plainly():
    import trimesh
    from PIL import Image
    fin = _final([((0, 0, 0), 1.0, (0.25, 0.5))], _tex([WOOD, WOOD]))
    mesh = trimesh.Trimesh(vertices=fin['verts'], faces=fin['faces'], process=False,
                           visual=trimesh.visual.TextureVisuals(uv=fin['uv'], material=trimesh.visual.material.PBRMaterial(baseColorTexture=Image.fromarray(fin['tex']))))
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, 'glb'))
        mesh.export(os.path.join(d, 'glb', 's.glb'))
        r = C.check_sku(d, 's', RULES)
        os.makedirs(os.path.join(d, 'parts', 's'))
        os.symlink(os.path.join(d, 'net-takogo'), os.path.join(d, 'parts', 's', 'names.json'))     # метки давали (ссылка есть), файла по ней нет
        r2 = C.check_sku(d, 's', RULES)
    assert r['пропущено'] == ['проверки по частям (1, 3) пропущены: меток частей нет (шаг chasti их не дал)'], r
    assert 'FileNotFoundError' in r2['пропущено'][0] and 'меток частей нет' not in r2['пропущено'][0], r2


def test_role_reaches_check_from_colour_step():
    """Через настоящий GLB и вызов шага цвета: роль «комод» — дно не брак, «люстра» — брак."""
    import trimesh
    from PIL import Image
    from tools.scout.konveyer import shag_cvet as S
    fin = _komod()
    uv = fin['uv'].copy()
    mesh = trimesh.Trimesh(vertices=fin['verts'], faces=fin['faces'], process=False,
                           visual=trimesh.visual.TextureVisuals(uv=uv, material=trimesh.visual.material.PBRMaterial(baseColorTexture=Image.fromarray(fin['tex']))))
    with tempfile.TemporaryDirectory() as d:
        glb, foto = os.path.join(d, 'm.glb'), os.path.join(d, 'f.png')
        mesh.export(glb)
        im = np.zeros((400, 400, 4), dtype=np.uint8)
        im[80:300, 50:350] = WOOD + (255,)
        im[300:380, 60:90] = (12, 12, 12, 255)
        Image.fromarray(im).save(foto)
        colour = lambda rep: [w for w in rep.get('причины') or [] if w['проверка'] == 'color_excess']
        a, b = S._pcc_na_foto(glb, foto, None, rol='комод', kamery=[(0.0, 15.0, 0.0)]), S._pcc_na_foto(glb, foto, None, rol='люстра')
        assert a['итог'] != 'не измерено' and not colour(a) and colour(b), (a, b)


def test_rules_and_no_ids_in_code():
    for k in ('l_weight', 'dark', 'exclude_parts', 'cover', 'part', 'photo', 'same_material', 'color_excess', 'part_vs_photo'):
        assert k in RULES, k
    for path in (C.__file__, C.RULES_PATH):
        txt = open(path, encoding='utf-8').read()
        assert not re.findall(r'\b\d{12,}\b', txt), 'в %s есть ID товара' % path


def test_na_foto_stoleshnica_s_rebra():
    """Приёмка к2 13.12: столешница на фото видна почти с ребра (13 % предмета), а это 37 % поверхности модели. Сравниваем с тем, что видит камера, — не брак."""
    px = np.vstack([lab_cloud([55, -6, 14], 8700), lab_cloud([47, 13, 32], 1300)])            # олива и 13 % дерева
    lab = np.vstack([lab_cloud([55, -6, 14], 630), lab_cloud([47, 13, 32], 370)])
    area = np.ones(len(lab))
    ex0, _ = C.color_excess(lab, area, px, RULES)
    assert ex0.sum() >= RULES['color_excess']['min_area_frac'], ex0.sum()                      # без камеры сравнивать не с чем — как было
    vidimo = np.r_[np.ones(630), np.full(370, 0.18)]                                           # верх почти ребром: видно ~10 %
    ex, alien = C.color_excess(lab, area, px, RULES, vidimo)
    assert ex.sum() < RULES['color_excess']['min_area_frac'] and not alien[630:].any(), (ex.sum(), alien[630:].mean())


def test_na_foto_kant_v_teni():
    """Кант того же зелёного оттенка, на фото в тени и ворсе вдвое бледнее: цвет на фото есть — не брак. Другой оттенок (розовый) тем же объёмом — брак."""
    px = np.vstack([lab_cloud([62, 1, 2], 9700, 1.0), lab_cloud([32, -8, 6], 300, 1.0)])
    lab = np.vstack([lab_cloud([62, 1, 2], 930, 1.0), lab_cloud([36, -17, 13], 70, 1.0)])
    ex, alien = C.color_excess(lab, np.ones(len(lab)), px, RULES)
    assert ex.sum() < RULES['color_excess']['min_area_frac'] and not alien.any(), (ex.sum(), alien.sum())
    rozovyi = np.vstack([lab_cloud([62, 1, 2], 930, 1.0), lab_cloud([55, 30, 8], 70, 1.0)])
    ex2, _ = C.color_excess(rozovyi, np.ones(len(rozovyi)), px, RULES)
    assert ex2.sum() >= RULES['color_excess']['min_area_frac'], ex2.sum()


def test_na_foto_ne_proschaet():
    """Не прощаем: бледную модель вместо дерева (брак 416345 остаётся), целый зад цвета мелкой детали и серое непокрашенное место."""
    derevo = np.vstack([lab_cloud([62, 6, 19], 6000, 3.0), lab_cloud([87, 2, 13], 2200), lab_cloud([95, 0, 0], 1800, 0.5)])
    blednaya = np.vstack([lab_cloud([85, 1, 10], 930), lab_cloud([95, 0, 0], 70, 0.5)])
    ex, _ = C.color_excess(blednaya, np.ones(len(blednaya)), derevo, RULES, np.ones(len(blednaya)))
    assert ex.sum() >= RULES['color_excess']['min_area_frac'], ex.sum()
    px = np.vstack([lab_cloud([90, 0, 1], 9700, 1.0), lab_cloud([50, 12, 30], 300, 1.0)])       # белый шкаф на деревянных ножках (3 % фото)
    zad = np.vstack([lab_cloud([90, 0, 1], 750, 1.0), lab_cloud([50, 12, 30], 250, 1.0)])      # четверть поверхности — сзади деревом
    ex2, _ = C.color_excess(zad, np.ones(len(zad)), px, RULES, np.r_[np.ones(750), np.zeros(250)])
    assert ex2.sum() >= RULES['color_excess']['min_area_frac'] * 2, ex2.sum()
    px3 = np.vstack([lab_cloud([47, 13, 32], 9350), lab_cloud([55, 0, 0], 650, 1.0)])
    seroe = np.vstack([lab_cloud([47, 13, 32], 630), lab_cloud([55, 0, 0], 370, 1.0)])
    ex3, _ = C.color_excess(seroe, np.ones(len(seroe)), px3, RULES, np.r_[np.ones(630), np.full(370, 0.18)])
    assert ex3.sum() >= RULES['color_excess']['min_area_frac'] * 2, ex3.sum()


def test_na_foto_prosvety_ne_predmet():
    """Рамка-«стол»: белый просвет внутри — не предмет, когда есть прозрачность вырезки."""
    from PIL import Image
    with tempfile.TemporaryDirectory() as d:
        a = np.zeros((200, 200), dtype=np.uint8)
        a[40:160, 40:160] = 255
        a[60:140, 60:140] = 0                                                                  # просвет
        rgb = np.full((200, 200, 3), 255, dtype=np.uint8)
        rgb[a > 0] = (120, 90, 60)
        Image.fromarray(rgb).save(os.path.join(d, 'f.png'))
        Image.fromarray(a).save(os.path.join(d, 'a.png'))
        bez = C.photo_lab(os.path.join(d, 'f.png'), RULES)
        s = C.photo_lab(os.path.join(d, 'f.png'), RULES, os.path.join(d, 'a.png'))
        assert np.mean(bez[:, 0] > 98) > 0.3 and not np.any(s[:, 0] > 98), (np.mean(bez[:, 0] > 98), np.mean(s[:, 0] > 98))


def test_vidimaya_ploschad_kuba():
    """Куб, камера спереди (+z): видна только передняя грань; без камеры — None."""
    v = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], dtype=np.float64)
    q = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]    # нормали наружу
    f = np.array([t for a, b, c, d in q for t in ((a, b, c), (a, c, d))])
    final = {'verts': v, 'faces': f}
    vid = C.vidimaya_ploshchad(final, np.full(12, 0.5), [(0.0, 0.0, 0.0)])
    assert abs(vid.sum() - 1.0) < 1e-9, vid
    assert C.vidimaya_ploshchad(final, np.full(12, 0.5), ()) is None


def test_na_foto_tusklyj_ne_po_ottenku():
    """Приёмка 14.12: тусклая серо-бурая каша (насыщенность 11) «совпадала» оттенком с мелким декором фото и проходила. У почти серого оттенок случаен — брак."""
    px = np.vstack([lab_cloud([80, 1, 3], 9500, 1.0), lab_cloud([28, 3, 11], 500, 1.0)])
    lab = np.vstack([lab_cloud([80, 1, 3], 900, 1.0), lab_cloud([46, 3, 11], 100, 1.0)])
    ex, _ = C.color_excess(lab, np.ones(len(lab)), px, RULES)
    assert ex.sum() >= RULES['color_excess']['min_area_frac'], ex.sum()


def test_na_foto_stul_248982_seraja_spinka():
    """Барный стул 248982 (директор 14.12): на фото спинка сзади — рыжее дерево, в модели белёсо-серая в пятнах (насыщенность ~11). Сзади камере не видно,
    и правило «на фото есть» прощало. Данные — выборка 6000 пикселей фото и 6000 граней этой модели."""
    d = np.load(os.path.join(HERE, 'fixtures', 'paint-color-stul-248982.npz'))
    lab = d['lab'].astype(np.float64)
    ex, _ = C.color_excess(lab, np.ones(len(lab)), d['px'].astype(np.float64), RULES, d['vid'].astype(np.float64))
    assert ex.sum() >= RULES['color_excess']['min_area_frac'], ex.sum()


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
