"""Страж: в тестах репо нет имён листов экзамена 99 и запаса 68 (T-try-etazhi-0 v2-страж, директор/Fable 28.11).
Ответы и кадры замороженных листов в репо класть нельзя (фикстуры — только наборы подстройки). Тест сам имён листов НЕ содержит:
  списки — вне репо: <папка заморозки>/ekzamen-99.txt и zapas-68.txt (по имени листа в строке);
  допущенные исключения — там же, dopushcheny-v-repo.tsv (лист<TAB>почему допущен; ведёт менеджер, не тест).
Где ищем: файлы `git ls-files` под tools/, у которых имя файла или любой папки пути начинается с «test» или содержит «fixture» (тесты и фикстуры);
ищем имя листа и в пути, и в содержимом (байты; граница — не буква/цифра слева, не цифра справа: gorod-123 ≠ gorod-1234).
Найдено имя не из исключений → FAIL со списком «файл → лист».
Строка итога (судить только по ней, урок 28.11): прошёл — «СТРАЖ ЗАМОРОЗКИ ПРОШЛИ: N» (N — файлов проверено, > 0);
нет списков (CI GitHub) — «СТРАЖ ЗАМОРОЗКИ ПРОПУЩЕНО: … проверено 0 — это НЕ зелёный», rc 0. Настоящая проверка — prepush на рабочей машине (там страж ВСЕГДА, ALWAYS).
Нет списков при FROZEN_LISTS_REQUIRED=1 (её ставит prepush_check.py, Fable 28.11) — «СТРАЖ ЗАМОРОЗКИ КРАСНЫЙ: списков заморозки нет (…), а prepush требует их —
проверка не сделана», rc 1: на рабочей машине без списков (папку сдвинули, другая машина) prepush не покажет зелёный без проверки.
  python tools/floorplan/etazhi/test_no_frozen_sheets_in_repo.py   (CI job planner — пропуск; prepush — всегда)
  FROZEN_LISTS_REQUIRED=1    — списки обязательны (prepush); FROZEN_LISTS_DIR=<папка>   — другая папка списков; FROZEN_EXCEPTIONS=<файл> — другой файл исключений (−контроль: несуществующий → красный на main)
  GUARD_REPO=<дерево git>   — проверить другое дерево (−контроль: worktree старой ветки с фикстурами экзамена → красный)"""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get('GUARD_REPO') or os.path.abspath(os.path.join(HERE, '..', '..', '..'))
LISTS = os.environ.get('FROZEN_LISTS_DIR') or '/home/pakar/remlab-logs/etazhi-walls/zamorozheno-spiski'
SPISKI = ('ekzamen-99.txt', 'zapas-68.txt')
EXC = os.environ.get('FROZEN_EXCEPTIONS') or os.path.join(LISTS, 'dopushcheny-v-repo.tsv')
REQUIRED = os.environ.get('FROZEN_LISTS_REQUIRED') == '1'      # ставит prepush_check.py (STEP_ENV): там пропуск — КРАСНЫЙ, не зелёный (Fable 28.11)


def names_of(path):
    return {x.strip() for x in open(path, encoding='utf-8') if x.strip() and not x.startswith('#')}


if not all(os.path.isfile(os.path.join(LISTS, f)) for f in SPISKI):
    if REQUIRED:
        print('СТРАЖ ЗАМОРОЗКИ КРАСНЫЙ: списков заморозки нет (%s), а prepush требует их — проверка не сделана' % LISTS)
        sys.exit(1)
    print('СТРАЖ ЗАМОРОЗКИ ПРОПУЩЕНО: списков заморозки нет (%s), проверено 0 — это НЕ зелёный; настоящая проверка — prepush на рабочей машине' % LISTS)
    sys.exit(0)

frozen = set()
for f in SPISKI:
    frozen |= names_of(os.path.join(LISTS, f))
if len(frozen) < 100:
    print('FAIL: в списках заморозки подозрительно мало имён: %d' % len(frozen))
    sys.exit(1)
allowed = {}
if os.path.isfile(EXC):
    for line in open(EXC, encoding='utf-8'):
        parts = line.rstrip('\n').split('\t')
        if parts[0].strip() and parts[0].strip() != 'лист' and not parts[0].startswith('#'):
            allowed[parts[0].strip()] = parts[1].strip() if len(parts) > 1 else ''
bad_exc = [s for s, why in allowed.items() if not why]
if bad_exc:
    print('FAIL: в файле исключений у %d строк нет причины (столбец «почему допущен»)' % len(bad_exc))
    sys.exit(1)

rx = re.compile(rb'(?<![0-9A-Za-z])(' + b'|'.join(re.escape(s.encode()) for s in sorted(frozen, key=len, reverse=True)) + rb')(?![0-9])')
files = subprocess.run(['git', 'ls-files', '-z', '--', 'tools'], cwd=REPO, capture_output=True, check=True).stdout.split(b'\0')
files = [f.decode() for f in files if f]
scope = [f for f in files if any(part.startswith('test') or 'fixture' in part for part in f.split('/')[1:])]
if not scope:
    print('FAIL: не найдено ни одного файла тестов под tools/ в %s — страж ничего не проверил' % REPO)
    sys.exit(1)

hits = {}       # (файл, лист)
for f in scope:
    for m in rx.finditer(f.encode()):
        hits.setdefault((f, m.group(1).decode()), 'путь')
    p = os.path.join(REPO, f)
    if not os.path.isfile(p):
        continue
    with open(p, 'rb') as fh:
        data = fh.read()
    for m in rx.finditer(data):
        hits.setdefault((f, m.group(1).decode()), 'содержимое')

# сам страж и отборщик — без имён листов ВООБЩЕ, даже допущенных (28.11: пример границы в docstring взяли из экзамена — исключение его скрыло)
STRICT = ('tools/floorplan/etazhi/test_no_frozen_sheets_in_repo.py', 'tools/ops/otbor_chistyj.py', 'tools/ops/tests/test_otbor_chistyj.py')
for f in STRICT:
    p = os.path.join(REPO, f)
    if os.path.isfile(p):
        with open(p, 'rb') as fh:
            for m in rx.finditer(fh.read()):
                hits[(f, m.group(1).decode())] = 'содержимое; в страже/отборщике имён быть не должно, исключения не действуют'
bad = sorted(k for k in hits if k[1] not in allowed or k[0] in STRICT)
ok_allowed = sorted({k[1] for k in hits if k[1] in allowed})
if bad:
    print('FAIL: в тестах репо имена листов экзамена 99 / запаса 68 (не из %s): %d совпадений, листов %d'
          % (os.path.basename(EXC), len(bad), len({s for _, s in bad})))
    for f, s in bad:
        print('  %s → %s (%s)' % (f, s, hits[(f, s)]))
    sys.exit(1)
print('СТРАЖ ЗАМОРОЗКИ ПРОШЛИ: %d (файлов тестов и фикстур под tools/; имён в списках %d, чужих совпадений 0; допущенных листов найдено %d из %d в исключениях)'
      % (len(scope), len(frozen), len(ok_allowed), len(allowed)))
