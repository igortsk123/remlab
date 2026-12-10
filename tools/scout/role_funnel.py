#!/usr/bin/env python3
"""ВОРОНКА РОЛИ в журнале сборки демо (совет 299 п.3(4), T-20261210): на какой ступени отбора кончились товары.

Печатается, когда стиль выпал из демо из-за пустой роли: «каталог → в наличии → меш готов → фото живо → в наборах банка».
Только чтение; сбой подсчёта сборку не роняет — вместо чисел строка о сбое. На страницу и состав демо не влияет.
"""
from __future__ import annotations

import os
import shlex
import subprocess

PSQL = shlex.split(os.environ.get('SCOUT_PSQL_CMD') or '') or [
    'docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab', '-q', '-v', 'ON_ERROR_STOP=1']


def psql(sql: str) -> list[list[str]]:
    r = subprocess.run(PSQL + ['-t', '-A', '-F', '\x1f'], input=sql, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[:300])
    return [ln.split('\x1f') for ln in r.stdout.split('\n') if ln]


def funnel_sql(role: str) -> str:
    lit = "'" + role.replace("'", "''") + "'"
    return ("select count(*), count(*) filter (where in_stock), count(*) filter (where in_stock and mesh_status = 'ready'), "
            "count(*) filter (where in_stock and mesh_status = 'ready' and photo_alive), "
            "count(*) filter (where in_stock and mesh_status = 'ready' and coalesce(photo_alive, true)) "
            f"from products where cat_role = {lit}")


def line(role: str, counts: list, sets: list) -> str:
    total, stock, mesh, photo, admitted = counts
    in_sets = sum(1 for s in sets if (s.get('items') or {}).get(role))
    return (f'WARN:role_funnel: «{role}»: каталог {total} → в наличии {stock} → меш готов {mesh} → фото проверено живо {photo}, допущено отбором {admitted} (с непроверенными) '
            f'→ в наборах банка {in_sets} из {len(sets)}')


def report(roles: list[str], sets: list, query=None) -> list[str]:
    out = []
    for role in roles:
        try:
            row = (query or psql)(funnel_sql(role))[0]
            out.append(line(role, [int(x) for x in row], sets))
        except Exception as e:  # noqa: BLE001
            out.append(f'WARN:role_funnel: «{role}»: не посчиталась ({type(e).__name__})')
    return out
