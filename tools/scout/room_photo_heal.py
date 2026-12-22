#!/usr/bin/env python3
"""ЖИВОЕ ФОТО ТОВАРУ КОМНАТЫ: мёртвый адрес в `room_catalog` → живой адрес из `products` (Z60, 22.12; директор r5, ❓3).

ЗАЧЕМ. Фид «Твоего дома» отдаёт мёртвые адреса (404): `page_photo.py` берёт живое фото со страницы и пишет его в `products.image_url_hd`,
а `room_catalog` (спальня, прихожая) каждую ночь перезаписывается адресом из фида — мёртвым. Вердикт `room_catalog.photo_alive = false`
выкидывает товар из показа (`PHOTO_OK_SQL`), хотя у него готовая модель и живое фото в `products` (22.12 так выпали консоли, банкетки,
комоды — 99 строк). Правило: у строки с вердиктом «мёртв» показываемый адрес заменяется адресом из `products`, если он другой и сам не мёртв.
Строка получает `photo_alive = null` («не проверяли», показываем), `img_alive.py --rooms` проверяет новый адрес сразу следом.

Чего НЕ делает: живые строки не трогает (HD и обычный адрес у них могут отличаться — это не поломка); `products`, хеши фото
(`product_photo_current`), меши и привязку не пишет — адрес хеша не меняется, меш не станет `stale`, платной генерации нет.
Шаг ночной: после загрузки комнат и ДО `img_alive.py --rooms` (`refresh_daily.sh`), потому что загрузка комнат снова пишет адрес фида.

  room_photo_heal.py --dry      # сколько строк и каких — без записи
  room_photo_heal.py            # записать
  room_photo_heal.py --selftest
"""
from __future__ import annotations

import subprocess
import sys

import mesh_photo as MP

SHOWN_R = MP.photo_sql('r')   # показываемый адрес строки комнаты — то же выражение, что у вердикта фото (img_alive.ROOM_URL_R)

WHERE = (f"r.photo_alive = false and nullif(p.image_url_hd, '') is not null and p.image_url_hd is distinct from {SHOWN_R} "
         "and p.photo_alive is not false")
JOIN = "p.shop_mid = r.shop_mid and p.external_id = r.external_id"


def count_sql() -> str:
    return (f"select r.room, count(*) from room_catalog r join products p on {JOIN} where {WHERE} group by 1 order by 1;\n")


def heal_sql() -> str:
    return ("update room_catalog as r set image_url_hd = p.image_url_hd, photo_alive = null, photo_alive_at = null "
            f"from products p where {JOIN} and {WHERE};\n")


def _psql(sql: str):
    return subprocess.run(['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab', '-q', '-v',
                           'ON_ERROR_STOP=1', '-t', '-A', '-F', '|'], input=sql, capture_output=True, text=True)


def heal(dry: bool = False) -> dict:
    """→ {комната: число строк}; без `dry` — записывает в одной команде (одно обновление = одна транзакция)."""
    r = _psql(count_sql())
    if r.returncode != 0:
        raise RuntimeError(f'room_photo_heal: подсчёт: {r.stderr[:300]}')
    by = {}
    for ln in r.stdout.split():
        room, _, n = ln.partition('|')
        if n.isdigit():
            by[room] = int(n)
    if by and not dry:
        w = _psql(heal_sql())
        if w.returncode != 0:
            raise RuntimeError(f'room_photo_heal: запись: {w.stderr[:300]}')
    print(f"фото комнат: мёртвый адрес заменён на живой из products — {sum(by.values())} {by}{' (проба, без записи)' if dry else ''}", flush=True)
    return by


def selftest() -> int:
    import sqlite3
    fails = []

    def ok(name, cond):
        print(('OK   ' if cond else 'FAIL ') + name)
        if not cond:
            fails.append(name)
    db = sqlite3.connect(':memory:')
    db.execute('create table room_catalog (shop_mid int, external_id text, room text, image_url text, image_url_hd text, photo_alive bool, photo_alive_at text)')
    db.execute('create table products (shop_mid int, external_id text, image_url text, image_url_hd text, photo_alive bool)')
    rc = [('dead-fixed', 'f.jpg', 'dead.jpg', 0), ('dead-same', 'f.jpg', 'dead.jpg', 0), ('live-differs', 'f.jpg', 'old-live.jpg', 1),
          ('dead-pdead', 'f.jpg', 'dead.jpg', 0), ('dead-nohd', 'f.jpg', 'dead.jpg', 0), ('dead-hdempty', 'f.jpg', '', 0), ('unknown', 'f.jpg', 'x.jpg', None)]
    pr = [('dead-fixed', 'p.jpg', 'new.jpg', None), ('dead-same', 'p.jpg', 'dead.jpg', None), ('live-differs', 'p.jpg', 'new.jpg', 1),
          ('dead-pdead', 'p.jpg', 'new.jpg', 0), ('dead-nohd', 'p.jpg', '', None), ('dead-hdempty', 'p.jpg', 'f.jpg', 1), ('unknown', 'p.jpg', 'y.jpg', None)]
    for e, u, hd, a in rc:
        db.execute("insert into room_catalog values (1,?,'bedroom',?,?,?,'t')", (e, u, hd, a))
    for e, u, hd, a in pr:
        db.execute('insert into products values (1,?,?,?,?)', (e, u, hd, a))

    def lite(sql):   # PostgreSQL → SQLite: тот же текст, только `is distinct from` → `is not`, `= false` → `= 0`, `is not false` → `is not 0`
        return sql.replace('is distinct from', 'is not').replace('= false', '= 0').replace('is not false', 'is not 0')
    got = db.execute(lite(f"select r.external_id from room_catalog r join products p on {JOIN} where {WHERE} order by 1")).fetchall()
    ok(f'под замену — только мёртвые с другим живым адресом products ({got})', [g[0] for g in got] == ['dead-fixed'])
    db.execute(lite(heal_sql()))
    row = {r[0]: r[1:] for r in db.execute('select external_id, image_url_hd, photo_alive from room_catalog')}
    ok('замена: адрес из products, вердикт сброшен (проверит img_alive)', row['dead-fixed'] == ('new.jpg', None))
    ok('живые, «не проверяли», тот же показываемый адрес (в т.ч. пустой HD = обычный), products мёртв или без HD — не тронуты',
       row['live-differs'] == ('old-live.jpg', 1) and row['dead-same'] == ('dead.jpg', 0) and row['dead-pdead'] == ('dead.jpg', 0)
       and row['dead-nohd'] == ('dead.jpg', 0) and row['dead-hdempty'] == ('', 0) and row['unknown'] == ('x.jpg', None))
    sql = heal_sql()
    ok('пишет только room_catalog.image_url_hd и вердикт; products, хеши, меши — нет',
       sql.count('update ') == 1 and sql.startswith('update room_catalog as r set image_url_hd = p.image_url_hd, photo_alive = null')
       and 'products set' not in sql and 'product_photo_current' not in sql and 'delete' not in sql.lower())
    print(f'ИТОГ: ошибок {len(fails)}')
    return 1 if fails else 0


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(selftest())
    heal(dry='--dry' in sys.argv)
