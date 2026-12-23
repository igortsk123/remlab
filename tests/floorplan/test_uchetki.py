"""T-20261130-uchetki-perebor: перебор учёток Claude по запасу лимита (tools/floorplan/uchetki.py, правила rules/uchetki.json).
Модель НЕ зовётся: вместо claude и счётчика — поддельные программы/ssh. Выбор по запасу, пропуск неответившей, переход при отказе по лимиту,
все пусты → причина и пауза, ворота /try по лучшей, запись «какая учётка», сквозной путь через opus_agent.one."""
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

FP = Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'
sys.path.insert(0, str(FP))
import opus_agent as AG  # noqa: E402
import try_etazhi as te  # noqa: E402
import uchetki as U  # noqa: E402

NOW = 1_800_000_000.0
FUT = int(NOW) + 3600
FUT2 = int(NOW) + 7200


def rules(names=('pak', 'alg', 'com', 'rou'), **kw):
    r = {'porog': {'pyat_chasov': 100, 'nedelya': 100, 'predpochtenie_pyat_chasov': 100, 'predpochtenie_nedelya': 100}, 'tajmaut_schetchika_s': 5,
         'uchetki': [{'name': n, 'enabled': True, 'host': 'u@h-%s' % n, 'home': '/home/u', 'cwd': '/home/u/cwd', 'claude': '/home/u/.local/bin/claude',
                      'limit': '/home/u/.local/bin/limit-tekst'} for n in names]}
    r.update(kw)
    return r


def host_of(cmd):
    return next(c.split('@')[1][2:] if c.startswith('u@h-') else None for c in cmd if c.startswith('u@h-'))


class Fake:
    """Подмена subprocess.run: счётчики по именам, ответы claude по режимам, журнал вызовов."""

    def __init__(self, nums, claude=None):
        self.nums, self.claude, self.calls = nums, claude or {}, []

    def __call__(self, cmd, **kw):
        h = host_of(cmd)
        if cmd[-1].endswith('--chisla'):
            v = self.nums[h]
            if isinstance(v, Exception):
                raise v
            if isinstance(v, str):
                return SimpleNamespace(returncode=0, stdout=v, stderr='')
            return SimpleNamespace(returncode=0, stdout='%d %d %d %d\n' % v, stderr='')
        self.calls.append((h, cmd, kw.get('input')))
        return self.claude[h]() if callable(self.claude.get(h)) else self.claude[h]


def ok_out(text='ANS'):
    return SimpleNamespace(returncode=0, stderr='', stdout='\n'.join(json.dumps(e, ensure_ascii=False) for e in (
        {'type': 'system', 'subtype': 'init', 'apiKeySource': 'none'},
        {'type': 'rate_limit_event', 'rate_limit_info': {'status': 'allowed'}},
        {'type': 'result', 'is_error': False, 'result': text, 'stop_reason': 'end_turn', 'usage': {}})) + '\n')


def limit_event_out():
    return SimpleNamespace(returncode=1, stderr='', stdout='\n'.join(json.dumps(e) for e in (
        {'type': 'rate_limit_event', 'rate_limit_info': {'status': 'rejected', 'resetsAt': FUT, 'rateLimitType': 'five_hour'}},
        {'type': 'result', 'is_error': True, 'result': 'x'})) + '\n')


@pytest.fixture(autouse=True)
def jr(tmp_path, monkeypatch):
    monkeypatch.setenv('UCHETKI_LOG', str(tmp_path / 'zhurnal.jsonl'))
    monkeypatch.setenv('TRIAL_TREVOGA_FILE', str(tmp_path / 'trevogi.log'))     # тревога о входе — в файл, окно директора не трогаем
    monkeypatch.setenv('TRIAL_TREVOGA_OKNO', '0')
    for k in ('UCHETKI_FIVE_MAX', 'UCHETKI_WEEK_MAX', 'UCHETKI_RULES'):
        monkeypatch.delenv(k, raising=False)
    return tmp_path / 'zhurnal.jsonl'


def pick(nums, **kw):
    return U.pick(kw.pop('rules', None) or rules(tuple(nums)), env={}, run=Fake(nums), now=NOW)


# ── выбор по запасу ─────────────────────────────────────────────────────────────────────────────────

def test_best_is_least_five_hour_then_week():
    r = pick({'pak': (40, FUT, 10, FUT2), 'alg': (10, FUT, 50, FUT2), 'com': (10, FUT, 30, FUT2), 'rou': (60, FUT, 5, FUT2)})
    assert r['order'] == ['com', 'alg', 'pak', 'rou'] and r['best']['name'] == 'com'          # 5 ч меньше — первая; равно — меньше неделя
    assert not r['blocked'] and r['skipped'] == {}


def test_tie_keeps_file_order():
    r = pick({'pak': (10, FUT, 30, FUT2), 'alg': (10, FUT, 30, FUT2), 'com': (90, FUT, 1, FUT2), 'rou': (99, FUT, 1, FUT2)})
    assert r['order'][:2] == ['pak', 'alg']


def test_exhausted_five_hour_or_week_not_taken():
    r = pick({'pak': (100, FUT, 10, FUT2), 'alg': (5, FUT, 100, FUT2), 'com': (99, FUT, 99, FUT2), 'rou': (100, FUT, 100, FUT2)})
    assert r['order'] == ['com'] and r['best']['name'] == 'com'
    assert '5 часов 100' in r['skipped']['pak'] and 'неделя 100' in r['skipped']['alg'] and 'rou' in r['skipped']


def test_passed_reset_counts_as_zero():
    r = pick({'pak': (100, int(NOW) - 5, 10, FUT2), 'alg': (50, FUT, 10, FUT2), 'com': (60, FUT, 10, FUT2), 'rou': (70, FUT, 10, FUT2)})
    assert r['order'][0] == 'pak' and r['best']['p5'] == 0                                       # окно pak сбросилось — запас полный


def test_unanswered_account_skipped_with_reason():
    r = pick({'pak': subprocess.TimeoutExpired('ssh', 5), 'alg': 'мусор', 'com': (20, FUT, 20, FUT2), 'rou': OSError('нет ssh')})
    assert r['order'] == ['com']
    assert 'не ответил' in r['skipped']['pak'] and 'ответил не' in r['skipped']['alg'] and 'не запустился' in r['skipped']['rou']


def test_guard_preference_puts_accounts_passing_both_guards_first():
    nums = {'a': (2, FUT, 86, FUT2), 'b': (89, FUT, 44, FUT2), 'c': (50, FUT, 40, FUT2)}       # a: неделя выше 60 (страж недели), b: 5 ч выше 70 (пауза), c проходит оба
    rl = rules(('a', 'b', 'c'))
    rl['porog'].update(predpochtenie_pyat_chasov=70, predpochtenie_nedelya=60)
    r = U.pick(rl, env={}, run=Fake(nums), now=NOW)
    assert r['order'] == ['c', 'a', 'b']                                                         # c — хотя у a 5 ч меньше: страж opus_agent на a остановил бы пачку
    r = U.pick(rules(('a', 'b', 'c')), env={}, run=Fake(nums), now=NOW)
    assert r['order'] == ['a', 'c', 'b']                                                         # предпочтение 100/100 = выключено: чистое «5 часов, потом неделя»


def test_vse_vyshe_predpochteniya_nedeli_berutsya_do_poroga_a_ne_otkaz():
    rl = rules(('a', 'b', 'c'))
    rl['porog'].update(nedelya=97, predpochtenie_pyat_chasov=70, predpochtenie_nedelya=60)    # свободнее 60 % нет ни одной
    nums = {'a': (10, FUT, 96, FUT2), 'b': (5, FUT, 97, FUT2), 'c': (20, FUT, 60, FUT2)}
    r = U.pick(rl, env={}, run=Fake(nums), now=NOW)
    assert r['order'] == ['a', 'c'] and r['best']['name'] == 'a' and not r['blocked']
    assert 'неделя 97' in r['skipped']['b']


def test_disabled_account_never_asked():
    rl = rules(('a', 'b'))
    rl['uchetki'][0]['enabled'] = False
    f = Fake({'b': (10, FUT, 10, FUT2)})                                                         # у a счётчика в подмене нет: спросили бы — KeyError
    r = U.pick(rl, env={}, run=f, now=NOW)
    assert r['order'] == ['b'] and 'a' not in r['zapasy']


def test_env_thresholds_override_and_bad_value_says_so():
    r = U.pick(rules(('a', 'b')), env={'UCHETKI_FIVE_MAX': '80'}, run=Fake({'a': (85, FUT, 1, FUT2), 'b': (79, FUT, 1, FUT2)}), now=NOW)
    assert r['order'] == ['b'] and '≥ 80' in r['skipped']['a']
    with pytest.raises(U.NoAccount, match='UCHETKI_WEEK_MAX'):
        U.pick(rules(('a',)), env={'UCHETKI_WEEK_MAX': 'много'}, run=Fake({'a': (1, FUT, 1, FUT2)}), now=NOW)


def test_all_empty_gives_nearest_reset_for_pause():
    r = pick({'pak': (100, FUT2, 10, FUT2), 'alg': (100, FUT, 10, FUT2), 'com': (5, FUT, 100, FUT2 + 9999), 'rou': (100, FUT2, 1, FUT2)})
    assert r['blocked'] and r['order'] == [] and r['best']['name'] == 'alg'                      # alg откроется раньше всех (сброс 5 ч — FUT)
    n = U.best_numbers(rules(('pak', 'alg', 'com', 'rou')), env={}, run=Fake({'pak': (100, FUT2, 10, FUT2), 'alg': (100, FUT, 10, FUT2), 'com': (5, FUT, 100, FUT2 + 9999),
                                                                              'rou': (100, FUT2, 1, FUT2)}), now=NOW)
    assert n == (100, FUT, 10, FUT2)                                                             # потребитель увидит 100 % и сброс FUT → пауза до него


def test_none_answered_is_error_not_silence():
    f = Fake({n: OSError('нет') for n in ('pak', 'alg')})
    with pytest.raises(ValueError, match='ни одна учётка не ответила'):
        U.best_numbers(rules(('pak', 'alg')), env={}, run=f, now=NOW)


def test_repo_rules_file_is_valid_and_has_four_accounts():
    r = U.load_rules()
    assert [a['name'] for a in r['uchetki']] == ['pakardev', 'algor', 'common', 'router']
    assert U.thresholds(r, {}) == (100, 97, 70, 97)       # неделя 97 — правило владельца «≥ 97 % — пусто», как в снимке чтения (T-20261204-20); предпочтение = пороги стражей opus_agent (FIVE_PAUSE, WEEK_STOP)
    import importlib.util                                                                       # свежая копия: try_komment.main() в соседнем тесте двигает oa.WEEK_STOP у общего модуля
    sp = importlib.util.spec_from_file_location('opus_agent_fresh_uchetki', FP / 'opus_agent.py')
    fresh = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(fresh)
    assert (U.thresholds(r, {})[2], U.thresholds(r, {})[3]) == (fresh.FIVE_PAUSE, fresh.WEEK_STOP)
    assert all(a['limit'].endswith('limit-tekst') and a['claude'].endswith('/claude') for a in r['uchetki'])
    assert [a['name'] for a in U.enabled(r)] == ['pakardev', 'algor', 'common', 'router']


def test_bad_rules_file_says_so(tmp_path):
    p = tmp_path / 'r.json'
    p.write_text('{"uchetki": [{"name": "a", "claude": "x"}]}')
    with pytest.raises(U.NoAccount, match='limit'):
        U.load_rules(str(p))
    with pytest.raises(U.NoAccount, match='не читается'):
        U.load_rules(str(tmp_path / 'net.json'))


# ── вызов с переходом ───────────────────────────────────────────────────────────────────────────────

def test_limit_event_goes_to_next_account():
    f = Fake({'a': (1, FUT, 1, FUT2), 'b': (2, FUT, 1, FUT2), 'c': (3, FUT, 1, FUT2)}, {'a': limit_event_out, 'b': lambda: ok_out('ОТВЕТ-B'), 'c': ok_out})
    rc, out, _ = U.run_claude(['-p', '--model', 'm'], 'ВХОД', rules(('a', 'b', 'c')), env={}, run=f, now=NOW)
    assert rc == 0 and [c[0] for c in f.calls] == ['a', 'b'] and 'ОТВЕТ-B' in out             # c не трогали: b ответила
    assert all(c[2] == 'ВХОД' for c in f.calls)                                                  # тот же вход на каждой попытке
    ev = json.loads(out.strip().splitlines()[-1])
    assert ev['type'] == 'uchetka' and ev['uchetka'] == 'b' and [t['itog'] for t in ev['popytki']] == ['limit', 'ok']
    assert set(ev['zapasy']) == {'a', 'b', 'c'}


def test_limit_text_on_stderr_and_result_error_go_to_next():
    stderr_limit = SimpleNamespace(returncode=1, stdout='', stderr='Claude AI usage limit reached|1796295600')
    text_limit = SimpleNamespace(returncode=1, stderr='', stdout=json.dumps({'type': 'result', 'is_error': True, 'result': 'You have hit your usage limit. It will reset at 5pm'}) + '\n')
    f = Fake({n: (1, FUT, 1, FUT2) for n in 'abc'}, {'a': stderr_limit, 'b': text_limit, 'c': ok_out})
    rc, out, _ = U.run_claude(['-p'], 'x', rules(('a', 'b', 'c')), env={}, run=f, now=NOW)
    assert rc == 0 and [c[0] for c in f.calls] == ['a', 'b', 'c']


def test_ssh_transport_failure_and_plain_failure_both_go_to_next():
    down = SimpleNamespace(returncode=255, stdout='', stderr='ssh: connect to host: Connection refused')
    f = Fake({'a': (1, FUT, 1, FUT2), 'b': (2, FUT, 1, FUT2)}, {'a': down, 'b': ok_out})
    rc, out, _ = U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f, now=NOW)
    assert rc == 0 and [c[0] for c in f.calls] == ['a', 'b']
    crash = SimpleNamespace(returncode=7, stdout='', stderr='boom')
    f = Fake({'a': (1, FUT, 1, FUT2), 'b': (2, FUT, 1, FUT2)}, {'a': crash, 'b': ok_out})
    rc, out, err = U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f, now=NOW)
    assert rc == 0 and [c[0] for c in f.calls] == ['a', 'b']                                      # владелец TG 4826: ЛЮБАЯ ошибка — на другую учётку (раньше прочий сбой отдавался потребителю)


def test_all_accounts_hit_limit_returns_limit_to_consumer():
    f = Fake({'a': (1, FUT, 1, FUT2), 'b': (2, FUT, 1, FUT2)}, {'a': limit_event_out, 'b': limit_event_out})
    rc, out, _ = U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f, now=NOW)
    assert rc == 1 and [c[0] for c in f.calls] == ['a', 'b']
    assert AG.limit_hit(AG.parse_stream(out))                                                   # потребитель увидит лимит и остановит пачку, как раньше


def test_no_stock_anywhere_is_explicit_limit_result_without_calling_model():
    f = Fake({'a': (100, FUT, 5, FUT2), 'b': (100, FUT, 6, FUT2)}, {})
    rc, out, _ = U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f, now=NOW)
    assert rc == 1 and f.calls == []                                                             # ни одного вызова claude
    parsed = AG.parse_stream(out)
    assert 'ни у одной учётки нет запаса' in parsed['result']['result'] and AG.limit_hit(parsed)
    assert parsed['uchetka']['uchetka'] is None


# ── просроченный вход учётки (владелец TG 8103) ─────────────────────────────────────────────────────

def vhod_out(text='Your login reached its time limit. Please run /login'):
    return SimpleNamespace(returncode=1, stderr='', stdout=json.dumps({'type': 'result', 'is_error': True, 'result': text}) + '\n')


NUMS3 = {n: (1, FUT, 1, FUT2) for n in 'abc'}


def test_expired_login_marks_account_alarms_director_and_goes_to_next(jr, tmp_path):
    f = Fake(NUMS3, {'a': vhod_out, 'b': lambda: ok_out('ОТВЕТ-B'), 'c': ok_out})
    rc, out, _ = U.run_claude(['-p'], 'ВХОД', rules(('a', 'b', 'c')), env={}, run=f, now=NOW)
    assert rc == 0 and [c[0] for c in f.calls] == ['a', 'b'] and 'ОТВЕТ-B' in out                # не упало заданием: b ответила
    ev = json.loads(out.strip().splitlines()[-1])
    assert [t['itog'] for t in ev['popytki']] == ['vhod', 'ok'] and ev['popytki'][0]['trevoga'] is True
    assert 'a' in U.vhod_marked(rules(), NOW + 1) and 'b' not in U.vhod_marked(rules(), NOW + 1)
    assert 'учётка a: вход просрочен' in (tmp_path / 'trevogi.log').read_text(encoding='utf-8')   # строка директору
    assert '"vhod"' in jr.read_text(encoding='utf-8')                                             # и строка журнала выбора


def test_failed_to_authenticate_on_stderr_is_expired_login_too():
    dead = SimpleNamespace(returncode=1, stdout='', stderr='Error: Failed to authenticate. API Error: 401')
    f = Fake({n: (1, FUT, 1, FUT2) for n in 'ab'}, {'a': dead, 'b': ok_out})
    rc, out, _ = U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f, now=NOW)
    assert rc == 0 and [c[0] for c in f.calls] == ['a', 'b'] and 'a' in U.vhod_marked(rules(), NOW + 1)


def test_marked_account_is_skipped_until_ttl_then_tried_again_and_cleared_on_success(tmp_path):
    f = Fake(NUMS3, {'a': vhod_out, 'b': ok_out, 'c': ok_out})
    U.run_claude(['-p'], 'x', rules(('a', 'b', 'c')), env={}, run=f, now=NOW)
    f2 = Fake(NUMS3, {'a': ok_out, 'b': ok_out, 'c': ok_out})
    U.run_claude(['-p'], 'x', rules(('a', 'b', 'c')), env={}, run=f2, now=NOW + 60)
    assert [c[0] for c in f2.calls] == ['b']                                                      # a помечена — вызов с неё не начинается
    assert U.pick(rules(('a', 'b', 'c')), env={}, run=Fake(NUMS3), now=NOW + 60)['skipped']['a'].startswith('вход просрочен')
    f3 = Fake(NUMS3, {'a': ok_out, 'b': ok_out, 'c': ok_out})
    U.run_claude(['-p'], 'x', rules(('a', 'b', 'c')), env={}, run=f3, now=NOW + 3600)            # срок вышел
    assert [c[0] for c in f3.calls] == ['a'] and U.vhod_marked(rules(), NOW + 3601) == {}         # a ответила — пометка снята


def test_alarm_not_repeated_within_hour_for_same_account(tmp_path):
    for dt in (0, 1900, 3800):                                                                    # пометка истекает через 30 мин, тревога — раз в час
        f = Fake(NUMS3, {'a': vhod_out, 'b': ok_out, 'c': ok_out})
        U.run_claude(['-p'], 'x', rules(('a', 'b', 'c')), env={}, run=f, now=NOW + dt)
    lines = (tmp_path / 'trevogi.log').read_text(encoding='utf-8').splitlines()
    assert len(lines) == 2 and all('учётка a: вход просрочен' in s for s in lines)               # в 0 и в 3800, но не в 1900


def test_all_logins_expired_is_clear_refusal_not_crash(tmp_path):
    f = Fake({n: (1, FUT, 1, FUT2) for n in 'ab'}, {'a': vhod_out, 'b': lambda: vhod_out('Failed to authenticate')})
    rc, out, err = U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f, now=NOW)
    assert rc == 1 and [c[0] for c in f.calls] == ['a', 'b']
    why = U.otvet_net_uchetki(out)                                                                # тот же признак «учётки нет»: /try уйдёт на шлюз
    assert why and 'вход просрочен у учёток: a, b' in why and 'нужен новый вход' in why
    assert len((tmp_path / 'trevogi.log').read_text(encoding='utf-8').splitlines()) == 2          # по строке на каждую учётку
    f2 = Fake({n: (1, FUT, 1, FUT2) for n in 'ab'}, {})
    rc, out, _ = U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f2, now=NOW + 5)       # следующий вызов — без звонков на мёртвые учётки
    assert rc == 1 and f2.calls == [] and 'вход просрочен' in out


def test_agent_parses_expired_login_text():
    assert AG.vhod_prosrochen(AG.parse_stream(vhod_out().stdout))
    assert AG.vhod_prosrochen(AG.parse_stream(''), 'Failed to authenticate')
    assert not AG.vhod_prosrochen(AG.parse_stream(ok_out('Failed to authenticate — так называется ошибка').stdout))   # обычный ответ не трогаем
    assert not AG.vhod_prosrochen(AG.parse_stream(limit_event_out().stdout))


def test_remote_command_clean_env_empty_cwd_and_quoting():
    a = rules(('a',))['uchetki'][0]
    cmd = U.claude_cmd(a, ['-p', '--system-prompt', "You're a 'helper'"], {'CLAUDE_CODE_MAX_OUTPUT_TOKENS': '32000', 'ANTHROPIC_API_KEY': 'секрет'})
    assert cmd[:3] == ['ssh', '-o', 'BatchMode=yes'] and cmd[-2] == 'u@h-a'
    s = cmd[-1]
    assert 'cd /home/u/cwd && exec env -i HOME=/home/u USER=u LOGNAME=u' in s and 'CLAUDE_CODE_MAX_OUTPUT_TOKENS=32000' in s
    assert 'секрет' not in ' '.join(cmd) and 'ANTHROPIC' not in s                                  # ключи окружения на другую машину не едут
    assert s.endswith("/home/u/.local/bin/claude -p --system-prompt 'You'\"'\"'re a '\"'\"'helper'\"'\"''")
    loc = {'name': 'pak', 'host': None, 'claude': '/x/claude', 'limit': '/x/limit'}
    assert U.claude_cmd(loc, ['-p']) == ['/x/claude', '-p'] and U.limit_cmd(loc) == ['/x/limit', '--chisla']


def test_remote_command_goes_through_po_ssh_wrapper_when_set():
    """Ответ 125 п.3: у учёток с `obertka` (common, router) claude идёт через claude-po-ssh.sh (обрыв ssh гасит claude там); у остальных — как было."""
    a = dict(rules(('a',))['uchetki'][0], obertka='/home/u/.local/bin/claude-po-ssh.sh')
    s = U.claude_cmd(a, ['-p', 'x y'], {})[-1]
    assert ' exec env -i HOME=/home/u ' in s and s.endswith(" /home/u/.local/bin/claude-po-ssh.sh /home/u/.local/bin/claude -p 'x y'")
    plain = U.claude_cmd(rules(('a',))['uchetki'][0], ['-p'], {})[-1]
    assert 'po-ssh' not in plain and plain.endswith(' /home/u/.local/bin/claude -p')


def test_repo_rules_wrapper_on_common_and_router_only():
    rl = U.load_rules(FP / 'rules' / 'uchetki.json')
    got = {a['name']: a.get('obertka') for a in rl['uchetki']}
    assert got['common'] == got['router'] == '/home/common/.local/bin/claude-po-ssh.sh'
    assert got['pakardev'] is None and got['algor'] is None                                    # локальная и algor — без обёртки (на algor её нет)
    for n in ('common', 'router'):                                                              # и в итоговой команде она стоит между env -i и claude
        a = next(x for x in rl['uchetki'] if x['name'] == n)
        assert U.claude_cmd(a, ['-p'], {})[-1].endswith(' /home/common/.local/bin/claude-po-ssh.sh /home/common/.local/bin/claude -p')


def test_soft_preference_follows_guard_threshold_from_env():
    """Предпочтение 5 ч = порог стража этого прогона (/try кладёт OPUS_AGENT_FIVE_PAUSE = порог ворот): при 100 учётка с 5 ч 93 % идёт первой (проходит оба порога), при 70 из файла — нет."""
    rl = rules(('a', 'b'), porog={'pyat_chasov': 100, 'nedelya': 100, 'predpochtenie_pyat_chasov': 70, 'predpochtenie_nedelya': 60})
    nums = {'a': (93, FUT, 10, FUT2), 'b': (50, FUT, 70, FUT2)}       # a: 5 ч высоко, неделя низко; b: 5 ч низко, неделя выше 60
    assert U.thresholds(rl, {})[2] == 70 and U.thresholds(rl, {'OPUS_AGENT_FIVE_PAUSE': '100'})[2] == 100
    assert U.pick(rl, env={}, run=Fake(nums), now=NOW)['order'] == ['b', 'a']                        # оба не проходят свои пороги → по 5 ч: b
    assert U.pick(rl, env={'OPUS_AGENT_FIVE_PAUSE': '100'}, run=Fake(nums), now=NOW)['order'] == ['a', 'b']   # a проходит оба порога → первая
    with pytest.raises(U.NoAccount, match='OPUS_AGENT_FIVE_PAUSE'):
        U.thresholds(rl, {'OPUS_AGENT_FIVE_PAUSE': 'x'})


def test_journal_has_choice_and_no_request_text_or_keys(jr):
    f = Fake({'a': (1, FUT, 1, FUT2), 'b': (2, FUT, 1, FUT2)}, {'a': limit_event_out, 'b': ok_out})
    U.run_claude(['-p', '--system-prompt', 'СЕКРЕТНАЯ-ФРАЗА'], 'ТЕКСТ-ЗАПРОСА', rules(('a', 'b')), env={'ANTHROPIC_API_KEY': 'К-123'}, run=f, now=NOW)
    txt = jr.read_text(encoding='utf-8')
    row = json.loads(txt.splitlines()[-1])
    assert row['выбрана'] == 'b' and row['порядок'] == ['a', 'b'] and set(row['запасы']) == {'a', 'b'} and [t['itog'] for t in row['попытки']] == ['limit', 'ok']
    assert 'ТЕКСТ-ЗАПРОСА' not in txt and 'СЕКРЕТНАЯ-ФРАЗА' not in txt and 'К-123' not in txt


# ── ворота /try по лучшей учётке ────────────────────────────────────────────────────────────────────

def test_try_gate_uses_best_account(tmp_path):
    f = Fake({'a': (100, FUT, 10, FUT2), 'b': (30, FUT, 10, FUT2)})
    best = lambda: U.best_numbers(rules(('a', 'b')), env={}, run=f, now=NOW)                     # noqa: E731
    assert te.queue_busy(tmp_path, env={'TRIAL_ETAZHI_FIVE_PAUSE': '100'}, now=NOW, numbers=best) is None   # у a полно, у b запас: ворота открыты
    f2 = Fake({'a': (100, FUT, 10, FUT2), 'b': (100, FUT2, 10, FUT2)})
    best2 = lambda: U.best_numbers(rules(('a', 'b')), env={}, run=f2, now=NOW)                   # noqa: E731
    why = te.queue_busy(tmp_path, env={'TRIAL_ETAZHI_FIVE_PAUSE': '100'}, now=NOW, numbers=best2)
    assert why and 'пятичасовое окно 100' in why                                                 # пусто у всех — закрыто, как раньше
    f3 = Fake({'a': OSError('x'), 'b': OSError('y')})
    why = te.queue_busy(tmp_path, env={}, now=NOW, numbers=lambda: U.best_numbers(rules(('a', 'b')), env={}, run=f3, now=NOW))
    assert why and 'счётчик лимита недоступен' in why and 'ни одна учётка не ответила' in why   # без счётчика не гоним, причина видна


def test_try_limit_numbers_default_goes_through_uchetki(monkeypatch):
    monkeypatch.delenv('OPUS_AGENT_LIMIT_CMD', raising=False)
    monkeypatch.setattr(U, 'best_numbers', lambda *a, **k: (7, 8, 9, 10))
    assert te.limit_numbers() == (7, 8, 9, 10)                                                   # без env — перебор, не отдельная логика


# ── сквозной путь: opus_agent.one → обёртка → поддельные claude и счётчики ───────────────────────────

FAKE_CLAUDE = '''#!%s
import json, os, sys
d = os.path.dirname(os.path.abspath(__file__))
a = sys.argv[1:]
if a == ['--version']:
    print('2.1.332 (Claude Code)'); sys.exit(0)
sys.stdin.readline()
open(d + '/count', 'a').write('x\\n')
mode = open(d + '/mode').read().strip()
if mode == 'sleep':
    open(d + '/pid', 'w').write(str(os.getpid()))
    import time
    time.sleep(60)
print(json.dumps({'type': 'system', 'subtype': 'init', 'apiKeySource': 'none'}))
if mode == 'platezh':
    print(json.dumps({'type': 'result', 'is_error': True, 'result': "Claude Code can't use your Claude subscription, usually because a payment is past due. Update your payment method"})); sys.exit(1)
if mode == 'limit':
    print(json.dumps({'type': 'rate_limit_event', 'rate_limit_info': {'status': 'rejected', 'resetsAt': 1796295600, 'rateLimitType': 'five_hour'}}))
    print(json.dumps({'type': 'result', 'is_error': True, 'result': 'x'})); sys.exit(1)
print(json.dumps({'type': 'result', 'is_error': False, 'result': 'ОТВЕТ-' + os.path.basename(d), 'stop_reason': 'end_turn', 'total_cost_usd': 0.1,
                  'usage': {'input_tokens': 2, 'cache_creation_input_tokens': 574, 'output_tokens': 5}}))
'''


@pytest.fixture
def e2e(tmp_path, monkeypatch):
    accts = []
    for name, nums, mode in (('pak', '5 4102444800 30 4102444800', 'limit'), ('alg', '20 4102444800 30 4102444800', 'ok'), ('com', '90 4102444800 30 4102444800', 'ok')):
        d = tmp_path / name
        d.mkdir()
        c = d / 'claude'
        c.write_text(FAKE_CLAUDE % sys.executable)
        c.chmod(c.stat().st_mode | stat.S_IEXEC)
        (d / 'mode').write_text(mode)
        lim = d / 'limit'
        lim.write_text('#!/bin/sh\necho %s\n' % nums)
        lim.chmod(lim.stat().st_mode | stat.S_IEXEC)
        accts.append({'name': name, 'enabled': True, 'host': None, 'claude': str(c), 'limit': str(lim)})
    rp = tmp_path / 'uchetki.json'
    rp.write_text(json.dumps({'porog': {'pyat_chasov': 100, 'nedelya': 100, 'predpochtenie_pyat_chasov': 70, 'predpochtenie_nedelya': 60}, 'tajmaut_schetchika_s': 10, 'uchetki': accts}))
    monkeypatch.setenv('UCHETKI_RULES', str(rp))
    out = tmp_path / 'out'
    (out / 'vetka-a').mkdir(parents=True)
    monkeypatch.setattr(AG, 'CLAUDE', str(FP / 'uchetki_claude.py'))
    monkeypatch.setattr(AG, 'LIMIT_CMD', str(FP / 'uchetki_limit.py'))
    monkeypatch.setattr(AG, 'CWD', str(tmp_path / 'cwd-empty'))
    monkeypatch.setattr(AG, 'A', str(out / 'vetka-a'))
    monkeypatch.setattr(AG, 'OUT', str(out))
    monkeypatch.setitem(AG.STATE, 'fails', 0)
    monkeypatch.setitem(AG.STATE, 'version', '2.1.332')
    (tmp_path / 'cwd-empty').mkdir()
    return SimpleNamespace(tmp=tmp_path, out=out, rows=lambda: [json.loads(x) for x in (out / 'vetka-a' / 'calls.jsonl').read_text(encoding='utf-8').splitlines()])


def test_entry_scripts_are_executable():
    for n in ('uchetki_claude.py', 'uchetki_limit.py'):
        assert os.access(FP / n, os.X_OK) and (FP / n).read_text().startswith('#!/usr/bin/env python3')   # opus_agent запускает их как программу


def test_e2e_one_goes_best_then_next_on_limit_and_records_account(e2e):
    # лучшая по запасу — pak (5 %), но у неё лимит в вызове → сразу alg (20 %), com не трогаем
    assert AG.one('kazan-1__b', 'opus', 'PROMPT', b'\xff\xd8jpeg' * 20) is True
    assert (e2e.out / 'vetka-a/raw/opus/kazan-1__b.txt').read_text(encoding='utf-8') == 'ОТВЕТ-alg'
    r = e2e.rows()[0]
    assert r['ok'] and r['учётка'] == 'alg' and [t['itog'] for t in r['учётки_попытки']] == ['limit', 'ok']
    assert set(r['запасы_учёток']) == {'pak', 'alg', 'com'} and r['запасы_учёток']['com']['p5'] == 90
    assert not (e2e.tmp / 'com' / 'count').exists() and (e2e.tmp / 'pak' / 'count').exists() and (e2e.tmp / 'alg' / 'count').exists()
    jr = Path(os.environ['UCHETKI_LOG']).read_text(encoding='utf-8')
    assert 'PROMPT' not in jr


def test_e2e_preflight_records_account_and_stops_when_all_limited(e2e):
    p = AG.preflight(str(e2e.out))
    assert p['учётка'] == 'alg' and p['вход'] == 'подписка' and p['запасы_учёток']['alg']['p5'] == 20
    (e2e.tmp / 'alg' / 'mode').write_text('limit')
    (e2e.tmp / 'com' / 'mode').write_text('limit')
    assert AG.one('kazan-2__b', 'opus', 'PROMPT', b'\xff\xd8jpeg' * 20) is False             # лимит у всех — стоп пачки с причиной, как у одной учётки
    r = e2e.rows()[-1]
    assert r['stop'] and 'лимит подписки' in r['error'] and (e2e.out / 'STOP').exists()
    assert [t['itog'] for t in r['учётки_попытки']] == ['limit', 'limit', 'limit']


def test_e2e_child_dies_with_wrapper(e2e):
    """opus_agent по таймауту убивает обёртку: вызов claude на учётке не должен остаться жить (иначе дожёвывает подписку)."""
    import signal
    import time
    (e2e.tmp / 'pak' / 'mode').write_text('sleep')
    msg = json.dumps({'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'text', 'text': 'x'}]}}) + '\n'
    w = subprocess.Popen([str(FP / 'uchetki_claude.py'), '-p'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=dict(os.environ))
    w.stdin.write(msg)
    w.stdin.close()
    pidf = e2e.tmp / 'pak' / 'pid'
    for _ in range(100):
        if pidf.exists() and pidf.read_text():
            break
        time.sleep(0.1)
    child = int(pidf.read_text())
    os.kill(w.pid, signal.SIGKILL)
    w.wait()
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    os.kill(child, signal.SIGKILL)                                                               # не дожили — прибрать за собой и упасть
    raise AssertionError('claude на учётке остался жить после гибели обёртки')


def test_e2e_limit_script_prints_best_numbers(e2e):
    p = subprocess.run([str(FP / 'uchetki_limit.py'), '--chisla'], capture_output=True, text=True, env=dict(os.environ))
    assert p.returncode == 0 and p.stdout.split() == ['5', '4102444800', '30', '4102444800']
    assert AG.limit_numbers() == (5, 4102444800, 30, 4102444800)


# ── программы claude нет на месте (T-20261204-02: автообновление переустанавливает её на ходу) ──────

OTVET = json.dumps({'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'text', 'text': 'x'}]}}) + '\n'


@pytest.fixture
def pauzy(monkeypatch):
    """Паузы повтора не ждём, а записываем; на_паузе — что сделать во время паузы (вернуть программу на место)."""
    p = SimpleNamespace(spali=[], na_pauze=lambda n: None)

    def spat(sec):
        p.spali.append(sec)
        p.na_pauze(len(p.spali))
    monkeypatch.setattr(U, 'sleep', spat)
    return p


def otveta(out):
    return next((json.loads(x) for x in out.splitlines() if '"result"' in x and '"type": "result"' in x), None)


def slomat(prog: Path, kak: str):
    """Программа «не на месте» тремя способами, как при переустановке: нет файла, нет права, заглушка без интерпретатора. → как вернуть."""
    zhivaya = prog.read_text()
    if kak == 'net':
        prog.rename(prog.with_name('ubrana'))
        return lambda: prog.with_name('ubrana').rename(prog)
    if kak == 'prava':
        prog.chmod(0o644)
        return lambda: prog.chmod(0o755)
    prog.write_text('claude native binary not installed\n')

    def vernut():
        prog.write_text(zhivaya)
    return vernut


def test_repo_rules_say_how_long_to_wait_for_program():
    r = U.load_rules(str(FP / 'rules' / 'uchetki.json'))
    assert U.zapusk_porog(r) == (3, 5.0) and r['_zapusk']
    assert U.zapusk_porog({}) == (3, 5.0)                                                       # поля нет — те же числа
    with pytest.raises(U.NoAccount, match='zapusk'):
        U.zapusk_porog({'zapusk': {'povtorov': -1}})


@pytest.mark.parametrize('kak,tip', [('net', 'FileNotFoundError'), ('prava', 'PermissionError'), ('zaglushka', 'OSError')])
def test_program_absent_first_tries_then_same_account_succeeds(e2e, pauzy, jr, kak, tip):
    (e2e.tmp / 'pak' / 'mode').write_text('ok')
    vernut = slomat(e2e.tmp / 'pak' / 'claude', kak)
    pauzy.na_pauze = lambda n: vernut() if n == 2 else None                                     # две попытки программы нет, к третьей встала
    rc, out, _ = U.run_claude(['-p'], OTVET)
    assert rc == 0 and otveta(out)['result'] == 'ОТВЕТ-pak' and pauzy.spali == [5.0, 5.0]
    row = json.loads(jr.read_text(encoding='utf-8').splitlines()[-1])
    assert row['выбрана'] == 'pak' and row['попытки'][0]['ne_zapuskalas'] == 2 and row['попытки'][0]['oshibka'].startswith(tip)
    assert not (e2e.tmp / 'alg' / 'count').exists()                                             # дождались — чужой лимит не тратим


def test_program_absent_always_goes_to_second_account(e2e, pauzy, jr):
    (e2e.tmp / 'pak' / 'mode').write_text('ok')
    slomat(e2e.tmp / 'pak' / 'claude', 'net')
    rc, out, _ = U.run_claude(['-p'], OTVET)
    assert rc == 0 and otveta(out)['result'] == 'ОТВЕТ-alg' and pauzy.spali == [5.0] * 3
    row = json.loads(jr.read_text(encoding='utf-8').splitlines()[-1])
    assert row['выбрана'] == 'alg' and [t['itog'] for t in row['попытки']] == ['net_programmy', 'ok']
    assert row['попытки'][0]['zapuskov'] == 4 and 'FileNotFoundError' in row['попытки'][0]['oshibka']
    assert not (e2e.tmp / 'com' / 'count').exists()


def test_program_absent_everywhere_says_so_and_is_not_called_a_limit(e2e, pauzy, jr):
    for n in ('pak', 'alg', 'com'):
        slomat(e2e.tmp / n / 'claude', 'net')
    rc, out, err = U.run_claude(['-p'], OTVET)
    res = otveta(out)
    assert rc == 1 and res['is_error'] and res['result'] == err and 'не запустилась' in err and 'FileNotFoundError' in err
    assert all(n in err for n in ('pak', 'alg', 'com')) and not AG.LIMIT_RX.search(err) and not re.search(r'лимит|неделя|limit|quota|пауза', err, re.I)
    assert AG.parse_stream(out)['uchetka']['uchetka'] is None
    row = json.loads(jr.read_text(encoding='utf-8').splitlines()[-1])
    assert row['выбрана'] is None and row['ошибка'] == err


def test_program_own_failure_is_not_repeated(e2e, pauzy):
    c = e2e.tmp / 'pak' / 'claude'
    c.write_text('#!/bin/sh\necho x >> %s/count\nexit 127\n' % c.parent)                          # программа ЕСТЬ и сама вышла с ошибкой (локальная учётка)
    rc, _, _ = U.run_claude(['-p'], OTVET)
    assert rc == 0 and pauzy.spali == [] and (c.parent / 'count').read_text().split() == ['x']      # на той же учётке не повторяется (без пауз), вызов идёт на следующую
    assert (e2e.tmp / 'alg' / 'count').read_text().split() == ['x']


def test_remote_program_not_found_is_absent_too(pauzy):
    net = SimpleNamespace(returncode=127, stdout='', stderr='env: claude: No such file or directory')
    f = Fake({'a': (1, FUT, 1, FUT2), 'b': (2, FUT, 1, FUT2)}, {'a': net, 'b': ok_out})
    rc, out, _ = U.run_claude(['-p'], 'x', rules(('a', 'b'), zapusk={'povtorov': 1, 'pauza_s': 2}), env={}, run=f, now=NOW)
    ev = AG.parse_stream(out)['uchetka']
    assert rc == 0 and ev['uchetka'] == 'b' and [t['itog'] for t in ev['popytki']] == ['net_programmy', 'ok'] and 'rc=127' in ev['popytki'][0]['oshibka']
    assert pauzy.spali == [2.0] and [c[0] for c in f.calls] == ['a', 'a', 'b']


def test_version_call_survives_absent_program(e2e, pauzy, jr):
    slomat(e2e.tmp / 'pak' / 'claude', 'net')
    rc, out, _ = U.run_plain(['--version'])
    assert rc == 0 and out.startswith('2.1.332') and pauzy.spali == [5.0] * 3
    row = json.loads(jr.read_text(encoding='utf-8').splitlines()[-1])
    assert row['выбрана'] == 'alg' and row['попытки'][0]['itog'] == 'net_programmy'
    for n in ('alg', 'com'):
        slomat(e2e.tmp / n / 'claude', 'net')
    rc, _, err = U.run_plain(['--version'])
    assert rc == 1 and 'не запустилась' in err


def test_e2e_one_through_wrapper_with_absent_program(e2e):
    """Весь путь живого /try: opus_agent.one → обёртка отдельным процессом → программы лучшей учётки нет → ответ второй."""
    rp = Path(os.environ['UCHETKI_RULES'])
    rp.write_text(json.dumps(dict(json.loads(rp.read_text()), zapusk={'povtorov': 1, 'pauza_s': 0})))
    slomat(e2e.tmp / 'pak' / 'claude', 'net')
    assert AG.one('kazan-1__b', 'opus', 'PROMPT', b'\xff\xd8jpeg' * 20) is True
    r = e2e.rows()[0]
    assert r['учётка'] == 'alg' and [t['itog'] for t in r['учётки_попытки']] == ['net_programmy', 'ok']


def test_hvost_keeps_head_and_end_once():
    s = 'Traceback (most recent call last):\n' + 'x' * 5000 + '\nFileNotFoundError: нет claude'
    h = U.hvost(s)
    assert h.startswith('Traceback') and h.endswith('FileNotFoundError: нет claude') and 'пропущено' in h and len(h) < 1900
    assert U.hvost('сбой программы rc=1: ' + h) == 'сбой программы rc=1: ' + h                     # потребитель добавил приставку — второй раз не режем
    assert U.hvost('boom') == 'boom' and U.hvost(None) == ''


# ── любая ошибка учётки — на другую (владелец TG 4826, 23.12: два тура упали на algor с «payment is past due», перебор такой ответ не узнавал) ──────────────

PAST_DUE = "Claude Code can't use your Claude subscription, usually because a payment is past due. Update your payment method at claude.ai/settings/billing"


def past_due_out():
    return vhod_out(PAST_DUE)


def kinds():
    """Каждый вид отказа учётки a (подделка ответа claude, без настоящих вызовов): (имя, ответ, ожидаемый итог попытки)."""
    return [
        ('past due в результате', past_due_out(), 'platezh'),
        ('past due в stderr', SimpleNamespace(returncode=1, stdout='', stderr='Error: ' + PAST_DUE), 'platezh'),
        ('вход просрочен', vhod_out(), 'vhod'),
        ('лимит событием', limit_event_out(), 'limit'),
        ('лимит текстом', vhod_out('Claude AI usage limit reached|1796295600'), 'limit'),
        ('ssh не дошёл', SimpleNamespace(returncode=255, stdout='', stderr='ssh: connect to host: Connection refused'), 'transport'),
        ('прочий сбой с кодом', SimpleNamespace(returncode=7, stdout='', stderr='boom'), 'fail'),
        ('пустой ответ и rc=0', SimpleNamespace(returncode=0, stdout='', stderr=''), 'fail'),
        ('ошибка результата', vhod_out('API Error: 500 internal'), 'fail'),
        ('мусор вместо потока', SimpleNamespace(returncode=0, stdout='<html>502 Bad Gateway</html>\n', stderr=''), 'fail'),
    ]


@pytest.mark.parametrize('nazvanie,otvet,itog', kinds(), ids=[k[0] for k in kinds()])
def test_every_kind_of_account_failure_goes_to_next_account(nazvanie, otvet, itog):
    f = Fake({n: (1, FUT, 1, FUT2) for n in 'ab'}, {'a': otvet, 'b': lambda: ok_out('ОТВЕТ-B')})
    rc, out, err = U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f, now=NOW)
    assert rc == 0 and [c[0] for c in f.calls] == ['a', 'b'] and 'ОТВЕТ-B' in out
    ev = AG.parse_stream(out)['uchetka']
    assert ev['uchetka'] == 'b' and [t['itog'] for t in ev['popytki']] == [itog, 'ok']
    assert 'a —' in err and 'ответила: b' in err                                                 # потребитель (его журнал) видит, какая учётка пропущена и почему


def test_past_due_account_is_quarantined_alarmed_and_not_tried_again_until_ttl(jr, tmp_path):
    f = Fake(NUMS3, {'a': past_due_out, 'b': ok_out, 'c': ok_out})
    rc, out, err = U.run_claude(['-p'], 'x', rules(('a', 'b', 'c')), env={}, run=f, now=NOW)
    assert rc == 0 and [c[0] for c in f.calls] == ['a', 'b']
    assert 'a' in U.karantin_marked(rules(), NOW + 1) and 'past due' in U.karantin_marked(rules(), NOW + 1)['a']['why']
    assert 'учётка a: подписка не оплачена' in (tmp_path / 'trevogi.log').read_text(encoding='utf-8')          # строка директору
    f2 = Fake(NUMS3, {'a': ok_out, 'b': ok_out, 'c': ok_out})
    U.run_claude(['-p'], 'x', rules(('a', 'b', 'c')), env={}, run=f2, now=NOW + 60)
    assert [c[0] for c in f2.calls] == ['b']                                                      # следующий вызов с мёртвой не начинается
    sk = U.pick(rules(('a', 'b', 'c')), env={}, run=Fake(NUMS3), now=NOW + 60)['skipped']['a']
    assert sk.startswith('карантин: подписка не оплачена')
    f3 = Fake(NUMS3, {'a': ok_out, 'b': ok_out, 'c': ok_out})
    U.run_claude(['-p'], 'x', rules(('a', 'b', 'c')), env={}, run=f3, now=NOW + 1900)           # срок (30 мин) вышел
    assert [c[0] for c in f3.calls] == ['a'] and U.karantin_marked(rules(), NOW + 1901) == {}      # ответила — карантин снят


def test_plain_failure_quarantines_only_if_another_account_answered_the_same_call():
    crash = SimpleNamespace(returncode=7, stdout='', stderr='boom')
    f = Fake(NUMS3, {'a': crash, 'b': ok_out, 'c': ok_out})
    U.run_claude(['-p'], 'x', rules(('a', 'b', 'c')), env={}, run=f, now=NOW)
    assert U.karantin_marked(rules(), NOW + 1) == {}                                              # b ответила → виновата, скорее, a, но один сбой — ещё не карантин (23.12)
    f2 = Fake(NUMS3, {'a': crash, 'b': ok_out, 'c': ok_out})
    U.run_claude(['-p'], 'x', rules(('a', 'b', 'c')), env={}, run=f2, now=NOW + 10)
    assert U.karantin_marked(rules(), NOW + 11)['a']['why'] == 'boom'                             # второй за 10 минут — карантин
    bad = Fake(NUMS3, {'a': crash, 'b': crash, 'c': crash})
    U.run_claude(['-p'], 'x', rules(('a', 'b', 'c')), env={}, run=bad, now=NOW + 1900)
    assert [c[0] for c in bad.calls] == ['a', 'b', 'c']
    assert U.karantin_marked(rules(), NOW + 1901) == {}                                            # у всех сбой — виноват запрос: новых карантинов нет (старый a истёк)


def test_all_accounts_failed_plainly_is_honest_refusal_with_reason_per_account():
    f = Fake({n: (1, FUT, 1, FUT2) for n in 'ab'}, {'a': SimpleNamespace(returncode=7, stdout='', stderr='boom-a'), 'b': vhod_out('API Error: 500 internal')})
    rc, out, err = U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f, now=NOW)
    assert rc == 1 and [c[0] for c in f.calls] == ['a', 'b']
    assert 'a — boom-a' in err and 'b — API Error: 500 internal' in err and 'ответила: никто' in err
    assert AG.parse_stream(out)['result']['is_error']


def test_all_past_due_is_clear_refusal_like_all_logins_expired(tmp_path):
    f = Fake({n: (1, FUT, 1, FUT2) for n in 'ab'}, {'a': past_due_out, 'b': past_due_out})
    rc, out, err = U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f, now=NOW)
    assert rc == 1 and [c[0] for c in f.calls] == ['a', 'b']
    why = U.otvet_net_uchetki(out)
    assert why and 'подписка не оплачена у учёток: a, b' in why
    assert len((tmp_path / 'trevogi.log').read_text(encoding='utf-8').splitlines()) == 2


def test_all_quarantined_means_no_account_so_try_goes_to_api_not_waiting(monkeypatch):
    for n in 'ab':
        U.karantin_mark(n, 'подписка не оплачена (past due)', rules(), NOW)
    f = Fake({n: (1, FUT, 1, FUT2) for n in 'ab'}, {'a': ok_out, 'b': ok_out})
    rc, out, _ = U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f, now=NOW + 5)
    assert rc == 1 and f.calls == []                                                              # на мёртвые учётки не звоним
    why = U.otvet_net_uchetki(out)
    assert why and why.startswith(U.OTVET_NET_ZAPASA) and 'карантин: подписка не оплачена' in why   # тот же признак «учётки нет»: задание /try уйдёт на API (владелец TG 4848)
    real = U.net_uchetok.__wrapped__                                                              # и на старте задания: сразу API, а не «подписка»
    assert 'карантин' in real(rules(('a', 'b')), {}, Fake({n: (1, FUT, 1, FUT2) for n in 'ab'}), NOW + 5)
    assert real(rules(('a', 'b')), {}, Fake({n: (1, FUT, 1, FUT2) for n in 'ab'}), NOW + 1900) is None   # срок вышел — подписка снова


def test_vse_otkazali_reads_attempts_from_stream():
    f = Fake({n: (1, FUT, 1, FUT2) for n in 'ab'}, {'a': SimpleNamespace(returncode=7, stdout='', stderr='boom-a'), 'b': limit_event_out})
    rc, out, _ = U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f, now=NOW)
    why = U.vse_otkazali(out)
    assert rc != 0 and why and 'a — boom-a' in why and 'b — ' in why                              # сбой и лимит вперемешку: ни одна не ответила
    f = Fake({n: (1, FUT, 1, FUT2) for n in 'ab'}, {'a': SimpleNamespace(returncode=7, stdout='', stderr='boom-a'), 'b': ok_out})
    rc, out, _ = U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f, now=NOW + 3600)
    assert rc == 0 and U.vse_otkazali(out) is None                                                # b ответила — API не нужен
    assert U.vse_otkazali(ok_out().stdout) is None and U.vse_otkazali('') is None                 # потока перебора нет — нечего решать


def test_agent_parses_past_due_text_and_leaves_normal_answers_alone():
    assert AG.platezh_prosrochen(AG.parse_stream(past_due_out().stdout))
    assert AG.platezh_prosrochen(AG.parse_stream(''), 'Error: ' + PAST_DUE)
    assert not AG.platezh_prosrochen(AG.parse_stream(ok_out('Платёж past due — так называется ошибка').stdout))   # обычный ответ не трогаем
    assert not AG.platezh_prosrochen(AG.parse_stream(limit_event_out().stdout))
    assert not AG.vhod_prosrochen(AG.parse_stream(past_due_out().stdout)) and not AG.limit_hit(AG.parse_stream(past_due_out().stdout))   # раньше это был «прочий сбой» — корень 23.12


def test_e2e_preflight_survives_past_due_on_first_account(e2e):
    (e2e.tmp / 'pak' / 'mode').write_text('platezh')                                              # pak — первая по запасу (5 %), у неё подписка не оплачена
    p = AG.preflight(str(e2e.out))                                                                # контрольный вызов НЕ падает «агент не готов»: ответила alg
    assert p['учётка'] == 'alg' and [t['itog'] for t in p['учётки_попытки']] == ['platezh', 'ok']
    assert (e2e.tmp / 'pak' / 'count').read_text().split() == ['x']
    p2 = AG.preflight(str(e2e.out))                                                               # следующий — без захода на мёртвую
    assert p2['учётка'] == 'alg' and (e2e.tmp / 'pak' / 'count').read_text().split() == ['x']
    (e2e.tmp / 'alg' / 'mode').write_text('platezh')
    (e2e.tmp / 'com' / 'mode').write_text('platezh')
    with pytest.raises(AG.AgentStop) as e:                                                        # все мертвы — честный отказ с причиной, не молчание
        AG.preflight(str(e2e.out))
    assert 'не оплачена' in str(e.value) or 'past due' in str(e.value)


def test_alarm_send_attempt_is_caught_by_guard(monkeypatch, trevogi_popen):
    """Защита 23.12 (тесты прислали директору настоящие тревоги): если в тесте окно тревог НЕ выключено, отправка не запускается, а ловится сторожем conftest (`trevogi_popen`)."""
    monkeypatch.delenv('TRIAL_TREVOGA_OKNO', raising=False)
    U.vhod_alarm('[тест] учётка x: сторож')
    assert len(trevogi_popen) == 1 and trevogi_popen[0][-1] == '[тест] учётка x: сторож'          # попытка поймана, ничего настоящего не запущено
    trevogi_popen.clear()                                                                         # проверка сама забирает запись, иначе тест упал бы по правилу сторожа


# ── Z120: отказ учёток для ОДНОГО помеченного задания (живая проверка «ушло на API», владелец TG 4901: текущий /try ломаться не должен) ──


def zapret(zid="J7", t=NOW, why="Z120 проба", name=None):
    Path(name or U.otkaz_zadanij_file()).write_text(json.dumps({zid: {"t": t, "why": why}}), encoding="utf-8")


def test_otkaz_zadaniya_viden_tolko_pomechennomu_zadaniyu():
    zapret("J7")
    r = U.pick(rules(("a", "b", "c")), env={"TRIAL_OPUS_ZADANIE": "J7"}, run=Fake(NUMS3), now=NOW)
    assert r["blocked"] and r["order"] == [] and set(r["skipped"]) == {"a", "b", "c"}
    assert all(v.startswith("проба отказа для задания J7: Z120 проба") for v in r["skipped"].values())
    for env in ({"TRIAL_OPUS_ZADANIE": "J8"}, {"TRIAL_OPUS_ZADANIE": ""}, {}):                      # другое задание, пустой номер, нет номера (экзамен, мерка, ворота) — как обычно
        r2 = U.pick(rules(("a", "b", "c")), env=env, run=Fake(NUMS3), now=NOW)
        assert not r2["blocked"] and r2["order"] and not r2["skipped"], env


def test_otkaz_zadaniya_ne_zovet_claude_ne_pishet_karantin_i_vhod_a_chuzhoj_vyzov_idet_po_uchetke():
    zapret("J7")
    f = Fake(NUMS3, {n: ok_out for n in "abc"})
    rc, out, err = U.run_claude(["-p"], "x", rules(("a", "b", "c")), env={"TRIAL_OPUS_ZADANIE": "J7"}, run=f, now=NOW)
    assert rc == 1 and f.calls == [] and U.otvet_net_uchetki(out)                                  # учётки не зовутся, ответ «нет запаса» → /try уйдёт на API
    assert U.karantin_marked(rules(), NOW + 1) == {} and U.vhod_marked(rules(), NOW + 1) == {}     # боевые пометки не поставлены
    g = Fake(NUMS3, {n: ok_out for n in "abc"})
    rc2, out2, err2 = U.run_claude(["-p"], "x", rules(("a", "b", "c")), env={"TRIAL_OPUS_ZADANIE": "J8"}, run=g, now=NOW)       # чужое задание в тот же час
    assert rc2 == 0 and [c[0] for c in g.calls] == ["a"]


def test_otkaz_zadaniya_ne_dejstvuet_bez_metki_po_sroku_i_pri_bitom_fajle():
    env = {"TRIAL_OPUS_ZADANIE": "J7"}
    assert U.otkaz_zadaniya(env, NOW) is None                                                       # файла нет
    zapret("J7", t=NOW)
    assert U.otkaz_zadaniya(env, NOW + U.OTKAZ_ZADANIJ_TTL_S - 1) and U.otkaz_zadaniya(env, NOW + U.OTKAZ_ZADANIJ_TTL_S + 1) is None    # живёт час
    Path(U.otkaz_zadanij_file()).write_text("{не json", encoding="utf-8")
    assert U.otkaz_zadaniya(env, NOW) is None
    Path(U.otkaz_zadanij_file()).write_text("[1, 2]", encoding="utf-8")
    assert U.otkaz_zadaniya(env, NOW) is None
    Path(U.otkaz_zadanij_file()).write_text(json.dumps({"J7": "не запись"}), encoding="utf-8")
    assert U.otkaz_zadaniya(env, NOW) is None


def test_net_uchetok_dlya_pomechennogo_zadaniya_nachalo_zadaniya_idet_na_api():
    zapret("J7")                                                                                    # api_opus.otmetit_zadanie зовёт net_uchetok при старте задания
    real = U.net_uchetok.__wrapped__                                                                # conftest подменяет net_uchetok на «есть»; настоящая — через __wrapped__
    assert "проба отказа для задания J7" in real(rules(("a", "b", "c")), {"TRIAL_OPUS_ZADANIE": "J7"}, Fake(NUMS3), NOW)
    assert real(rules(("a", "b", "c")), {"TRIAL_OPUS_ZADANIE": "J8"}, Fake(NUMS3), NOW) is None


def test_otkaz_zadaniya_nomer_sveryaetsya_tochno_ne_po_prefiksu():
    """Приёмка 23.12 (рабочий 6): мутация «J7 ловит J70» тестами не ловилась. Метка одного задания не должна задевать другое с похожим номером (в `/try` номера — длинные случайные строки, но сверка точная)."""
    zapret("J7")
    for chuzhoj in ("J70", "J", "J7x", "j7", " J8"):
        assert U.otkaz_zadaniya({"TRIAL_OPUS_ZADANIE": chuzhoj}, NOW) is None, chuzhoj
    zapret("J70")
    assert U.otkaz_zadaniya({"TRIAL_OPUS_ZADANIE": "J7"}, NOW) is None and U.otkaz_zadaniya({"TRIAL_OPUS_ZADANIE": "J70"}, NOW)



# ── 23.12, директор + советник: карантин по прочему сбою — после двух за 10 минут и не последней живой; ошибка самого запроса — не на API ──

CRASH = SimpleNamespace(returncode=7, stdout='', stderr='boom')


def test_plain_failure_quarantine_needs_two_failures_within_ten_minutes():
    f = Fake(NUMS3, {'a': CRASH, 'b': ok_out, 'c': ok_out})
    U.run_claude(['-p'], 'x', rules(('a', 'b', 'c')), env={}, run=f, now=NOW)
    assert U.karantin_marked(rules(), NOW + 1) == {} and len(U.sboi_read()['a']) == 1
    ev = AG.parse_stream(U.run_claude(['-p'], 'x', rules(('a', 'b', 'c')), env={}, run=Fake(NUMS3, {'a': CRASH, 'b': ok_out, 'c': ok_out}), now=NOW + 700)[1])['uchetka']
    assert U.karantin_marked(rules(), NOW + 701) == {}                                            # второй — через 11+ минут: первый вышел из окна, карантина нет
    assert ev['popytki'][0]['karantin'].startswith('сбой 1 из 2')
    U.run_claude(['-p'], 'x', rules(('a', 'b', 'c')), env={}, run=Fake(NUMS3, {'a': CRASH, 'b': ok_out, 'c': ok_out}), now=NOW + 800)
    assert 'a' in U.karantin_marked(rules(), NOW + 801)                                            # второй за 10 минут от предыдущего — карантин


def test_plain_failure_counter_is_cleared_when_the_account_answers():
    U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=Fake({n: (1, FUT, 1, FUT2) for n in 'ab'}, {'a': CRASH, 'b': ok_out}), now=NOW)
    assert 'a' in U.sboi_read()
    U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=Fake({n: (1, FUT, 1, FUT2) for n in 'ab'}, {'a': ok_out, 'b': ok_out}), now=NOW + 30)
    assert 'a' not in U.sboi_read()
    U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=Fake({n: (1, FUT, 1, FUT2) for n in 'ab'}, {'a': CRASH, 'b': ok_out}), now=NOW + 60)
    assert U.karantin_marked(rules(), NOW + 61) == {}                                              # после ответа счёт с нуля: сбой снова «первый»


def test_plain_failure_never_quarantines_the_last_live_account():
    rl = rules(('a', 'b'))
    U.karantin_mark('b', 'подписка не оплачена (past due)', rl, NOW)                              # живая — только a
    assert U.zhivye(rl, NOW + 1) == ['a']
    assert U.karantin_po_sboju('a', 'boom', rl, NOW + 2).startswith('сбой 1')
    assert U.karantin_po_sboju('a', 'boom', rl, NOW + 3) == 'последняя живая учётка — карантин не ставим'
    assert 'a' not in U.karantin_marked(rl, NOW + 4)
    U.vhod_mark('a', rl, NOW)                                                                      # a с просроченным входом — не живая
    U.karantin_clear('b')
    assert U.zhivye(rl, NOW + 5) == ['b']
    assert U.karantin_po_sboju('b', 'boom', rl, NOW + 6).startswith('сбой 1')
    assert U.karantin_po_sboju('b', 'boom', rl, NOW + 7) == 'последняя живая учётка — карантин не ставим'
    one = rules(('a',))
    U.sboi_write({})
    U.karantin_po_sboju('a', 'boom', one, NOW)
    assert U.karantin_po_sboju('a', 'boom', one, NOW + 1) == 'последняя живая учётка — карантин не ставим'     # единственная — никогда


def test_not_paid_subscription_is_still_quarantined_at_once_even_if_last_live(tmp_path):
    f = Fake({n: (1, FUT, 1, FUT2) for n in 'ab'}, {'a': past_due_out, 'b': past_due_out})
    U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f, now=NOW)
    assert set(U.karantin_marked(rules(), NOW + 1)) == {'a', 'b'}                                  # «не оплачена» — как было: сразу карантин, правило «последней живой» к нему не относится
    assert 'учётка a: подписка не оплачена' in (tmp_path / 'trevogi.log').read_text(encoding='utf-8')


def err_out(text):
    return SimpleNamespace(returncode=1, stderr='', stdout=json.dumps({'type': 'result', 'is_error': True, 'result': text}) + '\n')


def test_same_non_account_error_twice_in_a_row_is_request_error_not_api():
    f = Fake(NUMS3, {'a': lambda: err_out('Prompt is too long: 250001 tokens > 200000'), 'b': lambda: err_out('Prompt is too long: 250017 tokens > 200000'), 'c': ok_out})
    rc, out, err = U.run_claude(['-p'], 'x', rules(('a', 'b', 'c')), env={}, run=f, now=NOW)
    assert rc == 1 and [c[0] for c in f.calls] == ['a', 'b']                                       # две подряд одно и то же — дальше не перебираем
    assert U.vse_otkazali(out) is None and U.otvet_net_uchetki(out) is None                         # признака «учётки отказали» нет: на API не идём
    assert 'ошибка самого запроса, не учётки' in err and 'Prompt is too long' in err
    assert 'Prompt is too long' in AG.parse_stream(out)['result']['result']                        # потребитель получает настоящий текст ошибки — честный отказ
    assert U.karantin_marked(rules(), NOW + 1) == {} and U.sboi_read() == {}                       # ни карантина, ни счёта сбоев учёткам: виноваты не они


@pytest.mark.parametrize('ta,tb', [
    ('API Error: 529 overloaded', 'API Error: 529 overloaded'),                                    # перегрузка сервиса — не запрос
    ('API Error: 500 Internal server error', 'API Error: 500 Internal server error'),
    ('Request timed out', 'Request timed out'),
    ('Connection error', 'Connection error'),
    ('Prompt is too long', 'Image could not be processed'),                                         # разные тексты — не «одна и та же ошибка»
    ('', ''),                                                                                       # пустой ответ — нет текста, не ошибка запроса
], ids=['перегрузка', '5xx', 'таймаут', 'сеть', 'разные', 'пусто'])
def test_service_trouble_different_or_empty_errors_are_not_request_error_so_api_still_helps(ta, tb):
    mk = lambda t: (lambda: err_out(t)) if t else (lambda: SimpleNamespace(returncode=7, stdout='', stderr='boom'))
    f = Fake({n: (1, FUT, 1, FUT2) for n in 'ab'}, {'a': mk(ta), 'b': mk(tb)})
    rc, out, err = U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f, now=NOW)
    assert [c[0] for c in f.calls] == ['a', 'b'] and U.vse_otkazali(out)                           # все отказали → потребитель уходит на API, как в z87
    assert 'ошибка самого запроса' not in err


def test_request_error_needs_the_two_last_tries_to_be_plain_failures():
    t = lambda k, x: {'itog': k, 'tekst': x}
    same = 'Prompt is too long'
    assert U.oshibka_zaprosa([t('platezh', ''), t('fail', same), t('fail', same)]) == same         # оплата первой не мешает: последние две — одно и то же
    assert U.oshibka_zaprosa([t('fail', same), t('platezh', ''), t('fail', same)]) is None         # между ними не подряд
    assert U.oshibka_zaprosa([t('platezh', same), t('fail', same)]) is None                         # предпоследняя — не прочий сбой (оплата), даже с тем же текстом
    assert U.oshibka_zaprosa([t('fail', same)]) is None and U.oshibka_zaprosa([]) is None
