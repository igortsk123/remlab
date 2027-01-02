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
  python lk_thumbs.py --tick [plan.tsv] --out DIR          # НОЧНОЙ шаг (Z312): новые, сменившиеся, неоткрывшиеся по сроку; план из базы (чтение) или TSV
  python lk_thumbs.py --nochnoj --out DIR                  # НОЧНОЙ шаг refresh_daily (Z344): рубильник rules/lk-thumbs.json:nochnoj_tick (ВЫКЛ), лимит за ночь, WARN вместо отказа
  python lk_thumbs.py --publish --dest ХОСТ:ПАПКА/ [--suho] --out DIR   # ВЫКЛАДКА на СТЕНД (Z343): адрес --dest обязателен, только белый список стенда; только при publish=true в rules/lk-thumbs.json (включает директор); --suho — проверка и счёт без записи
  python lk_thumbs.py --selftest

ЧТО ДЕЛАЕТ `--publish`: проверяет папку (манифест, файлы готовых товаров, заглушка, нет `*.part` и идущего `--tick`) и делает `rsync -a` в папку `--dest`
  (стенд; адреса по умолчанию нет, принимается только белый список стенда из rules/lk-thumbs.json (stend) — слово директора 29.12) БЕЗ удаления; `manifest.json`, `.lock`, `*.part` не едут. Рубильник выключен — код 2, ничего не пишет; проблема папки — код 4. Базу и Caddy не трогает;
  ЛК сам по себе ничего не покажет, пока в снимок не вложат `thumb_url`. Перед первой выкладкой нужен блок Caddy `/test/lk-thumbs/*` (Z340 §3, кнопка владельца).

ЧТО ДЕЛАЕТ `--tick` (по умолчанию не запускается нигде — только руками или кроном по слову директора; на прод не пишет):
  • новый товар (нет записи) и смена фото (`source_sha` другой) — делаем сразу; готовое (ok, файлы на месте, хеш тот же) — пропуск;
  • не открылось — пробуем снова не каждую ночь, а по сроку от `at`: 404 — через 7 суток, 403/429/блок хоста — через 3, прочее (5xx, сеть) — через сутки;
    `net_foto` из-за пустого адреса — только когда у товара адрес появился;
  • сменилось фото, а новое не открылось — прежняя миниатюра остаётся 14 суток (`stale: true`, `popytka_at`, `why`), потом — статус неудачи;
  • товары, которых больше нет в плане (ушли из наличия), в манифесте остаются; их число — `net_v_plane` в итоге; файлы не удаляются;
  • один `--tick` на папку одновременно (замок `.lock`, снимается сам при выходе процесса).

ВЫХОД (`--out`): `s/<h12>.webp` 96×72, `m/<h12>.webp` 320×240, `net-foto.svg` (заглушка), `manifest.json`
  {sku: {h, src: hd|img, at, st: ok|net_foto|ne_otkrylos, sha, w, hh, bs, bm, why?, heavy?, stale?, popytka_at?}}.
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
import re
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
STALE_DAYS = 14                # `--tick`: прежняя миниатюра живёт столько, если новое фото не открылось
RETRY_DAYS = {'http404': 7, 'http403': 3, 'http429': 3, 'host_blok': 3}   # `--tick`: через сколько суток пробовать неоткрывшееся снова
RETRY_DEFAULT = 1              # прочие причины (5xx, сеть, не картинка) — через сутки
MANIFEST = 'manifest.json'
ZAGLUSHKA = 'net-foto.svg'
ZAGLUSHKA_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="96" height="72" viewBox="0 0 96 72">'
                 '<rect width="96" height="72" fill="#eceae6"/>'
                 '<text x="48" y="40" text-anchor="middle" font-family="sans-serif" font-size="11" fill="#8a867f">нет фото</text></svg>')

PSQL = ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', os.environ.get('REMLAB_DEVDB_NAME', 'remlab'),
        '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', '\t']

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import catalog_rules as CR  # noqa: E402 — ЕДИНОЕ условие «живой товар», за рубильником rules/zhivoe.json (Z4591)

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


def rows_from_plan(plan: list[list[str]]) -> list[dict]:
    """Строки `plan_rows()` (sku, url_hd, url_img, source_sha) → словари, как у `read_tsv`."""
    out = []
    for c in plan:
        c = (list(c) + ['', '', '', ''])[:4]
        if c[0]:
            out.append({'sku': c[0], 'hd': c[1], 'img': c[2], 'sha': c[3] or None, 'shop': c[0].split(':')[0]})
    return out


class tick_lock:
    """Замок папки на время `--tick` (flock, снимается сам при выходе процесса, в том числе аварийном): второй `--tick` не мешает первому."""
    def __init__(self, out: str):
        self.path = os.path.join(out, '.lock')
        self.f = None

    def __enter__(self) -> bool:
        import fcntl
        self.f = open(self.path, 'a')
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self.f.close()
            self.f = None
            return False

    def __exit__(self, *exc) -> None:
        if self.f:
            self.f.close()


_PLAN_OLD = "p.status = 'active' and p.in_stock"


def plan_sql() -> str:
    """`PLAN_SQL` как был; при включённом рубильнике живости (`rules/zhivoe.json:vitrina`) — `catalog_rules.alive_sql()` (мёртвые фото не качаем)."""
    assert _PLAN_OLD in PLAN_SQL
    return PLAN_SQL.replace(_PLAN_OLD, CR.zhivoe_ili_kak_bylo(_PLAN_OLD))


def plan_rows() -> list[list[str]]:
    r = subprocess.run(PSQL, capture_output=True, text=True, input=plan_sql())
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


def _utc(s: str | None) -> datetime.datetime | None:
    try:
        return datetime.datetime.strptime(s or '', '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def nado_povtorit(rec: dict | None, row: dict, now: datetime.datetime) -> bool:
    """`--tick`: пробовать ли товар сейчас, если он НЕ «готов» (`done_already` ложь). Нет записи / фото сменилось — да; иначе по давности последней
    попытки и причине (`RETRY_DAYS`, прочее — сутки); пустой адрес — только когда адрес появился."""
    if not rec:
        return True
    if row['sha'] and rec.get('sha') and rec['sha'] != row['sha'] and not rec.get('stale') and rec.get('st') == 'ok':
        return True                                    # ok, но фото сменилось (нет ещё попытки на новом)
    last = _utc(rec.get('popytka_at') or rec.get('at'))
    why = rec.get('why') or ''
    if rec.get('st') == 'net_foto' and why in ('net_adresa', 'adres_ne_goden'):
        return bool(candidates(row['hd'], row['img']))
    if rec.get('st') == 'ok' and not rec.get('stale'):
        return True                                    # ok, но файла нет на диске (done_already ложь) — переделать
    if last is None:
        return True
    codes = [w.split(':', 1)[-1] for w in why.split('|') if w] or ['']
    days = min(RETRY_DAYS.get(c, RETRY_DEFAULT) for c in codes)
    return (now - last).total_seconds() >= days * 86400


def derzhat_staroe(prev: dict | None, new: dict, now: datetime.datetime, out: str) -> dict:
    """`--tick`: новое фото не открылось, а прежняя миниатюра была и лежит на диске — оставляем её на `STALE_DAYS` суток от ЕЁ удачи.
    Возврат: запись для манифеста (`stale: true`, `popytka_at`, `why` — причина последней неудачи)."""
    if new.get('st') == 'ok' or not prev or prev.get('st') != 'ok' or not prev.get('h'):
        return new
    if not all(os.path.exists(os.path.join(out, k, prev['h'] + '.webp')) for k in SIZES):
        return new
    base = _utc(prev.get('at'))
    if base is None or (now - base).total_seconds() >= STALE_DAYS * 86400:
        return new
    return {**prev, 'stale': True, 'popytka_at': new['at'], 'why': new.get('why', '')}


def run(rows: list[dict], out: str, fetch_fn=None, per_shop: int = PER_SHOP, pause: float = PAUSE, progress=None,
        tick: bool = False, now: datetime.datetime | None = None, limit: int | None = None) -> dict:
    """Весь проход: по магазинам параллельно, внутри магазина ≤ per_shop нитей и пауза после каждого запроса.
    `tick=True` (Z312): неоткрывшиеся — по сроку (`nado_povtorit`), прежняя миниатюра при сбое новой держится 14 суток (`derzhat_staroe`).
    `limit` (Z344): за раз не больше N товаров — сначала новые, потом сменившиеся, потом повторы; остальное — завтра (`propusk_limit` в итоге)."""
    if not 1 <= per_shop <= PER_SHOP:
        raise ValueError(f'per_shop 1…{PER_SHOP}')
    now = now or datetime.datetime.now(datetime.timezone.utc)
    os.makedirs(out, exist_ok=True)
    write_atomic(os.path.join(out, ZAGLUSHKA), ZAGLUSHKA_SVG.encode('utf-8'))
    man = load_manifest(out)
    lock = threading.Lock()
    guard = HostGuard()
    cnt = collections.Counter()
    by_shop = collections.defaultdict(list)
    todo = []
    for r in rows:
        rec = man.get(r['sku'])
        if done_already(rec, r, out):
            cnt['propusk_gotovo'] += 1
        elif tick and not nado_povtorit(rec, r, now):
            cnt['propusk_zhdet'] += 1
        else:
            todo.append((0 if not rec else 1 if rec.get('st') == 'ok' else 2, r))   # 0 — новый, 1 — сменилось фото, 2 — повтор неоткрывшегося
    if limit is not None and len(todo) > limit:
        todo.sort(key=lambda p: p[0])                                               # сортировка устойчивая: порядок плана внутри группы
        cnt['propusk_limit'] = len(todo) - limit
        todo = todo[:limit]
    for _, r in todo:
        by_shop[r['shop']].append(r)
    if tick:
        cnt['net_v_plane'] = len(set(man) - {r['sku'] for r in rows})

    def one(r):
        rec = build_one(r, out, fetch_fn, now=now, guard=guard)
        if tick:
            rec = derzhat_staroe(man.get(r['sku']), rec, now, out)
        with lock:
            man[r['sku']] = rec
            cnt['ok_staroe' if rec.get('stale') else rec['st']] += 1
            if rec.get('heavy'):
                cnt['heavy'] += 1
            n = sum(cnt[k] for k in ('ok', 'ok_staroe', 'net_foto', 'ne_otkrylos'))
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


# ---------- выкладка на сайт (Z343) ----------
RULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rules', 'lk-thumbs.json')
# Z380 (красный CI ops 30.12: литерал адреса прода в скрипте требует строки в PUTI.md): адреса прода в коде НЕТ. Запрет «на прод миниатюры не выкладываем»
# (слово директора через c8, 29.12 23:09) — БЕЛЫЙ список: выкладка только в то, что перечислено в rules/lk-thumbs.json → `stend` (папки и хосты стенда); остальное отвергается.
PUBLISH_SSH = 'ssh -o BatchMode=yes -o ConnectTimeout=20'   # ключ хоста — как у системного ssh (ask + BatchMode: неизвестный хост — отказ, не «принять»); порт — по умолчанию
STEND_DEFAULT = {'puti': ['/mnt/test-sreda/'], 'hosty': ['192.168.0.44']}   # нет файла/ключа `stend` — только эти (стенд pakardev: /mnt/test-sreda/…)


def stend_cfg(path: str = RULES) -> dict:
    """Белый список стенда из rules/lk-thumbs.json → `stend` = {"puti": [префиксы папок], "hosty": [хосты]}; нет файла/ключа/не тот вид — STEND_DEFAULT."""
    try:
        s = json.load(open(path, encoding='utf-8')).get('stend')
        if isinstance(s, dict) and isinstance(s.get('puti'), list) and isinstance(s.get('hosty'), list) and s['puti']:
            return {'puti': [str(x) for x in s['puti']], 'hosty': [str(x) for x in s['hosty']]}
    except (OSError, ValueError, AttributeError):
        pass
    return STEND_DEFAULT


def stend_ok(dest: str, rules: str = RULES) -> bool:
    """`dest` — локальная папка (без «хост:») под одним из `puti`, либо `[пользователь@]хост:/папка` с хостом из `hosty` и папкой под `puti`. `..` в пути — нет."""
    d = (dest or '').strip()
    cfg = stend_cfg(rules)
    host, sep, p = d.partition(':')
    if sep:
        if host.rsplit('@', 1)[-1] not in cfg['hosty']:
            return False
    else:
        p = d
    return bool(p) and '..' not in p.split('/') and any(p.startswith(x) for x in cfg['puti'])


def publish_on(path: str = RULES) -> bool:
    """Рубильник `publish` в rules/lk-thumbs.json: включает ТОЛЬКО директор; нет файла, не читается или не `true` — выключено."""
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f).get('publish') is True
    except (OSError, ValueError, AttributeError):
        return False


def publish_problems(out: str) -> list[str]:
    """Что мешает выкладке (пусто — можно): манифест, все файлы готовых товаров на месте, заглушка, нет недописанных `*.part` и идущего `--tick`."""
    man = load_manifest(out)
    hs = sorted({r['h'] for r in man.values() if isinstance(r, dict) and r.get('st') == 'ok' and r.get('h')})
    if not hs:
        return ['манифест пуст или в нём нет готовых миниатюр (st=ok)']
    miss = [f'{k}/{h}.webp' for h in hs for k in SIZES if not os.path.exists(os.path.join(out, k, h + '.webp'))]
    res = []
    if miss:
        res.append(f'нет файлов готовых товаров: {len(miss)} (например {", ".join(miss[:3])})')
    if not os.path.exists(os.path.join(out, ZAGLUSHKA)):
        res.append(f'нет заглушки {ZAGLUSHKA}')
    part = [n for d in ('', *SIZES) if os.path.isdir(os.path.join(out, d)) for n in os.listdir(os.path.join(out, d)) if n.endswith('.part')]
    if part:
        res.append(f'недописанные файлы *.part: {len(part)} — идёт проход')
    with tick_lock(out) as got:
        if not got:
            res.append('идёт --tick (замок .lock)')
    return res


def publish(out: str, suho: bool = False, dest: str | None = None, rules: str = RULES, run_fn=subprocess.run) -> int:
    """`rsync -a` без удаления: файлы только добавляются; manifest.json и служебное не едут. `suho` — `rsync -n`, ничего не пишет.
    Адрес `dest` обязателен — по умолчанию его нет; принимается только белый список стенда (rules/lk-thumbs.json → stend: папки и хосты), остальное, в том числе любой прод, отвергается.
    Коды: 0 — готово, 2 — рубильник выключен, 4 — нет/запрещён адрес или выкладке мешает проблема из publish_problems, иначе код rsync."""
    if not dest:
        print('[publish] не указан --dest (куда: хост:/папка/ стенда); адреса по умолчанию нет — на прод не выкладываем')
        return 4
    if not stend_ok(dest, rules):
        print(f'[publish] --dest «{dest}» отвергнут: не из белого списка стенда (rules/lk-thumbs.json → stend); миниатюры на прод не выкладываем (слово директора 29.12); нужен стенд')
        return 4
    if not suho and not publish_on(rules):
        print('[publish] выключено (rules/lk-thumbs.json: publish ≠ true) — ничего не пишу; проверка без записи: --publish --suho')
        return 2
    if not os.path.isdir(out):
        print(f'[publish] нет папки {out}')
        return 4
    problems = publish_problems(out)
    if problems:
        print('[publish] стоп, не выкладываю: ' + '; '.join(problems))
        return 4
    cmd = ['rsync', '-a', '--stats', '--exclude', MANIFEST, '--exclude', '.lock', '--exclude', '*.part'] + (['-n'] if suho else []) \
        + ['-e', PUBLISH_SSH, out.rstrip('/') + '/', dest]
    r = run_fn(cmd, capture_output=True, text=True, timeout=3600)
    if r.returncode != 0:
        print(f'[publish] rsync rc={r.returncode}: {(r.stderr or "").strip()[-200:]}')
        return r.returncode
    n = re.search(r'files transferred: ([\d,]+)', r.stdout or '')
    b = re.search(r'Total transferred file size: ([\d,]+)', r.stdout or '')
    print(f'[publish] {"сухо (ничего не записано), ушло бы" if suho else "выложено"}: файлов {n.group(1) if n else "?"}, '
          f'{round(int(b.group(1).replace(",", "")) / 1048576, 1) if b else "?"} МБ → {dest}')
    return 0


# ---------- ночной шаг refresh_daily (Z344) ----------
NOCHNOJ_DEFAULTS = {'per_shop': 2, 'limit': 600, 'min_ok_dlya_tika': 1000}
WARN_NE_OTKRYLOS = 0.06        # доля неоткрывшихся среди сегодняшних попыток, с которой шаг пишет WARN (норма по Z261 ≈ 3 %)


def nochnoj_cfg(path: str = RULES) -> dict:
    """Настройки ночного шага из rules/lk-thumbs.json; рубильник `nochnoj_tick` — только `true` включает; числа вне допуска → по умолчанию."""
    try:
        with open(path, encoding='utf-8') as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = {}
    raw = raw if isinstance(raw, dict) else {}
    cfg = {'on': raw.get('nochnoj_tick') is True}
    for k, d in NOCHNOJ_DEFAULTS.items():
        v = raw.get(k)
        cfg[k] = v if isinstance(v, int) and not isinstance(v, bool) and v >= 1 else d
    cfg['per_shop'] = min(cfg['per_shop'], PER_SHOP)
    return cfg


def nochnoj(out: str, tsv: str | None = None, rules: str = RULES, plan_fn=None, fetch_fn=None, pause: float = PAUSE) -> int:
    """Ночной шаг `refresh_daily.sh` (Z344): `--tick` с лимитом, под рубильником. Всегда код 0, кроме настоящей поломки (исключение → FAIL шага):
    выключено / нет первого прохода / пустой план / занят замок — строка и 0 (`WARN:код: текст` — контракт шага, виден в сводке ночи).
    Первый полный проход (33 тыс. товаров) ночью на pakardev не допускаем: манифест с ≥ `min_ok_dlya_tika` готовых приходит с cpu1 заранее."""
    cfg = nochnoj_cfg(rules)
    if not cfg['on']:
        print('lk_thumbs: ночной шаг выключен (rules/lk-thumbs.json: nochnoj_tick ≠ true)')
        return 0
    ok = sum(1 for r in load_manifest(out).values() if isinstance(r, dict) and r.get('st') == 'ok')
    if ok < cfg['min_ok_dlya_tika']:
        print(f'WARN:lk_thumbs_net_manifesta: первый проход не сделан — в манифесте готовых {ok} из {cfg["min_ok_dlya_tika"]}; ночной шаг не стартовал '
              f'(полный проход — на cpu1, потом манифест и файлы сюда)')
        return 0
    rows = read_tsv(tsv) if tsv else rows_from_plan((plan_fn or plan_rows)())
    if not rows:
        print('WARN:lk_thumbs_plan_pust: план из базы пуст — шаг ничего не делал (признак сбоя загрузки товаров); манифест не тронут')
        return 0
    with tick_lock(out) as got:
        if not got:
            print('WARN:lk_thumbs_zamok: на папке уже идёт другой --tick (замок .lock) — этой ночью пропуск')
            return 0
        res = run(rows, out, fetch_fn=fetch_fn, per_shop=cfg['per_shop'], pause=pause, tick=True, limit=cfg['limit'])
    print(json.dumps(res, ensure_ascii=False))
    tried = sum(res.get(k, 0) for k in ('ok', 'ok_staroe', 'net_foto', 'ne_otkrylos'))
    print(f'DIGEST:миниатюры: ok +{res.get("ok", 0)}, прежняя держится {res.get("ok_staroe", 0)}, нет фото {res.get("net_foto", 0)}, '
          f'не открылось {res.get("ne_otkrylos", 0)}, ждёт срока {res.get("propusk_zhdet", 0)}, не вошло в лимит {res.get("propusk_limit", 0)}, '
          f'вне плана {res.get("net_v_plane", 0)}')
    if tried >= 50 and res.get('ne_otkrylos', 0) / tried > WARN_NE_OTKRYLOS:
        print(f'WARN:lk_thumbs_ne_otkrylos: не открылось {res["ne_otkrylos"]} из {tried} сегодняшних попыток (> {round(WARN_NE_OTKRYLOS * 100)} %) — смотреть причины в манифесте (why)')
    return 0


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
    ap.add_argument('--tick', action='store_true', help='ночной шаг (Z312): новые, сменившиеся, неоткрывшиеся по сроку; TSV не нужен — план из базы (чтение)')
    ap.add_argument('--nochnoj', action='store_true', help='ночной шаг refresh_daily (Z344): --tick с лимитом под рубильником nochnoj_tick в rules/lk-thumbs.json (по умолчанию ВЫКЛ); WARN и код 0 вместо отказа')
    ap.add_argument('--limit', type=int, metavar='N', help='за раз не больше N товаров (новые → сменившиеся → повторы); для --tick/--bulk')
    ap.add_argument('--dest', metavar='ХОСТ:ПАПКА/', help='для --publish: куда выкладывать (стенд); обязателен, только белый список стенда (rules/lk-thumbs.json → stend)')
    ap.add_argument('--publish', action='store_true', help='выкладка папки --out на сайт (Z343): rsync без удаления; нужен рубильник publish=true в rules/lk-thumbs.json (включает директор); с --suho — проверка без записи')
    ap.add_argument('--per-shop', type=int, default=PER_SHOP, metavar='N', help=f'соединений на магазин, 1…{PER_SHOP} (по умолчанию {PER_SHOP})')
    ap.add_argument('--out', default=os.path.expanduser('~/scout-scenes/lk-thumbs'))
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if a.plan:
        for r in plan_rows():
            print('\t'.join(r))
        return 0
    if not 1 <= a.per_shop <= PER_SHOP:
        ap.error(f'--per-shop: от 1 до {PER_SHOP}')
    if a.limit is not None and a.limit < 1:
        ap.error('--limit: не меньше 1')
    if a.publish:
        return publish(a.out, suho=a.suho, dest=a.dest)
    if a.nochnoj:
        return nochnoj(a.out, a.tsv)
    if a.tick:
        rows = read_tsv(a.tsv) if a.tsv else rows_from_plan(plan_rows())
        if not rows:
            print('[tick] план пуст — ничего не делаю (защита от пустого плана: базу не меняю, манифест не трогаю)')
            return 1
        os.makedirs(a.out, exist_ok=True)
        with tick_lock(a.out) as got:
            if not got:
                print('[tick] уже идёт другой --tick на этой папке (замок .lock) — выхожу')
                return 3
            print(json.dumps(run(rows, a.out, per_shop=a.per_shop, tick=True, limit=a.limit, progress=lambda n, c: print(n, c, flush=True)), ensure_ascii=False))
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
        print(json.dumps(run(rows, a.out, per_shop=a.per_shop, limit=a.limit, progress=lambda n, c: print(n, c, flush=True)), ensure_ascii=False))
        return 0
    ap.error('укажите режим: --suho, --obrazec N, --bulk или --tick')


if __name__ == '__main__':
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.exit(main())
