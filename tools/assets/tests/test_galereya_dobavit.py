#!/usr/bin/env python3
"""Оригинал выкладываемой модели — в галерею рендера, только добавление, сверка sha256 (T-20261218-mesh-bez-fajla).
`tools/assets/galereya_dobavit.py` + шаг в `publish_rt.sh` до rsync. Без сети: сайт подменён.
Проверяем: нет файла → кладём из кэша исходников (sha256 с диска = исходник); нет и кэша → с сайта; файл уже в галерее — не трогаем (содержимое прежнее,
в журнал не пишем); -lite и рабочие файлы пропускаются; не GLB / пусто → отказ, файла не остаётся, код 1; журнал — куда, откуда, байты, sha256; в publish_rt.sh шаг стоит ДО rsync.
Запуск: python tools/assets/tests/test_galereya_dobavit.py"""
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.append(os.path.join(HERE, '..', '..', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_galereya_dobavit')
import tempfile  # noqa: E402

import galereya_dobavit as G  # noqa: E402

FAILS = []


def ok(name, cond, extra=''):
    print(('ok   ' if cond else 'FAIL ') + name + ('' if cond else f'  {extra}'))
    if not cond:
        FAILS.append(name)


def glb(tag: bytes) -> bytes:
    return b'glTF' + tag * 2000


root = tempfile.mkdtemp(prefix='gal-')
src, gal, cache, logp = (os.path.join(root, d) for d in ('rt', 'gal', 'cache', 'log.jsonl'))
for d in (src, gal, cache):
    os.makedirs(d)
for name in ('11_1.glb', '11_1-lite.glb', '11_2.glb', '11_3.glb', '11_4.glb', '11_5.glb', '11_1.new.glb', 'runtime-meshes.json'):
    open(os.path.join(src, name), 'wb').write(b'x')
open(os.path.join(cache, '11_1.glb'), 'wb').write(glb(b'A'))                       # есть в кэше исходников
os.makedirs(os.path.join(gal, '11_2'))
old = glb(b'OLD')
open(os.path.join(gal, '11_2', 'model.glb'), 'wb').write(old)                       # уже в галерее — другое содержимое, чем в кэше
open(os.path.join(cache, '11_2.glb'), 'wb').write(glb(b'NEW'))
open(os.path.join(cache, '11_4.glb'), 'wb').write(b'not a glb ' * 200)              # битый исходник
site = {'11_3': glb(b'C')}                                                          # на сайте есть только 11_3; 11_5 нет нигде


def fake_fetch(sid):
    if sid not in site:
        raise OSError('404')
    return site[sid]


r = G.dobavit(src, gal, cache, logp, fetch=fake_fetch)
st = {x['sid']: x['status'] for x in r['rows']}
ok('перебраны только полные копии <sid>.glb (без -lite, .new, json)', sorted(st) == ['11_1', '11_2', '11_3', '11_4', '11_5'], st)
ok('из кэша исходников добавлен 11_1, sha256 с диска = исходник', st['11_1'] == 'добавлен'
   and hashlib.sha256(open(os.path.join(gal, '11_1', 'model.glb'), 'rb').read()).hexdigest() == hashlib.sha256(glb(b'A')).hexdigest())
ok('нет кэша — взят с сайта (11_3)', st['11_3'] == 'добавлен' and open(os.path.join(gal, '11_3', 'model.glb'), 'rb').read() == site['11_3'])
ok('КОНТРОЛЬ: файл уже в галерее не заменён (содержимое прежнее, хотя в кэше другое)', st['11_2'].startswith('есть')
   and open(os.path.join(gal, '11_2', 'model.glb'), 'rb').read() == old)
ok('битый исходник → отказ, файла в галерее нет', st['11_4'].startswith('ОТКАЗ') and not os.path.exists(os.path.join(gal, '11_4', 'model.glb')), st['11_4'])
ok('нигде нет модели → отказ, файла нет', st['11_5'].startswith('ОТКАЗ') and not os.path.exists(os.path.join(gal, '11_5', 'model.glb')), st['11_5'])
ok('счётчики: добавлено 2, было 1, отказов 2', (r['added'], r['had'], r['bad']) == (2, 1, 2), r)
ok('рабочих .add в галерее не осталось', not [f for _d, _s, fs in os.walk(gal) for f in fs if f.endswith('.add')])
rows = [json.loads(x) for x in open(logp, encoding='utf-8')]
ok('журнал: только добавленное и отказы, у добавленного — откуда, куда, байты, sha256', sorted(x['sid'] for x in rows) == ['11_1', '11_3', '11_4', '11_5']
   and all(k in next(x for x in rows if x['sid'] == '11_1') for k in ('from', 'to', 'bytes', 'sha256', 'status', 't')), rows)
r2 = G.dobavit(src, gal, cache, logp, fetch=fake_fetch)
ok('повторный запуск ничего не меняет у добавленного', {x['sid']: x['status'] for x in r2['rows']}['11_1'].startswith('есть') and r2['added'] == 0)

sh = open(os.path.join(HERE, '..', 'publish_rt.sh'), encoding='utf-8').read()
i_g, i_r = sh.find('galereya_dobavit.py'), sh.find('rsync -a')
ok('в publish_rt.sh шаг галереи стоит ДО rsync', 0 < i_g < i_r, (i_g, i_r))

print('---')
print('провалов:', len(FAILS))
sys.exit(1 if FAILS else 0)
