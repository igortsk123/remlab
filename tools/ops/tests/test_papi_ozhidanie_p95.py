"""Z120 · `tools/ops/papi_ozhidanie_p95.py` — замер ожидания людей /try до и после партнёров (план partner-api-01, критерий 6).
Чистые функции — на числах; сквозной прогон — с подставным psql (PSQL_CMD): он пишет полученный SQL в файл и печатает заданные строки.
Запуск: python3 -m pytest tools/ops/tests/test_papi_ozhidanie_p95.py -q -p no:cacheprovider"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SKRIPT = ROOT / "tools" / "ops" / "papi_ozhidanie_p95.py"
_spec = importlib.util.spec_from_file_location("papi_ozhidanie_p95", SKRIPT)
m = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = m          # dataclass ищет свой модуль в sys.modules
_spec.loader.exec_module(m)

DO = "2026-12-20T00:00Z..2026-12-25T00:00Z"
POSLE = "2026-12-25T06:00Z..2026-12-26T06:00+00:00"


def stroki(okno: str, doroga: str, sekundy: list[float], ne_vzyato: int = 0) -> str:
    return "".join(f"{okno}\t{doroga}\t{s}\t{0 if i < ne_vzyato else 1}\n" for i, s in enumerate(sekundy))


def zapusk(tmp_path, vyvod: str, *args: str, rc: int = 0):
    (tmp_path / "vyvod.txt").write_text(vyvod)
    psql = tmp_path / "psql"
    psql.write_text(f"#!/bin/sh\necho \"$*\" > {tmp_path}/argv.txt\ncat > {tmp_path}/sql.txt\ncat {tmp_path}/vyvod.txt\n"
                    f"echo 'ERROR: nichego' >&2\nexit {rc}\n")
    psql.chmod(0o755)
    env = {**os.environ, "PSQL_CMD": f"{psql} -h localhost -U remlab -d remlab"}
    return subprocess.run([sys.executable, "-I", str(SKRIPT), "--do", DO, "--posle", POSLE, *args],
                          capture_output=True, text=True, env=env, timeout=60)


def test_procentil_blizhajshij_rang():
    zn = list(range(1, 21))
    assert m.procentil(zn, 0.95) == 19 and m.procentil(zn, 0.5) == 10
    assert m.procentil([7.0], 0.95) == 7.0
    assert m.procentil(list(range(1, 101)), 0.95) == 95


def test_svodka_schitaet_ne_vzyatye():
    s = m.svodka([(10.0, True), (600.0, False), (20.0, True)])
    assert s == {"n": 3, "ne_vzyato": 1, "p50": 20.0, "p95": 600.0, "max": 600.0}
    assert m.svodka([])["p95"] is None


def test_okno_bez_poyasa_i_obratnoe_otkaz():
    for s in ("2026-12-20T00:00..2026-12-21T00:00", "2026-12-21T00:00Z..2026-12-20T00:00Z", "2026-12-20T00:00Z"):
        with pytest.raises(Exception):
            m.okno(s)
    o = m.okno("2026-12-25T06:00+01:00..2026-12-25T07:00Z")
    assert o.ot.hour == 5 and o.ot.utcoffset().total_seconds() == 0


def test_zapros_tolko_chtenie_i_okna_iz_datetime():
    sql = m.zapros({"do": m.okno(DO), "posle": m.okno(POSLE)})
    assert sql.startswith("begin transaction read only;") and sql.rstrip().endswith("commit;")
    nizh = sql.lower()
    for slovo in ("insert", "update", "delete", "drop", "alter", "truncate", "listing_text", "input_path", "partner_ref"):
        assert slovo not in nizh, slovo
    assert "'2026-12-20T00:00:00+00:00'::timestamptz" in sql and "'2026-12-26T06:00:00+00:00'::timestamptz" in sql
    assert "coalesce(started_at, finished_at, now())" in sql and "status <> 'cancelled'" in sql


def test_razobrat_bityj_vyvod_otkaz():
    assert m.razobrat("BEGIN\ndo\tchelovek\t1.5\t1\nCOMMIT\n") == {"do": {"chelovek": [(1.5, True)]}}
    for plohoe in ("do\tchelovek\t1.5\n", "do\tkto-to\t1\t1\n", "do\tchelovek\t1\t2\n", "privet\n"):
        with pytest.raises(ValueError):
            m.razobrat(plohoe)


@pytest.mark.parametrize("posle_p95,kod", [(70.0, 0), (72.0, 0), (73.0, 1), (500.0, 1)])
def test_verdikt_granica(posle_p95, kod):
    """Предел = p95 до × 1,2 + 30 с: при p95 до 35 с — 72 с."""
    do = {"n": 20, "p95": 35.0}
    posle = {"n": 20, "p95": posle_p95}
    assert m.verdikt(do, posle, {"n": 3}, 0.2, 30.0, 20, 1)[0] == kod


def test_verdikt_malo_dannyh_i_net_partnerov():
    assert m.verdikt({"n": 19, "p95": 1.0}, {"n": 50, "p95": 1.0}, {"n": 5}, 0.2, 30, 20, 1)[0] == 2
    k, t = m.verdikt({"n": 50, "p95": 1.0}, {"n": 50, "p95": 1.0}, {"n": 0}, 0.2, 30, 20, 1)
    assert k == 2 and "партнёр" in t


def test_skvoznoj_ne_vyroslo(tmp_path):
    v = stroki("do", "chelovek", [10, 20, 30] * 10) + stroki("posle", "chelovek", [12, 22, 33] * 10) + stroki("posle", "partner", [300, 900])
    r = zapusk(tmp_path, v)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "не выросло" in r.stdout and "люди /try" in r.stdout and "партнёры API" in r.stdout
    argv = (tmp_path / "argv.txt").read_text()
    assert "-tA" in argv and "ON_ERROR_STOP=1" in argv and "-d remlab" in argv
    assert (tmp_path / "sql.txt").read_text().startswith("begin transaction read only;")


def test_skvoznoj_vyroslo_iz_za_ne_vzyatyh(tmp_path):
    """Люди, которых воркер так и не взял, тоже в счёте: иначе p95 «после» выглядел бы хорошим."""
    v = stroki("do", "chelovek", [10, 20, 30] * 10) + stroki("posle", "chelovek", [10, 20] * 10 + [1800] * 3, ne_vzyato=0)
    v += "".join(f"posle\tchelovek\t1800\t0\n" for _ in range(2)) + stroki("posle", "partner", [100])
    r = zapusk(tmp_path, v)
    assert r.returncode == 1 and "ВЫРОСЛО" in r.stdout
    j = zapusk(tmp_path, v, "--json")
    d = json.loads(j.stdout)
    assert j.returncode == 1 and d["kod"] == 1 and d["svodka"]["posle"]["chelovek"]["ne_vzyato"] == 2


def test_skvoznoj_malo_dannyh_kod_2(tmp_path):
    r = zapusk(tmp_path, stroki("do", "chelovek", [10]) + stroki("posle", "chelovek", [10]) + stroki("posle", "partner", [10]))
    assert r.returncode == 2 and "вердикта нет" in r.stdout


def test_skvoznoj_oshibka_psql_kod_2(tmp_path):
    r = zapusk(tmp_path, "", rc=3)
    assert r.returncode == 2 and "psql rc=3" in r.stderr


def test_bez_psql_cmd_otkaz():
    env = {k: v for k, v in os.environ.items() if k != "PSQL_CMD"}
    r = subprocess.run([sys.executable, "-I", str(SKRIPT), "--do", DO, "--posle", POSLE], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 2 and "PSQL_CMD" in r.stderr
