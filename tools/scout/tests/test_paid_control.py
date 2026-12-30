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
    # на 28.12 запрещать нечего — поведение ночи не меняется; с Z1632 один шаг заведён ЗАПРЕЩЁННЫМ: чтение чертежей `drawing_dims`
    # (ручной запуск, ночью не зовётся: refresh_daily.sh берёт только --cache-only) — включит директор; других allowed=false быть не должно
    assert {k for k, v in REAL['steps'].items() if v['allowed'] is not True} == {'drawing_dims'}
    assert REAL['steps']['drawing_dims']['allowed'] is False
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


# ── Z487: обрыв/отказ ДО платного ответа снимает ключ партии (повтор проходит), ответ модели — ключ держит ───────────────────
@pytest.fixture
def dup_on(gate, monkeypatch):
    reg = {'steps': {k: {'allowed': True} for k in ('enrich', 'pack_qty', 'orient')},
           'duplicate_key': {'enabled': True, 'steps': ['enrich', 'pack_qty', 'orient']}}
    monkeypatch.setattr(PC, 'load_rules', lambda path=None: reg)
    return gate[0]


ITEMS = [{'mid': 1, 'eid': 'a', 'name': 'Стул Венский', 'desc': '', 'img': ''}]


def test_enrich_sync_все_отказали_ключ_снят_ответ_есть_ключ_держит(dup_on, monkeypatch):
    import enrich as E
    seen = []
    monkeypatch.setattr(E, '_key', lambda: 'k')
    monkeypatch.setattr(E, 'save', lambda *a, **k: None)
    monkeypatch.setattr(E, 'extract', lambda it: {})
    monkeypatch.setattr(E, 'quality', lambda a, b: 1.0)
    monkeypatch.setattr(E, 'ask', lambda it, key, model, vision: seen.append(1))               # все запросы отказали: None
    E.run_sync(ITEMS, 'gpt-5-mini'); E.run_sync(ITEMS, 'gpt-5-mini')
    assert len(seen) == 2                                                                      # ключ снят — повтор прошёл
    monkeypatch.setattr(E, 'ask', lambda it, key, model, vision: seen.append(1) or {'ok': 1})   # ответ получен
    E.run_sync(ITEMS, 'gpt-5-mini'); E.run_sync(ITEMS, 'gpt-5-mini')
    assert len(seen) == 3                                                                      # второй раз — duplicate_send, запроса нет


def test_enrich_sync_обрыв_до_ответа_снимает_ключ(dup_on, monkeypatch):
    import enrich as E
    monkeypatch.setattr(E, '_key', lambda: 'k')
    def boom(it, key, model, vision):
        raise KeyboardInterrupt
    monkeypatch.setattr(E, 'ask', boom)
    with pytest.raises(KeyboardInterrupt):
        E.run_sync(ITEMS, 'gpt-5-mini')
    monkeypatch.setattr(E, 'ask', lambda it, key, model, vision: None)
    E.run_sync(ITEMS, 'gpt-5-mini')                                                            # не отказ duplicate_send
    assert not [b for b in blocked(dup_on) if b.get('reason') == 'duplicate_send']


def test_enrich_batch_обрыв_до_первой_части_снимает_ключ_после_неё_держит(dup_on, monkeypatch, tmp_path):
    import enrich as E
    monkeypatch.setattr(E, 'HERE', str(tmp_path))
    def not_sent(items, pkey, ids):
        raise RuntimeError('нет сети')
    monkeypatch.setattr(E, '_batch_send', not_sent)
    for _ in range(2):                                                                         # оба раза допуск пройден: ключ снимается
        with pytest.raises(RuntimeError):
            E.run_batch(ITEMS)
    def half_sent(items, pkey, ids):
        ids.append('batch_1')                                                                  # первая часть ушла и оплачена
        raise RuntimeError('обрыв на второй части')
    monkeypatch.setattr(E, '_batch_send', half_sent)
    with pytest.raises(RuntimeError):
        E.run_batch(ITEMS)
    with pytest.raises(SystemExit) as e:
        E.run_batch(ITEMS)                                                                     # ключ держит: duplicate_send → sys.exit(3)
    assert e.value.code == 3


def _pack(monkeypatch, P, answer):
    monkeypatch.setattr(P, 'db', lambda *a, **k: [])
    monkeypatch.setattr(P, 'candidates', lambda *a, **k: [dict(x) for x in ITEMS])
    monkeypatch.setattr(P, 'save', lambda *a, **k: None)
    monkeypatch.setattr(P, 'report', lambda *a, **k: None)
    monkeypatch.setattr(P, 'ask_vision', answer)
    monkeypatch.setattr(sys, 'argv', ['pack_qty'])
    return P.main()


def test_pack_qty_без_ответа_ключ_снят_с_ответом_держит(dup_on, monkeypatch):
    import pack_qty as P
    calls = []
    _pack(monkeypatch, P, lambda name, img: calls.append(1))                                   # модель молчит
    _pack(monkeypatch, P, lambda name, img: calls.append(1))
    assert len(calls) == 2
    good = lambda name, img: calls.append(1) or {'pack_qty': 2, 'confidence': 0.9, 'why': 'x'}
    _pack(monkeypatch, P, good); _pack(monkeypatch, P, good)
    assert len(calls) == 3


def _orient(monkeypatch, tmp_path, O, vlm_answers):
    use = []
    res_dir = tmp_path / 'shadow'
    monkeypatch.setattr(O, 'pending_meshes', lambda *a, **k: [('rk', 'sku', 'g1')])
    monkeypatch.setattr(O.subprocess, 'run', lambda *a, **k: (res_dir.mkdir(exist_ok=True), (res_dir / '_batch.json').write_text('{"g1": {"R": 1}}'),
                                                              type('R', (), {'returncode': 0, 'stderr': ''})())[2])
    monkeypatch.setattr(O, 'published_orient', lambda: None)
    monkeypatch.setattr(O, 'state_index', lambda: (set(), set(), {}))
    monkeypatch.setattr(O, 'yaw_guard', lambda res, *a: res)
    monkeypatch.setattr(O, 'store', lambda *a, **k: None)
    monkeypatch.setattr(O, 'overlay_row', lambda res: [])
    def decide(sku, glb, inf, use_vlm):
        use.append(use_vlm)
        return {'status': 'auto_resolved', 'evidence': {'vlm': {'side': 'перед' if vlm_answers and use_vlm else None}}}
    monkeypatch.setattr(O, 'decide', decide)
    O.run(10, True, shadow=str(res_dir))
    return use


def test_orient_vlm_упал_ключ_снят_ответил_ключ_держит(dup_on, monkeypatch, tmp_path):
    import orient_worker as O
    assert _orient(monkeypatch, tmp_path, O, False) == [True]
    assert _orient(monkeypatch, tmp_path, O, False) == [True]                                  # VLM упал — повтор той же пачки с VLM прошёл
    assert _orient(monkeypatch, tmp_path, O, True) == [True]
    assert _orient(monkeypatch, tmp_path, O, True) == [False]                                  # ответил — повтор того же входа: без VLM (duplicate_send)


# ── Z512: общий рубильник платного (stop_all) — Salad, Clore, RunPod и LLM; тесты на подмене, сети нет ─────────────────────────
def _stop_rules(tmp_path, monkeypatch, **kw):
    p = tmp_path / 'paid-steps.json'
    p.write_text(json.dumps({'steps': {'a': {'allowed': True}}, **kw}), encoding='utf-8')
    monkeypatch.setattr(PC, 'RULES', str(p))
    return p


@pytest.fixture
def bez_seti(monkeypatch):
    import urllib.request

    def net(*a, **k):
        raise AssertionError('при stop_all в сеть ходить нельзя')
    monkeypatch.setattr(urllib.request, 'urlopen', net)


def test_stop_all_в_реестре_выключен_по_умолчанию():
    assert REAL['stop_all'] is False and PC.stop_all() == ''                              # настоящий файл репозитория: рубильник ВЫКЛ


def test_stop_all_llm_главнее_всего_и_ключ_не_false_это_стоп():
    for v in (True, 'да', 1):
        r = PC.decide('a', 1.0, rules={**RULES, 'stop_all': v})
        assert not r.allowed and r.reason == 'stop_all', v
    assert PC.decide('нет-такого', 1.0, rules={**RULES, 'stop_all': True}, kill=True).reason == 'stop_all'
    assert PC.decide('a', 1.0, rules={**RULES, 'stop_all': False}).allowed
    assert PC.decide('a', 1.0, rules=RULES).allowed                                       # старая копия реестра без ключа — не стоп


def test_stop_all_читается_для_каналов_с_воротами(tmp_path, monkeypatch):
    p = _stop_rules(tmp_path, monkeypatch, stop_all=False)
    assert PC.stop_all() == ''
    p = _stop_rules(tmp_path, monkeypatch)
    assert PC.stop_all() == ''                                                            # ключа нет
    _stop_rules(tmp_path, monkeypatch, stop_all=True)
    assert 'рубильник' in PC.stop_all()
    (tmp_path / 'paid-steps.json').write_text('{', encoding='utf-8')
    assert 'не прочитан' in PC.stop_all()                                                 # битый реестр — стоп, не «можно»
    assert 'не прочитан' in PC.stop_all(str(tmp_path / 'нет.json'))


def test_stop_all_check_не_пишет_ключ_партии(tmp_path, monkeypatch):
    p = _stop_rules(tmp_path, monkeypatch, stop_all=True)
    sent = tmp_path / 'sent.jsonl'
    d = PC.check('a', 1.0, key='k1', rules_path=str(p), kill_path=str(tmp_path / 'нет'), sent_path=str(sent))
    assert d.reason == 'stop_all' and not sent.exists()


def test_stop_all_ворота_salad_не_создают_группу(tmp_path, monkeypatch):
    sys.path.insert(0, str(SCOUT / 'salad'))
    import salad_ceiling as SC

    class MG:
        calls = 0

        def api(self, *a, **k):
            MG.calls += 1
            raise OSError('сети нет')
    _stop_rules(tmp_path, monkeypatch, stop_all=True)
    ok, why = SC.admit(MG(), 'g1', 1, d=str(tmp_path))
    assert not ok and 'рубильник' in why and MG.calls == 0                                # до списка групп и резерва не дошли
    _stop_rules(tmp_path, monkeypatch, stop_all=False)
    ok, why = SC.admit(MG(), 'g1', 1, d=str(tmp_path))
    assert not ok and 'рубильник' not in why and MG.calls == 1                            # рубильник выключен — ворота работают как раньше (тут откажут по чтению списка)


def test_stop_all_clore_create_order_до_сети(tmp_path, monkeypatch, bez_seti):
    sys.path.insert(0, str(SCOUT / 'clore'))
    import clore_api as CA
    calls = []
    c = CA.Clore('k', transport=lambda *a, **k: calls.append(a) or (200, {'code': 0}), sleep=lambda s: None, papka_spiskov=str(tmp_path))
    _stop_rules(tmp_path, monkeypatch, stop_all=True)
    with pytest.raises(CA.CloreError, match='рубильник'):
        c.create_order({'renting_server': 1})
    assert not calls
    _stop_rules(tmp_path, monkeypatch, stop_all=False)
    with pytest.raises(CA.CloreError, match='нет белой'):                                 # дальше работает прежний замок белого списка
        c.create_order({'renting_server': 1})


def test_stop_all_runpod_под_не_создаётся(tmp_path, monkeypatch, bez_seti):
    sys.path.insert(0, str(SCOUT / 'stablegen'))
    sys.path.insert(0, str(SCOUT / 'runpod' / 'ultratex'))
    import runpod_trial as RT
    import sg_runpod as SG
    calls = []
    rt = RT.Api('k', transport=lambda *a: calls.append(a) or (200, b'{}'))
    sg = SG.Api('k')
    _stop_rules(tmp_path, monkeypatch, stop_all=True)
    assert rt.call('POST', '/pods', {})[0] == -1 and sg.call('POST', '/v2/pods', {})[0] == -1 and not calls
    assert 'рубильник' in rt.call('POST', '/pods', {})[1]['raw'] and 'рубильник' in sg.call('POST', '/v2/pods', {})[1]['error']
    assert rt.call('GET', '/pods')[0] == 200 and calls                                    # чтение и остановка пода не блокируются
    assert rt.call('DELETE', '/pods/1')[0] == 200
