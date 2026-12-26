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

# базовые числа ГОНКИ (14.12) закреплены здесь: боевые правила стали запасным путём (26.12), их проверяет блок «запасной путь» в конце файла
R = {**SHIPPED, 'enabled': True, 'only_if_salad_refused': False, 'lease_after_order_min': 0, 'lease_min': 30, 'extend_min': 15, 'boot_max_min': 15, 'rental_hours': 2}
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
assert kinds(step(on, R['boot_max_min'], waiting=True, last_order_at=T)[1]) == [('cancel', 'boot_timeout'), 'order'], 'не поднялась — снимаем и пробуем следующую (попытка 2)'
assert kinds(step(on, 3, waiting=False)[1]) == [('cancel', 'no_waiter')], 'ждущих заказов нет — поднимающуюся машину снимаем сразу'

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

# захват заданий: ждём живую площадку, отдаём готовой, снятую заменяем; НА ПРОЦЕССОРЕ ФОТО НЕ СЧИТАЕМ НИКОГДА (владелец 18.12, TG 7257) — как бы долго ни ждали
job = {'machine': None, 'done': False, 'since': T}
assert CR.assign({'j': job}, [], T + 100) == {}
assert CR.assign({'j': job}, ['clore', 'salad'], T + 100) == {'j': 'clore'}
assert CR.assign({'j': {**job, 'machine': 'salad'}}, ['clore', 'salad'], T + 100) == {}, 'живого хозяина не меняем'
assert CR.assign({'j': {**job, 'machine': 'salad'}}, ['clore'], T + 100) == {'j': 'clore'}
assert CR.assign({'j': {**job, 'machine': 'salad'}}, [], T + 100) == {'j': None}
assert CR.assign({'j': job}, [], T + 100000) == {}, 'после любого срока ожидания на CPU не переезжаем'
assert 'cpu' not in repr(CR.assign({'j': job}, [], T + 100000)) and "'cpu'" not in open(CR.__file__, encoding='utf-8').read().split('def assign(')[1].split('return out')[0]
assert CR.assign({'j': {**job, 'machine': 'salad', 'done': True}}, ['clore'], T + 100) == {}

# ——— запасной путь Clore (владелец TG 5721/5724/5726, совет Codex 26.12): обе площадки сразу, победитель по времени, час после последнего заказа, продление без перезапуска
S = {**SHIPPED, 'enabled': True}
assert S['lease_after_order_min'] == 60 and S['tolko_belye'] is True and 'only_if_salad_refused' not in S and S['boot_max_min'] == 45


def stepS(state, at, **kw):
    return CR.lease(state, obs(**kw), S, T + at * MIN)


order, acts = stepS({}, 0, waiting=True, last_order_at=T)
tg = order['orders'][0]['tag']
assert kinds(acts) == ['order'] and order['orders'][0]['paid_h'] == S['rental_hours'], 'заказ без готовой машины: Clore заказываем, даже когда Salad не отказал (обе сразу)'

# победитель — кто раньше готов, а не порядок проверки; решение держится
salad_first, acts = stepS(order, 5, waiting=True, last_order_at=T, salad_ready=True, salad_seen=T + 2 * MIN, ready=[tg], marks={tg: T + 4.5 * MIN})
assert kinds(acts) == [('cancel', 'race_lost')] and salad_first['race']['winner'] == 'salad' and salad_first['orders'] == [], 'Salad увидели готовым раньше — Clore снят'
clore_first, acts = stepS(order, 5, waiting=True, last_order_at=T, salad_ready=True, salad_seen=T + 4.9 * MIN + 30, ready=[tg], marks={tg: T + 4 * MIN})
assert clore_first['race']['winner'] == tg and 'stop_salad' in kinds(acts), 'в одну минуту — раньше отметка у Clore: Clore'
assert [a[0] for a in acts].count('stop_salad') == 1 and clore_first['orders'][0]['ready_at']
tie, acts = stepS(order, 5, waiting=True, last_order_at=T, salad_ready=True, salad_seen=T + 5 * MIN, salad_mark=T + 4.9 * MIN, ready=[tg], marks={tg: T + 4 * MIN})
assert tie['race']['winner'] == tg, 'порядок проверки площадок не решает: при равенстве раньше отметка'
held = {**salad_first, 'orders': order['orders'], 'race': {'winner': 'salad', 'at': T + 5 * MIN}}
h2, acts = stepS(held, 6, waiting=True, last_order_at=T, salad_ready=True, salad_seen=T + 6 * MIN, salad_mark=T + 5.9 * MIN, ready=[tg], marks={tg: T + 1 * MIN})
assert h2['race']['winner'] == 'salad' and kinds(acts) == [('cancel', 'race_lost')], 'победитель решён один раз и не переигрывается следующей отметкой'
gone, _ = stepS(held, 7, waiting=True, last_order_at=T, salad_ready=False)
assert 'race' not in gone, 'победитель пропал — решаем заново'

# ждать нечего — поднимающуюся машину снимаем сразу; не поднялась — до 2 попыток на волну ожидания, потом отказ с отметкой «отказали»
assert kinds(stepS(order, 3, waiting=False)[1]) == [('cancel', 'no_waiter')]
w2, acts = stepS(order, 45, waiting=True, last_order_at=T)
assert kinds(acts) == [('cancel', 'boot_timeout'), 'order'] and w2['fails'] == 1
w3, acts = stepS(w2, 90, waiting=True, last_order_at=T)
assert kinds(acts) == [('cancel', 'boot_timeout'), 'say'] and w3['refused']['why'] == 'attempts', 'третью попытку не заказываем'
back, _ = stepS(w3, 91, waiting=False)
assert back['fails'] == 0 and 'refused' not in back, 'новая волна ожидания — счёт заново'

# неснятый заказ: новый не заказываем; кошелёк/потолки — отказ с отметкой; потолок считается на ПОЛНЫЙ час удержания
for bad, why in (({'stuck': 1}, None), ({'wallet_usd': 0.5}, 'wallet'), ({'spent_hour_usd': 0.5}, 'cap_hour'), ({'spent_day_usd': 2.6}, 'cap_day')):
    s0, acts = stepS({}, 0, waiting=True, last_order_at=T, **bad)
    assert kinds(acts) == ['say'] and s0['orders'] == [] and (s0.get('refused') or {}).get('why') == why, bad

# час после последнего заказа: каждый новый заказ сдвигает конец; продление ТОГО ЖЕ заказа; идущий кадр досчитываем, не дальше оплаченного
live = {'seq': 1, 'orders': [{'tag': 'a', 'ordered_at': T, 'ready_at': T + 6 * MIN, 'lease_until': T + 66 * MIN, 'paid_h': 2}]}
s1, acts = stepS(live, 30, last_order_at=T + 30 * MIN)
assert acts == [] and s1['orders'][0]['lease_until'] == T + 90 * MIN, '00:30 заказ → до 01:30 (в пределах оплаченных 2 ч продлевать нечем)'
s2, acts = stepS(s1, 100, last_order_at=T + 100 * MIN)
assert acts == [('extend', 'a', 3, 2)] and s2['orders'][0]['paid_h'] == 3 and s2['orders'][0]['lease_until'] == T + 160 * MIN, 'заказ в 1:40 → до 2:40: тот же заказ продлён до 3 ч'
assert kinds(stepS(s1, 90)[1]) == [('cancel', 'idle')], 'час без заказов — гасим'
busy, acts = stepS(s1, 90, busy=True)
assert acts == [] and busy['orders'][0]['lease_until'] == T + 95 * MIN, 'кадр идёт — досчитываем, конец +5 мин'
edge, acts = stepS({'seq': 1, 'orders': [{**live['orders'][0], 'lease_until': T + 118 * MIN}]}, 118, last_order_at=T + 30 * MIN, busy=True)
assert acts == [] and edge['orders'][0]['lease_until'] == T + 120 * MIN, 'кадр идёт у конца оплаченного: конец +5 мин, но не дальше срока заказа'
cap, acts = stepS({'seq': 1, 'orders': [{**live['orders'][0], 'paid_h': 6}]}, 100, last_order_at=T + 330 * MIN, busy=True)
assert not any(a[0] == 'extend' for a in acts), 'выше max_rental_h не продлеваем'
nocash, acts = stepS(s1, 100, last_order_at=T + 100 * MIN, spent_hour_usd=0.9)
assert [a[0] for a in acts] == ['say'] and nocash['orders'][0]['paid_h'] == 2 and nocash['orders'][0]['lease_until'] == T + 120 * MIN, 'потолок в час: не продлили — конец не уходит за оплаченное'

# Z87 (приёмка r5, мутанты): оплаченный срок — ПРОДЛЁННЫЙ (paid_h), не начальный rental_hours
assert CR.paid_s({'paid_h': 3}, R) == 3 * 3600 and CR.paid_s({}, R) == R['rental_hours'] * 3600
ext = {'seq': 1, 'orders': [{'tag': 'p', 'ordered_at': T, 'ready_at': T + 6 * MIN, 'seen_at': T + 149 * MIN, 'lease_until': T + 160 * MIN, 'paid_h': 3}]}
assert CR.live(ext, R, T + 150 * MIN, 600) is not None, 'продлён до 3 ч: на 150-й минуте заказ живой (по начальным 2 ч он бы уже кончился)'
assert CR.live({'orders': [{**ext['orders'][0], 'paid_h': 2}]}, R, T + 150 * MIN, 600) is None, 'не продлён: на 150-й минуте 2 ч прошли'
fresh, acts = stepS(ext, 150, last_order_at=T + 150 * MIN)
assert not any(a[0] in ('order', 'cancel') for a in acts) and len(fresh['orders']) == 1, 'продлённая машина считается годной: второй заказ Clore не нужен, её не снимают'

# победитель гонки: прямой тест — в одну минуту решает отметка готовности, в разных минутах — кто раньше увиден
assert CR.winner_of([]) is None
assert CR.winner_of([{'who': 'salad', 'seen': T, 'mark': T + 50}, {'who': 'c1', 'seen': T + 20, 'mark': T + 10}]) == 'c1', 'увидели в одну минуту: раньше отметка'
assert CR.winner_of([{'who': 'c1', 'seen': T + 20, 'mark': T + 10}, {'who': 'salad', 'seen': T, 'mark': T + 50}]) == 'c1', 'порядок проверки площадок ничего не значит'
assert CR.winner_of([{'who': 'salad', 'seen': T, 'mark': T + 50}, {'who': 'c1', 'seen': T + 70, 'mark': T + 5}]) == 'salad', 'в разных минутах — кто раньше увиден, отметка не спасает'
assert CR.winner_of([{'who': 'a', 'seen': T}, {'who': 'b', 'seen': T + 30}]) == 'a', 'отметок нет — раньше увиденный'

# CPU нет нигде: задание без живой площадки ждёт (None), на процессор не уходит
assert CR.assign({'j': {'machine': None, 'done': False, 'since': T}}, [], T + 10 ** 6) == {}
print('passed: гонка, аренда, потолки, захват')
