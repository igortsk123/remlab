"""Z3949: мутанты na_azure_byudzhet.py — каждый должен быть пойман тестами test_na_azure_byudzhet_z3949.py (копия модуля + тестов в каталоге мутанта)."""
import os
import shutil
import subprocess
import sys
import tempfile

SRC = os.path.abspath(sys.argv[1])
PY = '/home/remlab/venvs/scout/bin/python'
OPS = os.path.join(SRC, 'tools/ops')
MUTANTY = [
    ('граница бюджета <= → <', "zanyato_sejchas + cpu <= b", "zanyato_sejchas + cpu < b"),
    ('FIFO: берёт не только голова', "if ocher and ocher[0] == imya_b and zanyato_sejchas", "if ocher and imya_b in ocher and zanyato_sejchas"),
    ('без потолка стоимости бюджетом', "return max(1, min(r, b)), 'по команде'", "return max(1, r), 'по команде'"),
    ('prepush без стоимости — 1', "return b, 'prepush без понятной стоимости — весь пул'", "return 1, 'prepush без понятной стоимости — весь пул'"),
    ('составное — минимум вместо максимума', "return max(naideno) if naideno else None\n\n\ndef otsenit(", "return min(naideno) if naideno else None\n\n\ndef otsenit("),
    ('бюджет не возвращается при выходе', "        try:\n            os.unlink(self.put)\n        except OSError:\n            pass\n        try:\n            os.close(self.fd)", "        try:\n            os.close(self.fd)"),
    ('мёртвый держатель считается живым', "                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n                if ubrat_mertvye:", "                raise BlockingIOError\n                if ubrat_mertvye:"),
    ('-n auto не весь пул', "est.append(pul_cpu if n in ('auto', 'logical')", "est.append(1 if n in ('auto', 'logical')"),
    ('класс: prepush не по слову', "or 'prepush' in komanda.lower():", "or False:"),
    ('env не режет пулы', "return 'export ' + ' '.join(f'{i}={n}' for i in imena) + '; '", "return ''"),
]
itog = []
MUTANTY = [('БАЗА без изменений (должна быть зелёной)', 'PULY = (', 'PULY = (')] + MUTANTY
for nazv, staroe, novoe in MUTANTY:
    t = tempfile.mkdtemp(prefix='mut-', dir=os.environ.get('TMPDIR'))
    # ферма ссылок: весь tools/ — ссылками (у azure_run свои соседи), tools/ops — ссылками, кроме мутируемого модуля (копия)
    tt, to = os.path.join(t, 'tools'), os.path.join(t, 'tools', 'ops')
    os.makedirs(to)
    for imya in os.listdir(os.path.join(SRC, 'tools')):
        if imya != 'ops':
            os.symlink(os.path.join(SRC, 'tools', imya), os.path.join(tt, imya))
    for imya in os.listdir(OPS):
        if imya not in ('na_azure_byudzhet.py', '__pycache__', 'tests'):
            os.symlink(os.path.join(OPS, imya), os.path.join(to, imya))
    shutil.copy(os.path.join(OPS, 'na_azure_byudzhet.py'), to)
    os.makedirs(os.path.join(to, 'tests'))
    shutil.copy(os.path.join(OPS, 'tests', 'test_na_azure_byudzhet_z3949.py'), os.path.join(to, 'tests'))   # настоящий файл, не ссылка: иначе pytest возьмёт модуль из настоящего места
    p = os.path.join(to, 'na_azure_byudzhet.py')
    s = open(p, encoding='utf-8').read()
    if s.count(staroe) != 1:
        itog.append((nazv, 'НЕ ПРИМЕНИЛСЯ'))
        continue
    open(p, 'w', encoding='utf-8').write(s.replace(staroe, novoe))
    r = subprocess.run([PY, '-m', 'pytest', '-q', '-x', '-p', 'no:cacheprovider', os.path.join(to, 'tests', 'test_na_azure_byudzhet_z3949.py')], capture_output=True, text=True, timeout=300,
                       env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, cwd=t)
    itog.append((nazv, ('ЗЕЛЁНАЯ' if r.returncode == 0 else 'КРАСНАЯ ' + r.stdout[-300:]) if staroe == novoe else 'ПОЙМАН' if r.returncode != 0 else 'ВЫЖИЛ'))
for nazv, v in itog:
    print(f'{v:14} {nazv}')
print(f'поймано {sum(1 for _, v in itog if v == "ПОЙМАН")} из {len(itog)}')
