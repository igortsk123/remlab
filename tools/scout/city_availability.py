#!/usr/bin/env python3
"""НАЛИЧИЕ ПО ГОРОДАМ (Z189, направление №7, Astra 28.12): «в наличии» — всегда «в наличии В ГОРОДЕ».

До Z189 города в базе не было вовсе: `products.in_stock` — «где-то по сети». Теперь наличие хранится по паре (товар, город):
`product_city_availability` (миграция `020-gorod-nalichie.sql`, применять — только по слову директора). Решение «подтверждено» — одна
чистая функция `decide`; отбор (`candidates.py` с городом), отчёт (`--report`) и тесты берут решение отсюда, второго места нет.

Правила (автокритерий Z189):
  • товар в двух городах с разным наличием → разные результаты (строка на пару товар×город);
  • нет строки для этого города (в т.ч. все старые карточки) → «город неизвестен», НЕ «в наличии»;
  • нет данных / нет времени свидетельства / свидетельство старше TTL → не подтверждено (неизвестное и просроченное ≠ подтверждено);
  • город присваивает ТОЛЬКО источник, у которого он записан в `feed-sources.json` (сегодня hoff → Москва); другим магазинам не распространять.

  python3 city_availability.py --report [город]   # чтение: сколько подтверждено и почему нет (таблицы нет — всё «город неизвестен»)
  python3 city_availability.py --feeds            # сухо: какие строки наличия дал бы фид hoff (без записи)
  SCOUT_PSQL_CONTAINER=<тестовый> python3 city_availability.py --apply-feeds   # запись строк в ТЕСТОВЫЙ контейнер (devdb не пишет)
  python3 city_availability.py --selftest
"""
import datetime as dt
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
RULES = os.path.join(HERE, 'rules', 'cities.json')
SOURCES = os.path.join(HERE, 'feed-sources.json')
PSQL = ['docker', 'exec', '-i', os.environ.get('SCOUT_PSQL_CONTAINER') or 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab', '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', '\x1f']

CITY_UNKNOWN = 'city_unknown'          # для этого города строки нет (старые карточки, чужие города)
CONFIRMED = 'confirmed'
BASES = ('page', 'feed')               # на чём держится свидетельство: страница магазина или свежий фид города


class CityTableMissing(RuntimeError):
    """Запросили отбор по городу, а таблицы нет: молча отдать «всё в наличии» нельзя — это и была бы ложь про город."""


def load_rules(path: str | None = None) -> dict:
    return json.load(open(path or RULES, encoding='utf-8'))


def known_city(city: str, rules: dict | None = None) -> str:
    """Ключ города из реестра; неизвестный → ValueError (в SQL уходят только ключи реестра)."""
    rules = rules or load_rules()
    c = (city or '').strip().lower()
    for key, v in rules['cities'].items():
        if c == key or c == v['name'].lower() or c in [a.lower() for a in v.get('aliases', [])]:
            return key
    raise ValueError(f'город «{city}» не в rules/cities.json: {sorted(rules["cities"])}')


def city_of_source(mid, sources: dict | None = None, rules: dict | None = None) -> str | None:
    """Город источника — только из `feed-sources.json` (поле region) и только известный реестру; иначе None («город неизвестен»)."""
    sources = load_sources() if sources is None else sources
    for s in sources.values():
        if int(s.get('mid', -1)) == int(mid) and s.get('region'):
            return known_city(s['region'], rules)
    return None


def load_sources(path: str | None = None) -> dict:
    return json.load(open(path or SOURCES, encoding='utf-8'))


def decide(row: dict | None, now: dt.datetime, ttl_hours: float) -> tuple[bool, str]:
    """(подтверждено?, причина). row: {state, basis, evidence_at(datetime, UTC)} или None — строки для города нет."""
    if row is None:
        return False, CITY_UNKNOWN
    st = row.get('state')
    if st == 'out_of_stock':
        return False, 'out_of_stock'
    if st != 'in_stock':
        return False, 'state_unknown'
    if row.get('basis') not in BASES:
        return False, 'no_basis'
    ev = row.get('evidence_at')
    if ev is None:
        return False, 'no_evidence'
    if (now - ev).total_seconds() > ttl_hours * 3600:
        return False, 'stale'
    return True, CONFIRMED


def _run(sql: str) -> list[list[str]]:
    r = subprocess.run(PSQL, input='begin read only;\n' + sql + '\ncommit;', capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[:300])
    return [ln.split('\x1f') for ln in r.stdout.strip().split('\n') if ln and ln not in ('BEGIN', 'COMMIT')]


def table_exists(db=_run) -> bool:
    out = db("select to_regclass('public.product_city_availability') is not null;")
    return bool(out) and out[0][0] == 't'


def rows_for_city(city: str, db=_run, rules: dict | None = None) -> dict[str, dict]:
    """sku → строка наличия в городе. Только чтение."""
    out = db("select shop_mid||':'||external_id, state, basis, to_char(evidence_at at time zone 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS'), 'e' "
             f"from product_city_availability where city = '{known_city(city, rules)}';")
    res = {}
    for r in out:
        if len(r) != 5:
            continue
        res[r[0]] = {'state': r[1] or None, 'basis': r[2] or None,
                     'evidence_at': dt.datetime.fromisoformat(r[3]).replace(tzinfo=dt.timezone.utc) if r[3] else None}
    return res


def confirmed_skus(city: str, now: dt.datetime | None = None, db=_run, rules: dict | None = None) -> tuple[set, dict]:
    """(множество sku, подтверждённых в городе; счётчик причин по строкам города). Таблицы нет → CityTableMissing."""
    rules = rules or load_rules()
    city = known_city(city, rules)
    if not table_exists(db):
        raise CityTableMissing('product_city_availability нет: миграция 020-gorod-nalichie.sql не применена — наличие по городу не доказать')
    now = now or dt.datetime.now(dt.timezone.utc)
    ok, why = set(), {}
    for sku, row in rows_for_city(city, db, rules).items():
        good, reason = decide(row, now, rules['evidence_ttl_hours'])
        why[reason] = why.get(reason, 0) + 1
        if good:
            ok.add(sku)
    return ok, why


def rows_from_offers(offers: list, evidence_at: dt.datetime, sources: dict | None = None, rules: dict | None = None) -> list[dict]:
    """Строки наличия по городу из разобранного фида: только офферы источников с городом; остальным города не присваиваем."""
    out = []
    for o in offers:
        if not o.get('accepted'):
            continue
        city = city_of_source(o['mid'], sources, rules)
        if not city:
            continue
        out.append({'shop_mid': o['mid'], 'external_id': o['eid'], 'city': city,
                    'state': 'in_stock' if o.get('price') else 'out_of_stock', 'basis': 'feed', 'evidence_at': evidence_at})
    return out


def _q(s) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def upsert_sql(rows: list[dict]) -> str:
    """SQL записи (для `--apply`; сам модуль ничего не пишет, пока не позвали). Свидетельство только обновляется вперёд: старее записанного — не затирает."""
    if not rows:
        return ''
    vals = ',\n'.join(f"({int(r['shop_mid'])}, {_q(r['external_id'])}, {_q(r['city'])}, {_q(r['state'])}, {_q(r['basis'])}, "
                      f"{_q(r['evidence_at'].astimezone(dt.timezone.utc).strftime('%Y-%m-%d %H:%M:%S+00'))}::timestamptz)" for r in rows)
    return ('insert into product_city_availability (shop_mid, external_id, city, state, basis, evidence_at)\nvalues\n' + vals +
            '\non conflict (shop_mid, external_id, city) do update set state = excluded.state, basis = excluded.basis,'
            ' evidence_at = excluded.evidence_at, updated_at = now() where product_city_availability.evidence_at <= excluded.evidence_at;')


def report(city: str | None = None, db=_run, now=None) -> dict:
    """Чтение: по городу — сколько активных товаров в наличии «где-то» и сколько из них подтверждено в городе, с причинами."""
    rules = load_rules()
    now = now or dt.datetime.now(dt.timezone.utc)
    cities = [known_city(city, rules)] if city else sorted(rules['cities'])
    base = int(db("select count(*) from products where status='active' and in_stock;")[0][0])
    have = table_exists(db)
    res = {'v_nalichii_gde_to': base, 'tablica_primenena': have, 'goroda': {}}
    for c in cities:
        if not have:
            res['goroda'][c] = {'podtverzhdeno': 0, CITY_UNKNOWN: base, 'zametka': 'таблицы нет — у всех товаров город неизвестен'}
            continue
        rows = rows_for_city(c, db)
        why: dict = {}
        for row in rows.values():
            _, reason = decide(row, now, rules['evidence_ttl_hours'])
            why[reason] = why.get(reason, 0) + 1
        why[CITY_UNKNOWN] = int(db("select count(*) from products p where p.status='active' and p.in_stock and not exists "
                                   "(select 1 from product_city_availability a where a.shop_mid = p.shop_mid and a.external_id = p.external_id "
                                   f"and a.city = '{c}');")[0][0])       # «где-то в наличии» без строки для этого города = город неизвестен
        res['goroda'][c] = {'podtverzhdeno': why.get(CONFIRMED, 0), **{k: v for k, v in why.items() if k != CONFIRMED}}
    return res


def _selftest() -> int:
    now = dt.datetime(2026, 12, 28, 12, 0, tzinfo=dt.timezone.utc)
    ttl = load_rules()['evidence_ttl_hours']
    good = {'state': 'in_stock', 'basis': 'page', 'evidence_at': now - dt.timedelta(hours=1)}
    cases = [(good, True, CONFIRMED), (None, False, CITY_UNKNOWN), ({**good, 'state': 'out_of_stock'}, False, 'out_of_stock'),
             ({**good, 'state': None}, False, 'state_unknown'), ({**good, 'evidence_at': None}, False, 'no_evidence'),
             ({**good, 'evidence_at': now - dt.timedelta(hours=ttl + 1)}, False, 'stale'), ({**good, 'basis': None}, False, 'no_basis')]
    bad = 0
    for row, want, why in cases:
        got = decide(row, now, ttl)
        if got != (want, why):
            bad += 1
            print('  ✗', row, got, (want, why))
    print(f'city_availability selftest: ошибок {bad}')
    return 1 if bad else 0


def _feed_rows() -> tuple[list[dict], dict]:
    """Строки наличия по городу из фидов (чтение файлов, без базы). Заблокированный источник строк не даёт."""
    import zipfile
    import load3 as L
    srcs = load_sources()
    fresh = L.load_fresh()
    catrole, known = L.load_roles()
    allrows, per = [], {}
    now = dt.datetime.now(dt.timezone.utc)
    for fh, s in srcs.items():                       # ключ источника = имя файла фида (hoff → hoff.xml.zip) и ключ реестра свежести
        z = os.path.join(L.FEEDS, f'{fh}.xml.zip')
        why = L.feed_block_reason(fresh, fh, os.path.exists(z) and zipfile.is_zipfile(z))
        if why:
            print(f"{s['shop']}: источник заблокирован — {why}; строк города нет")
            continue
        offs, _ = L.parse_feed(z, catrole, known)
        rows = rows_from_offers(offs, now, srcs)
        per[s['shop']] = {st: sum(1 for r in rows if r['state'] == st) for st in ('in_stock', 'out_of_stock')}
        allrows += rows
    return allrows, per


def _feeds_dry() -> int:
    rows, per = _feed_rows()
    print(f'строк наличия по городу из фидов (сухо, без записи): {len(rows)} {per}')
    return 0


def _feeds_apply(chunk: int = 5000) -> int:
    """Запись строк из фидов — ТОЛЬКО в тестовый контейнер: имя задаётся SCOUT_PSQL_CONTAINER и не может быть боевым devdb
    (миграцию и запись на devdb/прод включает директор по слову владельца)."""
    box = os.environ.get('SCOUT_PSQL_CONTAINER') or ''
    if not box or box == 'remlab-devdb':
        print('СТОП: запись только в тестовый контейнер — задайте SCOUT_PSQL_CONTAINER (devdb и прод не пишу)')
        return 2
    rows, per = _feed_rows()
    before = int(_run('select count(*) from product_city_availability;')[0][0])   # нет таблицы — ошибка: сперва миграция 020
    for i in range(0, len(rows), chunk):
        r = subprocess.run(PSQL, input=upsert_sql(rows[i:i + chunk]), capture_output=True, text=True)
        if r.returncode:
            print('ошибка записи:', r.stderr[-300:])
            return 1
    after = int(_run('select count(*) from product_city_availability;')[0][0])
    print(f'записано: строк из фидов {len(rows)} {per}; в таблице было {before} стало {after}; новых {after - before}')
    return 0


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(_selftest())
    if '--apply-feeds' in sys.argv:
        sys.exit(_feeds_apply())
    if '--feeds' in sys.argv:
        sys.exit(_feeds_dry())
    if '--report' in sys.argv:
        i = sys.argv.index('--report')
        print(json.dumps(report(sys.argv[i + 1] if len(sys.argv) > i + 1 else None), ensure_ascii=False, indent=1))
        sys.exit(0)
    print(__doc__)
