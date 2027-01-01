#!/usr/bin/env python3
"""БЫСТРЫЙ ПРЕДФИЛЬТР «затронутые тесты» для сборной (Z4112, цель 5 директора 1407; Астра: «затронутые тесты — только быстрый предварительный фильтр» перед полным prepush).

Зачем: 01.01 сборные 442/443 падали после часа prepush на тестах стыка ochered_rabochih (avtopriem_s46, propusk_s50, figma_z2834, pachka_podbor) — их можно было
поймать за 2 минуты. Инструмент по diff base..SHA говорит, КАКИЕ тесты гнать ОДНИМ запуском na-azure. НЕ заменяет prepush и CI: это сито, а не зачёт.

    python3 tools/ops/zatronutye_testy.py --base origin/main --sha HEAD          # сводка + готовая команда
    python3 tools/ops/zatronutye_testy.py --base A --sha B --files               # только список файлов (по строке)
    python3 tools/ops/zatronutye_testy.py --base A --sha B --json               # машинный вид
    python3 tools/ops/zatronutye_testy.py --repo /путь/к/копии ...               # другая копия (только чтение)

Правило (по дереву SHA: тексты тестов читаются один раз через `git cat-file --batch`, рабочее дерево и копии не трогаются — только чтение):
  • изменённый ТЕСТ (test_*.py, *_test.py, *.test.ts(x), *.spec.ts(x)) — берётся сам;
  • изменённый МОДУЛЬ (.py .ts .tsx .mjs .js) — берутся тесты, которые его импортируют или называют (имя модуля целым словом в тексте теста или в имени файла теста);
    для .ts/.tsx ещё и путь без расширения (`lib/lk/login-code`); слишком общее имя (короче 4 знаков или больше 30 совпадений) — только по `import`/`from`/имя.py;
  • изменённый conftest.py — все тесты его папки и ниже;
  • прочее (.sh, json, yml, sql, md, файл без расширения вроде CLI `ochered-rabochih`…) — тесты, что называют файл по ИМЕНИ (с расширением); слишком общее имя (README.md) — не берётся, с пометкой;
    нашлись ли тесты нет — «тестов не нашла», список по нему пуст (это решают prepush и CI);
  • имя модуля ищется и с «_», и с «-» (ochered_rabochih ↔ ochered-rabochih);
  • ТОЛЬКО ПРЯМЫЕ связи: тест, который импортирует B, а B импортирует изменённый A, сюда НЕ попадает (транзитивность — prepush и CI); так же не видны тесты, что обходят папки
    через glob/iterdir без имени модуля, и динамические импорты без строки с именем;
  • удалённый файл — как изменённый по имени (тесты, что его называют, ещё могут лежать в дереве SHA), но сам тест из списка выпадает.
Где ищем тесты: tests/**, tools/**/tests/** и tools/**/test_*.py (ops, direktor и его подпапки, scout, assets…). Python-тесты идут в pytest, .ts — отдельной строкой vitest.
Выход 0 всегда, если git отработал; 2 — ошибка запуска (нет репо, нет ревизии)."""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys

PY_EXT = (".py",)
JS_EXT = (".ts", ".tsx", ".mjs", ".cjs", ".js")
GENERAL_MAX = 30      # больше совпадений по слову — имя общее, оставляем только import/from/имя.py
MIN_STEM = 4          # короче — сразу только по import/from/имя.py
NA_AZURE = "bash ~/remlab-logs/na-azure"


class GitErr(RuntimeError):
    pass


def git(repo: str, *args: str, ok=(0,)) -> str:
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, errors="replace")
    if r.returncode not in ok:
        raise GitErr(f"git {' '.join(args[:3])}: {r.stderr.strip()[:200] or 'ревизия или репозиторий не найдены'}")
    return r.stdout


def is_test(path: str) -> bool:
    b = os.path.basename(path)
    if path.endswith(PY_EXT):
        return b.startswith("test_") or b.endswith("_test.py")
    return bool(re.search(r"\.(test|spec)\.(ts|tsx|mjs|js)$", b))


def in_test_area(path: str) -> bool:
    """Тесты ищем только в своих областях: tests/**, tools/**/tests/**, tools/**/test_*.py."""
    if path.startswith("tests/"):
        return True
    if path.startswith("tools/") and ("/tests/" in path or os.path.basename(path).startswith("test_")):
        return True
    return False


def changed(repo: str, base: str, sha: str) -> list[tuple[str, str]]:
    out = git(repo, "diff", "--name-status", "--no-renames", "-z", base, sha)
    parts = out.split("\0")
    res = []
    i = 0
    while i + 1 < len(parts):
        st, p = parts[i], parts[i + 1]
        if st:
            res.append((st[0], p))
        i += 2
    return res


def stem_of(path: str) -> str:
    b = os.path.basename(path)
    s = os.path.splitext(b)[0]
    if s in ("index", "__init__", "__main__", "page", "route", "layout"):       # имя задаёт папка
        s = os.path.basename(os.path.dirname(path)) or s
    return s


class Tests:
    """Тексты всех тестов дерева SHA — читаются ОДИН раз (`git cat-file --batch`), дальше поиск в памяти (сотни `git grep` были минутами ЦП)."""

    def __init__(self, repo: str, sha: str):
        ls = git(repo, "ls-tree", "-r", "-z", sha).split("\0")          # -z: имена с юникодом и пробелами без кавычек
        self.blob: dict[str, str] = {}
        for line in ls:
            meta, _, p = line.partition("\t")
            parts = meta.split()
            if len(parts) == 3 and parts[1] == "blob" and is_test(p) and in_test_area(p):
                self.blob[p] = parts[2]
        self.text: dict[str, str] = {}
        if self.blob:
            inp = "\n".join(self.blob.values()) + "\n"
            r = subprocess.run(["git", "-C", repo, "cat-file", "--batch"], input=inp.encode(), capture_output=True)
            if r.returncode != 0:
                raise GitErr("git cat-file --batch: " + r.stderr.decode(errors="replace")[:200])
            data, pos = r.stdout, 0
            for p in self.blob:
                nl = data.index(b"\n", pos)
                head = data[pos:nl].split()
                if len(head) != 3:                       # «<sha> missing»
                    pos = nl + 1
                    continue
                n = int(head[2])
                self.text[p] = data[nl + 1:nl + 1 + n].decode("utf-8", errors="replace")
                pos = nl + 1 + n + 1
        self.paths = sorted(self.blob)

    def find(self, rx: re.Pattern[str], need: str | list[str] = "") -> set[str]:
        """need — быстрый отбор подстрокой (одна или любая из списка), потом точная проверка регуляркой."""
        needs = [need] if isinstance(need, str) else list(need)
        return {p for p, t in self.text.items() if (not needs or any(n in t for n in needs)) and rx.search(t)}


def variants(stem: str) -> list[str]:
    """Имя модуля и его записи с «_» и «-»: модуль ochered_rabochih зовётся в тестах и как CLI ochered-rabochih."""
    return sorted({stem, stem.replace("_", "-"), stem.replace("-", "_")})


def _alt(stem: str) -> str:
    return "(?:" + "|".join(re.escape(v) for v in variants(stem)) + ")"


def word_rx(stem: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![A-Za-z0-9_-]){_alt(stem)}(?![A-Za-z0-9_-])")


def strong_rx(stem: str) -> re.Pattern[str]:
    """Только явные связи: import X / from X / from pkg import X (и через запятую, и в той же строке со скобкой) / X.py|mjs|js / from '…/X' / строка с путём «pkg.X» или «X»."""
    e = _alt(stem)
    return re.compile(rf"(?<![A-Za-z0-9_])(?:import|from)\s+(?:[A-Za-z0-9_.]*\.)?{e}(?![A-Za-z0-9_])"
                      rf"|(?<![A-Za-z0-9_])import\s+[^\n]*?(?<![A-Za-z0-9_.]){e}(?![A-Za-z0-9_])"
                      rf"|(?<![A-Za-z0-9_]){e}\.(?:py|mjs|cjs|js)(?![A-Za-z0-9_])"
                      rf"|from\s+['\"][^'\"]*/{e}['\"]"
                      rf"|['\"][A-Za-z0-9_./-]*[./]{e}(?:\.[A-Za-z0-9_]+)*['\"]")


def name_rx(basename: str) -> re.Pattern[str]:
    """Имя файла целиком (с расширением, или без — как у CLI `ochered-rabochih`): так тесты зовут .sh, .json, .sql, .yml, фикстуры по пути через subprocess и open()."""
    return re.compile(rf"(?<![A-Za-z0-9_.-]){re.escape(basename)}(?![A-Za-z0-9_-])")


def tests_for_file(T: Tests, path: str) -> tuple[set[str], str]:
    """Не-модуль (sh, json, sql, yml, md, файл без расширения…): тесты, что называют файл по имени. Слишком общее имя (README.md) — не берём, с пометкой."""
    b = os.path.basename(path)
    found = T.find(name_rx(b), b)
    note = ""
    if len(found) > GENERAL_MAX:
        return set(), f"имя файла «{b}» общее ({len(found)} тестов его называют) — не беру, решают prepush и CI"
    found |= {t for t in T.paths if b in os.path.basename(t)} if len(b) >= MIN_STEM else set()
    if not found:
        note = "не модуль и не тест, тесты его по имени не называют — решают prepush и CI"
    return found, note


def tests_for_module(T: Tests, path: str) -> tuple[set[str], str]:
    stem = stem_of(path)
    note = ""
    found: set[str] = set()
    weak = len(stem) >= MIN_STEM
    if weak:
        found |= T.find(word_rx(stem), variants(stem))
        if len(found) > GENERAL_MAX:
            note = f"имя «{stem}» общее ({len(found)} совпадений по слову) — оставлены только import/from/имя.py"
            found = set()
            weak = False
    else:
        note = f"имя «{stem}» короче {MIN_STEM} знаков — ищу только по import/from/имя.py"
    if not weak:
        found |= T.find(strong_rx(stem), variants(stem))
    if path.endswith((".ts", ".tsx")):
        noext = os.path.splitext(path)[0]
        found |= T.find(re.compile(re.escape(noext)), noext)
    if len(stem) >= MIN_STEM:
        found |= {t for t in T.paths if any(v in os.path.basename(t) for v in variants(stem))}
    found.discard(path)
    return found, note


def run(repo: str, base: str, sha: str) -> dict:
    files = changed(repo, base, sha)
    T = Tests(repo, sha)
    all_tests = T.paths
    exist = set(all_tests)
    by_file: list[dict] = []
    picked: set[str] = set()
    for st, p in files:
        row = {"file": p, "status": st, "tests": [], "note": ""}
        ts: set[str] = set()
        b = os.path.basename(p)
        if is_test(p):
            if p in exist:
                ts.add(p)
            else:
                row["note"] = "тест удалён или вне областей поиска — из списка выпадает"
        elif b == "conftest.py":
            d = os.path.dirname(p)
            pref = d + "/" if d else ""
            ts |= {t for t in all_tests if t.startswith(pref)}
            row["note"] = "conftest — все тесты папки и ниже"
        elif p.endswith(PY_EXT + JS_EXT):
            ts, row["note"] = tests_for_module(T, p)
            if not ts and not row["note"]:
                row["note"] = "тестов, что импортируют или называют модуль, не нашла"
        else:
            ts, row["note"] = tests_for_file(T, p)
        ts &= exist
        row["tests"] = sorted(ts)
        picked |= ts
        by_file.append(row)
    py = sorted(t for t in picked if t.endswith(PY_EXT))
    js = sorted(t for t in picked if not t.endswith(PY_EXT))
    return {"base": base, "sha": sha, "changed": len(files), "by_file": by_file, "pytest": py, "vitest": js,
            "cmd_pytest": f"{NA_AZURE} pytest -q -p no:cacheprovider " + " ".join(shlex.quote(t) for t in py) if py else "",
            "cmd_vitest": f"{NA_AZURE} node_modules/.bin/vitest run " + " ".join(shlex.quote(t) for t in js) if js else ""}


def render(res: dict) -> str:
    L = [f"Затронутые тесты (быстрый предфильтр, НЕ заменяет prepush и CI): база {res['base']} → {res['sha']}, изменено файлов: {res['changed']}"]
    shown = 0
    for r in res["by_file"]:
        if r["tests"] or r["note"]:
            shown += 1
            tail = f" — {r['note']}" if r["note"] else ""
            L.append(f"  {r['status']} {r['file']} → {len(r['tests'])} тестов{tail}")
    if not shown:
        L.append("  изменений нет")
    L.append(f"pytest: {len(res['pytest'])} файлов; vitest: {len(res['vitest'])} файлов")
    if res["pytest"]:
        L += ["", "Команда pytest (один запуск):", res["cmd_pytest"]]
    if res["vitest"]:
        L += ["", "Команда vitest (один запуск):", res["cmd_vitest"]]
    if not res["pytest"] and not res["vitest"]:
        L += ["", "Список пуст: изменённые файлы не модули и не тесты, либо тестов на них нет. Это не «всё зелёное» — дальше prepush и CI."]
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", default="origin/main", help="откуда считать diff (по умолчанию origin/main)")
    ap.add_argument("--sha", default="HEAD", help="проверяемый коммит (по умолчанию HEAD)")
    ap.add_argument("--repo", default=".", help="копия репо (только чтение)")
    ap.add_argument("--files", action="store_true", help="только список pytest-файлов, по строке (для xargs и pytest)")
    ap.add_argument("--files-vitest", action="store_true", help="только список vitest-файлов (.ts), по строке")
    ap.add_argument("--json", action="store_true", help="вывод JSON")
    a = ap.parse_args(argv)
    try:
        repo = git(a.repo, "rev-parse", "--show-toplevel").strip()
        base = git(repo, "rev-parse", "--verify", "--quiet", a.base + "^{commit}").strip()
        sha = git(repo, "rev-parse", "--verify", "--quiet", a.sha + "^{commit}").strip()
        res = run(repo, base, sha)
    except (GitErr, OSError) as e:
        print(f"zatronutye_testy: {e}", file=sys.stderr)
        return 2
    res["base"], res["sha"] = base[:12], sha[:12]
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    elif a.files:
        print("\n".join(res["pytest"]))
    elif a.files_vitest:
        print("\n".join(res["vitest"]))
    else:
        print(render(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
