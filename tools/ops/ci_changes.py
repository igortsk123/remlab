#!/usr/bin/env python3
"""Нужны ли тяжёлые проверки CI на этом пуше (Z117, экономия минут; директор 22.12).

Тяжёлые job `ci.yml` (e2e, floorplan, solver, scout-*, db-init, draft-image — 78 % минут) пропускаются, когда от последнего УСПЕШНОГО прогона CI
(предка этого коммита) изменились только заметки памяти `.memory_bank/**/*.md`. Лёгкие (gate с аудитом памяти, ops, plan-evidence) идут всегда.

  python tools/ops/ci_changes.py             — в job `changes`: пишет heavy=true|false в $GITHUB_OUTPUT (и причину в сводку шага)
  python tools/ops/ci_changes.py --selftest  — таблицы решений и сторож «тест тяжёлой job читает заметку» (CI, job ops)

ПРАВИЛО БАЗЫ (почему не «предыдущий коммит»): CI на main отменяется новым пушем (`cancel-in-progress`), красный прогон тоже ничего не доказал. База —
последний прогон `ci.yml` на main с итогом success, чей коммит — предок текущего. Код отменённого или красного прогона между базой и этим пушем попадает в разницу
→ тяжёлые идут. Любое сомнение (нет API, нет базы в истории, пустая разница, сбой git, не пуш в main) → heavy=true: пропуск только при доказанном «одни заметки».
"""
import json
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))

# Заметки, которые читают тесты тяжёлых job: правка такой заметки пропуску не подлежит (сторож — selftest ниже)
HEAVY_DOCS = frozenset({
    '.memory_bank/domain/try-isklyucheniya.md',   # tests/floorplan/test_try_isklyucheniya.py сверяет код с этим документом
    '.memory_bank/domain/demo-scenario-map.md',   # e2e/live/demo-scenarios.live.ts
})
# Файлы тестов тяжёлых job, где «memory_bank» встречается, но заметки из репозитория НЕ читаются — с причиной (иначе selftest красный)
FIKSTURY = {
    'tests/floorplan/test_try_komment.py': 'пишет свои заметки во временный репозиторий',
    'tools/scout/tests/test_prepush_pravila.py': 'пути — строки для отбора правил, файлы не открываются',
    'services/planner-solver/tests/test_passage_norms.py': 'только ссылка на канон в докстринге, заметка не открывается',
}
TEST_DIRS = ('tests/floorplan/', 'services/', 'tools/scout/', 'tools/floorplan/', 'tools/assets/', 'e2e/', 'tests/unit/')


def tolko_zametki(files):
    """Пустая строка — все пути из заметок памяти, не нужных тестам; иначе первый путь, который тяжёлые проверки обязаны увидеть."""
    for f in files:
        if not (f.startswith('.memory_bank/') and f.endswith('.md')) or f in HEAVY_DOCS:
            return f
    return ''


def vybrat_bazu(runs, tek_id, predok):
    """Новейший успешный прогон (список — новые первыми), кроме текущего, чей коммит — предок HEAD и есть в истории."""
    for r in runs:
        sha = r.get('head_sha') or ''
        if r.get('id') == tek_id or r.get('conclusion') != 'success' or not sha:
            continue
        if predok(sha):
            return sha
    return None


def reshenie(event, ref, runs, tek_id, predok, diff):
    """-> (heavy: bool, причина). diff(base) -> список путей или None при сбое git."""
    if event != 'push' or ref != 'refs/heads/main':
        return True, f'событие {event or "?"} на {ref or "?"}: пропуск только для пуша в main'
    base = vybrat_bazu(runs, tek_id, predok)
    if not base:
        return True, 'нет успешного прогона-предка в истории — полная проверка'
    files = diff(base)
    if files is None:
        return True, f'git diff {base[:8]}..HEAD не прочитан — полная проверка'
    if not files:
        return True, f'от {base[:8]} изменений нет (повторный запуск) — полная проверка'
    first = tolko_zametki(files)
    if first:
        return True, f'от успешного {base[:8]} изменено {len(files)} файлов, в том числе {first} — полная проверка'
    return False, f'от успешного {base[:8]} изменены только заметки ({len(files)} файлов `.memory_bank/**/*.md`) — тяжёлые проверки пропущены'


def _git(*args):
    return subprocess.run(['git', '-C', ROOT, *args], capture_output=True, text=True, timeout=120)


def _main():
    runs = []
    event, ref = os.environ.get('GITHUB_EVENT_NAME', ''), os.environ.get('GITHUB_REF', '')
    tek = int(os.environ.get('GITHUB_RUN_ID') or 0)
    if event == 'push' and ref == 'refs/heads/main':
        try:
            r = subprocess.run(['gh', 'api', f'repos/{os.environ["GITHUB_REPOSITORY"]}/actions/workflows/ci.yml/runs?branch=main&event=push&status=success&per_page=30',
                                '--jq', '[.workflow_runs[] | {id, head_sha, conclusion}]'], capture_output=True, text=True, timeout=120)
            runs = json.loads(r.stdout) if r.returncode == 0 else []
        except Exception:
            runs = []

    def predok(sha):
        return _git('merge-base', '--is-ancestor', sha, 'HEAD').returncode == 0

    def diff(base):
        d = _git('diff', '--name-only', base, 'HEAD')
        return d.stdout.split('\n')[:-1] if d.returncode == 0 else None

    try:
        heavy, why = reshenie(event, ref, runs, tek, predok, diff)
    except Exception as e:   # любое неожиданное — полная проверка, не пропуск
        heavy, why = True, f'сбой решателя ({type(e).__name__}: {str(e)[:80]}) — полная проверка'
    print(f'heavy={"true" if heavy else "false"} — {why}')
    for var, text in (('GITHUB_OUTPUT', f'heavy={"true" if heavy else "false"}\n'), ('GITHUB_STEP_SUMMARY', f'**Тяжёлые проверки: {"идут" if heavy else "пропущены"}** — {why}\n')):
        p = os.environ.get(var)
        if p:
            with open(p, 'a', encoding='utf-8') as fh:
                fh.write(text)
    return 0


def zametki_v_testah(root=ROOT):
    """Файлы тестов тяжёлых job со словом memory_bank вне комментариев: {путь: [строки]} — их читают или не читают, решает человек (HEAVY_DOCS / FIKSTURY)."""
    r = subprocess.run(['git', '-C', root, 'ls-files'], capture_output=True, text=True, timeout=120)
    out = {}
    for p in r.stdout.split('\n'):
        b = os.path.basename(p)
        if not p.startswith(TEST_DIRS) or not (p.endswith(('.py', '.ts', '.tsx', '.mjs', '.js', '.sh', '.json'))):
            continue
        if not ('/tests/' in p or b.startswith('test_') or '.test.' in b or '.spec.' in b or p.startswith(('e2e/', 'tests/'))):
            continue
        try:
            with open(os.path.join(root, p), encoding='utf-8', errors='replace') as fh:
                hits = [s.strip() for s in fh if 'memory_bank' in s and not s.lstrip().startswith(('#', '//'))]
        except OSError:
            continue
        if hits:
            out[p] = hits
    return out


def _selftest():
    bad = []

    def check(cond, msg):
        if not cond:
            bad.append(msg)
    for files, want in [
        (['.memory_bank/plans/x.md', '.memory_bank/core/y.md'], ''),
        (['.memory_bank/plans/x.md', 'tools/ops/a.py'], 'tools/ops/a.py'),
        (['.memory_bank/domain/try-isklyucheniya.md'], '.memory_bank/domain/try-isklyucheniya.md'),
        (['.memory_bank/guides/product-book-map.json'], '.memory_bank/guides/product-book-map.json'),
        (['.memory_bank/_intake/a.tsv'], '.memory_bank/_intake/a.tsv'),
        (['README.md'], 'README.md'),
        (['docs/tech-spec.md'], 'docs/tech-spec.md'),
        (['.claude/rules/00-operating-index.md'], '.claude/rules/00-operating-index.md'),
        (['tools/floorplan/PROMPT-do-v3.md'], 'tools/floorplan/PROMPT-do-v3.md'),
        (['.github/workflows/ci.yml'], '.github/workflows/ci.yml'),
        (['memory_bank/x.md'], 'memory_bank/x.md'),
    ]:
        check(tolko_zametki(files) == want, f'tolko_zametki({files}) != {want!r}')
    runs = [{'id': 9, 'head_sha': 'c', 'conclusion': 'success'}, {'id': 8, 'head_sha': 'b', 'conclusion': 'failure'},
            {'id': 7, 'head_sha': 'a', 'conclusion': 'success'}, {'id': 6, 'head_sha': 'z', 'conclusion': 'success'}]
    check(vybrat_bazu(runs, 0, lambda s: s in ('a', 'b', 'c')) == 'c', 'база — новейший успешный предок')
    check(vybrat_bazu(runs, 9, lambda s: s in ('a', 'b', 'c')) == 'a', 'текущий прогон не база, красный — не база')
    check(vybrat_bazu(runs, 9, lambda s: s == 'b') is None, 'красный прогон базой не бывает')
    check(vybrat_bazu(runs, 0, lambda s: False) is None, 'нет предка в истории — базы нет')
    check(vybrat_bazu([{'id': 1, 'head_sha': '', 'conclusion': 'success'}], 0, lambda s: True) is None, 'прогон без коммита — не база')
    docs = ['.memory_bank/plans/x.md']
    h, _ = reshenie('push', 'refs/heads/main', runs, 0, lambda s: True, lambda b: docs)
    check(h is False, 'одни заметки от успешного предка — пропуск')
    h, _ = reshenie('push', 'refs/heads/main', runs, 0, lambda s: True, lambda b: docs + ['tools/a.py'])
    check(h is True, 'есть код — идём')
    h, _ = reshenie('push', 'refs/heads/main', runs, 0, lambda s: False, lambda b: docs)
    check(h is True, 'нет базы — идём')
    h, _ = reshenie('push', 'refs/heads/main', [], 0, lambda s: True, lambda b: docs)
    check(h is True, 'API не дал прогонов — идём')
    h, _ = reshenie('push', 'refs/heads/main', runs, 0, lambda s: True, lambda b: None)
    check(h is True, 'git diff упал — идём')
    h, _ = reshenie('push', 'refs/heads/main', runs, 0, lambda s: True, lambda b: [])
    check(h is True, 'пустая разница (повтор) — идём')
    for ev, ref in (('pull_request', 'refs/pull/1/merge'), ('workflow_dispatch', 'refs/heads/main'), ('push', 'refs/heads/x'), ('', '')):
        h, _ = reshenie(ev, ref, runs, 0, lambda s: True, lambda b: docs)
        check(h is True, f'{ev or "?"} {ref or "?"}: только пуш в main пропускает')
    # сторож: тест тяжёлой job читает заметку — в HEAVY_DOCS или в FIKSTURY с причиной
    for p, hits in zametki_v_testah().items():
        if p in FIKSTURY:
            continue
        check(all(any(d in s for d in HEAVY_DOCS) for s in hits),
              f'{p}: тест тяжёлой job упоминает memory_bank ({hits[0][:80]}) — добавьте заметку в HEAVY_DOCS или файл в FIKSTURY с причиной (иначе правка заметки пропустит его проверку)')
    for p in FIKSTURY:
        check(os.path.isfile(os.path.join(ROOT, p)), f'FIKSTURY: файла {p} нет — уберите запись')
    for d in HEAVY_DOCS:
        check(os.path.isfile(os.path.join(ROOT, d)), f'HEAVY_DOCS: заметки {d} нет — путь устарел')
    for b in bad:
        print('✗', b)
    print(f'ci_changes selftest: ошибок {len(bad)}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(_selftest() if '--selftest' in sys.argv else _main())
