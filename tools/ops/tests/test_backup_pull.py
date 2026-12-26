"""Z101 (блокер Astra Б3): `tools/ops/backup-pull.sh` работает ТОЛЬКО через rsync под ограниченным ключом (`rrsync -ro <каталог бэкапов>`).

Стенд без сети: вместо ssh — оболочка-подмена, которая отдаёт команду настоящему `rrsync -ro` на локальном каталоге
(так же, как sshd отдаёт SSH_ORIGINAL_COMMAND ключу с `command="rrsync -ro …"`). Всё, что не rsync-чтение, rrsync отвергает.
Восстановление копии в Postgres — по желанию: задайте Z101_PG=<имя контейнера с postgres> (user remlab, как в e2e-стенде).
Запуск: python3 -m pytest tools/ops/tests/test_backup_pull.py"""
from __future__ import annotations

import gzip
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "backup-pull.sh"
pytestmark = pytest.mark.skipif(not (shutil.which("rrsync") and shutil.which("rsync")), reason="нужны rsync и rrsync")

SHIM = """#!/bin/bash
# подмена ssh: всё после имени хоста — команда; её получает rrsync -ro, как у ключа с command="rrsync -ro …"
while [ $# -gt 0 ] && [ "$1" != rsync ]; do shift; done
echo "$*" >> "$SHIM_LOG"
SSH_ORIGINAL_COMMAND="$*" exec rrsync -ro "$SHIM_ROOT"
"""
SHIM_RAW = """#!/bin/bash
# то же, но команду берёт целиком (как делал прежний скрипт: ssh host 'ls -t …') — для проверки, что rrsync такое не пускает
args=("$@"); cmd="${args[$#-1]}"
echo "$cmd" >> "$SHIM_LOG"
SSH_ORIGINAL_COMMAND="$cmd" exec rrsync -ro "$SHIM_ROOT"
"""


@pytest.fixture()
def st(tmp_path: Path):
    root, dst, log = tmp_path / "srv", tmp_path / "dst", tmp_path / "shim.log"
    root.mkdir()
    shim = tmp_path / "shim.sh"
    shim.write_text(SHIM)
    shim.chmod(0o755)
    raw = tmp_path / "ssh"          # назван ssh — для проверки прежнего вида команд
    raw.write_text(SHIM_RAW)
    raw.chmod(0o755)
    alert = tmp_path / "alert.sh"
    alert.write_text('#!/bin/bash\necho "${ALERT_TO:-owner}|$1" >> "$ALERT_LOG"\n')      # адресат (Z102): ALERT_TO=director — журнал директора, иначе владельцу
    env = {**os.environ, "SRV": "backup@test", "DST": str(dst), "RSYNC_RSH": str(shim), "SHIM_LOG": str(log), "SHIM_ROOT": str(root),
           "ALERT": str(alert), "ALERT_LOG": str(tmp_path / "alert.log")}
    return type("S", (), {"root": root, "dst": dst, "log": log, "env": env, "tmp": tmp_path, "raw": raw, "alert": tmp_path / "alert.log"})


def dump(root: Path, name: str, body: bytes, age_h: float):
    p = root / name
    p.write_bytes(gzip.compress(body))
    t = time.time() - age_h * 3600
    os.utime(p, (t, t))
    return p


def run(st, **extra):
    return subprocess.run(["bash", str(SCRIPT)], env={**st.env, **extra}, capture_output=True, text=True, timeout=120)


def plog(st) -> str:
    return (st.dst / "pull.log").read_text()


def test_zabor_svezhej_kopii_cherez_rsync(st):
    dump(st.root, "db-20261205-033001.sql.gz", b"-- old\n" * 3000, 70)
    dump(st.root, "db-20261207-033001.sql.gz", b"-- new\n" * 3000, 5)
    (st.root / "crontab-x.bak").write_text("не дамп")
    r = run(st)
    assert r.returncode == 0, r.stderr
    got = st.dst / "db-20261207-033001.sql.gz"
    assert got.is_file() and gzip.decompress(got.read_bytes()).startswith(b"-- new")
    assert not (st.dst / "db-20261205-033001.sql.gz").exists()         # берётся только самая свежая
    assert not (st.dst / "crontab-x.bak").exists()
    assert " ok db-20261207-033001.sql.gz " in plog(st)
    assert not st.alert.exists()


def test_tolko_rsync_chtenie_nikakih_udalyonnyh_komand(st):
    dump(st.root, "db-20261207-033001.sql.gz", b"x" * 5000, 2)
    assert run(st).returncode == 0
    cmds = st.log.read_text().strip().splitlines()
    assert len(cmds) == 2                                                # список + забор
    assert all(c.startswith("rsync --server --sender ") for c in cmds), cmds
    assert not any(w in c for c in cmds for w in (" ls ", "stat", "date", "scp", "sudo"))


def test_rrsync_ro_ne_pustit_prezhnie_komandy(st):
    """Контроль: прежние `ssh host 'ls -t …'`, `stat`, `scp -f` (так ходил старый скрипт) под rrsync -ro не работают."""
    dump(st.root, "db-20261207-033001.sql.gz", b"x" * 5000, 2)
    for cmd in ("ls -t /opt/remlab/backups/db-*.sql.gz | head -1", "stat -c %Y /opt/remlab/backups/x", "echo $(date +%s)", "scp -f /opt/remlab/backups/x"):
        r = subprocess.run([str(st.raw), "-p", "22222", "root@x", cmd], env=st.env, capture_output=True, text=True)
        assert r.returncode != 0 and "does not run rsync" in (r.stdout + r.stderr), (cmd, r.stdout, r.stderr)


def test_rrsync_ro_ne_dast_pisat_i_vyjti_iz_kataloga(st):
    dump(st.root, "db-20261207-033001.sql.gz", b"x" * 5000, 2)
    (st.tmp / "tajna.txt").write_text("вне каталога бэкапов")
    out = subprocess.run(["rsync", "-e", st.env["RSYNC_RSH"], "backup@test:../tajna.txt", str(st.tmp / "x.txt")], env=st.env, capture_output=True, text=True)
    assert out.returncode != 0 and not (st.tmp / "x.txt").exists()
    up = subprocess.run(["rsync", "-e", st.env["RSYNC_RSH"], str(st.tmp / "tajna.txt"), "backup@test:zalito.txt"], env=st.env, capture_output=True, text=True)
    assert up.returncode != 0 and not (st.root / "zalito.txt").exists()   # -ro: запись запрещена


def test_staryj_dump_trevoga(st):
    dump(st.root, "db-20261205-033001.sql.gz", b"x" * 5000, 40)
    r = run(st)
    assert r.returncode == 1 and "FAIL свежему дампу на сервере 40 ч" in plog(st)
    assert "бэкап прод-базы не скопирован" in st.alert.read_text()
    assert not list(st.dst.glob("db-*"))


def test_net_dampov_trevoga(st):
    (st.root / "crontab-x.bak").write_text("x")
    r = run(st)
    assert r.returncode == 1 and "FAIL на сервере нет дампов" in plog(st) and st.alert.exists()


def test_server_ne_otvetil(st):
    r = run(st, SHIM_ROOT=str(st.tmp / "net-takoj-papki"))
    assert r.returncode == 1 and "FAIL сервер не ответил" in plog(st) and st.alert.exists()


def alerts(st) -> list:
    return st.alert.read_text().splitlines() if st.alert.exists() else []


def test_pervaya_osechka_direktoru_ne_vladeltsu(st):
    """Z102 (22.12): разовая осечка — строкой директору, владельцу в Telegram не идёт."""
    r = run(st)                                                       # на сервере пусто → сбой «нет дампов»
    a = alerts(st)
    assert r.returncode == 1 and len(a) == 1 and a[0].startswith("director|") and "бэкап прод-базы не скопирован" in a[0], a
    assert (st.dst / "fail-streak").read_text().split()[1] == "1"


def test_vtoraya_noch_podryad_vladeltsu_prostymi_slovami(st):
    st.dst.mkdir()
    (st.dst / "fail-streak").write_text("2020-01-01 1\n")             # вчера (любые другие сутки) — сбой был
    r = run(st)
    a = alerts(st)
    # владельцу простыми словами + (Z102 26.12) та же ночь строкой директору: раньше он узнавал о второй ночи только от владельца
    assert r.returncode == 1 and len(a) == 2 and a[0].startswith("owner|") and a[1].startswith("director|"), a
    assert "2 дн. подряд" in a[0] and "Копия базы сайта вне сервера" in a[0] and "rsync" not in a[0].split("причина")[0]
    assert "2 дн. подряд" in a[1] and "владельцу в Telegram ушло" in a[1]
    assert (st.dst / "fail-streak").read_text().split()[1] == "2"


def _plog_write(st, *lines):
    st.dst.mkdir(exist_ok=True)
    (st.dst / "pull.log").write_text("".join(x + "\n" for x in lines))


def test_schet_po_zhurnalu_a_ne_tolko_po_faylu(st):
    """Z102 (26.12): 22.12 сбой был при прежнем скрипте (файла fail-streak ещё не было) — файл начал счёт с 23.12 и показал «4» при пяти ночах."""
    _plog_write(st,
                "2026-12-21T04:15:08Z ok db-20261221-033002.sql.gz 49M",
                "2026-12-22T04:15:01Z FAIL сервер не ответил (rsync --list-only)",
                "2026-12-23T04:15:02Z FAIL сервер не ответил (rsync --list-only)",
                "2026-12-24T04:15:02Z FAIL сервер не ответил (rsync --list-only)",
                "2026-12-25T04:15:02Z FAIL сервер не ответил (rsync --list-only)")
    (st.dst / "fail-streak").write_text("2026-12-25 3\n")            # файл отстаёт на ночь, как на проде
    run(st)                                                           # сегодняшний сбой — пятая ночь
    a = alerts(st)
    assert "5 дн. подряд" in a[0], a
    assert (st.dst / "fail-streak").read_text().split()[1] == "5"


def test_schet_po_zhurnalu_bez_fajla_i_posle_uspekha(st):
    _plog_write(st,
                "2026-12-10T04:15:02Z FAIL давняя осечка",
                "2026-12-11T04:15:08Z ok db-20261211-033002.sql.gz 41M",       # успех — серия с нуля, давняя осечка не считается
                "2026-12-24T04:15:02Z FAIL сервер не ответил (rsync --list-only)",
                "2026-12-25T04:15:02Z FAIL сервер не ответил (rsync --list-only)")
    run(st)
    assert "3 дн. подряд" in alerts(st)[0], alerts(st)


def test_schet_zhurnala_ne_zavyshaet_tot_zhe_den(st):
    _plog_write(st, "2026-12-25T04:15:02Z FAIL x", "2026-12-25T05:00:02Z FAIL x (ручной повтор)")
    run(st)
    assert "2 дн. подряд" in alerts(st)[0], alerts(st)                # 25-е (дважды) и сегодня — две ночи, не три


def test_tot_zhe_den_serii_ne_pribavlyaet(st):
    """Два запуска в одни сутки (ручной повтор) — это одна ночь, не «2 ночи подряд»."""
    run(st)
    run(st)
    a = alerts(st)
    assert len(a) == 2 and all(x.startswith("director|") for x in a), a
    assert (st.dst / "fail-streak").read_text().split()[1] == "1"


def test_uspeh_sbrasyvaet_seriyu(st):
    st.dst.mkdir()
    (st.dst / "fail-streak").write_text("2020-01-01 1\n")
    dump(st.root, "db-20261207-033001.sql.gz", b"-- new\n" * 3000, 5)
    assert run(st).returncode == 0 and not (st.dst / "fail-streak").exists() and alerts(st) == []
    (st.root / "db-20261207-033001.sql.gz").unlink()
    run(st)                                                           # снова сбой — серия с нуля: снова директору
    a = alerts(st)
    assert len(a) == 1 and a[0].startswith("director|"), a


def test_bityj_gzip_ne_ostayotsya(st):
    p = st.root / "db-20261207-033001.sql.gz"
    p.write_bytes(b"not gzip at all" * 100)
    r = run(st)
    assert r.returncode == 1 and "битый (gzip -t)" in plog(st)
    assert not (st.dst / p.name).exists()


def test_vdvoe_menshe_proshlogo_trevoga(st):
    dump(st.root, "db-20261207-033001.sql.gz", b"a", 3)                      # крошечный
    st.dst.mkdir()
    big = st.dst / "db-20261206-033001.sql.gz"
    big.write_bytes(gzip.compress(os.urandom(20000)))
    t = time.time() - 30 * 3600
    os.utime(big, (t, t))
    r = run(st)
    assert r.returncode == 1 and "вдвое меньше прошлого" in plog(st)


def test_povtornyj_zapusk_ne_propuskaet_fajl_molcha(st):
    """Astra v3.6: существующий файл не пропускается — каждый запуск ходит к серверу ключом: список + сверка (`--checksum`); в журнале «сверен», не «скачан»."""
    dump(st.root, "db-20261207-033001.sql.gz", b"x" * 5000, 2)
    assert run(st).returncode == 0
    assert plog(st).strip().endswith(" скачан")
    n = len(st.log.read_text().splitlines())
    assert run(st).returncode == 0
    cmds = st.log.read_text().splitlines()
    assert len(cmds) == n + 2                                               # список + сверка файла
    assert cmds[-1].startswith("rsync --server --sender ") and "c" in cmds[-1].split()[3]   # флаги сервера: есть -c (checksum)
    assert plog(st).strip().splitlines()[-1].endswith(" сверен")


def test_podmenyonnyj_lokalnyj_fajl_togo_zhe_razmera_zamenyaetsya_serverny(st):
    """Копия в каталоге похожа на настоящую (размер и время те же), но содержимое чужое — молчаливый пропуск оставил бы её; сверка берёт серверную."""
    src = dump(st.root, "db-20261207-033001.sql.gz", b"-- real\n" * 800, 2)
    st.dst.mkdir()
    fake = st.dst / src.name
    good = src.read_bytes()
    fake.write_bytes(bytes(reversed(good)))                                  # тот же размер, не тот gzip
    os.utime(fake, (src.stat().st_atime, src.stat().st_mtime))
    r = run(st)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert fake.read_bytes() == good and " сверен" in plog(st)


def test_fresh_trebuet_pustoj_katalog_i_kachaet_vsegda(st):
    """Приёмка Б3: FRESH=1 — в каталоге не должно быть дампов (успех не может быть чужим старым файлом); скачано — «скачан»."""
    dump(st.root, "db-20261207-033001.sql.gz", b"x" * 5000, 2)
    st.dst.mkdir()
    (st.dst / "db-20261206-033001.sql.gz").write_bytes(gzip.compress(b"old"))
    r = run(st, FRESH="1")
    assert r.returncode == 1 and "FRESH=1" in plog(st) and "нужен пустой каталог" in plog(st)
    assert not st.log.exists() and not (st.dst / "db-20261207-033001.sql.gz").exists()   # к серверу даже не ходили
    (st.dst / "db-20261206-033001.sql.gz").unlink()
    r = run(st, FRESH="1")
    assert r.returncode == 0, r.stderr
    assert (st.dst / "db-20261207-033001.sql.gz").is_file() and plog(st).strip().splitlines()[-1].endswith(" скачан")


def test_usechyonnaya_lokalnaya_kopiya_ispravlyaetsya(st):
    """Усечённая локальная копия не остаётся: сверка берёт серверную целиком (и размер после забора сверяется со списком сервера)."""
    p = dump(st.root, "db-20261207-033001.sql.gz", b"x" * 5000, 2)
    st.dst.mkdir()
    (st.dst / p.name).write_bytes(p.read_bytes()[:-10])                      # локально короче, время иное → rsync --checksum всё равно исправит
    assert run(st).returncode == 0
    assert (st.dst / p.name).read_bytes() == p.read_bytes()


def test_vosstanovlenie_v_postgres(st):
    """Свежая копия, забранная новым путём, разворачивается в чистую базу (нужен контейнер: Z101_PG=<имя>, пользователь remlab)."""
    pg = os.environ.get("Z101_PG")
    if not pg:
        pytest.skip("задайте Z101_PG=<контейнер postgres>")
    d = lambda *a, **k: subprocess.run(["docker", "exec", "-i", pg, *a], capture_output=True, **k)
    d("psql", "-U", "remlab", "-d", "postgres", "-c", "drop database if exists z101_src").check_returncode()
    d("psql", "-U", "remlab", "-d", "postgres", "-c", "create database z101_src").check_returncode()
    d("psql", "-U", "remlab", "-d", "z101_src", "-v", "ON_ERROR_STOP=1", "-c",
      "create table kv(k int primary key, v text); insert into kv select g, 'v'||g from generate_series(1,500) g").check_returncode()
    sql = d("pg_dump", "-U", "remlab", "-d", "z101_src")
    sql.check_returncode()
    (st.root / "db-20261207-033001.sql.gz").write_bytes(gzip.compress(sql.stdout))
    assert run(st).returncode == 0
    got = st.dst / "db-20261207-033001.sql.gz"
    d("psql", "-U", "remlab", "-d", "postgres", "-c", "drop database if exists z101_restore").check_returncode()
    d("psql", "-U", "remlab", "-d", "postgres", "-c", "create database z101_restore").check_returncode()
    rest = subprocess.run(["docker", "exec", "-i", pg, "psql", "-U", "remlab", "-d", "z101_restore", "-v", "ON_ERROR_STOP=1", "-q"],
                          input=gzip.decompress(got.read_bytes()), capture_output=True)
    assert rest.returncode == 0, rest.stderr
    cnt = d("psql", "-U", "remlab", "-d", "z101_restore", "-tA", "-c", "select count(*), min(v), max(k) from kv")
    assert cnt.stdout.decode().strip() == "500|v1|500"
    for db in ("z101_restore", "z101_src"):
        d("psql", "-U", "remlab", "-d", "postgres", "-c", f"drop database if exists {db}")


# ── Б6а: справка чисел строк прода db-<ts>.counts забирается вместе с дампом ──────────────────────────────────────────────
SIDE_OK = "# remlab db counts v1 20261207-033001\nB|a|1\nA|a|1\n# end rows=2\n"


def test_spravka_zabiraetsya_vmeste_s_dampom(st):
    dump(st.root, "db-20261207-033001.sql.gz", b"x" * 5000, 2)
    (st.root / "db-20261207-033001.counts").write_text(SIDE_OK)
    assert run(st).returncode == 0
    assert (st.dst / "db-20261207-033001.counts").read_text() == SIDE_OK
    assert " справка=есть " in plog(st) and not list(st.dst.glob("*.part"))
    cmds = st.log.read_text().strip().splitlines()
    assert len(cmds) == 3 and all(c.startswith("rsync --server --sender ") for c in cmds)    # список, дамп, справка — только rsync


def test_spravki_net_ne_sboj(st):
    dump(st.root, "db-20261207-033001.sql.gz", b"x" * 5000, 2)
    r = run(st)
    assert r.returncode == 0 and " справка=нет " in plog(st) and not st.alert.exists()


def test_obrezannaya_spravka_udalyaetsya(st):
    dump(st.root, "db-20261207-033001.sql.gz", b"x" * 5000, 2)
    (st.root / "db-20261207-033001.counts").write_text(SIDE_OK.replace("# end rows=2\n", ""))
    r = run(st)
    assert r.returncode == 0 and " справка=битая " in plog(st)
    assert not list(st.dst.glob("*.counts")) and not list(st.dst.glob("*.part"))


def test_spravka_bez_dampa_na_diske_chistitsya(st):
    dump(st.root, "db-20261207-033001.sql.gz", b"x" * 5000, 2)
    st.dst.mkdir()
    (st.dst / "db-20250101-000000.counts").write_text(SIDE_OK)       # от давно удалённого дампа
    assert run(st).returncode == 0
    assert not (st.dst / "db-20250101-000000.counts").exists()
