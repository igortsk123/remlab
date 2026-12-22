#!/usr/bin/env python3
"""Z101 · Б6: сверка восстановленной во временной базе копии с «базовой линией» прошлой удачной репетиции (`tools/ops/restore-drill.sh`).
Зачем: прежняя репетиция проверяла только «таблиц ≥ 15»: потеря таблицы или пустая таблица проходили. Базовая линия — файл `таблица<TAB>строк`,
который пишется ТОЛЬКО после удачной репетиции; боевые данные не читаются и не хранятся (только имена таблиц и числа).

  restore_drill_check.py compare --counts NEW.tsv --baseline BASE.tsv [--update] [--reset]
Код 0 — можно считать репетицию удачной (предупреждения — строками `WARN …`), код 1 — провал (строки `FAIL …`), код 2 — вход нечитаем.
Правила:
  FAIL  таблиц меньше MIN_TABLES (15) или меньше, чем в базовой линии, — названия пропавших таблиц в тексте (--reset: пропажу принять, база обновится);
  FAIL  во всех таблицах ноль строк (восстановилась пустая база);
  FAIL  таблица, где в базовой линии было ≥ 10 строк, стала пустой;
  WARN  таблица, где было ≥ 100 строк, сократилась больше чем на 50 % (чистка по сроку бывает законной — решает человек, репетицию не валим);
  новые таблицы и рост — норма. --update: при коде 0 новые числа становятся базовой линией.

  restore_drill_check.py prod --counts NEW.tsv --sidecar db-<ts>.counts --dump db-<ts>.sql.gz
Сверка с ПРОДОМ по «справке» ночного дампа (`infra/server/db-backup.sh`: числа строк до и после дампа, `B|таблица|n` / `A|таблица|n`, `# end rows=N`):
  FAIL  справка повреждена (нет `# end`, число строк не то) или снята для ДРУГОГО дампа (метка в заголовке не равна времени в имени дампа);
  FAIL  таблица есть на проде, а в восстановленной базе её нет;
  FAIL  в таблице после восстановления недостаёт строк против прода (меньше min(до, после) больше чем на допуск: 2 строки или 1 %, что больше);
  WARN  в таблице строк больше, чем было на проде (больше max(до, после) больше чем на допуск) — восстановилось лишнее?
  restore_drill_check.py migrated --before COUNTS.tsv --after COUNTS.tsv
Сверка «до/после миграций db/init» на восстановленной копии (`restore-drill.sh --migracii`): FAIL, если после миграций таблица пропала или в ней строк стало меньше
(миграции идемпотентны и данных не трогают; иное — миграция портит данные прода при выкладке). Новые таблицы — норма, перечисляются в INFO.
  Допуск нужен потому, что ночью база живая: дамп видит снимок где-то между «до» и «после»."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

MIN_TABLES = int(os.environ.get("DRILL_MIN_TABLES", "15"))
EMPTY_FROM = int(os.environ.get("DRILL_EMPTY_FROM", "10"))      # было не меньше стольки строк — пустой быть не может
SHRINK_FROM = int(os.environ.get("DRILL_SHRINK_FROM", "100"))   # с такого числа строк следим за сокращением
SHRINK_PCT = int(os.environ.get("DRILL_SHRINK_PCT", "50"))
PROD_TOL_ABS = int(os.environ.get("DRILL_PROD_TOL_ABS", "2"))
PROD_TOL_PCT = float(os.environ.get("DRILL_PROD_TOL_PCT", "1"))


def parse_counts(text: str) -> dict[str, int]:
    """«таблица<TAB или |>строк» → словарь; пустые строки пропускаются, мусор — ValueError (лучше провал, чем «ok» по непонятному ответу)."""
    out: dict[str, int] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        sep = "\t" if "\t" in line else "|"
        name, _, num = line.rpartition(sep)
        if not name or not num.strip().isdigit():
            raise ValueError(f"строка не по форме «таблица{sep}число»: {line[:60]}")
        out[name.strip()] = int(num)
    return out


def compare(base: dict[str, int], new: dict[str, int], reset: bool = False) -> tuple[list[str], list[str]]:
    fails: list[str] = []
    warns: list[str] = []
    if len(new) < MIN_TABLES:
        fails.append(f"после восстановления таблиц {len(new)} (меньше {MIN_TABLES})")
    if new and sum(new.values()) == 0:
        fails.append("восстановилась пустая база: во всех таблицах ноль строк")
    if not reset:
        gone = sorted(set(base) - set(new))
        if gone:
            fails.append(f"пропали таблицы, что были при прошлой репетиции ({len(gone)}): {', '.join(gone[:8])}{'…' if len(gone) > 8 else ''}")
        for t in sorted(set(base) & set(new)):
            b, n = base[t], new[t]
            if b >= EMPTY_FROM and n == 0:
                fails.append(f"таблица {t} пуста (при прошлой репетиции {b} строк)")
            elif b >= SHRINK_FROM and n * 100 < b * (100 - SHRINK_PCT):
                warns.append(f"таблица {t} сократилась с {b} до {n} строк")
    return fails, warns


def parse_sidecar(text: str) -> tuple[str, dict[str, tuple[int, int]]]:
    """Справка db-<ts>.counts → (метка времени, {таблица: (до, после)}). Нет `# end rows=N` или число строк не то — ValueError (справка недокачана/обрезана)."""
    lines = [l.rstrip("\n") for l in text.splitlines() if l.strip()]
    if not lines or not lines[0].startswith("# remlab db counts v1 "):
        raise ValueError("нет заголовка «# remlab db counts v1 <метка>»")
    ts = lines[0].rsplit(" ", 1)[1]
    if not lines[-1].startswith("# end rows="):
        raise ValueError("нет завершающей строки «# end rows=N» (справка обрезана)")
    want = lines[-1].split("=", 1)[1]
    body = lines[1:-1]
    if not want.isdigit() or int(want) != len(body):
        raise ValueError(f"в справке {len(body)} строк, в конце указано {want}")
    before: dict[str, int] = {}
    after: dict[str, int] = {}
    for l in body:
        parts = l.split("|")
        if len(parts) < 3 or parts[0] not in ("B", "A") or not parts[-1].strip().isdigit():
            raise ValueError(f"строка справки не по форме «B|таблица|n»: {l[:60]}")
        (before if parts[0] == "B" else after)["|".join(parts[1:-1])] = int(parts[-1])
    return ts, {t: (before.get(t, after.get(t, 0)), after.get(t, before.get(t, 0))) for t in sorted(set(before) | set(after))}


def dump_stamp(name: str) -> str | None:
    import re
    m = re.match(r"^db-(\d{8}-\d{6})\.(?:sql\.gz|counts)$", os.path.basename(name))
    return m.group(1) if m else None


def compare_prod(side: dict[str, tuple[int, int]], new: dict[str, int]) -> tuple[list[str], list[str]]:
    fails: list[str] = []
    warns: list[str] = []
    for t, (b, a) in side.items():
        lo, hi = min(b, a), max(b, a)
        if t not in new:
            fails.append(f"таблицы {t} нет в восстановленной базе (на проде было {lo}–{hi} строк)")
            continue
        r = new[t]
        tol = max(PROD_TOL_ABS, int(lo * PROD_TOL_PCT / 100 + 0.999))
        if r < lo - tol:
            fails.append(f"в таблице {t} после восстановления недостаёт строк против прода: на проде {lo}–{hi}, восстановилось {r}")
        elif r > hi + max(PROD_TOL_ABS, int(hi * PROD_TOL_PCT / 100 + 0.999)):
            warns.append(f"в таблице {t} строк больше, чем было на проде: {r} против {lo}–{hi}")
    return fails, warns


def compare_migrated(before: dict[str, int], after: dict[str, int]) -> tuple[list[str], list[str]]:
    fails: list[str] = []
    for t, n in sorted(before.items()):
        if t not in after:
            fails.append(f"таблица {t} пропала после миграций (было {n} строк)")
        elif after[t] < n:
            fails.append(f"в таблице {t} после миграций строк меньше: было {n}, стало {after[t]}")
    return fails, sorted(set(after) - set(before))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compare")
    c.add_argument("--counts", required=True, type=Path)
    c.add_argument("--baseline", required=True, type=Path)
    c.add_argument("--update", action="store_true")
    c.add_argument("--reset", action="store_true")
    pr = sub.add_parser("prod")
    pr.add_argument("--counts", required=True, type=Path)
    pr.add_argument("--sidecar", required=True, type=Path)
    pr.add_argument("--dump", required=True, type=Path)
    mg = sub.add_parser("migrated")
    mg.add_argument("--before", required=True, type=Path)
    mg.add_argument("--after", required=True, type=Path)
    a = ap.parse_args(argv)
    if a.cmd == "migrated":
        try:
            before = parse_counts(a.before.read_text(encoding="utf-8"))
            after = parse_counts(a.after.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            print(f"FAIL числа строк до/после миграций нечитаемы: {e}")
            return 2
        fails, new_tables = compare_migrated(before, after)
        for f in fails:
            print("FAIL", f)
        shown = ", ".join(new_tables[:6]) + ("…" if len(new_tables) > 6 else "")
        print(f"INFO миграции: таблиц {len(before)}→{len(after)}" + (f" (новые: {shown})" if new_tables else "") + ", строки не потеряны" * (not fails))
        return 1 if fails else 0
    if a.cmd == "prod":
        try:
            ts, side = parse_sidecar(a.sidecar.read_text(encoding="utf-8"))
            new = parse_counts(a.counts.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            print(f"FAIL справка прода нечитаема: {e}")
            return 2
        if ts != dump_stamp(a.dump):
            print(f"FAIL справка снята для другого дампа: в справке {ts}, у копии {dump_stamp(a.dump)}")
            return 1
        fails, warns = compare_prod(side, new)
        for f in fails:
            print("FAIL", f)
        for w in warns:
            print("WARN", w)
        print(f"INFO сверено с продом: {len(side)} таблиц")
        return 1 if fails else 0
    try:
        new = parse_counts(a.counts.read_text(encoding="utf-8"))
        base = parse_counts(a.baseline.read_text(encoding="utf-8")) if a.baseline.exists() else {}
    except (OSError, ValueError) as e:
        print(f"FAIL вход репетиции нечитаем: {e}")
        return 2
    fails, warns = compare(base, new, reset=a.reset)
    for f in fails:
        print("FAIL", f)
    for w in warns:
        print("WARN", w)
    print(f"INFO таблиц {len(new)}, строк {sum(new.values())}, база сравнения: {'есть (' + str(len(base)) + ' таблиц)' if base else 'нет — это первая репетиция'}")
    if fails:
        return 1
    if a.update:
        tmp = a.baseline.with_name(a.baseline.name + ".new")
        tmp.write_text("".join(f"{t}\t{n}\n" for t, n in sorted(new.items())), encoding="utf-8")
        os.replace(tmp, a.baseline)
    return 0


if __name__ == "__main__":
    sys.exit(main())
