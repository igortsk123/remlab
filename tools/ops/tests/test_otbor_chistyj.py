"""Отборщик «до заморозки» tools/ops/otbor_chistyj.py (T-try-etazhi-0, урок «листы набора в репо», Fable/директор 28.11).
Свой мир во временной папке (remlab_tmp): маленький git-репо (git init + add, без коммита) и папка списков. Имена листов — выдуманные.
  + лист, упомянутый в содержимом файла репо, вычеркнут (с именем файла);  + лист в ИМЕНИ файла репо вычеркнут;
  + лист из другого списка вычеркнут (с именем списка);  − чистый лист остаётся;  − «похожий» лист (имя — начало чужого) остаётся;
  − сам кандидат и MD5SUMS в той же папке списков не вычёркивают; повторы кандидата — один раз.
  python tools/ops/tests/test_otbor_chistyj.py   (CI, job planner)"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
SCRIPT = os.path.join(ROOT, 'tools', 'ops', 'otbor_chistyj.py')
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_otbor_chistyj')
import tempfile  # noqa: E402

ok = 0


def check(cond, msg):
    global ok
    if not cond:
        print('FAIL:', msg)
        sys.exit(1)
    ok += 1


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(text)


with tempfile.TemporaryDirectory() as td:
    repo, sp = os.path.join(td, 'repo'), os.path.join(td, 'spiski')
    write(os.path.join(repo, 'tools', 'x', 'test_a.py'), 'SHEET = "gorod-111"\n# похожий, но длиннее: gorod-5550\n')
    write(os.path.join(repo, 'tools', 'x', 'fixtures', 'gorod-222-plan.json'), '{}\n')
    write(os.path.join(repo, 'README.md'), 'ничего\n')
    subprocess.run(['git', 'init', '-q', repo], check=True)
    subprocess.run(['git', 'add', '-A'], cwd=repo, check=True)
    write(os.path.join(sp, 'ekzamen.txt'), 'gorod-333\ngorod-999\n')
    write(os.path.join(sp, 'MD5SUMS.txt'), 'abc  gorod-444\n')
    kand = os.path.join(sp, 'kandidat.txt')            # кандидат лежит в той же папке списков — сам себя не вычёркивает
    write(kand, '# кандидаты\ngorod-111\ngorod-222\ngorod-333\ngorod-444\ngorod-555\ngorod-555\n\n')
    out = os.path.join(td, 'chistye.txt')
    cp = subprocess.run([sys.executable, '-B', '-I', SCRIPT, kand, '--spiski', sp, '--repo', repo, '--out', out], capture_output=True, text=True)
    check(cp.returncode == 0, 'отборщик отработал: %s' % cp.stderr[-300:])
    clean = open(out, encoding='utf-8').read().split()
    err = cp.stderr
    check('gorod-111' not in clean and 'вычеркнуто: gorod-111 → в репо: tools/x/test_a.py' in err, '+ лист из содержимого файла репо вычеркнут с именем файла: %s' % err)
    check('gorod-222' not in clean and 'вычеркнуто: gorod-222 → в репо: tools/x/fixtures/gorod-222-plan.json (путь)' in err, '+ лист из имени файла репо вычеркнут: %s' % err)
    check('gorod-333' not in clean and 'вычеркнуто: gorod-333 → в списке: ekzamen.txt' in err, '+ лист из другого списка вычеркнут с именем списка: %s' % err)
    check(clean == ['gorod-444', 'gorod-555'], '− чистые остались (gorod-555 один раз; «похожий» gorod-5550 в репо не цепляет; MD5SUMS и сам кандидат не списки): %s' % clean)
    check('вычеркнуто 3 · чистых 2' in err and 'списков наборов 1' in err, 'итоговая строка: %s' % err.splitlines()[0])

    # −контроль: тот же кандидат без папки со списком и в пустом репо — вычеркнуто только по репо / ничего
    sp2 = os.path.join(td, 'spiski-pusto')
    os.makedirs(sp2)
    cp = subprocess.run([sys.executable, '-B', '-I', SCRIPT, kand, '--spiski', sp2, '--repo', repo], capture_output=True, text=True)
    check(cp.returncode == 0 and cp.stdout.split() == ['gorod-333', 'gorod-444', 'gorod-555'], '−контроль: без списков gorod-333 не вычеркнут (вывод в stdout): %s' % cp.stdout.split())
    repo2 = os.path.join(td, 'repo2')
    write(os.path.join(repo2, 'a.txt'), 'пусто\n')
    subprocess.run(['git', 'init', '-q', repo2], check=True)
    subprocess.run(['git', 'add', '-A'], cwd=repo2, check=True)
    cp = subprocess.run([sys.executable, '-B', '-I', SCRIPT, kand, '--spiski', sp2, '--repo', repo2], capture_output=True, text=True)
    check(cp.returncode == 0 and cp.stdout.split() == ['gorod-111', 'gorod-222', 'gorod-333', 'gorod-444', 'gorod-555'] and 'вычеркнуто 0' in cp.stderr,
          '−контроль: чистый репо и нет списков — никто не вычеркнут: %s' % cp.stdout.split())

print('ОТБОРЩИК «ДО ЗАМОРОЗКИ»: ВСЕ ПРОВЕРКИ ПРОШЛИ: %d' % ok)
