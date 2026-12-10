#!/usr/bin/env python3
"""ЖИВОСТЬ ФОТО ТОВАРА — контракт подбора (решение владельца 26.08: «товар без фото не должен
участвовать; пересчитывать надо на этапе сетов»).

Фид отдаёт ссылки на CDN Гдеслона, и заметная часть мертва (404): в банке появлялись позиции,
которые в витрине выглядят пустой карточкой. Поэтому «фото живое» — такое же условие подбора,
как конверт слота: проверяется ОДИН РАЗ и кэшируется (`img-alive.json`, TTL 14 дней), а сборка,
лечение и починка банка спрашивают кэш.

  img_alive.py --scan            # фото банка sets3.json (быстро, ~600 ссылок)
  img_alive.py --pool            # фото ВСЕГО пула подбора, с бюджетом времени (по умолчанию 25 мин)
  img_alive.py --all             # фото всех товаров каталога (~32 тыс., ≈45 мин при 16 потоках)
  img_alive.py --stats           # что в кэше
  img_alive.py --sync-db         # вердикты кэша → products.photo_alive (единственный писатель, conv-05)
  img_alive.py --rooms [--minutes N]   # фото товаров комнат (room_catalog) → room_catalog.photo_alive (T-20261106-84)

Обход идёт от САМЫХ ДАВНО НЕ ПРОВЕРЕННЫХ: если бюджет времени кончился, завтрашний прогон
продолжит с того места, и за 2–3 дня пул обходится целиком даже при жёстком лимите.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mesh_photo as MP  # noqa: E402 — ОДНО выражение показываемого адреса фото (HD, иначе image_url)

CACHE = os.path.join(HERE, 'img-alive.json')
TTL_DAYS = 14
_MEM: dict | None = None


def _load() -> dict:
    global _MEM
    if _MEM is None:
        try:
            _MEM = json.load(open(CACHE, encoding='utf-8'))
        except Exception:
            _MEM = {}
    return _MEM


def _save() -> None:
    if _MEM is not None:
        json.dump(_MEM, open(CACHE, 'w', encoding='utf-8'), ensure_ascii=False)


_MAGIC = (b'\xff\xd8\xff', b'\x89PNG', b'GIF8', b'RIFF', b'<svg', b'\x00\x00\x00 ftypavif')
# 3 (29.08): проба стала трёхзначной — «не смог проверить» больше не равно «мертво».
# Подъём версии обязателен: он заставляет перепроверить 12 632 записи, из которых, по замеру
# на 150 ссылках, ~81% были ложными приговорами от троттлинга CDN.
# 4 (13.10, conv-05): обход `sweep` писал `bool(None)` = False — каждый сбой CDN (502, троттлинг) становился
# приговором на 14 дней. Выборка 13.10: из 15 «мёртвых» живы 5, ещё 10 — «не смог проверить», ни одного 404.
# 13 763 таких записи v3 — отсюда, вероятно, и индекс кандидатов лечения в 468 товаров. Подъём версии
# возвращает их в «не проверено» (не блокирует), обход перепроверит.
PROBE_V = 4          # версия проверки: записи старой версии перепроверяются


def _probe(url: str):
    """Живо ли изображение → True / False / **None**.

    ОДНОГО HEAD НЕДОСТАТОЧНО (разбор Codex 26.08): часть CDN отвечает 403/405 на HEAD и 200 на
    GET (ложные «мёртвые»), а часть отдаёт 200 с HTML-заглушкой вместо картинки (ложные «живые»).
    Поэтому: HEAD ради дешёвого положительного ответа с картинкой, иначе — GET первых байт и
    проверка сигнатуры файла.

    **None = «не смог проверить», и это НЕ «мертво» (поймано 29.08).** Прежняя версия возвращала
    False на любом исключении: таймаут, обрыв, троттлинг CDN. При ночном обходе `imgng.gdeslon.ru`
    режет темп — и живые товары получали приговор на 14 дней. Перепроверка 150 «мёртвых» ссылок
    в спокойном режиме: живы 122 из 150, то есть 81% вердиктов были ложными. А `_slot_ok`
    спрашивает `alive_now`, значит живой товар молча выбрасывался из сетов.

    Приговор выносим ТОЛЬКО по явному ответу сервера: 404/410 (нет ресурса) или 200 с содержимым,
    не похожим на картинку. Всё остальное — «не знаю», и в кэш это не пишется.
    """
    full = ('https:' + url) if url.startswith('//') else url
    hdr = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://remont-lab.online/'}
    gone = False
    try:
        req = urllib.request.Request(full, method='HEAD', headers=hdr)
        with urllib.request.urlopen(req, timeout=12) as f:
            ct = (f.headers.get('Content-Type') or '').lower()
            ln = int(f.headers.get('Content-Length') or 0)
            if 200 <= f.status < 300 and ct.startswith('image/') and ln != 0:
                return True
    except urllib.error.HTTPError as e:
        gone = e.code in (404, 410)          # ресурса нет — это ответ, а не сбой
    except Exception:
        pass                                 # сеть/таймаут — решать по добору
    try:                                     # добор: первые байты и сигнатура файла
        req = urllib.request.Request(full, headers=dict(hdr, Range='bytes=0-2047'))
        with urllib.request.urlopen(req, timeout=15) as f:
            if not (200 <= f.status < 300):
                return None
            head = f.read(2048)
        if not head:
            return None
        return bool(head[:4] in [m[:4] for m in _MAGIC]
                    or any(head.startswith(m) for m in _MAGIC))
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            return False                     # подтверждённо мертво
        return False if gone else None       # 403/429/5xx — троттлинг, а не приговор
    except Exception:
        return False if gone else None       # таймаут/обрыв — «не знаю»


def alive(url: str | None, unknown: bool = True) -> bool:
    """Живо ли фото. `unknown=True` — непроверенное считаем живым (не блокируем сборку до скана);
    после `--scan` кэш заполнен, и решение становится настоящим."""
    if not url:
        return False
    rec = _load().get(url)
    if not rec:
        return unknown
    if time.time() - rec.get('ts', 0) > TTL_DAYS * 86400 or rec.get('v', 1) < PROBE_V:
        return unknown
    return bool(rec.get('ok'))


def alive_now(url: str | None) -> bool:
    """Строгая проверка: непроверенное фото ПРОВЕРЯЕМ СРАЗУ и кладём в кэш. Нужна там, где
    выбирается ЗАМЕНА (26.08): с мягким `unknown=True` починка ставила товар с непроверенной
    ссылкой, следующий скан объявлял её мёртвой, и банк сходился к живым фото за 6+ раундов."""
    if not url:
        return False
    mem = _load()
    rec = mem.get(url)
    if rec and rec.get('v', 1) >= PROBE_V and time.time() - rec.get('ts', 0) <= TTL_DAYS * 86400:
        return bool(rec.get('ok'))
    ok = _probe(url)
    if ok is None:
        # Не смогли проверить — вердикт не выносим и в кэш не пишем: иначе троттлинг CDN
        # похоронит живой товар на 14 дней. До выяснения считаем живым, как и непроверенное.
        return True
    mem[url] = {'ok': bool(ok), 'ts': int(time.time()), 'v': PROBE_V}
    _save()
    return bool(ok)


def scan(urls: list[str], workers: int = 8) -> tuple[int, int]:
    mem = _load()
    force = '--force' in sys.argv          # ежедневный прогон банка: TTL не ждём
    todo = [u for u in dict.fromkeys(urls)
            if u and (force or u not in mem or time.time() - mem[u].get('ts', 0) > TTL_DAYS * 86400
                      or mem[u].get('v', 1) < PROBE_V)]
    if todo:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            unknown = 0
            for u, ok in zip(todo, ex.map(_probe, todo)):
                if ok is None:               # не проверилось — оставляем как было, не хороним
                    unknown += 1
                    continue
                mem[u] = {'ok': bool(ok), 'ts': int(time.time()), 'v': PROBE_V}
            if unknown:
                print(f'не удалось проверить: {unknown} ссылок (вердикт не вынесен)', flush=True)
        _save()
    uniq = list(dict.fromkeys(u for u in urls if u))
    ok = sum(1 for u in uniq if mem.get(u, {}).get('ok'))
    return ok, len(uniq)


def _verdict_rows() -> list:
    """Строки COPY «адрес \\t t|f \\t ts» — вердикты кэша текущей версии проверки не старше TTL (общее правило товаров
    гостиной и комнат)."""
    now = time.time()
    return [f"{u}\t{'t' if r.get('ok') else 'f'}\t{int(r.get('ts', 0))}" for u, r in _load().items()
            if u and '\t' not in u and '\n' not in u and r.get('v', 1) >= PROBE_V and now - r.get('ts', 0) <= TTL_DAYS * 86400]


def sync_db() -> dict:
    """ЕДИНСТВЕННЫЙ ПИСАТЕЛЬ `products.photo_alive` (план conv-05, ADR-0261): вердикт из кэша проверок.

    АДРЕС — тот, что показывает витрина (`mesh_photo.photo_sql`: HD, иначе `image_url`). До 10.12 судили по `image_url`:
    у «Твоего дома» CDN фида умер, а новые живые HD-фото 6,5 тыс. товаров оставались «мёртвыми» (T-20261210).

    Вердикт — только у записей текущей версии проверки и не старше TTL; остальное — NULL («не проверяли»),
    как и у `alive(unknown=True)`: старые записи версии 2 на 81 % были ложными приговорами троттлинга."""
    import subprocess as _sp
    rows = _verdict_rows()
    shown = MP.photo_sql('p')
    sql = ("create temp table pa (url text primary key, ok boolean, ts bigint);\n"
           "copy pa from stdin;\n" + ''.join(r + '\n' for r in rows) + "\\.\n"
           "update products p set photo_alive = null, photo_alive_at = null where p.photo_alive is not null "
           f"and not exists (select 1 from pa where pa.url = {shown});\n"
           "update products p set photo_alive = pa.ok, photo_alive_at = to_timestamp(pa.ts) from pa "
           f"where pa.url = {shown} and (p.photo_alive is distinct from pa.ok or p.photo_alive_at is distinct from to_timestamp(pa.ts));\n"
           "select coalesce(photo_alive::text,'null'), count(*) from products where in_stock group by 1;\n")
    psql = ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab', '-q', '-v',
            'ON_ERROR_STOP=1', '-t', '-A', '-F', '|']
    r = _sp.run(psql, input=sql, capture_output=True, text=True)
    if r.returncode != 0:
        print(f'фото → база: ОШИБКА {r.stderr[:300]}', flush=True)
        return {}
    stats = dict(ln.split('|', 1) for ln in r.stdout.split() if '|' in ln)
    print(f"фото → база (товары в наличии): живых {stats.get('true', 0)}, мёртвых {stats.get('false', 0)}, "
          f"не проверено {stats.get('null', 0)}; вердиктов в кэше {len(rows)}", flush=True)
    return stats


# ------------------------------------------------------------------ товары комнат (room_catalog: спальня, прихожая; T-20261106-84)
# ЗАЧЕМ. Ленты и подбор комнат брали фото как живое по умолчанию: мёртвая ссылка CDN давала пустую карточку в «Спальне».
# Правило то же, что у гостиной: та же проверка `_probe`, тот же кэш и TTL, вердикт в ОДНО поле `room_catalog.photo_alive`
# (миграция `017-room-photo-alive.sql`), NULL = «не проверяли» = показываем. Писатель поля — только `sync_rooms_db`; показ читает его через
# `room_catalog.PHOTO_OK_SQL` (в `shown_where` обеих комнат), ленты — через `dead_room_photos`.
# АДРЕС — показываемый: HD, иначе обычный; пустая строка = нет адреса. Выражение одно на товары и комнаты — `mesh_photo.photo_sql`.
ROOM_URL_SQL = MP.photo_sql(None)
ROOM_URL_R = MP.photo_sql('r')


def _psql(sql: str):
    import subprocess as _sp
    return _sp.run(['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab', '-q', '-v',
                    'ON_ERROR_STOP=1', '-t', '-A', '-F', '|'], input=sql, capture_output=True, text=True)


def _room_urls() -> list:
    """Адреса фото всех товаров комнат, кроме давно пропавших из фида (`missing_runs` < 3: показ прячет с 1, но товар
    может вернуться завтра — вердикт пусть будет готов)."""
    r = _psql(f"select distinct {ROOM_URL_SQL} from room_catalog where {ROOM_URL_SQL} is not null and missing_runs < 3;\n")
    if r.returncode != 0:
        raise RuntimeError(f'адреса фото комнат: {r.stderr[:300]}')
    return [u.strip() for u in r.stdout.splitlines() if u.strip()]


def sync_rooms_db() -> dict:
    """ЕДИНСТВЕННЫЙ ПИСАТЕЛЬ `room_catalog.photo_alive` — то же правило, что `sync_db` для `products`: вердикт текущей версии
    проверки не старше TTL, остальное — NULL. → {(комната, 'true'|'false'|'null'): число} показываемых строк."""
    rows = _verdict_rows()
    sql = ("create temp table pa (url text primary key, ok boolean, ts bigint);\n"
           "copy pa from stdin;\n" + ''.join(r + '\n' for r in rows) + "\\.\n"
           f"update room_catalog r set photo_alive = null, photo_alive_at = null where r.photo_alive is not null "
           f"and not exists (select 1 from pa where pa.url = {ROOM_URL_R});\n"
           f"update room_catalog r set photo_alive = pa.ok, photo_alive_at = to_timestamp(pa.ts) from pa "
           f"where pa.url = {ROOM_URL_R} "
           "and (r.photo_alive is distinct from pa.ok or r.photo_alive_at is distinct from to_timestamp(pa.ts));\n"
           "select room, coalesce(photo_alive::text,'null'), count(*) from room_catalog "
           "where price_rub is not null and missing_runs < 1 group by 1, 2;\n")
    r = _psql(sql)
    if r.returncode != 0:
        raise RuntimeError(f'фото комнат → база: {r.stderr[:300]}')
    stats = {}
    for ln in r.stdout.split():
        p = ln.split('|')
        if len(p) == 3:
            stats[(p[0], p[1])] = int(p[2])
    for room in sorted({k[0] for k in stats}):
        print(f"фото комнат → база ({room}, в показе): живых {stats.get((room, 'true'), 0)}, мёртвых "
              f"{stats.get((room, 'false'), 0)}, не проверено {stats.get((room, 'null'), 0)}", flush=True)
    return stats


def dead_room_photos() -> set:
    """Мёртвые адреса фото для лент замен комнат (в ленте и товары комнат, и декор гостиной): показываемый адрес строк с
    `photo_alive = false` и всякий адрес с вердиктом «мёртв» в кэше проверок — банк хранит адрес, записанный при сборке,
    и он бывает мёртв у товара с живым новым фото. Своих проверок здесь нет."""
    r = _psql(f"select {ROOM_URL_SQL} from room_catalog where photo_alive = false and {ROOM_URL_SQL} is not null\n"
              f"union select {ROOM_URL_SQL} from products where photo_alive = false and {ROOM_URL_SQL} is not null;\n")
    if r.returncode != 0:
        raise RuntimeError(f'мёртвые фото комнат: {r.stderr[:300]}')
    cached = {x.split('\t')[0] for x in _verdict_rows() if x.split('\t')[1] == 'f'}
    return {u.strip() for u in r.stdout.splitlines() if u.strip()} | cached


def _cli_rooms() -> None:
    mins = float(sys.argv[sys.argv.index('--minutes') + 1]) if '--minutes' in sys.argv else 10.0
    done, live, known, total = sweep(_room_urls(), minutes=mins)
    print(f'фото комнат: всего {total}, проверено за прогон {done}, известно {known}, '
          f'живых {live} ({live * 100 // max(known, 1)}% от проверенных)', flush=True)
    sync_rooms_db()


def _bank_urls() -> list[str]:
    sets = json.load(open(os.path.join(HERE, 'sets3.json'), encoding='utf-8'))
    out = []
    for s in sets:
        for it in (s.get('items') or {}).values():
            if it.get('img'):
                out.append(it['img'])
    return out


def _shown_urls() -> list:
    """Показываемые адреса всех товаров в наличии — по ним `sync_db` и пишет вердикт."""
    shown = MP.photo_sql('p')
    r = _psql(f'select distinct {shown} from products p where p.in_stock and {shown} is not null;\n')
    if r.returncode != 0:
        raise RuntimeError(f'адреса фото товаров: {r.stderr[:300]}')
    return [u.strip() for u in r.stdout.splitlines() if u.strip()]


def _pool_urls(all_products: bool = False) -> list:
    """Ссылки на фото обхода: показываемые адреса товаров в наличии; без --all — ещё адреса пула подбора
    (`candidates-index.json`): они записаны при его сборке и могут отличаться от нынешних."""
    shown = _shown_urls()
    p = os.path.join(HERE, 'candidates-index.json')
    if all_products or not os.path.exists(p):
        return shown
    c = json.load(open(p, encoding='utf-8'))
    return [v['img'] for v in c['items'].values() if v.get('img')] + shown


def sweep(urls: list, minutes: float = 25.0, workers: int = 16) -> tuple:
    """Обойти ссылки от самых давно проверенных, уложившись в бюджет времени."""
    mem = _load()
    uniq = list(dict.fromkeys(u for u in urls if u))
    uniq.sort(key=lambda u: (mem.get(u, {}).get('v', 0) >= PROBE_V,
                             mem.get(u, {}).get('ts', 0)))       # непроверенные и старые — первыми
    deadline = time.time() + minutes * 60
    done = 0
    step = workers * 8
    for i in range(0, len(uniq), step):
        if time.time() > deadline:
            break
        batch = uniq[i:i + step]
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for u, ok in zip(batch, ex.map(_probe, batch)):
                if ok is None:
                    continue          # «не смог проверить» — не приговор и не запись (как в `alive_now`)
                mem[u] = {'ok': bool(ok), 'ts': int(time.time()), 'v': PROBE_V}
        done += len(batch)
        _save()
    live = sum(1 for u in uniq if mem.get(u, {}).get('ok'))
    known = sum(1 for u in uniq if u in mem and mem[u].get('v', 1) >= PROBE_V)
    return done, live, known, len(uniq)


def _cli_pool(all_products: bool) -> None:
    mins = 25.0
    if '--minutes' in sys.argv:
        mins = float(sys.argv[sys.argv.index('--minutes') + 1])
    urls = _pool_urls(all_products)
    done, live, known, total = sweep(urls, minutes=mins)
    scope = 'каталога' if all_products else 'пула подбора'
    print(f'фото {scope}: всего {total}, проверено за прогон {done}, известно {known}, '
          f'живых {live} ({live * 100 // max(known, 1)}% от проверенных)')


if __name__ == '__main__':
    if '--scan' in sys.argv:
        urls = _bank_urls()
        ok, tot = scan(urls)
        print(f'фото в банке: {tot} ссылок, живых {ok} ({100 * ok / max(tot, 1):.0f} %)')
        sync_db()
    elif '--pool' in sys.argv or '--all' in sys.argv:
        _cli_pool('--all' in sys.argv)
        sync_db()
    elif '--rooms' in sys.argv:
        _cli_rooms()
    elif '--sync-db' in sys.argv:
        sync_db()
    elif '--stats' in sys.argv:
        mem = _load()
        ok = sum(1 for v in mem.values() if v.get('ok'))
        print(f'кэш: {len(mem)} ссылок, живых {ok}, мёртвых {len(mem) - ok}')
    else:
        print(__doc__)
