#!/usr/bin/env python3
"""Тест стража правил (T-20261127-175/3): строка-счётчик, оповещения, напоминания о сроках. Стандартная библиотека.
Запуск: python tools/scout/tests/test_rules_guard.py"""
import datetime
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_rules_guard')
sys.path.insert(0, os.path.join(ROOT, 'tools', 'ops'))
import rule_registry_audit as RA  # noqa: E402
import rules_guard as RG  # noqa: E402
import zhurnal_vladeltsa as ZV  # noqa: E402

RULES = 'tools/scout/rules/'
UTC = datetime.timezone.utc
NOW = datetime.datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
TODAY = datetime.date(2026, 11, 27)
CFG = RG.load_config()


def reg(groups=None, rules=None):
    return {'version': 3, 'decide_by_max': '2026-12-01', 'groups': groups or {}, 'rules': rules or []}


def world(registry=None, files=None, threshold=None, settings=None):
    """Мини-репозиторий для стража: правила a.json (+другие), реестр, настройки и порог сторожа выключателей."""
    d = tempfile.mkdtemp(prefix='rg-')
    os.makedirs(os.path.join(d, RULES), exist_ok=True)
    files = {'a.json': {'enabled': False, 'nested': {'on': True}}} if files is None else files
    for name, body in files.items():
        json.dump(body, open(os.path.join(d, RULES, name), 'w', encoding='utf-8'), ensure_ascii=False)
    json.dump(registry if registry is not None else reg(), open(os.path.join(d, RULES, 'rule-registry.json'), 'w'), ensure_ascii=False)
    json.dump(settings if settings is not None else {'scan': [RULES + 'a.json', RULES + 'b.json'], 'skip_files': {}, 'settings': {}}, open(os.path.join(d, RULES, 'switch-settings.json'), 'w'), ensure_ascii=False)
    json.dump(threshold if threshold is not None else {'max_uncovered': 2, 'known': [RULES + 'a.json#enabled', RULES + 'a.json#nested.on']},
              open(os.path.join(d, RULES, 'switch-guard-threshold.json'), 'w'), ensure_ascii=False)
    return d


def journal(lines):
    p = os.path.join(tempfile.mkdtemp(prefix='rgj-'), 'journal.jsonl')
    with open(p, 'w', encoding='utf-8') as f:
        for ln in lines:
            f.write((ln if isinstance(ln, str) else json.dumps(ln, ensure_ascii=False)) + '\n')
    return p


def trial(rid, gid, **kw):
    return dict({'rule_id': rid, 'state': 'trial', 'group': gid}, **kw)


def test_deadlines_count_only_live_trial_groups_and_own_dates():
    r = reg({'G1': {'decide_by': '2026-11-26'}, 'G2': {'decide_by': '2026-12-01'}, 'G3': {'decide_by': '2026-11-01'}},
            [trial('R-1', 'G1'), trial('R-2', 'G2'), trial('R-3', 'G2', decide_by='2026-11-20'), {'rule_id': 'R-4', 'state': 'retired', 'group': 'G3'}, {'rule_id': 'R-5', 'state': 'active'}])
    dl = RG.deadlines(r, TODAY)
    left = {d['what']: d['days_left'] for d in dl}
    assert left == {'группа G1': -1, 'группа G2': 4, 'правило R-3 (группа G2)': -7}, left      # G3 — только retired: срока нет; active — не пробное
    assert RG.deadlines({'version': 2, 'groups': {'G': {'decide_by': '2020-01-01'}}, 'rules': [trial('R', 'G')]}, TODAY) == []


def test_overdue_agrees_with_registry_audit_on_real_registry():
    """Один счёт с аудитом: группы с «срок вышел» у аудита = группы с days_left < 0 у стража — на сегодня и на даты после срока (расхождение = дрейф условия)."""
    real = json.load(open(RG.REGISTRY, encoding='utf-8'))
    for day in ('2026-11-27', '2026-11-30', '2026-12-02', '2027-01-15'):
        d = datetime.date.fromisoformat(day)
        a = RA.audit(today=d)
        audit_groups = {p['rule_id'] for p in a['problems'] if 'вышел' in p['why'] and p['rule_id'].startswith('группа ')}
        mine = {x['what'] for x in RG.deadlines(real, d) if x['days_left'] < 0 and x['gid']}
        assert audit_groups == mine, (day, audit_groups, mine)
    if any(r.get('state') == 'trial' for r in real.get('rules', [])):                    # нет пробных правил (все группы решены, 20.12) — сравнивать нечего, пусто = пусто честно; сам счёт проверен на синтетике выше
        assert any(RG.deadlines(real, datetime.date(2027, 1, 15))), 'на 15.01.2027 у боевого реестра должны быть просроченные группы'


def test_switches_new_and_unclassified_count_but_legacy_does_not():
    d = world()
    res = RG.evaluate(d, CFG, {}, NOW, TODAY, journal([]))
    assert res['outside'] == 0 and res['outside_old'] == 2, res                      # два старых из known — справка, не M
    d = world(files={'a.json': {'enabled': False, 'nested': {'on': True}}, 'b.json': {'fresh': True}})
    res = RG.evaluate(d, CFG, {}, NOW, TODAY, journal([]))
    assert res['outside'] == 1 and any('b.json#fresh' in x for x in res['outside_items']), res
    d = world(files={'a.json': {'enabled': False, 'nested': {'on': True}}, 'zz.json': {'x': True}})       # zz.json — ни в scan, ни в skip_files
    res = RG.evaluate(d, CFG, {}, NOW, TODAY, journal([]))
    assert res['outside'] == 1 and any('zz.json' in x for x in res['outside_items']), res
    assert RG.line_of(res).startswith('правила: просрочено 0, вне реестра: новых 1 (старый долг 2), ')


def test_line_shows_legacy_debt_not_hides_it():
    """Fable proverka-t175-3 § 2 п.2: «вне реестра 0» рядом с долгом в сотни выключателей — ложный ноль. Долг — в самой строке; на «новых» он не влияет (is_clean)."""
    d = world()                                                                       # два старых из known, новых нет
    res = RG.evaluate(d, CFG, {}, NOW, TODAY, journal([]))
    assert res['outside'] == 0 and res['outside_old'] == 2 and RG.is_clean(res), res
    assert 'вне реестра: новых 0 (старый долг 2)' in res['line'], res['line']
    d = world(threshold={'max_uncovered': 9, 'known': []})                            # те же два — теперь НОВЫЕ: долга 0, новых 2
    res = RG.evaluate(d, CFG, {}, NOW, TODAY, journal([]))
    assert 'вне реестра: новых 2 (старый долг 0)' in res['line'] and not RG.is_clean(res), res['line']


def test_off_remove_counts_after_off_days_from_first_seen():
    unc = [{'name': 'a#x', 'value': False}, {'name': 'a#y', 'value': True}, {'name': 'a#m', 'value': 'observe'}]
    due, seen = RG.off_remove(unc, {}, TODAY, 14)
    assert due == [] and set(seen) == {'a#x', 'a#m'}, (due, seen)                     # включённый (y) не наблюдается; первые сутки — не «на удаление»
    old = {'off_first_seen': {'a#x': '2026-11-10', 'gone#z': '2026-10-01'}}
    due, seen = RG.off_remove(unc, old, TODAY, 14)
    assert due == ['a#x'] and 'gone#z' not in seen and seen['a#m'] == TODAY.isoformat(), (due, seen)    # 17 суток → на удаление; исчезнувший выпал


def msg_ev(i, ts, text='сообщение', bot='tg-remlab'):
    """Строка сообщения в НАСТОЯЩЕМ формате журнала (tools/ops/zhurnal_vladeltsa.py; пишет плагин Telegram, T-175/4)."""
    return {'t': 'msg', 'bot': bot, 'id': i, 'ts': ts, 'chat': '95903801', 'user': 'igor', 'tip': 'text', 'nachalo': text}


def test_journal_pending_old_missing_and_closed_by_later_line():
    p = journal([msg_ev(1, '2026-11-27T11:00:00.000Z', 'новое'), msg_ev(2, '2026-11-27T08:00:00.000Z', 'старое'), msg_ev(3, '2026-11-27T07:00:00.000Z', 'закрытое'),
                 {'t': 'zakryt', 'bot': 'tg-remlab', 'id': 3, 'ts': '2026-11-27T07:30:00.000Z', 'adres': 'задача T-20261127-175', 'kto': 'директор'},
                 {'t': 'napom', 'bot': 'tg-remlab', 'chat': '95903801', 'ts': '2026-11-27T10:00:00.000Z', 'ids': [2]},          # напоминание — не сообщение
                 '{битая строка', msg_ev(4, (NOW - datetime.timedelta(minutes=10)).isoformat(), 'свежее')])
    j = RG.read_journal(p, NOW, 2)
    assert [x['n'] for x in j['pending']] == ['tg-remlab №1', 'tg-remlab №2', 'tg-remlab №4'] and [x['n'] for x in j['old']] == ['tg-remlab №2'] and j['bad'] == 1, j
    miss = RG.read_journal(os.path.join(tempfile.mkdtemp(prefix='rgm-'), 'нет.jsonl'), NOW, 2)
    assert miss['exists'] is False
    res = RG.evaluate(world(), CFG, {}, NOW, TODAY, os.path.join(tempfile.mkdtemp(prefix='rgm-'), 'нет.jsonl'))
    assert res['unreviewed'] is None and 'без разбора ?,' in res['line'] and RG.is_clean(res)    # нет журнала — «?», не ошибка


def test_guard_reads_journal_exactly_as_zhurnal_vladeltsa_does():
    """T-175/fix-3-5-7 п.6 (Fable 27, proverka-t175-4 § 2 п.1): страж и журнал говорили на разных форматах — страж показывал «?». Теперь страж читает журнал КОДОМ журнала:
    его число = `zhurnal-vladeltsa schet` (все ждущие) и `schet --starshe-min 120` (дольше 2 ч); запись плагина → строка стража → закрытие командой → строка стража."""
    old = (NOW - datetime.timedelta(hours=3)).isoformat()
    p = journal([msg_ev(3612, old, 'Регламент — жду'), msg_ev(3613, (NOW - datetime.timedelta(minutes=30)).isoformat(), 'свежее'), msg_ev(50, old, 'другой бот', bot='tg-tamara')])
    res = RG.evaluate(world(), CFG, {}, NOW, TODAY, p)
    assert res['unreviewed'] == ZV.cmd_schet(p, 0, None, NOW) == 3 and res['unreviewed_old'] == ZV.cmd_schet(p, 120, None, NOW) == 2, res
    assert 'без разбора 3,' in res['line'] and not RG.is_clean(res), res['line']                         # строка стража ПОКАЗЫВАЕТ ждущие, а не «?»
    assert any('Регламент — жду' in x for x in res['unreviewed_items']), res['unreviewed_items']
    msgs, _ = RG.plan_alerts(res, {}, NOW, CFG)
    assert len(msgs) == 1 and 'без разбора дольше 2 ч: 2' in msgs[0][0], msgs                                  # ждущий дольше 2 ч → сигнал
    rc, out = ZV.cmd_zakryt(p, '3612', 'разобрано', 'tg-remlab')                                                  # «разобрано» без пояснения — отказ (п.5), строка осталась ждать
    assert rc == 2 and RG.evaluate(world(), CFG, {}, NOW, TODAY, p)['unreviewed_old'] == 2, out
    rc, out = ZV.cmd_zakryt(p, '3612', 'задача T-20261127-175', 'tg-remlab')
    assert rc == 0, out
    res = RG.evaluate(world(), CFG, {}, NOW, TODAY, p)
    assert res['unreviewed'] == ZV.cmd_schet(p, 0, None, NOW) == 2 and res['unreviewed_old'] == ZV.cmd_schet(p, 120, None, NOW) == 1, res
    # путь по умолчанию: $OWNER_JOURNAL перекрывает journal_path из настроек (его же читает команда журнала)
    os.environ['OWNER_JOURNAL'] = p
    try:
        assert RG.evaluate(world(), CFG, {}, NOW, TODAY)['unreviewed'] == 2
    finally:
        del os.environ['OWNER_JOURNAL']
    # старый, придуманный стражем формат ({"n","status"}) журнал НЕ читает — единственный формат один, в журнале
    legacy = journal([{'n': 1, 'ts': old, 'text': 'x', 'status': 'ждёт разбора'}])
    assert RG.evaluate(world(), CFG, {}, NOW, TODAY, legacy)['unreviewed'] == 0


def res_with(**kw):
    base = {'overdue': 0, 'overdue_items': [], 'outside': 0, 'outside_items': [], 'off_remove': 0, 'off_remove_items': [], 'off_first_seen': {}, 'unreviewed': 0,
            'unreviewed_old': 0, 'unreviewed_items': [], 'deadlines': [], 'line': 'правила: …'}
    base.update(kw)
    return base


def test_alert_only_after_threshold_then_not_more_often_than_realert():
    r = res_with(overdue=1, overdue_items=['группа G1 — срок 2026-11-26, прошло 1 дн.'])
    msgs, st = RG.plan_alerts(r, {}, NOW, CFG)
    assert msgs == [] and 'overdue' in st['since']                                  # первый раз увидели — порог (60 мин) ещё не прошёл
    later = NOW + datetime.timedelta(minutes=61)
    msgs, st2 = RG.plan_alerts(r, st, later, CFG)
    assert len(msgs) == 1 and 'просрочено 1' in msgs[0][0] and msgs[0][1] == ['alert:overdue'], msgs
    RG.commit_sent(st2, msgs[0][1], later)
    assert RG.plan_alerts(r, st2, later + datetime.timedelta(hours=5), CFG)[0] == []           # повтор — не раньше 6 ч
    assert len(RG.plan_alerts(r, st2, later + datetime.timedelta(hours=7), CFG)[0]) == 1
    msgs, st3 = RG.plan_alerts(res_with(), st2, later + datetime.timedelta(hours=8), CFG)      # счётчик снова ноль — отметка начала сбрасывается
    assert msgs == [] and 'overdue' not in st3['since']


def test_unreviewed_old_alerts_immediately():
    r = res_with(unreviewed=2, unreviewed_old=1, unreviewed_items=['2: старое'])
    msgs, _ = RG.plan_alerts(r, {}, NOW, CFG)
    assert len(msgs) == 1 and 'без разбора дольше 2 ч' in msgs[0][0]


def test_reminders_once_per_group_deadline_and_again_after_move():
    dl = [{'what': 'группа G1', 'gid': 'G1', 'decide_by': '2026-12-01', 'days_left': 4, 'rules': ['R']}]
    assert RG.plan_alerts(res_with(deadlines=dl), {}, NOW, CFG)[0] == []                       # за 4 дня — рано
    dl[0]['days_left'] = 3
    msgs, st = RG.plan_alerts(res_with(deadlines=dl), {}, NOW, CFG)
    assert len(msgs) == 1 and 'до срока 3 дн.' in msgs[0][0], msgs
    RG.commit_sent(st, msgs[0][1], NOW)
    assert RG.plan_alerts(res_with(deadlines=dl), st, NOW, CFG)[0] == []                       # то же напоминание — один раз
    dl[0]['days_left'] = 1
    msgs, st = RG.plan_alerts(res_with(deadlines=dl), st, NOW, CFG)
    assert len(msgs) == 1 and 'до срока 1 дн.' in msgs[0][0]                                     # за день — своё
    RG.commit_sent(st, msgs[0][1], NOW)
    dl[0].update(decide_by='2026-12-05', days_left=3)                                           # срок перенесён → напоминание о новом сроке приходит снова
    assert len(RG.plan_alerts(res_with(deadlines=dl), st, NOW, CFG)[0]) == 1
    dl[0].update(days_left=0)
    assert 'срок сегодня' in RG.plan_alerts(res_with(deadlines=[dict(dl[0], decide_by='2026-11-27')]), {}, NOW, CFG)[0][0][0]


def test_cli_notify_end_to_end_failed_send_is_retried_and_files_written():
    r = reg({'G1': {'decide_by': '2026-11-26', 'enable_if': 'на 29 — 5 признаков'}}, [trial('R-1', 'G1')])
    d = world(registry=r)
    sd = os.path.join(tempfile.mkdtemp(prefix='rgs-'), 'st')
    jp = journal([])
    sent = []

    def fail(text):
        sent.append(text)
        return 1

    def ok(text):
        sent.append(text)
        return 0
    args = ['--notify', '--root', d, '--state-dir', sd, '--journal', jp]
    assert RG.main(args + ['--now', '2026-11-27T12:00:00+00:00'], sender=fail) == 0 and sent == []              # первый взгляд — порога нет
    assert RG.main(args + ['--now', '2026-11-27T13:05:00+00:00'], sender=fail) == 0 and len(sent) == 1          # Telegram не ответил (rc 1)
    assert RG.main(args + ['--now', '2026-11-27T13:35:00+00:00'], sender=ok) == 0 and len(sent) == 2            # не отмечено доставленным → повтор
    assert RG.main(args + ['--now', '2026-11-27T14:05:00+00:00'], sender=ok) == 0 and len(sent) == 2            # доставлено → тишина до realert
    line = open(os.path.join(sd, 'line.txt'), encoding='utf-8').read().strip()
    assert line.startswith('правила: просрочено 1, вне реестра: новых 0 (старый долг 2), сообщений владельца без разбора 0, выключателей на удаление 0'), line
    rep = json.load(open(os.path.join(sd, 'report.json'), encoding='utf-8'))
    assert rep['overdue'] == 1 and rep['journal']['exists'] is True
    assert RG.main(['--check', '--root', d, '--state-dir', sd, '--journal', jp, '--now', '2026-11-27T14:05:00+00:00']) == 1
    assert RG.main(['--check', '--root', world(), '--state-dir', sd, '--journal', jp, '--now', '2026-11-27T14:05:00+00:00']) == 0
    # без --notify ничего не пишется
    sd2 = os.path.join(tempfile.mkdtemp(prefix='rgs-'), 'st')
    RG.main(['--root', d, '--state-dir', sd2, '--journal', jp])
    assert not os.path.exists(sd2)


def test_real_repo_line_is_zero_today_and_has_four_counters():
    res = RG.evaluate(ROOT, CFG, {}, NOW, TODAY, os.path.join(tempfile.mkdtemp(prefix='rgm-'), 'нет.jsonl'))
    assert res['overdue'] == 0 and res['outside'] == 0 and res['off_remove'] == 0, res['line']
    import re
    assert re.fullmatch(r'правила: просрочено 0, вне реестра: новых 0 \(старый долг \d+\), сообщений владельца без разбора \?, выключателей на удаление 0, кругов с обходом: (\?|\d+)', res['line']), res['line']


def test_broken_check_says_so_not_zero():
    """Урок дня 27.11 (3-й случай): сломанная проверка не молчит и не пишет «0». Сторож выключателей без настроек/порога, журнал не читается, нет файла настроек самого стража —
    строка с причиной, «?» вместо счётчиков, не чисто (--check rc=1) или громкое падение с текстом."""
    no_journal = os.path.join(tempfile.mkdtemp(prefix='rgm-'), 'нет.jsonl')
    for fname, why in (('switch-settings.json', 'нет файла настроек'), ('switch-guard-threshold.json', 'нет порога')):
        d = world(files={'a.json': {'enabled': False}, 'b.json': {'x': True, 'y': False}})
        os.remove(os.path.join(d, RULES, fname))
        res = RG.evaluate(d, CFG, {'off_first_seen': {'k#v': '2026-11-01'}}, NOW, TODAY, no_journal)
        assert res['switch_error'] and why in res['switch_error'] and res['registry_error'] is None, (fname, res['switch_error'])
        assert res['line'].startswith('правила: сторож выключателей не работает (') and 'новых' not in res['line'] and 'вне реестра: ?' in res['line'], res['line']
        assert res['outside'] is None and res['off_remove'] is None and res['overdue'] == 0 and not RG.is_clean(res), fname      # срок мерится (реестр цел), выключатели — нет
        assert res['off_first_seen'] == {'k#v': '2026-11-01'}
        assert any('сторож выключателей не работает' in x for x in RG.details(res)), fname
        msgs, st = RG.plan_alerts(res, {}, NOW, CFG)
        msgs, _ = RG.plan_alerts(res, st, NOW + datetime.timedelta(minutes=61), CFG)
        assert len(msgs) == 1 and 'сторож выключателей не работает' in msgs[0][0], msgs
    # отрицательный контроль: целый сторож (порог есть) — прежняя строка; находка («НОВЫЙ выключатель») — счётчик, а не поломка
    ok = RG.evaluate(world(files={'a.json': {'enabled': False}, 'b.json': {'x': True, 'y': False}}), CFG, {}, NOW, TODAY, no_journal)
    assert ok['switch_error'] is None and ok['line'].startswith('правила: просрочено 0, вне реестра: новых'), ok['line']
    # журнал есть, но не читается (не UTF-8) → «?» и причина, а не «0 ждущих» и не падение
    bad = os.path.join(tempfile.mkdtemp(prefix='rgj-'), 'journal.jsonl')
    open(bad, 'wb').write(b'\xff\xfe\x00\xd8 not utf8\n')
    r = RG.evaluate(world(), CFG, {}, NOW, TODAY, bad)
    assert r['unreviewed'] is None and r['journal']['error'] and 'без разбора ?,' in r['line'], r['journal']
    assert any('журнал сообщений владельца не читается' in x for x in RG.details(r))
    # у самого стража нет файла настроек → громкое падение с текстом (SystemExit со строкой), не тихий «0»
    try:
        RG.load_config(os.path.join(tempfile.mkdtemp(prefix='rgc-'), 'нет.json'))
    except SystemExit as e:
        assert 'нет файла настроек' in str(e), e
    else:
        raise AssertionError('load_config без файла обязан падать с текстом')


def test_unreadable_registry_is_reported_not_counted_as_new_switches():
    """T-175 fix (Fable 27 (б)): реестра нет / он битый / не того вида → «реестр не читается», а не «новых N» (без реестра ВСЕ выключатели «новые» — ложная тревога другой природы)."""
    no_journal = os.path.join(tempfile.mkdtemp(prefix='rgm-'), 'нет.jsonl')
    healthy = RG.evaluate(world(files={'a.json': {'enabled': False}, 'b.json': {'x': True, 'y': False}}), CFG, {}, NOW, TODAY, no_journal)
    assert healthy['registry_error'] is None and 'реестр не читается' not in healthy['line'], healthy['line']       # отрицательный контроль: целый реестр — прежняя строка
    for how, body, why in (('нет файла', None, 'файла нет'), ('битый JSON', '{не json', 'не JSON'), ('массив', '[]', 'не словарь'),
                           ('нет rules', '{"groups": {}}', 'нет списка rules'), ('нет groups', '{"rules": []}', 'нет словаря groups')):
        d = world(files={'a.json': {'enabled': False}, 'b.json': {'x': True, 'y': False}})
        p = os.path.join(d, RULES, 'rule-registry.json')
        if body is None:
            os.remove(p)
        else:
            open(p, 'w', encoding='utf-8').write(body)
        res = RG.evaluate(d, CFG, {'off_first_seen': {'k#v': '2026-11-01'}}, NOW, TODAY, no_journal)
        assert res['registry_error'] and why in res['registry_error'], (how, res['registry_error'])
        assert res['line'].startswith('правила: реестр не читается (') and 'новых' not in res['line'] and 'просрочено ?' in res['line'], (how, res['line'])
        assert res['overdue'] is None and res['outside'] is None and res['off_remove'] is None and not RG.is_clean(res), how
        assert res['off_first_seen'] == {'k#v': '2026-11-01'}, 'сломанный реестр не стирает счёт «выключен дольше N суток»'
        assert any('реестр правил не читается' in x for x in RG.details(res)), how
    # тревога: сломанный реестр дольше alert_after_min → Telegram со строкой и причиной
    st0 = {}
    msgs, st0 = RG.plan_alerts(res, st0, NOW, CFG)
    assert msgs == [] and 'registry' in st0['since']                                                                 # ещё < 60 мин
    msgs, _ = RG.plan_alerts(res, st0, NOW + datetime.timedelta(minutes=61), CFG)
    assert len(msgs) == 1 and 'реестр не читается' in msgs[0][0] and 'alert:registry' in msgs[0][1], msgs
    ok = RG.evaluate(world(), CFG, {}, NOW, TODAY, no_journal)                                                        # починили — отметка уходит
    _, st1 = RG.plan_alerts(ok, st0, NOW + datetime.timedelta(minutes=70), CFG)
    assert 'registry' not in st1['since']
    # --check на сломанном реестре: rc=1, строка первой
    d = world()
    os.remove(os.path.join(d, RULES, 'rule-registry.json'))
    assert RG.main(['--check', '--root', d, '--state-dir', os.path.join(tempfile.mkdtemp(prefix='rgs-'), 'st'), '--journal', no_journal]) == 1


def make_runs(bypass_skus, plain_skus):
    """Папка синтетических прогонов покраски: у `bypass_skus` в run_all.json круг стартовал с обходом проверки входа (origin.bypass, как пишет paint_run_all), у `plain_skus` — без."""
    d = tempfile.mkdtemp(prefix='rgr-')
    for sku, byp in [(s, True) for s in bypass_skus] + [(s, False) for s in plain_skus]:
        os.makedirs(os.path.join(d, sku))
        log = {'stages': []}
        if byp:
            log['origin'] = {'bypass': {'reason': 'проба на старой форме', 'items': ['камера 04'], 'reasons': ['камера 04 не пройдена']}}
        json.dump(log, open(os.path.join(d, sku, 'run_all.json'), 'w', encoding='utf-8'), ensure_ascii=False)
    return d


def test_line_counts_runs_with_bypass_zero_then_n_and_control():
    """T-175 хвост (Fable proverka-t175-10 § 3): последнее поле строки «кругов с обходом: N» — из журналов прогонов; 0 → N на синтетике; −контроль: убрали обход — число падает; не мерится — «?», не «0»."""
    no_journal = os.path.join(tempfile.mkdtemp(prefix='rgm-'), 'нет.jsonl')
    d = world()
    r0 = RG.evaluate(d, CFG, {}, NOW, TODAY, no_journal, [make_runs([], ['p1', 'p2'])])
    assert r0['bypass_runs'] == 0 and r0['bypass_error'] is None and r0['line'].endswith(', кругов с обходом: 0'), r0['line']
    runs = make_runs(['b1', 'b2'], ['p1'])
    r2 = RG.evaluate(d, CFG, {}, NOW, TODAY, no_journal, [runs])
    assert r2['bypass_runs'] == 2 and r2['line'].endswith(', кругов с обходом: 2'), r2['line']
    assert r2['line'].startswith('правила: просрочено 0, вне реестра: новых 0 (старый долг 2), сообщений владельца без разбора ?, выключателей на удаление 0, '), r2['line']    # прежние поля на месте, порядок прежний
    assert RG.is_clean(r2) == RG.is_clean(r0), 'обходы — на виду, но в «четыре нуля» и --check не входят'
    # −контроль: у b2 убрали обход → число падает до 1 (счёт идёт по файлам, не «всегда N»)
    json.dump({'stages': []}, open(os.path.join(runs, 'b2', 'run_all.json'), 'w'))
    assert RG.evaluate(d, CFG, {}, NOW, TODAY, no_journal, [runs])['bypass_runs'] == 1
    # две папки прогонов — складываются
    assert RG.evaluate(d, CFG, {}, NOW, TODAY, no_journal, [runs, make_runs(['c1', 'c2', 'c3'], [])])['bypass_runs'] == 4
    # не мерится — «?» и причина, не «0»: папки не заданы (настройки по умолчанию пусты), папки нет, пустое значение
    for dirs, why in ((None, 'не заданы'), ([], 'не заданы'), ([os.path.join(tempfile.mkdtemp(prefix='rgr-'), 'нет-такой')], 'нет ни одной папки')):
        r = RG.evaluate(d, dict(CFG, bypass_runs_dirs=[]), {}, NOW, TODAY, no_journal, dirs)     # настройки с пустым списком: dirs=None → «не заданы» независимо от боевого списка
        assert r['bypass_runs'] is None and why in r['bypass_error'] and r['line'].endswith(', кругов с обходом: ?'), (dirs, r['line'])
        assert any('кругов с обходом не мерится' in x and why in x for x in RG.details(r)), dirs
    # поле стоит последним и в двух «сломанных» вариантах строки
    bad_reg = world()
    os.remove(os.path.join(bad_reg, RULES, 'rule-registry.json'))
    assert RG.evaluate(bad_reg, CFG, {}, NOW, TODAY, no_journal, [make_runs(['b1'], [])])['line'].endswith(', кругов с обходом: 1')
    bad_sw = world(files={'a.json': {'enabled': False}})
    os.remove(os.path.join(bad_sw, RULES, 'switch-guard-threshold.json'))
    r = RG.evaluate(bad_sw, CFG, {}, NOW, TODAY, no_journal, [make_runs(['b1', 'b2'], [])])
    assert r['switch_error'] and r['line'].endswith(', кругов с обходом: 2'), r['line']


def test_bypass_count_is_the_one_from_paint_stops_not_a_copy():
    """Один счёт на сводку остановок и страж: подменили `paint_stops.count_bypass_runs` — страж показал подмену (значит, своего счёта у стража нет); сводка и страж согласны на одних и тех же прогонах."""
    import paint_stops as PST  # noqa: E402
    runs = make_runs(['b1', 'b2', 'b3'], ['p1'])
    n, err = RG.bypass_runs([runs])
    S = PST.summarize(PST.collect([runs], PST.load_reasons()), PST.load_reasons())
    assert err is None and n == 3 and S['bypass_runs'] == 3, (n, S['bypass_runs'])
    real = PST.count_bypass_runs
    try:
        PST.count_bypass_runs = lambda recs: 99
        assert RG.bypass_runs([runs]) == (99, None)
    finally:
        PST.count_bypass_runs = real


def test_cli_runs_key_prints_field_and_notify_writes_it_to_line_file():
    import contextlib
    import io
    no_journal = os.path.join(tempfile.mkdtemp(prefix='rgm-'), 'нет.jsonl')
    runs = make_runs(['b1', 'b2'], ['p1'])
    st = os.path.join(tempfile.mkdtemp(prefix='rgs-'), 'st')
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = RG.main(['--notify', '--root', world(), '--state-dir', st, '--journal', no_journal, '--runs', runs], sender=lambda text: 0)
    first = buf.getvalue().splitlines()[0]
    assert rc == 0 and first.endswith(', кругов с обходом: 2'), first
    assert open(os.path.join(st, 'line.txt'), encoding='utf-8').read().strip() == first
    rep = json.load(open(os.path.join(st, 'report.json'), encoding='utf-8'))
    assert rep['bypass_runs'] == 2 and rep['bypass_error'] is None
    # в настройках ключ есть и это список (директор заполнит путями прогонов); пустой — поле «?», страж не падает
    assert isinstance(CFG.get('bypass_runs_dirs'), list), CFG.get('bypass_runs_dirs')


if __name__ == '__main__':
    n = 0
    for k, v in sorted(globals().items()):
        if k.startswith('test_') and callable(v):
            v()
            n += 1
    print('OK: test_rules_guard %d проверок' % n)
