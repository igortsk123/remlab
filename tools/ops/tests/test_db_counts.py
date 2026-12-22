"""Z101 · Б6а: справка чисел строк прода `db-<ts>.counts` — снимает `infra/server/db-backup.sh`, чистит `infra/server/cleanup.sh`, забирает `tools/ops/backup-pull.sh`,
сверяет `tools/ops/restore-drill.sh` / `restore_drill_check.py`. Стенд без сервера и Docker: подставной `docker` в PATH, каталог бэкапов — BACKUP_DIR.
Проверено: дамп и справка появляются парой и только целыми (`.part` → `mv`, упавший дамп не оставляет файла), справка не снялась — дамп всё равно есть, запрос чисел у сервера и у
репетиции один и тот же, ротация убирает справки без дампа, разбор справки не принимает обрезанное, сверка ловит недостачу строк, пропавшую таблицу и справку чужого дампа.
Запуск: python3 -m pytest tools/ops/tests/test_db_counts.py"""
from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SERVER = ROOT / "infra" / "server"
BACKUP = SERVER / "db-backup.sh"
CLEANUP = SERVER / "cleanup.sh"
DRILL = ROOT / "tools" / "ops" / "restore-drill.sh"
_spec = importlib.util.spec_from_file_location("restore_drill_check", ROOT / "tools" / "ops" / "restore_drill_check.py")
rc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rc)

FAKE_DOCKER = r'''#!/usr/bin/env python3
import os, sys
a = sys.argv[1:]
e = os.environ
open(e["FAKE_LOG"], "a").write("docker " + " ".join(a[:6]) + "\n")
if a[0] == "ps":
    print(e.get("FAKE_PS", "remlab-db\nremlab-app"))
    sys.exit(0)
if a[0] == "exec" and a[1] == "remlab-db":
    if a[2] == "pg_dump":
        sys.stdout.write("CREATE TABLE a (x int);\n-- PostgreSQL database dump complete\n")
        sys.exit(int(e.get("FAKE_DUMP_RC", "0")))
    if a[2] == "psql":
        n = int(open(e["FAKE_N"]).read() or "0") if os.path.exists(e["FAKE_N"]) else 0
        open(e["FAKE_N"], "w").write(str(n + 1))
        if e.get("FAKE_COUNTS_RC", "0") != "0":
            sys.exit(int(e["FAKE_COUNTS_RC"]))
        sys.stdout.write(e["FAKE_AFTER" if n >= 1 else "FAKE_BEFORE"] + "\n")
        sys.exit(0)
sys.exit(2)
'''
BEFORE, AFTER = "projects|10\nleads|3\nzzz|0", "projects|12\nleads|3\nzzz|0"


@pytest.fixture()
def srv(tmp_path: Path):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    d = bin_ / "docker"
    d.write_text(FAKE_DOCKER)
    d.chmod(0o755)
    bk = tmp_path / "backups"
    env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "BACKUP_DIR": str(bk), "FAKE_LOG": str(tmp_path / "docker.log"), "FAKE_N": str(tmp_path / "n"),
           "FAKE_BEFORE": BEFORE, "FAKE_AFTER": AFTER}

    class S:
        pass

    s = S()
    s.bk, s.env, s.tmp = bk, env, tmp_path
    s.run = lambda **x: subprocess.run(["bash", str(BACKUP)], env={**env, **x}, capture_output=True, text=True, timeout=60)
    return s


def only(st, pattern: str) -> Path:
    found = sorted(st.bk.glob(pattern))
    assert len(found) == 1, found
    return found[0]


# ── db-backup.sh ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_backup_writes_dump_and_sidecar_pair(srv):
    r = srv.run()
    assert r.returncode == 0, r.stderr
    dump, side = only(srv, "db-*.sql.gz"), only(srv, "db-*.counts")
    assert dump.stem.removesuffix(".sql") == side.stem
    ts, table = rc.parse_sidecar(side.read_text(encoding="utf-8"))
    assert ts == side.stem.removeprefix("db-") and table == {"projects": (10, 12), "leads": (3, 3), "zzz": (0, 0)}
    assert not list(srv.bk.glob("*.part"))
    note = (srv.bk / "backup.log").read_text(encoding="utf-8")
    assert "справка db-" in note and "(3 таблиц)" in note


def test_sidecar_has_end_marker_with_row_count(srv):
    srv.run()
    lines = only(srv, "db-*.counts").read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("# remlab db counts v1 ") and lines[-1] == "# end rows=6"
    assert lines[1] == "B|projects|10" and "A|projects|12" in lines


def test_dump_still_made_when_counts_fail(srv):
    r = srv.run(FAKE_COUNTS_RC="1")
    assert r.returncode == 0
    assert only(srv, "db-*.sql.gz") and not list(srv.bk.glob("*.counts"))
    assert "справка НЕ снята" in (srv.bk / "backup.log").read_text(encoding="utf-8")


def test_failed_pg_dump_leaves_nothing(srv):
    r = srv.run(FAKE_DUMP_RC="1")
    assert r.returncode != 0
    assert list(srv.bk.glob("db-*")) == []


def test_db_not_running_is_skipped(srv):
    r = srv.run(FAKE_PS="remlab-app")
    assert r.returncode == 0 and list(srv.bk.glob("db-*")) == []
    assert "не запущен" in (srv.bk / "backup.log").read_text(encoding="utf-8")


def test_counts_query_is_identical_to_the_drills():
    def sql(path: Path, var: str) -> str:
        m = re.search(rf'^{var}="(select table_name .*?)"$', path.read_text(encoding="utf-8"), re.M)
        assert m, (path, var)
        return m.group(1)

    assert sql(BACKUP, "COUNTS_SQL") == sql(DRILL, "counts_sql")


# ── cleanup.sh: ротация справок ─────────────────────────────────────────────────────────────────────────────────────────
def test_cleanup_removes_orphan_sidecars_and_old_parts(tmp_path):
    text = CLEANUP.read_text(encoding="utf-8")
    block = [l for l in text.splitlines() if "db-*.counts" in l or "-name 'db-*.part'" in l]
    assert len(block) == 2, block
    bk = tmp_path / "bk"
    bk.mkdir()
    old = time.time() - 3600
    (bk / "db-1.sql.gz").write_bytes(b"x")
    (bk / "db-1.counts").write_text("x")
    (bk / "db-0.counts").write_text("x")                      # дампа нет, справке час — убрать
    (bk / "db-2.counts").write_text("x")                      # дампа нет, справка свежая (дамп вот-вот встанет) — оставить
    (bk / "db-3.sql.gz.part").write_text("x")                 # свежий .part — оставить
    (bk / "db-4.sql.gz.part").write_text("x")                 # старый .part (4 ч) — убрать
    os.utime(bk / "db-0.counts", (old, old))
    os.utime(bk / "db-4.sql.gz.part", (time.time() - 4 * 3600, time.time() - 4 * 3600))
    script = "\n".join(l.replace("/opt/remlab/backups", str(bk)) for l in block)
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert sorted(p.name for p in bk.iterdir()) == ["db-1.counts", "db-1.sql.gz", "db-2.counts", "db-3.sql.gz.part"]


# ── разбор и сверка ──────────────────────────────────────────────────────────────────────────────────────────────────────
GOOD = "# remlab db counts v1 20261222-033001\nB|a|100\nB|b|0\nA|a|102\nA|b|0\n# end rows=4\n"


def test_parse_sidecar_ok_and_rejects_truncated():
    ts, t = rc.parse_sidecar(GOOD)
    assert ts == "20261222-033001" and t == {"a": (100, 102), "b": (0, 0)}
    for bad in (GOOD.replace("# end rows=4\n", ""), GOOD.replace("rows=4", "rows=5"), GOOD.replace("B|a|100", "B|a|сто"), GOOD.replace("# remlab db counts v1", "# что-то"), ""):
        with pytest.raises(ValueError):
            rc.parse_sidecar(bad)


def test_compare_prod_tolerance_and_failures():
    side = {"a": (1000, 1020), "small": (3, 3), "gone": (5, 5)}
    assert rc.compare_prod(side, {"a": 1010, "small": 3, "gone": 5}) == ([], [])
    assert rc.compare_prod(side, {"a": 995, "small": 1, "gone": 5}) == ([], [])             # в пределах допуска (1 % / 2 строки)
    f, w = rc.compare_prod(side, {"a": 900, "small": 3, "gone": 5})
    assert len(f) == 1 and "недостаёт" in f[0] and " a " in f[0]
    f, w = rc.compare_prod(side, {"a": 1010, "small": 3})
    assert len(f) == 1 and "gone" in f[0] and "нет в восстановленной" in f[0]
    f, w = rc.compare_prod(side, {"a": 1400, "small": 3, "gone": 5})
    assert f == [] and len(w) == 1 and "больше" in w[0]
    assert rc.compare_prod(side, {"a": 1010, "small": 1, "gone": 3}) == ([], [])          # малые таблицы: допуск 2 строки
    assert len(rc.compare_prod(side, {"a": 1010, "small": 0, "gone": 5})[0]) == 1
    f, w = rc.compare_prod({"t": (50, 50)}, {"t": 0})
    assert len(f) == 1


def test_dump_stamp():
    assert rc.dump_stamp("/x/db-20261222-033001.sql.gz") == "20261222-033001"
    assert rc.dump_stamp("db-20261222-033001.counts") == "20261222-033001"
    assert rc.dump_stamp("db-вчера.sql.gz") is None
