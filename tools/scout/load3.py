#!/usr/bin/env python3
"""Загрузка каталога: свежие фиды Гдеслона (feeds2/*.zip) → upsert в products (+ product_enrichment).

Что делает (план catalog-load-hardening, П2; история — ADR-0068/0107/0141):
- Ключ товара — (merchant_id из АТРИБУТА оффера, id оффера). Раньше mid брался regex-ом из партнёрской
  ссылки; теперь ссылка — только фолбэк с WARN при расхождении.
- Из фида читаются ВСЕ нужные поля: article (артикул магазина — общий ключ с API Гдеслона),
  original_picture (крупное фото 800×600 → image_url_hd; раньше HD шло только через API и покрывало 63 %),
  description (пустое описание фида НЕ затирает уже известное).
- Отпечатки изменений (эффективные, версия HASH_VERSION): коммерческий, текстовый (по ЭФФЕКТИВНОМУ
  описанию), геометрический, картинки (image_url — контракт GPT), HD-картинки, параметров (весь
  канонизированный params). Смена смысла → product_enrichment.enrichment_status='stale' (payload остаётся,
  capabilities продолжает его читать); смена контракта хешей (HASH_VERSION) → baseline без stale.
- Предохранитель «похудевший фид» — ПО МАГАЗИНУ (mid) и против последнего УСПЕШНОГО прогона из
  журнала catalog_import_runs (не против числа строк в БД): похудевший магазин исключается из прогона
  (его строки и статусы не трогаются), остальные грузятся. Обход — FORCE_SHRINK=all|<mid,...>.
- Дедупликация (mid, external_id) до upsert; товары, статусы и хеши пишутся ОДНОЙ транзакцией.
- HD из фида пишется новым товарам и товарам без HD; товар с УЖЕ сгенерированным мешом без HD
  бэкфилл минует (его ведёт hd_backfill.py: сверка байтов, снятие ready, новое задание).
- Товары, исчезнувшие из свежего фида → status missing → archived (3 пропуска). Магазины без свежего
  фида (карантин feed_guard) не трогаем.
- НАЛИЧИЕ ЗДЕСЬ НЕ РЕШАЕТСЯ: `products.in_stock` считает `stock_truth.reconcile()` в конце прогона.

Запуск:  load3.py            — прогон (нужна БД)
         load3.py --selftest — чистый разбор фикстуры tests/fixtures/feed-mini.xml.zip, без БД
Env:     SCOUT_FEEDS_DIR, SCOUT_PSQL_CMD, SCOUT_ROLES_PATH, SCOUT_PRIORS_PATH (см. dim_resolver), FORCE_SHRINK
"""
import glob
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.parse
import zipfile
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
FEEDS = os.environ.get('SCOUT_FEEDS_DIR') or os.path.join(HERE, 'feeds2')
ROLES_PATH = os.environ.get('SCOUT_ROLES_PATH') or os.path.join(HERE, 'category-roles.json')
FRESH_PATH = os.environ.get('SCOUT_FRESH_PATH') or os.path.join(HERE, 'feed-freshness.json')
REPORT_PATH = os.environ.get('SCOUT_FEED_REPORT_PATH') or os.path.join(HERE, 'feed-report.json')   # Z186: дубли с разными значениями и неизвестные категории, по прогону
PSQL = shlex.split(os.environ.get('SCOUT_PSQL_CMD') or '') or [
    "docker", "exec", "-i", "remlab-devdb", "psql", "-U", "remlab", "-d", "remlab", "-q", "-v", "ON_ERROR_STOP=1"]
HASH_VERSION = 10         # 1 — четыре хеша по фидовым полям; 2 — эффективное описание + attrs + hd; 3 — оси по магазину/роли; 4 — tvoydom оси перевёрнуты по замеру + тройка в названии (03.09); 5 — пороги правдоподобия по роли: плоский свет, ваза-шар, роль света по «Тип» (catalog-holes-bank, 23.10); 6 — трансформеры Орматек: собранные Ш×Г×В по спальному месту (Н3, 23.10); 7 — поля вылета люстры drop_min/max/adj в evidence (Н2в этап 2, 23.10); 8 — глубина диванов/кресел divan.ru из «Размеры: Глубина габаритная» (conv-14, 04.11); 9 — глубина диванов mnogomebeli/divanboss с чертежа из кэша `drawing_dims` (conv-15, 04.11); 10 — картины/зеркала divan.ru «Размеры» Ш×В, толщина плоских от 0,5 см, лицо+толщина зеркал tvoydom, «Длина» gipfel → d, одна горизонталь у круглого декора tvoydom, «Длина» ковра tvoydom → d (T-20261107-22, 07.11)
# Отпечаток правил разбора размеров (`dim_resolver.rules_fingerprint`), при котором действует HASH_VERSION.
# Правила изменились → селфтест `dim_resolver` красный, пока не поднят HASH_VERSION и не записан новый
# отпечаток (13.10: правила осей 11.10 без подъёма версии дали +3 761 ложных stale, сняты по снимку 05.10).
RULES_FINGERPRINT = '0adda926c10c'
SHRINK_RATIO = 0.7
DESC_MAX = 1500

from dim_resolver import resolve as resolve_dims  # noqa: E402 — единицы по свидетельствам (T1)
from reflink import direct  # noqa: E402 — прямая ссылка строится тем же способом, что в catalog_media
from page_alive import url_key  # noqa: E402 — хеш текущей карточки: негатив проверки действует только по ней (Н1)
import category_map  # noqa: E402 — is_kids, а после П3.5 — MIXED/role_by_name
from unfit import unfit  # noqa: E402 — карантин обеденного стола по размерам (T-20261020-23)
import karantin  # noqa: E402 — Z231: частичный файл / повреждённый магазин / запрет автоснятия (рубильники в rules/karantin-pravila.json, все выключены по умолчанию)


def sql(q, inp=None):
    r = subprocess.run(PSQL, input=inp if inp is not None else q, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[:800], flush=True)
        sys.exit(1)
    return r.stdout


def sql_rows(q):
    """SELECT с разделителем \\x1f (без заголовков)."""
    r = subprocess.run(PSQL + ['-t', '-A', '-F', '\x1f'], input=q, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[:800], flush=True)
        sys.exit(1)
    return [line.split('\x1f') for line in r.stdout.split('\n') if line]


def esc(v):
    if v is None:
        return r'\N'
    return str(v).replace('\\', '\\\\').replace('\t', '\\t').replace('\n', '\\n').replace('\r', ' ')


# --- отпечатки ----------------------------------------------------------------------------------
_WS = re.compile(r'\s+')


def _h(*parts):
    s = '\x1f'.join('' if p is None else str(p) for p in parts)
    return hashlib.sha1(s.encode('utf-8')).hexdigest()[:20]


def _norm(t):
    return _WS.sub(' ', (t or '').strip().lower())


def commercial_hash(price, oldp, in_stock, url):
    return _h(price, oldp, in_stock, url)


def text_hash(name, desc):
    return _h(_norm(name), _norm(desc))


def geometry_hash(w, d, h, ln, dia):
    # округляем до сантиметра: фид иногда шлёт 60.0 и 60, это не изменение товара
    return _h(*[None if v is None else round(float(v)) for v in (w, d, h, ln, dia)])


def image_hash(url):
    return _h(_norm(url))


_PARAM_ALIAS = {'коллекция': 'коллекция/серия', 'серия': 'коллекция/серия'}


def canon_params(params: dict) -> dict:
    """Канонизация параметров для отпечатка: ключи и значения без лишних пробелов, регистра и «ё»,
    ×/x/* → «х», пустые значения выброшены, алиасы Коллекция/Серия слиты, порядок по ключу."""
    out = {}
    for k, v in (params or {}).items():
        kk = _WS.sub(' ', (k or '').strip().lower()).replace('ё', 'е')
        kk = _PARAM_ALIAS.get(kk, kk)
        vv = _WS.sub(' ', (v or '').strip().lower()).replace('ё', 'е')
        vv = re.sub(r'\s*[×x*]\s*', 'х', vv)
        if not kk or not vv:
            continue
        out[kk] = vv
    return dict(sorted(out.items()))


def attrs_hash(params: dict) -> str:
    return _h(json.dumps(canon_params(params), ensure_ascii=False, separators=(',', ':')))


# --- отчёт по фидам (Z186) -----------------------------------------------------------------------
# Раньше дубль (mid, id) молча терял вторую строку, а неизвестная категория давала одну цифру на магазин. Теперь — список с ответственным:
# кто должен решить (источник отдаёт две разные строки с одним id — магазин/фид; категории нет в карте — разметка `category-roles.json`).
CONFLICT_FIELDS = ('name', 'brand', 'url', 'pic', 'pic_hd', 'price', 'oldprice', 'cid', 'article', 'params')
OWNER_DUP = 'источник (магазин/фид): две разные строки с одним id'
OWNER_CAT = 'карта категорий category-roles.json: роль не размечена (директор каталога)'


def _val(o: dict, f: str):
    return canon_params(o.get(f)) if f == 'params' else o.get(f)


def dedupe_conflicts(offers: list[dict]) -> list[dict]:
    """Повторы (mid, eid) с РАЗНЫМИ значениями полей `CONFLICT_FIELDS`. Одинаковые повторы — не конфликт (их считает `dedupe`).
    Чистая функция: не меняет `offers`. Побеждает по-прежнему первая строка — но теперь это видно в отчёте, с полями и ответственным."""
    first, out = {}, {}
    for o in offers:
        k = (o['mid'], o['eid'])
        if k not in first:
            first[k] = o
            continue
        diff = [f for f in CONFLICT_FIELDS if _val(first[k], f) != _val(o, f)]
        if not diff:
            continue
        e = out.setdefault(k, {'mid': o['mid'], 'eid': o['eid'], 'shop': o['shop'], 'fields': [], 'rows': 1,
                               'first': {f: first[k].get(f) for f in CONFLICT_FIELDS if f != 'params'}, 'owner': OWNER_DUP})
        e['rows'] += 1
        e['fields'] = sorted(set(e['fields']) | set(diff))
    return list(out.values())


def unknown_categories(offers: list[dict], mixed: set) -> list[dict]:
    """Категории, которых нет в карте ролей (ни размеченных, ни осознанный null), по (mid, cid) — с числом офферов и ответственным."""
    acc: dict = {}
    for o in offers:
        if o['accepted'] or o['known'] or f'{o["mid"]}:{o["cid"]}' in mixed:
            continue
        e = acc.setdefault((o['mid'], o['cid']), {'mid': o['mid'], 'cid': o['cid'], 'shop': o['shop'], 'cat_path': o['cat_path'],
                                                  'offers': 0, 'owner': OWNER_CAT})
        e['offers'] += 1
    return sorted(acc.values(), key=lambda e: -e['offers'])


def write_report(conflicts: list[dict], unknown: list[dict], feed_of_mid: dict, blocked: list[dict], path: str | None = None) -> str:
    """Отчёт прогона в JSON (атомарно: во временный файл и переименование). Перед переименованием читается обратно."""
    path = path or REPORT_PATH
    for e in conflicts + unknown:
        e['feed'] = (feed_of_mid.get(e['mid']) or '')[:12]
    doc = {'dublikaty_s_raznymi_znacheniyami': conflicts, 'neizvestnye_kategorii': unknown, 'istochniki_zablokirovany': blocked}
    tmp = path + '.tmp'
    json.dump(doc, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.load(open(tmp, encoding='utf-8'))
    os.replace(tmp, path)
    return path


# --- карты ---------------------------------------------------------------------------------------
def load_roles(path: str = ROLES_PATH) -> tuple[dict, set]:
    """(mid, cid) → роль; множество размеченных категорий (включая осознанный null)."""
    catrole, known = {}, set()
    for c in json.load(open(path, encoding='utf-8')).values():
        key = (int(c['mid']), str(c['id']))
        known.add(key)
        if c.get('role'):
            catrole[key] = c['role']
    return catrole, known


def load_fresh(path: str = FRESH_PATH) -> dict | None:
    """Реестр свежести фидов (`feed_guard.py`). НЕТ файла / битый JSON / не словарь → None: ни один источник не грузится (Z186; раньше {} = «карантина нет,
    грузим всё» — Astra 28.12, `load3.py:149–153`). Решение по каждому источнику — `feed_block_reason`."""
    try:
        d = json.load(open(path, encoding='utf-8'))
    except Exception:  # noqa: BLE001 — нет файла/битый JSON: источники блокируются, а не пускаются
        return None
    return d if isinstance(d, dict) else None


def feed_block_reason(fresh: dict | None, fh: str, zip_ok: bool = True) -> str | None:
    """Почему источник нельзя грузить (None — можно). Пускает только ЯВНОЕ `state == 'fresh'` в записи фида: нет реестра, нет записи, битая запись,
    broken/stale/empty — блок. Одно правило для `load3`, `room_catalog`, `hall_extra_roles`."""
    if not zip_ok:
        return 'не zip'
    if fresh is None:
        return 'нет реестра свежести (feed-freshness.json отсутствует или сломан)'
    e = fresh.get(fh)
    if not isinstance(e, dict):
        return 'нет записи о фиде в реестре свежести'
    st = e.get('state')
    return None if st == 'fresh' else f'состояние «{st}»'


# --- разбор оффера (чистая функция, без БД) ---------------------------------------------------------
_MID_URL = re.compile(r'mid(?:=|%3D)(\d+)')


def _text(el, tag):
    return (el.findtext(tag) or '').strip()


def norm_hd(url: str | None) -> str | None:
    """original_picture → абсолютный https. `//host/...` → `https://host/...`; порт `:443` НЕ трогаем
    (divanboss шлёт `https://divanboss.ru:443/...`, и та же строка лежит в api_offers — иначе
    sync_photos сочтёт адрес новым и скачает 11 тыс. файлов заново)."""
    u = (url or '').strip()
    if not u:
        return None
    if u.startswith('//'):
        u = 'https:' + u
    if not u.startswith(('http://', 'https://')):
        return None
    return u


def parse_offer(el, cats: dict) -> dict | None:
    """Оффер фида → плоский словарь полей. Без ролей/размеров/БД. None — нет ключа магазина."""
    url = _text(el, 'url')
    attr_mid = el.get('merchant_id')
    m = _MID_URL.search(url)
    url_mid = int(m.group(1)) if m else None
    mid = int(attr_mid) if attr_mid and attr_mid.isdigit() else url_mid
    if mid is None:
        return None
    pic = _text(el, 'picture') or None
    if pic and '/None/' in pic:
        pic = None   # битый URL из фида — не скачается никогда (А2)
    desc = re.sub(r'<[^>]+>', ' ', el.findtext('description') or '')
    desc = re.sub(r'\s+', ' ', desc).strip()
    # сантехника: размер бывает только в конце описания — разбору нужен весь текст (в базу идёт по-прежнему обрезанный)
    desc_full = desc if mid in category_map.BATH_SHOPS else None
    desc = desc[:DESC_MAX] or None
    price, oldp = _text(el, 'price'), _text(el, 'oldprice')
    cid = _text(el, 'categoryId')
    d_url = direct(url)
    return {
        'mid': mid, 'mid_url': url_mid, 'mid_mismatch': bool(url_mid and url_mid != mid),
        'eid': el.get('id') or '', 'article': (el.get('article') or '').strip() or None,
        'name': _text(el, 'name') or _text(el, 'model'),
        'brand': _text(el, 'vendor') or None, 'url': url, 'direct_url': d_url,
        'shop': urllib.parse.urlparse(d_url).netloc.replace('www.', '') or str(mid),
        'pic': pic, 'pic_hd': norm_hd(_text(el, 'original_picture')),
        'price': int(float(price)) if price else None, 'oldprice': int(float(oldp)) if oldp else None,
        'cid': cid, 'cat_path': cats.get(cid, ''), 'desc': desc, 'desc_full': desc_full,
        'params': {p.get('name'): (p.text or '') for p in el.findall('param')},
    }


_RUG_KIDS = None


def _rug_kids(img: str | None) -> bool:
    """Детский ли ковёр по уже принятому решению `rug_kids.py` (кэш читается один раз за прогон; нет кэша — нет отсева)."""
    global _RUG_KIDS
    if _RUG_KIDS is None:
        try:
            import rug_kids
            _RUG_KIDS = rug_kids.load_cache()
        except Exception:  # noqa: BLE001 — без кэша загрузка каталога идёт как раньше
            _RUG_KIDS = {}
    return bool(img) and bool(_RUG_KIDS.get(image_hash(img), {}).get('kids'))


# ГЛУБИНА С ЧЕРТЕЖА (conv-15): `DRAWING_OVERLAY=0` — оверлея нет вовсе (явное выключение). Откат — ВПЕРЁД: выключить и
# поднять HASH_VERSION (следующий свободный номер; 10 занят правилами T-22 07.11), чтобы снятие d стало baseline, а не
# массовым stale; возврат на прежний номер baseline не даст
DRAWING_OVERLAY = os.environ.get('DRAWING_OVERLAY', '1') != '0'


def _drawing_overlay(o: dict, role, dims, ev, dsrc):
    """Сбой кэша не глотается: `main` проверил кэш до записи в БД (`drawing_dims.loader_preflight`), ошибка здесь — СТОП."""
    if not DRAWING_OVERLAY:
        return dims, ev, dsrc
    import drawing_dims
    return drawing_dims.overlay(o['mid'], o['name'], o.get('params'), role, dims, ev, dsrc, eid=o.get('eid'))


def assign(o: dict, catrole: dict, known: set) -> dict:
    """Роль и размеры. accepted=False — категория не нужна гостиной (или детское)."""
    key = (o['mid'], str(o['cid']))
    mixed = getattr(category_map, 'MIXED', set())
    role = None
    if o['mid'] in category_map.BATH_SHOPS:
        role, o['bath_note'] = category_map.bath_role(o['name'], o['direct_url'])   # тип по разделу сайта (T-20261208-20)
    elif o['mid'] in category_map.HOFF_SHOPS:
        role, o['hoff_note'] = category_map.hoff_role(o.get('cat_path') or '', o['name'])   # тип по разделу фида (T-20261214)
    elif key in catrole:
        role = catrole[key]
    elif f'{o["mid"]}:{o["cid"]}' in mixed and hasattr(category_map, 'role_by_name'):
        role = category_map.role_by_name(o['name'])          # П3.5: смешанная ветка — роль по названию
    accepted = bool(role)                                    # категория нужна гостиной (или MIXED дал роль)
    if role and category_map.is_kids(o['name'], role):
        role = None       # детское внутри разрешённых категорий: строка грузится, но БЕЗ роли (как и прежде —
                          # иначе 46 товаров divan.ru/tvoydom ушли бы в missing→archived при первом же прогоне)
    elif role == 'ковёр' and _rug_kids(o.get('pic_hd') or o.get('pic')):
        role = None       # детский ковёр ПО КАРТИНКЕ (demo-05, 17.10): решение нейросети-зрителя из кэша `rug_kids.py`, без сети
        o['kids_visual'] = True
    # СВЕТ ПО ТИПУ ТОВАРА (catalog-holes-bank Н2а): встраиваемый/трековый/подсветка/принадлежность — строка грузится БЕЗ
    # роли (как детское: не в архив), «Светильник настенный» в ветке люстр — бра. До разбора размеров: потолок высоты по роли
    role, o['role_note'] = category_map.light_role(role, o['name'], o.get('params'))
    # СИДЕНЬЕ ПО НАЗВАНИЮ (T-20261105-53): пуф/банкетка/оттоманка из ветки диванов/кресел → пуф; кровать и секция модульного
    # дивана — без роли (строка грузится, в архив не уходит). До разбора размеров: потолки габаритов берутся по роли
    role, o['seat_note'] = category_map.seat_role(role, o['name'])
    # КОВЁР ПО НАЗВАНИЮ (T-20261107-22/5): подложка/крепёж из ветки ковров — без роли (строка грузится, в архив не уходит)
    role, o['rug_note'] = category_map.rug_role(role, o['name'])
    # САД ПО НАЗВАНИЮ (T-20261214-mebel-sotnya): стул из ветки кресел и т. п. — без роли
    role, o['garden_note'] = category_map.garden_role(role, o['name'])
    o['role'] = role
    o['known'] = key in known or o['mid'] in category_map.HOFF_SHOPS      # разделы hoff — по таблице, не «новые категории»
    o['accepted'] = accepted
    if role:
        # hoff даёт размеры тумбы под раковину параметрами, а не текстом, как сантехнические магазины (`bath_dims`)
        drole = 'тумба' if o['mid'] in category_map.HOFF_SHOPS and role == 'тумба под раковину' else role
        # паспорт модели — только если включённое правило парсера может сработать (иначе None, база не читается; Z326)
        import dim_passport as _DP
        pasp = _DP.passport_of(o, drole)       # карточка без eid → {} (fail-closed), не KeyError (Z358)
        dims, ev, dsrc = resolve_dims(o['mid'], o['name'], o['params'], drole, desc=o.get('desc_full'), passport=pasp)
        # ГЛУБИНА С ЧЕРТЕЖА (conv-15): диваны mnogomebeli/divanboss без глубины в карточке — принятая `drawing_dims` d из
        # кэша, без сети; только при сверенном sha чертежа, карточка главнее. Нет кэша — как раньше
        dims, ev, dsrc = _drawing_overlay(o, role, dims, ev, dsrc)
        o['dims'], o['dims_evidence'], o['dims_source'] = dims, ev, dsrc
        if role == 'стол обеденный' and unfit(role, o['name'], None, dims.get('h'), dims.get('dia'), d=dims.get('d')):
            # КАРАНТИН ПО РАЗМЕРАМ (T-20261020-23): журнальный/барный/консоль без типа в названии («Стол divan.ru Олэн»
            # h=103, «Стол Shengfang» 100×35) — строка с размерами грузится, но БЕЗ роли, как детское. Пороги — только
            # `unfit.py`; размеров нет — роль остаётся (сбой пробы ≠ вердикт)
            o['role'] = None
    else:
        o['dims'], o['dims_evidence'], o['dims_source'] = {'w': None, 'd': None, 'h': None, 'len': None, 'dia': None}, None, None
    o['feed_status'] = 'active' if o['price'] else 'out_of_stock'
    return o


def mark_soft_kids(offers: list[dict]) -> dict:
    """МЯГКОЕ ДЕТСКИХ ЛИНИЙ — без роли (demo-24, правило `category_map.soft_kids`). Нужен весь фид: детской линию делает
    СОСЕДНИЙ товар серии (пуф «Для детской» у подушки Вигге), поэтому шаг идёт после разбора, а не в `assign`. Строка грузится
    без роли, как детское (`accepted` не трогаем — не в архив); heal меняет её в комплектах («роль снята каталогом»).
    → {причина-вид: число} для строки прогона."""
    ks = category_map.kids_series(offers)
    cnt: dict[str, int] = {}
    for o in offers:
        why = o.get('role') and category_map.soft_kids(o['role'], o['name'], o.get('params'), o['mid'], ks)
        if why:
            k = f"{o['role']}: {why.split(' (')[0]}"
            cnt[k] = cnt.get(k, 0) + 1
            o['role'], o['soft_kids'] = None, why     # не role_note: тот счётчик — «свет по типу» (Н2а)
    return cnt


def parse_feed(zip_path: str, catrole: dict, known: set):
    """→ (список офферов с полями и ролями, счётчики по mid)."""
    zf = zipfile.ZipFile(zip_path)
    name = zf.namelist()[0]
    cats, offers = {}, []
    raw = {}
    with zf.open(name) as f:
        for _, el in ET.iterparse(f):
            if el.tag == 'category':
                cats[el.get('id')] = el.text or ''
            if el.tag != 'offer':
                continue
            o = parse_offer(el, cats)
            el.clear()
            if o is None:
                continue
            raw[o['mid']] = raw.get(o['mid'], 0) + 1
            offers.append(assign(o, catrole, known))
    return offers, raw


def dedupe(offers: list[dict]) -> tuple[list[dict], dict]:
    """Одна строка на (mid, eid): первая побеждает; счётчик дублей по mid (в staging два одинаковых PK
    роняют `ON CONFLICT DO UPDATE ... cannot affect row a second time`)."""
    seen, out, dups = set(), [], {}
    for o in offers:
        k = (o['mid'], o['eid'])
        if k in seen:
            dups[o['mid']] = dups.get(o['mid'], 0) + 1
            continue
        seen.add(k)
        out.append(o)
    return out, dups


# --- строки для COPY -------------------------------------------------------------------------------
PRODUCT_COLS = ("shop_mid,external_id,shop,category_id,category_path,name,brand,url,image_url,image_url_hd,article,"
                "price_rub,old_price_rub,in_stock,w_cm,d_cm,h_cm,len_cm,dia_cm,dims_source,params,direct_url,direct_url_hash,"
                "description,cat_role,dims_evidence")
ENRICH_COLS = ("shop_mid,external_id,commercial_hash,text_hash,geometry_hash,image_hash,image_hd_hash,attrs_hash,"
               "hash_version,feed_status")


def product_row(o: dict) -> str:
    d = o['dims']
    return '\t'.join(esc(x) for x in (
        o['mid'], o['eid'], o['shop'], o['cid'], o['cat_path'], o['name'], o['brand'], o['url'], o['pic'], o['pic_hd'],
        o['article'], o['price'], o['oldprice'], 't', d['w'], d['d'], d['h'], d['len'], d['dia'], o['dims_source'],
        json.dumps(o['params'], ensure_ascii=False), o['direct_url'], url_key(o['direct_url']), o['desc'], o['role'],
        json.dumps(o['dims_evidence'], ensure_ascii=False) if o['dims_evidence'] else None))


def enrich_row(o: dict, effective_desc: str | None) -> str:
    d = o['dims']
    return '\t'.join(esc(x) for x in (
        o['mid'], o['eid'],
        commercial_hash(o['price'], o['oldprice'], bool(o['price']), o['direct_url']),
        text_hash(o['name'], effective_desc), geometry_hash(d['w'], d['d'], d['h'], d['len'], d['dia']),
        image_hash(o['pic']), image_hash(o['pic_hd'] or o['pic']), attrs_hash(o['params']),
        HASH_VERSION, o['feed_status']))


# --- схема ---------------------------------------------------------------------------------------
DDL = """
alter table products add column if not exists direct_url text;
alter table products add column if not exists last_seen date;
alter table products add column if not exists description text;
alter table products add column if not exists dims_evidence jsonb;
alter table products add column if not exists image_url_hd text;
alter table products add column if not exists article text;
alter table products add column if not exists direct_url_hash text;
create index if not exists products_article_idx on products (shop_mid, article) where article is not null;
alter table product_enrichment add column if not exists image_hd_hash text;
alter table product_enrichment add column if not exists attrs_hash text;
alter table product_enrichment add column if not exists hash_version int;
alter table product_enrichment add column if not exists enrichment_status text;  -- current|stale|pending
-- одноразовая миграция состояний: прежний сигнал «сброшенная версия» → pending, остальное — current
update product_enrichment set enrichment_status = case when payload is null or enrichment_version is null
                                                       then 'pending' else 'current' end
 where enrichment_status is null;
create table if not exists catalog_import_runs (
  id bigserial primary key, run_date date not null default current_date, feed_hash text, mid int not null,
  raw_count int not null, accepted_count int not null, dedup_dropped int not null default 0,
  previous_success_count int, verdict text not null, forced boolean not null default false,
  created_at timestamptz not null default now());
"""


# --- прогон --------------------------------------------------------------------------------------
def _sostav_vchera(mid: int) -> 'karantin.Sostav':
    """Вчерашний (последний принятый) состав магазина из БД — только чтение (SELECT). Наличие load3 не пишет — в состав не входит."""
    rows = sql_rows(
        "select external_id, coalesce(category_path,''), coalesce(article,''), coalesce(price_rub::text,''), coalesce(image_url,''), coalesce(category_id::text,'') "
        f"from products where shop_mid = {int(mid)} and status = 'active'")
    s = karantin.Sostav()
    ids = set()
    for r in rows:
        if len(r) != 6:
            continue
        i = r[0]
        ids.add(i)
        s.razdel[i] = karantin.razdel_of(r[1])
        s.artikul[i] = r[2] or None
        s.cena_znach[i] = karantin.chislo(r[3])
        s.cena[i] = s.cena_znach[i] is not None
        s.foto[i] = bool(r[4])
        s.kat[i] = r[5]
    s.ids = frozenset(ids)
    return s


def _sostav_segodnya(offers: list) -> 'karantin.Sostav':
    s = karantin.Sostav()
    ids = set()
    for o in offers:
        i = o['eid']
        ids.add(i)
        s.razdel[i] = karantin.razdel_of(o.get('cat_path'))
        s.artikul[i] = o.get('article') or None
        s.cena_znach[i] = karantin.chislo(o.get('price'))
        s.cena[i] = s.cena_znach[i] is not None
        s.foto[i] = bool(o.get('pic'))
        s.kat[i] = str(o.get('cid') or '')
    s.ids = frozenset(ids)
    return s


def _rezhim_magazina(mid: int, offers_mid: list, raw_n: int, acc: int, prev: int, PR: dict):
    """Z231: режим магазина (полный / частичный / повреждённый) по составу вчера и сегодня. Только чтение базы. → (режим, проверки, план частичного)."""
    vchera, segodnya = _sostav_vchera(mid), _sostav_segodnya(offers_mid)
    pary = [(int(r[0]), int(r[1])) for r in sql_rows(
        f"select raw_count, accepted_count from catalog_import_runs where mid = {int(mid)} and verdict = 'ok' order by created_at desc limit 30")
        if len(r) == 2 and r[0] not in ('', None) and r[1] not in ('', None)]
    otsev = karantin.mediana_otseva(pary)
    rezhim, rez = karantin.opredelit_rezhim(acc, raw_n, prev, otsev, vchera, segodnya, PR)
    return rezhim, rez, karantin.plan_chastichnogo(vchera, segodnya)


def main() -> int:
    if DRAWING_OVERLAY:                         # ДО любой записи в БД: битый/пустой кэш не должен дать baseline HASH 9 без d
        import drawing_dims
        why = drawing_dims.loader_preflight()
        if why:
            print(f'СТОП: глубина с чертежа — {why}. В БД ничего не записано. Выключить явно: DRAWING_OVERLAY=0 '
                  '(откат — вперёд, новым HASH_VERSION)', flush=True)
            return 2
    sql(DDL)
    catrole, known = load_roles()
    if not catrole:
        print('СТОП: карта категорий пуста — прогон отменён', flush=True)
        return 1
    print(f'карта категорий: {len(catrole)} нужных категорий', flush=True)
    fresh = load_fresh()
    mixed = getattr(category_map, 'MIXED', set())

    offers, raw_by_mid, feed_of_mid, blocked = [], {}, {}, []
    for z in sorted(glob.glob(os.path.join(FEEDS, '*.zip'))):
        fh = os.path.basename(z).split('.')[0]
        why = feed_block_reason(fresh, fh, zipfile.is_zipfile(z))
        if why:
            blocked.append({'feed': fh[:12], 'reason': why})
            # карантин источника: старый архив каждый день ставил бы свежий last_seen товарам
            # исчезнувшего магазина (Codex 16.08); сломанный или пропавший реестр свежести — тоже блок (Z186)
            print(f'ФИД {fh[:12]} ПРОПУЩЕН: {why} — товары магазина остаются как есть (карантин источника)', flush=True)
            continue
        offs, raw = parse_feed(z, catrole, known)
        offers.extend(offs)
        for mid, n in raw.items():
            raw_by_mid[mid] = raw_by_mid.get(mid, 0) + n
            feed_of_mid.setdefault(mid, fh)

    soft_kids = mark_soft_kids(offers)
    if soft_kids:
        # не WARN: правило осознанное и срабатывает каждую ночь — дайджест показывает первый WARN шага и спрятал бы настоящие
        print(f'мягкое детских линий без роли: {sum(soft_kids.values())} — '
              + '; '.join(f'{k} {v}' for k, v in sorted(soft_kids.items(), key=lambda kv: -kv[1])[:8]), flush=True)
    accepted = [o for o in offers if o['accepted']]
    light = {}
    for o in accepted:
        if o.get('role_note'):
            k = 'бра' if o['role'] == 'бра' else 'без роли'
            light[k] = light.get(k, 0) + 1
    if light:
        print('свет по типу товара (Н2а): ' + ', '.join(f'{k} — {v}' for k, v in sorted(light.items())), flush=True)
    seat = {}
    for o in accepted:
        if o.get('seat_note'):
            k = o['role'] or 'без роли'
            seat[k] = seat.get(k, 0) + 1
    if seat:       # не WARN — правило осознанное, срабатывает каждую ночь (как свет и детские линии)
        print('сиденье по названию (T-53): ' + ', '.join(f'{k} — {v}' for k, v in sorted(seat.items())), flush=True)
    rug_acc = sum(1 for o in accepted if o.get('rug_note'))
    if rug_acc:
        print(f'ковёр по названию (T-22/5): без роли — {rug_acc}', flush=True)
    mismatch = sum(1 for o in offers if o['mid_mismatch'])
    if mismatch:
        print(f'WARN:mid_mismatch: у {mismatch} офферов merchant_id не совпадает с mid в ссылке (взят атрибут)', flush=True)
    no_hd = sum(1 for o in accepted if not o['pic_hd'])
    if accepted and no_hd / len(accepted) > 0.01:
        print(f'WARN:no_original_picture: у {no_hd} из {len(accepted)} офферов нет original_picture — формат фида изменился?', flush=True)
    dropped_unknown, dropped_known = {}, {}
    for o in offers:
        if o['accepted']:
            continue
        if not o['known'] and f'{o["mid"]}:{o["cid"]}' not in mixed:
            dropped_unknown[o['mid']] = dropped_unknown.get(o['mid'], 0) + 1
        else:
            k = (o['mid'], o['cat_path'] or o['cid'])
            dropped_known[k] = dropped_known.get(k, 0) + 1
    conflicts = dedupe_conflicts(accepted)
    unknown = unknown_categories(offers, mixed)
    accepted, dups = dedupe(accepted)
    per_shop = {}
    for o in accepted:
        per_shop[o['shop']] = per_shop.get(o['shop'], 0) + 1
    print('офферов в свежих фидах:', len(accepted), per_shop, flush=True)
    if DRAWING_OVERLAY:                         # доля подмешанных — до записи товаров (кэш не тот → СТОП, а не baseline без d)
        lines, why = drawing_dims.loader_gate()
        for ln in lines:
            print(ln, flush=True)
        if why:
            print(f'СТОП: глубина с чертежа — {why}. Товары в БД не записаны. Выключить явно: DRAWING_OVERLAY=0', flush=True)
            return 2
    print('строк с description:', sum(1 for o in accepted if o['desc']), flush=True)
    for mid, n in dups.items():
        print(f'WARN:dedupe: mid={mid} повторов (mid, id) в фиде: {n} — взята первая строка', flush=True)
    try:
        rp = write_report(conflicts, unknown, feed_of_mid, blocked)
    except Exception as e:  # noqa: BLE001 — отчёт не должен ронять загрузку: сбой виден строкой
        rp = f'не записан ({type(e).__name__}: {str(e)[:80]})'
    if conflicts:
        by_shop: dict = {}
        for c in conflicts:
            by_shop[c['shop']] = by_shop.get(c['shop'], 0) + 1
        print(f'WARN:dedupe_conflict: {len(conflicts)} id с повторами и РАЗНЫМИ значениями ({by_shop}); побеждает первая строка; '
              f'список и ответственный — {rp}', flush=True)
    if unknown:
        print(f'WARN:unknown_category: {len(unknown)} неизвестных категорий, {sum(u["offers"] for u in unknown)} офферов; '
              f'ответственный — разметка category-roles.json; список — {rp}', flush=True)
    if dropped_unknown:
        for m, n in sorted(dropped_unknown.items(), key=lambda kv: -kv[1]):
            print(f'БЕЗ РОЛИ: mid={m} выброшено {n} офферов (категории нет в карте)', flush=True)
    if dropped_known:
        top = sorted(dropped_known.items(), key=lambda kv: -kv[1])[:5]
        print('выброшено по известным null-категориям (топ-5): ' + '; '.join(f'mid={m} «{p[:60]}» {n}' for (m, p), n in top), flush=True)

    # --- предохранитель «похудевший фид» — ПО МАГАЗИНУ, против последнего успешного прогона --------
    acc_by_mid = {}
    for o in accepted:
        acc_by_mid[o['mid']] = acc_by_mid.get(o['mid'], 0) + 1
    mids = set(acc_by_mid) | set(raw_by_mid)
    if not mids:
        print('СТОП: ни одного оффера ни в одном свежем фиде', flush=True)
        return 2
    baseline = {int(r[0]): int(r[1]) for r in sql_rows(
        "select distinct on (mid) mid, accepted_count from catalog_import_runs "
        "where verdict in ('ok','forced') order by mid, created_at desc") if len(r) == 2}
    db_prev = {int(r[0]): int(r[1]) for r in sql_rows(
        "select shop_mid, count(*) from product_enrichment where status<>'archived' group by 1") if len(r) == 2}
    force_env = os.environ.get('FORCE_SHRINK', '')
    forced_all = force_env == 'all'
    forced_mids = {int(x) for x in re.findall(r'\d+', force_env)} if not forced_all else set()
    PR = karantin.load_rules()                       # Z231: рубильники (все выключены по умолчанию — тогда ниже всё как раньше)
    PART, SNYAT = karantin.chastichnyj_vklyuchen(PR), karantin.ne_snimat_vklyucheno(PR)
    shrunk, ledger, chastich = set(), [], set()
    karantin_itog, chastich_itog = [], []
    for mid in sorted(mids):
        acc = acc_by_mid.get(mid, 0)
        prev = baseline.get(mid, db_prev.get(mid, 0))
        forced = forced_all or mid in forced_mids
        rezhim = karantin.POLNYJ
        if PART and prev and not forced:
            # Z231 (владелец TG 870/872): читаемое берём всегда; повреждённый файл — магазин пропускаем; «частичный» = целый файл, но принято < 70 % основы
            rezhim, rez, plan = _rezhim_magazina(mid, [o for o in accepted if o['mid'] == mid], raw_by_mid.get(mid, 0), acc, prev, PR)
            for x in rez:
                print(f'KARANTIN mid={mid} {x.kod} {x.status}: {x.tekst}', flush=True)
        if rezhim == karantin.POVREZHDENNYJ:
            shrunk.add(mid)
            verdict = 'povrezhden'
            prichiny = karantin.provaly(rez)
            karantin_itog.append({'mid': mid, 'acc': acc, 'prev': prev, 'dolya': round(acc / prev, 4), 'rezhim': rezhim, 'prichiny': prichiny})
            print(f'WARN:povrezhden: mid={mid} файл повреждён (принято {acc} из {raw_by_mid.get(mid, 0)} в файле, основа {prev}) — магазин пропущен, '
                  f'остаётся вчерашний состав; причины: {" | ".join(prichiny)[:600]}', flush=True)
        elif rezhim == karantin.CHASTICHNYJ:
            chastich.add(mid)
            verdict = 'partial'
            chastich_itog.append(dict(plan, mid=mid, acc=acc, prev=prev, dolya=round(acc / prev, 4)))
            print(f'WARN:partial: mid={mid} частичный файл: принято {acc} из основы {prev} ({acc / prev:.0%}); обновляется {plan["obnovitsya"]} товаров каталога, '
                  f'новых {plan["novyh"]}, НЕ вошли в файл {plan["net_v_fayle"]} — не снимаются, цена/наличие/статус прежние (данные могут устареть)', flush=True)
            hist = [r_[0] for r_ in sql_rows(f"select verdict from catalog_import_runs where mid = {int(mid)} order by created_at desc limit 30") if r_]
            dn = karantin.podryad_chastichnyh(hist) + 1
            if dn >= PR['chastichnyj_fajl']['predupredit_posle_dnej_podryad']:
                print(f'WARN:chastichnyj_dolgo: mid={mid} частичный файл {dn} дней подряд — только предупреждение; основа не снижается, проверьте магазин', flush=True)
        elif prev and acc < SHRINK_RATIO * prev and not forced:
            shrunk.add(mid)
            verdict = 'shrunk'
            karantin_itog.append({'mid': mid, 'acc': acc, 'prev': prev, 'dolya': round(acc / prev, 4), 'rezhim': 'shrunk'})
            print(f'WARN:shrink: mid={mid} офферов сегодня {acc} < {int(SHRINK_RATIO*100)}% от последнего успешного {prev} — '
                  f'магазин пропущен, статусы не трогаю (осознанно — FORCE_SHRINK={mid})', flush=True)
        else:
            verdict = 'forced' if (forced and prev and acc < SHRINK_RATIO * prev) else 'ok'
        ledger.append((feed_of_mid.get(mid), mid, raw_by_mid.get(mid, 0), acc, dups.get(mid, 0), prev, verdict, forced))
    if shrunk:
        accepted = [o for o in accepted if o['mid'] not in shrunk]
        mids -= shrunk
    if not mids or not accepted:
        print('СТОП: после предохранителя не осталось магазинов для загрузки', flush=True)
        return 2
    mlist = ','.join(map(str, sorted(mids)))
    # Z231: «не появлялись > N суток» — только предупреждение; считаем до записи, без вернувшихся сегодня.
    # Z4247: считаем и пишем ВСЕГДА, не зависит от рубильника запрета снятия (`SNYAT`): предупреждение ничего не меняет в данных, его надо видеть при любом рубильнике
    # (раньше при выключенном запрете 8 054 карточки hoff 4 дня не были видны в фиде, и никто не получал сигнала). Снятие остаётся под своим рубильником — ниже.
    otsutstvuyut = []
    nd = int(PR['ne_snimat_po_otsutstviyu']['predupredit_posle_dnej'])
    segodnya_ids = {(o['mid'], o['eid']) for o in accepted}
    cnt: dict = {}
    for r_ in sql_rows(f"select shop_mid, external_id from product_enrichment where shop_mid in ({mlist}) and status <> 'archived' "
                       f"and last_seen < current_date - {nd}"):
        if len(r_) == 2 and (int(r_[0]), r_[1]) not in segodnya_ids:
            cnt[int(r_[0])] = cnt.get(int(r_[0]), 0) + 1
    for m_, n_ in sorted(cnt.items()):
        otsutstvuyut.append({'mid': m_, 'n': n_, 'dnej': nd, 'snyatie_zapreshcheno': bool(SNYAT)})
        print(f'WARN:otsutstvie_7d: mid={m_} {n_} товаров не появлялись в фиде больше {nd} суток — ' + (
              'только предупреждение: не снимаем и не архивируем, нужна повторная проверка магазина' if SNYAT else
              'только предупреждение (запрет автоснятия выключен — снятие идёт как раньше, предупреждение данные не трогает); нужна повторная проверка магазина'), flush=True)
    if otsutstvuyut:
        # строка для утренней сводки (`DIGEST:!` — refresh_digest кладёт её сразу за шапкой, вне лимита 6 строк); шаг load3 и так получает состояние «warn» от WARN: выше
        _all = sum(q['n'] for q in otsutstvuyut)
        print(f'DIGEST:!не появлялись в фиде больше {nd} суток: {_all} товаров в {len(otsutstvuyut)} магазинах ('
              + ', '.join(f"mid {q['mid']}: {q['n']}" for q in sorted(otsutstvuyut, key=lambda q: -q['n'])[:4])
              + ('…' if len(otsutstvuyut) > 4 else '') + ') — нужна повторная проверка магазина', flush=True)
    # Z231: итог для гейта цепочки (наблюдение; пишется всегда, поведение меняет только включённый рубильник). Сбой записи — строка, не падение.
    try:
        _itog = karantin.sobrat_itog(time.strftime('%Y-%m-%d'), karantin_itog,
                                     [{'mid': u['mid'], 'cid': u['cid'], 'offers': u['offers'], 'cat_path': u.get('cat_path')} for u in unknown],
                                     sum(db_prev.values()), sum(db_prev.get(q['mid'], 0) for q in karantin_itog),
                                     chastichnye=chastich_itog, otsutstvuyut=otsutstvuyut)
        if not karantin.zapisat_itog(_itog):
            print('итог load3 (load3-itog.json) не записан', flush=True)
    except Exception as e:  # noqa: BLE001
        print(f'итог load3 не записан ({type(e).__name__}: {str(e)[:80]})', flush=True)
    clist = ','.join(map(str, sorted(chastich))) or '-1'      # магазины с частичным файлом: отсутствующих в файле не трогаем

    # --- эффективное описание: пустое в фиде не затирает известное, и отпечаток считаем от него ----
    old_desc = {(int(r[0]), r[1]): r[2] for r in sql_rows(
        f"select shop_mid, external_id, description from products where shop_mid in ({mlist}) "
        "and coalesce(description,'') <> ''") if len(r) == 3}
    rows = [product_row(o) for o in accepted]
    erows = [enrich_row(o, o['desc'] or old_desc.get((o['mid'], o['eid']))) for o in accepted]
    ledger_vals = ','.join(
        "(" + ','.join(['NULL' if fh is None else f"'{fh}'", str(mid), str(rawn), str(acc), str(dd), 'NULL' if prev is None else str(prev), f"'{v}'",
                        'true' if f else 'false']) + ")" for fh, mid, rawn, acc, dd, prev, v, f in ledger)

    # --- снятие «пропавших из фида»: как раньше, кроме (Z231, оба — по рубильникам, выключены по умолчанию) ---
    #   • магазин с ЧАСТИЧНЫМ файлом (`clist`): отсутствующих в файле не трогаем вовсе (статус, цена, наличие прежние; `last_seen` — дата последнего появления);
    #   • запрет автоснятия по отсутствию (`SNYAT`): не помечаем и не архивируем никого и нигде, только предупреждение `otsutstvie_7d`.
    if SNYAT:
        missing_sql = '-- Z231: автоснятие по отсутствию в фиде запрещено (ne_snimat_po_otsutstviyu) — пропавшие не помечаются и не архивируются'
    else:
        missing_sql = f"""-- пропал из свежего фида своего магазина: помечаем; три пропуска подряд → архив. Считаем ДНИ, а не
-- прогоны: второй прогон за день (--force, @reboot) раньше добавлял второй пропуск (03.09: 97 товаров
-- ушли в архив на день раньше срока). Магазины с частичным файлом (Z231) сюда не входят.
update product_enrichment e set missing_runs=e.missing_runs+1,
       missing_since=coalesce(e.missing_since,current_date),
       status=case when e.missing_runs+1>=3 then 'archived' else 'missing' end,
       updated_at=now()
 where e.shop_mid in ({mlist}) and e.shop_mid not in ({clist})
   and e.status <> 'archived'
   and (e.status <> 'missing' or e.updated_at::date < current_date)
   and not exists (select 1 from enrich_new n where n.shop_mid=e.shop_mid and n.external_id=e.external_id);"""

    # --- одна транзакция: товары + отпечатки/статусы + журнал ------------------------------------
    script = f"""
begin;
create temp table products_new (like products including defaults) on commit drop;
copy products_new({PRODUCT_COLS}) from stdin;
{chr(10).join(rows)}
\\.
create temp table enrich_new (shop_mid int, external_id text, commercial_hash text, text_hash text,
  geometry_hash text, image_hash text, image_hd_hash text, attrs_hash text, hash_version int, feed_status text) on commit drop;
copy enrich_new({ENRICH_COLS}) from stdin;
{chr(10).join(erows)}
\\.
create temp table delta on commit drop as
select n.shop_mid, n.external_id,
       (e.shop_mid is null) as is_new,
       (e.shop_mid is not null and e.hash_version is distinct from n.hash_version) as is_baseline,
       (e.text_hash is distinct from n.text_hash) as ch_text,
       (e.geometry_hash is distinct from n.geometry_hash) as ch_geom,
       (e.image_hash is distinct from n.image_hash) as ch_img,
       (e.image_hd_hash is distinct from n.image_hd_hash) as ch_hd,
       (e.attrs_hash is distinct from n.attrs_hash) as ch_attrs,
       (e.commercial_hash is distinct from n.commercial_hash) as ch_comm
  from enrich_new n left join product_enrichment e using (shop_mid, external_id);
insert into products as p ({PRODUCT_COLS},last_seen)
select {PRODUCT_COLS},current_date from products_new
on conflict (shop_mid,external_id) do update set
  name=excluded.name,url=excluded.url,image_url=excluded.image_url,price_rub=excluded.price_rub,
  old_price_rub=excluded.old_price_rub,direct_url=excluded.direct_url,direct_url_hash=excluded.direct_url_hash,last_seen=current_date,
  article=coalesce(excluded.article,p.article),
  -- HD из фида: новым и тем, у кого HD нет; товар с ревизией меша без HD ведёт hd_backfill.py
  image_url_hd=case when p.image_url_hd is not null then p.image_url_hd
                    when exists (select 1 from asset_revisions r where r.sku = p.shop_mid||':'||p.external_id) then p.image_url_hd
                    else excluded.image_url_hd end,
  -- пустое описание фида не затирает известное
  description=coalesce(nullif(excluded.description,''), p.description),
  -- authority сильнее свежести: scrape/manual фид не затирает; остальное — resolver каждый прогон
  w_cm   =case when p.dims_source in ('scrape','manual') then p.w_cm    else excluded.w_cm    end,
  -- глубина из меша (mesh_dims.py, провенанс dims_evidence.d.source='mesh_ratio') живёт, пока фид не даст
  -- ИЗМЕРЕННУЮ глубину: измеренное сильнее инференса, инференс сильнее пустоты (authority по оси, П3.4)
  d_cm   =case when p.dims_source in ('scrape','manual') then p.d_cm
               -- 11.10: та же защита для глубины из приора роли×формы (`dim_prior.py`,
               -- замер: вдвое точнее меша). Инференс сильнее пустоты, фид сильнее инференса.
               when excluded.d_cm is null
                    and p.dims_evidence->'d'->>'source' in ('mesh_ratio','role_prior') then p.d_cm
               else excluded.d_cm end,
  h_cm   =case when p.dims_source in ('scrape','manual') then p.h_cm    else excluded.h_cm    end,
  len_cm =case when p.dims_source in ('scrape','manual') then p.len_cm  else excluded.len_cm  end,
  dia_cm =case when p.dims_source in ('scrape','manual') then p.dia_cm  else excluded.dia_cm  end,
  -- провенанс выведенной глубины живёт вместе с самим числом (catalog-holes-bank Н6): раньше `role_prior` оставался
  -- в d_cm, а источник стирался — 1 272 глубины выглядели измеренными, а следующая загрузка их стирала («мигание»)
  dims_source  =case when p.dims_source in ('scrape','manual') then p.dims_source
                     when excluded.d_cm is null and p.dims_evidence->'d'->>'source' = 'mesh_ratio'
                       then coalesce(excluded.dims_source,'') || ' mesh:1'
                     when excluded.d_cm is null and p.dims_evidence->'d'->>'source' = 'role_prior'
                       then coalesce(excluded.dims_source,'') || ' prior:1'
                     else excluded.dims_source end,
  dims_evidence=case when p.dims_source in ('scrape','manual') then p.dims_evidence
                     when excluded.d_cm is null and p.dims_evidence->'d'->>'source' in ('mesh_ratio','role_prior')
                       then coalesce(excluded.dims_evidence,'{{}}'::jsonb) || jsonb_build_object('d', p.dims_evidence->'d')
                     else excluded.dims_evidence end,
  params=excluded.params, cat_role=excluded.cat_role,
  category_id=excluded.category_id, category_path=excluded.category_path;
-- ЛИПКОСТЬ «комплектующее» (T-20261124-08/2, `component_guard.py`): роль из карты ночью не возвращается у строк, с которых её снял
-- guard (cat_role = null при accepted=true — строка грузится, в архив не уходит). Проверка колонки динамическая: до миграции
-- 019-product-kind.sql SQL не ссылается на несуществующую колонку — загрузка идёт как прежде. Возврат роли — только решением guard.
do $$ begin
  if exists (select 1 from information_schema.columns where table_schema = current_schema() and table_name = 'products' and column_name = 'product_kind') then
    execute 'update products set cat_role = null where product_kind = ''component'' and cat_role is not null';
  end if;
end $$;
insert into product_enrichment as e (shop_mid,external_id,commercial_hash,text_hash,geometry_hash,image_hash,
       image_hd_hash,attrs_hash,hash_version,status,enrichment_status,missing_runs,missing_since,last_seen)
select shop_mid,external_id,commercial_hash,text_hash,geometry_hash,image_hash,image_hd_hash,attrs_hash,hash_version,
       feed_status,'pending',0,null,current_date
from enrich_new
on conflict (shop_mid,external_id) do update set
  commercial_hash=excluded.commercial_hash, text_hash=excluded.text_hash, geometry_hash=excluded.geometry_hash,
  image_hash=excluded.image_hash, image_hd_hash=excluded.image_hd_hash, attrs_hash=excluded.attrs_hash,
  hash_version=excluded.hash_version,
  status=excluded.status, missing_runs=0, missing_since=null,
  -- смена контракта хешей → baseline (статус не трогаем); смена смысла (текст/размеры/картинка GPT/
  -- параметры) → stale: payload остаётся читаемым, todo() возьмёт товар в переобогащение
  enrichment_status=case
      when e.hash_version is distinct from excluded.hash_version then coalesce(e.enrichment_status,'current')
      when e.payload is null then 'pending'
      when e.text_hash is distinct from excluded.text_hash
        or e.geometry_hash is distinct from excluded.geometry_hash
        or e.image_hash is distinct from excluded.image_hash
        or e.attrs_hash is distinct from excluded.attrs_hash then 'stale'
      else coalesce(e.enrichment_status,'current') end,
  last_seen=current_date, updated_at=now();
{missing_sql}
update products p set status=e.status
  from product_enrichment e
 where p.shop_mid=e.shop_mid and p.external_id=e.external_id and p.shop_mid in ({mlist})
   and p.status is distinct from e.status;
insert into catalog_import_runs (feed_hash, mid, raw_count, accepted_count, dedup_dropped, previous_success_count, verdict, forced)
values {ledger_vals};
select 'ДЕЛЬТА новых: '||count(*) filter (where is_new)
     ||'; baseline(смена контракта хешей): '||count(*) filter (where is_baseline)
     ||'; сменили текст: '||count(*) filter (where ch_text and not is_new and not is_baseline)
     ||'; размеры: '||count(*) filter (where ch_geom and not is_new and not is_baseline)
     ||'; картинку: '||count(*) filter (where ch_img and not is_new and not is_baseline)
     ||'; HD: '||count(*) filter (where ch_hd and not is_new and not is_baseline)
     ||'; параметры: '||count(*) filter (where ch_attrs and not is_new and not is_baseline)
     ||'; только цена/наличие: '||count(*) filter (where ch_comm and not is_new and not is_baseline
           and not ch_text and not ch_geom and not ch_img and not ch_attrs)
  from delta;
commit;
"""
    out = subprocess.run(PSQL + ['-t', '-A'], input=script, capture_output=True, text=True)
    if out.returncode != 0:
        print(out.stderr[:1200], flush=True)
        print('СТОП: транзакция загрузки откатилась — товары и статусы не изменены', flush=True)
        return 1
    for line in out.stdout.split('\n'):
        if line.startswith('ДЕЛЬТА'):
            print(line, flush=True)
    print(sql("select shop, count(*) filter (where in_stock) live, count(*) filter (where not in_stock) dead "
              "from products group by 1 order by 2 desc;"))
    print('СТАТУСЫ', ' '.join(f'{r[0]}:{r[1]}' for r in sql_rows(
        "select status, count(*) from product_enrichment group by status order by count(*) desc")), flush=True)
    print('ОБОГАЩЕНИЕ', ' '.join(f'{r[0]}:{r[1]}' for r in sql_rows(
        "select coalesce(enrichment_status,'?'), count(*) from product_enrichment group by 1 order by 2 desc")), flush=True)

    # ---------- наличие: одно место, где оно вычисляется ------------------------------------------
    from stock_truth import audit as stock_audit, reconcile as stock_reconcile  # noqa: E402
    stock_reconcile()
    if stock_audit():
        print('ВНИМАНИЕ: наличие расходится с формулой — см. stock_truth.py --audit', flush=True)
    return 0


# --- селфтест: чистый разбор фикстуры, без БД ---------------------------------------------------
def selftest() -> int:
    global DRAWING_OVERLAY
    fx = os.path.join(HERE, 'tests', 'fixtures')
    os.environ.setdefault('SCOUT_PRIORS_PATH', os.path.join(fx, 'unit-priors-mini.json'))
    import drawing_dims                         # мини-кэш чертежей: диван mnogomebeli фикстуры получает d с чертежа
    drawing_dims.CACHE, drawing_dims._LOADER_CACHE = os.path.join(fx, 'drawing-dims-mini.json'), None
    catrole, known = load_roles(os.path.join(fx, 'category-roles-mini.json'))
    offers, raw = parse_feed(os.path.join(fx, 'feed-mini.xml.zip'), catrole, known)
    by_id = {o['eid']: o for o in offers}
    bad = 0

    def check(name, cond, detail=''):
        nonlocal bad
        if not cond:
            bad += 1
            print(f'  FAIL {name} {detail}')

    manifest = json.load(open(os.path.join(fx, 'feed-mini.manifest.json'), encoding='utf-8'))
    check('все офферы фикстуры разобраны', len(offers) == len(manifest), f'{len(offers)} != {len(manifest)}')
    for m in manifest:
        o = by_id.get(m['id'])
        check(f'оффер {m["id"]} найден', o is not None)
        if not o:
            continue
        check(f'{m["id"]}: mid из атрибута', o['mid'] == m['mid'] and not o['mid_mismatch'])
        check(f'{m["id"]}: article из атрибута', o['article'] == (m['article'] or None), o['article'])
        c = m['case']
        if 'original_picture' in c or 'divan:' in c:
            check(f'{m["id"]}: HD абсолютный https', (o['pic_hd'] or '').startswith('https://'), o['pic_hd'])
        if ':443' in c:
            check(f'{m["id"]}: порт :443 сохранён', ':443' in (o['pic_hd'] or ''), o['pic_hd'])
        if 'роль по категории' in c:
            check(f'{m["id"]}: роль диван', o['role'] == 'диван' and o['accepted'], o['role'])
            check(f'{m["id"]}: описание непустое', bool(o['desc']))
        if 'Распродажа' in c:
            # до П3.5 (MIXED) ветка выбрасывается целиком; категория карте ИЗВЕСТНА (осознанный null)
            expect_role = 'кресло' if hasattr(category_map, 'MIXED') and 'кресло' in c else None
            check(f'{m["id"]}: Распродажа → роль {expect_role}', o['role'] == expect_role, o['role'])
            check(f'{m["id"]}: категория известна карте', o['known'])
        if 'стул' in c:
            check(f'{m["id"]}: высота стула 87', o['dims']['h'] == 87, o['dims'])
        if 'пустое описание' in c:
            check(f'{m["id"]}: описание None', o['desc'] is None, o['desc'])
        if 'Пантографы' in c:
            expect = None if getattr(category_map, 'OVERRIDES', None) else 'шкаф'
            check(f'{m["id"]}: пантограф → роль {expect}', o['role'] == expect, o['role'])
        if 'gipfel' in c:
            check(f'{m["id"]}: высота статуэтки в см (165 мм → 16.5)', o['dims']['h'] is not None and 10 < o['dims']['h'] < 20, o['dims'])
        if 'диван без глубины, с «Изображение с размерами»' in c:
            check(f'{m["id"]}: глубина 165 с чертежа (мини-кэш), источник drawing',
                  o['dims']['d'] == 165 and o['dims_evidence']['d']['source'] == 'drawing'
                  and o['dims_source'].endswith('drawing:1'), (o['dims'], o['dims_source']))
            DRAWING_OVERLAY = False
            o2 = assign({**o, 'dims': None}, catrole, known)
            DRAWING_OVERLAY = True
            check(f'{m["id"]}: DRAWING_OVERLAY=0 — оверлея нет, глубина пустая', o2['dims']['d'] is None, o2['dims'])
    # синтетика: два оффера с одной картинкой — оба приняты, у них разные id
    same = [o for o in offers if o['pic'] and sum(1 for x in offers if x['pic'] == o['pic']) > 1]
    check('две записи с одной картинкой обе приняты', len(same) == 2 and same[0]['eid'] != same[1]['eid'], len(same))
    # дедуп по (mid, eid)
    d, dups = dedupe(offers + [offers[0]])
    check('дедуп (mid,eid): одна строка, счётчик 1', len(d) == len(offers) and dups.get(offers[0]['mid']) == 1, dups)
    # канонизация параметров
    check('attrs: пробелы/регистр', attrs_hash({'Цвет': ' Серый '}) == attrs_hash({'цвет': 'серый'}))
    check('attrs: ё и ×', attrs_hash({'Размер': '120 × 60'}) == attrs_hash({'Размер': '120x60'}) == attrs_hash({'размер': '120Х60'.lower()}))
    check('attrs: алиас Коллекция/Серия', attrs_hash({'Коллекция': 'Босс'}) == attrs_hash({'Серия': 'босс'}))
    check('attrs: пустое значение = отсутствие', attrs_hash({'Цвет': '', 'Материал': 'дуб'}) == attrs_hash({'Материал': 'дуб'}))
    check('attrs: порядок ключей', attrs_hash({'a': '1', 'b': '2'}) == attrs_hash({'b': '2', 'a': '1'}))
    check('text_hash: эффективное описание', text_hash('x', 'old') != text_hash('x', None))
    check('accepted ⊇ role: строка с ролью всегда принята', all(o['accepted'] for o in offers if o['role']))
    # карантин обеденного стола по размерам (T-20261020-23): реальные названия и параметры фидов 20.10
    gab = lambda l, w, h: {'Размеры: Длина габаритная': f'{l}см', 'Размеры: Ширина габаритная': f'{w}см',  # noqa: E731
                           'Размеры: Высота габаритная': f'{h}см'}
    for mid, cid, nm, params, want in (
            ('112923', '334', 'Стол divan.ru Нолан White', gab(35, 35, 75), None),
            ('112923', '334', 'Стол divan.ru Олэн Латте', gab(70, 70, 103), None),
            ('99272', '6983', 'Стол Shengfang 100х35х75 см', {'Длина': '100', 'Ширина': '35', 'Высота': '75'}, None),
            ('112923', '30', 'Кухонный стол divan.ru Хилл 85 Древесный черный', gab(85, 85, 75), 'стол обеденный'),
            ('112923', '334', 'Стол divan.ru Безразмерный', {}, 'стол обеденный')):
        o = assign({'mid': mid, 'cid': cid, 'name': nm, 'params': params, 'price': 1}, {}, set())
        check(f'стол «{nm[:24]}» → {want}', o['role'] == want and o['accepted'], f"{o['role']} {o['dims']}")
    # сиденье по названию (T-20261105-53): ветка «Мягкая мебель» → диван, но пуф — пуф, кровать — без роли и принята
    for nm, want in (('Пуф Glasar бежевый 40х40х40 см', 'пуф'), ('Кровать металлическая TC 91х164,5х210 см', None),
                     ('Диван-кровать Glasar', 'диван')):
        o = assign({'mid': 99272, 'cid': '6982', 'name': nm, 'params': {}, 'price': 1}, {(99272, '6982'): 'диван'}, set())
        check(f'сиденье «{nm[:24]}» → {want}', o['role'] == want and o['accepted'], f"{o['role']} {o.get('seat_note')}")
    # ковёр по названию (T-20261107-22/5): подложка Velcoc из ветки ковров — без роли и принята, ковёр — ковёр
    for nm, want in (('Подложка противоскользящая под ковер Velcoc 180х120 см', None),
                     ('Ковер Kimberley 160x230 бежевый', 'ковёр')):
        o = assign({'mid': 99272, 'cid': '7001', 'name': nm, 'params': {'Ширина': '120', 'Длина': '180'}, 'price': 1},
                   {(99272, '7001'): 'ковёр'}, set())
        check(f'ковёр «{nm[:24]}» → {want}', o['role'] == want and o['accepted'], f"{o['role']} {o.get('rug_note')}")
    # мягкое детских линий (demo-24): подушка Вигге без роли по соседу-пуфу, обычная подушка — с ролью, строка принята
    offs = [assign({'mid': 112923, 'cid': '445', 'name': 'Пуф divan.ru Вигге Мех Зеленый', 'price': 1,
                    'params': {'Серия': 'Вигге', 'Назначение': 'Для детской'}}, {(112923, '445'): 'пуф'}, set()),
            assign({'mid': 112923, 'cid': '3748', 'name': 'Подушка divan.ru Вигге', 'price': 1,
                    'params': {'Серия': 'Вигге', 'Назначение по функционалу': 'для дома'}}, {(112923, '3748'): 'подушка'}, set()),
            assign({'mid': 112923, 'cid': '3748', 'name': 'Подушка divan.ru Фортис Велюр Бежевый', 'price': 1,
                    'params': {'Серия': 'Фортис'}}, {(112923, '3748'): 'подушка'}, set())]
    sk = mark_soft_kids(offs)
    check('Вигге: подушка без роли, но принята (не в архив); пуф — свой путь (роль осталась)',
          offs[1]['role'] is None and offs[1]['accepted'] and offs[1].get('soft_kids') and offs[0]['role'] == 'пуф', offs[1])
    check('обычная декоративная подушка — с ролью', offs[2]['role'] == 'подушка' and not offs[2].get('soft_kids'), offs[2])
    check('счётчик прогона', sk == {'подушка: детская линия «вигге»': 1}, sk)
    check('norm_hd: // → https', norm_hd('//cdn.shop.ru/a.jpg') == 'https://cdn.shop.ru/a.jpg')
    check('norm_hd: не URL → None', norm_hd('картинка.jpg') is None and norm_hd('') is None)
    # строки COPY собираются без исключений и с нужным числом колонок
    for o in offers:
        check(f'{o["eid"]}: product_row колонок', product_row(o).count('\t') == PRODUCT_COLS.count(','))
        check(f'{o["eid"]}: enrich_row колонок', enrich_row(o, o['desc']).count('\t') == ENRICH_COLS.count(','))
    print(f'load3 selftest: офферов {len(offers)}, магазинов {len(raw)}, ошибок {bad}')
    return 1 if bad else 0


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(selftest())
    sys.exit(main())
