"""Z172-n18 (1): диспетчер r → куда идёт команда (без ssh)."""
import importlib.util
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
spec = importlib.util.spec_from_file_location('azure_run', os.path.join(HERE, '..', 'azure_run.py'))
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)


@pytest.mark.parametrize('cmd', [
    'git status', 'git log --oneline -3 origin/main', 'git grep -n foo -- tools', 'cat ~/remlab-logs/x.md | head -5', 'ls tools/ops && wc -l a.txt',
    'cd ~/remlab-wt/a && git diff --stat', 'printf "%s\\n" x >> hod.txt', 'git -c user.email=a commit -m x',
    'python3 tools/scout/memory-audit.py --check', 'python3 tools/ops/prepush_check.py --dry',
])
def test_legkoe_na_pakardev(cmd):
    assert A.reshit(cmd)[0] == 'pakardev', cmd


@pytest.mark.parametrize('cmd', [
    'pnpm test', 'pnpm -s typecheck', 'pnpm exec playwright test -c x.ts', 'pnpm e2e', 'npx vitest run', 'pytest -n 4 tools/scout/tests',
    'pytest tools/ops/tests', 'next dev -p 3000', 'pnpm build', 'tsc --noEmit', 'docker build -t x .', 'python3 experiment.py', 'node tools/foo.mjs',
    'bash tools/ops/prepush-check.sh', 'python3 tools/ops/prepush_check.py --base origin/main',
])
def test_tyazheloe_na_cpu1(cmd):
    assert A.reshit(cmd)[0] == 'cpu1', cmd


def test_smeshannoe_otkaz():
    k, p = A.reshit('sed -i s/a/b/ f.ts && pnpm test')
    assert k == 'otkaz' and 'раздели' in p
    assert A.reshit('git add -A && git commit -m x && pnpm -s typecheck')[0] == 'otkaz'


def test_neizvestnoe_na_cpu1_s_podskazkoj():
    k, p = A.reshit('strangetool --x')
    assert k == 'cpu1' and 'LEGKIE' in p


def test_azure_prinuditelno():
    assert A.reshit('git status', azure=True)[0] == 'cpu1'


def test_local_heavy_pravila():
    kw = dict(local_heavy=True, reason='T-1', mem_avail_gb=9, swap_used_gb=1)
    assert A.reshit('pnpm test', role='рабочий', **kw)[0] == 'otkaz'
    assert A.reshit('pnpm test', role='директор', **dict(kw, reason=' '))[0] == 'otkaz'
    assert A.reshit('pnpm test', role='директор', **dict(kw, mem_avail_gb=2))[0] == 'otkaz'
    assert A.reshit('pnpm test', role='директор', **dict(kw, swap_used_gb=9))[0] == 'otkaz'
    assert A.reshit('pnpm test', role='директор', **kw) == ('pakardev-tyazheloe', 'T-1')
    assert A.reshit('pnpm test', role='ведущий', **kw)[0] == 'pakardev-tyazheloe'


def test_main_proba_i_otkaz(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(A, 'OTKAZY', str(tmp_path / 'otk.log'))
    assert A.main(['--proba', '--', 'pnpm', 'test']) == 0
    assert capsys.readouterr().out.startswith('cpu1')
    assert A.main(['--', 'sed -i s/a/b/ f && pnpm test']) == 126
    assert 'отказ' in (tmp_path / 'otk.log').read_text()
    assert A.main([]) == 127


def test_cpu1_nedostupen_ne_vozvrashchaet_na_pakardev(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(A, 'OTKAZY', str(tmp_path / 'otk.log'))
    monkeypatch.setattr(A, 'dostavit', lambda okno: (_ for _ in ()).throw(RuntimeError('нет связи')))
    called = []
    monkeypatch.setattr(A, 'lokalno', lambda c, v=True: called.append(c) or 0)
    assert A.main(['--', 'pnpm test']) == 125
    assert not called and 'НЕ возвращается' in capsys.readouterr().err


def test_lokalno_v_gruppe(monkeypatch):
    seen = {}
    monkeypatch.setattr(A.subprocess, 'call', lambda a, env=None: seen.update(a=a) or 0)
    monkeypatch.setattr(A.os.path, 'exists', lambda p: True)
    A.lokalno('git status')
    assert seen['a'][:4] == ['systemd-run', '--user', '--scope', '-q'] and 'MemoryMax=3G' in seen['a'] and 'MemorySwapMax=512M' in seen['a']
