#!/usr/bin/env python3
"""Правило наличия «страница товара главнее фида» (Z60-NALICHIE, владелец 18.12.2026, TG 7571) на НАСТОЯЩЕМ Postgres pakardev.
База ТОЛЬКО читается (select по VALUES и dry-подсчёт `DERIVED_SQL`, без update). В CI не идёт; запуск:
  r /home/pakar/venvs/scout/bin/python tools/scout/tests/stock_truth_page_first_dbtest.py [файл_с_mesh_id_по_одному_в_строке]

  1. таблица случаев формулы `WANT_SQL`/`BASIS_SQL`: страница жива при архивном/пропавшем фиде — в наличии; страница нет/удалена —
     не в наличии при любом фиде; страница не проверена — решает фид; программа магазина снята — не в наличии при любой странице;
  2. dry-подсчёт: сколько строк `reconcile()` вернёт в наличие и сколько снимет (по статусу фида и странице) — число для директора;
  3. необязательно — файл с id моделей (`<shop_mid>_<external_id>`): сколько из них пройдёт после пересчёта (id только во входе, не в коде).
"""
from __future__ import annotations

import os
import sys
SCOUT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SCOUT)
import remlab_tmp  # noqa: E402
remlab_tmp.use('stock_truth_page_first_dbtest')

from stock_truth import BASIS_SQL, DERIVED_SQL, WANT_SQL, db  # noqa: E402

bad = 0


def ok(name, cond, extra=''):
    global bad
    print(('  OK  ' if cond else '  FAIL ') + name + (f' — {extra}' if extra and not cond else ''), flush=True)
    bad += 0 if cond else 1


# (название, feed_active, program_ok, page_verdict) → (want, basis)
CASES = [
    ('страница жива, фид архивный — в наличии', False, True, 'alive', True, 'page'),
    ('страница жива, товара нет в фиде — в наличии', False, True, 'alive', True, 'page'),
    ('страница жива, фид активен — в наличии', True, True, 'alive', True, 'page'),
    ('страница «нет на странице» (удалена), фид активен — нет', True, True, 'gone', False, 'page'),
    ('страница «нет в наличии», фид активен — нет', True, True, 'oos', False, 'page'),
    ('страница удалена, фид архивный — нет', False, True, 'gone', False, 'page'),
    ('страница не проверена, фид активен — да (запасной источник)', True, True, 'unknown', True, 'feed'),
    ('страница не проверена, фид архивный — нет', False, True, 'unknown', False, 'none'),
    ('программа магазина снята, страница жива — нет', True, False, 'alive', False, 'page'),
    ('программа магазина снята, страницы нет в проверке — нет', True, False, 'unknown', False, 'none'),
]
values = ',\n'.join(f"({i}, {str(fa).lower()}, {str(po).lower()}, '{pv}')" for i, (_t, fa, po, pv, _w, _b) in enumerate(CASES))
rows = db(f"""select v.i, ({WANT_SQL}), ({BASIS_SQL})
              from (values {values}) as c(i, feed_active, program_ok, page_verdict)
              join (select generate_series(0, {len(CASES) - 1}) as i) v on v.i = c.i order by v.i;""")
got = {int(r[0]): (r[1] == 't', r[2]) for r in rows}
for i, (title, _fa, _po, _pv, want, basis) in enumerate(CASES):
    ok(title, got.get(i) == (want, basis), f'получили {got.get(i)}, ждали {(want, basis)}')

# dry-подсчёт по живой базе (без записи)
dry = db(f"""{DERIVED_SQL}
  select coalesce(e.status, p.status) as feed, t.availability_basis, p.in_stock, t.want, count(*)
    from truth t join products p on p.shop_mid = t.shop_mid and p.external_id = t.external_id
    left join product_enrichment e on e.shop_mid = p.shop_mid and e.external_id = p.external_id
   where p.in_stock is distinct from t.want group by 1, 2, 3, 4 order by 5 desc;""")
print('  dry: изменит in_stock (фид | основание | было → станет | строк):')
back = off = 0
for feed, basis, had, want, n in dry:
    print(f'    {feed} | {basis} | {had} → {want} | {n}')
    if want == 't':
        back += int(n)
    else:
        off += int(n)
print(f'  dry итого: вернётся в наличие {back}, снимется {off}')

if len(sys.argv) > 1:
    ids = [x.strip() for x in open(sys.argv[1], encoding='utf-8') if x.strip()]
    keys = ','.join(f"('{i.split('_', 1)[0]}', '{i.split('_', 1)[1]}')" for i in ids if '_' in i and "'" not in i)
    res = db(f"""{DERIVED_SQL}
      select t.want, p.in_stock, count(*) from truth t join products p on p.shop_mid = t.shop_mid and p.external_id = t.external_id
       where (p.shop_mid::text, p.external_id) in ({keys}) group by 1, 2;""")
    print(f'  файл {sys.argv[1]}: id {len(ids)}; (станет в наличии | сейчас | штук):', [tuple(r) for r in res])

print(f'stock_truth_page_first: ошибок {bad}')
sys.exit(1 if bad else 0)
