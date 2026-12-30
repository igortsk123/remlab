#!/usr/bin/env python3
"""Z473: хеш фото без платного обогащения (photo_hash.sync_vse) — бесплатный тест без базы и сети.

Проверяет: по умолчанию ВЫКЛ и в базу не ходит; включённое правило даёт бюджет в пределах остатка ночного лимита; цели берутся без условия
обогащения и по кругу по магазинам; хеширует тем же `_hash_rows` (подменён заглушкой); основной `targets_sql` не изменился.
Запуск: python tools/scout/tests/test_photo_hash_vse.py (или pytest).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import photo_hash as PH  # noqa: E402

RULES = os.path.join(os.path.dirname(HERE), 'rules', 'photo-hash-vse.json')


def test_rule_file_default_off():
    cfg = json.load(open(RULES, encoding='utf-8'))
    assert cfg['enabled'] is False                      # включает директор, не код
    assert PH.vse_cap(cfg) == 0


def test_cap_and_budget():
    on = {'enabled': True, 'limit_night': 150}
    assert PH.vse_cap(on) == 150
    assert PH.vse_cap({'enabled': True, 'limit_night': -5}) == 0
    assert PH.vse_cap({'enabled': True, 'limit_night': 'много'}) == 0
    assert PH.vse_budget(400, 300, 150) == 100          # остаток лимита ночного шага
    assert PH.vse_budget(400, 400, 150) == 0
    assert PH.vse_budget(400, 450, 150) == 0            # основные цели уже превысили лимит — этому источнику ничего


def test_reserve_inside_night_limit():
    on = {'enabled': True, 'limit_night': 150, 'reserve_pct': 25}
    assert PH.vse_reserve(400, on) == 100                         # из лимита 400: основным 300, этому источнику 100
    assert PH.vse_reserve(400, {**on, 'limit_night': 50}) == 50   # потолок источника ниже доли
    assert PH.vse_reserve(400, {**on, 'enabled': False}) == 0     # выключено — основные цели получают весь лимит, как до Z473
    assert PH.vse_reserve(400, {**on, 'reserve_pct': 'x'}) == 0
    # при основном списке больше лимита (замер: ≈3 300 против 400) источник получает резерв, а общий лимит ночи не растёт
    reserve = PH.vse_reserve(400, on)
    assert (400 - reserve) + PH.vse_budget(400, 400 - reserve, on['limit_night']) == 400


def test_env_switch_off(monkeypatch=None):
    old = os.environ.get('PHOTO_HASH_VSE')
    os.environ['PHOTO_HASH_VSE'] = '0'
    try:
        assert PH.vse_cap({'enabled': True, 'limit_night': 150}) == 0
    finally:
        if old is None:
            os.environ.pop('PHOTO_HASH_VSE', None)
        else:
            os.environ['PHOTO_HASH_VSE'] = old


def test_disabled_does_not_touch_db():
    calls = []
    old_db, old_cap = PH.db, PH.vse_cap
    PH.db = lambda sql: calls.append(sql) or []
    PH.vse_cap = lambda cfg=None: 0
    try:
        assert PH.sync_vse(400, 0) == {'targets': 0, 'hashed': 0, 'failed': 0, 'budget': 0}
    finally:
        PH.db, PH.vse_cap = old_db, old_cap
    assert calls == []


def test_enabled_hashes_within_budget():
    seen = {}
    old = (PH.db, PH.vse_cap, PH._hash_rows)
    PH.db = lambda sql: seen.setdefault('sql', sql) and [['1:a', '//a'], ['2:b', '//b'], ['broken']]
    PH.vse_cap = lambda cfg=None: 150
    PH._hash_rows = lambda rows, dry: {'targets': len(rows), 'hashed': len(rows), 'failed': 0}
    try:
        st = PH.sync_vse(400, 330, dry=True)
    finally:
        PH.db, PH.vse_cap, PH._hash_rows = old
    assert st == {'targets': 2, 'hashed': 2, 'failed': 0, 'budget': 70}       # min(150, 400−330); строка из одного поля отброшена
    assert 'limit 70' in seen['sql']


def test_targets_without_enrichment_round_robin_by_shop():
    sql = PH.vse_sql(100)
    assert 'product_enrichment' not in sql and 'mesh_required' not in sql       # обогащение не требуем
    assert "p.status = 'active'" in sql and 'p.in_stock' in sql and PH.URL in sql
    assert 'row_number() over (partition by p.shop_mid' in sql and 'order by t.rn, t.shop_mid' in sql
    assert f"interval '{PH.SHA_MAX_AGE_DAYS} days'" in sql                       # свежий хеш по тому же адресу — пропуск
    assert 'photo_alive' in sql                                                  # заведомо мёртвое фото не качаем
    for bad in ('insert', 'update', 'delete'):
        assert bad not in (sql + PH.vse_count_sql()).lower()


def test_main_targets_unchanged():
    sql = PH.targets_sql(10)
    assert 'row_number' not in sql and 'product_enrichment' in sql


if __name__ == '__main__':
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn()
                print('  ✓', name)
            except AssertionError as e:
                fails += 1
                print('  ✗', name, e)
    print(f'test_photo_hash_vse: ошибок {fails}')
    sys.exit(1 if fails else 0)
