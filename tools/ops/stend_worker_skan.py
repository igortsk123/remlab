#!/usr/bin/env python3
"""Какие папки/файлы репо нужны коду воркера /try вне `tools/{floorplan,scout,ops}` — для `git archive` при установке воркера стенда.

Причина (Z101, 24.12): воркер стенда ставился из `git archive <SHA> tools/floorplan tools/scout tools/ops`, а сборка 3D (`tools/scout/flat215_demo.py`)
читает `services/planner-solver/rules/occupancy.json`, `public/vendor/planwalk/planwalk.html` и др. — оба задания владельца закрылись «готово без тура»
(экран «Не получилось собрать тур», `bundleVersion <= 0`). Ошибка была видна только в журнале воркера.

Как ищет: замыкание импортов от `worker.py`, `flat215_demo.py`, `conveyor.py` по папкам `tools/floorplan{,/etazhi}`, `tools/scout`, `tools/ops`; в каждом файле — пути
от корня репо, записанные как `parents[N] / 'a' / 'b'`, `HERE.parent.parent / 'a'`, `os.path.join(HERE, '..', '..', 'a', 'b')` (N и число `..` = глубина файла).
Пути, собранные иначе (f-строки, переменные), сканер не видит — их находит только журнал воркера; нашлось новое — дописать в рецепт и в `ISKLYUCHENIYA`/тест.

  python3 tools/ops/stend_worker_skan.py [корень_репо]   — печатает пути вне выкладки воркера (для строки `git archive` в `infra/test-env/stend-worker-povtor-sudo.md`)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

KOREN = Path(__file__).resolve().parents[2]
STARTY = ('tools/floorplan/worker.py', 'tools/scout/flat215_demo.py', 'tools/floorplan/conveyor.py')
PAPKI = ('tools/floorplan', 'tools/floorplan/etazhi', 'tools/scout', 'tools/ops')
V_VYKLADKE = ('tools/floorplan', 'tools/scout', 'tools/ops')       # что и так ставится целиком
STR = r"""['"]([^'"]+)['"]"""
RE_IMP = re.compile(r"^\s*(?:from\s+([A-Za-z_]\w*)(?:\.[\w.]+)?\s+import|import\s+([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*))", re.M)
RE_PARENTS = re.compile(r"parents\[(\d)\]((?:\s*/\s*" + STR + r")+)")
RE_HERE = re.compile(r"\bHERE((?:\.parent)+)((?:\s*/\s*" + STR + r")+)")
RE_JOIN = re.compile(r"os\.path\.join\(\s*(?:HERE|os\.path\.dirname\(__file__\))((?:\s*,\s*['\"]\.\.['\"])+)((?:\s*,\s*" + STR + r")+)")


def _najti(koren: Path, imya: str) -> Path | None:
    for p in PAPKI:
        for c in (koren / p / (imya + '.py'), koren / p / imya / '__init__.py'):
            if c.is_file():
                return c
    return None


def zamykanie(koren: Path = KOREN, starty=STARTY) -> dict[Path, str]:
    seen: dict[Path, str] = {}
    ochered = [koren / s for s in starty if (koren / s).is_file()]
    while ochered:
        f = ochered.pop()
        if f in seen:
            continue
        text = f.read_text(encoding='utf-8', errors='replace')
        seen[f] = text
        for m in RE_IMP.finditer(text):
            for imya in [m.group(1)] if m.group(1) else re.split(r"\s*,\s*", m.group(2)):
                c = _najti(koren, imya)
                if c is not None:
                    ochered.append(c)
    return seen


def ssylki(kod: dict[Path, str], koren: Path = KOREN) -> dict[str, set[str]]:
    """{путь от корня репо: {файлы кода, что на него ссылаются}} — только пути вне `tools/{floorplan,scout,ops}`."""
    out: dict[str, set[str]] = {}
    for f, text in kod.items():
        rel = f.relative_to(koren)
        d = len(rel.parts) - 1
        puti = [(m.group(2), int(m.group(1)) == d) for m in RE_PARENTS.finditer(text)]
        puti += [(m.group(2), m.group(1).count('.parent') == d) for m in RE_HERE.finditer(text)]
        puti += [(m.group(2), m.group(1).count('..') == d) for m in RE_JOIN.finditer(text)]
        for chast, k_kornyu in puti:
            if k_kornyu:
                p = '/'.join(re.findall(STR, chast))
                if not any(p == v or p.startswith(v + '/') for v in V_VYKLADKE):
                    out.setdefault(p, set()).add(str(rel))
    return out


def pokryto(put: str, archive: list[str]) -> bool:
    """Путь покрыт, если `git archive` берёт его самого или папку над ним."""
    return any(put == a.rstrip('/') or put.startswith(a.rstrip('/') + '/') for a in archive)


if __name__ == '__main__':
    k = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else KOREN
    for p, kto in sorted(ssylki(zamykanie(k), k).items()):
        print(p, '←', ', '.join(sorted(kto))[:100])
