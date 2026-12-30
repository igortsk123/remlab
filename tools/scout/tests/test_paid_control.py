"""Единый контроль платных вызовов (tools/scout/paid_control.py + openai_budget.allow, Z184): запрет без разрешения, потолок, повторная отправка."""
import json
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCOUT = HERE.parent
sys.path.insert(0, str(SCOUT))
import openai_budget as OB  # noqa: E402
import paid_control as PC  # noqa: E402

REAL = json.loads((SCOUT / 'rules' / 'paid-steps.json').read_text(encoding='utf-8'))
RULES = {'steps': {'a': {'allowed': True}, 'off': {'allowed': False, 'owner_word': 'нет'}, 'cap2': {'allowed': True, 'cap_usd_day': 2.0}}}


def d(step='a', plan=1.0, **kw):
    return PC.decide(step, plan, rules=RULES, **kw)


# ── чистое решение ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_без_разрешения_ничего_платного():
    assert d('нет-такого').reason == 'step_unknown' and not d('нет-такого').allowed
    assert d('off').reason == 'step_not_allowed' and not d('off').allowed
    assert PC.decide('a', 1.0, rules={'steps': {}}).reason == 'step_unknown'            # пустой или сломанный реестр = всё запрещено, не «можно всё»


def test_рубильник_главнее_всего():
    assert d('a', kill=True).reason == 'kill_switch'
    assert d('нет-такого', kill=True).reason == 'kill_switch'


def test_потолок_дня_и_шага():
    assert d(spent_today=4.5, plan=1.0, daily_cap=5.0).reason == 'daily_cap'
    assert d(spent_today=4.0, plan=1.0, daily_cap=5.0).allowed                          # ровно в лимит — можно
    assert d('cap2', step_spent_today=1.5, plan=1.0).reason == 'step_cap'
    assert d('cap2', step_spent_today=1.0, plan=1.0).allowed


def test_повторная_отправка_той_же_партии():
    assert d(key='k1', sent_keys={'k1'}).reason == 'duplicate_send'
    assert d(key='k2', sent_keys={'k1'}).allowed and d(key=None, sent_keys={'k1'}).allowed


def test_битый_реестр_читается_как_пустой(tmp_path):
    p = tmp_path / 'r.json'
    p.write_text('{не json', encoding='utf-8')
    assert PC.load_rules(str(p)) == {'steps': {}} and PC.load_rules(str(tmp_path / 'нет.json')) == {'steps': {}}


# ── ворота openai_budget.allow на файлах (в одноразовой папке; в сеть не ходим) ───────────────────────────────────────
@pytest.fixture
def gate(tmp_path, monkeypatch):
    reg = tmp_path / 'paid-steps.json'
    reg.write_text(json.dumps({'steps': {'enrich': {'allowed': True}, 'closed': {'allowed': False}}}), encoding='utf-8')
    monkeypatch.setattr(PC, 'RULES', str(reg))
    monkeypatch.setattr(PC, 'KILL_FILE', str(tmp_path / 'openai.off'))
    monkeypatch.setattr(PC, 'SENT_LOG', str(tmp_path / 'sent.jsonl'))
    monkeypatch.setattr(OB, 'SPEND_LOG', str(tmp_path / 'spend.jsonl'))
    monkeypatch.setattr(OB, '_cfg', lambda: {'daily_cap_usd': 5.0, 'models': {}, 'fallback_per_request_usd': 0.1})
    calls = []
    monkeypatch.setattr(OB.subprocess, 'run', lambda *a, **k: calls.append(a))          # alert.sh не зовём
    import urllib.request
    monkeypatch.setattr(urllib.request, 'urlopen', lambda *a, **k: (_ for _ in ()).throw(AssertionError('платный запрос!')))
    return tmp_path, calls


def blocked(tmp_path):
    p = tmp_path / 'spend.jsonl'
    return [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines()] if p.exists() else []


def test_allow_разрешённый_шаг_проходит(gate):
    assert OB.allow('gpt-5-mini', 3, note='enrich sync') is True


def test_allow_без_разрешения_отказ_и_строка_в_журнале(gate):
    tmp, _ = gate
    assert OB.allow('gpt-5-mini', 3, note='новый_шаг что-то') is False
    assert OB.allow('gpt-5-mini', 3, note='closed что-то') is False
    rows = blocked(tmp)
    assert [r['reason'] for r in rows] == ['step_unknown', 'step_not_allowed'] and all(r['blocked'] and r['n'] == 0 for r in rows)


def test_allow_рубильник_openai_off(gate):
    tmp, _ = gate
    (tmp / 'openai.off').write_text('', encoding='utf-8')
    assert OB.allow('gpt-5-mini', 1, note='enrich sync') is False
    assert blocked(tmp)[-1]['reason'] == 'kill_switch'
    (tmp / 'openai.off').rename(tmp / 'openai.off.снят')                                   # рубильник снят
    assert OB.allow('gpt-5-mini', 1, note='enrich sync') is True


def test_allow_потолок_дня_шлёт_тревогу_и_не_пускает(gate):
    tmp, alerts = gate
    (tmp / 'spend.jsonl').write_text(json.dumps({'ts': __import__('time').strftime('%Y-%m-%d %H:%M'), 'model': 'x', 'n': 1, 'cost_usd': 4.95, 'note': 'enrich'}) + '\n', encoding='utf-8')
    assert OB.allow('gpt-5-mini', 5, note='enrich batch') is False                       # 4.95 + 5×0.10 > 5.00
    assert alerts and blocked(tmp)[-1].get('blocked') is True


def test_allow_повторная_отправка_той_же_партии(gate):
    assert OB.allow('gpt-5-mini', 2, note='enrich batch', key='партия-1') is True
    assert OB.allow('gpt-5-mini', 2, note='enrich batch', key='партия-1') is False       # обрыв и повтор того же — второй раз не платим
    assert OB.allow('gpt-5-mini', 2, note='enrich batch', key='партия-2') is True


# ── реестр и места вызова ─────────────────────────────────────────────────────────────────────────────────────────────
def _src(rel):
    return (SCOUT / rel).read_text(encoding='utf-8')


def test_все_шаги_нынешних_allow_внесены_в_реестр():
    seen = set()
    for p in SCOUT.rglob('*.py'):
        rel = p.relative_to(SCOUT).as_posix()
        if rel.startswith(('tests/', 'salad/tests', 'node_modules/')) or rel in ('openai_budget.py', 'paid_control.py'):
            continue
        for ln in p.read_text(encoding='utf-8').splitlines():
            if re.search(r'(?<![A-Za-z_])_?(budget_)?allow\(', ln) and 'def ' not in ln and 'import' not in ln:
                for m in re.finditer(r"(?:note=f?|,\s*f?)['\"]([a-z][a-z_]*)[ '\"]", ln):
                    seen.add(m.group(1))
    assert seen >= {'enrich', 'style_score', 'judge', 'pack_qty', 'orient', 'pered', 'zerkalo', 'improve_probe', 'bedroom_golden'}, seen
    missing = sorted(s for s in seen if s not in REAL['steps'])
    assert not missing, f'платный шаг без записи в rules/paid-steps.json: {missing}'


def test_шаги_реестра_разрешены_как_были_и_нет_лишних_с_allowed_false():
    assert all(v['allowed'] is True for v in REAL['steps'].values())                      # на 28.12 запрещать нечего — поведение ночи не меняется
    assert all(v.get('owner_word') for v in REAL['steps'].values())                        # у каждого шага записано, на чьём слове он


def test_свои_ворота_salad_и_clore_на_месте():
    for name, g in REAL['own_gate'].items():
        for k in ('gate', 'money'):
            assert (SCOUT.parent.parent / g[k]).exists(), f'{name}: нет файла ворот {g[k]}'


def test_новое_платное_место_без_ворот_не_появится():
    """Файл с прямым адресом LLM или llm_gateway без allow( — только из списка долга `ungated_legacy`; список лишь уменьшается."""
    url = re.compile(r"ai-gateway\.vercel\.sh|api\.openai\.com|from llm_gateway import|import llm_gateway")
    infra = set(REAL['infrastructure'])
    found = set()
    for p in SCOUT.rglob('*'):
        if p.suffix not in ('.py', '.sh') or not p.is_file():
            continue
        rel = p.relative_to(SCOUT).as_posix()
        if rel.startswith(('tests/', 'node_modules/')) or rel in infra or '/tests' in rel or Path(rel).name.startswith(('tests_', 'test_')):
            continue
        s = p.read_text(encoding='utf-8', errors='replace')
        if url.search(s) and not re.search(r'(?<![A-Za-z_])_?(budget_)?allow\(', s):
            found.add(rel)
    legacy = set(REAL['ungated_legacy'])
    new = sorted(found - legacy)
    fixed = sorted(legacy - found)
    assert not new, f'новое платное место без openai_budget.allow и без записи в реестре: {new}'
    assert not fixed, f'место уже с воротами или удалено — вычеркни из ungated_legacy: {fixed}'


# ── Z475: ключ партии пакетных шагов за рубильником (по умолчанию ВЫКЛ — ключ не передаётся) ─────────────────────────────
ON = {'duplicate_key': {'enabled': True, 'steps': ['enrich', 'pack_qty', 'orient']}}


def test_рубильник_ключа_партии_выключен_и_без_него_ключа_нет():
    assert REAL['duplicate_key']['enabled'] is False                                      # включает только директор/владелец
    assert set(REAL['duplicate_key']['steps']) <= set(REAL['steps'])
    assert PC.partiya_key('enrich', 'm', ['a'], rules=REAL) is None and PC.partiya_key('enrich', 'm', ['a'], rules={}) is None
    assert PC.partiya_key('judge', 'm', ['a'], rules=ON) is None                          # шаг не из списка — как раньше


def test_ключ_партии_зависит_от_входа_а_не_от_порядка():
    k = PC.partiya_key('enrich', 'm', ['b', 'a'], 'batch', rules=ON)
    assert k == PC.partiya_key('enrich', 'm', ['a', 'b'], 'batch', rules=ON) and k.startswith('enrich:')
    assert len({k, PC.partiya_key('enrich', 'm', ['a'], 'batch', rules=ON), PC.partiya_key('enrich', 'x', ['a', 'b'], 'batch', rules=ON),
                PC.partiya_key('enrich', 'm', ['a', 'b'], 'sync', rules=ON)}) == 4


def test_повтор_той_же_партии_отказ_а_после_forget_проходит(gate):
    k = PC.partiya_key('enrich', 'gpt-5-mini', ['1:a', '2:b'], 'batch', rules=ON)
    assert OB.allow('gpt-5-mini', 2, batch=True, note='enrich batch', key=k) is True
    assert OB.allow('gpt-5-mini', 2, batch=True, note='enrich batch', key=k) is False     # повтор того же входа — второй раз не платим
    assert [b['reason'] for b in blocked(gate[0])] == ['duplicate_send']
    PC.forget(k)                                                                          # оборвалось до отправки — ключ снят
    assert OB.allow('gpt-5-mini', 2, batch=True, note='enrich batch', key=k) is True


def test_пакетные_шаги_передают_key_в_allow():
    for rel in ('enrich.py', 'pack_qty.py', 'orient_worker.py'):
        lines = [ln for ln in _src(rel).splitlines() if re.search(r'(?<![A-Za-z_])_?(budget_)?allow\(', ln) and 'def ' not in ln and 'import' not in ln]
        assert lines and all('key=' in ln for ln in lines), (rel, lines)
