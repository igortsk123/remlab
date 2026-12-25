"""pyright по изменённым .py (Z122, шаг 4 разбора sup2): мягкий job, находки только на изменённых строках и только жёстких правил.
Подставной pyright — ставить не нужно; сам скрипт — tools/ops/pyright_changed.py (--selftest те же случаи).
  python -m pytest tools/ops/tests/test_pyright_changed.py   (CI, job ops — папкой; job pyright — --selftest)"""
import importlib.util
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
spec = importlib.util.spec_from_file_location('pyright_changed', os.path.join(HERE, '..', 'pyright_changed.py'))
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)


def test_selftest_skripta():
    assert pc.selftest() == 0


def test_nahodit_pyright_v_venv_bez_path(tmp_path, monkeypatch):
    """Крюк prepush идёт с урезанным PATH (Z122, 25.12: «НЕ ЗАПУЩЕНА, код 75» на pakardev) — pyright ищется и по готовым путям venv."""
    fake = tmp_path / 'venvs' / 'pyright' / 'bin' / 'pyright'
    fake.parent.mkdir(parents=True)
    fake.write_text('#!/bin/sh\nexit 0\n')
    fake.chmod(0o755)
    monkeypatch.setattr(pc, 'VENV_PYRIGHT', (str(fake),))
    assert pc.find_pyright({'PATH': str(tmp_path / 'пусто')}) == str(fake)
    monkeypatch.setattr(pc, 'VENV_PYRIGHT', (str(tmp_path / 'нет-такого'),))
    assert pc.find_pyright({'PATH': str(tmp_path / 'пусто')}) is None
    spec2 = importlib.util.spec_from_file_location('pc2', os.path.join(HERE, '..', 'pyright_changed.py'))
    pc2 = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(pc2)
    assert '~/venvs/pyright/bin/pyright' in pc2.VENV_PYRIGHT


def test_oblast():
    assert pc.v_oblasti('tools/floorplan/worker.py')
    assert pc.v_oblasti('tools/scout/konveyer/forma.py')
    assert pc.v_oblasti('tools/ops/prepush_check.py')
    assert not pc.v_oblasti('tools/ops/tests/test_x.py')          # тесты — шум
    assert not pc.v_oblasti('tools/ops/test_x.py')
    assert not pc.v_oblasti('tools/scout/salad/x_test.py')
    assert not pc.v_oblasti('tools/scout/salad/tests_trellis_trial.py')   # r11 Z122: tests_*.py — тоже тест
    assert not pc.v_oblasti('tools/scout/salad/x_tests.py')
    assert not pc.v_oblasti('tools/ops/conftest.py')
    assert pc.v_oblasti('tools/scout/salad/contests.py')                   # слово «tests» внутри имени — не тест
    assert not pc.v_oblasti('tests/floorplan/test_worker.py')
    assert not pc.v_oblasti('tools/scout/viz.py')                  # вне области
    assert not pc.v_oblasti('tools/ops/x.sh')


def test_stroki():
    d = '@@ -1,0 +2,3 @@\n+a\n@@ -9 +12 @@\n@@ -20,2 +30,0 @@\n'
    assert pc.stroki(d) == {2, 3, 4, 12}                           # «+30,0» — удаление, строк нет


def test_zhestkie_pravila_bez_optional():
    assert 'reportUndefinedVariable' in pc.HARD and 'reportCallIssue' in pc.HARD
    assert not [r for r in pc.HARD if r.startswith('reportOptional')]


def test_pyrightconfig_i_ci():
    import json
    cfg = json.load(open(os.path.join(ROOT, 'pyrightconfig.json'), encoding='utf-8'))
    assert cfg['typeCheckingMode'] == 'basic' and cfg['pythonVersion'] == '3.12'
    assert cfg['reportMissingImports'] == 'none'                   # зависимостей воркера в job нет
    assert all(cfg.get(r) == 'none' for r in ('reportOptionalMemberAccess', 'reportOptionalSubscript', 'reportOptionalCall', 'reportOptionalIterable', 'reportOptionalOperand'))
    ci = open(os.path.join(ROOT, '.github', 'workflows', 'ci.yml'), encoding='utf-8').read()
    m = re.search(r'^  pyright:\n(.*?)(?=^  \S)', ci, re.M | re.S)
    assert m, 'в ci.yml нет job pyright'
    job = m.group(1)
    assert 'continue-on-error: true' in job                         # мягко: красным не делать без решения (07.01.2027)
    ver = re.search(r'pip install pyright==(\d+\.\d+\.\d+)', job)
    assert ver and ver.group(1) == '1.1.414'                       # версия зафиксирована; та же, что в замере
    assert 'pyright_changed.py --selftest' in job and 'python3 tools/ops/pyright_changed.py' in job
    assert 'PYRIGHT_BLOCK:' not in job                           # красным — только отдельным коммитом по журналу
