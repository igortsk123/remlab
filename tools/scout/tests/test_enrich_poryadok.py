"""Порядок выбора ночного обогащения «ближе к готовой модели» (Z490, enrich.py: ahead_tiers / pick_ahead; рубильник rules/enrich-order.json ВЫКЛ).
Фикстура — пул из трёх категорий; БД и платное не трогаются."""
import json
import sys
from pathlib import Path

import pytest

SCOUT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCOUT))
import enrich as E  # noqa: E402


def mk(role, k):
    return {'mid': 1, 'eid': f'{role}{k}', 'role_feed': role}


ITEMS = [mk('диван', k) for k in range(60)] + [mk('стул', k) for k in range(30)] + [mk('ковёр', k) for k in range(30)]
KEY = lambda it: f"{it['mid']}:{it['eid']}"            # noqa: E731
BANK = {'1:диван5'}
HOT = {f'1:диван{k}' for k in (10, 11)} | {'1:стул3'}             # ждут обогащения, есть хеш фото и вырезка ok
AWAIT = HOT | {f'1:диван{k}' for k in range(20, 40)} | {f'1:стул{k}' for k in range(10, 30)}   # мешевые роли без обогащения (ковры — нет)


def test_без_ступеней_порция_как_раньше():
    assert E.pick_ahead(ITEMS, 12, BANK, []) == E.daily_pick(ITEMS, 12, BANK)[0]


def test_порядок_банк_горячие_ждущие_остальные():
    got = E.pick_ahead(ITEMS, 12, BANK, [AWAIT & HOT, AWAIT])
    keys = [KEY(it) for it in got]
    assert keys[0] == '1:диван5'                                         # банк — первым
    assert set(keys[1:4]) == HOT                                         # затем хеш + вырезка + ждут обогащения
    assert set(keys[4:]) <= AWAIT and len(keys) == 12 and len(set(keys)) == 12   # остаток лимита — ждущие, без повторов и ковров
    assert {it['role_feed'] for it in got[4:]} == {'диван', 'стул'}      # внутри ступени — по категориям, не одна


def test_ступени_кончились_остаток_как_раньше_и_лимит_общий():
    got = E.pick_ahead(ITEMS, 60, BANK, [AWAIT & HOT, AWAIT])
    keys = [KEY(it) for it in got]
    assert 55 <= len(keys) <= 60 and len(set(keys)) == len(keys)       # лимит — потолок; недобор до 1–2 от делимости по категориям был и у daily_pick
    assert AWAIT <= set(keys) and '1:диван5' in keys                      # банк и все ждущие взяты, остаток лимита добран как раньше
    assert len(E.pick_ahead(ITEMS, 2, BANK, [AWAIT & HOT])) == 2          # банк+1; лимит не превышен


def test_рубильник_выкл_ступеней_нет_и_база_не_читается(monkeypatch, tmp_path):
    assert json.loads((SCOUT / 'rules' / 'enrich-order.json').read_text(encoding='utf-8'))['enabled'] is False
    monkeypatch.setattr(E, 'sql', lambda *a, **k: (_ for _ in ()).throw(AssertionError('база при ВЫКЛ!')))
    assert E.ahead_tiers() == []
    monkeypatch.setattr(E, 'ORDER', str(tmp_path / 'нет.json'))           # нет или битый файл — тоже ВЫКЛ
    assert E.ahead_tiers() == []


def test_рубильник_вкл_две_ступени_из_базы(monkeypatch, tmp_path):
    f = tmp_path / 'o.json'
    f.write_text('{"enabled": true}', encoding='utf-8')
    monkeypatch.setattr(E, 'ORDER', str(f))
    import mesh_bind as MB
    monkeypatch.setattr(MB, 'awaiting_enrichment', lambda: {'1:a', '1:b', '1:c'})
    monkeypatch.setattr(E, 'sql', lambda q, *a, **k: '1:a\n1:z\n')        # хеш и вырезка ok: a (ждёт обогащения) и z (уже обогащён)
    hot, aw = E.ahead_tiers()
    assert hot == {'1:a'} and aw == {'1:a', '1:b', '1:c'}
