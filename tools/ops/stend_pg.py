#!/usr/bin/env python3
"""Z2026 (a1, 31.12) · лимит памяти тестовых баз-стендов (*-pg, prepush-e2e-*) — ОДИН источник для всех НОВЫХ запусков.

Решение директора 31.12 09:42 (Z1862, otchet-s98): «--memory для НОВЫХ запусков стендов (значение по замеру пика +30 %),
живые контейнеры не перезапускать». Живые не трогаем: ни перезапуска, ни `docker update` — это отдельное слово директора.

Замер пика (31.12 09:44, pakardev, cgroup memory.peak — максимум с момента старта, только чтение) по 10 стендам окон:
121–181 МиБ у девяти, 400 МиБ у a6-z130-pg (поднят 28.12 11:52). Пик учитывает и кэш страниц, то есть это верхняя оценка.
docker stats в покое — 8–33 МиБ: им лимит не считать, это не пик.
PAMYAT_MB = пик × 1,3, округлено вверх до 64 МиБ: 400 × 1,3 = 520 → 576. Своп = память (--memory-swap равен --memory): без подкачки.

    python3 tools/ops/stend_pg.py komanda --imya a1-z2026-pg [--port 55900] [--tmpfs]   → строка `docker run …` с лимитом (ничего не запускает)
    python3 tools/ops/stend_pg.py zapusk  --imya a1-z2026-pg [--port 55900] [--tmpfs]   → запускает её же
Пользователи в коде: prepush_check.e2e_run (временная база e2e)."""
from __future__ import annotations

import argparse
import math
import shlex
import subprocess
import sys

PIK_ZAMER_MB = 400      # memory.peak a6-z130-pg, 31.12 09:44 — наибольший у стендов окон
ZAPAS = 1.3      # +30 % — слово директора
SHAG_MB = 64
PAMYAT_MB = 576      # = math.ceil(PIK_ZAMER_MB * ZAPAS / SHAG_MB) * SHAG_MB; сверяет тест test_stend_pg_pamyat
OBRAZ = 'mirror.gcr.io/pgvector/pgvector:pg17'      # = E2E_PG в prepush_check и image postgres в ci.yml


def raschet_mb(pik_mb: float = PIK_ZAMER_MB) -> int:
    return math.ceil(pik_mb * ZAPAS / SHAG_MB) * SHAG_MB


def limit_args(mb: int = PAMYAT_MB) -> list:
    """Флаги лимита для `docker run`: память и своп равны — подкачки нет."""
    return ['--memory', f'{mb}m', '--memory-swap', f'{mb}m']


def docker_run(imya: str, port: int | None = None, parol: str = 'test', obraz: str = OBRAZ, tmpfs: bool = False, rm: bool = True) -> list:
    """Команда запуска стенда базы: порт только на 127.0.0.1, лимит памяти всегда."""
    cmd = ['docker', 'run', '-d'] + (['--rm'] if rm else []) + ['--name', imya] + limit_args()
    if port:
        cmd += ['-p', f'127.0.0.1:{int(port)}:5432']
    if tmpfs:
        cmd += ['--tmpfs', '/var/lib/postgresql/data']
    return cmd + ['-e', 'POSTGRES_USER=remlab', '-e', f'POSTGRES_PASSWORD={parol}', '-e', 'POSTGRES_DB=remlab', obraz]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('deystvie', choices=('komanda', 'zapusk'))
    ap.add_argument('--imya', required=True)
    ap.add_argument('--port', type=int)
    ap.add_argument('--tmpfs', action='store_true')
    a = ap.parse_args(argv)
    cmd = docker_run(a.imya, a.port, tmpfs=a.tmpfs)
    if a.deystvie == 'komanda':
        print(shlex.join(cmd))
        return 0
    return subprocess.run(cmd).returncode


if __name__ == '__main__':
    sys.exit(main())
