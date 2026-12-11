"""`tools/scout/salad/trellis/color_fidelity.py` — поправка цвета после краски (T-20261210-p-divan): тесты чистых функций (нужны numpy, scipy, PIL).
    python tools/scout/tests/test_color_fidelity.py"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'salad', 'trellis'))
import color_fidelity as CF  # noqa: E402

R = dict(CF.DEFAULTS)
RNG = np.random.default_rng(7)


def lab_img(l, a, b, n=64, noise=2.0):
    base = np.array([l, a, b], float)
    return base + RNG.normal(0, noise, (n, n, 3))


def rgb_of(lab):
    return np.round(CF.lab_to_rgb(lab)[0]).astype(np.uint8)


def test_lab_roundtrip():
    rgb = RNG.integers(0, 256, (200, 3)).astype(np.uint8)
    back = np.round(CF.lab_to_rgb(CF.rgb_to_lab(rgb))[0]).astype(np.uint8)
    assert np.abs(back.astype(int) - rgb.astype(int)).max() <= 1


def test_clusters_two_materials():
    pts = np.concatenate([lab_img(60, 10, 25).reshape(-1, 3), lab_img(25, 2, 3).reshape(-1, 3)])
    c = CF.cluster_atlas(pts, k_max=3, merge_de=8.0)
    assert len(c) == 2, c
    assert sorted(np.round(c[:, 0]))[0] < 30 < sorted(np.round(c[:, 0]))[1]


def test_clusters_one_material_merges():
    c = CF.cluster_atlas(lab_img(55, 5, 15, n=100, noise=1.5).reshape(-1, 3), k_max=3, merge_de=8.0)
    assert len(c) == 1


def _votes(model, photo, n=1000):
    m = np.tile(np.array(model, float), (n, 1)) + RNG.normal(0, 1, (n, 3))
    p = np.tile(np.array(photo, float), (n, 1)) + RNG.normal(0, 1, (n, 3))
    return CF.vote(m, p, np.array([model], float), R)


def test_shift_applied_with_limits():
    v = _votes([60, 5, 15], [75, 25, 25])[0]
    s, why = CF.plan_shift(v, R)
    assert abs(s[0] - 6.0) < 1.0 and abs(s[0]) <= 6.0 + 1e-9, (s, why)        # L не больше ±6
    c_model, c_new = np.hypot(5, 15), np.hypot(5 + s[1], 15 + s[2])
    assert R['gain_range'][0] * c_model - 0.6 <= c_new <= R['gain_range'][1] * c_model + 0.6, (c_new, c_model)   # насыщенность ×0,8…×1,5


def test_small_difference_untouched():
    v = _votes([60, 5, 15], [62, 7, 17])[0]
    s, why = CF.plan_shift(v, R)
    assert not np.any(s), (s, why)


def test_few_votes_skipped():
    v = _votes([60, 5, 15], [70, 25, 25], n=200)[0]
    s, why = CF.plan_shift(v, R)
    assert not np.any(s) and 'видимых' in why, why


def test_split_votes_skipped():
    n = 1000
    m = np.tile([60.0, 5.0, 15.0], (n, 1)) + RNG.normal(0, 1, (n, 3))
    p = m.copy()
    p[:550] += [0, 25, 5]          # 55/45: две разные моды на одном материале модели → фото неоднозначно
    v = CF.vote(m, p, np.array([[60.0, 5.0, 15.0]]), R)[0]
    assert v.skip and 'делятся' in v.skip, (v.split, v.skip)


def test_grey_photo_plain_shift():
    v = _votes([60, 12, 18], [62, 1, 2])[0]
    s, _ = CF.plan_shift(v, R)
    assert abs((12 + s[1]) - 1) < 1.0 and abs((18 + s[2]) - 2) < 1.0, s         # фото почти серое (C ≤ 8) — a*b* к фото без ограничения усиления


def test_texture_variance_preserved():
    tex = lab_img(55, 4, 10, n=128, noise=6.0)
    cent = np.array([[55.0, 4.0, 10.0]])
    out = CF.apply_shifts(tex, cent, np.array([[0.0, 15.0, 8.0]]), 8.0)
    assert abs(out[..., 1].std() - tex[..., 1].std()) < 0.05          # разброс фактуры не меняется — только сдвиг
    assert abs(out[..., 1].mean() - tex[..., 1].mean() - 15.0) < 0.5


def test_correct_texture_moves_toward_photo_only_where_voted():
    tex = np.concatenate([rgb_of(lab_img(60, 5, 15)), rgb_of(lab_img(25, 1, 2))], axis=0)         # два материала в одной картинке
    cent = CF.cluster_atlas(CF.rgb_to_lab(tex).reshape(-1, 3), 3, 8.0)
    assert len(cent) == 2
    lab = CF.rgb_to_lab(tex)
    n = 2000
    model = np.concatenate([np.tile([60, 5, 15], (n, 1)), np.tile([25, 1, 2], (n, 1))]).astype(float)
    photo = np.concatenate([np.tile([64, 20, 25], (n, 1)), np.tile([25, 1, 2], (n, 1))]).astype(float)
    votes = CF.vote(model, photo, cent, R)
    out, rep = CF.correct_texture(tex, cent, votes, R)
    lab2 = CF.rgb_to_lab(out)
    top, bot = slice(0, 64), slice(64, 128)
    assert lab2[top][..., 1].mean() - lab[top][..., 1].mean() > 8       # светлая ткань уехала к фото
    assert abs(lab2[bot][..., 1].mean() - lab[bot][..., 1].mean()) < 1.0  # тёмный материал (ножки) в допуске — не тронут
    assert rep['изменено']


def test_iou_and_fit_view():
    a = np.zeros((200, 300), bool)
    a[50:150, 60:240] = True
    big = np.zeros((600, 800), bool)
    big[100:400, 100:640] = True         # тот же прямоугольник (180:100 = 540:300), другой масштаб и положение
    assert CF.silhouette_iou(a, big) > 0.95
    tall = np.zeros((600, 800), bool)
    tall[50:550, 300:500] = True
    k, v = CF.fit_view(a, {'tall': tall, 'wide': big})
    assert k == 'wide' and v > 0.95
    assert CF.silhouette_iou(a, tall) < 0.85          # ворота IoU < 0,85 → откат


def test_align_photo_to_view():
    ph = np.zeros((200, 300, 3), np.uint8)
    ph[50:150, 60:240] = (200, 50, 50)
    pm = np.zeros((200, 300), bool)
    pm[50:150, 60:240] = True
    vm = np.zeros((600, 800), bool)
    vm[100:400, 100:640] = True
    rgb, m = CF.align_photo_to_view(ph, pm, vm)
    assert CF.iou(m, vm) > 0.95
    assert abs(int(np.median(rgb[vm][:, 0])) - 200) <= 2


def _view(photo_lab_rows, model_lab_rows, ids, clip_p=None, clip_m=None):
    n = len(ids)
    return {'ids': np.asarray(ids), 'm_lab': np.asarray(model_lab_rows, float), 'p_lab': np.asarray(photo_lab_rows, float), 'xs': np.arange(n) % 50, 'mid': 25,
            'p_clip': np.zeros(n, bool) if clip_p is None else clip_p, 'm_clip': np.zeros(n, bool) if clip_m is None else clip_m}


def test_part_map_splits_material_into_parts():
    V = np.array([[x, y, 0.0] for x in (0, 1) for y in (0, 1)] + [[x + 5, y, 0.0] for x in (0, 1) for y in (0, 1)], float)
    F = np.array([[0, 1, 2]] * 20 + [[4, 5, 6]] * 20)                 # две далёкие кучки граней одного цвета
    ids = CF.part_map(V, F, np.tile([50.0, 0.0, 0.0], (40, 1)), np.array([[50.0, 0.0, 0.0]]), dict(R, parts_k=2))
    assert len(set(ids[:20])) == 1 and len(set(ids[20:])) == 1 and ids[0] != ids[20]


def test_light_window_ignores_highlights_and_clipped():
    rng = np.random.default_rng(3)
    n = 4000
    L = rng.uniform(30, 70, n)
    photo = np.stack([L, np.full(n, 10.0), np.full(n, 20.0)], 1)
    model = photo.copy()
    model[:, 1:] = [0.0, 10.0]                                        # модель сдвинута по a*b* на (−10, −10)
    clip = np.zeros(n, bool)
    clip[:300] = True
    photo2 = photo.copy()
    photo2[:300] = [99.0, 60.0, 90.0]                                 # пересвеченные пиксели с чужим цветом — не должны влиять
    v = _view(photo2, model, np.zeros(n, int), clip_p=clip)
    e = CF.part_entries([v], 'm_lab', dict(R, min_votes_part=100, ab_trim=12.0))
    assert len(e) == 1
    assert abs((e[0]['фото'] - e[0]['модель'])[1] - 10.0) < 1.5 and abs((e[0]['фото'] - e[0]['модель'])[2] - 10.0) < 1.5, e


def test_ab_trim_drops_foreign_edge_color():
    n = 3000
    L = np.linspace(20, 60, n)
    photo = np.stack([L, np.full(n, 1.0), np.full(n, 1.0)], 1)
    photo[-600:, 1:] = [30.0, 20.0]                                   # самые светлые пиксели «чёрной» части — края, смешанные с красной тканью
    model = np.stack([L * 0, np.zeros(n), np.zeros(n)], 1)
    e = CF.part_entries([_view(photo, model, np.zeros(n, int))], 'm_lab', dict(R, min_votes_part=100))
    assert abs(e[0]['фото'][1]) < 3 and abs(e[0]['фото'][2]) < 3, e


def test_material_votes_parts_disagree_skipped():
    es = [{'материал': 0, 'n': 500, 'модель': np.array([50.0, 0, 0]), 'фото': np.array([50.0, 20.0, 0])},
          {'материал': 0, 'n': 500, 'модель': np.array([50.0, 0, 0]), 'фото': np.array([50.0, -20.0, 0])}]
    v = CF.material_votes(es, 1, R)[0]
    assert v.skip and 'расходятся' in v.skip
    es[1]['фото'] = np.array([50.0, 21.0, 1.0])
    v = CF.material_votes(es, 1, R)[0]
    assert not v.skip and v.split == 1.0


def test_disabled_by_default():
    assert CF.DEFAULTS['enabled'] is False


if __name__ == '__main__':
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn()
                print('ok  ', name)
            except Exception as e:  # noqa: BLE001
                fails += 1
                print('FAIL', name, type(e).__name__, e)
    print(f'color_fidelity: {"FAIL" if fails else "OK"} ({fails} упало)')
    sys.exit(1 if fails else 0)
