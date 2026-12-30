#!/usr/bin/env python3
"""Z183 · мост «готово N из M» для тест-сайта (контейнеры стенда без выхода наружу и без доступа к хосту; решение ведущего №5, вариант В — как `lk-tg-most.py`, Z148).

ЭТАП 1 — только СТАТУС, платного нет:
  воркер /try (на pakardev, служба `remlab-stend-worker`) кладёт рядом с заказом `<номер>.foto-status.json` — какие комнаты тура заказаны и по каким причинам нет.
  Мост (пользователь pakar, по таймеру `--minutes`, затем выходит) читает ТОЛЬКО папку воркера `tour-warm` (ACL pakar: чтение), проверяет формат, считает ответ тем же кодом, что боевая служба
  (`render_tour.status_public`), и атомарно пишет `<номер>.json` в `kadry-status` (ACL pakar: запись). Caddy стенда отдаёт эту папку только на чтение как
  `draft:8099/render/cycles/tour-status?trial=<номер>` (`infra/test-env/render_caddyfile.py`). «Готово N» — из кэша кадров по ключам БЕЗ постановки (`TourWarmer.peek`).
  В мосте и на стенде нет ни ключа Salad, ни внутреннего токена службы кадров; в очередь рендера мост не пишет, машину не включает.

ЭТАП 2 — ЗАКАЗ (платный путь) — ТОЛЬКО пока существует файл-выключатель `<журнал>/vklyuchen` (по умолчанию его НЕТ: заказы не переносятся, мост только показывает статус):
  запрос воркера `<номер>.req.json` ({jid, tag, bundle, ts} и больше ничего) + данные версии ≤ 3 МБ проверяются строго и копируются в настоящий спул службы кадров (`~/scout-cache/tour-warm`) — службу
  кадров и машину рендера мост не трогает, её включает сама служба. Потолки моста: не чаще 1 заказа в 10 мин и не больше 20 кадров (вариантов тура) в сутки по Лондону — в запрос кладётся
  `limit` = сколько ещё можно, служба берёт не больше (`TourWarmer.take`). Счётчик `schetchik.json` пишется ДО копирования (сбой копирования потолок не обманывает). Журнал `zakazy.log` — решения и числа, без содержимого
  данных и без секретов. Выключить: `mv vklyuchen vklyuchen.off` (следующий проход заказы уже не берёт). Платные потолки правил (`cap_usd`, `max_frames`) мост не меняет.

Что проверяется, всё остальное — пропуск со строкой в журнале (мост не падает):
  • имя файла ровно `<22 знака A–Z a–z 0–9 _ ->.foto-status.json` (другие имена, `..`, подпапки не открываются); файл обычный (не ссылка), ≤ 64 КБ;
  • JSON — объект с `rooms` (объект); из него берутся ТОЛЬКО комнаты (≤ 40), у комнаты — `variants` (≤ 20 строк ≤ 80 знаков) и `refused` (`code`, `ru`, `en`); лишние поля отбрасываются;
  • данные версии `<номер>.<мс>.bundle.json` — ≤ 3 МБ, берётся самая новая;
  • файл без прав на чтение (ACL не выдан или у нового файла права 600) — строка в журнале с причиной, мост продолжает.
Журнал `<журнал>/most.log` — без содержимого файлов, номер тура — первые 6 знаков.

ЗАДАНИЕ 20 — «мост не отвечает» и «живёт вместе со стендом»:
  • в каждом файле статуса `<номер>.json` — `bridge_ts` (секунды Unix): время последнего прохода моста; файл переписывается, только если ответ изменился или с прошлой записи прошло > 5 мин.
  • комната «ждёт» (`waiting`), заказ которой старше 30 мин (по времени файла статуса воркера), при `bridge_ts` предыдущей записи старше 30 мин или без него (мост стоял) — получает
    `bridge_stale: true`, `code: bridge_stale` и текст «Мост кадров не отвечает» / «Frame bridge is not responding»; метка держится, пока комната ждёт. `state` НЕ меняется: схема страницы
    (`lib/trial/foto-status.ts`) принимает только ready | waiting | refused, чужое значение сбросило бы весь статус; готовые и отказанные комнаты не трогаются.
    ВАЖНО: мёртвый мост сам себя не пометит — по `bridge_ts` старше 30 мин «мост не отвечает» может вывести только тот, у кого есть часы (страница/проверка), см. ХОД.
  • `--so-stendom [юнит]` (по умолчанию `remlab-stend-worker`): мост живёт, пока в этом юните есть процессы (читаем cgroup.events, процессов не запускаем); воркер стенда остановлен 3 проверки подряд (раз в 60 с) — мост выходит; юнит не active
    уже при запуске — выходит сразу и молча (ночное окно стенда 01:05–05:15). Поднимает его по таймеру пользовательский `remlab-stend-most.timer` (раз в 10 мин). `--minutes` остаётся для ручных проб.

  python3 stend_most_kadry.py --minutes 240            (руками, по таймеру)
  python3 stend_most_kadry.py --so-stendom             (службой — лист `remlab-stend-most.service` + `.timer`)
  python3 stend_most_kadry.py --once                   (один проход, для проверки руками)
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import stat
import sys
import time
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import render_tour as RT  # noqa: E402

WORKER_DIR = '/mnt/test-sreda/stend/worker/tour-warm'
STATUS_DIR = '/mnt/test-sreda/stend/kadry-status'
LOG_DIR = os.path.expanduser('~/remlab-logs/z183-most')
MAX_STATUS_BYTES = 64 * 1024
MAX_BUNDLE_BYTES = 3 * 1024 * 1024
MAX_ROOMS = 40
MAX_VARIANTS = 20
PEEK_LIMIT = RT.DEFAULTS['max_variants']      # сколько вариантов тура считаем для «готово N» — как у постановки службы
SUFFIX = RT.STATUS_SUFFIX
TOKEN_RE = RT.TOKEN_RE
BUNDLE_RE = re.compile(r'^([A-Za-z0-9_-]{22})\.(\d{10,16})\.bundle\.json$')
SPOOL = os.path.expanduser('~/scout-cache/tour-warm')          # настоящий спул службы кадров (то же умолчание, что у `render_tour.SPOOL`)
REQ_SUFFIX = '.req.json'
REQ_FIELDS = {'jid', 'tag', 'bundle', 'ts'}
MAX_REQ_BYTES = 4096
ORDER_GAP_S = 600              # не чаще одного заказа в 10 минут
DAY_FRAMES = 20                # не больше 20 кадров (вариантов тура) в сутки по Лондону
LEDGER_KEEP = 200
STALE_S = 1800                 # «ждёт» дольше 30 мин при стоявшем мосте — «мост кадров не отвечает»
REWRITE_S = 300                # файл статуса переписывается, только если изменился или прошло > 5 мин
ALIVE_EVERY_S = 60             # как часто спрашиваем, жив ли стенд (воркер стенда)
ALIVE_FAILS = 3                # столько проверок подряд «не active» — мост выходит
STEND_UNIT = 'remlab-stend-worker'
CGROUPS = '/sys/fs/cgroup/system.slice'      # у системного юнита systemd своя папка cgroup, читается всеми; процессов мост не запускает
STALE_RU = 'Мост кадров не отвечает'
STALE_EN = 'Frame bridge is not responding'


class Skip(Exception):
    """Файл пропущен: причина — понятная строка для журнала."""


def london_day(ts: float) -> str:
    import zoneinfo
    return datetime.datetime.fromtimestamp(ts, zoneinfo.ZoneInfo('Europe/London')).strftime('%Y-%m-%d')


def count_variants(data: dict) -> int:
    """Сколько кадров (вариантов тура) закажет служба: варианты комнат, где фото можно (`photo_ok`) — то же правило, что у `render_tour.eligible_snaps`, без сборки снимков (верхняя оценка)."""
    rooms = {str(r.get('id')) for r in (data.get('apartment_rooms') or []) if isinstance(r, dict) and r.get('photo_ok') is True}
    return sum(1 for v in data.get('variants') or [] if isinstance(v, dict) and v.get('id') and str(v.get('room_id') or 'living') in rooms)


def read_small(path: str, limit: int) -> bytes:
    """Прочитать обычный файл не больше `limit` байт; ссылки и особые файлы не открываем."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except PermissionError:
        raise Skip('нет прав на чтение (ACL pakar не выдан или у файла права 600 без группы)') from None
    except FileNotFoundError:
        raise Skip('файл исчез') from None
    except OSError as e:
        raise Skip(f'не открывается (errno {e.errno})') from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise Skip('не обычный файл')
        if st.st_size > limit:
            raise Skip(f'файл больше {limit // 1024} КБ')
        data = os.read(fd, limit + 1)
        if len(data) > limit:
            raise Skip(f'файл больше {limit // 1024} КБ')
        return data
    except OSError as e:
        raise Skip(f'не читается (errno {e.errno})') from None
    finally:
        os.close(fd)


def _s(v, n: int) -> str:
    return v[:n] if isinstance(v, str) else ''


def clean_status(raw: bytes) -> dict:
    """Статус воркера → только нужное: {'rooms': {комната: {'variants': [...], 'refused': {'code','ru','en'}?}}}. Не по форме — Skip."""
    try:
        d = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise Skip('битый JSON') from None
    if not isinstance(d, dict) or not isinstance(d.get('rooms'), dict):
        raise Skip('нет объекта rooms')
    rooms = {}
    for name in sorted(d['rooms'])[:MAX_ROOMS]:
        e = d['rooms'][name]
        if not isinstance(name, str) or not name or not isinstance(e, dict):
            continue
        item = {'variants': [_s(v, 80) for v in (e.get('variants') or [])[:MAX_VARIANTS] if isinstance(v, str)] if isinstance(e.get('variants'), list) else []}
        ref = e.get('refused')
        if isinstance(ref, dict):
            item['refused'] = {'code': _s(ref.get('code'), 40), 'ru': _s(ref.get('ru'), 240), 'en': _s(ref.get('en'), 240)}
        rooms[name[:40]] = item
    return {'rooms': rooms}


def mark_stale(pub: dict, order_age: float, prev_ts, prev_stale: bool, now: float) -> dict:
    """«Мост кадров не отвечает»: только комнаты `waiting`; `ready` и `refused` не трогаются, `state` не меняется.
    Условие: заказ ждёт > 30 мин И (прошлая запись моста старше 30 мин / её нет — мост стоял — ИЛИ метка уже стояла и комната всё ещё ждёт)."""
    if order_age <= STALE_S or not (prev_ts is None or now - prev_ts > STALE_S or prev_stale):
        return pub
    rooms = []
    for r in pub.get('rooms') or []:
        if r.get('state') == 'waiting':
            r = dict(r, bridge_stale=True)
            if not r.get('code'):
                r.update(code='bridge_stale', ru=STALE_RU, en=STALE_EN)
        rooms.append(r)
    return dict(pub, rooms=rooms)


def unit_active(unit: str, cgroup_root: str = CGROUPS) -> bool | None:
    """Жив ли юнит стенда — без запуска процессов: читаем `cgroup.events` юнита (`populated 1` — в нём есть живые процессы).
    True — работает; False — юнита нет (папки cgroup нет) или процессов нет; None — спросить не вышло (нет прав и т. п.): считаем «жив», мост не выходит зря."""
    if not re.match(r'^[A-Za-z0-9_.@-]+$', unit):
        return None
    name = unit if unit.endswith('.service') else unit + '.service'
    try:
        with open(os.path.join(cgroup_root, name, 'cgroup.events'), encoding='ascii') as f:
            return any(line.split() == ['populated', '1'] for line in f.read(512).splitlines())
    except (FileNotFoundError, NotADirectoryError):
        return False
    except (OSError, UnicodeDecodeError):
        return None


def make_peeker(render_dir: str, worker_dir: str, env=os.environ):
    """«Только посмотреть» (`TourWarmer.peek`): версии кадров — как у службы, кэш кадров — только чтение, очереди и машины нет."""
    import render_exec as RX
    import render_jobs as RJ
    versions = RX.render_version(env.get('RENDER_BLENDER') or os.path.expanduser('~/opt/blender-5.3.0-linux-x64/blender'))
    store = RJ.RenderStore(os.devnull, render_dir)
    return RT.TourWarmer(SimpleNamespace(store=store), None, versions, None, None, spool=worker_dir, log=lambda *_a, **_k: None)


class Bridge:
    def __init__(self, worker_dir=WORKER_DIR, status_dir=STATUS_DIR, log_dir=LOG_DIR, peeker=None, now=time.time, spool_dir=SPOOL, switch=None):
        self.worker_dir, self.status_dir, self.log_dir, self.tw, self.now = worker_dir, status_dir, log_dir, peeker, now
        self.spool_dir = spool_dir
        self.switch = switch or os.path.join(log_dir, 'vklyuchen')      # файл-выключатель заказов: нет файла — заказы не переносятся
        self.said: set = set()          # (ключ, причина) — одну и ту же причину по одному файлу пишем один раз
        self.last: dict = {}            # номер → (ответ без bridge_ts, когда записан)
        self.peeked: dict = {}          # номер → имя данных версии, по которым считаны ключи
        self.seen: dict = {}            # номер → (bridge_ts, была ли метка) прошлой записи: из файла на диске при первом проходе, дальше — наша
        self.waitlog: dict = {}         # номер → когда в последний раз писали «заказ ждёт > 30 мин»

    # ——— журнал
    def log(self, msg: str, name: str = 'most.log') -> None:
        line = f'{time.strftime("%F %T", time.localtime(self.now()))} {msg}\n'
        try:
            os.makedirs(self.log_dir, exist_ok=True)
            with open(os.path.join(self.log_dir, name), 'a', encoding='utf-8') as f:
                f.write(line)
        except OSError:
            sys.stderr.write(line)

    def say_once(self, key: str, reason: str, name: str = 'most.log') -> None:
        if (key, reason) not in self.said:
            self.said.add((key, reason))
            self.log(f'{key}: {reason}', name)

    # ——— один проход
    def step(self) -> int:
        """→ сколько файлов статуса записано."""
        try:
            names = sorted(os.listdir(self.worker_dir))
        except OSError as e:
            self.say_once('папка воркера', f'не читается ({type(e).__name__}) — ACL шага 3 не выдан или стенд не поднят')
            return 0
        wrote = 0
        bundles: dict = {}
        for n in names:
            m = BUNDLE_RE.match(n)
            if m and (m.group(1) not in bundles or int(m.group(2)) > bundles[m.group(1)][0]):
                bundles[m.group(1)] = (int(m.group(2)), n)
        for n in names:
            if not n.endswith(SUFFIX):
                continue
            jid = n[:-len(SUFFIX)]
            if not TOKEN_RE.match(jid):
                self.say_once('имя файла', 'не номер тура — пропуск')
                continue
            tag = f'тур {jid[:6]}'
            try:
                st = clean_status(read_small(os.path.join(self.worker_dir, n), MAX_STATUS_BYTES))
            except Skip as e:
                self.say_once(tag, f'статус пропущен: {e}')
                continue
            self.peek(jid, tag, bundles.get(jid))
            try:
                pub = self.tw.status_of(jid, st) if self.tw else RT.status_public(st)
            except Exception as e:  # noqa: BLE001
                self.say_once(tag, f'«готово N» не посчитано ({type(e).__name__}) — пишу без кадров')
                pub = RT.status_public(st)
            pub = self.stale_check(jid, tag, pub, os.path.join(self.worker_dir, n))
            core = json.dumps(pub, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            last = self.last.get(jid)
            if last and last[0] == core and self.now() - last[1] < REWRITE_S:
                continue
            body = json.dumps(dict(pub, bridge_ts=int(self.now())), ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            try:
                self.write_atomic(jid, body)
            except OSError as e:
                self.say_once(tag, f'файл статуса не записан ({type(e).__name__}) — ACL шага 3 на kadry-status?')
                continue
            changed = not last or last[0] != core
            self.last[jid] = (core, self.now())
            self.seen[jid] = (int(self.now()), any(r.get('bridge_stale') for r in pub.get('rooms') or []))
            wrote += 1
            if changed:
                self.log(f'{tag}: комнат {pub["total"]}, готово {pub["ready"]}')
        self.orders(names)
        return wrote

    def prev_write(self, jid: str) -> tuple:
        """(bridge_ts, была ли метка) записи, что уже лежит у Caddy; нет файла или не по форме — (None, False)."""
        if jid in self.seen:
            return self.seen[jid]
        res = (None, False)
        try:
            d = json.loads(read_small(os.path.join(self.status_dir, f'{jid}.json'), MAX_STATUS_BYTES).decode('utf-8'))
            ts = d.get('bridge_ts') if isinstance(d, dict) else None
            if isinstance(ts, int) and not isinstance(ts, bool):
                res = (ts, any(isinstance(r, dict) and r.get('bridge_stale') is True for r in d.get('rooms') or []))
        except (Skip, ValueError, UnicodeDecodeError, AttributeError):
            pass
        self.seen[jid] = res
        return res

    def stale_check(self, jid: str, tag: str, pub: dict, path: str) -> dict:
        """Возраст заказа — по времени файла статуса воркера; метка «мост не отвечает» — `mark_stale`; в журнал — «заказ ждёт > 30 мин» не чаще раза в 30 мин на тур."""
        if not any(r.get('state') == 'waiting' for r in pub.get('rooms') or []):
            return pub
        try:
            age = self.now() - os.stat(path).st_mtime
        except OSError:
            return pub
        if age > STALE_S and self.now() - self.waitlog.get(jid, 0) >= STALE_S:
            self.waitlog[jid] = self.now()
            self.log(f'{tag}: заказ ждёт > 30 мин (уже {int(age // 60)} мин)')
        ts, flagged = self.prev_write(jid)
        return mark_stale(pub, age, ts, flagged, self.now())

    # ——— этап 2: заказ (только с выключателем)
    def orders(self, names: list) -> int:
        """Перенос заказов воркера в спул службы кадров. → сколько принято. Нет файла-выключателя — ничего не берём."""
        if not os.path.exists(self.switch):
            return 0
        taken = 0
        for n in names:
            if not n.endswith(REQ_SUFFIX):
                continue
            jid = n[:-len(REQ_SUFFIX)]
            tag = f'тур {jid[:6]}'
            if not TOKEN_RE.match(jid):
                self.say_once('имя запроса', 'не номер тура — пропуск', 'zakazy.log')
                continue
            c = self.load_counter()
            try:
                req = self.read_req(jid, n)
                if f'{jid}:{req["bundle"]}' in c['done']:
                    continue                                           # этот заказ уже решён (принят или отклонён) — данные не перечитываем
                bundle, count = self.read_bundle(jid, req)
            except Skip as e:
                self.say_once(tag, f'заказ пропущен: {e}', 'zakazy.log')
                continue
            key = f'{jid}:{req["bundle"]}'
            now = self.now()
            if now - float(c['last_order_ts']) < ORDER_GAP_S:
                self.say_once(tag, f'заказ ждёт: не чаще 1 в {ORDER_GAP_S // 60} мин (последний {int(now - float(c["last_order_ts"]))} с назад)', 'zakazy.log')
                continue
            allow = min(count, DAY_FRAMES - int(c['frames']))
            if allow <= 0:
                c['done'][key] = 'потолок'
                self.save_counter(c)
                self.log(f'{tag}: заказ отклонён — потолок {DAY_FRAMES} кадров в сутки (уже {c["frames"]})', 'zakazy.log')
                continue
            c['frames'] = int(c['frames']) + allow
            c['last_order_ts'] = now
            c['done'][key] = f'принят {allow}'
            if not self.save_counter(c):
                self.say_once(tag, 'счётчик не записан — заказ не переношу', 'zakazy.log')
                continue
            try:
                self.copy_order(jid, req, bundle, allow)
            except OSError as e:
                self.log(f'{tag}: копирование в спул не вышло ({type(e).__name__}), потолок уже списан', 'zakazy.log')
                continue
            taken += 1
            self.log(f'{tag}: заказ принят — кадров {allow} из {count}, за сутки {c["frames"]}/{DAY_FRAMES}', 'zakazy.log')
        return taken

    def read_req(self, jid: str, name: str) -> dict:
        """Запрос воркера: только поля jid/tag/bundle/ts, номер совпадает с именем файла, имя данных — `<номер>.<мс>.bundle.json` этого же тура."""
        raw = read_small(os.path.join(self.worker_dir, name), MAX_REQ_BYTES)
        try:
            req = json.loads(raw.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            raise Skip('запрос — битый JSON') from None
        if not isinstance(req, dict) or not set(req) <= REQ_FIELDS or not {'jid', 'bundle'} <= set(req):
            raise Skip('в запросе не те поля')
        m = BUNDLE_RE.match(str(req['bundle']))
        ts = req.get('ts', 0)
        if req['jid'] != jid or not m or m.group(1) != jid or not isinstance(req.get('tag', ''), str) or isinstance(ts, bool) or not isinstance(ts, int):
            raise Skip('запрос не по формату (номер, имя данных, tag, ts)')
        return req

    def read_bundle(self, jid: str, req: dict) -> tuple:
        """Данные версии (≤ 3 МБ, JSON-объект с variants) → (байты, число кадров, которые закажет служба)."""
        bundle = read_small(os.path.join(self.worker_dir, req['bundle']), MAX_BUNDLE_BYTES)
        try:
            data = json.loads(bundle.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            raise Skip('данные версии — битый JSON') from None
        if not isinstance(data, dict) or not isinstance(data.get('variants'), list):
            raise Skip('данные версии не по форме')
        count = count_variants(data)
        if count <= 0:
            raise Skip('в данных нет вариантов комнат с фото')
        return bundle, count

    def copy_order(self, jid: str, req: dict, bundle: bytes, allow: int) -> None:
        os.makedirs(self.spool_dir, exist_ok=True)
        self.put_atomic(os.path.join(self.spool_dir, req['bundle']), bundle)
        out = {'jid': jid, 'tag': req.get('tag', '')[:40], 'bundle': req['bundle'], 'ts': round(self.now()), 'limit': allow}
        self.put_atomic(os.path.join(self.spool_dir, f'{jid}{REQ_SUFFIX}'), json.dumps(out).encode('utf-8'))

    @staticmethod
    def put_atomic(path: str, body: bytes) -> None:
        tmp = os.path.join(os.path.dirname(path), f'.{os.path.basename(path)}.{os.getpid()}.tmp')
        with open(tmp, 'wb') as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)

    # ——— счётчик заказов (файл в журнале моста)
    def counter_path(self) -> str:
        return os.path.join(self.log_dir, 'schetchik.json')

    def load_counter(self) -> dict:
        day = london_day(self.now())
        try:
            c = json.load(open(self.counter_path(), encoding='utf-8'))
            c = c if isinstance(c, dict) else {}
        except (OSError, ValueError):
            c = {}
        done = c.get('done') if isinstance(c.get('done'), dict) else {}
        same = c.get('day') == day
        return {'day': day, 'frames': int(c.get('frames') or 0) if same else 0, 'last_order_ts': float(c.get('last_order_ts') or 0), 'done': done}

    def save_counter(self, c: dict) -> bool:
        c['done'] = dict(list(c['done'].items())[-LEDGER_KEEP:])
        try:
            os.makedirs(self.log_dir, exist_ok=True)
            self.put_atomic(self.counter_path(), json.dumps(c, ensure_ascii=False).encode('utf-8'))
            return True
        except OSError:
            return False

    def peek(self, jid: str, tag: str, bundle) -> None:
        """Ключи кадров по свежей версии данных — один раз на версию."""
        if not self.tw or not bundle or self.peeked.get(jid) == bundle[1]:
            return
        path = os.path.join(self.worker_dir, bundle[1])
        try:
            read_small(path, MAX_BUNDLE_BYTES)               # только проверка размера и прав: разбирает файл `peek`
            r = self.tw.peek(jid, path, PEEK_LIMIT)
        except Skip as e:
            self.say_once(tag, f'данные версии пропущены: {e}')
            return
        except Exception as e:  # noqa: BLE001
            self.say_once(tag, f'данные версии не разобраны ({type(e).__name__})')
            return
        self.peeked[jid] = bundle[1]
        self.log(f'{tag}: версия данных разобрана — вариантов {r.get("variants")}, кадров в кэше {r.get("have")}')

    def write_atomic(self, jid: str, body: bytes) -> None:
        tmp = os.path.join(self.status_dir, f'.{jid}.{os.getpid()}.tmp')
        with open(tmp, 'wb') as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)                                  # Caddy в контейнере читает под другим uid
        try:
            os.replace(tmp, os.path.join(self.status_dir, f'{jid}.json'))
        except OSError:
            try:
                os.unlink(tmp)                                # сбой переименования: свой временный файл убираем, старый статус цел
            except OSError:
                pass
            raise

    def run(self, minutes, every: float, sleep=time.sleep, alive=None) -> None:
        """`minutes` — предел по таймеру (None — без предела, только вместе со стендом); `alive()` — True/False/None: жив ли стенд (воркер);
        ALIVE_FAILS проверок подряд «нет» — выход. Не active уже на старте — выход сразу и молча (стенд стоит, мост не нужен)."""
        t0 = self.now()
        end = None if minutes is None else t0 + minutes * 60
        if alive is not None and alive() is False:
            return
        self.log(f'мост запущен {"вместе со стендом" if alive else "на " + format(minutes, "g") + " мин"}, проход каждые {every:g} с')
        fails, next_check = 0, t0 + ALIVE_EVERY_S
        while end is None or self.now() < end:
            self.step()
            sleep(every)
            if alive is not None and self.now() >= next_check:
                next_check = self.now() + ALIVE_EVERY_S
                fails = fails + 1 if alive() is False else 0
                if fails >= ALIVE_FAILS:
                    self.log('стенд остановлен (воркер не active) — мост завершён')
                    return
        self.log('время вышло — мост завершён')


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--minutes', type=float, default=None, help='предел по таймеру, мин (без --so-stendom по умолчанию 240)')
    ap.add_argument('--so-stendom', nargs='?', const=STEND_UNIT, default=None, metavar='ЮНИТ',
                    help=f'жить, пока в юните стенда есть процессы (cgroup.events: populated 1) (по умолчанию {STEND_UNIT}); не active при запуске — выйти сразу')
    ap.add_argument('--every', type=float, default=5)
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--worker-dir', default=WORKER_DIR)
    ap.add_argument('--status-dir', default=STATUS_DIR)
    ap.add_argument('--log-dir', default=LOG_DIR)
    ap.add_argument('--spool', default=SPOOL, help='настоящий спул службы кадров (только этап 2, с выключателем)')
    ap.add_argument('--switch', default='', help='файл-выключатель заказов (по умолчанию <журнал>/vklyuchen)')
    ap.add_argument('--render-dir', default=os.environ.get('RENDER_DIR') or os.path.expanduser('~/scout-scenes/render-cycles'))
    a = ap.parse_args(argv)
    if a.so_stendom and not a.once and unit_active(a.so_stendom) is False:
        return 0                                  # стенд стоит (ночное окно 01:05–05:15): тихо выходим, ничего не импортируя и не трогая; поднимет таймер
    peeker = None
    b = Bridge(a.worker_dir, a.status_dir, a.log_dir, spool_dir=a.spool, switch=a.switch or None)
    try:
        peeker = make_peeker(a.render_dir, a.worker_dir)
    except Exception as e:  # noqa: BLE001
        b.log(f'«готово N» недоступно ({type(e).__name__}) — статус пойдёт без кадров')
    b.tw = peeker
    if a.once:
        print(f'записано файлов: {b.step()}')
        return 0
    minutes = a.minutes if a.minutes is not None else (None if a.so_stendom else 240)
    b.run(minutes, a.every, alive=(lambda: unit_active(a.so_stendom)) if a.so_stendom else None)
    return 0


if __name__ == '__main__':
    sys.exit(main())
