"""Пересборка готового тура «как есть» (план agent-trial-08; T-20261110-05): обставленный тур → новая версия на текущем коде сборщика,
мебель та же (роль, место, поворот, модель, размеры), имена товаров — по-новому, исходы комнат прежние, ни подбора, ни разбора.
    ~/venvs/scout/bin/python -m pytest tools/scout/tests/test_trial_reissue.py -q"""
import copy
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..'))
import trial_bundle as TB  # noqa: E402
import trial_reissue as RI  # noqa: E402
import msid_tiles_snapshot as MS  # noqa: E402
from test_trial_bundle import CTX, JOB, _names_unique, bedroom_part, flat_with_bedrooms, room, scene_for  # noqa: E402


def furniture(d):
    """Выбор мебели тура по комнатам (по ключу плана): что стоит и где — без имён."""
    keys = RI.room_keys(d)
    return {(keys[v['room_id']], v['style']): sorted((it['role'], it['x'], it['y'], it['rot'], it['sku'].get('msid'), it['sku'].get('w'),
                                                     it['sku'].get('d'), it['sku'].get('colour_en')) for it in v['items'])
            for v in d['variants']}


def old_tour(flat=None):
    """Готовый тур, собранный «старым» сборщиком: имена без размеров, у кровати без `sleep_w`, лента спальни под голой ролью."""
    flat = flat or flat_with_bedrooms()
    parts = [bedroom_part(), bedroom_part('bedroom-2')]
    parts[1]['variants'][0]['items'].append(copy.deepcopy(parts[1]['variants'][0]['items'][0]) | {'role': 'тумба прикроватная', 'x': 10})
    d = TB.build(JOB, flat, scene_for(flat), ctx=CTX, parts=parts)
    for v in d['variants']:
        for it in v['items']:
            ru, en = TB.neutral_names(TB._base_role(it['role']))
            sw = it['sku'].pop('sleep_w', None)
            it['sku'].update(name=f'{ru} {sw} см' if sw else ru, name_en=en)
            it['sku'].pop('colour_ru', None)
    d['feeds'] = {'кровать': [], 'диван': []}
    return flat, d


def test_furnished_tour_new_naming_same_furniture_same_outcomes():
    flat, old = old_tour()
    assert len({it['sku']['name'] for v in old['variants'] for it in v['items'] if it['role'] == 'диван'}) == 1   # старые имена — одни
    new, rep = RI.reissue(JOB, flat, old, ctx=CTX)
    assert furniture(new) == furniture(old)                                   # мебель та же
    names = _names_unique(new)                                                # имена — по текущему правилу: уникальные, с размером
    assert 'Кровать 160 см · 170×210 см' in names and any(n.startswith('Диван · 200×90 см') for n in names)
    bed = next(it for v in new['variants'] if v['room_id'] == 'bedroom-1' for it in v['items'])
    assert bed['sku']['sleep_w'] == 160                                      # ширина спального места — из прежнего имени
    assert 'bedroom-1:кровать' in new['feeds'] and 'кровать' not in new['feeds'] and new['sofa_feed'] == new['feeds']['диван']
    st = lambda d: {r['id']: (r['furniture_state'], r['furniture_code'], r.get('photo_ok')) for r in d['apartment_rooms']}  # noqa: E731
    assert st(new) == st(old) and new['trial']['complete'] is True and new['trial']['furniture'] == old['trial']['furniture']
    assert rep['kept_furniture'] == ['living', 'bedroom-1', 'bedroom-2'] and rep['no_source'] == [] and rep['renamed_rooms'] == {}
    assert new['quiz'] == CTX['quiz'] and new['trial']['panels'] == old['trial']['panels']
    json.dumps(new)                                                            # годный JSON


def test_box_under_furniture_kept_titles_from_current_code():
    """Предметы стоят в координатах прежней коробки комнаты — её размеры и проёмы не пересчитываем; подписи — текущим кодом."""
    flat, old = old_tour()
    old['rooms_geo']['bedroom-1'].update(w=777, d=333, title='старая подпись', title_en='old title')
    new, _ = RI.reissue(JOB, flat, old, ctx=CTX)
    g = new['rooms_geo']['bedroom-1']
    assert (g['w'], g['d']) == (777, 333) and g['title'] != 'старая подпись' and g['title_en'].startswith('Bedroom')


def test_annexes_recomputed_for_kept_box():
    """T-20261111-08: старый тур без пристроек получает их при пересборке — по ПРЕЖНЕЙ коробке (мебель стоит в её координатах);
    прежняя коробка, которой в контуре нет, — без пристроек (не по новой коробке сборщика)."""
    from test_trial_bundle import l_flat
    flat = l_flat()
    geo = TB.core_geometry(flat['panels'][0], flat['panels'][0]['rooms'][0], TB.TR.rules())
    scene = scene_for(flat)
    scene['core'].update(rect=[0, 0, 600, 400], w=600.0, d=400.0)
    ops = [dict(o, kind='door', swing_cm=0) if o['kind'] == 'opening' else o for o in geo['openings']]
    scene['openings_core'] = ops
    scene['geometries'][0]['openings_core'] = ops
    old = TB.build(JOB, flat, scene, ctx=CTX)
    for g in old['rooms_geo'].values():
        g.pop('annexes', None)
    new, _ = RI.reissue(JOB, flat, old, ctx=CTX)
    (a,) = new['rooms_geo']['living']['annexes']
    assert (a['x'], a['y'], a['w'], a['d']) == (0, 400, 250, 250)
    old['rooms_geo']['living']['w'] = 590
    new, _ = RI.reissue(JOB, flat, old, ctx=CTX)
    assert new['rooms_geo']['living']['w'] == 590 and 'annexes' not in new['rooms_geo']['living']


def test_box_of_empty_carried_room_kept_too():
    """Пустая перенесённая комната («ждёт проверки» / отказ) — коробку тоже не пересчитываем: её проёмы считала стадия подбора, текущий
    сборщик без стадии считает иначе (прод 10.11: петля двери пустой спальни переворачивалась)."""
    flat = flat_with_bedrooms()
    flat['scale']['status'] = 'not_verified'
    old = TB.build(JOB, flat, None, ctx=CTX, parts=[bedroom_part()])
    by = {r['id']: r for r in old['apartment_rooms']}
    assert by['living']['furniture_state'] == 'awaiting_check'
    g = old['rooms_geo']['living']
    g['openings'] = [dict(o, hinge='right' if o.get('hinge') != 'right' else 'left') for o in g.get('openings') or []] or \
        [{'wall': 'north', 'offset_cm': 10, 'width_cm': 80, 'kind': 'door', 'hinge': 'right'}]
    g.update(w=g['w'] + 7, title='старая подпись')
    new, rep = RI.reissue(JOB, flat, old, ctx=CTX)
    ng = new['rooms_geo']['living']
    assert 'living' in rep['kept_outcome']
    assert (ng['w'], ng['openings']) == (g['w'], g['openings']) and ng['title'] != 'старая подпись'


def test_rooms_matched_by_plan_not_by_page_id():
    """Нумерация комнат страницы сменилась (старая версия звала спальни наоборот) — мебель идёт за комнатой плана."""
    flat, old = old_tour()
    swap = {'bedroom-1': 'bedroom-2', 'bedroom-2': 'bedroom-1'}
    for p in old['trial']['panels']:
        for r in p['rooms']:
            r['id'] = swap.get(r['id'], r['id'])
    for r in old['apartment_rooms']:
        r['id'] = swap.get(r['id'], r['id'])
    for v in old['variants']:
        v['room_id'] = swap.get(v['room_id'], v['room_id'])
        v['id'] = v['id'].replace('bedroom-1', 'X').replace('bedroom-2', 'bedroom-1').replace('X', 'bedroom-2')
    old['rooms_geo'] = {swap.get(k, k): g for k, g in old['rooms_geo'].items()}
    want = furniture(old)
    new, rep = RI.reissue(JOB, flat, old, ctx=CTX)
    assert furniture(new) == want and rep['renamed_rooms'] == swap
    assert {v['id'] for v in new['variants'] if v['room_id'] == 'bedroom-1'} == {'bedroom-1-scandi'}


def test_target_room_without_old_furniture_is_honest_refusal_not_spinner():
    """Новый код видит спальню, которой прежняя версия не знала: подбор не делаем — отказ с текстом, `complete` не ломается."""
    flat, old = old_tour()
    flat['panels'][0]['rooms'].append(b3 := {**flat['panels'][0]['rooms'][1], 'id': 'b3', 'name': 'Bedroom 3'})
    b3['contour'] = [[1600, 0], [2000, 0], [2000, 350], [1600, 350]]
    new, rep = RI.reissue(JOB, flat, old, ctx=CTX)
    e = next(r for r in new['apartment_rooms'] if r['id'] == 'bedroom-3')
    assert (e['furniture_state'], e['furniture_code']) == ('refused', RI.NO_SOURCE) and e['furniture_text']
    assert rep['no_source'] == ['bedroom-3'] and new['trial']['complete'] is True
    assert [v['items'] for v in new['variants'] if v['room_id'] == 'bedroom-3'] == [[]]


def test_tour_without_selection_waits_for_confirm_not_refusal():
    """T-20261220: тур пути Этажей, где мебель не подбирали, после перевыпуска ждёт «Подтвердить планировку», а не показывает отказ
    подбора; прежние `reissue_no_source` таких туров снимаются."""
    flat = flat_with_bedrooms()
    flat['flags'] = list(flat.get('flags') or []) + ['etazhi_reader']
    walls = TB.build(JOB, flat, None, ctx=CTX, walls_only=True)
    broken = copy.deepcopy(walls)                            # так портил прежний перевыпуск: комнаты — отказ, варианты — failed
    for r in broken['apartment_rooms']:
        if r['kind'] in TB.TARGET_KINDS:
            r.update(TB._outcome('refused', RI.NO_SOURCE))
    broken['variants'] = [TB._empty_variant(r['id'], broken['rooms_geo'][r['id']], 'failed', {'code': RI.NO_SOURCE})
                          for r in broken['apartment_rooms'] if r['kind'] in TB.TARGET_KINDS]
    broken['trial']['furniture'] = 'failed'
    pending = TB.build(JOB, flat, None, ctx=CTX)              # старая версия «подбирается»: раньше из неё и получался отказ
    for old in (walls, broken, pending):
        new, rep = RI.reissue(JOB, flat, old, ctx=CTX)
        goal = [r for r in new['apartment_rooms'] if r['kind'] in TB.TARGET_KINDS]
        assert goal and {(r['furniture_state'], r['furniture_code']) for r in goal} == {('awaiting_confirm', None)}
        assert rep['no_source'] == [] and new['trial']['furniture'] == 'awaiting_confirm'
        assert new['trial']['furniture_outcome']['state'] == 'awaiting_confirm' and new['trial']['complete'] is True
        assert not [v for v in new['variants'] if v['furniture_state'] == 'failed']


def test_furniture_summary_follows_carried_rooms():
    """Сводка мебели тура — по комнатам после переноса, не та, что сборщик посчитал до него."""
    flat, old = old_tour()
    new, _ = RI.reissue(JOB, flat, old, ctx=CTX)
    assert new['trial']['furniture_outcome'] == TB.furniture_summary(new['apartment_rooms'])
    assert new['trial']['furniture_outcome']['state'] == 'ready'


def test_living_picked_from_other_room_keeps_its_furniture_and_outcome():
    """Гостиная с подписью, но вида `other` (разбор не узнал вид) — сборщик берёт её гостиной. Её мебель или отказ переносятся, как у
    любой цели; раньше комнату пропускали по виду — сборщик оставлял «подбирается», `complete` становился False (T-20261110-10)."""
    flat = flat_with_bedrooms()
    next(r for r in flat['panels'][0]['rooms'] if r['id'] == 'r1')['kind'] = 'other'
    _, old = old_tour(flat)
    by_old = {r['id']: r for r in old['apartment_rooms']}
    assert by_old['living']['kind'] == 'other' and by_old['living']['furniture_state'] == 'ready'
    new, rep = RI.reissue(JOB, flat, old, ctx=CTX)
    assert furniture(new) == furniture(old) and 'living' in rep['kept_furniture'] and new['trial']['complete'] is True
    # отказ гостиной «нет подходящих товаров» — остаётся отказом с текстом, не крутилкой
    for r in old['apartment_rooms']:
        if r['id'] == 'living':
            r.update(TB._outcome('refused', 'no_products'))
    old['variants'] = [v for v in old['variants'] if v['room_id'] != 'living'] + [
        TB._empty_variant('living', old['rooms_geo']['living'], 'failed', {'code': 'no_products'})]
    new, rep = RI.reissue(JOB, flat, old, ctx=CTX)
    e = next(r for r in new['apartment_rooms'] if r['id'] == 'living')
    assert (e['furniture_state'], e['furniture_outcome']) == ('refused', 'no_products') and e['furniture_text']
    assert 'living' in rep['kept_outcome'] and new['trial']['complete'] is True
    assert [v['items'] for v in new['variants'] if v['room_id'] == 'living'] == [[]]


def test_guessed_living_without_label_is_not_resurrected():
    """Прежний сборщик угадывал гостиной комнату `other` без подписи (прод 10.11, FYyX…/Jsfx…: ванная, отказ «гостиная мала»). Текущий
    не угадывает (`no_living`, T-20261110-12) — «как есть» не переносит её прежний исход: комната без подписи — «не обставляем»."""
    flat = flat_with_bedrooms()
    r1 = next(r for r in flat['panels'][0]['rooms'] if r['id'] == 'r1')
    r1['kind'] = 'other'
    _, old = old_tour(flat)
    assert next(r for r in old['apartment_rooms'] if r['id'] == 'living')['furniture_state'] == 'ready'
    r1['name'] = ''                                          # тот же план, прочитанный без подписи гостиной
    new, rep = RI.reissue(JOB, flat, old, ctx=CTX)
    keys = RI.room_keys(new)
    e = next(r for r in new['apartment_rooms'] if keys.get(r['id']) == ('p0', 'r1'))
    assert e['kind'] == 'other' and e['furniture_state'] == 'not_furnished'
    assert not [v for v in new['variants'] if v['room_id'] == e['id'] and v['items']]
    assert e['id'] not in rep['kept_furniture'] + rep['kept_outcome'] and 'living' not in rep['renamed_rooms']
    assert 'no_living' in new['trial']['flags'] and new['trial']['complete'] is True
    assert furniture(new) == {k: v for k, v in furniture(old).items() if k[0] != ('p0', 'r1')}


def test_waiting_and_consented_rooms_keep_their_state():
    """«Ждёт проверки» остаётся ждать (мебели не появится), «размеры примерные» агента — остаётся отметкой, фото по правилу."""
    flat = flat_with_bedrooms()
    flat['scale']['status'] = 'not_verified'
    b1 = next(r for r in flat['panels'][0]['rooms'] if r['id'] == 'b1')
    b1['flags'] = ['approx_consent']
    old = TB.build(JOB, flat, None, ctx=CTX, parts=[bedroom_part()])
    b1['flags'] = []                                         # в сохранённом результате флага нет — его ставила копия «Обустроить»
    new, rep = RI.reissue(JOB, flat, old, ctx=CTX)
    by = {r['id']: r for r in new['apartment_rooms']}
    assert by['living']['furniture_state'] == 'awaiting_check' and by['bedroom-1']['furniture_state'] == 'ready'
    assert by['bedroom-1']['approx_consent'] is True and by['bedroom-1']['photo_ok'] is False
    assert 'living' in rep['kept_outcome'] and rep['kept_furniture'] == ['bedroom-1']


def test_other_job_refused():
    flat, old = old_tour()
    with pytest.raises(TB.BundleRefused) as e:
        RI.reissue('X' * 22, flat, old, ctx=CTX)
    assert e.value.code == 'wrong_job'


def test_shop_names_in_old_items_do_not_pass():
    """Прежняя версия — тоже вход: предметы проходят общий разрешённый список, ссылка магазина — отказ, а не публикация."""
    flat, old = old_tour()
    old['variants'][0]['items'][0]['sku']['url'] = 'https://shop.example/a'      # SKU_KEYS снимет поле
    old['variants'][0]['items'][0]['sku']['colour_en'] = 'see https://shop.example'
    with pytest.raises(TB.BundleRefused) as e:
        RI.reissue(JOB, flat, old, ctx=CTX)
    assert e.value.code == 'shop_leak'


def test_goods_of_old_version_are_carried_and_marked():
    """Тур с товарами (T-20261110-25): пересборка «как есть» переносит товар предмета (цена, фото, ссылка, магазин, название) и
    пометку `trial.goods` с курсом английской цены; товар не того вида — отказ."""
    from test_trial_bundle import GCTX, MONEY, goods_bedroom_part
    flat = flat_with_bedrooms()
    old = TB.build(JOB, flat, scene_for(flat), ctx=GCTX, parts=[goods_bedroom_part()])
    new, _ = RI.reissue(JOB, flat, old, ctx=GCTX)
    keep = ('name', 'name_en', 'price', 'img', 'url', 'shop')
    goods = lambda d: sorted(tuple(it['sku'].get(k) for k in keep) for v in d['variants'] for it in v['items'])  # noqa: E731
    assert goods(new) == goods(old) and new['trial']['goods'] is True and new['trial']['money_en'] == MONEY
    old['variants'][0]['items'][0]['sku']['img'] = '//imgng.gdeslon.ru/x/big.jpg'
    with pytest.raises(TB.BundleRefused) as e:
        RI.reissue(JOB, flat, old, ctx=GCTX)
    assert e.value.code == 'shop_leak'


# ───────────────────────── доклейка осей стен старым турам (ответ 137, R-TRY-DOKLEIT-OSI) ─────────────────────────

SKEW_LIVING = [[945, 882], [1195, 882], [1317, 882], [1335, 1095], [1360, 1480], [835, 1490], [660, 1240]]   # гостиная Воронежа (по осям)
STRAIGHT_BED = [[1400, 882], [1800, 882], [1800, 1250], [1400, 1250]]


def _axes(*contours, t=40.0):
    return [{'a': list(c[i]), 'b': list(c[(i + 1) % len(c)]), 'ext': True, 't': t} for c in contours for i in range(len(c))]


def skew_flat():
    """Старый тур читателя Этажей: косая гостиная и прямая спальня, без `wallAxes` (собран до А3), обе пустые."""
    from test_trial_bundle import panel, result, room
    res = result(panel('p0', [room('r1', 'living', SKEW_LIVING, name='Гостиная', area=19), room('b1', 'bedroom', STRAIGHT_BED, name='Спальня', area=14)], []))
    res['etazhi'] = {'reader': 'etazhi'}
    return res


def test_glued_axes_change_only_skew_room_frame_guard_clean():
    """Оси вклеены: у пустой косой гостиной — кадр по внутренним граням (коробка новая, размер вариантов — тоже), прямая спальня — побайтно прежняя;
    сторож чист, в отчёте `osi`. Результат с осями без осей = исходный."""
    res = skew_flat()
    old = TB.build(JOB, res, None, ctx=CTX)
    base, rep0 = RI.reissue(JOB, res, old, ctx=CTX)
    osi = {'panels': {'p0': {'wallAxes': _axes(SKEW_LIVING, STRAIGHT_BED), 'net': {}}}}
    new, rep = RI.s_osyami(JOB, res, old, CTX, osi, base, rep0)
    assert rep['osi']['paneli'] == ['p0'] and rep['osi']['novyj_kadr'] == ['living'] and rep['osi']['net'] == {} and rep['osi']['kosyh'] == 1
    assert rep['osi']['kosyh_v_ture'] == 1
    g0, g1 = base['rooms_geo']['living'], new['rooms_geo']['living']
    assert g1['wall_mode'] == 'body' and g1['w'] < g0['w'] and g1['d'] < g0['d'] and g1['w'] > g1['d']     # меньше на стены, ширина вдоль той же стены
    assert new['rooms_geo']['bedroom-1'] == base['rooms_geo']['bedroom-1']
    assert next(v for v in new['variants'] if v['room_id'] == 'living')['room_size'] == {'w': g1['w'], 'd': g1['d']}
    assert 'wallAxes' not in res['panels'][0]                                                              # исходный результат не тронут
    ok, bad = RI.osi_storozh(base, new, res, RI.osi_vkleit(res, osi, old)[0])
    assert ok == ['living'] and bad == []


def test_mismatched_room_and_furnished_skew_room_stay_on_axes():
    """Контур не сошёлся с планом осей (`net`) и косая комната с мебелью — пометка `OSI_NET`, кадр по осям; прямая без мебели — без пометки."""
    res = skew_flat()
    old = {'trial': {'panels': [{'id': 'p0', 'rooms': [{'id': 'living', 'src_id': 'r1'}, {'id': 'bedroom-1', 'src_id': 'b1'}]}]},
           'variants': [{'room_id': 'living', 'items': [{'role': 'диван'}]}, {'room_id': 'bedroom-1', 'items': [{'role': 'кровать'}]}]}
    osi = {'panels': {'p0': {'wallAxes': _axes(SKEW_LIVING, STRAIGHT_BED), 'net': {}}}}
    r1, zh = RI.osi_vkleit(res, osi, old)
    rooms = {r['id']: r for r in r1['panels'][0]['rooms']}
    assert 'мебель' in rooms['r1'][TB.TR.OSI_NET] and TB.TR.OSI_NET not in rooms['b1'] and zh['kosyh'] == 0
    assert r1['panels'][0]['wallAxes'] and 'wallAxes' not in res['panels'][0]
    osi['panels']['p0']['net'] = {'b1': 'контур не сошёлся'}
    r2, zh2 = RI.osi_vkleit(res, osi, {'variants': []})
    rooms = {r['id']: r for r in r2['panels'][0]['rooms']}
    assert rooms['b1'][TB.TR.OSI_NET] == 'контур не сошёлся' and TB.TR.OSI_NET not in rooms['r1'] and zh2['kosyh'] == 1
    assert RI.osi_vkleit(res, {'panels': {}}, old)[1]['paneli'] == []                                     # осей нет — ничего не вклеено


def test_guard_catches_straight_room_frame_and_result_and_other_changes():
    """Сторож «плохой ловит»: кадр прямой комнаты (без poly) изменился — нарушение (директор 01.12: при ВКЛ inner_floor тоже); результат отличается не только
    осями — нарушение; другое поле данных страницы — нарушение; кадр косой (poly + wall_mode) — допустим. Нарушение в `s_osyami` — отказ `osi_guard`."""
    res = skew_flat()
    old = TB.build(JOB, res, None, ctx=CTX)
    base, rep0 = RI.reissue(JOB, res, old, ctx=CTX)
    res1, _ = RI.osi_vkleit(res, {'panels': {'p0': {'wallAxes': _axes(SKEW_LIVING, STRAIGHT_BED), 'net': {}}}}, old)
    bad_geo = copy.deepcopy(base)
    bad_geo['rooms_geo']['bedroom-1']['w'] += 10
    assert any('bedroom-1' in b and 'прямой' in b for b in RI.osi_storozh(base, bad_geo, res, res1)[1])
    res_bad = copy.deepcopy(res1)
    res_bad['panels'][0]['rooms'][1]['name'] = 'Другая'
    assert any('не только осями' in b for b in RI.osi_storozh(base, base, res, res_bad)[1])
    other = copy.deepcopy(base)
    other['trial']['furniture'] = 'ready'
    assert any('вне кадра' in b for b in RI.osi_storozh(base, other, res, res1)[1])
    assert RI.osi_storozh(base, base, res, res1) == ([], [])


def test_glue_with_inner_floor_on_refused_by_guard(monkeypatch):
    """Директор 01.12 (б): прямая комната при ВКЛ `inner_floor` получила бы кадр по граням — сторож держит, тур не выходит (отказ `osi_guard`)."""
    res = skew_flat()
    old = TB.build(JOB, res, None, ctx=CTX)
    base, rep0 = RI.reissue(JOB, res, old, ctx=CTX)
    real = TB.TR.rules

    def rules_on():
        c = dict(real())
        c['inner_floor'] = {'enabled': True}
        return c
    monkeypatch.setattr(TB.TR, 'rules', rules_on)
    with pytest.raises(TB.BundleRefused) as e:
        RI.s_osyami(JOB, res, old, CTX, {'panels': {'p0': {'wallAxes': _axes(SKEW_LIVING, STRAIGHT_BED), 'net': {}}}}, base, rep0)
    assert e.value.code == 'osi_guard' and 'bedroom-1' in str(e.value)


def kitchen_furnished(flat=None):
    """Прежняя версия с фон-мебелью в кухне (вид вне TARGET_KINDS) — как на листах сотни до перевыпуска."""
    flat, old = old_tour(flat)
    k = next(r for r in old["apartment_rooms"] if r["id"] == "kitchen-1")
    k.update(furniture_state="ready", furniture_outcome="furnished", furniture_code=None, furniture_text="x")
    v = copy.deepcopy(next(x for x in old["variants"] if x["room_id"] == "bedroom-1"))
    v.update(id="kitchen-1-scandi", room_id="kitchen-1")
    old["variants"].append(v)
    old["rooms_geo"]["kitchen-1"] = copy.deepcopy(old["rooms_geo"]["bedroom-1"])
    return flat, old


def test_balcony_furniture_is_removed_not_refused_as_lost():
    """TG 3704: в прежней версии мебель на балконе — перевыпуск её не переносит и не считает «потерей»."""
    flat = flat_with_bedrooms()
    flat['panels'][0]['rooms'].append(room('o1', 'other', [(0, 800), (300, 800), (300, 950), (0, 950)], name='Balcony', area=4))
    flat['panels'][0]['rooms'][-1]['flags'] = ['outdoor']
    flat, old = old_tour(flat)
    k = next(r for r in old["apartment_rooms"] if r.get("outdoor"))
    k.update(furniture_state="ready", furniture_outcome="furnished", furniture_code=None, furniture_text="x", contentState="ready")
    v = copy.deepcopy(next(x for x in old["variants"] if x["room_id"] == "bedroom-1"))
    v.update(id=k["id"] + "-scandi", room_id=k["id"])
    old["variants"].append(v)
    old["rooms_geo"][k["id"]] = copy.deepcopy(old["rooms_geo"]["bedroom-1"])
    new, rep = RI.reissue(JOB, flat, old, ctx=CTX)
    assert not [x for x in new["variants"] if x["room_id"] == k["id"]] and k["id"] not in new["rooms_geo"]
    assert rep["mebel_do"] == 3 == rep["mebel_posle"]
    e = next(r for r in new["apartment_rooms"] if r["id"] == k["id"])
    assert e["furniture_state"] == "not_furnished"


def test_furniture_carried_by_items_not_by_room_kind():
    """T-20261218-reissue-mebel (1): мебель комнаты вида вне гостиная/спальня (кухня) переносится — по предметам прежней версии."""
    flat, old = kitchen_furnished()
    new, rep = RI.reissue(JOB, flat, old, ctx=CTX)
    assert "kitchen-1" in rep["kept_furniture"]
    assert [it["role"] for v in new["variants"] if v["room_id"] == "kitchen-1" for it in v["items"]] == ["кровать"]
    assert rep["mebel_do"] == 4 and rep["mebel_posle"] == 4
    e = next(r for r in new["apartment_rooms"] if r["id"] == "kitchen-1")
    assert e["furniture_state"] == "ready" and e["contentState"] == "ready"
    hall = next(r for r in new["apartment_rooms"] if r["id"] == "hall-1")
    assert hall["furniture_state"] == "not_furnished" and "hall-1" not in rep["kept_furniture"]      # без предметов — как раньше


def test_refused_when_furnished_rooms_would_be_fewer(monkeypatch):
    """(2): версия, где комнат с мебелью меньше, чем в прежней, не публикуется — отказ `furniture_lost` с причиной."""
    flat, old = kitchen_furnished()
    real = RI._carry_variant

    def lossy(v, oid, rid):
        out = real(v, oid, rid)
        return {**out, 'items': []} if oid == 'kitchen-1' else out
    monkeypatch.setattr(RI, '_carry_variant', lossy)
    with pytest.raises(TB.BundleRefused) as e:
        RI.reissue(JOB, flat, old, ctx=CTX)
    assert e.value.code == "furniture_lost" and "kitchen-1" in e.value.detail and "было 4, стало 3" in e.value.detail


def test_room_gone_from_plan_is_not_counted_as_lost():
    """Комнату убрали из плана — её мебель вправе уйти: защита её не считает."""
    flat, old = kitchen_furnished()
    flat["panels"][0]["rooms"] = [r for r in flat["panels"][0]["rooms"] if r["id"] != "k1"]
    new, rep = RI.reissue(JOB, flat, old, ctx=CTX)
    assert rep["mebel_do"] == 3 and rep["mebel_posle"] == 3


# ───────────────────────── плитка, появившаяся после сборки тура (z47-068 ❓14) ─────────────────────────


def _bed(d):
    return next(it for v in d["variants"] if v["room_id"] == "bedroom-1" for it in v["items"])["sku"]


def test_carried_item_without_img_gets_published_tile_and_nothing_else():
    """Тур собран, когда у кровати плитки не было; при перевыпуске плитка есть на витрине и на проде — `img` подтягивается, остальное не трогается."""
    from test_trial_bundle import CATALOG, GCTX, goods_bedroom_part
    flat = flat_with_bedrooms()
    old = TB.build(JOB, flat, scene_for(flat), ctx=GCTX, parts=[goods_bedroom_part()])
    assert "img" not in _bed(old) and _bed(old)["pid"] == TB.pid_of("7_bed")
    ctx = {**GCTX, "goods": lambda sid, role: {**CATALOG[sid], "img": "img/000000000000bed1.jpg"} if sid == "7_bed" else dict(CATALOG[sid]),
           "catalog_tiles": lambda: {"img/000000000000bed1.jpg": {"7_bed"}}, "na_prode": lambda img: True}
    new, rep = RI.reissue(JOB, flat, old, ctx=ctx)
    assert _bed(new)["img"] == "img/000000000000bed1.jpg" and rep["carried_tiles"]["set"] == 1
    before = {k: v for k, v in _bed(old).items() if k != "img"}
    assert {k: v for k, v in _bed(new).items() if k != "img"} == before
    ctx["na_prode"] = lambda img: False                                  # плитки на проде нет — как было
    new, rep = RI.reissue(JOB, flat, old, ctx=ctx)
    assert "img" not in _bed(new) and rep["carried_tiles"]["off_prod"] == 1 and rep["carried_tiles"]["set"] == 0


def test_carried_tiles_decor_and_misses_counted():
    pid = TB.pid_of("5_art")
    mk = lambda sku, role="картина": {"role": role, "sku": sku}  # noqa: E731
    vs = [{"items": [mk({"pid": TB.pid_of("5_a")}, "диван"), mk({}, "комод"), mk({"pid": TB.pid_of("9_x")}, "кресло"), mk({"pid": pid, "img": "img/000000000000ad00.jpg"})],
           "decor": [mk({"pid": pid}), mk({"pid": TB.pid_of("5_none")})]}]
    tiles = {"img/a.jpg": {"5_a", "5_art"}, "img/x.jpg": {"9_x"}}
    goods = lambda sid, role: {"img": {"5_art": "img/0000000000000a47.jpg"}.get(sid)}  # noqa: E731
    st = TB.carried_tiles(vs, lambda: tiles, goods, lambda img: True)
    assert st == {"set": 1, "no_pid": 1, "no_sid": 1, "no_tile": 2, "off_prod": 0, "art_set": 0, "art_off_prod": 0}
    assert vs[0]["decor"][0]["sku"]["img"] == "img/0000000000000a47.jpg" and "img" not in vs[0]["decor"][1]["sku"] and vs[0]["items"][3]["sku"]["img"] == "img/000000000000ad00.jpg"
    calls = []
    assert TB.carried_tiles([{"items": [mk({"img": "i"})]}], lambda: calls.append(1) or {}, goods, lambda i: True)["set"] == 0 and calls == []   # искать некого — каталог не читается


# ───────────────────────── срез поля у картины (T-20261219-kartiny-fon) ─────────────────────────

ART_IMG = "img/00000000000a1a1a.jpg"
ART_FILE = "img/00000000000a1a1a-art.jpg"


def _showcase(tmp_path, monkeypatch, with_art=True, aspect=0.66):
    """Папка витрины: плитка картины, её срез и `demo-data.json` с пропорцией вырезки."""
    import flat215_demo as FD
    (tmp_path / "img").mkdir()
    (tmp_path / ART_IMG).write_bytes(b"x")
    if with_art:
        (tmp_path / ART_FILE).write_bytes(b"x")
    (tmp_path / "demo-data.json").write_text(json.dumps({"feeds": {"картина": [{"img": ART_IMG, "img_art": ART_FILE, "img_aspect": aspect}]}}))
    monkeypatch.setattr(FD, "OUT", str(tmp_path))
    TB._SHOWCASE_ASPECT.clear()


def test_catalog_goods_gives_art_slice_only_when_prod_serves_it(monkeypatch, tmp_path):
    """Тур с картиной сохраняет срез поля: `catalog_goods` отдаёт `img_art` и `img_aspect`; срез не на проде — плитка как раньше (иначе чёрное полотно)."""
    import catalog_media as CM
    _showcase(tmp_path, monkeypatch)
    monkeypatch.setattr(CM, "media", lambda mid, eid: {"name": "Картина", "price": 990, "url": "https://x/y", "shop": "divan.ru", "state": "available"})
    monkeypatch.setattr(TB.TD, "_names_en", lambda it, role: {"name_en": "Art"})
    monkeypatch.setattr(TB, "demo_img", lambda urls: ART_IMG)
    import opus_dekor as OD
    monkeypatch.setattr(OD, "na_prode", lambda img: True)
    g = TB.catalog_goods("5_art", "картина", {})
    assert g["img"] == ART_IMG and g["img_art"] == ART_FILE and g["img_aspect"] == 0.66
    sku = TB.attach_goods({"name": "Картина"}, "5_art", "картина", lambda sid, role: dict(g))
    assert sku["img_art"] == ART_FILE and sku["img_aspect"] == 0.66            # дошло до sku тура (раньше резалось белым списком)
    assert {"img_art", "img_aspect"} <= TB.PUBLIC_SKU_KEYS
    monkeypatch.setattr(OD, "na_prode", lambda img: not img.endswith("-art.jpg"))
    g = TB.catalog_goods("5_art", "картина", {})
    assert g["img"] == ART_IMG and "img_art" not in g and "img_aspect" not in g


def test_attach_goods_new_photo_drops_stale_art():
    """Товар поменялся — срез и пропорция прежнего фото не остаются."""
    sku = TB.attach_goods({"img": "img/0000000000000001.jpg", "img_art": "img/0000000000000001-art.jpg", "img_aspect": 0.5}, "5_art", "картина",
                          lambda sid, role: {"name": "Новая", "img": "img/0000000000000002.jpg"})
    assert sku["img"] == "img/0000000000000002.jpg" and "img_art" not in sku and "img_aspect" not in sku


def test_carried_tiles_adds_art_slice_to_existing_pictures(monkeypatch, tmp_path):
    """Перевыпуск: картине с плиткой, но без среза, подтягивается срез (только если лежит в папке витрины и отдаётся продом); остальное не трогается."""
    _showcase(tmp_path, monkeypatch)
    mk = lambda sku, role="картина": {"role": role, "sku": sku}  # noqa: E731
    vs = [{"decor": [mk({"img": ART_IMG, "name": "К"}), mk({"img": ART_IMG, "img_art": "img/keep-art.jpg"}), mk({"img": ART_IMG}, "ваза")]}]
    st = TB.carried_tiles(vs, lambda: {}, lambda sid, role: None, lambda img: True)
    d = vs[0]["decor"]
    assert d[0]["sku"] == {"img": ART_IMG, "name": "К", "img_art": ART_FILE, "img_aspect": 0.66}
    assert d[1]["sku"]["img_art"] == "img/keep-art.jpg" and "img_aspect" not in d[1]["sku"] and d[2]["sku"] == {"img": ART_IMG}      # чужое и не-картина — как было
    assert st["art_set"] == 1 and st["art_off_prod"] == 0
    vs = [{"items": [mk({"img": ART_IMG, "name": "Ковёр"}, "ковёр")]}]                                              # ковёр — тот же срез, без пропорции
    st = TB.carried_tiles(vs, lambda: {}, lambda sid, role: None, lambda img: True)
    assert vs[0]["items"][0]["sku"] == {"img": ART_IMG, "name": "Ковёр", "img_art": ART_FILE} and st["art_set"] == 1
    vs = [{"decor": [mk({"img": ART_IMG})]}]
    st = TB.carried_tiles(vs, lambda: {}, lambda sid, role: None, lambda img: not img.endswith("-art.jpg"))   # срез на прод не доехал
    assert vs[0]["decor"][0]["sku"] == {"img": ART_IMG} and st["art_set"] == 0 and st["art_off_prod"] == 1
    import flat215_demo as FD
    monkeypatch.setattr(FD, "OUT", str(tmp_path / "пустая"))                                                      # среза нет на витрине — молча как было
    vs = [{"decor": [mk({"img": ART_IMG})]}]
    st = TB.carried_tiles(vs, lambda: {}, lambda sid, role: None, lambda img: True)
    assert vs[0]["decor"][0]["sku"] == {"img": ART_IMG} and st["art_set"] == 0 and st["art_off_prod"] == 0


# ───────── T-20261220-krovat-podushki: перевыпуск применяет правило стороны к перенесённой мебели, 2D — из предметов 3D ─────────
def staryj_mebel_tur(monkeypatch):
    """Тур сборки без правила стороны (как 18.12): кровать 2,0×1,6 поперёк пятна и без поворота; `result` несёт коробки ответа (`korobki`)."""
    import opus_mebel_tur as O      # первым: кладёт tools/floorplan в sys.path (в CI файл гоняется один)
    import korobki as K
    from test_opus_mebel_tur_po_tipu import PEREVYORNUTAYA
    from test_trial_bundle import DOOR, WINDOW, panel, result, room
    monkeypatch.setattr(TB, 'scene_live', lambda skus: {})
    res = result(panel('p0', [room('r1', 'living', name='Гостиная')], [WINDOW, DOOR]))
    cfg = O.rules()
    with monkeypatch.context() as m:
        m.setattr(O, 'rules', lambda: {**cfg, 'storona_po_tipu': {**cfg['storona_po_tipu'], 'enabled': 0}})
        old, _ = O.build(JOB, res, PEREVYORNUTAYA, catalog={}, ctx=CTX)
    res['panels'][0]['furniture'] = [{k: v for k, v in x.items() if k != 'rot_est'} for x in O.furniture_of(PEREVYORNUTAYA, K.rules())[0]]
    return res, old


def _krovat(d):
    item = next(i for v in d['variants'] for i in v['items'] if i['role'] == 'кровать')
    znak = next(f for f in d['trial']['panels'][0]['furniture'] if f['type'] == 'кровать')
    return (item['w'], item['d'], item['rot']), (znak['w'], znak['d'], znak['rot'], znak['c'])


def test_perevypusk_povorachivaet_perenesyonnuyu_krovat_i_2d_kak_3d(monkeypatch):
    res, old = staryj_mebel_tur(monkeypatch)
    assert _krovat(old)[0] == (200, 160, 0.0)                                           # как в туре 18.12: поперёк, подушками вверх листа
    new, rep = RI.reissue(JOB, res, old, ctx=CTX)
    assert _krovat(new) == ((160, 200, 90.0), (160, 200, 270.0, [100.0, 110.0]))       # вдоль, придвинута изголовьем к левой стене; значок — из предмета
    assert new['trial']['mebel_znachki'] is True
    assert rep['storony']['os'] == 1 and rep['storony']['mimo_korobki'] == []
    assert rep['storony']['narusheniya'] == [] and rep['storony']['prizhato'] == 1
    assert [f['type'] for f in new['trial']['panels'][0]['furniture']] == [f['type'] for f in old['trial']['panels'][0]['furniture']]
    again, rep2 = RI.reissue(JOB, res, new, ctx=CTX)                                     # второй перевыпуск ничего не крутит
    assert _krovat(again) == _krovat(new) and rep2['storony']['os'] == 0 and rep2['storony']['povernuto'] == 0


def test_perevypusk_ne_teryaet_znachki_bez_predmeta(monkeypatch):
    res, old = staryj_mebel_tur(monkeypatch)
    for v in old['variants']:                                                            # в туре этого предмета в 3D нет (модели не было)
        v['items'] = [i for i in v['items'] if not i['role'].startswith('тумба')]
    bylo = sorted(f['type'] for f in res['panels'][0]['furniture'])
    new, _ = RI.reissue(JOB, res, old, ctx=CTX)
    stalo = sorted(f['type'] for f in new['trial']['panels'][0]['furniture'])
    assert stalo == bylo and any(t.startswith('тумба') for t in stalo)


def test_perevypusk_ne_mebel_tura_2d_ne_trogaet():
    flat, old = old_tour()
    new, rep = RI.reissue(JOB, flat, old, ctx=CTX)
    assert 'storony' not in rep and new['trial']['panels'] == old['trial']['panels']


def test_storony_mebeli_v_chistom_processe():
    """Боевой перевыпуск — отдельный процесс, в sys.path только tools/scout: korobki (tools/floorplan) подключает opus_mebel_tur.
    Тесты этого файла путь уже положили и порядок импорта не видят (проба сотни 20.12: все туры «No module named 'korobki'»)."""
    import subprocess
    code = ('import sys; sys.path.insert(0, sys.argv[1]); import trial_reissue as RI; '
            "RI.storony_mebeli({'variants': [], 'trial': {'panels': []}}, {'panels': []}, "
            "{'r': [{'items': [{'dims_src': next(iter(RI.MEBEL_TURA_SRC))}]}]})")
    env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
    r = subprocess.run([sys.executable, '-c', code, os.path.join(HERE, '..')], env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-600:]


# ───────────────────────── Z1703: плитки переносимых предметов по msid из снимка (воркер стенда без каталога) ─────────────────────────

PLITKA = 'img/00000000000a1b2c.jpg'
mk = lambda sku, role='диван': {'role': role, 'sku': sku}  # noqa: E731
NET_GOODS = lambda sid, role: None  # noqa: E731  (каталога нет: товар не найден)


def test_msid_snimok_stavit_plitku_bez_pid():
    vs = [{'items': [mk({'msid': '5_a'})], 'decor': [mk({'msid': '5_b', 'pid': TB.pid_of('5_zz')}, 'ковёр')]}]
    st = TB.carried_tiles(vs, lambda: {}, NET_GOODS, lambda img: True, {'5_a': PLITKA, '5_b': 'img/00000000000b2b2b.jpg'})
    assert vs[0]['items'][0]['sku']['img'] == PLITKA and vs[0]['decor'][0]['sku']['img'] == 'img/00000000000b2b2b.jpg'
    assert st['set'] == 2 and st['msid_set'] == 2 and st['no_pid'] == 0 and st['no_sid'] == 0 and st['no_tile'] == 0 and st['off_prod'] == 0


def test_msid_net_v_snimke_ostaetsya_kak_bylo():
    vs = [{'items': [mk({'msid': '5_a'}), mk({'pid': TB.pid_of('9_x'), 'msid': '9_x'})], 'decor': [mk({})]}]
    st = TB.carried_tiles(vs, lambda: {}, NET_GOODS, lambda img: True, {'7_q': PLITKA})
    assert all('img' not in it['sku'] for it in vs[0]['items'] + vs[0]['decor'])
    assert (st['set'], st['msid_set'], st['no_pid'], st['no_sid']) == (0, 0, 2, 1)


def test_msid_plitka_ne_na_prode_ne_stavitsya():
    vs = [{'items': [mk({'msid': '5_a'})]}]
    st = TB.carried_tiles(vs, lambda: {}, NET_GOODS, lambda img: False, {'5_a': PLITKA})
    assert 'img' not in vs[0]['items'][0]['sku'] and st['off_prod'] == 1 and st['set'] == 0 and st['msid_set'] == 0


def test_pid_put_ostaetsya_pervym_i_klyuch_msid_set_tolko_so_snimkom():
    pid = TB.pid_of('5_art')
    vs = [{'items': [mk({'pid': pid, 'msid': '5_art'})]}]
    goods = lambda sid, role: {'img': 'img/0000000000000a47.jpg'}  # noqa: E731
    st = TB.carried_tiles(vs, lambda: {'img/a.jpg': {'5_art'}}, goods, lambda img: True, {'5_art': PLITKA})
    assert vs[0]['items'][0]['sku']['img'] == 'img/0000000000000a47.jpg' and st['set'] == 1 and st['msid_set'] == 0   # прежний путь главнее снимка
    vs2 = [{'items': [mk({'pid': pid, 'msid': '5_art'})]}]
    st2 = TB.carried_tiles(vs2, lambda: {'img/a.jpg': {'5_art'}}, goods, lambda img: True)
    assert 'msid_set' not in st2 and st2['set'] == 1                                                                  # без снимка — ключей прежний набор


def test_msid_tiles_file_chitaet_tolko_horoshie_zapisi(tmp_path, monkeypatch):
    f = tmp_path / 'm.json'
    f.write_text(json.dumps({'5_a': PLITKA, '5_b': '../x.jpg', '5_c': 'img/ZZ.jpg', '5_d': 7}), encoding='utf-8')
    assert TB.msid_tiles_file(str(f)) == {'5_a': PLITKA}
    monkeypatch.delenv(TB.MSID_TILES_ENV, raising=False)
    assert TB.msid_tiles_file() == {} and TB.msid_tiles_file(str(tmp_path / 'net.json')) == {}
    (tmp_path / 'bad.json').write_text('{не json', encoding='utf-8')
    assert TB.msid_tiles_file(str(tmp_path / 'bad.json')) == {}
    monkeypatch.setenv(TB.MSID_TILES_ENV, str(f))
    assert TB.msid_tiles_file() == {'5_a': PLITKA}


def test_snimok_nahodit_plitku_po_msid_i_schitaet_ostalnoe(tmp_path):
    img = tmp_path / 'img'
    img.mkdir()
    u_est, u_net = 'https://shop/a.jpg', 'https://shop/b.jpg'
    (tmp_path / MS.tile_name(u_est)).write_bytes(b'x')   # плитка для первого лежит в витрине
    media = {('5', 'a'): {'img': u_est}, ('5', 'b'): {'img': u_net}}
    variants = [{'items': [mk({'msid': '5_a'}), mk({'msid': '5_b'}), mk({'msid': '5_gone'}), mk({'msid': '5_a'}), mk({'msid': '5_has', 'img': 'img/x.jpg'})]}]
    out, st = MS.snapshot(variants, lambda mid, eid: media.get((mid, eid)), {}, str(tmp_path), TB.goods_img_urls)
    assert out == {'5_a': MS.tile_name(u_est)} and st == {'msid': 3, 'найдено': 1, 'нет_товара': 1, 'нет_файла': 1}


def test_snimok_beret_adres_iz_ocheredi_kartinok(tmp_path):
    u = 'https://shop/q.jpg'
    (tmp_path / 'img').mkdir()
    (tmp_path / MS.tile_name(u)).write_bytes(b'x')
    out, st = MS.snapshot([{'items': [mk({'msid': '5_q'})]}], lambda mid, eid: None, {'5_q': [u]}, str(tmp_path), TB.goods_img_urls)
    assert out == {'5_q': MS.tile_name(u)} and st['найдено'] == 1


def test_carried_tiles_korobka_nejroseti_ne_poterya_no_pid():
    """Z1803 (Z1802): предмет `opus_box` без pid и без плитки в снимке — это `box`, а не «нет pid»; настоящая потеря по-прежнему `no_pid`."""
    vs = [{'items': [{'role': 'ванна', 'strategy': 'opus_box', 'sku': {'msid': None}}, mk({'msid': None}), mk({'msid': '5_a'})]}]
    st = TB.carried_tiles(vs, lambda: {}, NET_GOODS, lambda img: True, {'5_a': PLITKA})
    assert (st['set'], st['msid_set'], st['box'], st['no_pid']) == (1, 1, 1, 1)


def test_carried_tiles_bez_korobok_klyucha_box_net():
    """Прежние данные без коробок: ключа `box` в счётчике нет — прежние сравнения словаря не ломаются."""
    st = TB.carried_tiles([{'items': [mk({'msid': None})]}], lambda: {}, NET_GOODS, lambda img: True)
    assert 'box' not in st and st['no_pid'] == 1


def test_carried_tiles_popadaet_v_otchet_perevypuska():
    """Счётчик плиток доходит до `report['carried_tiles']` (его читает `tools/floorplan/reissue.py` → строка, report.json, журнал)."""
    from test_trial_bundle import CATALOG, GCTX, goods_bedroom_part
    flat = flat_with_bedrooms()
    old = TB.build(JOB, flat, scene_for(flat), ctx=GCTX, parts=[goods_bedroom_part()])
    new, rep = RI.reissue(JOB, flat, old, ctx={**GCTX, 'catalog_tiles': lambda: {}, 'na_prode': lambda img: True})
    assert isinstance(rep.get('carried_tiles'), dict) and {'set', 'no_pid', 'no_sid', 'no_tile', 'off_prod'} <= set(rep['carried_tiles'])
