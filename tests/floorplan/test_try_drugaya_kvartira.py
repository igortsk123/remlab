"""Проверка кодом «нарисована другая квартира» (T-20261130-pripiska-chuzhoe, совет 114 § 3, слово директора router 30.11): `try_pripiska.drugaya_kvartira` и
`drugaya_kvartira_v_result` (вызов — `try_etazhi.dk_v_result` из `build_result` сразу после `nomera_v_result`, не зависит от номеров). Без сети, моделей и данных DEV (идёт в CI).
ОДНО условие: доля строк таблицы взятой квартиры, чья площадь (±допуск) совпала с комнатой плана (после масштаба, по внутренним граням — как `vnutr_m2` сверки С5), меньше порога.
Привязка точек к плану в условии не участвует (на spb-10463179 подгонка по чернилам вырождена: план 3,5 % листа — «мимо» и у своей, и у чужой квартиры).
  • настоящие данные четырёх листов (`tests/floorplan/data/try_drugaya_kvartira/`):
      live-bWQn3SF1 — боевое задание прода bb29bba7c (spb-10463179, человек выбрал кв. 1, Opus нарисовал кв. 2; НАСТОЯЩИЙ komnaty.json, план и подгонка) — «+», 2 из 7;
      kazan-10643283 (нарисована 3А при K = 1В) — «+», 1 из 5;
      spb-10463179 стенд rab-26 (К = 2, нарисована кв. 2 — своя) и kazan-12618633 (4 из 4 точек легли) — «−». Таблицы стенда — сборка из ответа 8b (`NM.sobrat`), не боевой komnaty.json;
  • синтетика: своя / чужая / зеркальная; выкл (нет файла / блока / enabled не true) — итог листа побайтно как был; пороги — в json (в коде чисел нет)."""
import ast
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import try_etazhi as te  # noqa: E402
import try_pripiska as tpr  # noqa: E402

DATA = Path(__file__).parent / 'data' / 'try_drugaya_kvartira'
REPO_RULES = json.loads(Path(tpr.RULES_PATH).read_text(encoding='utf-8'))
BLOCK = REPO_RULES['drugaya_kvartira']
GRID = [(0, 0, 4, 3), (4, 0, 9, 3), (0, 3, 4, 6.5), (4, 3, 9, 6.5)]


def _j(sid, name):
    return json.loads((DATA / f'{sid}.{name}.json').read_text(encoding='utf-8'))


def real(sid):
    """→ (komnaty.json задания, plan-clean.json). live — боевой komnaty.json целиком; стенд — таблица + kvartira из meta."""
    if sid.startswith('live'):
        return _j(sid, 'komnaty'), _j(sid, 'plan')
    meta = _j(sid, 'meta')
    return {**_j(sid, 'tab'), 'kvartira': {'apartments': meta['N'], 'vzyata': meta['K']}}, _j(sid, 'plan')


def grid_plan():
    walls, rs = [], []
    for i, (x0, y0, x1, y1) in enumerate(GRID):
        rs.append({'id': 'r%d' % (i + 1), 'name': 'Комната', 'polygon': [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], 'area': (x1 - x0) * (y1 - y0)})
        for a, b, ext in (((x0, y0), (x1, y0), y0 == 0), ((x1, y0), (x1, y1), x1 >= 9), ((x0, y1), (x1, y1), y1 == 6.5), ((x0, y0), (x0, y1), x0 == 0)):
            walls.append({'id': 'w%d' % (len(walls) + 1), 'from': list(a), 'to': list(b), 'kind': 'exterior' if ext else 'interior'})
    return {'version': 1, 'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'openings': [], 'rooms': rs}]}


def tab(areas, n=2):
    return {'stroki': [{'nomer': i, 'nazvanie': 'Помещение %d' % i, 'ploshchad': {'znach': a}} for i, a in enumerate(areas)], 'kvartira': {'apartments': n, 'vzyata': 1}}


def res_of(verdict='ready', rules=None, text='Готово: проверка не нашла, к чему придраться'):
    return {'etazhi': {'reader': 'etazhi', 'verdict': verdict, 'verdictText': text, 'rules': list(rules or [])}, 'panels': []}


@pytest.fixture
def flag(tmp_path, monkeypatch):
    """Файл правил во временной папке; по умолчанию как в репозитории, но ВКЛЮЧЁН блок drugaya_kvartira."""
    p = tmp_path / 'try-pripiska.json'

    def put(doc):
        p.write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
        monkeypatch.setattr(tpr, 'RULES_PATH', p)
        return p
    put({**REPO_RULES, 'drugaya_kvartira': {**BLOCK, 'enabled': True}})
    put.path = p
    return put


# ── настоящие данные ─────────────────────────────────────────────────────────────────────────────────────

def test_repo_flag_is_off_and_thresholds_live_in_json():
    assert BLOCK['enabled'] is False and BLOCK['_why']
    assert BLOCK['dolya_sovpalo'] == 0.5 and BLOCK['dopusk_ploshchadi'] == 0.05                   # записано до мерки, на листах не подбиралось
    assert set(BLOCK) == {'_why', 'enabled', 'dolya_sovpalo', 'dopusk_ploshchadi'}                    # одно условие: старых порогов (точки мимо, доля плана на листе) нет


@pytest.mark.parametrize('sid,sov,strok', [('live-bWQn3SF1', 2, 7), ('kazan-10643283', 1, 5)])
def test_real_drawn_other_apartment_fires(sid, sov, strok):
    kom, plan = real(sid)
    d = tpr.drugaya_kvartira(kom, plan, BLOCK)
    assert d and (d['sovpalo'], d['strok']) == (sov, strok) and d['dolya'] < BLOCK['dolya_sovpalo']


def test_real_live_task_through_dk_v_result(tmp_path, flag):
    """Боевое задание bWQn3SF1 целиком через `try_etazhi.dk_v_result` (настоящий komnaty.json, план): было «готово» → «на правку» с ДК."""
    wd = tmp_path / 'wd'
    wd.mkdir()
    (wd / 'komnaty.json').write_text(json.dumps(_j('live-bWQn3SF1', 'komnaty'), ensure_ascii=False), encoding='utf-8')
    ctx = SimpleNamespace(wd=wd, sheet=wd / 'sheet.png')
    r = res_of()
    te.dk_v_result(ctx, r, DATA / 'live-bWQn3SF1.plan.json')
    e = r['etazhi']
    assert e['verdict'] == 'fix' and e['verdictText'] == 'На правку: нарисована другая квартира' and e['rules'] == [{'code': 'ДК', 'text': 'нарисована другая квартира'}]
    flag({**REPO_RULES, 'drugaya_kvartira': {**BLOCK, 'enabled': False}})                            # выкл — побайтно как было
    r_off = res_of()
    te.dk_v_result(ctx, r_off, DATA / 'live-bWQn3SF1.plan.json')
    assert json.dumps(r_off, ensure_ascii=False) == json.dumps(res_of(), ensure_ascii=False)


def test_real_spb_stand_own_apartment_is_silent_exactly_on_threshold():
    """Стенд spb-10463179: нарисована своя квартира, 3 из 6 = РОВНО порог 0,5 — молчит только потому, что условие строгое («меньше»). −контроль: порог чуть выше → сработало бы."""
    kom, plan = real('spb-10463179')
    assert tpr.drugaya_kvartira(kom, plan, BLOCK) is None
    assert tpr.drugaya_kvartira(kom, plan, {**BLOCK, 'dolya_sovpalo': 0.51}) is not None


def test_real_kazan_12618633_own_apartment_is_silent():
    kom, plan = real('kazan-12618633')
    assert tpr.drugaya_kvartira(kom, plan, BLOCK) is None


@pytest.mark.parametrize('sid', ['spb-10463179', 'kazan-12618633'])
def test_dk_v_result_flag_on_minus_sheets_untouched(tmp_path, flag, sid):
    wd = tmp_path / 'wd'
    wd.mkdir()
    kom, _plan = real(sid)
    (wd / 'komnaty.json').write_text(json.dumps(kom, ensure_ascii=False), encoding='utf-8')
    r = res_of()
    te.dk_v_result(SimpleNamespace(wd=wd, sheet=wd / 'sheet.png'), r, DATA / f'{sid}.plan.json')
    assert json.dumps(r, ensure_ascii=False) == json.dumps(res_of(), ensure_ascii=False)


# ── вызов ДК: из build_result, не из nomera_v_result (совет 115 § ❗) ─────────────────────────────────────────

def _wd_live(tmp_path, bez_nomerov):
    wd = tmp_path / 'wd'
    wd.mkdir(parents=True)
    kom = _j('live-bWQn3SF1', 'komnaty')
    if bez_nomerov:
        kom = {**kom, 'nomera': {}}                                                   # у листа нет номеров комнат (kom.nomera пуст)
    (wd / 'komnaty.json').write_text(json.dumps(kom, ensure_ascii=False), encoding='utf-8')
    return SimpleNamespace(wd=wd, sheet=wd / 'sheet.png')


def test_two_apartments_sheet_without_numbers_still_fires(tmp_path, flag):
    """Лист N = 2 без номеров комнат: раньше `nomera_v_result` выходила до ДК и ДК молчала; теперь `dk_v_result` — срабатывает."""
    ctx = _wd_live(tmp_path, bez_nomerov=True)
    assert not ((json.loads((ctx.wd / 'komnaty.json').read_text(encoding='utf-8')).get('nomera') or {}).get('nomera'))
    r = res_of()
    te.dk_v_result(ctx, r, DATA / 'live-bWQn3SF1.plan.json')
    e = r['etazhi']
    assert e['verdict'] == 'fix' and e['rules'] == [{'code': 'ДК', 'text': 'нарисована другая квартира'}]
    r2 = res_of()                                                                    # и с номерами — то же
    te.dk_v_result(_wd_live(tmp_path / 'b', bez_nomerov=False), r2, DATA / 'live-bWQn3SF1.plan.json')
    assert r2['etazhi']['verdict'] == 'fix'


def test_nomera_v_result_does_not_call_dk_any_more(tmp_path, flag):
    """Одно место вызова: `nomera_v_result` при включённом флаге итог не меняет; в её тексте нет `try_pripiska`."""
    ctx = _wd_live(tmp_path, bez_nomerov=False)
    r = res_of()
    te.nomera_v_result(ctx, r, DATA / 'live-bWQn3SF1.plan.json', DATA / 'live-bWQn3SF1.fit.json')
    assert r['etazhi']['verdict'] == 'ready' and r['etazhi']['rules'] == []
    tree = ast.parse(Path(te.__file__).read_text(encoding='utf-8'))
    fn = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert 'try_pripiska' not in ast.get_source_segment(Path(te.__file__).read_text(encoding='utf-8'), fn['nomera_v_result'])
    calls = [n.func.id for n in ast.walk(fn['build_result']) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert calls.count('dk_v_result') == 1 and calls.index('nomera_v_result') < calls.index('dk_v_result')          # сразу после номеров, один раз


def test_dk_v_result_failure_does_not_drop_result(tmp_path, flag, monkeypatch, capsys):
    """Сбой ДК (битый план / сбой проверки) — итог как был, строка в журнал; нет таблицы комнат — молчит."""
    ctx = _wd_live(tmp_path, bez_nomerov=True)
    r = res_of()
    before = json.dumps(r, ensure_ascii=False)
    te.dk_v_result(ctx, r, tmp_path / 'net-takogo-plana.json')
    assert json.dumps(r, ensure_ascii=False) == before
    monkeypatch.setattr(tpr, 'drugaya_kvartira_v_result', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('сбой')))
    te.dk_v_result(ctx, r, DATA / 'live-bWQn3SF1.plan.json')
    assert json.dumps(r, ensure_ascii=False) == before
    te.dk_v_result(SimpleNamespace(wd=tmp_path / 'pusto', sheet=None), r, DATA / 'live-bWQn3SF1.plan.json')
    assert json.dumps(r, ensure_ascii=False) == before


# ── синтетика ─────────────────────────────────────────────────────────────────────────────────────────────

def test_own_apartment_ready_untouched(flag):
    plan = grid_plan()
    own = tab(tpr.ploshchadi_plana(plan))
    assert tpr.drugaya_kvartira(own, plan, BLOCK) is None
    r = res_of()
    before = json.dumps(r, ensure_ascii=False)
    assert tpr.drugaya_kvartira_v_result(r, own, plan) is None and json.dumps(r, ensure_ascii=False) == before


def test_other_apartment_fires_and_ready_becomes_fix(flag):
    plan = grid_plan()
    other = tab([41.0, 33.3, 27.9, 22.2])                                        # ни одна площадь не среди комнат плана
    r = res_of()
    d = tpr.drugaya_kvartira_v_result(r, other, plan)
    assert d and d['sovpalo'] == 0 and d['strok'] == 4
    e = r['etazhi']
    assert e['verdict'] == 'fix' and e['verdictText'] == 'На правку: нарисована другая квартира' and e['rules'] == [{'code': 'ДК', 'text': 'нарисована другая квартира'}]


def test_mirror_apartment_areas_close_is_silent(flag):
    """Зеркальная квартира: площади те же с разницей в пределах ±5 % — большинство совпало, молчим (безопасная сторона)."""
    plan = grid_plan()
    mirror = tab([a * f for a, f in zip(tpr.ploshchadi_plana(plan), (1.03, 0.97, 1.04, 0.96))])
    assert tpr.drugaya_kvartira(mirror, plan, BLOCK) is None


def test_half_matched_is_not_a_miss_and_tolerance_is_from_json():
    plan = grid_plan()
    pa = tpr.ploshchadi_plana(plan)
    half = tab([pa[0], pa[1], 41.0, 33.3])                                       # 2 из 4 = ровно порог — молчит
    assert tpr.drugaya_kvartira(half, plan, BLOCK) is None
    assert tpr.drugaya_kvartira(half, plan, {**BLOCK, 'dolya_sovpalo': 0.6}) is not None
    near = tab([pa[0] * 1.08, pa[1] * 1.08, pa[2] * 1.08, pa[3] * 1.08])           # все на 8 % мимо: при допуске 5 % — чужая, при 10 % — своя
    assert tpr.drugaya_kvartira(near, plan, BLOCK) is not None
    assert tpr.drugaya_kvartira(near, plan, {**BLOCK, 'dopusk_ploshchadi': 0.1}) is None


def test_plan_areas_are_after_scale_units():
    """Единицы плана (см → м) учитываются так же, как в сверке С5: тот же план в сантиметрах даёт те же площади."""
    plan = grid_plan()
    cm = json.loads(json.dumps(plan))
    cm['units'] = 'cm'
    for lv in cm['levels']:
        for r in lv['rooms']:
            r['polygon'] = [[x * 100, y * 100] for x, y in r['polygon']]
        for w in lv['walls']:
            w['from'], w['to'] = [v * 100 for v in w['from']], [v * 100 for v in w['to']]
    assert [round(a, 3) for a in tpr.ploshchadi_plana(cm)] == [round(a, 3) for a in tpr.ploshchadi_plana(plan)]
    plan['units'] = 'парсек'
    assert tpr.ploshchadi_plana(plan) == []


def test_silent_when_one_apartment_no_kvartira_no_numbers_no_plan_or_bad_thresholds():
    plan = grid_plan()
    other = tab([41.0, 33.3, 27.9, 22.2])
    assert tpr.drugaya_kvartira(tab([41.0, 33.3], n=1), plan, BLOCK) is None
    no_kv = {k: v for k, v in other.items() if k != 'kvartira'}
    assert tpr.drugaya_kvartira(no_kv, plan, BLOCK) is None
    assert tpr.drugaya_kvartira(tab([None, 'x', 0, -3]), plan, BLOCK) is None             # нет напечатанных площадей
    assert tpr.drugaya_kvartira(other, {'units': 'm', 'levels': [{'rooms': []}]}, BLOCK) is None
    assert tpr.drugaya_kvartira(other, None, BLOCK) is None and tpr.drugaya_kvartira(None, plan, BLOCK) is None
    assert tpr.drugaya_kvartira(other, plan, {'enabled': True}) is None                    # порогов в json нет — молчит, в коде чисел нет
    assert tpr.drugaya_kvartira(other, plan, {**BLOCK, 'dolya_sovpalo': 'half'}) is None
    assert tpr.drugaya_kvartira(other, plan, {**BLOCK, 'dopusk_ploshchadi': 7}) is None


def test_fix_already_adds_reason_refused_untouched_dk_not_doubled(flag):
    plan, other = grid_plan(), tab([41.0, 33.3, 27.9, 22.2])
    r = res_of('fix', [{'code': 'П7', 'text': 'площадь комнаты не сходится с цифрой на листе'}], 'На правку: площадь комнаты не сходится с цифрой на листе')
    tpr.drugaya_kvartira_v_result(r, other, plan)
    tpr.drugaya_kvartira_v_result(r, other, plan)                                 # повтор не дублирует
    e = r['etazhi']
    assert [x['code'] for x in e['rules']] == ['П7', 'ДК'] and e['verdict'] == 'fix'
    assert e['verdictText'] == 'На правку: площадь комнаты не сходится с цифрой на листе; нарисована другая квартира'
    rr = res_of('refused', text='Прочитать не удалось')
    before = json.dumps(rr, ensure_ascii=False)
    assert tpr.drugaya_kvartira_v_result(rr, other, plan) is None and json.dumps(rr, ensure_ascii=False) == before
    rp = res_of('partial', text='Готово, но проверено не всё')
    tpr.drugaya_kvartira_v_result(rp, other, plan)
    assert rp['etazhi']['verdict'] == 'fix'


# ── выключатель ───────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('doc', [None, 'no_block', 'enabled_false', 'enabled_string', 'block_garbage'])
def test_flag_off_result_byte_for_byte(flag, doc):
    plan, other = grid_plan(), tab([41.0, 33.3, 27.9, 22.2])
    if doc is None:
        flag.path.write_text('{ битый json', encoding='utf-8')
    elif doc == 'no_block':
        flag({k: v for k, v in REPO_RULES.items() if k != 'drugaya_kvartira'})
    elif doc == 'enabled_false':
        flag({**REPO_RULES, 'drugaya_kvartira': {**BLOCK, 'enabled': False}})
    elif doc == 'enabled_string':
        flag({**REPO_RULES, 'drugaya_kvartira': {**BLOCK, 'enabled': 'true'}})
    else:
        flag({**REPO_RULES, 'drugaya_kvartira': 'вкл'})
    r = res_of()
    before = json.dumps(r, ensure_ascii=False)
    assert tpr.drugaya_kvartira_v_result(r, other, plan) is None
    assert json.dumps(r, ensure_ascii=False) == before


def test_v_result_never_raises_on_garbage(flag):
    for args in ((None, None), ({}, {}), ('x', 1), ({'kvartira': {'apartments': 2}, 'stroki': 5}, {'levels': 7})):
        assert tpr.drugaya_kvartira_v_result(res_of(), *args) is None
    assert tpr.drugaya_kvartira_v_result(None, {}, {}) is None


def test_new_code_has_no_numeric_thresholds():
    tree = ast.parse(Path(tpr.__file__).read_text(encoding='utf-8'))
    allowed = {0, 1, 2, 3}                             # границы доли 0…1, «≥ 2 квартир», знаков округления; порогов (0,5 / 0,05) в коде нет — они в try-pripiska.json
    for fn in tree.body:
        if isinstance(fn, ast.FunctionDef) and fn.name in ('_pravila_dk', '_dolya', 'ploshchadi_plana', 'drugaya_kvartira', 'drugaya_kvartira_v_result'):
            bad = [n.value for n in ast.walk(fn) if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool) and n.value not in allowed]
            assert not bad, (fn.name, bad)
