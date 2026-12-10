#!/usr/bin/env python3
"""«Фото живо» — по тому адресу, который показывает витрина (T-20261210). Без базы и сети.

ЧТО СТОРОЖИТ:
  1) выражение показываемого адреса одно — `mesh_photo.photo_sql` (HD, иначе image_url; пустая строка = нет);
  2) `sync_db`, лента мёртвых фото, обход пула и снимок пула берут его, а не `image_url`;
  3) мёртвый по кэшу адрес из банка остаётся в ленте мёртвых, даже когда у товара живое новое фото.
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time

SCOUT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SCOUT)

import img_alive as IA  # noqa: E402
import mesh_photo as MP  # noqa: E402

fails = []


def ok(name: str, cond) -> None:
    print(('OK   ' if cond else 'FAIL ') + name)
    if not cond:
        fails.append(name)


db = sqlite3.connect(':memory:')
db.execute('create table p (id int, image_url text, image_url_hd text)')
db.executemany('insert into p values (?,?,?)', [(1, 'sd1', 'hd1'), (2, 'sd2', ''), (3, 'sd3', None), (4, '', ''), (5, None, 'hd5')])
got = [r[0] for r in db.execute(f"select {MP.photo_sql('p')} from p order by id")]
ok(f'показываемый адрес: HD, иначе обычный, пусто = нет ({got})', got == ['hd1', 'sd2', 'sd3', None, 'hd5'])
ok('у комнат то же выражение', IA.ROOM_URL_SQL == MP.photo_sql(None) and IA.ROOM_URL_R == MP.photo_sql('r'))

asked = []


class R:
    returncode = 0
    stderr = ''

    def __init__(self, out=''):
        self.stdout = out


def fake_run(cmd, input='', **kw):
    sql = input or cmd[-1]
    asked.append(sql)
    if 'select distinct' in sql:
        return R('hd1\nsd2\n')
    if 'union select' in sql:
        return R('hd9\n')
    return R('true|1\n')


real_run, real_here, real_mem = subprocess.run, IA.HERE, IA._MEM
now = int(time.time())
subprocess.run = fake_run
try:
    IA._MEM = {'hd1': {'ok': True, 'ts': now, 'v': IA.PROBE_V}, 'bank-dead': {'ok': False, 'ts': now, 'v': IA.PROBE_V},
               'stale-dead': {'ok': False, 'ts': now - (IA.TTL_DAYS + 1) * 86400, 'v': IA.PROBE_V}}
    IA.sync_db()
    sql = asked[-1]
    shown = MP.photo_sql('p')
    ok('sync_db: вердикт и сброс по показываемому адресу', sql.count(f'pa.url = {shown}') == 2 and not re.search(r'pa\.url = p\.image_url\b', sql))
    dead = IA.dead_room_photos()
    q = asked[-1]
    ok('мёртвые фото товаров — по показываемому адресу', f'select {MP.photo_sql(None)} from products where photo_alive = false' in q
       and 'select image_url from' not in q)
    ok(f'мёртвый адрес банка из кэша в ленте мёртвых, просроченный — нет ({sorted(dead)})', dead == {'hd9', 'bank-dead'})
    with tempfile.TemporaryDirectory() as d:
        IA.HERE = d
        ok('обход пула без снимка — показываемые адреса', IA._pool_urls() == ['hd1', 'sd2'])
        with open(os.path.join(d, 'candidates-index.json'), 'w') as fh:
            json.dump({'items': {'a': {'img': 'bank1'}, 'b': {'img': None}}}, fh)
        ok('обход пула = снимок пула + показываемые', IA._pool_urls() == ['bank1', 'hd1', 'sd2'])
        ok('--all = показываемые товаров в наличии', IA._pool_urls(True) == ['hd1', 'sd2'] and f'select distinct {shown}' in asked[-1])
finally:
    subprocess.run, IA.HERE, IA._MEM = real_run, real_here, real_mem

src = open(os.path.join(SCOUT, 'img_alive.py'), encoding='utf-8').read()
ok('в img_alive нет своего выражения адреса', 'image_url_hd' not in src)
cand = open(os.path.join(SCOUT, 'candidates.py'), encoding='utf-8').read()
ok('снимок пула берёт показываемый адрес', cand.count("{MP.photo_sql('p')}") == 2 and not re.search(r'p\.image_url\b', cand))

print(f'ИТОГ: ошибок {len(fails)}')
sys.exit(1 if fails else 0)
