"""Защита сервиса кадров (`draft_service.py`, план b2b-01): CORS, частота с адреса, безопасные
ссылки в страницах подборок и передача контакта в базу. Отдельным модулем — чтобы проверять
без тяжёлого рендера: `python tools/scout/draft_guard.py --selftest`."""
import hashlib
import ipaddress
import json
import os
import re
import sys
import threading
import time

# CORS — ТОЛЬКО СВОИ АДРЕСА (план b2b-01). Было `*`: любой сайт мог гонять наш платный рендер из
# браузера посетителя. Страницы демо ходят сюда с того же домена через Caddy, им CORS не нужен
# вовсе; список — для локальной отладки и будущих доменов застройщиков.
ALLOWED_ORIGINS = {o.strip().rstrip('/') for o in os.environ.get(
    'DRAFT_ALLOWED_ORIGINS', 'https://remont-lab.online').split(',') if o.strip()}
# Контакт «отправить себе» уходит в базу через приложение (ADR-0248): в файлы под веб-корнем —
# никогда. Адрес внутренний (сеть remlab-net), снаружи Caddy отвечает на него 404.
SHARE_SINK_URL = os.environ.get('SHARE_SINK_URL', 'http://remlab-app:3000/api/internal/share-request')
INTERNAL_TOKEN = os.environ.get('INTERNAL_API_TOKEN', '')
# Частота с одного адреса: рендер и подборки бесплатны для человека, но не для нас. Потолок с
# запасом: менеджеры застройщика в одном офисе выходят в сеть с ОДНОГО адреса и показывают демо
# нескольким покупателям сразу — лимит ловит скрипт-перебор, а не живой показ. Деньги держит HOURLY_CAP.
IP_LIMITS = {'render': (120, 600), 'share': (20, 600), 'cycles': (30, 600), 'cycles-check': (240, 60), 'job': (120, 60)}   # cycles — заказы бесплатного рендера фото (T-20261117-19)   # (сколько, за сколько секунд)
_IP_HITS: dict = {}
_IP_LOCK = threading.Lock()


def safe_url(u) -> str:
    """Ссылка в странице подборки — только http(s) или путь от корня сайта (ADR-0248).

    `html.escape` экранирует кавычки, но пропускает `javascript:alert(1)` — такая ссылка
    из присланного JSON стала бы чужим скриптом на нашем домене."""
    s = str(u or '').strip()
    if '\\' in s or any(ord(c) < 32 for c in s):          # «/\evil.com», переводы строк
        return ''
    if s.lower().startswith(('https://', 'http://')):
        return s
    if s.startswith('/') and not s.startswith('//'):
        return s
    return ''


IP_KEYS_MAX = 5000      # предел числа ИНДИВИДУАЛЬНЫХ счётчиков (адрес, код посетителя): самые давние по обращению вытесняются, без прохода по всему словарю
_PINNED: dict = {}      # общие счётчики (потолок имени `ru-agg:*`, корзина `ru:none`): их немного (имена × виды) и вытеснять их нельзя
_PIN_PREFIX = ('ru-agg:', 'ru:none')


def _allow_all(checks: list, now: float | None = None) -> bool:
    """Все счётчики сразу: `checks` — [(ключ, вид, во сколько раз шире)] в порядке проверки (ОБЩИЕ потолки — первыми). Нигде не отказано — во всех пишется обращение;
    отказано хоть где-то — не пишется нигде и НОВЫЙ индивидуальный счётчик не создаётся (поток выдуманных кодов после исчерпания потолка память не занимает).
    Вытеснение — O(1) на счётчик: самый давний по обращению уходит первым (словарь Python помнит порядок вставки, обновлённый ключ переставляется в конец)."""
    now = time.time() if now is None else now
    with _IP_LOCK:
        todo = []
        for key, kind, factor in checks:
            limit, win = IP_LIMITS[kind]
            store = _PINNED if key.startswith(_PIN_PREFIX) else _IP_HITS
            hits = [t for t in store.get((kind, key), ()) if now - t < win]
            if len(hits) >= limit * max(1, int(factor)):
                if (kind, key) in store:
                    store[(kind, key)] = hits               # просроченное чистим; нового ключа отказ не создаёт
                return False
            todo.append((store, (kind, key), hits))
        for store, k, hits in todo:
            hits.append(now)
            store.pop(k, None)
            store[k] = hits
            while store is _IP_HITS and len(store) > IP_KEYS_MAX:
                store.pop(next(iter(store)))
        return True


def ip_allowed(ip: str, kind: str, now: float | None = None, factor: int = 1) -> bool:
    """Скользящее окно в памяти процесса: сервис один, перезапуск сбрасывает счёт — это приемлемо,
    дневной потолок денег держат `HOURLY_CAP` и лимиты приложения. `ip` — любой ключ счёта (адрес, `ru:v:…`, `ru-agg:…`);
    `factor` — во сколько раз лимит шире обычного (русский вход, см. `limit_allowed`)."""
    return _allow_all([(ip, kind, factor)], now)


# ── Русский вход `ruapi.*` (Z101-Г, Astra v3.6 § 6.2; владелец ❓229: адрес посетителя через вход не передаём, в журнале его нет) ──────────
# Через вход `proxy` все запросы приходят с адреса самого входа — лимит «с адреса» стал бы ОДНИМ на всю Россию. На имени `ruapi.*` счёт идёт по КОДУ
# ПОСЕТИТЕЛЯ (его ставит `embed.js`, заголовок `X-Visitor-Id`, ровно 32 hex); нет кода или он битый — общая корзина имени `ru:none` (лимит ×RUAPI_NONE_FACTOR, 5);
# общий потолок имени `ru-agg:<имя>` (×RUAPI_NAME_FACTOR, 20) не даёт выдуманным кодам отключить лимит. Вызов из приложения несёт в `X-Forwarded-For` готовый
# ключ `ru:…` (приложение видело Host `ruapi.*`; Caddy снаружи заголовок ЗАМЕНЯЕТ реальным адресом, так что подделать `ru:` с улицы нельзя) — считаем по нему
# и общий потолок имени. Прямой `api.*` и основное имя — без изменений (счёт по адресу). Адрес входа и код в журнал не пишем.
RU_HOSTS = {h.strip().lower() for h in os.environ.get('RUAPI_HOSTS', 'ruapi.rem-lab.online').split(',') if h.strip()}
_VISITOR_RE = re.compile(r'^[0-9a-f]{32}$')


def _factor(name: str, dflt: int) -> int:
    try:
        v = int(os.environ.get(name, ''))
        return v if v >= 1 else dflt
    except ValueError:
        return dflt


# ── Вход через Taucloud (T-20261223-taucloud; то же, что `lib/ratelimit/taucloud.ts`): выключатель `TAUCLOUD_REAL_IP=1` (по умолчанию выкл.), узлы — `TAUCLOUD_NODES`
# (IPv4/сети через пробел или запятую), коэффициент «адрес остался адресом узла» — `TAUCLOUD_NODE_FACTOR` (50). Выключено — `real_ip` отдаёт ровно первое значение, как раньше.
TAU_MIN_PREFIX = 8


def _tau_mode():
    """Откуда брать адрес человека за узлом (`TAUCLOUD_IP_HEADER`, приёмка r5 В1): `auto` (по умолчанию) — `X-Forwarded-For` справа и `X-Real-IP`; `xff` — только цепочка;
    `real-ip` — только `X-Real-IP` (цепочка левее узла игнорируется). Незнакомое — None: при включённом выключателе берётся адрес соединения (В3)."""
    v = (os.environ.get('TAUCLOUD_IP_HEADER') or '').strip().lower()
    return {'': 'auto', 'auto': 'auto', 'xff': 'xff', 'x-forwarded-for': 'xff', 'real-ip': 'real-ip', 'x-real-ip': 'real-ip'}.get(v)


def _valid_ip(s: str) -> bool:
    s = (s or '').strip()
    if '%' in s:  # зона IPv6 (`fe80::1%eth0`) — Python её принимает, а в ключ лимита её не берём
        return False
    try:
        ipaddress.ip_address(s)
        return True
    except ValueError:
        return False


def _tau_on() -> bool:
    return os.environ.get('TAUCLOUD_REAL_IP') == '1'


def _tau_nodes() -> list:
    if not _tau_on():
        return []
    out = []
    for part in re.split(r'[\s,]+', os.environ.get('TAUCLOUD_NODES', '')):
        if not part:
            continue
        try:
            n = ipaddress.ip_network(part, strict=False)
        except ValueError:
            continue  # негодное пропускаем: меньше доверия лучше ложного
        if n.version == 4 and n.prefixlen >= TAU_MIN_PREFIX:  # `/0`…`/7` — «узлом» стал бы весь мир (приёмка r5, Ж1)
            out.append(n)
    return out


def _is_node(ip: str, nodes: list) -> bool:
    try:
        a = ipaddress.ip_address(ip.strip())
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped is not None:
        a = a.ipv4_mapped
    return a.version == 4 and any(a in n for n in nodes)


def real_ip(xff: str, xreal: str = '') -> str:
    """Адрес человека. Выкл. (по умолчанию) — первое значение `X-Forwarded-For`, как было. Вкл. при негодных узлах/режиме — адрес соединения (последний), негоден сам адрес соединения (вызов мимо Caddy, ключ `ru:…`) — прежний путь (В3). Вкл. и всё верно: «соединение» — ПОСЛЕДНИЙ адрес цепочки (Caddy кладёт туда адрес, с которого пришли);
    не из сетей Taucloud — это и есть адрес, заголовки левее и `X-Real-IP` не читаем (снаружи не подделать); из сети Taucloud — справа налево первый не-узел, нет — `X-Real-IP`
    (адрес и не узел), нет и его — адрес узла (счёт с коэффициентом, см. `node_factor`). Имя заголовка Taucloud не названо — читаем оба."""
    parts = [p.strip() for p in (xff or '').split(',') if p.strip()]
    if not _tau_on() or not parts:  # выключено или цепочки нет вовсе — прежний путь
        return parts[0] if parts else ''
    # Включено, но настроено неверно (приёмка r5, В3): Caddy уже доверяет узлам, «первое значение» цепочки — то, что прислал клиент.
    # Поэтому адрес соединения (последний в цепочке), а не первое значение; заголовки клиента не читаем.
    nodes = _tau_nodes()
    mode = _tau_mode()
    peer = parts[-1]
    if not _valid_ip(peer):  # вызов мимо Caddy (внутренний ключ `ru:…`): клиент последний адрес не ставит — прежний путь
        return parts[0]
    if not nodes or mode is None or not _is_node(peer, nodes):
        return peer
    if mode != 'real-ip':
        for p in reversed(parts[:-1]):
            if _valid_ip(p) and not _is_node(p, nodes):  # негодное пропускаем: «мусор, узел» не даёт новый ключ на каждый запрос (приёмка r5, В2)
                return p
    if mode != 'xff':
        r = (xreal or '').strip()
        if _valid_ip(r) and not _is_node(r, nodes):
            return r
    return peer


def node_factor(ip: str) -> int:
    """Во сколько раз лимит «с адреса» шире: адрес — адрес узла Taucloud (выкл. или не узел — 1)."""
    nodes = _tau_nodes()
    return _factor('TAUCLOUD_NODE_FACTOR', 50) if nodes and _is_node(ip, nodes) else 1


def limit_key(headers) -> tuple[str, str, str]:
    """(ключ счёта, имя русского входа, способ) запроса. Способ: `ip` | `visitor` | `none` | `app` (ключ `ru:…` пришёл от приложения).
    Адреса нет (внутренний вызов) — пустой ключ: счёта нет, как раньше."""
    xff = real_ip(headers.get('X-Forwarded-For') or '', headers.get('X-Real-IP') or '')
    if not xff:
        return '', '', 'ip'
    if xff.startswith('ru:'):
        return xff, next(iter(sorted(RU_HOSTS)), 'ruapi'), 'app'
    host = (headers.get('Host') or '').split(',')[0].strip().lower()
    host = host.rsplit(':', 1)[0] if ':' in host else host
    if host not in RU_HOSTS:
        return xff, '', 'ip'
    vid = (headers.get('X-Visitor-Id') or '').strip().lower()
    return (f'ru:v:{vid}', host, 'visitor') if _VISITOR_RE.match(vid) else ('ru:none', host, 'none')


def limit_allowed(headers, kind: str, now: float | None = None, ru_only: bool = False) -> bool:
    """Можно ли запросу (по `kind`)? Обычные имена — по адресу, как раньше; русский вход — по коду посетителя + общий потолок имени.
    `ru_only` — лимит только для русского входа, у обычных имён поведение прежнее (опрос `/job`: у прямого api лимита не было и нет)."""
    key, ru, how = limit_key(headers)
    if not key:
        return True
    if how == 'ip':
        return True if ru_only else ip_allowed(key, kind, now, node_factor(key))
    # общий потолок имени — ПЕРВЫМ: исчерпан — отказ, индивидуальный счётчик (новый код посетителя) не создаётся; пишется всё разом или ничего
    own = (key, kind, _factor('RUAPI_NONE_FACTOR', 5) if key == 'ru:none' else 1)
    return _allow_all([('ru-agg:' + ru, kind, _factor('RUAPI_NAME_FACTOR', 20)), own], now)


def save_share_request(body: dict) -> bool:
    """Отдать заявку приложению (`app/api/internal/share-request`). Ошибка — False и строка в лог
    БЕЗ контакта; файл-запаска не пишется никогда: лучше потерять заявку, чем раскрыть контакт."""
    if not INTERNAL_TOKEN:
        print('заявка «отправить себе» не сохранена: нет INTERNAL_API_TOKEN', flush=True)
        return False
    body = {k: v for k, v in body.items() if v is not None}
    try:
        import urllib.request as _u
        req = _u.Request(SHARE_SINK_URL, data=json.dumps(body).encode(), method='POST',
                         headers={'Content-Type': 'application/json', 'x-internal-token': INTERNAL_TOKEN})
        with _u.urlopen(req, timeout=10) as r:
            return bool(json.loads(r.read()).get('ok'))
    except Exception as e:  # noqa: BLE001
        print(f'заявка «отправить себе» {body.get("shareId")} не сохранена: {str(e)[:120]}', flush=True)
        return False


_DEFAULT_SEC = {'draft': 25.0, 'realistic': 180.0}


def queue_eta(position: int, quality: str, durs: dict, slots: int = 2) -> int:
    """Оценка «через сколько секунд будет кадр» для места `position` в очереди сервиса кадров (1 — следующий; b2b-08
    п.3). Среднее последних замеров по качеству, без замеров — типичное время; `slots` кадров считаются разом."""
    d = durs.get(quality) or []
    avg = sum(d) / len(d) if d else _DEFAULT_SEC.get(quality, 30.0)
    rounds = (max(position, 1) - 1) // max(slots, 1) + 1
    return int(round(avg * rounds))


REGISTRY_MAX = 120


def registry_room_fields(payload: dict) -> dict:
    """Комната и вариант кадра для записи реестра (onb-12): страница шлёт `room_id`/`variant_id` (`index.html:payload`); пришли —
    пишем строкой до 64 знаков, нет (старая страница) — полей нет вовсе, запись читается как гостиная, как весь реестр до onb-12."""
    out = {}
    for k in ('room_id', 'variant_id'):
        v = str(payload.get(k) or '').strip()
        if v and len(v) <= 64:
            out[k] = v
    return out


# ЗАЩИТА ФОТО ОПУБЛИКОВАННЫХ СОСТОЯНИЙ (T-20261107-17). Реестр полон (120), а прежнее правило держало только свежайшую запись пары
# (комната, стиль): ночной черновик того же стиля снимал защиту с фото нейросети, и при полном реестре оно уходило как старое —
# главная (`index.html:pubShot`) показала бы черновик вместо фото. Какие записи показывает главная, знает только код страницы
# (номер состояния `pubStateOf`, точка `shotCamOk`, сверка варианта `regOf`), поэтому сервер формулу не повторяет: ночной прогрев
# (`tools/ops/demo-warm.mjs`) тем же кодом выбирает для каждого опубликованного варианта последнее годное фото нейросети, а нет его —
# последнюю годную запись, и кладёт их ключи файлом `pub-shots.json` рядом с реестром. Нет файла, битый, большой или старше 3 суток —
# защита только прежняя (статус виден в `shots-trim.json` и в сводке ночи).
PUB_FILE = 'pub-shots.json'
PUB_MAX_KEYS = 400            # больше вариантов на главной не бывает; битый файл не раздует обязательное сверх разумного
PUB_MAX_BYTES = 256 * 1024
PUB_MAX_AGE_SEC = 3 * 86400


def shot_key(r: dict) -> str:
    """Ключ записи реестра: `id` (с 2026-10 у всех новых), у старых без него — комната|стиль|время. Тот же ключ строит прогрев."""
    return str(r.get('id') or f"{r.get('room_id') or 'living'}|{r.get('style') or ''}|{r.get('ts') or 0}")


def load_pub(path: str, now: float | None = None) -> tuple[set | None, str]:
    """Ключи защищённых записей из `pub-shots.json` и статус: ok | missing | bad | big | stale. Возраст — по mtime файла на
    сервере (часы DEV могут расходиться), не по полю `ts` внутри."""
    try:
        st = os.stat(path)
    except OSError:
        return None, 'missing'
    if st.st_size > PUB_MAX_BYTES:
        return None, 'big'
    if (now if now is not None else time.time()) - st.st_mtime > PUB_MAX_AGE_SEC:
        return None, 'stale'
    try:
        with open(path, encoding='utf-8') as f:
            keys = json.load(f).get('keys')
    except (OSError, ValueError, AttributeError):
        return None, 'bad'
    if not isinstance(keys, list) or not all(isinstance(k, str) and 0 < len(k) <= 200 for k in keys):
        return None, 'bad'
    if len(keys) > PUB_MAX_KEYS:
        return None, 'big'
    return set(keys), 'ok'


TRIM_STATS_FILE = 'shots-trim.json'


def trim_stats_update(prev, st: dict, pub_status: str, now: float) -> dict:
    """Счётчики обрезки реестра (`shots-trim.json`, пишет только сервер): итоги растут монотонно с `epoch` (новый — если файла нет
    или он битый), «за ночь» считает сам ночной прогон разницей со своей прошлой отметкой — второго писателя у файла нет.
    `protected_current` — сколько записей реестра сейчас под защитой списка прогрева (а не прибавка)."""
    base = prev if isinstance(prev, dict) and prev.get('epoch') and isinstance(prev.get('dropped_total'), int) else None
    if base is None:
        import uuid
        base = {'epoch': uuid.uuid4().hex[:12], 'since': int(now * 1000), 'trim_events_total': 0, 'dropped_total': 0,
                'dropped_realistic_total': 0, 'overflow_events_total': 0}
    out = dict(base)
    if st.get('dropped'):
        out['trim_events_total'] = int(out.get('trim_events_total', 0)) + 1
    out['dropped_total'] = int(out.get('dropped_total', 0)) + int(st.get('dropped', 0))
    out['dropped_realistic_total'] = int(out.get('dropped_realistic_total', 0)) + int(st.get('dropped_realistic', 0))
    if st.get('overflow'):
        out['overflow_events_total'] = int(out.get('overflow_events_total', 0)) + 1
    out.update(protected_current=int(st.get('protected', 0)), overflow_current=int(st.get('overflow', 0)), pub_status=pub_status,
               updated=int(now * 1000))
    return out


def registry_trim(data: list, cap: int = REGISTRY_MAX, pub: set | None = None, stats: dict | None = None) -> list:
    """Реестр не длиннее `cap`. Обязательно остаются: свежайшая запись каждой пары (комната, стиль) — как раньше (иначе кадры
    покупателей вытесняют прогретые кадры карточек, b2b-08; кадры спальни — кадр гостиной того же стиля, onb-12; запись без
    `room_id` — гостиная) — и записи из `pub`
    (кадры, которые сейчас показывает главная). Остальное место — сперва фото нейросети, затем прочее, свежие первыми; уходят старые
    черновики и старые состояния. Обязательных больше `cap` — остаются все (переполнение — в `stats['overflow']`). Порядок записей
    сохраняется. `stats` (если дан) получает dropped / dropped_realistic / protected / overflow."""
    pub = pub or set()
    if stats is not None:
        stats.update(dropped=0, dropped_realistic=0, overflow=0, protected=sum(1 for r in data if shot_key(r) in pub))
    if len(data) <= cap:
        return data
    keep = set()
    seen = set()
    for i in range(len(data) - 1, -1, -1):
        st = data[i].get('style') or ''
        key = (data[i].get('room_id') or 'living', st)
        if st and key not in seen:
            seen.add(key)
            keep.add(i)
    keep |= {i for i, r in enumerate(data) if shot_key(r) in pub}
    newest = [i for i in range(len(data) - 1, -1, -1) if i not in keep]
    rest = [i for i in newest if data[i].get('quality') == 'realistic'] + [i for i in newest if data[i].get('quality') != 'realistic']
    out_i = keep | set(rest[:max(0, cap - len(keep))])
    if stats is not None:
        gone = [r for i, r in enumerate(data) if i not in out_i]
        stats.update(dropped=len(gone), dropped_realistic=sum(1 for r in gone if r.get('quality') == 'realistic'),
                     overflow=max(0, len(keep) - cap))
    return [data[i] for i in sorted(out_i)]


def _selftest() -> int:
    bad = 0

    def ok(cond: bool, name: str) -> None:
        nonlocal bad
        print(('OK   ' if cond else 'FAIL ') + name)
        bad += 0 if cond else 1

    ok(safe_url('https://shop.ru/x') == 'https://shop.ru/x', 'https-ссылка проходит')
    ok(safe_url('/test/share/a.png') == '/test/share/a.png', 'путь от корня проходит')
    ok(safe_url('javascript:alert(1)') == '', 'javascript: режется')
    ok(safe_url(' JaVaScRiPt:alert(1)') == '', 'javascript: в любом регистре режется')
    ok(safe_url('//evil.com/x') == '', 'протокол-относительная ссылка режется')
    ok(safe_url('data:text/html,<script>') == '', 'data: режется')
    ok(safe_url(None) == '', 'пусто → пусто')
    ok(safe_url('/\\evil.com') == '', 'обратная косая после / режется')
    ok(safe_url('https://a.ru/\nx') == '', 'управляющие символы режутся')
    t0 = 1_000_000.0
    lim, win = IP_LIMITS['share']
    res = [ip_allowed('9.9.9.9', 'share', t0 + i) for i in range(lim + 1)]
    ok(all(res[:lim]) and not res[lim], f'share: {lim} проходят, {lim + 1}-й — нет')
    ok(ip_allowed('8.8.8.8', 'share', t0 + 1), 'другой адрес считается отдельно')
    ok(ip_allowed('9.9.9.9', 'share', t0 + win + 1), 'после окна снова можно')
    # Z101-Г: русский вход `ruapi.*` — счёт по коду посетителя, не по адресу входа; прямой api — как было
    lim = IP_LIMITS['share'][0]
    va, vb = 'a' * 32, 'b' * 32
    ru = lambda vid=None, ip='193.187.96.6', host='ruapi.rem-lab.online': {'X-Forwarded-For': ip, 'Host': host, **({'X-Visitor-Id': vid} if vid else {})}
    ok(limit_key(ru(va)) == ('ru:v:' + va, 'ruapi.rem-lab.online', 'visitor'), 'ruapi: ключ счёта — код посетителя, а не адрес входа')
    t1 = 2_000_000.0
    ra = [limit_allowed(ru(va), 'share', t1 + i) for i in range(lim + 1)]
    ok(all(ra[:lim]) and not ra[lim], 'ruapi: один посетитель упирается в обычный лимит')
    ok(limit_allowed(ru(vb), 'share', t1 + 1), 'ruapi: другой посетитель за тем же адресом входа не страдает')
    ok(limit_key({'X-Forwarded-For': '5.5.5.5', 'Host': 'api.rem-lab.online', 'X-Visitor-Id': va}) == ('5.5.5.5', '', 'ip'),
       'прямой api: счёт по адресу, код посетителя не действует')
    ok(limit_key({'X-Forwarded-For': '5.5.5.5', 'Host': 'remont-lab.online'})[2] == 'ip', 'основное имя: счёт по адресу')
    ok(limit_key(ru('плохой'))[0] == 'ru:none' and limit_key(ru('a' * 31))[0] == 'ru:none' and limit_key(ru())[0] == 'ru:none',
       'ruapi: нет кода или код битый (не 32 hex) — общая корзина имени')
    ok(limit_key({'X-Forwarded-For': 'ru:v:' + va, 'Host': 'draft:8099'})[::2] == ('ru:v:' + va, 'app'), 'ключ от приложения принимается как есть')
    ok(limit_key({'Host': 'ruapi.rem-lab.online'}) == ('', '', 'ip') and limit_allowed({'Host': 'x'}, 'share'), 'внутренний вызов без адреса — без счёта, как раньше')
    t2 = 3_000_000.0
    cap = lim * 20
    got = sum(1 for i in range(cap + 5) if limit_allowed(ru(f'{i:032x}'), 'share', t2 + i * 0.001))
    ok(got == cap, f'ruapi: перебор выдуманных кодов упирается в общий потолок имени ({got} из {cap + 5})')
    t3 = 4_000_000.0
    none = [limit_allowed(ru(), 'share', t3 + i) for i in range(lim * 5 + 1)]
    ok(all(none[:lim * 5]) and not none[-1], 'ruapi: без кода — общая корзина с запасом ×5, потом отказ')
    ok(queue_eta(1, 'draft', {}) == 25, 'очередь: без замеров — типичное время черновика')
    ok(queue_eta(2, 'draft', {'draft': [10, 20]}) == 15, 'очередь: второй идёт в том же круге (два кадра разом)')
    ok(queue_eta(3, 'draft', {'draft': [10, 20]}) == 30, 'очередь: третий ждёт круг')
    ok(queue_eta(1, 'realistic', {}) == 180, 'очередь: фото — минуты')
    old = [{'style': 'лофт', 'ts': 0}] + [{'style': 'сканди', 'ts': i} for i in range(1, 200)]
    tr = registry_trim(old, 50)
    ok(len(tr) == 50 and tr[0]['style'] == 'лофт', 'реестр кадров: не больше предела, старый кадр редкого стиля сохранён')
    # onb-12: свежий кадр — по паре (комната, стиль); запись без комнаты — гостиная, старые записи читаются
    mix = ([{'style': 'сканди', 'ts': 0}, {'style': 'сканди', 'room_id': 'bedroom', 'variant_id': 'bed1', 'ts': 1}]
           + [{'style': 'сканди', 'room_id': 'living', 'ts': i} for i in range(2, 200)])
    tr = registry_trim(mix, 50)
    ok(len(tr) == 50 and tr[0] == mix[1] and tr[-1] == mix[-1],
       'реестр кадров: старый кадр спальни не вытесняют кадры гостиной того же стиля')
    ok(mix[0] not in tr, 'реестр кадров: запись без комнаты — гостиная (её вытесняет свежий кадр гостиной того же стиля)')
    tr = registry_trim([{'style': 'лофт', 'ts': 0}] + [{'style': 'сканди', 'ts': i} for i in range(1, 60)], 10)
    ok(len(tr) == 10 and tr[0]['style'] == 'лофт', 'реестр кадров: старые записи без комнаты — как раньше, по стилю')
    # T-17: фото нейросети из списка прогрева не уходит под 10 свежими черновиками того же стиля; без списка — уходит
    reg = [{'id': 'p', 'style': 'сканди', 'quality': 'realistic', 'ts': 0}] + [{'id': f'd{i}', 'style': 'сканди', 'ts': i} for i in range(1, 11)]
    st: dict = {}
    tr = registry_trim(reg, 3, pub={'p'}, stats=st)
    ok(tr[0]['id'] == 'p' and len(tr) == 3 and st['protected'] == 1 and st['dropped'] == 8 and st['dropped_realistic'] == 0,
       'реестр кадров: фото из списка прогрева остаётся при свежих черновиках, счётчики точны')
    ok(registry_trim([dict(r, quality='draft') if r['id'] == 'p' else r for r in reg], 3)[0]['id'] == 'd8',
       'реестр кадров: без списка и без фото нейросети — по свежести, как раньше')
    ok(len(registry_trim(reg, 2, pub={'p', 'd1', 'd2'})) == 4, 'реестр кадров: обязательных больше предела — остаются все')
    ok(shot_key({'style': 'x', 'ts': 5}) == 'living|x|5' and shot_key({'id': 'a'}) == 'a', 'ключ записи: id, иначе комната|стиль|время')
    ok(registry_room_fields({'room_id': 'bedroom', 'variant_id': 'bed1', 'style': 'x'}) =={'room_id': 'bedroom', 'variant_id': 'bed1'},
       'запись реестра: комната и вариант сохраняются, если пришли')
    ok(registry_room_fields({'style': 'x'}) == {} and registry_room_fields({'room_id': '', 'variant_id': 'v' * 65}) == {},
       'запись реестра: не пришли (старая страница) или мусор — полей нет, запись — гостиная')
    return 1 if bad else 0


if __name__ == '__main__' and '--selftest' in sys.argv:
    sys.exit(_selftest())
