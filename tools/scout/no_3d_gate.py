#!/usr/bin/env python3
"""СТОРОЖ «КОВЁР — НЕ 3D» ДЛЯ ВХОДОВ, ГДЕ РОЛЬ ТОВАРА НЕ ЛЕЖИТ В САМОЙ СТРОКЕ (T-20261210-p-kovry; слово владельца TG 4964/4611: «ковры в 3D не делаем никогда»).

Список запрещённых ролей и сама проверка — в каноне (`asset_strategy.no_3d_roles` / `drop_no_3d`, `rules/asset-strategies.json`). Здесь только ПОИСК РОЛИ для драйверов, которым
дают голый список товаров (`--skus`, `--runs`, `--jobs`, inputs.json без `role`): строка входа → файл каталога `[{sid, role}]` → БД dev (`products.cat_role`, один запрос на весь список).
Роль не нашлась ни там, ни там — товар НЕ отсекается (канон решает по роли, а её нет), но число таких товаров громко пишется и идёт в итог: «ковёр не проверен у N».

    keep, res = NG.gate(skus, rows=inputs, catalog_path=a.catalog, say=say)       # res: no_3d_skipped, no_3d_by_role, no_3d_keys, no_3d_role_unknown
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import asset_strategy as AS  # noqa: E402


def norm(sku: str) -> str:
    """Ключ товара в виде `<магазин>_<внешний id>`: «112923:123@r2b1+newcut» → «112923_123» (суффикс после @ — вариант формы, не товар)."""
    return str(sku).split('@')[0].replace(':', '_')


def catalog_roles(path: str | None) -> dict[str, str]:
    """`[{sid, role, …}]` (выгрузка каталога круга) → {sid: role}. Файла нет/не читается — пусто (не падаем: источников несколько)."""
    if not path:
        return {}
    try:
        data = json.load(open(os.path.expanduser(path), encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return {norm(str(x.get('sid'))): str(x.get('role') or '') for x in data if isinstance(x, dict) and x.get('sid')}      # ключ — norm(): sid каталога «112923:9» и ключ товара «112923_9» — один товар


def db_roles(skus: list[str]) -> dict[str, str]:
    """Роли из dev-БД (`remlab-devdb`, `products.cat_role`) одним запросом. Нет docker/БД/записи — пустой ответ по этим товарам."""
    ids = sorted({norm(s) for s in skus if '_' in norm(s)})
    if not ids or os.environ.get('NO_3D_DB') == '0':      # NO_3D_DB=0 — без БД (тесты, машины без docker): роли из строки входа и каталога
        return {}
    lit = ','.join("'" + i.replace("'", "''") + "'" for i in ids)
    q = f"select shop_mid::text||'_'||external_id, coalesce(cat_role,'') from products where shop_mid::text||'_'||external_id in ({lit})"
    try:
        r = subprocess.run(['docker', 'exec', '-i', os.environ.get('REMLAB_DEVDB_CONTAINER', 'remlab-devdb'), 'psql', '-U', 'remlab', '-d', os.environ.get('REMLAB_DEVDB_NAME', 'remlab'),
                            '-At', '-F', '|', '-c', q], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    out = {}
    for line in (r.stdout or '').splitlines() if r.returncode == 0 else []:
        k, _, role = line.partition('|')
        if k:
            out[k] = role
    return out


def gate(skus: list[str], rows: dict | None = None, catalog_path: str | None = None, say=print, roles_db=None, who: str = '') -> tuple[list[str], dict]:
    """Убрать из списка товары запрещённых ролей (ковёр, картина). Роль: `rows[sku]['role']` → каталог → БД (`roles_db(skus)`, по умолчанию `db_roles`; в тестах — подмена).
    → (оставшиеся, итог `drop_no_3d` + `no_3d_role_unknown`). Строка на каждого пропущенного и одна строка про «роль не определена» — через `say`."""
    skus = list(skus)
    rows = rows or {}
    role: dict[str, str] = {}
    for s in skus:
        r = ((rows.get(s) or {}).get('role') or '').strip() if isinstance(rows.get(s), dict) else ''
        if r:
            role[s] = r
    cat = catalog_roles(catalog_path)
    for s in skus:
        if s not in role and cat.get(norm(s)):
            role[s] = cat[norm(s)]
    rest = [s for s in skus if s not in role]
    if rest:
        got = (roles_db or db_roles)(rest)
        for s in rest:
            if got.get(norm(s)):
                role[s] = got[norm(s)]
    keep, res = AS.drop_no_3d(skus, lambda s: role.get(s, ''), say=say)
    unknown = [s for s in keep if s not in role]
    res['no_3d_role_unknown'] = len(unknown)
    if unknown:
        say(f'⚠ {who + ": " if who else ""}роль не определена у {len(unknown)} из {len(keep)} товаров (ни в строке входа, ни в каталоге, ни в БД) — «ковёр — не 3D» у них НЕ проверен: {unknown[:5]}{"…" if len(unknown) > 5 else ""}')
    return keep, res
