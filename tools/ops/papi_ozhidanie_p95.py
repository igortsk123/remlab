#!/usr/bin/env python3
"""Z120 · план partner-api-01, критерий 6 (Э7): «ожидание человека /try (p95) при занятом пуле не выросло — замер до/после».

Ожидание задания = от создания (`created_at`) до первого взятия воркером (`started_at`, его ставит claim один раз).
Задание, которое воркер так и не взял, считается до `finished_at` (закрыто потолком ожидания) или до «сейчас» и помечается
«не взято» — без него p95 занижался бы ровно тогда, когда очередь стоит.

Два окна по времени создания — «до» (без партнёров) и «после» (с партнёрскими заданиями в том же пуле). По каждому окну и
дорожке (человек: `partner_id is null`; партнёр: задан) — число, «не взято», p50, p95, максимум. Вердикт — только по людям:
p95 «после» ≤ p95 «до» × (1 + допуск) + запас секунд. Мало заданий в окне — вердикта нет.

База — только чтение (одна транзакция `read only`), SQL уходит в psql через stdin, как у `tools/apply-db-init.sh`:
  стенд:  PSQL_CMD="sudo -u remlab-test env TEST_ENV_DIR=/mnt/test-sreda/stend /opt/remlab-test/infra/test-env/stend.sh psql"
  CI/тест: PSQL_CMD="psql -h localhost -U remlab -d remlab"
Пример: tools/ops/papi_ozhidanie_p95.py --do 2026-12-20T00:00Z..2026-12-25T00:00Z --posle 2026-12-25T06:00Z..2026-12-26T06:00Z
Код выхода: 0 — не выросло; 1 — выросло; 2 — мало данных или ошибка (вердикта нет). --json — то же одной строкой JSON.
Не пишет в базу, ни файлов, ни сети, кроме вызова PSQL_CMD; телефонов, почт, имён файлов не читает (только время и признак партнёра)."""
from __future__ import annotations

import argparse
import json
import math
import os
import shlex
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone

DOROZHKI = ("chelovek", "partner")
NAZVANIE = {"chelovek": "люди /try", "partner": "партнёры API"}


@dataclass(frozen=True)
class Okno:
    ot: datetime
    do: datetime

    def sql(self) -> str:
        return f"'{self.ot.isoformat()}'::timestamptz and created_at < '{self.do.isoformat()}'::timestamptz"

    def __str__(self) -> str:
        f = "%d.%m %H:%M"
        return f"{self.ot.strftime(f)}–{self.do.strftime(f)} UTC"


def vremya(s: str) -> datetime:
    """ISO-время с поясом (Z или +hh:mm); без пояса — отказ: иначе окно съедет на час по Лондону."""
    t = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError(f"время без пояса: {s!r} (нужно …Z или …+00:00)")
    return t.astimezone(timezone.utc)


def okno(s: str) -> Okno:
    if ".." not in s:
        raise argparse.ArgumentTypeError("окно — «начало..конец», например 2026-12-20T00:00Z..2026-12-25T00:00Z")
    a, b = s.split("..", 1)
    try:
        o = Okno(vremya(a), vremya(b))
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from e
    if o.do <= o.ot:
        raise argparse.ArgumentTypeError(f"конец окна не позже начала: {s}")
    return o


def zapros(okna: dict[str, Okno]) -> str:
    """Один запрос только на чтение: окно, дорожка, секунды ожидания, взято ли. Время — из разобранных datetime, не из строки."""
    chasti = []
    for imya, o in okna.items():
        chasti.append(
            f"select '{imya}' as okno, case when partner_id is null then 'chelovek' else 'partner' end as doroga,\n"
            "       round(extract(epoch from (coalesce(started_at, finished_at, now()) - created_at))::numeric, 1) as sek,\n"
            "       case when started_at is null then 0 else 1 end as vzyato\n"
            f"  from trial_jobs where kind = 'floorplan' and status <> 'cancelled' and created_at >= {o.sql()}")
    return ("begin transaction read only;\n" + "\nunion all\n".join(chasti) + ";\ncommit;\n")


def razobrat(vyvod: str) -> dict[str, dict[str, list[tuple[float, bool]]]]:
    """Строки psql -tA -F<tab>: okno, doroga, sek, vzyato. Чужие строки (BEGIN/COMMIT) пропускаются, битые — отказ."""
    d: dict[str, dict[str, list[tuple[float, bool]]]] = {}
    for s in vyvod.splitlines():
        p = s.split("\t")
        if len(p) != 4:
            if s.strip() in ("", "BEGIN", "COMMIT"):
                continue
            raise ValueError(f"не разобрана строка psql: {s[:80]!r}")
        o, dor, sek, vz = p
        if dor not in DOROZHKI or vz not in ("0", "1"):
            raise ValueError(f"не разобрана строка psql: {s[:80]!r}")
        d.setdefault(o, {}).setdefault(dor, []).append((max(0.0, float(sek)), vz == "1"))
    return d


def procentil(zn: list[float], p: float) -> float:
    """Ближайший ранг: p95 из 20 значений — 19-е по возрастанию. Без интерполяции: значение, которое правда было."""
    s = sorted(zn)
    return s[max(0, math.ceil(p * len(s)) - 1)]


def svodka(zad: list[tuple[float, bool]]) -> dict:
    if not zad:
        return {"n": 0, "ne_vzyato": 0, "p50": None, "p95": None, "max": None}
    sek = [z for z, _ in zad]
    return {"n": len(zad), "ne_vzyato": sum(1 for _, v in zad if not v), "p50": procentil(sek, 0.5),
            "p95": procentil(sek, 0.95), "max": max(sek)}


def verdikt(do: dict, posle: dict, partner_posle: dict, dopusk: float, zapas: float, min_n: int, min_partner: int) -> tuple[int, str]:
    if do["n"] < min_n or posle["n"] < min_n:
        return 2, f"мало заданий людей (до {do['n']}, после {posle['n']}; нужно ≥ {min_n}) — вердикта нет"
    if partner_posle["n"] < min_partner:
        return 2, f"в окне «после» партнёрских заданий {partner_posle['n']} (нужно ≥ {min_partner}) — пул не был занят партнёрами, вердикта нет"
    predel = do["p95"] * (1 + dopusk) + zapas
    if posle["p95"] <= predel:
        return 0, f"не выросло: p95 людей {posle['p95']:.0f} с ≤ {predel:.0f} с (до {do['p95']:.0f} с × {1 + dopusk:.2f} + {zapas:.0f} с)"
    return 1, f"ВЫРОСЛО: p95 людей {posle['p95']:.0f} с > {predel:.0f} с (до {do['p95']:.0f} с × {1 + dopusk:.2f} + {zapas:.0f} с)"


def sek(x: float | None) -> str:
    if x is None:
        return "—"
    return f"{x:.0f} с" if x < 120 else f"{x / 60:.1f} мин"


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--do", type=okno, required=True, help="окно «до»: начало..конец (ISO с поясом)")
    a.add_argument("--posle", type=okno, required=True, help="окно «после»: начало..конец (ISO с поясом)")
    a.add_argument("--dopusk", type=float, default=0.2, help="допустимый рост p95 людей, доля (по умолчанию 0.2 = 20 %%)")
    a.add_argument("--zapas", type=float, default=30.0, help="запас в секундах сверх допуска (по умолчанию 30): шум малых очередей")
    a.add_argument("--min-n", type=int, default=20, help="меньше заданий людей в окне — вердикта нет (по умолчанию 20)")
    a.add_argument("--min-partner", type=int, default=1, help="меньше партнёрских в окне «после» — вердикта нет (по умолчанию 1)")
    a.add_argument("--json", action="store_true", help="итог одной строкой JSON")
    r = a.parse_args(argv)
    if r.dopusk < 0 or r.zapas < 0 or r.min_n < 1 or r.min_partner < 0:
        a.error("допуск, запас — не меньше 0; --min-n — не меньше 1")
    cmd = os.environ.get("PSQL_CMD", "").strip()
    if not cmd:
        print("ОТКАЗ: задайте PSQL_CMD (как psql видит базу), см. --help", file=sys.stderr)
        return 2
    sql = zapros({"do": r.do, "posle": r.posle})
    try:
        p = subprocess.run([*shlex.split(cmd), "-q", "-tA", "-F", "\t", "-v", "ON_ERROR_STOP=1"], input=sql,
                           capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"ОТКАЗ: psql не запустился: {type(e).__name__}", file=sys.stderr)
        return 2
    if p.returncode != 0:
        print(f"ОТКАЗ: psql rc={p.returncode}: {p.stderr.strip()[:300]}", file=sys.stderr)
        return 2
    try:
        d = razobrat(p.stdout)
    except ValueError as e:
        print(f"ОТКАЗ: {e}", file=sys.stderr)
        return 2
    sv = {o: {dor: svodka(d.get(o, {}).get(dor, [])) for dor in DOROZHKI} for o in ("do", "posle")}
    kod, tekst = verdikt(sv["do"]["chelovek"], sv["posle"]["chelovek"], sv["posle"]["partner"], r.dopusk, r.zapas, r.min_n, r.min_partner)
    if r.json:
        print(json.dumps({"kod": kod, "verdikt": tekst, "okna": {"do": str(r.do), "posle": str(r.posle)}, "svodka": sv},
                         ensure_ascii=False))
        return kod
    print("Ожидание до взятия воркером (созданные в окне; «не взято» — считается до закрытия или до сейчас)")
    for o, oo in (("do", r.do), ("posle", r.posle)):
        print(f"  {'до   ' if o == 'do' else 'после'} {oo}:")
        for dor in DOROZHKI:
            s = sv[o][dor]
            print(f"    {NAZVANIE[dor]:<13} n={s['n']:<5} не взято {s['ne_vzyato']:<4} p50 {sek(s['p50']):<9} p95 {sek(s['p95']):<9} макс {sek(s['max'])}")
    print(tekst)
    return kod


if __name__ == "__main__":
    sys.exit(main())
