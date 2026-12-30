"""Z101 ❗4 (пакет v6.14): миграции прод-схемы не ждут замок таблицы бесконечно.

`apply-db-init.sh` на КАЖДОЙ выкладке заново применяет все `db/init/NNN-*.sql` (файлы идемпотентные, но
`alter table trial_jobs … if not exists` и `create index if not exists` всё равно берут замок таблицы). Если за
длинной транзакцией встал такой `alter`, за ним встаёт очередь и /try у посетителя зависает. Решение — `lock_timeout`
в psql выкладки: через 10 с шаг миграций падает (ON_ERROR_STOP), приложение ЕЩЁ не переключено (шаг 3 до шага 4),
выкладку можно повторить в другую минуту.

Проверяется: (1) `PSQL_CMD` в `infra/server/deploy-remote.sh` несёт `PGOPTIONS="-c lock_timeout=<N>s"`, N от 1 до 30;
(2) прогонщик `tools/apply-db-init.sh` с ЭТОЙ командой отдаёт docker'у одним аргументом `PGOPTIONS=-c lock_timeout=…`
(кавычки при `eval` не ломаются), а SQL файла идёт в stdin; (3) `bash -n` скрипта выкладки.
Запуск: `python -m pytest tools/ops/tests/test_deploy_remote_lock_timeout.py -q -p no:cacheprovider`."""
import os
import re
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEPLOY = ROOT / "infra" / "server" / "deploy-remote.sh"
APPLY = ROOT / "tools" / "apply-db-init.sh"


def _psql_cmd():
    m = re.search(r"^PSQL_CMD='([^'\n]*docker compose exec[^'\n]*)'", DEPLOY.read_text(encoding="utf-8"), re.M)
    assert m, "в deploy-remote.sh нет PSQL_CMD='docker compose exec …' для apply-db-init.sh"
    return m.group(1)


def test_psql_выкладки_с_lock_timeout():
    cmd = _psql_cmd()
    m = re.search(r'-e PGOPTIONS="-c lock_timeout=(\d+)s"', cmd)
    assert m, f"в PSQL_CMD нет -e PGOPTIONS=\"-c lock_timeout=Ns\": {cmd}"
    assert 1 <= int(m.group(1)) <= 30, "lock_timeout вне 1–30 с: слишком мал — ложные срывы, слишком велик — очередь /try"
    assert cmd.index("PGOPTIONS") < cmd.index(" db psql"), "PGOPTIONS должен идти ДО имени сервиса db (опции docker compose exec)"
    assert "ON_ERROR_STOP=1" in cmd, "без ON_ERROR_STOP срыв по таймауту не остановил бы выкладку до переключения приложения"


def test_скрипт_выкладки_синтаксически_цел():
    r = subprocess.run(["bash", "-n", str(DEPLOY)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_прогонщик_отдаёт_pgoptions_одним_аргументом_и_sql_в_stdin(tmp_path):
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "docker").write_text('#!/bin/bash\nprintf "%s\\n" "$@" > "$FAKE_ARGS"\ncat > "$FAKE_STDIN"\n', encoding="utf-8")
    (fake / "docker").chmod((fake / "docker").stat().st_mode | stat.S_IXUSR)
    init = tmp_path / "init"
    init.mkdir()
    (init / "001-x.sql").write_text("select 1;\n", encoding="utf-8")
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "PSQL_CMD": _psql_cmd(), "DB_INIT_DIR": str(init),
           "FAKE_ARGS": str(tmp_path / "args.txt"), "FAKE_STDIN": str(tmp_path / "stdin.txt")}
    r = subprocess.run(["bash", str(APPLY)], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    args = (tmp_path / "args.txt").read_text(encoding="utf-8").split("\n")
    assert any(re.fullmatch(r"PGOPTIONS=-c lock_timeout=\d+s", a) for a in args), args   # одним аргументом, без кавычек
    assert args[:3] == ["compose", "exec", "-T"] and "psql" in args
    assert (tmp_path / "stdin.txt").read_text(encoding="utf-8") == "select 1;\n"
