#!/usr/bin/env python3
"""Проба страницы товара: редирект с карточки на каталог = gone; Offer'ы страницы-списка — не свидетельство про карточку
(Z60-NALICHIE, владелец 18.12.2026, TG 7571/7657). Фикстуры fixtures/page_alive_z60 — 10 случайных «вернувшихся в наличие» товаров
divan.ru, снятые с живых страниц 18.12: 7 уходят редиректом на /category/rasprodaza-mebeli (в её JSON-LD 49 Offer'ов InStock чужих товаров),
3 — живые карточки с schema OutOfStock. Без сети и базы; запуск: python tools/scout/tests/test_page_alive_redirect.py"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import page_alive as PA  # noqa: E402

FX = os.path.join(HERE, 'fixtures', 'page_alive_z60')
bad = 0


def ok(name, cond, extra=''):
    global bad
    print(('  OK  ' if cond else '  FAIL ') + name + (f' — {extra}' if extra and not cond else ''))
    bad += 0 if cond else 1


manifest = json.load(open(os.path.join(FX, 'manifest.json'), encoding='utf-8'))
WANT = {'k01': 'gone', 'k02': 'gone', 'k03': 'gone', 'k04': 'gone', 'k07': 'gone', 'k09': 'gone', 'k10': 'gone',
        'k05': 'oos', 'k06': 'oos', 'k08': 'oos'}
for c in manifest:
    body = open(os.path.join(FX, c['body']), encoding='utf-8').read()
    r = PA.classify_full(c['shop'], c['code'], body, '', c['final'], c['url'])
    ok(f"{c['id']} {c['url'].split('/')[-1].split('?')[0][:40]} → {WANT[c['id']]}", r['verdict'] == WANT[c['id']], f"получили {r['verdict']} ({r['reason']})")

cat = next(open(os.path.join(FX, c['body']), encoding='utf-8').read() for c in manifest if c['id'] == 'k01')
card = 'https://www.divan.ru/product/stul-x-art--1'
INSTOCK = '<script type="application/ld+json">{"@type":"Product","name":"X","offers":{"availability":"https://schema.org/InStock"}}</script>'
# прежняя ошибка: у страницы-списка schema_state читал чужие Offer'ы и отдавал «положительно»
ok('страница-список опознаётся', PA.is_listing_page(cat))
ok('карточка с Product не список', not PA.is_listing_page(INSTOCK))
ok('страница-список БЕЗ редиректа — unknown, не alive (чужие InStock)',
   PA.classify_full('divan.ru', 200, cat, '', card, card)['verdict'] == 'unknown')
ok('главная вместо карточки — gone', PA.classify_full('divan.ru', 200, '<html></html>', '', 'https://www.divan.ru/', card)['verdict'] == 'gone')
ok('предок пути (раздел вместо карточки) — gone',
   PA.classify_full('divan.ru', 200, '<html></html>', '', 'https://www.divan.ru/product', card)['verdict'] == 'gone')
ok('редирект на другую карточку (смена адреса) — unknown, не gone',
   PA.classify_full('divan.ru', 200, INSTOCK, '', 'https://www.divan.ru/product/stul-y-art--2', card)['verdict'] == 'unknown')
ok('живая карточка по своему адресу — alive', PA.classify_full('divan.ru', 200, INSTOCK, '', card, card)['verdict'] == 'alive')
ok('живая карточка с рекламным хвостом — alive', PA.classify_full('divan.ru', 200, INSTOCK, '', card + '?erid=1', card)['verdict'] == 'alive')
ok('тот же путь на другом хосте (www) — не «ушли с карточки»',
   PA.classify_full('divan.ru', 200, INSTOCK, '', 'https://divan.ru/product/stul-x-art--1', card)['verdict'] != 'gone')
print(f'page_alive_redirect: ошибок {bad}')
sys.exit(1 if bad else 0)
