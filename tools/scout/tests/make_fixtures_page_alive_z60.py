#!/usr/bin/env python3
"""Снимает фикстуры для test_page_alive_redirect.py с живых страниц (только чтение, по одному запросу на ссылку).
Запуск: python tools/scout/tests/make_fixtures_page_alive_z60.py <vybor.csv>  (колонки как в выборке Z60-NALICHIE: shop,shop_mid,external_id,feed,name,price,url,checked).
Тело режется до JSON-LD, микроразметки availability, <title> и <h1> — этого хватает классификатору, файлы остаются малыми."""
import csv
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import stock_check as SC  # noqa: E402

OUT = os.path.join(HERE, 'fixtures', 'page_alive_z60')
KEEP = [re.compile(r'<script[^>]+application/ld\+json[^>]*>.*?</script>', re.I | re.S),
        re.compile(r'<(?:meta|link)\b[^>]*itemprop=["\']availability["\'][^>]*>', re.I),
        re.compile(r'<title>.*?</title>', re.I | re.S), re.compile(r'<h1\b.*?</h1>', re.I | re.S)]


def trim(body: str) -> str:
    return '\n'.join(m.group(0) for rx in KEEP for m in rx.finditer(body))


os.makedirs(OUT, exist_ok=True)
cases = []
for i, r in enumerate(csv.DictReader(open(sys.argv[1], encoding='utf-8')), 1):
    code, body, err, final = SC.fetch(r['u'] if 'u' in r else r['url'])
    t = trim(body)
    name = hashlib.sha1(t.encode()).hexdigest()[:10] + '.html'
    open(os.path.join(OUT, name), 'w', encoding='utf-8').write(t)
    cases.append({'id': f'k{i:02d}', 'shop': r['shop'], 'url': r['u'] if 'u' in r else r['url'], 'code': code, 'final': final, 'body': name})
    print(cases[-1], len(t), flush=True)
json.dump(cases, open(os.path.join(OUT, 'manifest.json'), 'w'), ensure_ascii=False, indent=1)
