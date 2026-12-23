"""Z101 · Б6: `tools/ops/restore-drill.sh` (репетиция восстановления копии прод-базы) + `restore_drill_check.py` (сверка с базовой линией) + строка дайджеста в `dev-checks.sh`.
Стенд без Docker и без боевых данных: вместо `docker` — подмена (`DOCKER`), «дамп» — несколько строк текста, «база» — ответы подмены по переменным.
Проверено: свежесть копии по имени (не по mtime), целый gzip, дамп дописан, сбой потока и ERROR при разборе, расширения не только есть, но и отвечают, числа строк по таблицам против
базовой линии (пропажа таблицы, опустевшая таблица, пустая база — провал; сокращение — предупреждение), базовая линия не портится провалом, контейнер убирается при любом исходе,
база без сети, тревога уходит с причиной, «ok» старше 9 суток в дайджесте — предупреждение.
Запуск: python3 -m pytest tools/ops/tests/test_restore_drill.py"""
from __future__ import annotations

import gzip
import importlib.util
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
SCRIPT = OPS / "restore-drill.sh"
DEVCHECKS = OPS / "dev-checks.sh"
_spec = importlib.util.spec_from_file_location("restore_drill_check", OPS / "restore_drill_check.py")
rc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rc)

FAKE_DOCKER = r'''#!/usr/bin/env python3
import os, sys
a = sys.argv[1:]
open(os.environ["FAKE_LOG"], "a").write("docker " + " ".join(a) + "\n")
e = os.environ
if a[0] == "run":
    rc = int(e.get("FAKE_RUN_RC", "0"))
    if rc == 0 and "--rm" not in a:          # образ объявляет VOLUME каталога данных: без своего тома и без --rm Docker заводит безымянный том (по имени контейнера)
        open(e["FAKE_VOLS"], "a").write(a[a.index("--name") + 1] + "\n")
    sys.exit(rc)
if a[0] == "rm":
    flags = "".join(x[1:] for x in a[1:] if x.startswith("-") and not x.startswith("--"))
    if "v" in flags or "--volumes" in a:     # только `rm -v` убирает безымянные тома контейнера; `rm -f` без -v оставляет том
        names = [x for x in a[1:] if not x.startswith("-")]
        left = [n for n in (open(e["FAKE_VOLS"]).read().splitlines() if os.path.exists(e["FAKE_VOLS"]) else []) if n not in names]
        open(e["FAKE_VOLS"], "w").write("".join(n + "\n" for n in left))
    sys.exit(0)
if a[0] == "exec":
    rest = a[1:]
    if rest[0] == "-i":
        rest = rest[1:]
        if "ON_ERROR_STOP=1" in rest:      # прогон миграций db/init (Б6б): склеиваем всё, что пришло, в FAKE_MIG; файл с BOOM падает как настоящая миграция
            data = sys.stdin.buffer.read()
            open(e["FAKE_MIG"], "ab").write(data)
            if b"BOOM" in data:
                sys.stderr.write("psql:001-x.sql:3: ERROR:  syntax error at or near \"BOOM\"\n")
                sys.exit(3)
            sys.exit(0)
        open(os.environ["FAKE_STDIN"], "wb").write(sys.stdin.buffer.read())
        if e.get("FAKE_ERRORS"):
            sys.stderr.write("ERROR:  relation \"x\" does not exist\n")
        sys.exit(int(e.get("FAKE_PSQL_RC", "0")))
    cmd = rest[1:]
    if cmd[0] == "pg_isready":
        sys.exit(int(e.get("FAKE_READY_RC", "0")))
    sql = cmd[cmd.index("-c") + 1] if "-c" in cmd else ""
    if "pg_extension" in sql:
        print(e.get("FAKE_EXTS", "pg_trgm,plpgsql,vector"))
    elif "<->" in sql:
        print(e.get("FAKE_PROBE", "1,1"))
    elif "query_to_xml" in sql:
        n = int(open(e["FAKE_CN"]).read() or "0") if os.path.exists(e["FAKE_CN"]) else 0
        open(e["FAKE_CN"], "w").write(str(n + 1))
        src = e.get("FAKE_COUNTS2") if n >= 1 and e.get("FAKE_COUNTS2") else e["FAKE_COUNTS"]      # второй подсчёт — после миграций
        sys.stdout.write(open(src).read())
        sys.exit(int(e.get("FAKE_COUNTS_RC", "0")))
    sys.exit(0)
sys.exit(2)
'''
FOOTER = "\n--\n-- PostgreSQL database dump complete\n--\n"


def counts(n_tables: int = 16, rows: int = 5, **over: int) -> str:
    d = {f"t{i:02d}": rows for i in range(n_tables)}
    d.update(over)
    return "".join(f"{k}|{v}\n" for k, v in d.items())


def stamp(hours_ago: float = 3) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).strftime("%Y%m%d-%H%M%S")


@pytest.fixture()
def st(tmp_path: Path):
    dst = tmp_path / "backups"
    dst.mkdir()
    dk = tmp_path / "docker"
    dk.write_text(FAKE_DOCKER)
    dk.chmod(0o755)
    al = tmp_path / "alert.sh"
    al.write_text('#!/bin/bash\necho "$1" >> "$ALERT_LOG"\n')
    log, alog = tmp_path / "docker.log", tmp_path / "alert.log"
    cf = tmp_path / "counts.txt"
    cf.write_text(counts())
    env = {**os.environ, "DST": str(dst), "DOCKER": str(dk), "ALERT": str(al), "ALERT_LOG": str(alog), "FAKE_LOG": str(log), "FAKE_STDIN": str(tmp_path / "stdin.sql"),
           "FAKE_COUNTS": str(cf), "DRILL_WAIT": "0", "FAKE_MIG": str(tmp_path / "mig.sql"), "FAKE_CN": str(tmp_path / "cn"), "FAKE_VOLS": str(tmp_path / "vols.txt")}
    for k in ("FAKE_COUNTS2", "DRILL_MIGRATE", "DRILL_DB_INIT", "DRILL_MIGRATE_WARN_S", "FAKE_ERRORS", "FAKE_PSQL_RC", "FAKE_RUN_RC", "FAKE_READY_RC", "FAKE_EXTS", "FAKE_PROBE", "FAKE_COUNTS_RC", "DRILL_RESET"):
        env.pop(k, None)

    class S:
        pass

    s = S()
    s.dst, s.env, s.log, s.alog, s.cf, s.tmp = dst, env, log, alog, cf, tmp_path
    s.base = dst / "drill-baseline.tsv"
    s.dlog = dst / "drill.log"

    def put(name: str | None = None, body: bytes | None = None, hours_ago: float = 3) -> Path:
        p = dst / (name or f"db-{stamp(hours_ago)}.sql.gz")
        p.write_bytes(gzip.compress(body if body is not None else (b"CREATE TABLE t (a int);\n" + FOOTER.encode())))
        return p

    def run(**extra):
        return subprocess.run(["bash", str(SCRIPT)], env={**env, **extra}, capture_output=True, text=True, timeout=120)

    def text(p: Path) -> str:
        return p.read_text(encoding="utf-8") if p.exists() else ""

    s.put, s.run, s.text = put, run, text
    return s


def calls(st) -> list[str]:
    return st.text(st.log).splitlines()


# ── удачный путь ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_ok_first_run_writes_baseline_and_log(st):
    st.put()
    r = st.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert " ok db-" in st.text(st.dlog) and "первая репетиция" in st.text(st.dlog)
    assert st.text(st.base).count("\n") == 16 and "t00\t5" in st.text(st.base)
    assert st.text(st.alog) == ""


def test_dump_reaches_psql_and_database_has_no_network(st):
    st.put(body=b"SELECT 1;\n" + FOOTER.encode())
    assert st.run().returncode == 0
    assert "SELECT 1;" in st.text(st.tmp / "stdin.sql")
    run_line = next(l for l in calls(st) if l.startswith("docker run"))
    assert "--network none" in run_line and "--memory 1g" in run_line and "pgvector/pgvector:pg17" in run_line


def test_second_run_compares_with_baseline_and_container_is_removed(st):
    st.put()
    assert st.run().returncode == 0
    st.cf.write_text(counts(rows=7))   # рост — норма
    r = st.run()
    assert r.returncode == 0 and "база сравнения: есть (16 таблиц)" in st.text(st.dlog)
    assert "t00\t7" in st.text(st.base)
    assert calls(st)[-1].startswith("docker rm -f")


def test_new_tables_are_fine(st):
    st.put()
    assert st.run().returncode == 0
    st.cf.write_text(counts() + "новая|3\n")
    assert st.run().returncode == 0


# ── копия: свежесть и целостность ────────────────────────────────────────────────────────────────────────────────────────
def test_no_dumps(st):
    r = st.run()
    assert r.returncode == 1 and "нет дампов" in st.text(st.dlog) and "нет дампов" in st.text(st.alog)
    assert not any(l.startswith("docker run") for l in calls(st))


def test_stale_dump_by_name_even_if_mtime_is_fresh(st):
    p = st.put(hours_ago=24 * 5)
    os.utime(p, None)   # mtime — только что (забор rsync, touch): по имени копия всё равно старая
    r = st.run()
    assert r.returncode == 1 and "свежей копии нет" in st.text(st.dlog)
    assert not any(l.startswith("docker run") for l in calls(st))


def test_newest_by_name_is_used(st):
    st.put(name=f"db-{stamp(30)}.sql.gz", body=b"OLD;\n" + FOOTER.encode())
    st.put(name=f"db-{stamp(2)}.sql.gz", body=b"NEW;\n" + FOOTER.encode())
    assert st.run().returncode == 0
    assert "NEW;" in st.text(st.tmp / "stdin.sql") and "OLD;" not in st.text(st.tmp / "stdin.sql")


def test_bad_name(st):
    st.put(name="db-вчера.sql.gz")
    r = st.run()
    assert r.returncode == 1 and "имя копии не по форме" in st.text(st.dlog)


def test_corrupt_gzip(st):
    p = st.dst / f"db-{stamp()}.sql.gz"
    p.write_bytes(gzip.compress(b"x" * 5000 + FOOTER.encode())[:-20])
    r = st.run()
    assert r.returncode == 1 and "повреждена" in st.text(st.dlog)
    assert not any(l.startswith("docker run") for l in calls(st))


def test_truncated_dump_valid_gzip_is_caught(st):
    """pg_dump упал посреди, gzip дописан честно: файл «целый», но «dump complete» в конце нет."""
    st.put(body=b"CREATE TABLE t (a int);\nCOPY t FROM stdin;\n1\n2\n")
    r = st.run()
    assert r.returncode == 1 and "оборвана" in st.text(st.dlog) and "оборвана" in st.text(st.alog)
    assert not any(l.startswith("docker run") for l in calls(st))


# ── восстановление ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_psql_error_fails_with_reason(st):
    st.put()
    r = st.run(FAKE_ERRORS="1")
    assert r.returncode == 1 and "ошибок при восстановлении: 1" in st.text(st.dlog)
    assert calls(st)[-1].startswith("docker rm -f")


def test_psql_nonzero_exit_fails(st):
    st.put()
    r = st.run(FAKE_PSQL_RC="3")
    assert r.returncode == 1 and "psql завершился с кодом 3" in st.text(st.dlog)


def test_container_start_fail_and_not_ready(st):
    st.put()
    assert st.run(FAKE_RUN_RC="1").returncode == 1
    assert "не запустился контейнер" in st.text(st.dlog)
    assert st.run(FAKE_READY_RC="1").returncode == 1
    assert "база не поднялась" in st.text(st.dlog)


def test_extension_missing_or_not_working(st):
    st.put()
    assert st.run(FAKE_EXTS="plpgsql,vector").returncode == 1
    assert "нет расширения pg_trgm" in st.text(st.dlog)
    assert st.run(FAKE_PROBE="ERROR").returncode == 1
    assert "отвечают не так" in st.text(st.dlog)


# ── числа строк и базовая линия ──────────────────────────────────────────────────────────────────────────────────────────
def test_empty_database_fails_on_first_run(st):
    st.put()
    st.cf.write_text(counts(rows=0))
    r = st.run()
    assert r.returncode == 1 and "пустая база" in st.text(st.dlog)
    assert not st.base.exists()


def test_too_few_tables(st):
    st.put()
    st.cf.write_text(counts(n_tables=10))
    assert st.run().returncode == 1
    assert "таблиц 10" in st.text(st.dlog)


def test_vanished_table_fails_and_baseline_is_kept(st):
    st.put()
    assert st.run().returncode == 0
    before = st.text(st.base)
    st.cf.write_text(counts(n_tables=15))   # t15 пропала
    r = st.run()
    assert r.returncode == 1 and "пропали таблицы" in st.text(st.dlog) and "t15" in st.text(st.dlog)
    assert st.text(st.base) == before


def test_vanished_table_accepted_with_reset(st):
    st.put()
    assert st.run().returncode == 0
    st.cf.write_text(counts(n_tables=15))
    r = st.run(DRILL_RESET="1")
    assert r.returncode == 0 and st.text(st.base).count("\n") == 15


def test_table_emptied_fails(st):
    st.put()
    st.cf.write_text(counts(rows=20))
    assert st.run().returncode == 0
    st.cf.write_text(counts(rows=20, t03=0))
    r = st.run()
    assert r.returncode == 1 and "таблица t03 пуста" in st.text(st.dlog)


def test_shrink_is_a_warning_not_a_failure(st):
    st.put()
    st.cf.write_text(counts(t05=1000))
    assert st.run().returncode == 0
    st.cf.write_text(counts(t05=300))
    r = st.run()
    assert r.returncode == 0
    last = st.text(st.dlog).strip().splitlines()[-1]
    assert " ok " in last and "warn=таблица t05 сократилась с 1000 до 300" in last
    assert "🟡" in st.text(st.alog) and "t05" in st.text(st.alog)


def test_garbage_counts_fail_not_ok(st):
    st.put()
    st.cf.write_text("что-то странное\n")
    r = st.run()
    assert r.returncode == 1 and "нечитаем" in st.text(st.dlog)
    st.cf.write_text(counts())
    assert st.run(FAKE_COUNTS_RC="1").returncode == 1


# ── сама сверка ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_compare_rules():
    base = {f"t{i}": 50 for i in range(20)} | {"big": 1000}
    assert rc.compare(base, dict(base)) == ([], [])
    f, w = rc.compare(base, {k: v for k, v in base.items() if k != "t1"})
    assert len(f) == 1 and "t1" in f[0]
    assert rc.compare(base, {k: v for k, v in base.items() if k != "t1"}, reset=True) == ([], [])
    f, w = rc.compare(base, base | {"t2": 0})
    assert f == ["таблица t2 пуста (при прошлой репетиции 50 строк)"]
    f, w = rc.compare(base, base | {"big": 499})
    assert f == [] and len(w) == 1
    f, w = rc.compare(base, base | {"big": 500})
    assert f == [] and w == []
    assert rc.compare({}, {f"t{i}": 0 for i in range(20)})[0] == ["восстановилась пустая база: во всех таблицах ноль строк"]
    assert rc.compare({"a": 3}, {"a": 0, **{f"t{i}": 1 for i in range(20)}}) == ([], [])   # было < 10 строк — пустой быть может


def test_parse_counts():
    assert rc.parse_counts("a|1\nb\t2\n\n") == {"a": 1, "b": 2}
    with pytest.raises(ValueError):
        rc.parse_counts("a|x\n")
    with pytest.raises(ValueError):
        rc.parse_counts("просто текст\n")


# ── дайджест (dev-checks.sh) ─────────────────────────────────────────────────────────────────────────────────────────────
def devcheck_lines(tmp: Path, drill_line: str | None, mig_line: str | None = None):
    home = tmp / "home"
    (home / "remlab-backups").mkdir(parents=True)
    if drill_line is not None:
        (home / "remlab-backups" / "drill.log").write_text(drill_line + "\n")
    if mig_line is not None:
        (home / "remlab-backups" / "drill-migracii.log").write_text(mig_line + "\n")
    env = {**os.environ, "HOME": str(home), "REMLAB_TMP": str(tmp / "rt"), "DEV_DISK_WARN": "101", "DEV_TMP_WARN": "101"}
    r = subprocess.run(["bash", str(DEVCHECKS)], env=env, capture_output=True, text=True, timeout=120)
    return [l for l in r.stdout.splitlines() if "репетиц" in l or "restore_drill" in l or "миграци" in l]


def iso(days_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_digest_fresh_ok_old_ok_fail_and_warn(tmp_path):
    t2 = iso(2)
    assert devcheck_lines(tmp_path / "a", f"{t2} ok db-x.sql.gz за 5 с: таблиц 16") == [f"репетиция восстановления: {t2}"]
    old = devcheck_lines(tmp_path / "b", f"{iso(40)} ok db-x.sql.gz за 5 с: таблиц 16")
    assert len(old) == 1 and old[0].startswith("WARN:restore_drill:") and "крон не идёт" in old[0]
    bad = devcheck_lines(tmp_path / "c", f"{iso(1)} FAIL копия оборвана")
    assert len(bad) == 1 and bad[0].startswith("WARN:restore_drill:") and "не прошла" in bad[0]
    none = devcheck_lines(tmp_path / "d", None)
    assert len(none) == 1 and none[0].startswith("WARN:restore_drill:")
    wr = devcheck_lines(tmp_path / "e", f"{iso(1)} ok db-x.sql.gz за 5 с: таблиц 16 warn=таблица t05 сократилась с 1000 до 300")
    assert any(l.startswith("WARN:restore_drill_warn:") and "t05" in l for l in wr)


# ── Б6а: справка чисел строк прода (db-<ts>.counts рядом с копией) ───────────────────────────────────────────────────────
def sidecar_for(dump: Path, before: str, after: str | None = None, ts: str | None = None, end: bool = True) -> Path:
    after = after if after is not None else before
    stamp_ = ts or dump.name.removeprefix("db-").removesuffix(".sql.gz")
    rows = [f"B|{l}" for l in before.split()] + [f"A|{l}" for l in after.split()]
    body = f"# remlab db counts v1 {stamp_}\n" + "".join(r + "\n" for r in rows) + (f"# end rows={len(rows)}\n" if end else "")
    p = dump.with_name(dump.name.removesuffix(".sql.gz") + ".counts")
    p.write_text(body, encoding="utf-8")
    return p


def prod16(rows: int = 5) -> str:
    return " ".join(f"t{i:02d}|{rows}" for i in range(16))


def test_sidecar_absent_is_noted_and_does_not_fail(st):
    st.put()
    r = st.run()
    assert r.returncode == 0 and "справка=нет" in st.text(st.dlog)


def test_sidecar_matches_restored(st):
    d = st.put()
    sidecar_for(d, prod16(5))
    r = st.run()
    assert r.returncode == 0, r.stdout
    assert "справка=сверена с продом (16 таблиц)" in st.text(st.dlog)


def test_sidecar_shortfall_fails_even_on_first_run(st):
    """Репетиция без базовой линии, но со справкой прода: недостача строк видна сразу."""
    d = st.put()
    sidecar_for(d, prod16(500))   # на проде по 500, восстановилось по 5
    r = st.run()
    assert r.returncode == 1 and "не сходится с продом" in st.text(st.dlog) and "недостаёт" in st.text(st.dlog)
    assert not st.base.exists()


def test_sidecar_missing_table_fails(st):
    d = st.put()
    sidecar_for(d, prod16(5) + " lost_table|7")
    r = st.run()
    assert r.returncode == 1 and "lost_table" in st.text(st.dlog)


def test_sidecar_of_another_dump_fails(st):
    d = st.put()
    sidecar_for(d, prod16(5), ts="20200101-000000")
    r = st.run()
    assert r.returncode == 1 and "для другого дампа" in st.text(st.dlog)


def test_truncated_sidecar_fails_not_ok(st):
    d = st.put()
    sidecar_for(d, prod16(5), end=False)
    r = st.run()
    assert r.returncode == 1 and "нечитаема" in st.text(st.dlog)


def test_sidecar_tolerates_live_database_drift(st):
    d = st.put()
    sidecar_for(d, prod16(5), after=" ".join(f"t{i:02d}|6" for i in range(16)))   # ночью строки добавлялись: снимок между 5 и 6
    assert st.run().returncode == 0


def test_sidecar_extra_rows_is_a_warning(st):
    d = st.put()
    st.cf.write_text(counts(rows=100))
    sidecar_for(d, prod16(50))
    r = st.run()
    assert r.returncode == 0
    last = st.text(st.dlog).strip().splitlines()[-1]
    assert "warn=" in last and "строк больше, чем было на проде" in last


# ── Б6б: миграции db/init на восстановленной копии (--migracii) ──────────────────────────────────────────────────────────
def init_dir(st, **files: str) -> Path:
    d = st.tmp / "init"
    d.mkdir(exist_ok=True)
    for name, body in (files or {"001-a": "create table if not exists a (x int);", "002-b": "create table if not exists b (x int);"}).items():
        (d / f"{name}.sql").write_text(body + "\n")
    return d


def mig(st, *args, **extra):
    d = extra.pop("init", None) or init_dir(st)
    return st.run_args(list(args) or ["--migracii"], DRILL_DB_INIT=str(d), **extra)


@pytest.fixture()
def stm(st):
    def run_args(args, **extra):
        return subprocess.run(["bash", str(SCRIPT), *args], env={**st.env, **extra}, capture_output=True, text=True, timeout=120)

    st.run_args = run_args
    st.mlog, st.mout = st.dst / "drill-migracii.log", st.dst / "drill-migracii.out"
    return st


def test_default_run_does_not_touch_migrations(st):
    st.put()
    assert st.run(DRILL_DB_INIT=str(init_dir(st))).returncode == 0
    assert not (st.tmp / "mig.sql").exists() and not (st.dst / "drill-migracii.log").exists()


def test_migrations_run_twice_on_the_restored_copy(stm):
    stm.put()
    r = mig(stm)
    assert r.returncode == 0, r.stdout + r.stderr
    sql = (stm.tmp / "mig.sql").read_text()
    assert sql.count("create table if not exists a") == 2 and sql.count("create table if not exists b") == 2      # два прохода, оба файла
    assert sql.index("exists a") < sql.index("exists b")
    assert "ok" in stm.text(stm.mlog) and "(2 прохода)" in stm.text(stm.mlog) and "строки не потеряны" in stm.text(stm.mlog)
    assert "ok миграции" in r.stdout
    assert stm.text(stm.alog) == ""


def test_migrations_go_to_the_same_container_without_network(stm):
    stm.put()
    mig(stm)
    c = calls(stm)
    run_i = [i for i, l in enumerate(c) if l.startswith("docker run")]
    migs = [i for i, l in enumerate(c) if "ON_ERROR_STOP=1" in l]
    rm = [i for i, l in enumerate(c) if l.startswith("docker rm")]
    assert len(run_i) == 1 and len(migs) == 4 and "remlab-restore-drill" in c[migs[0]]          # 2 прохода × 2 файла
    assert rm[-1] > migs[-1]                                                                      # контейнер жив, пока идут миграции
    assert sum(1 for l in c if l.startswith("docker rm")) >= 2


def test_migration_failure_names_file_and_error_and_alerts(stm):
    stm.put()
    d = init_dir(stm, **{"001-a": "create table if not exists a (x int);", "002-b": "BOOM;"})
    r = mig(stm, init=d)
    assert r.returncode == 1
    log = stm.text(stm.mlog)
    assert "FAIL" in log and "002-b.sql" in log and "syntax error" in log and "проход 1 из 2" in log
    assert "миграций db/init" in stm.text(stm.alog) and "002-b.sql" in stm.text(stm.alog)
    assert "ok" in stm.text(stm.dlog)                       # саму репетицию восстановления провал миграций не отменяет
    assert "BOOM" in stm.text(stm.mout)


def test_migration_that_loses_rows_fails(stm):
    stm.put()
    stm.cf2 = stm.tmp / "counts2.txt"
    stm.cf2.write_text(counts(t03=2))                       # было 5
    r = mig(stm, FAKE_COUNTS2=str(stm.cf2))
    assert r.returncode == 1 and "t03" in stm.text(stm.mlog) and "строк меньше" in stm.text(stm.mlog)
    assert "миграций" in stm.text(stm.alog)


def test_migration_that_drops_a_table_fails(stm):
    stm.put()
    stm.cf2 = stm.tmp / "counts2.txt"
    stm.cf2.write_text(counts(n_tables=15))
    r = mig(stm, FAKE_COUNTS2=str(stm.cf2))
    assert r.returncode == 1 and "таблица t15 пропала" in stm.text(stm.mlog)


def test_new_tables_after_migrations_are_listed_not_failed(stm):
    stm.put()
    stm.cf2 = stm.tmp / "counts2.txt"
    stm.cf2.write_text(counts(zzz_new=0, aaa_new=0))
    r = mig(stm, FAKE_COUNTS2=str(stm.cf2))
    assert r.returncode == 0 and "новые: aaa_new, zzz_new" in stm.text(stm.mlog) and "16→18" in stm.text(stm.mlog)


def test_baseline_is_not_changed_by_migrations(stm):
    stm.put()
    stm.cf2 = stm.tmp / "counts2.txt"
    stm.cf2.write_text(counts(zzz_new=0))
    mig(stm, FAKE_COUNTS2=str(stm.cf2))
    assert "zzz_new" not in stm.text(stm.base)


def test_slow_migrations_warn(stm):
    stm.put()
    r = mig(stm, DRILL_MIGRATE_WARN_S="-1")
    assert r.returncode == 0 and "warn=миграции идут" in stm.text(stm.mlog) and "долго" in stm.text(stm.alog)


def test_migrations_are_skipped_when_restore_failed(stm):
    stm.put(body=b"CREATE TABLE t (a int);\n")             # дамп оборван
    r = mig(stm)
    assert r.returncode == 1 and not (stm.tmp / "mig.sql").exists() and not stm.mlog.exists()


def test_env_flag_equals_cli_flag(stm):
    stm.put()
    r = stm.run_args([], DRILL_MIGRATE="1", DRILL_DB_INIT=str(init_dir(stm)))
    assert r.returncode == 0 and "ok" in stm.text(stm.mlog)


def test_missing_migrations_dir_fails_and_unknown_arg_rejected(stm):
    stm.put()
    r = stm.run_args(["--migracii"], DRILL_DB_INIT=str(stm.tmp / "net-takoj"))
    assert r.returncode == 1 and "нет папки миграций" in stm.text(stm.mlog)
    assert stm.run_args(["--chto-to"]).returncode == 2


def test_real_db_init_dir_is_what_the_drill_applies_by_default():
    text = SCRIPT.read_text(encoding="utf-8")
    assert 'INIT=${DRILL_DB_INIT:-$HERE/../../db/init}' in text
    assert (OPS.parents[1] / "db" / "init").is_dir() and (OPS.parent / "apply-db-init.sh").is_file()


def test_migrated_check_unit():
    assert rc.compare_migrated({"a": 5, "b": 0}, {"a": 5, "b": 3, "c": 0}) == ([], ["c"])
    f, new = rc.compare_migrated({"a": 5, "b": 1}, {"a": 4})
    assert len(f) == 2 and "a" in f[0] and "b" in f[1] and new == []


def test_digest_migrations_line(tmp_path):
    t2 = iso(1)
    ok = f"{t2} ok db-x.sql.gz за 9 с (2 прохода): миграции: таблиц 16→17"
    base = f"{t2} ok db-x.sql.gz за 5 с: таблиц 16"
    assert devcheck_lines(tmp_path / "a", base) == [f"репетиция восстановления: {t2}"]                                         # не прогоняли — молчим
    assert devcheck_lines(tmp_path / "b", base, ok)[-1] == f"миграции db/init на копии прода: {t2} ok"
    slow = devcheck_lines(tmp_path / "c", base, ok + " warn=миграции идут 200 с")[-1]
    assert slow.startswith("WARN:restore_drill_migracii:") and "200 с" in slow
    bad = devcheck_lines(tmp_path / "d", base, f"{t2} FAIL проход 1 из 2 упал на 003-x.sql")[-1]
    assert bad.startswith("WARN:restore_drill_migracii:") and "003-x.sql" in bad


# ── Тома: репетиция не оставляет безымянных томов (23.12, диск pakardev: 38 томов без контейнера, 10,9 ГБ) ─────────────────────────────────
# Образ pgvector/postgres объявляет VOLUME каталога данных: `docker run` без своего `-v`/`--rm` заводит безымянный том, а `docker rm -f` без `-v` его оставляет.
# Подмена docker ведёт учёт таких томов (FAKE_VOLS): `run` без --rm — том есть, `rm -v` — тома нет, `rm -f` без -v — том остаётся.
def vols(st) -> list[str]:
    return st.text(st.tmp / "vols.txt").splitlines()


def test_stand_models_the_leak(st):
    """Сама подмена честная: без -v том остаётся, с -v — уходит (иначе тесты ниже ничего не проверяют)."""
    dk = st.env["DOCKER"]
    e = {**st.env}
    subprocess.run([dk, "run", "-d", "--name", "x1", "img"], env=e, check=True)
    subprocess.run([dk, "rm", "-f", "x1"], env=e, check=True)
    assert vols(st) == ["x1"]
    subprocess.run([dk, "rm", "-f", "-v", "x1"], env=e, check=True)
    assert vols(st) == []
    subprocess.run([dk, "run", "-d", "--rm", "--name", "x2", "img"], env=e, check=True)
    assert vols(st) == []                                       # --rm: том уходит вместе с контейнером


def test_no_volume_left_after_ok_runs(st):
    st.put()
    assert st.run().returncode == 0 and st.run().returncode == 0
    assert any(l.startswith("docker run") for l in calls(st))
    assert vols(st) == []


def test_no_volume_left_after_failures(st):
    st.put()
    assert st.run(FAKE_PSQL_RC="3").returncode == 1            # сбой при подаче дампа
    assert vols(st) == []
    assert st.run(FAKE_READY_RC="1", DRILL_WAIT="0").returncode == 1    # база не поднялась
    assert vols(st) == []
    assert st.run(FAKE_EXTS="plpgsql").returncode == 1         # нет расширения
    assert vols(st) == []


def test_no_volume_left_after_migrations(stm):
    stm.put()
    assert mig(stm).returncode == 0
    assert any(l.startswith("docker run") for l in calls(stm)) and vols(stm) == []
    d = init_dir(stm, **{"001-x": "BOOM"})
    assert mig(stm, init=d).returncode == 1                     # миграция упала — контейнер и том всё равно убраны
    assert vols(stm) == []


def test_every_docker_rm_in_the_script_removes_the_volume():
    import re
    rms = [l for l in SCRIPT.read_text(encoding="utf-8").splitlines() if re.search(r'"\$DOCKER"\s+rm\b', l) and not l.lstrip().startswith("#")]
    assert rms, "в скрипте нет docker rm — тест устарел"
    assert all(re.search(r'\srm\s+(-\w*v\w*|--volumes)\b|\srm\s+-f\s+-v\b', l) for l in rms), rms
