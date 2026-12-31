"""Z2639 (план Астры, шаг 5): принуждение na-azure в `r` — `azure_run.dlya_r` и дыры Z2583 (r4).
Чистые функции разбора, реальный pytest/pnpm в пробах не запускается."""
import importlib.util
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
spec = importlib.util.spec_from_file_location('azure_run_r', os.path.join(HERE, '..', 'azure_run.py'))
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)

TYAZHELOE = [
    'pytest tools/ops/tests/test_x.py -q',
    'python -m pytest x.py',
    'python3 -m pytest x.py',
    'bash -c "pytest x.py"',
    'bash -c "cd /tmp && pnpm vitest run"',
    'pnpm vitest',
    'pnpm build',
    'next build',
    'playwright test',
    'timeout 5 pytest x.py',
    '/usr/bin/python3 -m pytest x.py',
    'env X=1 pytest x.py',
    'pnpm test',
    'pnpm e2e',
    'cd /home/pakar/remlab-wt/x && pnpm test',
    "sh -c 'timeout 60 bash -c \"pytest x.py\"'",
    'nice -n 5 pytest -n 4 tools',
    'git status && pytest x.py',
    'python3 -c "import pytest; pytest.main([\'x.py\'])"',
    'python3 -c "import subprocess; subprocess.run([\'pytest\', \'x.py\'])"',
    'echo $(pytest x.py)',
]

LEGKOE = [
    'git grep -n foo -- tools', 'git status', 'git log --oneline -3', 'git diff --stat', 'ls', 'ls -la tools/ops', 'cat README.md', 'sed -n 1,5p x.md',
    'python3 -c pass', 'python3 -c "print(1)"', 'tar tf x.tar', 'tar -tf x.tar', 'tar tzf x.tgz', 'tar --list -f x.tar', 'unzip -l x.zip', 'unzip -Z x.zip',
    'tmux list-windows', 'printf "%s\\n" x', 'echo hi >> hod.txt', 'scp a b:c', 'ssh -o BatchMode=yes h date',
    'ochered-rabochih spisok', 'hod-zapis x', 'ssh common@192.168.0.195 ochered-rabochih vzyat --kto p1 --napr 1',
    'bash -c "echo pytest is mentioned"', 'echo pytest', 'grep -rn pytest tools/ops | head',
    'python3 -c "print(\'pytest\')"', 'git commit -m "тест pytest и vitest"',
]


@pytest.mark.parametrize('cmd', TYAZHELOE)
def test_tyazheloe_otkaz_126_s_podskazkoj(cmd):
    kod, tekst = A.dlya_r(cmd, koren='/nonexistent-no-package-json')
    assert kod == 126, cmd
    assert tekst.startswith('запусти: bash ~/remlab-logs/na-azure '), tekst
    assert not tekst.startswith('запусти: bash ~/remlab-logs/na-azure --'), tekst           # na-azure первое слово «--» не знает (CR r14)
    assert A._podskazka(cmd) in tekst


@pytest.mark.parametrize('cmd', LEGKOE)
def test_legkoe_prokhodit(cmd):
    assert A.dlya_r(cmd, koren='/nonexistent-no-package-json') == (0, ''), cmd


@pytest.mark.parametrize('role', ['директор', 'ведущий'])
def test_direktor_i_vedushchij_bez_prinuzhdeniya(role):
    assert A.dlya_r('pytest x.py', role=role) == (0, '')


def test_rabochij_i_pustaya_rol_pod_prinuzhdeniem():
    assert A.dlya_r('pytest x.py', role='рабочий')[0] == 126
    assert A.dlya_r('pytest x.py', role='')[0] == 126


def test_nerazobrannaya_stroka_ne_lomaet_r():
    assert A.dlya_r('echo "не закрыто', koren='/nonexistent-no-package-json') == (0, '')


@pytest.mark.parametrize('cmd', ['tar tf x.tar', 'tar -tzf x.tgz', 'unzip -l x.zip', 'unzip -Z1 x.zip'])
def test_chtenie_arkhiva_legkoe_v_klassifikatore(cmd):
    assert A.klass(cmd, '/nonexistent')[0] == 'legkoe', cmd


@pytest.mark.parametrize('cmd', ['tar xf x.tar', 'tar czf a.tgz d', 'tar -xzf x.tgz -C /tmp', 'unzip x.zip', 'unzip -o x.zip'])
def test_raspakovka_ne_legkoe(cmd):
    assert A.klass(cmd, '/nonexistent')[0] != 'legkoe', cmd


@pytest.mark.parametrize('cmd', [
    'timeout 600 bash -c "cd /home/remlab && pnpm test"', 'bash -c "cd /tmp && pnpm vitest run"', 'sh -c "cd ~/x && pytest"',
    'timeout -k 10s 600s bash -c \'cd /tmp && pytest\'', 'pytest x && cd /tmp', 'echo $(cd /tmp && pwd) && pytest',
])
def test_cd_vnutri_obertok_dayot_otkaz(cmd, tmp_path):
    (tmp_path / '.git').mkdir()
    with pytest.raises(A.Otkaz):
        A.dlya_cpu1(cmd, cwd=str(tmp_path))


def test_cd_otnositelnyj_vnutri_ne_otkaz(tmp_path):
    (tmp_path / '.git').mkdir()
    (tmp_path / 'sub').mkdir()
    kg, pod, ost = A.dlya_cpu1('timeout 60 bash -c "cd sub && pytest"', cwd=str(tmp_path))
    assert kg == str(tmp_path) and ost.startswith('timeout 60')


def test_cd_v_nachale_kak_ranshe_menyaet_kopiyu(tmp_path):
    (tmp_path / '.git').mkdir()
    kg, pod, ost = A.dlya_cpu1(f'cd {tmp_path} && pnpm test', cwd='/')
    assert kg == str(tmp_path) and ost == 'pnpm test'


def test_cd_vse_celi_na_lyuboj_glubine():
    assert A.cd_vnutri('timeout 5 bash -c "cd /a && sh -c \'cd /b\'"') == ['/a', '/b']
    assert A.cd_vnutri('ls') == []


def test_na_cpu1_put_venv_v_komande():
    s = A.komanda_cpu1('bash -c pytest', '/home/remlab/jobs/x')
    assert '/venvs/scout/bin' in s and 'export PATH=' in s


# ---- круг 2 (CR r14): два списка. ТВЁРДО тяжёлое — 126; всё прочее проходит ----
BLOKER_1_NA_AZURE = [      # путь, которым тесты РАЗРЕШЕНЫ, `r` не режет
    'bash ~/remlab-logs/na-azure pytest tools/ops/tests/test_x.py -q',
    'bash /home/pakar/remlab-logs/na-azure pytest tools/ops/tests/test_x.py -q',
    'bash ~/remlab-logs/na-azure -- pytest tools/ops/tests/test_x.py',
    'bash na-azure -- pytest x.py',
    'cd /home/pakar/remlab-wt/p12 && bash ~/remlab-logs/na-azure pnpm -s typecheck',
    'cd ~/remlab-wt/p12 && bash ~/remlab-logs/na-azure pytest x.py -n 2',
    'NA_AZURE_T=1800 bash ~/remlab-logs/na-azure pytest x.py',
    'timeout 900 bash ~/remlab-logs/na-azure pytest x.py',
    'nice -n 19 bash ~/remlab-logs/na-azure pnpm test',
    'bash ~/remlab-logs/na-azure bash -c "pytest x.py && pnpm vitest run"',
    "bash ~/remlab-logs/na-azure bash -c 'cd tools && pytest -q'",
    'bash ~/remlab-logs/na-azure python3 -c "print(1)"',
    '~/remlab-logs/na-azure pytest x.py',
    'python3 /home/pakar/igor/remlab/tools/ops/azure_run.py --azure --okno p12 -- timeout 600 pytest x.py',
    '/usr/bin/python3 -B tools/ops/azure_run.py --azure --okno p12 -- pnpm test',
]
BLOKER_2_POVSEDNEVNOE = [  # скрипты, хуки, утилиты, слово «pytest» в тексте аргумента
    'bash x.sh', 'sh x.sh', 'bash /nonexistent/net-takogo.sh', 'bash ~/remlab-logs/T-X-net-takogo/z.sh',
    'nice -n 19 timeout 60 bash ~/remlab-logs/T-20261231-r14/z2645.sh',
    'scp -q common@192.168.0.195:/home/pakar/remlab-wt/r14/z.sh ~/remlab-logs/T-X/z.sh && nice -n 19 timeout 60 bash ~/remlab-logs/T-X/z.sh',
    'D=~/remlab-logs/T-X; nice -n 19 timeout 60 bash $D/z.sh', 'bash $D/z.sh',
    'node tools/hooks/session-freshness.mjs', 'node tools/hooks/session-reminder.mjs --block', 'node tools/memory-project-audit.mjs', 'node tools/ops/hook.mjs',
    'python3 tools/direktor/ochered_rabochih.py spisok', 'python3 tools/direktor/ochered_rabochih.py sdat Z1 --kto p1 "pytest 5 passed"',
    'python3 tools/direktor/hod_zapis.py "vitest 95 passed"', 'python3 tools/ops/foo.py --arg pytest',
    'tmux send-keys -t common:x "pytest" Enter', "tmux send-keys -t x 'pytest tools/ops' Enter", 'tmux send-keys -t x "pnpm test" Enter',
    'printf "СДАЛ Z1 · pytest прошёл\\n" >> ~/remlab-logs/T-X/hod.txt',
    'pnpm install', 'pnpm lint', 'bash -c "bash x.sh"', 'sh -c \'node tools/hooks/x.mjs\'',
]
TVERDO_TYAZHELOE_DOP = [
    'tsc --noEmit', 'npx tsc -p .', 'pnpm typecheck', 'pnpm run typecheck', 'docker build .', 'docker buildx build .', 'next build', 'pnpm exec next build',
    'node node_modules/.bin/vitest run', 'npx vitest run', 'pnpm exec playwright test', 'npx playwright test --project=chromium', 'python3 -m playwright install',
    'nice -n 5 timeout 600 pytest -n 2 x', 'cd /tmp && tsc', 'VAR=1 pytest x', 'bash -c "tsc && echo ok"', '/home/remlab/venvs/scout/bin/python -m pytest x.py',
]


@pytest.mark.parametrize('cmd', BLOKER_1_NA_AZURE)
def test_blocker1_na_azure_prokhodit(cmd):
    assert A.dlya_r(cmd, koren='/nonexistent-no-package-json') == (0, ''), cmd


@pytest.mark.parametrize('cmd', BLOKER_2_POVSEDNEVNOE)
def test_blocker2_povsednevnoe_prokhodit(cmd):
    assert A.dlya_r(cmd, koren='/nonexistent-no-package-json') == (0, ''), cmd


@pytest.mark.parametrize('cmd', TVERDO_TYAZHELOE_DOP)
def test_tverdo_tyazheloe_dop_126(cmd):
    kod, tekst = A.dlya_r(cmd, koren='/nonexistent-no-package-json')
    assert kod == 126, cmd
    assert tekst.startswith('запусти: bash ~/remlab-logs/na-azure ') and 'na-azure --' not in tekst.split('   (')[0], tekst


@pytest.mark.parametrize('cmd,ozhid', [
    ('pytest tools/ops/tests/test_x.py -q', 'pytest tools/ops/tests/test_x.py -q'),
    ('cd tools && pytest -q', "bash -c 'cd tools && pytest -q'"),
    ('NA_AZURE_T=1 pytest x', "bash -c 'NA_AZURE_T=1 pytest x'"),
    ('pytest x | tail -3', "bash -c 'pytest x | tail -3'"),
    ('pytest -k "a or b"', 'pytest -k "a or b"'),
    ('pytest x > /tmp/o.txt', "bash -c 'pytest x > /tmp/o.txt'"),
])
def test_podskazka_bez_dvojnogo_tire_i_s_obolochkoj(cmd, ozhid):
    assert A._podskazka(cmd) == ozhid
    kod, tekst = A.dlya_r(cmd, koren='/nonexistent-no-package-json')
    assert kod == 126 and tekst.startswith(f'запусти: bash ~/remlab-logs/na-azure {ozhid}   ('), tekst


def test_tverd_tolko_zapusk_a_ne_slovo_v_argumentakh():
    r = A.razbor('tmux send-keys -t x "pytest" Enter', 0, '/nonexistent')
    assert r.tverd == []
    assert A.razbor('pytest x', 0, '/nonexistent').tverd == ['pytest']
    assert A.razbor('bash x.sh', 0, '/nonexistent').tverd == []


def test_klassifikator_azure_run_ne_izmenilsya_dlya_skriptov():
    """Новый список — дополнение: klass()/reshit() по-прежнему считают «скрипт bash/python» тяжёлым (на cpu1 так и едет)."""
    assert A.klass('bash x.sh', '/nonexistent')[0] in ('tyazheloe', 'smeshannoe', 'neizvestnoe')
    assert A.razbor('bash x.sh', 0, '/nonexistent').tyazh


def test_podskazka_ne_v_klassifikatore_legkogo(monkeypatch):
    """Разбор один: то, что dlya_r считает тяжёлым, reshit тоже отправляет на cpu1 (r и azure_run не расходятся)."""
    for cmd in TYAZHELOE[:12]:
        assert A.klass(cmd, '/nonexistent-no-package-json')[0] in ('tyazheloe', 'smeshannoe', 'otkaz'), cmd
