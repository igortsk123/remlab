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


def _row_roles(src: dict | None) -> dict[str, str]:
    """{norm(ключ): роль} из словаря строк входа (`inputs.json`, набор товаров, items): ключ может быть «1:9», «1_9» или «1_9@r2» — один товар. Значение не словарь / роли нет — пропуск.
    Две строки одного товара с разными ролями — берётся запрещённая (при сомнении в 3D не отправляем)."""
    out: dict[str, str] = {}
    for k, v in (src or {}).items():
        r = (v.get('role') or '').strip() if isinstance(v, dict) and isinstance(v.get('role'), str) else ''
        if r and (norm(k) not in out or AS.is_no_3d(r)):
            out[norm(k)] = r
    return out


def resolve_roles(skus: list[str], rows: dict | None = None, meta: dict | None = None, catalog_path: str | None = None, roles_db=None) -> dict[str, str]:
    """ЕДИНЫЙ РАЗРЕШАТЕЛЬ РОЛИ для всех входов, где роль не в самой строке: → {ключ из `skus`: роль} только для тех, чья роль найдена.
    Источники (ключи у ВСЕХ — через `norm`): `rows` (строки входа) → `meta` (набор товаров) → каталог круга → БД (`roles_db(skus)`, по умолчанию `db_roles`; в тестах — подмена).
    Роли из `rows`/`meta`/каталога сверяются все: если хоть один источник даёт запрещённую роль (ковёр, картина) — берётся она (сомнение → не 3D). БД — только для тех,
    у кого роли нет нигде (один запрос на весь список)."""
    skus = list(skus)
    srcs = [_row_roles(rows), _row_roles(meta), catalog_roles(catalog_path)]
    role: dict[str, str] = {}
    for s in skus:
        found = [src[norm(s)] for src in srcs if src.get(norm(s))]
        if found:
            role[s] = next((r for r in found if AS.is_no_3d(r)), found[0])
    rest = [s for s in skus if s not in role]
    if rest:
        got = {norm(k): v for k, v in ((roles_db or db_roles)(rest) or {}).items()}
        for s in rest:
            if (got.get(norm(s)) or '').strip():
                role[s] = got[norm(s)].strip()
    return role


def gate(skus: list[str], rows: dict | None = None, catalog_path: str | None = None, say=print, roles_db=None, who: str = '', meta: dict | None = None) -> tuple[list[str], dict]:
    """Убрать из списка товары запрещённых ролей (ковёр, картина) И товары, чья роль нигде не нашлась: «не знаем, что это» → в 3D НЕ отправляем (слово владельца TG 4964/4611:
    «ковры в 3D не делаем никогда»; Codex 10.12: неизвестная роль пропускалась). Роль — `resolve_roles` (строки входа → набор → каталог → БД, ключи нормализованы).
    → (оставшиеся, итог `drop_no_3d` + `no_3d_role_unknown` (число) + `no_3d_unknown_keys`). Строка на каждого пропущенного и одна — про «роль не определена» — через `say`.
    Кто хочет пустить товар без роли — даёт роль в строке входа / каталоге (`role`), а не обходит сторож."""
    skus = list(skus)
    role = resolve_roles(skus, rows=rows, meta=meta, catalog_path=catalog_path, roles_db=roles_db)
    keep, res = AS.drop_no_3d(skus, lambda s: role.get(s, ''), say=say)
    unknown = [s for s in keep if s not in role]
    keep = [s for s in keep if s in role]
    res['no_3d_role_unknown'] = len(unknown)
    res['no_3d_unknown_keys'] = [str(s) for s in unknown]
    if unknown:
        say(f'⚠ {who + ": " if who else ""}роль не определена у {len(unknown)} из {len(unknown) + len(keep)} товаров (ни в строке входа, ни в наборе, ни в каталоге, ни в БД) — в 3D НЕ отправляются: {unknown[:5]}{"…" if len(unknown) > 5 else ""}')
    return keep, res
