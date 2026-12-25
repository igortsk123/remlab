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


T0 = 1_766_620_800.0     # 25.12.2026 00:00 UTC — секунды эпохи, как отдаёт psql


def stroki(okno: str, doroga: str, sekundy: list[float], ne_vzyato: int = 0) -> str:
    """Строки psql: okno, doroga, created, started, finished, waiting_since, now. Первые ne_vzyato — не взяты (ждут до «сейчас»)."""
    return "".join(f"{okno}\t{doroga}\t{T0}\t\t\t\t{T0 + s}\n" if i < ne_vzyato else f"{okno}\t{doroga}\t{T0}\t{T0 + s}\t{T0 + s + 60}\t\t{T0 + 9e4}\n"
                   for i, s in enumerate(sekundy))


def vernulis(okno: str, n: int, vzyato_cherez: float, konec_cherez: float, zakryto: bool = True) -> str:
    """Задания, взятые через vzyato_cherez и вернувшиеся из-за мощности (waiting_since), закрытые или ещё ждущие через konec_cherez."""
    zak, sej = (f"{T0 + konec_cherez}", f"{T0 + 9e4}") if zakryto else ("", f"{T0 + konec_cherez}")
    return f"{okno}\tchelovek\t{T0}\t{T0 + vzyato_cherez}\t{zak}\t{T0 + vzyato_cherez + 60}\t{sej}\n" * n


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
    assert m.procentil([5.0, 1.0, 9.0], 0.0) == 1.0      # ранг 0 → наименьшее, а не s[-1] (наибольшее)


def test_ozhidanie_konec():
    """Б1 приёмки a1: взято через 5 с, вернулось с waiting_capacity, закрыто через 25 мин — ждал 25 мин, а не 5 с."""
    assert m.ozhidanie(0.0, 5.0, 1500.0, 65.0, 9e4) == (1500.0, True, True)
    assert m.ozhidanie(0.0, 5.0, None, 65.0, 700.0) == (700.0, True, True)        # вернулось и ещё ждёт — до сейчас
    assert m.ozhidanie(0.0, 5.0, 1500.0, None, 9e4) == (5.0, True, False)         # обычное — до первого взятия
    assert m.ozhidanie(0.0, None, 1800.0, None, 9e4) == (1800.0, False, False)    # не взято, закрыто потолком
    assert m.ozhidanie(0.0, None, None, None, 300.0) == (300.0, False, False)     # не взято, ждёт до сейчас
    assert m.ozhidanie(10.0, 4.0, None, None, 9e4) == (0.0, True, False)          # часы разошлись — 0, не минус


def test_svodka_schitaet_ne_vzyatye_i_vernuvshiesya():
    s = m.svodka([(10.0, True, False), (600.0, False, False), (20.0, True, False), (900.0, True, True)])
    assert s == {"n": 4, "ne_vzyato": 1, "vozvrat": 1, "p50": 20.0, "p95": 900.0, "max": 900.0}
    assert m.svodka([])["p95"] is None and m.svodka([])["vozvrat"] == 0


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
    # Б2 приёмки a1: кто человек, какой вид и границы окна — строкой целиком (перевёрнутая дорожка или «любой kind» — красный)
    assert m.DOROGA_SQL == "case when partner_id is null then 'chelovek' else 'partner' end"
    assert m.OTBOR_SQL == "kind = 'floorplan' and status <> 'cancelled'"
    assert sql.count(f"{m.DOROGA_SQL} as doroga") == 2 and sql.count(f"where {m.OTBOR_SQL} and created_at >= '") == 2
    assert ("created_at >= '2026-12-20T00:00:00+00:00'::timestamptz and created_at < '2026-12-25T00:00:00+00:00'::timestamptz" in sql
            and "created_at >= '2026-12-25T06:00:00+00:00'::timestamptz and created_at < '2026-12-26T06:00:00+00:00'::timestamptz" in sql)
    for pole in ("created_at", "started_at", "finished_at", "waiting_since", "now()"):
        assert f"round(extract(epoch from {pole})::numeric, 1)" in sql, pole


def test_razobrat_bityj_vyvod_otkaz():
    assert m.razobrat(f"BEGIN\ndo\tchelovek\t{T0}\t{T0 + 1.5}\t\t\t{T0 + 9}\nCOMMIT\n") == {"do": {"chelovek": [(1.5, True, False)]}}
    for plohoe in ("do\tchelovek\t1.5\t1\t\n", f"do\tkto-to\t{T0}\t\t\t\t{T0}\n", f"do\tchelovek\t\t\t\t\t{T0}\n",
                   f"do\tchelovek\t{T0}\tx\t\t\t{T0}\n", "privet\n"):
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
    v = stroki("do", "chelovek", [10, 20, 30] * 10) + stroki("posle", "chelovek", [1800] * 2 + [10, 20] * 10 + [1800] * 3, ne_vzyato=2)
    v += stroki("posle", "partner", [100])
    r = zapusk(tmp_path, v)
    assert r.returncode == 1 and "ВЫРОСЛО" in r.stdout
    j = zapusk(tmp_path, v, "--json")
    d = json.loads(j.stdout)
    assert j.returncode == 1 and d["kod"] == 1 and d["svodka"]["posle"]["chelovek"]["ne_vzyato"] == 2


def test_skvoznoj_zanyatyj_pul_vyroslo(tmp_path):
    """Б1: пул занят партнёрами — людей берут через 5 с, но возвращают «ждать мощность» и делают через 25 мин. Первое взятие
    дало бы «не выросло»; замер обязан сказать «выросло» и показать, сколько вернулось."""
    v = stroki("do", "chelovek", [10, 20, 30] * 10) + stroki("posle", "chelovek", [5] * 20) + vernulis("posle", 3, 5, 1500)
    v += vernulis("posle", 1, 5, 700, zakryto=False) + stroki("posle", "partner", [5] * 4)
    r = zapusk(tmp_path, v)
    assert r.returncode == 1 and "ВЫРОСЛО: p95 людей 1500 с" in r.stdout, r.stdout + r.stderr
    assert "вернулось 4" in r.stdout
    d = json.loads(zapusk(tmp_path, v, "--json").stdout)
    assert d["svodka"]["posle"]["chelovek"]["vozvrat"] == 4 and d["svodka"]["do"]["chelovek"]["vozvrat"] == 0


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
