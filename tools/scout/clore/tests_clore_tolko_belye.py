#!/usr/bin/env python3
"""Clore — ТОЛЬКО белый список (владелец 27.12, TG 6732: «бери только из белого списка, если там нет — значит нет»). Z163, на подмене HTTP, без сети, ключа и денег.

  python3 tools/scout/clore/tests_clore_tolko_belye.py
Замок один — `Clore.call('create_order')` (его проходят драйвер, соседние заказы, пробы `clore_proba`, belye-30min и ручные скрипты): чужой, чёрный, карантин, без номера — отказ ДО сети.
Выбор: по умолчанию белые; белых свободных нет — пусто («нет белой»), чужих не берём. Боевая настройка rules/clore.json — true."""
from __future__ import annotations

import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..')))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..', '..', '..')))
import remlab_tmp  # noqa: E402

remlab_tmp.use('tests_clore_tolko_belye')
from tools.scout.clore import clore_api as CA  # noqa: E402
from tools.scout.clore import clore_driver as D  # noqa: E402
from tools.scout.clore import clore_proba as CP  # noqa: E402
from tools.scout.clore.tests_clore import server  # noqa: E402

bylo, oshibok = 0, 0


def ok(imya, uslovie, podrobnosti=''):
    global bylo, oshibok
    bylo += 1
    if not uslovie:
        oshibok += 1
    print(('ok  ' if uslovie else 'FAIL ') + imya + (f'   [{podrobnosti}]' if not uslovie and podrobnosti else ''))


class Seti:
    """Подмена транспорта: считает ВСЕ обращения к сети."""

    def __init__(self):
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        path = url.split('/v1/')[1].split('?')[0]
        self.calls.append((method, path, body))
        if path == 'create_order':
            return 200, {'code': 0}
        if path == 'my_orders':
            return 200, {'code': 0, 'orders': [{'id': 77, 'status': 'running', 'connection': {'ssh': 'ssh root@h -p 22'}, 'server': 7}]}
        return 200, {'code': 0}

    def zakazy(self):
        return [c for c in self.calls if c[1] == 'create_order']


class Chasy:
    t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def papka(belye='', chernye='', karantin=''):
    p = tempfile.mkdtemp(prefix='tb-')
    for imya, tekst in (('belyj-spisok.txt', belye), ('chernyj-spisok.txt', chernye), ('karantin-spisok.txt', karantin)):
        if tekst:
            with open(os.path.join(p, imya), 'w', encoding='utf-8') as f:
                f.write(tekst)
    return p


def klient(p):
    t, chasy = Seti(), Chasy()
    return CA.Clore('SEKRET', transport=t, sleep=chasy.sleep, clock=chasy, papka_spiskov=p), t


def zakaz(c, sid):
    try:
        c.create_order({'renting_server': sid, 'image': 'x'})
        return None
    except CA.CloreError as e:
        return str(e)


print('[1] замок create_order в самом клиенте')
c, t = klient(papka(belye='7\t27.12\tпроверена\n'))
ok('белый сервер — заказ уходит', zakaz(c, 7) is None and len(t.zakazy()) == 1)
c, t = klient(papka(belye='7\t27.12\tпроверена\n'))
r = zakaz(c, 8)
ok('чужой сервер — отказ «нет белой», в сеть ничего не ушло', r is not None and 'нет белой' in r and not t.calls, r)
c, t = klient(papka())
r = zakaz(c, 7)
ok('белого списка нет совсем — отказ любому, в сеть ничего', r is not None and 'нет белой' in r and not t.calls, r)
c, t = klient(os.path.join(tempfile.mkdtemp(prefix='tb-'), 'net-takoj-papki'))
ok('папки со списками нет — отказ (нет списка = нет белой)', zakaz(c, 7) is not None and not t.calls)
c, t = klient(papka(belye='7\tx\n', chernye='7\tне развернулся\n'))
r = zakaz(c, 7)
ok('белый, но в чёрном списке — отказ', r is not None and 'чёрном' in r and not t.calls, r)
c, t = klient(papka(belye='7\tx\n', karantin='7\tпроблема\n'))
r = zakaz(c, 7)
ok('белый, но в карантине — отказ', r is not None and 'карантин' in r and not t.calls, r)
c, t = klient(papka(belye='7\tx\n'))
try:
    c.create_order({})
    r0 = None
except CA.CloreError as e:
    r0 = str(e)
ok('заказ без номера сервера — отказ, в сеть ничего', r0 is not None and 'нет номера сервера' in r0 and not t.calls, r0)
try:
    c.create_order({'renting_server': 'abc'})
    r1 = None
except CA.CloreError as e:
    r1 = str(e)
ok('мусорный номер сервера — отказ', r1 is not None and not t.calls, r1)
c, t = klient(papka(belye='7\tx\n'))
try:
    c.call('POST', 'create_order', {'renting_server': 8})
    r2 = None
except CA.CloreError as e:
    r2 = str(e)
ok('прямой call("create_order") мимо метода — тот же замок', r2 is not None and not t.calls, r2)
c, t = klient(papka(belye='7\tx\n'))
zakaz(c, 8)
zakaz(c, 7)
ok('отказ чужому не ломает клиента: следующий белый проходит', len(t.zakazy()) == 1 and t.zakazy()[0][2]['renting_server'] == 7)
p = papka(belye='7\tx\n')
c, t = klient(p)
ok('список читается КАЖДЫЙ раз: дописали белого — заказ проходит', zakaz(c, 9) is not None and (open(os.path.join(p, 'belyj-spisok.txt'), 'a', encoding='utf-8').write('9\tновая\n') or True) and zakaz(c, 9) is None)

print('[2] пробы и ручные скрипты идут через тот же клиент')
c, t = klient(papka(belye='7\tx\n'))
chuzhoy = server(8)
CP_say = []
try:
    CP.proba(c, chuzhoy, CP.telo_zakaza(chuzhoy, 'img', 'k', 2), 1.0, 5, 5, say=lambda *a: CP_say.append(a), ssh=lambda *a, **k: (0, ''), clock=Chasy(), sleep=lambda s: None)
    otkaz_proby = ''
except CA.CloreError as e:
    otkaz_proby = str(e)
ok('clore_proba на чужом сервере: отказ «нет белой», заказ не создан, в сеть create_order не ушёл', 'нет белой' in otkaz_proby and not t.zakazy(), otkaz_proby)
istochnik = [os.path.join(HERE, f) for f in sorted(os.listdir(HERE)) if f.endswith(('.py', '.sh')) and not f.startswith('tests_')]
obhod = [os.path.basename(f) for f in istochnik if "'create_order'" in open(f, encoding='utf-8').read() and os.path.basename(f) != 'clore_api.py']
ok('в боевом коде Clore нет другого пути к create_order, кроме Clore.call (только clore_api.py)', not obhod, str(obhod))
tekst_api = open(os.path.join(HERE, 'clore_api.py'), encoding='utf-8').read()
ok('замок стоит в Clore.call до цикла запросов', tekst_api.find("if path == 'create_order':") != -1 and tekst_api.find("if path == 'create_order':") < tekst_api.find('for n in range(retries + 1):'))

print('[3] выбор машины: по умолчанию только белые')
boevoy = json.load(open(os.path.join(HERE, '..', 'rules', 'clore.json'), encoding='utf-8'))
ok('rules/clore.json: tolko_belye = true', boevoy.get('tolko_belye') is True)
nast = D.nastrojki()
ok('настройка из боевого файла — только белые', nast['tolko_belye'] is True)
belaya, chuzhaya = server(7, price=9.6), server(8, price=5)
pb = papka(belye='7\tx\n')
ok('есть свободная белая и дешёвая чужая — берётся белая, только она', [s['id'] for s in D.vybrat_servery([chuzhaya, belaya], 3, papka=pb)] == [7])
ok('белая занята, чужая свободна — пусто («нет белой»), чужая НЕ берётся', D.vybrat_servery([chuzhaya, dict(belaya, rented=True)], 3, papka=pb) == [])
ok('белых в списке нет вообще — пусто', D.vybrat_servery([chuzhaya, belaya], 3, papka=papka()) == [] and D.vybrat_server([chuzhaya], papka=papka()) is None)
ok('белая в чёрном списке — не берётся', D.vybrat_servery([belaya], 1, papka=papka(belye='7\tx\n', chernye='7\tплохо\n')) == [])
ok('белая в карантине — не берётся (без запасного входа)', D.vybrat_servery([belaya], 1, papka=papka(belye='7\tx\n', karantin='7\tплохо\n')) == [])
ok('сообщение называет причину: «нет белой»', 'нет белой' in D.net_mashiny())
saved = D.NASTROJKI
with tempfile.TemporaryDirectory() as td:
    bez = os.path.join(td, 'clore.json')
    d = {k: v for k, v in boevoy.items() if k != 'tolko_belye'}
    with open(bez, 'w', encoding='utf-8') as f:
        json.dump(d, f)
    D.NASTROJKI = bez
    po_umolchaniyu = D.nastrojki()['tolko_belye']
    D.NASTROJKI = saved
ok('ключа tolko_belye нет в файле — по умолчанию ТОЛЬКО белые', po_umolchaniyu is True)

print(f'проверок {bylo}, ошибок {oshibok}')
sys.exit(1 if oshibok else 0)
