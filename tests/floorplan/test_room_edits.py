"""Правки комнат агента поверх прочитанного плана (`tools/floorplan/room_edits.py`, T-20261110-36): поиск комнаты, масштаб, канон цел."""
import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import room_edits as RE  # noqa: E402


def _res():
    def room(i, kind, x, y, w, d):
        return {'id': i, 'kind': kind, 'name': i.upper(), 'flags': ['dims_mismatch'] if i == 'b' else [], 'areaM2': w * d / 1e4,
                'bbox': {'x': x, 'y': y, 'w': w, 'd': d}, 'contour': [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]}
    return {'panels': [{'id': 'p0', 'rooms': [room('a', 'living', 0, 0, 500, 400), room('b', 'bedroom', 500, 0, 300, 400)]},
                       {'id': 'p1', 'rooms': [room('a', 'bedroom', 0, 0, 400, 400)]}]}


def _e(src, panel='p0', w=None, d=None, name='', kind='', anchor=(0.5, 0.5), built=False):
    return {'panel': panel, 'srcId': src, 'anchor': {'x': anchor[0], 'y': anchor[1]}, 'name': name, 'kind': kind, 'wCm': w, 'dCm': d,
            'built': built}


def test_scale_about_centre_keeps_original_and_canon_untouched():
    src = _res()
    keep = copy.deepcopy(src)
    res, done = RE.apply(src, [_e('b', w=360, d=320, name='Кабинет', kind='other')])
    assert src == keep and done and done[0][1:] == ('p0', 'b')
    b = res['panels'][0]['rooms'][1]
    assert b['bbox'] == {'x': 470.0, 'y': 40.0, 'w': 360.0, 'd': 320.0} and b['contour'][0] == [470.0, 40.0]
    assert b['plan']['bbox'] == {'x': 500, 'y': 0, 'w': 300, 'd': 400} and b['edited'] == {'w': 360, 'd': 320}
    assert b['areaM2'] == round(12.0 * 1.2 * 0.8, 2) and b['flags'] == ['dims_mismatch', 'user_dims']
    assert b['name'] == 'Кабинет' and b['user_name'] is True and b['kind'] == 'other'
    assert res['panels'][1]['rooms'][0]['bbox']['w'] == 400            # тот же id плана на другой панели — не тронут


def test_name_only_edit_keeps_geometry():
    res, done = RE.apply(_res(), [_e('a', name='Гостиная-столовая')])
    a = res['panels'][0]['rooms'][0]
    assert done and a['name'] == 'Гостиная-столовая' and 'plan' not in a and 'user_dims' not in a['flags'] and a['bbox']['w'] == 500


def test_anchor_match_uses_untouched_bboxes_and_one_room_per_edit():
    """id сменились: по центру в долях охвата панели. Первая правка растягивает гостиную — вторая всё равно ищется по прочитанным охватам."""
    edits = [_e('x1', w=700, d=500, anchor=(0.3125, 0.5)), _e('x2', w=280, d=380, anchor=(0.8125, 0.5)), _e('x3', anchor=(0.3, 0.5))]
    res, done = RE.apply(_res(), edits)
    assert [(p, r) for _, p, r in done] == [('p0', 'a'), ('p0', 'b')]  # третья — к уже занятой комнате не прикладывается
    assert RE.dirty_keys(done) == {('p0', 'a'), ('p0', 'b')}


def test_far_anchor_and_unknown_panel_skipped():
    res, done = RE.apply(_res(), [_e('zz', anchor=(0.5, 3.0)), _e('a', panel='p9', w=100, d=100)])
    assert done == [] and res == _res()


def test_built_edits_not_dirty():
    _, done = RE.apply(_res(), [_e('a', w=520, d=400, built=True), _e('b', w=320, d=400)])
    assert RE.dirty_keys(done) == {('p0', 'b')}


def test_dims_ok_without_dims_only_trust_flag():
    """«Размеры верны» в окне «Подтвердить планировку» (T-20261111-16): геометрия, площадь и имя как прочитаны, флаг `user_dims` —
    один раз; без галочки и без размеров — флага нет; размеры с галочкой — обычный масштаб (галочка не мешает)."""
    res, done = RE.apply(_res(), [{**_e('b'), 'dimsOk': True}, {**_e('a', panel='p1'), 'dimsOk': False}])
    b, p1 = res['panels'][0]['rooms'][1], res['panels'][1]['rooms'][0]
    assert len(done) == 2 and b['flags'] == ['dims_mismatch', 'user_dims'] and b['bbox'] == _res()['panels'][0]['rooms'][1]['bbox']
    assert 'plan' not in b and 'edited' not in b and b['areaM2'] == 12.0 and 'user_dims' not in p1['flags']
    res2, _ = RE.apply(res, [{**_e('b'), 'dimsOk': True}])
    assert res2['panels'][0]['rooms'][1]['flags'].count('user_dims') == 1
    res3, _ = RE.apply(_res(), [{**_e('b', w=360, d=320), 'dimsOk': True}])
    assert res3['panels'][0]['rooms'][1]['edited'] == {'w': 360, 'd': 320}


def test_area_is_width_times_length_to_hundredths():
    """S3 (план try-redaktor-plana-01, TG 2366): площадь правленой комнаты = Ш × Д до сотых. Г-образная «Кухня» с подписью листа 10 м²
    при охвате 626×302: ввели 380 × 552 → 20,98 (прежде показанная × sx·sy = 10·(380/626)·(552/302) = 11,1 — «18,3 вместо 20,98» владельца);
    граница округления 555,5 × 200 → 11,11; площадь контура тянется масштабом, флаг сверки с подписью остаётся."""
    res = _res()
    k = {'id': 'k', 'kind': 'kitchen', 'name': 'Кухня', 'flags': ['area_from_label'], 'areaM2': 10.0, 'areaContourM2': 15.11,
         'bbox': {'x': 0, 'y': 500, 'w': 626, 'd': 302}, 'contour': [[0, 500], [626, 500], [626, 650], [300, 650], [300, 802], [0, 802]]}
    res['panels'][0]['rooms'].append(k)
    out, done = RE.apply(res, [_e('k', w=380, d=552, anchor=(313 / 800, 651 / 802))])
    kk = out['panels'][0]['rooms'][2]
    # S4 (директор 30.11): у НЕпрямоугольной комнаты площадь — по контуру (13,95 м² × sx·sy = 15,48), а не Ш × Д охвата (20,98);
    # у прямоугольника (ниже, `b`) Ш × Д = площадь контура — S3 частный случай, второй формулы нет
    assert done and kk['areaM2'] == 15.48 and kk['areaContourM2'] == round(15.11 * (380 / 626) * (552 / 302), 2)
    assert 'area_from_label' in kk['flags'] and 'user_dims' in kk['flags']
    out, _ = RE.apply(_res(), [_e('b', w=555.5, d=200)])
    assert out['panels'][0]['rooms'][1]['areaM2'] == 11.11
    out, _ = RE.apply(_res(), [_e('a', name='Зал')])                  # без размеров площадь не трогается
    assert out['panels'][0]['rooms'][0]['areaM2'] == 20.0


def _kitchen():
    res = _res()
    res['panels'][0]['rooms'].append({'id': 'k', 'kind': 'kitchen', 'name': 'Кухня', 'flags': [], 'areaM2': 13.95,
        'bbox': {'x': 0, 'y': 500, 'w': 626, 'd': 302}, 'contour': [[0, 500], [626, 500], [626, 650], [300, 650], [300, 802], [0, 802]]})
    return res


def test_l_shaped_kitchen_sides_plus_10_percent_area_by_contour():
    """S4: Г-образная кухня, стороны +10 % → сервер масштабирует контур, площадь — по контуру (13,95 × 1,21 = 16,88), не Ш × Д охвата (22,87);
    окно показывает исходную площадь контура × sx·sy — то же число (±0,01)."""
    w, d = 626 * 1.1, 302 * 1.1
    out, done = RE.apply(_kitchen(), [_e('k', w=w, d=d, anchor=(313 / 800, 651 / 802))])
    k = out['panels'][0]['rooms'][2]
    assert done and k['areaM2'] == round(13.95 * 1.1 * 1.1, 2) == 16.88
    assert abs(k['areaM2'] - RE.poly_area_cm2([[0, 500], [626, 500], [626, 650], [300, 650], [300, 802], [0, 802]]) / 1e4 * 1.21) <= 0.01
    assert k['bbox']['w'] == round(w, 1) and k['edited'] == {'w': int(w), 'd': int(d)} and len(k['contour']) == 6
    assert k['areaM2'] != round(w * d / 1e4, 2)


def test_rect_room_is_width_times_length_equals_contour_area():
    """S3 — частный случай: у прямоугольника площадь контура = Ш × Д, формула одна."""
    out, _ = RE.apply(_res(), [_e('b', w=360, d=320)])
    b = out['panels'][0]['rooms'][1]
    assert b['areaM2'] == 11.52 == round(RE.poly_area_cm2(b['contour']) / 1e4, 2)


def test_contour_edit_wall_pull_keeps_sum_of_areas_and_beats_dims():
    """S4: тяга общей стены a|b (x = 500 → 550): оба контура приходят с правкой; охват и площадь — по контуру, габариты правки игнорируются;
    исходный охват и контур — в `plan`; сумма площадей та же (20 + 12 = 32)."""
    a = [[0, 0], [550, 0], [550, 400], [0, 400]]
    b = [[550, 0], [800, 0], [800, 400], [550, 400]]
    out, done = RE.apply(_res(), [{**_e('a', w=1, d=1), 'contour': a}, {**_e('b', anchor=(650 / 800, 0.5)), 'contour': b}])
    ra, rb = out['panels'][0]['rooms'][:2]
    assert len(done) == 2 and ra['bbox'] == {'x': 0.0, 'y': 0.0, 'w': 550.0, 'd': 400.0} and ra['areaM2'] == 22.0 and rb['areaM2'] == 10.0
    assert ra['areaM2'] + rb['areaM2'] == 32.0 and ra['edited'] == {'w': 550, 'd': 400} and 'user_dims' in rb['flags']
    assert ra['moved_from']['bbox'] == {'x': 0, 'y': 0, 'w': 500, 'd': 400} and ra['moved_from']['contour'][1] == [500, 0]
    assert 'plan' not in ra and rb['moved_from']['bbox']['x'] == 500 and rb['bbox']['x'] == 550.0


def test_wall_pull_moves_label_area_by_contour_delta_not_jump_to_contour():
    """Тур p4 (T-20261218-ploshchadi-pravka-2): подпись листа 19,1 и 11,5 (без стен), контуры 21,19 и 13,1. Тяга общей стены на 15 см прежде ставила
    площадь контура (22,08 и 12,36 — гостиная «+2,98», спальня «+0,86», сумма 30,6 → 34,44). Теперь подпись меняется на изменение контура:
    одна комната получает, что другая потеряла (здесь поровну, 15 см × 4 м = 0,6 м²), сумма та же."""
    res = _res()
    a, b = res['panels'][0]['rooms'][:2]
    a.update(areaM2=16.0, areaContourM2=20.0, flags=['area_from_label'])      # подпись 16 против контура 20 (5 × 4 м)
    b.update(areaM2=10.0, areaContourM2=12.0, flags=['area_from_label'])      # подпись 10 против контура 12 (3 × 4 м)
    na = [[0, 0], [515, 0], [515, 400], [0, 400]]
    nb = [[515, 0], [800, 0], [800, 400], [515, 400]]
    out, _ = RE.apply(res, [{**_e('a', w=1, d=1), 'contour': na}, {**_e('b', anchor=(650 / 800, 0.5)), 'contour': nb}])
    ra, rb = out['panels'][0]['rooms'][:2]
    assert ra['areaM2'] == 16.6 and rb['areaM2'] == 9.4 and round(ra['areaM2'] + rb['areaM2'], 2) == 26.0
    assert ra['areaContourM2'] == 20.6 and rb['areaContourM2'] == 11.4         # контуры — как были по геометрии


def test_wall_bands_follow_pulled_wall():
    """S4: полосы стен панели едут за контурами: общая стена (x = 500 ± 6) → 550 ± 6; полоса верхней стены растягивается; дальняя стена на месте."""
    res = _res()
    res['panels'][0]['walls'] = [{'z0': 0, 'z1': 250, 'polys': [{'outer': [[494, 0], [506, 0], [506, 400], [494, 400]], 'holes': []},
                                                               {'outer': [[0, -6], [800, -6], [800, 6], [0, 6]], 'holes': []}]}]
    a = [[0, 0], [550, 0], [550, 400], [0, 400]]
    b = [[550, 0], [800, 0], [800, 400], [550, 400]]
    out, _ = RE.apply(res, [{**_e('a'), 'contour': a}, {**_e('b', anchor=(650 / 800, 0.5)), 'contour': b}])
    p = out['panels'][0]['walls'][0]['polys']
    assert p[0]['outer'] == [[544, 0], [556, 0], [556, 400], [544, 400]] and p[0]['holes'] == []
    assert p[1]['outer'][0] == [0, -6] and p[1]['outer'][1] == [800, -6]            # углы у неподвижных вершин
    assert RE.follow_point([275, 3], [(a[:0] + [[0, 0], [500, 0], [500, 400], [0, 400]], a)]) == [302.5, 3.0]   # у растянутого ребра: доля сохраняется
    assert RE.follow_point([900, 900], [([[0, 0], [500, 0], [500, 400]], [[0, 0], [550, 0], [550, 400]])]) == [900, 900]   # далеко — на месте


def test_contour_edit_ignored_when_malformed():
    out, done = RE.apply(_res(), [{**_e('a', w=400, d=300), 'contour': [[0, 0], [1, 1]]}])
    assert done and out['panels'][0]['rooms'][0]['bbox']['w'] == 400.0       # контур негоден (< 3 точек) → габариты, как раньше


def test_area_shape_is_a_property_of_the_contour_not_of_declared_sides():
    """Форму (прямоугольник или нет) решает сам контур: прямоугольный контур при заявленных сторонах, что не совпадают с его охватом
    (расхождение данных), всё равно даёт Ш × Д (S3: 3,58 × 3,64 = 13,03); Г-образный — по контуру при любых заявленных сторонах."""
    rect = [[600, 0], [1000, 0], [1000, 350], [600, 350]]
    assert RE.area_m2(rect, 358, 364) == 13.03
    assert RE.area_m2(rect, 400, 350) == 14.0
    ell = [[0, 500], [626, 500], [626, 650], [300, 650], [300, 802], [0, 802]]
    assert RE.area_m2(ell, 626, 302) == 13.95 == RE.area_m2(ell, 700, 400)
    assert RE.area_m2([], 380, 552) == 20.98
