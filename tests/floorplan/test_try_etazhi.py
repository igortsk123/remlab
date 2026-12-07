"""/try читает путём Этажей (T-try-etazhi-1, ADR-0498): снимок и его проверка, потолок прогонов и страж недели, вид labels5 для экранов площадей,
слова сторожа, масштаб по площадям, процесс-задание с ПОДМЕНОЙ агента (агент по подписке в тестах и CI не зовётся), настройка воркера.

Настоящий `plan_to_result.py` лежит только в снимке на DEV; в CI вместо него — заглушка той же формы (комнаты → контуры), а прогон с настоящим снимком
идёт, когда ZHIVOY на месте (пропуск иначе)."""
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
import try_etazhi as te  # noqa: E402
import worker as wk  # noqa: E402

STUB_P2R = r'''
import argparse, json, os
ap = argparse.ArgumentParser()
for k in ('--plan', '--sheet', '--out', '--fit', '--scale-status'):
    ap.add_argument(k)
a = ap.parse_args()
plan = json.load(open(a.plan, encoding='utf-8'))
rooms = []
for j, r in enumerate(plan['levels'][0]['rooms']):
    c = [[x * 100, y * 100] for x, y in r['polygon']]
    xs, ys = [p[0] for p in c], [p[1] for p in c]
    rooms.append({'id': 'p0-r%d' % j, 'name': r.get('name') or '', 'kind': 'other', 'contour': c,
                  'bbox': {'x': min(xs), 'y': min(ys), 'w': max(xs) - min(xs), 'd': max(ys) - min(ys)},
                  'areaM2': 1.0, 'flags': ['outdoor'] if r.get('use') == 'balcony' else []})
panel = {'id': 'p0', 'title': 'Plan 1', 'rooms': rooms, 'walls': [{'z0': 0.0, 'z1': 260.0, 'polys': []}], 'openings': []}
if a.fit:
    f = json.load(open(a.fit))
    panel['sheet'] = {'x0': f['shift_px'][0], 'y0': f['shift_px'][1], 'pxPerCm': f['scale_px_per_unit_cm']}
res = {'version': 1, 'units': 'cm', 'source': {'mime': 'image/png', 'pages': 1, 'usedPages': 1, 'imageW': 100, 'imageH': 100},
       'scale': {'status': a.scale_status, 'ppm': None, 'inliers': 0, 'n': 0}, 'panels': [panel], 'flags': ['neural_plan_v1'], 'timings': {}, 'costUsd': 0.0}
os.makedirs(a.out, exist_ok=True)
json.dump(res, open(a.out + '/result.json', 'w'))
'''


def sq(x, y, w, d):
    return [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]


PLAN = {'units': 'm', 'levels': [{'id': 'L1', 'rooms': [
    {'name': 'Гостиная', 'use': 'living', 'polygon': sq(0, 0, 5, 4)},          # 20
    {'name': 'Спальня', 'use': 'bedroom', 'polygon': sq(5, 0, 4, 3)},          # 12
    {'name': 'Кухня', 'use': 'kitchen', 'polygon': sq(0, 4, 3, 3)},            # 9
    {'name': 'Лоджия', 'use': 'balcony', 'polygon': sq(3, 4, 3, 1)},           # 3 — не в счёт
]}]}                                                                           # сумма без лоджии 41 м²

L5 = {'rooms': [
    {'name': 'Гостиная', 'area_text': '20.0', 'area_m2': 20.0, 'pt': [250, 200], 'type': 'living', 'unsure': False},
    {'name': 'Спальня', 'area_text': '12.0', 'area_m2': 12.0, 'pt': [700, 150], 'type': 'bedroom', 'unsure': False},
    {'name': 'Кухня', 'area_text': '9.0', 'area_m2': 9.0, 'pt': [150, 500], 'type': 'kitchen', 'unsure': False},
    {'name': 'Лоджия*', 'area_text': '3.0', 'area_m2': 3.0, 'pt': [400, 520], 'type': 'balcony', 'unsure': False}],
    'dims': [], 'totals': [{'label': 'Общая площадь квартиры', 'text': '41.0000'}]}


def make_snapshot(tmp: Path, stub=STUB_P2R, runner='# runner\n') -> Path:
    d = tmp / 'voronka' / 'versii' / '20261128-0400'
    d.mkdir(parents=True)
    files = {'run_sb100.agent.py': runner, 'reader_v2.py': '# reader\n', 'plan_to_result.py': stub}
    for n, t in files.items():
        (d / n).write_text(t, encoding='utf-8')
    lines = [f'{te.sha_file(d / n)}  {n}' for n in files]
    (d / 'SHA256SUMS').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    (tmp / 'voronka' / 'ZHIVOY').write_text(f'versii/{d.name}\n{te.sha_file(d / "SHA256SUMS")}\n', encoding='utf-8')
    return d


# ── снимок ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_snapshot_by_zhivoy_and_by_path(tmp_path):
    d = make_snapshot(tmp_path)
    s = te.resolve_snapshot(None, zhivoy=str(tmp_path / 'voronka' / 'ZHIVOY'))
    assert s['name'] == '20261128-0400' and s['files'] == 3 and s['date'] == '28.11.2026 04:00 (Лондон)'
    assert s['sums_sha'] == te.sha_file(d / 'SHA256SUMS')
    assert te.resolve_snapshot(str(d))['dir'] == str(d.resolve())          # TRIAL_ETAZHI_SNAP — путь снимка


def test_snapshot_changed_file_is_explicit_refusal(tmp_path):
    d = make_snapshot(tmp_path)
    (d / 'reader_v2.py').write_text('# подменили\n', encoding='utf-8')
    with pytest.raises(te.EtazhiError) as e:
        te.resolve_snapshot(str(d))
    assert e.value.code == 'pipeline_error' and e.value.retryable is False
    assert 'не сошёлся с SHA256SUMS' in e.value.detail and 'reader_v2.py' in e.value.detail


def test_snapshot_pointer_hash_and_missing_sums(tmp_path):
    d = make_snapshot(tmp_path)
    z = tmp_path / 'voronka' / 'ZHIVOY'
    z.write_text(f'versii/{d.name}\n{"0" * 64}\n', encoding='utf-8')           # указатель смотрит на другой список сумм
    with pytest.raises(te.EtazhiError) as e:
        te.resolve_snapshot(None, zhivoy=str(z))
    assert 'указатель' in e.value.detail
    (d / 'SHA256SUMS').unlink()
    with pytest.raises(te.EtazhiError) as e2:
        te.resolve_snapshot(str(d))
    assert 'нет SHA256SUMS' in e2.value.detail
    with pytest.raises(te.EtazhiError):
        te.resolve_snapshot(str(tmp_path / 'нет-такого'))


# ── потолок в сутки и страж недели ──────────────────────────────────────────────────────────────────────────

def nums(p5=10, p7=20, now=None):
    now = now or time.time()
    return lambda: (p5, int(now) + 3600, p7, int(now) + 86400)


def test_day_cap_counts_last_24h_only(tmp_path):
    now = 1_800_000_000.0
    te.record_run(tmp_path, 'A', now - 90000)                                  # вчера (> 24 ч) — не в счёт
    for i in range(9):
        te.record_run(tmp_path, f'J{i}', now - 100 - i)
    assert te.runs_last_day(tmp_path, now) == 9
    ten = {'TRIAL_ETAZHI_DAY_CAP': '10'}
    assert te.queue_busy(tmp_path, env=ten, now=now, numbers=nums(now=now)) is None
    te.record_run(tmp_path, 'J9', now - 5)
    why = te.queue_busy(tmp_path, env=ten, now=now, numbers=nums(now=now))
    assert why and 'потолок прогонов за сутки: 10 из 10' in why
    assert te.queue_busy(tmp_path, env={'TRIAL_ETAZHI_DAY_CAP': '11'}, now=now, numbers=nums(now=now)) is None   # настройка
    assert te.DAY_CAP_DEFAULT == 100 and te.queue_busy(tmp_path, env={}, now=now, numbers=nums(now=now)) is None   # С1: потолок суток 100 (TG 1963/1966)


def test_week_no_longer_stops_five_hour_and_broken_counter(tmp_path):
    now = time.time()
    assert te.queue_busy(tmp_path, env={}, now=now, numbers=nums(p7=59, now=now)) is None
    assert te.queue_busy(tmp_path, env={}, now=now, numbers=nums(p7=95, now=now)) is None              # стоп недели снят (С1, TG 1963/1966)
    assert te.queue_busy(tmp_path, env={'TRIAL_ETAZHI_WEEK_STOP': '60'}, now=now, numbers=nums(p7=70, now=now)) is None   # старая настройка не действует
    assert 'пятичасовое окно 90 %' in te.queue_busy(tmp_path, env={}, now=now, numbers=nums(p5=90, now=now))
    assert te.queue_busy(tmp_path, env={}, now=now, numbers=nums(p5=89, now=now)) is None
    # сброс уже прошёл — окно открыто
    assert te.queue_busy(tmp_path, env={}, now=now, numbers=lambda: (99, int(now) - 5, 99, int(now) - 5)) is None

    def broken():
        raise ValueError('нет счётчика лимита')
    assert 'счётчик лимита недоступен' in te.queue_busy(tmp_path, env={}, now=now, numbers=broken)   # без счётчика не гоним
    # боевой путь: «нет открытой учётки со свободным местом» (`uchetki.est_mesto`)
    assert te.queue_busy(tmp_path, env={}, now=now, mesto=lambda: None) is None
    assert te.queue_busy(tmp_path, env={}, now=now, mesto=lambda: 'нет открытой учётки') == 'нет открытой учётки'
    assert 'счётчик лимита недоступен' in te.queue_busy(tmp_path, env={}, now=now, mesto=broken)


# ── labels5 → экраны площадей ───────────────────────────────────────────────────────────────────────────────

def test_labels5_view_for_ask_screens():
    import ask_areas
    v = te.labels5_as_labels4(L5)
    assert [r['name'] for r in v['rooms']] == ['Гостиная', 'Спальня', 'Кухня', 'Лоджия*'] and v['areas'] == [{'label': 'Общая площадь квартиры', 'm2': 41.0}]
    assert ask_areas.build_ask(v)['screen'] == 'none'                           # ≥ 3 комнат с цифрой — не спрашиваем
    few = {'rooms': L5['rooms'][:2] + [dict(L5['rooms'][2], area_m2=None, area_text=None)], 'totals': []}
    ask = ask_areas.build_ask(te.labels5_as_labels4(few))
    assert ask['screen'] == 'check' and ask['found'] == 2 and [r['n'] for r in ask['rooms']] == [1, 2, 3]
    none = {'rooms': [dict(r, area_m2=None, area_text=None) for r in L5['rooms']], 'totals': []}
    assert ask_areas.build_ask(te.labels5_as_labels4(none))['screen'] == 'rooms'
    assert ask_areas.build_ask(te.labels5_as_labels4({'rooms': [], 'totals': []}))['screen'] == 'total'
    assert te.labels5_as_labels4(None) == {'rooms': [], 'areas': []}


def test_write_ask_files(tmp_path):
    from PIL import Image
    sheet = tmp_path / 'sheet.png'
    Image.new('RGB', (200, 100), 'white').save(sheet)
    few = {'rooms': L5['rooms'][:2], 'totals': []}
    ask = te.write_ask(tmp_path, sheet, few)
    assert ask and ask['screen'] == 'check' and (tmp_path / 'ask.json').exists() and (tmp_path / 'ask-sheet.jpg').exists()
    import ask_areas
    assert ask_areas.ask_payload(tmp_path)['ask']['screen'] == 'check'          # воркер шлёт на сайт тем же путём, что у прежнего чтения


# ── слова сторожа ───────────────────────────────────────────────────────────────────────────────────────────────

def test_human_guard_words():
    assert te.human_guard('проверено')['state'] == 'ready'
    p = te.human_guard('проверено частично (чернила листа не объяснены ответом)')
    assert p['state'] == 'partial' and 'чернила листа не объяснены' in p['text']
    f = te.human_guard('звонок П3,П7 (справка: П1)')
    assert f['state'] == 'fix' and [r['code'] for r in f['rules']] == ['П3', 'П7'] and 'у комнаты нет входа' in f['text']
    assert te.human_guard('звонок Нал')['rules'][0]['text'].startswith('начерченный план не лёг')
    r = te.human_guard('отказ', {'исход': 'отказ — в ответе комнат 0'})
    assert r['state'] == 'refused' and 'комнат 0' in r['text']
    assert te.human_guard('?')['state'] == 'refused'


# ── масштаб по площадям ─────────────────────────────────────────────────────────────────────────────────────────

def result_of(rooms):
    return {'panels': [{'rooms': [{'name': n, 'contour': c, 'flags': fl} for n, c, fl in rooms]}]}


RES_OK = result_of([('Гостиная', [[x * 100, y * 100] for x, y in sq(0, 0, 5, 4)], []), ('Спальня', [[x * 100, y * 100] for x, y in sq(5, 0, 4, 3)], []),
                    ('Кухня', [[x * 100, y * 100] for x, y in sq(0, 4, 3, 3)], []), ('Лоджия', [[x * 100, y * 100] for x, y in sq(3, 4, 3, 1)], ['outdoor'])])


def test_scale_from_sheet_total_confirmed():
    sc = te.decide_scale(RES_OK, L5)
    assert sc['status'] == 'area' and sc['areaSrc'] == 'sheet' and sc['areaM2'] == 41.0 and abs(sc['lin']) < 0.01 and 'scale_from_area' in sc['flags']


def test_scale_conflict_is_not_verified_and_not_silently_fixed():
    big = {**L5, 'totals': [{'label': 'Общая площадь квартиры', 'text': '70.0'}]}      # ответ в 1,7 раза меньше площади листа
    sc = te.decide_scale(RES_OK, big)
    assert sc['status'] == 'not_verified' and 'scale_area_conflict' in sc['flags'] and sc['lin'] < -0.2


def test_scale_no_area_is_honest_not_verified():
    none = {'rooms': [dict(r, area_m2=None, area_text=None) for r in L5['rooms']], 'totals': []}
    sc = te.decide_scale(RES_OK, none)
    assert sc['status'] == 'not_verified' and sc['areaM2'] is None and 'scale_no_area' in sc['flags']   # типовой масштаб не подставляем
    assert te.decide_scale(RES_OK, None)['status'] == 'not_verified'


def test_scale_sum_of_parts_needs_every_room_read():
    nototal = {**L5, 'totals': []}
    sc = te.decide_scale(RES_OK, nototal)                                       # сумма комнат листа без лоджии = 41
    assert sc['status'] == 'area' and 'area_sum_of_parts' in sc['flags']
    hole = {**nototal, 'rooms': [dict(L5['rooms'][0], area_m2=None)] + L5['rooms'][1:]}
    assert te.parts_area(hole) is None                                          # не у каждой комнаты цифра — суммы нет
    assert te.parts_area({'rooms': L5['rooms'][:2]}) is None                    # меньше трёх комнат — не опора


def test_scale_person_total_and_listing_text():
    sc = te.decide_scale(RES_OK, {'rooms': [], 'totals': []}, person={'total': 41.5, 'rooms': []})
    assert sc['status'] == 'area' and sc['areaSrc'] == 'person'
    sc2 = te.decide_scale(RES_OK, {'rooms': [], 'totals': []}, listing_text='Продаётся квартира, общая площадь 41 м²')
    assert sc2['status'] == 'area' and sc2['areaSrc'] == 'text'
    sc3 = te.decide_scale(RES_OK, L5, listing_text='общая площадь 60 м²')           # объявление и лист разошлись — не угадываем
    assert sc3['status'] == 'not_verified' and 'area_conflict' in sc3['flags']


# ── масштаб: «погрешность планировки» по площади ВНУТРИ стен (T-20261130-nalozhenie-sluzh; владелец TG 2505, совет 119 § 0/§ 7) ───────────────────────────────

def plan_walled():
    """Две комнаты 5×4 и 4×4 по осям (20 + 16 = 36 м²), наружные стены 0,40 и внутренняя 0,15 (storozh_rules.json p4): внутри стен 17,01 + 13,41 = 30,42 м²."""
    ext = [('w1', [0, 0], [9, 0]), ('w2', [9, 0], [9, 4]), ('w3', [9, 4], [0, 4]), ('w4', [0, 4], [0, 0])]
    walls = [{'id': i, 'from': a, 'to': b, 'kind': 'exterior'} for i, a, b in ext] + [{'id': 'w5', 'from': [5, 0], 'to': [5, 4], 'kind': 'interior'}]
    rooms = [{'id': 'a', 'name': 'Гостиная', 'polygon': [[0, 0], [5, 0], [5, 4], [0, 4]]}, {'id': 'b', 'name': 'Спальня', 'polygon': [[5, 0], [9, 0], [9, 4], [5, 4]]}]
    return {'units': 'm', 'levels': [{'id': 'L1', 'walls': walls, 'openings': [], 'rooms': rooms}]}


def res_walled(extra_outdoor=False):
    rooms = [{'id': 'p0-r0', 'name': 'Гостиная', 'contour': [[0, 0], [500, 0], [500, 400], [0, 400]], 'flags': []},
             {'id': 'p0-r1', 'name': 'Спальня', 'contour': [[500, 0], [900, 0], [900, 400], [500, 400]], 'flags': []}]
    if extra_outdoor:
        rooms.append({'id': 'p0-r2', 'name': 'Лоджия', 'contour': [[900, 0], [1000, 0], [1000, 400], [900, 400]], 'flags': ['outdoor']})
    return {'panels': [{'rooms': rooms}]}


NO_SHEET = {'rooms': [], 'totals': []}


def dev_of(total_text):
    return te.decide_scale(res_walled(), NO_SHEET, listing_text='Общая площадь %s м²' % total_text, plan=plan_walled())


def test_scale_inside_walls_not_by_axes():
    sc = dev_of('30,4')
    assert sc['drawnM2'] == 30.4 and sc['tier'] == 'confirmed' and sc['status'] == 'area' and abs(sc['dev']) < 0.001 and 'scale_axes_only' not in sc['flags']
    ax = te.decide_scale(res_walled(), NO_SHEET, listing_text='Общая площадь 30,4 м²')        # без плана — по осям (36 м²): +18 %, и флаг об этом
    assert ax['dev'] > 0.18 and 'scale_axes_only' in ax['flags'] and ax['tier'] == 'off'


def test_scale_tiers_by_area_5_and_15_percent():
    assert dev_of('29,0')['tier'] == 'confirmed' and dev_of('29,0')['dev'] > 0.04             # +4,9 % → подтверждён
    assert dev_of('28,9')['tier'] == 'approx' and dev_of('28,9')['status'] == 'area'            # +5,3 % → «погрешность N %», масштаб по площади как раньше
    assert dev_of('32,4')['tier'] == 'approx' and dev_of('32,4')['dev'] < -0.06                 # −6 % → «погрешность», не подтверждён
    off_hi, off_lo = dev_of('26,0'), dev_of('36,0')
    assert off_hi['tier'] == 'off' and off_hi['status'] == 'not_verified' and 'scale_area_conflict' in off_hi['flags'] and off_hi['dev'] > 0.15      # +17 %
    assert off_lo['tier'] == 'off' and off_lo['dev'] < -0.15                                                                                       # −15,5 %
    assert te.scale_tier(0.05) == 'confirmed' and te.scale_tier(-0.05) == 'confirmed' and te.scale_tier(0.1501) == 'off'


def test_scale_outdoor_and_excluded_not_counted():
    with_balcony = te.decide_scale(res_walled(extra_outdoor=True), NO_SHEET, listing_text='Общая площадь 30,4 м²', plan=dict(
        plan_walled(), levels=[dict(plan_walled()['levels'][0], rooms=plan_walled()['levels'][0]['rooms'] + [{'id': 'c', 'name': 'Лоджия', 'polygon': [[9, 0], [10, 0], [10, 4], [9, 4]]}])]))
    assert with_balcony['drawnM2'] == 30.4                                                      # лоджия (outdoor) в сумму не идёт


def test_scale_thickness_single_source():
    import json
    sr = json.loads((te.HERE / 'etazhi' / 'storozh_rules.json').read_text(encoding='utf-8'))
    th = sr['p4']['wall_thickness_m']
    assert th['exterior'] == 0.4 and th['interior'] == 0.15                                    # 17,01 + 13,41 в плане выше посчитаны по ним
    rules = json.loads((te.HERE / 'try_scale_rules.json').read_text(encoding='utf-8'))
    assert sorted(k for k in rules if not k.startswith('_')) == ['approx_max', 'confirmed_max']   # своих толщин в правилах масштаба нет


# ── процесс-задание с подменой агента ─────────────────────────────────────────────────────────────────────────

def fake_chain(tmp, verdict='проверено', plan=PLAN, l5=L5, guard=None, fit=True, refuse=None, calls=None):
    def labels5(ctx):
        (ctx.run / 'vlm2' / ctx.sid).mkdir(parents=True, exist_ok=True)
        (ctx.run / 'vlm2' / ctx.sid / 'calls.jsonl').write_text(json.dumps({'usd': 0.0046}) + '\n')
        calls.append('labels5') if calls is not None else None
        return l5

    def agent(ctx):
        calls.append('agent') if calls is not None else None
        d = ctx.opus
        (d / 'overlay').mkdir(parents=True, exist_ok=True)
        if refuse:
            if refuse == 'stop':
                (ctx.run / 'STOP').write_text('неделя 61 % ≥ 60 % (сброс 03.12)')
            return 0
        (d / 'answer.txt').write_text('ответ агента')
        (d / 'plan-clean.json').write_text(json.dumps(plan), encoding='utf-8')
        (d / 'guard.json').write_text(json.dumps(guard or {'исход': 'готово'}, ensure_ascii=False), encoding='utf-8')
        (d / 'overlay.json').write_text(json.dumps({'overlay_status': 'легло'}), encoding='utf-8')
        if fit:
            (d / 'overlay' / 'fit.json').write_text(json.dumps({'shift_px': [10, 20], 'scale_px_per_unit_cm': 0.5}))
        (ctx.run / 'table.tsv').write_text('# шапка\nлист\tOpus проверено/звонок\n%s\t%s\n' % (ctx.sid, verdict), encoding='utf-8')
        return 0
    snap_dir = make_snapshot(tmp / 'snap')
    return {'snapshot': lambda spec: te.resolve_snapshot(str(snap_dir)), 'labels5': labels5, 'agent': agent}


def job_args(tmp, sheet, **kw):
    base = dict(input=str(sheet), mime='image/png', workdir=str(tmp / 'wd'), listing_file=None, vlm_root=None, job_id='AbCdEfGhIjKlMnOpQrStUv', cap_usd=0.1,
                an_cache=None, no_slot=True, cache_only=False, person_file=None, snap=None, runs_dir=str(tmp / 'runs'))
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.fixture
def sheet(tmp_path):
    from PIL import Image
    p = tmp_path / 'in.png'
    im = Image.new('RGB', (400, 300), 'white')
    for x in range(40, 360):
        for y in (60, 240):
            im.putpixel((x, y), (0, 0, 0))
    im.save(p)
    return p


def test_job_ready_result_has_scale_preview_and_summary_line(tmp_path, sheet, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    calls = []
    a = job_args(tmp_path, sheet)
    assert te.run_job(a, fake_chain(tmp_path, calls=calls)) == 0
    assert calls == ['labels5', 'agent']                                         # подписи читаются ОДИН раз и раньше агента
    wd = Path(a.workdir)
    res = json.loads((wd / 'result.json').read_text(encoding='utf-8'))
    assert res['scale']['status'] == 'area' and res['scale']['areaSrc'] == 'sheet' and res['scale']['areaM2'] == 41.0
    e = res['etazhi']
    assert e['reader'] == 'etazhi' and e['snapshot']['name'] == '20261128-0400' and len(e['snapshot']['sha256']) == 64
    assert e['verdict'] == 'ready' and e['verdictText'].startswith('Готово') and e['rules'] == []
    assert res['costUsd'] == pytest.approx(0.0046) and res['panels'][0]['sheet'] == {'x0': 10, 'y0': 20, 'pxPerCm': 0.5}
    assert 'etazhi_reader' in res['flags'] and 'etazhi_no_fit' not in res['flags']
    assert res['source']['preview']['crops'][0]['panel'] == 'p0' and (wd / 'source.webp').exists()   # вкладка «План квартиры»
    assert (wd / 'spent').read_text() == '0.004600' and (wd / 'stage').read_text() == 'export'
    assert not (wd / 'error.json').exists()


def test_job_fix_verdict_in_plain_words_and_no_fit(tmp_path, sheet, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    a = job_args(tmp_path, sheet)
    ch = fake_chain(tmp_path, verdict='звонок П3,П7', fit=False, guard={'исход': 'на правку: П3 П7'})
    assert te.run_job(a, ch) == 0
    res = json.loads((Path(a.workdir) / 'result.json').read_text(encoding='utf-8'))
    assert res['etazhi']['verdict'] == 'fix' and [r['code'] for r in res['etazhi']['rules']] == ['П3', 'П7']
    assert 'etazhi_no_fit' in res['flags'] and 'sheet' not in res['panels'][0] and 'preview' not in res['source']   # привязки к листу нет — вкладки нет


def test_job_scale_not_confirmed_when_no_area(tmp_path, sheet, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    a = job_args(tmp_path, sheet)
    none = {'rooms': [dict(r, area_m2=None, area_text=None) for r in L5['rooms']], 'totals': []}
    assert te.run_job(a, fake_chain(tmp_path, l5=none)) == 0
    res = json.loads((Path(a.workdir) / 'result.json').read_text(encoding='utf-8'))
    assert res['scale']['status'] == 'not_verified' and 'areaM2' not in res['scale'] and 'scale_no_area' in res['flags']


def test_job_agent_limit_waits_not_fails(tmp_path, sheet, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    a = job_args(tmp_path, sheet)
    assert te.run_job(a, fake_chain(tmp_path, refuse='stop')) == 3
    err = json.loads((Path(a.workdir) / 'error.json').read_text(encoding='utf-8'))
    assert err['code'] == 'waiting_capacity' and err['retryable'] is True and err['retryAfterSec'] == 1800 and 'неделя 61 %' in err['detail']
    assert not (Path(a.workdir) / 'result.json').exists()


def test_job_agent_without_answer_is_explicit_error(tmp_path, sheet, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    a = job_args(tmp_path, sheet)
    assert te.run_job(a, fake_chain(tmp_path, refuse='nothing')) == 3
    err = json.loads((Path(a.workdir) / 'error.json').read_text(encoding='utf-8'))
    assert err['code'] == 'pipeline_error' and err['retryable'] is False and 'etazhi' in err['detail']


def dlinnyj_sboj(konec='FileNotFoundError: no such claude'):
    return 'Traceback (most recent call last):\n' + '  File "uchetki.py", in uchetki_limit\n' * 200 + konec


def agent_failing(tmp_path, calls_error=None, log=None):
    """Агент без ответа: строка отказа в журнале вызовов и/или вывод раннера (контрольный вызов не прошёл — журнала вызовов нет)."""
    ch = fake_chain(tmp_path, refuse='nothing')

    def agent(ctx):
        if calls_error is not None:
            (ctx.run / 'vetka-a').mkdir(parents=True, exist_ok=True)
            (ctx.run / 'vetka-a' / 'calls.jsonl').write_text(json.dumps({'ok': False, 'error': calls_error}) + '\n', encoding='utf-8')
        if log is not None:
            (ctx.root / 'runner.log').write_text(log, encoding='utf-8')
        return 2
    return dict(ch, agent=agent)


def oshibka_zadaniya(a):
    return json.loads((Path(a.workdir) / 'error.json').read_text(encoding='utf-8'))


@pytest.mark.parametrize('put', ['calls', 'preflight'])
def test_job_error_json_keeps_exception_type_from_the_tail(tmp_path, sheet, monkeypatch, put):
    """T-20261204-02: сервер берёт первые 2000 знаков detail — тип исключения обязан в них поместиться. «limit» в середине traceback — не повод ждать."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    a = job_args(tmp_path, sheet)
    if put == 'calls':
        ch = agent_failing(tmp_path, calls_error='сбой программы rc=1: ' + dlinnyj_sboj())
    else:
        ch = agent_failing(tmp_path, log='СНИМОК КОДА: x\nотказ: агент не готов — контрольный вызов не удался (rc=1): ' + dlinnyj_sboj() + '\n')
    assert te.run_job(a, ch) == 3
    err = oshibka_zadaniya(a)
    assert err['code'] == 'pipeline_error' and 'Traceback' in err['detail'] and 'FileNotFoundError: no such claude' in err['detail'] and len(err['detail']) <= 2000


def test_job_answer_longer_than_cap_says_so(tmp_path, sheet, monkeypatch):
    """T-20261204-04: вызов «удался», в result только хвост, плана нет — в error.json причина про потолок, а не «агент не дал ответа»."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    a = job_args(tmp_path, sheet)
    ch = fake_chain(tmp_path, refuse='nothing')

    def agent(ctx):
        (ctx.run / 'vetka-a').mkdir(parents=True, exist_ok=True)
        (ctx.run / 'vetka-a' / 'calls.jsonl').write_text(json.dumps({'ok': True, 'dlinnee_potolka': True, 'potolok_vyhoda': 32000, 'tokens_out': 33620}) + '\n', encoding='utf-8')
        return 0
    assert te.run_job(a, dict(ch, agent=agent)) == 3
    err = oshibka_zadaniya(a)
    assert err['code'] == 'pipeline_error' and err['retryable'] is False and 'ответ длиннее потолка 32000 токенов (выход 33620)' in err['detail']
    assert 'агент не дал ответа' not in err['detail']


def test_job_old_pass_refusal_in_runner_log_is_not_reused(tmp_path, sheet, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    a = job_args(tmp_path, sheet)
    ch = agent_failing(tmp_path, log='СНИМОК КОДА: x\nотказ: агент не готов — СТАРАЯ\nСНИМОК КОДА: x\nготово\n')
    assert te.run_job(a, ch) == 3
    d = oshibka_zadaniya(a)['detail']
    assert 'агент не дал ответа' in d and 'СТАРАЯ' not in d


def test_job_no_rooms_is_not_plan(tmp_path, sheet, monkeypatch):
    """Пустой итог Opus (0 комнат) — тот же отказ «не план» (T-try-ne-plan, страховка), а не «ошибка сервера»: код из закрытого списка сайта."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    a = job_args(tmp_path, sheet)
    assert te.run_job(a, fake_chain(tmp_path, plan={'units': 'm', 'levels': [{'id': 'L1', 'rooms': []}]}, verdict='отказ', guard={'исход': 'отказ — в ответе комнат 0'})) == 3
    err = json.loads((Path(a.workdir) / 'error.json').read_text(encoding='utf-8'))
    assert err['code'] == 'not_plan' and err['retryable'] is False


KOD_NE = {'ne_plan': True, 'photo': False, 'why': 'похоже, не план: каркаса стен нет'}
L6_NO = {'plan': 'no', 'kind': 'screenshot', 'what': 'снимок экрана', 'rooms': [], 'dims': [], 'totals': []}


def refusal_chain(tmp, calls, l6=L6_NO, kod=KOD_NE):
    ch = fake_chain(tmp, calls=calls)
    ch['labels6'] = lambda c: l6
    ch['komnaty'] = lambda c, l5, l6_, **kw: te.komnaty_step(c, l5, l6_, None, kod=lambda cc: kod, **kw)
    return ch


@pytest.mark.parametrize('kind, est', [('render_3d', True), ('floor_plan', False), ('photo_of_floor_plan', False), (None, False)])
def test_job_flag_sheet_3d_po_vidu_ot_chitatelya(tmp_path, sheet, monkeypatch, kind, est):
    """try-mesto-plana-01 Ш0б: читатель сказал «3D-картинка» → флаг итога (тур покажет полосу «загрузите 2D-план»); другой вид или вид не прочитан — как без признака."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    l6 = {'plan': 'yes', 'rooms': [], 'dims': [], 'totals': [], **({'kind': kind} if kind else {})}
    a = job_args(tmp_path, sheet)
    assert te.run_job(a, refusal_chain(tmp_path, [], l6=l6, kod={'ne_plan': False, 'photo': False, 'why': ''})) == 0
    wd = Path(a.workdir)
    assert json.loads((wd / 'komnaty.json').read_text(encoding='utf-8'))['chitatel_plan']['kind'] == kind     # признак действительно прошёл через чтение
    flags = json.loads((wd / 'result.json').read_text(encoding='utf-8'))['flags']
    assert ('sheet_3d' in flags) is est and 'etazhi_reader' in flags


@pytest.mark.parametrize('tekst', [None, '{не json', '[]', '{}', '{"chitatel_plan": null}', '{"chitatel_plan": "render_3d"}', '{"chitatel_plan": {"kind": null}}'])
def test_list_3d_ne_prochitalos_znachit_net(tmp_path, tekst):
    if tekst is not None:
        (tmp_path / 'komnaty.json').write_text(tekst, encoding='utf-8')
    assert te.list_3d(tmp_path) is False
    (tmp_path / 'komnaty.json').write_text('{"chitatel_plan": {"kind": "render_3d"}}', encoding='utf-8')       # + контроль: тот же читатель на годном файле — да
    assert te.list_3d(tmp_path) is True


def test_job_ne_plan_phase_komnaty_ekran_otkaza_bez_agenta(tmp_path, sheet, monkeypatch):
    """T-try-ne-plan: два голоса «не план» → фаза komnaty отдаёт экран отказа (задание ждёт человека), агент и машина рендера не нужны."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    calls = []
    a = job_args(tmp_path, sheet, phase='komnaty')
    assert te.run_job(a, refusal_chain(tmp_path, calls)) == 0
    assert calls == ['labels5']                                                     # агент не звался
    doc = json.loads((Path(a.workdir) / te.EKRAN_FILE).read_text(encoding='utf-8'))
    assert doc['refusal'] == {'put': 'kod+chitatel'} and doc['rows'] == [] and not (Path(a.workdir) / 'error.json').exists()
    # −контроль: читатель сказал «план» — обычная таблица, без отказа
    calls2 = []
    ok = job_args(tmp_path / 'ok', sheet, phase='komnaty')
    ch = refusal_chain(tmp_path / 'ok', calls2, l6={'plan': 'yes', 'kind': 'floor_plan', 'rooms': L5['rooms'], 'dims': [], 'totals': []}, kod=dict(KOD_NE, ne_plan=False))
    assert te.run_job(ok, ch) == 0
    assert 'refusal' not in json.loads((Path(ok.workdir) / te.EKRAN_FILE).read_text(encoding='utf-8'))


def test_job_ne_plan_phase_all_otkaz_not_plan(tmp_path, sheet, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    calls = []
    a = job_args(tmp_path, sheet)
    assert te.run_job(a, refusal_chain(tmp_path, calls)) == 3
    err = json.loads((Path(a.workdir) / 'error.json').read_text(encoding='utf-8'))
    assert err['code'] == 'not_plan' and err['retryable'] is False and 'kod+chitatel' in err['detail']
    assert calls == ['labels5'] and not (Path(a.workdir) / 'result.json').exists()


def test_job_ne_plan_phase_build_vsyo_ravno_poprobovat_idyot_dalshe_i_zhurnal(tmp_path, sheet, monkeypatch):
    """«Всё равно попробовать» = «Далее» без правок → фаза build: отказ не повторяется, чтение идёт обычным путём, в журнале «не план, попробовал»."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    calls = []
    a = job_args(tmp_path, sheet, phase='build')
    assert te.run_job(a, refusal_chain(tmp_path, calls)) == 0
    assert calls == ['labels5', 'agent']
    j = json.loads((Path(a.workdir) / te.NE_PLAN_ZHURNAL).read_text(encoding='utf-8'))
    assert j['poprobyval'] is True and j['itog'] == 'не план, попробовал' and j['ne_plan']['otkaz'] is True


def test_job_ne_plan_odin_golos_ne_otkaz(tmp_path, sheet, monkeypatch):
    """Код «не план», читатель «план» с комнатами: расхождение — строка в журнал, экран — обычная таблица."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    calls = []
    l6 = {'plan': 'yes', 'kind': 'floor_plan', 'what': 'план квартиры', 'rooms': L5['rooms'], 'dims': [], 'totals': []}
    a = job_args(tmp_path, sheet, phase='komnaty')
    assert te.run_job(a, refusal_chain(tmp_path, calls, l6=l6)) == 0
    doc = json.loads((Path(a.workdir) / te.EKRAN_FILE).read_text(encoding='utf-8'))
    assert 'refusal' not in doc and len(doc['rows']) == 4
    j = json.loads((Path(a.workdir) / te.NE_PLAN_ZHURNAL).read_text(encoding='utf-8'))
    assert j['ne_plan']['otkaz'] is False and any('расхождение' in x for x in j['ne_plan']['zhurnal'])


def test_job_full_guard_path_runs_after_agent_before_collect(tmp_path, sheet, monkeypatch):
    """T-try-steny: сторож считается полным путём снимка ПОСЛЕ агента и ДО сбора результата; ярлык берётся оттуда (подмена подкладывает «звонок Ст»)."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    calls = []
    ch = fake_chain(tmp_path, calls=calls)

    def polnyj(ctx):
        calls.append('polnyj')
        (ctx.run / 'table.tsv').write_text('# шапка\nлист\tOpus проверено/звонок\n%s\tзвонок П7с,Ст\n' % ctx.sid, encoding='utf-8')
        return None
    ch['polnyj'] = polnyj
    a = job_args(tmp_path, sheet)
    assert te.run_job(a, ch) == 0
    assert calls == ['labels5', 'agent', 'polnyj']
    res = json.loads((Path(a.workdir) / 'result.json').read_text(encoding='utf-8'))
    assert res['etazhi']['verdict'] == 'fix' and [r['code'] for r in res['etazhi']['rules']] == ['П7с', 'Ст']


def test_job_full_guard_path_failure_is_explicit_error_not_short_path(tmp_path, sheet, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    ch = fake_chain(tmp_path)
    ch['polnyj'] = lambda ctx: 'etazhi: полный путь сторожа не посчитан (rc=1; см. runner.log)'
    a = job_args(tmp_path, sheet)
    assert te.run_job(a, ch) == 3
    err = json.loads((Path(a.workdir) / 'error.json').read_text(encoding='utf-8'))
    assert err['code'] == 'pipeline_error' and err['retryable'] is False and 'полный путь сторожа' in err['detail']
    assert not (Path(a.workdir) / 'result.json').exists()


def test_job_full_guard_path_not_called_when_agent_is_replaced(tmp_path, sheet, monkeypatch):
    """Подмена агента (тест, CI) — настоящий полный путь не зовётся: он читает код снимка, которого в CI нет (прежние тесты задания идут как шли)."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    import try_polnyj
    monkeypatch.setattr(try_polnyj, 'step', lambda ctx: pytest.fail('полный путь не должен зваться при подменённом агенте'))
    assert te.run_job(job_args(tmp_path, sheet), fake_chain(tmp_path)) == 0


def test_job_changed_snapshot_refuses_before_any_read(tmp_path, sheet):
    calls = []
    ch = fake_chain(tmp_path, calls=calls)
    snap_dir = tmp_path / 'snap' / 'voronka' / 'versii' / '20261128-0400'
    (snap_dir / 'plan_to_result.py').write_text('# другой код\n', encoding='utf-8')
    a = job_args(tmp_path, sheet)
    assert te.run_job(a, ch) == 3
    err = json.loads((Path(a.workdir) / 'error.json').read_text(encoding='utf-8'))
    assert err['code'] == 'pipeline_error' and 'не сошёлся с SHA256SUMS' in err['detail'] and 'plan_to_result.py' in err['detail']
    assert calls == []                                                           # ни подписи, ни агент не вызывались


def test_job_cache_only_is_closed_not_silently_legacy(tmp_path, sheet):
    a = job_args(tmp_path, sheet, cache_only=True)
    assert te.run_job(a, fake_chain(tmp_path)) == 3
    assert 'не поддержан' in json.loads((Path(a.workdir) / 'error.json').read_text(encoding='utf-8'))['detail']


def test_job_person_text_not_in_agent_addendum(tmp_path, sheet, monkeypatch):
    """Урок 1103: слова человека из загрузки агенту до рисования не идут — добавка агента только из объявления по ссылке (С2), сейчас NO_LISTING.
    Цифры человека доходят до агента только таблицей (Э2). Высота потолков из слов — как у прежнего пути (не агенту, а в итог)."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_razbor', lambda ctx, src: None)   # платный разбор текста моделью не зовём: в CI ключа нет (красный CI 29.11)
    lf = tmp_path / 'listing.txt'
    lf.write_text('3-комн. квартира 41 м², высота потолков 3,1 м', encoding='utf-8')
    seen = {}
    ch = fake_chain(tmp_path)
    inner = ch['labels5']

    def labels5(ctx):
        seen['dlya'] = json.loads((ctx.plans / ctx.sid / 'listing.json').read_text(encoding='utf-8'))['obyavlenie']['dlya_llm']
        return inner(ctx)
    ch['labels5'] = labels5
    a = job_args(tmp_path, sheet, listing_file=str(lf))
    assert te.run_job(a, ch) == 0
    assert seen['dlya'] == te.NO_LISTING and '41 м²' not in seen['dlya']
    assert te.dlya_llm('') == te.NO_LISTING and len(te.dlya_llm('x ' * 2000)) <= te.LISTING_MAX
    res = json.loads((Path(a.workdir) / 'result.json').read_text(encoding='utf-8'))
    assert res['ceilingCm'] == 310.0                                             # высота потолков из объявления — как у прежнего пути


def test_runner_command_is_snapshot_code_only(tmp_path, sheet, monkeypatch):
    """Команда раннера: код только из снимка, агент по подписке, подписи — тем же файлом (второго вызова нет), потолок денег, 1 ядро."""
    snap = te.resolve_snapshot(str(make_snapshot(tmp_path / 's')))
    ctx = te.Ctx(tmp_path / 'wd', snap, 'AbCdEfGhIjKlMnOpQrStUv', sheet, '', lambda s: None, 5.0, sys.executable, slot=False, runs_base=tmp_path / 'runs')
    te.prepare_plans(ctx)
    got = {}

    class R:                                                    # подмена Popen раннера агента: вышел сразу с кодом 0
        returncode, pid = 0, 4242

        def wait(self, timeout=None):
            return 0

    def fake_run(cmd, **kw):
        got['cmd'], got['env'] = cmd, kw['env']
        assert kw['start_new_session'] is True                  # своя группа: обрыв по сроку гасит только этого агента
        return R()
    monkeypatch.setattr(te.subprocess, 'Popen', fake_run)
    assert te.agent_step(ctx) == 0
    cmd = got['cmd']
    assert cmd[1] == '-I' and cmd[2] == str(Path(snap['dir']) / 'run_sb100.agent.py')
    assert cmd[cmd.index('--reader') + 1] == 'agent' and cmd[cmd.index('--agent-dir') + 1] == str(Path(snap['dir']) / 'tools' / 'floorplan')
    assert cmd[cmd.index('--snap') + 1] == snap['dir'] and '--labels5' in cmd and cmd[cmd.index('--par') + 1] == '1'
    assert float(cmd[cmd.index('--cap') + 1]) <= 1 and float(cmd[cmd.index('--labels5-cap') + 1]) == te.LABELS5_CAP_USD
    assert got['env']['OMP_NUM_THREADS'] == got['env']['OPENBLAS_NUM_THREADS'] == got['env']['MKL_NUM_THREADS'] == '1' and got['env']['VORONKA_DIR'] == snap['dir']
    assert te.runs_last_day(tmp_path / 'runs') == 1                              # прогон агента записан в суточный счёт
    assert json.loads((ctx.plans / ctx.sid / 'listing.json').read_text(encoding='utf-8'))['obyavlenie']['dlya_llm'] == te.NO_LISTING


# ── воркер ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_cfg_reader_switch():
    c = wk.Cfg.from_env({})
    assert c.reader == 'legacy' and c.furnish is True and c.etazhi_snap is None
    e = wk.Cfg.from_env({'TRIAL_READER': 'etazhi', 'TRIAL_ETAZHI_SNAP': '/x/y', 'TRIAL_ETAZHI_TIMEOUT_S': '99'})
    assert e.reader == 'etazhi' and e.furnish is False and e.etazhi_snap == '/x/y' and e.etazhi_timeout_s == 99.0   # мебели нет, пересборок нет
    assert wk.Cfg.from_env({'TRIAL_READER': ' Legacy '}).reader == 'legacy' and wk.Cfg.from_env({'TRIAL_READER': ''}).reader == 'legacy'
    with pytest.raises(ValueError):
        wk.Cfg.from_env({'TRIAL_READER': 'etazi'})                               # опечатка не даёт молча прежний путь


def test_worker_program_and_busy_pause(tmp_path, monkeypatch):
    leg = wk.Worker(wk.Cfg(base=tmp_path), api=object())
    assert leg.job_prefix() == leg.cfg.pipeline and leg.cfg.reader == 'legacy'
    w = wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi', furnish=False), api=object(), waiting=lambda: 0)
    assert w.job_prefix()[1].endswith('try_etazhi.py')
    monkeypatch.setattr(w, 'health_ok', lambda: True)
    monkeypatch.setattr(wk, 'mem_available_gb', lambda p: 20.0)
    import try_etazhi
    monkeypatch.setattr(try_etazhi, 'queue_busy', lambda base, now=None: 'потолок прогонов за сутки: 10 из 10')
    assert w.breaker().startswith('etazhi_queue_busy: потолок')                 # claim пойдёт с paused: задание остаётся в очереди
    monkeypatch.setattr(try_etazhi, 'queue_busy', lambda base, now=None: None)
    w.etazhi_seen = (0.0, None)
    assert w.breaker() is None
    lw = wk.Worker(wk.Cfg(base=tmp_path), api=object(), waiting=lambda: 0)       # прежний путь: потолок и счётчик недели не спрашиваются
    monkeypatch.setattr(lw, 'health_ok', lambda: True)
    monkeypatch.setattr(try_etazhi, 'queue_busy', lambda *a, **k: (_ for _ in ()).throw(AssertionError('legacy не должен звать')))
    assert lw.breaker() is None


def test_worker_busy_is_cached_for_a_minute(tmp_path, monkeypatch):
    import try_etazhi
    n = []
    monkeypatch.setattr(try_etazhi, 'queue_busy', lambda base, now=None: n.append(1) or None)
    w = wk.Worker(wk.Cfg(base=tmp_path, reader='etazhi', furnish=False), api=object())
    t = time.time()
    for k in range(5):
        w.etazhi_busy(now=t + k)
    assert len(n) == 1
    w.etazhi_busy(now=t + 61)
    assert len(n) == 2                                                           # счётчик лимита — не чаще раза в минуту


# ── улучшатель плохого листа: запуск, выбор читателя, запись в результат (T-try-S3, часть 2) ───────────────────────

import try_uluchshatel as ul  # noqa: E402


def mk_ctx(tmp_path, sheet, sajt=''):
    snap = te.resolve_snapshot(str(make_snapshot(tmp_path / 's')))
    ctx = te.Ctx(tmp_path / 'wd', snap, 'AbCdEfGhIjKlMnOpQrStUv', sheet, '', lambda s: None, 5.0, sys.executable, slot=False, runs_base=tmp_path / 'runs', sajt_text=sajt)
    te.prepare_plans(ctx)
    return ctx


def put_ul(ctx, rec=None, shema=True, t0=1000.0):
    """Папка улучшателя задания: метка запуска и итог шага (как их кладут `spawn_uluchsh` и `try_uluchshatel.job`)."""
    d = ul.papka(ctx.wd)
    d.mkdir(parents=True, exist_ok=True)
    if t0 is not None:
        (d / te.ULUCHSH_START).write_text(json.dumps({'t0': t0}))
    if rec is not None:
        (d / 'uluchsh.json').write_text(json.dumps(rec, ensure_ascii=False))
    if shema:
        (d / 'shema.png').write_bytes(b'\x89PNG')
    return d


OK_REC = {'state': 'ok', 'why': None, 'text': 'готово', 'zadanie_versiya': 'A9c', 'zadanie_md5': '432cce77448083a5d1a0201dc73f2cde', 'W': 400, 'H': 300,
          'ploshchad': {'m2': 41.5, 'istochnik': 'объявление'}, 'reshenie': {'nuzhno': True}}


def test_uluchsh_spawn_off_without_switch(tmp_path, sheet, monkeypatch):
    monkeypatch.delenv('TRIAL_ULUCHSH', raising=False)
    ctx = mk_ctx(tmp_path, sheet)
    monkeypatch.setattr(te.subprocess, 'Popen', lambda *a, **k: pytest.fail('процесс не должен запускаться'))
    assert te.spawn_uluchsh(ctx, None) is False
    assert not (ul.papka(ctx.wd) / te.ULUCHSH_START).exists()


def test_uluchsh_spawn_command_marker_and_no_second_process(tmp_path, sheet, monkeypatch):
    monkeypatch.setenv('TRIAL_ULUCHSH', 'on')
    ctx = mk_ctx(tmp_path, sheet, sajt='Общая площадь: 41,5 м²')
    got = []

    class P:
        pid = 4242

    def fake_popen(cmd, **kw):
        got.append((cmd, kw))
        return P()
    monkeypatch.setattr(te.subprocess, 'Popen', fake_popen)
    assert te.spawn_uluchsh(ctx, None) is True
    cmd, kw = got[0]
    assert cmd[1].endswith('try_uluchshatel.py') and cmd[2] == 'job' and kw['start_new_session'] is True    # своя сессия: воркер процесс не ждёт и не гасит
    assert cmd[cmd.index('--workdir') + 1] == str(ctx.wd) and f'--job-id={ctx.job_id}' in cmd
    assert cmd[cmd.index('--sheet') + 1] == str(ctx.sheet) and cmd[cmd.index('--snap-dir') + 1] == ctx.snap['dir']
    assert cmd[cmd.index('--runs-dir') + 1] == str(tmp_path / 'runs')
    assert Path(cmd[cmd.index('--obyavlenie-file') + 1]).read_text(encoding='utf-8') == 'Общая площадь: 41,5 м²'
    st = json.loads((ul.papka(ctx.wd) / te.ULUCHSH_START).read_text())
    assert st['pid'] == 4242 and st['versiya'] == ul.VERSIYA and abs(st['t0'] - time.time()) < 60
    assert te.spawn_uluchsh(ctx, None) is True and len(got) == 1               # фаза «строим» в той же папке: второго процесса нет


def test_uluchsh_spawn_oserror_leaves_no_marker(tmp_path, sheet, monkeypatch):
    monkeypatch.setenv('TRIAL_ULUCHSH', 'on')
    ctx = mk_ctx(tmp_path, sheet)

    def boom(*a, **k):
        raise OSError('нет процессов')
    monkeypatch.setattr(te.subprocess, 'Popen', boom)
    assert te.spawn_uluchsh(ctx, None) is False
    assert not (ul.papka(ctx.wd) / te.ULUCHSH_START).exists()                  # метки нет → чтение не ждёт зря


def test_uluchsh_vybor_ready_switches_to_reader_p(tmp_path, sheet, monkeypatch):
    ctx = mk_ctx(tmp_path, sheet)
    p_snap = make_snapshot(tmp_path / 'p')
    d = put_ul(ctx, OK_REC)
    monkeypatch.setenv('TRIAL_ULUCHSH_SNAP', str(p_snap))
    r = te.uluchsh_vybor(ctx, now=lambda: 1001.0, sleep=lambda s: pytest.fail('готово — ждать нечего'))
    assert r['chitali'] == 'ishodnik+uluchshennoe' and r['snapshotP'] == p_snap.name and r['why'] is None
    assert r['versiya'] == 'A9c' and r['md5'] == '432cce77' and (r['W'], r['H']) == (400, 300)
    assert r['ploshchad'].startswith('Общая площадь квартиры: 41,5') and r['stroka'] == (ul.STROKA).read_text(encoding='utf-8').strip()
    assert ctx.snap['dir'] == str(p_snap.resolve()) and ctx.agent_env == {'TRY_ULUCHSH_SHEMA': str(d / 'shema.png')}   # читает снимок П и видит схему


def test_uluchsh_vybor_waits_then_takes_ready(tmp_path, sheet, monkeypatch):
    ctx = mk_ctx(tmp_path, sheet)
    d = put_ul(ctx, {'state': 'wait', 'zadanie_versiya': 'A9c'}, shema=False)
    monkeypatch.setenv('TRIAL_ULUCHSH_SNAP', str(make_snapshot(tmp_path / 'p')))
    clock = {'t': 1010.0}

    def sleep(s):
        clock['t'] += 50
        if clock['t'] > 1100:                                                  # улучшатель закончил, пока чтение ждало
            (d / 'uluchsh.json').write_text(json.dumps(OK_REC))
            (d / 'shema.png').write_bytes(b'\x89PNG')
    r = te.uluchsh_vybor(ctx, now=lambda: clock['t'], sleep=sleep)
    assert r['chitali'] == 'ishodnik+uluchshennoe' and clock['t'] < 1000.0 + ul.WAIT_MAX_S


def test_uluchsh_vybor_timeout_reads_original_only(tmp_path, sheet, monkeypatch):
    ctx = mk_ctx(tmp_path, sheet)
    put_ul(ctx, {'state': 'wait', 'zadanie_versiya': 'A9c'}, shema=False)
    monkeypatch.setenv('TRIAL_ULUCHSH_SNAP', str(make_snapshot(tmp_path / 'p')))
    clock = {'t': 1000.0}

    def sleep(s):
        clock['t'] += 60
    snap0 = dict(ctx.snap)
    r = te.uluchsh_vybor(ctx, now=lambda: clock['t'], sleep=sleep)
    assert r['chitali'] == 'ishodnik' and r['why'] == 'vremya' and ctx.snap == snap0 and ctx.agent_env == {}   # не успело — прежний читатель
    assert clock['t'] - 1000.0 >= ul.WAIT_MAX_S


@pytest.mark.parametrize('rec,shema,want', [
    ({'state': 'fail', 'why': 'chertezh', 'text': 'нет ни одного помещения', 'zadanie_versiya': 'A9c'}, True, 'chertezh'),
    ({'state': 'fail', 'why': 'limit', 'text': 'лимит подписки', 'zadanie_versiya': 'A9c'}, False, 'limit'),
    ({'state': 'off', 'zadanie_versiya': 'A9c'}, False, None),
    ({'state': None, 'zadanie_versiya': 'A9c', 'reshenie': {'nuzhno': False, 'verdict': 'хороший'}}, False, 'ne_plohoj'),
])
def test_uluchsh_vybor_failures_read_original_with_reason(tmp_path, sheet, monkeypatch, rec, shema, want):
    ctx = mk_ctx(tmp_path, sheet)
    put_ul(ctx, rec, shema=shema)
    monkeypatch.setenv('TRIAL_ULUCHSH_SNAP', str(make_snapshot(tmp_path / 'p')))
    snap0 = dict(ctx.snap)
    r = te.uluchsh_vybor(ctx, now=lambda: 1001.0, sleep=lambda s: None)
    assert r['chitali'] == 'ishodnik' and r['why'] == want and ctx.snap == snap0 and ctx.agent_env == {}
    assert r['snapshotP'] is None and r['stroka'] is None


def test_uluchsh_vybor_no_marker_and_no_snapshot_p(tmp_path, sheet, monkeypatch):
    ctx = mk_ctx(tmp_path, sheet)
    monkeypatch.delenv('TRIAL_ULUCHSH', raising=False)
    assert te.uluchsh_vybor(ctx, sleep=lambda s: pytest.fail('метки нет — не ждём'))['why'] == 'vyklyuchen'
    monkeypatch.setenv('TRIAL_ULUCHSH', 'on')
    assert te.uluchsh_vybor(ctx, sleep=lambda s: pytest.fail('метки нет — не ждём'))['why'] == 'net_zapuska'
    put_ul(ctx, OK_REC)
    monkeypatch.delenv('TRIAL_ULUCHSH_SNAP', raising=False)
    snap0 = dict(ctx.snap)
    r = te.uluchsh_vybor(ctx, now=lambda: 1001.0)
    assert r['chitali'] == 'ishodnik' and r['why'] == 'net_snimka' and ctx.snap == snap0   # схема есть, снимка П нет — не читаем «под именем П» без него
    monkeypatch.setenv('TRIAL_ULUCHSH_SNAP', str(tmp_path / 'нет-такого'))
    r = te.uluchsh_vybor(ctx, now=lambda: 1001.0)
    assert r['chitali'] == 'ishodnik' and r['why'] == 'net_snimka' and 'не найден' in r['text']


def test_agent_step_passes_scheme_to_reader_p(tmp_path, sheet, monkeypatch):
    ctx = mk_ctx(tmp_path, sheet)
    ctx.agent_env = {'TRY_ULUCHSH_SHEMA': '/x/shema.png'}
    got = {}

    class R:                                                    # подмена Popen раннера агента: вышел сразу с кодом 0
        returncode, pid = 0, 4242

        def wait(self, timeout=None):
            return 0

    def fake_run(cmd, **kw):
        got['env'] = kw['env']
        return R()
    monkeypatch.setattr(te.subprocess, 'Popen', fake_run)
    te.agent_step(ctx)
    assert got['env']['TRY_ULUCHSH_SHEMA'] == '/x/shema.png' and got['env']['VORONKA_DIR'] == ctx.snap['dir']
    ctx2 = mk_ctx(tmp_path / 'b', sheet)
    te.agent_step(ctx2)
    assert 'TRY_ULUCHSH_SHEMA' not in got['env'] or got['env']['TRY_ULUCHSH_SHEMA'] != '/x/shema.png'   # без улучшения схемы агенту не даём


def test_agent_env_carries_five_pause_same_as_gate(tmp_path, sheet, monkeypatch):
    """Порог паузы окна у /try — из правил учёток; рычаг TRIAL_ETAZHI_FIVE_PAUSE действует и на воротах, и в окружении прогона агента (30.11 они расходились)."""
    got = {}

    class R:                                                    # подмена Popen раннера агента: вышел сразу с кодом 0
        returncode, pid = 0, 4242

        def wait(self, timeout=None):
            return 0

    def fake_run(cmd, **kw):
        got['env'] = kw['env']
        return R()
    monkeypatch.setattr(te.subprocess, 'Popen', fake_run)
    monkeypatch.delenv('OPUS_AGENT_FIVE_PAUSE', raising=False)
    monkeypatch.setenv('TRIAL_ETAZHI_FIVE_PAUSE', '85')
    te.agent_step(mk_ctx(tmp_path, sheet))
    assert got['env']['OPUS_AGENT_FIVE_PAUSE'] == '85' and te.five_pause() == 85           # то же число, что на воротах
    now = 10_000.0
    nums = lambda: (80, now + 3600, 10, now + 3600)                                         # 80 % — ворота пускают при 85
    assert te.queue_busy(tmp_path, env={'TRIAL_ETAZHI_FIVE_PAUSE': '85'}, now=now, numbers=nums) is None
    # без рычага — агенту ничего не добавляем: он берёт то же число из правил, что и ворота
    monkeypatch.delenv('TRIAL_ETAZHI_FIVE_PAUSE', raising=False)
    te.agent_step(mk_ctx(tmp_path / 'b', sheet))
    assert 'OPUS_AGENT_FIVE_PAUSE' not in got['env'] and te.five_pause({}) == 90 and te.agent_five_env({}) == {}
    # мусор в рычаге — число из правил; вне 1…100 агенту не передаётся
    assert te.five_pause({'TRIAL_ETAZHI_FIVE_PAUSE': 'x'}) == 90 and te.agent_five_env({'TRIAL_ETAZHI_FIVE_PAUSE': '0'}) == {}
    assert te.agent_five_env({'TRIAL_ETAZHI_FIVE_PAUSE': '95'}) == {'OPUS_AGENT_FIVE_PAUSE': 95}


# ── срок чтения агентом: одна попытка, обрыв без второй (T-20261130-chtenie-10min, владелец TG 2561) ──────────────────────

SLOW_RUNNER = r'''
import os, subprocess, sys, time
c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])   # «claude» агента — внук в той же группе
open(os.environ['TEST_AGENT_PIDS'], 'w').write('%d %d' % (os.getpid(), c.pid))
time.sleep(120)                                                                 # первая попытка висит; вторая так и не начнётся
'''

FAST_RUNNER = r'''
import sys, time
from pathlib import Path
out, sid = Path(sys.argv[sys.argv.index('--out') + 1]), sys.argv[sys.argv.index('--sheets') + 1]
d = out / sid / 'opus'
d.mkdir(parents=True, exist_ok=True)
(d / 'answer.txt').write_text('ответ агента', encoding='utf-8')
time.sleep(2.5)                                                                 # проверка после ответа дольше срока чтения — не обрываем
'''


def _alive(pid: int) -> bool:
    try:
        st = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[0]
    except OSError:
        return False
    return st != 'Z'


def _runner(ctx, text):
    (Path(ctx.snap['dir']) / te.RUNNER).write_text(text, encoding='utf-8')     # снимок уже сверен при входе; тест подменяет раннер на диске


def test_agent_srok_env_default_and_garbage():
    assert te.agent_srok_s({}) == 600.0 == te.AGENT_SROK_DEFAULT
    assert te.agent_srok_s({'TRIAL_AGENT_SROK_S': '2'}) == 2.0
    assert te.agent_srok_s({'TRIAL_AGENT_SROK_S': 'x'}) == 600.0 and te.agent_srok_s({'TRIAL_AGENT_SROK_S': '0'}) == 600.0


def test_agent_over_srok_stopped_with_group_not_retryable(tmp_path, sheet, monkeypatch):
    """Ответ не лёг за срок → раннер и его внук («claude») мертвы, отказ read_timeout без повтора, строка журнала с pid, шаг агента в трассе с временем."""
    ctx = mk_ctx(tmp_path, sheet)
    ctx.timeout_s = 60.0
    _runner(ctx, SLOW_RUNNER)
    pids = tmp_path / 'pids'
    monkeypatch.setenv('TEST_AGENT_PIDS', str(pids))
    monkeypatch.setenv('TRIAL_AGENT_SROK_S', '2')
    t0 = time.time()
    with pytest.raises(te.EtazhiError) as e:
        te.agent_step(ctx)
    assert time.time() - t0 < 20                                                 # не 120 с сна раннера и не 60 с общего срока
    runner_pid, claude_pid = map(int, pids.read_text().split())
    assert e.value.code == 'read_timeout' and e.value.retryable is False
    assert f'агент: срок 2 с вышел, остановлен (pid {runner_pid})' in e.value.detail
    end = time.time() + 10
    while (_alive(runner_pid) or _alive(claude_pid)) and time.time() < end:
        time.sleep(0.1)
    assert not _alive(runner_pid) and not _alive(claude_pid)                     # вся своя группа остановлена
    assert ctx.t['agent_srok'] == 2.0 and 2.0 <= ctx.t['agent'] < 20
    rows = [json.loads(x) for x in (ctx.run / 'vetka-a' / 'calls.jsonl').read_text(encoding='utf-8').splitlines() if x.strip()]
    assert rows[-1]['called'] is True and rows[-1]['ok'] is False and rows[-1]['srok_s'] == 2.0 and 'срок 2 с вышел' in rows[-1]['error']
    import try_trace
    st = [s for s in try_trace.collect(ctx.wd, ctx.job_id) if s['stepName'] == 'try_agent']
    assert len(st) == 1 and st[0]['status'] == 'error' and 2000 <= st[0]['latencyMs'] < 20000 and 'срок 2 с' in st[0]['errorMessage']
    assert try_trace.otkazy(ctx.wd, ctx.job_id) == []                             # это вызов с ошибкой, не «отказ без вызова»


def test_agent_answer_in_srok_runs_as_before(tmp_path, sheet, monkeypatch):
    """Ответ лёг в срок → проверка после него идёт до конца, даже дольше срока чтения; код раннера как есть, строк срока нет."""
    ctx = mk_ctx(tmp_path, sheet)
    ctx.timeout_s = 60.0
    _runner(ctx, FAST_RUNNER)
    monkeypatch.setenv('TRIAL_AGENT_SROK_S', '1')
    assert te.agent_step(ctx) == 0
    assert (ctx.opus / 'answer.txt').exists() and 'agent_srok' not in ctx.t and ctx.t['agent'] >= 2.0
    assert not (ctx.run / 'vetka-a' / 'calls.jsonl').exists()


def test_agent_total_timeout_after_answer_still_stops_group(tmp_path, sheet, monkeypatch):
    """Общий срок задания (как прежде `subprocess.run(timeout=…)`) — TimeoutExpired, процесс тоже остановлен."""
    ctx = mk_ctx(tmp_path, sheet)
    ctx.timeout_s = 1.0
    _runner(ctx, FAST_RUNNER)
    monkeypatch.setenv('TRIAL_AGENT_SROK_S', '30')
    with pytest.raises(te.subprocess.TimeoutExpired):
        te.agent_step(ctx)


def test_job_read_timeout_is_final_error_not_retry(tmp_path, sheet, monkeypatch):
    """Задание: отказ по сроку → error.json read_timeout, retryable=false (воркер не берёт второй раз), результата нет."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    ch = fake_chain(tmp_path)

    def agent(ctx):
        raise te.EtazhiError('read_timeout', False, 'etazhi: агент: срок 600 с вышел, остановлен (pid 1)')
    ch['agent'] = agent
    a = job_args(tmp_path, sheet)
    assert te.run_job(a, ch) == 3
    err = json.loads((Path(a.workdir) / 'error.json').read_text(encoding='utf-8'))
    assert err['code'] == 'read_timeout' and err['retryable'] is False and 'срок 600 с' in err['detail']
    assert not (Path(a.workdir) / 'result.json').exists()


def test_worker_fail_read_timeout_falls_back_when_site_rejects():
    """Сайт ещё без нового кода (400) → воркер шлёт прежний `timeout`, задание не висит до конца аренды; принял — второго запроса нет."""
    for first, want in ((400, ['read_timeout', 'timeout']), (200, ['read_timeout'])):
        sent = []

        def post(path, body, sent=sent, first=first):
            sent.append(body['code'])
            return first if len(sent) == 1 else 200
        me = SimpleNamespace(flush_trace=lambda *a, **k: None, _post=post, spent=lambda wd: 0.0, done=[], streak=0,
                             cfg=SimpleNamespace(fail_streak=99, fail_pause_s=1.0), pause_until=0.0)
        wk.Worker.fail(me, {'id': 'j1', 'attempt': 1, 'leaseToken': 't'}, Path('.'), 'read_timeout', False, 'срок')
        assert sent == want and me.done[-1][1].startswith(f'fail:{want[-1]}:')


def test_job_result_has_uluchshenie_block_only_when_step_ran(tmp_path, sheet, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    a = job_args(tmp_path, sheet)
    chain = fake_chain(tmp_path)
    chain['uluchsh_vybor'] = lambda ctx: {'chitali': 'ishodnik', 'why': 'chertezh', 'text': 'нет ни одного помещения', 'versiya': 'A9c', 'md5': '432cce77',
                                          'W': None, 'snapshotP': None}
    assert te.run_job(a, chain) == 0
    e = json.loads((Path(a.workdir) / 'result.json').read_text(encoding='utf-8'))['etazhi']
    assert e['uluchshenie'] == {'chitali': 'ishodnik', 'why': 'chertezh', 'text': 'нет ни одного помещения', 'versiya': 'A9c', 'md5': '432cce77'}   # пустые поля не пишем
    a2 = job_args(tmp_path / 'b', sheet)
    assert te.run_job(a2, fake_chain(tmp_path / 'b')) == 0                      # агент подменён, выбор не подменён → улучшатель не зовётся
    assert 'uluchshenie' not in json.loads((Path(a2.workdir) / 'result.json').read_text(encoding='utf-8'))['etazhi']


def test_job_vybor_failure_is_original_only_not_job_failure(tmp_path, sheet, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    a = job_args(tmp_path, sheet)
    chain = fake_chain(tmp_path)

    def boom(ctx):
        raise RuntimeError('сбой выбора')
    chain['uluchsh_vybor'] = boom
    assert te.run_job(a, chain) == 0 and not (Path(a.workdir) / 'error.json').exists()
    u = json.loads((Path(a.workdir) / 'result.json').read_text(encoding='utf-8'))['etazhi']['uluchshenie']
    assert u['chitali'] == 'ishodnik' and u['why'] == 'oshibka' and 'RuntimeError' in u['text']


def test_job_spawns_uluchsh_in_table_phase_and_all_not_in_build(tmp_path, sheet, monkeypatch):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    seen = []

    def run(phase):
        a = job_args(tmp_path / phase, sheet, phase=phase)
        chain = fake_chain(tmp_path / phase)
        chain['uluchsh_spawn'] = lambda ctx, args: seen.append(phase) or True
        chain['labels6'] = lambda ctx: None
        chain['komnaty'] = lambda ctx, l5, l6, ocr='zhdat': None
        chain['sverka_spawn'] = lambda ctx, args: False
        te.run_job(a, chain)
    for ph in ('komnaty', 'all', 'build'):
        run(ph)
    assert seen == ['komnaty', 'all']                                          # «строим» ждёт, а не запускает


# ── настоящий снимок (только на DEV, где он есть) ───────────────────────────────────────────────────────────────

ZH =Path(te.ZHIVOY_DEFAULT).expanduser()


@pytest.mark.skipif(not ZH.exists(), reason='снимка ZHIVOY нет (CI)')
def test_real_snapshot_resolves_and_converts(tmp_path):
    s = te.resolve_snapshot(None)
    assert s['name'] and len(s['sums_sha']) == 64 and s['files'] > 100
    plan = tmp_path / 'plan-clean.json'
    plan.write_text(json.dumps(PLAN), encoding='utf-8')
    from PIL import Image
    sh = tmp_path / 'sheet.png'
    Image.new('RGB', (200, 150), 'white').save(sh)
    ctx = te.Ctx(tmp_path / 'wd', s, 'AbCdEfGhIjKlMnOpQrStUv', sh, '', lambda x: None, 5.0, sys.executable)
    ctx.root.mkdir(parents=True)
    res = te.to_result(ctx, {'plan': plan, 'fit': None}, 'not_verified')
    assert res['version'] == 1 and res['panels'][0]['rooms'] and len(res['panels'][0]['rooms']) == 4
    sc = te.decide_scale(res, L5)
    assert sc['status'] == 'area' and abs(sc['lin']) < 0.12                      # настоящий переходник даёт контуры по осям, как у заглушки


# ── T-20261130-effort-po-kachestvu: уровень размышления агента по вердикту OpenCV листа ─────────────────────────────────────

def _cmd_agenta(ctx, monkeypatch, verdict, env=None, rules=None):
    """Запускает `agent_step` с подменой Popen и вердикта OpenCV; → (команда раннера, запись решения ctx.effort)."""
    import try_effort
    monkeypatch.delenv('TRIAL_AGENT_EFFORT', raising=False)
    if env:
        monkeypatch.setenv('TRIAL_AGENT_EFFORT', env)
    if rules is not None:
        monkeypatch.setattr(try_effort, 'RULES', rules)
    monkeypatch.setattr(try_effort, 'otsenka', lambda sheet, reshenie=None: {'verdict': verdict, 'prichina': 'фото' if verdict == 'плохой' else '', 'why': ''})
    got = {}

    class R:
        returncode, pid = 0, 4242

        def wait(self, timeout=None):
            return 0

    def fake_run(cmd, **kw):
        got['cmd'] = cmd
        return R()
    monkeypatch.setattr(te.subprocess, 'Popen', fake_run)
    te.agent_step(ctx)
    return got['cmd'], ctx.effort


@pytest.mark.parametrize('verdict,want', [('плохой', 'high'), ('граница', 'high'), ('хороший', 'medium'), ('нет', 'high')])
def test_agent_step_effort_by_sheet_quality(tmp_path, sheet, monkeypatch, verdict, want):
    ctx = mk_ctx(tmp_path, sheet)
    cmd, rec = _cmd_agenta(ctx, monkeypatch, verdict)
    assert cmd[cmd.index('--agent-effort') + 1] == want and rec['effort'] == want and rec['istochnik'] == ('net_ocenki' if verdict == 'нет' else 'pravilo')
    assert json.loads((ctx.wd / 'etazhi' / 'effort.json').read_text(encoding='utf-8'))['effort'] == want


def test_agent_step_rule_beats_env_and_off_means_env(tmp_path, sheet, monkeypatch):
    cmd, rec = _cmd_agenta(mk_ctx(tmp_path, sheet), monkeypatch, 'хороший', env='xhigh')                       # правило включено: env — только «перекрыто»
    assert cmd[cmd.index('--agent-effort') + 1] == 'medium' and rec['perekryto'] == 'xhigh'
    off = tmp_path / 'off.json'
    off.write_text(json.dumps({'enabled': False}), encoding='utf-8')
    cmd, rec = _cmd_agenta(mk_ctx(tmp_path / 'b', sheet), monkeypatch, 'плохой', env='high', rules=off)           # правило выкл: как раньше — env
    assert cmd[cmd.index('--agent-effort') + 1] == 'high' and rec['istochnik'] == 'env'
    cmd, rec = _cmd_agenta(mk_ctx(tmp_path / 'c', sheet), monkeypatch, 'плохой', rules=off)                      # выкл и env нет — medium
    assert cmd[cmd.index('--agent-effort') + 1] == 'medium' and rec['istochnik'] == 'umolchanie'


def test_srok_row_and_result_carry_effort_reason(tmp_path, sheet, monkeypatch):
    ctx = mk_ctx(tmp_path, sheet)
    _cmd_agenta(ctx, monkeypatch, 'плохой', env='low')
    te.zapis_sroka(ctx, 'срок 2 с вышел', 2.0, 2.0)
    row = [json.loads(x) for x in (ctx.run / 'vetka-a' / 'calls.jsonl').read_text(encoding='utf-8').splitlines() if x.strip()][-1]
    assert row['effort'] == 'high' and row['istochnik'] == 'pravilo' and row['perekryto'] == 'low' and row['kachestvo']['verdict'] == 'плохой'
    monkeypatch.undo()                                                           # подмены Popen и вердикта — только для первой половины
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    a = job_args(tmp_path / 'j', sheet)
    chain = fake_chain(tmp_path / 'j')
    plain = chain['agent']

    def agent(c):                                                                # настоящее решение + подменённый агент: поле итога берётся с диска
        import try_effort
        try_effort.resolve(c, env={}, reshenie=lambda s: {'verdict': 'граница', 'main': 'под углом', 'reasons': 'под углом'})
        return plain(c)
    chain['agent'] = agent
    assert te.run_job(a, chain) == 0
    e = json.loads((Path(a.workdir) / 'result.json').read_text(encoding='utf-8'))['etazhi']
    assert e['effort'] == {'kachestvo': 'граница', 'prichina': 'под углом', 'effort': 'high', 'istochnik': 'pravilo'}
    a2 = job_args(tmp_path / 'k', sheet)
    assert te.run_job(a2, fake_chain(tmp_path / 'k')) == 0                       # агент подменён без решения — поля нет
    assert 'effort' not in json.loads((Path(a2.workdir) / 'result.json').read_text(encoding='utf-8'))['etazhi']


# ── «позже» → повтор в той же папке → готово (T-20261203-15) ────────────────────────────────────────────────────────

RETRY_RUNNER = r'''
import json, os, sys
from pathlib import Path
a = sys.argv
out, sid = Path(a[a.index('--out') + 1]), a[a.index('--sheets') + 1]
if (out / 'table.tsv').exists():                                   # как боевой раннер снимка: готовый прогон не перезаписывает
    print('отказ: в %s уже есть table.tsv — укажите другую --out (старое не перезаписываю)' % out)
    sys.exit(2)
mode = os.environ['TEST_RUNNER_MODE']
d = out / sid / 'opus'
(out / 'vetka-a').mkdir(parents=True, exist_ok=True)
d.mkdir(parents=True, exist_ok=True)
if mode.startswith('later'):
    why = 'неделя 99 %% ≥ 60 %% (%s)' % mode
    (out / 'STOP').write_text(why, encoding='utf-8')
    (out / 'vetka-a' / 'calls.jsonl').write_text(json.dumps({'error': 'стоп пачки: ' + why}) + '\\n', encoding='utf-8')
else:
    (d / 'answer.txt').write_text('ответ', encoding='utf-8')
    (d / 'plan-clean.json').write_text(os.environ['TEST_PLAN'], encoding='utf-8')
    (d / 'guard.json').write_text(json.dumps({'исход': 'готово'}), encoding='utf-8')
(out / 'table.tsv').write_text('# шапка\\nлист\\tOpus проверено/звонок\\n%s\\tпроверено\\n' % sid, encoding='utf-8')
'''


def retry_setup(tmp_path, sheet, monkeypatch, calls):
    """Задание с НАСТОЯЩИМ `agent_step` и подставным раннером в снимке; слот очереди выключен (`no_slot`). → (аргументы, цепочка, папка etazhi, run(режим))."""
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setenv('TEST_PLAN', json.dumps(PLAN))
    snap_dir = make_snapshot(tmp_path / 'snap-retry', runner=RETRY_RUNNER)
    chain = fake_chain(tmp_path / 'chain', calls=calls)
    chain['snapshot'] = lambda spec: te.resolve_snapshot(str(snap_dir))
    chain['agent'] = te.agent_step
    a = job_args(tmp_path, sheet)

    def run(mode):                                              # одна попытка воркера в той же папке; отказ прошлой он убирает сам (`worker._run_job`)
        monkeypatch.setenv('TEST_RUNNER_MODE', mode)
        err = Path(a.workdir) / 'error.json'
        if err.exists():
            err.replace(err.with_name('error-prezhnij-%d.json' % len(list(err.parent.glob('error-prezhnij-*')))))
        rc = te.run_job(a, chain)
        return rc, json.loads(err.read_text(encoding='utf-8')) if err.exists() else None
    return a, chain, Path(a.workdir) / 'etazhi', run


def test_retry_after_later_in_same_folder_reaches_ready(tmp_path, sheet, monkeypatch):
    calls = []
    a, _chain, root, run = retry_setup(tmp_path, sheet, monkeypatch, calls)
    rc, err = run('later-1')
    assert rc == 3 and err['code'] == 'waiting_capacity' and 'later-1' in err['detail']
    assert not (root / 'run-brosheno').exists()                   # первая попытка: переносить нечего
    rc, err = run('later-2')                                      # всё ещё «позже» — причина НЫНЕШНЯЯ, а не прошлой попытки
    assert rc == 3 and err['code'] == 'waiting_capacity' and 'later-2' in err['detail'] and 'later-1' not in err['detail']
    rc, err = run('ok')
    assert rc == 0 and err is None and (Path(a.workdir) / 'result.json').is_file()
    assert 'later-1' in (root / 'run-brosheno' / 'STOP').read_text(encoding='utf-8')          # прошлые попытки целы, каждая в своей папке
    assert 'later-2' in (root / 'run-brosheno-2' / 'STOP').read_text(encoding='utf-8')
    assert (root / 'run-brosheno' / 'table.tsv').is_file() and not (root / 'run' / 'STOP').exists()
    sid = next(p.name for p in (root / 'run' / 'vlm2').iterdir())
    assert (root / 'run' / 'vlm2' / sid / 'calls.jsonl').is_file() and not (root / 'run-brosheno' / 'vlm2').exists()   # платный кэш читателей на месте


def test_retry_keeps_finished_answer_and_does_not_read_again(tmp_path, sheet, monkeypatch):
    """Агент ответ дал, сбой был ПОЗЖЕ (воркер остановлен, сеть) — повтор берёт тот же ответ, `run/` не трогает."""
    a, _chain, root, run = retry_setup(tmp_path, sheet, monkeypatch, [])
    assert run('ok')[0] == 0
    plan = next((root / 'run').glob('*/opus/plan-clean.json'))
    before = plan.stat().st_ino
    (Path(a.workdir) / 'result.json').rename(Path(a.workdir) / 'result-1.json')
    rc, err = run('later-9')                                      # позвали бы агента заново — получили бы «позже»
    assert rc == 0 and err is None and plan.stat().st_ino == before and not (root / 'run-brosheno').exists()
