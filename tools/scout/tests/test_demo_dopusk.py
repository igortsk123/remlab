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


def lenta():
    """Ленты, каталог спальни и комплекты с одним забракованным диваном (1:bad)."""
    p = lambda sid, w, **k: dict({'sid': sid, 'msid': sid, 'w': w, 'url': 'u/' + sid, 'img': 'i', 'price': w}, **k)
    kit = lambda *rows: {'roles': {r: {'w': c['w'], 'url': c['url'], 'price': c['price']} for r, c in rows}, 'sum': 0}
    bad, small, big = p('1_bad', 190), p('1_fit', 180), p('1_big', 240)
    bed = p('1_bedbad', 160)
    return {'feeds': {'диван': [bad, small, big], 'стул': [p('1_other', 40, msid='1_bad')]}, 'sofa_feed': [bad, small, big],
            'bedroom_catalog': {'roles': {'кровать': [bed]}},
            'sets': [kit(('диван', bad), ('стул', p('1_x', 40))), kit(('кровать', bed)), kit(('диван', big))], 'variants': []}


D_BAD = {'1:bad', '1:bedbad'}
d = lenta()
lines = D.clean_lanes(d, D_BAD)
ok([x['sid'] for x in d['feeds']['диван']] == ['1_fit', '1_big'] and [x['sid'] for x in d['sofa_feed']] == ['1_fit', '1_big'],
   'забракованного нет в ленте и в ленте диванов')
ok('стул' not in d['feeds'] and d['bedroom_catalog']['roles']['кровать'] == [], 'брак по модели; каталог комнаты тоже чистится')
ok([sorted(k['roles']) for k in d['sets']] == [['диван', 'стул'], ['диван']] and d['sets'][0]['roles']['диван']['url'] == 'u/1_fit'
   and d['sets'][0]['sum'] == 220, 'комплект: замена не шире; без замены комплект снят; сумма пересчитана')
ok('убрано забракованного: 3' in lines[0] and not D.lane_brak(d, D_BAD), 'строка журнала и чисто после')
only_kit = {'feeds': {}, 'sets': [{'roles': {'диван': {'sid': '1_bad', 'url': 'u/x'}}}]}
ok([p['sid'] for p in D.lane_brak(only_kit, D_BAD)] == ['1_bad'], 'брак только в комплекте — --check его видит')
ok(D.clean_lanes(lenta(), frozenset()) == [], 'брака нет — ничего не трогаем')
sha = lambda m: '-' if m == '1_big' else 's'
os.environ['DEMO_DOPUSK_LENTA'] = os.path.join(tempfile.mkdtemp(), 'lenta.json')
ok('новых моделей в лентах: 1 ' in D.new_in_lanes(d, set(), sha) and 'базы ленты' in D.new_in_lanes(d, set(), sha),
   'без базы считаются все модели без глаза (товары без модели не в счёт)')
ok('новых моделей в лентах: 0 ' in D.new_in_lanes(d, {('1_fit', 's')}, sha), 'допущенная модель — не новая')
with open(os.environ['DEMO_DOPUSK_LENTA'], 'w', encoding='utf-8') as f:
    json.dump({'models': [['1_fit', 's']]}, f)
ok('новых моделей в лентах: 0 ' in D.new_in_lanes(d, set(), sha), 'бывшая в ленте до 14.12 — не новая')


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
        ([sofa('1_big', 230)], {'1:lamp'}, lambda s: True, None, 'крупнее — не берём, место пустое, набор выходит')):
    allow = ALLOWED | {(s['sku']['sid'], '-') for s in sofas}
    state = {'set1': data(sofa('1_lamp', 200))['variants'][0], 'set2': {'id': 'set2', 'items': sofas, 'decor': []}}
    new = data(sofa('1_lamp' if rej else '1_new', 200))   # снятое ищется в возвращённом наборе
    D.gate(new, None, allow, rej, state, sha_of=lambda m: SHA.get(m, '-'), available=avail)
    got = [x for v in new['variants'] for x in v['items']]
    ok([x['sku']['sid'] for x in got] == ([want] if want else []), 'замена по месту: ' + name)
    ok(not new.get('incomplete_styles') and len(new['variants']) == 1, 'набор не скрывается ни с заменой, ни без: ' + name)
    if want:
        ok((got[0]['x'], got[0]['y'], got[0]['w']) == (10, 20, 190), 'замена по месту: место прежнее, размер нового')


# гостиная без дивана НЕ скрывается (владелец TG 5697, 16.12): выходит с пустым местом, в обходе ❗; набор без дивана не запоминается как допущенный
def room(vid, style, *items, room_id=None):
    return dict({'id': vid, 'style': style, 'items': list(items), 'decor': []}, **({'room_id': room_id} if room_id else {}))


rug = {'role': 'ковёр', 'sku': {'sid': '1_old', 'msid': '1_old'}}
state = {'set7': room('set7', 'минимализм', sofa('1_lamp', 200), rug)}
for night in (1, 2):
    new = {'variants': [room('set7', 'минимализм', sofa('1_lamp', 200), rug), room('set1', 'сканди', rug),
                        room('bedroom-1', 'лофт', sofa('1_lamp', 200), room_id='bedroom-1')], 'incomplete_styles': []}
    _w, log = D.gate(new, None, ALLOWED, {'1:lamp'}, state, sha_of=lambda m: SHA.get(m, '-'), available=lambda s: True)
    ok([v['id'] for v in new['variants']] == ['set7', 'set1', 'bedroom-1'], f'ночь {night}: гостиная без дивана выходит, остальные на месте')
    ok(not new['incomplete_styles'], f'ночь {night}: ни один стиль не скрыт (incomplete_styles пуст)')
    ok(not D.has_sofa(new['variants'][0]), f'ночь {night}: на витрине место дивана пустое — забракованный не показан')
    ok(any('set7' in line and 'без дивана' in line for line in log), f'ночь {night}: строка ❗ в обходе есть')
    ok(D.has_sofa(state['set7']), f'ночь {night}: набор без дивана не запомнен как допущенный')
# диван снят без замены: картины «над диваном» уходят вместе с ним, на варианте флаг `core_lost` (его читают ворота priced_3d);
# прочий декор остаётся; вариант, у которого диван на месте, флага не получает
pic = lambda role: {'role': role, 'strategy': 'procedural_plane', 'sku': {'sid': '1_old', 'msid': '1_old'}}  # noqa: E731
cushion = {'role': 'подушка', 'sku': {'sid': '1_old', 'msid': '1_old'}}
v7 = room('set7', 'минимализм', sofa('1_lamp', 200), rug)
v7['decor'] = [pic('картина'), pic('картина 2'), cushion]
v1 = room('set1', 'сканди', sofa('1_old', 200), rug)
v1['decor'] = [pic('картина')]
new = {'variants': [v7, v1], 'incomplete_styles': []}
D.gate(new, None, ALLOWED, {'1:lamp'}, {}, sha_of=lambda m: SHA.get(m, '-'), available=lambda s: True)
ok([x['role'] for x in new['variants'][0]['decor']] == ['подушка'] and new['variants'][0].get('core_lost') == ['диван'],
   'диван снят без замены: картины ушли, подушка осталась, флаг core_lost = [диван]')
ok('core_lost' not in new['variants'][1] and [x['role'] for x in new['variants'][1]['decor']] == ['картина'],
   'диван на месте: ни флага, ни снятых картин')
prev_flag = {'variants': [dict(room('set7', 'минимализм', sofa('1_lamp', 200), rug), core_lost=['диван'])]}
new = {'variants': [room('set7', 'минимализм', sofa('1_lamp', 200), rug)], 'incomplete_styles': []}
D.gate(new, prev_flag, ALLOWED, {'1:lamp'}, {}, sha_of=lambda m: SHA.get(m, '-'), available=lambda s: True)
ok(new['variants'][0].get('core_lost') == ['диван'], 'флаг ставится заново каждую ночь, пока замены нет')
new = {'variants': [room('set7', 'минимализм', sofa('1_lamp', 200))], 'incomplete_styles': []}
D.gate(new, None, ALLOWED, frozenset(), {}, sha_of=lambda m: SHA.get(m, '-'), available=lambda s: False)
ok(len(new['variants']) == 1 and not new['incomplete_styles'], 'диван снят с продажи без замены — набор остаётся, нужен глаз')

# диван снят, а подходящий допущенный диван есть только в ленте (не в наборах): встаёт на то же место, картины остаются, флага нет (владелец TG 8095, set7)
fp = lambda sid, w, d: {'sid': sid, 'msid': sid, 'w': w, 'd': d, 'h': 87, 'price': 31990, 'style': 'современный'}  # noqa: E731
allow_feed = ALLOWED | {('1_vidi', '-'), ('1_wide', '-')}
v7 = room('set7', 'минимализм', sofa('1_lamp', 155, 78), rug)
v7['decor'] = [pic('картина'), cushion]
new = {'variants': [v7], 'incomplete_styles': [], 'feeds': {'диван': [fp('1_wide', 190, 90), fp('1_fresh', 146, 78), fp('1_vidi', 146, 78)]}}
D.gate(new, None, allow_feed, {'1:lamp'}, {}, sha_of=lambda m: SHA.get(m, '-'), available=lambda s: True)
got = new['variants'][0]
sf = [x for x in got['items'] if x['role'] == 'диван']
ok(len(sf) == 1 and sf[0]['sku']['sid'] == '1_vidi' and (sf[0]['x'], sf[0]['y'], sf[0]['w'], sf[0]['d']) == (10, 20, 146, 78),
   'диван в браке: на его месте допущенный из ленты (не шире, не глубже; не допущенный и широкий не взяты), место прежнее')
ok('core_lost' not in got and [x['role'] for x in got['decor']] == ['картина', 'подушка'], 'замена нашлась: флага нет, картины остались')
ok(D.has_sofa(got) and not any('без дивана' in x for x in D.gate({'variants': [room('set7', 'м', sofa('1_lamp', 155, 78))], 'feeds': new['feeds']},
                                                                   None, allow_feed, {'1:lamp'}, {}, sha_of=lambda m: SHA.get(m, '-'),
                                                                   available=lambda s: True)[1]), 'строки «без дивана» нет')
new = {'variants': [room('set7', 'минимализм', sofa('1_lamp', 155, 78), rug)], 'incomplete_styles': [], 'feeds': {'диван': [fp('1_vidi', 146, 78)]}}
D.gate(new, None, ALLOWED, {'1:lamp'}, {}, sha_of=lambda m: SHA.get(m, '-'), available=lambda s: True)
ok(not D.has_sofa(new['variants'][0]) and new['variants'][0].get('core_lost') == ['диван'],
   'диван из ленты, но вне списка допущенных — не берётся, место пустое с флагом')
# вчерашняя выкладка вышла без дивана (в прошлых данных набор с флагом `core_lost`, без дивана): замена из ленты всё равно встаёт на место
# из запомненного набора с диваном — иначе пустое место воспроизводится каждую ночь (set7, 19.12)
v7 = room('set7', 'минимализм', sofa('1_lamp', 155, 78), rug)
v7['decor'] = [pic('картина'), cushion]
prev_lost = {'variants': [dict(room('set7', 'минимализм', rug), core_lost=['диван'])]}
new = {'variants': [room('set7', 'минимализм', sofa('1_lamp', 155, 78), rug)], 'incomplete_styles': [],
       'feeds': {'диван': [fp('1_vidi', 146, 78)]}}
D.gate(new, prev_lost, allow_feed, {'1:lamp'}, {'set7': v7}, sha_of=lambda m: SHA.get(m, '-'), available=lambda s: True)
got = new['variants'][0]
ok(D.has_sofa(got) and [x['sku']['sid'] for x in got['items'] if x['role'] == 'диван'] == ['1_vidi'] and 'core_lost' not in got
   and [x['role'] for x in got['decor']] == ['картина', 'подушка'],
   'вчера вышел без дивана: сегодня замена из ленты встала, флага нет, картины на месте')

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

put(dd, {**data(item('1_new')), 'sets': [{'roles': {'диван': {'w': 1}}}]})
r = run('--check', dd)
ok(r.returncode == 1 and 'без кода' in r.stdout, 'товар комплекта без кода — отказ: брак в нём не проверить')

publish = open(os.path.join(SCOUT, 'publish_demo.sh'), encoding='utf-8').read()
ok('demo_dopusk.py" --check' in publish, 'выкладка /demo зовёт проверку')
build = open(os.path.join(SCOUT, 'flat215_demo.py'), encoding='utf-8').read()
ok('_DOP.apply(data, prev)' in build, 'сборка витрины зовёт ворота')

print(f'\nПАДЕНИЙ: {len(FAILS)}')
sys.exit(1 if FAILS else 0)
