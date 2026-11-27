#!/usr/bin/env python3
"""Остановки товара с номером причины + сводка «новых причин на 10 товаров» (T-20261127-175/11): синтетические прогоны с известными остановками → верные номера и числа; новая причина → «новая», не пропала;
сломанный справочник краснеет; запись в журнал прогона; настоящие старые прогоны (если лежат рядом) — те же причины, что в ответе Fable 24.
Запуск: python3 tools/scout/tests/test_paint_stops.py   (venv scout; Pillow/numpy не нужны)"""
import contextlib
import io
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'assets'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_paint_stops')
import paint_check as PC  # noqa: E402
import paint_run_all as RA  # noqa: E402
import paint_stage as PS  # noqa: E402
import paint_stops as PST  # noqa: E402

FAIL = 0
R = PST.load_reasons()
CR = PC.load_rules()


def ok(cond, name):
    global FAIL
    print(('  ✓ ' if cond else '  ✗ ') + name)
    FAIL += 0 if cond else 1


def chk(run, sku, stage, passed, metrics=None, reason='', **extra):
    """check.json этапа через общий писатель (мерка с порогом сама решает ok)."""
    PS.write_check(os.path.join(run, sku, stage), stage, sku, passed=passed, reason=reason, metrics=metrics, **extra)


def met(v, th, op='<='):
    return {'value': v, 'threshold': th, 'op': op}


def journal(run, sku, entries=None, **kw):
    os.makedirs(os.path.join(run, sku), exist_ok=True)
    with open(os.path.join(run, sku, 'run_all.json'), 'w', encoding='utf-8') as f:
        json.dump({'sku': sku, 'run': run, 'stages': entries or [], **kw}, f, ensure_ascii=False)


def good(run, sku, upto):
    for st in CR['required_stages']:
        if st >= upto:
            break
        chk(run, sku, st, True, metrics={'m': met(0.1, 0.5)})


def blocked_entries(*stages):
    return [{'stage': s.split('-')[0], 'action': 'blocked', 'why': 'остановка раньше', 'steps': [], 'status': {s: 'missing'}} for s in stages]


def lines(run, sku, **kw):
    return PST.derive_stops(run, sku, R, CR, **kw)


def by(ls, kind):
    return [l for l in ls if l['kind'] == kind]


# 0. справочник: цел; номера уникальны; 11 причин Fable 24 (101–111) есть; сломанный — отказ
print('справочник')
ids = [r['id'] for r in R['reasons']]
ok(len(ids) == len(set(ids)) and all(isinstance(i, int) for i in ids), 'номера целые и уникальные (%d строк)' % len(ids))
ok(all(100 + n in R['by_id'] and R['by_id'][100 + n]['layer'] == 'причина' for n in range(1, 12)), 'причины Fable 24 № 1–11 = номера 101–111, слой «причина»')
ok(all(set(r.get('fable24') or []) <= set(range(1, 12)) for r in R['reasons']), 'ссылки на Fable 24 — только номера 1–11')
ok(all((r['name'] or '').strip() and r.get('where') for r in R['reasons']), 'у каждой строки есть имя и «где»')
raw = json.load(open(PST.REASONS, encoding='utf-8'))
with tempfile.TemporaryDirectory() as d:
    def bad(mut):
        doc = json.loads(json.dumps(raw))
        mut(doc)
        p = os.path.join(d, 'r.json')
        json.dump(doc, open(p, 'w', encoding='utf-8'), ensure_ascii=False)
        try:
            PST.load_reasons(p)
            return False
        except ValueError:
            return True
    ok(bad(lambda x: x['reasons'].append(dict(x['reasons'][0]))), 'повтор номера → отказ загрузки')
    ok(bad(lambda x: x['reasons'][0]['match'].update(stage_typo='x')), 'неизвестный ключ match → отказ')
    ok(bad(lambda x: x['reasons'][0]['match'].update(text_re='(')), 'регулярное выражение не собирается → отказ')
    ok(bad(lambda x: x['reasons'][0].update(name='')), 'пустое имя → отказ')
    ok(bad(lambda x: x['reasons'][0]['match'].update(kind=['не_вид'])), 'неизвестный вид → отказ')

# 1. отказ этапа: номер по мерке; следствия не считаются; один товар×этап = одна остановка
print('отказ этапа')
with tempfile.TemporaryDirectory() as run:
    s = 'a1'
    good(run, s, '04-camera')
    chk(run, s, '04-camera', False, metrics={'iou_silhouette': met(0.93, 0.85, '>='), 'extra': met(0.108, 0.1)}, reason='форма вне фото: extra 0.108 > 0.1 — товар идёт нынешним путём')
    journal(run, s, blocked_entries('05-delight', '06-visible'))
    ls = lines(run, s)
    ref = by(ls, 'refused')
    ok(len(ref) == 1 and ref[0]['reason'] == 1 and ref[0]['stage'] == '04-camera' and ref[0]['metric'] == 'extra', '04 отказ по extra → №1 (одна строка: iou прошёл)')
    ok(len(by(ls, 'consequence')) == 4 and all(l['reason'] == 80 for l in by(ls, 'consequence')), 'этапы 05–08 после отказа — следствия (№80), не причины')
    S = PST.summarize(PST.collect([run], R, CR), R)
    ok(S['hard_events'] == 1 and S['consequences'] == 4 and S['by_reason'][1]['hard'] == 1 and S['new_distinct'] == 0, 'сводка: 1 остановка, 4 следствия, №1 — 1 раз, новых 0')
    ok(sorted(S['by_reason']) == [1], 'следствия (№80) в счёт причин не попадают: в сводке только №1: ' + str(sorted(S['by_reason'])))
with tempfile.TemporaryDirectory() as run:                              # своё слово этапа «shape_mismatch:» — отдельная строка №5, и мерки отдельно
    s = 'a2'
    good(run, s, '04-camera')
    chk(run, s, '04-camera', False, metrics={'iou_silhouette': met(0.84, 0.85, '>='), 'extra': met(0.11, 0.1)}, reason='shape_mismatch: форма не совпадает с фото, позой не лечится')
    ls = by(lines(run, s), 'refused')
    ok(sorted(l['reason'] for l in ls) == [1, 2, 5], 'iou + extra + shape_mismatch → №2, №1, №5: ' + str(sorted(l['reason'] for l in ls)))
    ok(PST.summarize(PST.collect([run], R, CR), R)['hard_events'] == 1, 'три признака одного отказа 04 — всё равно ОДНА остановка')

# 2. мягко — не остановка (отдельный счёт); стоимость — №11
print('мягко')
with tempfile.TemporaryDirectory() as run:
    s = 'b1'
    good(run, s, '07-fill')
    chk(run, s, '07-fill', False, metrics={'cpu_s': met(164.0, 120.0)}, reason='не прошли: cpu_s 164 <= 120')
    ls = lines(run, s)
    ok(len(ls) == 1 and ls[0]['kind'] == 'soft' and ls[0]['reason'] == 11, '07 мягко по cpu_s → kind=soft, №11')
    S = PST.summarize(PST.collect([run], R, CR), R)
    ok(S['hard_events'] == 0 and S['soft_events'] == 1 and S['by_reason'][11]['soft'] == 1 and S['by_reason'][11]['hard'] == 0, 'сводка: жёстких 0, мягких 1')

# 3. воздержание: текст режется по «; » — две причины ворот разными номерами
print('воздержание')
AB = 'ворота «лицо против фото»: мелкая тёмная деталь лица (ручка/фурнитура) осталась 0.01 от фото < 0.50 (по худшему пятну из 3); пятно 1.2 % региона > 1.0 %'
with tempfile.TemporaryDirectory() as run:
    s = 'c1'
    good(run, s, '06-visible')
    chk(run, s, '06-visible', True, metrics={'m': met(0.1, 0.5)})
    journal(run, s, [{'stage': '06', 'action': 'run', 'why': '', 'steps': [], 'status': {'06-visible': 'ok'}}], stopped={'stage': '06', 'step': 3, 'abstain': AB, 'report': '06-visible/part_material.json'})
    ls = lines(run, s)
    ab = by(ls, 'abstain')
    ok(sorted(l['reason'] for l in ab) == [20, 21], 'две причины ворот: «тёмная деталь» №20 и «пятно % региона» №21: ' + str([l['reason'] for l in ab]))
    ok(len(by(ls, 'consequence')) == 2, '07 и 08 после воздержания — следствия')
    ok(PST.summarize(PST.collect([run], R, CR), R)['hard_events'] == 1, 'воздержание одного этапа — одна остановка')
with tempfile.TemporaryDirectory() as run:                              # тот же текст с другими числами — те же номера; неизвестное воздержание — «новая»
    s = 'c2'
    good(run, s, '07-fill')
    journal(run, s, [], stopped={'stage': '06', 'abstain': AB.replace('0.01', '0.04').replace('1.2', '3.3'), 'report': 'x'})
    ok(sorted(l['reason'] for l in by(lines(run, s), 'abstain')) == [20, 21], 'другие числа в тексте — те же номера')
with tempfile.TemporaryDirectory() as run:
    s = 'c3'
    good(run, s, '07-fill')
    journal(run, s, [], stopped={'stage': '06', 'abstain': 'ворота «ножки»: люфт 0.4 мм > 0.1', 'report': 'x'})
    ab = by(lines(run, s), 'abstain')
    ok(len(ab) == 1 and ab[0]['reason'] is None and ab[0]['new'] and ab[0]['name'].startswith('новая: 06-visible: '), 'неизвестное воздержание → «новая: …», номера нет: ' + ab[0]['name'])

# 4. НОВАЯ причина не пропадает: неизвестная мерка; одинаковые — один ключ; разные — разные; числа ключ не меняют
print('новая причина')
with tempfile.TemporaryDirectory() as run:
    s = 'd1'
    good(run, s, '06-visible')
    chk(run, s, '06-visible', False, metrics={'zz_new_metric': met(0.7, 0.3)}, reason='не прошли: zz_new_metric 0.7 <= 0.3')
    ls = by(lines(run, s), 'refused')
    ok(len(ls) == 1 and ls[0]['new'] and ls[0]['reason'] is None and ls[0]['name'] == 'новая: 06-visible/zz_new_metric', 'неизвестная мерка → «новая: 06-visible/zz_new_metric»')
    S = PST.summarize(PST.collect([run], R, CR), R)
    ok(S['new_distinct'] == 1 and 'новая: 06-visible/zz_new_metric' in PST.render(S), 'сводка называет новую причину по имени')
with tempfile.TemporaryDirectory() as run:                              # набор: 4 товара — 04 extra (известна), две одинаковые новые на разных товарах (1 ключ), чистый
    for s in ('e1', 'e2', 'e3', 'e4'):
        good(run, s, '06-visible')
    chk(run, 'e1', '04-camera', False, metrics={'extra': met(0.2, 0.1)})
    chk(run, 'e2', '06-visible', False, metrics={'zz_new_metric': met(0.7, 0.3)})
    chk(run, 'e3', '06-visible', False, metrics={'zz_new_metric': met(0.9, 0.3)})
    for st in ('06-visible', '07-fill', '08-material'):
        chk(run, 'e4', st, True, metrics={'m': met(0.1, 0.5)})
    chk(run, 'e4', '04-camera', True, metrics={'m': met(0.1, 0.5)})
    S = PST.summarize(PST.collect([run], R, CR), R)
    ok(S['products'] == 4 and S['new_distinct'] == 1 and S['new_per_10'] == 2.5, 'одна новая причина на 4 товара → 2.5 на 10 (одинаковые на разных товарах — один ключ): %s' % S['new_per_10'])
    chk(run, 'e4', '07-fill', False, metrics={'yy_other': met(2, 1)})
    S = PST.summarize(PST.collect([run], R, CR), R)
    ok(S['new_distinct'] == 2 and S['new_per_10'] == 5.0 and S['new_hard'] == 2, 'вторая, другая новая причина → 2 различных, 5.0 на 10')
    txt = PST.render(S)
    ok('НОВЫХ ПРИЧИН НА 10 ТОВАРОВ: 5.0' in txt and 'новая: 07-fill/yy_other' in txt and 'новая: 06-visible/zz_new_metric' in txt, 'печать: число и обе новые причины по именам')
with tempfile.TemporaryDirectory() as run:                              # «новая» мягкая считается отдельно (new_soft), но в «на 10» входит
    s = 'e5'
    good(run, s, '07-fill')
    chk(run, s, '07-fill', False, metrics={'dE00_front_back': met(9, 6)})
    chk(run, s, '06-visible', False, metrics={'known_visible_share': met(0.1, 0.3, '>='), 'edge_corr': met(0.5, 0.7, '>=')}, reason='x')
    S = PST.summarize(PST.collect([run], R, CR), R)
    ok(S['new_distinct'] == 0 and S['soft_events'] == 2, 'известные мягкие мерки (06 edge_corr, 07 dE00) — не новые')

# 5. краш и таймаут шага; «запускался, а файла нет»; нет журнала — не придумываем остановку
print('краш / пропуск')
with tempfile.TemporaryDirectory() as run:
    good(run, 'f1', '06-visible')
    journal(run, 'f1', [{'stage': '06', 'action': 'run', 'why': '', 'steps': [{'rc': 124, 'tail': 'таймаут'}], 'status': {'06-visible': 'missing'}}])
    ls = by(lines(run, 'f1'), 'crash')
    ok(len(ls) == 1 and ls[0]['reason'] == 82 and ls[0]['stage'] == '06-visible', 'шаг rc=124 без check.json → таймаут №82')
    good(run, 'f2', '06-visible')
    journal(run, 'f2', [{'stage': '06', 'action': 'run', 'why': '', 'steps': [{'rc': 1, 'tail': 'Traceback'}], 'status': {'06-visible': 'missing'}}])
    ok([l['reason'] for l in by(lines(run, 'f2'), 'crash')] == [81], 'шаг rc=1 без check.json → №81')
    good(run, 'f3', '06-visible')
    journal(run, 'f3', [{'stage': '06', 'action': 'run', 'why': '', 'steps': [{'rc': 0, 'tail': ''}], 'status': {'06-visible': 'missing'}}])
    ok([l['reason'] for l in by(lines(run, 'f3'), 'missing')] == [83], 'запускался, шаги без отказа, check.json нет → №83')
    good(run, 'f4', '06-visible')                                        # поэтапный прогон без журнала: 06–08 нет, но «пытались ли» неизвестно
    ok(lines(run, 'f4') == [], 'без run_all.json отсутствующие этапы остановкой не считаются')
    journal(run, 'f5', [{'stage': '04', 'action': 'run', 'why': '', 'steps': [{'rc': 1, 'tail': 'gate'}], 'status': {'04-camera': 'refused'}}])
    good(run, 'f5', '04-camera')
    chk(run, 'f5', '04-camera', False, metrics={'iou_silhouette': met(0.8, 0.85, '>=')})
    ok(by(lines(run, 'f5'), 'crash') == [] and [l['reason'] for l in by(lines(run, 'f5'), 'refused')] == [2], 'rc=1 при отказе в check.json — отказ №2, не краш')

# 6. сторожа 09: охват/палитра/поверхность/кадр; «не измерено» — не остановка
print('сторожа 09')
with tempfile.TemporaryDirectory() as run:
    s = 'g1'
    good(run, s, '09-check')
    chk(run, s, '09-check', False, reason='x', coverage={'status': 'refused', 'reason': 'охват: unseen_outer_tex_pct 58.24 > 45', 'metrics': {}},
        palette={'status': 'refused', 'reason': 'малиновая заглушка 2.10 % площади (допуск 1.00 %)', 'metrics': {'magenta_surface_pct': {'value': 2.1, 'ok': False}}},
        surface={'status': 'soft', 'reason': 'group_bleed_pct 20.048 > 0.15', 'metrics': {}},
        frame_gate={'status': 'missing', 'reason': 'нет кадров страницы', 'metrics': {}})
    ls = lines(run, s)
    got = sorted((l['stage'], l['kind'], l['reason']) for l in ls)
    ok(got == [('coverage', 'refused', 30), ('palette', 'refused', 37), ('surface', 'soft', 36)], 'охват №30, палитра №37, поверхность (мягко) №36; кадр «нет кадров» — не остановка: ' + str(got))
    S = PST.summarize(PST.collect([run], R, CR), R)
    ok(S['hard_events'] == 2 and S['soft_events'] == 1, 'сводка: 2 жёсткие, 1 мягкая')

# 7. ручная строка: заменяет автоматическую с тем же номером/ключом; новая без номера не теряется; чужой номер — отказ
print('ручные строки')
with tempfile.TemporaryDirectory() as run:
    s = 'h1'
    good(run, s, '09-check')
    chk(run, s, '09-check', False, reason='x', surface={'status': 'refused', 'reason': 'lighter_than_photo_pct 30.5 > 0.2', 'metrics': {}})
    ok([l['reason'] for l in lines(run, s)] == [35], 'до разбора: признак №35 (светлее фото)')
    PST.add_note(run, s, 105, 'торец плиты окрашен тоном верха', '09-check', explains='35', who='тест', R=R)
    ls = lines(run, s)
    ok([(l['reason'], l['kind']) for l in ls] == [(105, 'manual')], 'после note --reason 105 --explains 35: вместо №35 — №105 (торец), ровно одна строка: ' + str([(l['reason'], l['kind']) for l in ls]))
    PST.add_note(run, s, None, 'ножка стоит на 15 px левее фото', 'ручной разбор', R=R)
    new = [l for l in lines(run, s) if l['new']]
    ok(len(new) == 1 and new[0]['name'].startswith('новая: ручной разбор: ') and new[0]['reason'] is None, 'ручная без номера → «новая: …»')
    try:
        PST.add_note(run, s, 999, 'x', R=R)
        ok(False, 'номер 999 вне справочника → отказ')
    except ValueError:
        ok(True, 'номер 999 вне справочника → отказ')
    try:
        PST.add_note(run, s, None, '  ', R=R)
        ok(False, 'ни номера, ни текста → отказ')
    except ValueError:
        ok(True, 'ни номера, ни текста → отказ')
    ok(open(os.path.join(run, s, PST.MANUAL), encoding='utf-8').read().count('\n') == 2, 'ручные строки дописываются в stops.jsonl построчно (2)')

# 8. отказ старта круга (T-175/10) и обход ключом
print('вход круга')
with tempfile.TemporaryDirectory() as run:
    items = [{'item': 'вырезка формы', 'status': 'refuse', 'reason': 'вырезка старая'}, {'item': 'камера 04', 'status': 'ok', 'reason': ''}, {'item': 'набор правил', 'status': 'refuse', 'reason': 'метка не та'}]
    out = PST.append_start(run, 's9', items, R)
    ok(sorted(l['reason'] for l in out) == [90, 94] and all(l['kind'] == 'start' for l in out), 'отказ старта: вырезка №90, набор правил №94; пройденный пункт не пишется')
    ok(sorted(l['reason'] for l in by(lines(run, 's9'), 'start')) == [90, 94], 'строки старта видны в сводке товара без журнала прогона')
    journal(run, 's10', origin={'bypass': {'reason': 'проба на старой форме', 'items': ['камера 04'], 'reasons': ['камера 04 не пройдена']}})
    bp = by(lines(run, 's10'), 'bypass')
    ok(len(bp) == 1 and bp[0]['reason'] == 92 and 'проба на старой форме' in bp[0]['text'], 'обход ключом виден: kind=bypass, №92, причина обхода в тексте')

# 9. запись в журнал прогона (`run_all.json` → stops) из paint_run_all.execute; сбой записи не роняет прогон
print('журнал прогона')


def writer(stage, passed=True, rc=0, metric=None):
    code = ('import sys,os\nsys.path.insert(0,%r)\nimport paint_stage as PS\nrun,sku=sys.argv[1],sys.argv[2]\n'
            'PS.write_check(PS.stage_dir(run,sku,%r),%r,sku,passed=%r,metric=%r,reason="" if %r else "не прошёл")\nsys.exit(%d)\n') % (
        os.path.join(HERE, '..'), stage, stage, passed, metric or {'name': 'm', 'value': 1.0, 'threshold': 0.5, 'op': '>='}, passed, rc)
    return {'argv': [sys.executable, '-c', code, '{run}', '{sku}']}


def rules2(**over):
    st = {'a': {'produces': ['01-trellis'], 'needs': [], 'steps': [writer('01-trellis')]},
          'b': {'produces': ['02-prep'], 'needs': ['01-trellis'], 'steps': [writer('02-prep', passed=False, metric={'name': 'faces', 'value': 9, 'threshold': 5, 'op': '<=', 'ok': False})]},
          'c': {'produces': ['03-parts'], 'needs': ['02-prep'], 'steps': [writer('03-parts')]}}
    st.update(over)
    return {'heavy_slot': 'x', 'pythons': {'scout': 'venvs/scout/bin/python'}, 'camera_stage': '04-camera', 'order': list(st), 'stages': st}


A = {'native': 'n.glb', 'photo': 'p.png', 'root': os.getcwd()}
with tempfile.TemporaryDirectory() as run:
    log = RA.execute(run, 'j1', A, rules2(), CR)
    disk = json.load(open(os.path.join(run, 'j1', 'run_all.json'), encoding='utf-8'))
    st = disk.get('stops')
    ok(isinstance(st, list) and 'stops_error' not in disk, 'run_all.json получил поле stops')
    ref = [l for l in st if l['kind'] == 'refused']
    ok(len(ref) == 1 and ref[0]['stage'] == '02-prep' and ref[0]['metric'] == 'faces' and ref[0]['new'] and ref[0]['name'] == 'новая: 02-prep/faces', '02 отказал по faces → строка с «новая: 02-prep/faces» прямо в журнале прогона')
    ok(any(l['kind'] == 'consequence' and l['stage'] == '03-parts' for l in st), 'следствия пишутся (03 заблокирован отказом 02)')
    ok(log['stops'] == st, 'журнал в памяти = журнал на диске')
    orig = PST.derive_auto
    PST.derive_auto = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('сломано'))
    try:
        log2 = RA.execute(run, 'j2', A, rules2(), CR)
    finally:
        PST.derive_auto = orig
    d2 = json.load(open(os.path.join(run, 'j2', 'run_all.json'), encoding='utf-8'))
    ok('stops' not in d2 and d2.get('stops_error', '').startswith('RuntimeError') and log2['stages'], 'сбой записи остановок: прогон завершён, ошибка видна в журнале (stops_error), не молча')
    ok(PST.write_journal(run, 'j1', PST.derive_auto(run, 'j1', R, CR)) and PST.write_journal(run, 'нет-такого', []) is False, '`journal` дописывает старый прогон; нет run_all.json — False')

# 9б. метка набора правил (T-175/12) — рядом с остановкой
print('метка набора правил')
with tempfile.TemporaryDirectory() as run:
    good(run, 'm1', '04-camera')
    chk(run, 'm1', '04-camera', False, metrics={'extra': met(0.2, 0.1)})
    pc = os.path.join(run, 'm1', '04-camera', 'check.json')                  # write_check ставит метку своего дерева сам; подменяем, чтобы проверка не зависела от дерева
    doc = json.load(open(pc, encoding='utf-8'))
    doc['rules_label'] = {'id': 'abc123def456', 'n': 3}
    json.dump(doc, open(pc, 'w', encoding='utf-8'), ensure_ascii=False)
    ls = by(lines(run, 'm1'), 'refused')
    ok(ls and ls[0]['rules_label'] == 'abc123def456', 'строка остановки несёт метку из check.json этапа')
    PST.add_note(run, 'm1', 101, 'поза', '04-camera', R=R)
    ok(by(lines(run, 'm1'), 'manual')[0]['rules_label'] == 'нет', 'ручная строка без журнала прогона — метка «нет», не падение')
    journal(run, 'm2', rules_label={'id': 'zzz'})
    good(run, 'm2', '04-camera')
    chk(run, 'm2', '04-camera', False, metrics={'extra': met(0.2, 0.1)})
    pc = os.path.join(run, 'm2', '04-camera', 'check.json')
    doc = json.load(open(pc, encoding='utf-8'))
    doc.pop('rules_label', None)
    json.dump(doc, open(pc, 'w', encoding='utf-8'), ensure_ascii=False)
    ok(by(lines(run, 'm2'), 'refused')[0]['rules_label'] == 'zzz', 'нет метки в check.json этапа — берётся из run_all.json')
    S = PST.summarize(PST.collect([run], R, CR), R)
    ok(sorted(S['labels']) == ['abc123def456', 'zzz'] and 'РАЗНЫМИ наборами правил' in PST.render(S), 'сводка называет метки и предупреждает о разных наборах')

# 10. команды: check / summary / stops / note; коды выхода
print('команды')


def cli(*argv):
    buf, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        rc = PST.main(list(argv))
    return rc, buf.getvalue(), err.getvalue()


with tempfile.TemporaryDirectory() as run:
    good(run, 'k1', '06-visible')
    chk(run, 'k1', '06-visible', False, metrics={'zz_new_metric': met(0.7, 0.3)})
    rc, out, _ = cli('check')
    ok(rc == 0 and 'уникальны' in out, 'check → 0')
    rc, out, _ = cli('summary', run, '--fable')
    ok(rc == 0 and 'НОВЫХ ПРИЧИН НА 10 ТОВАРОВ: 10.0' in out and 'Fable 24 ↔ сводка' in out, 'summary --fable: 1 новая на 1 товар → 10.0; таблица Fable 24 печатается')
    rc, out, _ = cli('stops', run, 'k1')
    ok(rc == 0 and 'новая: 06-visible/zz_new_metric' in out, 'stops: строка товара с «новая»')
    rc, _, err = cli('note', run, 'k1', '--reason', '999')
    ok(rc == 2 and 'нет в справочнике' in err, 'note с чужим номером → 2')
    rc, out, _ = cli('note', run, 'k1', '--reason', '106', '--stage', '06-visible', '--explains', '06-visible/zz_new_metric')
    ok(rc == 0 and '№106' in out and 'zz_new_metric' not in PST.render(PST.summarize(PST.collect([run], R, CR), R)), 'note --explains убирает «новую» из сводки: причина названа человеком (№106)')
with tempfile.TemporaryDirectory() as run:
    ok(cli('summary', run)[0] == 2, 'summary на пустой папке → 2')
# «ожидаемый хеш справочника» (Fable (Б) 27.11 19:22): ключ у сводки; не совпал → красная, код 3, причина; ключ не дан — как раньше; эталона в репо нет
print('ожидаемый хеш справочника')
with tempfile.TemporaryDirectory() as run:
    good(run, 'e1', '06-visible')
    chk(run, 'e1', '06-visible', False, metrics={'zz_new_metric': met(0.7, 0.3)})
    js = os.path.join(run, 'сводка.json')
    rc, out, _ = cli('summary', run)
    ok(rc == 0 and 'хеш ' + R['hash'] in out and 'ожидаем' not in out, 'ключ не дан: код 0, хеш печатается, про «ожидаемый» ни слова (как раньше)')
    rc, out, _ = cli('check')
    ok(rc == 0 and 'хеш ' + R['hash'] in out, 'check печатает хеш справочника (его записывают при заморозке)')
    rc, out, _ = cli('summary', run, '--expected-reasons-hash', R['hash'], '--json', js)
    ok(rc == 0 and 'совпал с ожидаемым (' + R['hash'] + ')' in out and 'КРАСНАЯ' not in out and json.load(open(js, encoding='utf-8'))['reasons_hash_ok'] is True, 'ожидаемый хеш совпал: код 0, строка «совпал», в json reasons_hash_ok = true')
    rc, out, _ = cli('summary', run, '--expected-reasons-hash', R['hash'].upper())
    ok(rc == 0 and 'совпал' in out, 'регистр букв в хеше не важен')
    rc, out, _ = cli('summary', run, '--expected-reasons-hash', '000000000000', '--json', js)
    ok(rc == 3 and 'КРАСНАЯ СВОДКА' in out and R['hash'] in out and '000000000000' in out and 'после заморозки' in out, 'не совпал: код 3, «КРАСНАЯ СВОДКА», оба хеша и причина названы')
    ok(json.load(open(js, encoding='utf-8'))['reasons_hash_ok'] is False and 'НОВЫХ ПРИЧИН НА 10 ТОВАРОВ' in out, 'при несовпадении сводка всё равно построена (числа видны) и json записан: reasons_hash_ok = false')
    rc, out, err = cli('summary', run, '--expected-reasons-hash', 'abc')
    ok(rc == 2 and '12 знаков' in err and 'сводка не построена' in err and not out.strip(), 'кривой ключ (не 12 знаков 0-9a-f): код 2 и причина, сводки нет — не молчание')


# 11а. T-175/11 (директор 27.11, ❓1/❓3/❓4): хеш справочника, «товаров без единой остановки N из M», «жёстких остановок без разбора: N», «кругов с обходом: N»
print('сводка: хеш справочника, чистые товары, остановки без разбора, обход')
with tempfile.TemporaryDirectory() as run:
    good(run, 'c1', '99')
    for sku in ('h1', 'h2'):
        good(run, sku, '06-visible')
        chk(run, sku, '06-visible', False, metrics={'zz_new_metric': met(0.7, 0.3)})
    journal(run, 'b1', origin={'bypass': {'reason': 'проба на старой форме', 'items': ['камера 04'], 'reasons': ['камера 04 не пройдена']}})
    S = PST.summarize(PST.collect([run], R, CR), R)
    txt = PST.render(S)
    ok(S['products'] == 4 and S['clean_skus'] == 1 and 'Товаров без единой остановки 1 из 4' in txt, 'без единой остановки: 1 из 4 (c1 чист; h1, h2 — жёсткая остановка; b1 — пометка обхода)')
    ok(S['hard_unreviewed'] == 2 and 'Жёстких остановок без разбора: 2' in txt and 'h1/06-visible' in txt, 'жёстких остановок без разбора: 2 (h1, h2), названы товар/этап')
    ok(S['bypass_runs'] == 1 and 'Кругов с обходом проверки входа: 1' in txt, 'кругов с обходом: 1')
    ok(len(S['reasons_hash']) == 12 and 'хеш ' + S['reasons_hash'] in txt and S['reasons_hash'] == R['hash'], 'сводка печатает хеш справочника (12 знаков, хеш файла)')
    PST.add_note(run, 'h1', 106, text='разбор', R=R)                                 # без --stage: на весь товар
    S = PST.summarize(PST.collect([run], R, CR), R)
    ok(S['hard_unreviewed'] == 1 and 'Жёстких остановок без разбора: 1' in PST.render(S), 'ручной разбор h1 (на весь товар) → без разбора остаётся 1')
    PST.add_note(run, 'h2', 106, text='не тот этап', stage='02-other', R=R)           # разбор ДРУГОГО этапа не закрывает остановку этого
    S = PST.summarize(PST.collect([run], R, CR), R)
    ok(S['hard_unreviewed'] == 1 and any('h2/06-visible' in x for x in S['hard_unreviewed_list']),'разбор другого этапа остановку 06-visible не закрывает — по-прежнему без разбора')
    PST.add_note(run, 'h2', 106, text='тот этап', stage='06-visible', R=R)
    S = PST.summarize(PST.collect([run], R, CR), R)
    ok(S['hard_unreviewed'] == 0 and 'Жёстких остановок без разбора: 0' in PST.render(S), 'разбор нужного этапа → 0 без разбора')
with tempfile.TemporaryDirectory() as d:                                             # хеш двигается правкой файла справочника и печатается тот, что загружен
    p = os.path.join(d, 'paint-stop-reasons.json')
    with open(PST.REASONS, 'rb') as f, open(p, 'wb') as g:
        g.write(f.read() + b'\n ')
    R2 = PST.load_reasons(p)
    ok(R2['hash'] != R['hash'] and 'хеш ' + R2['hash'] in PST.render(PST.summarize([], R2)), 'правка справочника → другой хеш, и сводка печатает его')

# 11. настоящие старые прогоны (на pakardev; в CI их нет — пропуск): те же причины, что в ответе Fable 24
print('старые прогоны')
HOME = os.path.expanduser('~/remlab-logs')
SETS = [os.path.join(HOME, 't172-a'), os.path.join(HOME, 't99-14', 'runT'), os.path.join(HOME, 't99-12', 'run15')]
if all(os.path.isdir(p) for p in SETS):
    S = PST.summarize(PST.collect(SETS, R, CR), R)
    have = set(S['by_reason'])
    ok({1, 2, 5, 20, 21, 22, 23} <= have, 'на столах t172-a / runT / run15 видны: 04 (№1, №2, №5), ворота (№20, №21, №22), имена деталей (№23): ' + str(sorted(have)))
    ok(S['new_distinct'] == 0, 'справочник покрывает весь набор: новых 0 (он собран по этим прогонам)')
else:
    print('  (папок ~/remlab-logs с прогонами нет — пропуск)')

print('\nошибок:', FAIL)
sys.exit(1 if FAIL else 0)
