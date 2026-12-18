"""Правка окон и дверей владельцем на пути Этажей (план try-skvoznoy-02, срез С4; T-try-S4).

* `opening_edits` на РЕЗУЛЬТАТЕ ЭТАЖЕЙ (строка среза С4 плана): переходник `plan_to_result.convert_level` → правка ложится, комнаты задеты;
* `plan_edits`: тот же итог проёмов → на исходный план для 3D (сопоставление `s<n>` с пропуском проёма без стены, сдвиг, снятие, добавление,
  окно не на наружной стене), площадь «внутри стен» — одна для 2D и 3D;
* воркер: claim etazhi берёт только `edit`, прочие пересборки — отказ, `edit` → `EtazhiEdit` и план с правками на сервер.
Сеть и сборщик — подделки; агента и платного нет."""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import etazhi_edit  # noqa: E402
import opening_edits as OE  # noqa: E402
import plan_edits as PE  # noqa: E402
import plan_to_result as PTR  # noqa: E402
import worker as wk  # noqa: E402

PLAN = json.loads((ROOT / 'tests' / 'fixtures' / 'trial-plan-clean.json').read_text(encoding='utf-8'))
JID, RID = 'AbCdEfGhIjKlMnOpQrStUv', 'RbCdEfGhIjKlMnOpQrStUv'


def result_of(plan):
    k = PE.unit_k(plan)
    return {'version': 1, 'units': 'cm', 'panels': [PTR.convert_level(lv, k, i, []) for i, lv in enumerate(plan['levels'])]}


def edit(res, key, **kw):
    """Правка, как её отдаёт claim (`openingEditsOf`): распознанный `s<n>` — с номером и центром как прочитан."""
    ops = res['panels'][0]['openings']
    e = {'panel': 'p0', 'key': key, 'srcIdx': None, 'srcC': None, 'kind': 'door', 'c': None, 'widthCm': 80, 'removed': False, 'built': False}
    if key[0] == 's':
        o = ops[int(key[1:])]
        e.update(srcIdx=int(key[1:]), srcC=list(o['c']), kind=o['kind'], c=list(o['c']), widthCm=o['widthCm'])
    e.update(kw)
    return e


# ── opening_edits на результате Этажей ──

def test_opening_edits_on_etazhi_result_move_remove_add():
    res = result_of(PLAN)
    ops = res['panels'][0]['openings']
    assert [o['kind'] for o in ops] == ['door'] * 5 + ['window'] * 3
    entry = ops[0]                                                   # входная дверь на w_bot (стена идёт справа налево): центр (788, 652) см
    assert entry['c'] == [788.0, 652.0] and entry['widthCm'] == 90.0
    es = [edit(res, 's0', c=[758.0, 652.0], widthCm=100), edit(res, 's3', removed=True),
          edit(res, 'uNewWin01', kind='window', c=[600.0, 0.0], widthCm=120)]
    ed, done = OE.apply(res, es)
    assert len(done) == 3
    got = {o['key']: o for o in ed['panels'][0]['openings']}
    assert got['s0']['c'] == [758.0, 652.0] and got['s0']['widthCm'] == 100 and got['s0']['user'] is True
    assert 's3' not in got and got['uNewWin01']['kind'] == 'window' and got['uNewWin01']['exterior'] is True
    dirty = OE.dirty_rooms(res, done)
    assert ('p0', 'p0-r2') in dirty and ('p0', 'p0-r3') in dirty    # дверь ванной снята — ванная и комната 2 по обе стороны стены
    assert ('p0', 'p0-r1') in dirty                                  # окно сверху у комнаты 1
    assert res['panels'][0]['openings'][0]['c'] == [788.0, 652.0]   # канон не меняется


# ── plan_edits: итог → исходный план для 3D ──

def test_from_result_moves_removes_and_adds_on_the_plan():
    res = result_of(PLAN)
    ed, _ = OE.apply(res, [edit(res, 's0', c=[758.0, 652.0], widthCm=100), edit(res, 's3', removed=True),
                           edit(res, 'uNewWin01', kind='window', c=[600.0, 0.0], widthCm=120)])
    out = PE.from_result(PLAN, ed)
    ops = {o['id']: o for o in out['levels'][0]['openings']}
    assert ops['d_entry'] == {'id': 'd_entry', 'wall': 'w_bot', 'type': 'door', 'offset': pytest.approx(1.65), 'width': pytest.approx(1.0)}
    assert 'd_bath' not in ops
    new = ops['u_NewWin01']
    assert (new['wall'], new['type'], new['offset'], new['width']) == ('w_top', 'window', pytest.approx(5.4), pytest.approx(1.2))
    assert ops['win_k'] == PLAN['levels'][0]['openings'][5]          # без правки — запись агента как была
    assert PLAN['levels'][0]['openings'][0]['offset'] == 1.4         # исходный план не меняется


def test_from_result_skips_opening_without_wall_like_the_adapter():
    plan = copy.deepcopy(PLAN)
    plan['levels'][0]['openings'].insert(0, {'id': 'ghost', 'wall': 'w_nope', 'type': 'door', 'offset': 0, 'width': 0.8})
    res = result_of(plan)
    assert len(res['panels'][0]['openings']) == 8                    # переходник проём без стены не кладёт
    ed, _ = OE.apply(res, [edit(res, 's0', removed=True)])          # s0 результата = d_entry плана, не «ghost»
    ids = [o['id'] for o in PE.from_result(plan, ed)['levels'][0]['openings']]
    assert 'd_entry' not in ids and 'ghost' in ids and 'd_room1' in ids


def test_opening_kind_goes_to_plan_as_passage():
    """S2 (план try-redaktor-plana-01): «проём» человека → тип plan.v1 `passage` (обратное переходнику); распознанную дверь сделали
    проёмом — тоже passage (прежде любой правленый не-окно становился дверью); на внутренней стене ложится (окну нужна наружная)."""
    res = result_of(PLAN)
    ed, done = OE.apply(res, [edit(res, 's1', kind='opening', widthCm=160), edit(res, 'uArch0001', kind='opening', c=[497.0, 150.0], widthCm=120)])
    assert len(done) == 2
    got = {o['key']: o for o in ed['panels'][0]['openings']}
    assert got['s1']['kind'] == 'opening' and got['uArch0001']['kind'] == 'opening' and got['uArch0001']['exterior'] is False
    ops = {o['id']: o for o in PE.from_result(PLAN, ed)['levels'][0]['openings']}
    assert ops['d_room1']['type'] == 'passage' and ops['d_room1']['width'] == pytest.approx(1.6)
    assert ops['u_Arch0001']['type'] == 'passage' and ops['u_Arch0001']['width'] == pytest.approx(1.2)
    assert PTR.convert_level(PE.from_result(PLAN, ed)['levels'][0], 100.0, 0, [])['openings'][1]['kind'] == 'opening'   # туда-обратно


def test_room_edit_name_and_area_go_to_plan_walls_stay():
    """S1/S3: правка комнаты агента на пути Этажей → в план для 3D имя и площадь Ш × Д (та же, что 2D), стены и полигоны не двигаются;
    комната без правки — как была. −Контроль: правка без размера площадь не меняет."""
    import room_edits as RE
    res = result_of(PLAN)
    ed, done = RE.apply(res, [{'panel': 'p0', 'srcId': 'p0-r1', 'anchor': {'x': 0, 'y': 0}, 'name': 'Спальня', 'kind': 'bedroom',
                               'wCm': 380, 'dCm': 552, 'built': False},
                              {'panel': 'p0', 'srcId': 'p0-r0', 'anchor': {'x': 0, 'y': 0}, 'name': 'Кухня-столовая', 'kind': '', 'wCm': None,
                               'dCm': None, 'built': False}])
    assert len(done) == 2
    logs = []
    out = PE.from_result(PLAN, ed, log=logs.append)
    lv, src = out['levels'][0], PLAN['levels'][0]
    assert lv['rooms'][1]['name'] == 'Спальня' and lv['rooms'][1]['area'] == pytest.approx(20.98)
    assert lv['rooms'][0]['name'] == 'Кухня-столовая' and 'area' not in lv['rooms'][0]
    assert lv['rooms'][2] == src['rooms'][2] and lv['walls'] == src['walls'] and lv['rooms'][1]['polygon'] == src['rooms'][1]['polygon']
    assert lv['openings'] == src['openings'] and logs == []
    assert PE.room_areas(PE.fill_areas(out))['p0-r1'] == pytest.approx(20.98)   # 3D показывает ту же площадь
    assert 'area' not in src['rooms'][1]                              # исходный план не меняется


def test_merged_room_has_one_floor_in_3d():
    """«Слить с соседней» (TG 7408): полигон удалённой комнаты уходит из комнат уровня — иначе в 3D два пола в одном месте и он мерцает.
    −Контроль: без слияния (удалена, но не накрыта контуром) комнат столько же; остальные комнаты не тронуты."""
    import room_edits as RE
    res = result_of(PLAN)
    ct = [[0, 0], [973, 0], [973, 357], [497, 357], [497, 267], [0, 267]]
    base = {'panel': 'p0', 'name': 'Кухня', 'kind': '', 'wCm': None, 'dCm': None, 'built': False}
    ed, done = RE.apply(res, [{**base, 'srcId': 'p0-r0', 'anchor': {'x': 0.25, 'y': 0.2}, 'contour': ct},
                              {**base, 'srcId': 'p0-r1', 'anchor': {'x': 0.75, 'y': 0.2}, 'removed': True}])
    assert len(done) == 2
    logs = []
    lv, src = PE.from_result(PLAN, ed, log=logs.append)['levels'][0], PLAN['levels'][0]
    assert [r['id'] for r in lv['rooms']] == ['r_kitchen', 'r_bath', 'r_room2', 'r_hall']
    assert lv['rooms'][0]['polygon'] == [[p[0] / 100, p[1] / 100] for p in ct]
    assert lv['rooms'][1:] == src['rooms'][2:]
    assert any('слитые комнаты' in m for m in logs)
    ed2, _ = RE.apply(res, [{**base, 'srcId': 'p0-r1', 'anchor': {'x': 0.75, 'y': 0.2}, 'removed': True}])
    assert len(PE.from_result(PLAN, ed2)['levels'][0]['rooms']) == len(src['rooms'])


def test_door_near_corner_stays_on_its_wall_and_window_needs_exterior_wall():
    res = result_of(PLAN)
    ed, _ = OE.apply(res, [edit(res, 's0', c=[640.0, 640.0], widthCm=80),
                           edit(res, 'uInnerWin', kind='window', c=[497.0, 150.0], widthCm=100)])
    logs = []
    ops = {o['id']: o for o in PE.from_result(PLAN, ed, log=logs.append)['levels'][0]['openings']}
    assert ops['d_entry']['wall'] == 'w_bot'                         # 3 см от w_hall_l, 12 от своей w_bot — остаётся на своей
    assert not any(i.startswith('u_') for i in ops) and any('uInnerWin' in m for m in logs)   # окно на перегородке в 3D не ложится


def test_no_opening_keys_means_plan_unchanged():
    assert PE.from_result(PLAN, result_of(PLAN)) == PLAN


# ── площадь — одна для 2D и 3D ──

def test_fill_areas_net_of_walls_like_planwalk():
    got = PE.room_areas(PE.fill_areas(PLAN))
    # кухня: 4,97 × 2,67 по осям; наружные стены 30 см (половина — 15), внутренние 12 (6): (4,97−0,21) × (2,67−0,21)
    assert got['p0-r0'] == pytest.approx(4.76 * 2.46, abs=0.01)
    assert got['p0-r1'] == pytest.approx(4.55 * 3.36, abs=0.01)     # комната 1: (4,76−0,21) × (3,57−0,21)
    assert set(got) == {f'p0-r{j}' for j in range(5)}


def test_fill_areas_keeps_label_area_and_own_thickness():
    plan = copy.deepcopy(PLAN)
    plan['levels'][0]['rooms'][0]['area'] = 12.4
    for w in plan['levels'][0]['walls']:
        w['thickness'] = 0.2
    got = PE.room_areas(PE.fill_areas(plan))
    assert got['p0-r0'] == 12.4
    assert got['p0-r1'] == pytest.approx(4.56 * 3.37, abs=0.01)     # своя толщина 20 см у всех стен: по 10 с каждой стороны


# ── воркер на пути Этажей ──

class FakeApi:
    def __init__(self, plan=None):
        self.calls, self.plan = [], plan

    def call(self, method, path, body=None, **kw):
        self.calls.append((method, path, body))
        if path == f'/api/trial/worker/{JID}/plan':
            if method == 'GET':
                return (200, {'ok': True, 'plan': self.plan}) if self.plan else (404, {'ok': False})
            return 200, {'ok': True}
        if path == '/api/trial/worker/rebuild/fail':
            return 200, {'ok': True}
        return 404, None


def rebuild(kind, res, ops):
    return {'id': RID, 'jobId': JID, 'attempt': 1, 'leaseToken': 't' * 22, 'kind': kind, 'result': res, 'rooms': [], 'edits': [],
            'openingEdits': ops, 'baseVersion': 2}


def test_rebuild_skills_etazhi_only_edit(tmp_path):
    assert wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi', furnish=False), api=FakeApi()).rebuild_skills() == {'rebuilds': True, 'edit': True, 'fon': True}
    assert wk.Worker(wk.Cfg(base=tmp_path, furnish=False), api=FakeApi()).rebuild_skills() == {}
    assert wk.Worker(wk.Cfg(base=tmp_path), api=FakeApi()).rebuild_skills()['reparse'] is True


def test_rebuild_skills_fon_only_etazhi(tmp_path):
    """Z30 Ф8: навык fon (фоновая пересборка по «Сохранить») — только у читателя etazhi, при любом furnish; у legacy его нет."""
    assert wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi'), api=FakeApi()).rebuild_skills().get('fon') is True
    assert 'fon' not in wk.Worker(wk.Cfg(base=tmp_path), api=FakeApi()).rebuild_skills()


def test_etazhi_refuses_non_edit_rebuild(tmp_path):
    api = FakeApi()
    w = wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi', furnish=False), api=api)
    w.process_rebuild(rebuild('furnish', result_of(PLAN), []))
    fail = next(b for m, p, b in api.calls if p == '/api/trial/worker/rebuild/fail')
    assert fail['code'] == 'internal' and fail['retryable'] is False and 'only edit' in fail['detail']


def test_etazhi_edit_publishes_and_sends_plan_with_edits(tmp_path, monkeypatch):
    res = result_of(PLAN)
    ops = [edit(res, 's3', removed=True)]
    seen = {}

    class Fake(etazhi_edit.EtazhiEdit):
        def step(self, tag, scene, parts, fallback, publish=True):
            seen['step'] = (tag, publish, sorted(self.dirty))
            self.cur, self.outcome = {'trial': {'complete': True}}, 'published'
            return scene, parts

    monkeypatch.setattr(etazhi_edit, 'EtazhiEdit', Fake)
    api = FakeApi(plan=PLAN)
    w = wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi', furnish=False), api=api)
    w.process_rebuild(rebuild('edit', res, ops))
    assert seen['step'][:2] == ('v1-final', True) and ('p0', 'p0-r2') in seen['step'][2]   # одна версия «стены и проёмы», с ракурсами
    assert (RID, 'rebuilt') in w.done
    post = next(b for m, p, b in api.calls if m == 'POST' and p == f'/api/trial/worker/{JID}/plan')
    assert post['edited'] is True
    lv = post['plan']['levels'][0]
    assert 'd_bath' not in [o['id'] for o in lv['openings']]
    assert all(r['area'] > 0 for r in lv['rooms'])                   # площадь для 3D = та же, что 2D


def test_etazhi_room_edit_of_agent_rebuilds_room_and_sends_plan(tmp_path, monkeypatch):
    """S1: правка комнаты агента (claim `edits`) на пути Этажей — одна версия «стены и проёмы»: комната правки задета (её стадия
    пересоберёт), площадь Ш × Д в версии и в плане для 3D; мебели нет (без подтверждения)."""
    res = result_of(PLAN)
    seen = {}

    class Fake(etazhi_edit.EtazhiEdit):
        def step(self, tag, scene, parts, fallback, publish=True):
            r1 = next(r for r in self.result['panels'][0]['rooms'] if r['id'] == 'p0-r1')
            seen['step'] = (tag, sorted(self.dirty), r1['areaM2'], r1['name'], self.mebel)
            self.cur, self.outcome = {'trial': {'complete': True}}, 'published'
            return scene, parts

    monkeypatch.setattr(etazhi_edit, 'EtazhiEdit', Fake)
    api = FakeApi(plan=PLAN)
    w = wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi', furnish=False), api=api)
    rb = rebuild('edit', res, [])
    rb['edits'] = [{'panel': 'p0', 'srcId': 'p0-r1', 'anchor': {'x': 0.5, 'y': 0.27}, 'name': 'Спальня', 'kind': 'bedroom', 'wCm': 380,
                    'dCm': 552, 'built': False, 'dimsOk': False}]
    w.process_rebuild(rb)
    assert seen['step'] == ('v1-final', [('p0', 'p0-r1')], 20.98, 'Спальня', False)
    assert (RID, 'rebuilt') in w.done
    post = next(b for m, p, b in api.calls if m == 'POST' and p == f'/api/trial/worker/{JID}/plan')
    assert post['edited'] is True and post['plan']['levels'][0]['rooms'][1]['area'] == pytest.approx(20.98)


def test_etazhi_edit_with_nothing_applied_is_no_match(tmp_path):
    api = FakeApi(plan=PLAN)
    w = wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi', furnish=False), api=api)
    w.process_rebuild(rebuild('edit', result_of(PLAN), [{'panel': 'p0', 'key': 's7', 'srcIdx': 7, 'srcC': [9999, 9999], 'kind': 'door',
                                                          'c': [9999, 9999], 'widthCm': 80, 'removed': True, 'built': False}]))
    fail = next(b for m, p, b in api.calls if p == '/api/trial/worker/rebuild/fail')
    assert fail['code'] == 'no_match'
    assert not any(m == 'POST' and p.endswith('/plan') for m, p, b in api.calls)


# ── S4: тяга общей стены → 2D (room_edits) и 3D (plan_edits) ──

def _pull_edits(res, dx_cm=50.0):
    """Правки с контурами трёх комнат у стены x = 497 см (Кухня, Комната 1, Комната 2): вершины на линии стены уезжают на dx_cm."""
    import room_edits as RE
    edits = []
    for r in res['panels'][0]['rooms']:
        if not any(abs(p[0] - 497.0) < 1 for p in r['contour']):
            continue
        new = [[p[0] + (dx_cm if abs(p[0] - 497.0) < 1 else 0.0), p[1]] for p in r['contour']]
        edits.append({'panel': 'p0', 'srcId': r['id'], 'anchor': {'x': 0.5, 'y': 0.5}, 'name': '', 'kind': '', 'wCm': None, 'dCm': None,
                      'built': False, 'contour': new})
    return RE, edits


def test_wall_pull_moves_3d_walls_and_polygons_and_keeps_far_walls():
    res = result_of(PLAN)
    RE, edits = _pull_edits(res)
    assert len(edits) == 3
    edited, done = RE.apply(res, edits)
    assert len(done) == 3
    out = PE.from_result(PLAN, edited)
    lv = {w['id']: w for w in out['levels'][0]['walls']}
    assert lv['w_kitchen_r']['from'] == [5.47, 0.0] and lv['w_kitchen_r']['to'] == [5.47, 3.57]       # сама стена — на +0,5 м
    assert lv['w_kitchen_b']['from'] == [0.0, 2.67] and lv['w_kitchen_b']['to'] == [5.47, 2.67]       # растянулась за вершиной
    assert lv['w_room1_b']['from'] == [5.47, 3.57] and lv['w_room1_b']['to'] == [9.73, 3.57]
    assert lv['w_top']['from'] == [0.0, 0.0] and lv['w_top']['to'] == [9.73, 0.0] and lv['w_left']['from'] == [0.0, 0.0]   # дальние — на месте
    assert lv['w_bath_r']['from'] == [2.67, 2.67]
    rooms = out['levels'][0]['rooms']
    assert rooms[0]['polygon'][1] == [5.47, 0.0] and rooms[1]['polygon'][0] == [5.47, 0.0] and rooms[2]['polygon'][0] == [0.0, 2.67]
    assert PLAN['levels'][0]['walls'][4]['from'] == [4.97, 0]                                           # исходный план не тронут


def test_wall_pull_2d_sum_of_areas_and_openings_follow_wall():
    res = result_of(PLAN)
    RE, edits = _pull_edits(res)
    edited, _ = RE.apply(res, edits)
    ids = [e['srcId'] for e in edits]
    by = {r['id']: r for r in res['panels'][0]['rooms']}
    before = sum(RE.poly_area_cm2(by[i]['contour']) for i in ids) / 1e4
    after = {r['id']: r['areaM2'] for r in edited['panels'][0]['rooms']}
    # Кухня растёт, Комната 1 (справа) уменьшается, у Комнаты 2 прирастает выступ у той же стены: сумма площадей трёх комнат прежняя
    assert abs(sum(after[i] for i in ids) - before) <= 0.03 and after[ids[0]] > RE.poly_area_cm2(by[ids[0]]['contour']) / 1e4
    assert not OE.off_wall(edited, [])                                                                  # пока правок проёмов нет
    # проём, поставленный страницей на сдвинутую стену (x = 547), — у стены; а оставленный на старой линии (x = 440 → 0) — нет
    on = {'panel': 'p0', 'key': 'u1', 'kind': 'window', 'c': [547.0, 100.0], 'widthCm': 90, 'removed': False, 'built': False}
    off = {'panel': 'p0', 'key': 'u2', 'kind': 'window', 'c': [700.0, 800.0], 'widthCm': 90, 'removed': False, 'built': False}
    edited2, done = OE.apply(edited, [on, off])
    got = OE.off_wall(edited2, done)
    assert [k for k, _ in got] == ['u2'] and 'не у стены' in got[0][1]
