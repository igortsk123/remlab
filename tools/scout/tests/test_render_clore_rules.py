#!/usr/bin/env python3
"""Гонка Salad/Clore, аренда и захват заданий (план render-salad-clore-01, часть 1). Без сети, дисков и денег."""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.join(HERE, '..')
sys.path.insert(0, os.path.join(SCOUT, 'render_gpu'))
import clore_rules as CR  # noqa: E402

with open(os.path.join(SCOUT, 'rules', 'salad-groups.json'), encoding='utf-8') as f:
    MACHINE = json.load(f)['render_machine']
SHIPPED = MACHINE['clore']
assert SHIPPED['enabled'] is False, 'платный выключатель в репозитории должен быть выключен'
with open(os.path.join(SCOUT, 'clore', 'clore_driver.py'), encoding='utf-8') as f:
    assert float(re.search(r'^KOMISSIYA_USD = ([0-9.]+)', f.read(), re.M).group(1)) == SHIPPED['fee_usd'], 'разовая плата Clore разошлась с драйвером'
assert MACHINE['executor']['wake_max_s'] >= 360

R = {**SHIPPED, 'enabled': True}
T = 1_000_000.0
MIN = 60


def obs(**kw):
    return {'waiting': False, 'busy': False, 'last_order_at': 0, 'salad_ready': False, 'ready': [], 'wallet_usd': 5.0,
            'spent_hour_usd': 0.0, 'spent_day_usd': 0.0, **kw}


def kinds(acts):
    return [a[0] if a[0] != 'cancel' else ('cancel', a[2]) for a in acts]


def step(state, at, rules=R, **kw):
    return CR.lease(state, obs(**kw), rules, T + at * MIN)


# выключено: ничего не заказываем; живой заказ при выключении снимаем
assert step({}, 0, rules=SHIPPED, waiting=True)[1] == []
on, acts = step({}, 0, waiting=True, last_order_at=T)
tag = on['orders'][0]['tag']
assert kinds(acts) == ['order'] and acts[0][1] == tag
assert kinds(step(on, 1, rules=SHIPPED)[1]) == [('cancel', 'disabled')]
assert step(on, 1, waiting=True, last_order_at=T)[1] == [], 'вторую машину, пока первая поднимается, не заказываем'
assert step({}, 0, waiting=True, salad_ready=True)[1] == [], 'Salad уже готов — гонки нет'

# гонка: Salad первым — Clore снят, разовой платы нет; Clore первым — гасим Salad, аренда 30 мин
s, acts = step(on, 4, salad_ready=True)
assert kinds(acts) == [('cancel', 'race_lost')] and s['orders'] == [] and acts[0][3]['usd'] == round(4 * 0.45 / 60, 4)
ready, acts = step(on, 6, ready=[tag], waiting=True, last_order_at=T)
assert kinds(acts) == ['stop_salad'] and ready['orders'][0]['lease_until'] == T + 36 * MIN
assert kinds(step(on, R['boot_max_min'], waiting=False)[1]) == [('cancel', 'boot_timeout')]

# конец срока: был заказ за 15 мин или идёт расчёт — +15, иначе снять (с разовой платой)
assert step(ready, 35, last_order_at=T)[1] == []
s, acts = step(ready, 36, last_order_at=T + 30 * MIN)
assert acts == [] and s['orders'][0]['lease_until'] == T + 51 * MIN
assert step(ready, 36, busy=True)[0]['orders'][0]['lease_until'] == T + 51 * MIN
_, acts = step(ready, 36)
assert kinds(acts) == [('cancel', 'idle')] and acts[0][3]['ready_s'] == 360 and acts[0][3]['usd'] == round(36 * 0.45 / 60 + 0.10, 4)

# предел заказа 2 ч: продление упирается в него; за 10 мин до конца при заказах — замена, старая живёт, пока новая не готова
old = {'seq': 1, 'orders': [{'tag': 'a', 'ordered_at': T, 'ready_at': T + 6 * MIN, 'lease_until': T + 111 * MIN}]}
s, acts = step(old, 111, last_order_at=T + 110 * MIN)
assert s['orders'][0]['lease_until'] == T + 120 * MIN and kinds(acts) == ['order'] and len(s['orders']) == 2
new_tag = acts[0][1]
s2, acts = step(s, 116, ready=[new_tag], last_order_at=T + 110 * MIN)
assert kinds(acts) == ['stop_salad', ('cancel', 'replaced')] and [o['tag'] for o in s2['orders']] == [new_tag]
assert kinds(step(old, 120, last_order_at=0)[1]) == [('cancel', 'rental_end')]

# деньги: пустой или неизвестный кошелёк, потолок в час и в день
for bad in ({'wallet_usd': 0.5}, {'wallet_usd': None}, {'spent_hour_usd': 0.8}, {'spent_day_usd': 2.8}):
    s, acts = step({}, 0, waiting=True, **bad)
    assert kinds(acts) == ['say'] and s['orders'] == [], bad
assert kinds(step(ready, 7, spent_day_usd=3.0, busy=True)[1]) == [('cancel', 'cap_day')]
assert kinds(step(ready, 36, last_order_at=T + 30 * MIN, spent_hour_usd=0.95)[1]) == [('cancel', 'cap_hour')]

# захват заданий: ждём порог, отдаём готовой площадке, снятую заменяем, после порога — CPU и назад не забираем
job = {'machine': None, 'done': False, 'since': T}
assert CR.assign({'j': job}, [], T + 100, 360) == {}
assert CR.assign({'j': job}, ['clore', 'salad'], T + 100, 360) == {'j': 'clore'}
assert CR.assign({'j': {**job, 'machine': 'salad'}}, ['clore', 'salad'], T + 100, 360) == {}, 'живого хозяина не меняем'
assert CR.assign({'j': {**job, 'machine': 'salad'}}, ['clore'], T + 100, 360) == {'j': 'clore'}
assert CR.assign({'j': {**job, 'machine': 'salad'}}, [], T + 100, 360) == {'j': None}
assert CR.assign({'j': job}, [], T + 360, 360) == {'j': 'cpu'}
assert CR.assign({'j': {**job, 'machine': 'cpu'}}, ['salad'], T + 400, 360) == {}
assert CR.assign({'j': {**job, 'machine': 'salad', 'done': True}}, ['clore'], T + 100, 360) == {}
print('passed: гонка, аренда, потолки, захват')
