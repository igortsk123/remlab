"""Отборщик «до заморозки»: из кандидатного списка листов убрать те, что уже засвечены (урок «листы набора в репо», T-try-etazhi-0, Fable/директор 28.11).
Новый набор (экзамен, запас, сотня) нельзя собирать из листов, которые (1) уже упомянуты в репо (фикстуры, тесты, код, доки — модель и правила их «видели»)
или (2) уже входят в другой использованный набор. Скрипт только читает: списки — по именам листов, кадры и ответы наборов не открывает.

Вход:  KANDIDATY — файл, один лист на строку (пустые и «#…» пропускаются).
       --spiski DIR — папка со списками использованных наборов: все *.txt, кроме самого кандидата и MD5SUMS*
                      (умолчание /home/pakar/remlab-logs/etazhi-walls/zamorozheno-spiski).
       --repo DIR   — репо (умолчание — корень git этого скрипта); ищется по `git ls-files`: путь файла и содержимое (`git grep -F -w`).
Выход: чистый список — в --out FILE (или stdout); отчёт «вычеркнуто N: лист → почему (файл репо / какой список)» — в stderr. rc 0.
       Граница имени — слово целиком (gorod-123 не цепляет gorod-1234).
Запуск:
  python3 tools/ops/otbor_chistyj.py ~/remlab-logs/…/kandidaty.txt --out ~/remlab-logs/…/kandidaty-chistye.txt
  python3 tools/ops/otbor_chistyj.py kandidaty.txt --spiski <папка> --repo <репо>
Тест: python tools/ops/tests/test_otbor_chistyj.py (CI, job planner)."""
import argparse
import glob
import os
import re
import subprocess
import sys

SPISKI = '/home/pakar/remlab-logs/etazhi-walls/zamorozheno-spiski'


def read_names(path):
    out = []
    for line in open(path, encoding='utf-8'):
        s = line.strip()
        if s and not s.startswith('#'):
            out.append(s)
    return out


def repo_hits(repo, names):
    """{лист: файл репо} — первое найденное место: путь файла (git ls-files) или содержимое (git grep -F -w по всем отслеживаемым)."""
    hits = {}
    if not names:
        return hits
    files = subprocess.run(['git', 'ls-files', '-z'], cwd=repo, capture_output=True, check=True).stdout.decode('utf-8', 'replace').split('\0')
    want = set(names)
    rx = re.compile(r'(?<![0-9A-Za-z])(' + '|'.join(re.escape(n) for n in sorted(want, key=len, reverse=True)) + r')(?![0-9A-Za-z])')
    for f in files:
        for m in rx.finditer(f):
            hits.setdefault(m.group(1), f + ' (путь)')
    # содержимое: шаблоны — через stdin (-f -), без временных файлов
    cp = subprocess.run(['git', 'grep', '--no-color', '-a', '-o', '-w', '-F', '-z', '-f', '-'], cwd=repo, input='\n'.join(sorted(want)).encode('utf-8'),
                        capture_output=True)
    if cp.returncode not in (0, 1):
        raise SystemExit('git grep упал: rc %d %s' % (cp.returncode, cp.stderr.decode('utf-8', 'replace')[-300:]))
    for line in cp.stdout.decode('utf-8', 'replace').splitlines():
        if '\0' not in line:
            continue
        f, nm = line.split('\0', 1)
        nm = nm.strip()
        if nm in want and nm not in hits:
            hits[nm] = f
    return hits


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('kandidaty')
    ap.add_argument('--spiski', default=SPISKI)
    ap.add_argument('--repo', default=None)
    ap.add_argument('--out', default=None)
    a = ap.parse_args(argv)
    repo = a.repo or subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=os.path.dirname(os.path.abspath(__file__)),
                                    capture_output=True, text=True, check=True).stdout.strip()
    kand = read_names(a.kandidaty)
    if not os.path.isdir(a.spiski):
        raise SystemExit('нет папки списков: %s' % a.spiski)
    self_path = os.path.realpath(a.kandidaty)
    used = {}            # лист → список
    nspisok = 0
    for p in sorted(glob.glob(os.path.join(a.spiski, '*.txt'))):
        if os.path.realpath(p) == self_path or os.path.basename(p).startswith('MD5SUMS'):
            continue
        nspisok += 1
        for nm in read_names(p):
            used.setdefault(nm, os.path.basename(p))
    rh = repo_hits(repo, kand)
    clean, drop = [], []
    seen = set()
    for nm in kand:
        if nm in seen:
            continue
        seen.add(nm)
        why = []
        if nm in rh:
            why.append('в репо: ' + rh[nm])
        if nm in used:
            why.append('в списке: ' + used[nm])
        (drop if why else clean).append((nm, '; '.join(why)))
    body = ''.join(nm + '\n' for nm, _ in clean)
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as fh:
            fh.write(body)
    else:
        sys.stdout.write(body)
    print('кандидатов %d (без повторов %d) · списков наборов %d · вычеркнуто %d · чистых %d' % (len(kand), len(seen), nspisok, len(drop), len(clean)), file=sys.stderr)
    for nm, why in drop:
        print('  вычеркнуто: %s → %s' % (nm, why), file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
