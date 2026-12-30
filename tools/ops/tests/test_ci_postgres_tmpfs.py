"""Сторож Z420: каждая база postgres в CI живёт в памяти (`--tmpfs` на каталог данных), а не в безымянном томе docker.

ЗАЧЕМ. Образ pgvector/postgres объявляет `VOLUME /var/lib/postgresql/data`: без tmpfs каждый прогон job с `services.postgres` оставлял на
раннере pakardev безымянный том (30.12: 881 том ≈ 53 ГБ за 6 дней, удалены по слову владельца TG 1014 «не надо чтоб так было больше»).
Правило: у ЛЮБОГО сервиса ci.yml с образом postgres/pgvector в `options` есть `--tmpfs <каталог данных>`; каталог — `PGDATA` из env
сервиса, иначе `/var/lib/postgresql/data` (pg ≤ 17). Новый job с базой без tmpfs роняет сторожа.
  python -m pytest tools/ops/tests/test_ci_postgres_tmpfs.py -q   (CI, job ops — папкой)"""
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
CI = os.path.join(ROOT, '.github', 'workflows', 'ci.yml')
PG_IMAGE = re.compile(r'(^|/)(postgres|pgvector)[:/@]|(^|/)postgres$', re.I)
DATA_DEFAULT = '/var/lib/postgresql/data'


def pg_services(ci_text):
    import yaml
    jobs = yaml.safe_load(ci_text).get('jobs') or {}
    out = []
    for job, spec in jobs.items():
        for name, svc in ((spec or {}).get('services') or {}).items():
            if PG_IMAGE.search(str((svc or {}).get('image', ''))):
                out.append((job, name, svc))
    return out


def tmpfs_problems(ci_text):
    """Список «job/сервис: что не так» (пусто — всё в памяти)."""
    probs = []
    for job, name, svc in pg_services(ci_text):
        data = str((svc.get('env') or {}).get('PGDATA') or DATA_DEFAULT).rstrip('/')
        opts = str(svc.get('options') or '')
        mounts = [m.split(':')[0].rstrip('/') for m in re.findall(r'--tmpfs[ =](\S+)', opts)]
        if data not in mounts:
            probs.append(f'{job}/{name}: нет --tmpfs {data} (есть: {mounts or "ничего"})')
        if (svc.get('volumes') or []):
            probs.append(f'{job}/{name}: volumes у базы CI — том останется на раннере')
    return probs


def test_every_ci_postgres_is_tmpfs():
    text = open(CI, encoding='utf-8').read()
    assert len(pg_services(text)) >= 3, 'баз postgres в ci.yml меньше трёх — сторож смотрит не туда (переименован образ?)'
    assert tmpfs_problems(text) == []


def test_guard_catches_missing_tmpfs_and_pgdata():
    bez = ('jobs:\n  a:\n    services:\n      postgres:\n        image: mirror.gcr.io/pgvector/pgvector:pg17\n'
           '        options: >-\n          --health-cmd "pg_isready"\n')
    assert tmpfs_problems(bez) == ['a/postgres: нет --tmpfs /var/lib/postgresql/data (есть: ничего)']
    s_tmpfs = bez.replace('--health-cmd "pg_isready"', '--health-cmd "pg_isready" --tmpfs /var/lib/postgresql/data:rw')
    assert tmpfs_problems(s_tmpfs) == []
    drugoj = s_tmpfs.replace('        options', '        env:\n          PGDATA: /pg/data\n        options')
    assert tmpfs_problems(drugoj) == ['a/postgres: нет --tmpfs /pg/data (есть: [\'/var/lib/postgresql/data\'])']
    tom = s_tmpfs + '        volumes: ["pg:/var/lib/postgresql/data"]\n'
    assert tmpfs_problems(tom) == ['a/postgres: volumes у базы CI — том останется на раннере']
    ne_baza = 'jobs:\n  b:\n    services:\n      redis:\n        image: redis:7\n'
    assert pg_services(ne_baza) == []
