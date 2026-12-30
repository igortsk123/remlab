"""Z1632: чертежи не-диванов — единица по общей ширине (без глубины), рубильник ВЫКЛ, ворота денег шага drawing_dims, потолок прогона.
Без сети, без базы и без платных вызовов: шлюз, скачивание и запись кэша подменены, реестр и рубильник читаются настоящие."""
import hashlib
import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
sys.path.insert(0, SCOUT)
import drawing_dims as DD  # noqa: E402
import drawing_mebel as M  # noqa: E402
import paid_control as PC  # noqa: E402


def ln(view, axis, typ, value, unit='см'):
    return {'view': view, 'axis': axis, 'type': typ, 'value': value, 'unit': unit, 'text': f'{value}'}


def rd(*lines, cf=1):
    return {'configurations': cf, 'lines': list(lines)}


W = ln('front', 'horizontal', 'overall', 80)
H = ln('front', 'vertical', 'overall', 90)
D = ln('top', 'vertical', 'overall', 85)


# ---------- критерий «чертёж принят ⇒ единица подтверждена» ----------
def test_принят_ширина_совпала():
    r = M.decide_unit(rd(W, H, D), 80.0, 90.0)
    assert r['outcome'] == 'unit-confirmed' and r['unit_confirmed'] and r['h_confirmed']
    assert r['w_read'] == 80.0 and r['dw'] == 0.0


def test_глубина_не_нужна_и_не_берётся():
    r = M.decide_unit(rd(W), 80.0, None)                         # ни глубины, ни высоты на чертеже
    assert r['outcome'] == 'unit-confirmed' and not r['h_confirmed'] and 'd' not in r


def test_подразмеры_сиденье_не_подтверждают():
    only_sub = rd(ln('front', 'horizontal', 'subdimension', 80), ln('front', 'horizontal', 'seat', 80))
    assert M.decide_unit(only_sub, 80.0, None)['outcome'] == 'no-overall-width'


def test_нет_общей_ширины():
    assert M.decide_unit(rd(H, D), 80.0, 90.0)['outcome'] == 'no-overall-width'
    assert M.decide_unit(rd(), 80.0, 90.0)['outcome'] == 'no-overall-width'


def test_ширина_не_равна_карточке():
    r = M.decide_unit(rd(ln('front', 'horizontal', 'overall', 95)), 80.0, None)
    assert r['outcome'] == 'width-mismatch' and not r['unit_confirmed'] and not r['unit_suspect']


def test_единица_карточки_подозрительна_x10():
    r = M.decide_unit(rd(ln('front', 'horizontal', 'overall', 60)), 600.0, None)        # в карточке 600 (мм?), на чертеже 60 см
    assert r['outcome'] == 'width-mismatch' and r['unit_suspect'] is True
    r3 = M.decide_unit(rd(ln('front', 'horizontal', 'overall', 800, 'см')), 80.0, None)   # на чертеже 800 см, в карточке 80
    assert r3['outcome'] == 'width-mismatch' and r3['unit_suspect'] is True


def test_мм_пересчитываются_в_см():
    r = M.decide_unit(rd(ln('front', 'horizontal', 'overall', 800, 'мм'), ln('front', 'vertical', 'overall', 900, 'mm')), 80.0, 90.0)
    assert r['outcome'] == 'unit-confirmed' and r['w_read'] == 80.0 and r['h_confirmed']


def test_общая_ширина_без_единицы_отказ():
    r = M.decide_unit(rd(ln('front', 'horizontal', 'overall', 80, None)), 80.0, None)
    assert r['outcome'] == 'no-unit' and not r['unit_confirmed']


def test_высота_без_единицы_ширину_не_мешает():
    r = M.decide_unit(rd(W, ln('front', 'vertical', 'overall', 90, None)), 80.0, 90.0)
    assert r['outcome'] == 'unit-confirmed' and not r['h_confirmed']


def test_несколько_вариантов_и_несколько_ширин():
    assert M.decide_unit(rd(W, cf=2), 80.0, None)['outcome'] == 'multi-variant'
    two = rd(W, ln('top', 'horizontal', 'overall', 120))
    assert M.decide_unit(two, 80.0, None)['outcome'] == 'multi-variant'
    same_twice = rd(W, ln('top', 'horizontal', 'overall', 80.4))                         # одна цифра на двух видах — одна ширина
    assert M.decide_unit(same_twice, 80.0, None)['outcome'] == 'unit-confirmed'


def test_высота_не_совпала_единицу_не_снимает():
    r = M.decide_unit(rd(W, ln('front', 'vertical', 'overall', 120)), 80.0, 90.0)
    assert r['outcome'] == 'unit-confirmed' and r['h_confirmed'] is False and r['h_read'] == [120.0]


def test_нет_ширины_в_карточке():
    assert M.decide_unit(rd(W), None, None)['outcome'] == 'no-card-width'
    assert M.decide_unit(rd(W), 0, None)['outcome'] == 'no-card-width'


def test_допуск_малых_изделий_уже_чем_у_диванов():
    assert M.tol_unit(40) == 1.5 and M.tol_unit(59.9) == 1.5
    assert M.tol_unit(60) == 3.0 and M.tol_unit(200) == 4.0
    assert M.tol_unit(100) == DD.tol(100) and M.tol_unit(200) == DD.tol(200)                 # от 60 см — как у диванов
    puf = rd(ln('front', 'horizontal', 'overall', 42.5))
    assert M.decide_unit(puf, 40.0, None)['outcome'] == 'width-mismatch'                      # 2,5 см у пуфа — не совпало
    assert M.decide_unit(rd(ln('front', 'horizontal', 'overall', 41.4)), 40.0, None)['outcome'] == 'unit-confirmed'
    assert M.decide_unit(rd(ln('front', 'horizontal', 'overall', 82.5)), 80.0, None)['outcome'] == 'unit-confirmed'   # 2,5 см у 80 — в допуске


# ---------- прогон: сухо / платно / кэш / потолок / ворота ----------
RAW = json.dumps({'configurations': 1, 'lines': [{'view': 'front', 'axis': 'horizontal', 'type': 'overall', 'value': 80,
                                                   'unit': 'см', 'text': '80 см'}]})
IMG = {'/a.jpg': b'AAA', '/b.jpg': b'BBB', '/c.jpg': b'CCC'}


def item(eid, url, w=80.0, h=None, role='кресло'):
    return {'mid': 114667, 'eid': eid, 'name': 'Кресло', 'role': role, 'w': w, 'h': h, 'url': url}


def fetch(url):
    return IMG[url]


class Ask:
    def __init__(self, cost=0.005, raw=RAW):
        self.n, self.cost, self.raw = 0, cost, raw

    def __call__(self, b):
        self.n += 1
        return {'raw': self.raw, 'usage': {}, 'finish': 'stop', 'cost_usd': self.cost, 'meta': {}}


def run(items, cache=None, **kw):
    saves = []
    kw.setdefault('fetch_fn', fetch)
    res, cnt = M.scan_unit(items, {} if cache is None else cache, save_fn=lambda c: saves.append(1), **kw)
    return res, cnt, saves


def test_сухо_ни_одного_вызова_и_кэш_не_пишется():
    ask = Ask()
    res, cnt, saves = run([item('1', '/a.jpg'), item('2', '/b.jpg')], paid=False, max_calls=5, ask_fn=ask)
    assert ask.n == 0 and not saves and cnt['miss'] == 2 and cnt['pending'] == 2 and cnt['calls'] == 0


def test_платно_читает_пишет_под_свой_тег_и_решает_кодом():
    ask, cache = Ask(), {}
    res, cnt, saves = run([item('1', '/a.jpg'), item('2', '/a.jpg'), item('3', '/b.jpg', w=99.0)], cache, paid=True, max_calls=10, ask_fn=ask)
    assert ask.n == 2 and cnt['calls'] == 2 and len(saves) == 2                               # одна картинка на два товара — один вызов
    assert [r['outcome'] for r in res] == ['unit-confirmed', 'unit-confirmed', 'width-mismatch']
    keys = list(cache['reads'])
    assert all(k.endswith(f'|{M.PROMPT_VER_M}|s{DD.SCHEMA_VER}') for k in keys) and not any(f'|{DD.PROMPT_VER}|' in k for k in keys)
    assert all(v['prompt_ver'] == M.PROMPT_VER_M and v['prompt_sha'] == M.PROMPT_SHA_M for v in cache['reads'].values())


def test_повторный_прогон_берёт_из_кэша_без_вызова():
    cache, ask = {}, Ask()
    run([item('1', '/a.jpg')], cache, paid=True, max_calls=5, ask_fn=ask)
    ask2 = Ask()
    res, cnt, _ = run([item('1', '/a.jpg')], cache, paid=True, max_calls=5, ask_fn=ask2)
    assert ask2.n == 0 and cnt['hit'] == 1 and res[0]['outcome'] == 'unit-confirmed'


def test_только_до_max_calls_и_only():
    ask = Ask()
    res, cnt, _ = run([item('1', '/a.jpg'), item('2', '/b.jpg'), item('3', '/c.jpg')], paid=True, max_calls=1, ask_fn=ask)
    assert ask.n == 1 and cnt['pending'] == 2
    sha_b = hashlib.sha256(IMG['/b.jpg']).hexdigest()
    ask = Ask()
    res, cnt, _ = run([item('1', '/a.jpg'), item('2', '/b.jpg')], paid=True, max_calls=5, only={sha_b[:12]}, ask_fn=ask)
    assert ask.n == 1 and res[1]['outcome'] == 'unit-confirmed' and res[0]['outcome'] == 'pending'


def test_потолок_прогона_по_фактической_цене():
    ask = Ask(cost=0.20)                                           # по 0,20: перед третьим 0,40 + оценка ≤ 0,50 — читает (итог 0,60), картинок больше нет
    items = [item(str(i), u) for i, u in enumerate(IMG, 1)]
    res, cnt, _ = run(items, paid=True, max_calls=10, ask_fn=ask, cap_usd=0.50)
    assert ask.n == 3 and cnt['cap_stop'] == 0
    ask = Ask(cost=0.30)                                           # по 0,30: перед третьим 0,60 + оценка > 0,50 — стоп, третья не читается
    res, cnt, _ = run(items, paid=True, max_calls=10, ask_fn=ask, cap_usd=0.50)
    assert ask.n == 2 and cnt['cap_stop'] == 1 and cnt['calls'] == 2 and cnt['pending'] == 1
    assert cnt['spent_usd_x10000'] == 6000


def test_потолок_нельзя_поднять_параметром():
    ask = Ask(cost=0.30)
    items = [item(str(i), u) for i, u in enumerate(IMG, 1)]
    res, cnt, _ = run(items, paid=True, max_calls=10, ask_fn=ask, cap_usd=5.0)
    assert ask.n == 2 and cnt['cap_stop'] == 1


def test_ворота_отказали_стоп_сразу_без_серии():
    def gate_closed(b):
        raise DD.GateStop('шаг не разрешён')
    res, cnt, saves = run([item('1', '/a.jpg'), item('2', '/b.jpg')], paid=True, max_calls=5, ask_fn=gate_closed)
    assert cnt['gate_stop'] == 1 and cnt['calls'] == 0 and not saves and cnt['pending'] == 2 and not cnt['stopped']


def test_сбои_модели_подряд_останавливают():
    def boom(b):
        raise RuntimeError('шлюз лёг')
    res, cnt, _ = run([item(str(i), u) for i, u in enumerate(IMG, 1)], paid=True, max_calls=9, ask_fn=boom)
    assert cnt['model-fail'] == 3 and cnt['calls'] == 3


def test_ответ_не_по_схеме_это_не_ответ():
    ask = Ask(raw='{"lines": []}')
    cache = {}
    res, cnt, saves = run([item('1', '/a.jpg')], cache, paid=True, max_calls=5, ask_fn=ask)
    assert res[0]['outcome'] == 'parse-fail' and not cache.get('reads') and cache['failed']


def test_без_чертежа_без_ширины_и_скачивание_упало():
    def fetch_bad(url):
        raise OSError('404')
    res, cnt, _ = run([item('1', None), item('2', '/a.jpg', w=None), item('3', '/a.jpg')], fetch_fn=fetch_bad, paid=False)
    assert [r['outcome'] for r in res] == ['no-drawing', 'no-drawing', 'download-fail'] and cnt['eligible'] == 3


# ---------- рубильник, реестр, ворота ----------
def test_рубильник_выключен_в_репозитории():
    assert M.mebel_vkl() is False
    assert json.load(open(M.RULE, encoding='utf-8'))['enabled'] is False


def test_рубильник_включён_только_настоящим_true(tmp_path):
    p = tmp_path / 'r.json'
    for txt, want in (('{"enabled": true}', True), ('{"enabled": "true"}', False), ('{"enabled": 1}', False), ('{"enabled": false}', False),
                      ('{}', False), ('не json', False)):
        p.write_text(txt, encoding='utf-8')
        assert M.mebel_vkl(str(p)) is want, txt
    assert M.mebel_vkl(str(tmp_path / 'net.json')) is False


def test_платный_режим_при_выключенном_рубильнике_отказ_до_базы_и_сети(monkeypatch, capsys):
    monkeypatch.setattr(M, 'mebel_vkl', lambda path=None: False)
    monkeypatch.setattr(M, 'eligible_mebel', lambda roli=None: pytest.fail('база не должна открываться'))
    monkeypatch.setattr(DD, 'load_cache', lambda required=False: pytest.fail('кэш не должен открываться'))
    assert M.main(['--mebel', '--paid', '--max-calls', '5']) == 2
    assert 'рубильник' in capsys.readouterr().out


def test_платный_режим_без_потолка_вызовов_отказ(monkeypatch, capsys):
    monkeypatch.setattr(M, 'mebel_vkl', lambda path=None: True)
    monkeypatch.setattr(M, 'eligible_mebel', lambda roli=None: pytest.fail('база не должна открываться'))
    assert M.main(['--mebel', '--paid']) == 2
    assert '--max-calls' in capsys.readouterr().out


def test_сухой_режим_работает_при_выключенном_рубильнике(monkeypatch, capsys):
    monkeypatch.setattr(DD, 'load_cache', lambda required=False: {})
    monkeypatch.setattr(M, 'eligible_mebel', lambda roli=None: [item('1', '/a.jpg')])
    monkeypatch.setattr(M, 'scan_unit', lambda *a, **k: _REAL_SCAN(*a, fetch_fn=fetch, **k))
    assert M.main(['--mebel']) == 0
    out = capsys.readouterr().out
    assert 'сухо' in out and 'pending 1' in out


_REAL_SCAN = M.scan_unit


def test_список_товаров_ограничивает_прогон(monkeypatch, tmp_path, capsys):
    sp = tmp_path / 's.tsv'
    sp.write_text('sku\tроль\n114667:2\tкресло\n\n114667:3\tстул\n', encoding='utf-8')
    assert M.read_spisok(str(sp)) == {'114667:2', '114667:3'}
    monkeypatch.setattr(DD, 'load_cache', lambda required=False: {})
    monkeypatch.setattr(M, 'eligible_mebel', lambda roli=None: [item('1', '/a.jpg'), item('2', '/b.jpg'), item('3', '/c.jpg')])
    monkeypatch.setattr(M, 'scan_unit', lambda items, *a, **k: _REAL_SCAN(items, *a, fetch_fn=fetch, **k))
    assert M.main(['--mebel', '--spisok', str(sp)]) == 0
    out = capsys.readouterr().out
    assert 'по списку: 2 товаров из 2' in out and 'eligible 2' in out


def test_пустой_или_нечитаемый_список_отказ_а_не_все_товары(monkeypatch, tmp_path, capsys):
    bad = tmp_path / 'b.tsv'
    bad.write_text('шапка\nничего\n', encoding='utf-8')
    with pytest.raises(ValueError):
        M.read_spisok(str(bad))
    monkeypatch.setattr(M, 'eligible_mebel', lambda roli=None: [item('1', '/a.jpg')])
    monkeypatch.setattr(DD, 'load_cache', lambda required=False: pytest.fail('кэш не должен открываться'))
    assert M.main(['--mebel', '--spisok', str(bad)]) == 2
    assert M.main(['--mebel', '--spisok', str(tmp_path / 'net.tsv')]) == 2
    assert 'список товаров не прочитан' in capsys.readouterr().out


def test_из_drawing_dims_main_флаг_mebel_идёт_в_модуль(monkeypatch):
    seen = []
    monkeypatch.setattr(M, 'main', lambda a: seen.append(a) or 0)
    assert DD.main(['--mebel', '--paid']) == 0 and seen == [['--mebel', '--paid']]


def test_реестр_шаг_drawing_dims_не_разрешён_и_не_в_долге():
    reg = json.load(open(os.path.join(SCOUT, 'rules', 'paid-steps.json'), encoding='utf-8'))
    st = reg['steps'][DD.STEP]
    assert st['allowed'] is False and st['cap_usd_day'] == 0.5
    assert 'drawing_dims.py' not in reg['ungated_legacy']
    d = PC.decide(DD.STEP, 0.01, rules=reg)
    assert not d.allowed and d.reason == 'step_not_allowed'


def test_реестр_разрешённый_шаг_предел_шага_держит():
    rules = {'steps': {DD.STEP: {'allowed': True, 'cap_usd_day': 0.5}}}
    assert PC.decide(DD.STEP, 0.10, rules=rules, step_spent_today=0.30).allowed
    d = PC.decide(DD.STEP, 0.10, rules=rules, step_spent_today=0.45)
    assert not d.allowed and d.reason == 'step_cap'


def test_ask_без_разрешения_шлюз_не_зовётся(monkeypatch):
    import openai_budget
    import llm_gateway
    monkeypatch.setattr(openai_budget, 'allow', lambda *a, **k: False)
    monkeypatch.setattr(llm_gateway, 'chat', lambda *a, **k: pytest.fail('платный вызов без разрешения ворот'))
    with pytest.raises(DD.GateStop):
        DD.ask(b'x')
    with pytest.raises(DD.GateStop):
        M.ask_m(b'x')


def test_ask_разрешён_пишет_фактическую_цену_и_свой_промпт(monkeypatch, tmp_path):
    import openai_budget
    import llm_gateway
    seen = {}
    monkeypatch.setattr(openai_budget, 'allow', lambda model, n, note='', step=None, **k: seen.update(step=step, note=note) or True)
    monkeypatch.setattr(openai_budget, 'SPEND_LOG', str(tmp_path / 'spend.jsonl'))
    monkeypatch.setattr(DD, 'prep_image', lambda b: b)

    def chat(model, msg, **k):
        seen['prompt'] = msg[0]['content'][0]['text']
        return {'choices': [{'message': {'content': RAW}, 'finish_reason': 'stop'}], 'usage': {'cost': 0.0123, 'prompt_tokens': 10, 'completion_tokens': 5}}
    monkeypatch.setattr(llm_gateway, 'chat', chat)
    a = M.ask_m(b'img')
    assert a['cost_usd'] == 0.0123 and seen['step'] == 'drawing_dims' and 'изделия мебели' in seen['prompt']
    row = json.loads(open(tmp_path / 'spend.jsonl', encoding='utf-8').read().strip())
    assert row['cost_usd'] == 0.0123 and row['est_usd'] is None and PC.step_of(row['note']) == 'drawing_dims'
    DD.ask(b'img')                                                  # диван: прежний промпт
    assert 'чертёж дивана' in seen['prompt']


# ---------- диваны не затронуты ----------
def test_диваны_ключ_кэша_и_промпт_прежние():
    assert DD.PROMPT_VER == 'drawing-dims-v1' and DD.SCHEMA_VER == 1
    assert DD.PROMPT_SHA == hashlib.sha1(DD.PROMPT.encode()).hexdigest()[:12] and DD.PROMPT.startswith('Это чертёж дивана')
    assert DD.cache_key('abc') == f'abc|{DD.MODEL}|drawing-dims-v1|s1'
    assert M.cache_key_m('abc') == f'abc|{DD.MODEL}|drawing-dims-v1m|s1' and M.PROMPT_M != DD.PROMPT


def test_диваны_решение_decide_как_раньше():
    r = DD.decide(rd(W, D), 80.0, None, 'прямой')
    assert r['outcome'] == 'accepted' and r['d'] == 85.0


def test_диван_scan_ворота_стоп_сразу():
    def closed(b):
        raise DD.GateStop('x')
    it = {'mid': 114667, 'eid': '1', 'w': 80.0, 'h': None, 'url': '/a.jpg', 'kind': 'прямой', 'side': None, 'name': 'Диван'}
    res, cnt = DD.scan([it], {}, paid=True, max_calls=5, fetch_fn=fetch, ask_fn=closed, save_fn=lambda c: None)
    assert cnt['gate_stop'] == 1 and cnt['calls'] == 0 and res[0]['outcome'] == 'pending'


def test_в_коде_нет_реальных_путей_логов():
    for f in ('drawing_mebel.py', 'drawing_dims.py'):
        s = open(os.path.join(SCOUT, f), encoding='utf-8').read()
        assert not re.search(r'remlab-logs|/home/', s), f
