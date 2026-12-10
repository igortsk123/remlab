#!/usr/bin/env python3
"""ФОТО СО СТРАНИЦЫ ТОВАРА — шаг каталога для магазина с мёртвыми адресами фото (T-20261209-01, владелец TG 4981).

Зачем: магазин tvoydom.ru переехал на новое хранилище картинок — все адреса из фида (`image_url_hd`) отдают 404, а живое фото
стоит в разметке страницы товара (JSON-LD Product.image). Без фото нет вырезки, меша и вида в туре. Правило общее: какой магазин,
где у него страница и какое фото брать — в `rules/page-photo.json` (ключ — `products.shop`), код про конкретный магазин и товары не знает.

Что делает для каждого активного товара магазина (в таком порядке, на первом «нет» — стоп):
  1. товар с мешем/моделью (ревизия в `asset_revisions`, `mesh_status` или `mesh_uri`) — НЕ ТРОГАЕТ, в отчёт строкой `held`: смена адреса
     делает меш «не по текущему фото» (см. `hd_backfill.py`); сети для него нет совсем;
  2. проверяет текущий `image_url_hd`: 404/410 — мёртв; живая картинка — `kept` (не трогает); «не смог проверить» (сеть, 5xx, 403,
     не картинка) — отказ с причиной, адрес не меняется (мёртвым считается только проверенный 404);
  3. берёт страницу товара (`page_url` из правила по артикулу, либо адрес из параметра `page_url_param` ссылки товара — только на хост `page_host`),
     из JSON-LD Product (sku = артикулу; у ProductGroup — вариант) — фото № `image_index`; если в правиле есть `min_px` — фото не меньше этого размера;
  4. проверяет, что новый адрес открывается и это картинка (по сигнатуре байтов); тогда — `replace`.
Запись (`--apply`): только поле `image_url_hd`, по условию «адрес всё ещё прежний и меша нет» (compare-and-set), одной транзакцией;
перед записью — копия этих строк (`backup-*.tsv`) и `revert.sql` в папке отчёта. Удалений нет.

load3 непустой `image_url_hd` не перезаписывает — поэтому заменённый адрес переживает ночную загрузку фида; правило замены мёртвого
живёт здесь (с проверкой 404 по сети), а не в SQL загрузки.

Вежливость: ≤ `rate_per_s` запросов/с на весь шаг (один поток), свой User-Agent без личных данных, повтор с паузой при сбое сети/5xx/429,
кэш ответов в своей папке (`SCOUT_PAGE_PHOTO_CACHE`, по умолчанию `tools/scout/page-photo-cache/`, в git не идёт).

  page_photo.py --shop tvoydom.ru --limit 20 --out DIR              # проба на 20: только посмотреть (в базу не пишет)
  page_photo.py --shop tvoydom.ru --limit 20 --out DIR --apply      # то же и записать замены
  page_photo.py --shop tvoydom.ru --scope active --out DIR          # весь активный каталог магазина (по слову директора)
  page_photo.py --selftest
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.path.join(HERE, 'rules', 'page-photo.json')
PSQL = shlex.split(os.environ.get('SCOUT_PSQL_CMD') or '') or [
    'docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab', '-q', '-v', 'ON_ERROR_STOP=1']

# сигнатуры картинок (как в img_alive): 200 с HTML-заглушкой — не фото
MAGIC = (b'\xff\xd8\xff', b'\x89PNG', b'GIF8', b'RIFF', b'<svg', b'\x00\x00\x00 ftypavif', b'\x00\x00\x00\x1cftypavif')
UNKNOWN_CODES = (None, 429)   # плюс все 5xx — «не смог проверить», в кэш не пишем

DEFAULT_RULES = {'rate_per_s': 2, 'user_agent': 'remlab-catalog/1.0 (photo-check)', 'timeout_s': 30, 'retries': 2,
                 'retry_pause_s': 5, 'cache_ttl_days': 14, 'dead_status': [404, 410], 'shops': {},
                 'proof': {'phash_same_max': 8, 'phash_review_max': 16, 'colour_same_max': 14.0, 'aspect_same_max': 0.08, 'shape_same_max': 8.0, 'tone_same_max': 10.0, 'min_stem': 8},
                 'dead_watch': {'min_products': 100, 'sample': 50, 'min_known': 20, 'max_dead_share': 0.3}}


# ------------------------------------------------------------------------------------------------ правила
def load_rules(path: str | None = None) -> dict:
    """Правила из json; битый/пустой файл — пустой список магазинов (шаг ничего не делает), не падение."""
    try:
        raw = json.load(open(path or RULES_PATH, encoding='utf-8'))
        if not isinstance(raw, dict):
            raise ValueError('не объект')
    except Exception:  # noqa: BLE001
        return dict(DEFAULT_RULES)
    out = dict(DEFAULT_RULES)
    for k in DEFAULT_RULES:
        if k in raw and not (isinstance(raw[k], bool)):
            out[k] = raw[k]
    return out


def shop_rule(rules: dict, shop: str | None) -> dict | None:
    r = (rules.get('shops') or {}).get(shop or '')
    return r if isinstance(r, dict) and (r.get('page_url') or (r.get('page_url_param') and r.get('page_host'))) else None


def page_url_for(rule: dict, row: dict) -> str:
    """Адрес страницы товара: шаблон `page_url` по артикулу, либо параметр `page_url_param` из ссылки товара (`url`) — только на хост `page_host`."""
    article = (row.get('article') or '').strip()
    if rule.get('page_url'):
        return rule['page_url'].format(article=urllib.parse.quote(article, safe=''))
    q = urllib.parse.parse_qs(urllib.parse.urlparse(row.get('url') or '').query).get(rule.get('page_url_param') or '', [''])[0].strip()
    u = urllib.parse.urlparse(q)
    return q if u.scheme in ('http', 'https') and u.hostname == rule.get('page_host') else ''


# ------------------------------------------------------------------------------------------------ сеть
def _is_unknown(status) -> bool:
    return status in UNKNOWN_CODES or (isinstance(status, int) and status >= 500)


def real_opener(url: str, headers: dict, timeout: float, max_bytes: int):
    """(status, body) — прочитать не больше max_bytes; сбой сети → (None, b'')."""
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(max_bytes)
    except urllib.error.HTTPError as e:
        return e.code, b''
    except Exception:  # noqa: BLE001
        return None, b''


class Fetcher:
    """Один поток, не чаще rate_per_s запросов/с, повтор при сбое, кэш ответов (не «не смог проверить»)."""

    def __init__(self, rules: dict, cache_dir: str | None, opener=None, sleep=time.sleep, clock=time.monotonic, now=time.time):
        self.rules, self.cache_dir = rules, cache_dir
        self.opener, self.sleep, self.clock, self.now = opener or real_opener, sleep, clock, now
        rate = rules.get('rate_per_s') or 2
        self.gap = 1.0 / rate if isinstance(rate, (int, float)) and not isinstance(rate, bool) and rate > 0 else 0.5
        self.last = None
        self.requests = 0
        self.hits = 0
        if cache_dir:
            os.makedirs(cache_dir, exist_ok=True)

    def _path(self, kind: str, url: str) -> str:
        return os.path.join(self.cache_dir, kind + '-' + hashlib.sha1(url.encode()).hexdigest() + '.json')

    def _cached(self, kind: str, url: str):
        if not self.cache_dir:
            return None
        try:
            c = json.load(open(self._path(kind, url), encoding='utf-8'))
        except Exception:  # noqa: BLE001
            return None
        ttl = (self.rules.get('cache_ttl_days') or 14) * 86400
        return c if self.now() - c.get('ts', 0) <= ttl else None

    def _throttle(self) -> None:
        if self.last is not None:
            wait = self.gap - (self.clock() - self.last)
            if wait > 0:
                self.sleep(wait)
        self.last = self.clock()

    def get(self, url: str, kind: str, max_bytes: int, transform, byte_range: bool = False) -> dict:
        """{'status', 'data'}: data = transform(body) (json-совместимое). status None/429/5xx — «не смог»."""
        c = self._cached(kind, url)
        if c is not None:
            self.hits += 1
            return {'status': c['status'], 'data': c['data'], 'cached': True}
        headers = {'User-Agent': self.rules.get('user_agent') or DEFAULT_RULES['user_agent'], 'Accept': '*/*'}
        if byte_range:
            headers['Range'] = f'bytes=0-{max_bytes - 1}'
        status, body = None, b''
        for attempt in range((self.rules.get('retries') or 0) + 1):
            self._throttle()
            self.requests += 1
            status, body = self.opener(url, headers, self.rules.get('timeout_s') or 30, max_bytes)
            if not _is_unknown(status):
                break
            if attempt < (self.rules.get('retries') or 0):
                self.sleep(self.rules.get('retry_pause_s') or 0)
        data = transform(body) if status and 200 <= status < 300 else None
        if self.cache_dir and not _is_unknown(status):
            json.dump({'url': url, 'status': status, 'data': data, 'ts': self.now()},
                      open(self._path(kind, url), 'w', encoding='utf-8'), ensure_ascii=False)
        return {'status': status, 'data': data, 'cached': False}


# ------------------------------------------------------------------------------------------------ разбор
def absolute(url: str, base: str = 'https://') -> str:
    u = (url or '').strip()
    return urllib.parse.urljoin(base, u) if u.startswith('//') else u


def _flatten(node):
    if isinstance(node, list):
        for x in node:
            yield from _flatten(x)
    elif isinstance(node, dict):
        yield node
        if '@graph' in node:
            yield from _flatten(node['@graph'])
        if 'hasVariant' in node:   # группа вариантов (ProductGroup): товар страницы — вариант с нужным артикулом
            yield from _flatten(node['hasVariant'])


def _urls(img) -> list[str]:
    if isinstance(img, str):
        return [img]
    if isinstance(img, list):
        return [u for x in img for u in _urls(x)]
    if isinstance(img, dict):
        return _urls(img.get('url') or img.get('contentUrl') or '')
    return []


def page_blocks(body: bytes) -> list:
    """JSON-LD блоки страницы (разобранные) — это и хранится в кэше вместо мегабайтной страницы."""
    html = body.decode('utf-8', 'replace')
    out = []
    for m in re.finditer(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            out.append(json.loads(m.group(1).strip()))
        except ValueError:
            continue
    return out


def product_images(blocks: list, article: str, page_url: str, require_sku: bool = True) -> tuple[list[str], str]:
    """(адреса фото, причина). Причина пустая, если адреса есть. Товар страницы — тип Product, sku = артикулу."""
    if not blocks:
        return [], 'no_jsonld'
    prods = [n for b in blocks for n in _flatten(b)
             if 'Product' in (n.get('@type') if isinstance(n.get('@type'), list) else [n.get('@type')])]
    if not prods:
        return [], 'no_product'
    if require_sku:
        prods = [n for n in prods if str(n.get('sku', '')).strip() == str(article).strip()]
        if not prods:
            return [], 'sku_mismatch'
    seen, out = set(), []
    for n in prods:
        for u in _urls(n.get('image')):
            a = urllib.parse.urljoin(page_url, absolute(u).strip())
            if a.startswith(('http://', 'https://')) and a not in seen:
                seen.add(a)
                out.append(a)
    return (out, '') if out else ([], 'no_image')


def picture_head(body: bytes) -> dict:
    return {'pic': body.startswith(MAGIC)}


def image_dims(body: bytes):
    """(ширина, высота) по заголовку jpeg/png/gif/webp/avif; не удалось — None."""
    try:
        if body.startswith(b'\x89PNG') and len(body) >= 24:
            return int.from_bytes(body[16:20], 'big'), int.from_bytes(body[20:24], 'big')
        if body.startswith(b'GIF8') and len(body) >= 10:
            return int.from_bytes(body[6:8], 'little'), int.from_bytes(body[8:10], 'little')
        if body.startswith(b'\xff\xd8'):
            i = 2
            while i + 9 < len(body):
                if body[i] != 0xFF:
                    i += 1
                    continue
                m = body[i + 1]
                if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7 or m == 0xFF:
                    i += 1 if m == 0xFF else 2
                    continue
                if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    return int.from_bytes(body[i + 7:i + 9], 'big'), int.from_bytes(body[i + 5:i + 7], 'big')
                i += 2 + int.from_bytes(body[i + 2:i + 4], 'big')
            return None
        if body[:4] == b'RIFF' and body[8:12] == b'WEBP':
            k = body[12:16]
            if k == b'VP8X':
                return int.from_bytes(body[24:27], 'little') + 1, int.from_bytes(body[27:30], 'little') + 1
            if k == b'VP8L':
                b = int.from_bytes(body[21:25], 'little')
                return (b & 0x3FFF) + 1, ((b >> 14) & 0x3FFF) + 1
            if k == b'VP8 ':
                return int.from_bytes(body[26:28], 'little') & 0x3FFF, int.from_bytes(body[28:30], 'little') & 0x3FFF
        j = body.find(b'ispe')
        if j > 0 and b'ftyp' in body[:16] and j + 16 <= len(body):
            return int.from_bytes(body[j + 8:j + 12], 'big'), int.from_bytes(body[j + 12:j + 16], 'big')
    except (IndexError, ValueError):
        return None
    return None


def picture_dims(body: bytes) -> dict:
    d = image_dims(body)
    return {'pic': body.startswith(MAGIC), 'wh': list(d) if d else None}


# ------------------------------------------------------------------------------------------------ решение по одному товару
def probe_image(f: Fetcher, url: str, dead: list[int]) -> str:
    """alive | dead | not_picture | unknown. dead — только проверенный 404/410 (dead_status правила)."""
    r = f.get(url, 'img', 2048, picture_head, byte_range=True)
    st = r['status']
    if st in dead:
        return 'dead'
    if st is not None and 200 <= st < 300:
        return 'alive' if (r['data'] or {}).get('pic') else 'not_picture'
    return 'unknown'


def decide(row: dict, rule: dict, f: Fetcher, rules: dict) -> dict:
    """row: shop_mid, external_id, article, image_url_hd, held. Возврат: status ∈ held|kept|replace|refused|skipped, reason, new_hd."""
    base = {'shop_mid': row['shop_mid'], 'external_id': row['external_id'], 'article': row.get('article') or '',
            'old_hd': row.get('image_url_hd') or '', 'new_hd': '', 'status': '', 'reason': ''}

    def out(status, reason='', **kw):
        return {**base, 'status': status, 'reason': reason, **kw}

    if row.get('held'):
        return out('held', 'есть меш/модель — адрес не трогаем')
    article = (row.get('article') or '').strip()
    if not article:
        return out('refused', 'no_article')
    hd = absolute(row.get('image_url_hd') or '').strip()
    if not hd:
        return out('skipped', 'no_hd_address')
    dead = rules.get('dead_status') or [404, 410]
    hd_state = probe_image(f, hd, dead)
    if hd_state == 'alive':
        return out('kept', 'hd_alive')
    if hd_state != 'dead':
        return out('refused', 'hd_probe_' + hd_state)
    page_url = page_url_for(rule, row)
    if not page_url:
        return out('refused', 'no_page_url')
    pg = f.get(page_url, 'page', 4_000_000, page_blocks)
    if pg['status'] in dead:
        return out('refused', 'page_gone')
    if pg['status'] is None or not (200 <= pg['status'] < 300):
        return out('refused', f"page_error_{pg['status']}")
    imgs, why = product_images(pg['data'] or [], article, page_url, bool(rule.get('require_sku_match', True)))
    if why:
        return out('refused', why)
    idx = rule.get('image_index', 0)
    if not isinstance(idx, int) or isinstance(idx, bool) or not 0 <= idx < len(imgs):
        return out('refused', 'no_image')
    cand = imgs[idx]
    if cand == hd:
        return out('refused', 'same_address')
    state = probe_image(f, cand, dead)
    if state != 'alive':
        return out('refused', 'new_image_' + state, new_hd=cand)
    mp = rule.get('min_px')
    if isinstance(mp, list) and len(mp) == 2 and all(isinstance(v, int) and not isinstance(v, bool) for v in mp):
        sz = f.get(cand, 'imgsz', 65536, picture_dims, byte_range=True)
        wh = (sz['data'] or {}).get('wh')
        if not wh:
            return out('refused', 'new_image_size_unknown', new_hd=cand)
        if max(wh) < max(mp) or min(wh) < min(mp):
            return out('refused', 'new_image_too_small', new_hd=cand)
    return out('replace', 'hd_dead_page_alive', new_hd=cand)


# ------------------------------------------------------------------------------------------------ база
def psql(sql: str, tuples: bool = True) -> list[list[str]]:
    cmd = PSQL + (['-t', '-A', '-F', '\x1f'] if tuples else [])
    r = subprocess.run(cmd, input=sql, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[:600])
    return [ln.split('\x1f') for ln in r.stdout.split('\n') if ln]


def lit(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


# товар «с мешем/моделью» — то же, что держит HD в load3 (ревизия), плюс статус и адрес меша
HELD_SQL = ("(exists (select 1 from asset_revisions r where r.sku = p.shop_mid||':'||p.external_id) "
            "or p.mesh_uri is not null or p.mesh_status is not null)")


def select_sql(shop: str, scope: str, seed: str) -> str:
    """Товары магазина: active — как у витрины catalog_ready (в наличии + стиль + размеры), all — все в наличии."""
    active = ('join catalog_ready cr on cr.shop_mid = p.shop_mid and cr.external_id = p.external_id '
              "where cr.in_stock and coalesce(cr.top_style,'') <> '' and cr.\"размеры_есть\" and ") if scope == 'active' else 'where p.in_stock and '
    return (f"select p.shop_mid, p.external_id, coalesce(p.article,''), coalesce(p.image_url_hd,''), {HELD_SQL}::text, coalesce(p.url,'') "
            f"from products p {active}p.shop = {lit(shop)} "
            f"order by md5(p.external_id || {lit(seed)})")


def fetch_rows(shop: str, scope: str, seed: str) -> list[dict]:
    return [{'shop_mid': int(r[0]), 'external_id': r[1], 'article': r[2], 'image_url_hd': r[3], 'held': r[4] == 'true', 'url': r[5]}
            for r in psql(select_sql(shop, scope, seed)) if len(r) == 6]


def update_sql(replaces: list[dict], held: bool = False) -> str:
    """Одна транзакция, только image_url_hd, compare-and-set: адрес всё ещё прежний и меша нет (`held` — наоборот, меш есть:
    так пишет только `photo_proof` для доказанного байт-в-байт). Печатает число обновлённых."""
    rows = ''.join(f"{d['shop_mid']}\t{d['external_id']}\t{d['old_hd']}\t{d['new_hd']}\n" for d in replaces
                   if all('\t' not in str(d[k]) and '\n' not in str(d[k]) for k in ('external_id', 'old_hd', 'new_hd')))
    return ("begin;\ncreate temp table pp_new (shop_mid int, external_id text, old_hd text, new_hd text) on commit drop;\n"
            f"copy pp_new from stdin;\n{rows}\\.\n"
            "with u as (update products p set image_url_hd = n.new_hd from pp_new n "
            "where p.shop_mid = n.shop_mid and p.external_id = n.external_id and p.image_url_hd = n.old_hd "
            f"and {'' if held else 'not '}{HELD_SQL} returning 1) select count(*) from u;\ncommit;\n")


def revert_sql(replaces: list[dict]) -> str:
    return ''.join(f"update products set image_url_hd = {lit(d['old_hd'])} where shop_mid = {d['shop_mid']} "
                   f"and external_id = {lit(d['external_id'])} and image_url_hd = {lit(d['new_hd'])};\n" for d in replaces)


def apply(replaces: list[dict], out_dir: str, held: bool = False) -> int:
    """Копия строк до записи (`backup-*.tsv` + `revert.sql`), потом одна транзакция. Возврат — сколько строк обновлено."""
    if not replaces:
        return 0
    os.makedirs(out_dir, exist_ok=True)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    keys = ','.join(f"({d['shop_mid']},{lit(d['external_id'])})" for d in replaces)
    copy = (f"copy (select * from products where (shop_mid, external_id) in ({keys}) order by shop_mid, external_id) to stdout;\n")
    r = subprocess.run(PSQL, input=copy, capture_output=True, text=True)
    if r.returncode != 0 or r.stdout.count('\n') < len(replaces):
        raise RuntimeError('копия строк перед записью не получилась: ' + r.stderr[:300])
    open(os.path.join(out_dir, f'backup-{stamp}.tsv'), 'w', encoding='utf-8').write(r.stdout)
    open(os.path.join(out_dir, f'revert-{stamp}.sql'), 'w', encoding='utf-8').write(revert_sql(replaces))
    res = psql(update_sql(replaces, held))
    return int(res[0][0]) if res and res[0] and res[0][0].isdigit() else 0


# ------------------------------------------------------------------------------------------------ прогон
def run(shop: str, scope: str, limit: int, seed: str, out_dir: str, do_apply: bool, cache_dir: str | None,
        rules: dict | None = None, rows: list[dict] | None = None, opener=None) -> dict:
    rules = rules or load_rules()
    rule = shop_rule(rules, shop)
    if rule is None:
        raise SystemExit(f'магазин {shop!r} не описан в rules/page-photo.json — шаг не запускается')
    rows = fetch_rows(shop, scope, seed) if rows is None else rows
    held = [r for r in rows if r['held']]
    free = [r for r in rows if not r['held']]
    work = free[:limit] if limit else free
    f = Fetcher(rules, cache_dir, opener=opener)
    os.makedirs(out_dir, exist_ok=True)
    results = [decide(r, rule, f, rules) for r in held]   # без сети
    t0 = time.time()
    for i, r in enumerate(work, 1):
        results.append(decide(r, rule, f, rules))
        if i % 50 == 0:
            print(f'{i}/{len(work)} · запросов {f.requests} · из кэша {f.hits} · {int(time.time() - t0)} с', flush=True)
    replaces = [d for d in results if d['status'] == 'replace']
    written = apply(replaces, out_dir) if do_apply else None
    with open(os.path.join(out_dir, 'report.jsonl'), 'w', encoding='utf-8') as fh:
        for d in results:
            fh.write(json.dumps(d, ensure_ascii=False) + '\n')
    by = {}
    for d in results:
        key = d['status'] + (':' + d['reason'] if d['status'] in ('refused', 'skipped') else '')
        by[key] = by.get(key, 0) + 1
    summary = {'shop': shop, 'scope': scope, 'в_выборке': len(rows), 'с_мешем_не_тронуты': len(held), 'обработано': len(work),
               'итоги': by, 'к_замене': len(replaces), 'записано': written, 'запросов': f.requests, 'из_кэша': f.hits}
    json.dump(summary, open(os.path.join(out_dir, 'summary.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return summary


def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--shop')
    ap.add_argument('--scope', choices=('active', 'all'), default='active')
    ap.add_argument('--limit', type=int, default=0, help='сколько товаров без меша обработать (0 — все)')
    ap.add_argument('--seed', default='t0901')
    ap.add_argument('--out')
    ap.add_argument('--cache', default=os.environ.get('SCOUT_PAGE_PHOTO_CACHE') or os.path.join(HERE, 'page-photo-cache'))
    ap.add_argument('--apply', action='store_true', help='записать замены в базу (по умолчанию только отчёт)')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not a.shop or not a.out:
        ap.error('нужны --shop и --out')
    s = run(a.shop, a.scope, a.limit, a.seed, a.out, a.apply, a.cache)
    print(json.dumps(s, ensure_ascii=False, indent=1))
    return 0


def selftest() -> int:
    """Быстрая самопроверка без сети и базы; полный набор — tests/test_page_photo.py."""
    html = ('<script type="application/ld+json">{"@type":"Product","sku":"7","image":["https://x/a/1","https://x/a/2"]}</script>').encode()
    imgs, why = product_images(page_blocks(html), '7', 'https://s/catalog/7/')
    ok = imgs == ['https://x/a/1', 'https://x/a/2'] and not why
    ok = ok and product_images(page_blocks(html), '8', 'https://s/')[1] == 'sku_mismatch'
    print('OK' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
