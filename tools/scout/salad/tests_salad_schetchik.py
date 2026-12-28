#!/usr/bin/env python3
"""Тесты независимого счётчика Salad (Z163 С4): сети нет, ключа нет, денег нет — поддельный API и временный каталог.
16 групп при разрешении 1 — ❗; остаток 5 ч — ❗; норма — молчит; повтор — не чаще раза в 2 ч; слепота; расход по running; остаток — оценка."""
from __future__ import annotations

import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..')))
import remlab_tmp  # noqa: E402

remlab_tmp.use('tests_salad_schetchik')
import salad_schetchik as S  # noqa: E402            # имя уникально: в tools/direktor/ad2/ свой schetchik.py (AD2), с ним в одном pytest-прогоне путаются через sys.modules

bad = 0


def ok(name, cond, extra=''):
    global bad
    print(('  ✓ ' if cond else '  ✗ ') + name + ('' if cond else f' — {extra}'))
    if not cond:
        bad += 1


RULES = S.load_rules()
T0 = 1_800_000_000.0                            # произвольный «сейчас»
CENA = 0.5                                      # $/ч одной машины в подделке


def grupp(name, running=1, status='running', alloc=0, creating=0):
    return {'name': name, 'priority': 'low', 'container': {'resources': {'gpu_classes': ['c1']}},
            'current_state': {'status': status, 'instance_status_counts': {'running_count': running, 'allocating_count': alloc, 'creating_count': creating}}}


def api(items):
    def get(path):
        if path.endswith('/containers'):
            return {'items': items}
        if path == '/gpu-classes':
            return {'items': [{'id': 'c1', 'prices': [{'priority': 'low', 'price': CENA}, {'priority': 'high', 'price': 2.0}]}]}
        raise AssertionError(path)
    return get


def sboj(path):
    raise OSError('нет сети')


def novaya(d):
    return {'d': d, 'sent': []}


def run(ctx, items, now, raz=None, get=None, rules=None):
    return S.tik(now=now, d=ctx['d'], rules=rules or RULES, get=get or api(items), otpravit=lambda t: ctx['sent'].append(t) or True, price_rules=lambda n: None,
                 raz=raz or {'machines': 1, 'groups': None, 'istochnik': 'тест'})


print('[1] чтение групп: деньги — только за машины, цена — по классам карт группы')
g = S.zhivye([dict(grupp('a'), _project='dmodel'), dict(grupp('b', running=0, status='stopped'), _project='dmodel'), dict(grupp('c', running=0, status='deploying'), _project='dmodel')],
             {'c1': {'low': 0.5}}, RULES, lambda n: None)
ok('остановленная группа не считается; deploying без машин — 1 машина (running 0); running 1', [(x['name'], x['machines'], x['running']) for x in g] == [('a', 1, 1), ('c', 1, 0)], str(g))
ok('цена — по классу группы и её приоритету (low 0.5, не high 2.0)', g[0]['cena_h'] == 0.5 and 'классов' in g[0]['cena_src'])
g2 = S.zhivye([dict(grupp('x'), _project='dmodel')], {}, RULES, lambda n: 0.143)
g3 = S.zhivye([dict(grupp('x'), _project='dmodel')], {}, RULES, lambda n: None)
ok('цена группы из rules/salad-groups.json главнее; нет ни её, ни классов — запасная из rules (оценка сверху)', g2[0]['cena_h'] == 0.143 and g3[0]['cena_h'] == RULES['cena_neizvestnoj_usd_h'] and 'оценка' in g3[0]['cena_src'])

print('[2] 16 групп при разрешении 1 — ❗')
d = tempfile.mkdtemp(prefix='sch-')
c = novaya(d)
r = run(c, [grupp(f'trial-{i}') for i in range(16)], T0)
ok('16 машин при разрешённой одной → одно ❗ «машин 16 при разрешённых 1»', len(c['sent']) == 1 and '16' in c['sent'][0] and 'разрешённых 1' in c['sent'][0] and c['sent'][0].startswith('❗'), str(c['sent']))
ok('расход сейчас = 16 × 0.5 = 8.00 $/ч в строке для обхода', abs(r['snimok']['usd_h'] - 8.0) < 1e-9 and '8.00 $/ч' in r['stroka'], r['stroka'])
ok('строка для обхода записана в stroka.txt и snimok.json', open(os.path.join(d, 'stroka.txt'), encoding='utf-8').read().strip() == r['stroka'] and json.load(open(os.path.join(d, 'snimok.json')))['machines'] == 16)

print('[3] норма молчит; одна разрешённая машина — тишина')
d = tempfile.mkdtemp(prefix='sch-')
c = novaya(d)
r = run(c, [grupp('proba3')], T0)
ok('1 машина при разрешённой одной, остаток неизвестен → молчим', c['sent'] == [] and 'остаток неизвестен' in r['stroka'], str(c['sent']))
c = novaya(tempfile.mkdtemp(prefix='sch-'))
r = run(c, [], T0)
ok('групп нет → молчим, «живых 0»', c['sent'] == [] and 'живых 0' in r['stroka'])
c = novaya(tempfile.mkdtemp(prefix='sch-'))
run(c, [grupp('своя'), grupp('чужая')], T0, raz={'machines': 2, 'groups': {'своя'}, 'istochnik': 'тест'})
ok('машин 2 при разрешённых 2, но группа «чужая» не из разрешённых → ❗ с её именем', len(c['sent']) == 1 and 'чужая' in c['sent'][0], str(c['sent']))
c = novaya(tempfile.mkdtemp(prefix='sch-'))
r = S.tik(now=T0, d=c['d'], rules=RULES, get=api([grupp('a')]), otpravit=lambda t: c['sent'].append(t) or True, price_rules=lambda n: None, raz=S.razreshenie('/нет/такого/файла'))
ok('файла разрешения нет → разрешено 0 (запрет): машина → ❗', len(c['sent']) == 1 and r['snimok']['razresheno'] == 0)

print('[4] остаток 5 ч — ❗, остаток 12 ч — молчит')
d = tempfile.mkdtemp(prefix='sch-')
S.schet_write(2.5, T0, d)                        # 2.5 $ при расходе 0.5 $/ч = 5 ч
c = novaya(d)
r = run(c, [grupp('proba3')], T0 + 60)
ok('остаток ≈2.5 $ при 0.5 $/ч → хватит ≈5 ч < 6 → ❗ «денег хватит ≈5.0 ч»', len(c['sent']) == 1 and 'хватит ≈5.0' in c['sent'][0] and 'ostatok' in S.trevogi(r['snimok'], RULES), str(c['sent']))
ok('в строке остаток помечен «оценка» и «хватит»', 'оценка' in r['stroka'] and 'хватит ≈' in r['stroka'], r['stroka'])
d = tempfile.mkdtemp(prefix='sch-')
S.schet_write(6.0, T0, d)                        # 12 ч
c = novaya(d)
run(c, [grupp('proba3')], T0 + 60)
ok('остаток на 12 ч → молчим', c['sent'] == [], str(c['sent']))
ok('остаток неизвестен (нет подтверждения) тревогу по остатку не даёт',
   'ostatok' not in S.trevogi(S.snimok([dict(name='p', machines=1, running=1, cena_h=0.5)], {'machines': 1, 'groups': None, 'istochnik': 't'}, [], None, T0, RULES), RULES))

print('[5] расход считается по running и по журналу тиков')
rows = [{'at': T0 + 600 * i, 'usd_h': 6.0, 'ok': True} for i in range(7)]       # 6 $/ч, 7 тиков через 10 мин → час
ok('6 $/ч держится 10 мин после тика: за час = 6 × 1 = 6.00', abs(S.spent(rows, T0, T0 + 3600, 1800) - 6.0) < 1e-6, str(S.spent(rows, T0, T0 + 3600, 1800)))
ok('дыра в тиках 3 часа не накручивает: ставка держится не дольше max_pauza (30 мин) → 3.00', abs(S.spent([{'at': T0, 'usd_h': 6.0, 'ok': True}, {'at': T0 + 3 * 3600, 'usd_h': 0.0, 'ok': True}], T0, T0 + 3 * 3600, 1800) - 3.0) < 1e-6)
ok('слепой тик расход не добавляет', S.spent([{'at': T0, 'usd_h': 6.0, 'ok': False}], T0, T0 + 600, 1800) == 0.0)
ok('машина создаётся/выделяется, но не running → ставка 0 (закачка образа не тарифицируется)', S.zhivye([dict(grupp('z', running=0, creating=1), _project='dmodel')], {'c1': {'low': 0.5}}, RULES, lambda n: None)[0]['running'] == 0)
c = novaya(tempfile.mkdtemp(prefix='sch-'))
for i in range(0, 7):
    rr = S.tik(now=T0 + 600 * i, d=c['d'], rules=RULES, get=api([grupp(f'g{k}') for k in range(4)]), otpravit=lambda t: c['sent'].append(t) or True, price_rules=lambda n: None, raz={'machines': 4, 'groups': None, 'istochnik': 't'})
ok('4 машины × 0.5 = 2 $/ч час подряд → за час ≈2.00 > порога 1.5 → одно ❗ «потрачено» (когда порог пройден), а не на каждом тике',
   abs(rr['snimok']['za_chas'] - 2.0) < 0.05 and len([t for t in c['sent'] if 'потрачено' in t]) == 1, f'{rr["snimok"]["za_chas"]} {c["sent"]}')

print('[6] повтор — не чаще раза в 2 ч; прошло в норму — сбрасывается')
c = novaya(tempfile.mkdtemp(prefix='sch-'))
big = [grupp(f'trial-{i}') for i in range(16)]
R6 = dict(RULES, rashod_chas_max_usd=1000.0)            # здесь судим только «машин больше разрешённого»
run(c, big, T0, rules=R6)
run(c, big, T0 + 600, rules=R6)
run(c, big, T0 + 3600, rules=R6)
ok('три тика подряд с бедой за 1 час → одно сообщение', len(c['sent']) == 1, str(len(c['sent'])))
run(c, big, T0 + 7300, rules=R6)
ok('через 2 ч 1 мин — напоминание (второе)', len(c['sent']) == 2, str(len(c['sent'])))
run(c, [grupp('proba3')], T0 + 7900, rules=R6)
run(c, big, T0 + 8500, rules=R6)
ok('вернулось в норму и снова беда — сообщение СРАЗУ (третье), а не через 2 ч', len(c['sent']) == 3, str(len(c['sent'])))
c = novaya(tempfile.mkdtemp(prefix='sch-'))
run(c, big, T0, rules=R6)
run(c, [], T0 + 600, rules=R6, get=sboj)
run(c, big, T0 + 1200, rules=R6)
ok('слепой тик между двумя беда-тиками не сбрасывает «уже сообщали» → второго сообщения нет', len(c['sent']) == 1, str(len(c['sent'])))
c = novaya(tempfile.mkdtemp(prefix='sch-'))
fail = {'n': 0}
def otpr_fail(t):
    fail['n'] += 1
    return False
S.tik(now=T0, d=c['d'], rules=RULES, get=api(big), otpravit=otpr_fail, price_rules=lambda n: None, raz={'machines': 1, 'groups': None, 'istochnik': 't'})
S.tik(now=T0 + 600, d=c['d'], rules=RULES, get=api(big), otpravit=otpr_fail, price_rules=lambda n: None, raz={'machines': 1, 'groups': None, 'istochnik': 't'})
ok('отправка не ушла (alert.sh не запустился) → повтор на следующем тике, а не молчание 2 ч', fail['n'] == 2, str(fail['n']))

print('[6в] разрешение из AD2 (модуль a4 salad_vorota)')
r1 = S.razreshenie(vorota=lambda: {'machines': 1, 'groups': ['proba3'], 'lyubaya': False, 'ok': True})
ok('AD2 ok: машин 1, группы {proba3}', r1['machines'] == 1 and r1['groups'] == {'proba3'} and 'AD2' in r1['istochnik'], str(r1))
r2 = S.razreshenie(vorota=lambda: {'machines': 2, 'groups': [], 'lyubaya': True, 'ok': True})
ok('AD2 «любая группа» (salad:*) → groups=None: имена не судим, только число', r2['machines'] == 2 and r2['groups'] is None)
r3 = S.razreshenie(vorota=lambda: {'machines': 5, 'groups': ['x'], 'lyubaya': False, 'ok': False})
ok('AD2 ok=False (нет связи/слов владельца) → 0 машин, даже если в ответе 5', r3['machines'] == 0 and r3['groups'] is None and 'запрет' in r3['istochnik'], str(r3))
def _boom():
    raise OSError('ssh не ответил')
r4 = S.razreshenie(vorota=_boom)
ok('AD2 упал → запрет, а не «разрешено сколько угодно»', r4['machines'] == 0 and 'запрет' in r4['istochnik'])
ok('явный путь к файлу — только заглушка-файл (AD2 не спрашиваем)', S.razreshenie('/нет/такого/файла')['istochnik'] == 'разрешения нет — запрет')

print('[7] слепота: API не прочитан')
c = novaya(tempfile.mkdtemp(prefix='sch-'))
for i in range(2):
    r = run(c, [], T0 + 600 * i, get=sboj)
ok('2 слепых тика — пока молчим, в строке «счёт слеп»', c['sent'] == [] and 'слеп' in r['stroka'])
r = run(c, [], T0 + 1200, get=sboj)
ok('3-й слепой тик → ❗ «не читает API 3 тика»', len(c['sent']) == 1 and '3 тика' in c['sent'][0], str(c['sent']))
ok('слепой тик в журнале ok=False и расход не накручивает', [x['ok'] for x in S.read_journal(c['d'])] == [False, False, False] and S.spent(S.read_journal(c['d']), T0, T0 + 1200, 1800) == 0.0)

print('[8] остаток — всегда оценка, маркер no_credits новее подтверждения даёт 0')
rows = [{'at': T0 + 600 * i, 'usd_h': 3.0, 'ok': True} for i in range(7)]
o = S.ostatok({'usd': 10.0, 'at': T0}, rows, T0 + 3600, 1800)
ok('10 $ − 3 $/ч за час = 7.00; журнал покрывает → полный', abs(o['usd'] - 7.0) < 1e-6 and o['polnyj'])
o = S.ostatok({'usd': 10.0, 'at': T0 - 7200}, rows, T0 + 3600, 1800)
ok('журнал начался позже подтверждения → «журнал неполный»', not o['polnyj'])
o = S.ostatok({'usd': 10.0, 'at': T0}, rows, T0 + 3600, 1800, nc_at=T0 + 100)
ok('no_credits новее подтверждения → остаток 0', o['usd'] == 0.0 and o.get('no_credits'))
ok('нет подтверждения → остаток None (неизвестен)', S.ostatok(None, rows, T0, 1800)['usd'] is None)

print('[9] счётчик только читает')
src = open(os.path.join(HERE, 'salad_schetchik.py'), encoding='utf-8').read()
ok('в коде нет запросов, кроме GET: нет method=, POST/PUT/DELETE, /stop, /start',
   not any(w in src for w in ('method=', "'POST'", "'PUT'", "'DELETE'", "'/stop'", "/start'", 'urlopen(req, data')))

print('ИТОГО: ' + ('всё в норме' if not bad else f'провалов {bad}'))
sys.exit(1 if bad else 0)
