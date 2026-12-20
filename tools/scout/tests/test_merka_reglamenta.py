#!/usr/bin/env python3
"""Тест «мерки регламента числами» (T-20261127-175 (Б)): шесть строк, знаменатель у каждой, «источник сломан — строка говорит об этом» (код 3), «нет источника» — не ноль и не прочерк (код 0),
счёт — тот же, что у реестра/стражей. Стандартная библиотека; ничего не берёт из ~/remlab-logs и из ~ (журнал и счётчик гейта — свои, в пустой папке).
Запуск: python tools/scout/tests/test_merka_reglamenta.py"""
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_merka_reglamenta')
sys.path.insert(0, os.path.join(ROOT, 'tools', 'ops'))
import merka_reglamenta as M  # noqa: E402
import rule_registry_audit as RA  # noqa: E402
import rules_guard as RG  # noqa: E402

RULES = 'tools/scout/rules/'
UTC = datetime.timezone.utc
NOW = datetime.datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
TODAY = datetime.date(2026, 11, 27)
EMPTY = tempfile.mkdtemp(prefix='merka-home-')                       # пустая «домашняя папка»: ни журнала, ни счётчика гейта
os.environ['GATE_BLOCKS_LOG'] = os.path.join(EMPTY, 'нет-счётчика.jsonl')
os.environ.pop('OWNER_JOURNAL', None)


def reg(groups=None, rules=None):
    return {'version': 3, 'decide_by_max': '2026-12-01', 'groups': groups or {}, 'rules': rules or []}


def world(registry=None, files=None, threshold=None, settings=None, config=True, cfg_patch=None):
    """Мини-репозиторий: правила a.json, реестр, настройки и порог сторожа выключателей, настройки стража (unreviewed_hours)."""
    d = tempfile.mkdtemp(prefix='mk-')
    os.makedirs(os.path.join(d, RULES), exist_ok=True)
    files = {'a.json': {'enabled': False, 'nested': {'on': True}}} if files is None else files
    for name, body in files.items():
        json.dump(body, open(os.path.join(d, RULES, name), 'w', encoding='utf-8'), ensure_ascii=False)
    json.dump(registry if registry is not None else reg(), open(os.path.join(d, RULES, 'rule-registry.json'), 'w'), ensure_ascii=False)
    skip = {RULES + 'rules-guard.json': 'настройки стража, не выключатели'} if config else {}
    json.dump(settings if settings is not None else {'scan': [RULES + 'a.json', RULES + 'b.json'], 'skip_files': skip, 'settings': {}}, open(os.path.join(d, RULES, 'switch-settings.json'), 'w'), ensure_ascii=False)
    json.dump(threshold if threshold is not None else {'max_uncovered': 2, 'known': [RULES + 'a.json#enabled', RULES + 'a.json#nested.on']}, open(os.path.join(d, RULES, 'switch-guard-threshold.json'), 'w'), ensure_ascii=False)
    if config:
        cfg = json.load(open(RG.CONFIG, encoding='utf-8'))
        for k, v in (cfg_patch or {}).items():                                                                        # None — убрать ключ
            if v is None:
                cfg.pop(k, None)
            else:
                cfg[k] = v
        json.dump(cfg, open(os.path.join(d, RULES, 'rules-guard.json'), 'w'), ensure_ascii=False)
    return d


def ts(minutes_ago):
    return (NOW - datetime.timedelta(minutes=minutes_ago)).isoformat()


def journal(lines):
    p = os.path.join(tempfile.mkdtemp(prefix='mkj-'), 'journal.jsonl')
    with open(p, 'w', encoding='utf-8') as f:
        for ln in lines:
            f.write((ln if isinstance(ln, str) else json.dumps(ln, ensure_ascii=False)) + '\n')
    return p


def msg(i, ago, bot='tg-remlab'):
    return {'t': 'msg', 'bot': bot, 'id': i, 'ts': ts(ago), 'chat': '1', 'user': 'владелец', 'nachalo': 'сообщение %d' % i}


def close(i, ago, adres, bot='tg-remlab'):
    return {'t': 'zakryt', 'bot': bot, 'id': i, 'ts': ts(ago), 'adres': adres}


def measure(root, jpath, **kw):
    return M.measure(root, jpath, kw.pop('now', NOW), kw.pop('today', TODAY), kw.pop('config', None))


def by(res):
    return {r['n']: r for r in res['rows']}


# ── шесть строк и их числа ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_six_rows_each_with_denominator_and_target():
    j = journal([msg(1, 300), close(1, 295, 'P-072'), msg(2, 200), close(2, 190, 'P-072'), msg(3, 180)])      # №3 без разбора 3 ч > 2 ч
    res = measure(world(), j)
    rows = res['rows']
    assert [r['n'] for r in rows] == [1, 2, 3, 4, 5, 6], rows
    for r in rows:
        assert r['denominator'] and r['target'] and r['name'] and r['value'], r                                  # знаменатель, цель, имя и значение — у каждой
    r = by(res)
    assert r[1]['status'] == M.OK and r[1]['count'] == 0 and r[1]['total'] == 0, r[1]
    assert r[2]['status'] == M.OK and r[2]['new'] == 0 and r[2]['switches'] == 2 and r[2]['off_total'] == 1, r[2]
    assert r[3]['status'] == M.NOT_OK and r[3]['count'] == 1 and r[3]['total'] == 3, r[3]                         # №3 ждёт > 2 ч
    assert r[4]['status'] == M.OK and r[4]['closed'] == 2 and abs(r[4]['median_sec'] - 450) < 1e-6, r[4]            # 5 и 10 мин → 7,5 мин
    assert r[5]['status'] == M.NOT_OK and r[5]['count'] == 1 and 'P-072 ×2' in r[5]['note'], r[5]                   # два закрытия одним правилом
    assert r[6]['status'] == M.NO_SOURCE and 'нет источника' in r[6]['value'], r[6]


def test_median_is_closing_minus_arrival():
    j = journal([msg(1, 300), close(1, 295, 'P-072'), msg(2, 200), close(2, 190, 'T-1'), msg(3, 100), close(3, 40, 'T-2')])   # 5, 10, 60 мин → медиана 10
    r = by(measure(world(), j))[4]
    assert r['closed'] == 3 and abs(r['median_sec'] - 600) < 1e-6 and r['value'] == '10 мин' and r['status'] == M.OK and r['cheap'] == 0, r
    j = journal([msg(1, 300), close(1, 299, 'разобрано'), msg(2, 200), close(2, 199, 'разобрано: прочитано'), msg(3, 100), close(3, 90, 'T-2')])
    r = by(measure(world(), j))[4]
    assert r['cheap'] == 2 and r['closed'] == 1 and abs(r['median_sec'] - 600) < 1e-6, r                              # «разобрано» в медиану НЕ входит: только T-2 (10 мин), а не 1/1/10
    assert 'закрыто словом «разобрано» (прочитано, без адреса работы): 2 из 3' in r['denominator'], r              # число — рядом с медианой
    j = journal([msg(1, 300), close(1, 200, 'T-1'), msg(2, 280), close(2, 100, 'T-2')])                          # 100 и 180 мин → 140: не меньше часа
    r = by(measure(world(), j))[4]
    assert r['status'] == M.NOT_OK and abs(r['median_sec'] - 140 * 60) < 1e-6, r


def test_small_numbers_are_said_straight():
    r = by(measure(world(), journal([msg(1, 30), close(1, 29, 'P-072')])))
    for n in (3, 4, 5):
        assert 'МАЛОЕ ЧИСЛО' in r[n]['denominator'], (n, r[n])


def test_row5_main_number_is_rule_and_decision_repeats_task_plan_are_reference():
    old = (NOW - datetime.timedelta(days=20)).isoformat()
    lines = [msg(1, 500), close(1, 495, 'P-072'), msg(2, 300), close(2, 295, 'P-072'), msg(3, 10), close(3, 5, 'P-071'),       # P-072: два сообщения с разрывом 200 мин → повтор; P-071 ×1 — нет
             {'t': 'msg', 'bot': 'tg-remlab', 'id': 7, 'ts': old, 'chat': '1', 'user': 'в', 'nachalo': 'старое'},
             {'t': 'zakryt', 'bot': 'tg-remlab', 'id': 7, 'ts': old, 'adres': 'P-071'},                                       # P-071 вне 14 дней — второго нет
             msg(8, 9), close(8, 8, 'задача T-20261127-175'), msg(9, 7), close(9, 6, 'задача T-20261127-175'),               # Fable 28.11: задача — только справкой
             msg(10, 400), close(10, 399, 'ADR-0494'), msg(11, 100), close(11, 99, 'ADR-0494 пояснение'),                     # решение: разрыв 300 мин → повтор; хвост-пояснение адрес не меняет
             msg(14, 90), close(14, 89, 'P-073'), msg(15, 50), close(15, 49, 'P-073'),                                        # P-073 ×2 с разрывом 40 мин → один разговор: не в счёте, в справке
             msg(12, 2), close(12, 1, 'план p-1'), msg(13, 2), close(13, 1, 'план p-2')]                                      # разные планы — не повтор
    r = by(measure(world(), journal(lines)))[5]
    # Fable 28.11: главное число и ✔/✗ — адресов правила/решения/урока с повтором через ≥ 60 мин; задача и план — справкой рядом
    assert r['count'] == 2 and r['status'] == M.NOT_OK and r['by_kind'] == {'правило/решение': 2}, r
    assert r['multi_count'] == 3 and r['one_talk'] == 1 and r['gap_min'] == 60, r
    assert 'в счёте: ADR-0494 ×2' in r['note'] and 'P-072 ×2' in r['note'] and 'наибольший разрыв 3.3 ч' in r['note'], r      # разрыв P-072 — 200 мин
    assert 'справка, один разговор (разрыв < 60 мин), на ✔/✗ не влияет: P-073 ×2' in r['note'] and 'наибольший разрыв 40 мин' in r['note'], r
    assert r['ref_count'] == 1 and r['ref_by_kind'] == {'задача': 1} and 'справка, не влияет на ✔/✗: задача T-20261127-175 ×2' in r['note'], r
    assert 'P-071' not in r['note'] and 'план' not in r['note'], r                                                          # одиночные и вне окна — нигде
    assert 'СПРАВКА рядом' in r['denominator'] and 'с ≥2 сообщениями вообще — 3 (из них один разговор — 1)' in r['denominator'], r
    assert 'повторы по задаче/плану/прочим — 1 (задача 1)' in r['denominator'] and '≥ 60 мин (ближе — один разговор): 2' in r['denominator'], r


def pair(gap_min, addr='P-072'):
    """Два сообщения на один адрес, второе пришло через gap_min минут после первого."""
    return journal([msg(1, 300), close(1, 299, addr), msg(2, 300 - gap_min), close(2, 299 - gap_min, addr)])


def test_row5_threshold_59_is_one_talk_60_and_61_are_repeat():
    for g, rep in ((59, 0), (60, 1), (61, 1)):                                                                              # ≥ 60: ровно 60 — уже повтор
        r = by(measure(world(), pair(g)))[5]
        assert r['count'] == rep and r['status'] == (M.NOT_OK if rep else M.OK) and r['multi_count'] == 1 and r['one_talk'] == 1 - rep, (g, r)
    r = by(measure(world(), pair(59)))[5]
    assert 'справка, один разговор (разрыв < 60 мин)' in r['note'] and 'в счёте' not in r['note'] and r['value'] == '0', r
    for a in ('ADR-0494', 'урок 1100'):
        assert by(measure(world(), pair(59, a)))[5]['count'] == 0 and by(measure(world(), pair(61, a)))[5]['count'] == 1, a
    # цепочка: 0, 40, 80 мин — каждое ближе 60 к предыдущему → один разговор (разговор = цепочка, а не «от первого»)
    j = journal([msg(1, 300), close(1, 299, 'P-072'), msg(2, 260), close(2, 259, 'P-072'), msg(3, 220), close(3, 219, 'P-072')])
    r = by(measure(world(), j))[5]
    assert r['count'] == 0 and r['one_talk'] == 1 and 'P-072 ×3' in r['note'], r
    j = journal([msg(1, 300), close(1, 299, 'P-072'), msg(2, 260), close(2, 259, 'P-072'), msg(3, 190), close(3, 189, 'P-072')])    # 40 и 70 мин → два разговора
    assert by(measure(world(), j))[5]['count'] == 1


def test_row5_threshold_is_a_setting_with_default_and_broken_value_says_so():
    real = json.load(open(RG.CONFIG, encoding='utf-8'))
    assert real.get('repeat_gap_min') == 60, real                                                                           # боевая настройка: 60 минут
    assert real.get('_repeat_gap_min'), 'у настройки есть пояснение (_repeat_gap_min)'
    assert by(measure(world(cfg_patch={'repeat_gap_min': 30}), pair(59)))[5]['count'] == 1                                  # порог 30: 59 мин — уже повтор
    assert by(measure(world(cfg_patch={'repeat_gap_min': 120}), pair(61)))[5]['count'] == 0                                 # порог 120: 61 мин — один разговор
    assert by(measure(world(cfg_patch={'repeat_gap_min': None}), pair(61)))[5]['count'] == 1                                # ключа нет → 60 по умолчанию
    assert by(measure(world(cfg_patch={'repeat_gap_min': None}), pair(59)))[5]['count'] == 0
    assert by(measure(world(config=False), pair(61)))[5]['count'] == 1                                                      # нет настроек стража → 60
    for bad in (0, -5, 'час', True, [60]):                                                                                   # не число / не положительное → источник сломан, код 3, а не тихие 60
        assert_broken(measure(world(cfg_patch={'repeat_gap_min': bad}), pair(61)), (5,), 'repeat_gap_min')


def test_task_and_plan_repeats_alone_do_not_move_row5_mark():
    """Fable 28.11: повторы только по задаче/плану/прочим — главное число 0, ✔; они видны справкой рядом."""
    lines = [msg(1, 50), close(1, 49, 'задача T-20261127-175'), msg(2, 40), close(2, 39, 'задача T-20261127-175 доп'),
             msg(3, 30), close(3, 29, 'план etazhi-1'), msg(4, 20), close(4, 19, 'план etazhi-1'), msg(5, 15), close(5, 14, 'план etazhi-1'),
             msg(6, 12), close(6, 11, 'ответ владельцу'), msg(7, 10), close(7, 9, 'ответ владельцу')]
    res = measure(world(), journal(lines))
    r = by(res)[5]
    assert r['count'] == 0 and r['status'] == M.OK and r['value'] == '0', r
    assert r['ref_count'] == 3 and r['ref_by_kind'] == {'задача': 1, 'план': 1, 'другое': 1}, r
    assert 'справка, не влияет на ✔/✗: ' in r['note'] and 'план etazhi-1 ×3' in r['note'] and 'в счёте' not in r['note'], r
    assert M.exit_code(res, check=True) == 0, 'справочные повторы не краснят --check'


def test_lesson_address_by_prefix_counts_in_row5_and_row4():
    """«урок N» — по префиксу, на синтетическом журнале (живой журнал такой адрес пока не принимает → на живом ноль)."""
    lines = [msg(1, 500), close(1, 495, 'урок 1100'), msg(2, 300), close(2, 290, 'урок 1100 пояснение'), msg(3, 20), close(3, 15, 'урок 1101')]
    res = measure(world(), journal(lines))
    r = by(res)
    assert r[5]['count'] == 1 and r[5]['status'] == M.NOT_OK and r[5]['by_kind'] == {'урок': 1} and 'в счёте: урок 1100 ×2' in r[5]['note'], r[5]
    assert r[5]['ref_count'] == 0 and r[5]['blind'] == 0, r[5]
    assert r[4]['closed'] == 3 and r[4]['cheap'] == 0, r[4]                                                               # «урок» — адрес работы: в медиане строки 4
    assert M.addr_key('урок 1100 хвост') == 'урок 1100' and M.addr_kind('урок 1100') == 'урок' and M.addr_kind('Урок 5') == 'урок'
    assert M.addr_kind('P-072') == 'правило/решение' and M.addr_kind('ADR-0494') == 'правило/решение'
    assert M.addr_kind('задача T-1') == 'задача' and M.addr_kind('план x') == 'план' and M.addr_kind('ответ владельцу') == 'другое'
    assert M.addr_key('разобрано что-то там') is None and M.addr_key('') is None and M.addr_key(None) is None


def test_razobrano_is_not_closing_row4_and_is_blind_spot_in_row5():
    """Fable 28.11 п.1–2: «разобрано» без адреса — «прочитано»: не в медиане, не в повторах (даже при одинаковом тексте), число — рядом."""
    only = [msg(i, 100 - i) for i in (1, 2, 3)] + [close(i, 90 - i, 'разобрано прочитано, дела нет') for i in (1, 2, 3)]
    res = measure(world(), journal(only))
    r = by(res)
    assert r[4]['status'] == M.NO_DATA and 'нет данных' in r[4]['value'] and r[4]['cheap'] == 3, r[4]                # одни «разобрано» → медианы нет, а не «✔ 1 мин»
    assert 'закрыто словом «разобрано» (прочитано, без адреса работы): 3 из 3' in r[4]['denominator'], r[4]
    assert r[5]['status'] == M.OK and r[5]['count'] == 0 and r[5]['blind'] == 3, r[5]                                  # одинаковый текст трёх «разобрано» — НЕ повтор
    assert 'СЛЕПОЕ ПЯТНО' in r[5]['denominator'] and 'без адреса 3 из 3' in r[5]['denominator'], r[5]
    assert M.exit_code(res, check=True) == 0
    mixed = only + [msg(4, 300), close(4, 290, 'P-072'), msg(5, 200), close(5, 190, 'P-072')]                             # 3 «разобрано» + два P-072 по 10 мин, разрыв 100 мин
    r = by(measure(world(), journal(mixed)))
    assert r[4]['status'] == M.OK and r[4]['closed'] == 2 and abs(r[4]['median_sec'] - 600) < 1e-6 and r[4]['cheap'] == 3, r[4]   # медиана только по P-072 (10 мин), не по 5 строкам
    assert r[5]['count'] == 1 and r[5]['blind'] == 3 and 'P-072 ×2' in r[5]['note'], r[5]
    slow = [msg(21, 600), close(21, 100, 'T-9'), msg(22, 500), close(22, 90, 'T-8')] + only                                   # 500 и 410 мин с адресом + три быстрых «разобрано»
    assert by(measure(world(), journal(slow)))[4]['status'] == M.NOT_OK, 'быстрые «разобрано» не прячут медленные закрытия с адресом'


def test_row1_counts_same_overdue_as_registry_audit_on_real_registry():
    real = json.load(open(RG.REGISTRY, encoding='utf-8'))
    j = journal([])
    for day in ('2026-11-27', '2026-12-02', '2027-01-15'):
        d = datetime.date.fromisoformat(day)
        a = RA.audit(today=d)
        audit_groups = {p['rule_id'] for p in a['problems'] if 'вышел' in p['why'] and p['rule_id'].startswith('группа ')}
        r = by(M.measure(ROOT, j, NOW, d))[1]
        mine = {x['what'] for x in RG.deadlines(real, d) if x['days_left'] < 0}
        assert r['count'] == len(mine) and audit_groups <= mine, (day, r, audit_groups, mine)
        assert r['status'] == (M.NOT_OK if mine else M.OK)
    if any(r.get('state') == 'trial' for r in real.get('rules', [])):                    # нет пробных правил (все группы решены, 20.12) — просроченных быть не может
        assert by(M.measure(ROOT, j, NOW, datetime.date(2027, 1, 15)))[1]['count'] > 0, 'на 15.01.2027 у боевого реестра есть просроченные'


def test_row2_new_switch_is_counted_and_off_goal_has_deadline():
    d = world(files={'a.json': {'enabled': False, 'nested': {'on': True}}, 'b.json': {'fresh': True}})
    r = by(measure(d, journal([])))[2]
    assert r['status'] == M.NOT_OK and r['new'] == 1 and 'b.json#fresh' in r['note'], r
    many = {'a.json': {('s%d' % i): False for i in range(25)}}                                                       # 25 выключенных; новых нет, если все в списке известных
    thr = {'max_uncovered': 30, 'known': [RULES + 'a.json#s%d' % i for i in range(25)]}
    d = world(files=many, threshold=thr, settings={'scan': [RULES + 'a.json'], 'skip_files': {RULES + 'rules-guard.json': 'настройки стража'}, 'settings': {}})
    before = by(M.measure(d, journal([]), NOW, datetime.date(2026, 12, 1)))[2]
    assert before['new'] == 0 and before['off_total'] == 25 and before['status'] == M.OK, before                    # до срока 12.12 — не красное, но в строке сказано
    assert 'до срока 2026-12-12' in before['note'], before
    after = by(M.measure(d, journal([]), NOW, datetime.date(2026, 12, 13)))[2]
    assert after['status'] == M.NOT_OK and 'прошёл' in after['note'], after                                        # после срока — мимо цели


# ── источник сломан → строка говорит об этом, код 3 ──────────────────────────────────────────────────────────────────────────────────────────────

def assert_broken(res, ns, *words):
    r = by(res)
    for n in ns:
        assert r[n]['status'] == M.BROKEN, r[n]
        assert 'не меряется: источник сломан' in r[n]['value'], r[n]
        for w in words:
            assert w in r[n]['value'], (w, r[n])
    assert M.exit_code(res) == 3 and M.exit_code(res, check=True) == 3


def test_no_registry_file_breaks_rows_1_and_2():
    d = world()
    os.remove(os.path.join(d, RULES, 'rule-registry.json'))
    res = measure(d, journal([msg(1, 5)]))
    assert_broken(res, (1, 2), 'реестр правил')
    assert by(res)[3]['status'] == M.OK                                                                              # остальное меряется


def test_registry_of_wrong_shape_breaks_rows_1_and_2():
    for body in ([], {'rules': {}, 'groups': {}}, {'rules': [], 'groups': []}, 'text'):
        d = world(registry=body)
        assert_broken(measure(d, journal([])), (1, 2), 'реестр правил')


def test_no_threshold_file_breaks_row_2_not_zero():
    d = world()
    os.remove(os.path.join(d, RULES, 'switch-guard-threshold.json'))
    res = measure(d, journal([]))
    assert_broken(res, (2,), 'сторож выключателей')
    assert by(res)[1]['status'] == M.OK


def test_no_switch_settings_breaks_row_2_without_crash():
    d = world()
    os.remove(os.path.join(d, RULES, 'switch-settings.json'))
    assert_broken(measure(d, journal([])), (2,))


def test_no_journal_breaks_rows_3_4_5():
    res = measure(world(), os.path.join(EMPTY, 'нет-журнала.jsonl'))
    assert_broken(res, (3, 4, 5), 'журнала нет')
    assert by(res)[1]['status'] == M.OK and by(res)[6]['status'] == M.NO_SOURCE


def test_unparsable_journal_breaks_rows_3_4_5():
    assert_broken(measure(world(), journal(['это не json', '{{{', '[1, 2]'])), (3, 4, 5), 'журнал не разобран')


def test_non_utf8_journal_breaks_rows_3_4_5():
    p = os.path.join(tempfile.mkdtemp(prefix='mkj-'), 'journal.jsonl')
    open(p, 'wb').write(b'\xff\xfe\xfa{"t":"msg"}\n')
    assert_broken(measure(world(), p), (3, 4, 5), 'журнал не прочитан')


def test_empty_journal_is_not_broken_but_says_no_data():
    res = measure(world(), journal([]))
    r = by(res)
    assert r[3]['status'] == M.OK and r[3]['count'] == 0 and r[3]['total'] == 0, r[3]
    assert r[4]['status'] == M.NO_DATA and 'не меряется: нет данных' in r[4]['value'], r[4]
    assert M.exit_code(res, check=True) == 0


def test_broken_lines_are_counted_not_silent():
    j = journal([msg(1, 30), 'обрыв записи {', close(1, 29, 'P-072')])
    r = by(measure(world(), j))
    assert r[3]['status'] == M.OK and r[4]['closed'] == 1                                                            # битая строка не роняет журнал (как у самого журнала)


def test_no_guard_config_says_so_and_does_not_crash():
    d = world(config=False)
    res = measure(d, journal([msg(1, 300)]))
    assert 'настройки стража не читаются' in by(res)[3]['note'], by(res)[3]
    assert by(res)[3]['status'] == M.NOT_OK                                                                          # порог 2 ч по умолчанию: 5 ч без разбора


# ── строка 6: нет источника — пробел с предложением; есть счётчик — меряется; сломан — код 3 ────────────────────────────────────────────────────

def test_row6_no_source_is_neither_zero_nor_dash_and_proposes_counter():
    res = measure(world(), journal([]))
    r = by(res)[6]
    assert r['status'] == M.NO_SOURCE and r['value'] == 'не меряется: нет источника', r
    assert 'gate-blocks.jsonl' in r['note'] and 'own' in r['note'] and 'session-reminder' in r['note'], r            # предложен конкретный счётчик
    assert M.exit_code(res) == 0 and M.exit_code(res, check=True) == 0                                              # известный пробел — не поломка и не «мимо цели»


def test_row6_measures_synthetic_counter_and_window():
    old = (NOW - datetime.timedelta(days=20)).isoformat()
    p = journal([{'t': 'block', 'ts': ts(60), 'session': 'a', 'own': False, 'reason': 'чужие файлы'},
                 {'t': 'block', 'ts': ts(50), 'session': 'b', 'own': True, 'reason': 'свои'},
                 {'t': 'block', 'ts': ts(40), 'session': 'c', 'own': None, 'reason': '?'},
                 {'t': 'block', 'ts': old, 'session': 'd', 'own': False, 'reason': 'вне 14 дней'},
                 {'t': 'other', 'ts': ts(30)}])
    os.environ['GATE_BLOCKS_LOG'] = p
    try:
        r = by(measure(world(), journal([])))[6]
    finally:
        os.environ['GATE_BLOCKS_LOG'] = os.path.join(EMPTY, 'нет-счётчика.jsonl')
    assert r['status'] == M.NOT_OK and r['count'] == 1 and r['total'] == 3 and 'own=null — 1' in r['denominator'], r


def test_row6_broken_counter_breaks_not_zero():
    p = journal(['не json', '{"t":"block"'])
    os.environ['GATE_BLOCKS_LOG'] = p
    try:
        res = measure(world(), journal([]))
    finally:
        os.environ['GATE_BLOCKS_LOG'] = os.path.join(EMPTY, 'нет-счётчика.jsonl')
    assert_broken(res, (6,), 'счётчик гейта не прочитан')


# ── печать, коды, чтение только ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def run(args, env_extra=None, home=None):
    env = {'PATH': os.environ.get('PATH', ''), 'HOME': home or EMPTY, 'PYTHONDONTWRITEBYTECODE': '1'}
    env.update(env_extra or {})
    p = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'ops', 'merka_reglamenta.py')] + args, capture_output=True, text=True, env=env, timeout=120)
    return p.returncode, p.stdout, p.stderr


def test_command_prints_exactly_six_numbered_rows_with_empty_home():
    d = world()
    j = journal([msg(1, 300), close(1, 295, 'P-072')])
    rc, out, err = run(['--root', d, '--journal', j, '--now', NOW.isoformat()])
    assert rc == 0, (rc, out, err)
    numbered = [ln for ln in out.splitlines() if re.match(r'^\d\. ', ln)]
    assert len(numbered) == 6 and [ln[0] for ln in numbered] == list('123456'), out
    assert out.count('знаменатель:') == 6 and 'ИТОГ: снято 5 из 6' in out and 'не меряется: нет источника' in out, out


def test_command_rc_codes_check_and_broken_to_stderr():
    d = world()
    ok = journal([msg(1, 300), close(1, 295, 'T-1')])
    assert run(['--root', d, '--journal', ok, '--now', NOW.isoformat(), '--check'])[0] == 0
    bad = journal([msg(1, 300)])                                                                                     # без разбора 5 ч
    rc, out, _ = run(['--root', d, '--journal', bad, '--now', NOW.isoformat()])
    assert rc == 0 and '✗' in out, (rc, out)                                                                          # без --check мимо цели — не ошибка
    assert run(['--root', d, '--journal', bad, '--now', NOW.isoformat(), '--check'])[0] == 1
    rc, out, err = run(['--root', d, '--journal', os.path.join(EMPTY, 'нет.jsonl'), '--now', NOW.isoformat(), '--check'])
    assert rc == 3 and 'ОШИБКА источника, строка 3' in err and '❗' in out, (rc, out, err)                           # сломан важнее «мимо цели»


def test_json_output_and_read_only():
    d = world()
    j = journal([msg(1, 300), close(1, 295, 'P-072')])
    before = {}
    for base in (d, os.path.dirname(j)):
        for dp, _dn, fn in os.walk(base):
            for f in fn:
                p = os.path.join(dp, f)
                before[p] = open(p, 'rb').read()
    out_json = os.path.join(tempfile.mkdtemp(prefix='mkout-'), 'out.json')
    rc, out, err = run(['--root', d, '--journal', j, '--now', NOW.isoformat(), '--json', out_json])
    assert rc == 0, (out, err)
    data = json.load(open(out_json, encoding='utf-8'))
    assert [r['n'] for r in data['rows']] == [1, 2, 3, 4, 5, 6]
    after = {}
    for base in (d, os.path.dirname(j)):
        for dp, _dn, fn in os.walk(base):
            for f in fn:
                p = os.path.join(dp, f)
                after[p] = open(p, 'rb').read()
    assert before == after, 'команда ничего не пишет в источники'
    assert sorted(os.listdir(EMPTY)) == [] or all(not f.endswith('.json') for f in os.listdir(EMPTY)), 'в «домашнюю» ничего не записано'


def test_real_tree_rows_1_and_2_are_measurable_without_home():
    """На настоящем дереве репо (CI: без ~/remlab-logs и без ~/.local) строки 1–2 меряются; журнала нет → 3–5 «источник сломан», код 3 — а не тихие нули."""
    rc, out, err = run(['--journal', os.path.join(EMPTY, 'нет.jsonl')])
    assert rc == 3, (rc, out, err)
    assert re.search(r'^1\. [✔✗] ', out, re.M) and re.search(r'^2\. [✔✗] ', out, re.M), out
    assert all(re.search(r'^%d\. ❗ ' % n, out, re.M) for n in (3, 4, 5)), out
    assert re.search(r'^6\. · ', out, re.M), out


if __name__ == '__main__':
    n = 0
    for k, v in sorted(globals().items()):
        if k.startswith('test_') and callable(v):
            v()
            n += 1
    print('OK: test_merka_reglamenta %d проверок' % n)
