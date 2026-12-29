"""Z189 (№7, Astra 28.12): наличие по городам. Без базы и сети (база — подставная функция), платных вызовов нет, схему не применяет."""
import datetime as dt
import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import candidates as C  # noqa: E402
import city_availability as CA  # noqa: E402

SCOUT = os.path.join(HERE, '..')
NOW = dt.datetime(2026, 12, 28, 12, 0, tzinfo=dt.timezone.utc)
RULES = {'evidence_ttl_hours': 168, 'cities': {'moskva': {'name': 'Москва', 'aliases': ['москва']}, 'spb': {'name': 'Санкт-Петербург', 'aliases': []}}}


def ev(hours_ago):
    return (NOW - dt.timedelta(hours=hours_ago)).strftime('%Y-%m-%dT%H:%M:%S')


def fake_db(table):
    """table: {город: [(sku, state, basis, evidence|'' )]}; None = таблицы нет."""
    def db(sql):
        if 'to_regclass' in sql:
            return [['t' if table is not None else 'f']]
        if 'from products' in sql:
            return [['100']]                                                                # активных товаров «где-то в наличии»
        m = re.search(r"where city = '([a-z]+)'", sql)
        return [[s, st, b, e, 'e'] for s, st, b, e in table.get(m.group(1), [])]
    return db


def read(name):
    return open(os.path.join(SCOUT, name), encoding='utf-8').read()


def test_решение_таблица_случаев():
    good = {'state': 'in_stock', 'basis': 'page', 'evidence_at': NOW - dt.timedelta(hours=1)}
    d = lambda row: CA.decide(row, NOW, 168)  # noqa: E731
    assert d(good) == (True, 'confirmed')
    assert d({**good, 'basis': 'feed'}) == (True, 'confirmed')
    assert d(None) == (False, 'city_unknown')                                               # нет строки для города
    assert d({**good, 'state': 'out_of_stock'}) == (False, 'out_of_stock')
    assert d({**good, 'state': 'unknown'}) == (False, 'state_unknown')                      # неизвестное — не подтверждено
    assert d({**good, 'evidence_at': None}) == (False, 'no_evidence')
    assert d({**good, 'evidence_at': NOW - dt.timedelta(hours=169)}) == (False, 'stale')    # просроченное — не подтверждено
    assert d({**good, 'evidence_at': NOW - dt.timedelta(hours=168)}) == (True, 'confirmed') # ровно срок — ещё годно
    assert d({**good, 'basis': None}) == (False, 'no_basis')


def test_один_товар_в_двух_городах_с_разным_наличием_даёт_разные_результаты():
    db = fake_db({'moskva': [('1:a', 'in_stock', 'page', ev(2))], 'spb': [('1:a', 'out_of_stock', 'page', ev(2))]})
    msk, _ = CA.confirmed_skus('moskva', NOW, db, RULES)
    spb, why = CA.confirmed_skus('spb', NOW, db, RULES)
    assert '1:a' in msk and '1:a' not in spb and why == {'out_of_stock': 1}


def test_старые_карточки_без_строки_города_не_в_наличии_а_город_неизвестен():
    db = fake_db({'moskva': [('1:new', 'in_stock', 'feed', ev(5))]})
    ok, _ = CA.confirmed_skus('Москва', NOW, db, RULES)                                      # имя и алиас приводятся к ключу
    assert ok == {'1:new'}                                                                  # «1:old» строки не имеет → в отбор не попадает
    rep = CA.report('moskva', fake_db(None), NOW)                                           # таблицы нет: у всех город неизвестен, ни одного подтверждённого
    assert rep['tablica_primenena'] is False and rep['goroda']['moskva']['podtverzhdeno'] == 0
    assert rep['goroda']['moskva']['city_unknown'] == rep['v_nalichii_gde_to'] == 100
    rep = CA.report('moskva', fake_db({'moskva': [('1:new', 'in_stock', 'feed', ev(5))]}), NOW)    # таблица есть: счёт «неизвестен» = товары без строки
    assert rep['goroda']['moskva']['podtverzhdeno'] == 1 and rep['goroda']['moskva']['city_unknown'] == 100


def test_просроченное_и_без_времени_не_подтверждено():
    db = fake_db({'moskva': [('1:a', 'in_stock', 'page', ev(24 * 8)), ('1:b', 'in_stock', 'page', ''), ('1:c', 'unknown', 'page', ev(1)),
                             ('1:d', 'in_stock', 'page', ev(1))]})
    ok, why = CA.confirmed_skus('moskva', NOW, db, RULES)
    assert ok == {'1:d'} and why == {'stale': 1, 'no_evidence': 1, 'state_unknown': 1, 'confirmed': 1}


def test_нет_таблицы_при_запросе_города_стоп_а_не_всё_в_наличии():
    with pytest.raises(CA.CityTableMissing):
        CA.confirmed_skus('moskva', NOW, fake_db(None), RULES)


def test_неизвестный_город_ошибка():
    with pytest.raises(ValueError):
        CA.known_city('Омск', RULES)
    with pytest.raises(ValueError):
        CA.known_city("moskva'; drop table products; --", RULES)                            # в SQL уходят только ключи реестра


# ---------- источник города: только hoff, не распространять ----------
def test_город_даёт_только_источник_с_region_и_только_hoff():
    src = {'hoff': {'shop': 'hoff.ru', 'mid': 900001, 'region': 'moskva', 'network': 'advcake'}, 'other': {'shop': 'x.ru', 'mid': 5}}
    assert CA.city_of_source(900001, src, RULES) == 'moskva'
    assert CA.city_of_source(5, src, RULES) is None and CA.city_of_source(112923, src, RULES) is None      # divan.ru и прочие — город неизвестен
    real = CA.load_sources()
    assert [k for k, v in real.items() if v.get('region')] == ['hoff'], 'город присвоен не только hoff: сначала слово директора (Z189)'
    assert all(CA.known_city(v['region']) for v in real.values() if v.get('region'))
    assert CA.city_of_source(900001) == 'moskva'


def test_строки_из_фида_только_для_источника_с_городом():
    offers = [{'mid': 900001, 'eid': 'h1', 'accepted': True, 'price': 1000}, {'mid': 900001, 'eid': 'h2', 'accepted': True, 'price': None},
              {'mid': 900001, 'eid': 'h3', 'accepted': False, 'price': 5}, {'mid': 112923, 'eid': 'd1', 'accepted': True, 'price': 7}]
    rows = CA.rows_from_offers(offers, NOW)
    assert [(r['external_id'], r['city'], r['state'], r['basis']) for r in rows] == [('h1', 'moskva', 'in_stock', 'feed'), ('h2', 'moskva', 'out_of_stock', 'feed')]


def test_запись_только_вперёд_и_кавычки():
    sql = CA.upsert_sql([{'shop_mid': 900001, 'external_id': "o'x", 'city': 'moskva', 'state': 'in_stock', 'basis': 'feed', 'evidence_at': NOW}])
    assert "'o''x'" in sql and 'on conflict (shop_mid, external_id, city)' in sql
    assert 'product_city_availability.evidence_at <= excluded.evidence_at' in sql          # старое свидетельство новое не затирает
    assert CA.upsert_sql([]) == ''
    assert 'delete' not in sql.lower() and 'truncate' not in sql.lower()


# ---------- реестр, миграция ----------
def test_ttl_равен_недельной_перепроверке_stock_check_и_реестр_читается():
    rules = CA.load_rules()
    assert re.search(r'^WEEK_HOURS = 24 \* 7', read('stock_check.py'), re.M) and rules['evidence_ttl_hours'] == 24 * 7
    assert '_about' in rules and 'provenance:' in rules['_about'] and 'checked_at:' in rules['_about']
    assert set(rules['cities']) == {'moskva'}                                              # другие города — отдельной строкой правила по слову директора


def test_миграция_идемпотентна_ничего_чужого_не_трогает_и_не_применена_кодом():
    sql = read('020-gorod-nalichie.sql').lower()
    assert 'create table if not exists product_city_availability' in sql and 'primary key (shop_mid, external_id, city)' in sql
    assert 'alter table' not in sql and 'update ' not in sql and 'delete ' not in sql      # products и данные не меняются
    assert 'create table' not in read('city_availability.py').lower()                       # сам модуль схему не создаёт


# ---------- отбор кандидатов ----------
def row(mid, eid):
    return [str(mid), eid, 'Диван', '1000', 'hoff.ru', '200', '90', '80', '0', 'http://img', 'http://u', 'диван', 'прямой', 'серый',
            '[]', '{}', 'm', 'm', 'm', '0.8', 'http://aff']


@pytest.fixture
def idx(tmp_path, monkeypatch):
    monkeypatch.setattr(C, 'INDEX', str(tmp_path / 'candidates-index.json'))
    monkeypatch.setattr(C, 'rows', lambda q: [row(1, 'a'), row(1, 'b'), row(2, 'c')])
    monkeypatch.setattr(C, '_photo_ok', lambda u: True)
    monkeypatch.delenv('CANDIDATES_CITY', raising=False)
    return tmp_path


def test_без_города_индекс_прежний_с_городом_только_подтверждённое_и_свой_файл(idx, monkeypatch):
    out = C.build()
    assert sorted(out['items']) == ['1:a', '1:b', '2:c'] and os.path.exists(idx / 'candidates-index.json')
    monkeypatch.setattr(CA, 'confirmed_skus', lambda city, *a, **k: ({'1:a'}, {'confirmed': 1}))
    out = C.build('moskva')
    assert sorted(out['items']) == ['1:a']
    assert os.path.exists(idx / 'candidates-index-moskva.json')
    assert sorted(json.load(open(idx / 'candidates-index.json'))['items']) == ['1:a', '1:b', '2:c']   # общий индекс не подменён
    monkeypatch.setenv('CANDIDATES_CITY', 'moskva')
    assert sorted(C.build()['items']) == ['1:a']                                           # город из окружения


def test_с_городом_без_таблицы_отбор_падает_а_не_отдаёт_всё(idx, monkeypatch):
    monkeypatch.setattr(CA, 'table_exists', lambda db=None: False)
    with pytest.raises(CA.CityTableMissing):
        C.build('moskva')


def test_запись_строк_города_только_в_тестовый_контейнер(monkeypatch, capsys):
    """devdb и прод — по слову директора: без своего контейнера или на боевом имени запись отказывает до всякого чтения фидов."""
    monkeypatch.setattr(CA, '_feed_rows', lambda: (_ for _ in ()).throw(AssertionError('фиды читать нельзя')))
    monkeypatch.delenv('SCOUT_PSQL_CONTAINER', raising=False)
    assert CA._feeds_apply() == 2
    monkeypatch.setenv('SCOUT_PSQL_CONTAINER', 'remlab-devdb')
    assert CA._feeds_apply() == 2
    assert 'СТОП' in capsys.readouterr().out


def test_контейнер_базы_берётся_из_окружения_по_умолчанию_devdb():
    src = open(os.path.join(SCOUT, 'city_availability.py'), encoding='utf-8').read()
    assert "os.environ.get('SCOUT_PSQL_CONTAINER') or 'remlab-devdb'" in src
    assert "os.environ.get('SCOUT_PSQL_CONTAINER') or 'remlab-devdb'" in open(os.path.join(SCOUT, 'candidates.py'), encoding='utf-8').read()
