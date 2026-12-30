#!/usr/bin/env python3
"""Сухой прогон правил размеров по магазинам (Z236) по живой выборке — ТОЛЬКО ЧТЕНИЕ базы, записей нет.

Для каждого sku магазинов 114667, 114082 и 99272: разбор без правил (как сейчас) и с правилами (force='all'), сравнение с тем, что лежит в каталоге.
  python3 tools/scout/dim_shop_rules_dry.py [папка_для_tsv]
Печатает: сколько sku затронуто каждым правилом, сколько изменит Ш/Г/В против разбора без правил и против записанного в каталоге, примеры.
"""
from __future__ import annotations

import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dim_resolver as DR  # noqa: E402
import mesh_queue as MQ  # noqa: E402

SQL = ("select p.shop_mid||':'||p.external_id, p.shop_mid, p.name, coalesce(p.cat_role,''), coalesce(p.params::text,'{}'), "
       "coalesce(p.w_cm::text,''), coalesce(p.d_cm::text,''), coalesce(p.h_cm::text,''), coalesce(p.in_stock::text,''), coalesce(p.status,'') "
       "from products p where p.shop_mid in (114667, 114082, 99272) order by 1")


def _f(x):
    try:
        return float(x)
    except ValueError:
        return None


def main(out_dir: str | None) -> None:
    rows = MQ.db(SQL)
    per_rule = collections.Counter()
    changed = []
    seen = collections.Counter()
    for sku, mid, name, role, params_s, w, d, h, stock, status in rows:
        try:
            params = json.loads(params_s) or {}
        except ValueError:
            params = {}
        mid = int(mid)
        seen[mid] += 1
        base, _, _ = DR.resolve(mid, name, params, role or None)
        new, ev, _ = DR.resolve(mid, name, params, role or None, shop_rules='all')
        rid = next((e.get('shop_rule') for e in ev.values() if isinstance(e, dict) and e.get('shop_rule')), None)
        if rid is None and DR.DSR.skip_title(mid, role, name, 'all'):
            rid = 'tvoydom_razobrannyj'
        tri = lambda x: tuple(x.get(k) for k in ('w', 'd', 'h'))  # noqa: E731
        if tri(base) == tri(new) and rid is None:
            continue
        if rid:
            per_rule[rid] += 1
        if tri(base) != tri(new):
            changed.append((rid, sku, name, role, stock, status, (_f(w), _f(d), _f(h)), tri(base), tri(new)))
    print('просмотрено sku:', dict(seen))
    print('правило применилось (id → sku):', dict(per_rule))
    print('Ш/Г/В изменились против разбора без правил:', len(changed), ' (из них товаров в наличии: %d)' % sum(1 for c in changed if c[4] == 'true'))
    by = collections.Counter(c[0] for c in changed)
    print('изменились по правилам:', dict(by))
    same_cat = sum(1 for c in changed if c[6] == c[7])
    print('из изменённых: каталог СЕЙЧАС = разбор без правил у', same_cat, 'sku (значит, правило исправит то, что лежит в каталоге)')
    for rid in by:
        print('\n== ' + rid)
        for c in [x for x in changed if x[0] == rid][:8]:
            print('  %s | %s | %s | наличие %s/%s | каталог %s | без правила %s → с правилом %s' % (c[1], c[2][:48], c[3], c[4], c[5], c[6], c[7], c[8]))
    if out_dir:
        with open(os.path.join(out_dir, 'dry-izmeneniya.tsv'), 'w', encoding='utf-8') as f:
            f.write('правило\tsku\tназвание\tроль\tналичие\tстатус\tкаталог Ш×Г×В\tбез правила\tс правилом\n')
            for c in changed:
                f.write('\t'.join(str(x) for x in c) + '\n')
        print('\nполный список:', os.path.join(out_dir, 'dry-izmeneniya.tsv'))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else None)
