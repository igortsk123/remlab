#!/usr/bin/env python3
"""Z240 (проект Z235): миниатюры товаров для личного кабинета «Магазины → Товары».

ЗАЧЕМ. ЛК показывает превью товара. Брать фото магазина напрямую нельзя: у части магазинов адрес не открывается с нашего
домена или сервера (цепочка сертификатов divan CDN, мёртвые ссылки tvoydom), картинки тяжёлые (до 430 КБ). Свои маленькие
копии — WebP двух размеров, имя по хешу байтов (смена фото = новое имя, кэш браузера не устаревает).

ВХОД — TSV (табуляция), строка на товар: `sku  url_hd  url_img  source_sha` (sku = `магазин:external_id`; пустое — пустая колонка).
  python lk_thumbs.py --plan > plan.tsv                    # список из базы (ТОЛЬКО чтение), активные в наличии
  python lk_thumbs.py --suho plan.tsv                      # сухо: кого, откуда, сколько по магазинам; ничего не скачивает и не пишет
  python lk_thumbs.py --obrazec 20 plan.tsv --out DIR      # скачать N картинок (по кругу по магазинам), 1 запрос в секунду
  python lk_thumbs.py --bulk plan.tsv --out DIR            # ПОЛНЫЙ проход (на cpu1 через heavy-slot, по слову директора)
  python lk_thumbs.py --selftest

ВЫХОД (`--out`): `s/<h12>.webp` 96×72, `m/<h12>.webp` 320×240, `net-foto.svg` (заглушка), `manifest.json`
  {sku: {h, src: hd|img, at, st: ok|net_foto|ne_otkrylos, sha, w, hh, bs, bm, why?, heavy?}}.
Правила: потолок файла 20 КБ (качество вниз 72→60→50→40, дальше — пометка heavy, файл всё равно кладётся); ≤4 соединения на
магазин и пауза между запросами; адрес divan CDN (cdn*.divan.ru) пропускается — берём запасной `url_img` Гдеслон; 403/429 —
пауза и пропуск адреса. Базу не меняет, на прод не пишет (выкладка — отдельным шагом по слову директора).
"""
import argparse
import collections
import datetime
import hashlib
import io
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

SIZES = {'s': (96, 72, 70), 'm': (320, 240, 72)}   # вписать в w×h, качество
QUALITIES = (72, 60, 50, 40)
CEILING = 20 * 1024            # потолок файла, байт
MAX_SRC = 8 * 1024 * 1024      # больше исходник не читаем
UA = {'User-Agent': 'remlab-thumbs/1.0'}
BAD_HOSTS = ('cdn0.divan.ru', 'cdn1.divan.ru', 'cdn2.divan.ru', 'cdn3.divan.ru', 'cdn.divan.ru')   # неполная цепочка сертификата (Z226)
PER_SHOP = 4                   # соединений на магазин
PAUSE = 0.25                   # пауза после запроса, сек (на нитку)
BACKOFF = 60                   # пауза при 403/429, сек
TIMEOUT = 25
MANIFEST = 'manifest.json'
ZAGLUSHKA = 'net-foto.svg'
ZAGLUSHKA_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="96" height="72" viewBox="0 0 96 72">'
                 '<rect width="96" height="72" fill="#eceae6"/>'
                 '<text x="48" y="40" text-anchor="middle" font-family="sans-serif" font-size="11" fill="#8a867f">нет фото</text></svg>')

PSQL = ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', os.environ.get('REMLAB_DEVDB_NAME', 'remlab'),
        '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', '\t']

PLAN_SQL = ("begin read only; "
            "select p.shop_mid||':'||p.external_id, coalesce(p.image_url_hd,''), coalesce(p.image_url,''), coalesce(c.source_sha,'') "
            "from products p left join product_photo_current c on c.sku = p.shop_mid||':'||p.external_id "
            "where p.status = 'active' and p.in_stock order by 1; commit;")


class BadSource(Exception):
    """Адрес не открылся или байты не картинка: `why` — одно слово для манифеста."""

    def __init__(self, why: str):
        super().__init__(why)
        self.why = why


# ---------- вход ----------
def norm_url(u: str) -> str:
    u = (u or '').strip()
    if u.startswith('//'):
        u = 'https:' + u
    return u


def host_of(u: str) -> str:
    return u.split('/')[2].lower() if u.startswith(('http://', 'https://')) and u.count('/') >= 3 else ''


def candidates(url_hd: str, url_img: str) -> list[tuple[str, str]]:
    """Адреса по порядку: (метка hd|img, адрес). HD с divan CDN пропускаем (серверу не открывается), запасной — Гдеслон."""
    out = []
    hd, img = norm_url(url_hd), norm_url(url_img)
    if hd and host_of(hd) not in BAD_HOSTS:
        out.append(('hd', hd))
    if img and img != hd:
        out.append(('img', img))
    return out


def read_tsv(path: str) -> list[dict]:
    rows = []
    with open(path, encoding='utf-8') as f:
        for ln in f:
            ln = ln.rstrip('\n')
            if not ln or ln.startswith('#'):
                continue
            c = (ln.split('\t') + ['', '', '', ''])[:4]
            if not c[0]:
                continue
            rows.append({'sku': c[0], 'hd': c[1], 'img': c[2], 'sha': c[3] or None, 'shop': c[0].split(':')[0]})
    return rows


def plan_rows() -> list[list[str]]:
    r = subprocess.run(PSQL, capture_output=True, text=True, input=PLAN_SQL)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[:400])
    return [ln.split('\t') for ln in r.stdout.strip().split('\n') if ln and ln not in ('BEGIN', 'COMMIT')]


# ---------- сеть и картинка ----------
def fetch(url: str, timeout: int = TIMEOUT) -> bytes:
    """Скачать (подменяется в тестах). Ошибки — BadSource: http404, http403, http429, setevoj, bolshoj."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
            data = r.read(MAX_SRC + 1)
    except urllib.error.HTTPError as e:
        raise BadSource(f'http{e.code}')
    except Exception:
        raise BadSource('setevoj')
    if len(data) > MAX_SRC:
        raise BadSource('bolshoj')
    return data


def to_webp(data: bytes, w: int, h: int, q0: int, ceiling: int = CEILING) -> tuple[bytes, int, tuple[int, int], bool]:
    """Вписать в w×h (без кадрирования и без увеличения), прозрачность — на белый. Возврат: байты, качество, размер, тяжёлый ли."""
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        raise BadSource('ne_kartinka')
    if im.mode in ('RGBA', 'LA', 'P'):
        im = im.convert('RGBA')
        bg = Image.new('RGB', im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        im = bg
    else:
        im = im.convert('RGB')
    im.thumbnail((w, h))
    last = (b'', q0)
    for q in [q0] + [x for x in QUALITIES if x < q0]:
        buf = io.BytesIO()
        im.save(buf, 'WEBP', quality=q, method=4)
        last = (buf.getvalue(), q)
        if len(last[0]) <= ceiling:
            return last[0], q, im.size, False
    return last[0], last[1], im.size, True


def h12(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12]


def write_atomic(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    part = f'{path}.{os.getpid()}.{threading.get_ident()}.part'   # одно фото у разных товаров — одно имя, нитки не должны делить файл
    with open(part, 'wb') as f:
        f.write(data)
    os.replace(part, path)


# ---------- один товар ----------
class HostGuard:
    """Сайт отвечает 403/429 подряд (защита от ботов, у gipfel.ru так со всеми адресами) — после LIMIT отказов подряд его адреса
    в этом проходе пропускаем, а не ждём минуту на каждый товар. Обход защиты не делаем."""

    def __init__(self, limit: int = 3):
        self.limit, self.n, self.blocked, self.lock = limit, collections.Counter(), set(), threading.Lock()

    def check(self, host: str) -> None:
        if host in self.blocked:
            raise BadSource('host_blok')

    def ok(self, host: str) -> None:
        with self.lock:
            self.n[host] = 0

    def fail(self, host: str) -> bool:
        """Учесть отказ; True — подождать BACKOFF, False — сайт заблокирован до конца прохода."""
        with self.lock:
            self.n[host] += 1
            if self.n[host] >= self.limit:
                self.blocked.add(host)
            return host not in self.blocked


def build_one(row: dict, out: str, fetch_fn=None, now=None, guard: HostGuard | None = None) -> dict:
    """Скачать, нарезать, записать s/ и m/. Возврат — запись манифеста. Не падает: сбой — st=ne_otkrylos/net_foto."""
    fetch_fn = fetch_fn or fetch
    at = (now or datetime.datetime.now(datetime.timezone.utc)).strftime('%Y-%m-%dT%H:%M:%SZ')
    cands = candidates(row['hd'], row['img'])
    if not cands:
        return {'st': 'net_foto', 'at': at, 'sha': row['sha'], 'why': 'net_adresa' if not (row['hd'] or row['img']) else 'adres_ne_goden'}
    whys = []
    for src, url in cands:
        host = host_of(url)
        try:
            try:
                if guard:
                    guard.check(host)
                data = fetch_fn(url)
            except BadSource as e:
                if e.why in ('http403', 'http429') and (guard.fail(host) if guard else True):
                    SLEEP(BACKOFF)
                raise
            if guard:
                guard.ok(host)
            rec = {'st': 'ok', 'h': h12(data), 'src': src, 'at': at, 'sha': row['sha']}
            for k, (w, hh, q) in SIZES.items():
                b, qq, size, heavy = to_webp(data, w, hh, q)
                write_atomic(os.path.join(out, k, rec['h'] + '.webp'), b)
                rec['b' + k] = len(b)
                if k == 'm':
                    rec['w'], rec['hh'] = size
                if heavy:
                    rec['heavy'] = True
            return rec
        except BadSource as e:
            whys.append(f'{src}:{e.why}')
    return {'st': 'ne_otkrylos', 'at': at, 'sha': row['sha'], 'why': '|'.join(whys)}


SLEEP = time.sleep   # подменяется в тестах


# ---------- проход ----------
def load_manifest(out: str) -> dict:
    try:
        with open(os.path.join(out, MANIFEST), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_manifest(out: str, man: dict) -> None:
    write_atomic(os.path.join(out, MANIFEST), json.dumps(man, ensure_ascii=False, sort_keys=True).encode('utf-8'))


def done_already(rec: dict | None, row: dict, out: str) -> bool:
    """Продолжение после обрыва: уже сделано, если запись ok, оба файла на месте и хеш источника не сменился."""
    if not rec or rec.get('st') != 'ok':
        return False
    if row['sha'] and rec.get('sha') != row['sha']:
        return False
    return all(os.path.exists(os.path.join(out, k, rec['h'] + '.webp')) for k in SIZES)


def run(rows: list[dict], out: str, fetch_fn=None, per_shop: int = PER_SHOP, pause: float = PAUSE, progress=None) -> dict:
    """Весь проход: по магазинам параллельно, внутри магазина ≤ per_shop нитей и пауза после каждого запроса."""
    os.makedirs(out, exist_ok=True)
    write_atomic(os.path.join(out, ZAGLUSHKA), ZAGLUSHKA_SVG.encode('utf-8'))
    man = load_manifest(out)
    lock = threading.Lock()
    guard = HostGuard()
    cnt = collections.Counter()
    by_shop = collections.defaultdict(list)
    for r in rows:
        if done_already(man.get(r['sku']), r, out):
            cnt['propusk_gotovo'] += 1
        else:
            by_shop[r['shop']].append(r)

    def one(r):
        rec = build_one(r, out, fetch_fn, guard=guard)
        with lock:
            man[r['sku']] = rec
            cnt[rec['st']] += 1
            if rec.get('heavy'):
                cnt['heavy'] += 1
            n = sum(cnt[k] for k in ('ok', 'net_foto', 'ne_otkrylos'))
            if n % 500 == 0:
                save_manifest(out, man)
                if progress:
                    progress(n, dict(cnt))
        if pause:
            SLEEP(pause)

    def shop(items):
        with ThreadPoolExecutor(max_workers=per_shop) as ex:
            list(ex.map(one, items))

    if by_shop:
        with ThreadPoolExecutor(max_workers=len(by_shop)) as ex:
            list(ex.map(shop, by_shop.values()))
    save_manifest(out, man)
    return dict(cnt)


# ---------- сухой режим и образец ----------
def suho(rows: list[dict]) -> dict:
    """Что сделал бы проход: по магазинам — товаров, откуда адрес, без адреса, с адресом divan CDN. Без сети и записи."""
    per = collections.defaultdict(collections.Counter)
    for r in rows:
        c = candidates(r['hd'], r['img'])
        p = per[r['shop']]
        p['товаров'] += 1
        p['источник ' + (c[0][0] if c else 'нет')] += 1
        if r['hd'] and host_of(norm_url(r['hd'])) in BAD_HOSTS:
            p['hd_divan_cdn_пропущен'] += 1
        if len(c) > 1:
            p['есть_запасной'] += 1
    n = len(rows)
    sec = max((c['товаров'] for c in per.values()), default=0) / PER_SHOP * (PAUSE + 0.3)
    return {'товаров': n, 'магазины': {k: dict(v) for k, v in sorted(per.items())},
            'оценка_секунд_по_самому_большому_магазину': round(sec)}


def pick_obrazec(rows: list[dict], n: int) -> list[dict]:
    """N товаров по кругу по магазинам (порядок по sku — повторяемо); только те, у кого есть адрес."""
    by = collections.defaultdict(list)
    for r in sorted(rows, key=lambda x: x['sku']):
        if candidates(r['hd'], r['img']):
            by[r['shop']].append(r)
    out, i = [], 0
    shops = sorted(by)
    while len(out) < n and shops:
        for s in list(shops):
            if i < len(by[s]):
                out.append(by[s][i])
                if len(out) == n:
                    break
            else:
                shops.remove(s)
        i += 1
    return out


def obrazec(rows: list[dict], n: int, out: str, fetch_fn=None, pause: float = 1.0) -> list[dict]:
    """Скачать N штук по одной (1 запрос в секунду), вернуть таблицу: sku, откуда, статус, размеры, время."""
    os.makedirs(out, exist_ok=True)
    write_atomic(os.path.join(out, ZAGLUSHKA), ZAGLUSHKA_SVG.encode('utf-8'))
    man, tab, guard = load_manifest(out), [], HostGuard()
    for r in pick_obrazec(rows, n):
        t0 = time.time()
        rec = build_one(r, out, fetch_fn, guard=guard)
        man[r['sku']] = rec
        tab.append({'sku': r['sku'], **{k: rec.get(k) for k in ('st', 'src', 'bs', 'bm', 'w', 'hh', 'why', 'heavy')},
                    'мс': round((time.time() - t0) * 1000)})
        SLEEP(pause)
    save_manifest(out, man)
    return tab


# ---------- самопроверка (без сети: сеть подменена) ----------
def _selftest() -> int:
    import remlab_tmp
    import tempfile
    remlab_tmp.use('lk_thumbs_selftest')
    from PIL import Image
    fails = []

    def ok(c, name):
        print(('ok   ' if c else 'FAIL ') + name)
        if not c:
            fails.append(name)

    def png(w, h, mode='RGB', color=(200, 30, 30)):
        b = io.BytesIO()
        Image.new(mode, (w, h), color).save(b, 'PNG')
        return b.getvalue()

    ok(candidates('//a.ru/x.jpg', '//b.ru/y.jpg') == [('hd', 'https://a.ru/x.jpg'), ('img', 'https://b.ru/y.jpg')], 'адреса: hd, потом запасной, // → https')
    ok(candidates('https://cdn0.divan.ru/x.jpg', '//imgng.gdeslon.ru/y.jpg') == [('img', 'https://imgng.gdeslon.ru/y.jpg')], 'divan CDN пропущен, берём Гдеслон')
    ok(candidates('', '') == [], 'нет адресов — пусто')
    d = tempfile.mkdtemp()
    rows = [{'sku': '1:a', 'hd': 'https://x.ru/a', 'img': '', 'sha': None, 'shop': '1'},
            {'sku': '1:b', 'hd': 'https://x.ru/b404', 'img': '', 'sha': None, 'shop': '1'},
            {'sku': '2:c', 'hd': '', 'img': '', 'sha': None, 'shop': '2'}]

    def fake(u):
        if u.endswith('b404'):
            raise BadSource('http404')
        return png(900, 600)
    global SLEEP
    old, SLEEP = SLEEP, lambda s: None
    try:
        res = run(rows, d, fake, pause=0)
    finally:
        SLEEP = old
    man = load_manifest(d)
    ok(res == {'ok': 1, 'ne_otkrylos': 1, 'net_foto': 1}, f'итог 1 ок / 1 не открылось / 1 нет фото: {res}')
    ok(man['1:a']['st'] == 'ok' and os.path.exists(os.path.join(d, 'm', man['1:a']['h'] + '.webp')), 'ok: файлы s/ и m/ на месте')
    ok(os.path.getsize(os.path.join(d, 's', man['1:a']['h'] + '.webp')) <= CEILING, 'потолок 20 КБ')
    ok(man['1:b']['st'] == 'ne_otkrylos' and 'h' not in man['1:b'], '404: ne_otkrylos, файла нет')
    ok(man['2:c']['st'] == 'net_foto', 'нет адреса: net_foto')
    ok(os.path.exists(os.path.join(d, ZAGLUSHKA)), 'заглушка net-foto.svg записана')
    print('selftest', 'OK' if not fails else f'FAIL {fails}')
    return 1 if fails else 0


def main() -> int:
    ap = argparse.ArgumentParser(description='Миниатюры товаров для ЛК (Z240)')
    ap.add_argument('tsv', nargs='?')
    ap.add_argument('--plan', action='store_true', help='вывести список из базы (только чтение)')
    ap.add_argument('--suho', action='store_true', help='сухо: без скачивания и записи')
    ap.add_argument('--obrazec', type=int, metavar='N', help='скачать N картинок (1 запрос в секунду)')
    ap.add_argument('--bulk', action='store_true', help='полный проход (по слову директора, cpu1 через heavy-slot)')
    ap.add_argument('--out', default=os.path.expanduser('~/scout-scenes/lk-thumbs'))
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if a.plan:
        for r in plan_rows():
            print('\t'.join(r))
        return 0
    if not a.tsv:
        ap.error('нужен TSV (сделать: --plan > plan.tsv)')
    rows = read_tsv(a.tsv)
    if a.suho:
        print(json.dumps(suho(rows), ensure_ascii=False, indent=1))
        return 0
    if a.obrazec:
        for t in obrazec(rows, a.obrazec, a.out):
            print(json.dumps(t, ensure_ascii=False))
        return 0
    if a.bulk:
        print(json.dumps(run(rows, a.out, progress=lambda n, c: print(n, c, flush=True)), ensure_ascii=False))
        return 0
    ap.error('укажите режим: --suho, --obrazec N или --bulk')


if __name__ == '__main__':
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.exit(main())
