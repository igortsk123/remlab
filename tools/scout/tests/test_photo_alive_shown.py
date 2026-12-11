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

import remlab_tmp  # noqa: E402 — временное на диске, не в /tmp (T-20261107-13)
remlab_tmp.use('test_photo_alive_shown')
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

# СКВОЗНОЙ: отбор → показываемый адрес. Строка с пустым HD и живым обычным фото должна дойти до витрины с обычным (Astra, ход 41)
import catalog_items as CI  # noqa: E402
import demo_swap_pool as SP  # noqa: E402
import price_tiers as PT  # noqa: E402

shop = sqlite3.connect(':memory:')
shop.create_function('greatest', 2, max)
shop.create_function('least', 2, min)
shop.execute('create table products (shop_mid int, external_id text, cat_role text, name text, shop text, url text, image_url text, '
             'image_url_hd text, price_shown_rub real, price_rub real, w_cm real, d_cm real, dia_cm real, in_stock bool, status text, '
             'photo_alive bool, mesh_family_rep text)')
shop.execute('create table room_catalog (room text, role text, shop_mid int, external_id text, name text, w_cm real, price_rub real, '
             'image_url text, image_url_hd text, photo_alive bool, missing_runs int)')
shop.execute('create table product_enrichment (shop_mid int, external_id text, payload text, quality real)')
shop.execute('create table product_style_scores (shop_mid int, external_id text, universal bool)')
rug = json.dumps({'model': {'primary_color': SP.UNI_RUG['colors'][0], 'specific': {'rug_pattern': SP.UNI_RUG['patterns'][0]}}},
                 ensure_ascii=False)
for eid, sd, hd in (('hd-empty', 'sd-live.jpg', ''), ('hd-null', 'sd-live2.jpg', None), ('hd-ok', 'sd', 'hd-live.jpg'), ('none', '', '')):
    shop.execute('insert into products values (1,?,?,?,?,?,?,?,null,100,200,150,null,1,?,1,null)', (eid, SP.RUG, eid, 's', 'u', sd, hd, 'active'))
    shop.execute('insert into product_enrichment values (1,?,?,1)', (eid, rug))
    shop.execute('insert into product_style_scores values (1,?,1)', (eid,))
    shop.execute('insert into room_catalog values (?,?,2,?,?,90,100,?,?,1,0)', ('bedroom', 'кровать', eid, eid, sd, hd))
want = {'hd-empty': 'sd-live.jpg', 'hd-null': 'sd-live2.jpg', 'hd-ok': 'hd-live.jpg'}
cur = shop.execute(re.sub(r'::\w+', '', SP.universal_rug_sql()))
got = {r[0].split(':')[1]: r[7] for r in cur}
ok(f'лента ковров: показываемый адрес ({got})', got == want)
pop = shop.execute(PT.population_sql(rooms=True)).fetchall()
ok(f'границы цен: товар с пустым HD и живым обычным фото в популяции ({len(pop)})',
   sorted(r[2] for r in pop) == sorted(list(want) * 2))


def shown(url, hd):
    row = [''] * (CI.N_PRODUCT)
    row[28] = None      # оценок стиля нет
    row[0], row[1], row[2], row[17], row[18] = 'диван', '1', 'x', url, hd
    return CI.product_item(row, 'living', []).photo['best']


ok('каталог гостиной: показываемый адрес товара', (shown('sd', ''), shown('sd', 'hd'), shown('', '')) == ('sd', 'hd', None))

print(f'ИТОГ: ошибок {len(fails)}')
sys.exit(1 if fails else 0)
