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
    for k in ('UCHETKI_FIVE_MAX', 'UCHETKI_WEEK_MAX', 'UCHETKI_RULES', 'UCHETKI_POTREBITEL', 'UCHETKI_MEMINFO', 'OPUS_AGENT_FIVE_PAUSE', 'OPUS_AGENT_LIMIT_CMD'):
        monkeypatch.delenv(k, raising=False)
    for k, v in (('UCHETKI_SOSTOYANIE', 'sostoyanie.json'), ('UCHETKI_SLOTY', 'sloty'), ('UCHETKI_ROLI', 'roli.tsv')):    # настоящие файлы машины не трогаем
        monkeypatch.setenv(k, str(tmp_path / v))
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
    assert U.thresholds(r, {}) == (90, 97, 100, 100)                                          # совет 278: окно 90, неделя 97, предпочтение выключено
    assert r['rezerv_rolej']['rho'] == 0.5 and r['pamyat']['max_na_uchetku'] == 8 and r['direktor']['okno'] == 'common:tg-remlab'
    assert all(a['limit'].endswith('limit-tekst') and a['claude'].endswith('/claude') for a in r['uchetki'])
    assert [a['name'] for a in U.enabled(r)] == ['pakardev', 'common', 'router']               # algor не трогаем — слово владельца (T-20261207-21)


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


def test_ssh_transport_failure_goes_to_next_but_plain_failure_does_not():
    down = SimpleNamespace(returncode=255, stdout='', stderr='ssh: connect to host: Connection refused')
    f = Fake({'a': (1, FUT, 1, FUT2), 'b': (2, FUT, 1, FUT2)}, {'a': down, 'b': ok_out})
    rc, out, _ = U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f, now=NOW)
    assert rc == 0 and [c[0] for c in f.calls] == ['a', 'b']
    crash = SimpleNamespace(returncode=7, stdout='', stderr='boom')
    f = Fake({'a': (1, FUT, 1, FUT2), 'b': (2, FUT, 1, FUT2)}, {'a': crash, 'b': ok_out})
    rc, out, err = U.run_claude(['-p'], 'x', rules(('a', 'b')), env={}, run=f, now=NOW)
    assert rc == 7 and err == 'boom' and [c[0] for c in f.calls] == ['a']                         # прочий сбой — потребителю как есть (его повтор/счёт отказов), не перебор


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
    assert rc == 127 and pauzy.spali == [] and (c.parent / 'count').read_text().split() == ['x'] and not (e2e.tmp / 'alg' / 'count').exists()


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


# ── T-20261207-21 (совет 278): пороги из правил, резерв ролей, потоки по памяти, места, «закрыта до», одна ошибка ──

def polnye(names=('a', 'b'), **kw):
    r = rules(names, porog={'pyat_chasov': 90, 'nedelya': 97, 'predpochtenie_pyat_chasov': 100, 'predpochtenie_nedelya': 100},
              pamyat={'gb_na_potok': 0.5, 'zapas_rol': 1.0, 'zapas': 0.5, 'max_na_uchetku': 8, 'zhdat_mesta_s': 40, 'shag_mesta_s': 20},
              rezerv_rolej={'rho': 0.5, 'potolok': 97, 'kritichnye': ['директор', 'советник', 'бот']},
              direktor={'host': 'u@h-dir', 'okno': 'common:tg-remlab'})
    r.update(kw)
    return r


def zamer(p5, p7=10, gb=4.0, r5=FUT, r7=FUT2):
    return 'MemAvailable: %d kB\n%d %d %d %d\n' % (int(gb * 1048576), p5, r5, p7, r7)


SENT = SimpleNamespace(returncode=0, stdout='', stderr='')


def test_no_threshold_numbers_left_in_consumers():
    for name in ('opus_agent.py', 'try_etazhi.py', 'try_komment.py'):
        text = (FP / name).read_text(encoding='utf-8')
        assert not re.search(r'^\s*(?:\w+\.)?\w*(FIVE_PAUSE|WEEK_STOP)\w*\s*=\s*\d', text, re.M), name
        assert 'FIVE_PAUSE_DEFAULT' not in text and '--week-stop' not in text, name


def test_window_95_gets_no_sheet_and_limit_closes_until_reset():
    f = Fake({'a': zamer(95), 'b': zamer(10)})
    r = U.pick(polnye(), env={}, run=f, now=NOW)
    assert r['order'] == ['b'] and '5 часов 95 % ≥ 90 %' in r['skipped']['a']
    f = Fake({'a': zamer(1), 'b': zamer(2)}, {'a': limit_event_out, 'b': ok_out})
    rc, _, _ = U.run_claude(['-p'], 'x', polnye(), env={}, run=f, now=NOW)
    assert rc == 0 and [c[0] for c in f.calls] == ['a', 'b']
    assert U.zakryta_do(NOW) == {'a': FUT + 60}                                                 # сброс окна из события лимита + 60 с
    nums = Fake({'a': zamer(1), 'b': zamer(2)})                                                 # счётчик ещё показывает мало, но учётка закрыта
    r = U.pick(polnye(), env={}, run=nums, now=NOW)
    assert r['order'] == ['b'] and 'закрыта после лимита' in r['skipped']['a']
    assert U.pick(polnye(), env={}, run=nums, now=FUT + 61)['order'] == ['a', 'b']              # открылась сама


def test_account_with_role_reserve_is_not_chosen(tmp_path):
    (tmp_path / 'roli.tsv').write_text('# комментарий\nrou\tдиректор,советник,бот\ncom\tведущий\n', encoding='utf-8')
    rl = polnye(('rou', 'com'))
    r7 = int(NOW) + 103 * 3600
    r = U.pick(rl, env={}, run=Fake({'rou': zamer(5, 60, r7=r7), 'com': zamer(50, 23, r7=r7)}), now=NOW)
    assert r['order'] == ['com'] and 'неделя 60 % ≥ 48 %' in r['skipped']['rou']                # 100 − 0,5 × 103 ч
    assert U.porog_dlya('rou', rl, {}, NOW, r7) == (90, 48) and U.porog_dlya('com', rl, {}, NOW, r7) == (90, 97)
    assert U.porog_dlya('rou', rl, {'UCHETKI_WEEK_MAX': '90'}, NOW, r7) == (90, 90)             # ручной аварийный рычаг важнее резерва
    assert U.porog_dlya('rou', rl, {}, NOW, int(NOW) + 3600) == (90, 97)                        # перед сбросом резерв почти не нужен
    rl['uchetki'][1]['nedelya'] = 80
    assert U.porog_dlya('com', rl, {}, NOW, r7) == (90, 80)                                     # своё число учётки


def test_one_message_when_all_closed_by_week_progress_line_when_by_window(jr):
    def sent(f):
        return [c for c in f.calls if c[0] == 'dir']
    rl = polnye()
    daleko = int(NOW) + 100 * 3600
    f = Fake({'a': zamer(1), 'b': zamer(1)}, {'dir': SENT})
    f.nums = {'a': zamer(95), 'b': zamer(96)}                                                   # все в паузе окна ≤ 5 ч — не ошибка
    U.best_numbers(rl, env={}, run=f, now=NOW)
    assert sent(f) == [] and 'все_в_паузе_до' in jr.read_text(encoding='utf-8')
    f.nums = {'a': zamer(1, 99, r7=daleko), 'b': zamer(1, 98, r7=daleko)}
    U.best_numbers(rl, env={}, run=f, now=NOW)
    U.best_numbers(rl, env={}, run=f, now=NOW)
    assert len(sent(f)) == 1 and 'чтения встали' in sent(f)[0][2] and 'common:tg-remlab' in sent(f)[0][1][-1]   # одна строка, без повторов
    f.nums = {'a': zamer(1), 'b': zamer(1)}
    U.best_numbers(rl, env={}, run=f, now=NOW)                                                  # открылись — признак «сказано» снят
    f.nums = {'a': OSError('x'), 'b': OSError('y')}
    for _ in range(2):
        with pytest.raises(ValueError):
            U.best_numbers(rl, env={}, run=f, now=NOW)
    assert len(sent(f)) == 2 and 'не отвечает ни один счётчик' in sent(f)[1][2]


def test_threads_by_memory_and_halved_on_overload():
    rl = polnye(('a',))
    assert U.potokov('a', rl, 2.6, NOW, {}) == 4 and U.potokov('a', rl, 40.0, NOW, {}) == 8      # ⌊(2,6 − 0,5) / 0,5⌋; потолок 8
    assert U.potokov('a', rl, 1.6, NOW, {'a': {'бот'}}) == 1 and U.potokov('a', rl, 0.4, NOW, {}) == 0
    assert U.potokov('a', rl, None, NOW, {}) == 1                                               # память неизвестна
    assert U.limit_cmd(rl['uchetki'][0], True)[-1].startswith('grep MemAvailable /proc/meminfo; ')      # память — тем же ssh
    busy = SimpleNamespace(returncode=1, stderr='', stdout=json.dumps({'type': 'result', 'is_error': True, 'result': 'API Error: 529 overloaded_error'}) + '\n')
    U.run_claude(['-p'], 'x', rl, env={}, run=Fake({'a': zamer(1)}, {'a': busy}), now=NOW)      # мест было 7
    assert U.potokov('a', rl, 40.0, NOW, {}) == 3 and U.potokov('a', rl, 40.0, NOW + 3601, {}) == 8


def test_batch_leaves_one_slot_to_site():
    m = U.vzyat_mesto('a', 2, 'pachka', True)
    assert m and U.vzyat_mesto('a', 2, 'pachka', True) is None                                  # последнее место лучшей — сайту
    s = U.vzyat_mesto('a', 2, 'sayt')
    assert s and U.vzyat_mesto('a', 2, 'sayt') is None
    m.close()
    s.close()
    one_ = U.vzyat_mesto('a', 1, 'pachka', True)
    assert one_                                                                                 # место всего одно — пачка не встаёт
    one_.close()
    assert U.vzyat_mesto('a', 0) is None


def test_no_free_slot_waits_and_rechooses_instead_of_refusing(monkeypatch):
    rl = polnye(('a',))
    held = [U.vzyat_mesto('a', 1, 'sayt')]
    waits = []

    def free(sec):
        waits.append(sec)
        held[0].close()
    monkeypatch.setattr(U, 'sleep', free)
    f = Fake({'a': zamer(1, gb=1.0)}, {'a': ok_out})
    assert U.est_mesto('sayt', rl, {}, f, NOW).startswith('у открытых учёток нет свободного места')
    rc, _, _ = U.run_claude(['-p'], 'x', rl, env={}, run=f, now=NOW)
    assert rc == 0 and waits == [20] and len(f.calls) == 1
    assert U.est_mesto('sayt', rl, {}, f, NOW) is None
    held[0] = U.vzyat_mesto('a', 1, 'sayt')
    monkeypatch.setattr(U, 'sleep', waits.append)                                               # место так и не освободилось
    f = Fake({'a': zamer(1, gb=1.0)}, {})
    rc, out, _ = U.run_claude(['-p'], 'x', rl, env={}, run=f, now=NOW)
    assert rc == 1 and f.calls == [] and AG.parse_stream(out)['uchetka']['zhdat_do'] == int(NOW) + 20
    held[0].close()
    assert 'нет открытой учётки' in U.est_mesto('sayt', rl, {}, Fake({'a': zamer(95)}, {'dir': SENT}), NOW)


def test_blocked_by_window_says_wait_blocked_by_week_does_not():
    f = Fake({'a': zamer(95)}, {'dir': SENT})
    _, out, _ = U.run_claude(['-p'], 'x', polnye(('a',)), env={}, run=f, now=NOW)
    assert AG.parse_stream(out)['uchetka']['zhdat_do'] == FUT + 60
    f = Fake({'a': zamer(1, 99, r7=int(NOW) + 100 * 3600)}, {'dir': SENT})
    _, out, _ = U.run_claude(['-p'], 'x', polnye(('a',)), env={}, run=f, now=NOW)
    assert 'zhdat_do' not in AG.parse_stream(out)['uchetka']


def test_agent_waits_and_takes_the_same_sheet(tmp_path, monkeypatch):
    limit = limit_event_out().stdout + json.dumps({'type': 'uchetka', 'uchetka': 'a', 'zhdat_do': 1}) + '\n'
    answers = [SimpleNamespace(returncode=1, stdout=limit, stderr=''), ok_out('ПЛАН')]
    slept = []
    (tmp_path / 'vetka-a').mkdir()
    monkeypatch.setattr(AG, '_run', lambda cmd, msg, env: answers.pop(0))
    monkeypatch.setattr(AG, 'find_claude', lambda: 'claude')
    monkeypatch.setattr(AG, 'limit_numbers', lambda: (0, 0, 0, 0))
    monkeypatch.setattr(AG, 'sleep', slept.append)
    monkeypatch.setattr(AG, 'save_stream', lambda name, out: None)
    monkeypatch.setattr(AG, 'A', str(tmp_path / 'vetka-a'))
    monkeypatch.setattr(AG, 'OUT', str(tmp_path))
    monkeypatch.setitem(AG.STATE, 'fails', 0)
    monkeypatch.setitem(AG.STATE, 'version', '2.1.332')
    for k in ('OPUS_AGENT_WEEK_ALLOW', 'OPUS_AGENT_WEEK_HARD'):
        monkeypatch.delenv(k, raising=False)
    assert AG.one('kazan-9__b', 'opus', 'PROMPT', b'\xff\xd8jpeg' * 20) is True
    assert slept == [1] and answers == [] and not (tmp_path / 'STOP').exists()
    assert (tmp_path / 'vetka-a/raw/opus/kazan-9__b.txt').read_text(encoding='utf-8') == 'ПЛАН'
