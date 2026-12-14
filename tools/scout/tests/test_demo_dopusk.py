#!/usr/bin/env python3
"""Ворота наборов /demo (`demo_dopusk.py`, otvet-59 §6): без сети, базы и настоящей галереи."""
import json
import os
import subprocess
import sys

SCOUT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SCOUT)
import remlab_tmp  # noqa: E402

remlab_tmp.use('test_demo_dopusk')   # временное теста — на диске, не в /tmp; папка убирается при выходе
import tempfile  # noqa: E402

import demo_dopusk as D  # noqa: E402

FAILS = []


def ok(cond, what):
    print(('ok   ' if cond else 'FAIL ') + what)
    if not cond:
        FAILS.append(what)


def item(sid, role='стеллаж', price=100):
    return {'role': role, 'sku': {'sid': sid, 'msid': sid, 'price': price, 'name': sid}}


def data(*items, decor=(), price=None):
    feeds = {'стеллаж': [{'sid': '1_old', 'price': price}]} if price else {}
    return {'variants': [{'id': 'set1', 'items': list(items), 'decor': list(decor)}], 'feeds': feeds}


SHA = {'1_old': 'aaa', '1_new': 'bbb', '1_lamp': 'ccc'}
ALLOWED = {('1_old', 'aaa'), ('1_lamp', 'ccc')}


def gate(new, prev=None, rejected=frozenset(), state=None, sha=SHA, available=lambda s: True):
    state = {} if state is None else state
    waiting, lines = D.gate(new, prev, ALLOWED, rejected, state, sha_of=lambda m: sha.get(m, '-'), available=available)
    return [x['sku']['sid'] for x in new['variants'][0]['items'] + new['variants'][0]['decor']], waiting, lines


# (а) новый предмет вне списка не попадает, набор держится
new = data(item('1_new'), price=150)
got, waiting, lines = gate(new, state={'set1': data(item('1_old'))['variants'][0]})
ok(got == ['1_old'] and list(waiting) == [('1_new', 'bbb')], '(а) новый вне списка не попал, набор прежний, предмет ждёт глаза')
new = data(item('1_new'), price=150)
new['variants'][0]['items'] = [item('1_new')]
gate(new, state={'set1': data(item('1_old'))['variants'][0]})
ok(new['variants'][0]['items'][0]['sku']['price'] == 150, '(а) цена в прежнем наборе — свежая')
# та же вещь с перекрашенной моделью — тоже новая
got, waiting, _ = gate(data(item('1_old')), state={'set1': data(item('1_old'))['variants'][0]}, sha={'1_old': 'zzz'})
ok(list(waiting) == [('1_old', 'zzz')] and got == [], '(а) другая модель того же товара — не допущена')

# (б) брак из журнала не попадает, даже если он в списке и в прежнем наборе
lamp = item('1_lamp', 'люстра')
old = data(item('1_old'), decor=[lamp])['variants'][0]
got, waiting, lines = gate(data(item('1_old'), decor=[item('1_lamp', 'люстра')]), rejected={'1:lamp'}, state={'set1': old})
ok(got == ['1_old'] and not waiting and any('место пустое' in x for x in lines), '(б) брак снят, хотя есть в списке и в наборе')

# (в) отмывание: предмет из текущей версии сайта, но вне списка — не проходит
got, waiting, lines = gate(data(item('1_new')), prev=data(item('1_new')))
ok(got == [] and ('1_new', 'bbb') in waiting and any(x.startswith('DIGEST:!') for x in lines), '(в) «уже стоит на сайте» не допуск')
got, _, _ = gate(data(item('1_new')), prev=data(item('1_old')))
ok(got == ['1_old'], '(в) прежний набор из допущенных берётся и без файла наборов')

# снятое с продажи в возвращённом наборе видно
old = data(item('1_old'), decor=[item('1_lamp', 'люстра')])['variants'][0]
got, _, lines = gate(data(item('1_new')), state={'set1': old}, available=lambda s: False)
ok(got == ['1_old'] and sum('снят с продажи' in x for x in lines) == 2, 'снятое: мебель стоит с ❗, декор убран')


def sofa(sid, w, d=90):
    return {'role': 'диван', 'x': 10, 'y': 20, 'rot': 0, 'w': w, 'd': d, 'sku': {'sid': sid, 'msid': sid}}


# замена по месту: брак или снятое — первый допущенный той же роли, не крупнее; крупнее не берём
for sofas, rej, avail, want, name in (
        ([sofa('1_fit', 190), sofa('1_big', 230)], {'1:lamp'}, lambda s: True, '1_fit', 'брак → допущенный по размеру'),
        ([sofa('1_fit', 190)], frozenset(), lambda s: s != '1_lamp', '1_fit', 'снятый → допущенный'),
        ([sofa('1_big', 230)], {'1:lamp'}, lambda s: True, None, 'крупнее — не берём, место пустое')):
    allow = ALLOWED | {(s['sku']['sid'], '-') for s in sofas}
    state = {'set1': data(sofa('1_lamp', 200))['variants'][0], 'set2': {'id': 'set2', 'items': sofas, 'decor': []}}
    new = data(sofa('1_lamp' if rej else '1_new', 200))   # снятое ищется в возвращённом наборе
    D.gate(new, None, allow, rej, state, sha_of=lambda m: SHA.get(m, '-'), available=avail)
    got = new['variants'][0]['items']
    ok([x['sku']['sid'] for x in got] == ([want] if want else []), 'замена по месту: ' + name)
    if want:
        ok((got[0]['x'], got[0]['y'], got[0]['w']) == (10, 20, 190), 'замена по месту: место прежнее, размер нового')

# (г) нет списка — выкладки нет; и сама проверка перед выкладкой
box = tempfile.mkdtemp()
env = dict(os.environ, DEMO_DOPUSK=os.path.join(box, 'net.json'), DEMO_DOPUSK_NO_DB='1', DEMO_DOPUSK_GALLERY=box,
           DEMO_DOPUSK_STATE=os.path.join(box, 'nabory.json'), DEMO_DOPUSK_WAIT=os.path.join(box, 'zhdut.json'),
           MESH_DECISIONS=os.path.join(box, 'zhurnal.jsonl'))
dd = os.path.join(box, 'demo-data.json')


def put(path, obj):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False)


def run(*args):
    return subprocess.run([sys.executable, os.path.join(SCOUT, 'demo_dopusk.py'), *args], capture_output=True, text=True, env=env)


put(dd, data(item('1_old')))
r = run('--check', dd)
ok(r.returncode == 1 and 'не читается' in r.stdout, '(г) файла списка нет — отказ')
os.environ['DEMO_DOPUSK'] = env['DEMO_DOPUSK']
try:
    D.apply(data(item('1_old')), None)
    ok(False, '(г) сборка без списка должна падать')
except D.NoList:
    ok(True, '(г) сборка без списка падает')
put(env['DEMO_DOPUSK'], {'items': []})
ok(run('--check', dd).returncode == 1, '(г) пустой список — отказ')
ok(run('--posev', dd).returncode == 1, 'посев поверх списка — отказ')
env['DEMO_DOPUSK'] = os.path.join(box, 'spisok.json')
ok(run('--posev', dd).returncode == 0 and run('--check', dd).returncode == 0, 'посев → проверка проходит')
put(dd, data(item('1_new')))
r = run('--check', dd)
ok(r.returncode == 1 and '1_new' in r.stdout, 'проверка называет недопущенный предмет')
put(env['DEMO_DOPUSK_WAIT'], [{'sid': '1_new', 'sha': '-', 'role': 'стеллаж', 'name': 'n'}])
ok(run('--godno', '1_нет').returncode == 1, '«годен» чужому артикулу — отказ')
ok(run('--godno', '1_new').returncode == 0 and run('--check', dd).returncode == 0, 'после «годен» предмет проходит')

publish = open(os.path.join(SCOUT, 'publish_demo.sh'), encoding='utf-8').read()
ok('demo_dopusk.py" --check' in publish, 'выкладка /demo зовёт проверку')
build = open(os.path.join(SCOUT, 'flat215_demo.py'), encoding='utf-8').read()
ok('_DOP.apply(data, prev)' in build, 'сборка витрины зовёт ворота')

print(f'\nПАДЕНИЙ: {len(FAILS)}')
sys.exit(1 if FAILS else 0)
