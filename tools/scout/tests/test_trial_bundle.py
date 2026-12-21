"""Проба агента: данные страницы /demo под загруженный план (план agent-trial-08, задача А; T-20261109-21). Без сети и без банка:
контекст живого демо (правила, модель товара) подставлен, планы и сцены синтетические — по контракту `contracts/trial.ts:floorplanResult`
и формату `scene.json` из `trial_demo.py`.
    ~/venvs/scout/bin/python -m pytest tools/scout/tests/test_trial_bundle.py -q"""
import ast
import hashlib
import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import trial_bundle as TB  # noqa: E402

QUIZ = {'questions': [{'id': 'style', 'ru': 'Какой стиль?', 'en': 'Which style?'}]}
CTX = {'rules': {'sofa_tv_cm': [180, 300]}, 'msid_of': lambda sid: f'm-{sid}', 'slot_band': lambda g: {'диван': {'min': g['w']}},
       'quiz': QUIZ}
JOB = 'AbCdEfGhIjKlMnOpQrStUv'
RECT = [(0, 0), (500, 0), (500, 400), (0, 400)]


def room(rid, kind, contour=RECT, name='', area=20.0):
    xs, ys = [p[0] for p in contour], [p[1] for p in contour]
    return {'id': rid, 'name': name or kind, 'kind': kind, 'contour': [list(p) for p in contour],
            'bbox': {'x': min(xs), 'y': min(ys), 'w': max(xs) - min(xs), 'd': max(ys) - min(ys)}, 'areaM2': area, 'flags': []}


def op(kind, c, w, exterior=False):
    return {'kind': kind, 'c': list(c), 'widthCm': w, 'exterior': exterior}


WINDOW = op('window', (250, 0), 120)
DOOR = op('door', (500, 200), 90)


def panel(pid, rooms, openings, title='Plan 1'):
    return {'id': pid, 'title': title, 'rooms': rooms, 'walls': [{'z0': 0, 'z1': 270, 'polys': []}], 'openings': openings}


def result(*panels, status='listing', flags=()):
    return {'version': 1, 'units': 'cm', 'source': {'mime': 'image/png', 'pages': 1, 'usedPages': 1, 'imageW': 1, 'imageH': 1},
            'scale': {'status': status, 'ppm': 50, 'inliers': 3, 'n': 3}, 'panels': list(panels), 'flags': list(flags),
            'timings': {}, 'costUsd': 0}


def simple(status='listing'):
    return result(panel('p0', [room('r1', 'living', name='Lounge')], [WINDOW, DOOR]), status=status)


def build(res, scene=None):
    return TB.build(JOB, res, scene, ctx=CTX)


def scene_for(res, status='ok', variants=None):
    """Сцена по формату `trial_demo.build`: ядро — вся комната, одна геометрия, ряд на стиль."""
    def row(role, x, y, w, d):
        return {'role': role, 'name': f'{role} A', 'mid': 1, 'eid': '2', 'sid': '1_2', 'price': 100, 'url': 'https://shop.example/a',
                'img': '//img.example/a.jpg', 'w': w, 'd': d, 'h': 80.0, 'x': x, 'y': y, 'rot': 90.0, 'corner': role == 'диван'}

    def var(style, n, failed=False, post_ok=True, hard=()):
        items = [] if failed else [row('диван', 250.0, 340.0, 200.0, 90.0), row('стул 2', 50.0, 50.0, 40.0, 40.0)]
        place = [{'role': r['role'], 'x': r['x'], 'y': r['y'], 'rot': 90.0, 'w': r['w'], 'd': r['d'], 'h': 80.0, 'elev': 0.0,
                  'corner': r['corner'], 'corner_left': r['role'] == 'диван', 'section': 95.0} for r in items]
        v = {'style': style, 'set_index': n, 'set_id': f's{n}', 'geometry': 0, 'items': items, 'absent_roles': ['ковёр'] if not failed else [],
             'hard': list(hard), 'post_ok': post_ok, 'problems': [] if post_ok else [{'code': 'route_blocked'}], 'placements': place,
             'placements_core': place}
        if failed:
            v['failed'] = True
        return v

    ops = [{'wall': 'south', 'offset_cm': 190.0, 'width_cm': 120.0, 'kind': 'window', 'sill_cm': 85, 'height_cm': 150},
           {'kind': 'door', 'wall': 'east', 'offset_cm': 155.0, 'width_cm': 90.0, 'swing_cm': 90, 'hinge': 'left', '_junction': None},
           {'kind': 'door', 'wall': 'north', 'offset_cm': 10.0, 'width_cm': 150.0, 'swing_cm': 0}]
    s = {'trial_id': JOB, 'status': status, 'flags': ['band_lowered'], 'problems': [],
         'room': {'id': 'r1', 'name': 'Lounge', 'kind': 'living', 'panel': 'p0'},
         'core': {'rect': [0, 0, 500, 400], 'w': 500.0, 'd': 400.0, 'area_m2': 20.0}, 'openings_core': ops,
         'geometries': [{'id': 'g0', 'openings_core': ops}],
         'variants': variants if variants is not None else [var('сканди', 7), var('лофт', 9, failed=True), var('минимализм', 11, post_ok=False)]}
    return s


def test_empty_room_is_explicitly_pending_not_ready():
    d = build(simple())
    assert list(d['rooms_geo']) == ['living']
    assert d['room'] is d['rooms_geo']['living']
    v = d['variants'][0]
    assert v['items'] == [] and v['pending'] is True and v['furniture_state'] == 'pending'
    assert v['id'] and v['room_id'] == 'living' and v['style'] == 'сканди' and v['style_id'] == 'scandi'
    assert v['room_size'] == {'w': 500, 'd': 400}
    assert d['trial']['job_id'] == JOB and d['trial']['furniture'] == 'pending'
    assert d['feeds'] == {} and d['rules']['sofa_tv_cm'] and d['apartment_rooms'][0]['contentState'] == 'ready'
    assert d['rooms_enabled'] == ['living']
    assert _outcomes(d)['living'] == ('pending', None, None)
    assert d['apartment_rooms'][0]['furniture_outcome'] == 'pending' and d['trial']['complete'] is False
    assert d['trial']['furniture_outcome'] == {'state': 'pending', 'total': 1, 'ready': 0, 'pending': 1, 'refused': []}
    assert d['quiz'] == QUIZ


def _outcomes(d):
    return {r['id']: (r['furniture_state'], r['furniture_code'], r['furniture_text']) for r in d['apartment_rooms']}


def test_room_outcome_every_room_ready_pending_or_refused_with_text():
    bath = [(600, 0), (800, 0), (800, 200), (600, 200)]
    def plan():
        return result(panel('p0', [room('r1', 'living', name='Lounge'), room('b1', 'bathroom', contour=bath, area=4)], [WINDOW, DOOR]))
    res = plan()
    empty = _outcomes(build(res))
    assert empty['living'] == ('pending', None, None)
    assert empty['bathroom-1'][:2] == ('not_furnished', 'room_kind_not_furnished') and empty['bathroom-1'][2]
    assert _outcomes(build(res, scene_for(res)))['living'] == ('ready', None, None)
    failed = scene_for(res, status='refused')
    failed['refusal'] = {'code': 'living_core_small', 'detail': 'x'}
    state, code, text = _outcomes(build(res, failed))['living']
    assert (state, code, text) == ('refused', 'living_core_small', TB.OUTCOME_TEXT['no_products'][0])
    assert text == 'Нет подходящих товаров согласно действующим шаблонам.'


def test_room_outcome_refused_when_no_variant_has_furniture():
    res = simple()
    scene = scene_for(res, variants=[])
    scene['variants'] = [{**scene_for(res)['variants'][1]}]             # единственный вариант — сбой
    state, code, text = _outcomes(build(res, scene))['living']
    assert (state, code) == ('refused', 'furniture_failed') and text


def test_ceiling_from_listing_is_room_height_otherwise_default():
    """T-20261110-38: «Высота потолков 3,1 м» → `ceilingCm` результата → `height_cm` комнат тура; нет — поля нет (тур: 270)."""
    res = simple()
    assert 'height_cm' not in build(res)['rooms_geo']['living']
    res['ceilingCm'] = 310.0
    assert build(res)['rooms_geo']['living']['height_cm'] == 310


def test_openings_mapped_to_walls_and_radiators_never_invented():
    geo = build(simple())['rooms_geo']['living']
    by = {o['kind']: o for o in geo['openings']}
    assert by['window']['wall'] == 'south' and by['window']['offset_cm'] == 190 and by['window']['width_cm'] == 120
    assert by['door']['wall'] == 'east' and by['door']['offset_cm'] == 155 and by['door']['swing_cm'] == 90
    assert geo['radiators'] == []
    assert not any(k.startswith('_') for o in geo['openings'] for k in o)


def test_geometry_ignores_furniture_refusals():
    # масштаб не проверен, нет окна — адаптер отказал бы мебели, а комната есть
    d = build(simple(status='not_verified'))
    assert d['trial']['scale'] == 'not_verified' and 'living' in d['rooms_geo']
    assert d['variants'][0]['furniture_state'] == 'awaiting_check'          # TG 533: масштаб не подтверждён — ждёт проверки
    no_window = result(panel('p0', [room('r1', 'living')], [DOOR]))
    assert build(no_window)['variants'][0]['pending'] is True


def test_ambiguous_opening_is_refused_not_guessed():
    # проём между near и far — не наш и не соседа
    bad = result(panel('p0', [room('r1', 'living')], [WINDOW, DOOR, op('window', (250, -40), 80)]))
    with pytest.raises(TB.BundleRefused) as e:
        build(bad)
    assert e.value.code == 'opening_ambiguous'


def test_no_living_still_builds_tour_from_other_rooms():
    # T-20261110-07: гостиной нет — тур всё равно собирается (иначе задание закрывалось без версии и тур не открывался никогда)
    far = [(1000, 0), (1500, 0), (1500, 400), (1000, 400)]
    d = build(result(panel('p0', [room('r1', 'bedroom'), room('r2', 'kitchen', far)], [WINDOW, DOOR])))
    assert 'no_living' in d['trial']['flags']
    assert list(d['rooms_geo']) == ['bedroom-1'] and d['room'] == d['rooms_geo']['bedroom-1']
    by = {r['id']: r for r in d['apartment_rooms']}
    assert set(by) == {'bedroom-1', 'kitchen-1'}
    assert by['bedroom-1']['furniture_state'] == 'pending' and by['kitchen-1']['furniture_outcome'] == 'not_furnished'
    assert [v['room_id'] for v in d['variants']] == ['bedroom-1'] and d['trial']['complete'] is False


def test_all_livings_unbuildable_tour_goes_on_with_bedroom():
    bad = room('r1', 'living')
    bed = room('r2', 'bedroom', [(1000, 0), (1500, 0), (1500, 400), (1000, 400)])
    d = build(result(panel('p0', [bad, bed], [op('window', (250, -40), 80), op('window', (1250, 0), 120), op('door', (1500, 200), 90)])))
    by = {r['id']: r for r in d['apartment_rooms']}
    assert by['living-1']['furniture_outcome'] == 'not_readable' and by['living-1']['contentState'] == 'soon'
    assert d['trial']['refused_rooms'][0]['code'] == 'opening_ambiguous'
    assert list(d['rooms_geo']) == ['bedroom-1']


def test_nothing_to_show_is_refused_with_reason():
    with pytest.raises(TB.BundleRefused) as e:
        build(result(panel('p0', [room('r1', 'kitchen')], [WINDOW, DOOR])))
    assert e.value.code == 'no_living'


def test_scene_without_living_in_plan_is_mismatch():
    res = result(panel('p0', [room('r1', 'bedroom')], [WINDOW, DOOR]))
    with pytest.raises(TB.BundleRefused) as e:
        build(res, scene_for(simple()))
    assert e.value.code == 'scene_mismatch'


def test_one_refused_living_stays_listed_other_goes_on():
    far = [(1000, 0), (1500, 0), (1500, 400), (1000, 400)]
    good = room('r2', 'living', far, area=20)
    bad = room('r1', 'living', RECT, area=30)
    res = result(panel('p0', [bad, good], [op('window', (250, -40), 80), op('window', (1250, 0), 120), op('door', (1500, 200), 90)]))
    d = build(res)
    assert list(d['rooms_geo']) == ['living']
    assert d['trial']['refused_rooms'][0]['room_id'] == 'living-2' and d['trial']['refused_rooms'][0]['code'] == 'opening_ambiguous'
    by = {r['id']: r for r in d['apartment_rooms']}
    assert by['living']['contentState'] == 'ready' and by['living-2']['contentState'] == 'soon'


def test_room_ids_unique_across_panels_and_kinds_keep_counters():
    p0 = panel('p0', [room('r1', 'living'), room('r2', 'bedroom')], [WINDOW, DOOR], title='Ground Floor')
    p1 = panel('p1', [room('r1', 'bedroom'), room('r2', 'living', area=10)], [WINDOW, DOOR], title='First Floor')
    d = build(result(p0, p1))
    ids = [r['id'] for r in d['apartment_rooms']]
    assert len(ids) == len(set(ids)) and set(ids) == {'living', 'living-2', 'bedroom-1', 'bedroom-2'}
    assert {v['room_id'] for v in d['variants']} == {'living', 'living-2', 'bedroom-1', 'bedroom-2'}
    assert len({v['id'] for v in d['variants']}) == 4
    by = {r['id']: r for r in d['apartment_rooms']}
    assert by['living']['storey'] == 0 and by['living-2']['storey'] == 1 and d['rooms_geo']['living-2']['storey'] == 1
    assert 'floor' not in d and 'floorsTotal' not in d and all('floor' not in r for r in d['apartment_rooms'])
    assert [p['storey'] for p in d['trial']['panels']] == [0, 1]
    assert {r['id'] for p in d['trial']['panels'] for r in p['rooms']} == set(ids)


@pytest.mark.parametrize('title,want', [
    ('Ground Floor', 0), ('GROUND FLOOR', 0), ('Lower Ground Floor', -1), ('Basement', -1), ('First Floor', 1), ('2nd Floor', 2),
    ('Floor 3', 3), ('Level 1', 1), ('2 этаж', 2), ('Второй этаж', 2), ('Plan 1', None), ('', None), (None, None),
    ('Ground and First Floor', None), ('First Floor Flat', 1),
])
def test_storey_title(title, want):
    assert TB.storey_of(title) == want


@pytest.mark.parametrize('titles', [('Plan 1', 'Plan 2'), ('Ground Floor', 'Plan 2'), ('Ground Floor', 'Ground Floor')])
def test_unconfirmed_storeys_are_not_published(titles):
    p0 = panel('p0', [room('r1', 'living')], [WINDOW, DOOR], title=titles[0])
    p1 = panel('p1', [room('r1', 'bedroom')], [WINDOW, DOOR], title=titles[1])
    d = build(result(p0, p1))
    assert all('storey' not in r for r in d['apartment_rooms']) and 'storey_unconfirmed' in d['trial']['flags']
    assert all('storey' not in p for p in d['trial']['panels'])


@pytest.mark.parametrize('title,want', [
    ('Garage', ('Гараж', 'Garage')), ('GARAGE', ('Гараж', 'Garage')), ('Гараж', ('Гараж', 'Garage')), ('Workshop', ('Мастерская', 'Workshop')),
    ('Ground Floor', None), ('First Floor', None), ('Plan 1', None), ('', None), (None, None),
])
def test_panel_part_title(title, want):
    assert TB.panel_part(title) == want


def test_garage_panel_is_not_a_storey():
    """T-20261111-11 (bs30): панели «GROUND FLOOR», «FIRST FLOOR» и «Garage». Гараж — не этаж: этажи дома остаются
    подтверждёнными, у гаража своя подпись (`titleRu`/`titleEn`) вместо «Этаж 3»."""
    p0 = panel('p0', [room('r1', 'living')], [WINDOW, DOOR], title='GROUND FLOOR')
    p1 = panel('p1', [room('r1', 'bedroom')], [WINDOW, DOOR], title='FIRST FLOOR')
    p2 = panel('p2', [room('r1', 'other', name='Garage')], [WINDOW, DOOR], title='Garage')
    assert TB.storeys([p0, p1, p2]) == ({0: 0, 1: 1}, [])
    d = build(result(p0, p1, p2))
    assert 'storey_unconfirmed' not in d['trial']['flags']
    pp = d['trial']['panels']
    assert [p.get('storey') for p in pp] == [0, 1, None]
    assert pp[2]['titleRu'] == 'Гараж' and pp[2]['titleEn'] == 'Garage' and 'titleRu' not in pp[0]
    garage_ids = {r['id'] for r in pp[2]['rooms']}
    assert all('storey' not in r for r in d['apartment_rooms'] if r['id'] in garage_ids)
    assert TB.storeys([p2]) == ({}, [])


def test_room_order_numbers_within_same_name_and_storeys_bottom_up():
    """T-20261110-04: «Bedroom 2» шла раньше «Bedroom 1» (порядок чертежа). Одноимённые с номером — по номеру на своих местах, прочие
    не двигаются; этажи — снизу вверх по подтверждённому этажу; id комнат не меняются (по ним живут куски стадий)."""
    up = panel('p0', [room('a', 'bedroom', name='Bedroom 2'), room('b', 'bedroom', name='Bedroom 1'), room('c', 'hall', name='Landing'),
                      room('d', 'bedroom', name='Bedroom 3'), room('e', 'other', name='Cupboard')], [WINDOW, DOOR], title='First Floor')
    down = panel('p1', [room('r1', 'living', name='Lounge'), room('k', 'kitchen', name='Kitchen')], [WINDOW, DOOR], title='Ground Floor')
    names = [r['name'] for r in TB.room_order([up, down], TB.storeys([up, down])[0])]
    assert names == ['Lounge', 'Kitchen', 'Bedroom 1', 'Bedroom 2', 'Landing', 'Bedroom 3', 'Cupboard']
    assert [r['name'] for r in TB.room_order([up, down], {})] == ['Bedroom 1', 'Bedroom 2', 'Landing', 'Bedroom 3', 'Cupboard', 'Lounge', 'Kitchen']
    d = build(result(up, down))
    rows = [(r['titleEn'], r['id'], r['ordinal']) for r in d['apartment_rooms']]
    assert [t for t, _, _ in rows][:4] == ['Lounge', 'Kitchen', 'Bedroom 1', 'Bedroom 2'] and [o for _, _, o in rows] == list(range(1, 8))
    assert dict((t, i) for t, i, _ in rows)['Bedroom 2'] == 'bedroom-1'      # id — по порядку чертежа, как раньше


def test_single_panel_keeps_its_storey():
    d = build(result(panel('p0', [room('r1', 'living')], [WINDOW, DOOR], title='Ground Floor')))
    assert d['rooms_geo']['living']['storey'] == 0 and 'storey_unconfirmed' not in d['trial']['flags']


def test_second_living_id_and_one_named_living():
    small = [(600, 0), (900, 0), (900, 200), (600, 200)]
    p = panel('p0', [room('r2', 'living', contour=small, area=6), room('r1', 'living', area=20)], [WINDOW, DOOR])
    d = build(result(p))
    # самая большая — `living`, как `trial_room.pick_living`
    assert d['apartment_rooms'][0]['id'] == 'living' and d['trial']['panels'][0]['rooms'][1]['id'] == 'living'
    assert sum(1 for r in d['apartment_rooms'] if r['id'] == 'living') == 1


def test_scene_variants_replace_pending_ready_first_and_mapped():
    res = simple()
    d = build(res, scene_for(res))
    ids = [v['id'] for v in d['variants']]
    assert ids == ['set7', 'set11', 'set9'], 'провалившийся стиль — в конце: страница открывает первый'
    v = d['variants'][0]
    assert v['pending'] is False and v['furniture_state'] == 'ready' and v['title'] == 'Сканди' and v['style_id'] == 'scandi'
    it = v['items'][0]
    assert it['role'] == 'диван' and it['x'] == 250.0 and it['y'] == 340.0 and it['rot'] == 90 and it['w'] == 200.0 and it['h'] == 80.0
    assert it['corner'] is True and it['corner_left'] is True and it['section'] == 95.0
    assert it['sku']['msid'] == 'm-1_2' and it['sku']['name'] == 'Диван · 200×90 см' and it['sku']['name_en'] == 'Sofa · 200×90 cm'
    assert not {'img', 'url', 'price', 'sid'} & set(it['sku'])
    assert v['missing_item'] == [{'role': 'ковёр'}]
    assert d['variants'][1]['furniture_state'] == 'partial' and d['variants'][1]['furniture_problem']['codes'] == ['route_blocked']
    assert d['variants'][2]['furniture_state'] == 'failed' and d['variants'][2]['items'] == []
    assert d['trial']['furniture'] == 'ready' and d['trial']['flags'] == ['band_lowered']
    # полоса «по размеру» страницы — от места предмета (T-40: полоса по площади гостиной резала все ковры витрины); роли без предмета —
    # полоса витрины как была
    assert d['rules']['slot_band_cm']['диван'] == {'lo': 160, 'side': 'w', 'hi': 221} and d['rules']['slot_band_cm']['стул']['lo'] == 32
    # лента замен — только товары сцены; порядок по цене
    assert [p['msid'] for p in d['feeds']['диван']] == ['m-1_2'] and set(d['feeds']['диван'][0]['styles']) == {'сканди', 'минимализм'}
    assert d['sofa_feed'] == d['feeds']['диван']


L_ROOM = [(0, 0), (600, 0), (600, 400), (250, 400), (250, 650), (0, 650)]


def l_flat():
    return result(panel('p0', [room('r1', 'living', L_ROOM, name='Lounge', area=30.25)],
                        [op('window', (300, 0), 150, True), op('door', (125, 650), 90)]))


def test_tail_behind_portal_is_annex_with_its_door():
    """T-20261111-08 (владелец TG 1006: «когда 3D план делаешь — двери не вставляешь»): за порталом-стыком в 3D была улица, дверь
    хвоста пропадала. Коробка с порталом несёт пристройку — остаток контура с его дверью; без порталов пристроек нет."""
    geo = build(l_flat())['rooms_geo']['living']
    assert (geo['w'], geo['d']) == (600, 400)
    assert [(o['kind'], o['wall']) for o in geo['openings'] if o['kind'] == 'opening'] == [('opening', 'north')]
    (a,) = geo['annexes']
    assert (a['x'], a['y'], a['w'], a['d']) == (0, 400, 250, 250)
    assert [(o['kind'], o['wall']) for o in a['openings']] == [('opening', 'south'), ('door', 'north')]
    assert 'annexes' not in build(simple())['rooms_geo']['living']


def test_annex_only_for_the_box_it_was_found_in():
    """Пристройку ищем по ГОТОВОЙ коробке (размеры и порталы); ядра с такой коробкой в контуре нет — пристройки нет, портал как был."""
    res = l_flat()
    p, r = res['panels'][0], res['panels'][0]['rooms'][0]
    cfg = TB.TR.rules()
    geo = TB.core_geometry(p, r, cfg)
    assert len(TB.annexes_of(p, r, geo, cfg)) == 1
    assert TB.annexes_of(p, r, dict(geo, w=590), cfg) == []
    moved = [dict(o, offset_cm=o['offset_cm'] + 40) if o['kind'] == 'opening' else o for o in geo['openings']]
    assert TB.annexes_of(p, r, dict(geo, openings=moved), cfg) == []


RECESS = [(0, 40), (150, 40), (150, 0), (350, 0), (350, 40), (500, 40), (500, 440), (0, 440)]


def recess_flat():
    return result(panel('p0', [room('r1', 'living', RECESS, name='Lounge')], [op('window', (500, 240), 120), op('door', (100, 440), 90)]))


def test_recess_portal_and_annex_on_page_old_box_stays_valid():
    """T-20261112-96/3 (Codex В1 «д»): стык ядра с углублением — портал на странице (стык частей одной комнаты: `junction`, без
    наличника) и пристройка в 3D без своих проёмов. Коробка, собранная раньше (на месте портала — стена), сверяется с ядром как
    прежде (`_core_of`) и пристройки углубления не получает — иначе за стеной висела бы пустая ниша."""
    res = recess_flat()
    geo = build(res)['rooms_geo']['living']
    assert (geo['w'], geo['d']) == (500, 400)
    portal = [o for o in geo['openings'] if o['kind'] == 'opening']
    assert [(o['wall'], o['offset_cm'], o['width_cm'], o.get('junction')) for o in portal] == [('south', 150, 200, True)]
    assert not any(k.startswith('_') for o in geo['openings'] for k in o)
    (a,) = geo['annexes']
    assert (a['x'], a['y'], a['w'], a['d']) == (150, -40, 200, 40)
    assert [(o['kind'], o['wall'], o.get('junction')) for o in a['openings']] == [('opening', 'north', True)]
    p, r = res['panels'][0], res['panels'][0]['rooms'][0]
    cfg = TB.TR.rules()
    new = TB.core_geometry(p, r, cfg)
    assert TB._core_of(p, r, new, cfg)[0]['residues'][0]['kind'] == 'recess'
    old = dict(new, openings=[o for o in new['openings'] if o['kind'] != 'opening'])
    got = TB._core_of(p, r, old, cfg)
    assert got is not None and not [x for x in got[0]['residues'] if x['kind'] == 'recess']
    assert TB.annexes_of(p, r, old, cfg) == []


SLANT = [(0, 0), (600, 0), (600, 500), (0, 250)]        # одна косая стена (под ~22°), остальные прямые


def slant_flat():
    return result(panel('p0', [room('r1', 'living', SLANT, name='Lounge', area=22.5)],
                        [op('window', (300, 0), 120, True), op('door', (300, 375), 90)]))


def _geo_with(res, cfg):
    p, r = res['panels'][0], res['panels'][0]['rooms'][0]
    geo = dict(TB.core_geometry(p, r, cfg))
    ax = TB.with_poly(p, r, geo, cfg, [])
    return geo, ax


def test_slanted_room_gets_poly_and_edge_openings_core_keeps_solver_box():
    """А2: комната с косой стеной — в коробке контур `poly` и проёмы на рёбрах `poly_openings`; ядро `w`×`d` остаётся для решателя;
    проёмы ядра, не лежащие на контуре, убраны (их место заняли проёмы рёбер), остальные читают прежние потребители."""
    cfg = TB.TR.rules()
    geo, ax = _geo_with(slant_flat(), cfg)
    assert len(geo['poly']) >= 4 and geo['w'] > 0 and geo['d'] > 0
    kinds = sorted(o['kind'] for o in geo['poly_openings'])
    assert kinds == ['door', 'window']
    assert all(0 <= o['edge'] < len(geo['poly']) for o in geo['poly_openings'])
    assert not any(o['kind'] == 'door' for o in geo['openings'])          # дверь стоит на косом ребре, не на стороне ядра
    assert ax == []


def test_dropped_poly_opening_is_flagged_not_silent(monkeypatch):
    """Проём, не вставший на ребро контура, не пропадает молча: номера — в `poly_dropped` коробки, флаг `opening_dropped` — в бандле
    (владелец через директора, ❓29); без потерь — ни ключа, ни флага."""
    cfg = TB.TR.rules()
    res = slant_flat()
    geo, _ = _geo_with(res, cfg)
    assert 'poly_dropped' not in geo and 'opening_dropped' not in build(res)['trial']['flags']
    real = TB.TR.poly_openings
    monkeypatch.setattr(TB.TR, 'poly_openings', lambda fr, ring, ours, c: (real(fr, ring, ours, c)[0], [7]))
    geo, _ = _geo_with(res, cfg)
    assert geo['poly_dropped'] == [7] and 'poly_dropped' in TB.POLY_KEYS
    d = build(res)
    assert 'opening_dropped' in d['trial']['flags'] and d['rooms_geo']['living']['poly_dropped'] == [7]


def test_poly_switch_off_and_straight_room_are_byte_identical():
    """−контроль: выключатель `poly.enabled=false` и прямая комната — коробка без `poly`/`poly_openings`, `openings` и `ax` как были."""
    cfg = TB.TR.rules()
    off = dict(cfg, poly=dict(cfg['poly'], enabled=False))
    geo, ax = _geo_with(slant_flat(), off)
    assert 'poly' not in geo and 'poly_openings' not in geo
    res = simple()
    p, r = res['panels'][0], res['panels'][0]['rooms'][0]
    plain = dict(TB.core_geometry(p, r, cfg))
    before = json.dumps(plain, sort_keys=True)
    ax0 = [{'x': 1}]
    assert TB.with_poly(p, r, plain, cfg, ax0) is ax0
    assert json.dumps(plain, sort_keys=True) == before


def balcony(y0=-190, y1=-30, x0=100, x1=400):
    b = room('o1', 'other', [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], name='Balcony', area=4.8)
    b['flags'] = ['outdoor', 'outdoor_outline']
    return b


def test_balcony_behind_outer_wall_goes_into_room_3d():
    """T-20261111-20/2 (владелец TG 1624: «все элементы, как на плане»): балкон за наружной стеной (30 см) — пристройка `outdoor` комнаты
    в её 3D: плита вплотную к стене (толщина стены снята), координаты — от угла ядра, `wall` — сторона комнаты; в список обставляемых
    комнат он не идёт (`apartment_rooms[].outdoor`, вида other)."""
    res = result(panel('p0', [room('r1', 'living', name='Lounge'), balcony()], [WINDOW, DOOR]))
    data = build(res)
    out = [a for a in data['rooms_geo']['living'].get('annexes') or [] if a.get('outdoor')]
    assert out == [{'x': 100, 'y': -160, 'w': 300, 'd': 160, 'outdoor': True, 'wall': 'south', 'openings': []}]
    assert set(data['rooms_geo']) == {'living'}                    # у балкона своей 3D-комнаты нет
    (e,) = [r for r in data['apartment_rooms'] if r.get('outdoor')]
    assert e['kind'] == 'other' and not [v for v in data['variants'] if v.get('room_id') == e['id']]


@pytest.mark.parametrize('b', [balcony(-300, -150), balcony(x0=460, x1=700)])
def test_balcony_far_or_beside_is_not_this_rooms(b):
    """Дальше толщины стены (`OUTDOOR_GAP_MAX_CM`) или с общей стороной меньше `OUTDOOR_OVERLAP_MIN_CM` — не балкон этой комнаты."""
    p = panel('p0', [room('r1', 'living', name='Lounge'), b], [WINDOW, DOOR])
    cfg = TB.TR.rules()
    geo = TB.core_geometry(p, p['rooms'][0], cfg)
    assert TB.outdoor_of(p, p['rooms'][0], geo, cfg) == []


def test_scene_core_and_junctions_for_page():
    res = simple()
    scene = scene_for(res)
    scene['core'].update(w=450.0, d=380.0)
    geo = build(res, scene)['rooms_geo']['living']
    assert (geo['w'], geo['d']) == (450, 380) and geo['radiators'] == []
    kinds = {(o['wall'], o['kind']) for o in geo['openings']}
    assert ('north', 'opening') in kinds and ('east', 'door') in kinds and not any(k.startswith('_') for o in geo['openings'] for k in o)
    assert next(o for o in geo['openings'] if o['kind'] == 'opening').get('swing_cm') is None


def test_scene_furnishes_one_living_other_stops_spinning():
    p = panel('p0', [room('r1', 'living', area=30), room('r2', 'living', area=10)], [WINDOW, DOOR])
    res = result(p)
    res['panels'][0]['rooms'][1]['contour'] = [[1000, 0], [1400, 0], [1400, 300], [1000, 300]]
    res['panels'][0]['rooms'][1]['bbox'] = {'x': 1000, 'y': 0, 'w': 400, 'd': 300}
    res['panels'][0]['openings'] = [WINDOW, DOOR, op('window', (1200, 0), 100), op('door', (1400, 150), 90)]
    d = build(res, scene_for(res))
    other = [v for v in d['variants'] if v['room_id'] == 'living-2'][0]
    assert other['pending'] is False and other['furniture_state'] == 'failed' and other['items'] == []
    state, code, text = _outcomes(d)['living-2']
    assert (state, code) == ('refused', 'one_living_furnished') and text


@pytest.mark.parametrize('status', ['refused', 'failed'])
def test_scene_without_furniture_keeps_room_and_says_why(status):
    res = simple()
    scene = {'trial_id': JOB, 'status': status, 'flags': [], 'problems': [{'code': 'solver_failed'}], 'room': None}
    if status == 'refused':
        scene['refusal'] = {'code': 'living_core_small', 'detail': 'не влезает'}
    d = build(res, scene)
    v = d['variants'][0]
    assert v['pending'] is False and v['furniture_state'] == 'failed' and v['items'] == [] and v['room_id'] == 'living'
    assert v['furniture_problem']['code'] == ('living_core_small' if status == 'refused' else 'solver_failed')
    assert d['trial']['furniture'] == 'failed'


def test_scene_no_products_leaves_room_empty_with_owner_text():
    """`trial_demo` 09.11: ни один стиль не встал — статус `no_products` (с отказом или без): комната пустая, текст «нет товаров»."""
    res = simple()
    for refusal in (None, {'code': 'living_core_small', 'detail': 'не влезает'}):
        scene = {**scene_for(res, status='no_products'), 'problems': [{'code': 'solver_failed'}]}
        if refusal:
            scene['refusal'] = refusal
        d = build(res, scene)
        assert [v['furniture_state'] for v in d['variants']] == ['failed'] and d['variants'][0]['items'] == []
        state, code, text = _outcomes(d)['living']
        assert state == 'refused' and code == (refusal or {}).get('code', 'no_products') and text.startswith('Нет подходящих товаров')
        assert d['trial']['furniture'] == 'failed' and d['trial']['complete'] is True
        # итог мебели версии (совет 104 § 1): ни одна цель не встала — `none` с причиной, страница пишет «Мебель не получилось расставить»
        fo = d['trial']['furniture_outcome']
        assert (fo['state'], fo['total'], fo['ready']) == ('none', 1, 0) and fo['refused'][0]['room'] == 'living'
        assert fo['refused'][0]['code'] == (refusal or {}).get('code', 'no_products')
    with pytest.raises(TB.BundleRefused, match='scene_mismatch'):     # подбор не дошёл до конца — сборщик такую сцену не берёт
        build(res, {**scene_for(res), 'status': 'pending'})


def test_scene_no_space_is_not_no_products():
    """T-20261110-09: товары были, места под диван и ТВ нет (MEDIA_MISSING / route_blocked по всем стилям) — свой код и текст;
    две двери и больше — «проходная». Сцена старой сборки (код исхода `layout_failed`) пересчитывается по правилу `trial_demo`."""
    res = simple()
    probs = [{'code': 'layout_failed', 'geometry': 0, 'why': 'MEDIA_MISSING'},
             {'code': 'style_rejected', 'style': 'лофт', 'why': ['route_blocked'], 'geometry': 1}]
    cases = ((2, 'no_space_walkthrough', 'Проходная комната — не нашлось места под диван и ТВ.',
              'Walk-through room — no space for a sofa and TV.'),
             (1, 'no_space', 'Не нашлось места под диван и ТВ.', 'No space for a sofa and TV.'))
    for entries, code, ru, en in cases:
        scene = {**scene_for(res, status='no_products'), 'problems': probs, 'entries': entries,
                 'outcome': {'state': 'no_products', 'code': 'layout_failed'}}
        d = build(res, scene)
        assert [v['furniture_state'] for v in d['variants']] == ['failed'] and d['variants'][0]['items'] == []
        room = next(r for r in d['apartment_rooms'] if r['id'] == 'living')
        assert (room['furniture_state'], room['furniture_code'], room['furniture_outcome']) == ('refused', code, code)
        assert (room['furniture_text'], room['furniture_text_en']) == (ru, en)
        assert d['trial']['furniture'] == 'failed' and d['trial']['complete'] is True
    # сбой прогона солвера — не «места нет»: прежний текст «нет товаров»
    crash = {**scene_for(res, status='no_products'), 'problems': [{'code': 'layout_failed', 'why': 'solver_error'}], 'entries': 2}
    assert _outcomes(build(res, crash))['living'][2].startswith('Нет подходящих товаров')


def test_scene_rows_of_new_format_keep_checked_model_and_colour():
    """Строка `trial_demo.public_row`: `msid` уже проверен (null — годной модели нет), по `sid` модель семьи не выводится; цвет — свой."""
    res = simple()
    scene = scene_for(res)
    for v in scene['variants']:
        for r in v['items']:
            for k in ('name', 'url', 'img', 'price', 'mid', 'eid'):
                r.pop(k)
            r.update(msid=None, mesh='none', name_en='Kirmas corner sofa, terracotta velour', colour_en='terracotta velour')
    it = build(res, scene)['variants'][0]['items'][0]
    assert it['sku']['msid'] is None and it['sku']['colour_en'] == 'terracotta velour' and it['sku']['name_en'] == 'Sofa · 200×90 cm'
    assert it['sku']['colour_ru'] == 'терракотовый велюр'
    scene['variants'][0]['items'][0].update(msid='112923_1', colour_en='Kirmas velour')        # чужое слово в цвете — цвет пустой
    it = build(res, scene)['variants'][0]['items'][0]
    assert it['sku']['msid'] == '112923_1' and it['sku']['colour_en'] == ''


def test_scene_of_another_job_or_room_refused():
    res = simple()
    with pytest.raises(TB.BundleRefused, match='scene_mismatch'):
        build(res, {**scene_for(res), 'trial_id': 'other'})
    wrong = scene_for(res)
    wrong['room'] = {'id': 'r9', 'panel': 'p0'}
    with pytest.raises(TB.BundleRefused, match='scene_mismatch'):
        build(res, wrong)
    wrong = scene_for(res)
    wrong.pop('core')
    with pytest.raises(TB.BundleRefused, match='scene_mismatch'):
        build(res, wrong)


@pytest.mark.parametrize('job', ['', '../x', 'a b'])
def test_bad_job_id_refused(job):
    with pytest.raises(TB.BundleRefused, match='bad_job_id'):
        TB.build(job, simple(), ctx=CTX)


def test_bad_result_refused():
    with pytest.raises(TB.BundleRefused, match='bad_result'):
        build({**simple(), 'units': 'm'})


def test_style_ids_match_live_demo():
    src = open(os.path.join(HERE, '..', 'flat215_demo.py'), encoding='utf-8').read()
    node = next(n for n in ast.parse(src).body if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == 'STYLE_IDS')
    assert ast.literal_eval(node.value) == TB.STYLE_IDS


def test_output_is_valid_json_with_no_shapely_leftovers():
    res = simple()
    json.dumps(build(res), ensure_ascii=False)
    json.dumps(build(res, scene_for(res)), ensure_ascii=False)


# ───────── третья проверка советника и владелец 09.11: опрос, очистка, «не обставляется», пустая комната с текстом ─────────

def test_quiz_rule_goes_into_bundle_and_live_rule_is_bilingual():
    assert build(simple())['quiz'] == QUIZ
    live = TB.quiz_rule()
    assert live['questions'] and all(q.get('ru') and q.get('en') for q in live['questions'])
    with pytest.raises(TB.BundleRefused, match='quiz_missing'):
        TB.build(JOB, simple(), ctx={**CTX, 'quiz': {'questions': []}})


def _walk_keys(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k
            yield from _walk_keys(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk_keys(v)


def test_no_shop_names_links_or_prices_anywhere():
    res = simple()
    scene = scene_for(res)
    for sv in scene['variants']:
        for r in sv['items']:
            r.update(name='Диван угловой Бергамо Hoff', shop='hoff', brand='Hoff')
    d = build(res, scene)
    text = json.dumps(d, ensure_ascii=False).lower()
    assert 'бергамо' not in text and 'hoff' not in text and 'shop.example' not in text and 'img.example' not in text
    assert not set(_walk_keys(d)) & TB.BANNED_KEYS
    for v in d['variants']:
        for it in v['items']:
            assert set(it) <= TB.ITEM_KEYS and set(it['sku']) <= TB.SKU_KEYS | {TB.PID_KEY}
    for rows in d['feeds'].values():
        assert all(set(r) <= TB.FEED_KEYS for r in rows)


def test_output_check_catches_leaks():
    with pytest.raises(TB.BundleRefused, match='shop_leak'):
        TB.assert_public({'a': [{'url': 'x'}]}, [])
    with pytest.raises(TB.BundleRefused, match='shop_leak'):
        TB.assert_public({'a': 'см. https://divan.ru/x'}, [])
    with pytest.raises(TB.BundleRefused, match='shop_leak'):
        TB.assert_public({'a': {'name': 'Диван Бергамо угловой'}}, ['диван бергамо угловой'])
    TB.assert_public({'a': {'name': 'Диван', 'name_en': 'Sofa'}}, ['диван бергамо угловой'])


def test_colour_en_only_dictionary_words():
    assert TB.colour_en(None, 'диван') == '' and TB.colour_en('Диван Викс', 'диван') == ''
    c = TB.colour_en('Диван прямой Викс Рогожка Серый', 'диван')
    assert c and not TB._CYR.search(c) and 'viks' not in c.lower()


# ───────── имена предметов уникальны (T-20261109-35/3): страница узнаёт товар по `sku.name` ─────────

def _names_unique(d):
    """В туре: одно имя — один товар (роль, модель, размер); у одного товара — одно имя (во всех стилях и в ленте)."""
    by_name, by_key = {}, {}
    for v in d['variants']:
        for it in v['items']:
            s = it['sku']
            key = (TB._base_role(it['role']), s.get('msid'), s.get('w'), s.get('d'), s.get('sleep_w'))
            assert by_name.setdefault(s['name'], key) == key, f"одно имя у двух товаров: {s['name']}"
            assert by_key.setdefault(key, (s['name'], s['name_en'])) == (s['name'], s['name_en'])
            en_key = by_name.setdefault('en:' + s['name_en'], key)
            assert en_key == key, f"одно английское имя у двух товаров: {s['name_en']}"
    for role, rows in d['feeds'].items():
        names = [p['name'] for p in rows]
        assert len(names) == len(set(names)) and all(n in by_name for n in names), role
    return by_name


def test_item_names_unique_two_equal_sofas_get_suffix():
    """Два разных дивана одного размера (сценарий «Заменить» сломана): « · 2»; тот же диван в другом стиле — то же имя."""
    res = simple()
    scene = scene_for(res)
    a, b = scene['variants'][0], scene['variants'][2]
    b['items'][0] = {**b['items'][0], 'sid': '9_9'}                        # другой товар того же размера
    a['items'].append({**a['items'][0], 'role': 'диван 2', 'sid': '8_8', 'x': 100.0})   # и третий — в том же стиле
    d = build(res, scene)
    names = _names_unique(d)
    sofas = sorted(n for n in names if not n.startswith('en:') and n.startswith('Диван'))
    assert sofas == ['Диван · 200×90 см', 'Диван · 200×90 см · 2', 'Диван · 200×90 см · 3']
    assert sorted(n[3:] for n in names if n.startswith('en:Sofa')) == ['Sofa · 200×90 cm', 'Sofa · 200×90 cm · 2', 'Sofa · 200×90 cm · 3']
    assert len(d['feeds']['диван']) == 3
    # стулья (`стул`/`стул 2`) — один товар: одно имя без суффикса
    chairs = {it['sku']['name'] for v in d['variants'] for it in v['items'] if it['role'].startswith('стул')}
    assert chairs == {'Стул · 40×40 см'}


def test_item_names_unique_on_fixtures_and_rebuild_does_not_double():
    flat = flat_with_bedrooms()
    parts = [bedroom_part(), bedroom_part('bedroom-2')]
    parts[1]['variants'][0]['items'][0]['sku'].update(msid='m-bed-2')      # другая кровать того же размера в другой спальне
    d = TB.build(JOB, flat, scene_for(flat), ctx=CTX, parts=parts)
    names = _names_unique(d)
    assert {'Кровать 160 см · 170×210 см', 'Кровать 160 см · 170×210 см · 2'} <= set(names)
    # лента спальни — под ключом комнаты, как ищет страница (`roomKeysOf`); гостиной — голая роль
    assert [p['msid'] for p in d['feeds']['bedroom-1:кровать']] == ['m-bed'] and [p['msid'] for p in d['feeds']['bedroom-2:кровать']] == ['m-bed-2']
    assert 'кровать' not in d['feeds'] and 'диван' in d['feeds'] and d['sofa_feed'] == d['feeds']['диван']
    for fx in ('empty', 'furnished', 'rooms'):
        _names_unique(json.load(open(os.path.join(HERE, '..', '..', '..', 'tests', 'fixtures', 'trial-bundle.sample.json')))[fx])
    # пересборка «Обустроить» берёт куски с уже готовыми именами — размер не удваивается
    again = [{**p, 'variants': [{**v, 'items': [dict(it, sku=dict(it['sku'])) for it in v['items']]} for v in p['variants']]} for p in parts]
    for p, v in zip(again, [x for x in d['variants'] if x['room_id'].startswith('bedroom')]):
        p['variants'][0]['items'][0]['sku']['name'] = v['items'][0]['sku']['name']
    d2 = TB.build(JOB, flat, scene_for(flat), ctx=CTX, parts=again)
    assert sorted(_names_unique(d2)) == sorted(names)


def test_item_without_size_keeps_role_name_and_unique_suffix():
    res = simple()
    scene = scene_for(res)
    for k, sid in enumerate(('1_1', '2_2')):
        scene['variants'][0]['items'].append({**scene['variants'][0]['items'][0], 'role': 'торшер' if k == 0 else 'торшер 2', 'sid': sid,
                                              'w': None, 'd': None, 'corner': False})
    d = build(res, scene)
    lamps = [it['sku']['name'] for it in d['variants'][0]['items'] if it['role'].startswith('торшер')]
    assert lamps == ['Торшер', 'Торшер · 2']


@pytest.mark.parametrize('colour,item,want', [
    ('grey woven fabric', 'Диван', 'серая рогожка'), ('mint velour', 'Кровать', 'мятный велюр'), ('white', 'ТВ-тумба', 'белая'),
    ('white', 'Кресло', 'белое'), ('blue', 'Прикроватная тумба', 'синяя'), ('grey', 'Кровать', 'серая'),
    ('dark beige ceramic/walnut', 'Столик', 'темно-бежевая керамика/орех'), ('beige/black velour', 'Стул', 'бежевый/чёрный велюр'),
    ('black/natural', 'Обеденный стол', 'чёрный/натуральный'), ('graphite bouclé', 'Диван', 'графитовое букле'),
    ('Diamond latte', 'ТВ-тумба', 'ромб латте'), ('Kirmas velour', 'Диван', ''), ('', 'Диван', ''), (None, 'Диван', ''),
])
def test_colour_ru_from_colour_en_agrees_in_gender(colour, item, want):
    assert TB.colour_ru(colour, item) == want


def bedroom_part(rid='bedroom-1', state='ready', code=None, with_items=True):
    """Кусок как `trial_bedroom.bundle_parts`: магазинное имя и ссылка нарочно — сборка обязана их снять."""
    items = [{'role': 'кровать', 'x': 200, 'y': 150, 'rot': 0, 'w': 170, 'd': 210, 'h': 100, 'dims_src': 'catalog', 'corner': False,
              'corner_left': False, 'section': None, 'url': 'https://shop.example/bed',
              'sku': {'name': 'Кровать Люкс Hoff', 'msid': 'm-bed', 'w': 170, 'd': 210, 'h': 100, 'sleep_w': 160, 'img': '//x.example/b.jpg'}}]
    geo = {'w': 400, 'd': 350, 'title': 'Bedroom 12.0 m²', 'openings': [], 'radiators': []}
    out = {'rooms_geo': {rid: geo} if with_items else {},
           'apartment_rooms': [{'id': rid, 'kind': 'bedroom', 'furniture_state': state, 'furniture_code': code, 'furniture_text': 'x'}],
           'variants': [{'id': f'{rid}-scandi', 'room_id': rid, 'style': 'сканди', 'style_id': 'scandi', 'title': 'Сканди', 'items': items,
                         'pending': False, 'furniture_state': 'ready'}] if with_items else []}
    return out


def flat_with_bedrooms():
    far = [(600, 0), (1000, 0), (1000, 350), (600, 350)]
    far2 = [(1100, 0), (1500, 0), (1500, 350), (1100, 350)]
    kit = [(0, 500), (300, 500), (300, 700), (0, 700)]
    rooms = [room('r1', 'living', name='Lounge'), room('b1', 'bedroom', far, name='Bedroom 1', area=14),
             room('b2', 'bedroom', far2, name='Bedroom 2', area=14), room('k1', 'kitchen', kit, name='Kitchen', area=6),
             room('h1', 'hall', kit, name='Hall', area=6)]
    ops = [WINDOW, DOOR, op('window', (800, 0), 120), op('door', (1000, 175), 90), op('window', (1300, 0), 120), op('door', (1500, 175), 90)]
    return result(panel('p0', rooms, ops))


def test_bedrooms_pending_until_their_stage_then_ready_or_empty_with_owner_text():
    res = flat_with_bedrooms()
    d = build(res)
    o = _outcomes(d)
    assert o['bedroom-1'] == ('pending', None, None) and o['bedroom-2'][0] == 'pending' and d['trial']['complete'] is False
    assert {v['room_id'] for v in d['variants'] if v['pending']} == {'living', 'bedroom-1', 'bedroom-2'}
    assert o['kitchen-1'][:2] == ('not_furnished', 'room_kind_not_furnished') and o['hall-1'][0] == 'not_furnished'
    # стадия спален: первая обставлена, во второй нет подходящих товаров — пустая комната с текстом владельца, остальные обставлены
    d = TB.build(JOB, res, scene_for(res), ctx=CTX, parts=[bedroom_part(), bedroom_part('bedroom-2', 'refused', 'no_products', False)])
    o = _outcomes(d)
    by = {r['id']: r for r in d['apartment_rooms']}
    assert o['living'][0] == 'ready' and o['bedroom-1'][0] == 'ready' and by['bedroom-1']['furniture_outcome'] == 'furnished'
    assert o['bedroom-2'] == ('refused', 'no_products', 'Нет подходящих товаров согласно действующим шаблонам.')
    assert by['bedroom-2']['furniture_outcome'] == 'no_products'
    assert by['bedroom-2']['furniture_text_en'] == 'No suitable products under the current templates.'
    empty = [v for v in d['variants'] if v['room_id'] == 'bedroom-2']
    assert len(empty) == 1 and empty[0]['items'] == [] and empty[0]['furniture_state'] == 'failed' and 'bedroom-2' in d['rooms_geo']
    assert by['kitchen-1']['furniture_outcome'] == 'not_furnished' and by['kitchen-1']['furniture_text_en']
    assert d['trial']['complete'] is True
    bed = next(v for v in d['variants'] if v['room_id'] == 'bedroom-1')['items'][0]
    assert bed['sku'] == {'name': 'Кровать 160 см · 170×210 см', 'name_en': 'Bed 160 cm · 170×210 cm', 'msid': 'm-bed', 'w': 170, 'd': 210,
                          'h': 100, 'sleep_w': 160}
    assert 'url' not in bed and 'hoff' not in json.dumps(d, ensure_ascii=False).lower()


def test_bedroom_box_carries_kind_for_camera_rules_living_box_as_demo():
    """T-20261110-16/3: правила ракурсов берут зону по `kind` коробки (`index.html:camZ`); без него спальня снималась по правилам
    гостиной (точка 1 — угол без мебели). У спальни вид в коробке есть, у гостиной поля нет — как у /demo."""
    res = flat_with_bedrooms()
    for d in (build(res), TB.build(JOB, res, scene_for(res), ctx=CTX, parts=[bedroom_part(), bedroom_part('bedroom-2', 'refused', 'no_products', False)])):
        g = d['rooms_geo']
        assert g['bedroom-1']['kind'] == 'bedroom' and g['bedroom-2']['kind'] == 'bedroom'
        assert 'kind' not in g['living'] and 'kind' not in d['room']


def test_bedroom_without_entry_says_no_door_not_unread():
    """T-20261110-11: у спальни на плане нет входа (`no_entry`) — свой исход и текст «не нашли вход», а не «не разобрана»;
    прочие причины «не разобрана» (`contour_distorted` …) — как были."""
    res = flat_with_bedrooms()
    d = TB.build(JOB, res, scene_for(res), ctx=CTX, parts=[bedroom_part(), bedroom_part('bedroom-2', 'refused', 'no_entry', False)])
    by = {r['id']: r for r in d['apartment_rooms']}
    b2 = by['bedroom-2']
    assert (b2['furniture_state'], b2['furniture_code'], b2['furniture_outcome']) == ('refused', 'no_entry', 'no_entry')
    assert (b2['furniture_text'], b2['furniture_text_en']) == ('Не нашли вход в комнату на плане.', 'We couldn’t find a door into this room.')
    assert [v['items'] for v in d['variants'] if v['room_id'] == 'bedroom-2'] == [[]]
    d = TB.build(JOB, res, scene_for(res), ctx=CTX, parts=[bedroom_part(), bedroom_part('bedroom-2', 'refused', 'contour_distorted', False)])
    b2 = {r['id']: r for r in d['apartment_rooms']}['bedroom-2']
    assert b2['furniture_outcome'] == 'not_readable' and b2['furniture_text'].startswith('Не удалось надёжно построить')


def test_size_flag_room_awaits_check_not_furnished_and_does_not_hold_done():
    """TG 531: «размер не сошёлся» (`dims_mismatch`) — гостиная/спальня ждёт проверки: без мебели, с текстом на обоих языках;
    `complete` не держит; снятая проверка (`release`) — комната снова в обычном пути."""
    flat = flat_with_bedrooms()
    for r in flat['panels'][0]['rooms']:
        if r['id'] in ('r1', 'b1'):
            r['flags'] = ['dims_mismatch']
    d = TB.build(JOB, flat, None, ctx=CTX, parts=[bedroom_part(), bedroom_part('bedroom-2', 'refused', 'no_products', False)])
    rooms = {r['id']: r for r in d['apartment_rooms']}
    for rid in ('living', 'bedroom-1'):
        r = rooms[rid]
        assert (r['furniture_state'], r['furniture_outcome'], r['furniture_code']) == ('awaiting_check', 'size_unverified', 'dims_mismatch')
        assert r['furniture_text'].startswith('Размер может быть неточным') and r['furniture_text_en'].startswith('Size may be approximate')
        v = next(v for v in d['variants'] if v['room_id'] == rid)
        assert v['items'] == [] and v['pending'] is False and v['furniture_state'] == 'awaiting_check'
    assert rooms['bedroom-2']['furniture_state'] == 'refused' and d['trial']['complete'] is True
    # агент проверил размер: гостиная снова ждёт мебель, спальня берёт свой кусок
    d = TB.build(JOB, flat, None, ctx=CTX, parts=[bedroom_part()], release=['living', 'bedroom-1'])
    rooms = {r['id']: r['furniture_state'] for r in d['apartment_rooms']}
    assert rooms['living'] == 'pending' and rooms['bedroom-1'] == 'ready' and d['trial']['complete'] is False
    # гостиную обставили по запросу (готовая сцена) — показываем мебель, флаг не мешает
    d = TB.build(JOB, flat, scene_for(flat), ctx=CTX, parts=[bedroom_part()], release=['bedroom-1'])
    assert {r['id']: r['furniture_state'] for r in d['apartment_rooms']}['living'] == 'ready'


def test_scale_unverified_whole_flat_awaits_check_by_switch(monkeypatch):
    """TG 533: масштаб ВСЕЙ квартиры не подтверждён — все гостиные и спальни ждут проверки; переключатель — одна константа."""
    flat = flat_with_bedrooms()
    flat['scale']['status'] = 'not_verified'
    d = TB.build(JOB, flat, None, ctx=CTX)
    got = {r['id']: (r['furniture_state'], r['furniture_code']) for r in d['apartment_rooms'] if r['kind'] in ('living', 'bedroom')}
    assert got and set(got.values()) == {('awaiting_check', 'scale_unverified')} and d['trial']['complete'] is True
    monkeypatch.setattr(TB, 'SCALE_UNVERIFIED_AWAITS_CHECK', False)
    d = TB.build(JOB, flat, None, ctx=CTX)
    assert {r['furniture_state'] for r in d['apartment_rooms'] if r['kind'] in ('living', 'bedroom')} == {'pending'}


def test_core_refused_at_unverified_scale_awaits_check_like_built_rooms(monkeypatch):
    """T-20261110-29: при неподтверждённом масштабе ядро спальни/гостиной не построилось (угаданный масштаб сжал комнату до 3 м² →
    `no_core`) — исход тот же, что у построенных: ждёт проверки (`size_unverified`, «Обустроить»), не «не разобрана». Коробки нет —
    варианта нет. Масштаб подтверждён — честный отказ, как раньше."""
    flat = flat_with_bedrooms()
    flat['scale']['status'] = 'not_verified'
    real = TB.core_geometry

    def cg(p, r, cfg):
        if r['id'] in ('b2', 'r1'):
            raise TB.TR.Refusal('no_core')
        return real(p, r, cfg)
    monkeypatch.setattr(TB, 'core_geometry', cg)
    d = TB.build(JOB, flat, None, ctx=CTX)
    rooms = {r['id']: r for r in d['apartment_rooms']}
    liv = next(r['id'] for r in d['apartment_rooms'] if r['kind'] == 'living')
    for rid in (liv, 'bedroom-1', 'bedroom-2'):
        r = rooms[rid]
        assert (r['furniture_state'], r['furniture_outcome'], r['furniture_code']) == ('awaiting_check', 'size_unverified', 'scale_unverified')
    assert {v['room_id'] for v in d['variants']} == {'bedroom-1'} and d['trial']['complete'] is True
    flat['scale']['status'] = 'listing'
    d = TB.build(JOB, flat, None, ctx=CTX)
    b2 = {r['id']: r for r in d['apartment_rooms']}['bedroom-2']
    assert (b2['furniture_state'], b2['furniture_outcome'], b2['furniture_code']) == ('refused', 'not_readable', 'no_core')


def test_scale_from_total_area_furnishes_with_soft_note():
    """T-26: масштаб по общей площади (`area`) — комнаты обставляются как обычно, на плане мягкая пометка ru/en; у прочих — без неё."""
    flat = flat_with_bedrooms()
    flat['scale']['status'] = 'area'
    d = TB.build(JOB, flat, None, ctx=CTX)
    assert {r['furniture_state'] for r in d['apartment_rooms'] if r['kind'] in ('living', 'bedroom')} == {'pending'}
    assert d['trial']['scale'] == 'area' and set(d['trial']['scale_note']) == {'ru', 'en'}
    assert 'примерн' in d['trial']['scale_note']['ru'] and 'approximate' in d['trial']['scale_note']['en']
    assert 'scale_note' not in build(simple())['trial']


def test_approx_consent_room_released_and_marked():
    """Р1 «Обустроить»: флаг `approx_consent` в результате (ставит пересборка) снимает проверку как `release`; запись комнаты несёт
    `approx_consent: true` (страница — «размеры примерные»); прочие комнаты ждут проверки, `scale` остаётся `not_verified`."""
    flat = flat_with_bedrooms()
    flat['scale']['status'] = 'not_verified'
    b1 = next(r for r in flat['panels'][0]['rooms'] if r['id'] == 'b1')
    b1['flags'] = ['approx_consent']
    d = TB.build(JOB, flat, None, ctx=CTX, parts=[bedroom_part()])
    rooms = {r['id']: r for r in d['apartment_rooms']}
    assert rooms['bedroom-1']['furniture_state'] == 'ready' and rooms['bedroom-1']['approx_consent'] is True
    assert rooms['living']['furniture_state'] == 'awaiting_check' and 'approx_consent' not in rooms['living']
    assert d['trial']['scale'] == 'not_verified'
    # тот же флаг при подтверждённом масштабе — размеры не «примерные», метки нет
    flat['scale']['status'] = 'verified'
    d = TB.build(JOB, flat, None, ctx=CTX, parts=[bedroom_part()])
    assert all('approx_consent' not in r for r in d['apartment_rooms'])


def _photo(d):
    return {r['id']: r['photo_ok'] for r in d['apartment_rooms']}


@pytest.mark.parametrize('scale,want', [('verified', True), ('listing', True), ('area', False), ('not_verified', False)])
def test_photo_ok_only_for_furnished_living_and_bedroom_with_confirmed_scale(scale, want):
    """T-20261109-34, план agent-trial-08 § «Правило фото»: фото — только гостиной/спальне, обставленной (`ready`), при масштабе
    `verified`/`listing`. «Подбирается», «нет товаров», «не обставляется» (кухня, прихожая), `area` без сверки — нет."""
    flat = flat_with_bedrooms()
    flat['scale']['status'] = scale
    d = TB.build(JOB, flat, scene_for(flat), ctx=CTX, parts=[bedroom_part(), bedroom_part('bedroom-2', 'refused', 'no_products', False)],
                 release=['living', 'bedroom-1'] if scale == 'not_verified' else ())
    p = _photo(d)
    assert p['living'] is want and p['bedroom-1'] is want
    assert p['bedroom-2'] is False and p['kitchen-1'] is False and p['hall-1'] is False
    assert not any(_photo(build(flat)).values())                     # без сцены и кусков — всё «подбирается»: фото нет


def test_photo_ok_false_for_size_flag_and_approx_consent():
    """Флаг размера (`dims_mismatch`) — ждёт проверки, фото нет; «Обустроить как есть» (`approx_consent`) — мебель есть, фото нет."""
    flat = flat_with_bedrooms()
    flat['scale']['status'] = 'verified'
    b1 = next(r for r in flat['panels'][0]['rooms'] if r['id'] == 'b1')
    b1['flags'] = ['dims_mismatch']
    d = TB.build(JOB, flat, scene_for(flat), ctx=CTX, parts=[bedroom_part()])
    assert _photo(d)['bedroom-1'] is False and _photo(d)['living'] is True
    b1['flags'] = ['dims_mismatch', 'approx_consent']
    d = TB.build(JOB, flat, scene_for(flat), ctx=CTX, parts=[bedroom_part()])
    by = {r['id']: r for r in d['apartment_rooms']}
    assert by['bedroom-1']['furniture_state'] == 'ready' and by['bedroom-1']['approx_consent'] is True and by['bedroom-1']['photo_ok'] is False
    # гостиную обставили по запросу при флаге размера (готовая сцена): мебель показываем, фото — нет
    r1 = next(r for r in flat['panels'][0]['rooms'] if r['id'] == 'r1')
    r1['flags'] = ['dims_mismatch']
    d = TB.build(JOB, flat, scene_for(flat), ctx=CTX, parts=[bedroom_part()])
    assert {r['id']: r['furniture_state'] for r in d['apartment_rooms']}['living'] == 'ready' and _photo(d)['living'] is False


def _user_edit(res, src, w, d, name=''):
    """Правка комнаты тем же модулем, что у конвейера (`tools/floorplan/room_edits.py`, T-20261110-36)."""
    sys.path.insert(0, os.path.join(HERE, '..', '..', 'floorplan'))
    import room_edits
    pan = res['panels'][0]['id']
    return room_edits.apply(res, [{'panel': pan, 'srcId': src, 'anchor': {'x': 0, 'y': 0}, 'name': name, 'kind': '', 'wCm': w, 'dCm': d,
                                   'built': False}])[0]


def test_user_dims_photo_ok_without_confirmed_scale_and_no_size_check():
    """Размер спальни задал агент правкой (`user_dims`): проверки размера нет (обставляется сразу, без «примерно»), фото — можно даже
    при неподтверждённом масштабе квартиры и при флаге размера, который был у прочитанной комнаты."""
    flat = flat_with_bedrooms()
    flat['scale']['status'] = 'not_verified'
    b1 = next(r for r in flat['panels'][0]['rooms'] if r['id'] == 'b1')
    b1['flags'] = ['dims_mismatch']
    ed = _user_edit(flat, 'b1', 420, 330, 'Спальня у окна')
    d = TB.build(JOB, ed, scene_for(ed), ctx=CTX, parts=[bedroom_part()])
    by = {r['id']: r for r in d['apartment_rooms']}
    assert by['bedroom-1']['furniture_state'] == 'ready' and by['bedroom-1']['photo_ok'] is True and 'approx_consent' not in by['bedroom-1']
    assert by['bedroom-1']['edited'] is True and by['bedroom-1']['titleRu'].startswith('Спальня у окна')
    assert 'edited' not in by['living'] and by['living']['photo_ok'] is False          # гостиная — без правки, масштаб не подтверждён
    assert TB.size_check(ed, next(r for r in ed['panels'][0]['rooms'] if r['id'] == 'b1')) is None


def test_panels_keep_plan_geometry_and_carry_agent_size():
    """2D-план тура — как прочитан (стены и проёмы не двигаются): у правленой комнаты в `trial.panels` исходные охват и контур, размер
    агента — в `edited` (по нему окошко правки и сервер считают «сейчас»); площадь — новая."""
    flat = flat_with_bedrooms()
    ed = _user_edit(flat, 'b2', 450, 300)
    d = TB.build(JOB, ed, scene_for(ed), ctx=CTX, parts=[bedroom_part()])
    pr = {r['src_id']: r for r in d['trial']['panels'][0]['rooms']}
    src = next(r for r in flat['panels'][0]['rooms'] if r['id'] == 'b2')
    assert pr['b2']['bbox'] == src['bbox'] and pr['b2']['contour'] == src['contour'] and pr['b2']['edited'] == {'w': 450, 'd': 300}
    assert pr['b2']['areaM2'] == round(14 * 450 / 400 * 300 / 350, 2) and 'edited' not in pr['b1']


def test_panels_carry_area_approx_and_area_by():
    """Тур p4 (T-20261218-ploshchadi-pravka): сервер поделил общую площадь («из общей»), а в панель тура `area_by` не доходил — страница не брала общую и
    пересчитывала по масштабу. Теперь метки площади из итога доходят до комнат панели как есть; у комнат без меток полей нет."""
    flat = flat_with_bedrooms()
    b1 = next(r for r in flat['panels'][0]['rooms'] if r['id'] == 'b1')
    b1.update(area_approx=True, area_by='из общей')
    d = TB.build(JOB, flat, None, ctx=CTX, parts=[bedroom_part()])
    pr = {r['src_id']: r for r in d['trial']['panels'][0]['rooms']}
    assert pr['b1']['area_approx'] is True and pr['b1']['area_by'] == 'из общей'
    assert 'area_by' not in pr['b2'] and 'area_approx' not in pr['b2']


def test_edit_area_is_what_edit_window_promised():
    """«Спальня 1»: площадь показана по подписи листа (14,9; контур 11,29 — `area_label_off`), агент ввёл 3,58 × 3,64. С S3 плана
    try-redaktor-plana-01 (владелец TG 2366) площадь правленой комнаты = Ш × Д до сотых = 13,03 — то, что человек ввёл (прежде,
    T-20261112-28, — подпись × sx·sy = 16,23; окошко правки `index.html:tcfArea` переходит на Ш × Д в фазе 2 rab-14). Площадь контура
    тянется масштабом, сверка с подписью (флаги) не теряется."""
    flat = flat_with_bedrooms()
    b1 = next(r for r in flat['panels'][0]['rooms'] if r['id'] == 'b1')
    b1.update(bbox={**b1['bbox'], 'w': 328.4, 'd': 364.4}, areaM2=14.9, areaContourM2=11.29,
              flags=['area_label_off', 'area_from_label'])
    ed = _user_edit(flat, 'b1', 358, 364)
    r = next(x for x in ed['panels'][0]['rooms'] if x['id'] == 'b1')
    assert r['areaM2'] == round(3.58 * 3.64, 2) == 13.03                # Ш × Д до сотых (S3)
    assert r['areaContourM2'] == round(11.29 * (358 / 328.4) * (364 / 364.4), 2)
    assert {'area_label_off', 'area_from_label', 'user_dims'} <= set(r['flags']) and r['edited'] == {'w': 358, 'd': 364}
    d = TB.build(JOB, ed, scene_for(ed), ctx=CTX, parts=[bedroom_part()])
    assert next(x for x in d['trial']['panels'][0]['rooms'] if x['src_id'] == 'b1')['areaM2'] == 13.03


def test_parts_matched_by_source_room_and_foreign_room_refused():
    res = flat_with_bedrooms()
    part = bedroom_part('bedroom-7')
    part['apartment_rooms'][0].update(panel='p0', src_id='b2')
    d = TB.build(JOB, res, None, ctx=CTX, parts=[part])
    assert _outcomes(d)['bedroom-2'][0] == 'ready' and {v['room_id'] for v in d['variants'] if v['items']} == {'bedroom-2'}
    with pytest.raises(TB.BundleRefused, match='parts_mismatch'):
        TB.build(JOB, res, None, ctx=CTX, parts=[bedroom_part('bedroom-9')])
    with pytest.raises(TB.BundleRefused, match='parts_mismatch'):
        TB.build(JOB, res, None, ctx=CTX, parts=[bedroom_part('living')])


# ───────── язык (владелец TG 486–488, Codex lang п.2.1): контракт языково-нейтральный ─────────

@pytest.mark.parametrize('name,kind,ru,en', [
    ('Lounge', 'living', 'Гостиная', 'Lounge'), ('Bedroom 3', 'bedroom', 'Спальня 3', 'Bedroom 3'),
    ('BEDROOM 1', 'bedroom', 'Спальня 1', 'Bedroom 1'), ('Kitchen/Diner', 'kitchen', 'Кухня-столовая', 'Kitchen/Diner'), ('Lounge/Diner', 'living', 'Гостиная/столовая', 'Lounge/Diner'),
    ('WC #1', 'bathroom', 'Туалет 1', 'WC #1'), ('FIRST FLOOR LANDING', 'hall', 'First Floor Landing', 'First Floor Landing'),
    ('Lounge and Dining Room', 'living', 'Гостиная и столовая', 'Lounge and Dining Room'),
    ('Bedroom 2 / En-suite', 'bedroom', 'Спальня 2 / санузел при спальне', 'Bedroom 2 / En-suite'),
    ('Snug', 'living', 'Малая гостиная', 'Snug'), ('Den', 'living', 'Den', 'Den'), ('Лестница', 'other', 'Лестница', 'Staircase'), ('Bedroom', 'bedroom', 'Спальня', 'Bedroom'),
    ('Кухня-гостиная', 'living', 'Кухня-гостиная', 'Kitchen-living room'), ('Спальня 2', 'bedroom', 'Спальня 2', 'Bedroom 2'),
    ('Гостиная', 'living', 'Гостиная', 'Living room'), ('Санузел', 'bathroom', 'Санузел', 'Bathroom'),
    ('Кладовка у лестницы', 'other', 'Кладовка у лестницы', ''), ('Спальня №4', 'bedroom', 'Спальня №4', 'Bedroom 4'),
    ('', 'hall', '', ''), (None, 'bedroom', '', ''),
    # T-20261110-33 (тур aRQVC9): сокращения листа — по синонимам распознавания (`listing.alias_key`), не «Помещение»
    ('ES', 'bathroom', 'Санузел при спальне', 'Ensuite'), ('ST.', 'other', 'Кладовая', 'Store'),
    ('BATH ROOM', 'bathroom', 'Ванная', 'Bath Room'), ('Bed 2', 'bedroom', 'Спальня 2', 'Bedroom 2'),
    # имена итога Этажей с номером комнаты (директор router 30.11): EN — перевод того же имени с тем же номером; нейтральное — «Room N»
    ('Кухня 1', 'kitchen', 'Кухня 1', 'Kitchen 1'), ('Комната 2', 'bedroom', 'Комната 2', 'Room 2'), ('Комната 3', 'living', 'Комната 3', 'Room 3'),
    ('Помещение 1', 'other', 'Помещение 1', 'Room 1'), ('Прихожая 5', 'hall', 'Прихожая 5', 'Hall 5'), ('Санузел 4', 'bathroom', 'Санузел 4', 'Bathroom 4'),
    ('1 · Спальня 12', 'bedroom', '1 · Спальня 12', '1 · Bedroom 12'), ('Кухня 1 + Комната 2', 'living', 'Кухня 1 + Комната 2', 'Kitchen 1 + Room 2'),
])
def test_room_titles_both_languages(name, kind, ru, en):
    assert TB.room_titles(name, kind) == (ru, en)


@pytest.mark.parametrize('name,kind,ru,en', [
    ('FIRST FLOOR LANDING', 'hall', 'Прихожая', 'First Floor Landing'), ('Den', 'living', 'Гостиная', 'Den'),
    ('Кладовка у лестницы', 'other', 'Кладовка у лестницы', 'Room'), ('', 'hall', 'Прихожая', 'Hall'), (None, 'bedroom', 'Спальня', 'Bedroom'),
    ('Чулан 3', 'other', 'Чулан 3', 'Room 3'), ('Лестница', 'other', 'Лестница', 'Staircase'),
])
def test_room_titles_prezhnee_imya_po_vidu_pod_vyklyuchatelem(monkeypatch, tmp_path, name, kind, ru, en):
    """Выключатель `imya_tolko_nejroseti=false` (try-sovetnik-0569.json) — откат п.6: имя по виду комнаты, «тип + номер» в EN, как было."""
    f = tmp_path / 'r.json'
    f.write_text('{"imya_tolko_nejroseti": false}', encoding='utf-8')
    monkeypatch.setattr(TB.sovetnik(), 'RULES', f)
    assert TB.room_titles(name, kind) == (ru, en)


def test_podpis_komnaty_bez_imeni_pustaya_tolko_ploshchad():
    """п.6 (советник за владельца 20.12, TG 3709, ADR-0569): у комнаты без имени подпись — только площадь, вид комнаты (`kind`) прежний;
    у комнаты с именем нейросети — имя нейросети и её площадь."""
    geo = {'w': 400, 'd': 500}
    bez = TB._geo_titles({'name': '', 'areaM2': 20.0}, geo, 'bedroom')
    assert (bez['title'], bez['title_ru'], bez['title_en'], bez['name_src']) == ('20.0 м²', '20.0 м²', '20.0 m²', '')
    s_imenem = TB._geo_titles({'name': 'Спальня', 'areaM2': 20.0}, geo, 'bedroom')
    assert (s_imenem['title_ru'], s_imenem['title_en']) == ('Спальня 20.0 м²', 'Bedroom 20.0 m²')


def _vse_podpisi(d):
    """Всё, что страница показывает человеку из названий комнат: список, подписи 3D, строка плана."""
    out = [(r['id'], r['titleRu'], r['titleEn']) for r in d['apartment_rooms']]
    for rid, g in d['rooms_geo'].items():
        out.append((rid, g['title'], g['title_ru'] + '|' + g['title_en']))
    for p in d['trial']['panels']:
        out += [(r['id'], r['name'], '') for r in p['rooms']]
    return out


def _plan_pustye(names):
    """`_plan`, но имя комнаты остаётся как задано — пустым (помощник `room` подставляет вместо пустого имени вид комнаты)."""
    res = _plan(names)
    for r, (n, _k) in zip(res['panels'][0]['rooms'], names):
        r['name'] = n
    return res


def test_komnata_bez_imeni_nazvanie_vida_s_nomerom_id_ne_vidno():
    """п.6, правка директора 20.12 00:55: имени от нейросети нет → «Спальня» (EN «Bedroom»), вторая такая — «Спальня 2», вид не из словаря —
    «Помещение N» (EN «Room N»); `bedroom-1` и прочие id — ни в списке, ни в подписи 3D, ни в строке плана; `name_src` пуст."""
    d = build(_plan_pustye([('Гостиная', 'living'), ('', 'bedroom'), ('', 'bedroom'), ('', 'other')]))
    by = {r['kind']: [] for r in d['apartment_rooms']}
    for r in d['apartment_rooms']:
        by[r['kind']].append(r)
    b1, b2 = by['bedroom']
    assert (b1['titleRu'], b1['titleEn'], b1['name_src']) == ('Спальня', 'Bedroom', '')
    assert (b2['titleRu'], b2['titleEn']) == ('Спальня 2', 'Bedroom 2')
    o = by['other'][0]
    assert (o['titleRu'], o['titleEn']) == ('Помещение 1', 'Room 1')
    g1, g2 = d['rooms_geo'][b1['id']], d['rooms_geo'][b2['id']]
    assert (g1['title_ru'], g1['title_en'], g1['title']) == ('Спальня 17.1 м²', 'Bedroom 17.1 m²', 'Спальня 17.1 м²')
    assert (g2['title_ru'], g2['title_en']) == ('Спальня 2 17.1 м²', 'Bedroom 2 17.1 m²')
    assert o['id'] not in d['rooms_geo']                     # комната вида `other` без коробки — подписи 3D у неё нет, список и план есть
    names = {r['id']: r['name'] for p in d['trial']['panels'] for r in p['rooms']}
    assert (names[b1['id']], names[b2['id']], names[o['id']]) == ('Спальня', 'Спальня 2', 'Помещение 1')
    assert by['living'][0]['titleRu'] == 'Гостиная' and names[by['living'][0]['id']] == 'Гостиная'
    ids = {r['id'] for r in d['apartment_rooms']}
    for rid, a, b in _vse_podpisi(d):
        assert not any(i in f'{a} {b}' for i in ids), (rid, a, b)


def test_komnata_bez_imeni_bedroom_1_spalnya_ru_en_odna():
    d = build(_plan_pustye([('Гостиная', 'living'), ('', 'bedroom')]))
    r = next(x for x in d['apartment_rooms'] if x['kind'] == 'bedroom')
    assert r['id'] == 'bedroom-1' and (r['titleRu'], r['titleEn']) == ('Спальня', 'Bedroom')
    assert d['rooms_geo']['bedroom-1']['title_ru'].startswith('Спальня ') and d['rooms_geo']['bedroom-1']['title_en'].startswith('Bedroom ')


def _spalni(names):
    d = build(_plan_pustye([('Гостиная', 'living')] + [(n, 'bedroom') for n in names]))
    rooms = [r for r in d['apartment_rooms'] if r['kind'] == 'bedroom']
    pn = {r['id']: r['name'] for p in d['trial']['panels'] for r in p['rooms']}
    return d, rooms, pn


def test_odinakovye_podpisi_numeruyutsya_dve_bez_imeni_i_odna_s_imenem():
    """Правка директора 20.12 01:55: две спальни без имени + одна «Спальня» от нейросети → три РАЗНЫХ подписи по порядку, RU и EN, в списке, 3D и плане."""
    d, rooms, pn = _spalni(['', 'Спальня', ''])
    assert [r['titleRu'] for r in rooms] == ['Спальня', 'Спальня 2', 'Спальня 3']
    assert [r['titleEn'] for r in rooms] == ['Bedroom', 'Bedroom 2', 'Bedroom 3']
    assert [r['name_src'] for r in rooms] == ['', 'Спальня', '']                      # что было на чертеже, не трогаем
    for r, ru, en in zip(rooms, ['Спальня', 'Спальня 2', 'Спальня 3'], ['Bedroom', 'Bedroom 2', 'Bedroom 3']):
        g = d['rooms_geo'][r['id']]
        assert g['title_ru'] == f'{ru} 17.1 м²' and g['title'] == g['title_ru'] and g['title_en'] == f'{en} 17.1 m²'
        assert pn[r['id']] == ru


def test_odinakovye_imena_nejroseti_numeruyutsya_bez_dvojnogo_nomera():
    """Три «Спальня» от нейросети → «Спальня», «Спальня 2», «Спальня 3»; уже стоящая «Спальня 2» не задваивается: следующая свободная — «Спальня 3»."""
    _d, rooms, pn = _spalni(['Спальня', 'Спальня', 'Спальня'])
    assert [r['titleRu'] for r in rooms] == ['Спальня', 'Спальня 2', 'Спальня 3']
    assert [r['titleEn'] for r in rooms] == ['Bedroom', 'Bedroom 2', 'Bedroom 3']
    assert [pn[r['id']] for r in rooms] == ['Спальня', 'Спальня 2', 'Спальня 3']
    _d, rooms, _pn = _spalni(['', 'Спальня 2', 'Спальня'])
    assert [r['titleRu'] for r in rooms] == ['Спальня', 'Спальня 2', 'Спальня 3']
    assert len({r['titleEn'] for r in rooms}) == 3


def test_neodinakovye_imena_ne_trogaem():
    _d, rooms, pn = _spalni(['Спальня 1', 'Спальня 2', 'Мастер-спальня'])
    assert [r['titleRu'] for r in rooms][:2] == ['Спальня 1', 'Спальня 2']
    assert rooms[2]['titleRu'] == 'Мастер-спальня' and pn[rooms[0]['id']] == 'Спальня 1'


def test_imya_nejroseti_bez_perevoda_en_nazvanie_vida_ne_pusto_i_ne_id():
    """Имя нейросети есть (RU), перевода нет → RU как сказала нейросеть, EN — «Room N» (кириллицы в EN нет, пустоты и id тоже)."""
    d = build(_plan_pustye([('Гостиная', 'living'), ('Кладовка у лестницы', 'other')]))
    r = next(x for x in d['apartment_rooms'] if x['kind'] == 'other')
    assert (r['titleRu'], r['titleEn']) == ('Кладовка у лестницы', 'Room 1')


def test_komnata_bez_imeni_pod_vyklyuchatelem_kak_ranshe(monkeypatch, tmp_path):
    f = tmp_path / 'r.json'
    f.write_text('{"imya_tolko_nejroseti": false}', encoding='utf-8')
    monkeypatch.setattr(TB.sovetnik(), 'RULES', f)
    d = build(_plan_pustye([('Гостиная', 'living'), ('', 'bedroom'), ('', 'bedroom')]))
    assert [r['titleRu'] for r in d['apartment_rooms'] if r['kind'] == 'bedroom'] == ['Спальня', 'Спальня']


def _plan(names):
    xs = [0, 600, 1100, 1600]
    rooms, ops = [], []
    for i, (name, kind) in enumerate(names):
        x0 = xs[i]
        rooms.append(room(f'r{i}', kind, [(x0, 0), (x0 + 450, 0), (x0 + 450, 380), (x0, 380)], name=name, area=17.1))
        ops += [op('window', (x0 + 225, 0), 120), op('door', (x0 + 450, 190), 90)]
    return result(panel('p0', rooms, ops))


@pytest.mark.parametrize('names', [
    [('Гостиная', 'living'), ('Спальня 1', 'bedroom'), ('Кухня', 'kitchen'), ('Санузел', 'bathroom')],
    [('Lounge', 'living'), ('Bedroom 1', 'bedroom'), ('Kitchen', 'kitchen'), ('Bathroom', 'bathroom')],
], ids=['ru-plan', 'uk-plan'])
def test_ru_and_uk_plans_give_both_languages(names):
    d = build(_plan(names))
    for r, (src, _) in zip(d['apartment_rooms'], names):
        assert r['name_src'] == src and r['titleRu'] and r['titleEn']
        assert not TB._CYR.search(r['titleEn']) and TB._CYR.search(r['titleRu'])
        assert r['furniture_outcome'] in ('pending', 'not_furnished')
        assert r['furniture_text_en'] is None or not TB._CYR.search(r['furniture_text_en'])
    by = {r['id']: r for r in d['apartment_rooms']}
    assert by['living']['titleRu'] == 'Гостиная' and by['bedroom-1']['titleRu'] == 'Спальня 1' and by['bedroom-1']['titleEn'] == 'Bedroom 1'
    for rid, g in d['rooms_geo'].items():
        assert g['title_en'].endswith('m²') and not TB._CYR.search(g['title_en']) and g['title_ru'].endswith('м²') and g['title'] == g['title_ru']
        assert g['name_src'] == by[rid]['name_src'] and g['approx'] is False


def test_approx_room_marked():
    ell = [(0, 0), (600, 0), (600, 300), (300, 300), (300, 500), (0, 500)]
    d = build(result(panel('p0', [room('r1', 'living', ell, area=24)], [op('window', (450, 0), 120), op('door', (0, 150), 90)])))
    assert d['rooms_geo']['living']['approx'] is True
    assert build(simple())['rooms_geo']['living']['approx'] is False


# ── T-20261202-10: версия «только стены» не падает на отказах, нужных одной мебели ──
# лист 5c2F44 (/try 02.12): Г-образная гостиная, дверь на балкон в углу — лучшее ядро 375×235 её задевает (`opening_cut_by_core:door@south`)
@pytest.fixture
def po_yadru(monkeypatch):
    """Прежняя версия «только стены» — ядро-прямоугольник (`ves_kontur` выкл); новая — тесты T-20261220-kod-vs-nejroset в конце файла."""
    rules = TB.TR.rules
    monkeypatch.setattr(TB.TR, 'rules', lambda: {**rules(), 'ves_kontur': {'enabled': False}})


def _l_flat():
    def rm(rid, name, kind, contour, flags):
        xs, ys = [p[0] for p in contour], [p[1] for p in contour]
        return {'id': rid, 'name': name, 'kind': kind, 'contour': [list(p) for p in contour],
                'bbox': {'x': min(xs), 'y': min(ys), 'w': max(xs) - min(xs), 'd': max(ys) - min(ys)},
                'areaM2': round((max(xs) - min(xs)) * (max(ys) - min(ys)) / 1e4, 1), 'flags': flags}
    rooms = [rm('p0-r0', 'Балкон', 'other', [(12.5, 22.5), (387.5, 22.5), (387.5, 160), (12.5, 160)], ['outdoor']),
             rm('p0-r1', 'Помещение 2', 'living', [(12.5, 160), (387.5, 160), (387.5, 396), (196, 396), (196, 578), (12.5, 578)], []),
             rm('p0-r2', 'Кухня', 'kitchen', [(196, 396), (387.5, 396), (387.5, 542), (196, 542)], []),
             rm('p0-r3', 'Прихожая', 'hall', [(12.5, 578), (196, 578), (196, 841.5), (12.5, 841.5)], []),
             rm('p0-r4', 'Санузел', 'bathroom', [(196, 542), (387.5, 542), (387.5, 841.5), (196, 841.5)], [])]
    ops = [{'kind': 'window', 'c': [217.5, 22.5], 'widthCm': 210.0, 'exterior': True},
           {'kind': 'door', 'c': [121.0, 841.5], 'widthCm': 95.0, 'exterior': True, 'swing': {'n': [0.0, 1.0]}},
           {'kind': 'door', 'c': [196.0, 690.0], 'widthCm': 72.0, 'exterior': False, 'swing': {'n': [-1.0, 0.0]}},
           {'kind': 'door', 'c': [387.5, 155.0], 'widthCm': 67.0, 'exterior': True}]
    return result(panel('p0', rooms, ops), status='not_verified')


def _walls(res):
    return TB.build(JOB, res, None, ctx=CTX, walls_only=True)


def test_walls_only_core_cut_by_door_builds_version_furniture_path_still_refuses(po_yadru):
    res = _l_flat()
    with pytest.raises(TB.BundleRefused) as e:                     # мебельный путь — побайтно прежний: отказ
        build(res)
    assert e.value.code == 'opening_cut_by_core'
    d = _walls(res)                                                # только стены — версия есть
    assert list(d['rooms_geo']) == ['living'] and d['trial']['refused_rooms'] == []
    g = d['rooms_geo']['living']
    assert (g['w'], g['d']) == (375, 235) and g['approx'] is True  # ядро меньше контура — страница это знает
    assert [v['room_id'] for v in d['variants']] == ['living'] and d['variants'][0]['items'] == []
    assert d['variants'][0]['furniture_state'] in ('awaiting_check', 'awaiting_confirm')   # мебель не подбирается, не «pending»
    pan = d['trial']['panels'][0]                                  # стены и контуры комнат — на месте: план рядом с листом
    assert pan['walls'] and len(pan['rooms']) == 5


def test_walls_only_no_core_takes_room_outline_box():
    tiny = [(0, 0), (150, 0), (150, 400), (0, 400)]                # уже `core_min_side_cm` (200): свободного прямоугольника нет
    res = result(panel('p0', [room('r1', 'living', tiny, area=6)], [op('window', (75, 0), 90), op('door', (150, 200), 80)]))
    with pytest.raises(TB.BundleRefused) as e:
        build(res)
    assert e.value.code == 'no_core'
    d = _walls(res)
    g = d['rooms_geo']['living']
    assert (g['w'], g['d']) == (150, 400) and d['trial']['refused_rooms'] == []


def test_walls_only_geometry_refusals_stay_refusals(po_yadru):
    # неоднозначный проём — это геометрия, а не мебель: версия «только стены» его тоже не угадывает
    bad = result(panel('p0', [room('r1', 'living')], [WINDOW, DOOR, op('window', (250, -40), 80)]))
    with pytest.raises(TB.BundleRefused) as e:
        _walls(bad)
    assert e.value.code == 'opening_ambiguous'


def test_walls_only_unchanged_where_core_was_found(monkeypatch, po_yadru):
    """Было ядро без мебельных отказов — версия побайтно прежняя (мягкие правила только когда чистого кандидата нет)."""
    real = TB.core_geometry
    for res in (simple(), result(panel('p0', [room('r1', 'living', [(0, 0), (600, 0), (600, 300), (300, 300), (300, 500), (0, 500)], area=24)],
                                       [op('window', (450, 0), 120), op('door', (0, 150), 90)]))):
        new = json.dumps(_walls(res), sort_keys=True, ensure_ascii=False)
        monkeypatch.setattr(TB, 'core_geometry', lambda p, r, c, **kw: real(p, r, c))      # прежний вызов: без ключа
        old = json.dumps(_walls(res), sort_keys=True, ensure_ascii=False)
        monkeypatch.setattr(TB, 'core_geometry', real)
        assert new == old


def test_walls_only_flag_is_not_passed_on_furniture_path(monkeypatch, po_yadru):
    seen = []
    real = TB.core_geometry

    def cg(p, r, cfg, **kw):
        seen.append(kw)
        return real(p, r, cfg, **kw)
    monkeypatch.setattr(TB, 'core_geometry', cg)
    build(simple())
    assert seen and all(k == {} for k in seen)
    seen.clear()
    _walls(simple())
    assert seen and all(k == {'walls_only': True} for k in seen)


def test_sample_for_ts_contract_is_current():
    """Образец читает `tests/unit/trial-bundle.test.ts` и прогоняет через Zod: форма Python и TS не разъедутся. UPDATE_TRIAL_SCHEMA=1 — перезаписать."""
    path = os.path.join(HERE, '..', '..', '..', 'tests', 'fixtures', 'trial-bundle.sample.json')
    res = simple()
    flat = flat_with_bedrooms()
    rooms = TB.build(JOB, flat, scene_for(flat), ctx=CTX, parts=[bedroom_part(), bedroom_part('bedroom-2', 'refused', 'no_products', False)])
    now = json.dumps({'empty': build(res), 'furnished': build(res, scene_for(res)), 'rooms': rooms}, ensure_ascii=False, indent=1,
                     sort_keys=True) + '\n'
    if os.environ.get('UPDATE_TRIAL_SCHEMA') == '1':
        with open(path, 'w', encoding='utf-8') as f:
            f.write(now)
    with open(path, encoding='utf-8') as f:
        assert f.read() == now


# ───────── товар как в /demo (T-20261110-25, владелец 10.11 TG 744): название, цена, фото, ссылка, магазин — из каталога по `sid` ─────────

CATALOG = {'1_2': {'name': 'Диван прямой divan.ru Викс Рогожка Серый', 'name_en': 'Viks straight sofa, grey woven fabric',
                   'colour_en': 'grey woven fabric', 'price': 25990, 'img': 'img/833aa090526a8096.jpg',
                   'url': 'https://xf.gdeslon.ru/cm/d96529b09e/?mid=112923&goto=https%3A%2F%2Fwww.divan.ru%2Fp&erid=2SDn', 'shop': 'divan.ru'},
           '7_bed': {'name': 'Кровать Люкс 160×200 Hoff', 'name_en': 'Lux bed 160×200, oak', 'colour_en': 'oak', 'price': 41990,
                     'img': None, 'url': 'https://xf.gdeslon.ru/cm/aa/?goto=x', 'shop': 'Hoff'}}
MONEY = {'currency': 'GBP', 'fx': {'from': 'RUB', 'to': 'GBP', 'rate': 0.0089, 'asOf': '2026-10-16'}, 'priceMarkup': 1.5}
GCTX = {**CTX, 'goods': lambda sid, role: dict(CATALOG[sid]) if sid in CATALOG else None, 'money_en': MONEY}


def goods_bedroom_part(sid='7_bed'):
    p = bedroom_part()
    p['variants'][0]['items'][0]['sku']['sid'] = sid
    return p


def test_goods_from_catalog_by_sid_like_demo():
    """Предмет гостиной (строка сцены с `sid`) и спальни (кусок стадии с `sku.sid`) — с товаром каталога: название, английское название,
    цена, фото, ссылка, магазин; `sid` и прочие ключи поставщика — нигде; поля товара — только у `sku` и строк лент."""
    flat = flat_with_bedrooms()
    d = TB.build(JOB, flat, scene_for(flat), ctx=GCTX, parts=[goods_bedroom_part()])
    sofa = next(it for v in d['variants'] if v['room_id'] == 'living' for it in v['items'] if it['role'] == 'диван')['sku']
    assert {k: sofa[k] for k in ('name', 'name_en', 'price', 'img', 'url', 'shop')} == {k: CATALOG['1_2'][k] for k in
                                                                                       ('name', 'name_en', 'price', 'img', 'url', 'shop')}
    bed = next(it for v in d['variants'] if v['room_id'] == 'bedroom-1' for it in v['items'])['sku']
    assert bed['name'] == CATALOG['7_bed']['name'] and bed['price'] == 41990 and bed['shop'] == 'Hoff' and 'img' not in bed   # плитки нет — «нет фото»
    assert d['trial']['goods'] is True and d['trial']['money_en'] == MONEY
    keys = set(_walk_keys(d))
    assert not keys & TB.NEVER_KEYS
    for v in d['variants']:
        for it in v['items']:
            assert set(it) <= TB.ITEM_KEYS and set(it['sku']) <= TB.PUBLIC_SKU_KEYS
    assert d['feeds']['диван'][0]['price'] == 25990 and d['feeds']['bedroom-1:кровать'][0]['url'].startswith('https://')
    for rows in d['feeds'].values():
        assert all(set(r) <= TB.FEED_KEYS for r in rows)
    # магазинное из ВХОДА (строка сцены, кусок стадии) не берём: товар — только из каталога
    assert 'shop.example' not in json.dumps(d) and 'x.example' not in json.dumps(d)


def test_goods_missing_in_catalog_or_old_part_stays_neutral():
    """Нет в каталоге (ушёл, без цены) или кусок старой сборки без `sid` — предмет с нейтральным именем без цены, как раньше."""
    flat = flat_with_bedrooms()
    d = TB.build(JOB, flat, scene_for(flat), ctx={**GCTX, 'goods': lambda sid, role: None}, parts=[bedroom_part()])
    assert 'goods' not in d['trial'] and 'money_en' not in d['trial']
    assert not set(_walk_keys(d)) & (TB.PRODUCT_KEYS | TB.NEVER_KEYS)
    d2 = TB.build(JOB, flat, scene_for(flat), ctx=GCTX, parts=[bedroom_part()])          # спальня без `sid` — нейтральная
    bed = next(it for v in d2['variants'] if v['room_id'] == 'bedroom-1' for it in v['items'])['sku']
    assert bed['name'] == 'Кровать 160 см · 170×210 см' and 'price' not in bed and d2['trial']['goods'] is True


def test_goods_catalog_down_builds_without_goods_and_flags():
    def down(sid, role):
        raise RuntimeError('catalog_media: psql rc=1')
    flat = flat_with_bedrooms()
    d = TB.build(JOB, flat, scene_for(flat), ctx={**GCTX, 'goods': down}, parts=[goods_bedroom_part()])
    assert 'goods_unavailable' in d['trial']['flags'] and 'goods' not in d['trial']
    assert not set(_walk_keys(d)) & (TB.PRODUCT_KEYS | TB.NEVER_KEYS)


def test_goods_check_fields_only_in_place_and_of_right_kind():
    ok = {'variants': [{'items': [{'sku': {'name': 'Диван Викс divan.ru', **{k: CATALOG['1_2'][k] for k in ('price', 'img', 'url', 'shop')}}}]}],
          'feeds': {'стол обеденный': [{'name': 'Стол', 'price': 1, 'url': 'https://x.example/a'}]}, 'sofa_feed': [{'price': 2}]}
    TB.assert_public(ok, ['диван викс divan.ru'], goods=True)
    bad = [({'trial': {'price': 1}}, 'не на месте товара'),
           ({'variants': [{'items': [{'price': 1}]}]}, 'у самого предмета'),
           ({'variants': [{'items': [{'sku': {'img': '//imgng.gdeslon.ru/x/big.jpg'}}]}]}, 'фото не плитка витрины'),
           ({'variants': [{'items': [{'sku': {'url': 'javascript:alert(1)'}}]}]}, 'ссылка не https'),
           ({'variants': [{'items': [{'sku': {'price': '1'}}]}]}, 'цена строкой'),
           ({'feeds': {'диван': [{'shop': '<b>'}]}}, 'магазин с разметкой'),
           ({'variants': [{'items': [{'sku': {'sid': '1_2'}}]}]}, 'ключ поставщика'),
           ({'feeds': {'диван': [{'brand': 'Hoff'}]}}, 'бренд'),
           ({'apartment_rooms': [{'name_src': 'см. https://divan.ru/x'}]}, 'ссылка вне товара')]
    for obj, why in bad:
        with pytest.raises(TB.BundleRefused, match='shop_leak'):
            TB.assert_public(obj, [], goods=True)
            pytest.fail(why)
    with pytest.raises(TB.BundleRefused, match='shop_leak'):              # стадии (без `goods`) — как раньше: полей товара нет нигде
        TB.assert_public(ok, [])


GOODS_OK_SAMPLE = {'price': 1000, 'img': 'img/0123456789abcdef.jpg', 'url': 'https://x.example/a', 'shop': 'Магазин',
                   'swatch': '#aabbcc', 'img_art': 'img/0123456789abcdef-art.jpg', 'img_aspect': 1.5}


def test_every_product_key_has_valid_shape():
    """Каждое поле из PRODUCT_KEYS принимает своё настоящее значение: поле добавили в список, а вид не описали → у всех туров с ним
    отказ `shop_leak`, тур без мебели и без фото (19.12, img_art/img_aspect у картин и ковров)."""
    assert set(GOODS_OK_SAMPLE) == TB.PRODUCT_KEYS, 'новое поле товара: добавь образец сюда и вид в _goods_ok'
    for k, v in GOODS_OK_SAMPLE.items():
        assert TB._goods_ok(k, v), k
    sku = dict(GOODS_OK_SAMPLE)
    TB.assert_public({'variants': [{'decor': [{}, {}, {'sku': sku}]}]}, [], goods=True)


@pytest.mark.parametrize('k,v', [('img_art', 'img/0123456789abcdef.jpg'), ('img_art', '//x.ru/a-art.jpg'), ('img_art', 5),
                                 ('img_aspect', 0), ('img_aspect', -1), ('img_aspect', '1.5'), ('img_aspect', True), ('img_aspect', 1e9)])
def test_art_fields_bad_shape_is_leak(k, v):
    with pytest.raises(TB.BundleRefused, match='shop_leak'):
        TB.assert_public({'variants': [{'decor': [{'sku': {k: v}}]}]}, [], goods=True)


def test_uk_money_is_demo_twin_rate_and_markup():
    """Английская цена тура — ровно как английское /demo: курс карточки британского двойника × его наценка (`demo-uk.json`)."""
    m = TB.uk_money()
    p = json.load(open(TB.UK_PARTNER, encoding='utf-8'))
    twin = next(a for a in p['apartments'] if (a.get('sources') or {}).get('demoData') == '/demo/demo-data.json' and a.get('demoMask'))
    assert m == {'currency': 'GBP', 'fx': {k: p['fx'][k] for k in ('from', 'to', 'rate', 'asOf')}, 'priceMarkup': twin['demoMask']['priceMarkup']}
    assert m['priceMarkup'] == 1.5 and m['fx']['rate'] == 0.0089


def test_stage_keys_carry_sid_but_page_never():
    it = {'role': 'кровать', 'x': 1, 'y': 2, 'sku': {'name': 'Кровать', 'sid': '7_bed', 'price': 1, 'url': 'https://x'}}
    assert TB.public_item(it, TB.STAGE_SKU_KEYS)['sku'] == {'name': 'Кровать', 'sid': '7_bed'}
    assert TB.public_item(it)['sku'] == {'name': 'Кровать', 'price': 1, 'url': 'https://x'}
    sk = TB._part_item(it)['sku']
    # ключ товара на время сборки — `_sid` (подкраске нужен товар, T-20261112-96); в данные страницы его не пускает `scene_fields`
    assert sk.pop('_sid') == '7_bed' and sk.keys() <= TB.SKU_KEYS | {TB.PID_KEY} and sk['pid'] == TB.pid_of('7_bed')


def test_catalog_goods_like_demo_sku_bank_first_price_from_catalog(monkeypatch, tmp_path):
    """Как `flat215_demo._sku`: фото, ссылка, магазин — из товара банка; название и цена — из каталога (T-20261119-97: единое правило
    `product_names.pick_name`, банк отстаёт от фида), нет — из банка. Товара нет в банке — всё из каталога (ушёл из продажи — нейтрально). Банк спальни (`sid` «mid:eid», в `alternates`) — тоже находится."""
    import catalog_media as CM
    cat = {('1', 'a'): {'name': 'Каталог', 'price': 900, 'url': 'https://cat.example/x', 'shop': 'cat', 'state': 'available'},
           ('3', 'c'): {'name': 'Ушёл', 'price': 5, 'url': 'https://c/y', 'state': 'gone'},
           ('4', 'd'): {'name': 'Только каталог', 'price': 7, 'url': 'http://bad', 'shop': 's', 'state': 'available'}}
    monkeypatch.setattr(CM, 'media', lambda mid, eid: cat.get((str(mid), str(eid))))
    monkeypatch.setattr(TB.TD, '_names_en', lambda it, role: {'name_en': 'Sofa'})
    bank = tmp_path / 'b.json'
    bank.write_text(json.dumps({'sets': [{'items': {'диван': {'mid': 1, 'eid': 'a', 'name': 'Банк', 'price': 100}}},  # урезанная копия
                                         {'items': {'диван': {'mid': 1, 'eid': 'a', 'name': 'Банк', 'price': 100, 'url': 'https://bank.example/x',
                                                             'shop': 'divan.ru', 'img': '//nope'}},
                                          'alternates': [{'sid': '2:b', 'name': 'Кровать', 'price': 300, 'url': 'https://bank.example/y'}]}]}))
    idx = TB.bank_index([str(bank), str(tmp_path / 'нет.json')])
    assert set(idx) == {'1_a', '2_b'}
    g = TB.catalog_goods('1_a', 'диван', idx)
    assert g == {'name': 'Каталог', 'name_en': 'Sofa', 'colour_en': None, 'price': 900, 'img': None, 'url': 'https://bank.example/x', 'shop': 'divan.ru',
                 '_imgs': ['//nope']}
    assert TB.catalog_goods('2_b', 'кровать', idx)['price'] == 300
    assert TB.catalog_goods('3_c', 'диван', idx) is None
    cat[('1', 'a')]['state'] = 'gone'                     # товар банка снят с продажи — в туре его нет, как в демо (T-96)
    assert TB.catalog_goods('1_a', 'диван', idx) is None
    cat[('1', 'a')]['state'] = 'available'
    g4 = TB.catalog_goods('4_d', 'диван', idx)
    assert (g4['name'], g4['url'], g4['shop']) == ('Только каталог', None, 's')
    assert TB.catalog_goods('9_z', 'диван', idx) is None and TB.catalog_goods(None, 'диван', idx) is None


def test_catalog_goods_url_shop_from_catalog_when_bank_copy_trimmed(monkeypatch, tmp_path):
    """Товар банка есть, но только урезанной копией (название + цена, без ссылки и магазина): ссылка «В магазин» и магазин — из каталога, а не пусто
    (сотня на main: 3 товара из 38 были без «В магазин»); адреса фото каталога идут наружу в `_imgs` — `_Goods` ставит их в очередь кэша плиток."""
    import catalog_media as CM
    cat = {('1', 'a'): {'name': 'Каталог', 'price': 900, 'url': 'https://cat.example/x', 'shop': 'cat', 'img': '//cat/p.jpg', 'state': 'available'}}
    monkeypatch.setattr(CM, 'media', lambda mid, eid: cat.get((str(mid), str(eid))))
    monkeypatch.setattr(TB.TD, '_names_en', lambda it, role: {'name_en': 'Sofa'})
    bank = tmp_path / 'b.json'
    bank.write_text(json.dumps({'sets': [{'items': {'диван': {'mid': 1, 'eid': 'a', 'name': 'Банк', 'price': 100}}}]}))
    idx = TB.bank_index([str(bank)])
    g = TB.catalog_goods('1_a', 'диван', idx)
    assert (g['url'], g['shop'], g['_imgs']) == ('https://cat.example/x', 'cat', ['//cat/p.jpg'])


# ───────────── плитки фото всех товаров банков пробы (T-20261110-25/2): без сети ─────────────

def _jpeg(w=600, h=400) -> bytes:
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new('RGB', (w, h), (150, 110, 80)).save(b, 'JPEG', quality=80)
    return b.getvalue()


def _tile(d, u):
    import flat215_demo as FD
    p = os.path.join(d, FD.img_name(u))
    open(p, 'wb').write(_jpeg(40, 40))
    open(p[:-4] + '-l.jpg', 'wb').write(_jpeg(40, 40))
    return p


def test_goods_img_urls_bank_first_then_catalog_and_plan_sources():
    """Адрес фото: банка (как /demo), затем каталога; без адреса в банке — каталог; нигде — «нет фото». Счёт источников плана."""
    assert TB.goods_img_urls({'img': '//a'}, {'img': '//b'}) == ['//a', '//b']
    assert TB.goods_img_urls({'img': '//a'}, {'img': '//a'}) == ['//a']
    assert TB.goods_img_urls({'name': 'x'}, {'img': '//b'}) == ['//b']
    assert TB.goods_img_urls(None, None) == [] and TB.goods_img_urls({'img': ''}, {'img': None}) == []
    idx = {'1_a': {'name': 'А', 'img': '//a'}, '2_b': {'name': 'Б'}, '3_c': {'name': 'В'}, '4_x_y': {'name': 'Г', 'img': '//g'}}
    cat = {('1', 'a'): {'img': '//a2'}, ('2', 'b'): {'img': '//b'}, ('4', 'x_y'): {'img': '//g'}}
    plan, src = TB.bank_img_plan(idx, lambda mid, eid: cat.get((mid, eid)))
    assert plan == {'1_a': ['//a', '//a2'], '2_b': ['//b'], '3_c': [], '4_x_y': ['//g']}
    assert src == {'bank': 2, 'catalog': 1, 'none': 1}


def test_demo_img_takes_first_existing_tile(monkeypatch, tmp_path):
    import flat215_demo as FD
    monkeypatch.setattr(FD, 'OUT', str(tmp_path))
    os.makedirs(tmp_path / 'img')
    _tile(str(tmp_path / 'img'), '//cat')
    assert TB.demo_img(['//dead', '//cat']) == 'img/' + FD.img_name('//cat')
    assert TB.demo_img('//cat') == 'img/' + FD.img_name('//cat')
    assert TB.demo_img(['//dead']) is None and TB.demo_img(None) is None and TB.demo_img([]) is None


def test_cache_bank_images_fetches_missing_then_catalog_and_counts_failures(tmp_path):
    """Уже лежащие не перекачиваются; первый проход — первый адрес; не скачался — второй (каталога); отказы — счётчиком в журнал."""
    import flat215_demo as FD
    d = str(tmp_path)
    _tile(d, '//have')
    idx = {'1_a': {'name': 'А', 'img': '//have'}, '2_b': {'name': 'Б', 'img': '//dead'}, '3_c': {'name': 'В', 'img': '//new'},
           '4_d': {'name': 'Г'}, '5_e': {'name': 'Д', 'img': '//gone'}, '6_f': {'name': 'Е'}}
    cat = {('2', 'b'): {'img': '//cat2'}, ('4', 'd'): {'img': '//cat4'}}
    calls, lines = [], []

    def fetch(urls, imgdir):
        calls.append(list(urls))
        got, fail = {}, {}
        for u in urls:
            if u in ('//dead', '//gone'):
                got[u] = None
                fail['http 404'] = fail.get('http 404', 0) + 1
            else:
                _tile(imgdir, u)
                got[u] = 'img/' + FD.img_name(u)
        return {'got': got, 'fail': fail, 'retried': 0, 'rescued': 0}

    st = TB.cache_bank_images(idx, media=lambda mid, eid: cat.get((mid, eid)), fetch=fetch, imgdir=d, log=lines.append)
    assert calls == [['//cat4', '//dead', '//gone', '//new'], ['//cat2']]          # «//have» не перекачан
    assert (st['goods'], st['tiled_before'], st['tiled_after']) == (6, 1, 4)
    assert st['sources'] == {'bank': 4, 'catalog': 1, 'none': 1} and st['fail'] == {'http 404': 2} and st['catalog_retry'] == 1
    assert any('с плиткой 1 → 4 из 6' in s and 'не скачались: 2 (http 404 — 2)' in s for s in lines), lines
    assert any(s.startswith('WARN:trial_images: не скачалось 2 из 5') for s in lines), lines      # 2/5 > 25 % — громко
    # повтор: всё, что могло, уже лежит — качать нечего, кроме мёртвых
    calls.clear()
    TB.cache_bank_images(idx, media=lambda mid, eid: cat.get((mid, eid)), fetch=fetch, imgdir=d, log=lines.append)
    assert calls == [['//gone']]


def test_cache_bank_images_dry_and_cap_do_not_fetch(tmp_path, monkeypatch):
    def fetch(urls, imgdir):
        raise AssertionError('без скачивания')
    idx = {'1_a': {'name': 'А', 'img': '//x'}}
    lines = []
    st = TB.cache_bank_images(idx, media=lambda m, e: None, fetch=fetch, imgdir=str(tmp_path), dry=True, log=lines.append)
    assert st['to_fetch'] == 1 and 'tiled_after' not in st
    monkeypatch.setattr(TB, 'IMG_DIR_CAP_MB', 0)
    st = TB.cache_bank_images(idx, media=lambda m, e: None, fetch=fetch, imgdir=str(tmp_path), log=lines.append)
    assert st.get('capped') and any(s.startswith('WARN:trial_images: папка плиток') for s in lines)


def test_fetch_images_failure_reasons_counted(monkeypatch, tmp_path):
    """Общий код скачивания витрины: удачное — плитка и крупная; отказ — причина в счётчике (`http 404`, `сеть`, `не картинка`),
    не молча. Без сети: подменены `urlopen`, пауза, подхват с главной."""
    import io
    import types
    import urllib.error
    import urllib.request
    import flat215_demo as FD
    ok_raw = _jpeg()

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(req, timeout=None):
        u = req.full_url
        if u.endswith('/404.jpg'):
            raise urllib.error.HTTPError(u, 404, 'nf', {}, None)
        if u.endswith('/net.jpg'):
            raise urllib.error.URLError('timed out')
        if u.endswith('/html.jpg'):
            return Resp(b'<html>nope</html>')
        return Resp(ok_raw)
    monkeypatch.setattr(urllib.request, 'urlopen', urlopen)
    monkeypatch.setattr(FD, 'time', types.SimpleNamespace(sleep=lambda s: None, time=lambda: 0.0))
    monkeypatch.setattr(FD, 'IMG_FALLBACK', '')
    urls = ['https://s.example/ok.jpg', 'https://s.example/404.jpg', '//s.example/net.jpg', 'https://s.example/html.jpg']
    r = FD.fetch_images(urls, str(tmp_path))
    n = FD.img_name(urls[0])
    assert r['got'][urls[0]] == 'img/' + n and os.path.exists(tmp_path / n) and os.path.exists(tmp_path / (n[:-4] + '-l.jpg'))
    assert [r['got'][u] for u in urls[1:]] == [None, None, None]
    assert r['fail'] == {'http 404': 1, 'сеть': 1, 'не картинка': 1}
    assert FD.fail_text(r['fail']).startswith('не скачались: 3 (') and FD.fail_text({}) == 'не скачались: 0'


# ───────── ракурсы в данных тура (T-20261110-32): страница не перебирает точки при открытии ─────────

def _cams_node(cams_of):
    """Подмена подбора (`_cams_run`): дописывает `v.cams` в файл, как node, и отдаёт строку лога."""
    def run(path):
        d = json.load(open(path, encoding='utf-8'))
        for v in d['variants']:
            v['cams'], v['cam_level'] = cams_of(v), 0
        json.dump(d, open(path, 'w', encoding='utf-8'), ensure_ascii=False)
        return f'ракурсы окна в данных: вариантов {len(d["variants"])} из {len(d["variants"])}'
    return run


def test_add_cams_writes_pairs_and_keeps_bundle_public(tmp_path):
    p = tmp_path / 'bundle.json'
    TB.write_atomic(str(p), {'variants': [{'id': 'set1', 'items': [], 'cams': []}]})
    pair = [{'name': 'C1', 'x': 3, 'y': 3, 'rot': 138, 'fov': 72}, {'name': 'C2', 'x': 165, 'y': 190, 'rot': -39, 'fov': 72}]
    line = TB.add_cams(str(p), [], runner=_cams_node(lambda v: pair))
    assert line.startswith('ракурсы окна в данных'), line
    assert json.load(open(p))['variants'][0]['cams'] == pair


def test_add_cams_leak_restores_bundle_without_cams(tmp_path):
    p = tmp_path / 'bundle.json'
    TB.write_atomic(str(p), {'variants': [{'id': 'set1', 'items': [], 'cams': []}]})
    before = p.read_bytes()
    line = TB.add_cams(str(p), [], runner=_cams_node(lambda v: [{'name': 'C1', 'href': 'https://shop.example/x'}]))
    assert line.startswith('WARN:trial_cams:'), line
    assert p.read_bytes() == before                      # прежние байты: версия уходит без ракурсов, а не с утечкой


def test_add_cams_partial_still_checked_for_leak(tmp_path):
    """Часть пар к сроку (строка WARN, файл изменён) — проверка публичности всё равно идёт (T-20261111-23)."""
    p = tmp_path / 'bundle.json'
    TB.write_atomic(str(p), {'variants': [{'id': 'set1', 'items': [], 'cams': []}, {'id': 'set2', 'items': [], 'cams': []}]})
    before = p.read_bytes()

    def run(path):
        _cams_node(lambda v: [{'name': 'C1', 'href': 'https://shop.example/x'}] if v['id'] == 'set1' else [])(path)
        return 'WARN:trial_cams: ракурсы окна в данных: вариантов 1 из 2 — без пары (посчитает страница): set2'
    assert TB.add_cams(str(p), [], runner=run).startswith('WARN:trial_cams: ракурсы сняты')
    assert p.read_bytes() == before


def test_add_cams_none_keeps_bundle(tmp_path):
    p = tmp_path / 'bundle.json'
    TB.write_atomic(str(p), {'variants': [{'id': 'set1', 'items': [], 'cams': []}]})
    before = p.read_bytes()
    line = TB.add_cams(str(p), [], runner=lambda path: 'WARN:trial_cams: ракурсы 0 из 1 вариантов (срок 50 с, процессов 1)')
    assert line.startswith('WARN:trial_cams: ракурсы 0 из 1') and p.read_bytes() == before



# ───────── перенос пар из прежней версии (T-20261112-92): автоперевыпуск после выкладки не пересчитывает ракурсы зря ─────────

PAIR = [{'name': 'C1', 'x': 3, 'y': 3, 'rot': 138, 'fov': 72}, {'name': 'C2', 'x': 165, 'y': 190, 'rot': -39, 'fov': 72}]
GEO = {'living': {'w': 400, 'd': 300}, 'bedroom-1': {'w': 300, 'd': 300}}


def _vars(*specs):
    return [{'id': i, 'room_id': r, 'items': [{'role': 'диван', 'x': x, 'y': 50, 'w': 200, 'd': 90, 'rot': 0}]} for i, r, x in specs]


def _old_with_cams(data, fit='fit1'):
    """Прежняя версия: те же данные, пары посчитаны, ключи записаны."""
    old = json.loads(json.dumps(data))
    for v in old['variants']:
        v['cams'], v['cam_level'], v['cams_key'] = PAIR, 0, TB.cams_key(old, v, fit)
    return old


def _counting_node(seen):
    def run(path):
        d = json.load(open(path, encoding='utf-8'))
        for v in d['variants']:
            if not v.get('cams'):
                seen.append(v['id'])
                v['cams'], v['cam_level'] = PAIR, 0
        json.dump(d, open(path, 'w', encoding='utf-8'), ensure_ascii=False)
        return 'ракурсы окна в данных'
    return run


def test_conveyor_v3_takes_living_cams_from_v2_file_only_bedrooms_computed(tmp_path, monkeypatch):
    """R1 tour-speed-01: `--old` = файл версии 2 (гостиная с парами) → версия 3 (те же гостиные + спальни, `rooms_geo` шире) считает ракурсы ТОЛЬКО спален."""
    monkeypatch.setattr(TB, 'camfit_sig', lambda root=None: 'fit1')
    v2 = {'rooms_geo': {'living': GEO['living']}, 'variants': _vars(('set1', 'living', 10), ('set2', 'living', 30))}
    v2 = _old_with_cams(v2)
    f2 = tmp_path / 'bundle-3-v2-living.json'
    TB.write_atomic(str(f2), v2)
    v3 = {'rooms_geo': GEO, 'variants': _vars(('set1', 'living', 10), ('set2', 'living', 30), ('b1', 'bedroom-1', 20), ('b2', 'bedroom-1', 40))}
    p = tmp_path / 'bundle-4-v3.json'
    TB.write_atomic(str(p), v3)
    seen = []
    line = TB.add_cams(str(p), [], runner=_counting_node(seen), old=TB.load_old(str(f2)))
    assert seen == ['b1', 'b2'] and 'перенесено из прежней версии 2' in line
    assert [v['cams'] for v in json.load(open(p))['variants']] == [PAIR] * 4


def test_load_old_tolerates_missing_broken_and_foreign(tmp_path):
    """`--old` — ускорение, не условие: нет пути / файла, не JSON, не данные тура → None (ракурсы считаются все, как раньше)."""
    assert TB.load_old(None) is None and TB.load_old('') is None and TB.load_old(str(tmp_path / 'нет.json')) is None
    bad = tmp_path / 'bad.json'
    bad.write_text('{oops')
    assert TB.load_old(str(bad)) is None
    foreign = tmp_path / 'foreign.json'
    foreign.write_text('[1, 2]')
    assert TB.load_old(str(foreign)) is None
    nov = tmp_path / 'nov.json'
    nov.write_text('{"variants": "x"}')
    assert TB.load_old(str(nov)) is None
    ok = tmp_path / 'ok.json'
    ok.write_text('{"variants": []}')
    assert TB.load_old(str(ok)) == {'variants': []}


def test_reuse_cams_same_inputs_carried_changed_recomputed(tmp_path, monkeypatch):
    monkeypatch.setattr(TB, 'camfit_sig', lambda root=None: 'fit1')
    data = {'rooms_geo': GEO, 'variants': _vars(('set1', 'living', 10), ('set2', 'bedroom-1', 20))}
    old = _old_with_cams(data)
    data['variants'][1]['items'][0]['x'] = 25                     # мебель спальни сдвинули — её пару считать заново
    p = tmp_path / 'b.json'
    TB.write_atomic(str(p), data)
    seen = []
    line = TB.add_cams(str(p), [], runner=_counting_node(seen), old=old)
    assert seen == ['set2'] and 'перенесено из прежней версии 1' in line
    got = json.load(open(p))['variants']
    assert got[0]['cams'] == PAIR and all(len(v['cams_key']) == 16 for v in got)


def test_reuse_cams_rules_or_room_change_recomputes_all(tmp_path, monkeypatch):
    data = {'rooms_geo': GEO, 'variants': _vars(('set1', 'living', 10))}
    old = _old_with_cams(data)
    monkeypatch.setattr(TB, 'camfit_sig', lambda root=None: 'fit2')           # правила подбора поменялись
    p = tmp_path / 'b.json'
    TB.write_atomic(str(p), data)
    assert TB.reuse_cams(str(p), old) == set()
    monkeypatch.setattr(TB, 'camfit_sig', lambda root=None: 'fit1')
    data2 = {'rooms_geo': {**GEO, 'living': {'w': 410, 'd': 300}}, 'variants': _vars(('set1', 'living', 10))}   # комната другая
    TB.write_atomic(str(p), data2)
    assert TB.reuse_cams(str(p), old) == set()
    TB.write_atomic(str(p), data)
    assert TB.reuse_cams(str(p), old) == {'set1'}
    assert TB.reuse_cams(str(p), old, fit='') == set()                       # правил нет — не переносим


def test_reuse_cams_shared_room_needs_all_variants_same(tmp_path, monkeypatch):
    """Общая пара комнаты (`one_layout`) зависит от мебели всех стилей: один стиль сменился или добавился — считать всю комнату."""
    monkeypatch.setattr(TB, 'camfit_sig', lambda root=None: 'fit1')
    data = {'one_layout': True, 'rooms_geo': GEO, 'variants': _vars(('set1', 'living', 10), ('set2', 'living', 10))}
    old = _old_with_cams(data)
    old['cams_shared'] = True
    p = tmp_path / 'b.json'
    TB.write_atomic(str(p), data)
    assert TB.reuse_cams(str(p), old) == {'set1', 'set2'} and json.load(open(p))['cams_shared'] is True
    data['variants'][1]['items'][0]['x'] = 30
    TB.write_atomic(str(p), data)
    assert TB.reuse_cams(str(p), old) == set()
    data3 = {'one_layout': True, 'rooms_geo': GEO, 'variants': _vars(('set1', 'living', 10), ('set2', 'living', 10), ('set3', 'living', 10))}
    TB.write_atomic(str(p), data3)
    assert TB.reuse_cams(str(p), old) == set()


def test_cams_run_skips_units_fully_carried(tmp_path, monkeypatch):
    import cams_par as CP
    monkeypatch.setattr(CP, 'units_of', lambda root, path: [['set1'], ['set2', 'set3']])
    called = {}

    def fake(root, path, jobs, budget, units=None, **k):
        called['units'] = units
        return 'ракурсы окна в данных'
    monkeypatch.setattr(CP, 'cams', fake)
    TB._cams_run(str(tmp_path / 'x.json'), frozenset({'set1', 'set2'}))
    assert called['units'] == [['set2', 'set3']]                  # кусок с одним непереносённым — считается целиком
    assert 'все 3 перенесены' in TB._cams_run(str(tmp_path / 'x.json'), frozenset({'set1', 'set2', 'set3'}))


def test_camfit_sig_is_the_block_demo_cams_runs():
    """Хеш — по тому же срезу CAMFIT START..END исходника, что исполняет `demo-cams.mjs` (и собирает `page_build.mjs:camfitBlock`)."""
    html = open(os.path.join(TB.HERE, 'flat215-demo', 'index.html'), encoding='utf-8').read()
    block = html[html.index('// CAMFIT START'):html.index('// CAMFIT END')]
    assert TB.camfit_sig() == hashlib.sha256(block.encode('utf-8')).hexdigest()[:16]


def test_build_stamp_shape():
    import build_stamp as BS
    s = BS.stamp()
    assert re.fullmatch(r'[0-9a-f]{10}\.[0-9a-f]{10}', s), s
    assert BS.rules_of(s) == s.split('.')[1] and BS.rules_of(None) == '' 

def test_cams_budget_scales_with_rounds_and_fits_stage():
    """Срок растёт с числом кругов (кусков на процесс), но не выходит за срок стадии минус прошедшее и хвост (T-20261111-23)."""
    assert TB.cams_budget(3, 4) == TB.CAMS_BASE_S + TB.CAMS_ROUND_S             # один круг
    assert TB.cams_budget(8, 4) == TB.CAMS_BASE_S + 2 * TB.CAMS_ROUND_S
    assert TB.cams_budget(17, 4) == TB.CAMS_MAX_S                                # aOv8: 5 кругов — потолок
    assert TB.cams_budget(17, 4, stage_s=180, elapsed=40) == 180 - 40 - TB.CAMS_TAIL_S
    assert TB.cams_budget(17, 4, stage_s=180, elapsed=200) == 0
    import re                                                                    # срок стадии сборки конвейера и перевыпуска
    src = open(os.path.join(HERE, '..', '..', 'floorplan', 'worker.py'), encoding='utf-8').read()
    assert TB.CAMS_MAX_S + TB.CAMS_TAIL_S <= float(re.search(r'bundle_timeout_s: float = ([\d.]+)', src).group(1))


def test_rt_watch_queues_models_without_copy(tmp_path):
    """Сторож лёгких копий (T-20261111-23): модели вариантов без обеих копий — в очередь ночи без повторов, строка WARN с числом."""
    data = tmp_path / 'bundle.json'
    item = lambda m: {'role': 'диван', 'sku': {'msid': m}}  # noqa: E731
    TB.write_atomic(str(data), {'rules': {}, 'variants': [{'id': 's1', 'items': [item('1_a'), item('1_b')]}, {'id': 's2', 'items': [item('1_c')]}]})
    tab = tmp_path / 'rt.json'
    tab.write_text(json.dumps({'meshes': {'1_a': {'size': 1, 'size-lite': 1}, '1_b': {'size': 1}}}), encoding='utf-8')
    q = tmp_path / 'q' / 'trial.txt'
    line = TB.rt_watch(str(data), str(tab), str(q))
    assert line.startswith('WARN:trial_rt: без лёгкой копии 2 из 3') and '1_b 1_c' in line and '2 новых' in line, line
    assert TB.rt_watch(str(data), str(tab), str(q)).endswith(f'0 новых ({q})')
    assert q.read_text().split() == ['1_b', '1_c']
    tab.write_text(json.dumps({'meshes': {m: {'size': 1, 'size-lite': 1} for m in ('1_a', '1_b', '1_c')}}), encoding='utf-8')
    assert TB.rt_watch(str(data), str(tab), str(q)) == 'лёгкие копии моделей тура: 3 из 3'
    assert TB.rt_watch(str(data), str(tmp_path / 'нет.json'), str(q)).startswith('WARN:trial_rt: сторож')


def test_cams_jobs_respects_outer_slot(monkeypatch):
    monkeypatch.delenv('TRIAL_CAMS_JOBS', raising=False)
    monkeypatch.delenv('HEAVY_SLOT_CORES', raising=False)
    assert TB.cams_jobs() == TB.CAMS_JOBS
    monkeypatch.setenv('HEAVY_SLOT_CORES', '2')
    assert TB.cams_jobs() == 2
    monkeypatch.setenv('TRIAL_CAMS_JOBS', '1')
    assert TB.cams_jobs() == 1


def test_main_out_prints_json_last(tmp_path, monkeypatch, capsys):
    """Конвейер и перевыпуск читают ПОСЛЕДНЮЮ строку вывода: строка ракурсов — до неё."""
    monkeypatch.setattr(TB, 'build', lambda *a, **k: {'rooms_geo': {'living': {}}, 'variants': []})
    got_old = []
    monkeypatch.setattr(TB, 'add_cams', lambda path, tokens, old=None: got_old.append(old) or 'ракурсы окна в данных: вариантов 0')
    res = tmp_path / 'r.json'
    res.write_text('{}')
    monkeypatch.setattr(sys, 'argv', ['trial_bundle.py', JOB, str(res), '--out', str(tmp_path / 'b.json')])
    assert TB.main() == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[0].startswith('ракурсы окна') and json.loads(lines[-1])['ok'] is True
    assert got_old == [None]                                        # без `--old` — всё считается, как раньше


def test_main_old_flag_passes_previous_version_to_add_cams(tmp_path, monkeypatch, capsys):
    """R1: `--old <файл>` читается и уходит в `add_cams(old=…)`; сломанный файл — None (не валит сборку); с `--no-cams` не читается."""
    monkeypatch.setattr(TB, 'build', lambda *a, **k: {'rooms_geo': {'living': {}}, 'variants': []})
    got_old = []
    monkeypatch.setattr(TB, 'add_cams', lambda path, tokens, old=None: got_old.append(old) or 'ракурсы окна в данных: вариантов 0')
    res = tmp_path / 'r.json'
    res.write_text('{}')
    prev = tmp_path / 'prev.json'
    prev.write_text('{"variants": [{"id": "set1"}]}')
    for extra in (['--old', str(prev)], ['--old', str(tmp_path / 'нет.json')], ['--old', str(prev), '--no-cams']):
        monkeypatch.setattr(sys, 'argv', ['trial_bundle.py', JOB, str(res), '--out', str(tmp_path / 'b.json')] + extra)
        assert TB.main() == 0
    assert got_old == [{'variants': [{'id': 'set1'}]}, None]


def test_door_between_two_neighbours_does_not_refuse_core():
    """T-20261111-03/2 (rgK5… p3 Bedroom 5): контур спальни дотянулся щепкой 20 см у торца стены до двери душевой в холл —
    центр двери вне пола спальни, в полу двух соседей. Дверь «наша» (вся ширина у контура), но ядру поставить её некуда —
    был отказ ядра (`opening_unplaced`). Теперь ядро есть; дверь в полу одного соседа (общая стена) по-прежнему обязана встать."""
    bed = room('b', 'bedroom', [(0, 100), (300, 100), (300, 60), (320, 60), (320, 100), (400, 100), (400, 500), (0, 500)],
               name='Bedroom 5')
    shower = room('s', 'other', [(200, 0), (330, 0), (330, 80), (200, 80)], name='Shower Room')
    hall = room('h', 'hall', [(322, 0), (500, 0), (500, 98), (322, 98)], name='Hall')
    own = [op('door', (100, 500), 90), op('window', (0, 300), 120, True)]
    p = panel('p3', [bed, shower, hall], own + [op('door', (325, 75), 50)])
    ours, _ = TB.TR._openings_of(p, bed, TB.TR.rules())
    assert [o['_idx'] for o in ours if o.get('_between')] == [2]
    g = TB.core_geometry(p, bed, TB.TR.rules())
    assert (round(float(g['w'])), round(float(g['d']))) == (400, 400)
    lone = panel('p3', [bed, hall], own + [op('door', (325, 75), 50)])     # в полу одного соседа — своя дверь общей стены
    with pytest.raises(TB.TR.Refusal):
        TB.core_geometry(lone, bed, TB.TR.rules())


def test_swatch_on_plan_goods_only_hex():
    """T-20261112-29: цвет товара по фото — каждому предмету с плиткой; в данных страницы только '#rrggbb' на месте товара."""
    vs = [{'items': [{'sku': {'img': 'img/a.jpg'}}, {'sku': {'img': 'img/b.jpg', 'swatch': '#010203'}}, {'sku': {}}],
           'decor': [{'sku': {'img': 'img/c.jpg'}}]}]
    n = TB.put_swatches(vs, lambda img: {'img/a.jpg': '#aabbcc', 'img/c.jpg': '#112233'}.get(img))
    assert n == 2 and vs[0]['items'][0]['sku']['swatch'] == '#aabbcc' and vs[0]['items'][1]['sku']['swatch'] == '#010203'
    assert 'swatch' not in vs[0]['items'][2]['sku'] and vs[0]['decor'][0]['sku']['swatch'] == '#112233'
    ok = {'variants': [{'items': [{'sku': {'swatch': '#aabbcc'}}]}]}
    TB.assert_public(ok, [], goods=True)
    for bad in ('red', '#AABBCC', '#aabbcc"', 7):
        with pytest.raises(TB.BundleRefused):
            TB.assert_public({'variants': [{'items': [{'sku': {'swatch': bad}}]}]}, [], goods=True)


def test_pid_public_product_key_shape_stability_and_boundaries():
    """T-20261118-03/9: `pid` — `p1:` + 24 hex от нормализованного `sid`; один товар — один ключ между сборками и источниками (`a:b` = `a_b`),
    разные товары — разные; пусто — нет ключа; в `sid`/`msid` он не попадает; на месте товара (предмет, лента) допустим только такого вида."""
    p = TB.pid_of('112923_10843920060343119175')
    assert re.fullmatch(r'p1:[0-9a-f]{24}', p) and p == TB.pid_of('112923_10843920060343119175') == TB.PID_NS + p[3:]
    assert TB.pid_of('1:2') == TB.pid_of('1_2') != TB.pid_of('1_3') and TB.pid_of(None) is None and TB.pid_of('') is None
    assert '112923' not in p                                               # ключ поставщика в нём не виден
    sk = {'name': 'К', 'pid': 'p1:' + '0' * 24}
    assert TB.put_pid(sk, None) is sk and 'pid' not in sk                  # товар сменился на безымянный — прежний ключ не остаётся
    ok = {'variants': [{'items': [{'sku': {'pid': p}}]}], 'feeds': {'ковёр': [{'pid': p}]}, 'sofa_feed': [{'pid': p}]}
    TB.assert_public(ok, [], goods=True)
    for bad in ('1_2', 'p1:XYZ', p.upper(), p + '0', 5, None):
        with pytest.raises(TB.BundleRefused, match='shop_leak'):
            TB.assert_public({'variants': [{'items': [{'sku': {'pid': bad}}]}]}, [], goods=True)


def test_pid_is_the_only_difference_prices_and_geometry_do_not_depend_on_it(monkeypatch):
    """Сборка с `pid` и без него (ключ отключён) отличается ТОЛЬКО самим полем: цены, названия, размеры, места, ленты, `msid` — те же;
    у каждого предмета с товаром `sid` из строки сцены есть `pid`, `sid` в данных нет (`NEVER_KEYS`), `pid` ни разу не равен `msid`."""
    flat = flat_with_bedrooms()
    with_pid = TB.build(JOB, flat, scene_for(flat), ctx=GCTX, parts=[goods_bedroom_part()])
    monkeypatch.setattr(TB, 'pid_of', lambda sid: None)
    without = TB.build(JOB, flat, scene_for(flat), ctx=GCTX, parts=[goods_bedroom_part()])

    def strip(o):
        if isinstance(o, dict):
            return {k: strip(v) for k, v in o.items() if k != 'pid'}
        return [strip(x) for x in o] if isinstance(o, list) else o
    assert strip(with_pid) == strip(without)
    assert not any('pid' in sk for v in without['variants'] for it in v['items'] for sk in [it['sku']])
    items = [it for v in with_pid['variants'] for it in v['items']]
    sofa = next(it for it in items if it['role'] == 'диван')['sku']
    assert sofa['pid'] == (TB.PID_NS + hashlib.sha256((TB.PID_NS + '1_2').encode()).hexdigest()[:24])
    bed = next(it for v in with_pid['variants'] if v['room_id'] == 'bedroom-1' for it in v['items'])['sku']
    assert bed['pid'].startswith('p1:') and bed['pid'] != sofa['pid']
    assert all(it['sku'].get('pid') != it['sku'].get('msid') and 'sid' not in it['sku'] and '_sid' not in it['sku'] for it in items)


def test_carried_pids_only_by_unique_photo_tile_never_by_name():
    """T-20261118-03/9: перенесённый предмет без ключа (тур до `pid`) получает его только по плитке фото из строки витрины и только если у
    всех строк с этой плиткой один `sid`; по названию и размеру — никогда; чужие `pid` не трогаем."""
    demo = {'living': {'ковёр': [{'sid': 'R:1', 'name': 'Ковёр A', 'img': 'img/aaaaaaaaaaaaaaaa.jpg', 'w': 230, 'd': 160},
                                 {'sid': 'R_2', 'name': 'Ковёр B', 'img': 'img/bbbbbbbbbbbbbbbb.jpg', 'w': 230, 'd': 160},
                                 {'sid': 'R_3', 'name': 'Ковёр C', 'img': 'img/bbbbbbbbbbbbbbbb.jpg', 'w': 230, 'd': 160}]},
            'bedroom': {'ковёр': [{'sid': 'R_1', 'name': 'Ковёр A', 'img': 'img/aaaaaaaaaaaaaaaa.jpg', 'w': 230, 'd': 160}]}}
    a = {'name': 'Ковёр A', 'img': 'img/aaaaaaaaaaaaaaaa.jpg', 'w': 230, 'd': 160}
    b = {'name': 'Ковёр B', 'img': 'img/bbbbbbbbbbbbbbbb.jpg', 'w': 230, 'd': 160}            # одна плитка у двух товаров — неоднозначно
    same_name = {'name': 'Ковёр A', 'img': 'img/cccccccccccccccc.jpg', 'w': 230, 'd': 160}   # то же имя и размер, плитки в витрине нет
    own = {'name': 'Ковёр A', 'img': 'img/aaaaaaaaaaaaaaaa.jpg', 'pid': 'p1:' + 'f' * 24}
    vs = [{'items': [{'sku': a}, {'sku': b}, {'sku': same_name}, {'sku': own}, {'sku': None}], 'decor': [{'sku': dict(a)}]}]
    assert TB.carried_pids(vs, demo) == {'set': 2, 'none': 1, 'ambiguous': 1}
    assert a['pid'] == TB.pid_of('R_1') and vs[0]['decor'][0]['sku']['pid'] == TB.pid_of('R_1')    # `R:1` и `R_1` — один товар
    assert 'pid' not in b and 'pid' not in same_name and own['pid'] == 'p1:' + 'f' * 24
    assert TB.carried_pids([{'items': [{'sku': {'img': 'img/aaaaaaaaaaaaaaaa.jpg'}}]}], None) == {'set': 0, 'none': 1, 'ambiguous': 0}


def test_carried_items_get_colour_family_by_sku_scene():
    """T-20261112-53: у предмета, перенесённого перевыпуском из старого тура (нет `fam` и артикула), семья цветов — тем же
    `sku_scene.family`, что у сборки: артикул — из строки витрины (название + модель); свой `fam` и чужой товар не трогаем."""
    demo = {'living': {'диван': [{'name': 'Викс Синий', 'msid': '1_own', 'sid': '1:own', 'fam': '1_rep'},
                                 {'name': 'Викс Серый', 'msid': '1_rep', 'sid': '1:rep'}]}}
    own, rep_sku = {'name': 'Викс Синий', 'msid': '1_own'}, {'name': 'Викс Серый', 'msid': '1_rep'}
    other = {'name': 'Викс Синий', 'msid': '9_x'}                         # то же название, другая модель — не тот товар
    kept = {'name': 'Викс Синий', 'msid': '1_own', 'fam': '1_keep'}
    vs = [{'items': [{'sku': own}, {'sku': rep_sku}, {'sku': other}, {'sku': None}], 'decor': [{'sku': kept}]}]
    rep = {'1_own': '1_rep', '1_rep': '1_rep'}
    assert TB.carried_fams(vs, demo, rep) == 1
    assert own['fam'] == '1_rep' and 'fam' not in rep_sku and 'fam' not in other and kept['fam'] == '1_keep'
    assert not any('_sid' in s for s in (own, rep_sku, other, kept))      # ключ товара — только на время расчёта
    assert TB.carried_fams(vs, None, rep) == 0


def test_carried_items_get_yaw_from_live_orient():
    """Z95 п.8: перевыпуск переносит мебель со старым `yaw`; новое решение о переде (orient.json прода) ставится той же живой частью
    сборки (`sku_scene.yaw`) — комод 90→270, тумба без поворота получает его, модель без записи остаётся как была."""
    import sku_scene as SS
    orient = {'93965_x': {'yaw': 270}, '15540_x': {'yaw': 0}}
    komod, tumba = {'msid': '93965_x', 'yaw': 90.0}, {'msid': '15540_x', 'yaw': 180.0}
    bez_yaw, chuzhoj = {'msid': '93965_x'}, {'msid': '7_none', 'yaw': 45.0}
    vs = [{'items': [{'sku': komod}, {'sku': None}], 'decor': [{'sku': tumba}]}, {'items': [{'sku': bez_yaw}, {'sku': chuzhoj}]}]
    assert TB.carried_yaw(vs, lambda skus: {'yaw': SS.yaw(skus, orient, {})}) == {'yaw': 3, 'skus': 4}
    assert (komod['yaw'], tumba['yaw'], bez_yaw['yaw'], chuzhoj['yaw']) == (270.0, 0.0, 270.0, 45.0)
    assert TB.carried_yaw(vs, lambda skus: {'yaw': SS.yaw(skus, orient, {})}) == {'yaw': 0, 'skus': 4}   # повтор — без изменений
    assert TB.carried_yaw(vs, None) == {'yaw': 0, 'skus': 4} and TB.carried_yaw([], len) == {'yaw': 0, 'skus': 0}


def test_carried_yaw_keeps_tint_and_family():
    """21.12: живая часть сборки снимает `tint`/`fam` у товара без ключа `_sid` (перенесённый предмет) — carried_yaw берёт из неё только
    поворот; подкраска «Дуб Золотистый» и семья цветов остаются, как были в прежнем туре."""
    tumba = {'msid': '15540_x', 'yaw': 180.0, 'tint': [1.079, 1.64, 1.32], 'fam': '1_rep', 'name': 'Кимбол'}

    def live(skus):                                       # как scene_live: tint и fam снимаются у всех, ставятся только по `_sid`
        for sk in skus:
            sk.pop('tint', None)
            sk.pop('fam', None)
            sk['yaw'] = 0.0
        return {}
    assert TB.carried_yaw([{'items': [{'sku': tumba}]}], live) == {'yaw': 1, 'skus': 1}
    assert tumba == {'msid': '15540_x', 'yaw': 0.0, 'tint': [1.079, 1.64, 1.32], 'fam': '1_rep', 'name': 'Кимбол'}


# ───────── предложение room_catalog (T-20261112-96/3, Codex В2): на странице — ровно поставленный товар ─────────

RC_ROWS = {'5_bed': ['5', 'bed', 'Кровать divan.ru Нордик 160 Бежевый', 'divan.ru', '18990.00',
                     'https://xf.gdeslon.ru/cm/d9/?mid=5&goto=https%3A%2F%2Fwww.divan.ru%2Fp', 'https://cdn.example/n.jpg', 'https://cdn.example/n-hd.jpg'],
           '5_nourl': ['5', 'nourl', 'Тумба Икс', 's', '5000', 'http://bad', None, None],
           '5_free': ['5', 'free', 'Кровать без цены', 's', None, 'https://x.example/a', 'https://cdn.example/f.jpg', None]}


def test_room_goods_exact_offer_from_room_catalog(monkeypatch):
    """Кровать `room_catalog`: своё название, магазин, цена, ПАРТНЁРСКАЯ ссылка, фото (плитка по адресу банка, затем строки);
    без цены / нет среди показываемых — None; ссылка не https — без ссылки."""
    monkeypatch.setattr(TB.TD, '_names_en', lambda it, role: {'name_en': 'Nordic bed 160', 'colour_en': 'beige'})
    monkeypatch.setattr(TB, 'demo_img', lambda us: None)
    g = TB.room_goods('5_bed', 'кровать', 'bedroom', bank={}, rows=RC_ROWS)
    assert g == {'name': 'Кровать divan.ru Нордик 160 Бежевый', 'name_en': 'Nordic bed 160', 'colour_en': 'beige', 'price': 18990, 'img': None,
                 'url': RC_ROWS['5_bed'][5], 'shop': 'divan.ru', '_imgs': ['https://cdn.example/n.jpg', 'https://cdn.example/n-hd.jpg']}
    seen = []
    monkeypatch.setattr(TB, 'demo_img', lambda us: seen.append(list(us)) or 'img/0123456789abcdef.jpg')
    g = TB.room_goods('5_bed', 'кровать', 'bedroom', bank={'5_bed': {'img': 'https://bank.example/b.jpg'}}, rows=RC_ROWS)
    assert g['img'] == 'img/0123456789abcdef.jpg' and seen[-1][0] == 'https://bank.example/b.jpg'      # адрес банка — первым (ночь качает банк)
    assert TB.room_goods('5_nourl', 'тумба прикроватная', 'bedroom', bank={}, rows=RC_ROWS)['url'] is None
    assert TB.room_goods('5_free', 'кровать', 'bedroom', bank={}, rows=RC_ROWS) is None
    assert TB.room_goods('9_gone', 'кровать', 'bedroom', bank={}, rows=RC_ROWS) is None
    assert TB.room_goods(None, 'кровать', 'bedroom', bank={}, rows=RC_ROWS) is None


def test_room_rows_one_query_per_room_by_shown_where(monkeypatch):
    monkeypatch.setattr(TB, '_ROOM_ROWS', {})
    qs = []

    def get(q):
        qs.append(q)
        return [list(RC_ROWS['5_bed'])]
    assert set(TB.room_rows('bedroom', get)) == {'5_bed'} and TB.room_rows('bedroom', get) and len(qs) == 1
    assert "room='bedroom'" in qs[0] and 'missing_runs' in qs[0] and 'photo_alive' in qs[0]      # показ — тем же предикатом, что отбор
    TB.room_rows('hall', get)
    assert len(qs) == 2 and "room='hall'" in qs[1]


def test_offer_states_by_origin_and_mid_eid_collision():
    """Одинаковый ключ «mid_eid» в `products`, спальне и прихожей — три разных товара: источник решает `offer_origin`. Состояния:
    available / media_missing (адреса фото — в очередь) / gone / catalog_down (не «ушёл») / no_resolver; счёт по источникам."""
    prod = {'5_bed': {'name': 'Товар products', 'price': 1, 'img': 'img/aaaaaaaaaaaaaaaa.jpg', 'url': 'https://p.example/a', 'shop': 'p'}}
    room = {('5_bed', 'bedroom'): {'name': 'Кровать спальни', 'price': 2, 'img': None, 'url': 'https://r.example/a', 'shop': 'r',
                                   '_imgs': ['https://cdn.example/x.jpg']},
            ('5_bed', 'hall'): {'name': 'Вешалка прихожей', 'price': 3, 'img': 'img/bbbbbbbbbbbbbbbb.jpg', 'url': 'https://h.example/a', 'shop': 'h'}}
    G = TB._Goods(lambda sid, role: prod.get(sid), lambda sid, role, rm: room.get((sid, rm)))
    assert G.offer('5_bed', 'кровать') == ('available', prod['5_bed'])
    assert G.offer('5_bed', 'кровать', 'нечто') == ('available', prod['5_bed'])                  # чужой источник — products, как было
    st, g = G.offer('5_bed', 'кровать', 'room_catalog:bedroom')
    assert (st, g['name'], '_imgs' in g) == ('media_missing', 'Кровать спальни', False) and G.want_img == {'5_bed': ['https://cdn.example/x.jpg']}
    assert G.offer('5_bed', 'вешалка', 'room_catalog:hall')[1]['name'] == 'Вешалка прихожей'
    assert G.offer('9_x', 'кровать', 'room_catalog:bedroom') == ('gone', None)
    assert G.states == {'products': {'available': 2}, 'room_catalog:bedroom': {'media_missing': 1, 'gone': 1},
                        'room_catalog:hall': {'available': 1}}
    assert room[('5_bed', 'bedroom')]['_imgs']                                                    # резолвер не портится

    def down(sid, role, rm):
        raise RuntimeError('catalog_items: SQL упал')
    G2 = TB._Goods(lambda sid, role: prod.get(sid), down)
    assert G2.offer('5_bed', 'кровать', 'room_catalog:bedroom') == ('catalog_down', None) and G2.down
    assert TB._Goods(lambda sid, role: None, None).offer('5_bed', 'кровать', 'room_catalog:bedroom') == ('no_resolver', None)


ROOM_G = {'5_bed': {'name': 'Кровать divan.ru Нордик 160 Бежевый', 'name_en': 'Nordic bed 160', 'colour_en': 'beige', 'price': 18990, 'img': None,
                    'url': 'https://xf.gdeslon.ru/cm/d9/?goto=n', 'shop': 'divan.ru', '_imgs': ['https://cdn.example/n.jpg'],
                    'msid': 'ЧУЖАЯ', 'w': 1, 'sleep_w': 1}}        # лишние поля резолвера модель и размеры не трогают


def _rc_part(sid='5_bed'):
    p = goods_bedroom_part(sid)
    p['variants'][0]['items'][0]['sku']['offer_origin'] = 'room_catalog:bedroom'
    return p


def _rc_build(room_goods, demo=None):
    flat = flat_with_bedrooms()
    q, stats = [], {}
    ctx = {**GCTX, 'goods': lambda sid, role: {'name': 'Товар products с тем же ключом', 'price': 1, 'img': 'img/aaaaaaaaaaaaaaaa.jpg',
                                                'url': 'https://p.example/a', 'shop': 'p'} if sid == '5_bed' else GCTX['goods'](sid, role),
           'room_goods': room_goods, 'img_queue': lambda want: q.append(dict(want)) or len(want),
           **({'demo_feeds': lambda: demo} if demo else {})}
    d = TB.build(JOB, flat, scene_for(flat), ctx=ctx, parts=[_rc_part()], stats=stats)
    bed = next(it for v in d['variants'] if v['room_id'] == 'bedroom-1' for it in v['items'])
    return d, bed, stats, q


SHOWCASE = {'bedroom': {'кровать': [{'sid': '8_show', 'name': 'Кровать витрины', 'w': 160, 'd': 200, 'h': 90, 'styles': ['сканди'],
                                     'style': 'сканди', 'msid': 'm-show', 'img': 'img/cccccccccccccccc.jpg', 'url': 'https://s.example/a',
                                     'shop': 'Витрина', 'price': 7000}]}}


def test_room_catalog_bed_on_page_is_the_placed_offer():
    """Сквозной инвариант (Codex В2): кровать `room_catalog` на странице — её название, цена, партнёрская ссылка, магазин, английское
    название (как у гостиной: цена — рубли + `money_en`); `msid/w/d/h/sleep_w` и место — поставленные; товар `products` с тем же
    ключом не берётся; фото без плитки — в очередь кэша, не подмена витринной."""
    part = _rc_part()['variants'][0]['items'][0]
    d, bed, stats, q = _rc_build(lambda sid, role, room: dict(ROOM_G[sid]) if room == 'bedroom' and sid in ROOM_G else None, SHOWCASE)
    sk = bed['sku']
    assert (sk['name'], sk['name_en'], sk['price'], sk['url'], sk['shop']) == (
        ROOM_G['5_bed']['name'], 'Nordic bed 160', 18990, 'https://xf.gdeslon.ru/cm/d9/?goto=n', 'divan.ru')
    assert {k: sk[k] for k in ('msid', 'w', 'd', 'h', 'sleep_w')} == {k: part['sku'][k] for k in ('msid', 'w', 'd', 'h', 'sleep_w')}
    assert (bed['x'], bed['y'], bed['w'], bed['d']) == (part['x'], part['y'], part['w'], part['d']) and 'img' not in sk
    assert set(sk) <= TB.PUBLIC_SKU_KEYS and not set(_walk_keys(d)) & TB.NEVER_KEYS
    assert d['trial']['goods'] is True and d['trial']['money_en'] == MONEY
    assert stats['offers']['room_catalog:bedroom'] == {'media_missing': 1} and stats['goods_from_feeds']['own'] == 1
    assert q == [{'5_bed': ['https://cdn.example/n.jpg']}] and stats['img_queued'] == {'new': 1, 'want': 1}


def test_room_catalog_gone_or_down_keeps_placed_bed_without_showcase_swap():
    """Ушла из продажи или каталог недоступен — кровать остаётся поставленной моделью и размером (нейтральное имя, без цены и ссылки),
    витринная кровать по месту её не подменяет; сбой каталога — флаг `goods_unavailable`."""
    part = _rc_part()['variants'][0]['items'][0]

    def down(sid, role, room):
        raise RuntimeError('catalog_items: SQL упал')
    for fn, flag in ((lambda sid, role, room: None, False), (down, True)):
        d, bed, stats, q = _rc_build(fn, SHOWCASE)
        sk = bed['sku']
        assert {k: sk[k] for k in ('msid', 'w', 'd', 'h', 'sleep_w')} == {k: part['sku'][k] for k in ('msid', 'w', 'd', 'h', 'sleep_w')}
        assert not {'price', 'url', 'shop', 'img'} & set(sk) and sk['name'].startswith('Кровать 160 см')
        # сбой — без товара и предметы гостиной (у них тоже свой ключ): ни один не подменён
        assert stats['goods_from_feeds']['slot'] == 0 and stats['goods_from_feeds']['own'] == (5 if flag else 1) and q == []
        assert ('goods_unavailable' in d['trial']['flags']) is flag


def test_img_queue_merges_caps_and_night_cache_takes_it(tmp_path, monkeypatch):
    """Очередь фото: слияние, повтор — не новый, потолок; ночная докачка берёт очередь вместе с банком, получивший плитку уходит."""
    qp = str(tmp_path / 'q' / 'img-queue.json')
    assert TB.queue_images({'1_a': ['//a1', '//a2']}, qp) == 1 and TB.queue_images({'1_a': ['//a1'], '2_b': ['//b']}, qp) == 1
    assert TB.read_img_queue(qp) == {'1_a': ['//a1'], '2_b': ['//b']} and TB.queue_images({}, qp) == 0
    monkeypatch.setattr(TB, 'IMG_QUEUE_CAP', 2)
    TB.queue_images({'3_c': ['//c']}, qp)
    assert list(TB.read_img_queue(qp)) == ['2_b', '3_c']
    d = str(tmp_path / 'img')
    os.makedirs(d)

    def fetch(urls, imgdir):
        for u in urls:
            if u == '//c':
                _tile(imgdir, u)
        return {'got': {}, 'fail': {}}
    st = TB.cache_bank_images({}, media=lambda m, e: None, fetch=fetch, imgdir=d, log=lambda s: None, queue=qp)
    assert st['sources']['queue'] == 2 and st['tiled_after'] == 1 and TB.read_img_queue(qp) == {'2_b': ['//b']} and st['queue_left'] == 1


def test_carried_pids_catalog_tiles_union_and_refusal():
    """T-20261118-03/9: плитки всего каталога (`catalog_tiles`) дополняют строки витрины; одна плитка у двух товаров из любого источника — неоднозначно."""
    a = {'name': 'Ковёр Д', 'img': 'img/dddddddddddddddd.jpg'}
    b = {'name': 'Ковёр Е', 'img': 'img/eeeeeeeeeeeeeeee.jpg'}
    c = {'name': 'Ковёр Ж', 'img': 'img/ffffffffffffffff.jpg'}
    demo = {'living': {'ковёр': [{'sid': 'R_9', 'img': 'img/eeeeeeeeeeeeeeee.jpg'}]}}
    tiles = {'img/dddddddddddddddd.jpg': {'R_4'}, 'img/eeeeeeeeeeeeeeee.jpg': {'R_8'}}
    assert TB.carried_pids([{'items': [{'sku': a}, {'sku': b}, {'sku': c}]}], demo, tiles) == {'set': 1, 'none': 1, 'ambiguous': 1}
    assert a['pid'] == TB.pid_of('R_4') and 'pid' not in b and 'pid' not in c


# ——— ОДНА КАРТОЧКА НА pid (T-20261119-07/5 п.2, план product-names-01) ———
def _uc_card(sid, name, price=1000, **kw):
    c = {'name': name, 'name_en': 'EN ' + name, 'price': price, 'img': 'img/aaaaaaaaaaaaaaaa.jpg', 'url': 'https://s/x', 'shop': 'S',
         'w': 100, 'd': 50, 'h': 80, 'msid': 'm1', 'pid': TB.pid_of(sid), '_sid': sid, **kw}
    return c


def _uc_data(var_name='Кровать Далти-П', feed_name='Кровать Далти', **feed_kw):
    sid = '1_100'
    var = {'room_id': 'bedroom-1', 'style': 'лофт', 'items': [{'role': 'кровать', 'sku': _uc_card(sid, var_name)}], 'decor': []}
    row = {k: v for k, v in _uc_card(sid, feed_name, **feed_kw).items() if k != '_sid'}
    return sid, [var], {'bedroom-1:кровать': [row]}


def _uc_live(sid, name='Кровать Далти-П', price=1200):
    g = {'name': name, 'name_en': 'EN ' + name, 'price': price, 'img': 'img/bbbbbbbbbbbbbbbb.jpg', 'url': 'https://s/live', 'shop': 'S'}
    return lambda s, role: dict(g) if s == sid else None


def test_unify_cards_one_name_from_live_catalog_everywhere():
    sid, variants, feeds = _uc_data()
    st = TB.unify_cards(variants, feeds, _uc_live(sid), [sid])
    card, row = variants[0]['items'][0]['sku'], feeds['bedroom-1:кровать'][0]
    assert card['name'] == row['name'] == 'Кровать Далти-П'
    assert card['name_en'] == row['name_en'] and card['price'] == row['price'] == 1200
    assert card['img'] == row['img'] == 'img/bbbbbbbbbbbbbbbb.jpg' and card['url'] == row['url'] == 'https://s/live'
    assert st['names_unified'] == 1 and st['live_cards'] == 1 and st['names_conflict'] == 0 and st['identity_suspect'] == 0
    assert card['msid'] == 'm1' and (card['w'], card['d'], card['h']) == (100, 50, 80)      # модель и размеры сцены не тронуты


def test_unify_cards_counts_names_that_differ_from_live_catalog_even_when_all_copies_agree():
    """Сторож «тур = каталог» (T-20261119-97): все копии несут ОДНО, но устаревшее имя (магазин переименовал) — внутри файла расхождения нет, а от каталога — есть:
    считается `names_catalog`, имя исправлено; совпало с каталогом — 0 (повтор не считает дважды)."""
    sid, variants, feeds = _uc_data(var_name='Кровать Далти', feed_name='Кровать Далти')
    st = TB.unify_cards(variants, feeds, _uc_live(sid, 'Кровать Далти-П'), [sid])
    assert variants[0]['items'][0]['sku']['name'] == feeds['bedroom-1:кровать'][0]['name'] == 'Кровать Далти-П'
    assert st['names_catalog'] == 1 and st['names_unified'] == 0 and st['names_conflict'] == 0
    assert TB.unify_cards(variants, feeds, _uc_live(sid, 'Кровать Далти-П'), [sid])['names_catalog'] == 0
    assert TB.unify_cards(variants, feeds, lambda s, r: None, [sid])['names_catalog'] == 0        # каталога нет — сравнивать не с чем


def test_reissue_check_counts_names_that_differ_between_demo_and_tours(tmp_path):
    """Сторож перевыпуска (`tour_reissue_check.check_names`): по всем собранным турам число товаров, у которых название не равно /demo; совпало — 0 и без WARN."""
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), '..', 'ops'))
    import tour_reissue_check as TRC
    pid = TB.pid_of('1_b')
    demo = {'feeds': {'bedroom:кровать': [{'sid': '1_b', 'name': 'Далти 160'}, {'sid': '2_c', 'name': 'Шкаф'}]}}
    for jid, nm in (('t1', 'Далти-П 160'), ('t2', 'Далти 160')):
        (tmp_path / jid).mkdir()
        (tmp_path / jid / 'bundle-new.json').write_text(json.dumps({'feeds': {'bedroom:кровать': [{'pid': pid, 'name': nm, 'price': 1}]}}))
    rows = [{'id': 't1', 'status': 'published'}, {'id': 't2', 'status': 'published'}, {'id': 't3', 'status': 'skipped'}]
    line, warns = TRC.check_names(rows, tmp_path, demo)
    assert 'туров 2' in line and 'с разным названием 1' in line and len(warns) == 1 and 'WARN:tour_reissue: названия: у 1 товаров' in warns[0]
    demo['feeds']['bedroom:кровать'][0]['name'] = 'Далти-П 160'
    (tmp_path / 't2' / 'bundle-new.json').write_text(json.dumps({'feeds': {'bedroom:кровать': [{'pid': pid, 'name': 'Далти-П 160', 'price': 1}]}}))
    line, warns = TRC.check_names(rows, tmp_path, demo)
    assert 'с разным названием 0' in line and warns == []


def test_demo_and_tour_take_name_from_one_rule(monkeypatch, tmp_path):
    """Витрина (`product_names.unify`, финальный проход сборки /demo) и тур (`catalog_goods` / `room_goods`) дают ОДНО название одного товара — и когда банк отстал от фида
    (live 19.11: /demo «Далти», туры «Далти-П»). Лишние пробелы фида (табуляция) схлопываются одинаково."""
    import catalog_media as CM
    import product_names as PN
    name = 'Кровать divan.ru Далти-П 160\tВелюр Серый'
    cat = {('1', 'b'): {'name': name, 'price': 900, 'url': 'https://c/x', 'shop': 'S', 'state': 'available'}}
    monkeypatch.setattr(CM, 'media', lambda mid, eid: cat.get((str(mid), str(eid))))
    monkeypatch.setattr(TB.TD, '_names_en', lambda it, role: {'name_en': 'Bed'})
    bank = tmp_path / 'b.json'
    bank.write_text(json.dumps({'sets': [{'items': {'кровать': {'mid': 1, 'eid': 'b', 'name': 'Кровать divan.ru Далти 160 Велюр Серый', 'price': 800, 'url': 'https://bank.example/x'}}}]}))
    idx = TB.bank_index([str(bank)])
    tour = TB.catalog_goods('1_b', 'кровать', idx)['name']
    room = TB.room_goods('1_b', 'кровать', 'bedroom', bank={}, rows={'1_b': ('1', 'b', name, 'S', 900, 'https://c/x', 'https://i/x.jpg', None)})['name']
    N = PN.Names({('1', 'b'): cat[('1', 'b')]}, {})
    demo = {'feeds': {'bedroom:кровать': [{'sid': '1_b', 'name': 'Кровать divan.ru Далти 160 Велюр Серый'}]}}
    assert PN.unify(demo, N)['fixed'] == 1
    assert tour == room == demo['feeds']['bedroom:кровать'][0]['name'] == 'Кровать divan.ru Далти-П 160 Велюр Серый'


def test_whitespace_in_names_one_rule_when_catalog_has_no_name_tour_and_demo():
    """T-20261119-105/1: у товара нет каталожного названия (ушёл из продажи, банк) — имя из банка/ленты всё равно чистится ТЕМ ЖЕ правилом `product_names.clean`:
    табуляция, двойной пробел, NBSP, пробелы по краям → один пробел; обычное имя не меняется. Тур (`unify_cards`) и витрина (`product_names.unify`) дают одно и то же (live 19.11:
    «Лео Кровать 160*200<TAB>Вельвет Корд» в турах и /demo)."""
    import product_names as PN
    ok_name = 'Лео Кровать 160*200 Вельвет Корд'
    # тур: каталога нет, у карточки варианта и ленты «разные» по пробелам названия — после правила одно имя, не конфликт и не «переименование»
    sid, variants, feeds = _uc_data(var_name='Лео Кровать 160*200\tВельвет  Корд', feed_name='\u00a0Лео Кровать 160*200 Вельвет\u00a0Корд ')
    st = TB.unify_cards(variants, feeds, lambda s, r: None, [sid])
    assert variants[0]['items'][0]['sku']['name'] == feeds['bedroom-1:кровать'][0]['name'] == ok_name
    assert st['names_conflict'] == 0 and st['names_unified'] == 0 and st['identity_suspect'] == 0
    # строка ленты БЕЗ `pid` (товар без ключа — live 19.11, «Лео Кровать…<TAB>…» в лентах спален) тоже чистится: правило не зависит от наличия `pid`
    feeds['bedroom-1:кровать'].append({'name': 'Лео Кровать 160*200\tШенилл  Смарт серый', 'price': 19999})
    TB.unify_cards(variants, feeds, lambda s, r: None, [sid])
    assert feeds['bedroom-1:кровать'][-1]['name'] == 'Лео Кровать 160*200 Шенилл Смарт серый'
    # обычное имя тур не меняет
    sid, variants, feeds = _uc_data(var_name='Кровать Далти-П 160, Велюр', feed_name='Кровать Далти-П 160, Велюр')
    TB.unify_cards(variants, feeds, lambda s, r: None, [sid])
    assert variants[0]['items'][0]['sku']['name'] == feeds['bedroom-1:кровать'][0]['name'] == 'Кровать Далти-П 160, Велюр'
    # витрина: карточки с `sid`, каталожного названия нет — те же четыре случая и то же имя
    N = PN.Names({}, {})
    demo = {'feeds': {'k': [{'sid': '5_5', 'name': 'Лео Кровать 160*200\tВельвет Корд'}, {'sid': '5_6', 'name': 'Лео Кровать 160*200  Вельвет Корд'},
                            {'sid': '5_7', 'name': '\u00a0Лео Кровать 160*200 Вельвет Корд\u00a0'}, {'sid': '5_8', 'name': ' Лео Кровать 160*200 Вельвет Корд '},
                            {'sid': '5_9', 'name': ok_name, 'name_en': 'Bed'}]}}
    rep = PN.unify(demo, N)
    assert [r['name'] for r in demo['feeds']['k']] == [ok_name] * 5 and rep['ws'] == 4 and rep['fixed'] == 0 and demo['feeds']['k'][4]['name_en'] == 'Bed'
    assert PN.unify(demo, N)['ws'] == 0                     # повтор ничего не меняет
    assert PN.name_of('9_9', 'Свое\tимя ', N) == 'Свое имя'  # и запасное имя вызывающего (`flat215_demo`: роли комплекта)


def test_unify_cards_live_wins_over_variant_card_and_no_live_falls_back_to_variant():
    sid, variants, feeds = _uc_data(var_name='Кровать Далти', feed_name='Кровать Далти-П')
    TB.unify_cards(variants, feeds, _uc_live(sid, 'Кровать Далти-ПП'), [sid])
    assert variants[0]['items'][0]['sku']['name'] == feeds['bedroom-1:кровать'][0]['name'] == 'Кровать Далти-ПП'    # источник — каталог, не карточка варианта
    sid, variants, feeds = _uc_data(var_name='Кровать Далти', feed_name='Кровать Далти-П')
    st = TB.unify_cards(variants, feeds, lambda s, r: None, [sid])                       # каталога нет (ушёл/недоступен): первая карточка варианта
    assert variants[0]['items'][0]['sku']['name'] == feeds['bedroom-1:кровать'][0]['name'] == 'Кровать Далти'
    assert st['live_cards'] == 0 and st['names_unified'] == 1


def test_unify_cards_idempotent_and_swatch_follows_new_photo():
    sid, variants, feeds = _uc_data(swatch='#112233')
    TB.unify_cards(variants, feeds, _uc_live(sid), [sid])
    assert 'swatch' not in feeds['bedroom-1:кровать'][0]                                 # фото сменилось — цвет по фото считается заново
    snap = json.dumps([variants, feeds], sort_keys=True, ensure_ascii=False)
    st = TB.unify_cards(variants, feeds, _uc_live(sid), [sid])
    assert json.dumps([variants, feeds], sort_keys=True, ensure_ascii=False) == snap and st['names_unified'] == 0


def test_unify_cards_neutral_item_is_not_a_card_and_not_overwritten():
    sid = '1_100'
    neutral = {'name': 'Кровать 160 см', 'name_en': 'Bed 160 cm', 'pid': TB.pid_of(sid), '_sid': sid, 'msid': 'm1'}          # товара нет: без цены
    row = {k: v for k, v in _uc_card(sid, 'Кровать Далти').items() if k != '_sid'}
    variants = [{'room_id': 'bedroom-1', 'items': [{'role': 'кровать', 'sku': neutral}], 'decor': []}]
    TB.unify_cards(variants, {'bedroom-1:кровать': [row]}, _uc_live(sid, 'Кровать Далти'), [sid])
    assert neutral['name'] == 'Кровать 160 см' and 'price' not in neutral                # настоящее имя ленты не затёрто нейтральным и наоборот


def test_unify_cards_pid_only_in_decor_or_feed():
    sid = '2_200'
    lamp = _uc_card(sid, 'Лампа А')
    row = {k: v for k, v in _uc_card(sid, 'Лампа Б').items() if k != '_sid'}
    variants = [{'room_id': 'living', 'items': [], 'decor': [{'role': 'лампа', 'sku': lamp}]}]
    feeds = {'лампа': [row]}
    TB.unify_cards(variants, feeds, _uc_live(sid, 'Лампа В'), [sid])
    assert lamp['name'] == row['name'] == 'Лампа В'
    only = {'лампа': [row]}                                                              # товар только в ленте
    TB.unify_cards([], only, _uc_live(sid, 'Лампа Г'), [sid])
    assert only['лампа'][0]['name'] == 'Лампа Г'


def test_unify_cards_identity_suspect_quarantines_only_that_product():
    sid, variants, feeds = _uc_data(feed_name='Кровать Совсем Другая', w=260)           # название и габариты разошлись — не переименование
    other = {k: v for k, v in _uc_card('3_300', 'Кровать Ещё').items() if k != '_sid'}
    feeds['bedroom-1:кровать'].append(other)
    st = TB.unify_cards(variants, feeds, _uc_live(sid), [sid, '3_300'])
    assert st['identity_suspect'] == 1 and st['names_conflict'] == 0
    assert [r['name'] for r in feeds['bedroom-1:кровать']] == ['Кровать Ещё']            # из ленты вон; чужой товар на месте
    sk = variants[0]['items'][0]['sku']
    assert sk['name'] == TB.neutral_names('кровать')[0] and 'price' not in sk and 'img' not in sk   # в предмете — нейтральное «недоступен»


def test_unify_cards_residual_conflict_refuses_publication():
    sid, variants, feeds = _uc_data()
    real_cards = TB._cards_of

    def broken(v, f):                                                                    # сведение «не сработало»: ошибка кода → отказ, не молчаливая выдача
        out = real_cards(v, f)
        return [(dict(c, name='Кровать Иная') if w[0] == 'feed' else c, w) for c, w in out]
    TB._cards_of = lambda v, f: broken(v, f) if not getattr(TB, '_uc_done', False) else real_cards(v, f)
    try:
        TB._uc_done = True
        TB.unify_cards(variants, feeds, _uc_live(sid), [sid])                            # норма: одна карточка
        TB._uc_done = False
        with pytest.raises(TB.BundleRefused) as e:
            TB.unify_cards(variants, feeds, _uc_live(sid), [sid])
        assert e.value.code == 'names_conflict'
    finally:
        TB._cards_of = real_cards
        TB._uc_done = False


def test_unify_cards_peek_does_not_count_offers():
    calls = []
    g = TB._Goods(lambda sid, role: calls.append(sid) or {'name': 'Х', 'price': 1, 'img': 'img/cccccccccccccccc.jpg'})
    assert g.peek('1_1', 'диван')['name'] == 'Х' and g.states == {} and g.want_img == {}
    g.offer('1_1', 'диван')
    assert g.states == {'products': {'available': 1}}


# ── правки человека у комнат в туре (совет 107 § 1, 112): то же правило, что Э4 — общий пример с vitest ───────────────────────────────

def test_pometki_same_rule_as_e4_fixture():
    fx = json.loads(open(os.path.join(HERE, "..", "..", "..", "tests", "fixtures", "trial-pometki-komnat.json"), encoding="utf-8").read())
    got = TB.pometki(fx["result"]["panels"], None, fx["result"]["ruki_bez_komnaty"])
    assert [{"id": n["src_id"], **{k: v for k, v in n.items() if k not in ("room", "src_id")}} for n in got] == fx["ozhidaem"]
    assert TB.pometki([]) == [] and TB.pometki([None, {"rooms": 5}, {"rooms": [None, 7, {"id": "x"}]}]) == []   # чужие формы — пропуск


def test_build_puts_pometki_with_tour_room_ids():
    r1 = {**room("r1", "living", name="Lounge"), "ruki": {"status": "primeneno", "tekst": "по вашим цифрам (на плане было 19,0 м²)"}}
    r2 = {**room("r2", "bedroom", name="Bed"), "sverka": {"tekst": "размер не сходится с листом: 12 против 10 м²", "tekst_en": "size does not match"}}
    d = build(result(panel("p0", [r1, r2], [WINDOW, DOOR])))
    tour = {x["src_id"]: x["id"] for p in d["trial"]["panels"] for x in p["rooms"]}
    assert d["trial"]["pometki"] == [
        {"room": tour["r1"], "src_id": "r1", "tone": "grey", "text": "по вашим цифрам (на плане было 19,0 м²)"},
        {"room": tour["r2"], "src_id": "r2", "tone": "yellow", "text": "размер не сходится с листом: 12 против 10 м²", "textEn": "size does not match"}]
    assert tour["r1"] == "living" and "pometki" not in build(simple())["trial"]           # без правок — поля нет (старые пакеты так же)


def test_pometki_cut_to_bundle_contract():
    long = {"id": "r", "ruki": {"status": "ne_ulozhilos", "tekst": "ж" * 900, "tekst_en": "e" * 900}}
    got = TB.pometki([{"rooms": [long] * (TB.POMETKI_MAX + 5)}])
    assert len(got) == TB.POMETKI_MAX == 400 and len(got[0]["text"]) == len(got[0]["textEn"]) == TB.POMETKA_MAX == 400   # как contracts/trial-bundle.ts


# ── T-20261130-tur-mebel: путь Этажей, версия «стены» без мебели — «ждёт подтверждения», а не вечное «подбираем» ───────────────────────

def _walls(res=None):
    return TB.build(JOB, res or simple(), None, ctx=CTX, walls_only=True)


def test_walls_only_room_awaits_confirm_not_pending():
    d = _walls()
    v = d['variants'][0]
    assert v['items'] == [] and v['pending'] is False and v['furniture_state'] == 'awaiting_confirm'
    assert _outcomes(d)['living'][:2] == ('awaiting_confirm', None)
    assert d['apartment_rooms'][0]['furniture_outcome'] == 'awaiting_confirm'
    assert 'подтверждения' in d['apartment_rooms'][0]['furniture_text'] and 'confirm' in d['apartment_rooms'][0]['furniture_text_en']
    assert d['trial']['furniture'] == 'awaiting_confirm'
    # не «идёт»: крутилки и «не завершено» нет, но и «ready» не врём
    assert d['trial']['complete'] is True
    assert d['trial']['furniture_outcome'] == {'state': 'awaiting_confirm', 'total': 1, 'ready': 0, 'pending': 0, 'awaiting_confirm': 1, 'refused': []}


def test_walls_only_default_off_keeps_pending():
    """Без `walls_only` (подбор идёт: проба, «Подтвердить», «Обустроить») — как было: pending."""
    d = build(simple())
    assert _outcomes(d)['living'][0] == 'pending' and d['trial']['furniture'] == 'pending' and d['trial']['complete'] is False
    assert 'awaiting_confirm' not in d['trial']['furniture_outcome']


def test_walls_only_bedroom_without_part_awaits_confirm():
    res = result(panel('p0', [room('r1', 'living', name='Lounge'), room('r2', 'bedroom', name='Bed')], [WINDOW, DOOR]))
    d = _walls(res)
    states = {r['kind']: r['furniture_state'] for r in d['apartment_rooms'] if r['kind'] in ('living', 'bedroom')}
    assert states == {'living': 'awaiting_confirm', 'bedroom': 'awaiting_confirm'}
    assert d['trial']['furniture_outcome']['awaiting_confirm'] == 2 and d['trial']['furniture_outcome']['pending'] == 0
    assert all(v['pending'] is False for v in d['variants'])


def test_walls_only_flag_in_cli():
    src = open(os.path.join(HERE, '..', 'trial_bundle.py'), encoding='utf-8').read()
    assert "'--walls-only' in args" in src and 'walls_only=walls_only' in src


def test_goods_img_urls_hd_third_and_cache_takes_hd_when_first_is_404(tmp_path):
    """Адрес Гдеслона 404, HD магазина жив (люстра Vitaluce, z47-068): HD — следующим адресом; второй проход качает его, очередь старого вида дополняется."""
    import flat215_demo as FD
    assert TB.goods_img_urls({"img": "//a"}, {"img": "//b", "img_hd": "//hd"}) == ["//a", "//b", "//hd"]
    assert TB.goods_img_urls(None, {"img": "//b", "img_hd": "//b"}) == ["//b"] and TB.goods_img_urls(None, {"img": None, "img_hd": "//hd"}) == ["//hd"]
    d = str(tmp_path)
    q = str(tmp_path / "q.json")
    TB.write_atomic(q, {"9_lamp": ["//dead"]})                           # поставлена до img_hd: один адрес
    cat = {("9", "lamp"): {"img": "//dead", "img_hd": "//hd"}, ("8", "bank"): {"img": "//dead2", "img_hd": "//hd2"}}
    idx = {"8_bank": {"name": "Б", "img": "//dead2"}}

    def fetch(urls, imgdir):
        got, fail = {}, {}
        for u in urls:
            if u.startswith("//dead"):
                got[u] = None
                fail["http 404"] = fail.get("http 404", 0) + 1
            else:
                _tile(imgdir, u)
                got[u] = "img/" + FD.img_name(u)
        return {"got": got, "fail": fail, "retried": 0, "rescued": 0}
    st = TB.cache_bank_images(idx, media=lambda mid, eid: cat.get((mid, eid)), fetch=fetch, imgdir=d, log=lambda s: None, queue=q)
    assert st["tiled_after"] == 2 and st["fail"] == {"http 404": 2}
    assert os.path.isfile(os.path.join(d, FD.img_name("//hd"))) and os.path.isfile(os.path.join(d, FD.img_name("//hd2")))
    assert TB.read_img_queue(q) == {}                                   # плитка есть — из очереди ушла


def test_bez_pereda_stroka_ne_molchalivyj_0():
    """Модель без записи перёда (нет yaw ни в orient.json, ни в ручных) — в список «нет перёда» (строка журнала сборки, TG 8103), с записью — нет."""
    import sku_scene as SS
    skus = [{'msid': 'a', 'name': 'Стеллаж Харис'}, {'msid': 'b', 'name': 'Диван'}, {'msid': 'a', 'name': 'Стеллаж Харис'}, {'name': 'без модели'}]
    assert SS.yaw(skus, orient={'b': {'yaw': 0}}, over={}) == 1
    assert SS.bez_pereda(skus) == [('a', 'Стеллаж Харис')]


def test_pered_ne_reshen_stroka_zhurnala():
    """Z95 п.5 (TG 5786): поворот из нерешённой записи orient.json (cabinet_depth, review_pending) — в список «перед не решён»;
    решённая, ручная `human:`, ручная поправка и запись без источника — нет."""
    import sku_scene as SS
    orient = {'komod': {'yaw': 90.0, 'orient': 'orient-v1:cabinet_depth'},
              'tumba': {'yaw': 180.0, 'orient': 'orient-v1:review_pending:vlm_disagree'},
              'divan': {'yaw': 270.0, 'orient': 'orient-v1:auto_resolved:orienter+seat_agree'},
              'shkaf': {'yaw': 0.0, 'orient': 'human:orient-review:cur'},
              'stol': {'yaw': 0.0, 'orient': 'orient-v1:auto_resolved:symmetric_by_role:symmetric:zero'},
              'ruchn': {'yaw': 180.0, 'orient': 'orient-v1:cabinet_depth'},
              'lampa': {'yaw': 90.0, 'orient': 'orient-v1:symmetric:sync'},
              'bez': {'yaw': 0.0}}
    skus = [{'msid': m, 'name': m} for m in ('komod', 'tumba', 'divan', 'shkaf', 'stol', 'ruchn', 'lampa', 'bez', 'komod', 'net')]
    over = {'ruchn': {'yawDeg': 0}}
    assert SS.pered_ne_reshen(skus, orient=orient, over=over) == [
        ('komod', 'komod', 'orient-v1:cabinet_depth'), ('tumba', 'tumba', 'orient-v1:review_pending:vlm_disagree')]
    orient['komod'] = {'yaw': 270.0, 'orient': 'orient-v1:human_resolved:human:front_90'}      # решение записано — строки нет
    assert [m for m, _, _ in SS.pered_ne_reshen(skus, orient=orient, over=over)] == ['tumba']


# ── T-20261220-kod-vs-nejroset: «только стены» — весь контур нейросети, как в версии с мебелью (`ves_kontur`) ──

KOSAYA = [(0, 0), (503, 0), (452, 397), (0, 397)]          # косая стена, числа не кратны сетке 5 см


def test_walls_only_ves_kontur_vklyuchen():
    R = TB.TR.rules()
    assert R['ves_kontur']['enabled'] is True and 'T-20261220' in R['_ves_kontur']


def test_walls_only_kosaya_komnata_kontur_nejroseti_bez_setki():
    res = result(panel('p0', [room('r1', 'living', KOSAYA, name='Lounge', area=19)], [op('window', (250, 0), 120), op('door', (0, 200), 90)]))
    g = _walls(res)['rooms_geo']['living']
    assert sorted(map(tuple, g['poly'])) == sorted(KOSAYA)
    assert (g['w'], g['d']) == (503, 397) and 'annexes' not in g
    assert sorted(o['kind'] for o in g['poly_openings']) == ['door', 'window']


def test_walls_only_spalnya_bez_pryamougolnika_s_korobkoj(monkeypatch):
    """Неоднозначный проём у спальни: ядро-прямоугольник не строится — раньше спальни в 3D не было; весь контур даёт коробку."""
    spalnya = [(600, 0), (900, 0), (900, 400), (600, 400)]
    res = result(panel('p0', [room('r1', 'living', name='Lounge'), room('r2', 'bedroom', spalnya, name='Bed', area=12)],
                      [WINDOW, DOOR, op('window', (750, 0), 90), op('window', (850, -40), 80)]))
    d = _walls(res)
    bed = next(r for r in d['apartment_rooms'] if r['kind'] == 'bedroom')
    assert bed['id'] in d['rooms_geo'] and bed['furniture_state'] == 'awaiting_confirm' and d['trial']['refused_rooms'] == []
    rules = TB.TR.rules
    monkeypatch.setattr(TB.TR, 'rules', lambda: {**rules(), 'ves_kontur': {'enabled': False}})
    old = _walls(res)                                             # − выкл: как было
    assert bed['id'] not in old['rooms_geo']


def test_ves_kontur_mebelnyj_put_ne_menyaet(monkeypatch):
    new = json.dumps(build(simple()), sort_keys=True, ensure_ascii=False)
    rules = TB.TR.rules
    monkeypatch.setattr(TB.TR, 'rules', lambda: {**rules(), 'ves_kontur': {'enabled': False}})
    assert json.dumps(build(simple()), sort_keys=True, ensure_ascii=False) == new


def test_walls_only_g_obraznaya_komnata_ves_kontur():
    g = _walls(_l_flat())['rooms_geo']['living']
    assert (g['w'], g['d']) == (375, 418) and len(g['poly']) == 6 and g['approx'] is False     # не ядро 375×235
