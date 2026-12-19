"""T-20261127-176: Opus-агент по подписке (tools/floorplan/opus_agent.py). Без сети и без подписки: вместо `claude` — поддельная программа (FAKE_MODE).
Каждая проверка с отрицательным контролем «сломано → говорит»: код ≠ 0 / отказ со строкой причины / STOP-файл, а не молчание."""
import base64
import hashlib
import json
import os
import stat
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'floorplan'))
import opus_agent as AG  # noqa: E402

FAKE = '''#!%s
import base64, hashlib, json, os, sys
a = sys.argv[1:]
if '--version' in a:
    print('2.1.332 (Claude Code)'); sys.exit(0)
with open(os.environ['FAKE_DIR'] + '/count', 'a') as f:
    f.write('x\\n')
msg = json.loads(sys.stdin.readline())
cont = msg['message']['content']
img = [c for c in cont if c['type'] == 'image']
with open(os.environ['FAKE_DIR'] + '/seen.json', 'w') as f:
    json.dump({'argv': a, 'env': sorted(os.environ), 'potolok': os.environ.get('CLAUDE_CODE_MAX_OUTPUT_TOKENS'), 'cwd': os.getcwd(), 'text_sha': hashlib.sha256(cont[0]['text'].encode()).hexdigest(),
               'img_sha': hashlib.sha256(base64.b64decode(img[0]['source']['data'])).hexdigest() if img else None}, f)
mode = os.environ.get('FAKE_MODE', 'ok')
if mode == 'stderr-limit':
    sys.stderr.write('Claude AI usage limit reached|1796295600'); sys.exit(1)
if mode == 'crash':
    sys.stderr.write('boom'); sys.exit(7)
if mode == 'traceback':
    sys.stderr.write('Traceback (most recent call last):\\n' + '  File "uchetki.py", line 1, in run_claude\\n' * 200 + 'FileNotFoundError: no such claude'); sys.exit(1)
over = int(os.environ.get('FAKE_OVERHEAD', '574'))
print(json.dumps({'type': 'system', 'subtype': 'init', 'apiKeySource': os.environ.get('FAKE_SRC', 'none'), 'model': 'claude-opus-5-5', 'tools': []}))
st = 'allowed' if mode != 'limit-event' else 'rejected'
print(json.dumps({'type': 'rate_limit_event', 'rate_limit_info': {'status': st, 'resetsAt': 1796295600, 'rateLimitType': 'five_hour'}}))
res = {'type': 'result', 'subtype': 'success', 'is_error': False, 'result': '```json\\n{"version": 1}\\n```', 'stop_reason': 'end_turn', 'total_cost_usd': 0.17,
       'usage': {'input_tokens': 2, 'cache_creation_input_tokens': (over if not img else 5201), 'cache_read_input_tokens': 0, 'output_tokens': 123, 'output_tokens_details': {'thinking_tokens': 2100}}}
if mode == 'empty':
    res['result'] = '  '
if mode == 'refusal':
    res.update(stop_reason='refusal', result='I cannot help with that')
if mode == 'length':
    res.update(stop_reason='max_tokens')
if mode in ('dva-zahoda', 'dlinno-celo'):          # как настоящие журналы 04.12: весь выход больше последнего захода
    res['usage'].update(output_tokens=33620, iterations=[{'type': 'message', 'output_tokens': 1620}])
    if mode == 'dva-zahoda':
        res['result'] = '1\\", "wall": "w34"},\\n {"id": "d6"}]}\\n'
if mode == 'limit-text':
    res.update(is_error=True, result='You have hit your usage limit. It will reset at 5pm')
if mode == 'login-expired':
    res.update(is_error=True, result='Your login reached its time limit. Please run /login')
print(json.dumps(res))
'''


@pytest.fixture
def env(tmp_path, monkeypatch):
    fdir = tmp_path / 'fake'
    fdir.mkdir()
    prog = fdir / 'claude'
    prog.write_text(FAKE % sys.executable)
    prog.chmod(prog.stat().st_mode | stat.S_IEXEC)
    lim = fdir / 'limit'
    lim.write_text('#!/bin/sh\ncat %s/limit.txt\n' % fdir)
    lim.chmod(lim.stat().st_mode | stat.S_IEXEC)
    (fdir / 'limit.txt').write_text('0 0 39 4102444800\n')
    out = tmp_path / 'out'
    (out / 'vetka-a').mkdir(parents=True)
    monkeypatch.setenv('FAKE_DIR', str(fdir))
    for k in ('FAKE_MODE', 'FAKE_SRC', 'FAKE_OVERHEAD', 'OPUS_AGENT_FIVE_PAUSE'):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(AG, 'CLAUDE', str(prog))
    monkeypatch.setattr(AG, 'LIMIT_CMD', str(lim))
    monkeypatch.setattr(AG, 'CWD', str(tmp_path / 'cwd-empty'))
    monkeypatch.setattr(AG, 'A', str(out / 'vetka-a'))
    monkeypatch.setattr(AG, 'OUT', str(out))
    monkeypatch.setitem(AG.STATE, 'fails', 0)
    monkeypatch.setitem(AG.STATE, 'version', '2.1.332')
    (tmp_path / 'cwd-empty').mkdir()

    class E:
        pass
    e = E()
    e.fdir, e.out, e.tmp, e.mp = fdir, out, tmp_path, monkeypatch
    e.count = lambda: len((fdir / 'count').read_text().split()) if (fdir / 'count').exists() else 0
    e.rows = lambda: [json.loads(x) for x in (out / 'vetka-a' / 'calls.jsonl').read_text().splitlines()]
    e.seen = lambda: json.loads((fdir / 'seen.json').read_text())
    e.limit = lambda s: (fdir / 'limit.txt').write_text(s + '\n')
    return e


PROMPT = 'PROMPT TEXT\n\nFrom the listing: "комнат 2; общая 54,8 м²"'
IMG = b'\xff\xd8\xff\xe0fake-jpeg-bytes' * 50


def test_one_ok_writes_answer_and_journal(env):
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) is True
    assert (env.out / 'vetka-a/raw/opus/kazan-1__b.txt').read_text() == '```json\n{"version": 1}\n```'
    r = env.rows()
    assert len(r) == 1 and env.count() == 1                      # строк в журнале = вызовов
    r = r[0]
    assert r['ok'] and r['usd'] == 0.0 and r['usd_list'] == 0.17 and r['вход'] == 'подписка' and r['tokens_out'] == 123 and r['called'] is True
    assert r['text_sha256'] == hashlib.sha256(PROMPT.encode()).hexdigest() and r['img_sha256'] == hashlib.sha256(IMG).hexdigest()


def test_input_is_byte_identical_and_env_clean(env):
    env.mp.setenv('ANTHROPIC_API_KEY', 'x')
    env.mp.setenv('AI_GATEWAY_API_KEY', 'x')
    env.mp.setenv('OPENAI_API_KEY', 'x')
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG)
    s = env.seen()
    assert s['text_sha'] == hashlib.sha256(PROMPT.encode()).hexdigest() and s['img_sha'] == hashlib.sha256(IMG).hexdigest()   # текст и картинка дошли без изменений
    assert not [k for k in s['env'] if AG.KEY_RX.search(k) and k != 'CLAUDE_CODE_MAX_OUTPUT_TOKENS']                  # ни одного ключа в окружении запуска
    assert s['cwd'] == str(env.tmp / 'cwd-empty')
    a = s['argv']
    assert '--bare' not in a and '--tools' in a and a[a.index('--tools') + 1] == '' and a[a.index('--setting-sources') + 1] == ''
    assert '--strict-mcp-config' in a and '--no-session-persistence' in a and a[a.index('--model') + 1] == 'claude-opus-5-5' and '--system-prompt' in a


def test_clean_env_reports_removed_names():
    e, removed = AG.clean_env({'PATH': '/bin', 'ANTHROPIC_API_KEY': 'a', 'MY_GATEWAY_URL': 'b', 'HOME': '/h'})
    assert removed == ['ANTHROPIC_API_KEY', 'MY_GATEWAY_URL'] and 'ANTHROPIC_API_KEY' not in e and e['HOME'] == '/h'


def test_program_missing_says_so(env):
    env.mp.setattr(AG, 'CLAUDE', str(env.tmp / 'net-takoy-programmy'))
    with pytest.raises(AG.AgentStop, match='не найдена'):
        AG.preflight(str(env.out))
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) is False
    r = env.rows()[0]
    assert 'не найдена' in r['error'] and r['stop'] and r['ok'] is False and env.count() == 0


def test_empty_answer_is_refusal_without_retry(env):
    env.mp.setenv('FAKE_MODE', 'empty')
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) is False
    assert env.rows()[0]['error'] == 'пустой ответ' and env.count() == 1
    assert not (env.out / 'vetka-a/raw/opus/kazan-1__b.txt').exists()


@pytest.mark.parametrize('mode,text', [('refusal', 'модель отказалась'), ('length', 'обрыв по длине')])
def test_model_refusal_and_length_no_retry(env, mode, text):
    env.mp.setenv('FAKE_MODE', mode)
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) is False
    assert text in env.rows()[0]['error'] and env.count() == 1
    assert mode != 'length' or 'ответ длиннее потолка 32000 токенов' in env.rows()[0]['error']


def test_crash_retried_once_then_refusal(env):
    env.mp.setenv('FAKE_MODE', 'crash')
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) is False
    r = env.rows()[0]
    assert env.count() == 2 and r['attempts'] == 2 and 'сбой программы rc=7' in r['error']


@pytest.mark.parametrize('mode', ['limit-event', 'limit-text', 'stderr-limit'])
def test_limit_stops_whole_batch(env, mode):
    env.mp.setenv('FAKE_MODE', mode)
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) is False
    assert env.count() == 1                                      # повторов нет
    assert (env.out / 'STOP').read_text().strip()
    err = env.rows()[0]['error'].lower()
    assert 'лимит' in err or 'limit' in err
    env.mp.delenv('FAKE_MODE')
    assert AG.one('kazan-2__b', 'opus', PROMPT, IMG) is False    # со STOP-файлом листы не читаются
    assert env.count() == 1 and 'STOP' in env.rows()[1]['error']


def test_expired_login_stops_batch_with_clear_reason_without_retry(env):
    env.mp.setenv('FAKE_MODE', 'login-expired')
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) is False
    assert env.count() == 1                                      # повторов нет: повтор на той же учётке тот же отказ
    assert 'вход учётки просрочен' in env.rows()[0]['error'] and 'вход учётки просрочен' in (env.out / 'STOP').read_text()


def test_three_failures_in_a_row_stop_batch(env):
    env.mp.setenv('FAKE_MODE', 'empty')
    for i in range(3):
        assert AG.one('kazan-%d__b' % i, 'opus', PROMPT, IMG) is False
    assert (env.out / 'STOP').exists() and '3 отказа подряд' in (env.out / 'STOP').read_text()
    assert '3 отказа подряд' in env.rows()[2]['error']


def test_success_resets_failure_streak(env):
    env.mp.setenv('FAKE_MODE', 'empty')
    for i in range(2):
        AG.one('kazan-%d__b' % i, 'opus', PROMPT, IMG)
    env.mp.setenv('FAKE_MODE', 'ok')
    assert AG.one('kazan-9__b', 'opus', PROMPT, IMG)
    env.mp.setenv('FAKE_MODE', 'empty')
    AG.one('kazan-10__b', 'opus', PROMPT, IMG)
    assert not (env.out / 'STOP').exists()


def test_week_limit_stops_without_call(env):
    env.limit('10 4102444800 98 4102444800')
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) is False
    assert env.count() == 0 and 'неделя 98' in (env.out / 'STOP').read_text()


def test_five_hour_pause_then_goes(env):
    reset = int(time.time()) + 3600
    env.limit('75 %d 20 4102444800' % reset)
    slept = []

    def fake_sleep(s):
        slept.append(s)
        env.limit('0 0 20 4102444800')                           # окно сбросилось
    env.mp.setattr(AG, 'sleep', fake_sleep)
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) is True
    assert slept and slept[0] > 0 and '5 часов 75' in env.rows()[0]['pauses'][0]


def test_limit_counter_missing_or_garbage_says_so(env):
    env.mp.setattr(AG, 'LIMIT_CMD', str(env.tmp / 'net-schetchika'))
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) is False
    assert 'нет счётчика лимита' in env.rows()[0]['error'] and env.count() == 0
    env.mp.setattr(AG, 'LIMIT_CMD', str(env.fdir / 'limit'))
    env.limit('мусор')
    assert AG.one('kazan-2__b', 'opus', PROMPT, IMG) is False
    assert 'ответил не' in env.rows()[1]['error'] and env.count() == 0


def test_preflight_ok_writes_report(env):
    p = AG.preflight(str(env.out))
    assert p['вход'] == 'подписка' and p['накладные входные токены'] == 576 and p['версия'].startswith('2.1.332')
    assert json.loads((env.out / 'agent-preflight.json').read_text())['apiKeySource'] == 'none'


def test_preflight_overhead_leak_refuses(env):
    env.mp.setenv('FAKE_OVERHEAD', '4200')
    with pytest.raises(AG.AgentStop, match='накладные входные токены 4202'):
        AG.preflight(str(env.out))


def test_preflight_paid_key_refuses(env):
    env.mp.setenv('FAKE_SRC', 'ANTHROPIC_API_KEY')
    with pytest.raises(AG.AgentStop, match='НЕ по подписке'):
        AG.preflight(str(env.out))


def test_preflight_control_call_failure_refuses(env):
    env.mp.setenv('FAKE_MODE', 'crash')
    with pytest.raises(AG.AgentStop, match='контрольный вызов не удался'):
        AG.preflight(str(env.out))


def test_long_failure_keeps_exception_type_at_the_end(env):
    """T-20261204-02: тип исключения — в конце stderr; первые 200 знаков его теряли."""
    env.mp.setenv('FAKE_MODE', 'traceback')
    with pytest.raises(AG.AgentStop) as e:
        AG.preflight(str(env.out))
    assert 'контрольный вызов не удался' in str(e.value) and 'Traceback' in str(e.value) and str(e.value).endswith('FileNotFoundError: no such claude')
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) is False
    err = env.rows()[0]['error']
    assert err.startswith('сбой программы rc=1: Traceback') and err.endswith('FileNotFoundError: no such claude') and len(err) < 1900


def test_output_cap_comes_from_rules_by_effort(env):
    """T-20261204-04: потолок захода — из rules/opus_agent.json по усилию; high — предел модели."""
    assert [AG.potolok(e) for e in AG.EFFORTS] == [32000, 32000, 64000, 64000, 64000]
    assert AG.clean_env({}, effort='high')[0]['CLAUDE_CODE_MAX_OUTPUT_TOKENS'] == '64000'
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) and env.seen()['potolok'] == '32000' and env.rows()[-1]['potolok_vyhoda'] == 32000
    env.mp.setattr(AG, 'EFFORT', 'high')                          # как set_effort('high') на пачку
    assert AG.one('kazan-2__b', 'opus', PROMPT, IMG) and env.seen()['potolok'] == '64000'
    rp = env.tmp / 'opus_agent.json'
    env.mp.setattr(AG, 'PRAVILA', str(rp))
    for bad in ('{}', '{"potolok_vyhoda": {"high": "много"}}', '{"potolok_vyhoda": {"high": 500000}}'):
        rp.write_text(bad)
        with pytest.raises(AG.AgentStop, match='потол'):
            AG.preflight(str(env.out), 'high')
    n = env.count()
    assert AG.one('kazan-3__b', 'opus', PROMPT, IMG) is False and 'потол' in env.rows()[-1]['error'] and env.count() == n


@pytest.mark.parametrize('mode,effort', [('dva-zahoda', 'medium'), ('dva-zahoda', 'high'), ('dlinno-celo', 'medium')])
def test_answer_of_several_turns_is_marked_and_stream_saved(env, mode, effort):
    """high: потолок 64000, а программа могла взять меньший — признак «последний заход меньше всего выхода» от числа не зависит."""
    from types import SimpleNamespace

    import try_etazhi as te
    env.mp.setenv('FAKE_MODE', mode)
    env.mp.setattr(AG, 'EFFORT', effort)
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) is True      # судит не эта проверка, а разбор плана
    r = env.rows()[0]
    assert r['dlinnee_potolka'] is True and r['tokens_out'] == 33620 and r['potolok_vyhoda'] == AG.potolok(effort)
    stream = (env.out / 'vetka-a/stream/kazan-1__b__opus__1.jsonl').read_text(encoding='utf-8')
    assert '"type": "result"' in stream and 'rate_limit_event' in stream
    wait, why = te._reason_of_refusal(SimpleNamespace(run=env.out, root=env.out))   # плана нет — причина явная, не «агент не дал ответа»
    assert wait is False and 'ответ длиннее потолка %d токенов (выход 33620)' % AG.potolok(effort) in why


def test_ordinary_answer_is_not_marked(env):
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) is True and 'dlinnee_potolka' not in env.rows()[0]
    assert not AG.neskolko_zahodov({'output_tokens': 31000, 'iterations': [{'output_tokens': 31000}]}, 32000)
    assert AG.neskolko_zahodov({'output_tokens': 33000}, 32000) and not AG.neskolko_zahodov({}, 32000)


def razbor_ranera(env, plan):
    """Разбор ответа раннера (vetka_a_eval.extract_json) — в снимке, не в репозитории: подставной."""
    from types import SimpleNamespace
    env.mp.setitem(sys.modules, 'vetka_a_eval', SimpleNamespace(extract_json=lambda raw: plan))


def potoki(env):
    d = env.out / 'vetka-a/stream'
    return sorted(p.name for p in d.iterdir()) if d.is_dir() else []


def test_stream_saved_only_for_troubled_calls(env):
    """Советник 182: обычный вызов потока не оставляет; нет плана, несколько заходов, ошибка, rc≠0 — оставляют."""
    razbor_ranera(env, {'levels': []})
    assert AG.one('ok__b', 'opus', PROMPT, IMG) is True and potoki(env) == []
    env.mp.setenv('FAKE_MODE', 'dlinno-celo')                 # план цел, но заходов несколько
    assert AG.one('dlinno__b', 'opus', PROMPT, IMG) is True and potoki(env) == ['dlinno__b__opus__1.jsonl']
    env.mp.setenv('FAKE_MODE', 'ok')
    razbor_ranera(env, None)                                  # вызов «удался», плана из ответа не выходит
    assert AG.one('bez-plana__b', 'opus', PROMPT, IMG) is True and 'bez-plana__b__opus__1.jsonl' in potoki(env)
    razbor_ranera(env, {'levels': []})
    env.mp.setenv('FAKE_MODE', 'refusal')
    assert AG.one('otkaz__b', 'opus', PROMPT, IMG) is False and 'otkaz__b__opus__1.jsonl' in potoki(env)
    env.mp.setenv('FAKE_MODE', 'crash')                       # rc≠0: что программа успела написать — сохранено у обеих попыток; пусто — файла нет
    real = AG._run
    env.mp.setattr(AG, '_run', lambda cmd, msg, e: subprocess.CompletedProcess(cmd, 1, '{"type": "system"}\n', 'boom'))
    assert AG.one('sboy__b', 'opus', PROMPT, IMG) is False and {'sboy__b__opus__1.jsonl', 'sboy__b__opus__2.jsonl'} <= set(potoki(env))
    env.mp.setattr(AG, '_run', real)
    assert env.rows()[0]['ok'] and 'potok_ne_zapisan' not in env.rows()[0]


def test_stream_saved_on_timeout(env):
    def srok(cmd, msg, e):
        raise subprocess.TimeoutExpired(cmd, 600, output='{"type": "system"}\nчасть'.encode('utf-8'))
    env.mp.setattr(AG, '_run', srok)
    assert AG.one('srok__b', 'opus', PROMPT, IMG) is False and 'таймаут' in env.rows()[0]['error']
    assert 'часть' in (env.out / 'vetka-a/stream/srok__b__opus__2.jsonl').read_text(encoding='utf-8')


def test_stream_not_written_is_said_not_fatal(env):
    (env.out / 'vetka-a' / 'stream').write_text('здесь файл, не папка')
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG) is True and 'potok_ne_zapisan' in env.rows()[0]


def test_no_addendum_refused_without_call(env):
    assert AG.refuse_no_addendum('kazan-1__b', 'opus') is False
    r = env.rows()[0]
    assert r['error'] == AG.NO_ADDENDUM and r['called'] is False and env.count() == 0
    env.mp.setenv('FAKE_MODE', 'empty')                          # отказ без вызова в «три подряд» не входит
    for i in range(2):
        AG.refuse_no_addendum('kazan-%d__b' % i, 'opus')
    assert AG.STATE['fails'] == 0


def test_has_addendum_cases(tmp_path):
    def mk(sid, d):
        (tmp_path / sid).mkdir()
        (tmp_path / sid / 'listing.json').write_text(json.dumps(d))
    mk('a', {'obyavlenie': {'dlya_llm': 'комнат 1; общая 34,6 м²'}})
    mk('b', {})
    mk('c', {'obyavlenie': {'dlya_llm': ''}})
    mk('d', {'obyavlenie': {'dlya_llm': None}})
    mk('e', {'obyavlenie': {'dlya_llm': '   '}})
    assert AG.has_addendum(str(tmp_path), 'a') is True
    assert [AG.has_addendum(str(tmp_path), s) for s in 'bcde'] == [False] * 4
    assert AG.has_addendum(str(tmp_path), 'нет-такого') is False  # нет listing.json


def test_jobs_for_reader():
    jobs = (('opus', 'b'), ('gpt', 'd'))
    assert AG.jobs_for('paid', jobs) == jobs                     # платный — без изменений
    assert AG.jobs_for('agent', jobs) == (('opus', 'b'),)        # агент: GPT не зовём


def test_attach_replaces_paid_reader(env):
    class R:
        A = str(env.out / 'vetka-a')
        one = None
    AG.attach(R, str(env.out))
    assert R.one is AG.one and R.spent_total() == 0.0


def test_gate_thresholds():
    now = 1000
    assert AG.gate((69, 2000, 96, 2000), now)[0] == 'ok'
    assert AG.gate((70, 2000, 10, 2000), now)[0] == 'pause'
    assert AG.gate((10, 2000, 97, 2000), now)[0] == 'stop'
    assert AG.gate((90, 900, 10, 900), now)[0] == 'ok'            # окно уже сброшено — старый процент не считаем


def test_five_pause_threshold_from_env_default_70(monkeypatch):
    """Порог паузы пятичасового окна — из окружения (/try передаёт тот же, что на своих воротах, 30.11: ворота пускали до 85 %, агент спал с 70 %); по умолчанию 70."""
    now = 1000
    monkeypatch.delenv('OPUS_AGENT_FIVE_PAUSE', raising=False)
    assert AG.five_pause() == 70 and AG.FIVE_PAUSE == 70
    assert AG.gate((71, 2000, 10, 2000), now)[0] == 'pause'                  # экзамен и мерки: как было
    monkeypatch.setenv('OPUS_AGENT_FIVE_PAUSE', '85')
    assert AG.five_pause() == 85
    assert AG.gate((71, 2000, 10, 2000), now)[0] == 'ok'                     # 85 → 71 % не пауза (живой дефект vc3PO6s4)
    assert AG.gate((84, 2000, 10, 2000), now)[0] == 'ok'
    v, why, secs = AG.gate((85, 2000, 10, 2000), now)
    assert v == 'pause' and '85 %' in why and secs == 1000 + 30              # с порога — пауза, в причине порог из окружения
    monkeypatch.setenv('OPUS_AGENT_FIVE_PAUSE', '50')
    assert AG.gate((60, 2000, 10, 2000), now)[0] == 'pause' and AG.gate((49, 2000, 10, 2000), now)[0] == 'ok'   # порог читается при проверке, не при импорте


@pytest.mark.parametrize('bad', ['abc', '0', '101', '-5', '7.5'])
def test_five_pause_bad_env_stops_not_silent(monkeypatch, bad):
    monkeypatch.setenv('OPUS_AGENT_FIVE_PAUSE', bad)
    with pytest.raises(AG.AgentStop):
        AG.five_pause()
    with pytest.raises(AG.AgentStop):
        AG.gate((10, 2000, 10, 2000), 1000)
    monkeypatch.setenv('OPUS_AGENT_FIVE_PAUSE', '  ')                         # пусто — как не задан
    assert AG.five_pause() == 70


def test_parse_stream_ignores_garbage():
    p = AG.parse_stream('мусор\n{"type":"result","result":"x"}\n[1]\n')
    assert p['result']['result'] == 'x' and p['init'] is None
    assert AG.parse_stream('')['result'] is None


# ---- правка 27.11 (после 15:50): усилие параметром, ключи запуска, счёт исходов, подписи labels5 при агенте, входные картинки b и d ----
def test_launch_keys_rule_build_cmd():
    """ПРАВИЛО (директор/Fable 27.11): без этих ключей каждый claude -p поднимает Telegram-плагин и выбивает канал владельца. Убрали любой — красный."""
    cmd = AG.build_cmd('claude')
    assert cmd[cmd.index('--setting-sources') + 1] == ''
    assert '--strict-mcp-config' in cmd
    assert cmd[cmd.index('--tools') + 1] == ''
    assert '--bare' not in cmd and '--no-session-persistence' in cmd


def test_telegram_state_dir_and_keys_not_in_launch_env(env):
    env.mp.setenv('TELEGRAM_STATE_DIR', '/x')
    env.mp.setenv('ANTHROPIC_API_KEY', 'k')
    assert AG.one('kazan-1__b', 'opus', PROMPT, IMG)
    seen = env.seen()['env']
    assert 'TELEGRAM_STATE_DIR' not in seen and 'ANTHROPIC_API_KEY' not in seen
    _, removed = AG.clean_env({'TELEGRAM_STATE_DIR': '/x', 'PATH': '/bin'})
    assert removed == ['TELEGRAM_STATE_DIR']


def test_effort_default_param_and_journal(env):
    assert AG.EFFORT == 'medium'
    AG.set_effort('high')
    try:
        assert AG.one('kazan-1__b', 'opus', PROMPT, IMG)
        a = env.seen()['argv']
        assert a[a.index('--effort') + 1] == 'high'
        r = env.rows()[0]
        assert r['effort'] == 'high' and r['thinking_tokens'] == 2100
    finally:
        AG.set_effort('medium')


def test_effort_invalid_says_so():
    with pytest.raises(AG.AgentStop, match='не из'):
        AG.set_effort('turbo')
    assert AG.EFFORT == 'medium'


def _calls(*pairs):
    return [{'id': '%s__b' % s, 'ok': True, 'thinking_tokens': t} for s, t in pairs]


def test_effort_line_paid_from_journal_not_constant():
    """Платное — из журнала по ТЕМ ЖЕ листам (общие), не константа 5800."""
    rows = _calls(('a', 2000), ('b', 2200), ('c', 3000)) + [{'id': 'd__b', 'ok': False, 'thinking_tokens': 9999}, {'id': 'e__b', 'ok': True}]
    s = AG.effort_line(rows, {'a': 6000, 'b': 8000, 'z': 1})
    assert s == 'усилие medium; рассуждений на лист: агент 2100 / платный 7000 (по 2 общим листам из 3; агент по всем 3 листам — 2400)'
    assert '5800' not in s and '5 800' not in s
    s2 = AG.effort_line(rows, {'a': 100, 'b': 100})
    assert 'платный 100 ' in s2                                    # число меняется вместе с журналом — значит не константа


def test_effort_line_no_journal_says_not_measured():
    rows = _calls(('a', 2000), ('b', 2200))
    for paid in (None, {}):
        s = AG.effort_line(rows, paid)
        assert 'платный не меряется: нет журнала' in s and 'агент 2100 (по 2 листам)' in s
    assert 'в журнале нет этих листов' in AG.effort_line(rows, {'x': 5})
    assert 'нет данных' in AG.effort_line([]) and 'не меряется' in AG.effort_line([])


def test_paid_think_reads_same_sheets_last_ok_opus_only(tmp_path):
    def rec(i, model, rt, ok=True):
        return json.dumps({'id': i, 'model': model, 'ok': ok, 'usage': {'completion_tokens_details': {'reasoning_tokens': rt}}})
    p = tmp_path / 'calls.jsonl'
    p.write_text('\n'.join([rec('a__b', 'anthropic/claude-opus-5.5', 100), rec('a__b', 'anthropic/claude-opus-5.5', 200),       # повтор — последний
                            rec('b__b', 'anthropic/claude-sonnet-5.5', 999), rec('c__b', 'anthropic/claude-opus-5.5', 7, ok=False),
                            rec('z__b', 'anthropic/claude-opus-5.5', 55), 'не json', '']))
    assert AG.paid_think(str(p), ['a', 'b', 'c']) == {'a': 200}   # b — не Opus, c — сбой, z — не наш лист
    assert AG.paid_think(str(tmp_path / 'нет.jsonl'), ['a']) is None
    assert AG.paid_think(None, ['a']) is None


def test_count_outcomes_verified_needs_laid():
    """kazan-14793283 run2: «проверено» при «не легло» — в верные НЕ идёт."""
    def row(v, st):
        return {'opus': v, 'overlay': {'overlay_status': st} if st else {}}
    rows = [row('проверено', 'легло'), row('проверено', 'не легло'), row('проверено', 'частично'), row('проверено', None),
            row('звонок: П4', 'легло'), row('отказ: пустой ответ', None), row('сбой разбора: x', None)]
    c = AG.count_outcomes(rows)
    assert c['верно (проверено И легло)'] == 1
    assert c['проверено, но не легло/частично/не проверено'] == 3
    assert c['звонок'] == 1 and c['отказ/прочее'] == 2 and c['всего'] == 7
    assert 'верно (проверено И легло) 1' in AG.outcomes_line(rows)


def test_labels5_budget_cap_three_and_refusal():
    assert AG.labels5_budget(None, 33.0) == 3.0                    # по умолчанию $3
    assert AG.labels5_budget(1.5, 33.0) == 1.5
    assert AG.labels5_budget(3.0, 2.0) == 2.0                      # не больше остатка общего потолка
    with pytest.raises(AG.AgentStop, match='больше допустимых'):
        AG.labels5_budget(3.5, 33.0)                               # сверх 3 — отказ с причиной


def test_labels5_stops_over_cap_with_reason():
    assert AG.labels5_may_call(0.0, 3.0) is None
    assert AG.labels5_may_call(2.92, 3.0) is None                  # 2,92 + 0,07 ≤ 3
    assert AG.labels5_may_call(2.94, 3.0) is not None              # 2,94 + 0,07 > 3 — стоп
    assert 'потолок шага $3.00' in AG.labels5_may_call(2.95, 3.0)
    assert 'потолок шага' in AG.labels5_may_call(3.5, 3.0)


def test_save_input_jpegs_both_names_same_bytes(tmp_path):
    from PIL import Image                                          # нет PIL — тест падает громко, не пропускается
    im = Image.new('RGB', (40, 30), (200, 100, 50))
    paths = AG.save_input_jpegs(im, str(tmp_path), 'kazan-11904669')
    assert [os.path.basename(p) for p in paths] == ['kazan-11904669__b.jpg', 'kazan-11904669__d.jpg']
    assert open(paths[0], 'rb').read() == open(paths[1], 'rb').read()
    with pytest.raises(AG.AgentStop, match='ни одной'):
        AG.save_input_jpegs(im, str(tmp_path), 'x', variants=())


# ---- правка 27.11 (Fable НЕ принял 4ba7701c3): «верно» — по ВЕРДИКТУ ровно «проверено»; пересчёт готового прогона ----
def test_outcome_partial_not_ok_even_if_laid():
    """«проверено частично» + «легло» НЕ в «верно» (подписей не хватило); «проверено (справка …)» + «легло» — верно."""
    assert AG.outcome_of('проверено частично (только с объявлением)', 'легло') == AG.K_PART
    assert AG.outcome_of('проверено частично (только с объявлением) (справка: П8)', 'легло') == AG.K_PART
    assert AG.outcome_of('проверено (справка: П1,П2,П7з)', 'легло') == AG.K_OK
    assert AG.outcome_of('проверено', 'легло') == AG.K_OK
    assert AG.outcome_of('проверено', 'не легло') == AG.K_OK_NOLAID
    assert AG.outcome_of('проверено частично (только с объявлением)', 'не легло') == AG.K_PART      # вердикт решает, не наложение
    assert AG.outcome_of('проверено как-то иначе', 'легло') == AG.K_OTHER                           # незнакомое «проверено …» в «верно» не попадает
    assert AG.outcome_of('звонок П4', 'легло') == AG.K_BELL and AG.outcome_of('сбой разбора: x', None) == AG.K_OTHER


def test_count_outcomes_partial_is_separate_line():
    def row(v, st='легло'):
        return {'opus': v, 'overlay': {'overlay_status': st}}
    rows = [row('проверено (справка: П2)'), row('проверено'), row('проверено частично (только с объявлением)'),
            row('проверено частично (только с объявлением) (справка: П8)'), row('звонок П3')]
    c = AG.count_outcomes(rows)
    assert c[AG.K_OK] == 2 and c[AG.K_PART] == 2 and c[AG.K_BELL] == 1 and c['всего'] == 5
    assert 'проверено частично (только с объявлением) 2' in AG.outcomes_line(rows) and 'верно (проверено И легло) 2' in AG.outcomes_line(rows)


TSV_HEAD = 'лист\tOpus проверено/звонок\tGPT+сторож\tналожение (Opus)\tлишнее, м (тень)\n'


def _run_dir(tmp_path, rows, md_extra=''):
    d = tmp_path / 'run'
    d.mkdir()
    (d / 'table.tsv').write_text('# шапка\n' + TSV_HEAD + ''.join('%s\t%s\t—\t%s\t0.0\n' % r for r in rows), encoding='utf-8')
    (d / 'table.md').write_text('# шапка\n\n**Итого:** x\n\n**исходы: старая строка**\n\n**наложение: y**\n' + md_extra, encoding='utf-8')
    return d


def test_recount_new_folder_old_files_untouched(tmp_path):
    rows = [('s1', 'проверено (справка: П2)', 'легло'), ('s2', 'проверено частично (только с объявлением)', 'легло'),
            ('s3', 'проверено частично (только с объявлением) (справка: П8)', 'легло'), ('s4', 'звонок П3', 'легло'), ('s5', 'проверено', 'не легло')]
    d = _run_dir(tmp_path, rows)
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in d.iterdir()}
    out = tmp_path / 'пересчёт'
    c, old = AG.recount(str(d), str(out))
    assert old == 3 and c[AG.K_OK] == 1 and c[AG.K_PART] == 2 and c[AG.K_OK_NOLAID] == 1 and c[AG.K_BELL] == 1     # было 3 «верно» по подстроке → стало 1
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in d.iterdir()} == before                       # прогон не тронут
    md = (out / 'table.md').read_text(encoding='utf-8')
    assert 'старая строка' not in md and 'верно (проверено И легло) 1' in md and 'проверено частично (только с объявлением) 2' in md and 'ПЕРЕСЧЁТ' in md
    tsv = (out / 'iskhody.tsv').read_text(encoding='utf-8').splitlines()
    assert tsv[0] == 'лист\tвердикт\tналожение\tисход' and len(tsv) == 6 and tsv[2].endswith('\t' + AG.K_PART)
    assert json.loads((out / 'iskhody.json').read_text(encoding='utf-8'))['верно_по_старому_startswith'] == 3


def test_recount_refuses_to_overwrite_or_nest(tmp_path):
    d = _run_dir(tmp_path, [('s1', 'проверено', 'легло')])
    busy = tmp_path / 'занято'
    busy.mkdir()
    (busy / 'file').write_text('чужое')
    with pytest.raises(AG.AgentStop, match='не пуста'):
        AG.recount(str(d), str(busy))
    assert (busy / 'file').read_text() == 'чужое'
    with pytest.raises(AG.AgentStop, match='внутри прогона'):
        AG.recount(str(d), str(d / 'новая'))
    with pytest.raises(AG.AgentStop, match='внутри прогона'):
        AG.recount(str(d), str(d))


def test_recount_bad_table_says_so(tmp_path):
    d = tmp_path / 'bad'
    d.mkdir()
    (d / 'table.tsv').write_text('лист\tдругое\nx\ty\n', encoding='utf-8')
    with pytest.raises(AG.AgentStop, match='нет колонок'):
        AG.recount(str(d), str(tmp_path / 'o1'))
    (d / 'table.tsv').write_text('# только шапка\n', encoding='utf-8')
    with pytest.raises(AG.AgentStop, match='пуст'):
        AG.recount(str(d), str(tmp_path / 'o2'))
    assert not (tmp_path / 'o1' / 'table.md').exists()


def test_recount_cli(tmp_path):
    import subprocess
    d = _run_dir(tmp_path, [('s1', 'проверено частично (только с объявлением)', 'легло'), ('s2', 'проверено', 'легло')])
    r = subprocess.run([sys.executable, '-I', AG.__file__, '--recount', str(d), '--out', str(tmp_path / 'cli')], capture_output=True, text=True)
    assert r.returncode == 0 and 'было по подстроке: верно 2 → стало: верно 1, проверено частично 1' in r.stdout, r.stdout + r.stderr
    r2 = subprocess.run([sys.executable, '-I', AG.__file__, '--recount', str(d), '--out', str(tmp_path / 'cli')], capture_output=True, text=True)
    assert r2.returncode == 2 and 'отказ' in r2.stdout                                                               # второй раз в ту же папку — отказ
