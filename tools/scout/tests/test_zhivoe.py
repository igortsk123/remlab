#!/usr/bin/env python3
"""Z4591 (№7 цель 1): «только живое» — ОДНА функция `catalog_rules.alive_sql()` и везде, где её не было. Бесплатный тест без базы и сети.

Проверяет: условие «живой» на настоящих строках (sqlite) — мёртвое фото, «нет в наличии», снят из фида, нет адреса фото не попадают, живые попадают; очередь меша
(`demand_from_cut_pool`, `demand_reserve`) берёт ровно это условие; витрина (compose2, demo_fill, lk_thumbs) — за рубильником `rules/zhivoe.json:vitrina`,
по умолчанию ВЫКЛ → SQL как был; файла нет/битый → как был; включён → `alive_sql()`; условие показа (`products_shown_sql`) собрано из него же.
Запуск: python -m pytest tools/scout/tests/test_zhivoe.py -q -p no:cacheprovider
"""
import json
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
sys.path.insert(0, SCOUT)

import catalog_rules as CR  # noqa: E402
import demo_fill as DF  # noqa: E402
import lk_thumbs as LK  # noqa: E402
import mesh_queue as MQ  # noqa: E402

# (sku, status, in_stock, image_url_hd, image_url, photo_alive)  — ожидание «живой?» в конце
STROKI = [
    ('zhivoj-hd', 'active', 1, 'https://x/hd.jpg', None, None, True),          # фото не проверяли (NULL) — не блокирует
    ('zhivoj-prevyu', 'active', 1, '', 'https://x/p.jpg', 1, True),            # HD пустой, превью есть
    ('mertvoe-foto', 'active', 1, 'https://x/hd.jpg', 'https://x/p.jpg', 0, False),     # фото 404 по базе
    ('net-v-nalichii', 'active', 0, 'https://x/hd.jpg', None, 1, False),
    ('snyat-iz-fida', 'archived', 1, 'https://x/hd.jpg', None, 1, False),      # вышел из фида, но in_stock по странице
    ('net-adresa', 'active', 1, '', None, 1, False),
    ('net-adresa-null', 'active', 1, None, '', None, False),
]


def _vybrat(usloviye: str) -> set[str]:
    con = sqlite3.connect(':memory:')
    con.execute('create table products (sku text, status text, in_stock int, image_url_hd text, image_url text, photo_alive int)')
    con.executemany('insert into products values (?,?,?,?,?,?)', [s[:6] for s in STROKI])
    return {r[0] for r in con.execute(f'select p.sku from products p where {usloviye}')}


def test_zhivoj_popadaet_mertvyj_net():
    """Живые попадают, мёртвые (404, не в наличии, снят из фида, нет адреса фото) — нет."""
    assert _vybrat(CR.alive_sql()) == {s[0] for s in STROKI if s[6]}


def test_svezhest_po_umolchaniyu_vykl_i_parametrom_vkl():
    assert 'last_seen' not in CR.alive_sql()
    assert CR.alive_sql(3).endswith('and p.last_seen >= current_date - 3')
    assert CR.alive_sql(fresh_days=7).count('last_seen') == 1


def test_uslovie_pokaza_sobrano_iz_zhivogo():
    """Одно место: условие показа = живой + роль; не своя копия."""
    assert CR.products_shown_sql() == CR.alive_sql() + ' and p.cat_role is not null'


class FakeDb:
    def __init__(self):
        self.sql = []

    def __call__(self, sql, quiet=True):
        self.sql.append(sql)
        return []


def test_ochered_mesha_beryot_zhivoe(monkeypatch):
    """Оба отбора очереди меша (отобранные оценщиком и резерв ролей) — с условием «живой»; прежнего `p.in_stock and p.status='active'` нет."""
    db = FakeDb()
    monkeypatch.setattr(MQ, 'db', db)
    MQ.demand_from_cut_pool()
    pool = [s for s in db.sql if 'product_photo_current' in s]         # отбор «прошли оценщика» (прочее — список ролей, не товары)
    assert len(pool) == 1 and CR.alive_sql() in pool[0], pool
    db.sql.clear()
    MQ.demand_reserve()
    assert len(db.sql) == 1 and CR.alive_sql() in db.sql[0], db.sql
    for s in pool + db.sql:
        assert "p.in_stock and p.status='active'" not in s


def test_ochered_mesha_zhivoe_bez_rubilnika(monkeypatch, tmp_path):
    """Очередь меша — сразу, не за рубильником: даже при vitrina=false условие «живой» в её SQL."""
    off = tmp_path / 'zhivoe.json'
    off.write_text(json.dumps({'vitrina': False}), encoding='utf-8')
    monkeypatch.setattr(CR, 'ZHIVOE_RULES', str(off))
    db = FakeDb()
    monkeypatch.setattr(MQ, 'db', db)
    MQ.demand_from_cut_pool()
    assert any(CR.alive_sql() in s and 'product_photo_current' in s for s in db.sql), db.sql


def _pravilo(tmp_path, monkeypatch, soderzhimoe):
    f = tmp_path / 'zhivoe.json'
    if soderzhimoe is not None:
        f.write_text(soderzhimoe, encoding='utf-8')
    monkeypatch.setattr(CR, 'ZHIVOE_RULES', str(f))


def test_rubilnik_vitriny_po_umolchaniyu_vykl_v_repo():
    """Файл правил в репозитории: vitrina = false (включает директор)."""
    d = json.load(open(os.path.join(SCOUT, 'rules', 'zhivoe.json'), encoding='utf-8'))
    assert d['vitrina'] is False
    assert CR.vitrina_tolko_zhivoe() is False


def test_vitrina_vykl_sql_kak_bylo(monkeypatch, tmp_path):
    for soderzhimoe in (json.dumps({'vitrina': False}), None, '{битый json', json.dumps({'vitrina': 'true'}), json.dumps([1])):
        _pravilo(tmp_path, monkeypatch, soderzhimoe)
        assert CR.vitrina_tolko_zhivoe() is False, soderzhimoe
        assert DF.rug_sql() == DF.RUG_SQL
        assert LK.plan_sql() == LK.PLAN_SQL
        assert CR.zhivoe_ili_kak_bylo('старое условие') == 'старое условие'


def test_vitrina_vkl_berut_zhivoe(monkeypatch, tmp_path):
    _pravilo(tmp_path, monkeypatch, json.dumps({'vitrina': True}))
    assert CR.vitrina_tolko_zhivoe() is True
    rug = DF.rug_sql()
    assert CR.alive_sql() in rug and DF._RUG_OLD not in rug
    assert rug.replace(CR.alive_sql(), DF._RUG_OLD) == DF.RUG_SQL      # больше ничего не изменилось
    plan = LK.plan_sql()
    assert CR.alive_sql() in plan and plan != LK.PLAN_SQL
    assert plan.replace(CR.alive_sql(), LK._PLAN_OLD) == LK.PLAN_SQL     # больше ничего не изменилось
    assert 'begin read only' in plan and 'commit' in plan                # план по-прежнему только чтение
    assert CR.zhivoe_ili_kak_bylo('старое условие') == CR.alive_sql()


def test_demo_fill_kovry_idut_cherez_rug_sql(monkeypatch, tmp_path):
    """Ковры дозаполнения: load_pool() отправляет в базу rug_sql() (а не прежний RUG_SQL): рубильник вкл → в запросе alive_sql(), выкл → как был."""
    import demo_swap_pool as DSP
    monkeypatch.setattr(DSP, 'pool_top', lambda: [])
    monkeypatch.setattr(DSP, 'universal_rugs', lambda have: [])
    db = FakeDb()
    monkeypatch.setattr(MQ, 'db', db)
    _pravilo(tmp_path, monkeypatch, json.dumps({'vitrina': False}))
    DF.load_pool()
    assert db.sql == [DF.RUG_SQL]
    db.sql.clear()
    _pravilo(tmp_path, monkeypatch, json.dumps({'vitrina': True}))
    DF.load_pool()
    assert db.sql == [DF.rug_sql()] and CR.alive_sql() in db.sql[0]


def test_lk_thumbs_plan_rows_idyot_cherez_plan_sql(monkeypatch, tmp_path):
    """Превью ЛК: plan_rows() подаёт в psql plan_sql(): рубильник выкл → PLAN_SQL как был, вкл → с alive_sql()."""
    class R:
        returncode, stdout, stderr = 0, '', ''
    seen = []
    monkeypatch.setattr(LK.subprocess, 'run', lambda cmd, **kw: (seen.append(kw.get('input')), R())[1])
    _pravilo(tmp_path, monkeypatch, json.dumps({'vitrina': False}))
    LK.plan_rows()
    _pravilo(tmp_path, monkeypatch, json.dumps({'vitrina': True}))
    LK.plan_rows()
    assert seen[0] == LK.PLAN_SQL
    assert seen[1] == LK.plan_sql() and CR.alive_sql() in seen[1]


def test_compose2_bogatye_stupeni_cherez_rubilnik():
    """compose2 (подсчёт «богатых ступеней» подбора): оба запроса берут условие через рубильник, своего живого условия не пишут (текст — как в catalog_items)."""
    src = open(os.path.join(SCOUT, 'compose2.py'), encoding='utf-8').read()
    assert src.count('''_CR.zhivoe_ili_kak_bylo("p.status='active' and p.in_stock")''') == 2
    assert "p.status='active' and p.in_stock\"\n" not in src, 'в compose2 осталось условие наличия мимо рубильника'


def test_net_samopisnogo_nalichiya_v_mestah_iz_otchyota():
    """Места из отчёта Z4574 не пишут своё `p.in_stock and p.status` — только функция каталога."""
    for name in ('mesh_queue.py',):
        src = open(os.path.join(SCOUT, name), encoding='utf-8').read()
        assert "p.in_stock and p.status='active'" not in src and 'CR.alive_sql()' in src, name
