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
    assert tekst.startswith('запусти: bash ~/remlab-logs/na-azure -- '), tekst
    assert cmd in tekst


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


def test_podskazka_ne_v_klassifikatore_legkogo(monkeypatch):
    """Разбор один: то, что dlya_r считает тяжёлым, reshit тоже отправляет на cpu1 (r и azure_run не расходятся)."""
    for cmd in TYAZHELOE[:12]:
        assert A.klass(cmd, '/nonexistent-no-package-json')[0] in ('tyazheloe', 'smeshannoe', 'otkaz'), cmd
