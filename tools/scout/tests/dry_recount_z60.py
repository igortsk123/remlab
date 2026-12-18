#!/usr/bin/env python3
"""Сухой пересчёт Z60-NALICHIE: товары, которые правило «страница главнее фида» вернуло бы в наличие (в базе страница alive, фид archived/missing),
заново проверяются НОВОЙ пробой страницы. Только чтение: базу не пишет, наблюдений не заводит; результат — строки в jsonl.
Запуск: python tools/scout/tests/dry_recount_z60.py <out.jsonl> [хост ...]   (порядок случайный — любой кусок прогона = честная выборка;
перезапуск продолжает с места остановки). Вежливость как у stock_check: пауза HOST_PAUSE между запросами к домену, три отказа антибота подряд — хост снят."""
import json
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import page_alive as PA  # noqa: E402
import stock_check as SC  # noqa: E402
from stock_truth import db  # noqa: E402

out = sys.argv[1]
only = set(sys.argv[2:])
done = set()
if os.path.exists(out):
    for ln in open(out, encoding='utf-8'):
        r = json.loads(ln)
        done.add((r['mid'], r['eid']))
rows = db("""select p.shop_mid, p.external_id, p.shop, coalesce(p.direct_url, p.url), coalesce(e.status, p.status)
  from products p
  left join product_enrichment e on e.shop_mid = p.shop_mid and e.external_id = p.external_id
  left join shop_status s on s.shop_mid = p.shop_mid
  join product_page_status ps on ps.shop_mid = p.shop_mid and ps.external_id = p.external_id
 where p.in_stock = false and ps.state = 'alive' and coalesce(e.status, p.status) <> 'active'
   and coalesce(s.program_state, 'active') <> 'retired'
   and (p.direct_url_hash is null or ps.url_hash is null or ps.url_hash = p.direct_url_hash)""")
random.seed(18122026)
random.shuffle(rows)
host = lambda u: u.split('//', 1)[-1].split('/', 1)[0]
todo = [r for r in rows if (int(r[0]), r[1]) not in done and (not only or host(r[3]) in only)]
print(f'всего {len(rows)}, уже сделано {len(done)}, в работе {len(todo)}', flush=True)
blocked = 0
last = 0.0
f = open(out, 'a', encoding='utf-8')
for mid, eid, shop, url, feed in todo:
    time.sleep(max(0.0, last + random.uniform(*SC.HOST_PAUSE) - time.time()))
    code, body, err, final = SC.fetch(url)
    last = time.time()
    r = PA.classify_full(shop, code, body, err, final, url)
    f.write(json.dumps({'mid': int(mid), 'eid': eid, 'shop': shop, 'url': url, 'feed': feed, 'code': code, 'final': final,
                        'verdict': r['verdict'], 'reason': r['reason'], 'fk': r['failure_kind'], 'ek': r['evidence_kind']}, ensure_ascii=False) + '\n')
    f.flush()
    blocked = blocked + 1 if r['failure_kind'] in ('challenge', 'rate_limit') else 0
    if blocked >= 3:
        print('антибот: три отказа подряд — хост снят, остановка', flush=True)
        break
print('конец', flush=True)
